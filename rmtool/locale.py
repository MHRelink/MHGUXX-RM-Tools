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

import re
from pathlib import Path

#: Language codes accepted by upstream rmod_check.py (LANGS).
LANGS = ("en", "es", "zh", "ko", "ja", "fr", "de", "ru")

_INLINE_COMMENT = re.compile(r"\s[#;]")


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
    return {"keys": keys, "sections": sections, "duplicates": dupes, "errors": errors}


def _parse_langs(value: str | None) -> list[str] | None:
    if value is None or not value.strip():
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
    return langs or None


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
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise LocaleError(f"{path}: not valid UTF-8") from exc
    except OSError as exc:
        raise LocaleError(f"cannot read {path}: {exc}") from exc


def _key_order(text: str) -> list[str]:
    """Keys of the default/mod section in file order (ignores other sections)."""
    order: list[str] = []
    seen: set[str] = set()
    cur = "mod"
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("["):
            cur = line[1:-1].strip() if line.endswith("]") and len(line) >= 3 else ""
            continue
        if cur != "mod" or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if key and key not in seen:
            seen.add(key)
            order.append(key)
    return order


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
        ref_keys = _key_order(ref_text)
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
        text = _read_file(mod / "locales" / f"{lang}.ini")
        parsed = parse_locale(text)
        keys = parsed["keys"]
        order = _key_order(text)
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


def fill(
    mod_dir: str | Path,
    *,
    ref: str = "en",
    to: str | None = None,
    write: bool = False,
    create: bool = False,
) -> tuple[dict, int]:
    """Append missing keys from ``ref`` to target locales; dry-run unless write."""
    mod = Path(mod_dir)
    if ref not in LANGS:
        raise LocaleError(f"unknown reference language '{ref}' (allowed: {', '.join(LANGS)})")
    targets = _parse_langs(to)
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
    ref_keys = _key_order(ref_text)
    ref_values = ref_parsed["keys"]
    if targets is None:
        targets = [lang for lang in present if lang != ref]
    elif ref in targets:
        targets = [lang for lang in targets if lang != ref]

    changes: dict[str, dict] = {}
    for lang in targets:
        target_path = mod / "locales" / f"{lang}.ini"
        exists = target_path.is_file()
        if not exists and not create:
            changes[lang] = {"status": "skipped-missing", "added": [], "created": False}
            continue
        if exists:
            text = _read_file(target_path)
            parsed = parse_locale(text)
            if parsed["errors"]:
                raise LocaleError(f"locales/{lang}.ini: " + "; ".join(parsed["errors"]))
            existing = set(parsed["keys"])
        else:
            text = ""
            existing = set()
        missing = [k for k in ref_keys if k not in existing]
        if not missing:
            changes[lang] = {"status": "clean", "added": [], "created": False}
            continue
        lines: list[str] = []
        if text and not text.endswith("\n"):
            text += "\n"
        if missing:
            if not text.strip() or not exists:
                lines.append(f"# TODO translate: filled from {ref}.ini by `rmtool locale fill`")
            else:
                lines.append("")
                lines.append(f"# TODO translate: filled from {ref}.ini by `rmtool locale fill`")
        for key in missing:
            lines.append(f"{key} = {ref_values[key]}")
        new_text = text + "\n".join(lines) + "\n"
        if write:
            target_path.write_text(new_text, encoding="utf-8", newline="\n")
            status = "created" if not exists else "updated"
        else:
            status = "would-create" if not exists else "would-update"
        changes[lang] = {"status": status, "added": missing, "created": not exists}

    planned = any(change["added"] for change in changes.values())
    data = {
        "tool": "rmtool",
        "command": "locale fill",
        "mod": str(mod),
        "reference": ref,
        "targets": targets,
        "write": write,
        "create": create,
        "changes": changes,
        "changed": write and planned,
        "ok": True,
    }
    return data, 0
