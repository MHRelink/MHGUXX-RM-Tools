"""Tests for ``rmtool index-verify`` (read-only detached Ed25519 index signature check).

Pure cryptography tests; no Relink checkout, archives or game data required.
They create tiny index documents and sign them with the same Ed25519 helper
used by ``rmtool index --sign-key`` / ``release --with-index --key``.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from rmtool import cli, distribution

try:  # ``unittest discover -s tests`` imports test modules as top-level modules.
    from test_release import HAS_CRYPTO
except ImportError:  # ``python -m unittest tests.test_index_verify``
    from tests.test_release import HAS_CRYPTO  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

GOOD_INDEX = {
    "format": 1,
    "mods": [
        {
            "id": "hello-f1",
            "version": "1.0.0",
            "file": "hello-f1-1.0.0.rmod",
            "sha256": "0" * 64,
            "size": 123,
        }
    ],
}


def _make_keys(root: Path) -> tuple[Path, Path]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    priv = root / "ed25519.key"
    pub = root / "ed25519.pub"
    priv.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    pub.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return priv, pub


def _write_signed(root: Path, data: bytes | None = None, *, sig_name: str = "index.json.sig") -> tuple[Path, Path, Path]:
    priv, pub = _make_keys(root)
    index = root / "index.json"
    payload = json.dumps(GOOD_INDEX, separators=(",", ":")).encode("utf-8") if data is None else data
    index.write_bytes(payload)
    sig = root / sig_name
    sig.write_bytes(distribution.sign_index_bytes(payload, priv))
    return index, sig, pub


def _run(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:  # argparse usage errors
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


@unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index verification")
class IndexVerifyTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-index-verify-", dir=str(TMP_ROOT))
        self.root = Path(self._tmp.name)
        self.index, self.sig, self.pub = _write_signed(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_ok_human_default_sig(self) -> None:
        code, out, err = _run(["index-verify", str(self.index), "--pub", str(self.pub)])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        self.assertIn(f"index-verify: {self.index}", out)
        self.assertIn("(ed25519)", out)
        self.assertIn("1 mod(s))", out)
        self.assertIn("index-verify: OK (ed25519 signature verified over the exact index bytes)", out)
        self.assertIn("warnings:", out)
        self.assertIn("does not verify archive signatures", out)

    def test_ok_json_explicit_sig(self) -> None:
        custom = self.root / "detached.sig"
        custom.write_bytes(self.sig.read_bytes())
        code, out, err = _run(
            ["index-verify", str(self.index), "--sig", str(custom), "--pub", str(self.pub), "--json"]
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        data = json.loads(out)
        self.assertEqual(list(data), [
            "tool", "command", "tool_version", "ok", "mode", "index", "signature", "public_key", "errors", "warnings",
        ])
        self.assertEqual(data["tool"], f"rmtool {data['tool_version']}")
        self.assertEqual(data["command"], "index-verify")
        self.assertEqual(data["mode"], "index-verify")
        self.assertIs(data["ok"], True)
        self.assertEqual(data["index"]["path"], str(self.index))
        self.assertEqual(data["index"]["count"], 1)
        self.assertEqual(data["index"]["size"], len(self.index.read_bytes()))
        self.assertRegex(data["index"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(data["signature"]["path"], str(custom))
        self.assertEqual(data["signature"]["algorithm"], "ed25519")
        self.assertIs(data["signature"]["verified"], True)
        self.assertEqual(data["public_key"], str(self.pub))
        self.assertEqual(data["errors"], [])
        self.assertEqual(len(data["warnings"]), 1)

    def test_mismatch_when_index_tampered(self) -> None:
        before = sorted(p.name for p in self.root.iterdir())
        self.index.write_bytes(self.index.read_bytes() + b"\n")
        code, out, err = _run(["index-verify", str(self.index), "--pub", str(self.pub), "--json"])
        self.assertEqual(code, 1, out + err)
        data = json.loads(out)
        self.assertIs(data["ok"], False)
        self.assertIs(data["signature"]["verified"], False)
        self.assertTrue(any("index signature mismatch" in e for e in data["errors"]), data["errors"])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)

    def test_mismatch_human(self) -> None:
        self.index.write_bytes(self.index.read_bytes() + b"\n")
        code, out, err = _run(["index-verify", str(self.index), "--pub", str(self.pub)])
        self.assertEqual(code, 1, out + err)
        self.assertIn("index-verify: FAILED", out)
        self.assertIn("index signature mismatch", out)
        self.assertEqual(err, "")

    def test_tampered_signature_bytes(self) -> None:
        raw = bytearray(self.sig.read_bytes())
        # Flip one base64 payload character deterministically.
        pos = raw.index(b":") + 4
        raw[pos] = ord("A") if raw[pos] != ord("A") else ord("B")
        self.sig.write_bytes(bytes(raw))
        code, out, err = _run(["index-verify", str(self.index), "--pub", str(self.pub)])
        self.assertEqual(code, 1, out + err)
        self.assertIn("index signature mismatch", out)

    def test_wrong_public_key(self) -> None:
        other = self.root / "other"
        other.mkdir()
        _, other_pub = _make_keys(other)
        code, out, err = _run(["index-verify", str(self.index), "--pub", str(other_pub)])
        self.assertEqual(code, 1, out + err)
        self.assertIn("index signature mismatch", out)

    def test_invalid_signature_formats(self) -> None:
        cases = [
            (b"", "empty file"),
            (b"ed25519:\n", "empty signature payload"),
            (b"rsa:AAAA\n", "unsupported algorithm"),
            (b"ed25519:not-base64!!\n", "bad base64 payload"),
            (b"ed25519:AAAA\ned25519:AAAA\n", "single line"),
            (b"ed25519:AAAA\n", "expected 64 signature bytes"),
        ]
        for raw, needle in cases:
            with self.subTest(raw=raw):
                self.sig.write_bytes(raw)
                code, out, err = _run(["index-verify", str(self.index), "--pub", str(self.pub), "--json"])
                self.assertEqual(code, 1, out + err)
                data = json.loads(out)
                self.assertIs(data["ok"], False)
                self.assertTrue(any(needle in e for e in data["errors"]), (needle, data["errors"]))

    def test_missing_signature_default_and_explicit(self) -> None:
        self.sig.unlink()
        code, out, err = _run(["index-verify", str(self.index), "--pub", str(self.pub), "--json"])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(json.loads(out)["errors"], [f"index signature not found: {self.index}.sig"])
        missing = self.root / "nope.sig"
        code, out, err = _run(["index-verify", str(self.index), "--sig", str(missing), "--pub", str(self.pub)])
        self.assertEqual(code, 1, out + err)
        self.assertIn("index signature not found", out)

    def test_invalid_index_structure(self) -> None:
        cases = [
            (b"not json", "invalid JSON"),
            (b"[]", "expected a JSON object"),
            (b'{"format":2,"mods":[]}', "unsupported format"),
            (b'{"format":1,"mods":{}}', "'mods' must be a list"),
            (b'{"format":1,"mods":["x"]}', "mods[0] is not an object"),
        ]
        # Re-sign each structurally invalid payload so the failure comes from the index check.
        keys_dir = self.root / "badkeys"
        keys_dir.mkdir()
        priv2, _ = _make_keys(keys_dir)
        for raw, needle in cases:
            with self.subTest(raw=raw):
                self.index.write_bytes(raw)
                self.sig.write_bytes(distribution.sign_index_bytes(raw, priv2))
                code, out, err = _run(["index-verify", str(self.index), "--pub", str(self.pub), "--json"])
                self.assertEqual(code, 1, out + err)
                data = json.loads(out)
                self.assertIs(data["ok"], False)
                self.assertTrue(any(needle in e for e in data["errors"]), (needle, data["errors"]))
                self.assertIs(data["signature"]["verified"], False)

    def test_missing_index_fatal(self) -> None:
        missing = self.root / "absent.json"
        code, out, err = _run(["index-verify", str(missing), "--pub", str(self.pub), "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("index not found", err)

    def test_index_is_directory_fatal(self) -> None:
        code, out, err = _run(["index-verify", str(self.root), "--pub", str(self.pub)])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("index is not a file", err)

    def test_missing_pub_option_fatal(self) -> None:
        code, out, err = _run(["index-verify", str(self.index), "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("--pub PUBLIC.pem is required", err)

    def test_missing_pub_file_is_verification_failure(self) -> None:
        code, out, err = _run(["index-verify", str(self.index), "--pub", str(self.root / "no.pub"), "--json"])
        self.assertEqual(code, 1, out + err)
        data = json.loads(out)
        self.assertTrue(any("cannot read public key" in e for e in data["errors"]), data["errors"])

    def test_invalid_pub_file_is_verification_failure(self) -> None:
        bad = self.root / "bad.pub"
        bad.write_bytes(b"not a pem key\n")
        code, out, err = _run(["index-verify", str(self.index), "--pub", str(bad), "--json"])
        self.assertEqual(code, 1, out + err)
        data = json.loads(out)
        self.assertTrue(any("invalid public key" in e for e in data["errors"]), data["errors"])

    def test_read_only_success_and_failure(self) -> None:
        def snapshot() -> list[tuple[str, int]]:
            return sorted((p.name, p.stat().st_size) for p in self.root.iterdir())

        before = snapshot()
        code, _, _ = _run(["index-verify", str(self.index), "--pub", str(self.pub)])
        self.assertEqual(code, 0)
        self.assertEqual(snapshot(), before)
        self.index.write_bytes(self.index.read_bytes() + b" ")
        before = snapshot()
        code, _, _ = _run(["index-verify", str(self.index), "--pub", str(self.pub)])
        self.assertEqual(code, 1)
        self.assertEqual(snapshot(), before)

    def test_help_and_no_relink_option(self) -> None:
        code, out, err = _run(["index-verify", "--help"])
        self.assertEqual(code, 0)
        self.assertIn("index-verify", out)
        self.assertIn("--sig", out)
        self.assertIn("--pub", out)
        self.assertNotIn("--relink", out)
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main()
