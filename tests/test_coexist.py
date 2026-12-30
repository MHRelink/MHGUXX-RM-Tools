"""Tests for rmtool.coexist (M4 optional read-only Forge/RM coexistence scanner).

Standalone unittest suite: no game data, network, Forge code or real upstream
checkout is required for the main tests.  Temporary fixtures are created under
``$RMTOOL_TEST_TMP`` / ``$TMPDIR`` / the repo's ``.work/tmp`` (never the
system ``/tmp``).

Optional ``RealCheckoutCoexistTest`` tests run only when a real
``MHGUXX-Relink`` checkout is found (``MHGUXX_RELINK`` /
``RMTOOL_TEST_REAL_RELINK`` env vars, a sibling checkout, ``cwd`` or
``~/MHGUXX-Relink``); CI skips them.  They validate RM detection on the real
``sdk/runtime-mod/examples`` directory and ``build/runtime_mods``, that the
real checkout root scan stays within traversal bounds without flagging Forge
non-artifacts (``forge-bridge``, ``forge-content-c``, ``poc/forge-bench``),
and a mixed temp game directory built from a real RM example plus synthetic
Forge artifacts.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from rmtool import __version__, cli, coexist  # noqa: E402
from rmtool.coexist import CoexistError  # noqa: E402

TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

TOP_LEVEL_KEYS = ["tool", "command", "ok", "roots", "rm", "forge", "both_present", "warnings", "errors"]
RM_KEYS = ["count", "mods", "dirs"]
MOD_KEYS = ["id", "path", "kind"]
FORGE_KEYS = ["count", "artifacts", "dirs"]
ARTIFACT_KEYS = ["path", "type"]

NO_ARTIFACTS_WARNING = "no Runtime Mods (mod.ini) or Forge plugin/mod artifacts detected under the scanned roots"


# --------------------------------------------------------------------------- real-checkout discovery


def _real_relink_root() -> Path | None:
    """Locate a real MHGUXX-Relink checkout for the optional real tests."""
    candidates: list[Path] = []
    for env in ("MHGUXX_RELINK", "RMTOOL_TEST_REAL_RELINK"):
        raw = os.environ.get(env)
        if raw:
            candidates.append(Path(raw).expanduser())
    candidates += [REPO.parent / "MHGUXX-Relink", Path.cwd() / "MHGUXX-Relink", Path.home() / "MHGUXX-Relink"]
    for candidate in candidates:
        try:
            root = candidate.resolve()
        except OSError:
            continue
        sdk = root / "sdk" / "runtime-mod"
        if (sdk / "rmod_check.py").is_file() and (sdk / "examples").is_dir():
            return root
    return None


_REAL_RELINK = _real_relink_root()


# --------------------------------------------------------------------------- fixture helpers


def _write(*args) -> Path:
    """Write text: ``_write(path, content)`` or ``_write(root, rel, content)``."""
    if len(args) == 2:
        path, content = Path(args[0]), args[1]
    elif len(args) == 3:
        path, content = Path(args[0]) / args[1], args[2]
    else:
        raise TypeError("_write expects (path, content) or (root, rel, content)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _write_bytes(*args) -> Path:
    """Write bytes: ``_write_bytes(path, data)`` or ``_write_bytes(root, rel, data)``."""
    if len(args) == 2:
        path, data = Path(args[0]), args[1]
    elif len(args) == 3:
        path, data = Path(args[0]) / args[1], args[2]
    else:
        raise TypeError("_write_bytes expects (path, data) or (root, rel, data)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _default_id(folder: str) -> str:
    return folder.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def _write_mod(
    root: Path,
    folder: str,
    *,
    mod_id: str | None = None,
    kind: str | None = "lua",
    manifest: str | None = None,
    extra: str = "",
) -> Path:
    """Create a mod folder (``folder`` may be nested) with a ``mod.ini``."""
    mod_dir = root / folder
    mod_dir.mkdir(parents=True, exist_ok=True)
    if manifest is None:
        lines = ["[mod]", f"id = {mod_id if mod_id is not None else _default_id(folder)}"]
        if kind is not None:
            lines.append(f"kind = {kind}")
        if extra:
            lines.extend(extra.splitlines())
        manifest = "\n".join(lines) + "\n"
    (mod_dir / "mod.ini").write_text(manifest, encoding="utf-8")
    return mod_dir


def _snapshot(root: Path) -> dict[str, tuple]:
    """Snapshot names, types, sizes, mtimes and content hashes under *root*."""
    entries: dict[str, tuple] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        base = Path(dirpath)
        for name in dirnames + filenames:
            path = base / name
            rel = path.relative_to(root).as_posix()
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                entries[rel] = ("link", os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                entries[rel] = ("dir",)
            else:
                data = path.read_bytes()
                entries[rel] = ("file", info.st_size, info.st_mtime_ns, hashlib.sha256(data).hexdigest())
    return entries


def _symlink(target: Path, link: Path, *, directory: bool) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(str(target), str(link), target_is_directory=directory)


# --------------------------------------------------------------------------- scanner tests


class CoexistScannerTest(unittest.TestCase):
    """Unit tests for :mod:`rmtool.coexist` against temp fake game folders."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-coexist-", dir=str(TMP_ROOT))
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ helpers

    def scan(self, *paths: str | Path, **kwargs) -> dict:
        if not paths:
            target: object = self.root
        elif len(paths) == 1:
            target = paths[0]
        else:
            target = list(paths)
        return coexist.scan(target, **kwargs)

    def assert_report_keys(self, report: dict) -> None:
        self.assertEqual(list(report.keys()), TOP_LEVEL_KEYS)
        self.assertEqual(list(report["rm"].keys()), RM_KEYS)
        self.assertEqual(list(report["forge"].keys()), FORGE_KEYS)
        for mod in report["rm"]["mods"]:
            self.assertEqual(list(mod.keys()), MOD_KEYS, mod)
        for artifact in report["forge"]["artifacts"]:
            self.assertEqual(list(artifact.keys()), ARTIFACT_KEYS, artifact)

    def assert_artifact_types(self, report: dict) -> None:
        valid = set(coexist.ARTIFACT_TYPES)
        for artifact in report["forge"]["artifacts"]:
            self.assertIn(artifact["type"], valid, artifact)

    # ------------------------------------------------------------------ RM-only

    def test_rm_only_report_shape_and_human_text(self) -> None:
        game = self.root / "game"
        hello = _write_mod(game, "runtime_mods/hello-f1", kind="lua")
        native = _write_mod(game, "runtime_mods/native-x", kind="native")
        wasm = _write_mod(game, "runtime_mods/wasm-x", kind="wasm")

        report = self.scan(game)
        self.assert_report_keys(report)
        self.assertEqual(report["tool"], f"rmtool {__version__}")
        self.assertEqual(report["command"], "coexist")
        self.assertIs(report["ok"], True)
        self.assertEqual(report["roots"], [str(game.resolve())])
        self.assertEqual(
            report["rm"],
            {
                "count": 3,
                "mods": [
                    {"id": "hello-f1", "path": str(hello.resolve()), "kind": "lua"},
                    {"id": "native-x", "path": str(native.resolve()), "kind": "native"},
                    {"id": "wasm-x", "path": str(wasm.resolve()), "kind": "wasm"},
                ],
                "dirs": [str((game / "runtime_mods").resolve())],
            },
        )
        self.assertEqual(report["forge"], {"count": 0, "artifacts": [], "dirs": []})
        self.assertIs(report["both_present"], False)
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["errors"], [])
        # JSON-serialisable and deterministic across repeated scans.
        self.assertEqual(json.loads(json.dumps(report)), report)
        self.assertEqual(self.scan(game), report)

        text = coexist.format_text(report)
        self.assertTrue(text.startswith("coexist: read-only Forge/RM coexistence scan\n"))
        self.assertIn("roots: " + str(game.resolve()), text)
        self.assertIn("RM mods: 3", text)
        self.assertIn(f"  - hello-f1  kind=lua  {hello.resolve()}", text)
        self.assertIn(f"  - native-x  kind=native  {native.resolve()}", text)
        self.assertIn(f"  - wasm-x  kind=wasm  {wasm.resolve()}", text)
        self.assertIn("  RM dirs: " + str((game / "runtime_mods").resolve()), text)
        self.assertIn("Forge artifacts: 0", text)
        self.assertIn("  Forge dirs: (none)", text)
        self.assertIn("both_present: no", text)
        self.assertIn("warnings: none", text)
        self.assertIn("errors: none", text)
        self.assertIn("Read-only: detects artifacts only; never writes, loads, executes or validates Forge", text)
        self.assertIn("Forge and Runtime Mods (RM) are independent loaders that coexist at runtime", text)
        self.assertIn("只读检测：不修改、不加载、不验证 Forge", text)
        self.assertIn("rmtool check MOD_DIR | rmtool audit MOD_DIR | rmtool deps ROOT", text)
        self.assertIn("MHGUXX-Relink docs/FORGE-COEXISTENCE.md", text)
        self.assertIn("coexist: OK (read-only scan; warnings do not fail; both_present is informational)", text)
        self.assertNotIn("Both present:", text)
        self.assertNotIn("both Runtime Mods", text)

    def test_kind_classification_and_manifest_parsing(self) -> None:
        game = self.root / "game"
        base = "runtime_mods"
        _write_mod(game, f"{base}/alpha", manifest="[mod]\nkind = LUA\n")
        _write_mod(game, f"{base}/beta", manifest="[mod]\nkind = Native\nwasm = x.wasm\n")
        _write_mod(game, f"{base}/gamma", manifest="[mod]\nwasm = gamma.wasm\n")
        _write_mod(game, f"{base}/delta", manifest="[mod]\nlua = main.lua\n")
        _write_mod(game, f"{base}/epsilon", manifest="[mod]\nid = explicit-id\nkind = weird\n")
        _write_mod(game, f"{base}/zeta", manifest="this is not a manifest\n")
        _write_mod(game, f"{base}/eta", manifest="\ufeff[mod]\nid = bom-id\nkind = lua\n")
        _write_mod(game, f"{base}/theta", manifest="[mod]\nid = manifest-id\nkind = lua\n")
        _write_mod(
            game,
            f"{base}/iota",
            manifest="# comment\n[other]\nkind = native\n[mod]\nid = inline # tail\nkind = wasm # tail\n",
        )
        _write_mod(game, f"{base}/kappa", manifest="[mod]\nid = k\nkind = lua\n[other]\nkind = wasm\n")
        _write_mod(game, f"{base}/lambda", manifest="[mod]\n")  # empty [mod]: fallback id, unknown kind
        # Case-insensitive mod.ini detection reads the actual file name (e.g. MOD.INI on Linux).
        _write(game / base / "upper" / "MOD.INI", "[mod]\nid = upper-case\nkind = wasm\n")

        report = self.scan(game)
        self.assertEqual(report["rm"]["count"], 12)
        by_folder = {Path(mod["path"]).name: (mod["id"], mod["kind"]) for mod in report["rm"]["mods"]}
        self.assertEqual(
            by_folder,
            {
                "alpha": ("alpha", "lua"),
                "beta": ("beta", "native"),
                "gamma": ("gamma", "wasm"),
                "delta": ("delta", "lua"),
                "epsilon": ("explicit-id", "unknown"),
                "zeta": ("zeta", "unknown"),
                "eta": ("bom-id", "lua"),
                "theta": ("manifest-id", "lua"),
                "iota": ("inline", "wasm"),
                "kappa": ("k", "lua"),
                "lambda": ("lambda", "unknown"),
                "upper": ("upper-case", "wasm"),
            },
        )
        self.assertEqual(report["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["forge"]["count"], 0)

    def test_rm_mod_without_id_uses_folder_name(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/no-id-mod", manifest="[mod]\nkind = lua\n")
        report = self.scan(game)
        self.assertEqual(
            report["rm"]["mods"],
            [{"id": "no-id-mod", "path": str((game / "runtime_mods" / "no-id-mod").resolve()), "kind": "lua"}],
        )

    def test_rm_dirs_roots_nested_and_empty_runtime_mods(self) -> None:
        # A single mod passed as the root: rm.dirs names the mod folder itself.
        solo = _write_mod(self.root, "solo", kind="lua")
        solo_report = self.scan(solo)
        self.assertEqual(solo_report["rm"]["count"], 1)
        self.assertEqual(solo_report["rm"]["dirs"], [str(solo.resolve())])
        self.assertEqual(solo_report["roots"], [str(solo.resolve())])
        self.assertEqual(solo_report["warnings"], [])

        # Nested runtime_mods root plus a mod folder directly under the root.
        game = self.root / "game"
        deep_root = game / "deep" / "nested" / "runtime_mods"
        _write_mod(game, "deep/nested/runtime_mods/x", kind="lua")
        _write_mod(game, "custom", kind="lua")
        report = self.scan(game)
        self.assertEqual(report["rm"]["count"], 2)
        self.assertEqual(
            report["rm"]["dirs"],
            sorted([str(deep_root.resolve()), str(game.resolve())]),
        )
        self.assertEqual(report["warnings"], [])

        # An empty runtime_mods root is still listed in rm.dirs; scan is ok with a note.
        rmroot = self.root / "rmroot"
        _write(rmroot / "runtime_mods" / "enabled.txt", "# off: demo\n")
        empty_report = self.scan(rmroot)
        self.assert_report_keys(empty_report)
        self.assertIs(empty_report["ok"], True)
        self.assertEqual(
            empty_report["rm"],
            {"count": 0, "mods": [], "dirs": [str((rmroot / "runtime_mods").resolve())]},
        )
        self.assertEqual(empty_report["forge"], {"count": 0, "artifacts": [], "dirs": []})
        self.assertIs(empty_report["both_present"], False)
        self.assertEqual(empty_report["warnings"], [NO_ARTIFACTS_WARNING])
        self.assertEqual(empty_report["errors"], [])
        text = coexist.format_text(empty_report)
        self.assertIn("RM mods: 0", text)
        self.assertIn("  RM dirs: " + str((rmroot / "runtime_mods").resolve()), text)
        self.assertIn("no Runtime Mods (mod.ini) or Forge plugin/mod artifacts detected", text)

    # ------------------------------------------------------------------ Forge-only

    def test_forge_nro_only(self) -> None:
        game = self.root / "game"
        first = _write_bytes(game, "ForgeBench.nro", b"\x7fNRO0 fake")
        # Plain NRO-only fixture: avoid the known legacy mhgu-sdk names so this test stays warning-free.
        second = _write_bytes(game, "nested/deeper/ForgeBench-extra.nro", b"\x7fNRO0 fake")
        # A normal file that merely mentions nro / Forge must not be flagged.
        _write(game, "README-nro.txt", "not an artifact\n")
        _write(game, "ForgeBench.nro.bak", "backup\n")

        report = self.scan(game)
        self.assert_report_keys(report)
        self.assert_artifact_types(report)
        self.assertEqual(report["rm"], {"count": 0, "mods": [], "dirs": []})
        self.assertEqual(
            report["forge"],
            {
                "count": 2,
                "artifacts": [
                    {"path": str(first.resolve()), "type": "nro"},
                    {"path": str(second.resolve()), "type": "nro"},
                ],
                "dirs": sorted([str(game.resolve()), str((game / "nested" / "deeper").resolve())]),
            },
        )
        self.assertIs(report["both_present"], False)
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["errors"], [])

        text = coexist.format_text(report)
        self.assertIn("RM mods: 0", text)
        self.assertIn("Forge artifacts: 2", text)
        self.assertIn(f"  - nro  {first.resolve()}", text)
        self.assertIn(f"  - nro  {second.resolve()}", text)
        self.assertIn("both_present: no", text)
        self.assertIn("warnings: none", text)
        self.assertIn("coexist: OK", text)

    def test_forge_mods_layout(self) -> None:
        game = self.root / "game"
        nested_nro = _write_bytes(
            game, "mods/ForgeBench/romfs/nativeNX/plugins/forgebench.nro", b"\x7fNRO0 fake"
        )
        native_nro = _write_bytes(game, "mods/nativeNX/plugins/loose.nro", b"\x7fNRO0 fake")
        top_nro = _write_bytes(game, "plugins/extra.nro", b"\x7fNRO0 fake")
        _write(game, "mods/DataMod/romfs/nativeNX/table/foo.srt", "data\n")
        _write(game, "mods/Empty/readme.txt", "nothing\n")
        _write(game, "mods/README.md", "docs\n")

        report = self.scan(game)
        self.assert_report_keys(report)
        self.assert_artifact_types(report)
        mods_dir = str((game / "mods").resolve())
        bench_plugins = str((game / "mods" / "ForgeBench" / "romfs" / "nativeNX" / "plugins").resolve())
        native_plugins = str((game / "mods" / "nativeNX" / "plugins").resolve())
        top_plugins = str((game / "plugins").resolve())
        self.assertEqual(
            report["forge"],
            {
                "count": 7,
                "artifacts": [
                    {"path": str(nested_nro.resolve()), "type": "nro"},
                    {"path": str(native_nro.resolve()), "type": "nro"},
                    {"path": str(top_nro.resolve()), "type": "nro"},
                    {"path": mods_dir, "type": "mods-dir"},
                    {"path": bench_plugins, "type": "plugins-dir"},
                    {"path": native_plugins, "type": "plugins-dir"},
                    {"path": top_plugins, "type": "plugins-dir"},
                ],
                "dirs": sorted([mods_dir, bench_plugins, native_plugins, top_plugins]),
            },
        )
        self.assertEqual(report["rm"]["count"], 0)
        self.assertIs(report["both_present"], False)
        self.assertEqual(report["warnings"], [])
        text = coexist.format_text(report)
        self.assertIn("Forge artifacts: 7", text)
        self.assertIn(f"  - mods-dir  {mods_dir}", text)
        self.assertIn(f"  - plugins-dir  {bench_plugins}", text)
        self.assertIn("both_present: no", text)

    def test_mods_dir_with_only_rm_mods_and_romfs_overlays_is_not_forge(self) -> None:
        game = self.root / "game"
        rm_author = _write_mod(game, "mods/rm-author", kind="lua")
        _write(rm_author / "romfs" / "nativeNX" / "serial.srt", "rm overlay\n")
        _write(game, "mods/plain/README.md", "author source\n")
        (game / "mods" / "empty").mkdir(parents=True)
        _write_mod(game, "runtime_mods/demo", kind="lua")

        report = self.scan(game)
        self.assertEqual(report["rm"]["count"], 2)
        self.assertEqual(
            [mod["id"] for mod in report["rm"]["mods"]],
            ["rm-author", "demo"],
        )
        self.assertEqual(
            report["rm"]["dirs"],
            sorted([str((game / "mods").resolve()), str((game / "runtime_mods").resolve())]),
        )
        self.assertEqual(report["forge"], {"count": 0, "artifacts": [], "dirs": []})
        self.assertIs(report["both_present"], False)
        self.assertEqual(report["warnings"], [])
        text = coexist.format_text(report)
        self.assertIn("Forge artifacts: 0", text)
        self.assertIn("  Forge dirs: (none)", text)

    def test_plugins_dir_rules(self) -> None:
        game = self.root / "game"
        top_nro = _write_bytes(game, "plugins/a.nro", b"\x7fNRO0")
        _write_mod(game, "runtime_mods/demo", kind="lua")
        (game / "runtime_mods" / "demo" / "plugins").mkdir(parents=True)  # RM mod, bare plugins: ignored
        (game / "mods" / "nativeNX" / "plugins").mkdir(parents=True)  # Forge context even without nro

        report = self.scan(game)
        mods_dir = str((game / "mods").resolve())
        native_plugins = str((game / "mods" / "nativeNX" / "plugins").resolve())
        top_plugins = str((game / "plugins").resolve())
        self.assertEqual(
            report["forge"]["artifacts"],
            [
                {"path": str(top_nro.resolve()), "type": "nro"},
                {"path": mods_dir, "type": "mods-dir"},
                {"path": native_plugins, "type": "plugins-dir"},
                {"path": top_plugins, "type": "plugins-dir"},
            ],
        )
        self.assertEqual(report["forge"]["dirs"], sorted([mods_dir, native_plugins, top_plugins]))
        self.assertNotIn(
            str((game / "runtime_mods" / "demo" / "plugins").resolve()),
            [artifact["path"] for artifact in report["forge"]["artifacts"]],
        )
        self.assertIs(report["both_present"], True)
        self.assertEqual(report["rm"]["count"], 1)

        # A bare empty plugins/ dir with no Forge context and no NRO is ignored.
        game2 = self.root / "game2"
        (game2 / "plugins").mkdir(parents=True)
        _write_mod(game2, "runtime_mods/demo", kind="lua")
        report2 = self.scan(game2)
        self.assertEqual(report2["forge"], {"count": 0, "artifacts": [], "dirs": []})
        self.assertIs(report2["both_present"], False)
        self.assertEqual(report2["warnings"], [])

    def test_forge_dir_rules_and_non_artifact_forge_names(self) -> None:
        game = self.root / "game"
        plugin_nro = _write_bytes(game, "forge/plugins/p.nro", b"\x7fNRO0")
        (game / "forge_empty" / "plugins").mkdir(parents=True)

        # RM example name and Forge plugin C sources are not Forge artifacts by name alone.
        _write_mod(game, "forge-bridge", kind="lua")
        _write(game, "forge-bridge/main.lua", "-- lua\n")
        _write(game, "forge-bench/src/plugin.c", "// c\n")
        # An RM mod whose folder starts with forge- and carries an RM romfs overlay: not Forge.
        forge_tools = _write_mod(game, "forge-tools", kind="lua")
        _write(forge_tools / "romfs" / "nativeNX" / "serial.srt", "rm overlay\n")

        report = self.scan(game)
        forge_dir = str((game / "forge").resolve())
        forge_plugins = str((game / "forge" / "plugins").resolve())
        forge_empty = str((game / "forge_empty").resolve())
        forge_empty_plugins = str((game / "forge_empty" / "plugins").resolve())
        self.assertEqual(
            report["forge"]["artifacts"],
            [
                {"path": str(plugin_nro.resolve()), "type": "nro"},
                {"path": forge_plugins, "type": "plugins-dir"},
                {"path": forge_empty_plugins, "type": "plugins-dir"},
                {"path": forge_dir, "type": "forge-dir"},
                {"path": forge_empty, "type": "forge-dir"},
            ],
        )
        self.assertEqual(
            report["forge"]["dirs"],
            sorted([forge_dir, forge_plugins, forge_empty, forge_empty_plugins]),
        )
        for artifact in report["forge"]["artifacts"]:
            self.assertNotIn("forge-bridge", artifact["path"])
            self.assertNotIn("forge-bench", artifact["path"])
            self.assertNotIn("forge-tools", artifact["path"])
        self.assertEqual(report["rm"]["count"], 2)
        self.assertEqual([mod["id"] for mod in report["rm"]["mods"]], ["forge-bridge", "forge-tools"])
        self.assertEqual(report["rm"]["dirs"], [str(game.resolve())])
        self.assertIs(report["both_present"], True)

        # A forge-* directory with only RM content and no Forge evidence is ignored.
        clean = self.root / "clean"
        _write_mod(clean, "forge-bridge", kind="lua")
        report2 = self.scan(clean)
        self.assertEqual(report2["rm"]["count"], 1)
        self.assertEqual(report2["forge"]["count"], 0)
        self.assertIs(report2["both_present"], False)
        self.assertEqual(report2["warnings"], [])

    # ------------------------------------------------------------------ launcher metadata

    def test_launcher_metadata_is_not_forge_presence(self) -> None:
        # Launcher metadata only: listed + noted, but not "Forge presence".
        only = self.root / "only"
        launcher = _write(only / "recomplauncher.json", "{}\n")
        report = self.scan(only)
        self.assertEqual(report["rm"]["count"], 0)
        self.assertEqual(
            report["forge"],
            {
                "count": 1,
                "artifacts": [{"path": str(launcher.resolve()), "type": "launcher-metadata"}],
                "dirs": [],
            },
        )
        self.assertIs(report["both_present"], False)
        self.assertEqual(len(report["warnings"]), 2)
        self.assertIn("recomplauncher.json is launcher metadata, not a Forge plugin/mod", report["warnings"][0])
        self.assertIn("does not by itself make both_present true", report["warnings"][0])
        self.assertEqual(report["warnings"][1], NO_ARTIFACTS_WARNING)
        text = coexist.format_text(report)
        self.assertIn("Forge artifacts: 1", text)
        self.assertIn(f"  - launcher-metadata  {launcher.resolve()}", text)
        self.assertIn("  Forge dirs: (none)", text)
        self.assertIn("both_present: no", text)
        self.assertIn("launcher metadata detected", text)

        # RM + launcher metadata only: not both_present, only the launcher note.
        with_rm = self.root / "with_rm"
        _write_mod(with_rm, "runtime_mods/demo", kind="lua")
        _write(with_rm / "recomplauncher.json", "{}\n")
        report = self.scan(with_rm)
        self.assertEqual(report["rm"]["count"], 1)
        self.assertEqual(report["forge"]["count"], 1)
        self.assertIs(report["both_present"], False)
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("launcher metadata detected", report["warnings"][0])
        text = coexist.format_text(report)
        self.assertNotIn("both Runtime Mods", text)
        self.assertIn("both_present: no", text)

        # Launcher metadata + Forge plugin: Forge present, no RM -> not both_present.
        with_forge = self.root / "with_forge"
        _write(with_forge / "recomplauncher.json", "{}\n")
        _write(with_forge, "mods/Legacy/romfs/nativeNX/table/foo.srt", "data\n")
        report = self.scan(with_forge)
        self.assertEqual(report["rm"]["count"], 0)
        self.assertEqual(
            report["forge"]["artifacts"],
            [
                {"path": str((with_forge / "mods").resolve()), "type": "mods-dir"},
                {"path": str((with_forge / "recomplauncher.json").resolve()), "type": "launcher-metadata"},
            ],
        )
        self.assertEqual(report["forge"]["dirs"], [str((with_forge / "mods").resolve())])
        self.assertIs(report["both_present"], False)
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("launcher metadata detected", report["warnings"][0])

        # RM + Forge plugin + launcher metadata: both_present and four warnings.
        both = self.root / "both"
        _write_mod(both, "runtime_mods/demo", kind="lua")
        _write_bytes(both, "mods/ForgeBench/romfs/nativeNX/plugins/x.nro", b"\x7fNRO0")
        _write(both / "recomplauncher.json", "{}\n")
        report = self.scan(both)
        self.assertIs(report["both_present"], True)
        self.assertEqual(len(report["warnings"]), 4)
        self.assertIn("launcher metadata detected", report["warnings"][0])
        self.assertIn("both Runtime Mods (1) and Forge artifacts (3) detected", report["warnings"][1])
        text = coexist.format_text(report)
        self.assertIn("both_present: yes", text)
        self.assertIn("  - Both present: review conflicts manually", text)

    # ------------------------------------------------------------------ mixed / both present

    def test_mixed_both_present_warnings_and_human_text(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/hello-f1", kind="lua")
        _write_mod(game, "runtime_mods/native-x", kind="native")
        nro1 = _write_bytes(game, "mods/ForgeBench/romfs/nativeNX/plugins/forgebench.nro", b"\x7fNRO0")
        nro2 = _write_bytes(game, "mods/nativeNX/plugins/loose.nro", b"\x7fNRO0")
        _write(game, "runtime_mods/enabled.txt", "hello-f1\n")

        report = self.scan(game)
        self.assert_report_keys(report)
        self.assert_artifact_types(report)
        self.assertIs(report["ok"], True)
        self.assertIs(report["both_present"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["rm"]["count"], 2)
        mods_dir = str((game / "mods").resolve())
        bench_plugins = str((game / "mods" / "ForgeBench" / "romfs" / "nativeNX" / "plugins").resolve())
        native_plugins = str((game / "mods" / "nativeNX" / "plugins").resolve())
        self.assertEqual(
            report["forge"],
            {
                "count": 5,
                "artifacts": [
                    {"path": str(nro1.resolve()), "type": "nro"},
                    {"path": str(nro2.resolve()), "type": "nro"},
                    {"path": mods_dir, "type": "mods-dir"},
                    {"path": bench_plugins, "type": "plugins-dir"},
                    {"path": native_plugins, "type": "plugins-dir"},
                ],
                "dirs": sorted([mods_dir, bench_plugins, native_plugins]),
            },
        )
        warnings = report["warnings"]
        self.assertEqual(len(warnings), 3)
        self.assertIn("both Runtime Mods (2) and Forge artifacts (5) detected", warnings[0])
        self.assertIn("both loaders coexist independently", warnings[0])
        self.assertIn("review conflicts manually", warnings[0])
        self.assertIn("rm.hook", warnings[1])
        self.assertIn("rm.REPLACE", warnings[1])
        self.assertIn("rm.AROUND", warnings[1])
        self.assertIn("rm.patch_*", warnings[1])
        self.assertIn("Forge detours", warnings[1])
        self.assertIn("not bridged", warnings[1])
        self.assertIn("rm.OVERRIDE", warnings[1])
        self.assertIn("prefer one owner per feature", warnings[1])
        self.assertIn("read-only coexistence check only", warnings[2])
        self.assertIn("not validated, loaded or modified", warnings[2])
        self.assertIn("no Forge code is included", warnings[2])
        self.assertIn("rmtool check/audit/deps", warnings[2])
        self.assertIn("docs/FORGE-COEXISTENCE.md", warnings[2])
        # No false "no artifacts" / launcher / scoped warnings in the plain mixed case.
        self.assertFalse(any("launcher metadata" in warning for warning in warnings))
        self.assertFalse(any("inside RM mod directories" in warning for warning in warnings))
        self.assertFalse(any(NO_ARTIFACTS_WARNING in warning for warning in warnings))

        text = coexist.format_text(report)
        self.assertIn("RM mods: 2", text)
        self.assertIn("Forge artifacts: 5", text)
        self.assertIn("both_present: yes", text)
        self.assertIn("warnings:", text)
        self.assertIn(warnings[0], text)
        self.assertIn(warnings[1], text)
        self.assertIn(warnings[2], text)
        self.assertIn("  - Both present: review conflicts manually (same hook point/UI/input/content ID)", text)
        self.assertIn("Read-only: detects artifacts only", text)
        self.assertIn("rmtool check MOD_DIR | rmtool audit MOD_DIR | rmtool deps ROOT", text)
        self.assertIn("coexist: OK", text)

    def test_nro_inside_rm_mod_is_flagged_as_scoped_possible_companion(self) -> None:
        game = self.root / "game"
        mod = _write_mod(game, "runtime_mods/native-comp", kind="native")
        nro = _write_bytes(mod / "companion.nro", b"\x7fNRO0 fake companion")

        report = self.scan(game)
        self.assertEqual(report["rm"]["count"], 1)
        self.assertEqual(
            report["forge"]["artifacts"],
            [{"path": str(nro.resolve()), "type": "nro"}],
        )
        self.assertEqual(report["forge"]["dirs"], [str(mod.resolve())])
        self.assertIs(report["both_present"], True)
        warnings = report["warnings"]
        self.assertEqual(len(warnings), 4)
        self.assertIn("1 .nro artifact(s) are inside RM mod directories", warnings[0])
        self.assertIn("rm_native_forge_v1 scoped companions or bundled assets", warnings[0])
        self.assertIn("still counted as Forge artifacts for both_present", warnings[0])
        self.assertIn("both Runtime Mods (1) and Forge artifacts (1) detected", warnings[1])
        self.assertIn("read-only coexistence check only", warnings[3])
        self.assertIn("inside RM mod directories", coexist.format_text(report))

    # ------------------------------------------------------------------ legacy mhgu-sdk content plugins

    def test_legacy_mhgu_sdk_content_plugin_warning(self) -> None:
        game = self.root / "game"
        nested = _write_bytes(
            game, "mods/ForgeBench/romfs/nativeNX/plugins/mhgu-sdk.nro", b"\x7fNRO0 legacy sdk"
        )
        loose = _write_bytes(game, "MHGU_SDK_RUNTIME.NRO", b"\x7fNRO0 legacy runtime")
        # Similar names are ordinary .nro/non-nro files: no legacy warning for them.
        other = _write_bytes(game, "mhgu-sdk-extra.nro", b"\x7fNRO0 not the legacy name")
        _write(game, "mhgu-sdk.nro.bak", "backup\n")
        _write(game, "README-mhgu-sdk.txt", "notes\n")

        self.assertEqual(coexist.LEGACY_SDK_NRO_NAMES, {"mhgu-sdk.nro", "mhgu_sdk_runtime.nro"})
        report = self.scan(game)
        self.assert_report_keys(report)
        self.assert_artifact_types(report)
        self.assertEqual(report["rm"], {"count": 0, "mods": [], "dirs": []})

        nro_paths = [artifact["path"] for artifact in report["forge"]["artifacts"] if artifact["type"] == "nro"]
        self.assertEqual(nro_paths, sorted([str(nested.resolve()), str(loose.resolve()), str(other.resolve())]))
        self.assertEqual(report["forge"]["count"], 5)  # 3 nro + mods-dir + plugins-dir
        self.assertEqual(
            report["forge"]["artifacts"][3:],
            [
                {"path": str((game / "mods").resolve()), "type": "mods-dir"},
                {
                    "path": str((game / "mods" / "ForgeBench" / "romfs" / "nativeNX" / "plugins").resolve()),
                    "type": "plugins-dir",
                },
            ],
        )
        self.assertIs(report["both_present"], False)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["warnings"]), 1)
        warning = report["warnings"][0]
        self.assertTrue(warning.startswith("2 legacy mhgu-sdk content plugin(s) detected: "), warning)
        self.assertIn(str(nested.resolve()), warning)
        self.assertIn(str(loose.resolve()), warning)
        self.assertNotIn("mhgu-sdk-extra", warning)
        self.assertNotIn(".bak", warning)
        self.assertIn("mhgu-sdk.nro / mhgu_sdk_runtime.nro", warning)
        self.assertIn("shipped by super-wzk/mhgu-mods and older content packs", warning)
        self.assertIn("legacy mhgu-sdk content and RM registrations share the same GU tables", warning)
        self.assertIn("later conflicting ID in the same table is rejected", warning)
        self.assertIn("use distinct content IDs", warning)
        self.assertIn("back up the entire save directory before switching or mixing modes", warning)
        self.assertIn("docs/FORGE-COEXISTENCE.md §2", warning)
        self.assertIn("docs/RUNTIME-MODS-API.md §5.3.8", warning)
        self.assertNotIn("both Runtime Mods", warning)
        self.assertEqual(json.loads(json.dumps(report)), report)

        text = coexist.format_text(report)
        self.assertIn("warnings:", text)
        self.assertIn(warning, text)
        self.assertIn("  - 2 legacy mhgu-sdk content plugin(s) detected", text)
        self.assertIn("share the same GU tables", text)
        self.assertIn("back up the entire save directory", text)
        self.assertIn("both_present: no", text)
        self.assertIn("coexist: OK", text)

    def test_legacy_sdk_with_rm_and_launcher_warning_order(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/hello-f1", kind="lua")
        legacy = _write_bytes(game, "mods/Legacy/romfs/nativeNX/plugins/mhgu-sdk.nro", b"\x7fNRO0")
        _write(game, "recomplauncher.json", "{}\n")

        report = self.scan(game)
        self.assertEqual(report["rm"]["count"], 1)
        self.assertEqual(report["forge"]["count"], 4)  # nro + mods-dir + plugins-dir + launcher
        self.assertEqual(
            [artifact["type"] for artifact in report["forge"]["artifacts"]],
            ["nro", "mods-dir", "plugins-dir", "launcher-metadata"],
        )
        self.assertIs(report["both_present"], True)
        warnings = report["warnings"]
        self.assertEqual(len(warnings), 5)
        # Order: legacy SDK -> launcher metadata -> both-present advisories.
        self.assertIn("1 legacy mhgu-sdk content plugin(s) detected", warnings[0])
        self.assertIn(str(legacy.resolve()), warnings[0])
        self.assertIn("launcher metadata detected", warnings[1])
        self.assertIn("both Runtime Mods (1) and Forge artifacts (3) detected", warnings[2])
        self.assertIn("rm.OVERRIDE", warnings[3])
        self.assertIn("read-only coexistence check only", warnings[4])
        self.assertEqual(report["errors"], [])

        text = coexist.format_text(report)
        self.assertIn("legacy mhgu-sdk content plugin(s) detected", text)
        self.assertIn("launcher metadata detected", text)
        self.assertIn("both_present: yes", text)
        self.assertIn("  - Both present: review conflicts manually", text)
        self.assertIn("coexist: OK", text)

    def test_legacy_sdk_inside_rm_mod_warning_order(self) -> None:
        game = self.root / "game"
        mod = _write_mod(game, "runtime_mods/native-comp", kind="native")
        legacy = _write_bytes(mod / "mhgu-sdk.nro", b"\x7fNRO0 legacy inside rm mod")

        report = self.scan(game)
        self.assertEqual(report["rm"]["count"], 1)
        self.assertEqual(
            report["forge"]["artifacts"],
            [{"path": str(legacy.resolve()), "type": "nro"}],
        )
        self.assertIs(report["both_present"], True)
        warnings = report["warnings"]
        self.assertEqual(len(warnings), 5)
        # Order: legacy SDK -> RM-scoped .nro note -> both-present advisories.
        self.assertIn("1 legacy mhgu-sdk content plugin(s) detected", warnings[0])
        self.assertIn(str(legacy.resolve()), warnings[0])
        self.assertIn("1 .nro artifact(s) are inside RM mod directories", warnings[1])
        self.assertIn("both Runtime Mods (1) and Forge artifacts (1) detected", warnings[2])
        self.assertIn("rm.OVERRIDE", warnings[3])
        self.assertIn("read-only coexistence check only", warnings[4])
        text = coexist.format_text(report)
        self.assertIn("legacy mhgu-sdk content plugin(s) detected", text)
        self.assertIn("inside RM mod directories", text)
        self.assertIn("both_present: yes", text)
        self.assertEqual(report["errors"], [])

    def test_multi_root_overlap_dedupe_and_order(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/a", kind="lua")
        legacy = self.root / "legacy"
        nro = _write_bytes(legacy, "mods/Legacy/romfs/nativeNX/plugins/x.nro", b"\x7fNRO0")

        report = self.scan(legacy, game, game / "runtime_mods")
        self.assertEqual(
            report["roots"],
            [str(legacy.resolve()), str(game.resolve()), str((game / "runtime_mods").resolve())],
        )
        self.assertEqual(report["rm"]["count"], 1)
        self.assertEqual(report["rm"]["mods"][0]["path"], str((game / "runtime_mods" / "a").resolve()))
        self.assertEqual(report["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
        mods_dir = str((legacy / "mods").resolve())
        plugins_dir = str((legacy / "mods" / "Legacy" / "romfs" / "nativeNX" / "plugins").resolve())
        self.assertEqual(
            report["forge"]["artifacts"],
            [
                {"path": str(nro.resolve()), "type": "nro"},
                {"path": mods_dir, "type": "mods-dir"},
                {"path": plugins_dir, "type": "plugins-dir"},
            ],
        )
        self.assertEqual(report["forge"]["dirs"], sorted([mods_dir, plugins_dir]))
        self.assertIs(report["both_present"], True)
        self.assertEqual(len(report["warnings"]), 3)
        self.assertIn("both Runtime Mods (1) and Forge artifacts (3) detected", report["warnings"][0])

        # Duplicate roots are deduplicated (and overlapping roots do not double-count).
        dup = self.scan(game, game)
        self.assertEqual(dup["roots"], [str(game.resolve())])
        self.assertEqual(dup["rm"]["count"], 1)
        (game / "runtime_mods" / "b").mkdir(parents=True)
        _write_mod(game, "runtime_mods/b", kind="wasm")
        overlap = self.scan(game, game / "runtime_mods")
        self.assertEqual(overlap["rm"]["count"], 2)
        self.assertEqual(overlap["roots"], [str(game.resolve()), str((game / "runtime_mods").resolve())])

    # ------------------------------------------------------------------ path forms / empty

    def test_relative_root_paths_resolve_against_cwd(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/demo", kind="lua")
        relative = os.path.relpath(game.resolve(), Path.cwd())
        report = coexist.scan(relative)
        self.assertEqual(report["roots"], [str(game.resolve())])
        self.assertEqual(report["rm"]["count"], 1)
        self.assertEqual(report["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
        # A plain string root behaves like a Path; a sequence of one behaves the same.
        self.assertEqual(coexist.scan(str(game)), report)
        self.assertEqual(coexist.scan([str(game)]), report)

    def test_empty_directory_scan_is_ok(self) -> None:
        empty = self.root / "empty"
        empty.mkdir()
        report = self.scan(empty)
        self.assert_report_keys(report)
        self.assertIs(report["ok"], True)
        self.assertEqual(report["roots"], [str(empty.resolve())])
        self.assertEqual(report["rm"], {"count": 0, "mods": [], "dirs": []})
        self.assertEqual(report["forge"], {"count": 0, "artifacts": [], "dirs": []})
        self.assertIs(report["both_present"], False)
        self.assertEqual(report["warnings"], [NO_ARTIFACTS_WARNING])
        self.assertEqual(report["errors"], [])
        text = coexist.format_text(report)
        self.assertIn("RM mods: 0", text)
        self.assertIn("Forge artifacts: 0", text)
        self.assertIn("  RM dirs: (none)", text)
        self.assertIn("  Forge dirs: (none)", text)
        self.assertIn("no Runtime Mods (mod.ini) or Forge plugin/mod artifacts detected", text)
        self.assertIn("coexist: OK", text)

    # ------------------------------------------------------------------ symlinks / bounds / safety

    def test_symlink_loop_is_skipped_and_not_followed(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/real", kind="lua")
        _write_bytes(game, "mods/Forge/romfs/nativeNX/plugins/p.nro", b"\x7fNRO0")
        outside = self.root / "outside"
        _write_mod(outside, "runtime_mods/outside-mod", kind="lua")
        _write_bytes(outside, "outside.nro", b"\x7fNRO0")
        try:
            _symlink(game, game / "runtime_mods" / "loop", directory=True)
            _symlink(game / "runtime_mods", game / "runtime_mods" / "alias", directory=True)
            _symlink(outside, game / "outside-link", directory=True)
            _symlink(
                game / "mods" / "Forge" / "romfs" / "nativeNX" / "plugins" / "p.nro",
                game / "linked.nro",
                directory=False,
            )
            rootlink = self.root / "rootlink"
            _symlink(game, rootlink, directory=True)
        except OSError:
            self.skipTest("symlinks unavailable on this platform/filesystem")

        report = self.scan(game)
        # Only the real RM mod is found: loop/alias/outside-link are not followed.
        self.assertEqual(report["rm"]["count"], 1)
        self.assertEqual([mod["id"] for mod in report["rm"]["mods"]], ["real"])
        self.assertEqual(report["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
        # Only the real NRO is found; the symlinked linked.nro and outside.nro are skipped.
        nro_paths = [artifact["path"] for artifact in report["forge"]["artifacts"] if artifact["type"] == "nro"]
        self.assertEqual(
            nro_paths,
            [str((game / "mods" / "Forge" / "romfs" / "nativeNX" / "plugins" / "p.nro").resolve())],
        )
        self.assertNotIn("outside.nro", " ".join(nro_paths))
        self.assertFalse(any("linked.nro" in path for path in nro_paths))
        self.assertEqual(report["forge"]["count"], 4)
        self.assertIs(report["both_present"], True)
        link_warning = report["warnings"][0]
        self.assertIn("skipped 4 symlink(s)/reparse point(s) (not followed", link_warning)
        root_path = game.resolve()
        for link in (
            root_path / "runtime_mods" / "loop",
            root_path / "runtime_mods" / "alias",
            root_path / "outside-link",
            root_path / "linked.nro",
        ):
            self.assertIn(str(link), link_warning)
        self.assertIn("both Runtime Mods (1) and Forge artifacts (4) detected", report["warnings"][1])
        self.assertEqual(report["errors"], [])

        # An explicitly passed symlinked root resolves and scans its target.
        linked_report = self.scan(self.root / "rootlink")
        self.assertEqual(linked_report["roots"], [str(game.resolve())])
        self.assertEqual(linked_report["rm"]["count"], 1)
        self.assertEqual(linked_report["forge"]["count"], 4)
        # The symlink itself is not part of the target scan, so only its links are warned.
        self.assertIn("skipped 4 symlink(s)", linked_report["warnings"][0])

    def test_traversal_bounds_warn_and_never_fail(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/demo", kind="lua")

        default_report = self.scan(game)
        self.assertEqual(default_report["rm"]["count"], 1)
        self.assertEqual(default_report["warnings"], [])

        # max_depth=1 lists the root and runtime_mods but does not descend into the mod dir.
        shallow = self.scan(game, max_depth=1)
        self.assertIs(shallow["ok"], True)
        self.assertEqual(shallow["rm"]["count"], 0)
        self.assertEqual(shallow["errors"], [])
        self.assertTrue(
            any(
                warning.startswith("scan depth limit reached (max_depth=1): 1 directory not descended")
                for warning in shallow["warnings"]
            ),
            shallow["warnings"],
        )
        self.assertIn(NO_ARTIFACTS_WARNING, shallow["warnings"])
        # max_depth=2 reaches the mod dir and finds it without warnings.
        self.assertEqual(self.scan(game, max_depth=2)["rm"]["count"], 1)
        self.assertEqual(self.scan(game, max_depth=2)["warnings"], [])

        # max_dirs=1 inspects only the root itself.
        narrow = self.scan(game, max_dirs=1)
        self.assertIs(narrow["ok"], True)
        self.assertEqual(narrow["rm"]["count"], 0)
        self.assertEqual(narrow["errors"], [])
        self.assertTrue(any("scan directory limit reached (max_dirs=1)" in w for w in narrow["warnings"]), narrow["warnings"])
        self.assertIn(NO_ARTIFACTS_WARNING, narrow["warnings"])

        # max_entries=1 stops in the middle of listing the first directory.
        tiny = self.scan(game, max_entries=1)
        self.assertIs(tiny["ok"], True)
        self.assertEqual(tiny["rm"]["count"], 0)
        self.assertEqual(tiny["errors"], [])
        self.assertTrue(any("scan entry limit reached (max_entries=1)" in w for w in tiny["warnings"]), tiny["warnings"])

        # A deep tree is found with the defaults and missed (with a warning) below the depth limit.
        deep = self.root / "deep"
        _write_mod(deep, "d0/d1/d2/d3/d4/d5/d6/mod", kind="lua")
        self.assertEqual(self.scan(deep)["rm"]["count"], 1)
        deep_shallow = self.scan(deep, max_depth=2)
        self.assertEqual(deep_shallow["rm"]["count"], 0)
        self.assertTrue(any("scan depth limit reached (max_depth=2)" in w for w in deep_shallow["warnings"]))

        # Invalid limits are programmer errors, not fatal scan errors.
        for kwargs in ({"max_depth": -1}, {"max_dirs": 0}, {"max_entries": -1}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    coexist.scan(game, **kwargs)

    def test_scan_is_read_only_and_does_not_execute_fixture_content(self) -> None:
        game = self.root / "game"
        mod = _write_mod(game, "runtime_mods/demo", kind="lua")
        _write(mod / "main.lua", "error('this must not be executed')\n")
        _write_bytes(game, "mods/ForgeBench/romfs/nativeNX/plugins/forgebench.nro", b"\x7fNRO0\x00\x01binary")
        _write(game, "mods/ForgeBench/romfs/nativeNX/plugins/readme.txt", "readme\n")
        _write(game, "recomplauncher.json", '{"launcher": "fixture"}\n')
        before = _snapshot(game)

        report = self.scan(game)
        after = _snapshot(game)
        self.assertEqual(before, after, "coexist scan modified the scanned tree")
        self.assertEqual(report["rm"]["count"], 1)
        self.assertEqual(report["forge"]["count"], 4)  # nro + mods-dir + plugins-dir + launcher
        self.assertIs(report["both_present"], True)
        self.assertEqual(report["errors"], [])

    @unittest.skipIf(
        os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
        "POSIX non-root permissions are required to prove unreadable artifacts are never opened",
    )
    def test_unreadable_nro_and_launcher_are_never_read(self) -> None:
        game = self.root / "game"
        nro = _write_bytes(game, "mods/ForgeBench/romfs/nativeNX/plugins/forgebench.nro", b"\x7fNRO0 secret")
        launcher = _write(game, "recomplauncher.json", "{}\n")
        os.chmod(nro, 0)
        os.chmod(launcher, 0)
        try:
            report = self.scan(game)
        finally:
            os.chmod(nro, 0o644)
            os.chmod(launcher, 0o644)
        types = [(artifact["type"], artifact["path"]) for artifact in report["forge"]["artifacts"]]
        self.assertIn(("nro", str(nro.resolve())), types)
        self.assertIn(("launcher-metadata", str(launcher.resolve())), types)
        self.assertFalse(any("cannot read" in warning for warning in report["warnings"]), report["warnings"])
        self.assertEqual(report["errors"], [])

    @unittest.skipIf(
        os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
        "POSIX non-root permissions are required for permission-denied tests",
    )
    def test_unreadable_subdirectory_warns_and_unreadable_root_is_fatal(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/good", kind="lua")
        _write_mod(game, "runtime_mods/blocked/hidden", kind="lua")
        blocked = game / "runtime_mods" / "blocked"
        os.chmod(blocked, 0)
        try:
            report = self.scan(game)
        finally:
            os.chmod(blocked, 0o755)
        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        if not any("cannot scan directory" in warning for warning in report["warnings"]):
            self.skipTest("permission restrictions not enforced by this user/filesystem")
        self.assertEqual(report["rm"]["count"], 1)  # only the readable mod
        self.assertEqual([mod["id"] for mod in report["rm"]["mods"]], ["good"])
        self.assertTrue(
            any(
                warning.startswith("cannot scan directory: " + str(blocked.resolve()))
                for warning in report["warnings"]
            ),
            report["warnings"],
        )
        self.assertNotIn(NO_ARTIFACTS_WARNING, report["warnings"])

        root = self.root / "blocked-root"
        root.mkdir()
        os.chmod(root, 0)
        raised: CoexistError | None = None
        try:
            coexist.scan(root)
        except CoexistError as exc:
            raised = exc
        finally:
            os.chmod(root, 0o755)
        if raised is None:
            self.skipTest("permission restrictions not enforced by this user/filesystem")
        self.assertIn("cannot read root: " + str(root.resolve()), str(raised))
        self.assertEqual(raised.roots, [str(root.resolve())])
        self.assertEqual(raised.errors, [str(raised)])

    # ------------------------------------------------------------------ fatal errors / error report

    def test_scan_fatal_errors_and_error_report(self) -> None:
        missing = self.root / "missing"
        good = self.root / "good"
        good.mkdir()
        file_path = _write(self.root / "file.txt", "x\n")

        with self.assertRaises(CoexistError) as ctx:
            coexist.scan(missing)
        error = ctx.exception
        self.assertIn("root not found: " + str(missing), str(error))
        self.assertEqual(error.roots, [])
        self.assertEqual(error.errors, [str(error)])

        with self.assertRaises(CoexistError) as ctx:
            coexist.scan(file_path)
        error = ctx.exception
        self.assertIn("root is not a directory: " + str(file_path), str(error))
        self.assertEqual(error.roots, [])
        self.assertEqual(error.errors, [str(error)])

        # Any invalid root is fatal; valid roots are still reported as resolved roots.
        with self.assertRaises(CoexistError) as ctx:
            coexist.scan([good, missing])
        error = ctx.exception
        self.assertEqual(error.roots, [str(good.resolve())])
        self.assertEqual(error.errors, ["root not found: " + str(missing)])
        self.assertIn("root not found: " + str(missing), str(error))

        with self.assertRaises(CoexistError) as ctx:
            coexist.scan([self.root / "m1", self.root / "m2"])
        error = ctx.exception
        self.assertEqual(error.roots, [])
        self.assertEqual(
            error.errors,
            ["root not found: " + str(self.root / "m1"), "root not found: " + str(self.root / "m2")],
        )

        for empty in ([], None):
            with self.subTest(empty=empty):
                with self.assertRaises(CoexistError) as ctx:
                    coexist.scan(empty)
                self.assertIn("no scan roots given", str(ctx.exception))
                self.assertEqual(ctx.exception.roots, [])
        with self.assertRaises(CoexistError) as ctx:
            coexist.scan("")
        self.assertIn("empty root path", str(ctx.exception))
        self.assertEqual(ctx.exception.roots, [])
        self.assertEqual(ctx.exception.errors, ["empty root path"])

        # error_report payload matches the success report schema with ok: false and zeroed sections.
        payload = coexist.error_report([], ["boom"])
        self.assertEqual(list(payload.keys()), TOP_LEVEL_KEYS)
        self.assertEqual(list(payload["rm"].keys()), RM_KEYS)
        self.assertEqual(list(payload["forge"].keys()), FORGE_KEYS)
        self.assertEqual(
            payload,
            {
                "tool": f"rmtool {__version__}",
                "command": "coexist",
                "ok": False,
                "roots": [],
                "rm": {"count": 0, "mods": [], "dirs": []},
                "forge": {"count": 0, "artifacts": [], "dirs": []},
                "both_present": False,
                "warnings": [],
                "errors": ["boom"],
            },
        )
        fallback = coexist.error_report(["/some/root"], [])
        self.assertEqual(fallback["roots"], ["/some/root"])
        self.assertEqual(fallback["errors"], ["coexist scan failed"])
        failed_text = coexist.format_text(payload)
        self.assertIn("errors:", failed_text)
        self.assertIn("  - boom", failed_text)
        self.assertIn("coexist: FAILED", failed_text)
        self.assertNotIn("coexist: OK", failed_text)


# --------------------------------------------------------------------------- in-process CLI tests


class CoexistCliInProcessTest(unittest.TestCase):
    """CLI wiring/exit-code tests through ``rmtool.cli.main`` (fast, in-process)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-coexist-cli-", dir=str(TMP_ROOT))
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_help_texts(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            cli.main(["coexist", "--help"])
        self.assertEqual(ctx.exception.code, 0)
        help_text = out.getvalue()
        self.assertIn("usage: rmtool coexist [-h] [--json] [PATH ...]", help_text)
        for needle in (
            "PATH",
            "--json",
            "Read-only",
            "Forge",
            "mod.ini",
            ".nro",
            "recomplauncher.json",
            "mhgu-sdk.nro",
            "mhgu_sdk_runtime.nro",
            "never writes",
            "validates Forge",
            "rmtool check",
            "audit",
            "deps",
            "docs/FORGE-COEXISTENCE.md",
            "default: current directory",
            "when the scan completes",
            "for missing/invalid/unreadable roots",
        ):
            self.assertIn(needle, help_text, needle)
        # The new legacy mhgu-sdk help sentence wraps across lines: check normalized whitespace.
        flat_help = " ".join(help_text.split())
        for needle in (
            "legacy mhgu-sdk content plugins",
            "mhgu-sdk.nro / mhgu_sdk_runtime.nro",
            "shared-GU-table",
            "same-table ID-conflict",
            "back-up-save advice",
        ):
            self.assertIn(needle, flat_help, needle)

        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            cli.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        top_help = out.getvalue()
        self.assertIn("coexist", top_help)
        self.assertIn("read-only scan for Forge artifacts and RM mods", top_help)

    def test_mixed_json_and_human_exit_zero(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/hello-f1", kind="lua")
        _write_bytes(game, "mods/ForgeBench/romfs/nativeNX/plugins/forgebench.nro", b"\x7fNRO0")
        _write(game, "recomplauncher.json", "{}\n")

        code, out, err = self.run_main("coexist", str(game), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload, coexist.scan(str(game)))
        self.assertEqual(list(payload.keys()), TOP_LEVEL_KEYS)
        self.assertIs(payload["ok"], True)
        self.assertIs(payload["both_present"], True)
        self.assertEqual(payload["roots"], [str(game.resolve())])
        self.assertEqual(payload["rm"]["count"], 1)
        self.assertEqual(payload["forge"]["count"], 4)
        self.assertEqual(len(payload["warnings"]), 4)
        self.assertEqual(payload["errors"], [])

        code, out, err = self.run_main("coexist", str(game))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("coexist: read-only Forge/RM coexistence scan", out)
        self.assertIn("RM mods: 1", out)
        self.assertIn("Forge artifacts: 4", out)
        self.assertIn("both_present: yes", out)
        self.assertIn("  - Both present: review conflicts manually", out)
        self.assertIn("Read-only: detects artifacts only", out)
        self.assertIn("只读检测", out)
        self.assertIn("coexist: OK", out)

    def test_rm_only_forge_only_and_empty_exit_zero(self) -> None:
        rm_root = self.root / "rm"
        _write_mod(rm_root, "runtime_mods/demo", kind="lua")
        code, out, err = self.run_main("coexist", str(rm_root), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertIs(payload["ok"], True)
        self.assertIs(payload["both_present"], False)
        self.assertEqual(payload["rm"]["count"], 1)
        self.assertEqual(payload["forge"]["count"], 0)
        self.assertEqual(payload["warnings"], [])

        legacy_root = self.root / "legacy"
        _write_bytes(legacy_root, "mods/ForgeBench/romfs/nativeNX/plugins/x.nro", b"\x7fNRO0")
        code, out, err = self.run_main("coexist", str(legacy_root), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertIs(payload["ok"], True)
        self.assertIs(payload["both_present"], False)
        self.assertEqual(payload["rm"]["count"], 0)
        self.assertEqual(payload["forge"]["count"], 3)
        self.assertEqual(payload["warnings"], [])

        empty = self.root / "empty"
        empty.mkdir()
        code, out, err = self.run_main("coexist", str(empty), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["rm"]["count"], 0)
        self.assertEqual(payload["forge"]["count"], 0)
        self.assertEqual(payload["warnings"], [NO_ARTIFACTS_WARNING])
        code, out, err = self.run_main("coexist", str(empty))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("warnings:", out)
        self.assertIn(NO_ARTIFACTS_WARNING, out)
        self.assertIn("coexist: OK", out)

    def test_legacy_sdk_cli_json_and_human(self) -> None:
        game = self.root / "game"
        _write_mod(game, "runtime_mods/hello-f1", kind="lua")
        legacy = _write_bytes(
            game, "mods/ForgeBench/romfs/nativeNX/plugins/mhgu-sdk.nro", b"\x7fNRO0 legacy sdk"
        )

        code, out, err = self.run_main("coexist", str(game), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload, coexist.scan(str(game)))
        self.assertIs(payload["ok"], True)
        self.assertIs(payload["both_present"], True)
        self.assertEqual(payload["rm"]["count"], 1)
        # nro + mods-dir + plugins-dir; legacy mhgu-sdk is still a plain "nro" artifact.
        self.assertEqual(
            [artifact["type"] for artifact in payload["forge"]["artifacts"]],
            ["nro", "mods-dir", "plugins-dir"],
        )
        self.assertIn(str(legacy.resolve()), [a["path"] for a in payload["forge"]["artifacts"]])
        warnings = payload["warnings"]
        self.assertEqual(len(warnings), 4)
        self.assertIn("1 legacy mhgu-sdk content plugin(s) detected", warnings[0])
        self.assertIn("share the same GU tables", warnings[0])
        self.assertIn("back up the entire save directory", warnings[0])
        self.assertIn("both Runtime Mods (1) and Forge artifacts (3) detected", warnings[1])
        self.assertIn("read-only coexistence check only", warnings[3])
        self.assertEqual(payload["errors"], [])

        code, out, err = self.run_main("coexist", str(game))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        for needle in (
            "legacy mhgu-sdk content plugin(s) detected",
            "mhgu-sdk.nro / mhgu_sdk_runtime.nro",
            "share the same GU tables",
            "later conflicting ID in the same table is rejected",
            "use distinct content IDs",
            "back up the entire save directory before switching or mixing modes",
            "docs/FORGE-COEXISTENCE.md §2",
            "docs/RUNTIME-MODS-API.md §5.3.8",
            "both_present: yes",
            "coexist: OK",
        ):
            self.assertIn(needle, out, needle)

    def test_fatal_missing_file_and_multi_root(self) -> None:
        missing = self.root / "missing"
        good = self.root / "good"
        good.mkdir()
        file_path = _write(self.root / "file.txt", "x\n")

        # Human fatal: exit 2, error on stderr, nothing on stdout.
        code, out, err = self.run_main("coexist", str(missing))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertTrue(err.startswith("rmtool: error: root not found: " + str(missing)), err)

        # JSON fatal: exit 2, stderr error line, error report on stdout.
        code, out, err = self.run_main("coexist", str(missing), "--json")
        self.assertEqual(code, 2)
        self.assertIn("rmtool: error: root not found: " + str(missing), err)
        payload = json.loads(out)
        self.assertEqual(list(payload.keys()), TOP_LEVEL_KEYS)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["roots"], [])
        self.assertEqual(payload["rm"], {"count": 0, "mods": [], "dirs": []})
        self.assertEqual(payload["forge"], {"count": 0, "artifacts": [], "dirs": []})
        self.assertIs(payload["both_present"], False)
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["errors"], ["root not found: " + str(missing)])

        # A file path is not a directory -> fatal 2.
        code, out, err = self.run_main("coexist", str(file_path), "--json")
        self.assertEqual(code, 2)
        self.assertIn("root is not a directory", err)
        payload = json.loads(out)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["errors"], ["root is not a directory: " + str(file_path)])

        # One invalid root among valid ones is fatal; valid roots are still reported.
        code, out, err = self.run_main("coexist", str(good), str(missing), "--json")
        self.assertEqual(code, 2)
        self.assertIn("root not found", err)
        payload = json.loads(out)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["roots"], [str(good.resolve())])
        self.assertEqual(payload["errors"], ["root not found: " + str(missing)])

    def test_default_and_relative_paths(self) -> None:
        parent = self.root / "work"
        game = parent / "game"
        _write_mod(game, "runtime_mods/demo", kind="lua")
        previous = os.getcwd()
        try:
            # No PATH -> default current directory ".".
            os.chdir(game)
            code, out, err = self.run_main("coexist", "--json")
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            payload = json.loads(out)
            self.assertEqual(payload["roots"], [str(game.resolve())])
            self.assertEqual(payload["rm"]["count"], 1)
            self.assertEqual(payload["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
            code, out, err = self.run_main("coexist")
            self.assertEqual(code, 0, err)
            self.assertIn("roots: " + str(game.resolve()), out)
            self.assertIn("RM mods: 1", out)

            # Relative PATH resolves against the current working directory.
            os.chdir(parent)
            code, out, err = self.run_main("coexist", "game", "--json")
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            payload = json.loads(out)
            self.assertEqual(payload["roots"], [str(game.resolve())])
            self.assertEqual(payload["rm"]["count"], 1)
            self.assertEqual(payload["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
        finally:
            os.chdir(previous)


# --------------------------------------------------------------------------- real checkout tests


@unittest.skipUnless(
    _REAL_RELINK is not None,
    "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)",
)
class RealCheckoutCoexistTest(unittest.TestCase):
    """Optional validation against a real MHGUXX-Relink checkout (read-only)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-coexist-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = _REAL_RELINK  # type: ignore[assignment]
        self.examples = self.relink / "sdk" / "runtime-mod" / "examples"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_real_examples_are_rm_only(self) -> None:
        if not self.examples.is_dir():
            self.skipTest("real sdk/runtime-mod/examples directory is missing")
        report = coexist.scan(self.examples)
        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        root = str(self.examples.resolve())
        self.assertEqual(report["roots"], [root])
        # Nested example projects (e.g. PR #82 xianjue-fx/examples/relink build
        # template) are recursive scan targets too; the root dir must come first
        # and every reported dir must live under it.
        self.assertEqual(report["rm"]["dirs"][0], root)
        for directory in report["rm"]["dirs"]:
            self.assertTrue(directory == root or directory.startswith(root + os.sep), directory)
        self.assertGreaterEqual(report["rm"]["count"], 19)
        by_id = {mod["id"]: mod for mod in report["rm"]["mods"]}
        for mod_id, kind in (
            ("hello-f1", "lua"),
            ("hit-logger", "lua"),
            ("dep-lib", "lua"),
            ("dep-user", "lua"),
            ("native-hello", "native"),
            ("wasm-hello", "wasm"),
            ("wasm-rust", "wasm"),
            ("forge-bridge", "lua"),  # historical RM name: an RM mod, not Forge
        ):
            self.assertIn(mod_id, by_id, mod_id)
            self.assertEqual(by_id[mod_id]["kind"], kind, mod_id)
        prefix = str(self.examples.resolve()) + os.sep
        for mod in report["rm"]["mods"]:
            self.assertTrue(mod["path"].startswith(prefix), mod["path"])
            self.assertTrue((Path(mod["path"]) / "mod.ini").is_file(), mod["path"])
            self.assertIn(mod["kind"], coexist.KINDS, mod)
        # RM examples must not be misdetected as Forge artifacts (forge-bridge/forge-content-c names).
        for artifact in report["forge"]["artifacts"]:
            self.assertNotIn("forge-bridge", artifact["path"])
            self.assertNotIn("forge-content-c", artifact["path"])
        self.assertEqual(report["both_present"], report["forge"]["count"] > 0)
        self.assertFalse(any("limit reached" in w for w in report["warnings"]), report["warnings"])
        if report["forge"]["count"] == 0:
            self.assertEqual(report["warnings"], [])
        text = coexist.format_text(report)
        self.assertIn("RM mods:", text)
        self.assertIn("coexist: OK", text)
        expected_kind_counts = {"lua": 16, "native": 1, "wasm": 2}
        for kind, minimum in expected_kind_counts.items():
            self.assertGreaterEqual(
                sum(1 for mod in report["rm"]["mods"] if mod["kind"] == kind), minimum, kind
            )

    def test_real_checkout_root_scan_is_bounded_and_no_false_forge_flags(self) -> None:
        report = coexist.scan(self.relink)
        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["roots"], [str(self.relink.resolve())])
        self.assertGreaterEqual(report["rm"]["count"], 19)
        paths = {mod["path"] for mod in report["rm"]["mods"]}
        self.assertIn(str((self.examples / "hello-f1").resolve()), paths)
        self.assertIn(str((self.examples / "native-hello").resolve()), paths)
        self.assertIn(str(self.examples.resolve()), report["rm"]["dirs"])
        # No false Forge artifacts for RM/Forge-source directories in the real checkout.
        normalized_guards = (
            "sdk/runtime-mod/examples/forge-bridge",
            "sdk/runtime-mod/examples/forge-content-c",
            "poc/forge-bench",
        )
        for artifact in report["forge"]["artifacts"]:
            normalized = artifact["path"].replace(os.sep, "/")
            for guard in normalized_guards:
                self.assertNotIn(guard, normalized, artifact)
            self.assertIn(artifact["type"], coexist.ARTIFACT_TYPES, artifact)
        # The real checkout root scan stays within the default traversal bounds.
        self.assertFalse(any("limit reached" in warning for warning in report["warnings"]), report["warnings"])
        presence = any(artifact["type"] != "launcher-metadata" for artifact in report["forge"]["artifacts"])
        self.assertEqual(report["both_present"], report["rm"]["count"] > 0 and presence)

    def test_real_build_runtime_mods_and_build_root(self) -> None:
        build = self.relink / "build"
        rmroot = build / "runtime_mods"
        if not build.is_dir() or not rmroot.is_dir():
            self.skipTest("real build/runtime_mods directory is missing (generated build tree not present)")
        report = coexist.scan(rmroot)
        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["roots"], [str(rmroot.resolve())])
        # The root itself is named runtime_mods, so it is always listed in rm.dirs.
        self.assertEqual(report["rm"]["dirs"], [str(rmroot.resolve())])
        prefix = str(rmroot.resolve()) + os.sep
        for mod in report["rm"]["mods"]:
            self.assertTrue(mod["path"].startswith(prefix), mod["path"])
        presence = any(artifact["type"] != "launcher-metadata" for artifact in report["forge"]["artifacts"])
        self.assertEqual(report["both_present"], report["rm"]["count"] > 0 and presence)

        # Scanning the dev game folder (build/) skips its huge data/ and cache/ children
        # and still reports the runtime_mods root; no traversal limit is hit.
        build_report = coexist.scan(build)
        self.assertIs(build_report["ok"], True)
        self.assertEqual(build_report["errors"], [])
        self.assertIn(str(rmroot.resolve()), build_report["rm"]["dirs"])
        self.assertFalse(
            any("limit reached" in warning for warning in build_report["warnings"]), build_report["warnings"]
        )
        for mod in build_report["rm"]["mods"]:
            normalized = mod["path"].replace(os.sep, "/")
            self.assertNotIn("/data/", normalized)
            self.assertNotIn("/cache/", normalized)
        for artifact in build_report["forge"]["artifacts"]:
            normalized = artifact["path"].replace(os.sep, "/")
            self.assertNotIn("/data/", normalized)
            self.assertNotIn("/cache/", normalized)

    def test_real_example_in_mixed_temp_game_dir(self) -> None:
        hello = self.examples / "hello-f1"
        native = self.examples / "native-hello"
        if not (hello / "mod.ini").is_file() or not (native / "mod.ini").is_file():
            self.skipTest("real hello-f1/native-hello examples are missing")
        game = self.tmp / "game"
        shutil.copytree(hello, game / "runtime_mods" / "hello-f1")
        shutil.copytree(native, game / "runtime_mods" / "native-hello")
        _write_bytes(game, "mods/ForgeBench/romfs/nativeNX/plugins/forgebench.nro", b"\x7fNRO0 fake")
        _write_bytes(game, "mods/nativeNX/plugins/loose.nro", b"\x7fNRO0 fake")
        _write(game, "recomplauncher.json", "{}\n")

        before = _snapshot(game)
        report = coexist.scan(game)
        after = _snapshot(game)
        self.assertEqual(before, after)
        self.assertEqual(report["roots"], [str(game.resolve())])
        self.assertEqual(report["rm"]["count"], 2)
        by_id = {mod["id"]: mod for mod in report["rm"]["mods"]}
        self.assertEqual(by_id["hello-f1"]["kind"], "lua")
        self.assertEqual(by_id["native-hello"]["kind"], "native")
        self.assertEqual(report["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
        self.assertEqual(report["forge"]["count"], 6)
        self.assertIs(report["both_present"], True)
        self.assertEqual(len(report["warnings"]), 4)
        self.assertIn("launcher metadata detected", report["warnings"][0])
        self.assertIn("both Runtime Mods (2) and Forge artifacts (5) detected", report["warnings"][1])
        self.assertIn("rmtool check/audit/deps", report["warnings"][3])
        text = coexist.format_text(report)
        self.assertIn("coexist: OK", text)
        self.assertIn("both_present: yes", text)
        self.assertIn(str(game.resolve()), text)


if __name__ == "__main__":
    unittest.main()
