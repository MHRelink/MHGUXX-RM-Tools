"""Build one Lua mod from a JSON list of declarations, publishing only on SDK success."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from . import content
from .content import ContentError, Declaration
from .relink import RelinkError, RelinkRepo

_METADATA = {"mod_id", "mod_name", "author", "mod_description"}
_MOD_TEXT_METADATA = ("mod_name", "author", "mod_description")
_COMMON = {"type", "id", "name", "description", "name_locales", "description_locales", "content_key"}
# The JSON field names follow the CLI. Reuse its scalar broadcast and per-level validation.
_LEVEL_FIELDS = {
    "attack": "attacks", "defense": "defenses", "kire_type": "kire_types",
    "kire_level": "kire_levels", "slots": "slots", "affinity": "affinities",
}
_FIELDS = {
    "item": {"icon_type", "rarity", "sell_price", "max_carry"},
    "armor": {"part", "model_id", "price", "defense", "shop"},
    "weapon": {"weapon_kind", "model_id", "price", "rarity"} | set(_LEVEL_FIELDS),
}


def add_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "batch", help="build one Lua content mod from a JSON specification and check before publishing",
        description='Example: {"mod_id":"kit","entries":[{"type":"item","id":5301,"name":"Seal"}]}',
    )
    parser.add_argument("spec", metavar="SPEC", help="UTF-8 JSON file with mod_id and a nonempty entries array")
    parser.add_argument("--out", required=True, metavar="DIR", help="parent directory of the new mod")
    parser.add_argument("--json", action="store_true", help="emit one JSON report including SDK diagnostics")
    return parser


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ContentError(f"duplicate JSON field {key!r}")
        obj[key] = value
    return obj


def _validate_fields(obj: dict[str, Any], allowed: set[str], required: set[str]) -> None:
    missing = sorted(required - obj.keys())
    unknown = sorted(obj.keys() - allowed)
    if missing:
        raise ContentError("missing field(s): " + ", ".join(missing))
    if unknown:
        raise ContentError("unknown field(s): " + ", ".join(unknown))
    for key, value in obj.items():
        if key in _METADATA or key in {"name", "description", "type", "content_key", "weapon_kind"}:
            if not isinstance(value, str) or "\x00" in value:
                raise ContentError(f"{key} must be a string without NUL")
            value.encode("utf-8")  # JSON escape sequences can produce isolated surrogate code points.
            if key in _MOD_TEXT_METADATA:
                content.validate_mod_metadata(key, value)
        elif key in {"name_locales", "description_locales"}:
            if not isinstance(value, dict):
                raise ContentError(f"{key} must be an object mapping language codes to strings")
            for text in value.values():
                if not isinstance(text, str) or "\x00" in text:
                    raise ContentError(f"{key} values must be strings without NUL")
                text.encode("utf-8")
        elif key in _LEVEL_FIELDS and isinstance(value, list):
            if not value or any(type(number) is not int for number in value):
                raise ContentError(f"{key} must be an integer or a nonempty integer array")
        elif key == "shop":
            if not isinstance(value, bool):
                raise ContentError("shop must be a boolean")
        elif key != "entries" and type(value) is not int:
            raise ContentError(f"{key} must be an integer")


def _entry(mod_id: str, raw: Any) -> Declaration:
    if not isinstance(raw, dict):
        raise ContentError("expected an object")
    row = raw.copy()
    kind = row.get("type")
    if kind not in content.TYPES:
        raise ContentError("type must be one of: " + ", ".join(content.TYPES))
    _validate_fields(row, _COMMON | _FIELDS[kind], {"type", "id"})
    row.pop("type")
    native_id = row.pop("id")
    for field, argument in _LEVEL_FIELDS.items():
        if field in row:
            row[argument] = row.pop(field)
    suffix = f"/{row.get('part', 0)}" if kind == "armor" else ""
    if "content_key" not in row:
        row["content_key"] = content.default_content_key(mod_id, f"{kind}/{native_id}{suffix}")
    return content.declaration(mod_id, ctype=kind, native_id=native_id, **row)


def read_spec(path: Path) -> tuple[dict[str, str], list[Declaration]]:
    spec = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_fields)
    if not isinstance(spec, dict):
        raise ContentError("expected a JSON object with mod_id and entries")
    _validate_fields(spec, _METADATA | {"entries"}, {"mod_id", "entries"})
    content.validate_mod_id(spec["mod_id"])
    rows = spec.pop("entries")
    if not isinstance(rows, list) or not rows:
        raise ContentError("entries must be a nonempty array")
    entries: list[Declaration] = []
    keys: dict[tuple[str, str], int] = {}
    slots: dict[tuple[str, int, int | None], int] = {}
    armor: dict[int, int] = {}
    for i, raw in enumerate(rows):
        try:
            entry = _entry(spec["mod_id"], raw)
            slot = (entry.ctype, entry.native_id, entry.part)
            key = (entry.ctype, entry.key)  # The SDK has a different registry per type.
            if slot in slots:
                raise ContentError(f"duplicate {entry.ctype} ID {entry.native_id} with entries[{slots[slot]}]")
            if key in keys:
                raise ContentError(f"duplicate content_key {entry.key!r} with entries[{keys[key]}]")
            if entry.ctype == "armor":
                first = armor.setdefault(entry.native_id, i)
                if first != i and entries[first].armor_series != entry.armor_series:
                    raise ContentError(
                        f"armor series {entry.native_id} must share model_id, price, defense and shop with entries[{first}]"
                    )
            keys[key] = slots[slot] = i
            entries.append(entry)
        except ContentError as exc:
            raise ContentError(f"entries[{i}]: {exc}") from exc
    return spec, entries


def _build(repo: RelinkRepo, spec: Path, root: Path) -> dict[str, Any]:
    metadata, entries = read_spec(spec)
    out = root / metadata["mod_id"]
    if os.path.lexists(out):
        raise ContentError(f"destination already exists: {out}")
    # Stage on the target filesystem and preserve the leaf name required by rmod_check.
    # If --out doesn't exist yet, defer creating it until the SDK accepts the mod.
    parent = next((p for p in (root, *root.parents) if p.exists()), root)
    with tempfile.TemporaryDirectory(prefix=".rmtool-content-", dir=str(parent)) as tmp:
        staged = content.write_mod(repo, Path(tmp), entries=entries, command="batch", **metadata)
        check = repo.run_tool("check", [str(staged)], capture=True)
        # rmod_check prints the staged path; after publishing it no longer
        # exists, so report diagnostics against the final output root instead.
        check_stdout = _rewrite_staging_paths(check.stdout, tmp, root)
        check_stderr = _rewrite_staging_paths(check.stderr, tmp, root)
        if check.returncode == 0:
            root.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(out):
                raise ContentError(f"destination already exists: {out}")
            staged.rename(out)
    return {
        "ok": check.returncode == 0,
        "mod_id": metadata["mod_id"],
        "output": str(out) if check.returncode == 0 else None,
        "entries": [
            {"type": e.ctype, "id": e.native_id, "content_key": e.key, **({"part": e.part} if e.part is not None else {})}
            for e in entries
        ],
        "check": {"returncode": check.returncode, "stdout": check_stdout, "stderr": check_stderr},
    }


def _rewrite_staging_paths(text: str | None, staging_root: str, root: Path) -> str | None:
    """Replace the temporary staging directory in SDK output with *root*.

    ``staged`` is always ``<staging_root>/<mod_id>``, so replacing the staging
    root prefix turns both the target path and any nested file paths into the
    final ``<root>/<mod_id>`` paths.  The resolved staging path is also
    handled in case the checker normalizes symlinks; normal output is
    returned unchanged.
    """
    if text is None or not staging_root:
        return text
    replacements = [(staging_root, str(root))]
    try:
        resolved = str(Path(staging_root).resolve())
    except OSError:
        resolved = staging_root
    if resolved != staging_root:
        replacements.append((resolved, str(root)))
    for old, new in replacements:
        text = text.replace(old, new)
    return text


def run(args: argparse.Namespace, relink: Callable[[argparse.Namespace], RelinkRepo]) -> int:
    try:
        if not args.out.strip():
            raise ContentError("--out must name a directory")
        try:
            spec = Path(args.spec).expanduser()
            root = Path(args.out).expanduser().absolute()
        except RuntimeError as exc:
            raise ContentError(str(exc)) from exc
        report = _build(relink(args), spec, root)
    except (ContentError, RelinkError, OSError, ValueError, RecursionError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"rmtool: error: {exc}", file=sys.stderr)
        return 2
    check = report["check"]
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        sys.stdout.write(check["stdout"])
        sys.stderr.write(check["stderr"])
        if report["ok"]:
            print(f"created {report['output']} ({len(report['entries'])} registrations)")
        else:
            print("rmtool: rmod_check failed, no mod written", file=sys.stderr)
    return int(check["returncode"])
