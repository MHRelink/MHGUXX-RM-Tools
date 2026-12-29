"""Tests for M4 distribution: ``rmtool index`` + ``rmtool install`` wrappers.

No real crypto, game data, network or real Relink checkout is required: the
fake ``rmod_pack.py`` from ``tests/test_release.py`` implements
``keygen``/``pack``/``verify``/``index``/``install`` on a JSON archive format
with token signatures, and the fake ``rmod_check.py`` derives errors/warnings
from the mod contents.  Real Ed25519 + real Relink validation is documented in
the M4 evidence and run manually against the real checkout.

Temporary directories live under ``$TMPDIR`` (``.work/tmp`` by default), never
``/tmp``.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rmtool import distribution
from rmtool.relink import RelinkNotFound, RelinkRepo

try:  # ``unittest discover -s tests`` imports test modules as top-level modules.
    from test_release import (
        HAS_CRYPTO,
        _FAKE_AUDIT,
        _FAKE_CHECK,
        _FAKE_PACK,
        _verify_index_signature_independent,
    )
except ImportError:  # ``python -m unittest tests.test_distribution`` (namespace package).
    from tests.test_release import (
        HAS_CRYPTO,
        _FAKE_AUDIT,
        _FAKE_CHECK,
        _FAKE_PACK,
        _verify_index_signature_independent,
    )

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

INDEX_KEYS = [
    "tool", "command", "ok", "returncode", "dir", "out", "entries", "count",
    "skipped", "signature", "stdout", "stderr", "errors", "warnings",
]
ENTRY_KEYS = ["id", "version", "kind", "api", "game", "file", "sha256", "size", "signed", "signature"]
INSTALL_KEYS = [
    "tool", "command", "ok", "mode", "index", "index_dir", "index_signature",
    "mod_id", "dest", "target", "already_exists", "archive", "installed",
    "verified", "check", "stdout", "stderr", "errors", "warnings",
]
ARCHIVE_KEYS = ["file", "sha256", "size", "signed", "signature", "verified"]
CHECK_KEYS = ["ok", "returncode", "errors", "warnings", "stdout", "stderr"]

DEFAULT_LOCALES = {
    "en.ini": "name = Demo Mod\nhelp = Help text\n",
    "zh.ini": "name = 演示模组\nhelp = 帮助文本\n",
}


class DistributionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-dist-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = self.tmp / "MHGUXX-Relink"
        self.sdk = self.relink / "sdk" / "runtime-mod"
        self.sdk.mkdir(parents=True)
        (self.sdk / "rmod_check.py").write_text(_FAKE_CHECK, encoding="utf-8")
        (self.sdk / "rmod_audit.py").write_text(_FAKE_AUDIT, encoding="utf-8")
        (self.sdk / "rmod_pack.py").write_text(_FAKE_PACK, encoding="utf-8")
        self.repo = RelinkRepo(self.relink)
        self.cmd_log = self.tmp / "cmd.log"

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
        main_lua: str = "-- demo mod\nrm.log(0, 'hello')\n",
        locales: dict[str, str] | None = DEFAULT_LOCALES,
        extra_files: dict[str, str] | None = None,
    ) -> Path:
        mod = (root if root is not None else self.tmp / "mods") / name
        mod.mkdir(parents=True, exist_ok=True)
        ini = (
            f"[mod]\nid = {name}\nname = {name} title\nversion = {version}\n"
            f"kind = {kind}\napi = {api}\ngame = {game}\nlua = main.lua\n"
        )
        (mod / "mod.ini").write_text(ini, encoding="utf-8")
        (mod / "main.lua").write_text(main_lua, encoding="utf-8")
        if locales is not None:
            loc = mod / "locales"
            loc.mkdir(exist_ok=True)
            for filename, text in locales.items():
                # Keep the fixture's platform-native newlines so the fake text-mode install
                # (which writes with `write_text`) round-trips bytes on Windows too.
                (loc / filename).write_text(text, encoding="utf-8")
        for rel, text in (extra_files or {}).items():
            target = mod / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return mod

    def _run_pack(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        run_env = os.environ.copy()
        run_env.pop("STUB_CMD_LOG", None)
        run_env.update(env or {})
        return subprocess.run(
            [sys.executable, str(self.sdk / "rmod_pack.py"), *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=run_env,
        )

    def keygen(self, directory: str = "keys") -> tuple[Path, Path]:
        target = self.tmp / directory
        proc = self._run_pack("keygen", "--out", str(target))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return target / "ed25519.key", target / "ed25519.pub"

    def pack_mod(
        self,
        mod: Path,
        archives: Path | None = None,
        *,
        name: str | None = None,
        key: Path | None = None,
        hmac_key: Path | None = None,
    ) -> Path:
        archives = archives or (self.tmp / "dist")
        archives.mkdir(parents=True, exist_ok=True)
        out = archives / (name or f"{mod.name}-1.0.0.rmod")
        args = ["pack", str(mod), "-o", str(out)]
        if key is not None:
            args += ["--ed25519-key", str(key)]
        if hmac_key is not None:
            args += ["--key", str(hmac_key)]
        proc = self._run_pack(*args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return out

    def build_index(
        self,
        archives: Path,
        *,
        out: Path | None = None,
        pub: Path | None = None,
        key: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> Path:
        out = out or (archives / "index.json")
        args = ["index", str(archives), "-o", str(out)]
        if pub is not None:
            args += ["--ed25519-pub", str(pub)]
        if key is not None:
            args += ["--key", str(key)]
        proc = self._run_pack(*args, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return out

    def make_archive_fixture(self, archives: Path, mod: Path, name: str, sig: str | None = None) -> Path:
        """Write a fake archive directly (for HMAC/tamper fixtures)."""
        archives.mkdir(parents=True, exist_ok=True)
        files = {
            p.relative_to(mod).as_posix(): p.read_text(encoding="utf-8", errors="replace")
            for p in sorted(mod.rglob("*"))
            if p.is_file()
        }
        archive = {
            "format": 1,
            "id": mod.name,
            "version": "1.0.0",
            "kind": "lua",
            "api": "1",
            "game": "1.4.0",
            "sig": sig,
            "files": files,
        }
        target = archives / name
        target.write_text(json.dumps(archive, sort_keys=True), encoding="utf-8")
        return target

    def write_index(self, path: Path, mods: list[object], *, fmt: object = 1) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"format": fmt, "mods": mods}, indent=2), encoding="utf-8")
        return path

    def entry_for(self, archive: Path, mod_id: str, **overrides: object) -> dict[str, object]:
        if archive.is_file():
            size = archive.stat().st_size
            sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        else:
            size = 0
            sha = "0" * 64
        entry: dict[str, object] = {
            "id": mod_id,
            "version": "1.0.0",
            "kind": "lua",
            "api": "1",
            "game": "1.4.0",
            "file": archive.name,
            "size": size,
            "sha256": sha,
            "signed": False,
            "signature": "none",
        }
        entry.update(overrides)
        return entry

    def args_index(self, **overrides: object) -> SimpleNamespace:
        base: dict[str, object] = {
            "dir": None,
            "out": None,
            "sign_key": None,
            "sig_out": None,
            "key": None,
            "pub": None,
            "force": False,
            "json": True,
            "relink": None,
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    def args_install(self, index: Path | str, mod_id: str = "hello-f1", **overrides: object) -> SimpleNamespace:
        base: dict[str, object] = {
            "index": str(index),
            "mod_id": mod_id,
            "dest": str(self.tmp / "runtime_mods"),
            "index_sig": None,
            "key": None,
            "pub": None,
            "force": False,
            "dry_run": False,
            "json": True,
            "relink": None,
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    def run_index(self, **overrides: object) -> tuple[int, str, str]:
        resolver = overrides.pop("resolver", lambda _args: self.repo)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = distribution.run_index(self.args_index(**overrides), resolver)
        return code, out.getvalue(), err.getvalue()

    def run_install(self, index: Path | str, mod_id: str = "hello-f1", **overrides: object) -> tuple[int, str, str]:
        resolver = overrides.pop("resolver", lambda _args: self.repo)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = distribution.run_install(self.args_install(index, mod_id, **overrides), resolver)
        return code, out.getvalue(), err.getvalue()

    def clear_log(self) -> None:
        if self.cmd_log.exists():
            self.cmd_log.unlink()

    def log_entries(self) -> list[list[str]]:
        if not self.cmd_log.is_file():
            return []
        return [json.loads(line) for line in self.cmd_log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def snapshot(self, directory: Path) -> dict[str, bytes]:
        return {
            str(path.relative_to(directory)): path.read_bytes()
            for path in sorted(directory.rglob("*"))
            if path.is_file()
        }

    def _env(self, **extra: str) -> dict[str, str]:
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        env.update(extra)
        return env

    # ------------------------------------------------------------------ index: success

    def test_index_success_unsigned_contract(self) -> None:
        archives = self.tmp / "dist"
        alpha = self.write_mod("alpha", root=self.tmp / "mods")
        beta = self.write_mod("beta", root=self.tmp / "mods")
        alpha_arc = self.pack_mod(alpha, archives)
        beta_arc = self.pack_mod(beta, archives)
        self.clear_log()

        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives))
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INDEX_KEYS)
        self.assertEqual(payload["tool"], f"rmtool {distribution.__version__}")
        self.assertEqual(payload["command"], "index")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["returncode"], 0)
        self.assertEqual(payload["dir"], str(archives.resolve()))
        expected_out = archives / "index.json"
        self.assertEqual(payload["out"], str(expected_out.resolve()))
        self.assertTrue(expected_out.is_file())
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["skipped"], 0)
        self.assertIsNone(payload["signature"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        self.assertIn("index: 2 mod(s) -> " + str(expected_out), payload["stdout"])
        self.assertEqual(payload["stderr"], "")
        self.assertEqual([entry["id"] for entry in payload["entries"]], ["alpha", "beta"])
        for entry in payload["entries"]:
            self.assertEqual(list(entry), ENTRY_KEYS)
            self.assertEqual(entry["version"], "1.0.0")
            self.assertEqual(entry["kind"], "lua")
            self.assertEqual(entry["api"], "1")
            self.assertEqual(entry["game"], "1.4.0")
            self.assertFalse(entry["signed"])
            self.assertEqual(entry["signature"], "none")
        first = payload["entries"][0]
        self.assertEqual(first["file"], "alpha-1.0.0.rmod")
        self.assertEqual(first["sha256"], hashlib.sha256(alpha_arc.read_bytes()).hexdigest())
        self.assertEqual(first["size"], alpha_arc.stat().st_size)
        second = payload["entries"][1]
        self.assertEqual(second["sha256"], hashlib.sha256(beta_arc.read_bytes()).hexdigest())

        # The written file is a valid format:1 index with the same entries.
        doc = json.loads(expected_out.read_text(encoding="utf-8"))
        self.assertEqual(doc["format"], 1)
        self.assertEqual(doc["mods"], payload["entries"])
        self.assertEqual(self.log_entries(), [["index", str(archives.resolve()), "-o", str(expected_out.resolve())]])

        # Human summary.
        with mock.patch.dict(os.environ, self._env()):
            code, human, stderr = self.run_index(dir=str(archives), force=True, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertIn(f"index: {archives.resolve()}", human)
        self.assertIn("archives: 2", human)
        self.assertIn("signature: none", human)
        self.assertIn("- alpha 1.0.0 (lua, api 1, game 1.4.0) alpha-1.0.0.rmod [signed: none]", human)
        self.assertIn("upstream returncode: 0", human)
        self.assertIn("index: OK (2 mod(s) -> ", human)

    def test_index_custom_out_creates_parents_and_skips_default(self) -> None:
        archives = self.tmp / "dist"
        mod = self.write_mod("solo", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        out = self.tmp / "nested" / "deep" / "custom-index.json"
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), out=str(out))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["out"], str(out.resolve()))
        self.assertTrue(out.is_file())
        self.assertFalse((archives / "index.json").exists(), "default index.json must not be written when --out is given")
        self.assertEqual(self.log_entries()[0][1:], [str(archives.resolve()), "-o", str(out.resolve())])

    def test_index_signed_pub_and_hmac_key(self) -> None:
        # Ed25519-style signed archive verified with --pub.
        archives = self.tmp / "signed"
        key, pub = self.keygen()
        mod = self.write_mod("signed-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives, key=key)
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), pub=str(pub))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        entry = payload["entries"][0]
        self.assertTrue(entry["signed"])
        self.assertEqual(entry["signature"], "ed25519")
        self.assertEqual(self.log_entries()[0], ["index", str(archives.resolve()), "-o", str((archives / "index.json").resolve()), "--ed25519-pub", str(pub.resolve())])

        # Signed archive indexed without --pub is still accepted (signature present, not checked).
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), force=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["entries"][0]["signed"])
        self.assertEqual(payload["entries"][0]["signature"], "ed25519")

        # HMAC-signed archive verified with --key.
        hmac_dir = self.tmp / "hmac"
        hmac_mod = self.write_mod("hmac-mod", root=self.tmp / "mods")
        keyfile = self.tmp / "hmac.key"
        keyfile.write_text("FAKE-HMAC-KEY:0123456789abcdef", encoding="utf-8")
        self.make_archive_fixture(hmac_dir, hmac_mod, "hmac-mod-1.0.0.rmod", sig="FAKE-HMAC:0123456789abcdef")
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(hmac_dir), key=str(keyfile))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["entries"][0]["signed"])
        self.assertEqual(payload["entries"][0]["signature"], "hmac-sha256")
        self.assertEqual(
            self.log_entries()[-1],
            ["index", str(hmac_dir.resolve()), "-o", str((hmac_dir / "index.json").resolve()), "--key", str(keyfile.resolve())],
        )

        # A signed archive with the wrong --pub is skipped: exit 1, index still written.
        _other_key, wrong_pub = self.keygen("keys-b")
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), pub=str(wrong_pub), force=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 1)
        self.assertEqual(payload["skipped"], 1)
        self.assertEqual(payload["entries"], [])
        self.assertTrue(any("ed25519 signature mismatch" in message for message in payload["errors"]), payload["errors"])

    # ------------------------------------------------------------------ index: overwrite / force

    def test_index_refuses_overwrite_without_force_and_force_overwrites(self) -> None:
        archives = self.tmp / "dist"
        mod = self.write_mod("overwrite-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        out = archives / "index.json"
        out.write_text("sentinel", encoding="utf-8")
        self.clear_log()

        # --json fatal: structured error payload on stdout + stderr error; no upstream call.
        code, stdout, stderr = self.run_index(dir=str(archives))
        self.assertEqual(code, 2)
        self.assertIn("output already exists", stderr)
        self.assertIn("--force", stderr)
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INDEX_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertEqual(payload["dir"], str(archives.resolve()))
        self.assertEqual(payload["out"], str(out.resolve()))
        self.assertEqual(payload["entries"], [])
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["errors"], [f"output already exists: {out.resolve()} (pass --force to overwrite)"])
        self.assertEqual(out.read_text(encoding="utf-8"), "sentinel")
        self.assertEqual(self.log_entries(), [], "must refuse before invoking upstream pack index")

        # Human fatal: stderr only, stdout empty.
        code, stdout, stderr = self.run_index(dir=str(archives), json=False)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("output already exists", stderr)
        self.assertEqual(self.log_entries(), [])

        # --force calls upstream and replaces the index.
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), force=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(out.is_file())
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["mods"], payload["entries"])
        self.assertEqual(len(self.log_entries()), 1)

        # Custom --out existing file is refused too.
        custom = self.tmp / "custom-index.json"
        custom.write_text("keep", encoding="utf-8")
        code, stdout, stderr = self.run_index(dir=str(archives), out=str(custom), json=False)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("output already exists", stderr)
        self.assertIn("custom-index.json", stderr)
        self.assertEqual(custom.read_text(encoding="utf-8"), "keep")

    def test_index_mutual_exclusion_key_and_pub(self) -> None:
        archives = self.tmp / "dist"
        mod = self.write_mod("exclusive-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        keyfile = self.tmp / "hmac.key"
        keyfile.write_text("FAKE-HMAC-KEY:x", encoding="utf-8")
        _key, pub = self.keygen()
        self.clear_log()

        code, stdout, stderr = self.run_index(dir=str(archives), key=str(keyfile), pub=str(pub))
        self.assertEqual(code, 2)
        self.assertIn("--key", stderr)
        self.assertIn("--pub", stderr)
        self.assertIn("mutually exclusive", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertEqual(payload["errors"], ["--key and --pub are mutually exclusive: pass one, or neither"])
        self.assertFalse((archives / "index.json").exists())
        self.assertEqual(self.log_entries(), [], "must refuse before invoking upstream pack index")

        code, stdout, stderr = self.run_index(dir=str(archives), key=str(keyfile), pub=str(pub), json=False)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("mutually exclusive", stderr)

    # ------------------------------------------------------------------ index: failures

    def test_index_skipped_bad_archive_exit1_preserves_output(self) -> None:
        archives = self.tmp / "dist"
        good = self.write_mod("good-mod", root=self.tmp / "mods")
        self.pack_mod(good, archives)
        (archives / "bad-one.rmod").write_text("not an archive", encoding="utf-8")
        (archives / "bad-two.rmod").write_text("{}", encoding="utf-8")
        out = archives / "index.json"
        self.clear_log()

        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 1)
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["skipped"], 2)
        self.assertEqual([entry["id"] for entry in payload["entries"]], ["good-mod"])
        self.assertTrue(out.is_file(), "upstream output must be preserved on rc 1")
        self.assertEqual([entry["id"] for entry in json.loads(out.read_text(encoding="utf-8"))["mods"]], ["good-mod"])
        self.assertEqual(payload["stdout"].count("2 archive(s) skipped"), 1)
        self.assertIn("bad-one.rmod", payload["stderr"])
        self.assertTrue(any("skipped 2 invalid archive(s)" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue(any("bad-one.rmod" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue(any("bad-two.rmod" in message for message in payload["errors"]), payload["errors"])

        # Human output surfaces the skipped count and failure.
        with mock.patch.dict(os.environ, self._env()):
            code, human, stderr = self.run_index(dir=str(archives), force=True, json=False)
        self.assertEqual(code, 1, stderr)
        self.assertIn("skipped: 2 invalid archive(s)", human)
        self.assertIn("index: FAILED", human)

    def test_index_invalid_or_missing_output_is_exit1(self) -> None:
        archives = self.tmp / "dist"
        mod = self.write_mod("invalid-out-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        out = archives / "index.json"

        # Upstream reports success but writes invalid JSON: preserve the garbage, report, exit 1.
        with mock.patch.dict(os.environ, self._env(STUB_INDEX_INVALID="1")):
            code, stdout, stderr = self.run_index(dir=str(archives))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 0)
        self.assertEqual(payload["entries"], [])
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["skipped"], 0)
        self.assertIn("index: 1 mod(s)", payload["stdout"])
        self.assertTrue(any("invalid index output" in message for message in payload["errors"]), payload["errors"])
        self.assertEqual(out.read_text(encoding="utf-8"), "this is not json\n")

        # Upstream reports success but writes nothing: clear error, exit 1.
        out.unlink()
        with mock.patch.dict(os.environ, self._env(STUB_INDEX_NO_OUTPUT="1")):
            code, stdout, stderr = self.run_index(dir=str(archives))
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 0)
        self.assertEqual(payload["entries"], [])
        self.assertEqual(payload["count"], 0)
        self.assertTrue(any("index output is missing" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse(out.exists())

        # A structurally invalid index (wrong format / mods type) is also exit 1.
        out.write_text(json.dumps({"format": 2, "mods": []}), encoding="utf-8")
        with mock.patch.dict(os.environ, self._env(STUB_INDEX_NO_OUTPUT="1")):
            code, stdout, stderr = self.run_index(dir=str(archives), force=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertTrue(any("unsupported format" in message for message in payload["errors"]), payload["errors"])

        # A valid index with zero mods is legal upstream output (empty directory).
        empty = self.tmp / "empty-dist"
        empty.mkdir()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(empty))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["entries"], [])
        self.assertTrue((empty / "index.json").is_file())

    def test_index_upstream_exit_codes(self) -> None:
        archives = self.tmp / "dist"
        mod = self.write_mod("upstream-rc-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        out = archives / "index.json"

        # Upstream exit 2 (usage/I/O) is fatal: stderr + JSON error payload, exit 2.
        with mock.patch.dict(os.environ, self._env(STUB_INDEX_RC="2")):
            code, stdout, stderr = self.run_index(dir=str(archives))
        self.assertEqual(code, 2)
        self.assertIn("index failed (exit 2)", stderr)
        self.assertIn("simulated index failure", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertEqual(payload["errors"][0], "index failed (exit 2): rmod_pack: simulated index failure")
        self.assertIn("simulated index failure", payload["stderr"])
        self.assertFalse(out.exists())

        # Human fatal: stdout empty.
        with mock.patch.dict(os.environ, self._env(STUB_INDEX_RC="2")):
            code, stdout, stderr = self.run_index(dir=str(archives), json=False)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("index failed (exit 2)", stderr)

        # Upstream exit 1 without writing an index: exit 1, output-missing error.
        with mock.patch.dict(os.environ, self._env(STUB_INDEX_RC="1")):
            code, stdout, stderr = self.run_index(dir=str(archives))
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 1)
        self.assertEqual(payload["entries"], [])
        self.assertTrue(any("reported failure (exit 1)" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue(any("index output is missing" in message for message in payload["errors"]), payload["errors"])

    def test_index_fatal_setup_errors(self) -> None:
        archives = self.tmp / "dist"
        mod = self.write_mod("setup-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        self.clear_log()

        # Missing directory -> exit 2 with structured JSON error payload.
        missing = self.tmp / "no-such-dir"
        code, stdout, stderr = self.run_index(dir=str(missing))
        self.assertEqual(code, 2)
        self.assertIn("directory not found", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertEqual(payload["dir"], str(missing.resolve()))
        self.assertEqual(payload["out"], str((missing / "index.json").resolve()))
        self.assertEqual(payload["entries"], [])
        self.assertEqual(payload["errors"], [f"directory not found: {missing.resolve()}"])
        self.assertEqual(self.log_entries(), [])

        # Human fatal: stderr only, stdout empty.
        code, stdout, stderr = self.run_index(dir=str(missing), json=False)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("directory not found", stderr)

        # DIR is a file.
        plain = self.tmp / "plain.txt"
        plain.write_text("x", encoding="utf-8")
        code, stdout, stderr = self.run_index(dir=str(plain))
        self.assertEqual(code, 2)
        self.assertIn("not a directory", stderr)
        self.assertFalse(json.loads(stdout)["ok"])

        # Missing DIR argument.
        code, stdout, stderr = self.run_index(dir="")
        self.assertEqual(code, 2)
        self.assertIn("DIR is required", stderr)
        self.assertFalse(json.loads(stdout)["ok"])

        # --out is an existing directory.
        code, stdout, stderr = self.run_index(dir=str(archives), out=str(self.tmp))
        self.assertEqual(code, 2)
        self.assertIn("--out is a directory", stderr)
        self.assertFalse(json.loads(stdout)["ok"])

        # --out empty.
        code, stdout, stderr = self.run_index(dir=str(archives), out="")
        self.assertEqual(code, 2)
        self.assertIn("--out must name a file", stderr)
        self.assertIsNone(json.loads(stdout)["out"])

        # Missing key/pub files.
        code, stdout, stderr = self.run_index(dir=str(archives), key=str(self.tmp / "missing.key"))
        self.assertEqual(code, 2)
        self.assertIn("HMAC key file not found", stderr)
        code, stdout, stderr = self.run_index(dir=str(archives), pub=str(self.tmp / "missing.pub"))
        self.assertEqual(code, 2)
        self.assertIn("public key not found", stderr)

        # Missing Relink checkout is fatal and never invokes a tool.
        def no_relink(_args: object) -> RelinkRepo:
            raise RelinkNotFound("找不到 MHGUXX-Relink 检出")

        code, stdout, stderr = self.run_index(dir=str(archives), resolver=no_relink)
        self.assertEqual(code, 2)
        self.assertIn("MHGUXX-Relink", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertFalse((archives / "index.json").exists())
        self.assertEqual(self.log_entries(), [])

    # ------------------------------------------------------------------ install: dry-run / install

    def test_install_dry_run_success_and_no_writes(self) -> None:
        mod, archives = self.write_mod("hello-f1", root=self.tmp / "mods"), self.tmp / "dist"
        arc = self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"
        self.clear_log()

        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, dest=str(dest), dry_run=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INSTALL_KEYS)
        self.assertEqual(payload["tool"], f"rmtool {distribution.__version__}")
        self.assertEqual(payload["command"], "install")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "dry-run")
        self.assertEqual(payload["index"], str(index.resolve()))
        self.assertEqual(payload["index_dir"], str(archives.resolve()))
        self.assertEqual(payload["mod_id"], "hello-f1")
        self.assertEqual(payload["dest"], str(dest.resolve()))
        target = dest / "hello-f1"
        self.assertEqual(payload["target"], str(target.resolve()))
        self.assertFalse(payload["already_exists"])
        self.assertEqual(list(payload["archive"]), ARCHIVE_KEYS)
        self.assertEqual(payload["archive"]["file"], arc.name)
        self.assertEqual(payload["archive"]["sha256"], hashlib.sha256(arc.read_bytes()).hexdigest())
        self.assertEqual(payload["archive"]["size"], arc.stat().st_size)
        self.assertFalse(payload["archive"]["signed"])
        self.assertEqual(payload["archive"]["signature"], "none")
        self.assertTrue(payload["archive"]["verified"])
        self.assertFalse(payload["installed"])
        self.assertTrue(payload["verified"])
        self.assertIsNone(payload["check"])
        self.assertIsNone(payload["index_signature"])
        self.assertIn("ok: " + str(arc.resolve()), payload["stdout"])
        self.assertEqual(payload["stderr"], "")
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        self.assertFalse(dest.exists(), "dry-run must not create the destination directory")
        self.assertEqual(self.log_entries(), [["verify", str(arc.resolve())]])

        # Human dry-run output includes the target, next steps and the enabled.txt note.
        with mock.patch.dict(os.environ, self._env()):
            code, human, stderr = self.run_install(index, dest=str(dest), dry_run=True, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertIn("install: hello-f1 (dry-run; no files written)", human)
        self.assertNotIn("index signature:", human)
        self.assertIn(f"archive: {arc.name} (sha256 ", human)
        self.assertIn("unsigned, verified", human)
        self.assertIn(f"target: {target.resolve()} (new)", human)
        self.assertIn("installed: no (dry-run)", human)
        self.assertIn("Next steps:", human)
        self.assertIn("Re-run without --dry-run", human)
        self.assertIn("enabled.txt is optional", human)
        self.assertIn("# off: hello-f1", human)
        self.assertIn("install: OK (dry-run; nothing written)", human)
        self.assertFalse(dest.exists())

    def test_install_success_files_and_check(self) -> None:
        mod = self.write_mod("hello-f1", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        arc = self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"
        self.clear_log()

        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, dest=str(dest))
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INSTALL_KEYS)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "install")
        target = dest / "hello-f1"
        self.assertEqual(payload["target"], str(target.resolve()))
        self.assertFalse(payload["already_exists"])
        self.assertTrue(payload["installed"])
        self.assertTrue(payload["verified"])
        self.assertTrue(payload["archive"]["verified"])
        self.assertEqual(payload["archive"]["file"], arc.name)
        self.assertIn("installed hello-f1 1.0.0 -> ", payload["stdout"])
        self.assertEqual(payload["stderr"], "")
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        check = payload["check"]
        self.assertEqual(list(check), CHECK_KEYS)
        self.assertTrue(check["ok"])
        self.assertEqual(check["returncode"], 0)
        self.assertEqual(check["errors"], [])
        self.assertEqual(check["warnings"], [])
        self.assertIn(f"{target.resolve()}: 0 error(s), 0 warning(s)", check["stdout"])
        self.assertEqual(check["stderr"], "")

        # Installed files match the mod directory exactly.
        self.assertTrue(target.is_dir())
        self.assertEqual(self.snapshot(target), self.snapshot(mod))
        self.assertEqual([e[0] for e in self.log_entries()], ["install"])
        self.assertEqual(self.log_entries()[0], ["install", str(index.resolve()), "hello-f1", "--dest", str(dest.resolve())])

        # Human output: installed summary + enabled.txt next steps.
        with mock.patch.dict(os.environ, self._env()):
            code, human, stderr = self.run_install(index, dest=str(dest), force=True, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertIn("install: hello-f1", human)
        self.assertNotIn("dry-run", human)
        self.assertIn("installed: yes", human)
        self.assertIn("check: OK (exit 0; 0 error(s), 0 warning(s))", human)
        self.assertIn("Next steps:", human)
        self.assertIn("Runtime Mods are drop-in", human)
        self.assertIn("enabled.txt is optional", human)
        self.assertIn("# off: hello-f1", human)
        self.assertIn(f"install: OK (installed {target.resolve()})", human)

    def test_install_signed_pub_ok_wrong_pub_and_unsigned_with_pub(self) -> None:
        key, pub = self.keygen()
        _other_key, wrong_pub = self.keygen("keys-b")
        mod = self.write_mod("signed-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        arc = self.pack_mod(mod, archives, key=key)
        index = self.build_index(archives, pub=pub)
        dest = self.tmp / "runtime_mods"

        # dry-run with the matching public key: signature checked.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "signed-mod", dest=str(dest), pub=str(pub), dry_run=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["archive"]["signed"])
        self.assertEqual(payload["archive"]["signature"], "ed25519")
        self.assertTrue(payload["archive"]["verified"])
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(self.log_entries(), [["verify", str(arc.resolve()), "--ed25519-pub", str(pub.resolve())]])
        self.assertFalse(dest.exists())

        # install with the matching public key: verified, installed and checked.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "signed-mod", dest=str(dest), pub=str(pub))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["installed"])
        self.assertTrue(payload["archive"]["signed"])
        self.assertEqual(payload["archive"]["signature"], "ed25519")
        self.assertTrue(payload["check"]["ok"])
        self.assertTrue((dest / "signed-mod" / "mod.ini").is_file())
        self.assertEqual(
            self.log_entries()[0],
            ["install", str(index.resolve()), "signed-mod", "--dest", str(dest.resolve()), "--ed25519-pub", str(pub.resolve())],
        )
        # The upstream signature note is preserved in the top-level stdout.
        self.assertIn("signature: ed25519 signature: ok", payload["stdout"])

        # dry-run with the wrong public key: verify failure, exit 1, nothing written.
        dest_wrong = self.tmp / "runtime_mods_wrong"
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "signed-mod", dest=str(dest_wrong), pub=str(wrong_pub), dry_run=True)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["verified"])
        self.assertFalse(payload["archive"]["verified"])
        self.assertFalse(payload["installed"])
        self.assertTrue(payload["archive"]["signed"])
        self.assertIsNone(payload["check"])
        self.assertIn("verify: ed25519 signature mismatch", payload["errors"])
        self.assertEqual(payload["stderr"], "")
        self.assertFalse(dest_wrong.exists())
        self.assertEqual(self.log_entries(), [["verify", str(arc.resolve()), "--ed25519-pub", str(wrong_pub.resolve())]])

        # install with the wrong public key: upstream install fails verification, exit 1, no target.
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "signed-mod", dest=str(dest_wrong), pub=str(wrong_pub))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["verified"])
        self.assertFalse(payload["installed"])
        self.assertIsNone(payload["check"])
        self.assertIn("install: ed25519 signature mismatch", payload["errors"])
        self.assertFalse(dest_wrong.exists())

        # An unsigned archive verified with --pub fails: "archive is not signed".
        unsigned_archives = self.tmp / "unsigned"
        unsigned_mod = self.write_mod("unsigned-mod", root=self.tmp / "mods")
        self.pack_mod(unsigned_mod, unsigned_archives)
        unsigned_index = self.build_index(unsigned_archives)
        code, stdout, stderr = self.run_install(unsigned_index, "unsigned-mod", dest=str(dest_wrong), pub=str(pub), dry_run=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIn("verify: archive is not signed", payload["errors"])
        self.assertFalse(dest_wrong.exists())

    def test_install_signed_without_pub_warns_but_succeeds(self) -> None:
        key, pub = self.keygen()
        mod = self.write_mod("warn-signed", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives, key=key)
        index = self.build_index(archives, pub=pub)
        dest = self.tmp / "runtime_mods"

        # dry-run without --pub: integrity verified, signature not independently checked -> warning.
        code, stdout, stderr = self.run_install(index, "warn-signed", dest=str(dest), dry_run=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["verified"])
        self.assertTrue(payload["archive"]["signed"])
        self.assertEqual(payload["archive"]["signature"], "ed25519")
        self.assertTrue(
            any("signature not independently verified" in message and "--pub" in message for message in payload["warnings"]),
            payload["warnings"],
        )
        self.assertFalse(dest.exists())

        # install without --pub: succeeds with the same warning.
        code, stdout, stderr = self.run_install(index, "warn-signed", dest=str(dest))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["installed"])
        self.assertTrue(payload["check"]["ok"])
        self.assertTrue(payload["archive"]["signed"])
        self.assertEqual(payload["archive"]["signature"], "ed25519")
        self.assertTrue(any("signature not independently verified" in message for message in payload["warnings"]))
        code, human, stderr = self.run_install(index, "warn-signed", dest=str(dest), force=True, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertIn("signature not independently verified", human)

    def test_install_hmac_with_key(self) -> None:
        mod = self.write_mod("hmac-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        keyfile = self.tmp / "hmac.key"
        keyfile.write_text("FAKE-HMAC-KEY:0123456789abcdef", encoding="utf-8")
        wrong_key = self.tmp / "wrong.key"
        wrong_key.write_text("FAKE-HMAC-KEY:fedcba9876543210", encoding="utf-8")
        arc = self.make_archive_fixture(archives, mod, "hmac-mod-1.0.0.rmod", sig="FAKE-HMAC:0123456789abcdef")
        index = self.build_index(archives, key=keyfile)
        dest = self.tmp / "runtime_mods"

        # dry-run + install with the matching HMAC key.
        code, stdout, stderr = self.run_install(index, "hmac-mod", dest=str(dest), key=str(keyfile), dry_run=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["archive"]["signed"])
        self.assertEqual(payload["archive"]["signature"], "hmac-sha256")
        self.assertTrue(payload["archive"]["verified"])
        self.assertEqual(payload["warnings"], [])
        self.assertFalse(dest.exists())

        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "hmac-mod", dest=str(dest), key=str(keyfile))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["installed"])
        self.assertTrue(payload["check"]["ok"])
        self.assertEqual(payload["archive"]["signature"], "hmac-sha256")
        self.assertEqual(self.snapshot(dest / "hmac-mod"), self.snapshot(mod))
        self.assertEqual(
            self.log_entries()[-1],
            ["install", str(index.resolve()), "hmac-mod", "--dest", str(dest.resolve()), "--key", str(keyfile.resolve())],
        )

        # Wrong HMAC key: verification fails, exit 1.
        dest2 = self.tmp / "runtime_mods_wrong"
        code, stdout, stderr = self.run_install(index, "hmac-mod", dest=str(dest2), key=str(wrong_key), dry_run=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIn("verify: HMAC signature mismatch", payload["errors"])
        self.assertFalse(dest2.exists())

        # HMAC-signed archive verified with --pub is rejected by upstream.
        _key, pub = self.keygen()
        code, stdout, stderr = self.run_install(index, "hmac-mod", dest=str(dest2), pub=str(pub), dry_run=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertIn(
            "verify: archive is signed with HMAC; verify with --key, not --ed25519-pub",
            payload["errors"],
        )
        self.assertFalse(dest2.exists())

    # ------------------------------------------------------------------ install: overwrite rules

    def test_install_refuses_existing_target_unless_force(self) -> None:
        mod = self.write_mod("existing-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"
        target = dest / "existing-mod"
        target.mkdir(parents=True)
        (target / "sentinel.txt").write_text("keep-me", encoding="utf-8")
        self.clear_log()

        # dry-run without --force: verify runs, target conflict reported, nothing written.
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "existing-mod", dest=str(dest), dry_run=True)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["already_exists"])
        self.assertFalse(payload["installed"])
        self.assertTrue(payload["verified"])
        self.assertIsNone(payload["check"])
        self.assertTrue(any("target already exists" in message and "--force" in message for message in payload["errors"]), payload["errors"])
        self.assertEqual(self.snapshot(target), {"sentinel.txt": b"keep-me"})
        self.assertEqual([e[0] for e in self.log_entries()], ["verify"])

        # dry-run with --force reports the overwrite plan but still writes nothing.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "existing-mod", dest=str(dest), dry_run=True, force=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["already_exists"])
        self.assertFalse(payload["installed"])
        self.assertTrue(payload["verified"])
        self.assertEqual(self.snapshot(target), {"sentinel.txt": b"keep-me"})
        self.assertEqual([e[0] for e in self.log_entries()], ["verify"])

        # install without --force: refused before any tool call; target untouched.
        self.clear_log()
        code, stdout, stderr = self.run_install(index, "existing-mod", dest=str(dest))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["already_exists"])
        self.assertFalse(payload["installed"])
        self.assertFalse(payload["verified"])
        self.assertFalse(payload["archive"]["verified"])
        self.assertIsNone(payload["check"])
        self.assertEqual(
            payload["errors"],
            [f"target already exists: {target.resolve()} (pass --force to overwrite)"],
        )
        self.assertEqual(self.snapshot(target), {"sentinel.txt": b"keep-me"})
        self.assertEqual(self.log_entries(), [], "refusal must happen before invoking upstream pack install")

        # Human refusal output.
        code, human, stderr = self.run_install(index, "existing-mod", dest=str(dest), json=False)
        self.assertEqual(code, 1, stderr)
        self.assertIn("install: existing-mod", human)
        self.assertIn("target: " + str(target.resolve()) + " (already exists)", human)
        self.assertIn("target already exists", human)
        self.assertIn("install: FAILED (1 error(s))", human)
        self.assertNotIn("Next steps:", human)

        # install --force replaces the target (the sentinel is removed).
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "existing-mod", dest=str(dest), force=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["already_exists"])
        self.assertTrue(payload["installed"])
        self.assertTrue(payload["check"]["ok"])
        self.assertFalse((target / "sentinel.txt").exists())
        self.assertEqual(self.snapshot(target), self.snapshot(mod))
        self.assertEqual(
            self.log_entries()[0],
            ["install", str(index.resolve()), "existing-mod", "--dest", str(dest.resolve()), "--force"],
        )

    def test_install_default_dest_and_relative_paths(self) -> None:
        mod = self.write_mod("cwd-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        self.build_index(archives)
        workdir = self.tmp / "workdir"
        workdir.mkdir()
        old_cwd = os.getcwd()
        os.chdir(workdir)
        try:
            with mock.patch.dict(os.environ, self._env()):
                code, stdout, stderr = self.run_install(
                    Path("..") / "dist" / "index.json", "cwd-mod", dest=None, json=True
                )
            self.assertEqual(code, 0, stderr)
            payload = json.loads(stdout)
            self.assertTrue(payload["ok"])
            dest = workdir / "runtime_mods"
            self.assertEqual(payload["dest"], str(dest.resolve()))
            self.assertEqual(payload["index"], str((self.tmp / "dist" / "index.json").resolve()))
            self.assertEqual(payload["target"], str((dest / "cwd-mod").resolve()))
            self.assertTrue((dest / "cwd-mod" / "mod.ini").is_file())
            self.assertEqual((dest / "cwd-mod" / "mod.ini").read_text(encoding="utf-8"), (mod / "mod.ini").read_text(encoding="utf-8"))
            self.assertTrue(self.snapshot(dest / "cwd-mod"))
        finally:
            os.chdir(old_cwd)

    # ------------------------------------------------------------------ install: validation / safety

    def test_validate_mod_id(self) -> None:
        self.assertEqual(distribution.validate_mod_id("hello-f1"), "hello-f1")
        self.assertEqual(distribution.validate_mod_id("a" * 48), "a" * 48)
        self.assertEqual(distribution.validate_mod_id("Mod_1.2-x"), "Mod_1.2-x")
        self.assertEqual(distribution.validate_mod_id(".hidden"), ".hidden")
        for bad in (
            "", ".", "..", "../evil", "a/b", "a\\b", "a..b", "bad id", "a" * 49,
            "CON", "nul", "COM1", "lpt9.txt", "x:y", "x*y", "héllo",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(distribution.FatalError):
                    distribution.validate_mod_id(bad)

    def test_install_unsafe_ids_rejected_fatal(self) -> None:
        mod = self.write_mod("safe-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"
        self.clear_log()

        for bad in ("../evil", "a/b", "a\\b", "..", ".", "a..b", "bad id", "x" * 49, "", "CON"):
            with self.subTest(bad=bad):
                code, stdout, stderr = self.run_install(index, bad, dest=str(dest))
                self.assertEqual(code, 2)
                self.assertTrue(
                    "invalid mod id" in stderr or "unsafe mod id" in stderr,
                    stderr,
                )
                payload = json.loads(stdout)
                self.assertFalse(payload["ok"])
                self.assertFalse(payload["installed"])
                self.assertFalse(payload["verified"])
                self.assertIsNone(payload["archive"])
                self.assertIsNone(payload["check"])
                self.assertTrue(payload["errors"])
                self.assertFalse(dest.exists(), "unsafe ids must never create the destination")
                self.assertFalse((self.tmp / "evil").exists())
                self.assertEqual(self.log_entries(), [])

        # Human fatal for an unsafe id: stderr only, stdout empty.
        code, stdout, stderr = self.run_install(index, "../evil", dest=str(dest), json=False)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("invalid mod id", stderr)
        self.assertFalse(dest.exists())

    def test_install_index_traversal_and_unsafe_archive_names(self) -> None:
        mod = self.write_mod("traversal-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        arc = self.pack_mod(mod, archives)
        outside = self.tmp / "outside.rmod"
        outside.write_bytes(arc.read_bytes())
        (archives / "sub").mkdir()
        nested = archives / "sub" / "nested.rmod"
        nested.write_bytes(arc.read_bytes())
        self.clear_log()

        cases = [
            ("../outside.rmod", "unsafe archive file name"),
            ("sub/nested.rmod", "unsafe archive file name"),
            ("C:\\evil.rmod", "unsafe archive file name"),
            ("/abs/evil.rmod", "unsafe archive file name"),
            ("evil..rmod", "unsafe archive file name"),
            ("ev:il.rmod", "unsafe archive file name"),
            ("", "no archive file name"),
            (None, "no archive file name"),
        ]
        for position, (raw_file, needle) in enumerate(cases):
            with self.subTest(file=raw_file):
                bad_index = self.tmp / f"bad-index-{position}.json"
                entry = self.entry_for(outside, "traversal-mod", file=raw_file)
                self.write_index(bad_index, [entry])
                dest = self.tmp / f"dest-{position}"
                code, stdout, stderr = self.run_install(bad_index, "traversal-mod", dest=str(dest))
                self.assertEqual(code, 1, (raw_file, stderr))
                self.assertEqual(stderr, "")
                payload = json.loads(stdout)
                self.assertFalse(payload["ok"])
                self.assertFalse(payload["installed"])
                self.assertFalse(payload["verified"])
                self.assertFalse(payload["archive"]["verified"])
                self.assertIsNone(payload["check"])
                self.assertTrue(any(needle in message for message in payload["errors"]), payload["errors"])
                self.assertFalse(dest.exists(), "unsafe archive names must not reach upstream install")
                self.assertFalse((self.tmp / "evil").exists())
                self.assertEqual(self.log_entries(), [])

        # A symlink in the index directory pointing outside is refused as an escape.
        link = archives / "escape.rmod"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            bad_index = archives / "symlink-index.json"
            self.write_index(bad_index, [self.entry_for(outside, "traversal-mod", file="escape.rmod")])
            dest = self.tmp / "dest-symlink"
            code, stdout, stderr = self.run_install(bad_index, "traversal-mod", dest=str(dest))
            self.assertEqual(code, 1, stderr)
            payload = json.loads(stdout)
            self.assertFalse(payload["ok"])
            self.assertTrue(any("resolves outside the index directory" in message for message in payload["errors"]), payload["errors"])
            self.assertFalse(dest.exists())
            self.assertEqual(self.log_entries(), [])

        # Safe name but missing archive: clear "archive not found", exit 1.
        missing_index = self.tmp / "missing-archive-index.json"
        self.write_index(missing_index, [self.entry_for(archives / "nope.rmod", "traversal-mod", file="nope.rmod")])
        dest = self.tmp / "dest-missing"
        code, stdout, stderr = self.run_install(missing_index, "traversal-mod", dest=str(dest))
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["archive"]["file"], "nope.rmod")
        self.assertTrue(any("archive not found" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse(dest.exists())
        self.assertEqual(self.log_entries(), [])

    def test_install_sha256_mismatch_and_missing_sha(self) -> None:
        mod = self.write_mod("tamper-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        arc = self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"

        # Tamper with the archive after indexing: sha256 mismatch, exit 1, no upstream call.
        arc.write_bytes(arc.read_bytes() + b"tampered")
        self.clear_log()
        for dry_run in (True, False):
            code, stdout, stderr = self.run_install(index, "tamper-mod", dest=str(dest), dry_run=dry_run)
            self.assertEqual(code, 1, stderr)
            self.assertEqual(stderr, "")
            payload = json.loads(stdout)
            self.assertFalse(payload["ok"])
            self.assertFalse(payload["verified"])
            self.assertFalse(payload["archive"]["verified"])
            self.assertFalse(payload["installed"])
            self.assertIsNone(payload["check"])
            self.assertTrue(any("sha256 mismatch" in message for message in payload["errors"]), payload["errors"])
            self.assertEqual(payload["archive"]["sha256"], hashlib.sha256(arc.read_bytes()).hexdigest())
            self.assertFalse(dest.exists())
            self.assertEqual(self.log_entries(), [], "sha256 mismatch must be caught before verify/install")

        # Missing/invalid sha256 in the index entry: refuse to install unverified content.
        for position, bad_sha in enumerate((None, "", "abc123", "z" * 64, 123)):
            with self.subTest(sha=bad_sha):
                bad_index = archives / f"bad-sha-{position}.json"
                entry = self.entry_for(arc, "tamper-mod", sha256=bad_sha)
                self.write_index(bad_index, [entry])
                code, stdout, stderr = self.run_install(bad_index, "tamper-mod", dest=str(dest))
                self.assertEqual(code, 1, stderr)
                payload = json.loads(stdout)
                self.assertFalse(payload["ok"])
                self.assertTrue(any("no valid sha256" in message for message in payload["errors"]), payload["errors"])
                self.assertFalse(dest.exists())
                self.assertEqual(self.log_entries(), [])

    def test_install_missing_id(self) -> None:
        mod = self.write_mod("present-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"
        self.clear_log()

        code, stdout, stderr = self.run_install(index, "absent-mod", dest=str(dest))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mod_id"], "absent-mod")
        self.assertIsNone(payload["archive"])
        self.assertFalse(payload["installed"])
        self.assertFalse(payload["verified"])
        self.assertIsNone(payload["check"])
        self.assertEqual(payload["errors"], [f"mod 'absent-mod' is not in index {index.resolve()}"])
        self.assertFalse(dest.exists())
        self.assertEqual(self.log_entries(), [])

        code, human, stderr = self.run_install(index, "absent-mod", dest=str(dest), json=False)
        self.assertEqual(code, 1, stderr)
        self.assertIn("install: absent-mod", human)
        self.assertIn("errors:", human)
        self.assertIn("is not in index", human)
        self.assertIn("install: FAILED (1 error(s))", human)
        self.assertNotIn("Next steps:", human)

    def test_install_missing_or_invalid_index_fatal(self) -> None:
        dest = self.tmp / "runtime_mods"
        self.clear_log()

        missing = self.tmp / "no-such-index.json"
        code, stdout, stderr = self.run_install(missing, dest=str(dest))
        self.assertEqual(code, 2)
        self.assertIn("index not found", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["index"], str(missing.resolve()))
        self.assertEqual(payload["index_dir"], str(self.tmp.resolve()))
        self.assertEqual(payload["dest"], str(dest.resolve()))
        self.assertEqual(payload["target"], str((dest / "hello-f1").resolve()))
        self.assertEqual(payload["errors"], [f"index not found: {missing.resolve()}"])
        self.assertFalse(dest.exists())
        self.assertEqual(self.log_entries(), [])

        # Human fatal: stderr only, stdout empty.
        code, stdout, stderr = self.run_install(missing, dest=str(dest), json=False)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("index not found", stderr)

        # Index path is a directory.
        code, stdout, stderr = self.run_install(self.tmp, dest=str(dest))
        self.assertEqual(code, 2)
        self.assertIn("index is not a file", stderr)
        self.assertFalse(json.loads(stdout)["ok"])

        # Invalid JSON / wrong format / bad mods shape are fatal with JSON error payloads.
        bad_json = self.tmp / "bad-json.json"
        bad_json.write_text("{not json", encoding="utf-8")
        code, stdout, stderr = self.run_install(bad_json, dest=str(dest))
        self.assertEqual(code, 2)
        self.assertIn("invalid index", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("invalid JSON" in message for message in payload["errors"]), payload["errors"])

        bad_format = self.tmp / "bad-format.json"
        bad_format.write_text(json.dumps({"format": 2, "mods": []}), encoding="utf-8")
        code, stdout, stderr = self.run_install(bad_format, dest=str(dest))
        self.assertEqual(code, 2)
        payload = json.loads(stdout)
        self.assertTrue(any("unsupported format" in message for message in payload["errors"]), payload["errors"])

        bad_mods = self.tmp / "bad-mods.json"
        bad_mods.write_text(json.dumps({"format": 1, "mods": {"id": "x"}}), encoding="utf-8")
        code, stdout, stderr = self.run_install(bad_mods, dest=str(dest))
        self.assertEqual(code, 2)
        payload = json.loads(stdout)
        self.assertTrue(any("'mods' must be a list" in message for message in payload["errors"]), payload["errors"])

        bad_entry = self.tmp / "bad-entry.json"
        bad_entry.write_text(json.dumps({"format": 1, "mods": ["not-an-object"]}), encoding="utf-8")
        code, stdout, stderr = self.run_install(bad_entry, dest=str(dest))
        self.assertEqual(code, 2)
        payload = json.loads(stdout)
        self.assertTrue(any("mods[0] is not an object" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse(dest.exists())
        self.assertEqual(self.log_entries(), [])

    def test_install_option_and_dest_fatal_errors(self) -> None:
        mod = self.write_mod("option-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"
        keyfile = self.tmp / "hmac.key"
        keyfile.write_text("FAKE-HMAC-KEY:x", encoding="utf-8")
        _key, pub = self.keygen()
        self.clear_log()

        # --key + --pub mutually exclusive: fatal 2, structured JSON error payload.
        code, stdout, stderr = self.run_install(index, "option-mod", dest=str(dest), key=str(keyfile), pub=str(pub))
        self.assertEqual(code, 2)
        self.assertIn("mutually exclusive", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["errors"], ["--key and --pub are mutually exclusive: pass one, or neither"])
        self.assertEqual(self.log_entries(), [])

        # Missing key/pub files.
        code, stdout, stderr = self.run_install(index, "option-mod", dest=str(dest), pub=str(self.tmp / "missing.pub"))
        self.assertEqual(code, 2)
        self.assertIn("public key not found", stderr)
        self.assertFalse(json.loads(stdout)["ok"])
        code, stdout, stderr = self.run_install(index, "option-mod", dest=str(dest), key=str(self.tmp / "missing.key"))
        self.assertEqual(code, 2)
        self.assertIn("HMAC key file not found", stderr)

        # Destination is an existing file.
        dest_file = self.tmp / "runtime_mods_file"
        dest_file.write_text("x", encoding="utf-8")
        code, stdout, stderr = self.run_install(index, "option-mod", dest=str(dest_file))
        self.assertEqual(code, 2)
        self.assertIn("destination is not a directory", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["dest"], str(dest_file.resolve()))
        self.assertIsNone(payload["target"])
        self.assertEqual(dest_file.read_text(encoding="utf-8"), "x")
        code, stdout, stderr = self.run_install(index, "option-mod", dest=str(dest_file), json=False)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("destination is not a directory", stderr)

        # Empty --dest.
        code, stdout, stderr = self.run_install(index, "option-mod", dest="")
        self.assertEqual(code, 2)
        self.assertIn("--dest must name a directory", stderr)

        # Missing Relink checkout: fatal 2, no target created.
        def no_relink(_args: object) -> RelinkRepo:
            raise RelinkNotFound("找不到 MHGUXX-Relink 检出")

        code, stdout, stderr = self.run_install(index, "option-mod", dest=str(dest), resolver=no_relink)
        self.assertEqual(code, 2)
        self.assertIn("MHGUXX-Relink", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["installed"])
        self.assertFalse(dest.exists())
        self.assertEqual(self.log_entries(), [])

    # ------------------------------------------------------------------ install: check + upstream failures

    def test_install_check_failure_is_exit1_with_installed_true(self) -> None:
        mod = self.write_mod("bad-check", root=self.tmp / "mods", game="1.3.0")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"
        self.clear_log()

        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(index, "bad-check", dest=str(dest))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["installed"], "the copy itself succeeded and must be reported as installed")
        self.assertTrue(payload["verified"])
        self.assertTrue(payload["archive"]["verified"])
        target = dest / "bad-check"
        self.assertTrue(target.is_dir())
        check = payload["check"]
        self.assertEqual(list(check), CHECK_KEYS)
        self.assertFalse(check["ok"])
        self.assertEqual(check["returncode"], 1)
        self.assertEqual(check["errors"], ["mod.ini: game is not 1.4.0"])
        self.assertEqual(check["warnings"], [])
        self.assertIn(f"{target.resolve()}: 1 error(s), 0 warning(s)", check["stdout"])
        self.assertEqual(payload["errors"], ["check: mod.ini: game is not 1.4.0"])
        self.assertEqual(payload["warnings"], [])
        self.assertEqual([e[0] for e in self.log_entries()], ["install"])

        # Human output: installed yes, check FAIL, overall FAILED.
        code, human, stderr = self.run_install(index, "bad-check", dest=str(dest), force=True, json=False)
        self.assertEqual(code, 1, stderr)
        self.assertIn("installed: yes", human)
        self.assertIn("check: FAIL (exit 1; 1 error(s), 0 warning(s))", human)
        self.assertIn("errors:", human)
        self.assertIn("check: mod.ini: game is not 1.4.0", human)
        self.assertIn("install: FAILED (1 error(s))", human)
        self.assertNotIn("Next steps:", human)

    def test_install_check_warning_is_non_blocking(self) -> None:
        mod = self.write_mod("warn-check", root=self.tmp / "mods", extra_files={"warn.flag": "1"})
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"

        code, stdout, stderr = self.run_install(index, "warn-check", dest=str(dest))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["installed"])
        check = payload["check"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["returncode"], 0)
        self.assertEqual(check["errors"], [])
        self.assertEqual(check["warnings"], ["entry: rm.foo is not a known rm.* API"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], ["check: entry: rm.foo is not a known rm.* API"])

    def test_install_check_tool_missing_is_recorded_failure(self) -> None:
        mod = self.write_mod("no-checker", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"
        (self.sdk / "rmod_check.py").unlink()

        code, stdout, stderr = self.run_install(index, "no-checker", dest=str(dest))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["installed"])
        check = payload["check"]
        self.assertFalse(check["ok"])
        self.assertIsNone(check["returncode"])
        self.assertTrue(any("check failed to run" in message for message in check["errors"]), check["errors"])
        self.assertTrue(any(message.startswith("check: ") for message in payload["errors"]), payload["errors"])
        self.assertTrue((dest / "no-checker" / "mod.ini").is_file())

    def test_install_upstream_install_failures(self) -> None:
        mod = self.write_mod("fail-mod", root=self.tmp / "mods")
        archives = self.tmp / "dist"
        self.pack_mod(mod, archives)
        index = self.build_index(archives)
        dest = self.tmp / "runtime_mods"

        # Upstream exit 2 (unexpected) is fatal: stderr + JSON error payload.
        with mock.patch.dict(os.environ, self._env(STUB_INSTALL_RC="2")):
            code, stdout, stderr = self.run_install(index, "fail-mod", dest=str(dest))
        self.assertEqual(code, 2)
        self.assertIn("install failed (exit 2)", stderr)
        self.assertIn("simulated install failure", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["installed"])
        self.assertFalse(payload["verified"])
        self.assertIsNone(payload["check"])
        self.assertTrue(any("simulated install failure" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse(dest.exists())
        self.assertEqual([e[0] for e in self.log_entries()], ["install"])

        # Upstream exit 1 is a distribution failure: report on stdout, exit 1.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env(STUB_INSTALL_RC="1")):
            code, stdout, stderr = self.run_install(index, "fail-mod", dest=str(dest))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["installed"])
        self.assertFalse(payload["verified"])
        self.assertIsNone(payload["check"])
        self.assertTrue(any("simulated install failure" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse(dest.exists())
        self.assertEqual([e[0] for e in self.log_entries()], ["install"])

        # Upstream claims success but leaves no target: detected and reported as failure.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env(STUB_INSTALL_NO_TARGET="1")):
            code, stdout, stderr = self.run_install(index, "fail-mod", dest=str(dest))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["installed"])
        self.assertIsNone(payload["check"])
        self.assertTrue(any("did not create" in message or "was not created" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse((dest / "fail-mod").exists())
        self.assertEqual([e[0] for e in self.log_entries()], ["install"])

    # ------------------------------------------------------------------ index signing (Ed25519)

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_index_sign_ed25519_signature_format_and_json(self) -> None:
        key, pub = self.keygen()
        archives = self.tmp / "signed-dist"
        mod = self.write_mod("signed-index-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives, key=key)
        self.clear_log()

        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), sign_key=str(key), pub=str(pub))
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INDEX_KEYS)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["returncode"], 0)
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        index_path = archives / "index.json"
        sig_path = archives / "index.json.sig"
        self.assertEqual(
            payload["signature"],
            {"path": str(sig_path.resolve()), "alg": "ed25519", "signed": True},
        )
        self.assertTrue(index_path.is_file())
        self.assertTrue(sig_path.is_file())

        # Exact detached format: one ASCII line ``ed25519:<base64(raw 64 bytes)>\n``.
        sig_text = sig_path.read_text(encoding="ascii")
        self.assertTrue(sig_text.startswith("ed25519:"), sig_text)
        self.assertTrue(sig_text.endswith("\n"), sig_text)
        self.assertEqual(sig_text.count("\n"), 1)
        raw_sig = base64.b64decode(sig_text[len("ed25519:") : -1], validate=True)
        self.assertEqual(len(raw_sig), 64)
        _verify_index_signature_independent(self, index_path, sig_path, pub)

        # --sign-key is independent from --pub: upstream only gets the archive
        # verification flag; rmtool itself writes the index signature.
        self.assertEqual(
            self.log_entries(),
            [
                [
                    "index",
                    str(archives.resolve()),
                    "-o",
                    str(index_path.resolve()),
                    "--ed25519-pub",
                    str(pub.resolve()),
                ]
            ],
        )
        self.assertTrue(payload["entries"][0]["signed"])
        self.assertEqual(payload["entries"][0]["signature"], "ed25519")

        # Human output mentions the signed index.
        with mock.patch.dict(os.environ, self._env()):
            code, human, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), pub=str(pub), force=True, json=False
            )
        self.assertEqual(code, 0, stderr)
        self.assertIn(f"signature: {sig_path.resolve()} (ed25519, signed)", human)
        self.assertIn("index: OK", human)

        # Custom --out: default signature is <out>.sig next to the index.
        out2 = self.tmp / "nested" / "custom-index.json"
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), out=str(out2), sign_key=str(key)
            )
        self.assertEqual(code, 0, stderr)
        payload2 = json.loads(stdout)
        sig2 = Path(str(out2.resolve()) + ".sig")
        self.assertEqual(
            payload2["signature"], {"path": str(sig2), "alg": "ed25519", "signed": True}
        )
        self.assertTrue(sig2.is_file())
        _verify_index_signature_independent(self, out2, sig2, pub)

        # --sig-out overrides the signature path (parents are created).
        out3 = self.tmp / "other" / "third-index.json"
        sig3 = self.tmp / "custom-sigs" / "manual.sig"
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), out=str(out3), sign_key=str(key), sig_out=str(sig3)
            )
        self.assertEqual(code, 0, stderr)
        payload3 = json.loads(stdout)
        self.assertEqual(
            payload3["signature"],
            {"path": str(sig3.resolve()), "alg": "ed25519", "signed": True},
        )
        _verify_index_signature_independent(self, out3, sig3, pub)
        self.assertFalse((out3.parent / (out3.name + ".sig")).exists())

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_index_sign_refuses_existing_signature_and_force_overwrites(self) -> None:
        key, pub = self.keygen()
        archives = self.tmp / "sig-overwrite"
        mod = self.write_mod("sig-overwrite-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        index_path = archives / "index.json"
        sig_path = archives / "index.json.sig"
        self.clear_log()

        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), sign_key=str(key))
        self.assertEqual(code, 0, stderr)
        first_index = index_path.read_bytes()
        first_sig = sig_path.read_bytes()
        self.assertTrue(first_sig.startswith(b"ed25519:"))
        _verify_index_signature_independent(self, index_path, sig_path, pub)

        # Existing index (and signature) without --force: refused before upstream.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), sign_key=str(key))
        self.assertEqual(code, 2)
        self.assertIn("output already exists", stderr)
        self.assertIn("--force", stderr)
        error_payload = json.loads(stdout)
        self.assertFalse(error_payload["ok"])
        self.assertIsNone(error_payload["signature"])
        self.assertEqual(
            error_payload["errors"],
            [f"output already exists: {index_path.resolve()} (pass --force to overwrite)"],
        )
        self.assertEqual(index_path.read_bytes(), first_index)
        self.assertEqual(sig_path.read_bytes(), first_sig)
        self.assertEqual(self.log_entries(), [])

        # --force overwrites both index and signature with a fresh valid pair.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), force=True
            )
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertIsNotNone(payload["signature"])
        _verify_index_signature_independent(self, index_path, sig_path, pub)
        self.assertEqual(len(self.log_entries()), 1)

        # Index absent but a signature already exists: refused without --force
        # (before any upstream call); sentinel signature is preserved.
        index_path.unlink()
        sig_path.write_text("sentinel-old-signature\n", encoding="ascii")
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), sign_key=str(key))
        self.assertEqual(code, 2)
        self.assertIn("signature already exists", stderr)
        self.assertIn(str(sig_path.resolve()), stderr)
        self.assertIn("--force", stderr)
        error_payload = json.loads(stdout)
        self.assertFalse(error_payload["ok"])
        self.assertIsNone(error_payload["signature"])
        self.assertEqual(
            error_payload["errors"],
            [f"signature already exists: {sig_path.resolve()} (pass --force to overwrite)"],
        )
        self.assertFalse(index_path.exists())
        self.assertEqual(sig_path.read_text(encoding="ascii"), "sentinel-old-signature\n")
        self.assertEqual(self.log_entries(), [])

        # --force replaces the sentinel with a valid signature over the new index.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), force=True
            )
        self.assertEqual(code, 0, stderr)
        self.assertNotEqual(sig_path.read_text(encoding="ascii"), "sentinel-old-signature\n")
        _verify_index_signature_independent(self, index_path, sig_path, pub)
        self.assertEqual(len(self.log_entries()), 1)

        # Custom --sig-out that already exists is refused without --force too.
        other_out = self.tmp / "other-out" / "index.json"
        custom_sig = self.tmp / "other-out" / "existing.sig"
        custom_sig.parent.mkdir(parents=True, exist_ok=True)
        custom_sig.write_text("sentinel-custom\n", encoding="ascii")
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives),
                out=str(other_out),
                sign_key=str(key),
                sig_out=str(custom_sig),
            )
        self.assertEqual(code, 2)
        self.assertIn("signature already exists", stderr)
        self.assertIn(str(custom_sig.resolve()), stderr)
        error_payload = json.loads(stdout)
        self.assertFalse(error_payload["ok"])
        self.assertIsNone(error_payload["signature"])
        self.assertFalse(other_out.exists())
        self.assertEqual(custom_sig.read_text(encoding="ascii"), "sentinel-custom\n")
        self.assertEqual(self.log_entries(), [])

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_index_sign_is_independent_from_archive_hmac_key(self) -> None:
        key, pub = self.keygen()
        archives = self.tmp / "hmac-sign"
        mod = self.write_mod("hmac-sign-mod", root=self.tmp / "mods")
        keyfile = self.tmp / "hmac.key"
        keyfile.write_text("FAKE-HMAC-KEY:0123456789abcdef", encoding="utf-8")
        self.make_archive_fixture(
            archives, mod, "hmac-sign-mod-1.0.0.rmod", sig="FAKE-HMAC:0123456789abcdef"
        )
        self.clear_log()

        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), key=str(keyfile), sign_key=str(key)
            )
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["entries"][0]["signature"], "hmac-sha256")
        self.assertIsNotNone(payload["signature"])
        index = archives / "index.json"
        sig = archives / "index.json.sig"
        self.assertEqual(
            payload["signature"],
            {"path": str(sig.resolve()), "alg": "ed25519", "signed": True},
        )
        _verify_index_signature_independent(self, index, sig, pub)
        # Upstream only receives the HMAC archive-verification key; the Ed25519
        # index signature is produced by rmtool.
        self.assertEqual(
            self.log_entries(),
            [[
                "index",
                str(archives.resolve()),
                "-o",
                str(index.resolve()),
                "--key",
                str(keyfile.resolve()),
            ]],
        )

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_index_sign_skips_on_rc1_invalid_output_and_rc2(self) -> None:
        key, _pub = self.keygen()
        archives = self.tmp / "skip-sign"
        good = self.write_mod("good-sign-mod", root=self.tmp / "mods")
        self.pack_mod(good, archives)
        (archives / "bad-one.rmod").write_text("not an archive", encoding="utf-8")
        index_path = archives / "index.json"
        sig_path = archives / "index.json.sig"
        self.clear_log()

        # Upstream skipped an invalid archive (rc 1): index is written, but no
        # signature is created (sign only valid, rc-0 indexes).
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives), sign_key=str(key))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 1)
        self.assertIsNone(payload["signature"])
        self.assertFalse(sig_path.exists())
        self.assertTrue(index_path.is_file())
        self.assertTrue(
            any("index signature not written" in message for message in payload["warnings"]),
            payload["warnings"],
        )
        self.assertEqual(len(self.log_entries()), 1)

        # Sign a clean index, then break the directory again and re-index with
        # --force: the skipped-archive run removes the now-stale signature.
        (archives / "bad-one.rmod").unlink()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), force=True
            )
        self.assertEqual(code, 0, stderr)
        self.assertTrue(sig_path.is_file())
        _verify_index_signature_independent(self, index_path, sig_path, _pub)

        (archives / "bad-one.rmod").write_text("not an archive", encoding="utf-8")
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), force=True
            )
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["signature"])
        self.assertFalse(sig_path.exists(), "stale signature must be removed when signing is skipped")
        self.assertTrue(any("index signature not written" in m for m in payload["warnings"]), payload["warnings"])
        self.assertTrue(any("removed stale signature" in m for m in payload["warnings"]), payload["warnings"])

        # Upstream rc 0 but invalid JSON output: no signature, warning, exit 1.
        invalid_dir = self.tmp / "invalid-sign"
        invalid_mod = self.write_mod("invalid-sign-mod", root=self.tmp / "mods")
        self.pack_mod(invalid_mod, invalid_dir)
        self.clear_log()
        with mock.patch.dict(os.environ, self._env(STUB_INDEX_INVALID="1")):
            code, stdout, stderr = self.run_index(
                dir=str(invalid_dir), sign_key=str(key)
            )
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 0)
        self.assertIsNone(payload["signature"])
        self.assertFalse((invalid_dir / "index.json.sig").exists())
        self.assertTrue(any("index signature not written" in m for m in payload["warnings"]), payload["warnings"])
        self.assertTrue(any("invalid index output" in m for m in payload["errors"]), payload["errors"])

        # Upstream rc 2: fatal 2, no signature; an existing signature (with
        # --force) is discarded so it cannot be paired with a possibly-changed index.
        self.clear_log()
        (archives / "bad-one.rmod").unlink()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), force=True
            )
        self.assertEqual(code, 0, stderr)
        self.assertTrue(sig_path.is_file())
        self.clear_log()
        with mock.patch.dict(os.environ, self._env(STUB_INDEX_RC="2")):
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), force=True
            )
        self.assertEqual(code, 2)
        self.assertIn("index failed (exit 2)", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertIsNone(payload["signature"])
        self.assertFalse(sig_path.exists())
        self.assertTrue(any("index signature not written" in m for m in payload["warnings"]), payload["warnings"])
        self.assertTrue(any("removed stale signature" in m for m in payload["warnings"]), payload["warnings"])

    def test_index_sign_fatal_setup_errors(self) -> None:
        archives = self.tmp / "fatal-sign"
        mod = self.write_mod("fatal-sign-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        key, _pub = self.keygen()
        self.clear_log()

        # Missing signing key file: fatal 2, structured JSON with signature null,
        # no upstream call and no output written.
        missing = self.tmp / "missing-sign.key"
        code, stdout, stderr = self.run_index(dir=str(archives), sign_key=str(missing))
        self.assertEqual(code, 2)
        self.assertIn("signing key not found", stderr)
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INDEX_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertIsNone(payload["signature"])
        self.assertEqual(payload["errors"], [f"signing key not found: {missing.resolve()}"])
        self.assertFalse((archives / "index.json").exists())
        self.assertFalse((archives / "index.json.sig").exists())
        self.assertEqual(self.log_entries(), [])

        # Human fatal: stderr only, stdout empty.
        code, stdout, stderr = self.run_index(
            dir=str(archives), sign_key=str(missing), json=False
        )
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("signing key not found", stderr)

        # Empty --sign-key path.
        code, stdout, stderr = self.run_index(dir=str(archives), sign_key="")
        self.assertEqual(code, 2)
        self.assertIn("--sign-key must name a path", stderr)
        self.assertIsNone(json.loads(stdout)["signature"])
        self.assertEqual(self.log_entries(), [])

        # --sig-out requires --sign-key; empty --sig-out must name a file.
        code, stdout, stderr = self.run_index(dir=str(archives), sig_out=str(self.tmp / "x.sig"))
        self.assertEqual(code, 2)
        self.assertIn("--sig-out requires --sign-key", stderr)
        self.assertIsNone(json.loads(stdout)["signature"])
        code, stdout, stderr = self.run_index(dir=str(archives), sign_key=str(key), sig_out="")
        self.assertEqual(code, 2)
        self.assertIn("--sig-out must name a file", stderr)
        self.assertEqual(self.log_entries(), [])

        if HAS_CRYPTO:
            # --sig-out equal to --out is refused.
            same = archives / "same.json"
            code, stdout, stderr = self.run_index(
                dir=str(archives), out=str(same), sign_key=str(key), sig_out=str(same)
            )
            self.assertEqual(code, 2)
            self.assertIn("--sig-out must differ from --out", stderr)
            self.assertFalse(same.exists())
            self.assertEqual(self.log_entries(), [])

            # --sig-out pointing at a directory is fatal before upstream.
            sig_dir = self.tmp / "sig-is-dir"
            sig_dir.mkdir()
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), sig_out=str(sig_dir)
            )
            self.assertEqual(code, 2)
            self.assertIn("--sig-out is a directory", stderr)
            self.assertFalse((archives / "index.json").exists())
            self.assertEqual(self.log_entries(), [])

        # --sign-key stays independent from archive verification options, but
        # --key/--pub are still mutually exclusive.
        keyfile = self.tmp / "hmac.key"
        keyfile.write_text("FAKE-HMAC-KEY:0123456789abcdef", encoding="utf-8")
        code, stdout, stderr = self.run_index(
            dir=str(archives), sign_key=str(key), key=str(keyfile), pub=str(self.tmp / "x.pub")
        )
        self.assertEqual(code, 2)
        self.assertIn("mutually exclusive", stderr)
        self.assertIsNone(json.loads(stdout)["signature"])
        self.assertEqual(self.log_entries(), [])

        # Missing cryptography (index signing): fatal 2 with the pip hint.
        with mock.patch.object(
            distribution,
            "_load_ed25519",
            side_effect=distribution.CryptoUnavailable(
                "Ed25519 index signatures need the Python 'cryptography' package: "
                "python -m pip install cryptography"
            ),
        ):
            code, stdout, stderr = self.run_index(dir=str(archives), sign_key=str(key))
        self.assertEqual(code, 2)
        self.assertIn("python -m pip install cryptography", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["signature"])
        self.assertTrue(
            any("python -m pip install cryptography" in message for message in payload["errors"]),
            payload["errors"],
        )
        self.assertFalse((archives / "index.json").exists())
        self.assertEqual(self.log_entries(), [])

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 key parsing")
    def test_index_sign_invalid_key_is_fatal(self) -> None:
        archives = self.tmp / "bad-key-sign"
        mod = self.write_mod("bad-key-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        key, pub = self.keygen()
        self.clear_log()

        bad = self.tmp / "bad.key"
        bad.write_text("this is not a private key\n", encoding="utf-8")
        for label, key_path in (("garbage", bad), ("public-key", pub)):
            with self.subTest(key=label):
                code, stdout, stderr = self.run_index(
                    dir=str(archives), sign_key=str(key_path)
                )
                self.assertEqual(code, 2)
                self.assertIn("invalid signing key", stderr)
                payload = json.loads(stdout)
                self.assertFalse(payload["ok"])
                self.assertIsNone(payload["signature"])
                self.assertTrue(any("invalid signing key" in m for m in payload["errors"]), payload["errors"])
                self.assertFalse((archives / "index.json").exists())
                self.assertFalse((archives / "index.json.sig").exists())
                self.assertEqual(self.log_entries(), [])

    def test_index_force_without_sign_key_removes_stale_signature_and_warns(self) -> None:
        archives = self.tmp / "stale-unsigned"
        mod = self.write_mod("stale-unsigned-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        index_path = archives / "index.json"
        sig_path = archives / "index.json.sig"
        index_path.write_text("old index sentinel", encoding="utf-8")
        sig_path.write_text("old signature sentinel\n", encoding="ascii")
        self.clear_log()

        # --force without --sign-key rewrites the unsigned index and removes the
        # stale sibling signature (reported as a warning; signature stays null).
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), force=True
            )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertIsNone(payload["signature"])
        self.assertFalse(sig_path.exists())
        self.assertTrue(index_path.is_file())
        self.assertNotEqual(index_path.read_text(encoding="utf-8"), "old index sentinel")
        self.assertTrue(
            any("removed stale signature" in message and str(sig_path.resolve()) in message
                for message in payload["warnings"]),
            payload["warnings"],
        )
        self.assertFalse(any("index signature not written" in message for message in payload["warnings"]))
        human = distribution.format_index_text(payload)
        self.assertIn("signature: none", human)
        self.assertIn("removed stale signature", human)
        self.assertEqual(len(self.log_entries()), 1)

        # Custom --out uses its own sibling <out>.sig for stale removal.
        custom_out = self.tmp / "custom-stale" / "my-index.json"
        custom_sig = Path(str(custom_out) + ".sig")
        custom_sig.parent.mkdir(parents=True, exist_ok=True)
        custom_out.write_text("old custom index", encoding="utf-8")
        custom_sig.write_text("old custom sig\n", encoding="ascii")
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), out=str(custom_out), force=True
            )
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertIsNone(payload["signature"])
        self.assertFalse(custom_sig.exists())
        self.assertTrue(
            any("removed stale signature" in message and str(custom_sig.resolve()) in message
                for message in payload["warnings"]),
            payload["warnings"],
        )

        # Without --force, an orphan stale signature next to a brand-new index
        # is left alone (refused only when signing would overwrite it) but a
        # warning tells the user the new index is unsigned.
        orphan = self.tmp / "orphan-sig"
        orphan_mod = self.write_mod("orphan-mod", root=self.tmp / "mods")
        self.pack_mod(orphan_mod, orphan)
        orphan_sig = orphan / "index.json.sig"
        orphan_sig.write_text("orphan-sentinel\n", encoding="ascii")
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(orphan))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertIsNone(payload["signature"])
        self.assertTrue(orphan_sig.is_file(), "stale signature must not be deleted without --force")
        self.assertTrue(
            any("stale signature file exists" in message for message in payload["warnings"]),
            payload["warnings"],
        )

    # ------------------------------------------------------------------ install --index-sig

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_install_index_sig_verifies_before_install(self) -> None:
        key, pub = self.keygen()
        mod = self.write_mod("hello-f1", root=self.tmp / "mods")
        archives = self.tmp / "signed-install"
        self.pack_mod(mod, archives, key=key)
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), pub=str(pub)
            )
        self.assertEqual(code, 0, stderr)
        index = archives / "index.json"
        sig = archives / "index.json.sig"
        _verify_index_signature_independent(self, index, sig, pub)
        dest = self.tmp / "runtime_mods"
        self.clear_log()

        # --dry-run with --index-sig + --pub: signature verified, archive
        # verified, nothing written.
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(
                index,
                "hello-f1",
                dest=str(dest),
                pub=str(pub),
                index_sig=str(sig),
                dry_run=True,
            )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INSTALL_KEYS)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            payload["index_signature"],
            {"path": str(sig.resolve()), "alg": "ed25519", "verified": True},
        )
        self.assertTrue(payload["archive"]["signed"])
        self.assertEqual(payload["archive"]["signature"], "ed25519")
        self.assertTrue(payload["archive"]["verified"])
        self.assertFalse(payload["installed"])
        self.assertFalse(payload["already_exists"])
        self.assertIsNone(payload["check"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        self.assertFalse(dest.exists())
        self.assertEqual(
            self.log_entries(),
            [["verify", str((archives / "hello-f1-1.0.0.rmod").resolve()), "--ed25519-pub", str(pub.resolve())]],
        )

        # Human dry-run mentions the verified index signature.
        with mock.patch.dict(os.environ, self._env()):
            code, human, stderr = self.run_install(
                index, "hello-f1", dest=str(dest), pub=str(pub), index_sig=str(sig),
                dry_run=True, json=False,
            )
        self.assertEqual(code, 0, stderr)
        self.assertIn(f"index signature: {sig.resolve()} (ed25519, verified)", human)
        self.assertIn("install: OK (dry-run; nothing written)", human)
        self.assertFalse(dest.exists())

        # Actual install: verified index signature + archive, then installed and checked.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(
                index, "hello-f1", dest=str(dest), pub=str(pub), index_sig=str(sig)
            )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INSTALL_KEYS)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            payload["index_signature"],
            {"path": str(sig.resolve()), "alg": "ed25519", "verified": True},
        )
        self.assertTrue(payload["installed"])
        self.assertTrue(payload["verified"])
        self.assertTrue(payload["check"]["ok"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        self.assertTrue((dest / "hello-f1" / "mod.ini").is_file())
        self.assertEqual(self.snapshot(dest / "hello-f1"), self.snapshot(mod))
        self.assertEqual(
            self.log_entries()[0],
            [
                "install",
                str(index.resolve()),
                "hello-f1",
                "--dest",
                str(dest.resolve()),
                "--ed25519-pub",
                str(pub.resolve()),
            ],
        )

        # Without --index-sig the old behavior is unchanged: index_signature null.
        self.clear_log()
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_install(
                index, "hello-f1", dest=str(dest), pub=str(pub), force=True
            )
        self.assertEqual(code, 0, stderr)
        self.assertIsNone(json.loads(stdout)["index_signature"])

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_install_index_sig_failures_are_exit1_before_any_call_or_write(self) -> None:
        key, pub = self.keygen()
        _other_key, wrong_pub = self.keygen("keys-b")
        mod = self.write_mod("hello-f1", root=self.tmp / "mods")
        archives = self.tmp / "tamper-dist"
        self.pack_mod(mod, archives, key=key)
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(
                dir=str(archives), sign_key=str(key), pub=str(pub)
            )
        self.assertEqual(code, 0, stderr)
        index = archives / "index.json"
        sig = archives / "index.json.sig"
        dest = self.tmp / "runtime_mods"
        self.clear_log()

        def expect_exit1(
            *,
            index_path: Path = index,
            sig_path: Path | str = sig,
            pub_path: Path | str = pub,
            needle: str,
        ) -> dict[str, object]:
            self.clear_log()
            before = index_path.read_bytes() if index_path.is_file() else None
            with mock.patch.dict(os.environ, self._env()):
                code, stdout, stderr = self.run_install(
                    index_path,
                    "hello-f1",
                    dest=str(dest),
                    pub=str(pub_path),
                    index_sig=str(sig_path),
                )
            self.assertEqual(code, 1, (needle, stderr))
            self.assertEqual(stderr, "")
            payload = json.loads(stdout)
            self.assertEqual(list(payload), INSTALL_KEYS)
            self.assertFalse(payload["ok"])
            self.assertIsNone(payload["index_signature"])
            self.assertIsNone(payload["archive"])
            self.assertFalse(payload["installed"])
            self.assertFalse(payload["verified"])
            self.assertIsNone(payload["check"])
            self.assertTrue(any(needle in message for message in payload["errors"]), (needle, payload["errors"]))
            self.assertFalse(dest.exists(), "verification failure must never write/install")
            self.assertEqual(self.log_entries(), [], "verification failure must never invoke upstream")
            if before is not None:
                self.assertEqual(index_path.read_bytes(), before)
            return payload

        # Missing signature file.
        missing_sig = self.tmp / "missing.sig"
        payload = expect_exit1(sig_path=missing_sig, needle="index signature not found")
        self.assertEqual(payload["errors"], [f"index signature not found: {missing_sig.resolve()}"])

        # Malformed signature files: wrong algorithm, missing prefix, bad base64,
        # wrong raw length, non-ASCII, multiple lines.
        malformed_dir = self.tmp / "malformed-sigs"
        malformed_dir.mkdir()
        good_raw = base64.b64decode(sig.read_text(encoding="ascii")[len("ed25519:") : -1])
        malformed = {
            "wrong-alg": b"hmac-sha256:" + b"00" * 32 + b"\n",
            "no-prefix": b"deadbeef\n",
            "bad-base64": b"ed25519:not-base64!!\n",
            "short-sig": b"ed25519:" + base64.b64encode(good_raw[:32]) + b"\n",
            "non-ascii": b"\xff\xfe\n",
            "two-lines": b"ed25519:" + base64.b64encode(good_raw) + b"\nextra\n",
            "empty": b"",
        }
        for name, data in malformed.items():
            with self.subTest(sig=name):
                bad_sig = malformed_dir / f"{name}.sig"
                bad_sig.write_bytes(data)
                payload = expect_exit1(sig_path=bad_sig, needle="index signature")
                self.assertIn("index signature", payload["errors"][0])

        # Wrong public key for an otherwise valid signature: mismatch.
        payload = expect_exit1(pub_path=wrong_pub, needle="ed25519 signature mismatch")
        self.assertIn("index signature mismatch", payload["errors"][0])

        # Bad public key content (file exists, not a PEM Ed25519 public key).
        bad_pub = self.tmp / "bad.pub"
        bad_pub.write_text("this is not a public key\n", encoding="utf-8")
        expect_exit1(pub_path=bad_pub, needle="invalid public key")

        # Tampered index byte (append a space): exact-byte signature check fails
        # even though the JSON document would still be parseable.
        tampered = archives / "tampered.json"
        tampered.write_bytes(index.read_bytes() + b" ")
        expect_exit1(index_path=tampered, needle="ed25519 signature mismatch")

        # Verification happens BEFORE index parsing: an invalid-JSON index with
        # the real signature yields exit 1 signature mismatch, not the fatal-2
        # "invalid index" parse error.
        not_json = archives / "not-json.json"
        not_json.write_bytes(b"this is not json")
        payload = expect_exit1(index_path=not_json, needle="ed25519 signature mismatch")
        self.assertFalse(any("invalid index" in message for message in payload["errors"]), payload["errors"])

    def test_install_index_sig_requires_pub_and_crypto(self) -> None:
        key, pub = self.keygen()
        archives = self.tmp / "option-dist"
        mod = self.write_mod("option-mod", root=self.tmp / "mods")
        self.pack_mod(mod, archives)
        with mock.patch.dict(os.environ, self._env()):
            code, stdout, stderr = self.run_index(dir=str(archives))
        self.assertEqual(code, 0, stderr)
        index = archives / "index.json"
        sig = self.tmp / "dummy.sig"
        sig.write_text("ed25519:AAAA\n", encoding="ascii")
        dest = self.tmp / "runtime_mods"
        hmac_key = self.tmp / "hmac.key"
        hmac_key.write_text("FAKE-HMAC-KEY:0123456789abcdef", encoding="utf-8")
        self.clear_log()

        # --index-sig without --pub is fatal 2 (before any upstream call/write).
        code, stdout, stderr = self.run_install(
            index, "option-mod", dest=str(dest), index_sig=str(sig)
        )
        self.assertEqual(code, 2)
        self.assertIn("--index-sig", stderr)
        self.assertIn("--pub", stderr)
        payload = json.loads(stdout)
        self.assertEqual(list(payload), INSTALL_KEYS)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["index_signature"])
        self.assertTrue(any("--index-sig requires --pub" in m for m in payload["errors"]), payload["errors"])
        self.assertFalse(dest.exists())
        self.assertEqual(self.log_entries(), [])

        # Human fatal: stderr only.
        code, stdout, stderr = self.run_install(
            index, "option-mod", dest=str(dest), index_sig=str(sig), json=False
        )
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("--index-sig requires --pub", stderr)

        # --key (HMAC) does not satisfy --index-sig's --pub requirement.
        code, stdout, stderr = self.run_install(
            index, "option-mod", dest=str(dest), key=str(hmac_key), index_sig=str(sig)
        )
        self.assertEqual(code, 2)
        self.assertIn("--index-sig requires --pub", stderr)
        self.assertIsNone(json.loads(stdout)["index_signature"])
        self.assertEqual(self.log_entries(), [])

        # Missing --pub file remains a fatal setup error.
        code, stdout, stderr = self.run_install(
            index, "option-mod", dest=str(dest), pub=str(self.tmp / "missing.pub"),
            index_sig=str(sig),
        )
        self.assertEqual(code, 2)
        self.assertIn("public key not found", stderr)
        self.assertEqual(self.log_entries(), [])

        # Empty --index-sig path.
        code, stdout, stderr = self.run_install(
            index, "option-mod", dest=str(dest), pub=str(pub), index_sig=""
        )
        self.assertEqual(code, 2)
        self.assertIn("--index-sig must name a path", stderr)
        self.assertEqual(self.log_entries(), [])

        # Missing cryptography: fatal 2 with the pip hint, structured JSON,
        # index_signature null, no upstream call and nothing written.
        pub_file = self.tmp / "dummy.pub"
        pub_file.write_text("not parsed because crypto is unavailable\n", encoding="utf-8")
        with mock.patch.object(
            distribution,
            "_load_ed25519",
            side_effect=distribution.CryptoUnavailable(
                "Ed25519 index signatures need the Python 'cryptography' package: "
                "python -m pip install cryptography"
            ),
        ):
            code, stdout, stderr = self.run_install(
                index, "option-mod", dest=str(dest), pub=str(pub_file), index_sig=str(sig)
            )
        self.assertEqual(code, 2)
        self.assertIn("python -m pip install cryptography", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["index_signature"])
        self.assertTrue(any("python -m pip install cryptography" in m for m in payload["errors"]), payload["errors"])
        self.assertFalse(dest.exists())
        self.assertEqual(self.log_entries(), [])


if __name__ == "__main__":
    unittest.main()
