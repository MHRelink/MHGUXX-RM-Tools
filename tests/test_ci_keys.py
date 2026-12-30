"""Tests for ``rmtool ci keys`` and ``rmtool ci secrets`` (CI signing keys/secrets).

Temp directories live under ``$TMPDIR`` (``.work/tmp`` by default), never
``/tmp``.  ``gh`` is replaced by a fake executable placed first on ``PATH``
(a POSIX ``gh`` shim or ``gh.cmd`` on Windows) that records argv/stdin and
emulates ``gh secret set/list/delete`` against a small JSON state file, so
every code path (set, list, delete, failures, redaction, dry-run, status,
revoke, JSON reports) runs offline.  Real GitHub validation is recorded in
``docs/evidence/2026-12-30-ci-secrets-automation.md``.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rmtool import ci

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)
HAS_CRYPTO = True
try:  # pragma: no cover - import probe
    import cryptography  # noqa: F401
except Exception:  # pragma: no cover
    HAS_CRYPTO = False

KEYS_PAYLOAD_KEYS = {
    "tool",
    "command",
    "ok",
    "mode",
    "out",
    "files",
    "written",
    "fingerprint",
    "fingerprint_alg",
    "public_key_b64",
    "secrets",
    "next_steps",
    "warnings",
    "errors",
}
KEYS_ERROR_KEYS = KEYS_PAYLOAD_KEYS | {"error"}

SECRETS_KEYS = {
    "tool",
    "command",
    "ok",
    "mode",
    "action",
    "repo",
    "dry_run",
    "key_dir",
    "fingerprint",
    "fingerprint_alg",
    "gh",
    "set",
    "failed",
    "not_attempted",
    "deleted",
    "already_absent",
    "verified",
    "secrets",
    "present",
    "missing",
    "state",
    "planned",
    "warnings",
    "errors",
    "next_steps",
}
SECRETS_ERROR_KEYS = SECRETS_KEYS | {"error"}

FAKE_GH_SCRIPT = r'''"""Fake `gh` for tests: records argv/stdin and emulates `gh secret` commands."""
import json
import os
import sys
from pathlib import Path

argv = sys.argv[1:]
stdin_text = ""
if len(argv) >= 3 and argv[0] == "secret" and argv[1] == "set":
    stdin_text = sys.stdin.read()
log_path = Path(os.environ["FAKE_GH_LOG"])
log_path.parent.mkdir(parents=True, exist_ok=True)
with log_path.open("a", encoding="utf-8") as handle:
    handle.write(json.dumps({
        "argv": argv,
        "stdin": stdin_text,
        "prompt_disabled": os.environ.get("GH_PROMPT_DISABLED"),
        "no_color": os.environ.get("NO_COLOR"),
    }) + "\n")

config_path = Path(os.environ["FAKE_GH_CONFIG"])
config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
state_path = Path(os.environ["FAKE_GH_STATE"])
state = {"secrets": {}, "list_calls": 0}
if state_path.exists():
    state = json.loads(state_path.read_text(encoding="utf-8"))
state.setdefault("secrets", {})
state.setdefault("list_calls", 0)


def save():
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")


def fail(spec):
    if spec.get("echo_stdin") and stdin_text:
        sys.stderr.write("error: rejected secret value: " + stdin_text + "\n")
    for line in str(spec.get("stderr", "")).splitlines():
        sys.stderr.write(line + "\n")
    if spec.get("stdout"):
        sys.stdout.write(str(spec["stdout"]))
    sys.exit(int(spec.get("rc", 1)))


def fail_for(key):
    fails = config.get("fail", {})
    for candidate in (key, key.split(":")[0]):
        if candidate in fails:
            fail(fails[candidate])


def flag_value(flag):
    if flag in argv:
        index = argv.index(flag)
        if index + 1 < len(argv):
            return argv[index + 1]
    return None


def cmd_secret(args):
    action = args[0]
    repo = flag_value("--repo")
    if not repo:
        sys.stderr.write("error: --repo is required\n")
        return 2
    if action == "set":
        name = args[1]
        fail_for("set:" + name)
        state["secrets"][name] = config.get("updated_at", "2026-12-30T12:00:00Z")
        save()
        sys.stdout.write("Set Actions secret %s for %s\n" % (name, repo))
        return 0
    if action == "list":
        state["list_calls"] += 1
        save()
        spec = config.get("list_fail_calls", {}).get(str(state["list_calls"]))
        if spec:
            fail(spec)
        hidden = set(config.get("list_hide", []))
        names = [name for name in sorted(state["secrets"]) if name not in hidden]
        if "--json" in args:
            if config.get("list_plain_only"):
                sys.stderr.write("unknown flag: --json\n")
                return 1
            sys.stdout.write(json.dumps([{"name": n, "updatedAt": state["secrets"][n]} for n in names]) + "\n")
            return 0
        sys.stdout.write("NAME\tUPDATED\n")
        for name in names:
            sys.stdout.write("%s\t%s\n" % (name, state["secrets"][name]))
        return 0
    if action == "delete":
        name = args[1]
        fail_for("delete:" + name)
        if name in config.get("delete_not_found", []):
            state["secrets"].pop(name, None)
            save()
            sys.stderr.write("HTTP 404: Not Found (https://api.github.com/repos/%s/actions/secrets/%s)\n" % (repo, name))
            return 1
        if name not in state["secrets"]:
            sys.stderr.write("HTTP 404: Not Found (https://api.github.com/repos/%s/actions/secrets/%s)\n" % (repo, name))
            return 1
        if name not in config.get("delete_noop", []):
            del state["secrets"][name]
            save()
        return 0
    sys.stderr.write("unknown secret action: %s\n" % action)
    return 2


if len(argv) >= 2 and argv[0] == "secret":
    sys.exit(cmd_secret(argv[1:]))
if argv[:1] == ["--version"]:
    sys.stdout.write("gh version 0.0.0-fake\n")
    sys.exit(0)
sys.stderr.write("fake gh: unsupported command: %s\n" % " ".join(argv))
sys.exit(2)
'''


def _find_relink() -> Path | None:
    try:
        from rmtool.relink import discover_relink

        return discover_relink().root
    except Exception:
        return None


RELINK_ROOT = _find_relink()


def _write_mod(directory: Path, mod_id: str = "demo-mod") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "mod.ini").write_text(
        f"[mod]\nid = {mod_id}\nname = Demo Mod\nversion = 1.0.0\nkind = lua\n"
        "api = 1\ngame = 1.4.0\nlua = main.lua\n",
        encoding="utf-8",
    )
    (directory / "main.lua").write_text("-- demo\n", encoding="utf-8")
    return directory


def _read_pem_public(path: Path):
    from cryptography.hazmat.primitives import serialization

    return serialization.load_pem_public_key(path.read_bytes())


def _read_pem_private(path: Path):
    from cryptography.hazmat.primitives import serialization

    return serialization.load_pem_private_key(path.read_bytes(), password=None)


@unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 key tests")
class CiKeysTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-ci-keys-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_keys(self, **overrides: object) -> tuple[int, str, str]:
        base: dict[str, object] = {"out": None, "force": False, "json": False}
        base.update(overrides)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ci.run_keys(SimpleNamespace(**base))
        return code, out.getvalue(), err.getvalue()

    def make_keys(self, name: str = "keys") -> Path:
        out = self.tmp / name
        code, stdout, stderr = self.run_keys(out=str(out), json=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        return out

    # ------------------------------------------------------------------ keys generation

    def test_keys_json_payload_files_and_key_hygiene(self) -> None:
        out_dir = self.tmp / "keys"
        code, stdout, stderr = self.run_keys(out=str(out_dir), json=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(set(payload), KEYS_PAYLOAD_KEYS)
        self.assertEqual(payload["tool"], f"rmtool {ci.__version__}")
        self.assertEqual(payload["command"], "ci")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "keys")
        self.assertEqual(payload["out"], str(out_dir.resolve()))
        self.assertEqual(payload["fingerprint_alg"], "sha256")
        self.assertEqual(payload["secrets"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["errors"], [])
        self.assertTrue(payload["next_steps"])
        self.assertIn("rmtool ci secrets", "\n".join(payload["next_steps"]))
        self.assertIn("rmtool ci init --sign", "\n".join(payload["next_steps"]))

        files = payload["files"]
        self.assertEqual(
            set(files),
            {ci.KEY_PRIVATE_FILE, ci.KEY_PUBLIC_FILE, ci.KEY_PRIVATE_B64_FILE, ci.KEY_PUBLIC_B64_FILE},
        )
        for name, raw_path in files.items():
            path = Path(raw_path)
            self.assertTrue(path.is_absolute(), name)
            self.assertEqual(str(path), str((out_dir / name).resolve()))
            self.assertTrue(path.is_file(), name)
        self.assertEqual(payload["written"], [files[name] for name in ci.KEY_FILE_NAMES])

        key_dir = out_dir.resolve()
        private_pem = (key_dir / ci.KEY_PRIVATE_FILE).read_bytes()
        public_pem = (key_dir / ci.KEY_PUBLIC_FILE).read_bytes()
        private_b64 = (key_dir / ci.KEY_PRIVATE_B64_FILE).read_text(encoding="ascii")
        public_b64 = (key_dir / ci.KEY_PUBLIC_B64_FILE).read_text(encoding="ascii")

        # Same PEM format as upstream `pack keygen`: PKCS8 private + SPKI public, real Ed25519 pair.
        self.assertTrue(private_pem.startswith(b"-----BEGIN PRIVATE KEY-----\n"))
        self.assertTrue(private_pem.endswith(b"-----END PRIVATE KEY-----\n"))
        self.assertTrue(public_pem.startswith(b"-----BEGIN PUBLIC KEY-----\n"))
        self.assertTrue(public_pem.endswith(b"-----END PUBLIC KEY-----\n"))
        private_key = _read_pem_private(key_dir / ci.KEY_PRIVATE_FILE)
        public_key = _read_pem_public(key_dir / ci.KEY_PUBLIC_FILE)
        from cryptography.hazmat.primitives import serialization

        self.assertEqual(
            private_key.public_key().public_bytes(
                serialization.Encoding.Raw, serialization.PublicFormat.Raw
            ),
            public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw),
        )

        # Base64 files are single-line (no trailing newline), exact base64 of the PEM bytes, and
        # decode back to the PEM files byte-for-byte (same as the workflow's base64.b64decode).
        for name, decoded_from, value, expected_pem in (
            (ci.KEY_PRIVATE_B64_FILE, "private", private_b64, private_pem),
            (ci.KEY_PUBLIC_B64_FILE, "public", public_b64, public_pem),
        ):
            self.assertNotIn("\n", value, name)
            self.assertNotIn("\r", value, name)
            self.assertEqual(base64.b64decode(value.encode("ascii")), expected_pem, decoded_from)
            self.assertEqual(value.encode("ascii"), base64.b64encode(expected_pem), name)

        # SHA-256 fingerprint is over the raw public PEM bytes; JSON includes the shareable public
        # base64 but never the private key/base64 (and the whole stdout has no private material).
        fingerprint = hashlib.sha256(public_pem).hexdigest()
        self.assertEqual(payload["fingerprint"], fingerprint)
        self.assertEqual(payload["public_key_b64"], public_b64)
        self.assertNotIn(private_b64, stdout)
        self.assertNotIn(private_pem.decode("ascii"), stdout)
        self.assertNotIn("BEGIN PRIVATE KEY", stdout)
        # The private material never appears anywhere in the JSON payload either.
        self.assertNotIn("private_b64", payload)
        self.assertNotIn("private_key", payload)

        # POSIX permissions: private key + private base64 are 0600, public files 0644.
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((key_dir / ci.KEY_PRIVATE_FILE).stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((key_dir / ci.KEY_PRIVATE_B64_FILE).stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((key_dir / ci.KEY_PUBLIC_FILE).stat().st_mode), 0o644)
            self.assertEqual(stat.S_IMODE((key_dir / ci.KEY_PUBLIC_B64_FILE).stat().st_mode), 0o644)

    def test_keys_human_message_no_private_material(self) -> None:
        out_dir = self.tmp / "human-keys"
        code, stdout, stderr = self.run_keys(out=str(out_dir))
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        key_dir = out_dir.resolve()
        private_pem = (key_dir / ci.KEY_PRIVATE_FILE).read_text(encoding="ascii")
        private_b64 = (key_dir / ci.KEY_PRIVATE_B64_FILE).read_text(encoding="ascii")
        public_pem = (key_dir / ci.KEY_PUBLIC_FILE).read_bytes()
        fingerprint = hashlib.sha256(public_pem).hexdigest()

        self.assertIn(f"created Ed25519 key pair in {ci._display_path(str(key_dir))}", stdout)
        self.assertIn("private key:", stdout)
        self.assertIn("public key:", stdout)
        self.assertIn(fingerprint, stdout)
        self.assertIn("Next steps:", stdout)
        self.assertIn("rmtool ci secrets --repo OWNER/REPO --key-dir", stdout)
        self.assertIn("rmtool ci init --sign", stdout)
        self.assertIn(ci.KEY_PRIVATE_FILE, stdout)
        self.assertIn(ci.KEY_PRIVATE_B64_FILE, stdout)
        self.assertIn(ci.KEY_PUBLIC_B64_FILE, stdout)
        # No private material (PEM or base64) in human output.
        self.assertNotIn(private_pem, stdout)
        self.assertNotIn(private_pem.strip(), stdout)
        self.assertNotIn(private_b64, stdout)
        self.assertNotIn("BEGIN PRIVATE KEY", stdout)
        self.assertNotIn("Traceback", stdout + stderr)

    def test_keys_existing_refused_and_force_rotates(self) -> None:
        out_dir = self.tmp / "keys"
        code, stdout, stderr = self.run_keys(out=str(out_dir), json=True)
        self.assertEqual(code, 0, stderr)
        first_payload = json.loads(stdout)
        first_fingerprint = first_payload["fingerprint"]
        first = {
            name: (out_dir / name).read_bytes()
            for name in ci.KEY_FILE_NAMES
        }

        # Existing files are refused without --force: exit 2, no files touched.
        code, stdout, stderr = self.run_keys(out=str(out_dir))
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("already exist", stderr)
        self.assertIn("--force", stderr)
        for name, data in first.items():
            self.assertEqual((out_dir / name).read_bytes(), data, name)

        # JSON refusal payload: exit 2, structured error on stdout + message on stderr.
        code, stdout, stderr = self.run_keys(out=str(out_dir), json=True)
        self.assertEqual(code, 2)
        self.assertIn("already exist", stderr)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), KEYS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "keys")
        self.assertIsNone(payload["files"])
        self.assertEqual(payload["written"], [])
        self.assertIsNone(payload["fingerprint"])
        self.assertIsNone(payload["public_key_b64"])
        self.assertTrue(payload["errors"])
        self.assertIn("already exist", payload["error"])
        for name, data in first.items():
            self.assertEqual((out_dir / name).read_bytes(), data, name)

        # --force regenerates all four files; the fingerprint changes and new keys are valid.
        code, stdout, stderr = self.run_keys(out=str(out_dir), force=True, json=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertNotEqual(payload["fingerprint"], first_fingerprint)
        self.assertNotEqual((out_dir / ci.KEY_PRIVATE_FILE).read_bytes(), first[ci.KEY_PRIVATE_FILE])
        self.assertEqual(
            hashlib.sha256((out_dir / ci.KEY_PUBLIC_FILE).read_bytes()).hexdigest(),
            payload["fingerprint"],
        )
        self.assertNotIn(
            (out_dir / ci.KEY_PRIVATE_B64_FILE).read_text(encoding="ascii"),
            stdout,
        )

        # A partially populated directory is also refused (all four names are checked).
        partial = self.tmp / "partial-keys"
        partial.mkdir()
        (partial / ci.KEY_PUBLIC_FILE).write_text("stale\n", encoding="utf-8")
        code, _stdout, stderr = self.run_keys(out=str(partial))
        self.assertEqual(code, 2)
        self.assertIn(ci.KEY_PUBLIC_FILE, stderr)
        self.assertFalse((partial / ci.KEY_PRIVATE_FILE).exists())
        self.assertEqual((partial / ci.KEY_PUBLIC_FILE).read_text(encoding="utf-8"), "stale\n")

    def test_keys_nested_out_empty_dir_and_out_errors(self) -> None:
        # An existing empty directory is fine; nested parents are created.
        empty = self.tmp / "empty-keys"
        empty.mkdir()
        code, _stdout, stderr = self.run_keys(out=str(empty), json=True)
        self.assertEqual(code, 0, stderr)
        self.assertTrue((empty / ci.KEY_PRIVATE_FILE).is_file())

        nested = self.tmp / "a" / "b" / "c"
        code, _stdout, stderr = self.run_keys(out=str(nested), json=True)
        self.assertEqual(code, 0, stderr)
        self.assertTrue((nested / ci.KEY_PUBLIC_FILE).is_file())

        # --out naming an existing file is fatal (2) and writes nothing.
        file_path = self.tmp / "not-a-dir"
        file_path.write_text("x", encoding="utf-8")
        code, stdout, stderr = self.run_keys(out=str(file_path), json=True)
        self.assertEqual(code, 2)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), KEYS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertIn("expected a directory", payload["error"])
        self.assertEqual(stderr.count("rmtool: error:"), 1)
        self.assertEqual(file_path.read_text(encoding="utf-8"), "x")

        # A directory occupying one of the target names is refused even with --force.
        blocked = self.tmp / "blocked-keys"
        (blocked / ci.KEY_PUBLIC_B64_FILE).mkdir(parents=True)
        code, stdout, stderr = self.run_keys(out=str(blocked), force=True, json=True)
        self.assertEqual(code, 2)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIn(ci.KEY_PUBLIC_B64_FILE, payload["error"])
        self.assertFalse((blocked / ci.KEY_PRIVATE_FILE).exists())

        # Empty/blank and control-character --out values are fatal with a JSON error report.
        for bad in ("", "   ", "bad\npath"):
            code, stdout, stderr = self.run_keys(out=bad, json=True)
            self.assertEqual(code, 2, bad)
            payload = json.loads(stdout)
            self.assertFalse(payload["ok"], bad)
            self.assertEqual(payload["mode"], "keys")
            self.assertIsNone(payload["files"], bad)
            self.assertIn("--out", stderr, bad)
            self.assertTrue(payload["errors"], bad)

    def test_keys_help(self) -> None:
        from rmtool.cli import main as cli_main

        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
            cli_main(["ci", "keys", "--help"])
        self.assertEqual(caught.exception.code, 0)
        help_text = out.getvalue()
        for needle in (
            "--out",
            "--force",
            ci.KEY_PRIVATE_FILE,
            ci.KEY_PUBLIC_FILE,
            ci.KEY_PRIVATE_B64_FILE,
            ci.KEY_PUBLIC_B64_FILE,
            ci.SIGN_SECRET_KEY,
            ci.SIGN_SECRET_PUB,
            "base64",
            "cryptography",
        ):
            self.assertIn(needle, help_text, needle)

    @unittest.skipUnless(RELINK_ROOT is not None, "MHGUXX-Relink checkout not available (set MHGUXX_RELINK)")
    def test_keys_output_works_with_upstream_pack_and_verify(self) -> None:
        """`ci keys` artifacts are consumable by upstream rmod_pack pack/verify."""
        assert RELINK_ROOT is not None
        keys = self.make_keys("pack-keys")
        mod = _write_mod(self.tmp / "demo-mod", "demo-mod")
        archive = self.tmp / "demo.rmod"
        env = dict(os.environ)

        def run_pack(*tool_args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "rmtool", "pack", *tool_args, "--relink", str(RELINK_ROOT)],
                cwd=str(REPO),
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(proc.returncode, expect, proc.stdout + proc.stderr)
            return proc

        run_pack(
            "pack",
            str(mod),
            "-o",
            str(archive),
            "--ed25519-key",
            str(keys / ci.KEY_PRIVATE_FILE),
        )
        self.assertTrue(archive.is_file())
        verified = run_pack(
            "verify", str(archive), "--ed25519-pub", str(keys / ci.KEY_PUBLIC_FILE)
        )
        self.assertIn("ed25519 signature: ok", verified.stdout + verified.stderr)

        # Wrong public key fails verification (proves the fingerprint/keys are actually checked).
        other = self.make_keys("other-keys")
        failed = run_pack(
            "verify", str(archive), "--ed25519-pub", str(other / ci.KEY_PUBLIC_FILE), expect=1
        )
        self.assertIn("signature mismatch", failed.stdout + failed.stderr)

        # The base64 secret files decode to the exact PEMs the workflow writes to $RUNNER_TEMP;
        # pack/verify work on those decoded files too.
        decoded_key = self.tmp / "decoded.key"
        decoded_pub = self.tmp / "decoded.pub"
        decoded_key.write_bytes(base64.b64decode((keys / ci.KEY_PRIVATE_B64_FILE).read_bytes()))
        decoded_pub.write_bytes(base64.b64decode((keys / ci.KEY_PUBLIC_B64_FILE).read_bytes()))
        self.assertEqual(decoded_key.read_bytes(), (keys / ci.KEY_PRIVATE_FILE).read_bytes())
        self.assertEqual(decoded_pub.read_bytes(), (keys / ci.KEY_PUBLIC_FILE).read_bytes())
        archive2 = self.tmp / "demo2.rmod"
        run_pack("pack", str(mod), "-o", str(archive2), "--ed25519-key", str(decoded_key))
        verified2 = run_pack("verify", str(archive2), "--ed25519-pub", str(decoded_pub))
        self.assertIn("ed25519 signature: ok", verified2.stdout + verified2.stderr)


@unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 key tests")
class CiSecretsTest(unittest.TestCase):
    REPO_SLUG = "octocat/rm-ci-secrets-test"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-ci-secrets-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self._write_fake_gh()
        self.nogh_dir = self.tmp / "nogh"
        self.nogh_dir.mkdir()
        self.log_path = self.tmp / "gh-log.jsonl"
        self.state_path = self.tmp / "gh-state.json"
        self.config_path = self.tmp / "gh-config.json"
        self.config_path.write_text("{}", encoding="utf-8")
        self.base_path = os.pathsep.join([str(self.bin_dir), os.environ.get("PATH", "")])
        env_patch = {
            "PATH": self.base_path,
            "FAKE_GH_LOG": str(self.log_path),
            "FAKE_GH_STATE": str(self.state_path),
            "FAKE_GH_CONFIG": str(self.config_path),
        }
        self._env = mock.patch.dict(os.environ, env_patch)
        self._env.start()
        self.addCleanup(self._env.stop)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ helpers

    def _write_fake_gh(self) -> None:
        script = self.tmp / "fake_gh.py"
        script.write_text(FAKE_GH_SCRIPT, encoding="utf-8")
        if os.name == "nt":
            shim = self.bin_dir / "gh.cmd"
            shim.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
        else:
            shim = self.bin_dir / "gh"
            shim.write_text(
                "#!/bin/sh\nexec "
                + shlex.quote(sys.executable)
                + " "
                + shlex.quote(str(script))
                + ' "$@"\n',
                encoding="utf-8",
            )
            shim.chmod(0o755)

    def configure(self, **config: object) -> None:
        self.config_path.write_text(json.dumps(config), encoding="utf-8")

    def calls(self) -> list[dict[str, object]]:
        if not self.log_path.is_file():
            return []
        return [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def argv_calls(self) -> list[list[str]]:
        return [list(call["argv"]) for call in self.calls()]  # type: ignore[arg-type]

    def state_secrets(self) -> dict[str, str]:
        if not self.state_path.is_file():
            return {}
        return dict(json.loads(self.state_path.read_text(encoding="utf-8")).get("secrets", {}))

    def preset_state(self, names: dict[str, str] | None = None) -> None:
        secrets = {} if names is None else dict(names)
        self.state_path.write_text(
            json.dumps({"secrets": secrets, "list_calls": 0}), encoding="utf-8"
        )

    def reset_fake(self) -> None:
        for path in (self.log_path, self.state_path):
            if path.exists():
                path.unlink()

    def make_keys(self, name: str = "keys") -> Path:
        out = self.tmp / name
        code, stdout, stderr = self.run_keys(out=str(out), json=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        return out

    def key_material(self, key_dir: Path) -> dict[str, str]:
        private_pem = (key_dir / ci.KEY_PRIVATE_FILE).read_text(encoding="ascii")
        private_b64 = (key_dir / ci.KEY_PRIVATE_B64_FILE).read_text(encoding="ascii")
        public_pem = (key_dir / ci.KEY_PUBLIC_FILE).read_text(encoding="ascii")
        public_b64 = (key_dir / ci.KEY_PUBLIC_B64_FILE).read_text(encoding="ascii")
        return {
            "private_pem": private_pem,
            "private_b64": private_b64,
            "public_pem": public_pem,
            "public_b64": public_b64,
            "fingerprint": hashlib.sha256(public_pem.encode("ascii")).hexdigest(),
        }

    def run_keys(self, **overrides: object) -> tuple[int, str, str]:
        base: dict[str, object] = {"out": None, "force": False, "json": False}
        base.update(overrides)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ci.run_keys(SimpleNamespace(**base))
        return code, out.getvalue(), err.getvalue()

    def run_secrets(self, **overrides: object) -> tuple[int, str, str]:
        base: dict[str, object] = {
            "action": None,
            "repo": None,
            "key_dir": None,
            "revoke": False,
            "status": False,
            "dry_run": False,
            "no_verify": False,
            "json": False,
        }
        base.update(overrides)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ci.run_secrets(SimpleNamespace(**base))
        return code, out.getvalue(), err.getvalue()

    def run_cli(self, *argv: str, path: str | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        if path is not None:
            env["PATH"] = path
        return subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", *argv],
            cwd=str(REPO),
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def set_payload(self, keys: Path, **overrides: object) -> tuple[int, str, str]:
        return self.run_secrets(
            repo=self.REPO_SLUG, key_dir=str(keys), json=True, **overrides
        )

    # ------------------------------------------------------------------ set

    def test_set_sets_both_secrets_via_stdin_and_verifies(self) -> None:
        keys = self.make_keys()
        material = self.key_material(keys)
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, key_dir=str(keys))
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        calls = self.calls()
        self.assertEqual(len(calls), 3, calls)
        self.assertEqual(
            [call["argv"] for call in calls],
            [
                ["secret", "set", ci.SIGN_SECRET_KEY, "--repo", self.REPO_SLUG],
                ["secret", "set", ci.SIGN_SECRET_PUB, "--repo", self.REPO_SLUG],
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
            ],
        )
        # Secret values travel only through stdin, exactly the single-line base64 PEM bytes.
        self.assertEqual(calls[0]["stdin"], material["private_b64"])
        self.assertEqual(calls[1]["stdin"], material["public_b64"])
        self.assertEqual(calls[2]["stdin"], "")
        for call in calls:
            self.assertEqual(call["prompt_disabled"], "1")
            self.assertEqual(call["no_color"], "1")
            joined = " ".join(call["argv"])  # type: ignore[arg-type]
            self.assertNotIn(material["private_b64"], joined)
            self.assertNotIn(material["public_b64"], joined)
            self.assertNotIn("BEGIN PRIVATE KEY", joined)
        self.assertEqual(self.state_secrets(), {
            ci.SIGN_SECRET_KEY: "2026-12-30T12:00:00Z",
            ci.SIGN_SECRET_PUB: "2026-12-30T12:00:00Z",
        })

        # Human output: names/fingerprint/verification/next steps, never secret values.
        self.assertIn(f"set GitHub Actions secrets on {self.REPO_SLUG}", stdout)
        self.assertIn(f"{ci.SIGN_SECRET_KEY}: set", stdout)
        self.assertIn(f"{ci.SIGN_SECRET_PUB}: set", stdout)
        self.assertIn(material["fingerprint"], stdout)
        self.assertIn("verified with gh secret list: both secrets present (signing configured)", stdout)
        self.assertIn("Next steps:", stdout)
        self.assertIn("rmtool ci init --sign", stdout)
        self.assertIn("--revoke", stdout)
        self.assertNotIn(material["private_b64"], stdout + stderr)
        self.assertNotIn(material["public_b64"], stdout + stderr)
        self.assertNotIn(material["private_pem"], stdout + stderr)
        self.assertNotIn("BEGIN PRIVATE KEY", stdout + stderr)

    def test_set_json_payload_schema_and_stdin(self) -> None:
        keys = self.make_keys()
        material = self.key_material(keys)
        code, stdout, stderr = self.set_payload(keys)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_KEYS)
        self.assertEqual(payload["tool"], f"rmtool {ci.__version__}")
        self.assertEqual(payload["command"], "ci")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "secrets")
        self.assertEqual(payload["action"], "set")
        self.assertEqual(payload["repo"], self.REPO_SLUG)
        self.assertFalse(payload["dry_run"])
        self.assertEqual(payload["key_dir"], str(keys.resolve()))
        self.assertEqual(payload["fingerprint"], material["fingerprint"])
        self.assertEqual(payload["fingerprint_alg"], "sha256")
        self.assertIsNone(payload["gh"])
        self.assertEqual(payload["set"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["failed"], [])
        self.assertEqual(payload["not_attempted"], [])
        self.assertEqual(payload["deleted"], [])
        self.assertEqual(payload["already_absent"], [])
        self.assertTrue(payload["verified"])
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": True, "updated_at": "2026-12-30T12:00:00Z"},
                {"name": ci.SIGN_SECRET_PUB, "present": True, "updated_at": "2026-12-30T12:00:00Z"},
            ],
        )
        self.assertEqual(payload["present"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["missing"], [])
        self.assertEqual(payload["state"], "configured")
        self.assertEqual(payload["planned"], [])
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["errors"], [])
        self.assertTrue(payload["next_steps"])
        # No secret material anywhere in the JSON report.
        for value in (
            material["private_b64"],
            material["public_b64"],
            material["private_pem"],
            material["public_pem"],
            "BEGIN PRIVATE KEY",
        ):
            self.assertNotIn(value, stdout)
            self.assertNotIn(value, stderr)
        # Stdin carries the single-line base64 PEM (no trailing newline) which decodes to the PEM.
        calls = self.calls()
        self.assertEqual(calls[0]["stdin"], material["private_b64"])
        self.assertNotIn("\n", str(calls[0]["stdin"]))
        self.assertNotIn("\n", str(calls[1]["stdin"]))

    def test_set_cli_positional_action_and_default_form(self) -> None:
        keys = self.make_keys()
        # Positional `set` action.
        proc = self.run_cli(
            "ci", "secrets", "set", "--repo", self.REPO_SLUG, "--key-dir", str(keys), "--json"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["action"], "set")
        self.assertEqual(payload["state"], "configured")
        self.assertEqual(self.state_secrets().keys(), {ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB})

        # Default (no action/flag) with `--key-dir` sets again (idempotent re-set).
        proc = self.run_cli(
            "ci", "secrets", "--repo", self.REPO_SLUG, "--key-dir", str(keys), "--json"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["action"], "set")
        self.assertEqual(payload["set"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])

    def test_set_dry_run_makes_no_gh_calls_and_needs_no_gh(self) -> None:
        keys = self.make_keys()
        material = self.key_material(keys)
        code, stdout, stderr = self.set_payload(keys, dry_run=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.state_path.exists())
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_KEYS)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["action"], "set")
        self.assertEqual(payload["key_dir"], str(keys.resolve()))
        self.assertEqual(payload["fingerprint"], material["fingerprint"])
        self.assertEqual(payload["set"], [])
        self.assertFalse(payload["verified"])
        self.assertIsNone(payload["present"])
        self.assertIsNone(payload["missing"])
        self.assertEqual(payload["state"], "unknown")
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": None, "updated_at": None},
                {"name": ci.SIGN_SECRET_PUB, "present": None, "updated_at": None},
            ],
        )
        self.assertEqual(
            payload["planned"],
            [
                f"gh secret set {ci.SIGN_SECRET_KEY} --repo {self.REPO_SLUG}",
                f"gh secret set {ci.SIGN_SECRET_PUB} --repo {self.REPO_SLUG}",
                f"gh secret list --repo {self.REPO_SLUG} --json name,updatedAt",
            ],
        )
        for value in (material["private_b64"], material["public_b64"], "BEGIN PRIVATE KEY"):
            self.assertNotIn(value, stdout)

        # Human dry-run: planned commands/names only, still no gh call, and works with no gh on PATH.
        with mock.patch.dict(os.environ, {"PATH": str(self.nogh_dir)}):
            code, stdout, stderr = self.run_secrets(
                repo=self.REPO_SLUG, key_dir=str(keys), dry_run=True
            )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertIn("dry-run: no GitHub changes will be made", stdout)
        self.assertIn(f"gh secret set {ci.SIGN_SECRET_KEY} --repo {self.REPO_SLUG}", stdout)
        self.assertIn(f"gh secret list --repo {self.REPO_SLUG} --json name,updatedAt", stdout)
        self.assertNotIn(material["private_b64"], stdout)
        self.assertEqual(self.calls(), [])

    def test_set_missing_gh_fatal(self) -> None:
        keys = self.make_keys()
        with mock.patch.dict(os.environ, {"PATH": str(self.nogh_dir)}):
            for use_json, expect_json in ((False, False), (True, True)):
                code, stdout, stderr = self.run_secrets(
                    repo=self.REPO_SLUG, key_dir=str(keys), json=use_json
                )
                self.assertEqual(code, 2)
                self.assertIn("rmtool: error:", stderr)
                self.assertIn("gh", stderr)
                self.assertIn("not found on PATH", stderr)
                self.assertIn("--dry-run", stderr)
                if expect_json:
                    payload = json.loads(stdout)
                    self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
                    self.assertFalse(payload["ok"])
                    self.assertEqual(payload["action"], "set")
                    self.assertEqual(payload["repo"], self.REPO_SLUG)
                    self.assertIsNone(payload["gh"])
                    self.assertEqual(payload["state"], "unknown")
                    self.assertIn("not found on PATH", payload["error"])
                else:
                    self.assertEqual(stdout, "")
        self.assertFalse(self.state_path.exists())

    def test_set_auth_failure_hint_and_payload(self) -> None:
        keys = self.make_keys()
        material = self.key_material(keys)
        self.configure(
            fail={
                "set:" + ci.SIGN_SECRET_KEY: {
                    "rc": 1,
                    "stderr": "To get started with GitHub CLI, please run: gh auth login\nAlternatively, populate the GH_TOKEN environment variable",
                }
            }
        )
        code, stdout, stderr = self.set_payload(keys)
        self.assertEqual(code, 1)
        self.assertEqual(stdout.strip().splitlines()[0], "{")
        self.assertIn("rmtool: error:", stderr)
        self.assertIn("gh auth login", stderr)
        self.assertIn("hint: authenticate GitHub CLI", stderr)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["action"], "set")
        self.assertEqual(payload["set"], [])
        self.assertEqual(payload["failed"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(payload["not_attempted"], [ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["state"], "unknown")
        self.assertFalse(payload["verified"])
        self.assertEqual(payload["gh"]["kind"], "auth")
        self.assertEqual(payload["gh"]["command"], f"gh secret set {ci.SIGN_SECRET_KEY} --repo {self.REPO_SLUG}")
        self.assertEqual(payload["gh"]["returncode"], 1)
        self.assertIn("gh auth login", payload["gh"]["stderr"])
        self.assertIn("hint: authenticate GitHub CLI", payload["error"])
        self.assertIn("gh auth login", payload["errors"][0])
        for value in (material["private_b64"], material["public_b64"], "BEGIN PRIVATE KEY"):
            self.assertNotIn(value, stdout + stderr)
        # Only the first call ran; the public secret was not attempted.
        self.assertEqual(
            self.argv_calls(),
            [["secret", "set", ci.SIGN_SECRET_KEY, "--repo", self.REPO_SLUG]],
        )
        self.assertEqual(self.state_secrets(), {})

    def test_set_partial_permission_failure_reports_and_redacts(self) -> None:
        keys = self.make_keys()
        material = self.key_material(keys)
        self.configure(
            fail={
                "set:" + ci.SIGN_SECRET_PUB: {
                    "rc": 1,
                    "stderr": "HTTP 403: Resource not accessible by integration (https://api.github.com/repos/o/r/actions/secrets)",
                    "echo_stdin": True,
                }
            }
        )
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, key_dir=str(keys))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        # Human stderr: partial-state guidance, permission hint, and the echoed secret is redacted.
        self.assertIn("rmtool: error:", stderr)
        self.assertIn("INCONSISTENT", stderr)
        self.assertIn("re-run `rmtool ci secrets --repo octocat/rm-ci-secrets-test --key-dir DIR`", stderr)
        self.assertIn("--revoke", stderr)
        self.assertIn("lacks permission", stderr)
        self.assertIn(ci.REDACTED, stderr)
        self.assertNotIn(material["private_b64"], stderr)
        self.assertNotIn(material["public_b64"], stderr)
        self.assertNotIn(material["public_pem"], stderr)
        self.assertNotIn("BEGIN PRIVATE KEY", stderr)
        # First secret was set; second failed; state reflects the partial write.
        self.assertEqual(self.state_secrets().keys(), {ci.SIGN_SECRET_KEY})
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["stdin"], material["private_b64"])
        self.assertEqual(calls[1]["stdin"], material["public_b64"])
        self.assertNotIn(material["public_b64"], " ".join(calls[1]["argv"]))  # type: ignore[arg-type]

        # JSON variant: structured partial state, redacted gh details.  State is now key-only.
        self.reset_fake()
        self.configure(
            fail={
                "set:" + ci.SIGN_SECRET_PUB: {
                    "rc": 1,
                    "stderr": "HTTP 403: Resource not accessible by integration",
                    "echo_stdin": True,
                }
            }
        )
        code, stdout, stderr = self.set_payload(keys)
        self.assertEqual(code, 1)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["set"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(payload["failed"], [ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["not_attempted"], [])
        self.assertEqual(payload["state"], "unknown")
        self.assertFalse(payload["verified"])
        self.assertEqual(payload["gh"]["kind"], "permission")
        self.assertIn(ci.REDACTED, payload["gh"]["stderr"])
        self.assertIn(ci.REDACTED, payload["error"])
        self.assertNotIn(material["public_b64"], stdout + stderr)
        self.assertNotIn(material["private_b64"], stdout + stderr)
        self.assertEqual(len(payload["warnings"]), 1)
        self.assertIn("INCONSISTENT", payload["warnings"][0])
        self.assertEqual(payload["set"], [ci.SIGN_SECRET_KEY])
        # gh saw the real public base64 on stdin even though the report redacts it.
        calls = self.calls()
        self.assertEqual(calls[1]["stdin"], material["public_b64"])

        # A follow-up status reports the incomplete state (present key, missing public key).
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 0, stderr)
        status = json.loads(stdout)
        self.assertEqual(status["state"], "incomplete")
        self.assertEqual(status["present"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(status["missing"], [ci.SIGN_SECRET_PUB])
        self.assertTrue(status["warnings"])

    def test_set_verification_list_failure(self) -> None:
        keys = self.make_keys()
        self.configure(list_fail_calls={"1": {"rc": 1, "stderr": "HTTP 500: Internal Server Error"}})
        code, stdout, stderr = self.set_payload(keys)
        self.assertEqual(code, 1)
        self.assertIn("rmtool: error:", stderr)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["set"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["failed"], [])
        self.assertEqual(payload["not_attempted"], [])
        self.assertFalse(payload["verified"])
        self.assertEqual(payload["state"], "unknown")
        self.assertEqual(payload["gh"]["command"], f"gh secret list --repo {self.REPO_SLUG} --json name,updatedAt")
        self.assertIn("both secrets were set", payload["error"])
        self.assertIn("verifying them with `gh secret list` failed", payload["error"])
        self.assertIn("--status", payload["error"])
        self.assertTrue(payload["warnings"])
        self.assertEqual(self.state_secrets().keys(), {ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB})
        self.assertEqual(len(self.calls()), 3)

    def test_set_verification_missing_secret(self) -> None:
        keys = self.make_keys()
        self.configure(list_hide=[ci.SIGN_SECRET_PUB])
        code, stdout, stderr = self.set_payload(keys)
        self.assertEqual(code, 1)
        self.assertIn("rmtool: error:", stderr)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["set"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["failed"], [])
        self.assertFalse(payload["verified"])
        self.assertEqual(payload["state"], "incomplete")
        self.assertEqual(payload["present"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(payload["missing"], [ci.SIGN_SECRET_PUB])
        self.assertIn("does not list", payload["error"])
        self.assertIn(ci.SIGN_SECRET_PUB, payload["error"])
        self.assertTrue(payload["warnings"])
        self.assertEqual(self.argv_calls()[-1][:3], ["secret", "list", "--repo"])

    def test_set_no_verify_skips_list(self) -> None:
        keys = self.make_keys()
        material = self.key_material(keys)
        code, stdout, stderr = self.set_payload(keys, no_verify=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_KEYS)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["set"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertFalse(payload["verified"])
        self.assertIsNone(payload["present"])
        self.assertIsNone(payload["missing"])
        self.assertEqual(payload["state"], "unknown")
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": None, "updated_at": None},
                {"name": ci.SIGN_SECRET_PUB, "present": None, "updated_at": None},
            ],
        )
        self.assertTrue(any("--no-verify" in warning for warning in payload["warnings"]))
        self.assertEqual(
            self.argv_calls(),
            [
                ["secret", "set", ci.SIGN_SECRET_KEY, "--repo", self.REPO_SLUG],
                ["secret", "set", ci.SIGN_SECRET_PUB, "--repo", self.REPO_SLUG],
            ],
        )
        self.assertEqual(self.state_secrets().keys(), {ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB})
        # Human variant mentions skipped verification and prints no secret values.
        code, stdout, stderr = self.run_secrets(
            repo=self.REPO_SLUG, key_dir=str(keys), no_verify=True
        )
        self.assertEqual(code, 0, stderr)
        self.assertIn("verification: skipped (--no-verify)", stdout)
        self.assertIn("--no-verify", stdout)
        self.assertNotIn(material["private_b64"], stdout)
        self.assertNotIn(material["public_b64"], stdout)

    def test_set_invalid_or_mismatched_keys_refused(self) -> None:
        # Missing --key-dir directory.
        missing = self.tmp / "no-such-keys"
        code, stdout, stderr = self.set_payload(missing)
        self.assertEqual(code, 2)
        self.assertIn("rmtool: error:", stderr)
        self.assertIn("--key-dir is not a directory", stderr)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["action"], "set")
        self.assertEqual(payload["repo"], self.REPO_SLUG)
        self.assertEqual(payload["key_dir"], str(missing.resolve()))
        self.assertIsNone(payload["gh"])
        self.assertEqual(self.calls(), [])

        # Existing directory without key files.
        empty = self.tmp / "empty-keys-dir"
        empty.mkdir()
        code, stdout, stderr = self.set_payload(empty)
        self.assertEqual(code, 2)
        self.assertIn("missing", stderr)
        self.assertIn(ci.KEY_PRIVATE_FILE, stderr)
        self.assertIn(ci.KEY_PUBLIC_FILE, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["key_dir"], str(empty.resolve()))
        self.assertFalse(payload["ok"])
        self.assertEqual(self.calls(), [])

        # Mismatched pair (private key from A + public key from B) is refused before any gh call.
        keys_a = self.make_keys("keys-a")
        keys_b = self.make_keys("keys-b")
        material_a = self.key_material(keys_a)
        material_b = self.key_material(keys_b)
        mixed = self.tmp / "mixed-keys"
        mixed.mkdir()
        (mixed / ci.KEY_PRIVATE_FILE).write_bytes((keys_a / ci.KEY_PRIVATE_FILE).read_bytes())
        (mixed / ci.KEY_PUBLIC_FILE).write_bytes((keys_b / ci.KEY_PUBLIC_FILE).read_bytes())
        code, stdout, stderr = self.set_payload(mixed)
        self.assertEqual(code, 2)
        self.assertIn("do not match", stderr)
        self.assertIn("refusing to set a mismatched pair", stderr)
        self.assertIn("rmtool ci keys", stderr)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["key_dir"], str(mixed.resolve()))
        self.assertIn("do not match", payload["error"])
        self.assertEqual(self.calls(), [])
        for value in (
            material_a["private_b64"],
            material_a["private_pem"],
            material_b["public_b64"],
            material_b["public_pem"],
            "BEGIN PRIVATE KEY",
        ):
            self.assertNotIn(value, stdout + stderr)

        # Corrupt private key file is refused too.
        corrupt = self.tmp / "corrupt-keys"
        corrupt.mkdir()
        (corrupt / ci.KEY_PRIVATE_FILE).write_text("not a pem\n", encoding="utf-8")
        (corrupt / ci.KEY_PUBLIC_FILE).write_bytes((keys_a / ci.KEY_PUBLIC_FILE).read_bytes())
        code, stdout, stderr = self.set_payload(corrupt)
        self.assertEqual(code, 2)
        self.assertIn("invalid Ed25519 private key", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(self.calls(), [])

    def test_set_invalid_repo_and_missing_key_dir(self) -> None:
        keys = self.make_keys()
        for repo in ("bad", "bad/", "/bad", "a/b/c", "owner/repo name", "-evil/repo", "owner/-repo", "owner/.", "owner/..", "https://github.com/o/r"):
            code, stdout, stderr = self.run_secrets(repo=repo, key_dir=str(keys), json=True)
            self.assertEqual(code, 2, repo)
            self.assertIn("invalid --repo", stderr, repo)
            payload = json.loads(stdout)
            self.assertEqual(set(payload), SECRETS_ERROR_KEYS, repo)
            self.assertFalse(payload["ok"], repo)
            self.assertIn("invalid --repo", payload["error"], repo)
            self.assertEqual(self.calls(), [], repo)

        # Missing --repo.
        code, stdout, stderr = self.run_secrets(repo=None, key_dir=str(keys), json=True)
        self.assertEqual(code, 2)
        self.assertIn("--repo OWNER/REPO is required", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["repo"])
        self.assertEqual(self.calls(), [])

        # Missing --key-dir in set mode.
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, json=True)
        self.assertEqual(code, 2)
        self.assertIn("--key-dir DIR is required to set secrets", stderr)
        self.assertIn("rmtool ci keys", stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["action"], "set")
        self.assertIn("--key-dir", payload["error"])
        self.assertEqual(self.calls(), [])

        # CLI: invalid --repo via subprocess returns exit 2 and a JSON error on stdout.
        proc = self.run_cli(
            "ci", "secrets", "--repo", "bad", "--key-dir", str(keys), "--json"
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("invalid --repo", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(self.calls(), [])

        # Leading '-' is rejected by validation rather than reaching argv/gh.
        code, stdout, stderr = self.run_secrets(repo="-x/y", key_dir=str(keys), json=True)
        self.assertEqual(code, 2)
        self.assertIn("invalid --repo", stderr)
        self.assertEqual(self.calls(), [])

    # ------------------------------------------------------------------ status

    def test_status_configured_incomplete_absent(self) -> None:
        # configured: both secrets listed; names/updated_at only, never values.
        self.preset_state({ci.SIGN_SECRET_KEY: "2026-12-30T01:02:03Z", ci.SIGN_SECRET_PUB: "2026-12-30T04:05:06Z"})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_KEYS)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["action"], "status")
        self.assertEqual(payload["repo"], self.REPO_SLUG)
        self.assertFalse(payload["dry_run"])
        self.assertIsNone(payload["key_dir"])
        self.assertIsNone(payload["fingerprint"])
        self.assertIsNone(payload["fingerprint_alg"])
        self.assertIsNone(payload["gh"])
        self.assertEqual(payload["state"], "configured")
        self.assertEqual(payload["present"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["missing"], [])
        self.assertTrue(payload["verified"])
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": True, "updated_at": "2026-12-30T01:02:03Z"},
                {"name": ci.SIGN_SECRET_PUB, "present": True, "updated_at": "2026-12-30T04:05:06Z"},
            ],
        )
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["next_steps"], [])
        self.assertEqual(
            self.argv_calls(),
            [["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"]],
        )

        # Human output: present + updated timestamps + configured meaning.
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True)
        self.assertEqual(code, 0, stderr)
        self.assertIn(f"repository: {self.REPO_SLUG}", stdout)
        self.assertIn(f"{ci.SIGN_SECRET_KEY}: present (updated 2026-12-30T01:02:03Z)", stdout)
        self.assertIn(f"{ci.SIGN_SECRET_PUB}: present (updated 2026-12-30T04:05:06Z)", stdout)
        self.assertIn("signing state: configured", stdout)

        # incomplete: only the private key is present -> warning + guidance; still exit 0.
        self.reset_fake()
        self.preset_state({ci.SIGN_SECRET_KEY: "2026-12-30T01:02:03Z"})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["state"], "incomplete")
        self.assertEqual(payload["present"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(payload["missing"], [ci.SIGN_SECRET_PUB])
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": True, "updated_at": "2026-12-30T01:02:03Z"},
                {"name": ci.SIGN_SECRET_PUB, "present": False, "updated_at": None},
            ],
        )
        self.assertTrue(payload["warnings"])
        self.assertIn("only " + ci.SIGN_SECRET_KEY + " is set", payload["warnings"][0])
        self.assertIn("fail fast", payload["warnings"][0])
        self.assertTrue(payload["next_steps"])
        self.assertIn("--revoke", payload["next_steps"][0])
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True)
        self.assertEqual(code, 0, stderr)
        self.assertIn("signing state: incomplete", stdout)
        self.assertIn(f"warning: only {ci.SIGN_SECRET_KEY} is set", stdout)

        # absent: neither secret -> absent + unsigned-fallback guidance.
        self.reset_fake()
        self.preset_state({})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["state"], "absent")
        self.assertEqual(payload["present"], [])
        self.assertEqual(payload["missing"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": False, "updated_at": None},
                {"name": ci.SIGN_SECRET_PUB, "present": False, "updated_at": None},
            ],
        )
        self.assertEqual(payload["warnings"], [])
        self.assertTrue(payload["next_steps"])
        self.assertIn("UNSIGNED", payload["next_steps"][0])
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True)
        self.assertEqual(code, 0, stderr)
        self.assertIn("signing state: absent", stdout)
        self.assertIn("UNSIGNED archive", stdout)

    def test_status_positional_action_and_cli(self) -> None:
        self.preset_state({ci.SIGN_SECRET_PUB: "2026-12-30T00:00:00Z"})
        # Positional `status` action through ci.run_secrets.
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, action="status", json=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["action"], "status")
        self.assertEqual(payload["state"], "incomplete")
        self.assertEqual(payload["present"], [ci.SIGN_SECRET_PUB])

        # CLI subprocess: `ci secrets status --repo ... --json` and `--status` flag form.
        proc = self.run_cli("ci", "secrets", "status", "--repo", self.REPO_SLUG, "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["action"], "status")
        self.assertEqual(payload["state"], "incomplete")
        self.assertEqual(payload["present"], [ci.SIGN_SECRET_PUB])
        proc = self.run_cli("ci", "secrets", "--repo", self.REPO_SLUG, "--status")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("signing state: incomplete", proc.stdout)
        self.assertEqual(
            self.argv_calls(),
            [["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"]] * 3,
        )

    def test_status_plain_list_fallback_for_old_gh(self) -> None:
        # Older gh: `gh secret list --json` fails with "unknown flag"; plain table is parsed.
        self.configure(list_plain_only=True)
        self.preset_state({ci.SIGN_SECRET_KEY: "2026-12-30T01:02:03Z", ci.SIGN_SECRET_PUB: "2026-12-30T04:05:06Z"})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["state"], "configured")
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": True, "updated_at": "2026-12-30T01:02:03Z"},
                {"name": ci.SIGN_SECRET_PUB, "present": True, "updated_at": "2026-12-30T04:05:06Z"},
            ],
        )
        self.assertEqual(
            self.argv_calls(),
            [
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
                ["secret", "list", "--repo", self.REPO_SLUG],
            ],
        )
        self.assertEqual(self.calls()[0]["prompt_disabled"], "1")
        self.assertEqual(self.calls()[1]["prompt_disabled"], "1")

        # Plain fallback with no secrets at all -> absent (header-only table).
        self.reset_fake()
        self.configure(list_plain_only=True)
        self.preset_state({})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["state"], "absent")
        self.assertEqual(payload["present"], [])
        self.assertEqual(payload["missing"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])

        # Plain parser also tolerates gh's "no secrets found" text and aligned columns.
        self.assertEqual(
            ci._parse_secret_list_plain("NAME          UPDATED\nRM_PUBLIC_KEY_B64  2026-12-30T00:00:00Z\n"),
            [{"name": ci.SIGN_SECRET_PUB, "updated_at": "2026-12-30T00:00:00Z"}],
        )
        self.assertEqual(ci._parse_secret_list_plain("no secrets found\n"), [])
        self.assertEqual(ci._parse_secret_list_plain(""), [])

    def test_status_gh_failure_hints(self) -> None:
        # auth failure
        self.configure(list_fail_calls={"1": {"rc": 1, "stderr": "To get started with GitHub CLI, please run: gh auth login"}})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 1)
        self.assertIn("rmtool: error:", stderr)
        self.assertIn("hint: authenticate GitHub CLI", stderr)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["action"], "status")
        self.assertEqual(payload["state"], "unknown")
        self.assertIsNone(payload["secrets"])
        self.assertIsNone(payload["present"])
        self.assertIsNone(payload["missing"])
        self.assertEqual(payload["gh"]["kind"], "auth")
        self.assertFalse(payload["verified"])
        self.assertEqual(self.argv_calls(), [["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"]])

        # repository not found / no access
        self.reset_fake()
        self.configure(list_fail_calls={"1": {"rc": 1, "stderr": "HTTP 404: Not Found (https://api.github.com/repos/octocat/rm-ci-secrets-test)"}})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 1)
        self.assertIn("verify --repo OWNER/REPO", stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["gh"]["kind"], "repo_not_found")
        self.assertIn("verify --repo OWNER/REPO", payload["error"])

        # permission failure
        self.reset_fake()
        self.configure(list_fail_calls={"1": {"rc": 1, "stderr": "HTTP 403: Resource not accessible by integration"}})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, status=True, json=True)
        self.assertEqual(code, 1)
        self.assertIn("lacks permission", stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["gh"]["kind"], "permission")

    # ------------------------------------------------------------------ revoke

    def test_revoke_deletes_present_tolerates_absent_and_is_idempotent(self) -> None:
        self.preset_state({ci.SIGN_SECRET_KEY: "2026-12-30T01:02:03Z", ci.SIGN_SECRET_PUB: "2026-12-30T04:05:06Z"})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertEqual(
            self.argv_calls(),
            [
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
                ["secret", "delete", ci.SIGN_SECRET_KEY, "--repo", self.REPO_SLUG],
                ["secret", "delete", ci.SIGN_SECRET_PUB, "--repo", self.REPO_SLUG],
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
            ],
        )
        self.assertEqual(self.state_secrets(), {})
        # Human output: deleted statuses, verified, warning about existing signatures, next steps.
        self.assertIn(f"revoked GitHub Actions signing secrets on {self.REPO_SLUG}", stdout)
        self.assertIn(f"{ci.SIGN_SECRET_KEY}: deleted", stdout)
        self.assertIn(f"{ci.SIGN_SECRET_PUB}: deleted", stdout)
        self.assertIn("verified with gh secret list: neither secret is present", stdout)
        self.assertIn("warning: existing signatures and published archives remain valid", stdout)
        self.assertIn("NOT revoked", stdout)
        self.assertIn("retire the old public key fingerprint", stdout)
        self.assertIn("Next steps:", stdout)
        self.assertIn("UNSIGNED archive", stdout)

        # Idempotent: running again makes no delete calls, reports both already absent, exits 0.
        calls_after_first = len(self.calls())
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True, json=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_KEYS)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["action"], "revoke")
        self.assertFalse(payload["dry_run"])
        self.assertEqual(payload["deleted"], [])
        self.assertEqual(payload["failed"], [])
        self.assertEqual(payload["not_attempted"], [])
        self.assertEqual(payload["already_absent"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertTrue(payload["verified"])
        self.assertEqual(payload["state"], "absent")
        self.assertEqual(payload["present"], [])
        self.assertEqual(payload["missing"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": False, "updated_at": None},
                {"name": ci.SIGN_SECRET_PUB, "present": False, "updated_at": None},
            ],
        )
        self.assertIn(ci.REVOKE_WARNING, payload["warnings"])
        self.assertTrue(payload["next_steps"])
        self.assertEqual(
            self.argv_calls()[calls_after_first:],
            [
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
            ],
        )
        self.assertEqual(self.state_secrets(), {})

    def test_revoke_only_one_present(self) -> None:
        self.preset_state({ci.SIGN_SECRET_PUB: "2026-12-30T04:05:06Z"})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True, json=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["deleted"], [ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["already_absent"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(payload["failed"], [])
        self.assertEqual(payload["state"], "absent")
        self.assertTrue(payload["verified"])
        self.assertEqual(
            self.argv_calls(),
            [
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
                ["secret", "delete", ci.SIGN_SECRET_PUB, "--repo", self.REPO_SLUG],
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
            ],
        )
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True)
        self.assertEqual(code, 0, stderr)
        self.assertIn(f"{ci.SIGN_SECRET_KEY}: already absent", stdout)
        self.assertIn(f"{ci.SIGN_SECRET_PUB}: already absent", stdout)

    def test_revoke_dry_run_no_calls_and_needs_no_gh(self) -> None:
        self.preset_state({ci.SIGN_SECRET_KEY: "x", ci.SIGN_SECRET_PUB: "y"})
        with mock.patch.dict(os.environ, {"PATH": str(self.nogh_dir)}):
            code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True, dry_run=True, json=True)
            self.assertEqual(code, 0, stderr)
            payload = json.loads(stdout)
            self.assertEqual(set(payload), SECRETS_KEYS)
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["dry_run"])
            self.assertEqual(payload["action"], "revoke")
            self.assertEqual(payload["deleted"], [])
            self.assertEqual(payload["already_absent"], [])
            self.assertEqual(payload["state"], "unknown")
            self.assertFalse(payload["verified"])
            self.assertEqual(
                payload["planned"],
                [
                    f"gh secret list --repo {self.REPO_SLUG} --json name,updatedAt",
                    f"gh secret delete {ci.SIGN_SECRET_KEY} --repo {self.REPO_SLUG}",
                    f"gh secret delete {ci.SIGN_SECRET_PUB} --repo {self.REPO_SLUG}",
                ],
            )
            self.assertIn(ci.REVOKE_WARNING, payload["warnings"])
            self.assertIn("gh secret delete", payload["planned"][1])

            code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True, dry_run=True)
            self.assertEqual(code, 0, stderr)
            self.assertIn("dry-run: no GitHub changes will be made", stdout)
            self.assertIn(f"gh secret delete {ci.SIGN_SECRET_KEY} --repo {self.REPO_SLUG}", stdout)
            self.assertIn("warning: existing signatures and published archives remain valid", stdout)
        # Nothing was called and the pre-existing state is untouched.
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.state_secrets(), {ci.SIGN_SECRET_KEY: "x", ci.SIGN_SECRET_PUB: "y"})

    def test_revoke_partial_failure(self) -> None:
        self.preset_state({ci.SIGN_SECRET_KEY: "2026-12-30T01:02:03Z", ci.SIGN_SECRET_PUB: "2026-12-30T04:05:06Z"})
        self.configure(fail={"delete:" + ci.SIGN_SECRET_PUB: {"rc": 1, "stderr": "HTTP 500: Internal Server Error"}})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True, json=True)
        self.assertEqual(code, 1)
        self.assertIn("rmtool: error:", stderr)
        payload = json.loads(stdout)
        self.assertEqual(set(payload), SECRETS_ERROR_KEYS)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["action"], "revoke")
        self.assertEqual(payload["deleted"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(payload["failed"], [ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["not_attempted"], [])
        self.assertEqual(payload["already_absent"], [])
        self.assertFalse(payload["verified"])
        self.assertEqual(payload["state"], "incomplete")
        self.assertEqual(payload["present"], [ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["missing"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(
            payload["secrets"],
            [
                {"name": ci.SIGN_SECRET_KEY, "present": False, "updated_at": None},
                {"name": ci.SIGN_SECRET_PUB, "present": True, "updated_at": "2026-12-30T04:05:06Z"},
            ],
        )
        self.assertEqual(payload["gh"]["command"], f"gh secret delete {ci.SIGN_SECRET_PUB} --repo {self.REPO_SLUG}")
        self.assertIn("revocation incomplete", payload["error"])
        self.assertIn("re-run `rmtool ci secrets --repo octocat/rm-ci-secrets-test --revoke`", payload["error"])
        self.assertIn("Existing signatures remain valid", payload["error"])
        self.assertIn(ci.REVOKE_WARNING, payload["warnings"])
        self.assertTrue(any("revocation incomplete" in warning for warning in payload["warnings"]))
        # Public key secret ({pub}) remains; private key secret is gone.
        self.assertEqual(self.state_secrets().keys(), {ci.SIGN_SECRET_PUB})
        self.assertEqual(
            self.argv_calls(),
            [
                ["secret", "list", "--repo", self.REPO_SLUG, "--json", "name,updatedAt"],
                ["secret", "delete", ci.SIGN_SECRET_KEY, "--repo", self.REPO_SLUG],
                ["secret", "delete", ci.SIGN_SECRET_PUB, "--repo", self.REPO_SLUG],
            ],
        )

    def test_revoke_still_listed_after_delete(self) -> None:
        self.preset_state({ci.SIGN_SECRET_KEY: "2026-12-30T01:02:03Z", ci.SIGN_SECRET_PUB: "2026-12-30T04:05:06Z"})
        self.configure(delete_noop=[ci.SIGN_SECRET_PUB])
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True, json=True)
        self.assertEqual(code, 1)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["deleted"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["failed"], [ci.SIGN_SECRET_PUB])
        self.assertFalse(payload["verified"])
        self.assertEqual(payload["state"], "incomplete")
        self.assertEqual(payload["present"], [ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["missing"], [ci.SIGN_SECRET_KEY])
        self.assertIn("still reports", payload["error"])
        self.assertIn(ci.SIGN_SECRET_PUB, payload["error"])
        self.assertEqual(self.state_secrets().keys(), {ci.SIGN_SECRET_PUB})

    def test_revoke_post_list_failure(self) -> None:
        self.preset_state({ci.SIGN_SECRET_KEY: "x", ci.SIGN_SECRET_PUB: "y"})
        self.configure(list_fail_calls={"2": {"rc": 1, "stderr": "HTTP 500: Internal Server Error"}})
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True, json=True)
        self.assertEqual(code, 1)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["deleted"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["failed"], [])
        self.assertFalse(payload["verified"])
        self.assertEqual(payload["state"], "unknown")
        self.assertIsNone(payload["present"])
        self.assertIsNone(payload["missing"])
        self.assertIn("confirming with `gh secret list` failed", payload["error"])
        self.assertIn("--status", payload["error"])
        self.assertIn(ci.REVOKE_WARNING, payload["warnings"])
        self.assertEqual(self.state_secrets(), {})
        self.assertEqual(len(self.calls()), 4)

    def test_revoke_404_race_tolerated_as_already_absent(self) -> None:
        self.preset_state({ci.SIGN_SECRET_KEY: "x", ci.SIGN_SECRET_PUB: "y"})
        self.configure(delete_not_found=[ci.SIGN_SECRET_KEY])
        code, stdout, stderr = self.run_secrets(repo=self.REPO_SLUG, revoke=True, json=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        # Private secret vanished between list and delete: tolerated as already absent; public deleted.
        self.assertEqual(payload["deleted"], [ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["already_absent"], [ci.SIGN_SECRET_KEY])
        self.assertEqual(payload["state"], "absent")
        self.assertTrue(payload["verified"])
        self.assertEqual(self.state_secrets(), {})

    # ------------------------------------------------------------------ options / help / redaction

    def test_invalid_option_combinations(self) -> None:
        keys = self.make_keys()
        cases = [
            ({"revoke": True, "status": True}, "--revoke and --status are mutually exclusive"),
            ({"status": True, "dry_run": True}, "--dry-run cannot be combined with --status"),
            ({"action": "revoke", "status": True}, "conflicting actions"),
            ({"action": "status", "revoke": True}, "conflicting actions"),
            ({"action": "status", "key_dir": str(keys)}, "--key-dir is only valid when setting secrets"),
            ({"action": "revoke", "key_dir": str(keys)}, "--key-dir is only valid when setting secrets"),
            ({"revoke": True, "no_verify": True}, "--no-verify is only valid when setting secrets"),
            ({"status": True, "no_verify": True}, "--no-verify is only valid when setting secrets"),
            ({"action": "bogus"}, "unknown secrets action"),
        ]
        for overrides, needle in cases:
            self.reset_fake()
            code, stdout, stderr = self.run_secrets(
                repo=self.REPO_SLUG, json=True, **overrides
            )
            self.assertEqual(code, 2, overrides)
            self.assertIn("rmtool: error:", stderr, overrides)
            self.assertIn(needle, stderr, overrides)
            payload = json.loads(stdout)
            self.assertEqual(set(payload), SECRETS_ERROR_KEYS, overrides)
            self.assertFalse(payload["ok"], overrides)
            self.assertIn(needle, payload["error"], overrides)
            self.assertEqual(self.calls(), [], overrides)

        # CLI: `ci secrets status --revoke` is rejected by argparse/our validation (exit 2, no gh).
        proc = self.run_cli(
            "ci", "secrets", "status", "--repo", self.REPO_SLUG, "--revoke", "--json"
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("conflicting actions", proc.stderr)
        self.assertEqual(self.calls(), [])

    def test_redaction_helper_scrubs_values_and_pem_blocks(self) -> None:
        secret = "c2VjcmV0LWJhc2U2NC12YWx1ZQ=="
        text = (
            "gh said: rejected " + secret + "\n"
            "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----\n"
        )
        cleaned = ci._redact(text, [secret])
        self.assertNotIn(secret, cleaned)
        self.assertNotIn("BEGIN PRIVATE KEY", cleaned)
        self.assertNotIn("MIIEvQIBADANBgkqhkiG9w0BAQEFAASC", cleaned)
        self.assertGreaterEqual(cleaned.count(ci.REDACTED), 2)
        self.assertEqual(ci._redact("", [secret]), "")
        self.assertEqual(ci._redact("clean output", [secret]), "clean output")

    def test_secrets_help(self) -> None:
        from rmtool.cli import main as cli_main

        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
            cli_main(["ci", "secrets", "--help"])
        self.assertEqual(caught.exception.code, 0)
        help_text = out.getvalue()
        for needle in (
            "--repo",
            "--key-dir",
            "--revoke",
            "--status",
            "--dry-run",
            "--no-verify",
            "--json",
            ci.SIGN_SECRET_KEY,
            ci.SIGN_SECRET_PUB,
            "set",
            "status",
            "revoke",
            "stdin",
        ):
            self.assertIn(needle, help_text, needle)

        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
            cli_main(["ci", "--help"])
        self.assertEqual(caught.exception.code, 0)
        help_text = out.getvalue()
        for needle in ("init", "keys", "secrets"):
            self.assertIn(needle, help_text, needle)


if __name__ == "__main__":
    unittest.main()
