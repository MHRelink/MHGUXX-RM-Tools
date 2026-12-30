"""Tests for the deterministic release bundle: ``release --archive`` / ``--verify-archive``.

Portable tests use the fake Relink tools from ``tests/test_release.py``
(``rmod_check.py``/``rmod_audit.py``/``rmod_pack.py``) under a temporary
directory rooted at ``$TMPDIR``/``RMTOOL_TEST_TMP`` (``.work/tmp`` by default,
never ``/tmp``); no game data, network or real Relink checkout is required.
When ``cryptography`` is importable the signed-index bundle test also runs
real Ed25519 index signing; without it that one test is skipped.  A real
``hello-f1`` run against a real MHGUXX-Relink checkout is optional and skipped
unless one is found (``MHGUXX_RELINK``/``RMTOOL_TEST_REAL_RELINK`` or a sibling
checkout), matching the other real-SDK tests in this suite.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rmtool import __version__
from rmtool import release
from rmtool.relink import RelinkRepo

try:  # ``unittest discover -s tests`` imports test modules as top-level modules.
    from test_release import (
        DEFAULT_LOCALES,
        HAS_CRYPTO,
        _FAKE_AUDIT,
        _FAKE_CHECK,
        _FAKE_PACK,
        _verify_index_signature_independent,
    )
except ImportError:  # ``python -m unittest tests.test_release_archive`` (namespace package).
    from tests.test_release import (  # type: ignore[no-redef]
        DEFAULT_LOCALES,
        HAS_CRYPTO,
        _FAKE_AUDIT,
        _FAKE_CHECK,
        _FAKE_PACK,
        _verify_index_signature_independent,
    )

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

BUNDLE_FIXED = ["RELEASE.md", "SHA256SUMS", "hello-f1-1.0.0.rmod", "release.json"]


def _real_relink_root() -> Path | None:
    """Locate a real MHGUXX-Relink checkout for the optional real-SDK tests."""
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


# --------------------------------------------------------------------------- zip helpers


def read_zip(path: Path) -> list[tuple[str, bytes]]:
    """Read every entry of a ZIP as ``(name, bytes)`` in archive order."""
    with zipfile.ZipFile(path) as zf:
        return [(info.filename, zf.read(info)) for info in zf.infolist()]


def write_zip(path: Path, entries: list[tuple[str, bytes]]) -> None:
    """Write a plain (uncompressed) ZIP from ``(name, bytes)`` pairs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, data in entries:
            zf.writestr(name, data)


def manifest_for(data: dict[str, bytes]) -> bytes:
    """Canonical sorted ``SHA256SUMS`` bytes for *data* (excluding the manifest)."""
    return "".join(
        f"{hashlib.sha256(data[name]).hexdigest()}  {name}\n"
        for name in sorted(data)
        if name != "SHA256SUMS"
    ).encode("utf-8")


def as_dict(entries: list[tuple[str, bytes]]) -> dict[str, bytes]:
    return {name: data for name, data in entries}


def with_manifest(data: dict[str, bytes]) -> dict[str, bytes]:
    """Return *data* with ``SHA256SUMS`` regenerated consistently."""
    updated = dict(data)
    updated["SHA256SUMS"] = manifest_for(updated)
    return updated


def ordered(data: dict[str, bytes]) -> list[tuple[str, bytes]]:
    return [(name, data[name]) for name in sorted(data)]


# --------------------------------------------------------------------------- portable tests


class ReleaseArchiveTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-release-archive-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = self.tmp / "MHGUXX-Relink"
        sdk = self.relink / "sdk" / "runtime-mod"
        sdk.mkdir(parents=True)
        (sdk / "rmod_check.py").write_text(_FAKE_CHECK, encoding="utf-8")
        (sdk / "rmod_audit.py").write_text(_FAKE_AUDIT, encoding="utf-8")
        (sdk / "rmod_pack.py").write_text(_FAKE_PACK, encoding="utf-8")
        self.repo = RelinkRepo(self.relink)
        self.cmd_log = self.tmp / "cmd.log"
        self.out = self.tmp / "dist"
        self.zip_path = self.out / "hello-f1-1.0.0-release.zip"
        self._case = 0

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ helpers

    def write_mod(
        self,
        name: str = "hello-f1",
        *,
        root: Path | None = None,
        version: str = "1.0.0",
        game: str = "1.4.0",
        api: str = "1",
        kind: str = "lua",
        lua_file: str = "main.lua",
        main_lua: str | None = "-- demo mod\nrm.log(0, 'hello')\n",
        write_lua: bool = True,
        locales: dict[str, str] | None = DEFAULT_LOCALES,
        extra: str = "",
    ) -> Path:
        root = root if root is not None else self.tmp / "mods"
        mod = root / name
        mod.mkdir(parents=True, exist_ok=True)
        ini = (
            f"[mod]\nid = {name}\nname = {name} title\nversion = {version}\n"
            f"kind = {kind}\napi = {api}\ngame = {game}\n"
        )
        if kind == "lua":
            ini += f"lua = {lua_file}\n"
        ini += extra
        (mod / "mod.ini").write_text(ini, encoding="utf-8")
        if write_lua and kind == "lua" and main_lua is not None:
            (mod / "main.lua").write_text(main_lua, encoding="utf-8")
        if locales is not None:
            loc = mod / "locales"
            loc.mkdir(exist_ok=True)
            for filename, text in locales.items():
                (loc / filename).write_text(text, encoding="utf-8", newline="\n")
        return mod

    def args(self, mod: Path | str | None = None, **overrides: object) -> SimpleNamespace:
        base: dict[str, object] = {
            "mod": None if mod is None else str(mod),
            "out": str(self.out),
            "key": None,
            "pub": None,
            "report_only": False,
            "with_index": False,
            "force": False,
            "siblings": None,
            "json": True,
            "archive": False,
            "archive_name": None,
            "verify_archive": None,
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    def run_release(
        self,
        mod: Path | str | None = None,
        *,
        resolver: object | None = None,
        **overrides: object,
    ) -> tuple[int, str, str]:
        if "mod" in overrides:
            mod = overrides.pop("mod")  # type: ignore[assignment]

        def _resolve(_args: object) -> RelinkRepo:
            if resolver is not None:
                return resolver(_args)  # type: ignore[operator]
            return self.repo

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"STUB_CMD_LOG": str(self.cmd_log)}), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = release.run(self.args(mod, **overrides), _resolve)
        return code, out.getvalue(), err.getvalue()

    def keygen(self, directory: str = "keys") -> tuple[Path, Path]:
        target = self.tmp / directory
        proc = subprocess.run(
            [sys.executable, str(self.relink / "sdk" / "runtime-mod" / "rmod_pack.py"), "keygen", "--out", str(target)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return target / "ed25519.key", target / "ed25519.pub"

    def pack_external(self, mod: Path, out: Path) -> Path:
        env = {key: value for key, value in os.environ.items() if not key.startswith("STUB_")}
        proc = subprocess.run(
            [sys.executable, str(self.relink / "sdk" / "runtime-mod" / "rmod_pack.py"), "pack", str(mod), "-o", str(out)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return out

    def log_entries(self) -> list[list[str]]:
        if not self.cmd_log.is_file():
            return []
        return [json.loads(line) for line in self.cmd_log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def clear_log(self) -> None:
        if self.cmd_log.exists():
            self.cmd_log.unlink()

    def find_stage_dirs(self) -> list[Path]:
        return sorted(self.tmp.glob(".*.rmtool-release-*"))

    def snapshot(self, directory: Path) -> dict[str, bytes]:
        return {
            str(path.relative_to(directory)): path.read_bytes()
            for path in sorted(directory.rglob("*"))
            if path.is_file()
        }

    def build_bundle(self, mod: Path | None = None, **overrides: object) -> tuple[dict, str, str]:
        """Run a successful unsigned ``--archive`` release and return the payload."""
        mod = mod if mod is not None else self.write_mod("hello-f1")
        code, stdout, stderr = self.run_release(mod, archive=True, **overrides)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        return payload, stdout, stderr

    def verify(self, path: Path | str, **overrides: object) -> tuple[int, str, str]:
        base: dict[str, object] = {"out": None}
        base.update(overrides)
        return self.run_release(verify_archive=str(path), **base)

    def assert_verify_ok(self, path: Path, **overrides: object) -> dict:
        before = self.snapshot(self.tmp)
        code, stdout, stderr = self.verify(path, **overrides)
        self.assertEqual(code, 0, f"stdout={stdout!r}\nstderr={stderr!r}")
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "verify-archive")
        self.assertEqual(payload["errors"], [])
        self.assertEqual(self.snapshot(self.tmp), before, "verify-archive must not write anything")
        self.assertEqual(self.find_stage_dirs(), [])
        return payload

    def assert_verify_fails(self, path: Path, *needles: str, **overrides: object) -> dict:
        before = self.snapshot(self.tmp)
        code, stdout, stderr = self.verify(path, **overrides)
        self.assertEqual(code, 1, f"expected exit 1, got {code}; stdout={stdout!r}; stderr={stderr!r}")
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "verify-archive")
        self.assertTrue(payload["errors"], payload)
        joined = "\n".join(payload["errors"])
        for needle in needles:
            self.assertIn(needle, joined, payload["errors"])
        self.assertEqual(self.snapshot(self.tmp), before, "failed verify-archive must not write anything")
        self.assertEqual(self.find_stage_dirs(), [])
        return payload

    def tampered(self, transform: object, *, rehash: bool = True) -> Path:
        """Copy the built bundle and apply *transform(dict[str, bytearray])* to its entries."""
        data = {name: bytearray(payload) for name, payload in read_zip(self.zip_path)}
        transform(data)  # type: ignore[operator]
        plain = {name: bytes(payload) for name, payload in data.items()}
        if rehash:
            plain = with_manifest(plain)
        self._case += 1
        target = self.tmp / "tampered" / f"case-{self._case}.zip"
        write_zip(target, ordered(plain))
        return target

    # ------------------------------------------------------------------ pack + bundle basics

    def test_archive_unsigned_writes_deterministic_bundle(self) -> None:
        mod = self.write_mod("hello-f1")
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, archive=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(
            list(payload),
            [
                "tool", "command", "tool_version", "ok", "mode", "mod", "checks",
                "archive", "errors", "warnings", "manual_checklist", "bundle",
            ],
        )
        self.assertEqual(payload["command"], "release")
        self.assertEqual(payload["mode"], "pack")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])

        out_dir = self.out
        self.assertEqual(
            sorted(path.name for path in out_dir.iterdir()),
            ["RELEASE.md", "hello-f1-1.0.0-release.zip", "hello-f1-1.0.0.rmod", "release.json"],
        )
        self.assertEqual(self.find_stage_dirs(), [], "staging directory must be removed after publishing")

        zip_path = self.zip_path
        zip_bytes = zip_path.read_bytes()
        zip_sha = hashlib.sha256(zip_bytes).hexdigest()
        bundle = payload["bundle"]
        self.assertEqual(
            list(bundle),
            ["path", "name", "format", "sha256", "size", "entries", "manifest", "manifest_sha256"],
        )
        self.assertEqual(bundle["path"], str(zip_path.resolve()))
        self.assertEqual(bundle["name"], "hello-f1-1.0.0-release.zip")
        self.assertEqual(bundle["format"], "zip")
        self.assertEqual(bundle["sha256"], zip_sha)
        self.assertEqual(bundle["size"], len(zip_bytes))
        self.assertEqual(bundle["entries"], BUNDLE_FIXED)
        self.assertEqual(bundle["manifest"], "SHA256SUMS")

        # release.json == --json payload; published report carries bundle, the
        # copy embedded in the ZIP is the same pre-bundle manifest minus "bundle".
        release_json = (out_dir / "release.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(release_json), payload)
        self.assertEqual(release_json, stdout)
        self.assertNotIn("timestamp", release_json.lower())
        self.assertNotIn("created_at", release_json.lower())
        self.assertNotIn("generated_at", release_json.lower())

        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            self.assertEqual([info.filename for info in infos], BUNDLE_FIXED)
            for info in infos:
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0), info.filename)
                self.assertEqual(info.create_system, 3, info.filename)  # Unix on every platform
                self.assertEqual(info.external_attr, 0o100644 << 16, info.filename)
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED, info.filename)
                self.assertEqual(info.flag_bits & 0x1, 0, info.filename)
            embedded = {info.filename: zf.read(info) for info in infos}
        self.assertEqual(embedded["hello-f1-1.0.0.rmod"], (out_dir / "hello-f1-1.0.0.rmod").read_bytes())
        self.assertEqual(embedded["RELEASE.md"], (out_dir / "RELEASE.md").read_bytes())
        embedded_release = json.loads(embedded["release.json"])
        self.assertEqual(embedded_release, {key: value for key, value in payload.items() if key != "bundle"})
        self.assertNotIn("bundle", embedded_release)
        self.assertNotIn(b"timestamp", embedded["release.json"].lower())

        # SHA256SUMS: sorted sha256sum-compatible lines over every other entry.
        manifest = embedded["SHA256SUMS"]
        self.assertEqual(bundle["manifest_sha256"], hashlib.sha256(manifest).hexdigest())
        text = manifest.decode("utf-8")
        lines = text.splitlines()
        self.assertEqual(len(lines), 3)
        names = []
        for line in lines:
            match = release._SHA256SUMS_LINE_RE.fullmatch(line)  # noqa: SLF001 - format check
            self.assertIsNotNone(match, line)
            assert match is not None
            self.assertEqual(match.group(1), hashlib.sha256(embedded[match.group(2)]).hexdigest())
            names.append(match.group(2))
        self.assertEqual(names, ["RELEASE.md", "hello-f1-1.0.0.rmod", "release.json"])
        self.assertEqual(text, "".join(f"{hashlib.sha256(embedded[name]).hexdigest()}  {name}\n" for name in names))
        self.assertTrue(text.endswith("\n"))
        self.assertNotIn("\r", text)

        # Independent sha256sum -c when GNU coreutils is available (skipped on Windows CI).
        if shutil.which("sha256sum"):
            extracted = self.tmp / "extracted"
            extracted.mkdir()
            with zipfile.ZipFile(zip_path) as zf:
                zf.extractall(extracted)
            proc = subprocess.run(
                ["sha256sum", "-c", "--strict", "SHA256SUMS"],
                cwd=str(extracted),
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("hello-f1-1.0.0.rmod", proc.stdout)

        # Human output carries the bundle record.
        code, human, stderr = self.run_release(mod, archive=True, force=True, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertIn(f"bundle: {zip_path}", human)
        self.assertIn(f"sha256: {zip_sha}", human)
        self.assertIn(f"size: {len(zip_bytes)} bytes", human)
        self.assertIn("entries: 4 (RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, release.json)", human)
        self.assertIn(f"manifest: SHA256SUMS (sha256 {bundle['manifest_sha256']})", human)
        self.assertIn("release: OK (packed)", human)
        self.assertEqual(self.find_stage_dirs(), [])

        # verify-archive: read-only, no MOD_DIR required, no Relink resolver call.
        def _never(_args: object) -> RelinkRepo:
            raise AssertionError("--verify-archive must not resolve a Relink checkout")

        before = self.snapshot(self.tmp)
        code, vout, verr = self.run_release(None, verify_archive=str(zip_path), out=None, resolver=_never)
        self.assertEqual(code, 0, vout + verr)
        self.assertEqual(verr, "")
        self.assertEqual(self.snapshot(self.tmp), before)
        verify_payload = json.loads(vout)
        self.assertEqual(
            list(verify_payload),
            ["tool", "command", "tool_version", "ok", "mode", "bundle", "mod", "archive", "index", "errors", "warnings"],
        )
        self.assertTrue(verify_payload["ok"])
        self.assertEqual(verify_payload["mode"], "verify-archive")
        self.assertEqual(verify_payload["command"], "release")
        self.assertEqual(verify_payload["tool"], f"rmtool {__version__}")
        self.assertEqual(verify_payload["bundle"]["path"], str(zip_path.resolve()))
        self.assertEqual(verify_payload["bundle"]["sha256"], zip_sha)
        self.assertEqual(verify_payload["bundle"]["size"], len(zip_bytes))
        self.assertEqual(verify_payload["bundle"]["entries"], BUNDLE_FIXED)
        self.assertEqual(verify_payload["bundle"]["manifest"], "SHA256SUMS")
        self.assertEqual(verify_payload["bundle"]["manifest_sha256"], bundle["manifest_sha256"])
        self.assertEqual(verify_payload["mod"], {"id": "hello-f1", "version": "1.0.0"})
        self.assertEqual(
            verify_payload["archive"],
            {
                "file": "hello-f1-1.0.0.rmod",
                "sha256": payload["archive"]["sha256"],
                "size": payload["archive"]["size"],
                "signed": False,
                "verified": False,
            },
        )
        self.assertIsNone(verify_payload["index"])
        self.assertEqual(verify_payload["errors"], [])
        self.assertEqual(verify_payload["warnings"], [])

    def test_archive_rebuild_is_byte_identical_and_force_is_required(self) -> None:
        mod = self.write_mod("hello-f1")
        payload, stdout, _stderr = self.build_bundle(mod)
        first = {
            "zip": self.zip_path.read_bytes(),
            "release.json": (self.out / "release.json").read_bytes(),
            "RELEASE.md": (self.out / "RELEASE.md").read_bytes(),
            "rmod": (self.out / "hello-f1-1.0.0.rmod").read_bytes(),
        }
        self.assertEqual(json.loads(first["release.json"]), payload)

        # Existing bundle without --force is refused before any tool runs.
        self.clear_log()
        code, out, err = self.run_release(mod, archive=True)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("output already exists", err)
        self.assertIn("hello-f1-1.0.0.rmod", err)
        self.assertIn("--force", err)
        self.assertEqual(self.log_entries(), [], "overwrite refusal must happen before pack/verify")
        self.assertEqual(self.zip_path.read_bytes(), first["zip"])
        self.assertEqual(self.find_stage_dirs(), [])

        # Same inputs + same --out path + --force => byte-identical bundle and reports.
        code, stdout2, stderr = self.run_release(mod, archive=True, force=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(json.loads(stdout2), payload)
        self.assertEqual(self.zip_path.read_bytes(), first["zip"])
        self.assertEqual((self.out / "release.json").read_bytes(), first["release.json"])
        self.assertEqual((self.out / "RELEASE.md").read_bytes(), first["RELEASE.md"])
        self.assertEqual((self.out / "hello-f1-1.0.0.rmod").read_bytes(), first["rmod"])
        self.assert_verify_ok(self.zip_path)
        self.assertEqual(self.find_stage_dirs(), [])

        # Determinism scope: reports embed the absolute --out path, so a
        # different output directory yields different reports/bundle bytes.
        other_out = self.tmp / "dist-other"
        code, stdout3, stderr = self.run_release(mod, archive=True, out=str(other_out))
        self.assertEqual(code, 0, stderr)
        other_zip = other_out / "hello-f1-1.0.0-release.zip"
        self.assertNotEqual(other_zip.read_bytes(), first["zip"])
        other_payload = json.loads(stdout3)
        self.assertNotEqual(other_payload["bundle"]["sha256"], payload["bundle"]["sha256"])
        self.assert_verify_ok(other_zip)
        # The .rmod bytes are identical; RELEASE.md and release.json differ only
        # through the recorded absolute --out paths.
        other_embedded = as_dict(read_zip(other_zip))
        first_embedded = as_dict(read_zip(self.zip_path))
        self.assertEqual(other_embedded["hello-f1-1.0.0.rmod"], first_embedded["hello-f1-1.0.0.rmod"])
        self.assertNotEqual(other_embedded["RELEASE.md"], first_embedded["RELEASE.md"])
        self.assertNotEqual(other_embedded["release.json"], first_embedded["release.json"])

        # Existing bundle alone (no other targets yet) is refused before pack/verify.
        bundle_only = self.tmp / "dist-bundle-only"
        bundle_only.mkdir(parents=True)
        (bundle_only / "hello-f1-1.0.0-release.zip").write_bytes(b"sentinel")
        self.clear_log()
        code, out, err = self.run_release(mod, archive=True, out=str(bundle_only))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("output already exists", err)
        self.assertIn("hello-f1-1.0.0-release.zip", err)
        self.assertIn("--force", err)
        self.assertEqual(self.log_entries(), [], "bundle overwrite refusal must happen before pack/verify")
        self.assertEqual((bundle_only / "hello-f1-1.0.0-release.zip").read_bytes(), b"sentinel")
        code, _stdout, stderr = self.run_release(mod, archive=True, force=True, out=str(bundle_only))
        self.assertEqual(code, 0, stderr)
        self.assertNotEqual((bundle_only / "hello-f1-1.0.0-release.zip").read_bytes(), b"sentinel")
        self.assert_verify_ok(bundle_only / "hello-f1-1.0.0-release.zip")

        # Changing the mod input changes the bundle.
        self.write_mod("hello-f1", main_lua="-- changed input\nrm.log(0, 'changed')\n")
        code, stdout4, stderr = self.run_release(mod, archive=True, force=True)
        self.assertEqual(code, 0, stderr)
        self.assertNotEqual(self.zip_path.read_bytes(), first["zip"])
        payload4 = json.loads(stdout4)
        self.assertNotEqual(payload4["archive"]["sha256"], payload["archive"]["sha256"])
        self.assertNotEqual(payload4["bundle"]["sha256"], payload["bundle"]["sha256"])
        self.assert_verify_ok(self.zip_path)

    def test_archive_custom_name_and_validation(self) -> None:
        mod = self.write_mod("hello-f1")
        code, stdout, stderr = self.run_release(mod, archive=True, archive_name="custom-bundle.zip")
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        custom = self.out / "custom-bundle.zip"
        self.assertTrue(custom.is_file())
        self.assertFalse(self.zip_path.exists())
        self.assertEqual(payload["bundle"]["path"], str(custom.resolve()))
        self.assertEqual(payload["bundle"]["name"], "custom-bundle.zip")
        self.assert_verify_ok(custom)

        # Existing custom target requires --force; sentinel survives the refusal.
        custom_out = self.tmp / "dist-custom"
        custom_out.mkdir(parents=True)
        custom2 = custom_out / "custom-bundle.zip"
        custom2.write_bytes(b"sentinel")
        self.clear_log()
        code, out, err = self.run_release(
            mod, archive=True, archive_name="custom-bundle.zip", out=str(custom_out)
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("output already exists", err)
        self.assertIn("custom-bundle.zip", err)
        self.assertIn("--force", err)
        self.assertEqual(self.log_entries(), [])
        self.assertEqual(custom2.read_bytes(), b"sentinel")
        code, _out, err = self.run_release(
            mod, archive=True, archive_name="custom-bundle.zip", force=True, out=str(custom_out)
        )
        self.assertEqual(code, 0, err)
        self.assertNotEqual(custom2.read_bytes(), b"sentinel")
        self.assert_verify_ok(custom2)

        # Invalid --archive-name values are fatal before anything runs / any output is created.
        bad_names = [
            ("", "must name a file"),
            ("   ", "must name a file"),
            ("..", "plain file name"),
            ("../evil.zip", "plain file name"),
            ("sub/evil.zip", "plain file name"),
            ("sub\\evil.zip", "plain file name"),
            ("/abs/evil.zip", "plain file name"),
            ("C:evil.zip", "not portable to Windows"),
            ("bad name.zip", "invalid --archive-name"),
            (".hidden.zip", "leading/trailing dots"),
            ("trailing.zip.", "leading/trailing dots"),
            ("CON.zip", "reserved Windows device name"),
            ("bad<name>.zip", "invalid --archive-name"),
            ("x.rmod", "the .rmod extension is reserved"),
            ("release.json", "collides with another release artifact"),
            ("RELEASE.md", "collides with another release artifact"),
            ("index.json", "collides with another release artifact"),
            ("index.json.sig", "collides with another release artifact"),
            ("SHA256SUMS", "collides with another release artifact"),
        ]
        for index, (bad, needle) in enumerate(bad_names):
            out_dir = self.tmp / f"bad-out-{index}"
            self.clear_log()
            code, out, err = self.run_release(
                mod, archive=True, archive_name=bad, out=str(out_dir)
            )
            self.assertEqual(code, 2, f"{bad!r}: {err!r}")
            self.assertEqual(out, "", bad)
            self.assertIn("--archive-name", err, bad)
            self.assertIn(needle, err, bad)
            self.assertFalse(out_dir.exists(), f"{bad!r} must not create --out")
            self.assertEqual(self.log_entries(), [], bad)
            self.assertEqual(self.find_stage_dirs(), [])

        # --archive-name requires --archive (also with --report-only).
        for overrides in ({"archive_name": "x.zip"}, {"archive_name": "x.zip", "report_only": True}):
            out_dir = self.tmp / "unused-name-out"
            code, out, err = self.run_release(mod, out=str(out_dir), **overrides)
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("--archive-name requires --archive", err)
            self.assertFalse(out_dir.exists())
            self.assertEqual(self.log_entries(), [])

        # A directory at the bundle path cannot be overwritten, even with --force.
        dir_target = self.tmp / "dist-dir" / "hello-f1-1.0.0-release.zip"
        dir_target.mkdir(parents=True)
        for force in (False, True):
            self.clear_log()
            code, out, err = self.run_release(
                mod, archive=True, force=force, out=str(self.tmp / "dist-dir")
            )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("output path is a directory", err)
            self.assertTrue(dir_target.is_dir())
            self.assertEqual(self.log_entries(), [])
        self.assertEqual(self.find_stage_dirs(), [])

    def test_report_only_with_archive_is_fatal(self) -> None:
        mod = self.write_mod("hello-f1")
        for overrides in (
            {"report_only": True, "archive": True},
            {"report_only": True, "archive": True, "archive_name": "x.zip"},
            {"report_only": True, "archive": True, "with_index": True},
        ):
            self.clear_log()
            code, out, err = self.run_release(mod, **overrides)
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("--report-only", err)
            self.assertTrue("--archive" in err or "--with-index" in err, err)
            self.assertFalse(self.out.exists())
            self.assertEqual(self.log_entries(), [])
            self.assertEqual(self.find_stage_dirs(), [])

    def test_default_release_stays_unchanged_without_flag(self) -> None:
        mod = self.write_mod("hello-f1")
        code, stdout, stderr = self.run_release(mod)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(
            list(payload),
            [
                "tool", "command", "tool_version", "ok", "mode", "mod", "checks",
                "archive", "errors", "warnings", "manual_checklist",
            ],
        )
        self.assertNotIn("bundle", payload)
        self.assertEqual(
            sorted(path.name for path in self.out.iterdir()),
            ["RELEASE.md", "hello-f1-1.0.0.rmod", "release.json"],
        )
        code, out, err = self.verify(self.zip_path)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("archive not found", err)

    # ------------------------------------------------------------------ signed / index variants

    def test_archive_signed_with_and_without_pub(self) -> None:
        mod = self.write_mod("hello-f1")
        key, pub = self.keygen()
        code, stdout, stderr = self.run_release(mod, archive=True, key=str(key), pub=str(pub))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["archive"]["signed"])
        self.assertTrue(payload["archive"]["verified"])
        self.assertEqual(payload["warnings"], [])
        self.assertTrue(payload["bundle"]["entries"] == BUNDLE_FIXED)
        first_zip = self.zip_path.read_bytes()
        # Fake upstream signing is deterministic (real Ed25519 is too): the
        # signed bundle is byte-identical on a --force rebuild.
        code, _stdout, stderr = self.run_release(mod, archive=True, key=str(key), pub=str(pub), force=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.zip_path.read_bytes(), first_zip)

        verified = self.assert_verify_ok(self.zip_path)
        self.assertTrue(verified["archive"]["signed"])
        self.assertTrue(verified["archive"]["verified"])
        self.assertTrue(any("--verify-archive checks the manifest only" in item for item in verified["warnings"]))
        self.assertFalse(any("not independently verified at release time" in item for item in verified["warnings"]))

        # --key without --pub: signed, not independently verified (existing warning),
        # and verify-archive repeats that fact without failing.
        key_only_out = self.tmp / "dist-key-only"
        code, stdout, stderr = self.run_release(mod, archive=True, key=str(key), out=str(key_only_out))
        self.assertEqual(code, 0, stderr)
        key_only = json.loads(stdout)
        self.assertTrue(key_only["archive"]["signed"])
        self.assertFalse(key_only["archive"]["verified"])
        self.assertTrue(
            any("signature not independently verified" in item for item in key_only["warnings"]),
            key_only["warnings"],
        )
        key_only_zip = key_only_out / "hello-f1-1.0.0-release.zip"
        self.assert_verify_ok(key_only_zip)
        verified_key_only = json.loads(self.verify(key_only_zip)[1])
        self.assertTrue(verified_key_only["archive"]["signed"])
        self.assertFalse(verified_key_only["archive"]["verified"])
        self.assertTrue(
            any("not independently verified at release time" in item for item in verified_key_only["warnings"]),
            verified_key_only["warnings"],
        )
        last_verify = [entry for entry in self.log_entries() if entry[0] == "verify"][-1]
        self.assertNotIn("--ed25519-pub", last_verify)

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_archive_with_index_and_signed_index(self) -> None:
        mod = self.write_mod("hello-f1")
        key, pub = self.keygen()
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(
                mod, archive=True, with_index=True, key=str(key), pub=str(pub)
            )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(
            list(payload),
            [
                "tool", "command", "tool_version", "ok", "mode", "mod", "checks",
                "archive", "errors", "warnings", "manual_checklist", "index", "bundle",
            ],
        )
        expected_entries = [
            "RELEASE.md",
            "SHA256SUMS",
            "hello-f1-1.0.0.rmod",
            "index.json",
            "index.json.sig",
            "release.json",
        ]
        self.assertEqual(payload["bundle"]["entries"], expected_entries)
        self.assertEqual(
            sorted(path.name for path in self.out.iterdir()),
            [
                "RELEASE.md",
                "hello-f1-1.0.0-release.zip",
                "hello-f1-1.0.0.rmod",
                "index.json",
                "index.json.sig",
                "release.json",
            ],
        )
        index_path = self.out / "index.json"
        sig_path = self.out / "index.json.sig"
        _verify_index_signature_independent(self, index_path, sig_path, pub)

        embedded = as_dict(read_zip(self.zip_path))
        self.assertEqual(embedded["index.json"], index_path.read_bytes())
        self.assertEqual(embedded["index.json.sig"], sig_path.read_bytes())
        self.assertEqual(embedded["hello-f1-1.0.0.rmod"], (self.out / "hello-f1-1.0.0.rmod").read_bytes())
        embedded_release = json.loads(embedded["release.json"])
        self.assertNotIn("bundle", embedded_release)
        self.assertEqual(
            embedded_release, {key: value for key, value in payload.items() if key != "bundle"}
        )
        self.assertEqual(embedded_release["index"]["entries"], payload["index"]["entries"])
        self.assertEqual(embedded_release["index"]["entries"], payload["index"]["entries"])
        self.assertIn(b"ed25519:", embedded["index.json.sig"])

        verified = self.assert_verify_ok(self.zip_path)
        self.assertEqual(
            verified["index"],
            {"file": "index.json", "count": 1, "signed": True, "signature": "index.json.sig"},
        )
        self.assertTrue(verified["archive"]["signed"])
        self.assertTrue(verified["archive"]["verified"])
        self.assertTrue(any("archive is signed (ed25519)" in item for item in verified["warnings"]))
        self.assertTrue(any("index signature (index.json.sig) is checked for format only" in item for item in verified["warnings"]))

        # Deterministic rebuild with the same key: byte-identical bundle.
        first_zip = self.zip_path.read_bytes()
        with mock.patch.dict(os.environ, env):
            code, stdout2, stderr = self.run_release(
                mod, archive=True, with_index=True, key=str(key), pub=str(pub), force=True
            )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.zip_path.read_bytes(), first_zip)
        self.assertEqual(json.loads(stdout2), payload)
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index", "pack", "verify", "index"])

        # --archive --with-index --key (no --pub): signed archive + signed index,
        # archive not independently verified; still verifies structurally.
        no_pub_out = self.tmp / "dist-index-nopub"
        code, stdout3, stderr = self.run_release(
            mod, archive=True, with_index=True, key=str(key), out=str(no_pub_out)
        )
        self.assertEqual(code, 0, stderr)
        no_pub = json.loads(stdout3)
        self.assertTrue(no_pub["archive"]["signed"])
        self.assertFalse(no_pub["archive"]["verified"])
        self.assertEqual(no_pub["bundle"]["entries"], expected_entries)
        no_pub_verify = self.assert_verify_ok(no_pub_out / "hello-f1-1.0.0-release.zip")
        self.assertTrue(no_pub_verify["index"]["signed"])
        self.assertTrue(no_pub_verify["archive"]["signed"])
        self.assertFalse(no_pub_verify["archive"]["verified"])

    def test_archive_with_index_unsigned(self) -> None:
        mod = self.write_mod("hello-f1")
        code, stdout, stderr = self.run_release(mod, archive=True, with_index=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(
            payload["bundle"]["entries"],
            ["RELEASE.md", "SHA256SUMS", "hello-f1-1.0.0.rmod", "index.json", "release.json"],
        )
        self.assertIsNone(payload["index"]["signature"])
        embedded = as_dict(read_zip(self.zip_path))
        self.assertEqual(embedded["index.json"], (self.out / "index.json").read_bytes())
        self.assertNotIn("index.json.sig", embedded)
        verified = self.assert_verify_ok(self.zip_path)
        self.assertEqual(
            verified["index"],
            {"file": "index.json", "count": 1, "signed": False, "signature": None},
        )
        self.assertEqual(verified["warnings"], [])

    # ------------------------------------------------------------------ failure policy

    def test_index_failure_leaves_no_bundle_and_explains(self) -> None:
        mod = self.write_mod("hello-f1")
        self.out.mkdir(parents=True)
        # A stale invalid archive in --out makes upstream pack index skip it and exit 1.
        (self.out / "bad-old.rmod").write_text("not an archive", encoding="utf-8")
        code, stdout, stderr = self.run_release(mod, archive=True, with_index=True)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        self.assertIsNotNone(payload["archive"])
        self.assertIsNone(payload["bundle"])
        self.assertEqual(payload["index"]["returncode"], 1)
        self.assertTrue(
            any("bundle: not created because the release did not succeed" in item for item in payload["errors"]),
            payload["errors"],
        )
        self.assertTrue(any("upstream skipped 1 invalid archive(s)" in item for item in payload["errors"]))
        # Existing --with-index failure policy: archive + index + reports are kept, no ZIP.
        self.assertEqual(
            sorted(path.name for path in self.out.iterdir()),
            ["RELEASE.md", "bad-old.rmod", "hello-f1-1.0.0.rmod", "index.json", "release.json"],
        )
        self.assertFalse(self.zip_path.exists())
        self.assertEqual(json.loads((self.out / "release.json").read_text(encoding="utf-8")), payload)
        markdown = (self.out / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("## Errors", markdown)
        self.assertIn("bundle: not created because the release did not succeed", markdown)
        self.assertIn("release: FAILED", release.format_text(payload))
        self.assertEqual(self.find_stage_dirs(), [])
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index"])

        # Once the interfering archive is gone, --force produces the bundle.
        (self.out / "bad-old.rmod").unlink()
        code, stdout2, stderr = self.run_release(mod, archive=True, with_index=True, force=True)
        self.assertEqual(code, 0, stderr)
        payload2 = json.loads(stdout2)
        self.assertTrue(payload2["ok"])
        self.assertIsNotNone(payload2["bundle"])
        self.assertTrue(self.zip_path.is_file())
        self.assert_verify_ok(self.zip_path)

        # Index signing failure is also an index failure: no bundle, archive/index kept.
        key, pub = self.keygen()
        sign_out = self.tmp / "dist-sign-fail"
        with mock.patch(
            "rmtool.distribution.sign_index_file", side_effect=RuntimeError("simulated index signing failure")
        ):
            code, stdout3, stderr = self.run_release(
                mod, archive=True, with_index=True, key=str(key), pub=str(pub), out=str(sign_out)
            )
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload3 = json.loads(stdout3)
        self.assertFalse(payload3["ok"])
        self.assertIsNone(payload3["bundle"])
        self.assertTrue(any("simulated index signing failure" in item for item in payload3["errors"]), payload3["errors"])
        self.assertTrue(
            any("bundle: not created because the release did not succeed" in item for item in payload3["errors"])
        )
        self.assertFalse((sign_out / "hello-f1-1.0.0-release.zip").exists())
        self.assertFalse((sign_out / "index.json.sig").exists())
        self.assertTrue((sign_out / "hello-f1-1.0.0.rmod").is_file())
        self.assertTrue((sign_out / "index.json").is_file())
        self.assertTrue((sign_out / "release.json").is_file())
        self.assertEqual(self.find_stage_dirs(), [])

    def test_validation_verify_and_pack_failures_leave_no_bundle(self) -> None:
        # Validation failure: exit 1, nothing published, bundle stays null.
        bad = self.write_mod("hello-f1", game="1.3.0")
        code, stdout, stderr = self.run_release(bad, archive=True)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        self.assertIsNone(payload["archive"])
        self.assertIsNone(payload["bundle"])
        self.assertTrue(payload["errors"])
        self.assertFalse(self.out.exists(), "a failed validation must not create --out")
        self.assertEqual(self.find_stage_dirs(), [])
        self.assertEqual(self.log_entries(), [], "pack must not run after a failed validation")

        # Verification failure (wrong public key): exit 1, nothing published.
        good = self.write_mod("hello-f1")
        key, _pub = self.keygen("keys-a")
        _other_key, wrong_pub = self.keygen("keys-b")
        out_verify = self.tmp / "dist-verify-fail"
        code, stdout, stderr = self.run_release(
            good, archive=True, key=str(key), pub=str(wrong_pub), out=str(out_verify)
        )
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["archive"])
        self.assertIsNone(payload["bundle"])
        self.assertTrue(any(item.startswith("verify: ") for item in payload["errors"]))
        self.assertFalse(out_verify.exists())
        self.assertEqual(self.find_stage_dirs(), [])

        # Pack failure: fatal 2, no out dir, no bundle, stage cleaned.
        out_pack = self.tmp / "dist-pack-fail"
        with mock.patch.dict(os.environ, {"STUB_PACK_FAIL": "1", "STUB_PACK_PARTIAL": "1"}):
            code, stdout, stderr = self.run_release(good, archive=True, out=str(out_pack))
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("pack failed", stderr)
        self.assertFalse(out_pack.exists())
        self.assertEqual(self.find_stage_dirs(), [])

        # Bundle build failure: the staged ZIP is cleaned up and nothing is
        # published (no partial archive, no reports, no output dir).
        out_bundle = self.tmp / "dist-bundle-fail"
        self.clear_log()
        with mock.patch("rmtool.release.zipfile.ZipFile", side_effect=OSError("disk full")):
            code, stdout, stderr = self.run_release(good, archive=True, out=str(out_bundle), resolver=lambda _a: self.repo)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("bundle: failed to write", stderr)
        self.assertIn("disk full", stderr)
        self.assertFalse(out_bundle.exists(), "a failed bundle build must not publish anything")
        self.assertEqual(self.find_stage_dirs(), [])
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify"])

        # --with-index + bundle build failure: archive/index remain (existing
        # with-index policy), but reports and the release ZIP are not published.
        out_bundle_idx = self.tmp / "dist-bundle-index-fail"
        with mock.patch("rmtool.release.zipfile.ZipFile", side_effect=OSError("disk full")):
            code, stdout, stderr = self.run_release(
                good, archive=True, with_index=True, out=str(out_bundle_idx)
            )
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("bundle: failed to write", stderr)
        self.assertFalse((out_bundle_idx / "hello-f1-1.0.0-release.zip").exists())
        self.assertFalse((out_bundle_idx / "release.json").exists())
        self.assertTrue((out_bundle_idx / "hello-f1-1.0.0.rmod").is_file())
        self.assertTrue((out_bundle_idx / "index.json").is_file())
        self.assertEqual(self.find_stage_dirs(), [])

    # ------------------------------------------------------------------ inclusion / exclusion

    def test_bundle_excludes_secrets_keys_temp_stale_and_outside_files(self) -> None:
        mod = self.write_mod("hello-f1")
        other = self.write_mod("other-mod", root=self.tmp / "other-mods", version="2.0.0")
        key, pub = self.keygen()
        (self.tmp / "outside-secret.txt").write_text("outside secret: do not bundle\n", encoding="utf-8")
        self.out.mkdir(parents=True)
        # Stray/stale/secret files in --out that this run did not produce.
        shutil.copyfile(key, self.out / "stray-ed25519.key")
        (self.out / "secret.env").write_text("API_TOKEN=super-secret\n", encoding="utf-8")
        (self.out / "notes.txt").write_text("notes to self\n", encoding="utf-8")
        (self.out / "temp.part").write_text("partial temp file\n", encoding="utf-8")
        (self.out / ".hidden").write_text("hidden\n", encoding="utf-8")
        (self.out / "index.json").write_text('{"format": 1, "mods": [], "stale": true}\n', encoding="utf-8")
        self.pack_external(other, self.out / "other-mod-2.0.0.rmod")
        (self.out / "old-release.zip").write_bytes(b"old stale bundle")

        # Sign with the private key stored inside --out: it must still be excluded.
        code, stdout, stderr = self.run_release(
            mod, archive=True, key=str(self.out / "stray-ed25519.key"), pub=str(pub)
        )
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["bundle"]["entries"], BUNDLE_FIXED)
        self.assertTrue(payload["archive"]["signed"])
        self.assertTrue(payload["archive"]["verified"])
        raw_zip = self.zip_path.read_bytes()
        private_bytes = key.read_bytes()
        for forbidden in (
            private_bytes,
            b"PRIVATE KEY",
            b"FAKE-PRIVATE",
            b"API_TOKEN",
            b"super-secret",
            b"notes to self",
            b"partial temp file",
            b"outside secret",
            b"other-mod-2.0.0.rmod",
            b"old stale bundle",
        ):
            self.assertNotIn(forbidden, raw_zip, f"bundle must not contain {forbidden!r}")
        with zipfile.ZipFile(self.zip_path) as zf:
            self.assertEqual(zf.namelist(), BUNDLE_FIXED)
        # Stale/secret files remain untouched in --out; they are simply not bundled.
        self.assertTrue((self.out / "stray-ed25519.key").is_file())
        self.assertTrue((self.out / "other-mod-2.0.0.rmod").is_file())
        self.assertEqual((self.out / "index.json").read_text(encoding="utf-8"), '{"format": 1, "mods": [], "stale": true}\n')
        self.assert_verify_ok(self.zip_path)

        # --with-index indexes the whole --out dir (existing behavior) but the
        # bundle still carries only this release's artifacts; verify accepts an
        # index.json that lists other archives, with a warning explaining it.
        idx_out = self.tmp / "dist-mixed-index"
        idx_out.mkdir(parents=True)
        self.pack_external(other, idx_out / "other-mod-2.0.0.rmod")
        code, stdout, stderr = self.run_release(mod, archive=True, with_index=True, out=str(idx_out))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["index"]["count"], 2)
        self.assertEqual(
            [entry["file"] for entry in payload["index"]["entries"]],
            ["hello-f1-1.0.0.rmod", "other-mod-2.0.0.rmod"],
        )
        self.assertEqual(
            payload["bundle"]["entries"],
            ["RELEASE.md", "SHA256SUMS", "hello-f1-1.0.0.rmod", "index.json", "release.json"],
        )
        self.assertTrue(
            any("index.json lists 2 archive(s)" in item and "contains only hello-f1-1.0.0.rmod" in item for item in payload["warnings"]),
            payload["warnings"],
        )
        mixed_zip = idx_out / "hello-f1-1.0.0-release.zip"
        with zipfile.ZipFile(mixed_zip) as zf:
            self.assertNotIn("other-mod-2.0.0.rmod", zf.namelist())
        index_doc = json.loads((idx_out / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [entry["file"] for entry in index_doc["mods"]],
            ["hello-f1-1.0.0.rmod", "other-mod-2.0.0.rmod"],
        )
        verified = self.assert_verify_ok(mixed_zip)
        self.assertEqual(verified["index"]["count"], 2)
        self.assertEqual(verified["errors"], [])

    # ------------------------------------------------------------------ verify: content tampering

    def test_verify_detects_artifact_tampering(self) -> None:
        self.build_bundle()
        first_sha = hashlib.sha256(self.zip_path.read_bytes()).hexdigest()

        # a) Flip a byte in the bundled .rmod; manifest untouched.
        def flip_rmod(data: dict[str, bytearray]) -> None:
            data["hello-f1-1.0.0.rmod"][10] ^= 0x01

        tampered = self.tampered(flip_rmod, rehash=False)
        self.assertNotEqual(hashlib.sha256(tampered.read_bytes()).hexdigest(), first_sha)
        payload = self.assert_verify_fails(tampered, "SHA256SUMS: sha256 mismatch for 'hello-f1-1.0.0.rmod'")
        self.assertNotEqual(payload["bundle"]["sha256"], first_sha)
        self.assertEqual(payload["mod"], {"id": "hello-f1", "version": "1.0.0"})

        # b) Tamper RELEASE.md without updating SHA256SUMS.
        def edit_markdown(data: dict[str, bytearray]) -> None:
            data["RELEASE.md"] = bytearray(bytes(data["RELEASE.md"]) + b"\nforged line\n")

        tampered = self.tampered(edit_markdown, rehash=False)
        self.assert_verify_fails(tampered, "SHA256SUMS: sha256 mismatch for 'RELEASE.md'")

        # c) Tamper release.json (archive sha256) and update SHA256SUMS so the
        # manifest is self-consistent: cross-file checks must still catch it.
        def bad_archive_sha(data: dict[str, bytearray]) -> None:
            record = json.loads(bytes(data["release.json"]).decode("utf-8"))
            record["archive"]["sha256"] = "0" * 64
            data["release.json"] = bytearray(json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8") + b"\n")

        tampered = self.tampered(bad_archive_sha, rehash=True)
        payload = self.assert_verify_fails(tampered, "archive: release.json sha256")
        # The manifest itself is consistent; only the cross-file check fails.
        self.assertFalse(any("SHA256SUMS:" in item for item in payload["errors"]), payload["errors"])

        def bad_archive_size(data: dict[str, bytearray]) -> None:
            record = json.loads(bytes(data["release.json"]).decode("utf-8"))
            record["archive"]["size"] = 1
            data["release.json"] = bytearray(json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8") + b"\n")

        tampered = self.tampered(bad_archive_size, rehash=True)
        payload = self.assert_verify_fails(tampered, "archive: release.json size")
        self.assertFalse(any("SHA256SUMS:" in item for item in payload["errors"]), payload["errors"])

        # d) Remove the .rmod entry and regenerate the manifest.
        def drop_rmod(data: dict[str, bytearray]) -> None:
            del data["hello-f1-1.0.0.rmod"]

        tampered = self.tampered(drop_rmod, rehash=True)
        self.assert_verify_fails(tampered, "bundle must contain exactly one .rmod entry, found 0")

        # e) Add an unexpected (secret-looking) entry; even with a matching
        # SHA256SUMS it must be rejected.
        def add_extra(data: dict[str, bytearray]) -> None:
            data["notes.txt"] = bytearray(b"extra file\n")

        tampered = self.tampered(add_extra, rehash=True)
        payload = self.assert_verify_fails(tampered, "unexpected entry in bundle: 'notes.txt'")
        self.assertIn("notes.txt", payload["bundle"]["entries"])

        # f) Replace the .rmod with a different archive + matching manifest:
        # recorded sha256/size no longer match the bytes.
        def swap_rmod(data: dict[str, bytearray]) -> None:
            data["hello-f1-1.0.0.rmod"] = bytearray(b'{"format": 1, "evil": true}')

        tampered = self.tampered(swap_rmod, rehash=True)
        payload = self.assert_verify_fails(tampered, "archive: release.json sha256")
        self.assertFalse(any("SHA256SUMS:" in item for item in payload["errors"]), payload["errors"])

    def test_verify_detects_malformed_or_unsafe_structure(self) -> None:
        self.build_bundle()
        base = as_dict(read_zip(self.zip_path))

        # Unsafe entry names: traversal, absolute, backslash, nested path.
        for evil in ("../evil.txt", "/etc/passwd", "sub/evil.txt", "sub\\evil.txt", "..", "."):
            bad = dict(base)
            bad[evil] = b"evil\n"
            bad = with_manifest(bad)
            self._case += 1
            target = self.tmp / "tampered" / f"unsafe-{self._case}.zip"
            write_zip(target, ordered(bad))
            self.assert_verify_fails(target, "unsafe entry name in bundle")

        # Directory entry and symlink entry.
        target = self.tmp / "tampered" / "directory-entry.zip"
        with zipfile.ZipFile(target, "w") as zf:
            for name, data in ordered(base):
                zf.writestr(name, data)
            info = zipfile.ZipInfo("subdir/")
            info.external_attr = 0o40755 << 16
            zf.writestr(info, b"")
        self.assert_verify_fails(target, "directory entry in bundle")

        target = self.tmp / "tampered" / "symlink-entry.zip"
        with zipfile.ZipFile(target, "w") as zf:
            for name, data in ordered(base):
                zf.writestr(name, data)
            info = zipfile.ZipInfo("link")
            info.external_attr = 0o120777 << 16
            zf.writestr(info, b"hello-f1-1.0.0.rmod")
        self.assert_verify_fails(target, "non-regular entry in bundle")

        # Duplicate entry names.
        target = self.tmp / "tampered" / "duplicate-entry.zip"
        with warnings.catch_warnings():
            # zipfile warns about duplicate names; the verifier must reject them.
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(target, "w") as zf:
                for name, data in ordered(base):
                    zf.writestr(name, data)
                zf.writestr("RELEASE.md", base["RELEASE.md"])
        self.assert_verify_fails(target, "duplicate entry in bundle: 'RELEASE.md'")

        # Manifest problems.
        def _write_manifest(name: str, manifest: bytes) -> Path:
            data = dict(base)
            data["SHA256SUMS"] = manifest
            target_path = self.tmp / "tampered" / name
            write_zip(target_path, ordered(data))
            return target_path

        ordered_lines = manifest_for(base).decode("utf-8").splitlines(keepends=True)
        swapped = "".join([ordered_lines[1], ordered_lines[0], *ordered_lines[2:]]).encode("utf-8")
        self.assert_verify_fails(_write_manifest("unsorted.zip", swapped), "entries are not sorted by file name")

        # Manifest lists itself.
        with_self = manifest_for(base) + f"{'a' * 64}  SHA256SUMS\n".encode("utf-8")
        self.assert_verify_fails(_write_manifest("self-listed.zip", with_self), "the manifest must not list itself")

        # Manifest misses an entry.
        missing_line = "".join(line for line in ordered_lines if not line.endswith("  RELEASE.md\n")).encode("utf-8")
        self.assert_verify_fails(_write_manifest("missing-line.zip", missing_line), "no checksum for entry 'RELEASE.md'")

        # Manifest lists an entry that is not in the bundle.
        extra_line = manifest_for(base) + f"{'b' * 64}  ghost.txt\n".encode("utf-8")
        self.assert_verify_fails(_write_manifest("ghost-line.zip", extra_line), "checksum for unknown entry 'ghost.txt'")

        # Malformed and CRLF manifest bytes.
        self.assert_verify_fails(_write_manifest("garbage.zip", b"not a checksum line\n"), "malformed line 1")
        self.assert_verify_fails(
            _write_manifest("crlf.zip", manifest_for(base).replace(b"\n", b"\r\n")), "CR characters are not allowed"
        )
        self.assert_verify_fails(_write_manifest("no-newline.zip", manifest_for(base).rstrip(b"\n")), "missing trailing newline")

        # release.json problems (rehashed so only the content check fails).
        def _edit_record(name: str, mutate: object) -> Path:
            data = dict(base)
            record = json.loads(data["release.json"].decode("utf-8"))
            mutate(record)  # type: ignore[operator]
            data["release.json"] = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
            data = with_manifest(data)
            target_path = self.tmp / "tampered" / name
            write_zip(target_path, ordered(data))
            return target_path

        def set_ok_false(record: dict) -> None:
            record["ok"] = False

        self.assert_verify_fails(_edit_record("ok-false.zip", set_ok_false), "release is not marked ok")

        def set_report_mode(record: dict) -> None:
            record["mode"] = "report"

        self.assert_verify_fails(_edit_record("report-mode.zip", set_report_mode), "mode is not 'pack'")

        def set_bundle_record(record: dict) -> None:
            record["bundle"] = {"sha256": "0" * 64}

        self.assert_verify_fails(
            _edit_record("bundle-inside.zip", set_bundle_record), "must not carry a 'bundle' record"
        )

        def bad_signed(record: dict) -> None:
            record["archive"]["signed"] = False
            record["archive"]["verified"] = True

        self.assert_verify_fails(
            _edit_record("verified-without-signed.zip", bad_signed),
            "archive.verified=true requires archive.signed=true",
        )

        # Non-JSON / non-object release.json.
        data = dict(base)
        data["release.json"] = b"not json\n"
        data = with_manifest(data)
        target = self.tmp / "tampered" / "bad-release-json.zip"
        write_zip(target, ordered(data))
        self.assert_verify_fails(target, "release.json: invalid JSON")

        data = dict(base)
        data["release.json"] = b"[]\n"
        data = with_manifest(data)
        target = self.tmp / "tampered" / "list-release-json.zip"
        write_zip(target, ordered(data))
        self.assert_verify_fails(target, "release.json: expected a JSON object")

        # archive.path must name a .rmod file and match the bundled entry.  The
        # publisher's recorded absolute directory is informational; only the
        # basename is matched against the flat bundle entry.
        def bad_archive_path(record: dict) -> None:
            record["archive"]["path"] = "/etc/passwd"

        self.assert_verify_fails(
            _edit_record("bad-archive-path.zip", bad_archive_path), "does not name a .rmod file"
        )

        def wrong_archive_name(record: dict) -> None:
            record["archive"]["path"] = "/tmp/other-9.9.9.rmod"

        self.assert_verify_fails(
            _edit_record("wrong-archive-name.zip", wrong_archive_name),
            "release.json records 'other-9.9.9.rmod'",
        )

    def test_verify_detects_corrupt_zip(self) -> None:
        self.build_bundle()
        raw = self.zip_path.read_bytes()
        rmod = (self.out / "hello-f1-1.0.0.rmod").read_bytes()

        # Flip a byte inside the stored .rmod payload (CRC must fail; exit 1, not 2).
        directory = self.tmp / "tampered"
        directory.mkdir(exist_ok=True)
        offset = raw.find(rmod)
        self.assertGreater(offset, 0)
        corrupted = bytearray(raw)
        corrupted[offset + 5] ^= 0xFF
        target = directory / "corrupt-crc.zip"
        target.write_bytes(bytes(corrupted))
        payload = self.assert_verify_fails(target, "cannot read entry 'hello-f1-1.0.0.rmod'")
        self.assertTrue(any("Bad CRC-32" in item for item in payload["errors"]), payload["errors"])

        # Truncated / non-ZIP input is a verification failure (exit 1) too.
        target = directory / "truncated.zip"
        target.write_bytes(raw[: len(raw) // 2])
        self.assert_verify_fails(target, "not a valid zip archive")

        target = directory / "not-a-zip.zip"
        target.write_text("this is not a zip", encoding="utf-8")
        self.assert_verify_fails(target, "not a valid zip archive")

    def test_verify_detects_index_tampering(self) -> None:
        self.build_bundle(with_index=True)
        base = as_dict(read_zip(self.zip_path))
        self.assertIn("index.json", base)

        def _rewrite(name: str, mutate: object) -> Path:
            data = dict(base)
            mutate(data)  # type: ignore[operator]
            data = with_manifest(data)
            target = self.tmp / "tampered" / name
            write_zip(target, ordered(data))
            return target

        # index.json entry sha256 changed + manifest rehashed: index cross-checks fail.
        def bad_index_entry(data: dict[str, bytes]) -> None:
            doc = json.loads(data["index.json"].decode("utf-8"))
            doc["mods"][0]["sha256"] = "0" * 64
            data["index.json"] = json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8") + b"\n"

        payload = self.assert_verify_fails(
            _rewrite("bad-index-entry.zip", bad_index_entry),
            "release.json: index.entries do not match index.json",
            "index.json: sha256 for 'hello-f1-1.0.0.rmod' does not match the bundled archive",
        )
        self.assertFalse(any("SHA256SUMS:" in item for item in payload["errors"]), payload["errors"])
        self.assertEqual(payload["index"], {"file": "index.json", "count": 1, "signed": False, "signature": None})

        # index.json present in the bundle but no index record in release.json.
        def drop_index_record(data: dict[str, bytes]) -> None:
            record = json.loads(data["release.json"].decode("utf-8"))
            record.pop("index", None)
            data["release.json"] = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"

        self.assert_verify_fails(
            _rewrite("index-without-record.zip", drop_index_record),
            "bundle contains index.json but release.json has no index record",
        )

        # index record present but index.json missing from the bundle.
        def drop_index_file(data: dict[str, bytes]) -> None:
            del data["index.json"]

        self.assert_verify_fails(
            _rewrite("record-without-index.zip", drop_index_file),
            "index record is present but the bundle has no index.json",
        )

        # index.json.sig without index.json.
        def sig_without_index(data: dict[str, bytes]) -> None:
            del data["index.json"]
            data["index.json.sig"] = b"ed25519:" + b"A" * 86 + b"==\n"

        self.assert_verify_fails(
            _rewrite("sig-without-index.zip", sig_without_index), "index.json.sig: present without index.json"
        )

        # A bundle with index.json that lists a non-bundled archive still passes
        # (documented --with-index behavior: the whole --out dir is indexed).
        other = self.write_mod("other-mod", root=self.tmp / "other-mods", version="2.0.0")
        mixed_out = self.tmp / "dist-mixed"
        mixed_out.mkdir(parents=True)
        self.pack_external(other, mixed_out / "other-mod-2.0.0.rmod")
        code, _stdout, stderr = self.run_release(self.tmp / "mods" / "hello-f1", archive=True, with_index=True, out=str(mixed_out))
        self.assertEqual(code, 0, stderr)
        mixed = self.assert_verify_ok(mixed_out / "hello-f1-1.0.0-release.zip")
        self.assertEqual(mixed["index"]["count"], 2)

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_verify_signed_index_format_checks(self) -> None:
        mod = self.write_mod("hello-f1")
        key, pub = self.keygen()
        code, _stdout, stderr = self.run_release(
            mod, archive=True, with_index=True, key=str(key), pub=str(pub)
        )
        self.assertEqual(code, 0, stderr)
        base = as_dict(read_zip(self.zip_path))

        def bad_sig(data: dict[str, bytes]) -> None:
            data["index.json.sig"] = b"garbage\n"

        data = dict(base)
        bad_sig(data)
        data = with_manifest(data)
        target = self.tmp / "tampered" / "bad-index-sig.zip"
        write_zip(target, ordered(data))
        payload = self.assert_verify_fails(target, "index.json.sig: invalid index signature")
        self.assertEqual(payload["index"]["signed"], True)
        self.assertEqual(payload["index"]["signature"], "index.json.sig")

        def sig_missing(data: dict[str, bytes]) -> None:
            del data["index.json.sig"]

        data = dict(base)
        sig_missing(data)
        data = with_manifest(data)
        target = self.tmp / "tampered" / "missing-index-sig.zip"
        write_zip(target, ordered(data))
        self.assert_verify_fails(
            target,
            "index.signature is recorded but the bundle has no index.json.sig",
        )

        # A valid index signature still passes the read-only structural check;
        # the warning says the cryptographic check belongs to install/verify.
        verified = self.assert_verify_ok(self.zip_path)
        self.assertTrue(any("index signature (index.json.sig) is checked for format only" in item for item in verified["warnings"]))
        _verify_index_signature_independent(self, self.out / "index.json", self.out / "index.json.sig", pub)

    # ------------------------------------------------------------------ verify: CLI paths / MOD_DIR / output

    def test_verify_cli_output_human_and_mod_crosscheck(self) -> None:
        mod = self.write_mod("hello-f1")
        self.build_bundle(mod)

        verified = self.assert_verify_ok(self.zip_path, mod=str(mod))
        self.assertEqual(verified["mod"], {"id": "hello-f1", "version": "1.0.0"})

        # MOD_DIR cross-check: same id, different version -> exit 1, error explains.
        other_version = self.write_mod("hello-f1", root=self.tmp / "other", version="2.0.0")
        payload = self.assert_verify_fails(
            self.zip_path, "mod mismatch", "version '1.0.0'", "2.0.0", mod=str(other_version)
        )
        self.assertIn(str(other_version.resolve()), "\n".join(payload["errors"]))

        # Different id -> exit 1.
        other_id = self.write_mod("other-id", root=self.tmp / "other")
        self.assert_verify_fails(self.zip_path, "mod mismatch", "other-id", mod=str(other_id))

        # MOD_DIR without mod.ini: cross-check skipped with a warning, still valid.
        empty = self.tmp / "empty-dir"
        empty.mkdir()
        before = self.snapshot(self.tmp)
        code, stdout, stderr = self.verify(self.zip_path, mod=str(empty))
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(stderr, "")
        warning_payload = json.loads(stdout)
        self.assertTrue(warning_payload["ok"])
        self.assertTrue(
            any("mod identity cross-check skipped" in item for item in warning_payload["warnings"]),
            warning_payload["warnings"],
        )
        self.assertEqual(self.snapshot(self.tmp), before)

        # Human output (valid + failing).
        code, human, stderr = self.run_release(None, verify_archive=str(self.zip_path), out=None, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertIn(f"verify-archive: {self.zip_path}", human)
        self.assertIn(f"sha256: {hashlib.sha256(self.zip_path.read_bytes()).hexdigest()}", human)
        self.assertIn("entries: 4 (RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, release.json)", human)
        self.assertIn("mod: hello-f1 1.0.0", human)
        self.assertIn("archive: hello-f1-1.0.0.rmod (sha256 ", human)
        self.assertIn("unsigned)", human)
        self.assertIn("index: none", human)
        self.assertIn("verify-archive: OK", human)

        def flip_rmod(data: dict[str, bytearray]) -> None:
            data["hello-f1-1.0.0.rmod"][10] ^= 0x01

        tampered = self.tampered(flip_rmod, rehash=False)
        code, human, stderr = self.run_release(None, verify_archive=str(tampered), out=None, json=False)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        self.assertIn("verify-archive: FAILED", human)
        self.assertIn("errors:", human)
        self.assertIn("SHA256SUMS: sha256 mismatch", human)

    def test_verify_fatal_errors_and_flag_conflicts(self) -> None:
        mod = self.write_mod("hello-f1")
        self.build_bundle(mod)

        # Fatal setup errors: exit 2, stderr only (even with --json).
        missing = self.tmp / "no-such-bundle.zip"
        code, out, err = self.verify(missing)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("archive not found", err)

        code, out, err = self.verify(self.tmp)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("not a regular file", err)

        code, out, err = self.verify("")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("--verify-archive must name a file", err)

        code, out, err = self.verify(self.zip_path, mod=str(self.tmp / "no-such-mod"))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("mod directory not found", err)

        # Every pack/report/index flag is rejected in verify mode.
        conflicts = [
            ({"archive": True}, "--archive"),
            ({"archive_name": "x.zip"}, "--archive-name"),
            ({"report_only": True}, "--report-only"),
            ({"with_index": True}, "--with-index"),
            ({"force": True}, "--force"),
            ({"key": str(self.tmp / "k.pem")}, "--key"),
            ({"pub": str(self.tmp / "p.pem")}, "--pub"),
            ({"siblings": str(self.tmp)}, "--siblings"),
            ({"out": str(self.tmp / "dist-x")}, "--out"),
        ]
        for overrides, flag in conflicts:
            self.clear_log()
            code, out, err = self.verify(self.zip_path, **overrides)
            self.assertEqual(code, 2, f"{flag}: {err!r}")
            self.assertEqual(out, "", flag)
            self.assertIn("--verify-archive cannot be combined with", err)
            self.assertIn(flag, err)
            self.assertEqual(self.log_entries(), [], flag)
            self.assertFalse((self.tmp / "dist-x").exists(), flag)
            self.assertEqual(self.find_stage_dirs(), [])

    # ------------------------------------------------------------------ --archive-name bundle naming edge cases

    def test_archive_name_edge_cases(self) -> None:
        # Semver pre-release/build versions that keep "+" in the name produce a
        # matching default bundle name and verify cleanly.
        mod = self.write_mod("weird-id", version="1.0.0-beta+1", main_lua="-- hi\nrm.log(0, 'x')\n")
        self.out = self.tmp / "dist-weird"
        code, stdout, stderr = self.run_release(mod, archive=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        # archive_name() sanitises id/version; the default bundle derives from it.
        self.assertEqual(payload["archive"]["path"], str((self.out / "weird-id-1.0.0-beta+1.rmod").resolve()))
        self.assertEqual(payload["bundle"]["name"], "weird-id-1.0.0-beta+1-release.zip")
        self.assertTrue((self.out / "weird-id-1.0.0-beta+1-release.zip").is_file())
        self.assertEqual(
            payload["bundle"]["entries"],
            ["RELEASE.md", "SHA256SUMS", "release.json", "weird-id-1.0.0-beta+1.rmod"],
        )
        self.assert_verify_ok(self.out / "weird-id-1.0.0-beta+1-release.zip")

        # _safe_leaf neutralises unsafe characters in the default bundle name.
        self.assertEqual(
            release.default_bundle_name({"id": "weird id", "version": "1.0 beta/2"}, self.tmp),
            "weird_id-1.0_beta_2-release.zip",
        )

        # A literal mod id containing ".." is still a flat name (no separators);
        # release --archive builds and verifies it (defense against traversal is
        # about separators/absolute paths, not the substring).
        dotted = self.write_mod("a..b", root=self.tmp / "dotted-mods")
        dotted_out = self.tmp / "dist-dotted"
        code, stdout, stderr = self.run_release(dotted, archive=True, out=str(dotted_out))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["bundle"]["name"], "a..b-1.0.0-release.zip")
        self.assert_verify_ok(dotted_out / "a..b-1.0.0-release.zip")


# --------------------------------------------------------------------------- CLI tests (subprocess)


class ReleaseArchiveCliTest(unittest.TestCase):
    """End-to-end CLI wiring for ``release --archive`` / ``--archive-name`` / ``--verify-archive``."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-release-archive-cli-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = self.tmp / "MHGUXX-Relink"
        sdk = self.relink / "sdk" / "runtime-mod"
        sdk.mkdir(parents=True)
        (sdk / "rmod_check.py").write_text(_FAKE_CHECK, encoding="utf-8")
        (sdk / "rmod_audit.py").write_text(_FAKE_AUDIT, encoding="utf-8")
        (sdk / "rmod_pack.py").write_text(_FAKE_PACK, encoding="utf-8")
        self.env = os.environ.copy()
        self.env["MHGUXX_RELINK"] = str(self.relink)
        self.env["MHGUXX_MONSTER_PORTS"] = str(self.tmp / "no-ports")
        self.env["PYTHONUTF8"] = "1"
        for name in (
            "STUB_CMD_LOG", "STUB_PACK_FAIL", "STUB_PACK_PARTIAL", "STUB_PACK_NO_ARCHIVE",
            "STUB_VERIFY_RC", "STUB_AUDIT_RC", "STUB_AUDIT_INVALID",
        ):
            self.env.pop(name, None)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_cli(
        self, *args: str, env: dict[str, str] | None = None, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        run_env = dict(self.env if env is None else env)
        pythonpath = run_env.get("PYTHONPATH", "")
        if str(REPO) not in pythonpath.split(os.pathsep):
            run_env["PYTHONPATH"] = str(REPO) + (os.pathsep + pythonpath if pythonpath else "")
        return subprocess.run(
            [sys.executable, "-m", "rmtool", *args],
            cwd=str(cwd or self.tmp),
            env=run_env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def write_mod(self, name: str = "hello-f1", *, root: Path | None = None) -> Path:
        mod = (root if root is not None else self.tmp / "mods") / name
        mod.mkdir(parents=True, exist_ok=True)
        (mod / "mod.ini").write_text(
            f"[mod]\nid = {name}\nname = {name} title\nversion = 1.0.0\nkind = lua\n"
            "api = 1\ngame = 1.4.0\nlua = main.lua\n",
            encoding="utf-8",
        )
        (mod / "main.lua").write_text("-- demo\nrm.log(0, 'hi')\n", encoding="utf-8")
        return mod

    def snapshot(self, directory: Path) -> dict[str, bytes]:
        return {
            str(path.relative_to(directory)): path.read_bytes()
            for path in sorted(directory.rglob("*"))
            if path.is_file()
        }

    def test_help_lists_archive_flags(self) -> None:
        proc = self.run_cli("release", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for needle in (
            "MOD_DIR", "--archive", "--archive-name", "--verify-archive",
            "--with-index", "--report-only", "--out", "--force", "--key", "--pub", "--json",
        ):
            self.assertIn(needle, proc.stdout, needle)

    def test_cli_archive_verify_force_and_no_relink(self) -> None:
        self.write_mod("hello-f1")
        # Default --out is still dist/; --archive adds the deterministic bundle.
        proc = self.run_cli("release", "mods/hello-f1", "--archive", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        zip_path = self.tmp / "dist" / "hello-f1-1.0.0-release.zip"
        self.assertTrue(zip_path.is_file())
        self.assertEqual(payload["bundle"]["path"], str(zip_path.resolve()))
        self.assertEqual(json.loads((self.tmp / "dist" / "release.json").read_text(encoding="utf-8")), payload)

        # --force is required to overwrite the existing bundle.
        proc = self.run_cli("release", "mods/hello-f1", "--archive", "--json")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("output already exists", proc.stderr)
        self.assertIn("--force", proc.stderr)
        first_zip = zip_path.read_bytes()
        proc = self.run_cli("release", "mods/hello-f1", "--archive", "--force", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(zip_path.read_bytes(), first_zip)

        # --verify-archive works from a directory with NO Relink checkout and
        # without MOD_DIR; it writes nothing.
        no_relink = {**self.env, "MHGUXX_RELINK": str(self.tmp / "missing-relink")}
        before = self.snapshot(self.tmp)
        proc = self.run_cli("release", "--verify-archive", "dist/hello-f1-1.0.0-release.zip", "--json", env=no_relink)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        verified = json.loads(proc.stdout)
        self.assertTrue(verified["ok"])
        self.assertEqual(verified["mode"], "verify-archive")
        self.assertEqual(verified["bundle"]["sha256"], payload["bundle"]["sha256"])
        self.assertEqual(self.snapshot(self.tmp), before, "--verify-archive must not write anything")

        # MOD_DIR positional before --verify-archive cross-checks id/version.
        proc = self.run_cli(
            "release", "mods/hello-f1", "--verify-archive", "dist/hello-f1-1.0.0-release.zip", env=no_relink
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("verify-archive: OK", proc.stdout)
        self.assertIn("mod: hello-f1 1.0.0", proc.stdout)

        # MOD_DIR after --verify-archive also works (argparse optional positional).
        proc = self.run_cli(
            "release", "--verify-archive", "dist/hello-f1-1.0.0-release.zip", "mods/hello-f1", "--json", env=no_relink
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])

        # Non-matching MOD_DIR -> verification failure exit 1.
        self.write_mod("hello-f1", root=self.tmp / "other-mods")
        other = self.tmp / "other-mods" / "hello-f1"
        (other / "mod.ini").write_text(
            "[mod]\nid = hello-f1\nname = Other\nversion = 9.9.9\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n",
            encoding="utf-8",
        )
        proc = self.run_cli(
            "release", "other-mods/hello-f1", "--verify-archive", "dist/hello-f1-1.0.0-release.zip", "--json", env=no_relink
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stderr, "")
        bad = json.loads(proc.stdout)
        self.assertFalse(bad["ok"])
        self.assertTrue(any("mod mismatch" in item for item in bad["errors"]), bad["errors"])

        # Tampered copy -> exit 1 (both JSON and human); missing file -> fatal 2.
        tampered = self.tmp / "tampered.zip"
        data = bytearray(first_zip)
        data[data.find((self.tmp / "dist" / "hello-f1-1.0.0.rmod").read_bytes()) + 5] ^= 0xFF
        tampered.write_bytes(bytes(data))
        proc = self.run_cli("release", "--verify-archive", "tampered.zip", "--json", env=no_relink)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stderr, "")
        tampered_payload = json.loads(proc.stdout)
        self.assertFalse(tampered_payload["ok"])
        self.assertTrue(any("cannot read entry" in item for item in tampered_payload["errors"]), tampered_payload["errors"])
        proc = self.run_cli("release", "--verify-archive", "tampered.zip", env=no_relink)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("verify-archive: FAILED", proc.stdout)

        proc = self.run_cli("release", "--verify-archive", "no-such.zip", "--json", env=no_relink)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("archive not found", proc.stderr)

        # CLI without MOD_DIR and without --verify-archive still fails as before.
        proc = self.run_cli("release", "--report-only", "--json")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("MOD_DIR is required", proc.stderr)

    def test_cli_archive_name_report_only_and_verify_conflicts(self) -> None:
        self.write_mod("hello-f1")
        proc = self.run_cli(
            "release", "mods/hello-f1", "--out", "dist-custom", "--archive", "--archive-name", "custom.zip", "--json"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue((self.tmp / "dist-custom" / "custom.zip").is_file())
        self.assertFalse((self.tmp / "dist-custom" / "hello-f1-1.0.0-release.zip").exists())
        self.assertEqual(payload["bundle"]["name"], "custom.zip")
        custom_zip = self.tmp / "dist-custom" / "custom.zip"

        # Invalid --archive-name -> fatal 2 before any output.
        proc = self.run_cli(
            "release", "mods/hello-f1", "--out", "dist-bad", "--archive", "--archive-name", "../evil.zip"
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("--archive-name", proc.stderr)
        self.assertFalse((self.tmp / "dist-bad").exists())

        # --report-only + --archive -> fatal 2, nothing written.
        proc = self.run_cli("release", "mods/hello-f1", "--out", "dist-ro", "--report-only", "--archive", "--json")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("--report-only", proc.stderr)
        self.assertIn("--archive", proc.stderr)
        self.assertFalse((self.tmp / "dist-ro").exists())

        # --archive-name without --archive -> fatal 2.
        proc = self.run_cli("release", "mods/hello-f1", "--out", "dist-name", "--archive-name", "x.zip")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("--archive-name requires --archive", proc.stderr)
        self.assertFalse((self.tmp / "dist-name").exists())

        # --verify-archive + pack/report flags -> fatal 2.
        for extra in (["--archive"], ["--report-only"], ["--with-index"], ["--force"], ["--archive-name", "x.zip"]):
            proc = self.run_cli("release", "--verify-archive", str(custom_zip), *extra, "--json")
            self.assertEqual(proc.returncode, 2, extra)
            self.assertEqual(proc.stdout, "", extra)
            self.assertIn("--verify-archive cannot be combined with", proc.stderr, extra)

        # Verify still succeeds after all those rejected attempts (nothing written).
        proc = self.run_cli("release", "--verify-archive", str(custom_zip), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])


# --------------------------------------------------------------------------- optional real SDK


@unittest.skipUnless(
    _REAL_RELINK is not None,
    "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)",
)
class RealReleaseArchiveTest(unittest.TestCase):
    """Optional end-to-end run against the real SDK and its ``hello-f1`` example."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-release-archive-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = _REAL_RELINK  # type: ignore[assignment]
        self.repo = RelinkRepo(self.relink)
        self.examples = self.relink / "sdk" / "runtime-mod" / "examples"
        self.mod = self.examples / "hello-f1"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_real_hello_f1_bundle_and_verify(self) -> None:
        if not (self.mod / "mod.ini").is_file():
            self.skipTest("real sdk/runtime-mod/examples/hello-f1 is missing")
        out = self.tmp / "dist"

        def run(*, force: bool = False, with_index: bool = False) -> tuple[int, str, str]:
            args = SimpleNamespace(
                mod=str(self.mod),
                out=str(out),
                key=None,
                pub=None,
                report_only=False,
                with_index=with_index,
                force=force,
                siblings=str(self.examples),
                json=True,
                archive=True,
                archive_name=None,
                verify_archive=None,
            )
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = release.run(args, lambda _args: self.repo)
            return code, stdout.getvalue(), stderr.getvalue()

        code, stdout, stderr = run()
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"], payload["errors"])
        zip_path = out / "hello-f1-1.0.0-release.zip"
        self.assertTrue(zip_path.is_file())
        self.assertEqual(
            payload["bundle"]["entries"],
            ["RELEASE.md", "SHA256SUMS", "hello-f1-1.0.0.rmod", "release.json"],
        )
        self.assertEqual(hashlib.sha256(zip_path.read_bytes()).hexdigest(), payload["bundle"]["sha256"])

        # Real upstream verify (pack verify) accepts the bundled .rmod.
        embedded = as_dict(read_zip(zip_path))
        extracted = self.tmp / "extracted"
        extracted.mkdir()
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(extracted)
        proc = self.repo.run_tool("pack", ["verify", str(extracted / "hello-f1-1.0.0.rmod")], capture=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        if shutil.which("sha256sum"):
            check = subprocess.run(
                ["sha256sum", "-c", "--strict", "SHA256SUMS"],
                cwd=str(extracted),
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

        # Our read-only verifier accepts the real bundle, with and without MOD_DIR.
        verified = release.verify_bundle(zip_path)
        self.assertTrue(verified["ok"], verified["errors"])
        args = SimpleNamespace(
            mod=str(self.mod), out=None, key=None, pub=None, report_only=False, with_index=False,
            force=False, siblings=None, json=True, archive=False, archive_name=None,
            verify_archive=str(zip_path),
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = release.run(args, lambda _a: (_ for _ in ()).throw(AssertionError("no relink needed")))
        self.assertEqual(code, 0, stdout.getvalue() + stderr.getvalue())
        self.assertTrue(json.loads(stdout.getvalue())["ok"])

        # Rebuild with --force: our ZIP wrapper is deterministic; if the
        # upstream pack output is deterministic too, the whole bundle must be
        # byte-identical.  If the real SDK embeds volatile bytes, the rebuilt
        # bundle must still verify and only differ where the artifacts differ.
        first_zip = zip_path.read_bytes()
        code, stdout2, stderr = run(force=True)
        self.assertEqual(code, 0, stderr)
        payload2 = json.loads(stdout2)
        self.assertTrue(payload2["ok"], payload2["errors"])
        second = as_dict(read_zip(zip_path))
        if second == embedded:
            self.assertEqual(zip_path.read_bytes(), first_zip)
        else:
            self.assertNotEqual(zip_path.read_bytes(), first_zip)
            self.assertTrue(release.verify_bundle(zip_path)["ok"])

        # Real --archive --with-index (unsigned hello-f1): index.json + bundle.
        idx_out = self.tmp / "dist-index"
        args = SimpleNamespace(
            mod=str(self.mod), out=str(idx_out), key=None, pub=None, report_only=False,
            with_index=True, force=False, siblings=str(self.examples), json=True,
            archive=True, archive_name=None, verify_archive=None,
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = release.run(args, lambda _a: self.repo)
        self.assertEqual(code, 0, stdout.getvalue() + stderr.getvalue())
        payload3 = json.loads(stdout.getvalue())
        self.assertTrue(payload3["ok"], payload3["errors"])
        self.assertEqual(
            payload3["bundle"]["entries"],
            ["RELEASE.md", "SHA256SUMS", "hello-f1-1.0.0.rmod", "index.json", "release.json"],
        )
        verified3 = release.verify_bundle(idx_out / "hello-f1-1.0.0-release.zip")
        self.assertTrue(verified3["ok"], verified3["errors"])
        self.assertEqual(verified3["index"]["file"], "index.json")


if __name__ == "__main__":
    unittest.main()
