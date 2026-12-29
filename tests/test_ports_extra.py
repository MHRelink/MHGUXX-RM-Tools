"""Tests for the hardened ``rmtool.ports`` helpers.

Covers ``doctor`` (required files vs optional toolchains/Relink header),
``check_json`` (structured ``registry.py check`` wrapper) and the ``build``,
``menu`` and ``map-port`` preflight/dry-run validation.  Everything runs
against fake Monster-Ports and Relink checkouts under ``$RMTOOL_TEST_TMP`` /
``$TMPDIR`` / ``.work/tmp``; no game data or network is required.  A few
end-to-end dry-run tests also exercise the local real checkouts when present
(and skip cleanly elsewhere).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rmtool import ports

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

#: Optional real checkouts for end-to-end dry-run checks (skipped when absent).
#: Override with RMTOOL_TEST_PORTS / RMTOOL_TEST_RELINK / RMTOOL_TEST_NDK.
_REAL_PORTS_CANDIDATES = [
    Path("/home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src"),
]
if os.environ.get("RMTOOL_TEST_PORTS"):
    _REAL_PORTS_CANDIDATES.insert(0, Path(os.environ["RMTOOL_TEST_PORTS"]))
_REAL_RELINK_CANDIDATES = [
    Path("/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink"),
    REPO.parent / "MHGUXX-Relink",
]
if os.environ.get("RMTOOL_TEST_RELINK"):
    _REAL_RELINK_CANDIDATES.insert(0, Path(os.environ["RMTOOL_TEST_RELINK"]))
_REAL_NDK_CANDIDATES = [Path("/opt/android-ndk")]
if os.environ.get("RMTOOL_TEST_NDK"):
    _REAL_NDK_CANDIDATES.insert(0, Path(os.environ["RMTOOL_TEST_NDK"]))


def _first_existing_dir(candidates: list[Path]) -> Path | None:
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def _first_real_ports_checkout() -> Path | None:
    for candidate in _REAL_PORTS_CANDIDATES:
        if all((candidate / "tools" / script).is_file() for script in ("registry.py", "build_menu.py", "map_port.py")):
            return candidate
    return None


#: Scripts written for a healthy fake checkout (all PORTS_SCRIPTS entries).
_TOOL_MARKERS = {
    "registry": "STUB_REGISTRY",
    "build-menu": "STUB_BUILD_MENU",
    "build-port": "STUB_BUILD_PORT",
    "map-port": "STUB_MAP_PORT",
    "quest": "STUB_QUEST",
    "fourth-gen": "STUB_FOURTH_GEN",
    "pub-quests": "STUB_PUB_QUESTS",
    "arc-tool": "STUB_ARC_TOOL",
    "texwrite": "STUB_TEXWRITE",
    "tower-icons": "STUB_TOWER_ICONS",
    "source-check": "STUB_SOURCE_CHECK",
}

_FAKE_REGISTRY = """\
import os
import sys

args = sys.argv[1:]
print("STUB_REGISTRY", *args, flush=True)
if args and args[0] == "check":
    if os.environ.get("STUB_REGISTRY_FAIL"):
        print("Registry error: demo: broken registry", file=sys.stderr, flush=True)
        sys.exit(int(os.environ.get("STUB_REGISTRY_RC") or "1"))
    if "--mods" in args:
        print("Checked local build: demo-mod", flush=True)
    print("OK: 2 modules, 3 active hunts", flush=True)
sys.exit(int(os.environ.get("STUB_REGISTRY_RC") or "0"))
"""

_FAKE_BUILD_PORT = """\
import os
import sys

print("STUB_BUILD_PORT", *sys.argv[1:], flush=True)
print("CWD=" + os.getcwd(), flush=True)
"""


def _codes(issues: list[dict[str, str]], severity: str | None = None) -> list[str]:
    return [issue["code"] for issue in issues if severity is None or issue["severity"] == severity]


def _snapshot(root: Path) -> list[str]:
    """Sorted relative paths of everything under ``root`` (for no-write asserts)."""
    return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


class PortsExtraTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-ports-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.ports = self.tmp / "MHGUXX-Monster-Ports"
        self.relink = self.tmp / "MHGUXX-Relink"
        self.sdk = self.tmp / "relink-runtime"
        self.assets_root = self.tmp / "assets-root"
        self.ndk = self.tmp / "android-ndk"
        self.cc = self.tmp / "fake-gcc"
        self.cc.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self._make_ports()
        self._make_relink()
        self.sdk.mkdir(parents=True)
        (self.sdk / "mod_native.h").write_text("/* fake mod_native.h */\n", encoding="utf-8")
        self.assets_root.mkdir()
        self._make_ndk(self.ndk)
        # Isolate discovery from the host environment (empty string is falsy).
        self._env = mock.patch.dict(
            os.environ,
            {
                "MHGUXX_MONSTER_PORTS": "",
                "MHGUXX_RELINK": "",
                "ANDROID_NDK_HOME": "",
                "ANDROID_NDK_ROOT": "",
                "ANDROID_NDK": "",
                "NDK_ROOT": "",
                "NDK_HOME": "",
                "ANDROID_HOME": "",
                "ANDROID_SDK_ROOT": "",
                "STUB_REGISTRY_FAIL": "",
                "STUB_REGISTRY_RC": "",
            },
        )
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)

    # ------------------------------------------------------------------ fixtures

    def _make_ports(self) -> None:
        tools = self.ports / "tools"
        tools.mkdir(parents=True)
        for name, script in ports.PORTS_SCRIPTS.items():
            if name == "registry":
                text = _FAKE_REGISTRY
            elif name == "build-port":
                text = _FAKE_BUILD_PORT
            else:
                marker = _TOOL_MARKERS[name]
                text = (
                    "import os\nimport sys\n\n"
                    f"print('{marker}', *sys.argv[1:], flush=True)\n"
                    "print('CWD=' + os.getcwd(), flush=True)\n"
                )
            (tools / script).write_text(text, encoding="utf-8")
        port = self.ports / "ports" / "pink-rathian"
        port.mkdir(parents=True)
        (port / "recipe.py").write_text('MOD = "pink-rathian"\nLIBRARY = "pink_rathian"\nVERSION = "0.2.0"\n', encoding="utf-8")
        (port / "port.json").write_text(
            json.dumps({"module": "pink-rathian", "name": "Pink Rathian", "state": "active"}),
            encoding="utf-8",
        )

    def _make_relink(self) -> None:
        sdk = self.relink / "sdk" / "runtime-mod"
        sdk.mkdir(parents=True)
        (sdk / "rmod_check.py").write_text("print('STUB_CHECK')\n", encoding="utf-8")
        runtime = self.relink / "runtime"
        runtime.mkdir()
        (runtime / "mod_native.h").write_text("/* fake mod_native.h */\n", encoding="utf-8")

    def _make_ndk(self, ndk: Path) -> None:
        ndk.mkdir(parents=True, exist_ok=True)
        host = {"win32": "windows-x86_64", "linux": "linux-x86_64", "darwin": "darwin-x86_64"}.get(sys.platform)
        if host is None:
            return
        bin_dir = ndk / "toolchains" / "llvm" / "prebuilt" / host / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        (bin_dir / ("clang.exe" if os.name == "nt" else "clang")).write_text("", encoding="utf-8")

    # ------------------------------------------------------------------ helpers

    def healthy_doctor(self, **kwargs: object) -> dict[str, object]:
        kwargs.setdefault("relink", str(self.relink))
        kwargs.setdefault("ndk", str(self.ndk))
        return ports.doctor(str(self.ports), **kwargs)

    def valid_build_args(self, out: Path | None = None) -> list[str]:
        target = out if out is not None else self.tmp / "dist" / "pink-rathian"
        return [
            "pink-rathian",
            "--root",
            str(self.assets_root),
            "--sdk",
            str(self.sdk),
            "--cc",
            str(self.cc),
            "--ndk",
            str(self.ndk),
            "--out",
            str(target),
        ]

    def valid_menu_args(self, out: Path | None = None) -> list[str]:
        target = out if out is not None else self.tmp / "dist" / "menu"
        return [
            "--sdk",
            str(self.sdk),
            "--cc",
            str(self.cc),
            "--ndk",
            str(self.ndk),
            "--out",
            str(target),
        ]

    def replace_flag(self, args: list[str], flag: str, value: str) -> list[str]:
        updated = list(args)
        updated[updated.index(flag) + 1] = value
        return updated

    def without_flag(self, args: list[str], flag: str) -> list[str]:
        index = args.index(flag)
        return args[:index] + args[index + 2:]

    def make_map_source(
        self,
        name: str = "demo-hunt",
        quest: int = 12000257,
        species: int = 257,
        *,
        content: object | None = None,
    ) -> Path:
        """Create a synthetic built ``runtime_mods/<name>`` source module.

        ``map_port.py`` reads ``mod.ini`` and ``content.json`` from ``--source``;
        a plain ``ports/<module>`` recipe directory (``port.json`` only) is NOT a
        valid source.  ``port.json`` is included here because a built/installed
        module commonly carries it, but the preflight (like ``map_port.py``)
        does not require it.
        """
        source = self.tmp / "runtime_mods" / name
        (source / "romfs" / "nativeNX" / "loc" / "arc" / "quest").mkdir(parents=True, exist_ok=True)
        (source / "mod.ini").write_text(f"[mod]\nid = {name}\ngame = 1.4.0\n", encoding="utf-8")
        if content is None:
            content = {
                "quests": [{"quest_id": quest, "required_species": species, "category": "hub"}],
                "monsters": [{"id": species}],
            }
        text = content if isinstance(content, str) else json.dumps(content)
        (source / "content.json").write_text(text, encoding="utf-8")
        (source / "port.json").write_text(
            json.dumps({"module": name, "species": species, "quests": [{"id": quest, "map": 17}]}),
            encoding="utf-8",
        )
        return source

    def make_template(self, name: str = "q0011210.arc", directory: Path | None = None) -> Path:
        """Create a dummy donor ARC file (the preflight only checks name/existence)."""
        folder = self.tmp if directory is None else directory
        folder.mkdir(parents=True, exist_ok=True)
        template = folder / name
        template.write_bytes(b"ARC\x00" + b"\x00" * 32)
        return template

    def valid_map_args(
        self,
        *,
        source: Path | None = None,
        template: Path | None = None,
        out: Path | None = None,
        quest: int = 12000257,
        species: int = 257,
        map_id: int = 23,
    ) -> list[str]:
        source_path = self.make_map_source() if source is None else source
        template_path = self.make_template() if template is None else template
        out_path = self.tmp / "dist" / "map-out" if out is None else out
        return [
            "--source",
            str(source_path),
            "--template",
            str(template_path),
            "--quest",
            str(quest),
            "--species",
            str(species),
            "--map",
            str(map_id),
            "--out",
            str(out_path),
        ]

    def real_ports_checkout(self) -> Path:
        checkout = _first_real_ports_checkout()
        if checkout is None:
            self.skipTest("real MHGUXX-Monster-Ports checkout not available")
        return checkout.resolve()

    def assert_cwd_line(self, stdout: str, expected: Path) -> None:
        lines = [line[4:] for line in stdout.splitlines() if line.startswith("CWD=")]
        self.assertTrue(lines, f"no CWD line in output: {stdout!r}")
        actual = os.path.normcase(str(Path(lines[-1]).resolve()))
        wanted = os.path.normcase(str(expected.resolve()))
        self.assertEqual(actual, wanted)

    # ================================================================== doctor

    def test_doctor_ok_report(self) -> None:
        report = self.healthy_doctor()
        self.assertEqual(report["tool"], "rmtool")
        self.assertEqual(report["command"], "ports")
        self.assertEqual(report["action"], "doctor")
        self.assertTrue(report["ok"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["missing"], [])
        self.assertNotIn("fatal", report)
        self.assertEqual(ports.doctor_exit_code(report), 0)

        checks = {check["name"]: check for check in report["checks"]}
        for name in (
            "tools/registry.py",
            "tools/build_port.py",
            "tools/build_menu.py",
            "tools/map_port.py",
            "ports/",
            "ports/*/port.json",
            "optional tools",
            "python",
            "git",
            "cc",
            "make",
            "ndk",
            "relink",
            "relink header",
        ):
            self.assertIn(name, checks, f"missing doctor check {name!r}")
            self.assertIn(checks[name]["status"], ("ok", "warn"), f"{name}: {checks[name]}")
            self.assertTrue(checks[name]["detail"])
        for name in (
            "tools/registry.py",
            "tools/build_port.py",
            "tools/build_menu.py",
            "tools/map_port.py",
            "ports/",
            "ports/*/port.json",
            "optional tools",
            "relink",
            "relink header",
        ):
            self.assertEqual(checks[name]["status"], "ok", f"{name}: {checks[name]}")
        if sys.platform in ("win32", "linux", "darwin"):
            self.assertEqual(checks["ndk"]["status"], "ok", checks["ndk"])
        self.assertIn("pink-rathian", checks["ports/*/port.json"]["detail"])
        self.assertEqual(checks["relink header"]["detail"], f"found: {self.relink.resolve() / 'runtime' / 'mod_native.h'}")

        # JSON contract: pure JSON round-trip (what `ports doctor --json` prints).
        self.assertEqual(json.loads(json.dumps(report)), report)

        text = ports.format_doctor(report)
        self.assertIn(f"Monster-Ports: {self.ports.resolve()}", text)
        self.assertIn("[OK  ] tools/registry.py: found: tools/registry.py", text)
        self.assertIn("[OK  ] relink header: found:", text)
        self.assertTrue(text.splitlines()[-1].startswith("ports doctor: OK"), text)
        self.assertNotIn("[MISS]", text)

    def test_doctor_json_contract(self) -> None:
        report = self.healthy_doctor()
        self.assertEqual(
            set(report),
            {"tool", "command", "action", "ok", "root", "checks", "missing", "warnings"},
        )
        for check in report["checks"]:
            self.assertEqual(set(check), {"name", "status", "detail"})
            self.assertIn(check["status"], ("ok", "warn", "missing"))
            self.assertIsInstance(check["detail"], str)
        self.assertEqual(json.loads(json.dumps(report, ensure_ascii=False)), report)

        # Missing required item: same schema, ok=false, exit 1.
        (self.ports / "tools" / "map_port.py").unlink()
        missing = self.healthy_doctor()
        self.assertEqual(
            set(missing),
            {"tool", "command", "action", "ok", "root", "checks", "missing", "warnings"},
        )
        self.assertFalse(missing["ok"])
        self.assertEqual(json.loads(json.dumps(missing, ensure_ascii=False)), missing)
        self.assertEqual(ports.doctor_exit_code(missing), 1)

        # Fatal (no checkout): documented fatal/error extras, exit 2.
        fatal = ports.doctor(str(self.tmp / "no-ports"))
        self.assertEqual(
            set(fatal),
            {"tool", "command", "action", "ok", "root", "checks", "missing", "warnings", "fatal", "error"},
        )
        self.assertEqual(json.loads(json.dumps(fatal, ensure_ascii=False)), fatal)
        self.assertEqual(ports.doctor_exit_code(fatal), 2)

    def test_doctor_optional_tool_missing_is_warning(self) -> None:
        (self.ports / "tools" / "quest.py").unlink()
        report = self.healthy_doctor()
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing"], [])
        self.assertIn("optional tools", report["warnings"])
        self.assertEqual(ports.doctor_exit_code(report), 0)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["optional tools"]["status"], "warn")
        self.assertIn("quest", checks["optional tools"]["detail"])
        text = ports.format_doctor(report)
        self.assertIn("[WARN] optional tools:", text)
        self.assertIn("ports doctor: OK (", text)

    def test_doctor_missing_required_tool_is_exit_1(self) -> None:
        (self.ports / "tools" / "build_port.py").unlink()
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["tools/build_port.py"])
        self.assertNotIn("tools/build_port.py", report["warnings"])
        self.assertEqual(ports.doctor_exit_code(report), 1)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["tools/build_port.py"]["status"], "missing")
        self.assertIn("tools/build_port.py", checks["tools/build_port.py"]["detail"])
        text = ports.format_doctor(report)
        self.assertIn("[MISS] tools/build_port.py:", text)
        self.assertIn("ports doctor: 1 missing required item(s)", text)

    def test_doctor_missing_ports_dir_is_exit_1(self) -> None:
        shutil.rmtree(self.ports / "ports")
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertIn("ports/", report["missing"])
        self.assertIn("ports/*/port.json", report["missing"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_missing_registry_data_is_exit_1(self) -> None:
        shutil.rmtree(self.ports / "ports" / "pink-rathian")  # ports/ stays, now empty
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["ports/*/port.json"])
        self.assertEqual(ports.doctor_exit_code(report), 1)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertIn("no ports/<module>/port.json", checks["ports/*/port.json"]["detail"])

    def test_doctor_module_dir_without_port_json_is_exit_1(self) -> None:
        (self.ports / "ports" / "empty-module").mkdir()
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["ports/*/port.json"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertIn("ports/empty-module/port.json", checks["ports/*/port.json"]["detail"])

    def test_doctor_invalid_port_json_is_exit_1(self) -> None:
        (self.ports / "ports" / "pink-rathian" / "port.json").write_text("{not json", encoding="utf-8")
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["ports/*/port.json"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertIn("invalid JSON", checks["ports/*/port.json"]["detail"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_missing_registry_marker_reports_missing_not_fatal(self) -> None:
        # _is_ports_root() needs tools/registry.py; doctor still inspects the dir
        # because it looks like a checkout (tools/ and ports/ exist).
        (self.ports / "tools" / "registry.py").unlink()
        report = self.healthy_doctor()
        self.assertNotIn("fatal", report)
        self.assertFalse(report["ok"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["missing"], ["tools/registry.py"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_missing_build_menu_marker_reports_missing_not_fatal(self) -> None:
        (self.ports / "tools" / "build_menu.py").unlink()
        report = self.healthy_doctor()
        self.assertNotIn("fatal", report)
        self.assertFalse(report["ok"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["missing"], ["tools/build_menu.py"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_fatal_missing_checkout(self) -> None:
        missing = self.tmp / "no-ports"
        report = ports.doctor(str(missing))
        self.assertTrue(report["ok"] is False)
        self.assertTrue(report["fatal"])
        self.assertIsNone(report["root"])
        self.assertEqual(report["checks"], [])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["warnings"], [])
        self.assertIn("Monster-Ports", report["error"])
        self.assertEqual(ports.doctor_exit_code(report), 2)
        self.assertEqual(json.loads(json.dumps(report)), report)
        text = ports.format_doctor(report)
        self.assertIn("Monster-Ports: (not found)", text)
        self.assertIn("ports doctor: FATAL:", text)

    def test_doctor_fatal_empty_directory(self) -> None:
        empty = self.tmp / "empty-dir"
        empty.mkdir()
        report = ports.doctor(str(empty))
        self.assertTrue(report["fatal"])
        self.assertFalse(report["ok"])
        self.assertIsNone(report["root"])
        self.assertEqual(ports.doctor_exit_code(report), 2)

    def test_doctor_cwd_discovery(self) -> None:
        nested = self.ports / "ports" / "pink-rathian"
        report = ports.doctor(cwd=str(nested), relink=str(self.relink), ndk=str(self.ndk))
        self.assertNotIn("fatal", report)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertTrue(report["ok"])

    def test_doctor_env_broken_checkout_reports_missing(self) -> None:
        # A broken checkout referenced through MHGUXX_MONSTER_PORTS is inspected
        # (exit 1, missing registry.py) rather than treated as no checkout.
        (self.ports / "tools" / "registry.py").unlink()
        with mock.patch.dict(os.environ, {"MHGUXX_MONSTER_PORTS": str(self.ports)}):
            report = ports.doctor(relink=str(self.relink), ndk=str(self.ndk))
        self.assertNotIn("fatal", report)
        self.assertFalse(report["ok"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["missing"], ["tools/registry.py"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_accepts_ports_repo_object(self) -> None:
        repo = ports.discover_ports(explicit=str(self.ports))
        report = ports.doctor(repo, relink=str(self.relink), ndk=str(self.ndk))
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertTrue(report["ok"])

    def test_doctor_relink_not_found_is_warning(self) -> None:
        report = self.healthy_doctor(relink=str(self.tmp / "no-relink"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing"], [])
        self.assertIn("relink", report["warnings"])
        self.assertIn("relink header", report["warnings"])
        self.assertEqual(ports.doctor_exit_code(report), 0)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["relink"]["status"], "warn")
        self.assertEqual(checks["relink header"]["status"], "warn")
        self.assertIn("optional", checks["relink"]["detail"])

    def test_doctor_relink_header_missing_is_warning(self) -> None:
        (self.relink / "runtime" / "mod_native.h").unlink()
        report = self.healthy_doctor()
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing"], [])
        self.assertIn("relink header", report["warnings"])
        self.assertNotIn("relink", report["warnings"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["relink"]["status"], "ok")
        self.assertEqual(checks["relink header"]["status"], "warn")
        self.assertIn("runtime/mod_native.h", checks["relink header"]["detail"])
        self.assertEqual(ports.doctor_exit_code(report), 0)

    def test_doctor_ndk_missing_is_warning(self) -> None:
        report = self.healthy_doctor(ndk=str(self.tmp / "no-ndk"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing"], [])
        self.assertIn("ndk", report["warnings"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["ndk"]["status"], "warn")
        self.assertIn("--ndk directory not found", checks["ndk"]["detail"])
        self.assertEqual(ports.doctor_exit_code(report), 0)

    def test_doctor_ndk_discovered_from_environment(self) -> None:
        with mock.patch.dict(os.environ, {"ANDROID_NDK_HOME": str(self.ndk)}):
            report = ports.doctor(str(self.ports), relink=str(self.relink))
        checks = {check["name"]: check for check in report["checks"]}
        self.assertTrue(report["ok"])
        if sys.platform in ("win32", "linux", "darwin"):
            self.assertEqual(checks["ndk"]["status"], "ok", checks["ndk"])
        self.assertIn(str(self.ndk.resolve()), checks["ndk"]["detail"])

    def test_doctor_no_writes(self) -> None:
        ports_before = _snapshot(self.ports)
        relink_before = _snapshot(self.relink)
        self.healthy_doctor()
        self.assertEqual(_snapshot(self.ports), ports_before)
        self.assertEqual(_snapshot(self.relink), relink_before)

    # ================================================================== check_json

    def test_check_json_success(self) -> None:
        report = ports.check_json(str(self.ports), ["--mods", "out/runtime_mods"])
        self.assertEqual(
            set(report),
            {"tool", "command", "action", "ok", "returncode", "root", "args", "stdout", "stderr", "summary"},
        )
        self.assertEqual(report["tool"], "rmtool")
        self.assertEqual(report["command"], "ports")
        self.assertEqual(report["action"], "check")
        self.assertTrue(report["ok"])
        self.assertEqual(report["returncode"], 0)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["args"], ["--mods", "out/runtime_mods"])
        self.assertIn("STUB_REGISTRY check --mods out/runtime_mods", report["stdout"])
        self.assertIn("Checked local build: demo-mod", report["stdout"])
        self.assertEqual(report["stderr"], "")
        self.assertEqual(report["summary"], {"modules": 2, "active_hunts": 3})
        self.assertNotIn("fatal", report)
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_check_json_args_passthrough_forms(self) -> None:
        report = ports.check_json(["--base", "origin/main", "--mods", "out/x"], explicit=str(self.ports))
        self.assertEqual(report["args"], ["--base", "origin/main", "--mods", "out/x"])
        self.assertIn("STUB_REGISTRY check --base origin/main --mods out/x", report["stdout"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["summary"], {"modules": 2, "active_hunts": 3})

        repo = ports.discover_ports(explicit=str(self.ports))
        report = ports.check_json(repo, ["--base", "main"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["args"], ["--base", "main"])
        self.assertIn("STUB_REGISTRY check --base main", report["stdout"])
        self.assertTrue(report["ok"])

    def test_check_json_failure(self) -> None:
        with mock.patch.dict(os.environ, {"STUB_REGISTRY_FAIL": "1"}):
            report = ports.check_json([], explicit=str(self.ports))
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 1)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["args"], [])
        self.assertIn("STUB_REGISTRY check", report["stdout"])
        self.assertIn("Registry error: demo: broken registry", report["stderr"])
        self.assertIsNone(report["summary"])
        self.assertNotIn("fatal", report)
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_check_json_custom_exit_code_preserved(self) -> None:
        with mock.patch.dict(os.environ, {"STUB_REGISTRY_RC": "3"}):
            report = ports.check_json(["--mods", "out/x"], explicit=str(self.ports))
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 3)

    def test_check_json_missing_checkout_is_fatal_exit_2(self) -> None:
        report = ports.check_json(["--mods", "out/x"], explicit=str(self.tmp / "no-ports"))
        self.assertEqual(
            set(report),
            {"tool", "command", "action", "ok", "returncode", "root", "args", "stdout", "stderr", "summary", "fatal", "error"},
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 2)
        self.assertIsNone(report["root"])
        self.assertEqual(report["args"], ["--mods", "out/x"])
        self.assertEqual(report["stdout"], "")
        self.assertIn("Monster-Ports", report["stderr"])
        self.assertIsNone(report["summary"])
        self.assertTrue(report["fatal"])
        self.assertIn("Monster-Ports", report["error"])
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_check_json_missing_registry_tool_is_exit_2(self) -> None:
        (self.ports / "tools" / "registry.py").unlink()
        repo = ports.PortsRepo(self.ports)
        report = ports.check_json(repo, ["--base", "main"])
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 2)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["args"], ["--base", "main"])
        self.assertTrue(report["fatal"])
        self.assertIn("registry", report["error"])

    def test_check_json_cwd_discovery(self) -> None:
        nested = self.ports / "ports" / "pink-rathian"
        report = ports.check_json([], cwd=str(nested))
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertIn("STUB_REGISTRY check", report["stdout"])

    def test_check_json_registry_trailer_format(self) -> None:
        # check_json relies on the "OK: N modules, M active hunts" trailer; the
        # fake registry prints the same shape as the real tools/registry.py.
        report = ports.check_json(["--mods", "out/runtime_mods"], explicit=str(self.ports))
        lines = [line for line in report["stdout"].splitlines() if line.strip()]
        self.assertEqual(lines[-1], "OK: 2 modules, 3 active hunts")

    def test_check_json_no_writes(self) -> None:
        before = _snapshot(self.ports)
        ports.check_json([], explicit=str(self.ports))
        self.assertEqual(_snapshot(self.ports), before)

    # ================================================================== build preflight

    def test_preflight_valid_full_args(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        args = self.valid_build_args()
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(issues, [])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        self.assertFalse(out.exists())

        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("dry-run: ports build", text)
        self.assertIn(f"Monster-Ports: {self.ports.resolve()}", text)
        self.assertIn("target: pink-rathian", text)
        self.assertIn("issues: none", text)
        self.assertIn("validation: OK", text)
        self.assertNotIn("errors:", text)
        self.assertNotIn("warnings:", text)
        self.assertIn("would run", text)
        self.assertIn("build_port.py", text)
        self.assertIn("pink-rathian", text)
        self.assertIn("--out", text)
        self.assertIn(str(out), text)
        self.assertNotIn("--dry-run", text)
        self.assertFalse(out.exists(), "dry-run must not create --out or its parent")
        self.assertFalse(out.parent.exists(), "dry-run must not create --out parent")

    def test_preflight_valid_equals_form_and_reordered_module(self) -> None:
        out = self.tmp / "dist" / "eq"
        args = [
            f"--sdk={self.sdk}",
            "--root",
            str(self.assets_root),
            f"--cc={self.cc}",
            f"--ndk={self.ndk}",
            f"--out={out}",
            "pink-rathian",
        ]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(issues, [])
        self.assertFalse(out.exists())

    def test_preflight_valid_stray_dry_run_token_ignored(self) -> None:
        args = [*self.valid_build_args(), "--dry-run"]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(issues, [])
        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("validation: OK", text)
        self.assertIn("would run", text)
        self.assertNotIn("--dry-run", text)

    def test_preflight_relative_paths_resolve_against_ports_root(self) -> None:
        # build_port.py runs with cwd=<ports root>, so relative --sdk/--root/
        # --ndk/--out are relative to the checkout, not to rmtool's cwd.
        (self.ports / "sdk").mkdir()
        (self.ports / "sdk" / "mod_native.h").write_text("/* fake */\n", encoding="utf-8")
        (self.ports / "assets").mkdir()
        (self.ports / "ndk").mkdir()
        args = [
            "pink-rathian",
            "--root",
            "assets",
            "--sdk",
            "sdk",
            "--cc",
            str(self.cc),
            "--ndk",
            "ndk",
            "--out",
            "rel-out",
        ]
        self.assertEqual(ports.preflight_build(self.ports, args), [])
        (self.ports / "rel-out").mkdir()
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("rel-out", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_missing_out_is_error(self) -> None:
        args = [
            "pink-rathian",
            "--root",
            str(self.assets_root),
            "--sdk",
            str(self.sdk),
            "--cc",
            str(self.cc),
            "--ndk",
            str(self.ndk),
        ]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["missing-out"])
        self.assertEqual(set(issues[0]), {"severity", "code", "message"})
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("errors:", text)
        self.assertIn("[ERROR] missing-out:", text)
        self.assertIn("--out", text)
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertNotIn("would run", text)

    def test_preflight_empty_out_is_error(self) -> None:
        issues = ports.preflight_build(self.ports, ["pink-rathian", "--out="])
        errors = [issue for issue in issues if issue["severity"] == "error"]
        self.assertEqual([issue["code"] for issue in errors], ["missing-out"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_out_exists_is_error(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        out.mkdir(parents=True)
        issues = ports.preflight_build(self.ports, self.valid_build_args(out=out))
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("--out already exists", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_out_existing_file_is_error(self) -> None:
        out = self.tmp / "dist" / "existing-file"
        out.parent.mkdir(parents=True)
        out.write_text("x", encoding="utf-8")
        issues = ports.preflight_build(self.ports, self.valid_build_args(out=out))
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_out_parent_is_file_is_error(self) -> None:
        blocker = self.tmp / "blocker"
        blocker.write_text("not a dir", encoding="utf-8")
        issues = ports.preflight_build(self.ports, self.valid_build_args(out=blocker / "pink-rathian"))
        self.assertEqual(_codes(issues, "error"), ["out-parent-not-directory"])
        self.assertIn("not a directory", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_invalid_module_is_error(self) -> None:
        out = self.tmp / "dist" / "bad"
        issues = ports.preflight_build(self.ports, ["nope", *self.valid_build_args(out=out)[1:]])
        self.assertEqual(_codes(issues, "error"), ["module-not-found"])
        self.assertIn("nope", issues[0]["message"])
        self.assertIn("ports/nope/recipe.py", issues[0]["message"])
        self.assertIn("pink-rathian", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_build_plan(self.ports, ["nope", *self.valid_build_args(out=out)[1:]])
        self.assertIn("validation: FAILED", text)
        self.assertIn("module-not-found", text)
        self.assertNotIn("would run", text)

    def test_preflight_module_without_recipe_is_error(self) -> None:
        # Registry-only entries (port.json but no recipe.py) cannot be built.
        only = self.ports / "ports" / "registry-only"
        only.mkdir()
        (only / "port.json").write_text(json.dumps({"module": "registry-only"}), encoding="utf-8")
        issues = ports.preflight_build(self.ports, ["registry-only", "--out", str(self.tmp / "dist" / "x")])
        self.assertEqual(_codes(issues, "error"), ["module-not-found"])
        self.assertIn("available: pink-rathian", issues[0]["message"])

    def test_preflight_invalid_module_name_is_error(self) -> None:
        for module in ("../pink-rathian", "ports/pink-rathian", ".", ".."):
            with self.subTest(module=module):
                issues = ports.preflight_build(self.ports, [module, "--out", str(self.tmp / "dist" / "x")])
                self.assertIn("invalid-module", _codes(issues, "error"))
                self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_bad_sdk_is_error(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        base = self.valid_build_args(out=out)
        sdk_index = base.index("--sdk") + 1

        empty_sdk = self.tmp / "empty-sdk"
        empty_sdk.mkdir()
        args = list(base)
        args[sdk_index] = str(empty_sdk)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["sdk-missing-header"])
        self.assertIn("mod_native.h", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        missing_sdk = self.tmp / "no-such-sdk"
        args = list(base)
        args[sdk_index] = str(missing_sdk)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["sdk-not-found"])
        self.assertIn("--sdk directory not found", issues[0]["message"])

        file_sdk = self.tmp / "sdk-file"
        file_sdk.write_text("x", encoding="utf-8")
        args = list(base)
        args[sdk_index] = str(file_sdk)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["sdk-not-found"])

    def test_preflight_bad_root_is_error(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        base = self.valid_build_args(out=out)
        root_index = base.index("--root") + 1
        args = list(base)
        args[root_index] = str(self.tmp / "no-such-root")
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["root-not-found"])
        self.assertIn("--root directory not found", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        file_root = self.tmp / "root-file"
        file_root.write_text("x", encoding="utf-8")
        args = list(base)
        args[root_index] = str(file_root)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["root-not-found"])

    def test_preflight_bad_ndk_is_error(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        base = self.valid_build_args(out=out)
        ndk_index = base.index("--ndk") + 1
        args = list(base)
        args[ndk_index] = str(self.tmp / "no-such-ndk")
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["ndk-not-found"])
        self.assertIn("--ndk directory not found", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        file_ndk = self.tmp / "ndk-file"
        file_ndk.write_text("x", encoding="utf-8")
        args = list(base)
        args[ndk_index] = str(file_ndk)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["ndk-not-found"])

    def test_preflight_unknown_and_malformed_args_are_errors(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        cases = [
            ("unknown option", ["pink-rathian", "--out", str(out), "--bogus"], "unknown-argument"),
            ("short option", ["pink-rathian", "--out", str(out), "-x"], "unknown-argument"),
            ("missing value", ["pink-rathian", "--out"], "missing-value"),
            ("missing module", ["--out", str(out)], "missing-module"),
            ("extra positional", ["pink-rathian", "extra", "--out", str(out)], "unexpected-argument"),
        ]
        for label, args, code in cases:
            with self.subTest(case=label):
                issues = ports.preflight_build(self.ports, args)
                self.assertIn(code, _codes(issues, "error"), issues)
                self.assertEqual(ports.preflight_exit_code(issues), 2)
                text = ports.format_build_plan(self.ports, args, issues)
                self.assertIn("validation: FAILED", text)
                self.assertNotIn("would run", text)

    def test_preflight_missing_optional_flags_warn_only(self) -> None:
        # Only MODULE + --out are hard requirements; the task contract validates
        # --sdk/--ndk/--root "when provided", so omitted real-build flags warn.
        out = self.tmp / "dist" / "minimal"
        args = ["pink-rathian", "--out", str(out)]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(
            _codes(issues, "warning"),
            ["missing-sdk", "missing-root", "missing-ndk", "missing-cc"],
        )
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("warnings:", text)
        self.assertIn("[WARN] missing-sdk:", text)
        self.assertIn("validation: OK (4 warning(s))", text)
        self.assertIn("would run", text)
        self.assertFalse(out.exists())

    def test_preflight_partial_optional_flags(self) -> None:
        out = self.tmp / "dist" / "partial"
        args = [
            "pink-rathian",
            "--root",
            str(self.assets_root),
            "--sdk",
            str(self.sdk),
            "--cc",
            str(self.cc),
            "--out",
            str(out),
        ]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(_codes(issues, "warning"), ["missing-ndk"])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("validation: OK (1 warning(s))", text)

    def test_preflight_missing_port_json_is_warning(self) -> None:
        (self.ports / "ports" / "pink-rathian" / "port.json").unlink()
        issues = ports.preflight_build(self.ports, self.valid_build_args())
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(_codes(issues, "warning"), ["module-not-registered"])
        self.assertIn("port.json", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 0)

    def test_preflight_unresolvable_cc_is_warning(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        base = self.valid_build_args(out=out)
        cc_index = base.index("--cc") + 1
        # Bare PATH command not present here: a warning, never a hard error.
        args = list(base)
        args[cc_index] = "definitely-no-such-compiler-xyz"
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(_codes(issues, "warning"), ["cc-not-found"])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        # Path-like --cc that does not exist: also only a warning.
        args = list(base)
        args[cc_index] = str(self.tmp / "no-such-cc")
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(_codes(issues, "warning"), ["cc-not-found"])
        self.assertEqual(ports.preflight_exit_code(issues), 0)

    def test_preflight_missing_build_runner_is_error(self) -> None:
        bare = self.tmp / "bare-root"
        (bare / "ports" / "pink-rathian").mkdir(parents=True)
        (bare / "ports" / "pink-rathian" / "recipe.py").write_text("MOD = 'pink-rathian'\n", encoding="utf-8")
        (bare / "ports" / "pink-rathian" / "port.json").write_text("{}", encoding="utf-8")
        out = self.tmp / "dist" / "bare"
        issues = ports.preflight_build(str(bare), ["pink-rathian", "--out", str(out)])
        self.assertIn("build-port-missing", _codes(issues, "error"))
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_build_plan(str(bare), ["pink-rathian", "--out", str(out)], issues)
        self.assertIn("tools/build_port.py", text)
        self.assertIn("validation: FAILED", text)

    def test_preflight_missing_checkout_is_error(self) -> None:
        out = self.tmp / "dist" / "pink"
        missing = self.tmp / "no-ports"
        args = ["pink-rathian", "--out", str(out)]
        issues = ports.preflight_build(str(missing), args)
        self.assertEqual(_codes(issues, "error"), ["ports-not-found"])
        self.assertIn("Monster-Ports", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_build_plan(str(missing), args, issues)
        self.assertIn("Monster-Ports: (not found)", text)
        self.assertIn("ports-not-found", text)
        self.assertNotIn("would run", text)

        # None + explicit= performs strict discovery like --ports.
        issues = ports.preflight_build(None, args, explicit=str(missing))
        self.assertEqual(_codes(issues, "error"), ["ports-not-found"])
        self.assertIn("Monster-Ports", issues[0]["message"])

    def test_preflight_and_format_no_writes(self) -> None:
        before = _snapshot(self.ports)
        out = self.tmp / "dist" / "pink-rathian"
        args = self.valid_build_args(out=out)
        issues = ports.preflight_build(self.ports, args)
        ports.format_build_plan(self.ports, args, issues)
        self.assertEqual(_snapshot(self.ports), before)
        self.assertFalse(out.exists())
        self.assertFalse(out.parent.exists())

    def test_existing_build_passthrough_unchanged(self) -> None:
        repo = ports.discover_ports(explicit=str(self.ports))
        proc = repo.run_tool("build-port", ["pink-rathian", "--out", "/abs/out"], capture=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_BUILD_PORT pink-rathian --out /abs/out", proc.stdout)
        self.assert_cwd_line(proc.stdout, self.ports)
        builtin = repo.run_tool("registry", ["check", "--mods", "out/runtime_mods"], capture=True)
        self.assertEqual(builtin.returncode, 0)
        self.assertIn("STUB_REGISTRY check --mods out/runtime_mods", builtin.stdout)

    # ================================================================== menu preflight

    def test_preflight_menu_valid_full_args(self) -> None:
        out = self.tmp / "dist" / "menu"
        args = self.valid_menu_args(out=out)
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(issues, [])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        self.assertFalse(out.exists())

        text = ports.format_menu_plan(self.ports, args, issues)
        root = self.ports.resolve()
        self.assertIn("dry-run: ports menu (validation only; nothing written)", text)
        self.assertIn(f"Monster-Ports: {root}", text)
        self.assertIn(f"cwd: {root}", text)
        self.assertIn("target: runtime_mods/hunt-collections", text)
        self.assertIn("issues: none", text)
        self.assertIn("validation: OK", text)
        self.assertNotIn("errors:", text)
        self.assertNotIn("warnings:", text)
        self.assertNotIn("STUB_", text)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(root / "tools" / "build_menu.py"), *args])
        self.assertIn(f"would run (cwd {root}): {expected}", text)
        self.assertNotIn("--dry-run", text)
        self.assertFalse(out.exists(), "dry-run must not create --out")
        self.assertFalse(out.parent.exists(), "dry-run must not create --out parent")

    def test_preflight_menu_valid_equals_form_and_reordered(self) -> None:
        out = self.tmp / "dist" / "eq-menu"
        args = [f"--out={out}", f"--ndk={self.ndk}", f"--sdk={self.sdk}", f"--cc={self.cc}"]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(issues, [])
        self.assertFalse(out.exists())
        text = ports.format_menu_plan(self.ports, args)
        self.assertIn("validation: OK", text)
        self.assertIn("would run", text)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(self.ports.resolve() / "tools" / "build_menu.py"), *args])
        self.assertIn(expected, text)

    def test_preflight_menu_valid_stray_dry_run_token_ignored(self) -> None:
        out = self.tmp / "dist" / "menu-dry"
        args = [*self.valid_menu_args(out=out), "--dry-run"]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(issues, [])
        text = ports.format_menu_plan(self.ports, args, issues)
        self.assertIn("validation: OK", text)
        self.assertIn("would run", text)
        self.assertNotIn("--dry-run", text)
        # A leading stray --dry-run token is ignored as well.
        issues = ports.preflight_menu(self.ports, ["--dry-run", *self.valid_menu_args(out=out)])
        self.assertEqual(issues, [])
        self.assertFalse(out.exists())

    def test_preflight_menu_relative_paths_resolve_against_root(self) -> None:
        # build_menu.py runs with cwd=<ports root>, so relative paths resolve there.
        (self.ports / "rel-sdk").mkdir()
        (self.ports / "rel-sdk" / "mod_native.h").write_text("/* fake */\n", encoding="utf-8")
        (self.ports / "rel-ndk").mkdir()
        notes = self.ports / "rel-notes" / "INSTALL.md"
        notes.parent.mkdir()
        notes.write_text("# install\n", encoding="utf-8")
        args = [
            "--sdk",
            "rel-sdk",
            "--cc",
            str(self.cc),
            "--ndk",
            "rel-ndk",
            "--out",
            "rel-menu-out",
            "--zip",
            "rel-menu.zip",
            "--notes",
            "rel-notes/INSTALL.md",
        ]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(issues, [])
        root = self.ports.resolve()
        text = ports.format_menu_plan(self.ports, args, issues)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(root / "tools" / "build_menu.py"), *args])
        self.assertIn(f"would run (cwd {root}): {expected}", text)

        # Existing relative --out/--zip and empty relative --notes are found under the checkout root.
        (self.ports / "rel-menu-out").mkdir()
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("rel-menu-out", issues[0]["message"])
        (self.ports / "rel-menu-out").rmdir()

        (self.ports / "rel-menu.zip").write_bytes(b"PK")
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["zip-exists"])
        self.assertIn("rel-menu.zip", issues[0]["message"])
        (self.ports / "rel-menu.zip").unlink()

        notes.write_text("", encoding="utf-8")
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["notes-empty"])
        self.assertIn("rel-notes/INSTALL.md", issues[0]["message"])
        self.assertFalse((self.ports / "rel-menu-out").exists())
        self.assertFalse((self.ports / "rel-menu.zip").exists())

    def test_preflight_menu_missing_required_args(self) -> None:
        issues = ports.preflight_menu(self.ports, [])
        self.assertEqual(_codes(issues, "error"), ["missing-sdk", "missing-cc", "missing-ndk", "missing-out"])
        self.assertEqual(_codes(issues, "warning"), [])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_menu_plan(self.ports, [])
        self.assertIn("errors:", text)
        self.assertIn("[ERROR] missing-sdk:", text)
        self.assertIn("validation: FAILED (4 error(s))", text)
        self.assertNotIn("would run", text)

        out = self.tmp / "dist" / "menu-min"
        base = self.valid_menu_args(out=out)
        for flag, code in (
            ("--sdk", "missing-sdk"),
            ("--cc", "missing-cc"),
            ("--ndk", "missing-ndk"),
            ("--out", "missing-out"),
        ):
            with self.subTest(missing=flag):
                issues = ports.preflight_menu(self.ports, self.without_flag(base, flag))
                self.assertEqual(_codes(issues, "error"), [code], issues)
                self.assertEqual(_codes(issues, "warning"), [])
                self.assertEqual(ports.preflight_exit_code(issues), 2)

        for flag, code in (
            ("--sdk", "sdk-not-found"),
            ("--ndk", "ndk-not-found"),
            ("--out", "missing-out"),
            ("--cc", "cc-not-found"),
        ):
            with self.subTest(empty=flag):
                issues = ports.preflight_menu(self.ports, self.replace_flag(base, flag, ""))
                if code == "cc-not-found":
                    self.assertEqual(_codes(issues, "error"), [])
                    self.assertEqual(_codes(issues, "warning"), [code])
                    self.assertEqual(ports.preflight_exit_code(issues), 0)
                else:
                    self.assertEqual(_codes(issues, "error"), [code], issues)
                    self.assertEqual(ports.preflight_exit_code(issues), 2)

        # --flag= empty forms behave like an empty argument.
        issues = ports.preflight_menu(self.ports, ["--sdk=", "--cc=", "--ndk=", "--out="])
        self.assertEqual(_codes(issues, "error"), ["sdk-not-found", "ndk-not-found", "missing-out"])
        self.assertEqual(_codes(issues, "warning"), ["cc-not-found"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_menu_bad_sdk_is_error(self) -> None:
        out = self.tmp / "dist" / "bad-sdk"
        base = self.valid_menu_args(out=out)

        empty_sdk = self.tmp / "empty-sdk"
        empty_sdk.mkdir()
        issues = ports.preflight_menu(self.ports, self.replace_flag(base, "--sdk", str(empty_sdk)))
        self.assertEqual(_codes(issues, "error"), ["sdk-missing-header"])
        self.assertIn("mod_native.h", issues[0]["message"])
        self.assertIn(str(empty_sdk), issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        missing_sdk = self.tmp / "no-such-sdk"
        issues = ports.preflight_menu(self.ports, self.replace_flag(base, "--sdk", str(missing_sdk)))
        self.assertEqual(_codes(issues, "error"), ["sdk-not-found"])
        self.assertIn("--sdk directory not found", issues[0]["message"])
        self.assertIn(str(missing_sdk), issues[0]["message"])

        file_sdk = self.tmp / "sdk-file"
        file_sdk.write_text("x", encoding="utf-8")
        issues = ports.preflight_menu(self.ports, self.replace_flag(base, "--sdk", str(file_sdk)))
        self.assertEqual(_codes(issues, "error"), ["sdk-not-found"])

    def test_preflight_menu_bad_ndk_is_directory_only(self) -> None:
        out = self.tmp / "dist" / "bad-ndk"
        base = self.valid_menu_args(out=out)

        missing_ndk = self.tmp / "no-such-ndk"
        issues = ports.preflight_menu(self.ports, self.replace_flag(base, "--ndk", str(missing_ndk)))
        self.assertEqual(_codes(issues, "error"), ["ndk-not-found"])
        self.assertIn("--ndk directory not found", issues[0]["message"])

        file_ndk = self.tmp / "ndk-file"
        file_ndk.write_text("x", encoding="utf-8")
        issues = ports.preflight_menu(self.ports, self.replace_flag(base, "--ndk", str(file_ndk)))
        self.assertEqual(_codes(issues, "error"), ["ndk-not-found"])

        # Preflight only checks that --ndk is a directory (like preflight_build);
        # build_menu.py additionally requires the host LLVM clang inside it.
        bare_ndk = self.tmp / "bare-ndk"
        bare_ndk.mkdir()
        issues = ports.preflight_menu(self.ports, self.replace_flag(base, "--ndk", str(bare_ndk)))
        self.assertEqual(issues, [])
        self.assertEqual(ports.preflight_exit_code(issues), 0)

    def test_preflight_menu_bad_cc_is_warning_only(self) -> None:
        out = self.tmp / "dist" / "cc-warn"
        base = self.valid_menu_args(out=out)
        for label, cc_value in (
            ("bare command", "definitely-no-such-compiler-xyz"),
            ("path-like", str(self.tmp / "no-such-cc")),
            ("empty", ""),
        ):
            with self.subTest(cc=label):
                args = self.replace_flag(base, "--cc", cc_value)
                issues = ports.preflight_menu(self.ports, args)
                self.assertEqual(_codes(issues, "error"), [])
                self.assertEqual(_codes(issues, "warning"), ["cc-not-found"])
                self.assertEqual(ports.preflight_exit_code(issues), 0)
                self.assertFalse(out.exists())

        args = self.replace_flag(base, "--cc", "")
        issues = ports.preflight_menu(self.ports, args)
        text = ports.format_menu_plan(self.ports, args, issues)
        self.assertIn("warnings:", text)
        self.assertIn("[WARN] cc-not-found:", text)
        self.assertIn("validation: OK (1 warning(s))", text)
        self.assertIn("would run", text)

        # A bare compiler name that resolves on PATH here is accepted without warnings.
        found = shutil.which("python3") or shutil.which("python")
        if found:
            args = self.replace_flag(base, "--cc", Path(found).name)
            self.assertEqual(ports.preflight_menu(self.ports, args), [])

    def test_preflight_menu_out_must_not_exist(self) -> None:
        out_dir = self.tmp / "dist" / "exists-dir"
        out_dir.mkdir(parents=True)
        issues = ports.preflight_menu(self.ports, self.valid_menu_args(out=out_dir))
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("--out already exists", issues[0]["message"])
        self.assertIn("build_menu.py", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        out_file = self.tmp / "dist" / "exists-file"
        out_file.write_text("x", encoding="utf-8")
        issues = ports.preflight_menu(self.ports, self.valid_menu_args(out=out_file))
        self.assertEqual(_codes(issues, "error"), ["out-exists"])

        blocker = self.tmp / "blocker"
        blocker.write_text("not a dir", encoding="utf-8")
        issues = ports.preflight_menu(self.ports, self.valid_menu_args(out=blocker / "menu"))
        self.assertEqual(_codes(issues, "error"), ["out-parent-not-directory"])
        self.assertIn("not a directory", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        text = ports.format_menu_plan(self.ports, self.valid_menu_args(out=out_dir))
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertIn("[ERROR] out-exists:", text)
        self.assertNotIn("would run", text)

    def test_preflight_menu_zip_and_notes_must_be_paired(self) -> None:
        out = self.tmp / "dist" / "zip-menu"
        zip_path = self.tmp / "zip-dist" / "menu.zip"
        notes = self.tmp / "notes" / "INSTALL.md"
        notes.parent.mkdir()
        notes.write_text("# Install\n", encoding="utf-8")
        base = self.valid_menu_args(out=out)

        # --zip without --notes: error, no would-run command.
        args = [*base, "--zip", str(zip_path)]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["missing-notes"])
        self.assertIn("--notes", issues[0]["message"])
        self.assertIn("together", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_menu_plan(self.ports, args, issues)
        self.assertIn("[ERROR] missing-notes:", text)
        self.assertNotIn("would run", text)

        # --notes without --zip: error.
        args = [*base, "--notes", str(notes)]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["missing-zip"])
        self.assertIn("--zip", issues[0]["message"])
        self.assertIn("together", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_menu_plan(self.ports, args, issues)
        self.assertIn("[ERROR] missing-zip:", text)
        self.assertNotIn("would run", text)

        # Both together: valid, and nothing is created.
        args = [*base, "--zip", str(zip_path), "--notes", str(notes)]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(issues, [])
        text = ports.format_menu_plan(self.ports, args, issues)
        expected = subprocess.list2cmdline(
            [sys.executable, "-B", str(self.ports.resolve() / "tools" / "build_menu.py"), *args]
        )
        self.assertIn(f"would run (cwd {self.ports.resolve()}): {expected}", text)
        self.assertIn("validation: OK", text)
        self.assertFalse(out.exists())
        self.assertFalse(zip_path.exists())
        self.assertFalse(zip_path.parent.exists())

        # Uppercase .MD notes are accepted (suffix.lower()).
        upper_notes = self.tmp / "notes" / "NOTES.MD"
        upper_notes.write_text("# Install\n", encoding="utf-8")
        args = [*base, "--zip", str(zip_path), "--notes", str(upper_notes)]
        self.assertEqual(ports.preflight_menu(self.ports, args), [])

    def test_preflight_menu_zip_validation(self) -> None:
        notes = self.tmp / "zip-notes" / "INSTALL.md"
        notes.parent.mkdir()
        notes.write_text("# install\n", encoding="utf-8")
        out = self.tmp / "dist" / "zip-val"
        base = self.valid_menu_args(out=out)

        existing = self.tmp / "dist" / "existing.zip"
        existing.parent.mkdir(parents=True, exist_ok=True)
        existing.write_bytes(b"PK")
        issues = ports.preflight_menu(self.ports, [*base, "--zip", str(existing), "--notes", str(notes)])
        self.assertEqual(_codes(issues, "error"), ["zip-exists"])
        self.assertIn("--zip already exists", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        existing_dir = self.tmp / "existing-dir.zip"
        existing_dir.mkdir()
        issues = ports.preflight_menu(self.ports, [*base, "--zip", str(existing_dir), "--notes", str(notes)])
        self.assertEqual(_codes(issues, "error"), ["zip-exists"])

        blocker = self.tmp / "zip-blocker"
        blocker.write_text("x", encoding="utf-8")
        issues = ports.preflight_menu(self.ports, [*base, "--zip", str(blocker / "menu.zip"), "--notes", str(notes)])
        self.assertEqual(_codes(issues, "error"), ["zip-parent-not-directory"])
        self.assertIn("not a directory", issues[0]["message"])

        tar_path = self.tmp / "bundle.tar"
        issues = ports.preflight_menu(self.ports, [*base, "--zip", str(tar_path), "--notes", str(notes)])
        self.assertEqual(_codes(issues, "error"), ["zip-extension"])
        self.assertIn(".zip", issues[0]["message"])

        upper = self.tmp / "bundle.ZIP"
        self.assertEqual(ports.preflight_menu(self.ports, [*base, "--zip", str(upper), "--notes", str(notes)]), [])

        # --zip must be distinct from --out.
        same = self.tmp / "same.zip"
        args = [*self.valid_menu_args(out=same), "--zip", str(same), "--notes", str(notes)]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["zip-not-distinct"])
        self.assertIn("distinct", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        # Equivalent paths spelled with ".." are still the same file.
        (self.tmp / "sub").mkdir()
        awkward = self.tmp / "sub" / ".." / "same.zip"
        args = [*self.valid_menu_args(out=same), "--zip", str(awkward), "--notes", str(notes)]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["zip-not-distinct"])
        self.assertFalse(same.exists())

    def test_preflight_menu_notes_validation(self) -> None:
        notes_dir = self.tmp / "notes-val"
        notes_dir.mkdir()
        zip_path = self.tmp / "zip-val" / "menu.zip"
        out = self.tmp / "dist" / "notes-out"
        base = self.valid_menu_args(out=out)

        def check(
            name: str,
            expected: list[str],
            *,
            data: str | None = None,
            raw: bytes | None = None,
            directory: bool = False,
        ):
            notes = notes_dir / name
            if directory:
                notes.mkdir(parents=True, exist_ok=True)
            elif raw is not None:
                notes.write_bytes(raw)
            elif data is not None:
                notes.write_text(data, encoding="utf-8")
            args = [*base, "--zip", str(zip_path), "--notes", str(notes)]
            issues = ports.preflight_menu(self.ports, args)
            self.assertEqual(_codes(issues, "error"), expected, (name, issues))
            self.assertEqual(ports.preflight_exit_code(issues), 2 if expected else 0)
            return issues, args

        check("missing.md", ["notes-not-found"])
        check("missing.txt", ["notes-not-found"])
        check("notes-dir.md", ["notes-not-found"], directory=True)
        issues, _ = check("notes.pdf", ["notes-extension"], data="%PDF")
        self.assertIn(".txt or .md", issues[0]["message"])
        check("empty.md", ["notes-empty"], data="")
        check("blank.md", ["notes-empty"], data=" \n\t\n")
        check("nul.md", ["notes-empty"], data="a\0b")
        check("bad-utf8.txt", ["notes-invalid"], raw=b"\xff\xfe\xfd")
        check("bom.md", [], raw="\ufeff# Install\n".encode("utf-8"))
        check("upper.TXT", [], data="# install\n")
        self.assertFalse(out.exists())
        self.assertFalse(zip_path.exists())
        self.assertFalse(zip_path.parent.exists())

    def test_preflight_menu_unknown_and_malformed_args(self) -> None:
        out = self.tmp / "dist" / "malformed-menu"
        base = self.valid_menu_args(out=out)
        zip_path = self.tmp / "malformed.zip"
        cases = [
            ("unknown long option", [*base, "--bogus"], ["unknown-argument"]),
            ("unknown short option", [*base, "-x"], ["unknown-argument"]),
            (
                "unknown option plus stray value",
                [*base, "--bogus", "value"],
                ["unknown-argument", "unexpected-argument"],
            ),
            ("extra positional", [*base, "extra"], ["unexpected-argument"]),
            ("positional after --", [*base, "--", "extra"], ["unexpected-argument"]),
            ("missing value at end", [*base[:-1]], ["missing-value", "missing-out"]),
            (
                "missing value before option",
                ["--sdk", str(self.sdk), "--cc", str(self.cc), "--ndk", str(self.ndk), "--out", "--zip", str(zip_path)],
                ["missing-value", "missing-out", "missing-notes"],
            ),
            (
                "missing notes value",
                [*base, "--zip", str(zip_path), "--notes"],
                ["missing-value", "missing-notes"],
            ),
        ]
        for label, args, expected in cases:
            with self.subTest(case=label):
                issues = ports.preflight_menu(self.ports, args)
                self.assertEqual(_codes(issues, "error"), expected, issues)
                self.assertEqual(ports.preflight_exit_code(issues), 2)
                text = ports.format_menu_plan(self.ports, args, issues)
                self.assertIn("validation: FAILED", text)
                self.assertNotIn("would run", text)

    def test_preflight_menu_missing_script_is_error(self) -> None:
        (self.ports / "tools" / "build_menu.py").unlink()
        out = self.tmp / "dist" / "menu-no-script"
        args = self.valid_menu_args(out=out)
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["build-menu-missing"])
        self.assertIn("tools/build_menu.py", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_menu_plan(self.ports, args, issues)
        self.assertIn("[ERROR] build-menu-missing:", text)
        self.assertIn("tools/build_menu.py", text)
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertNotIn("would run", text)

    def test_preflight_menu_missing_checkout_is_error(self) -> None:
        missing = self.tmp / "no-ports"
        out = self.tmp / "dist" / "menu-no-ports"
        args = self.valid_menu_args(out=out)
        issues = ports.preflight_menu(str(missing), args)
        self.assertEqual(_codes(issues, "error"), ["ports-not-found"])
        self.assertIn("Monster-Ports", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_menu_plan(str(missing), args)
        self.assertIn("Monster-Ports: (not found)", text)
        self.assertIn("[ERROR] ports-not-found:", text)
        self.assertNotIn("would run", text)

        issues = ports.preflight_menu(None, args, explicit=str(missing))
        self.assertEqual(_codes(issues, "error"), ["ports-not-found"])
        self.assertIn("Monster-Ports", issues[0]["message"])

        # None + explicit=<valid checkout> discovers it like --ports.
        self.assertEqual(ports.preflight_menu(None, args, explicit=str(self.ports)), [])
        self.assertFalse(out.exists())

    def test_preflight_menu_format_with_explicit_issues(self) -> None:
        out = self.tmp / "dist" / "menu-fmt"
        args = self.valid_menu_args(out=out)
        warnings = [{"severity": "warning", "code": "demo-warning", "message": "check this"}]
        original = [dict(issue) for issue in warnings]
        text = ports.format_menu_plan(self.ports, args, warnings)
        self.assertIn("warnings:", text)
        self.assertIn("[WARN] demo-warning: check this", text)
        self.assertIn("validation: OK (1 warning(s))", text)
        self.assertIn("would run", text)
        self.assertEqual(warnings, original, "format must not mutate the issues list")

        errors = [{"severity": "error", "code": "demo-error", "message": "boom"}]
        text = ports.format_menu_plan(self.ports, args, errors)
        self.assertIn("errors:", text)
        self.assertIn("[ERROR] demo-error: boom", text)
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertNotIn("would run", text)
        self.assertFalse(out.exists())

    def test_preflight_menu_and_format_no_writes(self) -> None:
        notes = self.tmp / "nowrite-notes" / "INSTALL.md"
        notes.parent.mkdir()
        notes.write_text("# install\n", encoding="utf-8")
        out = self.tmp / "dist" / "menu-nowrite"
        zip_path = self.tmp / "zip-nowrite" / "menu.zip"
        args = [*self.valid_menu_args(out=out), "--zip", str(zip_path), "--notes", str(notes)]
        before_ports = _snapshot(self.ports)
        before_tmp = _snapshot(self.tmp)
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(issues, [])
        ports.format_menu_plan(self.ports, args, issues)
        self.assertEqual(_snapshot(self.ports), before_ports)
        self.assertEqual(_snapshot(self.tmp), before_tmp)
        self.assertFalse(out.exists())
        self.assertFalse(out.parent.exists())
        self.assertFalse(zip_path.exists())
        self.assertFalse(zip_path.parent.exists())

    def test_preflight_menu_spaces_in_paths(self) -> None:
        space = self.tmp / "dir with spaces"
        sdk = space / "sdk"
        sdk.mkdir(parents=True)
        (sdk / "mod_native.h").write_text("/* fake */\n", encoding="utf-8")
        ndk = space / "ndk"
        ndk.mkdir()
        cc = space / "fake cc"
        cc.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        notes = space / "install notes.md"
        notes.write_text("# install\n", encoding="utf-8")
        out = space / "out dir"
        zip_path = space / "bundle zip.zip"
        args = [
            "--sdk",
            str(sdk),
            "--cc",
            str(cc),
            "--ndk",
            str(ndk),
            "--out",
            str(out),
            "--zip",
            str(zip_path),
            "--notes",
            str(notes),
        ]
        issues = ports.preflight_menu(self.ports, args)
        self.assertEqual(issues, [])
        root = self.ports.resolve()
        text = ports.format_menu_plan(self.ports, args, issues)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(root / "tools" / "build_menu.py"), *args])
        self.assertIn(f"would run (cwd {root}): {expected}", text)
        self.assertFalse(out.exists())
        self.assertFalse(zip_path.exists())

    def test_preflight_menu_real_local_checkout_dry_run(self) -> None:
        real = self.real_ports_checkout()
        relink_runtime = _first_existing_dir([candidate / "runtime" for candidate in _REAL_RELINK_CANDIDATES])
        real_sdk = relink_runtime if relink_runtime is not None and (relink_runtime / "mod_native.h").is_file() else None
        sdk = real_sdk if real_sdk is not None else self.sdk
        ndk = _first_existing_dir(_REAL_NDK_CANDIDATES) or self.ndk
        cc = shutil.which("x86_64-w64-mingw32-gcc") or str(self.cc)
        out = self.tmp / "real-menu-dist" / "menu"
        args = ["--sdk", str(sdk), "--cc", cc, "--ndk", str(ndk), "--out", str(out)]
        before = _snapshot(real)
        issues = ports.preflight_menu(real, args)
        self.assertEqual(issues, [])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        text = ports.format_menu_plan(real, args, issues)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(real / "tools" / "build_menu.py"), *args])
        self.assertIn("dry-run: ports menu", text)
        self.assertIn("issues: none", text)
        self.assertIn("validation: OK", text)
        self.assertIn(f"would run (cwd {real}): {expected}", text)
        self.assertNotIn("--dry-run", text)
        self.assertFalse(out.exists())
        self.assertFalse(out.parent.exists())

        # Optional --zip/--notes bundle on the real checkout: still validation-only.
        zip_dir = self.tmp / "real-menu-bundle"
        zip_path = zip_dir / "HuntCollections.zip"
        notes = self.tmp / "real-menu-notes.MD"
        notes.write_text("\ufeff# Install\n", encoding="utf-8")
        bundle_args = [*args, "--zip", str(zip_path), "--notes", str(notes)]
        bundle_issues = ports.preflight_menu(real, bundle_args)
        self.assertEqual(bundle_issues, [])
        bundle_text = ports.format_menu_plan(real, bundle_args, bundle_issues)
        expected_bundle = subprocess.list2cmdline(
            [sys.executable, "-B", str(real / "tools" / "build_menu.py"), *bundle_args]
        )
        self.assertIn(f"would run (cwd {real}): {expected_bundle}", bundle_text)
        self.assertFalse(out.exists())
        self.assertFalse(zip_dir.exists())
        self.assertEqual(_snapshot(real), before, "dry-run must not modify the Monster-Ports checkout")

    # ================================================================== map-port preflight

    def test_preflight_map_port_valid_full_args(self) -> None:
        source = self.make_map_source(name="demo-hunt")
        template = self.make_template()
        out = self.tmp / "dist" / "map-out"
        args = self.valid_map_args(source=source, template=template, out=out)
        issues = ports.preflight_map_port(self.ports, args)
        self.assertEqual(issues, [])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        self.assertFalse(out.exists())

        text = ports.format_map_port_plan(self.ports, args, issues)
        root = self.ports.resolve()
        self.assertIn("dry-run: ports map-port (validation only; nothing written)", text)
        self.assertIn(f"Monster-Ports: {root}", text)
        self.assertIn(f"cwd: {root}", text)
        self.assertIn(f"source: {source}", text)
        self.assertIn("target: quest=12000257 species=257 map=23", text)
        self.assertIn("issues: none", text)
        self.assertIn("validation: OK", text)
        self.assertNotIn("errors:", text)
        self.assertNotIn("warnings:", text)
        self.assertNotIn("STUB_", text)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(root / "tools" / "map_port.py"), *args])
        self.assertIn(f"would run (cwd {root}): {expected}", text)
        self.assertNotIn("--dry-run", text)
        self.assertFalse(out.exists(), "dry-run must not create --out")
        self.assertFalse(out.parent.exists(), "dry-run must not create --out parent")

    def test_preflight_map_port_valid_equals_form_and_reordered(self) -> None:
        source = self.make_map_source(name="eq-demo")
        template = self.make_template()
        out = self.tmp / "dist" / "map-eq"
        args = [
            f"--out={out}",
            "--map=23",
            "--species=257",
            f"--template={template}",
            "--quest=12000257",
            f"--source={source}",
        ]
        issues = ports.preflight_map_port(self.ports, args)
        self.assertEqual(issues, [])
        self.assertFalse(out.exists())
        text = ports.format_map_port_plan(self.ports, args, issues)
        self.assertIn("validation: OK", text)
        self.assertIn("would run", text)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(self.ports.resolve() / "tools" / "map_port.py"), *args])
        self.assertIn(expected, text)

    def test_preflight_map_port_valid_stray_dry_run_token_ignored(self) -> None:
        source = self.make_map_source(name="dry-demo")
        template = self.make_template()
        out = self.tmp / "dist" / "map-dry"
        args = ["--dry-run", *self.valid_map_args(source=source, template=template, out=out), "--dry-run"]
        issues = ports.preflight_map_port(self.ports, args)
        self.assertEqual(issues, [])
        text = ports.format_map_port_plan(self.ports, args, issues)
        self.assertIn("validation: OK", text)
        self.assertIn("would run", text)
        self.assertNotIn("--dry-run", text)
        self.assertFalse(out.exists())

    def test_preflight_map_port_relative_paths_resolve_against_root(self) -> None:
        # map_port.py resolves relative --source/--template/--out against cwd=<ports root>.
        source = self.ports / "runtime_mods" / "rel-demo"
        (source / "romfs" / "nativeNX").mkdir(parents=True)
        (source / "mod.ini").write_text("[mod]\nid = rel-demo\ngame = 1.4.0\n", encoding="utf-8")
        (source / "content.json").write_text(
            json.dumps(
                {
                    "quests": [{"quest_id": 12000257, "required_species": 257, "category": "hub"}],
                    "monsters": [{"id": 257}],
                }
            ),
            encoding="utf-8",
        )
        template = self.ports / "donor" / "q0011210.arc"
        template.parent.mkdir()
        template.write_bytes(b"ARC\x00" + b"\x00" * 32)
        args = [
            "--source",
            "runtime_mods/rel-demo",
            "--template",
            "donor/q0011210.arc",
            "--quest",
            "12000257",
            "--species",
            "257",
            "--map",
            "23",
            "--out",
            "rel-map-out",
        ]
        issues = ports.preflight_map_port(self.ports, args)
        self.assertEqual(issues, [])
        root = self.ports.resolve()
        text = ports.format_map_port_plan(self.ports, args, issues)
        self.assertIn("source: runtime_mods/rel-demo", text)
        self.assertIn("target: quest=12000257 species=257 map=23", text)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(root / "tools" / "map_port.py"), *args])
        self.assertIn(f"would run (cwd {root}): {expected}", text)

        # Existing relative --out is found under the checkout root, not rmtool's cwd.
        (self.ports / "rel-map-out").mkdir()
        issues = ports.preflight_map_port(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("rel-map-out", issues[0]["message"])
        (self.ports / "rel-map-out").rmdir()

        # Relative --out inside the relative --source is rejected.
        issues = ports.preflight_map_port(self.ports, self.replace_flag(args, "--out", "runtime_mods/rel-demo/build"))
        self.assertEqual(_codes(issues, "error"), ["out-inside-source"])
        self.assertIn("rel-demo/build", issues[0]["message"])

        # Missing relative --template resolves under the root, not rmtool's cwd.
        issues = ports.preflight_map_port(self.ports, self.replace_flag(args, "--template", "donor/q9999999.arc"))
        self.assertEqual(_codes(issues, "error"), ["template-not-found"])
        self.assertIn("donor/q9999999.arc", issues[0]["message"])
        self.assertIn(str(root / "donor" / "q9999999.arc"), issues[0]["message"])

        # Missing relative --source resolves under the root as well.
        issues = ports.preflight_map_port(self.ports, self.replace_flag(args, "--source", "runtime_mods/ghost"))
        self.assertEqual(_codes(issues, "error"), ["source-not-found"])
        self.assertIn("runtime_mods/ghost", issues[0]["message"])

    def test_preflight_map_port_missing_required_args(self) -> None:
        issues = ports.preflight_map_port(self.ports, [])
        self.assertEqual(
            _codes(issues, "error"),
            ["missing-quest", "missing-species", "missing-map", "missing-source", "missing-template", "missing-out"],
        )
        self.assertEqual(_codes(issues, "warning"), [])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_map_port_plan(self.ports, [])
        self.assertIn("errors:", text)
        self.assertIn("[ERROR] missing-quest:", text)
        self.assertIn("validation: FAILED (6 error(s))", text)
        self.assertNotIn("would run", text)

        source = self.make_map_source(name="min-demo")
        template = self.make_template()
        out = self.tmp / "dist" / "map-min"
        base = self.valid_map_args(source=source, template=template, out=out)
        for flag, code in (
            ("--source", "missing-source"),
            ("--template", "missing-template"),
            ("--quest", "missing-quest"),
            ("--species", "missing-species"),
            ("--map", "missing-map"),
            ("--out", "missing-out"),
        ):
            with self.subTest(missing=flag):
                issues = ports.preflight_map_port(self.ports, self.without_flag(base, flag))
                self.assertEqual(_codes(issues, "error"), [code], issues)
                self.assertEqual(_codes(issues, "warning"), [])
                self.assertEqual(ports.preflight_exit_code(issues), 2)

        for flag, code in (
            ("--source", "source-not-found"),
            ("--template", "template-not-found"),
            ("--quest", "invalid-quest"),
            ("--species", "invalid-species"),
            ("--map", "invalid-map"),
            ("--out", "missing-out"),
        ):
            with self.subTest(empty=flag):
                issues = ports.preflight_map_port(self.ports, self.replace_flag(base, flag, ""))
                self.assertEqual(_codes(issues, "error"), [code], issues)
                self.assertEqual(ports.preflight_exit_code(issues), 2)

        # --flag= empty forms behave like an empty argument.
        issues = ports.preflight_map_port(
            self.ports, ["--source=", "--template=", "--quest=", "--species=", "--map=", "--out="]
        )
        self.assertEqual(
            _codes(issues, "error"),
            ["invalid-quest", "invalid-species", "invalid-map", "source-not-found", "template-not-found", "missing-out"],
        )
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_map_port_bad_source(self) -> None:
        source = self.make_map_source(name="broken-src")
        template = self.make_template()
        out = self.tmp / "dist" / "bad-source-out"
        base = self.valid_map_args(source=source, template=template, out=out)

        missing = self.tmp / "no-such-source"
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--source", str(missing)))
        self.assertEqual(_codes(issues, "error"), ["source-not-found"])
        self.assertIn("--source directory not found", issues[0]["message"])
        self.assertIn("mod.ini", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        source_file = self.tmp / "source-file"
        source_file.write_text("x", encoding="utf-8")
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--source", str(source_file)))
        self.assertEqual(_codes(issues, "error"), ["source-not-found"])

        # A ports/<module> recipe directory (port.json only) is NOT a valid --source:
        # map_port.py reads mod.ini and content.json from a built runtime_mods module.
        ports_like = self.tmp / "ports-like" / "demo"
        ports_like.mkdir(parents=True)
        (ports_like / "port.json").write_text(json.dumps({"module": "demo"}), encoding="utf-8")
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--source", str(ports_like)))
        self.assertEqual(_codes(issues, "error"), ["source-mod-ini-missing", "source-content-missing"])
        combined = " ".join(issue["message"] for issue in issues)
        self.assertIn("mod.ini", combined)
        self.assertIn("content.json", combined)
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        only_ini = self.tmp / "only-ini" / "demo"
        only_ini.mkdir(parents=True)
        (only_ini / "mod.ini").write_text("[mod]\nid = demo\ngame = 1.4.0\n", encoding="utf-8")
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--source", str(only_ini)))
        self.assertEqual(_codes(issues, "error"), ["source-content-missing"])

        only_content = self.tmp / "only-content" / "demo"
        only_content.mkdir(parents=True)
        (only_content / "content.json").write_text(
            json.dumps(
                {
                    "quests": [{"quest_id": 12000257, "required_species": 257, "category": "hub"}],
                    "monsters": [{"id": 257}],
                }
            ),
            encoding="utf-8",
        )
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--source", str(only_content)))
        self.assertEqual(_codes(issues, "error"), ["source-mod-ini-missing"])
        self.assertFalse(out.exists())

    def test_preflight_map_port_source_metadata_validation(self) -> None:
        source = self.make_map_source(name="meta-demo")
        template = self.make_template()
        out = self.tmp / "dist" / "meta-out"
        base = self.valid_map_args(source=source, template=template, out=out)
        valid_ini = "[mod]\nid = meta-demo\ngame = 1.4.0\n"
        default_content: dict[str, object] = {
            "quests": [{"quest_id": 12000257, "required_species": 257, "category": "hub"}],
            "monsters": [{"id": 257}],
        }

        def write(ini: str, content: object) -> None:
            (source / "mod.ini").write_text(ini, encoding="utf-8")
            text = content if isinstance(content, str) else json.dumps(content)
            (source / "content.json").write_text(text, encoding="utf-8")

        def hunt(**extra: object) -> dict[str, object]:
            return {"quest_id": 12000257, "required_species": 257, "category": "hub", **extra}

        cases = [
            ("wrong mod id", "[mod]\nid = other\ngame = 1.4.0\n", default_content, ["source-mod-ini-invalid"]),
            ("wrong game", "[mod]\nid = meta-demo\ngame = 1.3.0\n", default_content, ["source-mod-ini-invalid"]),
            ("missing [mod] section", "[other]\nid = meta-demo\n", default_content, ["source-mod-ini-invalid"]),
            ("malformed mod.ini", "not an ini\n", default_content, ["source-mod-ini-invalid"]),
            ("invalid content.json", valid_ini, "{bad", ["source-content-invalid"]),
            ("wrong content.json shape", valid_ini, [], ["source-content-invalid"]),
            (
                "quest entry without quest_id",
                valid_ini,
                {"quests": [{"required_species": 257, "category": "hub"}], "monsters": [{"id": 257}]},
                ["source-content-invalid"],
            ),
            (
                "monster entry without id",
                valid_ini,
                {"quests": [hunt()], "monsters": [{}]},
                ["source-content-invalid"],
            ),
            (
                "quest not in source",
                valid_ini,
                {"quests": [hunt(quest_id=12000258)], "monsters": [{"id": 257}]},
                ["source-quest-mismatch"],
            ),
            (
                "species mismatch",
                valid_ini,
                {"quests": [hunt(required_species=258)], "monsters": [{"id": 257}]},
                ["source-quest-mismatch"],
            ),
            (
                "non-hub category",
                valid_ini,
                {"quests": [hunt(category="event")], "monsters": [{"id": 257}]},
                ["source-quest-mismatch"],
            ),
            (
                "unsupported custom-map field",
                valid_ini,
                {"quests": [hunt(required_map=23)], "monsters": [{"id": 257}]},
                ["source-quest-mismatch"],
            ),
            (
                "unsupported intro field",
                valid_ini,
                {"quests": [hunt(intro="hello")], "monsters": [{"id": 257}]},
                ["source-quest-mismatch"],
            ),
            (
                "unsupported pub_menu field",
                valid_ini,
                {"quests": [hunt(pub_menu=True)], "monsters": [{"id": 257}]},
                ["source-quest-mismatch"],
            ),
            (
                "duplicate matching monsters",
                valid_ini,
                {"quests": [hunt()], "monsters": [{"id": 257}, {"id": 257}]},
                ["source-quest-mismatch"],
            ),
            (
                "duplicate matching quests",
                valid_ini,
                {"quests": [hunt(), hunt()], "monsters": [{"id": 257}]},
                ["source-quest-mismatch"],
            ),
        ]
        for label, ini, content, expected in cases:
            with self.subTest(case=label):
                write(ini, content)
                issues = ports.preflight_map_port(self.ports, base)
                self.assertEqual(_codes(issues, "error"), expected, issues)
                self.assertEqual(ports.preflight_exit_code(issues), 2)

        write(valid_ini, {"quests": [hunt(required_species=258)], "monsters": [{"id": 257}]})
        issues = ports.preflight_map_port(self.ports, base)
        text = ports.format_map_port_plan(self.ports, base, issues)
        self.assertIn("[ERROR] source-quest-mismatch:", text)
        self.assertIn("required_species", text)
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertNotIn("would run", text)

        # port.json is not read by map_port.py and is not required in --source.
        write(valid_ini, default_content)
        (source / "port.json").unlink()
        self.assertEqual(ports.preflight_map_port(self.ports, base), [])
        self.assertFalse(out.exists())

    def test_preflight_map_port_template_validation(self) -> None:
        source = self.make_map_source(name="tpl-demo")
        template = self.make_template()
        out = self.tmp / "dist" / "tpl-out"
        base = self.valid_map_args(source=source, template=template, out=out)

        missing_ok = self.tmp / "missing-donor" / "q0011210.arc"
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--template", str(missing_ok)))
        self.assertEqual(_codes(issues, "error"), ["template-not-found"])
        self.assertIn("--template archive not found", issues[0]["message"])
        self.assertIn("checkout root", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        wrong_name = self.tmp / "donor.arc"
        wrong_name.write_bytes(b"ARC\x00")
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--template", str(wrong_name)))
        self.assertEqual(_codes(issues, "error"), ["template-invalid-name"])
        self.assertIn("qNNNNNNN.arc", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        missing_wrong = self.tmp / "missing-donor" / "donor.arc"
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--template", str(missing_wrong)))
        self.assertEqual(_codes(issues, "error"), ["template-invalid-name", "template-not-found"])

        upper_name = self.tmp / "Q0011210.arc"
        upper_name.write_bytes(b"ARC\x00")
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--template", str(upper_name)))
        self.assertEqual(_codes(issues, "error"), ["template-invalid-name"])

        upper_ext = self.tmp / "q0011210.ARC"
        upper_ext.write_bytes(b"ARC\x00")
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--template", str(upper_ext)))
        self.assertEqual(_codes(issues, "error"), ["template-invalid-name"])

        directory_template = self.tmp / "donor-dir" / "q0011210.arc"
        directory_template.mkdir(parents=True)
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--template", str(directory_template)))
        self.assertEqual(_codes(issues, "error"), ["template-not-found"])

        # The donor number must be exactly seven digits ("q" + 7 digits + ".arc").
        for bad_name in ("q001121.arc", "q00112100.arc"):
            with self.subTest(bad_digits=bad_name):
                bad_digits = self.tmp / bad_name
                bad_digits.write_bytes(b"ARC\x00")
                issues = ports.preflight_map_port(
                    self.ports, self.replace_flag(base, "--template", str(bad_digits))
                )
                self.assertEqual(_codes(issues, "error"), ["template-invalid-name"])

        # The donor ARC bytes are validated by map_port.py, not by preflight: a
        # correctly named placeholder file is enough for the dry-run.
        self.assertFalse(out.exists())

    def test_preflight_map_port_numeric_validation(self) -> None:
        source = self.make_map_source(name="num-demo")
        template = self.make_template()
        out = self.tmp / "dist" / "num-out"
        base = self.valid_map_args(source=source, template=template, out=out)

        # --map: retail EXT map ids are 1..27 or 101..127 (script: 1 <= m <= 127 and 1 <= m % 100 <= 27).
        for map_id in ("1", "27", "101", "103", "127"):
            with self.subTest(valid_map=map_id):
                self.assertEqual(ports.preflight_map_port(self.ports, self.replace_flag(base, "--map", map_id)), [])
        for map_id in ("0", "28", "99", "100", "128", "200", "-1", "24.5", "abc", ""):
            with self.subTest(invalid_map=map_id):
                issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--map", map_id))
                self.assertEqual(_codes(issues, "error"), ["invalid-map"], (map_id, issues))
                self.assertEqual(ports.preflight_exit_code(issues), 2)

        # --quest: 10000000..99999999; --species: 1..4095 (script: "Invalid quest or species").
        for quest, species in ((10_000_000, 1), (99_999_999, 4095)):
            with self.subTest(valid_bounds=(quest, species)):
                bounded = self.make_map_source(name=f"range-q{quest}", quest=quest, species=species)
                args = self.valid_map_args(
                    source=bounded,
                    template=template,
                    out=self.tmp / "dist" / f"range-out-{quest}",
                    quest=quest,
                    species=species,
                )
                self.assertEqual(ports.preflight_map_port(self.ports, args), [])

        for quest in ("9999999", "100000000", "0", "-5", "12x", "", "12000257.0"):
            with self.subTest(invalid_quest=quest):
                issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--quest", quest))
                self.assertEqual(_codes(issues, "error"), ["invalid-quest"], (quest, issues))
                self.assertEqual(ports.preflight_exit_code(issues), 2)
        for species in ("0", "4096", "-1", "257x", ""):
            with self.subTest(invalid_species=species):
                issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--species", species))
                self.assertEqual(_codes(issues, "error"), ["invalid-species"], (species, issues))
                self.assertEqual(ports.preflight_exit_code(issues), 2)
        self.assertFalse(out.exists())

    def test_preflight_map_port_out_semantics(self) -> None:
        source = self.make_map_source(name="out-demo")
        template = self.make_template()
        fresh = self.tmp / "dist" / "out-fresh"
        self.assertEqual(
            ports.preflight_map_port(self.ports, self.valid_map_args(source=source, template=template, out=fresh)),
            [],
        )

        # NOTE: map_port.py itself tolerates an existing --out directory when
        # --out/<source-name> is absent (out.mkdir(exist_ok=True)); rmtool's
        # dry-run contract requires a new --out, so any existing path is an error.
        existing = self.tmp / "dist" / "out-existing"
        existing.mkdir(parents=True)
        issues = ports.preflight_map_port(self.ports, self.valid_map_args(source=source, template=template, out=existing))
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("--out already exists", issues[0]["message"])
        self.assertIn("new --out", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        out_file = self.tmp / "dist" / "out-file"
        out_file.write_text("x", encoding="utf-8")
        issues = ports.preflight_map_port(self.ports, self.valid_map_args(source=source, template=template, out=out_file))
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("not a directory", issues[0]["message"])

        # --out == --source and --out inside --source are refused by map_port.py
        # (out.is_relative_to(source)), even when --out does not exist yet.
        issues = ports.preflight_map_port(self.ports, self.valid_map_args(source=source, template=template, out=source))
        self.assertEqual(_codes(issues, "error"), ["out-inside-source"])
        self.assertIn("out.is_relative_to(source)", issues[0]["message"])
        issues = ports.preflight_map_port(
            self.ports, self.valid_map_args(source=source, template=template, out=source / "build")
        )
        self.assertEqual(_codes(issues, "error"), ["out-inside-source"])

        # --out that is the parent of --source already exists (and would collide with dest).
        issues = ports.preflight_map_port(
            self.ports, self.valid_map_args(source=source, template=template, out=source.parent)
        )
        self.assertEqual(_codes(issues, "error"), ["out-exists"])

        blocker = self.tmp / "blocker"
        blocker.write_text("not a dir", encoding="utf-8")
        issues = ports.preflight_map_port(
            self.ports, self.valid_map_args(source=source, template=template, out=blocker / "map")
        )
        self.assertEqual(_codes(issues, "error"), ["out-parent-not-directory"])
        self.assertIn("not a directory", issues[0]["message"])

        text = ports.format_map_port_plan(
            self.ports, self.valid_map_args(source=source, template=template, out=existing)
        )
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertIn("[ERROR] out-exists:", text)
        self.assertNotIn("would run", text)
        self.assertFalse(fresh.exists())

    def test_preflight_map_port_unknown_and_malformed_args(self) -> None:
        source = self.make_map_source(name="mp-malformed-src")
        template = self.make_template()
        out = self.tmp / "dist" / "mp-malformed"
        base = self.valid_map_args(source=source, template=template, out=out)
        cases = [
            ("unknown long option", [*base, "--bogus"], ["unknown-argument"]),
            ("unknown short option", [*base, "-x"], ["unknown-argument"]),
            (
                "unknown option plus stray value",
                [*base, "--bogus", "value"],
                ["unknown-argument", "unexpected-argument"],
            ),
            ("extra positional", [*base, "extra"], ["unexpected-argument"]),
            ("positional after --", [*base, "--", "extra"], ["unexpected-argument"]),
            ("missing out value", [*base[:-1]], ["missing-value", "missing-out"]),
            (
                "missing source value before option",
                [
                    "--source",
                    "--template",
                    str(template),
                    "--quest",
                    "12000257",
                    "--species",
                    "257",
                    "--map",
                    "23",
                    "--out",
                    str(out),
                ],
                ["missing-value", "missing-source"],
            ),
            (
                "missing numeric value before option",
                [
                    "--source",
                    str(source),
                    "--template",
                    str(template),
                    "--quest",
                    "--species",
                    "257",
                    "--map",
                    "23",
                    "--out",
                    str(out),
                ],
                ["missing-value", "missing-quest"],
            ),
            (
                "missing template value at end",
                ["--source", str(source), "--template"],
                [
                    "missing-value",
                    "missing-quest",
                    "missing-species",
                    "missing-map",
                    "missing-template",
                    "missing-out",
                ],
            ),
        ]
        for label, args, expected in cases:
            with self.subTest(case=label):
                issues = ports.preflight_map_port(self.ports, args)
                self.assertEqual(_codes(issues, "error"), expected, issues)
                self.assertEqual(ports.preflight_exit_code(issues), 2)
                text = ports.format_map_port_plan(self.ports, args, issues)
                self.assertIn("validation: FAILED", text)
                self.assertNotIn("would run", text)

        # Negative integers are consumed as option values (argparse behavior), then range-checked.
        issues = ports.preflight_map_port(self.ports, self.replace_flag(base, "--quest", "-5"))
        self.assertEqual(_codes(issues, "error"), ["invalid-quest"])

    def test_preflight_map_port_missing_script_is_error(self) -> None:
        (self.ports / "tools" / "map_port.py").unlink()
        source = self.make_map_source(name="mp-no-script")
        template = self.make_template()
        out = self.tmp / "dist" / "map-no-script"
        args = self.valid_map_args(source=source, template=template, out=out)
        issues = ports.preflight_map_port(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["map-port-missing"])
        self.assertIn("tools/map_port.py", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_map_port_plan(self.ports, args, issues)
        self.assertIn("[ERROR] map-port-missing:", text)
        self.assertIn("tools/map_port.py", text)
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertNotIn("would run", text)

    def test_preflight_map_port_missing_checkout_is_error(self) -> None:
        missing = self.tmp / "no-ports"
        source = self.make_map_source(name="mp-no-ports")
        template = self.make_template()
        out = self.tmp / "dist" / "map-no-ports"
        args = self.valid_map_args(source=source, template=template, out=out)
        issues = ports.preflight_map_port(str(missing), args)
        self.assertEqual(_codes(issues, "error"), ["ports-not-found"])
        self.assertIn("Monster-Ports", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_map_port_plan(str(missing), args)
        self.assertIn("Monster-Ports: (not found)", text)
        self.assertIn("[ERROR] ports-not-found:", text)
        self.assertNotIn("would run", text)

        issues = ports.preflight_map_port(None, args, explicit=str(missing))
        self.assertEqual(_codes(issues, "error"), ["ports-not-found"])
        self.assertIn("Monster-Ports", issues[0]["message"])

        # None + explicit=<valid checkout> discovers it like --ports.
        self.assertEqual(ports.preflight_map_port(None, args, explicit=str(self.ports)), [])
        self.assertFalse(out.exists())

    def test_preflight_map_port_format_with_explicit_issues(self) -> None:
        source = self.make_map_source(name="mp-fmt")
        template = self.make_template()
        out = self.tmp / "dist" / "map-fmt"
        args = self.valid_map_args(source=source, template=template, out=out)
        warnings = [{"severity": "warning", "code": "demo-warning", "message": "check this"}]
        original = [dict(issue) for issue in warnings]
        text = ports.format_map_port_plan(self.ports, args, warnings)
        self.assertIn("warnings:", text)
        self.assertIn("[WARN] demo-warning: check this", text)
        self.assertIn("validation: OK (1 warning(s))", text)
        self.assertIn("would run", text)
        self.assertEqual(warnings, original, "format must not mutate the issues list")

        errors = [{"severity": "error", "code": "demo-error", "message": "boom"}]
        text = ports.format_map_port_plan(self.ports, args, errors)
        self.assertIn("errors:", text)
        self.assertIn("[ERROR] demo-error: boom", text)
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertNotIn("would run", text)
        self.assertFalse(out.exists())

    def test_preflight_map_port_and_format_no_writes(self) -> None:
        source = self.make_map_source(name="mp-nowrite")
        template = self.make_template()
        out = self.tmp / "dist" / "map-nowrite"
        args = self.valid_map_args(source=source, template=template, out=out)
        before_ports = _snapshot(self.ports)
        before_tmp = _snapshot(self.tmp)
        issues = ports.preflight_map_port(self.ports, args)
        self.assertEqual(issues, [])
        ports.format_map_port_plan(self.ports, args, issues)
        self.assertEqual(_snapshot(self.ports), before_ports)
        self.assertEqual(_snapshot(self.tmp), before_tmp)
        self.assertFalse(out.exists())
        self.assertFalse(out.parent.exists())

    def test_preflight_map_port_spaces_in_paths(self) -> None:
        space = self.tmp / "dir with spaces"
        spaced_source = space / "runtime_mods" / "demo hunt"
        (spaced_source / "romfs" / "nativeNX").mkdir(parents=True)
        (spaced_source / "mod.ini").write_text("[mod]\nid = demo hunt\ngame = 1.4.0\n", encoding="utf-8")
        (spaced_source / "content.json").write_text(
            json.dumps(
                {
                    "quests": [{"quest_id": 12000257, "required_species": 257, "category": "hub"}],
                    "monsters": [{"id": 257}],
                }
            ),
            encoding="utf-8",
        )
        template = self.make_template(directory=space)
        out = space / "out dir"
        args = self.valid_map_args(source=spaced_source, template=template, out=out)
        issues = ports.preflight_map_port(self.ports, args)
        self.assertEqual(issues, [])
        root = self.ports.resolve()
        text = ports.format_map_port_plan(self.ports, args, issues)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(root / "tools" / "map_port.py"), *args])
        self.assertIn(f"would run (cwd {root}): {expected}", text)
        self.assertIn(f"source: {spaced_source}", text)
        self.assertFalse(out.exists())

    def test_preflight_map_port_real_local_checkout_dry_run(self) -> None:
        real = self.real_ports_checkout()
        source = self.make_map_source(name="real-demo-hunt")
        template = self.make_template()
        out = self.tmp / "real-map-dist" / "runtime_mods"
        args = self.valid_map_args(source=source, template=template, out=out)
        before = _snapshot(real)
        issues = ports.preflight_map_port(real, args)
        self.assertEqual(issues, [])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        text = ports.format_map_port_plan(real, args, issues)
        expected = subprocess.list2cmdline([sys.executable, "-B", str(real / "tools" / "map_port.py"), *args])
        self.assertIn("dry-run: ports map-port", text)
        self.assertIn("issues: none", text)
        self.assertIn("validation: OK", text)
        self.assertIn(f"would run (cwd {real}): {expected}", text)
        self.assertNotIn("--dry-run", text)
        self.assertFalse(out.exists())
        self.assertFalse(out.parent.exists())
        self.assertEqual(_snapshot(real), before, "dry-run must not modify the Monster-Ports checkout")


if __name__ == "__main__":
    unittest.main()
