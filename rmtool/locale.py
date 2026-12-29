"""Localization helpers for RM API mods (M3).

Reads and compares ``locales/<lang>.ini`` files using the same conventions as
upstream ``rmod_check.py``: top-level ``key = value`` lines (equivalently the
default ``[mod]`` section), ``#``/``;`` comments, inline comments introduced by
whitespace + ``#``/``;``, languages ``en es zh ko ja fr de ru``.

Commands:
  ``locale report MOD_DIR``  compare all locale files against a reference
                             (default ``en``); exit 1 when issues are found.
  ``locale fill MOD_DIR``    append missing keys to target languages from the
                             reference; dry-run by default, ``--write`` writes,
                             ``--create`` creates absent target files.
"""

from __future__ import annotations

import errno
import os
import re
import stat
import tempfile
from contextlib import ExitStack
from pathlib import Path

#: Language codes accepted by upstream rmod_check.py (LANGS).
LANGS = ("en", "es", "zh", "ko", "ja", "fr", "de", "ru")

_INLINE_COMMENT = re.compile(r"\s[#;]")

#: ``os.link`` errors that mean the filesystem cannot create hard links (FAT,
#: exFAT, some network/FUSE mounts).  Other errors (EEXIST, EACCES, ENOSPC,
#: ...) still fail normally.
_HARDLINK_UNSUPPORTED = {
    code
    for code in (
        getattr(errno, "EXDEV", None),
        getattr(errno, "EPERM", None),
        getattr(errno, "EOPNOTSUPP", None),
        getattr(errno, "ENOTSUP", None),
        getattr(errno, "ENOSYS", None),
    )
    if code is not None
}


class LocaleError(RuntimeError):
    """Fatal problem: missing mod/locales, bad reference/target language, I/O."""


def parse_locale(text: str) -> dict:
    """Parse one locale file following upstream rmod_check.parse_ini_sections.

    Returns keys (default/mod section), ignored sections, parse errors and
    duplicate key occurrences.  Values are stripped and inline comments removed.
    """
    keys: dict[str, str] = {}
    key_lines: dict[str, int] = {}
    dupes: list[str] = []
    errors: list[str] = []
    sections: dict[str, dict[str, str]] = {}
    cur = "mod"
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("["):
            if not line.endswith("]") or len(line) < 3:
                errors.append(f"line {lineno}: bad section header")
                continue
            cur = line[1:-1].strip()
            sections.setdefault(cur, {})
            continue
        if "=" not in line:
            errors.append(f"line {lineno}: expected key = value")
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = _INLINE_COMMENT.split(value.strip(), maxsplit=1)[0].strip()
        if not key:
            errors.append(f"line {lineno}: empty key")
            continue
        if cur != "mod":
            sections.setdefault(cur, {})[key] = value
            continue
        if key in keys:
            dupes.append(f"{key} (line {lineno}, previously line {key_lines[key]})")
        keys[key] = value
        key_lines[key] = lineno
    return {"lines": key_lines, "last_section": cur, "keys": keys, "sections": sections, "duplicates": dupes, "errors": errors}


def _parse_langs(value: str | None) -> list[str] | None:
    if value is None:
        return None
    langs: list[str] = []
    for item in value.split(","):
        lang = item.strip()
        if not lang:
            continue
        if lang not in LANGS:
            raise LocaleError(f"unknown language '{lang}' (allowed: {', '.join(LANGS)})")
        if lang not in langs:
            langs.append(lang)
    if not langs:
        raise LocaleError("expected at least one language code")
    return langs


def _locale_files(mod_dir: Path) -> tuple[list[str], list[str]]:
    if not mod_dir.is_dir():
        raise LocaleError(f"mod directory not found: {mod_dir}")
    loc_dir = mod_dir / "locales"
    if not loc_dir.is_dir():
        raise LocaleError(f"locales directory not found: {loc_dir}")
    known: list[str] = []
    unknown: list[str] = []
    for path in sorted(loc_dir.glob("*.ini")):
        if path.stem in LANGS:
            if path.stem not in known:
                known.append(path.stem)
        else:
            unknown.append(path.name)
    return known, unknown


def _read_file(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise LocaleError(f"{path}: not valid UTF-8") from exc
    except OSError as exc:
        raise LocaleError(f"cannot read {path}: {exc}") from exc


def report(mod_dir: str | Path, *, ref: str = "en", langs: str | None = None) -> tuple[dict, int]:
    """Compare locale files against ``ref``; returns (report dict, exit code)."""
    mod = Path(mod_dir)
    if ref not in LANGS:
        raise LocaleError(f"unknown reference language '{ref}' (allowed: {', '.join(LANGS)})")
    expected_extra = _parse_langs(langs)
    present, unknown = _locale_files(mod)
    errors: list[str] = []
    warnings: list[str] = []
    for name in unknown:
        errors.append(f"locales/{name}: unknown language (allowed: {', '.join(LANGS)})")
    if ref not in present:
        errors.append(f"reference language '{ref}' not found under {mod / 'locales'}")
        ref_keys: list[str] = []
        ref_parsed = {"keys": {}}
    else:
        ref_text = _read_file(mod / "locales" / f"{ref}.ini")
        ref_parsed = parse_locale(ref_text)
        ref_keys = list(ref_parsed["keys"])
        for err in ref_parsed["errors"]:
            errors.append(f"locales/{ref}.ini: {err}")
        for dup in ref_parsed["duplicates"]:
            errors.append(f"locales/{ref}.ini: duplicate key {dup}")
    expected = list(expected_extra) if expected_extra is not None else [ref] + [lang for lang in present if lang != ref]
    if ref not in expected:
        expected.insert(0, ref)
    missing_languages = [lang for lang in expected if lang not in present]
    for lang in missing_languages:
        errors.append(f"locales/{lang}.ini: missing (expected language)")

    files: dict[str, dict] = {}
    all_clean = not errors
    for lang in present:
        parsed = ref_parsed if lang == ref else parse_locale(_read_file(mod / "locales" / f"{lang}.ini"))
        keys = parsed["keys"]
        order = list(keys)
        missing = [k for k in ref_keys if k not in keys]
        extra = [k for k in order if k not in ref_keys]
        empty = [k for k in order if keys[k] == ""]
        dupes = parsed["duplicates"]
        ignored_sections = sorted(parsed["sections"])
        if lang != ref:
            for err in parsed["errors"]:
                errors.append(f"locales/{lang}.ini: {err}")
            for dup in dupes:
                errors.append(f"locales/{lang}.ini: duplicate key {dup}")
            if missing:
                errors.append(f"locales/{lang}.ini: missing {len(missing)} key(s): {', '.join(missing)}")
        if empty:
            errors.append(f"locales/{lang}.ini: empty value for {len(empty)} key(s): {', '.join(empty)}")
        if ignored_sections:
            warnings.append(
                f"locales/{lang}.ini: section(s) {', '.join('[' + s + ']' for s in ignored_sections)} are ignored by rmod_check locale checks"
            )
        if missing or empty or dupes or parsed["errors"]:
            all_clean = False
        files[lang] = {
            "path": str(mod / "locales" / f"{lang}.ini"),
            "keys": len(keys),
            "missing": missing,
            "extra": extra,
            "empty": empty,
            "duplicates": dupes,
            "parse_errors": parsed["errors"],
        }

    data = {
        "tool": "rmtool",
        "command": "locale report",
        "mod": str(mod),
        "reference": ref,
        "languages": present,
        "expected": expected,
        "missing_languages": missing_languages,
        "unknown_files": unknown,
        "key_count": len(ref_keys),
        "files": files,
        "ok": all_clean,
        "errors": errors,
        "warnings": warnings,
    }
    return data, (0 if all_clean else 1)


def _check_path(path: Path) -> None:
    # A Windows junction is a reparse point, but is_symlink() may be false.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise LocaleError(f"refusing linked locale path: {path}")


def _publish_new_file(tmp: Path, path: Path) -> None:
    """Create *path* from staged *tmp* without replacing an existing path.

    POSIX uses an atomic hard link (no-clobber, full content visible at once).
    Filesystems without hard-link support fall back to an exclusive create
    (``O_EXCL``) followed by writing the staged bytes: a concurrently created
    destination still fails with ``FileExistsError`` instead of being
    overwritten, and a partial write is removed again before the error is
    propagated so rollback sees no half-written locale file.
    """
    try:
        os.link(tmp, path)
        return
    except OSError as exc:
        if exc.errno not in _HARDLINK_UNSUPPORTED:
            raise
    data = tmp.read_bytes()
    mode = stat.S_IMODE(tmp.stat().st_mode)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    complete = False
    try:
        try:
            handle = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            handle.write(data)
        complete = True
    finally:
        if not complete:
            # Only remove a partial file that still looks like our own write;
            # leave a concurrent writer's content untouched.
            try:
                partial = path.read_bytes()
            except OSError:
                partial = None
            if partial is not None and data.startswith(partial):
                try:
                    path.unlink()
                except OSError:
                    pass


def _apply(pending: dict[Path, tuple[str | None, str]]) -> None:
    """Stage every file first. Recheck previews before replacing and undo on I/O failure."""
    recovery: set[Path] = set()

    def discard(tmp: Path) -> None:
        if tmp not in recovery:
            tmp.unlink(missing_ok=True)

    with ExitStack() as cleanup:
        def stage(path: Path, text: str) -> Path:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
                tmp = Path(f.name)
                cleanup.callback(discard, tmp)
                f.write(text.encode("utf-8"))
            if path.exists():
                mode = stat.S_IMODE(path.stat().st_mode)
                if not mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
                    raise LocaleError(f"read-only locale: {path}")
                tmp.chmod(mode)
            return tmp

        staged = {p: (stage(p, new), stage(p, old) if old is not None else None)
                  for p, (old, new) in pending.items()}
        done: list[Path] = []
        try:
            for path, (tmp, backup) in staged.items():
                _check_path(path.parent.parent)
                _check_path(path.parent)
                _check_path(path)
                if backup is None:
                    # Windows rename cannot replace a newly appeared destination.
                    if os.name == "nt":
                        tmp.rename(path)
                    else:
                        _publish_new_file(tmp, path)
                else:
                    if _read_file(path) != pending[path][0]:
                        raise LocaleError(f"file changed during fill: {path}")
                    tmp.replace(path)
                done.append(path)
        except (OSError, LocaleError) as exc:
            failed: list[str] = []
            for path in reversed(done):
                try:
                    _check_path(path.parent.parent)
                    _check_path(path.parent)
                    _check_path(path)
                    if _read_file(path) != pending[path][1]:
                        raise LocaleError("file changed")
                    backup = staged[path][1]
                    if backup is None:
                        path.unlink()
                    else:
                        backup.replace(path)
                except (OSError, LocaleError):
                    # Preserve the original separately when another process has
                    # changed the target and automatic restoration is unsafe.
                    backup = staged[path][1]
                    if backup is not None:
                        recovery.add(backup)
                        failed.append(f"{path} (original saved in {backup})")
                    else:
                        failed.append(str(path))
            if failed:
                raise LocaleError(f"{exc} (could not roll back: {', '.join(failed)})") from exc
            raise


def fill(
    mod_dir: str | Path,
    *,
    ref: str = "en",
    to: str | None = None,
    write: bool = False,
    create: bool = False,
    replace_empty: bool = False,
) -> tuple[dict, int]:
    """Append missing keys from ``ref`` to target locales; dry-run unless write."""
    mod = Path(mod_dir)
    if ref not in LANGS:
        raise LocaleError(f"unknown reference language '{ref}' (allowed: {', '.join(LANGS)})")
    targets = _parse_langs(to)
    _check_path(mod)
    _check_path(mod / "locales")
    _check_path(mod / "locales" / f"{ref}.ini")
    present, unknown = _locale_files(mod)
    if unknown:
        raise LocaleError("unknown language file(s): " + ", ".join(unknown))
    if ref not in present:
        raise LocaleError(f"reference language '{ref}' not found under {mod / 'locales'}")
    ref_text = _read_file(mod / "locales" / f"{ref}.ini")
    ref_parsed = parse_locale(ref_text)
    if ref_parsed["errors"]:
        raise LocaleError(f"locales/{ref}.ini: " + "; ".join(ref_parsed["errors"]))
    if ref_parsed["duplicates"]:
        raise LocaleError(f"locales/{ref}.ini: duplicate key {ref_parsed['duplicates'][0]}")
    ref_keys = list(ref_parsed["keys"])
    ref_values = ref_parsed["keys"]
    if targets is None:
        targets = [lang for lang in present if lang != ref]
    elif ref in targets:
        targets = [lang for lang in targets if lang != ref]

    if any(not v for v in ref_values.values()):
        raise LocaleError(f"locales/{ref}.ini: empty reference value(s)")
    pending: dict[Path, tuple[str | None, str]] = {}
    changes: dict[str, dict] = {}
    values: dict[str, str] = {}
    for lang in targets:
        target_path = mod / "locales" / f"{lang}.ini"
        _check_path(target_path)
        exists = target_path.is_file()
        if not exists and target_path.exists():
            raise LocaleError(f"not a regular locale file: {target_path}")
        change = {"status": "clean", "added": [], "replaced": [], "created": False}
        changes[lang] = change
        if not exists and not create:
            change["status"] = "skipped-missing"
            continue
        text = _read_file(target_path) if exists else ""
        parsed = parse_locale(text)
        if parsed["errors"]:
            raise LocaleError(f"locales/{lang}.ini: " + "; ".join(parsed["errors"]))
        if parsed["duplicates"]:
            raise LocaleError(f"locales/{lang}.ini: duplicate key {parsed['duplicates'][0]}")
        missing = [k for k in ref_keys if k not in parsed["keys"]]
        replaced = [k for k in ref_keys if replace_empty and parsed["keys"].get(k) == ""]
        if not missing and not replaced:
            continue
        eol = re.search(r"\r\n|\n|\r", text)
        newline = eol.group() if eol else "\n"
        lines = text.splitlines(keepends=True)
        for key in replaced:
            i = parsed["lines"][key] - 1
            line = lines[i].rstrip("\r\n")
            lines[i] = line + ("" if line.endswith((" ", "\t")) else " ") + ref_values[key] + lines[i][len(line):]
        if missing:
            if text and not text.endswith(("\r", "\n")):
                lines.append(newline)
            if parsed["last_section"] != "mod":
                lines.append("[mod]" + newline)
            lines.append(f"# TODO translate: filled from {ref}.ini by `rmtool locale fill`" + newline)
            lines.extend(f"{key} = {ref_values[key]}{newline}" for key in missing)
        values.update({key: ref_values[key] for key in missing + replaced})
        pending[target_path] = (text if exists else None, "".join(lines))
        status = ("updated" if exists else "created") if write else ("would-update" if exists else "would-create")
        change.update(status=status, added=missing, replaced=replaced, created=not exists)

    if write and pending:
        try:
            _apply(pending)
        except OSError as exc:
            raise LocaleError(f"cannot write locales: {exc}") from exc
    data = {
        "tool": "rmtool",
        "command": "locale fill",
        "mod": str(mod),
        "reference": ref,
        "targets": targets,
        "write": write,
        "create": create,
        "changes": changes,
        "values": values,
        "replace_empty": replace_empty,
        "changed": write and bool(pending),
        "ok": True,
    }
    return data, 0
