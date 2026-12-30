"""M4 distribution helpers: safe wrappers around ``rmod_pack.py index`` / ``install``.

The upstream ``rmod_pack.py`` tool already knows how to build an ``index.json``
and how to install an archive from it.  This module does not re-implement that
logic; it adds the guard rails a distribution channel needs:

* fixed command shapes with captured output and structured JSON reports,
* a checked output path for ``index`` (never silently clobber an existing index),
* strict mod-id / archive-file validation before anything touches the disk,
* an independent sha256 check against the index entry before verification or
  installation,
* an explicit ``--dry-run`` that runs the upstream verification only (no writes),
* a post-install ``rmod_check.py`` run against the installed target, so a
  successful copy is not mistaken for a working mod,
* a human-readable summary with next steps (``enabled.txt`` is optional for
  Runtime Mods; mods are drop-in),
* optional Ed25519 signing of the generated index (``rmtool index --sign-key``
  / ``rmtool release --with-index --key``) as a detached signature file
  ``<index>.sig`` (``index.json.sig``) containing one ASCII line::

      ed25519:<base64(raw 64-byte signature over the exact index.json bytes)>\\n

  and verification of that detached signature before an index is parsed or
  used (``rmtool install --index-sig FILE --pub PUBLIC.pem``).

Exit codes: 0 ok, 1 index/archive/verification/install/check failure (a report
is printed on stdout: JSON with ``--json``, a human summary otherwise), 2 fatal
(bad arguments, unsafe id, missing/invalid index or key, output overwrite
refused, upstream tool could not run; an error is printed on stderr and, with
``--json``, a structured error payload is printed on stdout).  Missing
``cryptography`` (needed for index signing/verification) is fatal (exit 2) with
the hint ``python -m pip install cryptography`` for ``index``/``install``; for
``release --with-index --key`` a signing failure is an index failure (exit 1,
archive/index/reports are kept as with any other index failure).

``returncode`` in the ``index`` report is the process exit code of the run:
the upstream tool's return code when it ran, or 2 for fatal pre-run errors.

``rmtool index`` report::

    {
      "tool": "rmtool 0.1.0", "command": "index", "ok": bool,
      "returncode": int, "dir": str, "out": str,
      "entries": [{"id", "version", "kind", "api", "game", "file",
                   "sha256", "size", "signed", "signature"}],
      "count": int, "skipped": int,
      "signature": null | {"path", "alg": "ed25519", "signed": true},
      "stdout": str, "stderr": str, "errors": [str], "warnings": [str]
    }

``index --sign-key PRIVATE.pem`` signs the exact bytes of the generated index
only when the upstream index run succeeds (exit 0 and a valid index document);
when archives were skipped (exit 1) or the output is invalid no signature is
written and ``signature`` stays ``null`` (a warning records why).  The default
signature path is ``<out>.sig`` (``index.json.sig``); ``--sig-out FILE``
overrides it and requires ``--sign-key``.  An existing signature is refused
without ``--force`` (before any upstream call); with ``--force`` it is
overwritten.  With ``--force`` and no ``--sign-key`` a stale sibling
``<out>.sig`` is removed so an old signature can never appear to belong to the
new index (reported in ``warnings``).  ``--sign-key`` is independent from the
archive-verification options ``--key`` / ``--pub``.

``rmtool install`` report::

    {
      "tool": "rmtool 0.1.0", "command": "install", "ok": bool,
      "mode": "dry-run" | "install",
      "index": str, "index_dir": str,
      "index_signature": null | {"path", "alg": "ed25519", "verified": true},
      "mod_id": str,
      "dest": str, "target": str, "already_exists": bool,
      "archive": null | {"file", "sha256", "size", "signed", "signature", "verified"},
      "installed": bool, "verified": bool,
      "check": null | {"ok", "returncode", "errors", "warnings", "stdout", "stderr"},
      "stdout": str, "stderr": str, "errors": [str], "warnings": [str]
    }

``archive.verified`` / the top-level ``verified`` mean "the index sha256 matched
and the upstream archive verification passed" (``pack verify`` in dry-run mode;
the verification built into ``pack install`` in install mode).  A signed archive
installed or dry-run without ``--pub``/``--key`` can still be verified at the
integrity level; a warning then notes that the signature itself was not
independently checked.  In install mode ``check`` is the ``rmod_check.py`` run
against the installed target; a check failure keeps ``installed`` true but sets
``ok`` false and exits 1 so a broken install is never reported as a success.

With ``--index-sig FILE`` the detached signature is verified against the exact
``INDEX`` bytes and ``--pub`` **before** the index is parsed, any archive is
hashed, any upstream tool runs, or anything is written.  ``--index-sig``
requires ``--pub`` (fatal 2 otherwise); a missing/malformed signature, a bad
public key, a signature mismatch, an unsupported algorithm or a missing
``cryptography`` package (fatal 2 with the pip hint) are reported clearly.
Verification failures are exit 1 with the normal stdout report and
``index_signature: null``; on success ``index_signature`` records
``{"path", "alg": "ed25519", "verified": true}`` and the human summary mentions
the verified signature.  Without ``--index-sig`` neither output changes except
for the additive ``index_signature: null`` field.

All paths inside the report are absolute.  Temporary files created by the
upstream scripts honour the caller's ``TMPDIR``; rmtool itself writes only the
requested index / installed target.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .release import parse_check_json
from .relink import RelinkError, RelinkRepo

TOOL_VERSION = f"rmtool {__version__}"

#: Default runtime mods directory (cwd-relative), matching upstream ``pack install``.
DEFAULT_DEST = "runtime_mods"

#: Index document format understood by upstream ``rmod_pack.py``.
INDEX_FORMAT = 1

#: Detached index signature format (mirrors upstream archive signatures).
INDEX_SIGNATURE_ALG = "ed25519"
INDEX_SIGNATURE_PREFIX = "ed25519:"
INDEX_SIGNATURE_SUFFIX = ".sig"

#: Install hint shown whenever the optional ``cryptography`` package is missing.
CRYPTO_INSTALL_HINT = "python -m pip install cryptography"

#: Mod ids are also directory names: allow a conservative portable alphabet only.
_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,48}$")
_ID_MAX = 48

#: Windows device names are not valid directory names on every platform we support.
_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_WINDOWS_BAD_CHARS = frozenset('<>:"|?*')
_MAX_FILE_NAME = 255

_SKIPPED_RE = re.compile(r"\((\d+) archive\(s\) skipped\)")
_SIGNATURE_RE = re.compile(r"^signature:\s*(.+)$")
_ERROR_LINE_RE = re.compile(r"^\s*error:\s*(.*)$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class FatalError(RuntimeError):
    """Fatal setup/argument/tool error (exit code 2)."""


class EntryError(RuntimeError):
    """Index-entry / archive problem (exit code 1, report is printed)."""


class CryptoUnavailable(RuntimeError):
    """The optional ``cryptography`` package required for Ed25519 is unavailable."""


class SignatureError(RuntimeError):
    """Detached index signature signing/verification failure."""


# --------------------------------------------------------------------------- small helpers


def _print_error(message: str) -> None:
    print(f"rmtool: error: {message}", file=sys.stderr)


def _resolve_path(raw: object, flag: str) -> Path:
    """Resolve a user-supplied path against the current directory.

    The path does not have to exist.  Empty values are rejected: silently
    falling back to the current directory would be dangerous for an output path.
    """
    text = "" if raw is None else str(raw).strip()
    if not text:
        raise FatalError(f"{flag} must name a path")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        return path.absolute()


def _tail_lines(proc: Any, limit: int = 8) -> list[str]:
    text = "\n".join(part for part in (proc.stdout or "", proc.stderr or "") if part)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[:limit]


def _detail(proc: Any, limit: int = 6) -> str:
    return " | ".join(_tail_lines(proc, limit=limit))


def _output_lines(text: str, limit: int = 12) -> list[str]:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[:limit]


def _error_lines(text: str) -> list[str]:
    """Extract ``error: ...`` lines from upstream stdout/stderr."""
    found: list[str] = []
    for raw in (text or "").splitlines():
        match = _ERROR_LINE_RE.match(raw)
        if match:
            message = match.group(1).strip()
            if message:
                found.append(message)
    return found


def _upstream_errors(proc: Any, kind: str) -> list[str]:
    """Turn a failing upstream run into clear, prefixed report errors."""
    raw = _error_lines(proc.stdout or "") + _error_lines(proc.stderr or "")
    unique: list[str] = []
    for message in raw:
        if message not in unique:
            unique.append(message)
    if unique:
        return [f"{kind}: {message}" for message in unique]
    detail = _tail_lines(proc, limit=6)
    if detail:
        return [f"{kind}: " + " | ".join(detail)]
    return [f"{kind} failed with exit code {proc.returncode}"]


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _as_str(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _is_reserved_windows_name(name: str) -> bool:
    """True for ``CON``, ``NUL``, ``COM1`` ... including ``CON.txt`` style names."""
    stem = name.split(".", 1)[0].upper()
    return stem in _WINDOWS_RESERVED


# --------------------------------------------------------------------------- index document helpers


def normalize_index_entry(item: dict[str, Any]) -> dict[str, Any]:
    """Return a stable, fully-populated index entry for reports."""
    signed = bool(item.get("signed"))
    signature = item.get("signature")
    if not isinstance(signature, str) or not signature:
        signature = "none" if not signed else None
    raw_size = item.get("size")
    size = raw_size if isinstance(raw_size, int) and not isinstance(raw_size, bool) else None
    return {
        "id": _as_str(item.get("id")),
        "version": _as_str(item.get("version")),
        "kind": _as_str(item.get("kind")),
        "api": _as_str(item.get("api")),
        "game": _as_str(item.get("game")),
        "file": _as_str(item.get("file")),
        "sha256": _as_str(item.get("sha256")),
        "size": size,
        "signed": signed,
        "signature": signature,
    }


def parse_index_document(raw: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse and structurally validate ``index.json`` *exact bytes*.

    Returns ``(mods, errors)`` where *mods* are the raw entry objects from the
    document (each a ``dict``) and *errors* is empty on success.  Only the
    structure consumed by the SDK is validated: a JSON object with
    ``format: 1`` and a ``mods`` list of objects.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [], [f"invalid UTF-8: {exc}"]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], [f"invalid JSON: {exc}"]
    if not isinstance(data, dict):
        return [], ["expected a JSON object"]
    fmt = data.get("format")
    if isinstance(fmt, bool) or fmt != INDEX_FORMAT:
        return [], [f"unsupported format {fmt!r} (expected {INDEX_FORMAT})"]
    mods = data.get("mods")
    if not isinstance(mods, list):
        return [], ["'mods' must be a list"]
    for position, item in enumerate(mods):
        if not isinstance(item, dict):
            return [], [f"mods[{position}] is not an object"]
    return mods, []


def read_index_document(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Read and structurally validate an ``index.json``.

    Returns ``(mods, errors)`` where *mods* are the raw entry objects from the
    document (each a ``dict``) and *errors* is empty on success.  Only the
    structure consumed by the SDK is validated: a JSON object with
    ``format: 1`` and a ``mods`` list of objects.
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return [], [f"cannot read {path}: {exc}"]
    return parse_index_document(raw)


def skipped_count(stdout: str) -> int:
    """Number of archives upstream reported as skipped (0 when unreported)."""
    match = _SKIPPED_RE.search(stdout or "")
    return int(match.group(1)) if match else 0


# --------------------------------------------------------------------------- index signatures


def default_index_sig_path(index_path: Path) -> Path:
    """Default detached signature path for an index: ``<index>.sig``."""
    return index_path.with_name(index_path.name + INDEX_SIGNATURE_SUFFIX)


def _load_ed25519() -> tuple[Any, Any, Any, Any]:
    """Lazy-import ``cryptography`` Ed25519 primitives.

    ``cryptography`` is an optional dependency: importing it only when signing
    or verifying an index keeps the rest of rmtool runnable without it.  The
    returned tuple is ``(serialization, Ed25519PrivateKey, Ed25519PublicKey,
    InvalidSignature)``.
    """
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
    except Exception as exc:
        raise CryptoUnavailable(
            "Ed25519 index signatures need the Python 'cryptography' package: "
            f"{CRYPTO_INSTALL_HINT}"
        ) from exc
    return serialization, Ed25519PrivateKey, Ed25519PublicKey, InvalidSignature


def _load_signing_key(path: Path) -> Any:
    """Load and validate an Ed25519 private key PEM for index signing."""
    serialization, Ed25519PrivateKey, _, _ = _load_ed25519()
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise SignatureError(f"cannot read signing key {path}: {exc}") from exc
    try:
        key = serialization.load_pem_private_key(raw, password=None)
    except Exception as exc:
        raise SignatureError(f"invalid signing key {path}: {exc}") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise SignatureError(f"invalid signing key {path}: not an Ed25519 private key")
    return key


def format_index_signature(raw_signature: bytes) -> bytes:
    """Format a raw 64-byte Ed25519 signature as ``ed25519:<base64>\\n`` bytes."""
    if not isinstance(raw_signature, (bytes, bytearray)) or len(raw_signature) != 64:
        length = len(raw_signature) if isinstance(raw_signature, (bytes, bytearray)) else 0
        raise SignatureError(f"invalid Ed25519 signature: expected 64 bytes, got {length}")
    encoded = base64.b64encode(bytes(raw_signature)).decode("ascii")
    return (INDEX_SIGNATURE_PREFIX + encoded + "\n").encode("ascii")


def parse_index_signature(sig_bytes: bytes) -> bytes:
    """Parse and validate a detached index signature file's exact bytes."""
    if not isinstance(sig_bytes, (bytes, bytearray)):
        raise SignatureError("invalid index signature: expected bytes")
    try:
        text = bytes(sig_bytes).decode("ascii")
    except UnicodeDecodeError as exc:
        raise SignatureError("invalid index signature: not ASCII text") from exc
    line = text
    if line.endswith("\r\n"):
        line = line[:-2]
    elif line.endswith("\n"):
        line = line[:-1]
    if "\n" in line or "\r" in line:
        raise SignatureError("invalid index signature: expected a single line")
    if not line:
        raise SignatureError("invalid index signature: empty file")
    if ":" not in line:
        raise SignatureError(
            f"invalid index signature: missing {INDEX_SIGNATURE_PREFIX!r} algorithm prefix"
        )
    alg, payload = line.split(":", 1)
    if alg != INDEX_SIGNATURE_ALG:
        raise SignatureError(
            f"invalid index signature: unsupported algorithm {alg!r} (expected {INDEX_SIGNATURE_ALG!r})"
        )
    if not payload:
        raise SignatureError("invalid index signature: empty signature payload")
    try:
        raw_signature = base64.b64decode(payload.encode("ascii"), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SignatureError("invalid index signature: bad base64 payload") from exc
    if len(raw_signature) != 64:
        raise SignatureError(
            f"invalid index signature: expected 64 signature bytes, got {len(raw_signature)}"
        )
    return raw_signature


def _verify_index_signature_loaded(
    data: bytes,
    sig_bytes: bytes,
    pub_path: Path,
    loaded: tuple[Any, Any, Any, Any],
) -> None:
    serialization, _, Ed25519PublicKey, InvalidSignature = loaded
    raw_signature = parse_index_signature(sig_bytes)
    try:
        raw_pub = pub_path.read_bytes()
    except OSError as exc:
        raise SignatureError(f"cannot read public key {pub_path}: {exc}") from exc
    try:
        key = serialization.load_pem_public_key(raw_pub)
    except Exception as exc:
        raise SignatureError(f"invalid public key {pub_path}: {exc}") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise SignatureError(f"invalid public key {pub_path}: not an Ed25519 public key")
    try:
        key.verify(raw_signature, data)
    except InvalidSignature:
        raise SignatureError(
            f"index signature mismatch: ed25519 signature mismatch for {pub_path}"
        ) from None
    except Exception as exc:
        raise SignatureError(f"index signature verification failed: {exc}") from exc


def verify_index_signature_bytes(
    data: bytes, sig_bytes: bytes, pub_path: Path, *, loaded: tuple[Any, Any, Any, Any] | None = None
) -> None:
    """Verify *sig_bytes* over the exact *data* bytes with an Ed25519 public key.

    Raises ``CryptoUnavailable`` when ``cryptography`` is missing and
    ``SignatureError`` for any malformed signature, bad key or mismatch.
    """
    if loaded is None:
        loaded = _load_ed25519()
    _verify_index_signature_loaded(data, sig_bytes, pub_path, loaded)


def sign_index_bytes(data: bytes, private_key_path: Path) -> bytes:
    """Sign *data* with an Ed25519 private key PEM; return ``ed25519:<b64>\\n``."""
    key = _load_signing_key(private_key_path)
    try:
        raw_signature = key.sign(data)
    except Exception as exc:
        raise SignatureError(f"failed to sign index with {private_key_path}: {exc}") from exc
    return format_index_signature(raw_signature)


def _write_index_signature_file(sig_path: Path, sig_bytes: bytes) -> None:
    """Write signature bytes atomically next to the target signature file."""
    parent = sig_path.parent
    fd: int | None = None
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{sig_path.name}.", suffix=".tmp", dir=str(parent)
        )
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(sig_bytes)
        try:
            os.chmod(tmp_path, 0o644)
        except OSError:
            pass
        os.replace(tmp_path, sig_path)
        tmp_path = None
    except OSError as exc:
        raise SignatureError(f"cannot write index signature {sig_path}: {exc}") from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def sign_index_file(
    index_path: Path, private_key_path: Path, sig_path: Path | None = None
) -> Path:
    """Sign the exact bytes of *index_path* into a detached signature file.

    Returns the absolute signature path.  ``sig_path`` defaults to
    ``<index>.sig``.  Raises ``CryptoUnavailable`` when ``cryptography`` is
    missing and ``SignatureError`` for an invalid key or any read/write error.
    """
    target = sig_path if sig_path is not None else default_index_sig_path(index_path)
    try:
        data = index_path.read_bytes()
    except OSError as exc:
        raise SignatureError(f"cannot read index {index_path} for signing: {exc}") from exc
    sig_bytes = sign_index_bytes(data, private_key_path)
    _write_index_signature_file(target, sig_bytes)
    return target


# --------------------------------------------------------------------------- argument validation


def validate_mod_id(raw: object) -> str:
    """Validate a mod id used as an index lookup key and directory name."""
    text = "" if raw is None else str(raw)
    if not text:
        raise FatalError("invalid mod id: empty (expected [A-Za-z0-9._-]{1,48})")
    if len(text) > _ID_MAX:
        raise FatalError(
            f"invalid mod id {text!r}: longer than {_ID_MAX} characters (expected [A-Za-z0-9._-]{{1,{_ID_MAX}}})"
        )
    if ".." in text or not _ID_RE.fullmatch(text):
        raise FatalError(
            f"invalid mod id {text!r}: only [A-Za-z0-9._-] allowed, max {_ID_MAX} chars, no path separators or '..'"
        )
    if text in (".", ".."):
        raise FatalError(f"invalid mod id {text!r}: '.' and '..' are not mod ids")
    if _is_reserved_windows_name(text):
        raise FatalError(f"unsafe mod id {text!r}: reserved Windows device name")
    return text


def _safe_archive_name(raw: object) -> str:
    """Validate an index entry's ``file`` as a plain archive name in the index dir."""
    if not isinstance(raw, str) or not raw:
        raise EntryError("index entry has no archive file name")
    if raw != raw.strip():
        raise EntryError(f"unsafe archive file name {raw!r}: leading/trailing whitespace")
    if raw in (".", "..") or ".." in raw:
        raise EntryError(f"unsafe archive file name {raw!r}: '..' is not allowed")
    if "/" in raw or "\\" in raw:
        raise EntryError(
            f"unsafe archive file name {raw!r}: path separators are not allowed (the archive must sit next to index.json)"
        )
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise EntryError(f"unsafe archive file name {raw!r}: control characters are not allowed")
    if any(ch in _WINDOWS_BAD_CHARS for ch in raw):
        raise EntryError(f"unsafe archive file name {raw!r}: characters not portable to Windows")
    if len(raw) > _MAX_FILE_NAME:
        raise EntryError(f"unsafe archive file name: longer than {_MAX_FILE_NAME} characters")
    if _is_reserved_windows_name(raw):
        raise EntryError(f"unsafe archive file name {raw!r}: reserved Windows device name")
    return raw


def _key_pair(args: Any) -> tuple[Path | None, Path | None]:
    """Validate ``--key`` (HMAC) / ``--pub`` (Ed25519) options."""
    raw_key = getattr(args, "key", None)
    raw_pub = getattr(args, "pub", None)
    key = _resolve_path(raw_key, "--key") if raw_key is not None else None
    pub = _resolve_path(raw_pub, "--pub") if raw_pub is not None else None
    if key is not None and pub is not None:
        raise FatalError("--key and --pub are mutually exclusive: pass one, or neither")
    if key is not None and not key.is_file():
        raise FatalError(f"HMAC key file not found: {key}")
    if pub is not None and not pub.is_file():
        raise FatalError(f"public key not found: {pub}")
    return key, pub


def _key_args(key: Path | None, pub: Path | None) -> list[str]:
    if key is not None:
        return ["--key", str(key)]
    if pub is not None:
        return ["--ed25519-pub", str(pub)]
    return []


# --------------------------------------------------------------------------- rmtool index


class _IndexState:
    def __init__(self) -> None:
        self.dir: str | None = None
        self.out: str | None = None
        self.entries: list[dict[str, Any]] = []
        self.skipped = 0
        self.signature: dict[str, Any] | None = None
        self.returncode = 2
        self.stdout = ""
        self.stderr = ""
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.ok = False

    def payload(self) -> dict[str, Any]:
        return {
            "tool": TOOL_VERSION,
            "command": "index",
            "ok": self.ok,
            "returncode": self.returncode,
            "dir": self.dir,
            "out": self.out,
            "entries": self.entries,
            "count": len(self.entries),
            "skipped": self.skipped,
            "signature": self.signature,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def format_index_text(payload: dict[str, Any]) -> str:
    """Human summary for ``rmtool index``."""
    lines: list[str] = []
    lines.append(f"index: {payload.get('dir') or '?'}")
    lines.append(f"  out: {payload.get('out') or '?'}")
    index_signature = payload.get("signature")
    if isinstance(index_signature, dict):
        lines.append(
            f"  signature: {index_signature.get('path') or '?'} "
            f"({index_signature.get('alg') or INDEX_SIGNATURE_ALG}, signed)"
        )
    else:
        lines.append("  signature: none")
    entries = payload.get("entries") if isinstance(payload.get("entries"), list) else []
    lines.append(f"  archives: {payload.get('count', len(entries))}")
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        signature = entry.get("signature") or ("none" if not entry.get("signed") else "?")
        lines.append(
            "    - {id} {version} ({kind}, api {api}, game {game}) {file} "
            "[signed: {sig}]".format(
                id=entry.get("id") or "?",
                version=entry.get("version") or "?",
                kind=entry.get("kind") or "?",
                api=entry.get("api") or "?",
                game=entry.get("game") or "?",
                file=entry.get("file") or "?",
                sig=signature,
            )
        )
    if payload.get("skipped"):
        lines.append(f"  skipped: {payload['skipped']} invalid archive(s)")
    lines.append(f"  upstream returncode: {payload.get('returncode')}")
    if payload.get("errors"):
        lines.append("errors:")
        for message in payload["errors"]:
            lines.append(f"  - {message}")
    if payload.get("warnings"):
        lines.append("warnings:")
        for message in payload["warnings"]:
            lines.append(f"  - {message}")
    if payload.get("ok"):
        lines.append(
            f"index: OK ({payload.get('count', 0)} mod(s) -> {payload.get('out')})"
        )
    else:
        lines.append(f"index: FAILED ({len(payload.get('errors', []))} error(s))")
    return "\n".join(lines)


def _emit_index(state: _IndexState, as_json: bool) -> int:
    payload = state.payload()
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_index_text(payload))
    return 0 if payload["ok"] else 1


def _emit_index_fatal(state: _IndexState, message: str, as_json: bool) -> int:
    if message not in state.errors:
        state.errors.append(message)
    state.ok = False
    _print_error(message)
    if as_json:
        print(json.dumps(state.payload(), ensure_ascii=False, indent=2))
    return 2


def _prefill_index_paths(args: Any, state: _IndexState) -> None:
    """Best-effort absolute paths for error payloads (never raises)."""
    raw_dir = getattr(args, "dir", None)
    dir_text = "" if raw_dir is None else str(raw_dir).strip()
    if dir_text:
        try:
            state.dir = str(_resolve_path(dir_text, "DIR"))
        except FatalError:
            state.dir = None
    raw_out = getattr(args, "out", None)
    out_text = "" if raw_out is None else str(raw_out).strip()
    if out_text:
        try:
            state.out = str(_resolve_path(out_text, "--out"))
        except FatalError:
            state.out = None
    elif raw_out is None and state.dir is not None:
        state.out = str(Path(state.dir) / "index.json")


def _validate_sign_args(args: Any) -> Path | None:
    """Validate ``--sign-key`` / ``--sig-out`` before touching the filesystem."""
    raw_key = getattr(args, "sign_key", None)
    raw_sig_out = getattr(args, "sig_out", None)
    if raw_sig_out is not None and not str(raw_sig_out).strip():
        raise FatalError("--sig-out must name a file")
    if raw_key is None:
        if raw_sig_out is not None:
            raise FatalError("--sig-out requires --sign-key")
        return None
    sign_key = _resolve_path(raw_key, "--sign-key")
    if not sign_key.is_file():
        raise FatalError(f"signing key not found: {sign_key}")
    try:
        _load_signing_key(sign_key)
    except CryptoUnavailable as exc:
        raise FatalError(str(exc)) from exc
    except SignatureError as exc:
        raise FatalError(str(exc)) from exc
    return sign_key


def _discard_stale_signature(path: Path | None, state: _IndexState) -> None:
    """Remove a signature that no longer matches the index; report the outcome."""
    if path is None or not os.path.lexists(path):
        return
    if path.is_dir() and not path.is_symlink():
        state.warnings.append(f"stale signature path is a directory; not removed: {path}")
        return
    try:
        path.unlink()
    except OSError as exc:
        state.warnings.append(f"cannot remove stale signature {path}: {exc}")
    else:
        state.warnings.append(f"removed stale signature: {path}")


def _prepare_index_run(
    args: Any, state: _IndexState, force: bool, sign_key: Path | None
) -> Path | None:
    raw_dir = getattr(args, "dir", None)
    dir_text = "" if raw_dir is None else str(raw_dir).strip()
    if not dir_text:
        raise FatalError("DIR is required")
    dir_path = _resolve_path(dir_text, "DIR")
    state.dir = str(dir_path)
    if not os.path.lexists(dir_path):
        raise FatalError(f"directory not found: {dir_path}")
    if not dir_path.is_dir():
        raise FatalError(f"not a directory: {dir_path}")

    raw_out = getattr(args, "out", None)
    if raw_out is None:
        out_path = dir_path / "index.json"
    else:
        out_text = str(raw_out).strip()
        if not out_text:
            raise FatalError("--out must name a file")
        out_path = _resolve_path(out_text, "--out")
    state.out = str(out_path)

    if out_path.is_symlink():
        raise FatalError(f"--out is a symbolic link (refusing to overwrite through it): {out_path}")
    if os.path.lexists(out_path):
        if out_path.is_dir():
            raise FatalError(f"--out is a directory: {out_path}")
        if not force:
            raise FatalError(f"output already exists: {out_path} (pass --force to overwrite)")

    sig_path: Path | None = None
    if sign_key is not None:
        raw_sig_out = getattr(args, "sig_out", None)
        if raw_sig_out is None:
            sig_path = default_index_sig_path(out_path)
        else:
            sig_path = _resolve_path(raw_sig_out, "--sig-out")
        if sig_path == out_path:
            raise FatalError("--sig-out must differ from --out")
        if sig_path.is_symlink():
            raise FatalError(
                f"--sig-out is a symbolic link (refusing to write through it): {sig_path}"
            )
        if os.path.lexists(sig_path):
            if sig_path.is_dir():
                raise FatalError(f"--sig-out is a directory: {sig_path}")
            if not force:
                raise FatalError(
                    f"signature already exists: {sig_path} (pass --force to overwrite)"
                )

    sig_parent = sig_path.parent if sig_path is not None else None
    parent = out_path.parent
    if parent.exists() and not parent.is_dir():
        raise FatalError(f"output directory is not a directory: {parent}")
    if sig_parent is not None and sig_parent.exists() and not sig_parent.is_dir():
        raise FatalError(f"signature directory is not a directory: {sig_parent}")
    if parent != dir_path and not parent.exists():
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise FatalError(f"cannot create output directory {parent}: {exc}") from exc
    if sig_parent is not None and not sig_parent.exists():
        try:
            sig_parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise FatalError(f"cannot create signature directory {sig_parent}: {exc}") from exc
    return sig_path


def run_index(args: Any, relink_resolver: Callable[[Any], RelinkRepo]) -> int:
    """Execute ``rmtool index``; returns the process exit code (0/1/2)."""
    as_json = bool(getattr(args, "json", False))
    force = bool(getattr(args, "force", False))
    state = _IndexState()
    _prefill_index_paths(args, state)

    try:
        key, pub = _key_pair(args)
        sign_key = _validate_sign_args(args)
        sig_path = _prepare_index_run(args, state, force, sign_key)
    except FatalError as exc:
        return _emit_index_fatal(state, str(exc), as_json)

    try:
        repo = relink_resolver(args)
    except RelinkError as exc:
        return _emit_index_fatal(state, str(exc), as_json)

    argv = ["index", str(state.dir), "-o", str(state.out)]
    argv += _key_args(key, pub)
    try:
        proc = repo.run_tool("pack", argv, capture=True)
    except (RelinkError, OSError) as exc:
        return _emit_index_fatal(state, f"index failed to run: {exc}", as_json)

    state.stdout = proc.stdout or ""
    state.stderr = proc.stderr or ""
    state.returncode = proc.returncode

    if proc.returncode not in (0, 1):
        if sign_key is not None:
            state.warnings.append(
                f"index signature not written: upstream index failed (exit {proc.returncode})"
            )
            _discard_stale_signature(sig_path, state)
        detail = _detail(proc)
        message = f"index failed (exit {proc.returncode})"
        if detail:
            message += f": {detail}"
        return _emit_index_fatal(state, message, as_json)

    out_path = Path(str(state.out))
    entries: list[dict[str, Any]] = []
    parse_errors: list[str] = []
    if not out_path.is_file():
        parse_errors.append(f"index output is missing: {out_path}")
    else:
        mods, doc_errors = read_index_document(out_path)
        if doc_errors:
            parse_errors.append(f"invalid index output {out_path}: {'; '.join(doc_errors)}")
        else:
            entries = [normalize_index_entry(item) for item in mods]
    state.entries = entries
    state.skipped = skipped_count(state.stdout)

    if parse_errors:
        state.errors.extend(parse_errors)
    if proc.returncode == 1:
        if state.skipped:
            state.errors.append(
                f"upstream skipped {state.skipped} invalid archive(s) while indexing {state.dir}"
            )
        else:
            state.errors.append(f"upstream index reported failure (exit 1) for {state.dir}")
        for line in _output_lines(state.stderr, limit=20):
            cleaned = re.sub(r"^index:\s*", "", line)
            message = f"index: {cleaned}"
            if message not in state.errors:
                state.errors.append(message)
    state.ok = proc.returncode == 0 and not parse_errors

    if sign_key is not None and sig_path is not None:
        if state.ok:
            try:
                sign_index_file(out_path, sign_key, sig_path)
            except CryptoUnavailable as exc:
                _discard_stale_signature(sig_path, state)
                return _emit_index_fatal(state, f"failed to sign index: {exc}", as_json)
            except (SignatureError, OSError) as exc:
                _discard_stale_signature(sig_path, state)
                return _emit_index_fatal(state, f"failed to sign index: {exc}", as_json)
            state.signature = {
                "path": str(sig_path),
                "alg": INDEX_SIGNATURE_ALG,
                "signed": True,
            }
        else:
            if parse_errors:
                reason = "index output is invalid"
            elif proc.returncode != 0:
                reason = f"upstream index failed (exit {proc.returncode})"
            else:
                reason = "index build did not succeed"
            state.warnings.append(f"index signature not written: {reason}")
            _discard_stale_signature(sig_path, state)
    elif force and proc.returncode in (0, 1):
        _discard_stale_signature(default_index_sig_path(out_path), state)
    elif proc.returncode in (0, 1):
        stale = default_index_sig_path(out_path)
        if os.path.lexists(stale):
            state.warnings.append(
                f"stale signature file exists: {stale} "
                "(pass --force to remove it; the new index is unsigned)"
            )
    return _emit_index(state, as_json)


# --------------------------------------------------------------------------- rmtool install


class _InstallState:
    def __init__(self, *, mode: str, mod_id: str) -> None:
        self.mode = mode
        self.mod_id = mod_id
        self.index: str | None = None
        self.index_dir: str | None = None
        self.index_signature: dict[str, Any] | None = None
        self.dest: str | None = None
        self.target: str | None = None
        self.already_exists = False
        self.archive: dict[str, Any] | None = None
        self.installed = False
        self.verified = False
        self.check: dict[str, Any] | None = None
        self.stdout = ""
        self.stderr = ""
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.ok = False

    def payload(self) -> dict[str, Any]:
        return {
            "tool": TOOL_VERSION,
            "command": "install",
            "ok": self.ok,
            "mode": self.mode,
            "index": self.index,
            "index_dir": self.index_dir,
            "index_signature": self.index_signature,
            "mod_id": self.mod_id,
            "dest": self.dest,
            "target": self.target,
            "already_exists": self.already_exists,
            "archive": self.archive,
            "installed": self.installed,
            "verified": self.verified,
            "check": self.check,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def _install_next_steps(payload: dict[str, Any]) -> list[str]:
    mod_id = payload.get("mod_id") or "<id>"
    dest = payload.get("dest") or DEFAULT_DEST
    target = payload.get("target") or f"{dest}/{mod_id}"
    steps: list[str] = []
    if payload.get("mode") == "dry-run":
        steps.append(f"Re-run without --dry-run to install the archive into {target}.")
    steps.append(
        "Runtime Mods are drop-in: start/restart the game and "
        f"'{mod_id}' loads from {dest} automatically. enabled.txt is optional: add "
        f"'# off: {mod_id}' to {dest}/enabled.txt to disable it, or list '{mod_id}' to set its load order."
    )
    steps.append(
        "Open the F1 mod menu / conflict page and review log.txt for load status; "
        f"delete the target folder to uninstall."
    )
    return steps


def format_install_text(payload: dict[str, Any]) -> str:
    """Human summary for ``rmtool install`` (including enabled.txt next steps)."""
    mod_id = payload.get("mod_id") or "?"
    if payload.get("mode") == "dry-run":
        header = f"install: {mod_id} (dry-run; no files written)"
    else:
        header = f"install: {mod_id}"
    lines: list[str] = [header]
    lines.append(f"  index: {payload.get('index') or '?'}")
    index_signature = payload.get("index_signature")
    if isinstance(index_signature, dict):
        lines.append(
            f"  index signature: {index_signature.get('path') or '?'} "
            f"({index_signature.get('alg') or INDEX_SIGNATURE_ALG}, verified)"
        )
    archive = payload.get("archive")
    if isinstance(archive, dict):
        bits = [f"sha256 {archive.get('sha256') or '?'}"]
        if archive.get("size") is not None:
            bits.append(f"{archive['size']} bytes")
        if archive.get("signed"):
            bits.append(f"signed {archive.get('signature') or '?'}")
        else:
            bits.append("unsigned")
        bits.append("verified" if archive.get("verified") else "not verified")
        lines.append(f"  archive: {archive.get('file') or '?'} ({', '.join(bits)})")
    else:
        lines.append("  archive: none")
    target = payload.get("target") or "?"
    target_state = "already exists" if payload.get("already_exists") else "new"
    lines.append(f"  target: {target} ({target_state})")
    if payload.get("mode") == "dry-run":
        lines.append("  installed: no (dry-run)")
    else:
        lines.append(f"  installed: {'yes' if payload.get('installed') else 'no'}")
    check = payload.get("check")
    if isinstance(check, dict):
        rc = check.get("returncode")
        errors = check.get("errors") if isinstance(check.get("errors"), list) else []
        warnings = check.get("warnings") if isinstance(check.get("warnings"), list) else []
        lines.append(
            f"  check: {'OK' if check.get('ok') else 'FAIL'} (exit {rc}; "
            f"{len(errors)} error(s), {len(warnings)} warning(s))"
        )
    elif payload.get("mode") == "install":
        lines.append("  check: not run")
    if payload.get("errors"):
        lines.append("errors:")
        for message in payload["errors"]:
            lines.append(f"  - {message}")
    if payload.get("warnings"):
        lines.append("warnings:")
        for message in payload["warnings"]:
            lines.append(f"  - {message}")
    if payload.get("ok"):
        lines.append("Next steps:")
        for position, step in enumerate(_install_next_steps(payload), start=1):
            lines.append(f"  {position}. {step}")
        if payload.get("mode") == "dry-run":
            lines.append("install: OK (dry-run; nothing written)")
        else:
            lines.append(f"install: OK (installed {target})")
    else:
        count = len(payload.get("errors") or [])
        lines.append(f"install: FAILED ({count} error(s))")
    return "\n".join(lines)


def _emit_install(state: _InstallState, as_json: bool) -> int:
    payload = state.payload()
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_install_text(payload))
    return 0 if payload["ok"] else 1


def _emit_install_fatal(state: _InstallState, message: str, as_json: bool) -> int:
    if message not in state.errors:
        state.errors.append(message)
    state.ok = False
    _print_error(message)
    if as_json:
        print(json.dumps(state.payload(), ensure_ascii=False, indent=2))
    return 2


def _prefill_install_paths(args: Any, state: _InstallState) -> None:
    """Best-effort absolute paths for error payloads (never raises)."""
    raw_index = getattr(args, "index", None)
    index_text = "" if raw_index is None else str(raw_index).strip()
    if index_text:
        try:
            index_path = _resolve_path(index_text, "INDEX")
            state.index = str(index_path)
            state.index_dir = str(index_path.parent)
        except FatalError:
            pass
    raw_dest = getattr(args, "dest", None)
    dest_text = DEFAULT_DEST if raw_dest is None else str(raw_dest).strip()
    if dest_text:
        try:
            dest = _resolve_path(dest_text, "--dest")
            state.dest = str(dest)
            if state.mod_id and not (os.path.lexists(dest) and not dest.is_dir()):
                target = dest / state.mod_id
                # Only report a target for an id that could be a directory name;
                # an unsafe id never reaches the filesystem.
                if ".." not in state.mod_id and "/" not in state.mod_id and "\\" not in state.mod_id:
                    state.target = str(target)
                    state.already_exists = os.path.lexists(target)
        except FatalError:
            pass


def _apply_signature(state: _InstallState, text: str) -> None:
    """Refine ``archive.signed`` / ``archive.signature`` from upstream output."""
    note: str | None = None
    for line in (text or "").splitlines():
        match = _SIGNATURE_RE.match(line.strip())
        if match:
            note = match.group(1).strip()
    if not note or not isinstance(state.archive, dict):
        return
    lowered = note.lower()
    if lowered.startswith("ed25519"):
        state.archive["signed"] = True
        state.archive["signature"] = "ed25519"
    elif lowered.startswith("hmac"):
        state.archive["signed"] = True
        state.archive["signature"] = "hmac-sha256"


def _signature_warning(state: _InstallState, key: Path | None, pub: Path | None) -> None:
    """Warn when a signed archive was processed without a key to check the signature."""
    if not isinstance(state.archive, dict) or not state.archive.get("signed"):
        return
    if key is not None or pub is not None:
        return
    alg = state.archive.get("signature") or "signature"
    flag = "--pub PUBLIC.pem" if alg == "ed25519" else "--key HMAC_KEY_FILE"
    message = (
        f"signature not independently verified: archive is signed ({alg}) but neither --pub nor --key "
        f"was given (pass {flag} to verify the signature)"
    )
    if message not in state.warnings:
        state.warnings.append(message)


def _archive_base(entry: dict[str, Any]) -> dict[str, Any]:
    raw_file = entry.get("file")
    raw_sha = entry.get("sha256")
    raw_size = entry.get("size")
    signed = bool(entry.get("signed"))
    raw_signature = entry.get("signature")
    signature: str | None
    if isinstance(raw_signature, str) and raw_signature:
        signature = raw_signature
    else:
        signature = "none" if not signed else None
    return {
        "file": raw_file if isinstance(raw_file, str) else None,
        "sha256": raw_sha if isinstance(raw_sha, str) else None,
        "size": raw_size if isinstance(raw_size, int) and not isinstance(raw_size, bool) else None,
        "signed": signed,
        "signature": signature,
        "verified": False,
    }


def _resolve_archive(index_path: Path, entry: dict[str, Any]) -> tuple[Path, str]:
    """Resolve the archive named by an index entry; reject traversal/unsafe names."""
    name = _safe_archive_name(entry.get("file"))
    archive_path = index_path.parent / name
    try:
        resolved = archive_path.resolve()
    except (OSError, RuntimeError) as exc:
        raise EntryError(f"cannot resolve archive {name!r}: {exc}") from exc
    if resolved.parent != index_path.parent:
        raise EntryError(
            f"unsafe archive path for {name!r}: resolves outside the index directory ({resolved})"
        )
    if not os.path.lexists(resolved):
        raise EntryError(f"archive not found: {resolved}")
    if not resolved.is_file():
        raise EntryError(f"archive is not a regular file: {resolved}")
    return resolved, name


def _build_check(proc: Any) -> dict[str, Any]:
    """Build the ``check`` sub-report from an upstream ``rmod_check.py`` run."""
    parsed = parse_check_json(proc.stdout or "")
    errors: list[str] = []
    warnings: list[str] = []
    if parsed:
        first = parsed[0]
        raw_errors = first.get("errors", [])
        raw_warnings = first.get("warnings", [])
        if isinstance(raw_errors, list):
            errors = [str(item) for item in raw_errors]
        if isinstance(raw_warnings, list):
            warnings = [str(item) for item in raw_warnings]
    ok = proc.returncode == 0
    if not ok and not errors:
        detail = _tail_lines(proc, limit=8)
        errors = detail or [f"rmod_check failed with exit code {proc.returncode}"]
    return {
        "ok": ok,
        "returncode": proc.returncode,
        "errors": errors,
        "warnings": warnings,
        "stdout": proc.stdout or "",
        "stderr": proc.stderr or "",
    }


def run_install(args: Any, relink_resolver: Callable[[Any], RelinkRepo]) -> int:
    """Execute ``rmtool install``; returns the process exit code (0/1/2)."""
    as_json = bool(getattr(args, "json", False))
    dry_run = bool(getattr(args, "dry_run", False))
    force = bool(getattr(args, "force", False))
    mode = "dry-run" if dry_run else "install"
    raw_id = getattr(args, "mod_id", None)
    state = _InstallState(mode=mode, mod_id="" if raw_id is None else str(raw_id))
    _prefill_install_paths(args, state)

    # ---- pre-flight: options, mod id, destination, index document
    try:
        key, pub = _key_pair(args)
        raw_index_sig = getattr(args, "index_sig", None)
        index_sig: Path | None = None
        if raw_index_sig is not None:
            if pub is None:
                raise FatalError(
                    "--index-sig requires --pub PUBLIC.pem: provide the Ed25519 public key "
                    "used to verify the index signature"
                )
            index_sig = _resolve_path(raw_index_sig, "--index-sig")
        mod_id = validate_mod_id(raw_id)
        state.mod_id = mod_id

        raw_dest = getattr(args, "dest", None)
        dest_text = DEFAULT_DEST if raw_dest is None else str(raw_dest).strip()
        if not dest_text:
            raise FatalError("--dest must name a directory")
        dest = _resolve_path(dest_text, "--dest")
        state.dest = str(dest)
        if os.path.lexists(dest) and not dest.is_dir():
            raise FatalError(f"destination is not a directory: {dest}")
        target = dest / mod_id
        state.target = str(target)
        state.already_exists = os.path.lexists(target)

        raw_index = getattr(args, "index", None)
        index_text = "" if raw_index is None else str(raw_index).strip()
        if not index_text:
            raise FatalError("INDEX is required")
        index_path = _resolve_path(index_text, "INDEX")
        state.index = str(index_path)
        state.index_dir = str(index_path.parent)
        if not os.path.lexists(index_path):
            raise FatalError(f"index not found: {index_path}")
        if not index_path.is_file():
            raise FatalError(f"index is not a file: {index_path}")
        if index_sig is not None:
            # Verify the detached signature over the exact index bytes BEFORE
            # parsing the index or touching any archive/upstream tool/destination.
            try:
                index_bytes = index_path.read_bytes()
            except OSError as exc:
                raise FatalError(f"invalid index {index_path}: cannot read: {exc}") from exc
            try:
                loaded = _load_ed25519()
            except CryptoUnavailable as exc:
                raise FatalError(str(exc)) from exc
            try:
                sig_bytes = index_sig.read_bytes()
            except FileNotFoundError:
                state.errors.append(f"index signature not found: {index_sig}")
                return _emit_install(state, as_json)
            except OSError as exc:
                state.errors.append(f"index signature: cannot read file {index_sig}: {exc}")
                return _emit_install(state, as_json)
            try:
                _verify_index_signature_loaded(index_bytes, sig_bytes, pub, loaded)
            except SignatureError as exc:
                state.errors.append(str(exc))
                return _emit_install(state, as_json)
            state.index_signature = {
                "path": str(index_sig),
                "alg": INDEX_SIGNATURE_ALG,
                "verified": True,
            }
            mods, index_errors = parse_index_document(index_bytes)
        else:
            mods, index_errors = read_index_document(index_path)
        if index_errors:
            raise FatalError(f"invalid index {index_path}: {'; '.join(index_errors)}")
    except FatalError as exc:
        return _emit_install_fatal(state, str(exc), as_json)

    # ---- locate the requested mod in the index
    entry = next((item for item in mods if item.get("id") == mod_id), None)
    if entry is None:
        state.errors.append(f"mod '{mod_id}' is not in index {index_path}")
        return _emit_install(state, as_json)

    state.archive = _archive_base(entry)

    # ---- resolve + hash the archive before touching any tool
    try:
        archive_path, _name = _resolve_archive(index_path, entry)
    except EntryError as exc:
        state.errors.append(str(exc))
        return _emit_install(state, as_json)

    try:
        actual_sha, actual_size = _sha256_file(archive_path)
    except OSError as exc:
        state.errors.append(f"cannot read archive {archive_path}: {exc}")
        return _emit_install(state, as_json)
    state.archive["sha256"] = actual_sha
    state.archive["size"] = actual_size

    expected_raw = entry.get("sha256")
    expected = expected_raw.strip() if isinstance(expected_raw, str) else ""
    if not _SHA256_RE.fullmatch(expected):
        state.errors.append(
            f"index entry for '{mod_id}' has no valid sha256; refusing to install an unverified archive"
        )
        return _emit_install(state, as_json)
    expected = expected.lower()
    if actual_sha != expected:
        state.errors.append(
            f"sha256 mismatch for {archive_path.name}: index says {expected}, archive is {actual_sha}"
        )
        return _emit_install(state, as_json)

    # ---- refuse an existing target before invoking any tool (install mode)
    if not dry_run:
        if state.already_exists and not force:
            state.errors.append(
                f"target already exists: {state.target} (pass --force to overwrite)"
            )
            return _emit_install(state, as_json)
        if state.already_exists and not Path(str(state.target)).is_dir():
            state.errors.append(
                f"target exists and is not a directory: {state.target} "
                "(remove it manually or choose another --dest)"
            )
            return _emit_install(state, as_json)

    # ---- resolve the Relink checkout and run the upstream tool
    try:
        repo = relink_resolver(args)
    except RelinkError as exc:
        return _emit_install_fatal(state, str(exc), as_json)

    if dry_run:
        verify_argv = ["verify", str(archive_path)] + _key_args(key, pub)
        try:
            verify_proc = repo.run_tool("pack", verify_argv, capture=True)
        except (RelinkError, OSError) as exc:
            return _emit_install_fatal(state, f"verify failed to run: {exc}", as_json)

        state.stdout = verify_proc.stdout or ""
        state.stderr = verify_proc.stderr or ""
        _apply_signature(state, state.stdout)

        if verify_proc.returncode == 0:
            state.verified = True
            state.archive["verified"] = True
            if state.already_exists and not force:
                state.errors.append(
                    f"target already exists: {state.target} (pass --force to overwrite)"
                )
                return _emit_install(state, as_json)
            if state.already_exists and not Path(str(state.target)).is_dir():
                state.errors.append(
                    f"target exists and is not a directory: {state.target} "
                    "(remove it manually or choose another --dest)"
                )
                return _emit_install(state, as_json)
            _signature_warning(state, key, pub)
            state.ok = True
            return _emit_install(state, as_json)
        if verify_proc.returncode == 1:
            state.errors.extend(_upstream_errors(verify_proc, "verify"))
            return _emit_install(state, as_json)
        detail = _detail(verify_proc)
        message = f"verify failed (exit {verify_proc.returncode})"
        if detail:
            message += f": {detail}"
        return _emit_install_fatal(state, message, as_json)

    # ---- install mode: upstream install verifies the archive internally
    install_argv = ["install", str(index_path), mod_id, "--dest", str(state.dest)]
    if force:
        install_argv.append("--force")
    install_argv += _key_args(key, pub)
    try:
        install_proc = repo.run_tool("pack", install_argv, capture=True)
    except (RelinkError, OSError) as exc:
        return _emit_install_fatal(state, f"install failed to run: {exc}", as_json)

    state.stdout = install_proc.stdout or ""
    state.stderr = install_proc.stderr or ""
    _apply_signature(state, state.stdout)

    if install_proc.returncode == 0:
        target_path = Path(str(state.target))
        state.installed = target_path.is_dir()
        if not state.installed:
            state.errors.append(
                f"upstream install reported success but the target was not created: {target_path}"
            )
            return _emit_install(state, as_json)
        state.verified = True
        state.archive["verified"] = True

        # Evaluate the installed target with the upstream checker: a copy that
        # rmod_check rejects is not a successful distribution install.
        try:
            check_proc = repo.run_tool("check", [str(target_path)], capture=True)
        except (RelinkError, OSError) as exc:
            message = f"check failed to run: {exc}"
            state.check = {
                "ok": False,
                "returncode": None,
                "errors": [message],
                "warnings": [],
                "stdout": "",
                "stderr": "",
            }
            state.errors.append(f"check: {message}")
            return _emit_install(state, as_json)

        check = _build_check(check_proc)
        state.check = check
        if not check["ok"]:
            if check["errors"]:
                state.errors.extend(f"check: {message}" for message in check["errors"])
            else:
                state.errors.append(
                    f"check: rmod_check failed with exit code {check['returncode']}"
                )
            return _emit_install(state, as_json)
        for message in check["warnings"]:
            state.warnings.append(f"check: {message}")
        _signature_warning(state, key, pub)
        state.ok = True
        return _emit_install(state, as_json)

    if install_proc.returncode == 1:
        errors = _upstream_errors(install_proc, "install")
        combined = "\n".join([state.stdout, state.stderr, *errors]).lower()
        if "already exists" in combined:
            state.already_exists = True
        state.errors.extend(errors)
        return _emit_install(state, as_json)

    detail = _detail(install_proc)
    message = f"install failed (exit {install_proc.returncode})"
    if detail:
        message += f": {detail}"
    return _emit_install_fatal(state, message, as_json)


# --------------------------------------------------------------------------- index-verify (read-only)


class _IndexVerifyState:
    """Mutable report state for ``rmtool index-verify``."""

    def __init__(self) -> None:
        self.index: dict[str, Any] | None = None
        self.signature: dict[str, Any] | None = None
        self.public_key: str | None = None
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.ok = False

    def payload(self) -> dict[str, Any]:
        return {
            "tool": TOOL_VERSION,
            "command": "index-verify",
            "tool_version": __version__,
            "ok": self.ok,
            "mode": "index-verify",
            "index": self.index,
            "signature": self.signature,
            "public_key": self.public_key,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def _format_index_verify_text(payload: dict[str, Any]) -> str:
    """Human summary for ``rmtool index-verify``."""
    lines: list[str] = []
    index = payload.get("index") if isinstance(payload.get("index"), dict) else {}
    signature = payload.get("signature") if isinstance(payload.get("signature"), dict) else {}
    lines.append(f"index-verify: {index.get('path') or '?'}")
    if index.get("sha256"):
        lines.append(f"  sha256: {index.get('sha256')} ({index.get('size')} bytes, {index.get('count')} mod(s))")
    lines.append(
        f"  signature: {signature.get('path') or '?'} ({signature.get('algorithm') or INDEX_SIGNATURE_ALG})"
    )
    lines.append(f"  public key: {payload.get('public_key') or '?'}")
    for message in payload.get("warnings", []):
        if not lines or lines[-1] != "warnings:":
            lines.append("warnings:")
        lines.append(f"  - {message}")
    if payload.get("errors"):
        lines.append("errors:")
        for message in payload["errors"]:
            lines.append(f"  - {message}")
    if payload.get("ok"):
        lines.append("index-verify: OK (ed25519 signature verified over the exact index bytes)")
    else:
        lines.append(f"index-verify: FAILED ({len(payload.get('errors', []))} error(s))")
    return "\n".join(lines)


def _emit_index_verify(state: _IndexVerifyState, as_json: bool) -> int:
    payload = state.payload()
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_format_index_verify_text(payload))
    return 0 if payload["ok"] else 1


def run_index_verify(args: Any) -> int:
    """Execute ``rmtool index-verify``; returns 0 valid, 1 verification failure, 2 fatal.

    Read-only: verifies a detached Ed25519 signature (``ed25519:<base64>``) over
    the exact ``index.json`` bytes with ``--pub`` and checks the index document's
    basic structure.  Needs no Relink checkout, never writes files and never
    authenticates archives or mod contents.
    """
    as_json = bool(getattr(args, "json", False))
    state = _IndexVerifyState()
    state.warnings.append(
        "index-verify only checks the detached Ed25519 signature over the exact index bytes and "
        "the index structure; it does not verify archive signatures, SHA-256 entries or mod contents"
    )
    try:
        raw_index = getattr(args, "index", None)
        index_text = "" if raw_index is None else str(raw_index).strip()
        if not index_text:
            raise FatalError("INDEX is required")
        index_path = _resolve_path(index_text, "INDEX")
        state.index = {"path": str(index_path), "sha256": None, "size": None, "count": 0}
        if not os.path.lexists(index_path):
            raise FatalError(f"index not found: {index_path}")
        if not index_path.is_file():
            raise FatalError(f"index is not a file: {index_path}")

        raw_pub = getattr(args, "pub", None)
        pub_text = "" if raw_pub is None else str(raw_pub).strip()
        if not pub_text:
            raise FatalError("--pub PUBLIC.pem is required to verify an index signature")
        pub = _resolve_path(pub_text, "--pub")
        state.public_key = str(pub)

        raw_sig = getattr(args, "sig", None)
        if raw_sig is None or not str(raw_sig).strip():
            sig = default_index_sig_path(index_path)
        else:
            sig = _resolve_path(str(raw_sig), "--sig")
        state.signature = {"path": str(sig), "algorithm": INDEX_SIGNATURE_ALG, "verified": False}

        try:
            index_bytes = index_path.read_bytes()
        except OSError as exc:
            raise FatalError(f"cannot read index {index_path}: {exc}") from exc
        state.index["sha256"] = hashlib.sha256(index_bytes).hexdigest()
        state.index["size"] = len(index_bytes)

        mods, index_errors = parse_index_document(index_bytes)
        state.index["count"] = len(mods)
        if index_errors:
            state.errors.append(f"invalid index {index_path}: {'; '.join(index_errors)}")
            return _emit_index_verify(state, as_json)

        try:
            loaded = _load_ed25519()
        except CryptoUnavailable as exc:
            raise FatalError(str(exc)) from exc

        try:
            sig_bytes = sig.read_bytes()
        except FileNotFoundError:
            state.errors.append(f"index signature not found: {sig}")
            return _emit_index_verify(state, as_json)
        except OSError as exc:
            state.errors.append(f"index signature: cannot read file {sig}: {exc}")
            return _emit_index_verify(state, as_json)

        try:
            _verify_index_signature_loaded(index_bytes, sig_bytes, pub, loaded)
        except SignatureError as exc:
            state.errors.append(str(exc))
            return _emit_index_verify(state, as_json)
        state.signature["verified"] = True
        state.ok = True
        return _emit_index_verify(state, as_json)
    except FatalError as exc:
        _print_error(str(exc))
        return 2
