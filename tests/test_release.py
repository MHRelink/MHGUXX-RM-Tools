"""Tests for ``rmtool release`` (M4 release pipeline) using fake Relink tools.

No real game data, network or real Relink checkout is required: the fake
``rmod_pack.py`` implements ``keygen``/``pack``/``verify``/``index``/``install``
on a JSON archive format, and the fake ``rmod_check.py``/``rmod_audit.py``
derive errors and risk from the mod contents.  When ``cryptography`` is
importable the fake keygen emits real Ed25519 PEM keys (so index signing works
without a real Relink checkout); without it, a test-token fallback keeps the
non-signing tests runnable.  Tests that exercise real Ed25519 index signing are
guarded with ``@unittest.skipUnless(HAS_CRYPTO, ...)``.  A fully real
keygen/pack/verify/index/install run against the real Relink checkout is
documented in the M4 evidence.

Temporary directories live under ``$TMPDIR`` (``.work/tmp`` by default), never
``/tmp``.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rmtool import release
from rmtool.relink import RelinkRepo

try:  # Real Ed25519 index signing needs the optional ``cryptography`` package.
    import cryptography.hazmat.primitives.asymmetric.ed25519  # noqa: F401
    HAS_CRYPTO = True
except Exception:  # pragma: no cover - exercised on environments without cryptography
    HAS_CRYPTO = False

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)


def _verify_index_signature_independent(test, index_path: Path, sig_path: Path, pub_path: Path) -> None:
    """Verify a detached index signature with ``cryptography`` directly (no rmtool helpers)."""
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    raw_index = index_path.read_bytes()
    sig_text = sig_path.read_text(encoding="ascii")
    test.assertTrue(sig_text.startswith("ed25519:"), sig_text)
    test.assertTrue(sig_text.endswith("\n"), sig_text)
    test.assertEqual(sig_text.count("\n"), 1)
    raw_sig = base64.b64decode(sig_text[len("ed25519:") : -1], validate=True)
    test.assertEqual(len(raw_sig), 64)
    public_key = serialization.load_pem_public_key(pub_path.read_bytes())
    test.assertIsInstance(public_key, Ed25519PublicKey)
    public_key.verify(raw_sig, raw_index)

_FAKE_CHECK = '''\
import sys
from pathlib import Path

args = [a for a in sys.argv[1:] if not a.startswith("-")]
if not args:
    print("rmod_check: no target", file=sys.stderr)
    sys.exit(2)
target = args[-1]
t = Path(target)
errors = []
warnings = []
ini = t / "mod.ini"
text = ini.read_text(encoding="utf-8", errors="replace") if ini.is_file() else ""
if not ini.is_file():
    errors.append("mod.ini: missing")
else:
    if "game = 1.4.0" not in text:
        errors.append("mod.ini: game is not 1.4.0")
    if "api = 1" not in text:
        errors.append("mod.ini: api is not 1")
    kind = "lua"
    for line in text.splitlines():
        if line.strip().startswith("kind = "):
            kind = line.split("=", 1)[1].strip()
    if kind == "lua":
        lua = ""
        for line in text.splitlines():
            if line.strip().startswith("lua = "):
                lua = line.split("=", 1)[1].strip()
        if not lua or not (t / lua).is_file():
            errors.append("missing Lua entry \'%s\'" % (lua or "main.lua"))
if (t / "warn.flag").is_file():
    warnings.append("entry: rm.foo is not a known rm.* API")
print("%s: %d error(s), %d warning(s)" % (target, len(errors), len(warnings)))
for e in errors:
    print("  error: " + e)
for w in warnings:
    print("  warning: " + w)
print("rmod_check: %d error(s), %d warning(s)" % (len(errors), len(warnings)))
sys.exit(1 if errors else 0)
'''

_FAKE_AUDIT = '''\
import json
import os
import sys
from pathlib import Path

if os.environ.get("STUB_AUDIT_RC"):
    print("audit: simulated fatal failure", file=sys.stderr)
    sys.exit(int(os.environ["STUB_AUDIT_RC"]))
if os.environ.get("STUB_AUDIT_INVALID"):
    print("this is not json")
    sys.exit(0)
args = [a for a in sys.argv[1:] if not a.startswith("-")]
if not args:
    print("audit: MOD_DIR required", file=sys.stderr)
    sys.exit(2)
target = args[-1]
t = Path(target)
errors = []
warnings = []
ini = t / "mod.ini"
text = ini.read_text(encoding="utf-8", errors="replace") if ini.is_file() else ""
meta = {}
if ini.is_file():
    for line in text.splitlines():
        stripped = line.strip()
        if "=" in stripped:
            key, value = stripped.split("=", 1)
            meta[key.strip()] = value.strip()
else:
    errors.append("mod.ini: missing")
if ini.is_file():
    if "game = 1.4.0" not in text:
        errors.append("mod.ini: game is not 1.4.0")
    if "api = 1" not in text:
        errors.append("mod.ini: api is not 1")
    if meta.get("kind", "lua") == "lua":
        lua = meta.get("lua", "")
        if not lua or not (t / lua).is_file():
            errors.append("missing Lua entry \'%s\'" % (lua or "main.lua"))
main = (t / "main.lua").read_text(encoding="utf-8", errors="replace") if (t / "main.lua").is_file() else ""
hits = {}
if "guest_read" in main or (t / "high.flag").is_file():
    hits["high"] = {"guest memory/call": ["main.lua:1"]}
if "rm.hook" in main or (t / "medium.flag").is_file():
    hits["medium"] = {"entry hooks": ["main.lua:1"]}
if "rm.log" in main:
    hits["low"] = {"log/notify": ["main.lua:1"]}
if (t / "warn.flag").is_file():
    warnings.append("audit warning: check warn.flag")
risk = "high" if "high" in hits else ("medium" if "medium" in hits else "low")
record = {
    "dir": str(t.resolve()),
    "id": meta.get("id") or t.name,
    "version": meta.get("version") or "?",
    "kind": meta.get("kind") or "?",
    "api": meta.get("api") or "?",
    "game": meta.get("game") or "?",
    "risk": risk,
    "errors": errors,
    "warnings": warnings,
    "hits": hits,
    "files": [],
}
print(json.dumps([record], indent=2))
sys.exit(1 if errors else 0)
'''

_FAKE_PACK = '''\
import hashlib
import json
import os
import sys
from pathlib import Path


def log(argv):
    path = os.environ.get("STUB_CMD_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(argv) + chr(10))


def die(message, code=1):
    print("rmod_pack: " + message, file=sys.stderr)
    sys.exit(code)


def key_token(path, private=False):
    """Return the test token for a real Ed25519 PEM key or a FAKE-* key."""
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if private and text.startswith("FAKE-PRIVATE:"):
        return text.split(":", 1)[1]
    if not private and text.startswith("FAKE-PUBLIC:"):
        return text.split(":", 1)[1]
    try:
        from cryptography.hazmat.primitives import serialization
        if private:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                return None
            public = key.public_key()
        else:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

            public = serialization.load_pem_public_key(path.read_bytes())
            if not isinstance(public, Ed25519PublicKey):
                return None
        raw = public.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        return hashlib.sha256(raw).hexdigest()[:16]
    except Exception:
        return None


def read_meta(mod):
    ini = mod / "mod.ini"
    text = ini.read_text(encoding="utf-8", errors="replace") if ini.is_file() else ""
    meta = {}
    for key in ("id", "version", "kind", "api", "game"):
        for line in text.splitlines():
            stripped = line.strip()
            if "=" in stripped and stripped.split("=", 1)[0].strip() == key:
                meta[key] = stripped.split("=", 1)[1].strip()
                break
    return meta


def parse(argv):
    opts = {"-o": None, "--ed25519-key": None, "--ed25519-pub": None, "--out": None, "--key": None, "--dest": None}
    flags = {"--force": False}
    pos = []
    i = 0
    while i < len(argv):
        token = argv[i]
        if token in opts and i + 1 < len(argv):
            opts[token] = argv[i + 1]
            i += 2
        elif token in flags:
            flags[token] = True
            i += 1
        elif token.startswith("-"):
            die("unknown option " + token, 2)
        else:
            pos.append(token)
            i += 1
    return pos, opts, flags


def sig_parts(sig):
    if isinstance(sig, str) and sig.startswith("FAKE-SIG:"):
        return "ed25519", sig.split(":", 1)[1]
    if isinstance(sig, str) and sig.startswith("FAKE-HMAC:"):
        return "hmac-sha256", sig.split(":", 1)[1]
    return None, None


def verify_archive(archive_path, keyfile=None, edpub=None):
    """Fake counterpart of rmod_pack._verify_archive -> (errors, archive, note, alg)."""
    try:
        archive = json.loads(Path(archive_path).read_text(encoding="utf-8"))
    except Exception as exc:
        return ["invalid archive: %s" % exc], None, "", "none"
    if not isinstance(archive, dict) or archive.get("format") != 1:
        return ["unsupported archive format"], None, "", "none"
    errors = []
    alg, token = sig_parts(archive.get("sig"))
    note = ""
    if alg == "ed25519":
        if keyfile:
            errors.append("archive is signed with ed25519; verify with --ed25519-pub, not --key")
        elif edpub:
            pub_path = Path(edpub)
            if not pub_path.is_file():
                errors.append("public key not found: " + str(edpub))
            else:
                pub_token = key_token(pub_path, private=False)
                if pub_token is None:
                    errors.append("invalid public key: " + str(edpub))
                elif pub_token != token:
                    errors.append("ed25519 signature mismatch")
                else:
                    note = "ed25519 signature: ok"
        else:
            note = "ed25519 signature: present (give --ed25519-pub to verify)"
    elif alg == "hmac-sha256":
        if edpub:
            errors.append("archive is signed with HMAC; verify with --key, not --ed25519-pub")
        elif keyfile:
            key_path = Path(keyfile)
            if not key_path.is_file():
                errors.append("key file not found: " + str(keyfile))
            elif key_path.read_text(encoding="utf-8").strip() != "FAKE-HMAC-KEY:" + token:
                errors.append("HMAC signature mismatch")
            else:
                note = "HMAC signature: ok"
        else:
            note = "HMAC signature: present (give --key to verify)"
    elif keyfile or edpub:
        errors.append("archive is not signed")
    files = archive.get("files")
    if not isinstance(files, dict):
        errors.append("archive has no files mapping")
    return errors, archive, note, (alg or "none")


def main(argv):
    if not argv:
        die("command required", 2)
    cmd, rest = argv[0], argv[1:]
    log(argv)
    if cmd == "keygen":
        pos, opts, _flags = parse(rest)
        out = Path(opts["--out"] or (pos[0] if pos else "."))
        if os.environ.get("STUB_KEYGEN_RC"):
            die("simulated keygen failure", int(os.environ["STUB_KEYGEN_RC"]))
        out.mkdir(parents=True, exist_ok=True)
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

            key = Ed25519PrivateKey.generate()
            priv = key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            pub = key.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            (out / "ed25519.key").write_bytes(priv)
            (out / "ed25519.pub").write_bytes(pub)
        except Exception:
            token = hashlib.sha256(os.urandom(16)).hexdigest()[:16]
            (out / "ed25519.key").write_text("FAKE-PRIVATE:" + token, encoding="utf-8")
            (out / "ed25519.pub").write_text("FAKE-PUBLIC:" + token, encoding="utf-8")
        print("wrote keys to " + str(out))
        return 0
    if cmd == "pack":
        pos, opts, _flags = parse(rest)
        if not pos or not Path(pos[0]).is_dir():
            die("pack: MOD_DIR required", 2)
        mod = Path(pos[0])
        out = Path(opts["-o"]) if opts["-o"] else mod / "out.rmod"
        meta = read_meta(mod)
        sig = None
        if opts["--ed25519-key"]:
            key_path = Path(opts["--ed25519-key"])
            if not key_path.is_file():
                die("private key not found: " + str(key_path), 1)
            token = key_token(key_path, private=True)
            if token is None:
                die("invalid private key", 1)
            sig = "FAKE-SIG:" + token
        elif opts["--key"]:
            key_path = Path(opts["--key"])
            if not key_path.is_file():
                die("key file not found: " + str(key_path), 1)
            key_text = key_path.read_text(encoding="utf-8").strip()
            if not key_text.startswith("FAKE-HMAC-KEY:"):
                die("invalid HMAC key", 1)
            sig = "FAKE-HMAC:" + key_text.split(":", 1)[1]
        files = {}
        for path in sorted(mod.rglob("*")):
            if path.is_file():
                files[path.relative_to(mod).as_posix()] = path.read_text(encoding="utf-8", errors="replace")
        archive = {
            "format": 1,
            "id": meta.get("id", mod.name),
            "version": meta.get("version", "0.0.0"),
            "kind": meta.get("kind", "?"),
            "api": meta.get("api", "1"),
            "game": meta.get("game", "1.4.0"),
            "sig": sig,
            "files": files,
        }
        if os.environ.get("STUB_PACK_FAIL"):
            if os.environ.get("STUB_PACK_PARTIAL"):
                out.write_bytes(b"PARTIAL")
            die("simulated pack failure", int(os.environ["STUB_PACK_FAIL"]))
        if os.environ.get("STUB_PACK_NO_ARCHIVE"):
            print("packed nothing")
            return 0
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(archive, sort_keys=True), encoding="utf-8")
        print("packed %s %s -> %s%s" % (archive["id"], archive["version"], out, " [signed=ed25519]" if sig else ""))
        return 0
    if cmd == "verify":
        pos, opts, _flags = parse(rest)
        if not pos or not Path(pos[0]).is_file():
            die("verify: ARCHIVE required", 2)
        archive_path = Path(pos[0])
        if os.environ.get("STUB_VERIFY_RC"):
            die("simulated verify failure", int(os.environ["STUB_VERIFY_RC"]))
        errors, archive, note, _alg = verify_archive(
            archive_path, keyfile=opts["--key"], edpub=opts["--ed25519-pub"]
        )
        if note:
            print("signature: " + note)
        if errors:
            print("rmod_pack: %s: %d error(s)" % (archive_path, len(errors)))
            for error in errors:
                print("  error: " + error)
            return 1
        print("ok: %s (%s %s, %s)" % (archive_path, archive.get("id"), archive.get("version"), archive.get("kind")))
        return 0
    if cmd == "index":
        pos, opts, _flags = parse(rest)
        if not pos or not Path(pos[0]).is_dir():
            die("index: DIR required", 2)
        src = Path(pos[0])
        out = Path(opts["-o"]) if opts["-o"] else src / "index.json"
        if os.environ.get("STUB_INDEX_RC"):
            die("simulated index failure", int(os.environ["STUB_INDEX_RC"]))
        entries = []
        bad = 0
        for arc in sorted(src.glob("*.rmod")):
            errs, archive, note, alg = verify_archive(
                arc, keyfile=opts["--key"], edpub=opts["--ed25519-pub"]
            )
            if errs:
                bad += 1
                print("index: %s: %d error(s): %s" % (arc.name, len(errs), errs[0]), file=sys.stderr)
                continue
            entries.append({
                "id": archive.get("id", ""),
                "version": archive.get("version", ""),
                "kind": archive.get("kind", ""),
                "api": archive.get("api", ""),
                "game": archive.get("game", ""),
                "file": arc.name,
                "size": arc.stat().st_size,
                "sha256": hashlib.sha256(arc.read_bytes()).hexdigest(),
                "signed": bool(note),
                "signature": alg if note else "none",
            })
        entries.sort(key=lambda e: (e["id"], e["version"]))
        if os.environ.get("STUB_INDEX_DROP"):
            entries = []
        idx = {"format": 1, "generator": "fake_pack", "mods": entries}
        raw = json.dumps(idx, sort_keys=True, indent=2, ensure_ascii=False) + chr(10)
        if os.environ.get("STUB_INDEX_INVALID"):
            raw = "this is not json" + chr(10)
        if not os.environ.get("STUB_INDEX_NO_OUTPUT"):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(raw, encoding="utf-8")
        print(
            "index: %d mod(s) -> %s%s"
            % (len(entries), out, (" (%d archive(s) skipped)" % bad) if bad else "")
        )
        return 1 if bad else 0
    if cmd == "install":
        pos, opts, flags = parse(rest)
        if len(pos) < 2:
            die("install: INDEX and ID required", 2)
        index_path = Path(pos[0])
        mod_id = pos[1]
        dest = Path(opts["--dest"] or "runtime_mods")
        force = bool(flags["--force"])
        try:
            idx = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            die("cannot read index: " + str(exc), 2)
        ent = None
        for m in idx.get("mods", []):
            if m.get("id") == mod_id:
                ent = m
                break
        if not ent:
            die("%s is not in %s" % (mod_id, index_path), 1)
        arc = index_path.parent / ent.get("file", "")
        if not arc.is_file():
            die("archive missing: " + str(arc), 1)
        if ent.get("sha256") and hashlib.sha256(arc.read_bytes()).hexdigest() != ent["sha256"]:
            die("archive sha256 does not match index", 1)
        errs, archive, note, _alg = verify_archive(
            arc, keyfile=opts["--key"], edpub=opts["--ed25519-pub"]
        )
        if errs:
            print("rmod_pack: %s: %d error(s)" % (arc, len(errs)))
            for error in errs:
                print("  error: " + error)
            return 1
        if os.environ.get("STUB_INSTALL_RC"):
            die("simulated install failure", int(os.environ["STUB_INSTALL_RC"]))
        target = dest / mod_id
        if target.exists() and not force:
            die("%s already exists (use --force)" % target, 1)
        dest.mkdir(parents=True, exist_ok=True)
        try:
            import shutil
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            target.mkdir(parents=True, exist_ok=True)
            for name, data in archive.get("files", {}).items():
                p = target / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(data, encoding="utf-8")
        except Exception as exc:
            die("install failed: " + str(exc), 1)
        if os.environ.get("STUB_INSTALL_NO_TARGET"):
            import shutil
            shutil.rmtree(target, ignore_errors=True)
            print("installed %s %s -> %s" % (mod_id, ent.get("version", "?"), target))
            return 0
        if note:
            print("signature: " + note)
        print("installed %s %s -> %s (add '%s' to enabled.txt and restart)" % (mod_id, ent.get("version", "?"), target, mod_id))
        return 0
    die("unknown command " + cmd, 2)


sys.exit(main(sys.argv[1:]))
'''

DEFAULT_LOCALES = {
    "en.ini": "name = Demo Mod\nhelp = Help text\n",
    "zh.ini": "name = 演示模组\nhelp = 帮助文本\n",
}


class ReleaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-release-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = self.tmp / "MHGUXX-Relink"
        sdk = self.relink / "sdk" / "runtime-mod"
        sdk.mkdir(parents=True)
        (sdk / "rmod_check.py").write_text(_FAKE_CHECK, encoding="utf-8")
        (sdk / "rmod_audit.py").write_text(_FAKE_AUDIT, encoding="utf-8")
        (sdk / "rmod_pack.py").write_text(_FAKE_PACK, encoding="utf-8")
        self.repo = RelinkRepo(self.relink)
        self.cmd_log = self.tmp / "cmd.log"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ helpers

    def write_mod(
        self,
        name: str = "demo-mod",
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

    def args(self, mod: Path | str, **overrides: object) -> SimpleNamespace:
        base: dict[str, object] = {
            "mod": str(mod),
            "out": str(self.tmp / "dist"),
            "key": None,
            "pub": None,
            "report_only": False,
            "with_index": False,
            "force": False,
            "siblings": None,
            "json": True,
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    def run_release(self, mod: Path | str, **overrides: object) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = release.run(self.args(mod, **overrides), lambda _args: self.repo)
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
        """Pack a mod with the fake upstream tool without touching the command log."""
        env = {key: value for key, value in os.environ.items() if not key.startswith("STUB_")}
        proc = subprocess.run(
            [
                sys.executable,
                str(self.relink / "sdk" / "runtime-mod" / "rmod_pack.py"),
                "pack",
                str(mod),
                "-o",
                str(out),
            ],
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

    # ------------------------------------------------------------------ report-only

    def test_report_only_ok_json_low_risk(self) -> None:
        mod = self.write_mod("hello-f1", main_lua="-- hello\nrm.log(0, 'hi')\n")
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, report_only=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertFalse(out_dir.exists(), "report-only must not create the output directory")
        self.assertEqual(self.find_stage_dirs(), [])
        self.assertEqual(self.log_entries(), [], "report-only must not call pack/verify")
        payload = json.loads(stdout)
        self.assertEqual(
            list(payload),
            [
                "tool", "command", "tool_version", "ok", "mode", "mod", "checks",
                "archive", "errors", "warnings", "manual_checklist",
            ],
        )
        self.assertEqual(payload["tool"], f"rmtool {release.__version__}")
        self.assertEqual(payload["tool_version"], release.__version__)
        self.assertEqual(payload["command"], "release")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "report")
        self.assertIsNone(payload["archive"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(
            payload["mod"],
            {
                "id": "hello-f1",
                "name": "hello-f1 title",
                "version": "1.0.0",
                "kind": "lua",
                "api": "1",
                "game": "1.4.0",
                "dir": str(mod.resolve()),
                "risk": "low",
            },
        )
        checks = payload["checks"]
        self.assertEqual(checks["check"], {"ok": True, "errors": [], "warnings": []})
        self.assertTrue(checks["audit"]["risk"] == "low")
        self.assertEqual(checks["audit"]["errors"], [])
        self.assertEqual(checks["audit"]["warnings"], [])
        self.assertEqual(checks["audit"]["hits"], {"low": {"log/notify": ["main.lua:1"]}})
        self.assertEqual(checks["inspect"], {"ok": True, "errors": [], "warnings": []})
        self.assertEqual(
            checks["locale"],
            {
                "applicable": True,
                "ok": True,
                "languages": ["en", "zh"],
                "missing": [],
                "empty": [],
                "errors": [],
                "warnings": [],
            },
        )
        self.assertEqual(
            checks["deps"],
            {"ok": True, "errors": [], "warnings": [], "issues": [], "order": ["hello-f1"]},
        )
        checklist = payload["manual_checklist"]
        self.assertEqual(checklist, list(release.MANUAL_CHECKLIST))
        joined = "\n".join(checklist).lower()
        for phrase in ("back up your save", "f1", "log.txt"):
            self.assertIn(phrase, joined)

    def test_report_only_human_checklist(self) -> None:
        mod = self.write_mod("human-mod")
        before = self.snapshot(self.tmp)
        code, stdout, stderr = self.run_release(mod, report_only=True, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertIn("release: human-mod 1.0.0 (lua, api 1, game 1.4.0)", stdout)
        self.assertIn("mode: report-only (no files written)", stdout)
        self.assertIn("[OK]", stdout)
        self.assertIn("archive: none (report-only)", stdout)
        self.assertIn("manual checklist:", stdout)
        self.assertEqual(stdout.count("[ ] "), len(release.MANUAL_CHECKLIST))
        self.assertIn("release: OK (report-only)", stdout)
        self.assertEqual(self.snapshot(self.tmp), before, "report-only must not write anything")

    def test_report_only_medium_and_high_risk_warnings(self) -> None:
        medium = self.write_mod("risk-medium", main_lua="-- risk\nrm.hook(0, 0, function() end)\nrm.log(0, 'x')\n")
        code, stdout, stderr = self.run_release(medium, report_only=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mod"]["risk"], "medium")
        self.assertEqual(payload["checks"]["audit"]["risk"], "medium")
        self.assertIn("medium", payload["checks"]["audit"]["hits"])
        self.assertTrue(any("medium" in warning for warning in payload["warnings"]), payload["warnings"])
        self.assertEqual(payload["errors"], [])

        high = self.write_mod("risk-high", main_lua="-- risk\nguest_read(0)\n")
        code, stdout, stderr = self.run_release(high, report_only=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mod"]["risk"], "high")
        self.assertIn("high", payload["checks"]["audit"]["hits"])
        self.assertTrue(any("high" in warning for warning in payload["warnings"]), payload["warnings"])
        self.assertEqual(payload["errors"], [])

    def test_report_only_bad_mod_exit1(self) -> None:
        bad = self.write_mod(
            "bad-mod",
            game="1.3.0",
            lua_file="missing.lua",
            write_lua=False,
            main_lua=None,
            locales=None,
        )
        out_dir = self.tmp / "dist"
        code, stdout, stderr = self.run_release(bad, report_only=True)
        self.assertEqual(code, 1)
        self.assertEqual(stderr, "")
        self.assertFalse(out_dir.exists())
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "report")
        self.assertIsNone(payload["archive"])
        check = payload["checks"]["check"]
        self.assertFalse(check["ok"])
        self.assertEqual(len(check["errors"]), 2)
        self.assertTrue(any("game" in message for message in check["errors"]))
        self.assertTrue(any("missing Lua entry" in message for message in check["errors"]))
        audit = payload["checks"]["audit"]
        self.assertEqual(len(audit["errors"]), 2)
        self.assertIn("risk", audit)
        self.assertEqual(payload["checks"]["deps"]["ok"], True)  # no dependencies declared
        self.assertEqual(payload["checks"]["locale"]["applicable"], False)
        self.assertGreaterEqual(len(payload["errors"]), 2)
        self.assertTrue(all(message.startswith("check: ") for message in payload["errors"]), payload["errors"])
        # audit errors duplicate check errors: they are recorded in checks.audit
        # but not repeated as top-level warnings while check is already failing.
        self.assertFalse(any(w.startswith("audit: ") and "game" in w for w in payload["warnings"]))
        self.assertTrue(payload["manual_checklist"])

        code, human, stderr = self.run_release(bad, report_only=True, json=False)
        self.assertEqual(code, 1)
        self.assertEqual(stderr, "")
        self.assertIn("release: FAILED (2 error(s); nothing written)", human)
        self.assertIn("errors:", human)
        self.assertIn("check: mod.ini: game is not 1.4.0", human)
        self.assertFalse(out_dir.exists())

    def test_report_only_locale_failure_exit1(self) -> None:
        # Fake check/audit do not validate locales, so locale alone decides ok.
        missing_key = self.write_mod(
            "locale-missing-key",
            locales={
                "en.ini": "name = Demo\nhelp = Help\n",
                "zh.ini": "name = 演示\n",
            },
        )
        code, stdout, stderr = self.run_release(missing_key, report_only=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["checks"]["check"]["ok"])
        locale = payload["checks"]["locale"]
        self.assertTrue(locale["applicable"])
        self.assertFalse(locale["ok"])
        self.assertEqual(locale["languages"], ["en", "zh"])
        self.assertEqual(locale["missing"], ["zh:help"])
        self.assertEqual(locale["empty"], [])
        self.assertTrue(any("missing 1 key(s): help" in error for error in locale["errors"]))
        self.assertTrue(any(message.startswith("locale: ") for message in payload["errors"]), payload["errors"])
        self.assertTrue(payload["errors"])

        missing_language = self.write_mod(
            "locale-missing-file",
            locales={"zh.ini": "name = 演示\nhelp = 帮助\n"},
        )
        code, stdout, stderr = self.run_release(missing_language, report_only=True)
        self.assertEqual(code, 1, stderr)
        locale = json.loads(stdout)["checks"]["locale"]
        self.assertFalse(locale["ok"])
        self.assertEqual(locale["languages"], ["zh"])
        self.assertIn("en: locales/en.ini", locale["missing"])
        self.assertTrue(any("reference language" in error for error in locale["errors"]))

        empty_value = self.write_mod(
            "locale-empty",
            locales={
                "en.ini": "name = Demo\nhelp = Help\n",
                "zh.ini": "name = 演示\nhelp = \n",
            },
        )
        code, stdout, stderr = self.run_release(empty_value, report_only=True)
        self.assertEqual(code, 1, stderr)
        locale = json.loads(stdout)["checks"]["locale"]
        self.assertFalse(locale["ok"])
        self.assertEqual(locale["empty"], ["zh:help"])
        self.assertEqual(locale["missing"], [])

    def test_report_only_locale_not_applicable(self) -> None:
        mod = self.write_mod("no-locales", locales=None)
        code, stdout, stderr = self.run_release(mod, report_only=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            payload["checks"]["locale"],
            {
                "applicable": False,
                "ok": True,
                "languages": [],
                "missing": [],
                "empty": [],
                "errors": [],
                "warnings": [],
            },
        )
        self.assertFalse(any(w.startswith("locale:") for w in payload["warnings"]))

    # ------------------------------------------------------------------ deps / --siblings

    def test_report_only_deps_failure_and_siblings(self) -> None:
        mods_a = self.tmp / "mods-a"
        app = self.write_mod(
            "app",
            root=mods_a,
            extra="[dependencies]\nlib = >=1.0.0\n",
        )
        code, stdout, stderr = self.run_release(app, report_only=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["checks"]["check"]["ok"])
        deps = payload["checks"]["deps"]
        self.assertFalse(deps["ok"])
        self.assertTrue(any(issue["code"] == "missing-dependency" for issue in deps["issues"]))
        self.assertEqual(deps["order"], ["app"])
        self.assertTrue(any(message.startswith("deps: ") for message in payload["errors"]), payload["errors"])

        # Sibling lib in the same parent root: default siblings = parent.
        self.write_mod("lib", root=mods_a, version="2.1.0")
        code, stdout, stderr = self.run_release(app, report_only=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["checks"]["deps"]["order"], ["lib", "app"])
        self.assertEqual(payload["checks"]["deps"]["issues"], [])

        # Explicit --siblings points at a different root; default parent has no lib.
        mods_b = self.tmp / "mods-b"
        app_b = self.write_mod("app-b", root=mods_b, extra="[dependencies]\nlib-b = >=1.0.0\n")
        libs = self.tmp / "libs"
        self.write_mod("lib-b", root=libs, version="1.2.0")
        code, stdout, _stderr = self.run_release(app_b, report_only=True)
        self.assertEqual(code, 1)
        self.assertNotIn("lib-b", json.loads(stdout)["checks"]["deps"]["order"])
        code, stdout, stderr = self.run_release(app_b, report_only=True, siblings=str(libs))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["checks"]["deps"]["order"], ["lib-b", "app-b"])

        # Missing --siblings directory is fatal (exit 2), not a validation failure.
        code, stdout, stderr = self.run_release(app_b, report_only=True, siblings=str(self.tmp / "nope"))
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("siblings directory not found", stderr)

    def test_report_only_deps_warning_is_non_blocking(self) -> None:
        # An absent optional dependency is a deps warning, not a release blocker.
        mod = self.write_mod(
            "optional-user",
            extra="[optional_dependencies]\noptional-lib = >=1.0.0\n",
        )
        code, stdout, stderr = self.run_release(mod, report_only=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        deps = payload["checks"]["deps"]
        self.assertTrue(deps["ok"])
        self.assertEqual(deps["issues"][0]["severity"], "warning")
        self.assertTrue(any("optional dependency" in item for item in deps["warnings"]))
        self.assertTrue(any(w.startswith("deps: ") for w in payload["warnings"]), payload["warnings"])
        self.assertEqual(payload["errors"], [])

    # ------------------------------------------------------------------ inspect non-blocking

    def test_inspect_failure_is_recorded_as_non_blocking_warning(self) -> None:
        # Fake check only validates Lua entries, so a wasm mod with a missing
        # artifact passes check/deps/locale and only fails inspect: it must be
        # recorded and warned about without blocking the release gates.
        mod = self.write_mod(
            "wasm-missing",
            kind="wasm",
            main_lua=None,
            write_lua=False,
            locales=None,
            extra="wasm = mod.wasm\n",
        )
        code, stdout, stderr = self.run_release(mod, report_only=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        inspect = payload["checks"]["inspect"]
        self.assertFalse(inspect["ok"])
        self.assertTrue(any("missing wasm file" in message for message in inspect["errors"]))
        self.assertTrue(any(w.startswith("inspect: ") for w in payload["warnings"]), payload["warnings"])
        self.assertEqual(payload["errors"], [])

    def test_report_only_warnings_are_aggregated(self) -> None:
        mod = self.write_mod("warn-mod")
        (mod / "warn.flag").write_text("1", encoding="utf-8")
        code, stdout, stderr = self.run_release(mod, report_only=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["checks"]["check"]["warnings"], ["entry: rm.foo is not a known rm.* API"])
        self.assertEqual(payload["checks"]["audit"]["warnings"], ["audit warning: check warn.flag"])
        self.assertIn("check: entry: rm.foo is not a known rm.* API", payload["warnings"])
        self.assertIn("audit: audit warning: check warn.flag", payload["warnings"])

    # ------------------------------------------------------------------ pack: unsigned

    def test_pack_unsigned_writes_archive_and_reports(self) -> None:
        mod = self.write_mod("hello-f1", main_lua="-- hello\nrm.log(0, 'hi')\n")
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        archive = payload["archive"]
        self.assertIsInstance(archive, dict)
        archive_path = out_dir / "hello-f1-1.0.0.rmod"
        self.assertEqual(archive["path"], str(archive_path.resolve()))
        self.assertTrue(archive_path.is_file())
        archive_bytes = archive_path.read_bytes()
        self.assertEqual(archive["sha256"], hashlib.sha256(archive_bytes).hexdigest())
        self.assertEqual(archive["size"], len(archive_bytes))
        self.assertFalse(archive["signed"])
        self.assertFalse(archive["verified"])
        self.assertEqual(sorted(p.name for p in out_dir.iterdir()), ["RELEASE.md", "hello-f1-1.0.0.rmod", "release.json"])
        self.assertEqual(self.find_stage_dirs(), [], "staging directory must be removed after publishing")

        # release.json is exactly the reported payload, deterministic, no timestamps.
        release_json = (out_dir / "release.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(release_json), payload)
        self.assertNotIn("timestamp", release_json.lower())
        self.assertNotIn("created_at", release_json.lower())
        self.assertNotIn("generated_at", release_json.lower())
        self.assertEqual(release_json, stdout)

        # RELEASE.md carries identity, archive metadata, install steps and the manual checklist.
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        for needle in (
            "# Release: hello-f1 1.0.0",
            "`hello-f1`",
            "hello-f1 title",
            f"`{archive['sha256']}`",
            f"`{archive_path.resolve()}`",
            f"{archive['size']} bytes",
            "signed: no",
            "verified: no (unsigned archive)",
            "## Validation summary",
            "## Install steps",
            "## Manual in-game checklist",
            "rmod_pack.py verify",
            "Back up your save files",
            "F1 mod menu / conflict page",
            "log.txt",
            f"tool_version {release.__version__}",
        ):
            self.assertIn(needle, markdown, needle)
        for item in release.MANUAL_CHECKLIST:
            self.assertIn(f"- [ ] {item}", markdown)
        # No dates/timestamps are embedded (the header only mentions the word).
        self.assertIsNone(re.search(r"\b20\d\d-\d\d-\d\d\b", markdown))
        self.assertNotIn("generated at", markdown.lower())

        # Pack and verify ran on a staged path, not on the final archive path.
        entries = self.log_entries()
        self.assertEqual(len(entries), 2, entries)
        pack_args, verify_args = entries
        self.assertEqual(pack_args[0], "pack")
        self.assertEqual(pack_args[1], str(mod.resolve()))
        self.assertEqual(pack_args[2], "-o")
        stage_archive = Path(pack_args[3])
        self.assertEqual(stage_archive.name, "hello-f1-1.0.0.rmod")
        self.assertNotEqual(stage_archive.parent, out_dir.resolve())
        self.assertEqual(verify_args, ["verify", str(stage_archive)])
        self.assertFalse(stage_archive.exists(), "staged archive must be moved into out/")

    def test_pack_human_output_and_deterministic_force_rerun(self) -> None:
        mod = self.write_mod("det-mod")
        out_dir = self.tmp / "dist"
        code, human, stderr = self.run_release(mod, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertIn("release: det-mod 1.0.0", human)
        self.assertIn("archive: " + str(out_dir / "det-mod-1.0.0.rmod"), human)
        self.assertIn("sha256: ", human)
        self.assertIn("unsigned", human)
        self.assertIn("release: OK (packed)", human)
        self.assertIn("manual checklist:", human)
        first_json = (out_dir / "release.json").read_bytes()
        first_md = (out_dir / "RELEASE.md").read_bytes()
        first_sha = hashlib.sha256((out_dir / "det-mod-1.0.0.rmod").read_bytes()).hexdigest()

        # Same inputs + --force => byte-identical archive and reports (deterministic, no timestamps).
        code, stdout, stderr = self.run_release(mod, force=True)
        self.assertEqual(code, 0, stderr)
        self.assertTrue(json.loads(stdout)["ok"])
        self.assertEqual((out_dir / "release.json").read_bytes(), first_json)
        self.assertEqual((out_dir / "RELEASE.md").read_bytes(), first_md)
        self.assertEqual(hashlib.sha256((out_dir / "det-mod-1.0.0.rmod").read_bytes()).hexdigest(), first_sha)
        self.assertEqual(self.find_stage_dirs(), [])

    def test_pack_custom_out_relative_and_default_out(self) -> None:
        mod = self.write_mod("rel-mod")
        cwd = os.getcwd()
        out_dir = self.tmp / "dist"
        try:
            os.chdir(self.tmp)
            code, stdout, stderr = self.run_release(mod, out=None)
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["archive"]["path"], str((out_dir / "rel-mod-1.0.0.rmod").resolve()))
        self.assertTrue((out_dir / "rel-mod-1.0.0.rmod").is_file())
        self.assertTrue((out_dir / "release.json").is_file())
        self.assertTrue((out_dir / "RELEASE.md").is_file())

        # A relative --out resolves against the current directory.
        try:
            os.chdir(self.tmp)
            code, stdout, stderr = self.run_release(mod, out="custom/out-dir")
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 0, stderr)
        custom = self.tmp / "custom" / "out-dir"
        self.assertEqual(json.loads(stdout)["archive"]["path"], str((custom / "rel-mod-1.0.0.rmod").resolve()))
        self.assertTrue((custom / "release.json").is_file())

    def test_relative_mod_and_spaces_in_paths(self) -> None:
        # Mod dir, relative argument and output dir all contain spaces (Windows-safe argv handling).
        mod = self.write_mod("space-mod", root=self.tmp / "mods with spaces")
        cwd = os.getcwd()
        try:
            os.chdir(self.tmp)
            code, stdout, stderr = self.run_release(
                "mods with spaces/space-mod", out="out dir with spaces", json=True
            )
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        out_dir = self.tmp / "out dir with spaces"
        archive_path = out_dir / "space-mod-1.0.0.rmod"
        self.assertEqual(payload["archive"]["path"], str(archive_path.resolve()))
        self.assertTrue(archive_path.is_file())
        self.assertTrue((out_dir / "release.json").is_file())
        self.assertTrue((out_dir / "RELEASE.md").is_file())
        self.assertEqual(payload["mod"]["dir"], str(mod.resolve()))
        self.assertEqual(self.find_stage_dirs(), [])

    # ------------------------------------------------------------------ pack: signed

    def test_pack_signed_and_verified(self) -> None:
        mod = self.write_mod("signed-mod")
        key, pub = self.keygen()
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, human, stderr = self.run_release(mod, key=str(key), pub=str(pub), json=False)
        self.assertEqual(code, 0, stderr)
        self.assertIn("signed (ed25519), verified with public key", human)
        self.assertIn("release: OK (packed)", human)
        payload = json.loads((out_dir / "release.json").read_text(encoding="utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        archive = payload["archive"]
        self.assertTrue(archive["signed"])
        self.assertTrue(archive["verified"])
        self.assertTrue((out_dir / "signed-mod-1.0.0.rmod").is_file())
        self.assertEqual(archive["sha256"], hashlib.sha256((out_dir / "signed-mod-1.0.0.rmod").read_bytes()).hexdigest())
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("signed: yes (ed25519)", markdown)
        self.assertIn("verified: yes (ed25519 signature verified with the provided public key)", markdown)

        entries = self.log_entries()
        self.assertEqual(len(entries), 2, entries)
        pack_args, verify_args = entries
        self.assertEqual(pack_args[1], str(mod.resolve()))
        self.assertEqual(pack_args[-2:], ["--ed25519-key", str(key.resolve())])
        stage_archive = Path(pack_args[3])
        self.assertEqual(verify_args, ["verify", str(stage_archive), "--ed25519-pub", str(pub.resolve())])

    def test_pack_signed_without_pub_warns(self) -> None:
        mod = self.write_mod("key-only-mod")
        key, _pub = self.keygen()
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, key=str(key))
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        archive = payload["archive"]
        self.assertTrue(archive["signed"])
        self.assertFalse(archive["verified"])
        phrase = "signature not independently verified"
        self.assertTrue(any(phrase in warning for warning in payload["warnings"]), payload["warnings"])
        self.assertEqual(payload["errors"], [])
        self.assertTrue(any(phrase in warning for warning in json.loads((out_dir / "release.json").read_text(encoding="utf-8"))["warnings"]))
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("signed: yes (ed25519)", markdown)
        self.assertIn("verified: no (signature not independently verified; no public key was provided)", markdown)
        entries = self.log_entries()
        self.assertEqual(len(entries), 2, entries)
        self.assertNotIn("--ed25519-pub", entries[1])

        # Human output mentions the same warning and that verification was skipped.
        with mock.patch.dict(os.environ, env):
            code, human, stderr = self.run_release(mod, key=str(key), force=True, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertIn(phrase, human)
        self.assertIn("signature not independently verified (no --pub)", human)

    # ------------------------------------------------------------------ overwrite / force

    def test_pack_refuses_overwrite_unless_force(self) -> None:
        mod = self.write_mod("overwrite-mod")
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, _stdout, stderr = self.run_release(mod)
            self.assertEqual(code, 0, stderr)
            before = self.snapshot(out_dir)

            # Existing outputs (all three) refuse to overwrite; JSON mode emits no stdout JSON on fatal.
            with mock.patch.dict(os.environ, env):
                code, stdout, stderr = self.run_release(mod)
            self.assertEqual(code, 2)
            self.assertEqual(stdout, "")
            self.assertIn("output already exists", stderr)
            self.assertIn("--force", stderr)
            self.assertEqual(self.snapshot(out_dir), before)
            self.assertEqual(self.find_stage_dirs(), [])

            # Each of the three artifacts alone triggers refusal as well.
            for name, other in (
                ("release.json", "RELEASE.md"),
                ("RELEASE.md", "release.json"),
                ("overwrite-mod-1.0.0.rmod", "release.json"),
            ):
                partial = self.tmp / ("partial-" + name)
                partial.mkdir()
                (partial / name).write_text("sentinel", encoding="utf-8")
                code, stdout, stderr = self.run_release(mod, out=str(partial))
                self.assertEqual(code, 2, (name, stdout, stderr))
                self.assertIn("output already exists", stderr)
                self.assertEqual((partial / name).read_text(encoding="utf-8"), "sentinel")

            # --force overwrites; the reports reflect the new mod contents.
            (mod / "main.lua").write_text("-- risk\nrm.hook(0, 0, function() end)\n", encoding="utf-8")
            with mock.patch.dict(os.environ, env):
                code, stdout, stderr = self.run_release(mod, force=True)
            self.assertEqual(code, 0, stderr)
            payload = json.loads(stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["mod"]["risk"], "medium")
            self.assertTrue(any("medium" in warning for warning in payload["warnings"]))
            self.assertNotEqual(self.snapshot(out_dir)["release.json"], before["release.json"])
            self.assertEqual(self.find_stage_dirs(), [])

    # ------------------------------------------------------------------ pack/verify failures

    def test_pack_failure_cleans_stage_and_writes_nothing(self) -> None:
        mod = self.write_mod("pack-fail-mod")
        out_dir = self.tmp / "dist"
        env = {
            "STUB_CMD_LOG": str(self.cmd_log),
            "STUB_PACK_FAIL": "1",
            "STUB_PACK_PARTIAL": "1",
        }
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("pack failed", stderr)
        self.assertIn("simulated pack failure", stderr)
        self.assertFalse(out_dir.exists(), "failed pack must not create the output directory")
        self.assertEqual(self.find_stage_dirs(), [], "partial stage (and partial archive) must be removed")
        self.assertEqual([entry[0] for entry in self.log_entries()], ["pack"], "verify must not run after pack failure")

    def test_pack_success_without_archive_is_fatal(self) -> None:
        mod = self.write_mod("silent-pack-mod")
        out_dir = self.tmp / "dist"
        with mock.patch.dict(os.environ, {"STUB_PACK_NO_ARCHIVE": "1"}):
            code, stdout, stderr = self.run_release(mod)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("did not create the archive", stderr)
        self.assertFalse(out_dir.exists())
        self.assertEqual(self.find_stage_dirs(), [])

    def test_verify_failure_is_validation_failure_exit1(self) -> None:
        mod = self.write_mod("bad-sig-mod")
        key, _pub = self.keygen("keys-a")
        _other_key, wrong_pub = self.keygen("keys-b")
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, key=str(key), pub=str(wrong_pub))
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        self.assertIsNone(payload["archive"], "failed verification must not publish an archive")
        self.assertTrue(any(message.startswith("verify: ") for message in payload["errors"]), payload["errors"])
        self.assertTrue(any("mismatch" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue(payload["checks"]["check"]["ok"])
        self.assertFalse(out_dir.exists(), "failed verification must not create out/")
        self.assertEqual(self.find_stage_dirs(), [])
        entries = self.log_entries()
        self.assertEqual([entry[0] for entry in entries], ["pack", "verify"])
        self.assertIn("--ed25519-pub", entries[1])

        # An unexpected verify exit code (2 = usage/I/O) is fatal instead.
        mod2 = self.write_mod("verify-io-mod")
        with mock.patch.dict(os.environ, {"STUB_VERIFY_RC": "2"}):
            code, stdout, stderr = self.run_release(mod2)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("verify failed (exit 2)", stderr)
        self.assertFalse((self.tmp / "dist").exists())
        self.assertEqual(self.find_stage_dirs(), [])

    def test_report_write_failure_is_clear_error_and_publishes_nothing(self) -> None:
        mod = self.write_mod("report-fail-mod")
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env), mock.patch.object(
            release, "_write_reports", side_effect=OSError("simulated disk full")
        ):
            code, stdout, stderr = self.run_release(mod)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("failed to write release reports", stderr)
        self.assertIn("simulated disk full", stderr)
        self.assertFalse(out_dir.exists(), "a report-write failure must not leave a partial archive in out/")
        self.assertEqual(self.find_stage_dirs(), [])
        self.assertEqual([entry[0] for entry in self.log_entries()], ["pack", "verify"])

    # ------------------------------------------------------------------ fatal setup errors

    def test_fatal_setup_errors(self) -> None:
        mod = self.write_mod("fatal-mod")

        # Missing / non-directory mod path.
        code, stdout, stderr = self.run_release(self.tmp / "no-such-mod")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("mod directory not found", stderr)
        plain_file = self.tmp / "not-a-dir.txt"
        plain_file.write_text("x", encoding="utf-8")
        code, stdout, stderr = self.run_release(plain_file)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("not a directory", stderr)

        # --pub without --key is fatal in every mode (even with --json, no stdout JSON).
        key, pub = self.keygen()
        for report_only in (False, True):
            code, stdout, stderr = self.run_release(mod, pub=str(pub), report_only=report_only)
            self.assertEqual(code, 2)
            self.assertEqual(stdout, "")
            self.assertIn("--pub requires --key", stderr)
        self.assertFalse((self.tmp / "dist").exists())

        # Missing key/pub files and invalid --out.
        code, _, stderr = self.run_release(mod, key=str(self.tmp / "missing.key"))
        self.assertEqual(code, 2)
        self.assertIn("private key not found", stderr)
        code, _, stderr = self.run_release(mod, key=str(key), pub=str(self.tmp / "missing.pub"))
        self.assertEqual(code, 2)
        self.assertIn("public key not found", stderr)
        out_file = self.tmp / "dist-is-a-file"
        out_file.write_text("x", encoding="utf-8")
        code, _, stderr = self.run_release(mod, out=str(out_file))
        self.assertEqual(code, 2)
        self.assertIn("--out is not a directory", stderr)
        code, _, stderr = self.run_release(mod, out="")
        self.assertEqual(code, 2)
        self.assertIn("--out must name a directory", stderr)
        self.assertFalse((self.tmp / "dist").exists())

        # Relink discovery failure is fatal and reported without a traceback.
        def missing_relink(_args: object) -> RelinkRepo:
            from rmtool.relink import RelinkNotFound

            raise RelinkNotFound("找不到 MHGUXX-Relink 检出")

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = release.run(self.args(mod, report_only=True), missing_relink)
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("MHGUXX-Relink", err.getvalue())

        # Audit tool crash / non-JSON output is fatal.
        with mock.patch.dict(os.environ, {"STUB_AUDIT_RC": "2"}):
            code, stdout, stderr = self.run_release(mod, report_only=True)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("audit --json failed", stderr)
        with mock.patch.dict(os.environ, {"STUB_AUDIT_INVALID": "1"}):
            code, stdout, stderr = self.run_release(mod, report_only=True)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("invalid JSON", stderr)

    def test_bad_mod_without_mod_ini_is_validation_failure_not_fatal(self) -> None:
        empty = self.tmp / "empty-mod-dir"
        empty.mkdir()
        code, stdout, stderr = self.run_release(empty, report_only=True)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        check = payload["checks"]["check"]
        self.assertFalse(check["ok"])
        self.assertTrue(any("mod.ini: missing" in message for message in check["errors"]))
        self.assertFalse(payload["checks"]["deps"]["ok"])
        self.assertTrue(any("mod.ini not found" in message for message in payload["checks"]["deps"]["errors"]))
        self.assertTrue(any(message.startswith("check: ") for message in payload["errors"]))
        self.assertTrue(any(message.startswith("deps: ") for message in payload["errors"]))
        self.assertFalse(payload["checks"]["inspect"]["ok"])
        self.assertTrue(any(w.startswith("inspect: ") for w in payload["warnings"]))
        self.assertEqual(payload["mod"]["dir"], str(empty.resolve()))
        self.assertEqual(payload["mod"]["risk"], "low")

    def test_mod_ini_path_is_accepted(self) -> None:
        mod = self.write_mod("ini-path-mod")
        code, stdout, stderr = self.run_release(mod / "mod.ini", report_only=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mod"]["dir"], str(mod.resolve()))

    # ------------------------------------------------------------------ --with-index

    def test_pack_with_index_unsigned(self) -> None:
        mod = self.write_mod("indexed-mod")
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, with_index=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(
            list(payload),
            [
                "tool", "command", "tool_version", "ok", "mode", "mod", "checks",
                "archive", "errors", "warnings", "manual_checklist", "index",
            ],
        )
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        self.assertFalse(payload["archive"]["signed"])
        self.assertFalse(payload["archive"]["verified"])

        index = payload["index"]
        self.assertEqual(
            list(index),
            ["path", "count", "entries", "returncode", "stdout", "stderr", "signature"],
        )
        self.assertIsNone(index["signature"])
        index_path = out_dir / "index.json"
        self.assertEqual(index["path"], str(index_path.resolve()))
        self.assertEqual(index["count"], 1)
        self.assertEqual(index["returncode"], 0)
        self.assertIn(f"index: 1 mod(s) -> {index_path.resolve()}", index["stdout"])
        self.assertEqual(index["stderr"], "")
        self.assertEqual(
            sorted(path.name for path in out_dir.iterdir()),
            ["RELEASE.md", "index.json", "indexed-mod-1.0.0.rmod", "release.json"],
        )
        doc = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertEqual(doc["format"], 1)
        self.assertEqual(doc["mods"], index["entries"])
        entry = index["entries"][0]
        self.assertEqual(
            list(entry),
            ["id", "version", "kind", "api", "game", "file", "sha256", "size", "signed", "signature"],
        )
        self.assertEqual(entry["id"], "indexed-mod")
        self.assertEqual(entry["version"], "1.0.0")
        self.assertEqual(entry["kind"], "lua")
        self.assertEqual(entry["api"], "1")
        self.assertEqual(entry["game"], "1.4.0")
        self.assertEqual(entry["file"], "indexed-mod-1.0.0.rmod")
        self.assertEqual(entry["sha256"], payload["archive"]["sha256"])
        self.assertEqual(entry["size"], payload["archive"]["size"])
        self.assertFalse(entry["signed"])
        self.assertEqual(entry["signature"], "none")
        self.assertEqual(json.loads((out_dir / "release.json").read_text(encoding="utf-8")), payload)

        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("## Index", markdown)
        self.assertIn(f"- path: `{index_path.resolve()}`", markdown)
        self.assertIn("- count: 1", markdown)
        self.assertIn("- upstream returncode: `0`", markdown)
        self.assertIn("- status: OK", markdown)
        self.assertIn("- signature: none", markdown)
        self.assertIn(f"`indexed-mod` 1.0.0 (`indexed-mod-1.0.0.rmod`, sha256 `{entry['sha256']}`, signed: none)", markdown)
        self.assertIn("rmtool install", markdown)

        entries = self.log_entries()
        self.assertEqual([item[0] for item in entries], ["pack", "verify", "index"])
        self.assertEqual(entries[2], ["index", str(out_dir.resolve()), "-o", str(index_path.resolve())])
        self.assertNotIn("--ed25519-pub", entries[2])
        self.assertEqual(self.find_stage_dirs(), [])

        # Human output includes the index summary.
        with mock.patch.dict(os.environ, env):
            code, human, stderr = self.run_release(mod, with_index=True, force=True, json=False)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertIn(f"index: {index_path.resolve()}", human)
        self.assertIn("mods: 1", human)
        self.assertIn("signature: none", human)
        self.assertIn("- indexed-mod 1.0.0 (indexed-mod-1.0.0.rmod, signed: none)", human)
        self.assertIn("upstream returncode: 0", human)
        self.assertIn("release: OK (packed)", human)

        # Without --with-index the old contract is untouched: no index.json, no
        # "index" key, no index call, RELEASE.md has no Index section.
        self.clear_log()
        out_plain = self.tmp / "plain-dist"
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, out=str(out_plain))
        self.assertEqual(code, 0, stderr)
        plain = json.loads(stdout)
        self.assertNotIn("index", plain)
        self.assertEqual(
            sorted(path.name for path in out_plain.iterdir()),
            ["RELEASE.md", "indexed-mod-1.0.0.rmod", "release.json"],
        )
        self.assertNotIn("## Index", (out_plain / "RELEASE.md").read_text(encoding="utf-8"))
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify"])

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_pack_with_index_signed_passes_pub(self) -> None:
        mod = self.write_mod("signed-index-mod")
        key, pub = self.keygen()
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, key=str(key), pub=str(pub), with_index=True)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["archive"]["signed"])
        self.assertTrue(payload["archive"]["verified"])
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["errors"], [])
        index = payload["index"]
        self.assertEqual(index["returncode"], 0)
        self.assertEqual(index["count"], 1)
        entry = index["entries"][0]
        self.assertEqual(entry["id"], "signed-index-mod")
        self.assertTrue(entry["signed"])
        self.assertEqual(entry["signature"], "ed25519")
        self.assertEqual(entry["sha256"], payload["archive"]["sha256"])
        entries = self.log_entries()
        self.assertEqual([item[0] for item in entries], ["pack", "verify", "index"])
        self.assertEqual(
            entries[2],
            [
                "index", str(out_dir.resolve()), "-o", str((out_dir / "index.json").resolve()),
                "--ed25519-pub", str(pub.resolve()),
            ],
        )
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("## Index", markdown)
        self.assertIn("- status: OK", markdown)
        self.assertIn("signed: ed25519", markdown)
        self.assertEqual(json.loads((out_dir / "index.json").read_text(encoding="utf-8"))["mods"], index["entries"])
        # The signed index also gets a detached Ed25519 signature over its exact bytes.
        sig_path = out_dir / "index.json.sig"
        self.assertEqual(
            sorted(path.name for path in out_dir.iterdir()),
            ["RELEASE.md", "index.json", "index.json.sig", "release.json", "signed-index-mod-1.0.0.rmod"],
        )
        self.assertEqual(
            index["signature"],
            {"path": str(sig_path.resolve()), "alg": "ed25519", "signed": True},
        )
        self.assertEqual(json.loads((out_dir / "release.json").read_text(encoding="utf-8")), payload)
        _verify_index_signature_independent(self, out_dir / "index.json", sig_path, pub)
        self.assertIn(f"- signature: `{sig_path.resolve()}` (alg `ed25519`, signed)", markdown)
        self.assertIn("--index-sig", markdown)

        # Human output also surfaces the signed index.
        with mock.patch.dict(os.environ, env):
            code, human, stderr = self.run_release(
                mod, key=str(key), pub=str(pub), with_index=True, force=True, json=False
            )
        self.assertEqual(code, 0, stderr)
        self.assertIn(f"signature: {sig_path.resolve()} (ed25519, signed)", human)
        self.assertIn("release: OK (packed)", human)

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_pack_with_index_signed_without_pub_warns_and_indexes(self) -> None:
        mod = self.write_mod("key-only-index-mod")
        key, pub = self.keygen()
        out_dir = self.tmp / "dist"
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, key=str(key), with_index=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["archive"]["signed"])
        self.assertFalse(payload["archive"]["verified"])
        self.assertTrue(any("signature not independently verified" in message for message in payload["warnings"]), payload["warnings"])
        self.assertEqual(payload["index"]["returncode"], 0)
        entry = payload["index"]["entries"][0]
        self.assertTrue(entry["signed"])
        self.assertEqual(entry["signature"], "ed25519")
        entries = self.log_entries()
        self.assertEqual([item[0] for item in entries], ["pack", "verify", "index"])
        self.assertNotIn("--ed25519-pub", entries[2])
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("## Index", markdown)
        self.assertIn("- status: OK", markdown)
        sig_path = out_dir / "index.json.sig"
        self.assertEqual(
            payload["index"]["signature"],
            {"path": str(sig_path.resolve()), "alg": "ed25519", "signed": True},
        )
        self.assertTrue(sig_path.is_file())
        _verify_index_signature_independent(self, out_dir / "index.json", sig_path, pub)
        self.assertIn(f"- signature: `{sig_path.resolve()}` (alg `ed25519`, signed)", markdown)

    def test_with_index_report_only_is_fatal(self) -> None:
        mod = self.write_mod("report-index-mod")
        out_dir = self.tmp / "dist"
        code, stdout, stderr = self.run_release(mod, report_only=True, with_index=True)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("--with-index", stderr)
        self.assertIn("--report-only", stderr)
        self.assertFalse(out_dir.exists())
        self.assertEqual(self.log_entries(), [])
        self.assertEqual(self.find_stage_dirs(), [])

    def test_pack_with_index_refuses_existing_index_unless_force(self) -> None:
        mod = self.write_mod("existing-index-mod")
        out_dir = self.tmp / "dist"
        out_dir.mkdir(parents=True)
        (out_dir / "index.json").write_text("sentinel", encoding="utf-8")
        env = {"STUB_CMD_LOG": str(self.cmd_log)}

        # Existing index.json alone triggers the overwrite refusal (fatal 2, stderr only).
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, with_index=True)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("output already exists", stderr)
        self.assertIn("index.json", stderr)
        self.assertIn("--force", stderr)
        self.assertEqual((out_dir / "index.json").read_text(encoding="utf-8"), "sentinel")
        self.assertEqual(self.log_entries(), [], "refusal must happen before pack/index")
        self.assertEqual(self.find_stage_dirs(), [])

        # --force re-packs, overwrites the index and publishes all four artifacts.
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, with_index=True, force=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            sorted(path.name for path in out_dir.iterdir()),
            ["RELEASE.md", "existing-index-mod-1.0.0.rmod", "index.json", "release.json"],
        )
        self.assertEqual(json.loads((out_dir / "index.json").read_text(encoding="utf-8"))["mods"], payload["index"]["entries"])
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index"])
        self.assertEqual(self.find_stage_dirs(), [])

    def test_pack_with_index_failure_keeps_archive_and_records_error(self) -> None:
        mod = self.write_mod("index-fail-mod")
        out_dir = self.tmp / "dist"
        out_dir.mkdir(parents=True)
        # A stale invalid archive in the same dist dir makes upstream index skip
        # it and return 1 after writing an index that still lists our release.
        (out_dir / "bad-old.rmod").write_text("not an archive", encoding="utf-8")

        with mock.patch.dict(os.environ, {"STUB_CMD_LOG": str(self.cmd_log)}):
            code, stdout, stderr = self.run_release(mod, with_index=True)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        archive = payload["archive"]
        self.assertIsNotNone(archive, "the archive was published before indexing failed")
        archive_path = out_dir / "index-fail-mod-1.0.0.rmod"
        self.assertEqual(archive["path"], str(archive_path.resolve()))
        self.assertTrue(archive_path.is_file())
        index = payload["index"]
        self.assertEqual(index["path"], str((out_dir / "index.json").resolve()))
        self.assertEqual(index["returncode"], 1)
        self.assertEqual(index["count"], 1)
        self.assertEqual(index["entries"][0]["id"], "index-fail-mod")
        self.assertIn("1 archive(s) skipped", index["stdout"])
        self.assertIn("bad-old.rmod", index["stderr"])
        self.assertTrue(any("upstream skipped 1 invalid archive(s)" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue(any("bad-old.rmod" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue(any(message.startswith("index: ") for message in payload["errors"]))

        # The archive, the upstream index and the failure reports are all published.
        self.assertTrue((out_dir / "index.json").is_file())
        doc = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
        self.assertEqual([entry["id"] for entry in doc["mods"]], ["index-fail-mod"])
        self.assertEqual(json.loads((out_dir / "release.json").read_text(encoding="utf-8")), payload)
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("## Index", markdown)
        self.assertIn("- status: FAILED (see Errors)", markdown)
        self.assertIn("## Errors", markdown)
        self.assertIn("upstream skipped 1 invalid archive(s)", markdown)
        self.assertIn("release: FAILED", release.format_text(payload))
        entries = self.log_entries()
        self.assertEqual([item[0] for item in entries], ["pack", "verify", "index"])
        self.assertEqual(self.find_stage_dirs(), [])

        # A failed index run still left the archive/reports: a retry without --force is refused.
        with mock.patch.dict(os.environ, {"STUB_CMD_LOG": str(self.cmd_log)}):
            code, stdout, stderr = self.run_release(mod, with_index=True)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("output already exists", stderr)
        self.assertIn("--force", stderr)

    def test_pack_with_index_invalid_output_or_rc2_or_missing_archive_entry(self) -> None:
        mod = self.write_mod("index-broken-mod")
        env = {"STUB_CMD_LOG": str(self.cmd_log)}

        # Upstream rc 0 but invalid index JSON: exit 1, garbage index preserved, reports written.
        out_invalid = self.tmp / "dist-invalid"
        with mock.patch.dict(os.environ, {**env, "STUB_INDEX_INVALID": "1"}):
            code, stdout, stderr = self.run_release(mod, out=str(out_invalid), with_index=True)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNotNone(payload["archive"])
        self.assertEqual(payload["index"]["returncode"], 0)
        self.assertEqual(payload["index"]["count"], 0)
        self.assertEqual(payload["index"]["entries"], [])
        self.assertTrue(any("invalid index output" in message for message in payload["errors"]), payload["errors"])
        self.assertEqual((out_invalid / "index.json").read_text(encoding="utf-8"), "this is not json\n")
        self.assertTrue((out_invalid / "release.json").is_file())
        self.assertIn("- status: FAILED (see Errors)", (out_invalid / "RELEASE.md").read_text(encoding="utf-8"))
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index"])

        # Upstream rc 2: release exits 1 (index failure), index record carries rc 2.
        self.clear_log()
        out_rc2 = self.tmp / "dist-rc2"
        with mock.patch.dict(os.environ, {**env, "STUB_INDEX_RC": "2"}):
            code, stdout, stderr = self.run_release(mod, out=str(out_rc2), with_index=True)
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNotNone(payload["archive"])
        self.assertEqual(payload["index"]["returncode"], 2)
        self.assertEqual(payload["index"]["count"], 0)
        self.assertTrue(any("index failed (exit 2)" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse((out_rc2 / "index.json").exists(), "no stale/partial index on upstream failure")
        self.assertTrue((out_rc2 / "release.json").is_file())
        self.assertIn("- status: FAILED (see Errors)", (out_rc2 / "RELEASE.md").read_text(encoding="utf-8"))
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index"])

        # Upstream rc 0 but index omits the released archive: detected, exit 1.
        self.clear_log()
        out_drop = self.tmp / "dist-drop"
        with mock.patch.dict(os.environ, {**env, "STUB_INDEX_DROP": "1"}):
            code, stdout, stderr = self.run_release(mod, out=str(out_drop), with_index=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["index"]["returncode"], 0)
        self.assertEqual(payload["index"]["count"], 0)
        self.assertTrue(any("does not list the released archive" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue((out_drop / "index.json").is_file())
        self.assertTrue((out_drop / "release.json").is_file())
        self.assertIn("- status: FAILED (see Errors)", (out_drop / "RELEASE.md").read_text(encoding="utf-8"))

    def test_pack_with_index_indexes_the_whole_out_directory(self) -> None:
        mod = self.write_mod("ours-mod")
        other = self.write_mod("other-mod")
        out_dir = self.tmp / "dist"
        out_dir.mkdir(parents=True)
        self.pack_external(other, out_dir / "other-mod-1.0.0.rmod")

        with mock.patch.dict(os.environ, {"STUB_CMD_LOG": str(self.cmd_log)}):
            code, stdout, stderr = self.run_release(mod, with_index=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        index = payload["index"]
        self.assertEqual(index["returncode"], 0)
        self.assertEqual(index["count"], 2)
        self.assertEqual([entry["id"] for entry in index["entries"]], ["other-mod", "ours-mod"])
        self.assertEqual(
            [entry["file"] for entry in index["entries"]],
            ["other-mod-1.0.0.rmod", "ours-mod-1.0.0.rmod"],
        )
        self.assertIn("index: 2 mod(s)", index["stdout"])
        self.assertEqual(
            [entry["id"] for entry in json.loads((out_dir / "index.json").read_text(encoding="utf-8"))["mods"]],
            ["other-mod", "ours-mod"],
        )
        self.assertEqual(payload["errors"], [])

        # Signed + --pub indexing an out dir that also holds an unsigned archive:
        # upstream skips the unsigned archive and returns 1 -> release exits 1.
        key, pub = self.keygen()
        out_signed = self.tmp / "dist-signed-mixed"
        out_signed.mkdir(parents=True)
        self.pack_external(other, out_signed / "other-mod-1.0.0.rmod")
        code, stdout, stderr = self.run_release(mod, out=str(out_signed), key=str(key), pub=str(pub), with_index=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["index"]["returncode"], 1)
        self.assertEqual(payload["index"]["count"], 1)
        self.assertEqual([entry["id"] for entry in payload["index"]["entries"]], ["ours-mod"])
        self.assertTrue(any("upstream skipped 1 invalid archive(s)" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue(any("archive is not signed" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue((out_signed / "index.json").is_file())
        # Index generation returned 1 (skipped unsigned archive): no index signature is written.
        self.assertIsNone(payload["index"]["signature"])
        self.assertFalse((out_signed / "index.json.sig").exists())

    def test_pack_with_index_not_run_when_validation_or_verify_fails(self) -> None:
        # Validation failure: index key is null, nothing is published or indexed.
        bad = self.write_mod("bad-index-mod", game="1.3.0")
        out_dir = self.tmp / "dist"
        code, stdout, stderr = self.run_release(bad, with_index=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["archive"])
        self.assertIn("index", payload)
        self.assertIsNone(payload["index"])
        self.assertFalse(out_dir.exists())
        self.assertEqual(self.log_entries(), [])

        # Verify failure: index key stays null and upstream index never runs.
        mod = self.write_mod("verify-index-mod")
        key, _pub = self.keygen()
        _other_key, wrong_pub = self.keygen("keys-b")
        with mock.patch.dict(os.environ, {"STUB_CMD_LOG": str(self.cmd_log)}):
            code, stdout, stderr = self.run_release(mod, key=str(key), pub=str(wrong_pub), with_index=True)
        self.assertEqual(code, 1, stderr)
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["archive"])
        self.assertIn("index", payload)
        self.assertIsNone(payload["index"])
        self.assertFalse(out_dir.exists())
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify"])
        self.assertEqual(self.find_stage_dirs(), [])

    # ------------------------------------------------------------------ index signing / stale signatures

    def test_pack_with_index_stale_signature_refused_unless_force_and_removed(self) -> None:
        mod = self.write_mod("stale-sig-mod")
        out_dir = self.tmp / "stale-dist"
        out_dir.mkdir()
        stale = out_dir / "index.json.sig"
        stale.write_text("sentinel-old-signature\n", encoding="utf-8")
        env = {"STUB_CMD_LOG": str(self.cmd_log)}

        # A stale index.json.sig is treated like any other existing output:
        # refused without --force before pack/index runs.
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, out=str(out_dir), with_index=True)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("output already exists", stderr)
        self.assertIn("index.json.sig", stderr)
        self.assertIn("--force", stderr)
        self.assertEqual(stale.read_text(encoding="utf-8"), "sentinel-old-signature\n")
        self.assertEqual(self.log_entries(), [])
        self.assertEqual(self.find_stage_dirs(), [])

        # --force without --key removes the stale signature (no new one is
        # written) so an old signature can never appear valid for the new index.
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(mod, out=str(out_dir), with_index=True, force=True)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertIsNone(payload["index"]["signature"])
        self.assertFalse(stale.exists())
        self.assertEqual(
            sorted(path.name for path in out_dir.iterdir()),
            ["RELEASE.md", "index.json", "release.json", "stale-sig-mod-1.0.0.rmod"],
        )
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("## Index", markdown)
        self.assertIn("- signature: none", markdown)
        self.assertNotIn("--index-sig", markdown)
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index"])

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_pack_with_index_force_replaces_stale_signature_with_key(self) -> None:
        mod = self.write_mod("resign-mod")
        out_dir = self.tmp / "resign-dist"
        out_dir.mkdir()
        stale = out_dir / "index.json.sig"
        stale.write_text("another-sentinel\n", encoding="utf-8")
        key, pub = self.keygen()
        env = {"STUB_CMD_LOG": str(self.cmd_log)}
        with mock.patch.dict(os.environ, env):
            code, stdout, stderr = self.run_release(
                mod,
                out=str(out_dir),
                key=str(key),
                pub=str(pub),
                with_index=True,
                force=True,
            )
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["ok"])
        self.assertNotEqual(stale.read_text(encoding="ascii"), "another-sentinel\n")
        self.assertEqual(
            payload["index"]["signature"],
            {"path": str(stale.resolve()), "alg": "ed25519", "signed": True},
        )
        _verify_index_signature_independent(self, out_dir / "index.json", stale, pub)
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index"])

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_pack_with_index_signing_failure_is_exit1_and_keeps_artifacts(self) -> None:
        mod = self.write_mod("sign-fail-mod")
        key, pub = self.keygen()
        env = {"STUB_CMD_LOG": str(self.cmd_log)}

        # Simulated I/O/signing failure: archive, index and reports persist;
        # no signature file is left behind; exit code is 1 (index failure).
        out_io = self.tmp / "dist-sign-io"
        with mock.patch.dict(os.environ, env), mock.patch(
            "rmtool.distribution.sign_index_file",
            side_effect=OSError("simulated signing I/O failure"),
        ):
            code, stdout, stderr = self.run_release(
                mod, out=str(out_io), key=str(key), pub=str(pub), with_index=True
            )
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNotNone(payload["archive"])
        self.assertTrue((out_io / "sign-fail-mod-1.0.0.rmod").is_file())
        index = payload["index"]
        self.assertEqual(index["returncode"], 0)
        self.assertEqual(index["count"], 1)
        self.assertIsNone(index["signature"])
        self.assertTrue(any(
            "index: failed to sign index: simulated signing I/O failure" in message
            for message in payload["errors"]
        ), payload["errors"])
        self.assertTrue((out_io / "index.json").is_file())
        self.assertFalse((out_io / "index.json.sig").exists())
        self.assertEqual(json.loads((out_io / "release.json").read_text(encoding="utf-8")), payload)
        markdown = (out_io / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("- status: FAILED (see Errors)", markdown)
        self.assertIn("- signature: none", markdown)
        self.assertIn("failed to sign index", markdown)
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index"])
        self.assertEqual(self.find_stage_dirs(), [])

        # Missing cryptography at signing time: same exit-1 index-failure policy
        # (not fatal 2), with the pip hint; a stale signature is removed first.
        self.clear_log()
        out_crypto = self.tmp / "dist-sign-crypto"
        out_crypto.mkdir()
        stale = out_crypto / "index.json.sig"
        stale.write_text("stale-old\n", encoding="ascii")
        from rmtool import distribution as distribution_mod

        with mock.patch.dict(os.environ, env), mock.patch(
            "rmtool.distribution._load_ed25519",
            side_effect=distribution_mod.CryptoUnavailable(
                "Ed25519 index signatures need the Python 'cryptography' package: "
                "python -m pip install cryptography"
            ),
        ):
            code, stdout, stderr = self.run_release(
                mod, out=str(out_crypto), key=str(key), pub=str(pub), with_index=True, force=True
            )
        self.assertEqual(code, 1, stderr)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNotNone(payload["archive"])
        self.assertIsNone(payload["index"]["signature"])
        self.assertTrue(any(
            "index: failed to sign index" in message
            and "python -m pip install cryptography" in message
            for message in payload["errors"]
        ), payload["errors"])
        self.assertTrue((out_crypto / "index.json").is_file())
        self.assertFalse(stale.exists(), "stale signature must be removed before re-indexing")
        self.assertTrue((out_crypto / "release.json").is_file())
        self.assertIn("failed to sign index", (out_crypto / "RELEASE.md").read_text(encoding="utf-8"))
        self.assertEqual([item[0] for item in self.log_entries()], ["pack", "verify", "index"])


if __name__ == "__main__":
    unittest.main()
