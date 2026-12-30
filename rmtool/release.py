"""M4 release pipeline for Runtime Mods: validate, pack/sign/verify, report.

``rmtool release MOD_DIR`` reuses the existing building blocks instead of
duplicating SDK rules:

* ``rmod_check.py``  (via the Relink repo tool)     -> static validation
* ``rmod_audit.py``  (via the Relink repo tool)     -> review risk/hits
* ``inspect.inspect_target``                        -> manifest/artifact inspection
* ``locale.report``                                 -> locales/*.ini comparison
* ``deps.analyze``                                  -> dependency/load-order report
* ``rmod_pack.py pack`` / ``rmod_pack.py verify``   -> archive + signature

Two modes are supported:

``--report-only``
    Run every validation and print the release checklist.  Nothing is written,
    no archive is produced.  Exit 0 when the validation gates pass, 1 when
    they fail, 2 on fatal setup/tool errors.

normal (pack) mode
    After the validation gates pass, pack ``<out>/<id>-<version>.rmod`` via the
    upstream pack tool (optionally signed with ``--key``), verify it via the
    upstream verify tool (with ``--pub`` when both ``--key`` and ``--pub`` are
    given), then write ``release.json`` + ``RELEASE.md`` next to the archive.
    Everything is staged under a temporary directory and published only after
    all files are ready, so a failed run never leaves partial output behind.
    Existing archive/reports are refused unless ``--force``.

    With ``--with-index`` the published archive is additionally indexed by
    running upstream ``pack index <out> -o <out>/index.json`` (passing
    ``--ed25519-pub <pub>`` when both ``--key`` and ``--pub`` were given), so
    the output directory also carries an ``index.json`` for ``rmtool install``.
    The ``index`` key is added to the JSON payload and the index summary to
    ``RELEASE.md``; without the flag neither output changes.  ``--with-index``
    cannot be combined with ``--report-only`` (fatal, exit 2), and an existing
    ``index.json`` is refused like the other outputs unless ``--force`` is
    passed.  When ``--key`` is also given, a successfully generated valid index
    is signed with the same Ed25519 private key into the detached file
    ``<out>/index.json.sig`` (ASCII ``ed25519:<base64(raw signature over the
    exact index.json bytes)>\\n``, matching ``rmtool index --sign-key``); the
    signature is recorded under ``index.signature`` and printed in
    ``RELEASE.md``'s ``## Index`` section.  Without ``--key`` no signature file
    is written and ``index.signature`` is ``null``.  A stale
    ``<out>/index.json.sig`` counts as an existing output (refused without
    ``--force``) and is removed before re-indexing under ``--force``.  If
    indexing itself fails (upstream skipped an invalid archive, returned a
    non-zero status, or produced a missing/invalid index) or signing the index
    fails (missing ``cryptography`` package, bad key, I/O error), the archive
    and reports are still published with ``ok: false`` and the failure recorded
    under ``errors`` + ``index`` (no signature file is left behind); the
    command exits 1.

    With ``--archive`` the same run additionally builds a deterministic
    release bundle ``<out>/<mod-id>-<version>-release.zip`` (``--archive-name
    FILE`` overrides the plain file name inside ``--out``) from exactly the
    artifacts this run produced: the ``.rmod``, ``release.json``, ``RELEASE.md``,
    the optional ``index.json``/``index.json.sig``, plus a sorted
    ``sha256sum -c`` compatible ``SHA256SUMS`` manifest.  The ZIP is
    reproducible: fixed 1980-01-01 timestamps, fixed Unix 0644 entry modes,
    lexicographic entry order and ``ZIP_STORED`` (no compression, hence no
    zlib-version dependence).  It is staged in the temporary directory and
    published with one atomic rename; an existing bundle is refused unless
    ``--force`` is passed.  The bundle record (``path``/``name``/``format``/
    ``sha256``/``size``/``entries``/``manifest``/``manifest_sha256``) is added
    to the published ``release.json``, the ``--json`` payload and the human
    output.  ``--archive`` cannot be combined with ``--report-only`` and is
    only created when the whole release succeeds (a validation, verify or
    ``--with-index`` failure leaves no release bundle; the bundle record is
    then ``null`` and an error explains why).  The ``release.json`` *inside*
    the bundle is the pre-bundle manifest (identical to the published one
    minus ``bundle``), because a file inside the ZIP cannot record the ZIP's
    own sha256; the published ``<out>/release.json`` and the ``--json`` output
    carry the ``bundle`` record.  Only artifacts produced by the run are
    bundled (never keys, secrets, other files in ``--out`` or paths outside
    ``--out``).

    ``--verify-archive FILE`` switches to a read-only verification mode that
    needs neither a Relink checkout nor a mod directory:
    ``rmtool release --verify-archive FILE [--json]`` (or
    ``rmtool release MOD_DIR --verify-archive FILE`` to additionally
    cross-check the bundle's recorded mod id/version against ``MOD_DIR``'s
    ``mod.ini``).  It verifies the ZIP structure, entry names (flat, no
    traversal/absolute paths, no duplicates/directories/symlinks/encryption),
    the exact artifact set, ``SHA256SUMS`` (sorted, every other entry covered,
    matching hashes), and cross-file consistency (``release.json`` against the
    ``.rmod`` bytes and optional ``index.json``/``index.json.sig``).  It never
    writes anything and never calls upstream tools; Ed25519 signatures are
    checked for format only (use ``pack verify --ed25519-pub`` or ``install
    --index-sig --pub`` for cryptographic verification).  Exit codes: 0 valid,
    1 verification failure (report printed), 2 fatal (bad flags, missing file,
    unreadable input; error on stderr only).  ``--verify-archive`` cannot be
    combined with pack/report/index flags.

Exit codes: 0 ok, 1 validation/verification failure (JSON report is printed),
2 fatal (bad arguments/paths, tool failure, write/publish failure; error on
stderr only).

The JSON report contract (consumed by the Workbench Release tab)::

    {
      "tool": "rmtool 0.1.0", "command": "release", "tool_version": "0.1.0",
      "ok": bool, "mode": "report" | "pack",
      "mod": {"id", "name", "version", "kind", "api", "game", "dir", "risk"},
      "checks": {
        "check":   {"ok", "errors": [str], "warnings": [str]},
        "audit":   {"risk": str, "errors": [str], "warnings": [str], "hits": object},
        "inspect": {"ok", "errors": [str], "warnings": [str]},
        "locale":  {"applicable": bool, "ok": bool, "languages": [str],
                    "missing": [str], "empty": [str], "errors": [str], "warnings": [str]},
        "deps":    {"ok", "errors": [str], "warnings": [str],
                    "issues": [object], "order": [str]}
      },
      "archive": null | {"path", "sha256", "size", "signed", "verified"},
      "index": {"path", "count", "entries": [object], "returncode",
                "stdout", "stderr", "signature": null | {"path", "alg":
                "ed25519", "signed": true}}
                # additive; only when --with-index is used
      "bundle": null | {"path", "name", "format": "zip", "sha256", "size",
                        "entries": [str], "manifest": "SHA256SUMS",
                        "manifest_sha256": str}
                 # additive; only when --archive is used
      "errors": [str], "warnings": [str], "manual_checklist": [str]
    }

``release --verify-archive FILE --json`` prints::

    {
      "tool": "rmtool 0.1.0", "command": "release", "tool_version": "0.1.0",
      "ok": bool, "mode": "verify-archive",
      "bundle": {"path", "name", "format": "zip", "sha256", "size",
                 "entries": [str], "manifest": "SHA256SUMS",
                 "manifest_sha256": str | null},
      "mod": null | {"id": str, "version": str},
      "archive": null | {"file", "sha256", "size", "signed", "verified"},
      "index": null | {"file": "index.json", "count": int, "signed": bool,
                       "signature": "index.json.sig" | null},
      "errors": [str], "warnings": [str]
    }
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import Any, Callable

from . import __version__
from . import deps as deps_mod
from . import inspect as inspect_mod
from . import locale as locale_mod
from .relink import RelinkError, RelinkRepo

TOOL_VERSION = f"rmtool {__version__}"

#: Manual in-game checks every release report carries (deterministic order).
MANUAL_CHECKLIST: tuple[str, ...] = (
    "Back up your save files before installing or replacing the mod (rmtool never touches saves).",
    "Close the game, then install the release archive into <game>/runtime_mods/<id> (or use rmod_pack.py install with a signed index).",
    "Launch the game and open the F1 mod menu / conflict page; check for conflicts and adjust load order if needed.",
    "Run a short in-game smoke test (e.g. load a quest/hunt) and confirm the mod's content or settings behave as expected.",
    "Close the game and review log.txt for RM errors, warnings or crashes (a native mod crash exits with code 25).",
    "Publish the archive together with its sha256 (and the Ed25519 public key when signed) so users can verify the download.",
)

_RISK_ORDER = ("high", "medium", "low", "unknown")
_SAFE_LEAF_RE = re.compile(r"[^A-Za-z0-9._+-]")

#: Release bundle (``--archive``) constants.  Everything that affects the ZIP
#: bytes is fixed here so that identical inputs give a byte-identical bundle on
#: every platform: 1980-01-01 00:00:00 timestamps, Unix creator + 0644 entry
#: modes (also on Windows), lexicographic entry order and ``ZIP_STORED`` (no
#: compression => no dependence on the zlib version).
BUNDLE_FORMAT = "zip"
BUNDLE_MANIFEST_NAME = "SHA256SUMS"
BUNDLE_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
BUNDLE_ZIP_FILE_MODE = 0o100644
BUNDLE_ZIP_CREATE_SYSTEM = 3  # Unix, even when built on Windows
_BUNDLE_NAME_RE = re.compile(r"^[A-Za-z0-9_+-][A-Za-z0-9._+-]*$")
_MAX_BUNDLE_NAME = 200
_MAX_ENTRY_NAME = 200
_WINDOWS_RESERVED_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_WINDOWS_BAD_CHARS = frozenset('<>:"|?*')
#: Fixed artifact names in a release bundle; every other entry must be the
#: single released ``*.rmod``.
_BUNDLE_FIXED_ENTRIES = frozenset(
    {"RELEASE.md", BUNDLE_MANIFEST_NAME, "release.json", "index.json", "index.json.sig"}
)
_RESERVED_BUNDLE_NAMES = frozenset(
    {"release.json", "release.md", "index.json", "index.json.sig", BUNDLE_MANIFEST_NAME.lower()}
)
#: ``sha256sum`` text/binary line format: ``<hex>  <name>`` or ``<hex> *<name>``.
_SHA256SUMS_LINE_RE = re.compile(r"^([0-9a-f]{64}) [ *](.+)$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class ReleaseError(RuntimeError):
    """Fatal release setup/tool/output error (exit code 2)."""


class _VerifyFailure(Exception):
    """Archive verification failed (validation failure, exit code 1)."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


# --------------------------------------------------------------------------- helpers


def _print_error(message: str) -> None:
    print(f"rmtool: error: {message}", file=sys.stderr)


def parse_check_json(text: str) -> list[dict[str, object]]:
    """Parse ``rmod_check.py``'s human output into per-target errors/warnings.

    Mirrors the parser historically kept in ``cli._parse_check_json``; kept here
    so both ``rmtool check --json`` and ``rmtool release`` share one parser.
    """
    results: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line:
            continue
        match = re.match(r"^(.*?):\s+(\d+) error\(s\),\s+(\d+) warning\(s\)$", line)
        if match and not raw[:1].isspace() and not line.startswith("rmod_check:"):
            current = {"target": match.group(1), "errors": [], "warnings": []}
            results.append(current)
            continue
        match = re.match(r"^\s+(error|warning):\s*(.*)$", raw)
        if match and current is not None:
            bucket = "errors" if match.group(1) == "error" else "warnings"
            items = current[bucket]
            assert isinstance(items, list)
            items.append(match.group(2))
    return results


def _output_lines(proc: Any, limit: int = 12) -> list[str]:
    text = "\n".join(part for part in (proc.stdout or "", proc.stderr or "") if part)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[:limit]


def _detail(proc: Any, limit: int = 6) -> str:
    return " | ".join(_output_lines(proc, limit=limit))


def _optional_path(raw: object, flag: str) -> Path | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        raise ReleaseError(f"{flag} must name a file")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        return path.absolute()


def _resolve_mod_dir(raw: str) -> Path:
    text = str(raw).strip()
    if not text:
        raise ReleaseError("MOD_DIR is required")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        path = path.resolve()
    except (OSError, RuntimeError):
        path = path.absolute()
    if path.is_file() and path.name.lower() == "mod.ini":
        path = path.parent
    if not path.exists():
        raise ReleaseError(f"mod directory not found: {raw}")
    if not path.is_dir():
        raise ReleaseError(f"mod path is not a directory: {raw}")
    return path


def _resolve_out(raw: str) -> Path:
    text = str(raw).strip()
    if not text:
        raise ReleaseError("--out must name a directory")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        return path.absolute()


def _resolve_siblings(raw: object) -> Path:
    text = str(raw).strip()
    if not text:
        raise ReleaseError("--siblings must name a directory")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        path = path.resolve()
    except (OSError, RuntimeError):
        path = path.absolute()
    if not path.exists():
        raise ReleaseError(f"siblings directory not found: {raw}")
    if not path.is_dir():
        raise ReleaseError(f"siblings is not a directory: {raw}")
    return path


def _manifest_identity(mod_dir: Path) -> dict[str, str]:
    """Read the ``[mod]`` section of mod.ini without failing on bad files."""
    try:
        manifest = inspect_mod.parse_mod_ini(mod_dir / "mod.ini")
    except OSError:
        return {}
    meta = manifest.get("mod", {})
    return {str(key): str(value) for key, value in meta.items()} if isinstance(meta, dict) else {}


def _safe_leaf(value: object, fallback: str) -> str:
    text = _SAFE_LEAF_RE.sub("_", str(value or "").strip())
    text = text.strip(".") or fallback
    if text in (".", ".."):
        text = fallback
    return text[:64]


def archive_name(meta: dict[str, str], mod_dir: Path) -> str:
    """Deterministic, path-safe archive filename: ``<id>-<version>.rmod``."""
    mod_id = meta.get("id") or mod_dir.name
    version = meta.get("version") or "0.0.0"
    return f"{_safe_leaf(mod_id, 'mod')}-{_safe_leaf(version, '0.0.0')}.rmod"


def default_bundle_name(meta: dict[str, str], mod_dir: Path) -> str:
    """Deterministic, path-safe release bundle filename: ``<id>-<version>-release.zip``."""
    stem = archive_name(meta, mod_dir)
    if stem.endswith(".rmod"):
        stem = stem[: -len(".rmod")]
    return f"{stem}-release.zip"


def _reserved_windows_name(name: str) -> bool:
    """True for ``CON``/``NUL``/``COM1``... including ``CON.txt``-style names."""
    return name.split(".", 1)[0].upper() in _WINDOWS_RESERVED_STEMS


def _flat_name_problem(name: str) -> str | None:
    """Return why *name* is not a safe flat (single path component) file name.

    Shared by ``--archive-name`` and ``--verify-archive`` entry validation: the
    allowed alphabet is the same conservative ASCII set ``_safe_leaf`` produces
    for the ``.rmod`` name, so bundle entries never carry path separators,
    drive letters, control characters, ``.``/``..`` names or Windows device
    names.  A flat name may contain ``..`` inside a component (e.g.
    ``a..b-1.0.0.rmod`` from a literal mod id); it can never traverse because
    separators are rejected.
    """
    if not name:
        return "empty name"
    if len(name) > _MAX_ENTRY_NAME:
        return f"longer than {_MAX_ENTRY_NAME} characters"
    if name != name.strip():
        return "leading/trailing whitespace is not allowed"
    if "/" in name or "\\" in name:
        return "path separators are not allowed (must be a plain file name)"
    if any(ch in _WINDOWS_BAD_CHARS for ch in name):
        return "characters not portable to Windows are not allowed"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        return "control characters are not allowed"
    if name.startswith(".") or name.endswith("."):
        return "leading/trailing dots are not allowed"
    if not _BUNDLE_NAME_RE.fullmatch(name):
        return "only [A-Za-z0-9._+-] are allowed, starting with a letter, digit, '_', '+' or '-'"
    if _reserved_windows_name(name):
        return "reserved Windows device name"
    return None


def _validate_bundle_name(raw: object, *, archive_name: str) -> str:
    """Validate ``--archive-name``: a plain, portable file name inside ``--out``."""
    text = "" if raw is None else str(raw)
    if not text.strip():
        raise ReleaseError("--archive-name must name a file inside --out")
    if text in (".", "..") or ".." in text or "/" in text or "\\" in text:
        raise ReleaseError(
            f"invalid --archive-name {text!r}: it must be a plain file name inside --out "
            "(no path separators or '..')"
        )
    problem = _flat_name_problem(text)
    if problem is not None:
        raise ReleaseError(f"invalid --archive-name {text!r}: {problem}")
    if len(text) > _MAX_BUNDLE_NAME:
        raise ReleaseError(
            f"invalid --archive-name {text!r}: longer than {_MAX_BUNDLE_NAME} characters"
        )
    if text.lower().endswith(".rmod"):
        raise ReleaseError(
            f"invalid --archive-name {text!r}: the .rmod extension is reserved for mod archives "
            "(the release bundle is a ZIP; use a .zip name)"
        )
    lowered = text.lower()
    if lowered in _RESERVED_BUNDLE_NAMES or lowered == archive_name.lower():
        raise ReleaseError(
            f"invalid --archive-name {text!r}: it collides with another release artifact in --out"
        )
    return text


# --------------------------------------------------------------------------- checks


def _run_check(repo: RelinkRepo, mod_dir: Path) -> dict[str, object]:
    try:
        proc = repo.run_tool("check", [str(mod_dir)], capture=True)
    except (RelinkError, OSError) as exc:
        raise ReleaseError(f"check failed to run: {exc}") from exc
    parsed = parse_check_json(proc.stdout or "")
    errors: list[str] = []
    warnings: list[str] = []
    if parsed:
        target = parsed[0]
        raw_errors = target.get("errors", [])
        raw_warnings = target.get("warnings", [])
        if isinstance(raw_errors, list):
            errors = [str(item) for item in raw_errors]
        if isinstance(raw_warnings, list):
            warnings = [str(item) for item in raw_warnings]
    ok = proc.returncode == 0
    if not ok and not errors:
        # rmod_check crashed or printed an unexpected shape; keep the raw tail.
        details = _output_lines(proc, limit=8)
        errors = details or [f"rmod_check failed with exit code {proc.returncode}"]
    return {"ok": ok, "errors": errors, "warnings": warnings}


def _run_audit(repo: RelinkRepo, mod_dir: Path) -> tuple[dict[str, object], dict[str, Any]]:
    try:
        proc = repo.run_tool("audit", ["--json", str(mod_dir)], capture=True)
    except (RelinkError, OSError) as exc:
        raise ReleaseError(f"audit failed to run: {exc}") from exc
    if proc.returncode not in (0, 1):
        detail = _detail(proc) or f"exit code {proc.returncode}"
        raise ReleaseError(f"audit --json failed: {detail}")
    try:
        records = json.loads(proc.stdout or "")
    except json.JSONDecodeError as exc:
        raise ReleaseError(f"audit --json returned invalid JSON: {exc}") from exc
    if not isinstance(records, list) or not records or not isinstance(records[0], dict):
        raise ReleaseError("audit --json returned no mod record")
    record = records[0]
    raw_hits = record.get("hits")
    hits: dict[str, Any] = raw_hits if isinstance(raw_hits, dict) else {}
    raw_risk = record.get("risk")
    risk = str(raw_risk) if raw_risk not in (None, "") else "unknown"
    raw_errors = record.get("errors")
    raw_warnings = record.get("warnings")
    errors = [str(item) for item in raw_errors] if isinstance(raw_errors, list) else []
    warnings = [str(item) for item in raw_warnings] if isinstance(raw_warnings, list) else []
    if proc.returncode == 1 and not errors:
        errors = ["audit reported failure without details"]
    return {"risk": risk, "errors": errors, "warnings": warnings, "hits": hits}, record


def _run_inspect(repo: RelinkRepo, mod_dir: Path) -> dict[str, object]:
    try:
        data = inspect_mod.inspect_target(repo, mod_dir)
    except Exception as exc:  # noqa: BLE001 - inspect is a non-blocking step; record, never abort release
        return {"ok": False, "errors": [f"inspect failed: {exc}"], "warnings": []}
    raw_errors = data.get("errors") if isinstance(data, dict) else None
    raw_warnings = data.get("warnings") if isinstance(data, dict) else None
    errors = [str(item) for item in raw_errors] if isinstance(raw_errors, list) else []
    warnings = [str(item) for item in raw_warnings] if isinstance(raw_warnings, list) else []
    ok = bool(data.get("ok")) if isinstance(data, dict) else False
    return {"ok": ok, "errors": errors, "warnings": warnings}


def _run_locale(mod_dir: Path) -> dict[str, object]:
    if not (mod_dir / "locales").is_dir():
        return {
            "applicable": False,
            "ok": True,
            "languages": [],
            "missing": [],
            "empty": [],
            "errors": [],
            "warnings": [],
        }
    try:
        report, code = locale_mod.report(mod_dir)
    except (locale_mod.LocaleError, OSError) as exc:
        return {
            "applicable": True,
            "ok": False,
            "languages": [],
            "missing": [],
            "empty": [],
            "errors": [str(exc)],
            "warnings": [],
        }
    languages = [str(lang) for lang in report.get("languages", [])]
    missing: list[str] = []
    for lang in report.get("missing_languages", []):
        missing.append(f"{lang}: locales/{lang}.ini")
    files = report.get("files", {})
    empty: list[str] = []
    if isinstance(files, dict):
        for lang in languages:
            info = files.get(lang, {})
            if not isinstance(info, dict):
                continue
            for key in info.get("missing", []):
                missing.append(f"{lang}:{key}")
            for key in info.get("empty", []):
                empty.append(f"{lang}:{key}")
    raw_errors = report.get("errors")
    raw_warnings = report.get("warnings")
    errors = [str(item) for item in raw_errors] if isinstance(raw_errors, list) else []
    warnings = [str(item) for item in raw_warnings] if isinstance(raw_warnings, list) else []
    ok = bool(report.get("ok")) and code == 0
    return {
        "applicable": True,
        "ok": ok,
        "languages": languages,
        "missing": missing,
        "empty": empty,
        "errors": errors,
        "warnings": warnings,
    }


def _run_deps(mod_dir: Path, siblings: Path | None) -> dict[str, object]:
    if not (mod_dir / "mod.ini").is_file():
        return {
            "ok": False,
            "errors": ["mod.ini not found; dependency analysis skipped"],
            "warnings": [],
            "issues": [],
            "order": [],
        }
    try:
        if siblings is not None:
            report = deps_mod.analyze(mod_dir, siblings=siblings)
        else:
            report = deps_mod.analyze(mod_dir)
    except deps_mod.DepsError as exc:
        raise ReleaseError(f"dependency analysis failed: {exc}") from exc
    raw_errors = report.get("errors")
    raw_warnings = report.get("warnings")
    raw_issues = report.get("issues")
    raw_order = report.get("order")
    return {
        "ok": bool(report.get("ok")),
        "errors": [str(item) for item in raw_errors] if isinstance(raw_errors, list) else [],
        "warnings": [str(item) for item in raw_warnings] if isinstance(raw_warnings, list) else [],
        "issues": [issue for issue in raw_issues if isinstance(issue, dict)] if isinstance(raw_issues, list) else [],
        "order": [str(item) for item in raw_order] if isinstance(raw_order, list) else [],
    }


# --------------------------------------------------------------------------- report assembly


def _identity(mod_dir: Path, meta: dict[str, str], audit_record: dict[str, Any], risk: str) -> dict[str, object]:
    def pick(key: str, fallback: str) -> str:
        value = meta.get(key)
        if value not in (None, ""):
            return str(value)
        raw = audit_record.get(key)
        if raw not in (None, "", "?"):
            return str(raw)
        return fallback

    mod_id = pick("id", mod_dir.name)
    name = meta.get("name") or mod_id
    return {
        "id": mod_id,
        "name": str(name),
        "version": pick("version", "?"),
        "kind": pick("kind", "?"),
        "api": pick("api", "?"),
        "game": pick("game", "?"),
        "dir": str(mod_dir),
        "risk": risk,
    }


def _aggregate(checks: dict[str, dict[str, Any]]) -> tuple[list[str], list[str], bool]:
    check = checks["check"]
    audit = checks["audit"]
    inspect = checks["inspect"]
    locale = checks["locale"]
    deps = checks["deps"]

    errors: list[str] = []
    if not check["ok"]:
        errors.extend(f"check: {message}" for message in check["errors"])
    if not deps["ok"]:
        errors.extend(f"deps: {message}" for message in deps["errors"])
    if locale["applicable"] and not locale["ok"]:
        errors.extend(f"locale: {message}" for message in locale["errors"])

    warnings: list[str] = []
    warnings.extend(f"check: {message}" for message in check["warnings"])
    warnings.extend(f"deps: {message}" for message in deps["warnings"])
    if locale["applicable"]:
        warnings.extend(f"locale: {message}" for message in locale["warnings"])
    warnings.extend(f"inspect: {message}" for message in inspect["errors"])
    warnings.extend(f"inspect: {message}" for message in inspect["warnings"])
    warnings.extend(f"audit: {message}" for message in audit["warnings"])
    if audit["errors"] and check["ok"]:
        # audit wraps rmod_check; when check already failed those errors are the
        # blocking ones above.  Anything left is recorded as a non-blocking notice.
        warnings.extend(f"audit: {message}" for message in audit["errors"])
    if audit["risk"] in ("medium", "high"):
        warnings.append(
            f"audit: risk={audit['risk']} (non-blocking; review checks.audit.hits before publishing)"
        )

    ok = bool(check["ok"] and deps["ok"] and (not locale["applicable"] or locale["ok"]))
    return errors, warnings, ok


def collect(repo: RelinkRepo, mod_dir: Path, *, siblings: Path | None = None) -> dict[str, Any]:
    """Run all validation steps and return the report payload (no writes)."""
    meta = _manifest_identity(mod_dir)
    check = _run_check(repo, mod_dir)
    audit, audit_record = _run_audit(repo, mod_dir)
    inspect = _run_inspect(repo, mod_dir)
    locale = _run_locale(mod_dir)
    deps = _run_deps(mod_dir, siblings)
    checks: dict[str, dict[str, Any]] = {
        "check": check,
        "audit": audit,
        "inspect": inspect,
        "locale": locale,
        "deps": deps,
    }
    errors, warnings, ok = _aggregate(checks)
    payload: dict[str, Any] = {
        "tool": TOOL_VERSION,
        "command": "release",
        "tool_version": __version__,
        "ok": ok,
        "mode": "report",
        "mod": _identity(mod_dir, meta, audit_record, str(audit["risk"])),
        "checks": checks,
        "archive": None,
        "errors": errors,
        "warnings": warnings,
        "manual_checklist": list(MANUAL_CHECKLIST),
    }
    return payload


# --------------------------------------------------------------------------- packing / publishing


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _write_text(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_reports(directory: Path, payload: dict[str, Any]) -> None:
    """Write ``release.json`` + ``RELEASE.md`` into *directory* (usually the stage)."""
    json_text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    markdown = render_markdown(payload)
    _write_text(directory / "release.json", json_text)
    _write_text(directory / "RELEASE.md", markdown)


def _run_release_index(
    repo: RelinkRepo,
    *,
    out: Path,
    archive_name: str,
    archive_sha: str,
    pub: Path | None,
    key: Path | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Run upstream ``pack index <out> -o <out>/index.json`` after publishing.

    Returns ``(index_record, errors)``; *index_record* always has the shape
    ``{path, count, entries, returncode, stdout, stderr, signature}``.  Any
    failure is reported through *errors* (the caller marks the release
    ``ok: false`` and exits 1); the upstream output, when it wrote one, is
    preserved as-is.  When *key* is given and indexing succeeds (rc 0, valid
    index containing the released archive), the exact ``index.json`` bytes are
    signed into ``<out>/index.json.sig`` with the same Ed25519 key used for the
    archive; any signing failure is recorded as an index error (exit 1) and no
    signature file is left behind.
    """
    # Local import: distribution imports parse_check_json from this module, so a
    # top-level import here would be circular.  The index document helpers and
    # the detached index-signature helpers live in distribution so ``rmtool
    # index``, ``rmtool install`` and ``release --with-index`` all share one
    # implementation/format.
    from .distribution import (
        normalize_index_entry,
        read_index_document,
        sign_index_file,
        skipped_count,
    )

    index_path = out / "index.json"
    argv = ["index", str(out), "-o", str(index_path)]
    if pub is not None:
        argv += ["--ed25519-pub", str(pub)]
    record: dict[str, Any] = {
        "path": str(index_path),
        "count": 0,
        "entries": [],
        "returncode": -1,
        "stdout": "",
        "stderr": "",
        "signature": None,
    }
    errors: list[str] = []

    try:
        proc = repo.run_tool("pack", argv, capture=True)
    except (RelinkError, OSError) as exc:
        record["stderr"] = str(exc)
        errors.append(f"index: failed to run: {exc}")
        return record, errors

    record["returncode"] = proc.returncode
    record["stdout"] = proc.stdout or ""
    record["stderr"] = proc.stderr or ""

    # Read whatever upstream left behind (for rc 0 and rc 1 it writes an index
    # even when archives were skipped; for other failures it may not write one).
    entries: list[dict[str, Any]] = []
    parse_errors: list[str] = []
    if index_path.is_file():
        mods, doc_errors = read_index_document(index_path)
        if doc_errors:
            parse_errors.append(f"invalid index output {index_path}: {'; '.join(doc_errors)}")
        else:
            entries = [normalize_index_entry(item) for item in mods]
    else:
        parse_errors.append(f"index output is missing: {index_path}")
    record["entries"] = entries
    record["count"] = len(entries)

    if proc.returncode not in (0, 1):
        detail = _detail(proc)
        message = f"index failed (exit {proc.returncode})"
        errors.append(f"index: {message}: {detail}" if detail else f"index: {message}")
        return record, errors

    if proc.returncode == 1:
        skipped = skipped_count(record["stdout"])
        if skipped:
            errors.append(
                f"index: upstream skipped {skipped} invalid archive(s) while indexing {out}"
            )
        else:
            errors.append(f"index: upstream index reported failure (exit 1) for {out}")
        for line in _output_lines(proc, limit=20):
            cleaned = re.sub(r"^index:\s*", "", line)
            message = f"index: {cleaned}"
            if message not in errors:
                errors.append(message)

    if parse_errors:
        errors.extend(f"index: {message}" for message in parse_errors)

    if proc.returncode == 0 and not parse_errors:
        # The new index must contain the archive we just released, with the
        # same sha256: an index that omits (or mis-hashes) the release would
        # make ``rmtool install`` refuse the very archive this run published.
        match = next((item for item in entries if item.get("file") == archive_name), None)
        if match is None:
            errors.append(
                f"index: generated index does not list the released archive {archive_name}"
            )
        elif str(match.get("sha256") or "").lower() != archive_sha.lower():
            errors.append(
                f"index: generated index sha256 for {archive_name} does not match the packed archive"
            )

    if proc.returncode == 0 and not errors and key is not None:
        # Sign only a successful, structurally valid index that includes the
        # released archive; sign the exact bytes that were written to disk.
        sig_path = out / "index.json.sig"
        try:
            signed_path = sign_index_file(index_path, key, sig_path)
        except Exception as exc:  # noqa: BLE001 - any signing failure is an index failure (exit 1)
            errors.append(f"index: failed to sign index: {exc}")
            try:
                if os.path.lexists(sig_path) and (sig_path.is_symlink() or sig_path.is_file()):
                    sig_path.unlink()
            except OSError:
                pass
        else:
            record["signature"] = {
                "path": str(signed_path),
                "alg": "ed25519",
                "signed": True,
            }
    return record, errors


def _publish(
    repo: RelinkRepo,
    payload: dict[str, Any],
    *,
    mod_dir: Path,
    out: Path,
    key: Path | None,
    pub: Path | None,
    force: bool,
    archive_name: str,
    with_index: bool = False,
    archive_bundle: bool = False,
    bundle_name: str | None = None,
) -> dict[str, Any]:
    """Pack, verify, write reports in a stage dir, then publish into ``out``.

    With ``archive_bundle`` the release ZIP is built inside the stage dir from
    the artifacts produced by this run and moved into ``out`` with one atomic
    rename, so a failed build never leaves a partial bundle behind.  The
    embedded ``release.json`` is the pre-bundle manifest (no ``bundle`` key);
    the published ``<out>/release.json`` adds the ``bundle`` record.
    """
    stage: Path | None = None
    try:
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix=f".{out.name}.rmtool-release-", dir=str(out.parent)))
        except OSError as exc:
            raise ReleaseError(f"cannot create staging directory for {out}: {exc}") from exc

        stage_archive = stage / archive_name
        pack_args = ["pack", str(mod_dir), "-o", str(stage_archive)]
        if key is not None:
            pack_args += ["--ed25519-key", str(key)]
        try:
            pack_proc = repo.run_tool("pack", pack_args, capture=True)
        except (RelinkError, OSError) as exc:
            raise ReleaseError(f"pack failed to run: {exc}") from exc
        if pack_proc.returncode != 0:
            detail = _detail(pack_proc)
            message = f"pack failed (exit {pack_proc.returncode})"
            raise ReleaseError(f"{message}: {detail}" if detail else message)
        if not stage_archive.is_file():
            raise ReleaseError(f"pack reported success but did not create the archive: {stage_archive}")

        try:
            sha256, size = _hash_file(stage_archive)
        except OSError as exc:
            raise ReleaseError(f"cannot read packed archive {stage_archive}: {exc}") from exc

        verify_args = ["verify", str(stage_archive)]
        if key is not None and pub is not None:
            verify_args += ["--ed25519-pub", str(pub)]
        try:
            verify_proc = repo.run_tool("pack", verify_args, capture=True)
        except (RelinkError, OSError) as exc:
            raise ReleaseError(f"verify failed to run: {exc}") from exc
        signed = key is not None
        verified = signed and pub is not None
        if verify_proc.returncode != 0:
            if verify_proc.returncode == 1:
                lines = _output_lines(verify_proc)
                # Drop the generic "rmod_pack: <staged archive>: N error(s)" header:
                # the staged path is cleaned up and would only confuse the report.
                details = [
                    line for line in lines if not re.match(r"^rmod_pack: .*: \d+ error\(s\)$", line)
                ]
                picked = details or lines
                errors = [f"verify: {line}" for line in picked] or [
                    "verify: archive verification failed (exit 1)"
                ]
                raise _VerifyFailure(errors)
            detail = _detail(verify_proc)
            message = f"verify failed (exit {verify_proc.returncode})"
            raise ReleaseError(f"{message}: {detail}" if detail else message)

        archive: dict[str, Any] = {
            "path": str(out / archive_name),
            "sha256": sha256,
            "size": size,
            "signed": signed,
            "verified": verified,
        }
        if not with_index:
            # Default contract: unchanged from before --with-index existed.
            payload["archive"] = archive

            # Write reports into the stage first: if either report cannot be written,
            # nothing is published into ``out`` at all.
            bundle_record: dict[str, Any] | None = None
            try:
                # The copy embedded in the bundle is the pre-bundle manifest: a
                # file inside the ZIP cannot record the ZIP's own sha256/size.
                _write_reports(stage, _without_bundle(payload) if archive_bundle else payload)
            except OSError as exc:
                raise ReleaseError(f"failed to write release reports (release.json/RELEASE.md): {exc}") from exc
            if archive_bundle:
                # Build the ZIP in the stage before touching ``out``: a failed
                # build leaves no partial bundle and publishes nothing at all.
                bundle_record = _build_bundle(
                    stage=stage,
                    out=out,
                    bundle_name=str(bundle_name),
                    entry_paths=[
                        (archive_name, stage_archive),
                        ("release.json", stage / "release.json"),
                        ("RELEASE.md", stage / "RELEASE.md"),
                    ],
                )
                payload["bundle"] = bundle_record
                # Published reports carry the bundle record; the copies already
                # captured in the ZIP keep the pre-bundle content.
                try:
                    _write_reports(stage, payload)
                except OSError as exc:
                    raise ReleaseError(
                        f"failed to write release reports (release.json/RELEASE.md): {exc}"
                    ) from exc

            try:
                out.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise ReleaseError(f"cannot create output directory {out}: {exc}") from exc
            targets = [out / archive_name, out / "release.json", out / "RELEASE.md"]
            if archive_bundle:
                targets.append(out / str(bundle_name))
            if not force:
                existing = [target for target in targets if os.path.lexists(target)]
                if existing:
                    raise ReleaseError(f"output already exists: {existing[0]} (pass --force to overwrite)")
            published: list[str] = []
            try:
                for target in targets:
                    if target.is_dir():
                        raise ReleaseError(f"cannot overwrite directory: {target}")
                    source = stage / target.name
                    try:
                        os.replace(source, target)
                    except OSError:
                        shutil.move(str(source), str(target))
                    published.append(target.name)
            except ReleaseError:
                raise
            except OSError as exc:
                done = ", ".join(published) if published else "nothing"
                raise ReleaseError(
                    f"failed to publish release files to {out} (already published: {done}): {exc}"
                ) from exc
            return archive

        # ---- --with-index: publish the archive first, index the final ``out``
        # directory (so a multi-archive dist/ is indexed as a whole), then write
        # the reports so they include the index summary (or its failure).
        try:
            out.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ReleaseError(f"cannot create output directory {out}: {exc}") from exc
        index_path = out / "index.json"
        sig_path = out / "index.json.sig"
        targets = [
            out / archive_name,
            out / "release.json",
            out / "RELEASE.md",
            index_path,
            sig_path,
        ]
        if archive_bundle:
            targets.append(out / str(bundle_name))
        if not force:
            existing = [target for target in targets if os.path.lexists(target)]
            if existing:
                raise ReleaseError(f"output already exists: {existing[0]} (pass --force to overwrite)")
        for target in targets:
            if target.is_dir():
                raise ReleaseError(f"cannot overwrite directory: {target}")

        # Move only the archive into out first; any pre-existing index.json is
        # removed before re-indexing so a failed index can never leave a stale
        # index next to a fresh archive.
        try:
            os.replace(stage / archive_name, out / archive_name)
        except OSError as exc:
            raise ReleaseError(f"failed to publish archive {archive_name} to {out}: {exc}") from exc
        payload["archive"] = archive
        if os.path.lexists(index_path):
            try:
                if index_path.is_symlink() or index_path.is_file():
                    index_path.unlink()
                else:
                    raise ReleaseError(f"cannot overwrite directory: {index_path}")
            except OSError as exc:
                raise ReleaseError(f"cannot replace existing index file {index_path}: {exc}") from exc
        if os.path.lexists(sig_path):
            # A stale signature must never survive a re-index (whether or not
            # this run signs): remove it before regenerating the index.
            try:
                if sig_path.is_symlink() or sig_path.is_file():
                    sig_path.unlink()
                else:
                    raise ReleaseError(f"cannot overwrite directory: {sig_path}")
            except OSError as exc:
                raise ReleaseError(
                    f"cannot replace existing index signature {sig_path}: {exc}"
                ) from exc

        index_record, index_errors = _run_release_index(
            repo,
            out=out,
            archive_name=archive_name,
            archive_sha=sha256,
            pub=pub,
            key=key,
        )
        payload["index"] = index_record
        if index_errors:
            payload["ok"] = False
            payload["errors"].extend(index_errors)

        # A bundle only ever holds a fully successful release: an index/index-
        # signing failure keeps the existing archive/index/report policy (exit 1,
        # artifacts kept) but leaves no release ZIP behind and says why.
        can_bundle = bool(archive_bundle and payload["ok"] and not payload["errors"])
        if archive_bundle and not can_bundle:
            payload["errors"].append("bundle: not created because the release did not succeed")
        if can_bundle:
            index_count = index_record.get("count")
            if isinstance(index_count, int) and index_count > 1:
                payload["warnings"].append(
                    f"bundle: index.json lists {index_count} archive(s) in {out}, "
                    f"but the release bundle contains only {archive_name}"
                )

        # Reports are written after indexing so they carry the index result
        # (including failures); the archive is already published at this point.
        # For a bundle, the first write is the pre-bundle copy that goes inside
        # the ZIP; after the ZIP is built the stage reports are rewritten with
        # the bundle record for ``out/``.
        try:
            _write_reports(stage, _without_bundle(payload) if can_bundle else payload)
        except OSError as exc:
            raise ReleaseError(
                f"failed to write release reports (release.json/RELEASE.md) after publishing "
                f"{archive_name}: {exc}"
            ) from exc
        bundle_record: dict[str, Any] | None = None
        if can_bundle:
            bundle_entries: list[tuple[str, Path]] = [
                (archive_name, out / archive_name),
                ("release.json", stage / "release.json"),
                ("RELEASE.md", stage / "RELEASE.md"),
                ("index.json", index_path),
            ]
            if isinstance(index_record.get("signature"), dict):
                bundle_entries.append(("index.json.sig", sig_path))
            bundle_record = _build_bundle(
                stage=stage,
                out=out,
                bundle_name=str(bundle_name),
                entry_paths=bundle_entries,
            )
            payload["bundle"] = bundle_record
            try:
                _write_reports(stage, payload)
            except OSError as exc:
                raise ReleaseError(
                    f"failed to write release reports (release.json/RELEASE.md) after publishing "
                    f"{archive_name}: {exc}"
                ) from exc
        publish_names = ["release.json", "RELEASE.md"]
        if bundle_record is not None:
            publish_names.append(str(bundle_name))
        published = [archive_name]
        for name in publish_names:
            target = out / name
            try:
                try:
                    os.replace(stage / name, target)
                except OSError:
                    shutil.move(str(stage / name), str(target))
            except OSError as exc:
                done = ", ".join(published) if published else "nothing"
                raise ReleaseError(
                    f"failed to publish release files to {out} (already published: {done}): {exc}"
                ) from exc
            published.append(name)
        return archive
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)


# --------------------------------------------------------------------------- release bundle (--archive)


def _without_bundle(payload: dict[str, Any]) -> dict[str, Any]:
    """Payload copy without the ``bundle`` key (the manifest embedded in the ZIP).

    A file inside the ZIP cannot record the ZIP's own sha256/size, so the
    embedded ``release.json`` is the pre-bundle manifest: every key except
    ``bundle``.  The published ``<out>/release.json`` and the ``--json`` output
    carry the ``bundle`` record.
    """
    if "bundle" not in payload:
        return payload
    return {key: value for key, value in payload.items() if key != "bundle"}


def _zip_entry_info(name: str) -> zipfile.ZipInfo:
    """Fixed-metadata ``ZipInfo`` for a release bundle entry (deterministic bytes)."""
    info = zipfile.ZipInfo(name, date_time=BUNDLE_ZIP_EPOCH)
    info.compress_type = zipfile.ZIP_STORED
    info.create_system = BUNDLE_ZIP_CREATE_SYSTEM
    info.create_version = 20
    info.extract_version = 20
    info.external_attr = BUNDLE_ZIP_FILE_MODE << 16
    info.internal_attr = 0
    info.extra = b""
    info.comment = b""
    return info


def _manifest_bytes(hashes: dict[str, str], names: list[str]) -> bytes:
    """Sorted ``sha256sum -c`` compatible ``SHA256SUMS`` bytes (LF, two spaces)."""
    return "".join(f"{hashes[name]}  {name}\n" for name in sorted(names)).encode("utf-8")


def _build_bundle(
    *,
    stage: Path,
    out: Path,
    bundle_name: str,
    entry_paths: list[tuple[str, Path]],
) -> dict[str, Any]:
    """Build the deterministic release ZIP in *stage*; return the bundle record.

    *entry_paths* lists ``(entry_name, source_path)`` for the artifacts this run
    produced (the ``.rmod``, ``release.json``, ``RELEASE.md`` and optional
    ``index.json``/``index.json.sig``); ``SHA256SUMS`` is derived here.  Only
    these explicit paths are read, so keys, secrets, temp files, stale files in
    ``out`` and paths outside ``out`` can never end up in the bundle.  The ZIP
    is written to ``stage/<bundle_name>`` (same filesystem as ``out``) and is
    published later with one atomic ``os.replace``.
    """
    sources: dict[str, Path] = {}
    for name, path in entry_paths:
        if name == BUNDLE_MANIFEST_NAME:
            raise ReleaseError(f"bundle: entry name {BUNDLE_MANIFEST_NAME!r} is reserved")
        problem = _flat_name_problem(name)
        if problem is not None:
            raise ReleaseError(f"bundle: unsafe entry name {name!r}: {problem}")
        if name in sources:
            raise ReleaseError(f"bundle: duplicate entry name {name!r}")
        sources[name] = path
    for required in ("release.json", "RELEASE.md"):
        if required not in sources:
            raise ReleaseError(f"bundle: missing required entry {required!r}")

    hashes: dict[str, str] = {}
    for name in sorted(sources):
        try:
            hashes[name], _size = _hash_file(sources[name])
        except OSError as exc:
            raise ReleaseError(
                f"bundle: cannot read {sources[name]} for entry {name!r}: {exc}"
            ) from exc
    manifest = _manifest_bytes(hashes, list(sources))
    hashes[BUNDLE_MANIFEST_NAME] = hashlib.sha256(manifest).hexdigest()
    all_names = sorted(list(sources) + [BUNDLE_MANIFEST_NAME])

    target = stage / bundle_name
    try:
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
            for name in all_names:
                if name == BUNDLE_MANIFEST_NAME:
                    data = manifest
                else:
                    try:
                        data = sources[name].read_bytes()
                    except OSError as exc:
                        raise ReleaseError(
                            f"bundle: cannot read {sources[name]} for entry {name!r}: {exc}"
                        ) from exc
                zf.writestr(_zip_entry_info(name), data)
    except ReleaseError:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    except (OSError, ValueError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        try:
            target.unlink()
        except OSError:
            pass
        raise ReleaseError(f"bundle: failed to write {target}: {exc}") from exc
    try:
        bundle_sha, bundle_size = _hash_file(target)
    except OSError as exc:
        raise ReleaseError(f"bundle: cannot read written archive {target}: {exc}") from exc
    return {
        "path": str(out / bundle_name),
        "name": bundle_name,
        "format": BUNDLE_FORMAT,
        "sha256": bundle_sha,
        "size": bundle_size,
        "entries": all_names,
        "manifest": BUNDLE_MANIFEST_NAME,
        "manifest_sha256": hashes[BUNDLE_MANIFEST_NAME],
    }


# --------------------------------------------------------------------------- release bundle verification (--verify-archive)


def _basename_any(path: str) -> str:
    """Basename of a recorded path, accepting POSIX and Windows separators."""
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def _verify_payload_base(path: Path, sha256: str, size: int) -> dict[str, Any]:
    return {
        "tool": TOOL_VERSION,
        "command": "release",
        "tool_version": __version__,
        "ok": False,
        "mode": "verify-archive",
        "bundle": {
            "path": str(path),
            "name": path.name,
            "format": BUNDLE_FORMAT,
            "sha256": sha256,
            "size": size,
            "entries": [],
            "manifest": BUNDLE_MANIFEST_NAME,
            "manifest_sha256": None,
        },
        "mod": None,
        "archive": None,
        "index": None,
        "errors": [],
        "warnings": [],
    }


def _parse_sha256sums(data: bytes) -> tuple[list[str], dict[str, str]]:
    """Parse and structurally validate ``SHA256SUMS`` bytes.

    Returns ``(errors, {name: sha256})``.  Canonical format is one
    ``<64 lowercase hex>  <name>\\n`` line per artifact, sorted by name; the
    binary-mode marker (``<hex> *<name>``) produced by ``sha256sum -b`` is
    accepted too.  Blank/malformed/duplicate/unsorted/unsafe lines are errors.
    """
    errors: list[str] = []
    hashes: dict[str, str] = {}
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"{BUNDLE_MANIFEST_NAME}: not valid UTF-8: {exc}"], {}
    if not text:
        return [f"{BUNDLE_MANIFEST_NAME}: empty manifest"], {}
    if "\r" in text:
        errors.append(
            f"{BUNDLE_MANIFEST_NAME}: CR characters are not allowed (expected LF line endings)"
        )
    if not text.endswith("\n"):
        errors.append(f"{BUNDLE_MANIFEST_NAME}: missing trailing newline")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    order: list[str] = []
    for index, line in enumerate(lines, start=1):
        match = _SHA256SUMS_LINE_RE.fullmatch(line)
        if match is None:
            errors.append(f"{BUNDLE_MANIFEST_NAME}: malformed line {index}: {line[:120]!r}")
            continue
        digest, name = match.group(1), match.group(2)
        problem = _flat_name_problem(name)
        if problem is not None:
            errors.append(
                f"{BUNDLE_MANIFEST_NAME}: unsafe entry name on line {index}: {name!r}: {problem}"
            )
            continue
        if name == BUNDLE_MANIFEST_NAME:
            errors.append(f"{BUNDLE_MANIFEST_NAME}: the manifest must not list itself")
            continue
        if name in hashes:
            errors.append(f"{BUNDLE_MANIFEST_NAME}: duplicate entry {name!r}")
            continue
        hashes[name] = digest
        order.append(name)
    if order != sorted(order):
        errors.append(f"{BUNDLE_MANIFEST_NAME}: entries are not sorted by file name")
    return errors, hashes


def _verify_index_artifacts(
    record: dict[str, Any],
    contents: dict[str, bytes],
    archive_file: str | None,
    archive_sha: str | None,
    archive_size: int | None,
    errors: list[str],
    payload: dict[str, Any],
    warnings: list[str],
) -> None:
    """Validate ``index.json``/``index.json.sig`` against the embedded ``release.json``."""
    # Local import: distribution imports parse_check_json from this module, so a
    # top-level import here would be circular.  Reusing its index parser and
    # detached-signature parser keeps the formats identical to index/install.
    from .distribution import (
        SignatureError,
        normalize_index_entry,
        parse_index_document,
        parse_index_signature,
    )

    has_index = "index.json" in contents
    has_sig = "index.json.sig" in contents
    rec_index = record.get("index")
    if has_sig and not has_index:
        errors.append("index.json.sig: present without index.json")
    if not has_index:
        if isinstance(rec_index, dict):
            errors.append(
                "release.json: index record is present but the bundle has no index.json"
            )
        return
    if not isinstance(rec_index, dict):
        errors.append(
            "release.json: bundle contains index.json but release.json has no index record"
        )
        return

    raw_index = contents["index.json"]
    mods, doc_errors = parse_index_document(raw_index)
    if doc_errors:
        errors.extend(f"index.json: {message}" for message in doc_errors)
    entries: list[dict[str, Any]] = [normalize_index_entry(item) for item in mods]
    rec_entries = rec_index.get("entries")
    rec_count = rec_index.get("count")
    rec_returncode = rec_index.get("returncode")
    rec_path = rec_index.get("path")
    if isinstance(rec_returncode, bool) or rec_returncode != 0:
        errors.append(f"release.json: index.returncode is {rec_returncode!r}, expected 0")
    if isinstance(rec_count, bool) or not isinstance(rec_count, int) or rec_count != len(mods):
        errors.append(
            f"release.json: index.count {rec_count!r} does not match index.json ({len(mods)} mod(s))"
        )
    if not isinstance(rec_path, str) or _basename_any(rec_path) != "index.json":
        errors.append("release.json: index.path does not name index.json")
    if rec_entries != entries:
        errors.append("release.json: index.entries do not match index.json")
    if archive_file is not None:
        match = next((item for item in entries if item.get("file") == archive_file), None)
        if match is None:
            errors.append(f"index.json: released archive {archive_file!r} is not listed")
        else:
            if archive_sha is not None and match.get("sha256") != archive_sha:
                errors.append(
                    f"index.json: sha256 for {archive_file!r} does not match the bundled archive "
                    f"(index {match.get('sha256')!r}, actual {archive_sha})"
                )
            if archive_size is not None and match.get("size") != archive_size:
                errors.append(
                    f"index.json: size for {archive_file!r} does not match the bundled archive "
                    f"(index {match.get('size')!r}, actual {archive_size})"
                )

    rec_signature = rec_index.get("signature")
    payload_index: dict[str, Any] = {
        "file": "index.json",
        "count": len(mods),
        "signed": isinstance(rec_signature, dict),
        "signature": None,
    }
    if has_sig:
        try:
            parse_index_signature(contents["index.json.sig"])
        except SignatureError as exc:
            errors.append(f"index.json.sig: {exc}")
        else:
            warnings.append(
                "index signature (index.json.sig) is checked for format only; verify it with "
                "`rmtool install <index.json> <id> --index-sig index.json.sig --pub <PUBLIC.pem>`"
            )
        payload_index["signature"] = "index.json.sig"
    if isinstance(rec_signature, dict):
        if not has_sig:
            errors.append(
                "release.json: index.signature is recorded but the bundle has no index.json.sig"
            )
        sig_path = rec_signature.get("path")
        if not isinstance(sig_path, str) or _basename_any(sig_path) != "index.json.sig":
            errors.append("release.json: index.signature.path does not name index.json.sig")
        if rec_signature.get("alg") != "ed25519":
            errors.append(
                f"release.json: index.signature.alg is {rec_signature.get('alg')!r}, expected 'ed25519'"
            )
        if rec_signature.get("signed") is not True:
            errors.append("release.json: index.signature.signed is not true")
    elif rec_signature is not None:
        errors.append("release.json: index.signature must be null or an object")
    elif has_sig:
        errors.append(
            "release.json: bundle contains index.json.sig but index.signature is null"
        )
    payload["index"] = payload_index


def _verify_release_record(
    record: dict[str, Any],
    contents: dict[str, bytes],
    rmod_entries: list[str],
    errors: list[str],
    payload: dict[str, Any],
    warnings: list[str],
) -> tuple[str | None, str | None, int | None]:
    """Validate the embedded ``release.json``; return actual ``(file, sha256, size)``."""
    if record.get("command") != "release":
        errors.append("release.json: command is not 'release'")
    if record.get("mode") != "pack":
        errors.append("release.json: mode is not 'pack'")
    if record.get("ok") is not True:
        errors.append("release.json: release is not marked ok")
    if record.get("errors") != []:
        errors.append("release.json: release errors must be an empty list")
    if "bundle" in record:
        errors.append(
            "release.json: the embedded release.json must not carry a 'bundle' record "
            "(the bundle's own sha256/size is recorded only in the published release.json next to the archive)"
        )

    mod = record.get("mod")
    mod_id: str | None = None
    mod_version: str | None = None
    if not isinstance(mod, dict):
        errors.append("release.json: mod record is missing")
    else:
        raw_id, raw_version = mod.get("id"), mod.get("version")
        if not isinstance(raw_id, str) or not raw_id:
            errors.append("release.json: mod.id is missing")
        else:
            mod_id = raw_id
        if not isinstance(raw_version, str) or not raw_version:
            errors.append("release.json: mod.version is missing")
        else:
            mod_version = raw_version
        if mod_id is not None and mod_version is not None:
            payload["mod"] = {"id": mod_id, "version": mod_version}

    actual_file: str | None = rmod_entries[0] if len(rmod_entries) == 1 else None
    actual_sha: str | None = None
    actual_size: int | None = None
    archive = record.get("archive")
    if not isinstance(archive, dict):
        errors.append("release.json: archive record is missing")
        return actual_file, actual_sha, actual_size

    raw_path = archive.get("path")
    base: str | None = None
    if not isinstance(raw_path, str) or not raw_path:
        errors.append("release.json: archive.path is missing")
    else:
        base = _basename_any(raw_path)
        problem = _flat_name_problem(base)
        if problem is not None:
            errors.append(f"release.json: unsafe archive.path {raw_path!r}: {problem}")
        elif not base.endswith(".rmod"):
            errors.append(f"release.json: archive.path does not name a .rmod file: {raw_path!r}")
        elif actual_file is not None and base != actual_file:
            errors.append(
                f"archive: release.json records {base!r} but the bundle contains {actual_file!r}"
            )
        elif base not in contents:
            errors.append(
                f"archive: release.json records {base!r} but the bundle has no such entry"
            )

    rec_sha = archive.get("sha256")
    rec_size = archive.get("size")
    rec_signed = archive.get("signed")
    rec_verified = archive.get("verified")
    if not isinstance(rec_sha, str) or _HEX64_RE.fullmatch(rec_sha) is None:
        errors.append("release.json: archive.sha256 is not a lowercase 64-hex sha256")
    if isinstance(rec_size, bool) or not isinstance(rec_size, int) or rec_size < 0:
        errors.append("release.json: archive.size is not a non-negative integer")
    if not isinstance(rec_signed, bool):
        errors.append("release.json: archive.signed is not a boolean")
    if not isinstance(rec_verified, bool):
        errors.append("release.json: archive.verified is not a boolean")
    if rec_verified is True and rec_signed is not True:
        errors.append("release.json: archive.verified=true requires archive.signed=true")

    if actual_file is not None and actual_file in contents:
        data = contents[actual_file]
        actual_sha = hashlib.sha256(data).hexdigest()
        actual_size = len(data)
        if (
            isinstance(rec_sha, str)
            and _HEX64_RE.fullmatch(rec_sha)
            and rec_sha != actual_sha
        ):
            errors.append(
                f"archive: release.json sha256 {rec_sha} does not match {actual_file!r} ({actual_sha})"
            )
        if (
            isinstance(rec_size, int)
            and not isinstance(rec_size, bool)
            and rec_size != actual_size
        ):
            errors.append(
                f"archive: release.json size {rec_size} does not match {actual_file!r} "
                f"({actual_size} bytes)"
            )

    payload["archive"] = {
        "file": actual_file or base,
        "sha256": rec_sha if isinstance(rec_sha, str) else None,
        "size": rec_size if isinstance(rec_size, int) and not isinstance(rec_size, bool) else None,
        "signed": rec_signed if isinstance(rec_signed, bool) else False,
        "verified": rec_verified if isinstance(rec_verified, bool) else False,
    }
    if rec_signed is True:
        warnings.append(
            "archive is signed (ed25519); --verify-archive checks the manifest only, not the signature "
            "(extract the .rmod and run `rmtool pack verify <rmod> --ed25519-pub <PUBLIC.pem>`)"
        )
        if rec_verified is not True:
            warnings.append(
                "archive signature was not independently verified at release time "
                "(release.json records archive.verified=false)"
            )

    _verify_index_artifacts(
        record,
        contents,
        actual_file,
        actual_sha,
        actual_size,
        errors,
        payload,
        warnings,
    )
    return actual_file, actual_sha, actual_size


def verify_bundle(path: Path) -> dict[str, Any]:
    """Verify a release bundle read-only; return a ``verify-archive`` payload.

    Raises :class:`ReleaseError` only when the input cannot be read at all
    (fatal, exit 2); a corrupt/invalid ZIP or any content problem is reported
    through ``ok: false`` + ``errors`` (exit 1).  Never writes anything and
    never runs upstream tools; Ed25519 signatures are checked for format only.
    """
    try:
        sha256, size = _hash_file(path)
    except OSError as exc:
        raise ReleaseError(f"cannot read --verify-archive file {path}: {exc}") from exc
    payload = _verify_payload_base(path, sha256, size)
    errors: list[str] = payload["errors"]
    warnings: list[str] = payload["warnings"]
    try:
        zf = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        errors.append(f"not a valid zip archive: {exc}")
        return payload
    except OSError as exc:
        raise ReleaseError(f"cannot open --verify-archive file {path}: {exc}") from exc

    names: list[str] = []
    contents: dict[str, bytes] = {}
    with zf:
        infos = zf.infolist()
        names = [info.filename for info in infos]
        payload["bundle"]["entries"] = sorted(names)
        seen: set[str] = set()
        for info in infos:
            name = info.filename
            if name in seen:
                errors.append(f"duplicate entry in bundle: {name!r}")
                continue
            seen.add(name)
            if info.is_dir():
                errors.append(f"directory entry in bundle: {name!r}")
                continue
            mode = info.external_attr >> 16
            if (mode & 0o170000) not in (0, 0o100000):
                errors.append(
                    f"non-regular entry in bundle: {name!r} (mode {oct(mode)}; "
                    "symlinks/devices are not allowed)"
                )
                continue
            if info.flag_bits & 0x1:
                errors.append(f"encrypted entry in bundle: {name!r}")
                continue
            problem = _flat_name_problem(name)
            if problem is not None:
                errors.append(f"unsafe entry name in bundle: {name!r}: {problem}")
                continue
            try:
                data = zf.read(info)
            except (
                zipfile.BadZipFile,
                zipfile.LargeZipFile,
                RuntimeError,
                NotImplementedError,
                OSError,
                zlib.error,
            ) as exc:
                errors.append(f"cannot read entry {name!r}: {exc}")
                continue
            if len(data) != info.file_size:
                errors.append(
                    f"entry {name!r}: size mismatch (header {info.file_size}, actual {len(data)} bytes)"
                )
            contents[name] = data

    names_set = set(names)
    for required in ("release.json", "RELEASE.md", BUNDLE_MANIFEST_NAME):
        if required not in names_set:
            errors.append(f"missing required entry in bundle: {required}")

    rmod_entries: list[str] = []
    for name in sorted(contents):
        if name in _BUNDLE_FIXED_ENTRIES:
            continue
        if name.endswith(".rmod"):
            rmod_entries.append(name)
        else:
            errors.append(f"unexpected entry in bundle: {name!r}")
    if len(rmod_entries) != 1:
        detail = f" ({', '.join(rmod_entries)})" if rmod_entries else ""
        errors.append(f"bundle must contain exactly one .rmod entry, found {len(rmod_entries)}{detail}")
    if "index.json.sig" in names_set and "index.json" not in names_set:
        errors.append("index.json.sig: present without index.json")

    if BUNDLE_MANIFEST_NAME in contents:
        manifest = contents[BUNDLE_MANIFEST_NAME]
        payload["bundle"]["manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
        manifest_errors, manifest_hashes = _parse_sha256sums(manifest)
        errors.extend(manifest_errors)
        # Compare the manifest with every entry present in the ZIP, including
        # ones that failed to read (those already carry a "cannot read entry"
        # error, and their checksum cannot be verified).
        expected_names = {name for name in names_set if name != BUNDLE_MANIFEST_NAME}
        for name in sorted(expected_names - set(manifest_hashes)):
            errors.append(f"{BUNDLE_MANIFEST_NAME}: no checksum for entry {name!r}")
        for name in sorted(set(manifest_hashes) - expected_names):
            errors.append(f"{BUNDLE_MANIFEST_NAME}: checksum for unknown entry {name!r}")
        for name in sorted(set(manifest_hashes) & expected_names & set(contents)):
            actual = hashlib.sha256(contents[name]).hexdigest()
            if manifest_hashes[name] != actual:
                errors.append(
                    f"{BUNDLE_MANIFEST_NAME}: sha256 mismatch for {name!r} "
                    f"(manifest {manifest_hashes[name]}, actual {actual})"
                )

    record: dict[str, Any] | None = None
    if "release.json" in contents:
        try:
            loaded = json.loads(contents["release.json"].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f"release.json: invalid JSON: {exc}")
        else:
            if isinstance(loaded, dict):
                record = loaded
            else:
                errors.append("release.json: expected a JSON object")
    if record is not None:
        _verify_release_record(record, contents, rmod_entries, errors, payload, warnings)

    payload["ok"] = not errors
    return payload


def _cross_check_mod_dir(mod_dir: Path, payload: dict[str, Any]) -> None:
    """Cross-check a verified bundle's recorded mod identity against ``MOD_DIR``."""
    mod = payload.get("mod")
    if not isinstance(mod, dict):
        return  # the embedded report is missing/invalid; errors already explain why
    meta = _manifest_identity(mod_dir)
    if not meta:
        payload["warnings"].append(
            f"MOD_DIR has no readable mod.ini; mod identity cross-check skipped: {mod_dir}"
        )
        return
    expected_id = meta.get("id")
    if expected_id and mod.get("id") != expected_id:
        payload["errors"].append(
            f"mod mismatch: release.json id {mod.get('id')!r} does not match "
            f"MOD_DIR id {expected_id!r} ({mod_dir})"
        )
    expected_version = meta.get("version")
    if expected_version and mod.get("version") != expected_version:
        payload["errors"].append(
            f"mod mismatch: release.json version {mod.get('version')!r} does not match "
            f"MOD_DIR version {expected_version!r} ({mod_dir})"
        )
    payload["ok"] = not payload["errors"]


def _verify_flag_conflicts(args: Any) -> list[str]:
    """Flags that make no sense together with ``--verify-archive``."""
    conflicts: list[str] = []
    if bool(getattr(args, "archive", False)):
        conflicts.append("--archive")
    if getattr(args, "archive_name", None) is not None:
        conflicts.append("--archive-name")
    if bool(getattr(args, "report_only", False)):
        conflicts.append("--report-only")
    if bool(getattr(args, "with_index", False)):
        conflicts.append("--with-index")
    if bool(getattr(args, "force", False)):
        conflicts.append("--force")
    if getattr(args, "key", None) is not None:
        conflicts.append("--key")
    if getattr(args, "pub", None) is not None:
        conflicts.append("--pub")
    if getattr(args, "siblings", None) is not None:
        conflicts.append("--siblings")
    if getattr(args, "out", None) is not None:
        conflicts.append("--out")
    return conflicts


def _resolve_verify_archive(raw: object) -> Path:
    text = "" if raw is None else str(raw).strip()
    if not text:
        raise ReleaseError("--verify-archive must name a file")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        path = path.resolve()
    except (OSError, RuntimeError):
        path = path.absolute()
    if not path.exists():
        raise ReleaseError(f"archive not found: {raw}")
    if not path.is_file():
        raise ReleaseError(f"archive is not a regular file: {raw}")
    return path


def _run_verify_archive(args: Any, as_json: bool) -> int:
    """Read-only ``--verify-archive`` mode; returns the process exit code."""
    try:
        conflicts = _verify_flag_conflicts(args)
        if conflicts:
            raise ReleaseError(
                "--verify-archive cannot be combined with " + ", ".join(conflicts)
            )
        path = _resolve_verify_archive(getattr(args, "verify_archive", None))
        raw_mod = getattr(args, "mod", None)
        mod_dir = _resolve_mod_dir(str(raw_mod)) if raw_mod not in (None, "") else None
        payload = verify_bundle(path)
        if mod_dir is not None:
            _cross_check_mod_dir(mod_dir, payload)
    except ReleaseError as exc:
        _print_error(str(exc))
        return 2
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_verify_text(payload))
    return 0 if payload["ok"] else 1


# --------------------------------------------------------------------------- human / markdown output


def _check_line(checks: dict[str, dict[str, Any]]) -> list[str]:
    check = checks["check"]
    audit = checks["audit"]
    inspect = checks["inspect"]
    locale = checks["locale"]
    deps = checks["deps"]

    ok_tag = "[OK]  "
    fail_tag = "[FAIL]"
    warn_tag = "[WARN]"
    na_tag = "[N/A] "

    lines: list[str] = []
    lines.append(
        f"  {ok_tag if check['ok'] else fail_tag} check:   {len(check['errors'])} error(s), {len(check['warnings'])} warning(s)"
    )
    audit_ok = audit["risk"] not in ("medium", "high") and not audit["errors"] and not audit["warnings"]
    hit_categories = sum(len(value) for value in audit["hits"].values() if isinstance(value, dict))
    lines.append(
        f"  {ok_tag if audit_ok else warn_tag} audit:   risk={audit['risk']} "
        f"({len(audit['errors'])} error(s), {len(audit['warnings'])} warning(s), {hit_categories} hit category(s))"
    )
    lines.append(
        f"  {ok_tag if inspect['ok'] else warn_tag} inspect: {len(inspect['errors'])} error(s), {len(inspect['warnings'])} warning(s)"
    )
    if locale["applicable"]:
        langs = ", ".join(locale["languages"]) or "none"
        details = [f"languages={langs}"]
        if locale["missing"]:
            details.append(f"missing={len(locale['missing'])}")
        if locale["empty"]:
            details.append(f"empty={len(locale['empty'])}")
        lines.append(
            f"  {ok_tag if locale['ok'] else fail_tag} locale:  {', '.join(details)}"
        )
    else:
        lines.append(f"  {na_tag} locale:  not applicable (no locales/ directory)")
    order = " -> ".join(deps["order"]) if deps["order"] else "none"
    lines.append(
        f"  {ok_tag if deps['ok'] else fail_tag} deps:    order={order}; {len(deps['issues'])} issue(s)"
    )
    return lines


def _archive_lines(payload: dict[str, Any]) -> list[str]:
    archive = payload.get("archive")
    if not isinstance(archive, dict):
        if payload.get("mode") == "report":
            return ["archive: none (report-only)"]
        return ["archive: none (nothing published)"]
    if archive["verified"]:
        signature = "signed (ed25519), verified with public key"
    elif archive["signed"]:
        signature = "signed (ed25519), signature not independently verified (no --pub)"
    else:
        signature = "unsigned"
    archive_path = Path(str(archive["path"]))
    lines = [
        f"archive: {archive['path']}",
        f"  sha256: {archive['sha256']}",
        f"  size: {archive['size']} bytes",
        f"  signature: {signature}",
        f"  reports: {archive_path.parent / 'release.json'}, {archive_path.parent / 'RELEASE.md'}",
    ]
    return lines


def _index_lines(payload: dict[str, Any]) -> list[str]:
    """Human summary lines for the ``--with-index`` record (none when absent)."""
    index = payload.get("index")
    if not isinstance(index, dict):
        return []
    entries = index.get("entries") if isinstance(index.get("entries"), list) else []
    lines = [f"index: {index.get('path')}"]
    lines.append(f"  mods: {index.get('count', 0)}")
    signature = index.get("signature")
    if isinstance(signature, dict):
        lines.append(
            f"  signature: {signature.get('path') or '?'} "
            f"({signature.get('alg') or 'ed25519'}, signed)"
        )
    else:
        lines.append("  signature: none")
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        signature = entry.get("signature") or ("none" if not entry.get("signed") else "?")
        lines.append(
            f"    - {entry.get('id', '?')} {entry.get('version', '?')} "
            f"({entry.get('file', '?')}, signed: {signature})"
        )
    lines.append(f"  upstream returncode: {index.get('returncode')}")
    return lines


def _bundle_lines(payload: dict[str, Any]) -> list[str]:
    """Human summary lines for the ``--archive`` release bundle (none when absent)."""
    bundle = payload.get("bundle")
    if not isinstance(bundle, dict):
        return []
    entries = bundle.get("entries") if isinstance(bundle.get("entries"), list) else []
    lines = [
        f"bundle: {bundle.get('path')}",
        f"  sha256: {bundle.get('sha256')}",
        f"  size: {bundle.get('size')} bytes",
        f"  entries: {len(entries)} ({', '.join(str(name) for name in entries) or 'none'})",
        f"  manifest: {bundle.get('manifest') or BUNDLE_MANIFEST_NAME} "
        f"(sha256 {bundle.get('manifest_sha256')})",
    ]
    return lines


def format_text(payload: dict[str, Any]) -> str:
    """Render the concise human checklist."""
    mod = payload["mod"]
    lines: list[str] = []
    lines.append(
        f"release: {mod['id']} {mod['version']} ({mod['kind']}, api {mod['api']}, game {mod['game']})"
    )
    lines.append(f"  dir: {mod['dir']}")
    mode = "report-only (no files written)" if payload["mode"] == "report" else "pack"
    lines.append(f"  mode: {mode}")
    lines.extend(_check_line(payload["checks"]))
    if payload["errors"]:
        lines.append("errors:")
        for message in payload["errors"]:
            lines.append(f"  - {message}")
    if payload["warnings"]:
        lines.append("warnings:")
        for message in payload["warnings"]:
            lines.append(f"  - {message}")
    lines.extend(_archive_lines(payload))
    lines.extend(_index_lines(payload))
    lines.extend(_bundle_lines(payload))
    lines.append("manual checklist:")
    for item in payload["manual_checklist"]:
        lines.append(f"  [ ] {item}")
    if payload["ok"]:
        suffix = "report-only" if payload["mode"] == "report" else "packed"
        lines.append(f"release: OK ({suffix})")
    else:
        count = len(payload["errors"])
        suffix = "; nothing written" if payload.get("archive") is None else ""
        lines.append(f"release: FAILED ({count} error(s){suffix})")
    return "\n".join(lines)


def format_verify_text(payload: dict[str, Any]) -> str:
    """Render the concise human summary for ``--verify-archive``."""
    bundle = payload.get("bundle") if isinstance(payload.get("bundle"), dict) else {}
    lines: list[str] = [f"verify-archive: {bundle.get('path') or '?'}"]
    if bundle.get("sha256"):
        lines.append(f"  sha256: {bundle.get('sha256')}")
    if bundle.get("size") is not None:
        lines.append(f"  size: {bundle.get('size')} bytes")
    entries = bundle.get("entries") if isinstance(bundle.get("entries"), list) else []
    lines.append(
        f"  entries: {len(entries)} ({', '.join(str(name) for name in entries) or 'none'})"
    )
    mod = payload.get("mod")
    if isinstance(mod, dict):
        lines.append(f"  mod: {mod.get('id')} {mod.get('version')}")
    archive = payload.get("archive")
    if isinstance(archive, dict):
        signature = "signed (ed25519)" if archive.get("signed") else "unsigned"
        lines.append(
            f"  archive: {archive.get('file')} (sha256 {archive.get('sha256')}, "
            f"{archive.get('size')} bytes, {signature})"
        )
    index = payload.get("index")
    if isinstance(index, dict):
        signature = "signed" if index.get("signed") else "unsigned"
        lines.append(
            f"  index: {index.get('file')} ({index.get('count')} mod(s), {signature})"
        )
    else:
        lines.append("  index: none")
    if payload["errors"]:
        lines.append("errors:")
        for message in payload["errors"]:
            lines.append(f"  - {message}")
    if payload["warnings"]:
        lines.append("warnings:")
        for message in payload["warnings"]:
            lines.append(f"  - {message}")
    if payload["ok"]:
        lines.append("verify-archive: OK")
    else:
        lines.append(f"verify-archive: FAILED ({len(payload['errors'])} error(s))")
    return "\n".join(lines)


def _risk_sorted(hits: dict[str, Any]) -> list[tuple[str, str, list[str]]]:
    rows: list[tuple[str, str, list[str]]] = []
    levels = [level for level in _RISK_ORDER if level in hits] + sorted(
        level for level in hits if level not in _RISK_ORDER
    )
    for level in levels:
        categories = hits.get(level)
        if not isinstance(categories, dict):
            continue
        for category in sorted(str(name) for name in categories):
            locations = categories.get(category)
            if isinstance(locations, list):
                rows.append((level, "%s / %s" % (level, category), [str(item) for item in locations]))
            else:
                rows.append((level, "%s / %s" % (level, category), [str(locations)]))
    return rows


def render_markdown(payload: dict[str, Any]) -> str:
    """Render the deterministic ``RELEASE.md`` checklist."""
    mod = payload["mod"]
    checks = payload["checks"]
    archive = payload.get("archive")
    lines: list[str] = []
    lines.append(f"# Release: {mod['id']} {mod['version']}")
    lines.append("")
    lines.append(
        f"Generated by {payload['tool']} (tool_version {payload['tool_version']}, command `rmtool release`). "
        "No timestamps: this report is deterministic for the same inputs."
    )
    lines.append("")
    lines.append("## Mod")
    lines.append("")
    lines.append(f"- id: `{mod['id']}`")
    lines.append(f"- name: {mod['name']}")
    lines.append(f"- version: `{mod['version']}`")
    lines.append(f"- kind: `{mod['kind']}`")
    lines.append(f"- api: `{mod['api']}`")
    lines.append(f"- game: `{mod['game']}`")
    lines.append(f"- directory: `{mod['dir']}`")
    lines.append(f"- audit risk: `{mod['risk'] if mod['risk'] is not None else 'unknown'}`")
    lines.append("")
    lines.append("## Archive")
    lines.append("")
    if not isinstance(archive, dict):
        lines.append("No archive was published by this run.")
    else:
        signed = "yes (ed25519)" if archive["signed"] else "no"
        if archive["verified"]:
            verified = "yes (ed25519 signature verified with the provided public key)"
        elif archive["signed"]:
            verified = "no (signature not independently verified; no public key was provided)"
        else:
            verified = "no (unsigned archive)"
        lines.append(f"- path: `{archive['path']}`")
        lines.append(f"- sha256: `{archive['sha256']}`")
        lines.append(f"- size: {archive['size']} bytes")
        lines.append(f"- signed: {signed}")
        lines.append(f"- verified: {verified}")
    lines.append("")
    index = payload.get("index")
    if isinstance(index, dict):
        index_entries = index.get("entries") if isinstance(index.get("entries"), list) else []
        index_ok = payload.get("ok") and index.get("returncode") == 0
        index_signature = index.get("signature")
        lines.append("## Index")
        lines.append("")
        lines.append(f"- path: `{index.get('path')}`")
        lines.append(f"- count: {index.get('count', 0)}")
        lines.append(f"- upstream returncode: `{index.get('returncode')}`")
        lines.append(f"- status: {'OK' if index_ok else 'FAILED (see Errors)'}")
        if isinstance(index_signature, dict):
            lines.append(
                f"- signature: `{index_signature.get('path')}` "
                f"(alg `{index_signature.get('alg') or 'ed25519'}`, signed)"
            )
        else:
            lines.append("- signature: none")
        if index_entries:
            lines.append("- entries:")
            for entry in index_entries:
                if not isinstance(entry, dict):
                    continue
                signed = entry.get("signature") or ("none" if not entry.get("signed") else "?")
                lines.append(
                    f"  - `{entry.get('id', '?')}` {entry.get('version', '?')} "
                    f"(`{entry.get('file', '?')}`, sha256 `{entry.get('sha256', '?')}`, signed: {signed})"
                )
        else:
            lines.append("- entries: none")
        install_line = (
            f"- install: `rmtool install \"{index.get('path')}\" \"{mod['id']}\" --dest runtime_mods` "
            "(add `--pub PUBLIC.pem` to verify a signed archive)"
        )
        if isinstance(index_signature, dict):
            install_line += (
                f"; add `--index-sig \"{index_signature.get('path')}\"` "
                "to verify the index signature"
            )
        lines.append(install_line)
        lines.append("")
    lines.append("## Validation summary")
    lines.append("")
    check = checks["check"]
    audit = checks["audit"]
    inspect = checks["inspect"]
    locale = checks["locale"]
    deps = checks["deps"]
    lines.append(
        f"- **check**: {'OK' if check['ok'] else 'FAIL'} - {len(check['errors'])} error(s), {len(check['warnings'])} warning(s)"
    )
    hit_categories = sum(len(value) for value in audit["hits"].values() if isinstance(value, dict))
    lines.append(
        f"- **audit**: risk=`{audit['risk']}` - {len(audit['errors'])} error(s), "
        f"{len(audit['warnings'])} warning(s), {hit_categories} hit category(s) (non-blocking)"
    )
    lines.append(
        f"- **inspect**: {'OK' if inspect['ok'] else 'WARN'} - {len(inspect['errors'])} error(s), {len(inspect['warnings'])} warning(s) (non-blocking)"
    )
    if locale["applicable"]:
        locale_bits = [f"languages: {', '.join(locale['languages']) or 'none'}"]
        locale_bits.append(f"missing: {', '.join(locale['missing']) or 'none'}")
        locale_bits.append(f"empty: {', '.join(locale['empty']) or 'none'}")
        lines.append(
            f"- **locale**: {'OK' if locale['ok'] else 'FAIL'} - {'; '.join(locale_bits)}"
        )
    else:
        lines.append("- **locale**: not applicable (no `locales/` directory)")
    order = " -> ".join(deps["order"]) if deps["order"] else "none"
    lines.append(
        f"- **deps**: {'OK' if deps['ok'] else 'FAIL'} - order: {order}; {len(deps['issues'])} issue(s)"
    )
    lines.append("")

    hit_rows = _risk_sorted(audit["hits"])
    if hit_rows:
        lines.append("## Audit hits")
        lines.append("")
        for _level, label, locations in hit_rows:
            lines.append(f"- **{label}**: {', '.join(locations)}")
        lines.append("")

    if payload["errors"]:
        lines.append("## Errors")
        lines.append("")
        for message in payload["errors"]:
            lines.append(f"- {message}")
        lines.append("")
    if payload["warnings"]:
        lines.append("## Warnings")
        lines.append("")
        for message in payload["warnings"]:
            lines.append(f"- {message}")
        lines.append("")

    lines.append("## Install steps")
    lines.append("")
    lines.append(
        "1. Verify the archive before installing: "
        "`python sdk/runtime-mod/rmod_pack.py verify <archive> [--ed25519-pub PUBLIC.pem]` "
        "(use the public key that matches the signing key)."
    )
    lines.append("2. Back up your save files, then close the game.")
    lines.append(
        f"3. Extract the archive and copy its `{mod['id']}/` folder into `<game>/runtime_mods/{mod['id']}` "
        "(or install it with `rmod_pack.py install INDEX <id> --dest runtime_mods`)."
    )
    lines.append(
        "4. Launch the game, open the F1 mod menu / conflict page to check conflicts and load order, "
        "then run a short in-game smoke test and review `log.txt`."
    )
    lines.append("")
    lines.append("## Manual in-game checklist")
    lines.append("")
    for item in payload["manual_checklist"]:
        lines.append(f"- [ ] {item}")
    lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------- entry point


def _prepare(args: Any) -> dict[str, Any]:
    mod_dir = _resolve_mod_dir(str(getattr(args, "mod", "") or ""))
    report_only = bool(getattr(args, "report_only", False))
    force = bool(getattr(args, "force", False))
    with_index = bool(getattr(args, "with_index", False))
    archive_bundle = bool(getattr(args, "archive", False))
    archive_name_flag = getattr(args, "archive_name", None)
    if with_index and report_only:
        raise ReleaseError(
            "--with-index requires pack mode: it cannot be combined with --report-only"
        )
    if archive_bundle and report_only:
        raise ReleaseError(
            "--archive requires pack mode: it cannot be combined with --report-only"
        )
    if archive_name_flag is not None and not archive_bundle:
        raise ReleaseError("--archive-name requires --archive")
    key = _optional_path(getattr(args, "key", None), "--key")
    pub = _optional_path(getattr(args, "pub", None), "--pub")
    if pub is not None and key is None:
        raise ReleaseError("--pub requires --key: provide the private key used to sign the archive")
    out_raw = getattr(args, "out", None)
    out = _resolve_out("dist" if out_raw is None else str(out_raw))
    siblings_raw = getattr(args, "siblings", None)
    siblings = _resolve_siblings(siblings_raw) if siblings_raw is not None else None
    archive = None
    bundle = None
    key_path = key if not report_only else None
    pub_path = pub if not report_only else None
    if not report_only:
        if key is not None and not key.is_file():
            raise ReleaseError(f"private key not found: {key}")
        if pub is not None and not pub.is_file():
            raise ReleaseError(f"public key not found: {pub}")
        if os.path.lexists(out) and not out.is_dir():
            raise ReleaseError(f"--out is not a directory: {out}")
        meta = _manifest_identity(mod_dir)
        archive = archive_name(meta, mod_dir)
        if archive_bundle:
            bundle = (
                _validate_bundle_name(archive_name_flag, archive_name=archive)
                if archive_name_flag is not None
                else default_bundle_name(meta, mod_dir)
            )
        targets = [out / archive, out / "release.json", out / "RELEASE.md"]
        if with_index:
            targets.append(out / "index.json")
            # A stale detached signature is treated like any other output: it
            # is refused without --force and removed before regeneration with
            # --force (see _publish).
            targets.append(out / "index.json.sig")
        if bundle is not None:
            targets.append(out / bundle)
        for target in targets:
            if os.path.lexists(target):
                if target.is_dir():
                    raise ReleaseError(f"output path is a directory: {target}")
                if not force:
                    raise ReleaseError(
                        f"output already exists: {target} (pass --force to overwrite)"
                    )
    return {
        "mod_dir": mod_dir,
        "report_only": report_only,
        "force": force,
        "key": key_path,
        "pub": pub_path,
        "out": out,
        "siblings": siblings,
        "archive_name": archive,
        "archive_bundle": archive_bundle,
        "bundle_name": bundle,
        "with_index": with_index,
        "json": bool(getattr(args, "json", False)),
    }


def run(args: Any, relink_resolver: Callable[[Any], RelinkRepo]) -> int:
    """Execute ``rmtool release``; returns the process exit code."""
    as_json = bool(getattr(args, "json", False))
    if getattr(args, "verify_archive", None) is not None:
        # Read-only verification: no Relink checkout, no output directory, no writes.
        return _run_verify_archive(args, as_json)
    try:
        context = _prepare(args)
    except ReleaseError as exc:
        _print_error(str(exc))
        return 2

    try:
        repo = relink_resolver(args)
    except RelinkError as exc:
        _print_error(str(exc))
        return 2

    try:
        payload = collect(repo, context["mod_dir"], siblings=context["siblings"])
    except ReleaseError as exc:
        _print_error(str(exc))
        return 2

    if context["report_only"]:
        return _emit(payload, as_json)

    payload["mode"] = "pack"
    if context["with_index"]:
        # The additive key is present exactly when --with-index was requested;
        # it stays null until indexing actually runs (e.g. if pack/verify fails).
        payload["index"] = None
    if context["archive_bundle"]:
        # Present exactly when --archive was requested; stays null until the
        # bundle is actually built (e.g. if validation/verify/index fails).
        payload["bundle"] = None
    if not payload["ok"]:
        return _emit(payload, as_json)

    if context["key"] is not None and context["pub"] is None:
        payload["warnings"].append(
            "signature not independently verified: the archive is signed with --key but no --pub was given"
        )
    try:
        _publish(
            repo,
            payload,
            mod_dir=context["mod_dir"],
            out=context["out"],
            key=context["key"],
            pub=context["pub"],
            force=context["force"],
            archive_name=str(context["archive_name"]),
            with_index=bool(context["with_index"]),
            archive_bundle=bool(context["archive_bundle"]),
            bundle_name=context["bundle_name"],
        )
    except _VerifyFailure as exc:
        payload["ok"] = False
        payload["archive"] = None
        if context["archive_bundle"]:
            payload["bundle"] = None
        payload["errors"].extend(exc.errors)
        return _emit(payload, as_json)
    except ReleaseError as exc:
        _print_error(str(exc))
        return 2
    return _emit(payload, as_json)


def _emit(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_text(payload))
    return 0 if payload["ok"] else 1
