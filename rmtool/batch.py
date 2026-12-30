"""Build one Lua mod from a JSON list of content declarations, publishing only on SDK success.

Supports item/armor/weapon, static/custom style, metadata-only
quest/map/monster/recipe, native quest/map/recipe rows (batch-only for
native recipes: they need a native weapon in the same batch), native ``amulet``
bundles and RM content presets (``effect_preset``/``trait_preset``); armor
entries may bind presets/templates through ``effects``/``traits``.
Custom offline ``town`` entries (``{"type": "town", "key": ..., "name": ...,
"carrier": ...}``) are merged into one ``towns`` batch submitted directly via
``rm.register_content``; optional top-level/CLI ``assets_dir`` pre-checks the
author-provided private archives.  Town entries accept no other fields.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from . import content
from .content import ContentError, Declaration
from .relink import RelinkError, RelinkRepo

_METADATA = {"mod_id", "mod_name", "author", "mod_description", "assets_dir"}
_MOD_TEXT_METADATA = ("mod_name", "author", "mod_description")
_COMMON = {"type", "id", "name", "description", "name_locales", "description_locales", "content_key"}
# Style entries have no native integer ID; ``_style_entry`` resolves their content key before
# validating the remaining fields.  ``_STYLE_ALLOWED`` is what remains after ``id``/``key`` are
# consumed (``key`` is a style-only alias for ``content_key``).
_STYLE_FIELDS = {
    "base", "kinds", "art_slots", "arts", "style_id",
    "custom", "controller", "controller_input", "moves", "hunter_arts", "motion_banks", "sync",
}
_STYLE_ALLOWED = (_COMMON - {"id"}) | _STYLE_FIELDS
# A style ``id`` slug is lowercased into ``<mod-id-lower>:style/<slug>``; it never contains ':'.
_STYLE_SLUG_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,47}")
# The JSON field names follow the CLI. Reuse its scalar broadcast and per-level validation.
_LEVEL_FIELDS = {
    "attack": "attacks", "defense": "defenses", "kire_type": "kire_types",
    "kire_level": "kire_levels", "slots": "slots", "affinity": "affinities",
}
_FIELDS = {
    # ``effects``/``traits`` are accepted by the field checker so the builder can
    # report the schema-specific "item has no bindings" error (backend JsonItemEntry
    # has deny_unknown_fields and no effects/traits; items are not equipment targets).
    "item": {"icon_type", "rarity", "sell_price", "max_carry", "effects", "traits"},
    "armor": {"part", "model_id", "price", "defense", "shop", "effects", "traits"},
    "weapon": {"weapon_kind", "model_id", "price", "rarity", "effects", "traits"} | set(_LEVEL_FIELDS),
}

#: Native bundle/preset entry types: no native integer ID, no catalog metadata.
_AMULET_FIELDS = {"type", "content_key", "key", "native"}
_PRESET_FIELDS = {"type", "content_key", "key", "template", "preset", "params"}

# New metadata/native declaration types (no legacy native integer ID; map/quest/recipe
# accept a native row under ``native``).
_NEW_COMMON = {"type", "name", "description", "name_locales", "description_locales", "content_key", "key"}
_NEW_META_COMMON = set(content.META_NUM_RANGES) | set(content.META_STR_FIELDS) | {"content_id"}
_NEW_META_RECIPE = _NEW_META_COMMON | {"target", "item", "materials"}
_NEW_NATIVE_KEYS = {
    "map": set(content.NATIVE_MAP_FIELDS),
    "quest": set(content.NATIVE_QUEST_FIELDS),
    "recipe": set(content.NATIVE_RECIPE_FIELDS),
    "monster": set(),
}
_NEW_FIELD_TYPES = {
    "content_id": "int",
    "target": "str",
    "item": "item",
    "materials": "list",
    "group": "list",
    "names": "list",
    "unlock": "dict",
    "prowler": "bool",
    "required_species": "species",
    "required_map": "int",
    "player_start_area": "int",
    "to": "str",
    "level": "int",
}


def add_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "batch", help="build one Lua content mod from a JSON specification and check before publishing",
        description=(
            'Example: {"mod_id": "kit", "entries": [{"type": "item", "id": 5301, "name": "Seal"}, '
            '{"type": "style", "name": "Valor LS", "base": "valor", "kinds": ["ls"]}]}. '
            "Entry types: item, armor, weapon, style. item/armor/weapon require an integer native id. "
            "Style entries have no native id: content_key (or the key alias) gives a full namespace:path key; "
            "a string id slug is lowercased and appended as <mod>:style/<slug>; omitting all three uses "
            "<mod>:style/<n> (n is the 1-based style occurrence in entries), where <mod> is the lowercased mod id. "
            "Style fields: "
            "name/name_locales, description/description_locales, base (name or 0..5), kinds (alias, 7..21 or array), "
            "art_slots (0..3), arts (ID or array, 0..65535), style_id (10..65535); base/kinds default to guild/gs "
            '(pass null, "" or [] to omit them); optional fields accept null to omit. '
            "Custom styles add custom (true), controller (stock|swap_x_a|registered), controller_input "
            "(stock|swap_x_a, only with registered), moves/hunter_arts (arrays), motion_banks (array of "
            "player\\mot\\ paths), sync (1..3); custom styles require style_id, art_slots and exactly one kind. "
            "Additional entry types: quest, map, monster, recipe. They are metadata-only unless a native row is given "
            'under "native": map {id, areas, names?}; quest {quest_id, category, star, group, ...}; recipe '
            "{kind, target, materials, level?, to?} (recipe native needs a native weapon entry in the same batch). "
            "Monster native rows are not supported (metadata-only). Metadata fields: content_id (0x100..0xffff), "
            "category/slot/size/kind, base_id/rarity/price/slots/level/defense/attack/duration/count/grade/rank/stack; "
            "metadata recipe requires kind (shop|forge|upgrade|derive) plus optional target/item/price/materials. "
            "Native bundle type: amulet with native {tiers, skill_pools, slot_pools} (tier id 11..255, tier name/details/"
            "price/rarity; skill pool 0..7 with pool/skill_type/min_value/max_value; slot pool 0..3 with exactly 4 probs "
            "summing <= 100; multiple amulet entries merge into one amulets object). Content preset types: effect_preset, "
            "trait_preset: content_key/key (or default <mod>:<type>/<n>) is the preset name; template xor preset "
            "(builtin mhgu:* templates or provider mod names); optional non-empty params object; multiple entries merge "
            "into one effect_presets/trait_presets map. Armor entries accept optional effects/traits arrays of "
            "preset/template name strings or {template, preset, params} objects (effect strings are presets; trait "
            "strings are trait presets first, then templates); native weapon entries also accept effects/traits "
            "(emitted on a raw weapons row via mhgu.native_rows, with inline weapon_piece claim/content_meta); item "
            "entries reject effects/traits (GU JsonItemEntry has no binding fields and items are not equipment targets). "
            "Additional type: town (custom offline GU town) with key/name/carrier/npc; all town entries merge into one "
            "towns batch submitted directly via rm.register_content, before mhgu.finalize(); optional top-level "
            "assets_dir or --assets-dir pre-checks the required private archives under "
            "romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]} (presence only; never created/copied)."
        ),
    )
    parser.add_argument(
        "spec", metavar="SPEC",
        help="UTF-8 JSON file with mod_id and a nonempty entries array (item/armor/weapon/style); also quest/map/monster/recipe",
    )
    parser.add_argument("--out", required=True, metavar="DIR", help="parent directory of the new mod")
    parser.add_argument("--json", action="store_true", help="emit one JSON report including SDK diagnostics")
    parser.add_argument(
        "--assets-dir", metavar="DIR",
        help="town batches only: pre-check that the required private town archives exist under DIR "
             "(accepted roots: mod root, romfs/, nativeNX/, arc/, rtown/, the rtown/<mod_id>/ folder or the single "
             "town folder; presence only, no files are created). Overrides top-level assets_dir. Missing files fail "
             "before any mod is written.",
    )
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
        elif key in _STYLE_FIELDS:
            _validate_style_value(key, value)
        elif key in _LEVEL_FIELDS and isinstance(value, list):
            if not value or any(type(number) is not int for number in value):
                raise ContentError(f"{key} must be an integer or a nonempty integer array")
        elif key == "shop":
            if not isinstance(value, bool):
                raise ContentError("shop must be a boolean")
        elif key in {"effects", "traits"}:
            if value is None:
                continue
            if not isinstance(value, list):
                raise ContentError(f"{key} must be an array of binding names/objects or null: {value!r}")
            for index, item in enumerate(value, 1):
                item_label = f"{key}[{index}]"
                if isinstance(item, str):
                    if "\x00" in item:
                        raise ContentError(f"{item_label} must not contain NUL")
                    continue
                if not isinstance(item, dict):
                    raise ContentError(
                        f"{item_label} must be a preset/template name string or a {{template|preset, params?}} "
                        f"object: {item!r}"
                    )
                unknown = sorted(set(item) - set(content.BINDING_FIELDS))
                if unknown:
                    raise ContentError(
                        f"{item_label}: unknown field(s): {', '.join(unknown)} "
                        f"(allowed: {', '.join(sorted(content.BINDING_FIELDS))})"
                    )
                for field in ("template", "preset"):
                    if field in item and item[field] is not None and not isinstance(item[field], str):
                        raise ContentError(f"{item_label}.{field} must be a string or null: {item[field]!r}")
                if "params" in item and item["params"] is not None and not isinstance(item["params"], dict):
                    raise ContentError(f"{item_label}.params must be an object or null: {item['params']!r}")
        elif key != "entries" and type(value) is not int:
            raise ContentError(f"{key} must be an integer")


def _validate_style_value(key: str, value: Any) -> None:
    """Type-check a style field; ``content.declaration`` validates names and ranges.

    JSON values use native JSON types (numbers, strings, arrays, null).  ``null`` leaves an
    optional field unset; ``base``/``kinds`` also accept an empty string (or an empty ``kinds``
    array) to omit the ``guild``/``gs`` defaults, matching ``content new --base ""``/``--kinds ""``.
    """
    if value is None:
        return
    if key == "base":
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ContentError(
                "base must be a style base name (guild, striker, alchemy, aerial, adept, valor), "
                f"an integer 0..5, or null: {value!r}"
            )
    elif key == "kinds":
        if isinstance(value, bool) or not isinstance(value, (str, int, list)):
            raise ContentError(
                f"kinds must be a hunter-kind alias, an integer 7..21, an array of those, or null: {value!r}"
            )
        if isinstance(value, list) and any(isinstance(item, bool) or not isinstance(item, (str, int)) for item in value):
            raise ContentError(f"kinds array values must be hunter-kind aliases or integers 7..21: {value!r}")
    elif key == "arts":
        if isinstance(value, bool) or not isinstance(value, (int, list)):
            raise ContentError(f"arts must be a Hunter Art ID 0..65535, an array of those, or null: {value!r}")
        if isinstance(value, list) and any(type(item) is not int for item in value):
            raise ContentError(f"arts array values must be integers 0..65535: {value!r}")
    elif key == "custom":
        if not isinstance(value, bool):
            raise ContentError(f"custom must be a boolean or null: {value!r}")
    elif key in {"controller", "controller_input"}:
        if not isinstance(value, str):
            raise ContentError(f"{key} must be a string or null: {value!r}")
    elif key == "sync":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ContentError(f"sync must be an integer 1..3 or null: {value!r}")
    elif key == "motion_banks":
        if isinstance(value, str):
            return
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ContentError(f"motion_banks must be an array of resource path strings or null: {value!r}")
    elif key in {"moves", "hunter_arts"}:
        if not isinstance(value, list):
            raise ContentError(f"{key} must be an array of objects or null: {value!r}")
        if any(not isinstance(item, dict) for item in value):
            raise ContentError(f"{key} entries must be JSON objects: {value!r}")
    elif isinstance(value, bool) or not isinstance(value, int):
        # art_slots / style_id
        limit = "0..3" if key == "art_slots" else "10..65535"
        raise ContentError(f"{key} must be an integer {limit} or null: {value!r}")


def _style_entry(mod_id: str, row: dict[str, Any], style_index: int) -> Declaration:
    """Build one ``mhgu.style`` declaration (static or ``custom=true``) from a batch entry.

    Styles have no native integer row ID.  A style key comes from exactly one of:

    * ``content_key``: full ``namespace:path`` key (same rule as item/armor/weapon);
    * ``key``: style-only alias for ``content_key``;
    * ``id``: a string slug lowercased into ``<mod-id-lower>:style/<slug>``;
    * none of the above: deterministic default ``<mod-id-lower>:style/<n>`` where ``n`` is
      the 1-based style occurrence in ``entries`` (regardless of mixed non-style entries).

    A numeric ``id`` is rejected because it would be confused with a native row ID.
    """
    key_fields = [field for field in ("content_key", "key", "id") if field in row]
    if len(key_fields) > 1:
        raise ContentError("style entries accept only one of content_key, key or id")
    slug: str | None = None
    if "id" in row:
        raw_id = row.pop("id")
        if not isinstance(raw_id, str):
            raise ContentError(
                "style id must be a string key slug (styles have no native integer ID); use content_key or key "
                "for an explicit key, or omit id for the default <mod-id-lower>:style/<n>"
            )
        if not _STYLE_SLUG_RE.fullmatch(raw_id):
            raise ContentError(
                "style id must be a key slug matching [A-Za-z0-9_][A-Za-z0-9._-]{0,47} "
                "(lowercased into <mod-id-lower>:style/<slug>); use content_key or key for a full "
                f"namespace:path key: {raw_id!r}"
            )
        slug = raw_id.lower()
    elif "key" in row:
        raw_key = row.pop("key")
        if not isinstance(raw_key, str) or "\x00" in raw_key:
            raise ContentError("key must be a string without NUL")
        row["content_key"] = raw_key
    _validate_fields(row, _STYLE_ALLOWED, {"type"})
    if slug is not None and len(f"{mod_id.lower()}:style/{slug}") > 96:
        raise ContentError(
            "style id slug produces a content key longer than 96 bytes; use a shorter mod id or id slug, "
            "or pass content_key/key explicitly"
        )
    if "content_key" not in row:
        row["content_key"] = content.default_content_key(
            mod_id, f"style/{slug}" if slug is not None else f"style/{style_index}"
        )
    row.pop("type")
    if "custom" in row and row["custom"] is None:
        row.pop("custom")
    return content.declaration(mod_id, ctype=content.STYLE_TYPE, native_id=None, **row)


def _validate_new_top_value(kind: str, key: str, value: Any) -> None:
    """Type-check a top-level metadata field for the new declaration types."""
    if key in {"name", "description", "content_key"}:
        if not isinstance(value, str) or "\x00" in value:
            raise ContentError(f"{key} must be a string without NUL")
        value.encode("utf-8")
    elif key in {"name_locales", "description_locales"}:
        if not isinstance(value, dict):
            raise ContentError(f"{key} must be an object mapping language codes to strings")
        for text in value.values():
            if not isinstance(text, str) or "\x00" in text:
                raise ContentError(f"{key} values must be strings without NUL")
            text.encode("utf-8")
    elif key in content.META_NUM_RANGES:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ContentError(f"{key} must be an integer: {value!r}")
    elif key in content.META_STR_FIELDS:
        if not isinstance(value, str) or not value or "\x00" in value:
            raise ContentError(f"{key} must be a non-empty string without NUL: {value!r}")
    elif key == "content_id":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ContentError(f"content_id must be an integer 0x100..0xffff: {value!r}")
    elif key == "target":
        if not isinstance(value, str) or "\x00" in value:
            raise ContentError(f"target must be a content key string without NUL: {value!r}")
    elif key == "item":
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ContentError(f"item must be a namespaced item key or numeric item ID: {value!r}")
    elif key == "materials":
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise ContentError(f"materials must be an array of {{item, qty}} objects: {value!r}")


def _validate_new_native_types(kind: str, native: dict[str, Any]) -> None:
    """Type-check native row fields before content.declaration validates ranges."""
    for field, value in native.items():
        if value is None:
            continue
        if field in {"id", "areas", "quest_id", "star", "required_map", "player_start_area", "level", "qty"}:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ContentError(f"{kind}.native.{field} must be an integer: {value!r}")
        elif field in {"kind", "category", "target", "to"}:
            if not isinstance(value, str):
                raise ContentError(f"{kind}.native.{field} must be a string: {value!r}")
        elif field in {"names", "group", "materials"}:
            if not isinstance(value, list):
                raise ContentError(f"{kind}.native.{field} must be an array: {value!r}")
            if field == "materials" and any(not isinstance(item, dict) for item in value):
                raise ContentError(f"{kind}.native.materials entries must be objects: {value!r}")
            if field == "names" and any(not isinstance(item, str) for item in value):
                raise ContentError(f"{kind}.native.names entries must be strings: {value!r}")
            if field == "group" and any(isinstance(item, bool) or not isinstance(item, int) for item in value):
                raise ContentError(f"{kind}.native.group entries must be integers 0..255: {value!r}")
        elif field == "prowler":
            if not isinstance(value, bool):
                raise ContentError(f"{kind}.native.prowler must be a boolean: {value!r}")
        elif field == "unlock":
            if not isinstance(value, dict):
                raise ContentError(f"{kind}.native.unlock must be an object {{kind, quest_id?}}: {value!r}")
        elif field == "required_species":
            if isinstance(value, bool) or not isinstance(value, (int, list)):
                raise ContentError(f"{kind}.native.required_species must be an integer or array of integers: {value!r}")
            if isinstance(value, list) and any(isinstance(item, bool) or not isinstance(item, int) for item in value):
                raise ContentError(f"{kind}.native.required_species entries must be integers 0..65535: {value!r}")


def _new_entry(mod_id: str, row: dict[str, Any], index: int) -> Declaration:
    """Build one metadata-only/native quest/map/monster/recipe declaration from a batch entry."""
    kind = row["type"]
    row = row.copy()
    if "id" in row:
        raise ContentError(
            f"{kind} entries have no native integer id field; use content_key/key for the content key, "
            f"native {{...}} for native row IDs, or content_id for catalog IDs"
        )
    if "key" in row:
        if "content_key" in row:
            raise ContentError(f"{kind} entries accept only one of content_key or key")
        row["content_key"] = row.pop("key")
    native = row.pop("native", None)
    if native is not None:
        if kind == "monster":
            raise ContentError(
                "native monster rows are not supported by the builder: only metadata-only monster declarations are "
                "generated (hand-write mhgu.native_rows / native batches for playable monsters; see "
                "docs/RUNTIME-MODS-MONSTERS.md and tests/forge_rows.lua)"
            )
        if not isinstance(native, dict):
            raise ContentError(f"{kind} native must be an object with native row fields: {native!r}")
        unknown_native = sorted(set(native) - _NEW_NATIVE_KEYS[kind])
        if unknown_native:
            raise ContentError(
                f"{kind} native: unknown field(s): {', '.join(unknown_native)} "
                f"(allowed: {', '.join(sorted(_NEW_NATIVE_KEYS[kind]))})"
            )
        _validate_new_native_types(kind, native)
    if native is not None and kind == "recipe":
        stray = sorted(set(row) & set(content.NATIVE_RECIPE_FIELDS))
        if stray:
            raise ContentError(
                f"native recipe fields belong inside native {{...}}: {', '.join(stray)} "
                "(top-level kind/target/materials/level/to are for metadata-only recipes)"
            )
    metadata_allowed = (
        {"content_id"} if kind == "recipe" and native is not None
        else _NEW_META_RECIPE if kind == "recipe"
        else _NEW_META_COMMON
    )
    allowed = _NEW_COMMON | metadata_allowed
    unknown = sorted(set(row) - allowed)
    if unknown:
        raise ContentError(
            f"{kind} entry: unknown field(s): {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})"
        )
    for field, value in row.items():
        if field == "type":
            continue
        _validate_new_top_value(kind, field, value)
    metadata = {field: row[field] for field in row if field in metadata_allowed and row[field] is not None}
    content_key = row.get("content_key")
    if content_key is None:
        content_key = content.default_content_key(mod_id, f"{kind}/{index}")
    return content.declaration(
        mod_id,
        ctype=kind,
        native_id=None,
        name=row.get("name"),
        description=row.get("description", ""),
        name_locales=row.get("name_locales"),
        description_locales=row.get("description_locales"),
        content_key=content_key,
        metadata=metadata or None,
        native=native,
    )


def _bundle_key(mod_id: str, row: dict[str, Any], kind: str, index: int) -> str:
    """Resolve the logical content key for an amulet/preset entry (default ``<mod>:<type>/<n>``)."""
    if "id" in row:
        detail = (
            "tier IDs live inside native.tiers[].id"
            if kind == content.AMULET_TYPE
            else "the content key IS the preset name"
        )
        raise ContentError(
            f"{kind} entries have no native integer id field ({detail}); use content_key/key or omit it for the "
            f"default <mod>:{kind}/<n> key"
        )
    if "key" in row:
        if "content_key" in row:
            raise ContentError(f"{kind} entries accept only one of content_key or key")
        row["content_key"] = row.pop("key")
    if "content_key" in row:
        raw_key = row["content_key"]
        if not isinstance(raw_key, str) or "\x00" in raw_key:
            raise ContentError(f"{kind} content_key must be a string without NUL: {raw_key!r}")
    if "content_key" not in row:
        row["content_key"] = content.default_content_key(mod_id, f"{kind}/{index}")
    return row["content_key"]


def _amulet_entry(mod_id: str, row: dict[str, Any], index: int) -> Declaration:
    """Build one native ``amulets`` bundle declaration (``native = {tiers, skill_pools, slot_pools}``)."""
    kind = content.AMULET_TYPE
    row = row.copy()
    for field in ("name", "description", "name_locales", "description_locales"):
        if field in row and row[field] not in (None, ""):
            raise ContentError(
                "amulet entries have no top-level display name/description; tier name/details live in "
                "native.tiers[].name and native.tiers[].details"
            )
    if "metadata" in row or "content_id" in row:
        raise ContentError(
            "amulets have no catalog metadata (content_id etc.); tier metadata lives in native.tiers[] and the bundle "
            "is submitted through mhgu.native_rows"
        )
    native = row.pop("native", None)
    if native is None:
        raise ContentError(
            "amulet entries require a native object: native = {tiers?, skill_pools?, slot_pools?} "
            "(at least one non-empty section; tier ids 11..255)"
        )
    if not isinstance(native, dict):
        raise ContentError(f"amulet native must be an object with tiers/skill_pools/slot_pools: {native!r}")
    content_key = _bundle_key(mod_id, row, kind, index)
    unknown = sorted(set(row) - _AMULET_FIELDS)
    if unknown:
        raise ContentError(
            f"amulet entry: unknown field(s): {', '.join(unknown)} (allowed: {', '.join(sorted(_AMULET_FIELDS))})"
        )
    return content.declaration(mod_id, ctype=kind, native_id=None, content_key=content_key, native=native)


def _preset_entry(mod_id: str, row: dict[str, Any], index: int) -> Declaration:
    """Build one RM content preset declaration (``effect_preset``/``trait_preset``)."""
    kind = row["type"]
    row = row.copy()
    for field in ("name", "description", "name_locales", "description_locales"):
        if field in row and row[field] not in (None, ""):
            raise ContentError(
                f"{kind} entries have no display name/description; the preset name is content_key/key "
                "(default <mod>:<type>/<n>)"
            )
    if "metadata" in row or "content_id" in row:
        raise ContentError(
            f"{kind} has no catalog metadata (content_id etc.); presets are only named {{template|preset, params?}} "
            "references registered through effect_presets/trait_presets"
        )
    if "native" in row:
        raise ContentError(
            f"{kind} takes template/preset/params fields, not a native object (the native preset row is generated "
            "automatically; for amulet bundles use type amulet)"
        )
    content_key = _bundle_key(mod_id, row, kind, index)
    unknown = sorted(set(row) - _PRESET_FIELDS)
    if unknown:
        raise ContentError(
            f"{kind} entry: unknown field(s): {', '.join(unknown)} (allowed: {', '.join(sorted(_PRESET_FIELDS))})"
        )
    for field in ("template", "preset"):
        if field in row and row[field] is not None and not isinstance(row[field], str):
            raise ContentError(f"{kind} {field} must be a string or null: {row[field]!r}")
    if "params" in row and row["params"] is not None and not isinstance(row["params"], dict):
        raise ContentError(f"{kind} params must be a JSON object or null: {row['params']!r}")
    return content.declaration(
        mod_id,
        ctype=kind,
        native_id=None,
        content_key=content_key,
        template=row.get("template"),
        preset=row.get("preset"),
        params=row.get("params"),
    )


def _town_entry(mod_id: str, row: dict[str, Any], index: int) -> Declaration:
    """Build one custom ``towns`` declaration from a batch entry.

    GU's ``towns`` manifest has exactly ``key``/``name``/``carrier`` and
    optional ``npc``; the batch entry adds only ``type``.  There is no native
    integer ID or content key: the local ``key`` is host-qualified as
    ``<mod_id>/<key>`` and the builder keeps a local ``<mod>:town/<n>`` label
    for inventory/report only.
    """
    row = row.copy()
    if "id" in row:
        raise ContentError(
            "town entries have no native integer id field: GU assigns a per-session slot from the mod id and local "
            "key; use key for the local GU key"
        )
    return content.town_declaration(mod_id, row, index=index, allow_type=True)


def _entry(mod_id: str, raw: Any, style_index: int = 1, new_index: int = 1) -> Declaration:
    if not isinstance(raw, dict):
        raise ContentError("expected an object")
    row = raw.copy()
    kind = row.get("type")
    if kind in content.METADATA_TYPES:
        return _new_entry(mod_id, row, new_index)
    if kind == content.AMULET_TYPE:
        return _amulet_entry(mod_id, row, new_index)
    if kind in content.PRESET_TYPES:
        return _preset_entry(mod_id, row, new_index)
    if kind == content.TOWN_TYPE:
        return _town_entry(mod_id, row, new_index)
    if kind not in content.CONTENT_TYPES:
        raise ContentError("type must be one of: " + ", ".join(content.BUILDER_TYPES))
    if kind == content.STYLE_TYPE:
        return _style_entry(mod_id, row, style_index)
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
    styles = 0
    new_counts = {
        kind: 0 for kind in content.METADATA_TYPES + content.NATIVE_BUNDLE_TYPES + content.TOWN_TYPES
    }
    town_keys: dict[str, int] = {}
    for i, raw in enumerate(rows):
        try:
            raw_type = raw.get("type") if isinstance(raw, dict) else None
            if raw_type == content.STYLE_TYPE:
                styles += 1
            elif isinstance(raw_type, str) and raw_type in new_counts:
                new_counts[raw_type] += 1
            new_index = new_counts[raw_type] if isinstance(raw_type, str) and raw_type in new_counts else 0
            entry = _entry(spec["mod_id"], raw, styles, new_index)
            key = (entry.ctype, entry.key)  # The SDK has a different registry per type.
            if entry.ctype in content.TYPES:
                # Legacy native types dedupe by row ID + part; styles/new types dedupe by content key.
                slot = (entry.ctype, entry.native_id, entry.part)
                if slot in slots:
                    raise ContentError(f"duplicate {entry.ctype} ID {entry.native_id} with entries[{slots[slot]}]")
            if key in keys:
                raise ContentError(f"duplicate content_key {entry.key!r} with entries[{keys[key]}]")
            if entry.ctype == content.TOWN_TYPE and entry.town is not None:
                first_town = town_keys.setdefault(entry.town.key, i)
                if first_town != i:
                    raise ContentError(
                        f"duplicate town key {entry.town.key!r} "
                        f"(full key {spec['mod_id']}/{entry.town.key}) with entries[{first_town}]"
                    )
            if entry.ctype == "armor":
                first = armor.setdefault(entry.native_id, i)
                if first != i and entries[first].armor_series != entry.armor_series:
                    raise ContentError(
                        f"armor series {entry.native_id} must share model_id, price, defense and shop with entries[{first}]"
                    )
            keys[key] = i
            if entry.ctype in content.TYPES:
                slots[slot] = i
            entries.append(entry)
        except ContentError as exc:
            raise ContentError(f"entries[{i}]: {exc}") from exc
    # Cross-entry checks: native map/quest IDs, native recipes, and recipe references.
    by_key = {entry.key: entry for entry in entries}
    index_by_key = {entry.key: i for i, entry in enumerate(entries)}
    map_ids: dict[int, int] = {}
    quest_ids: dict[int, int] = {}
    native_ops: dict[tuple[object, ...], int] = {}
    for i, entry in enumerate(entries):
        try:
            if entry.ctype == "map" and entry.mode == "native" and entry.native_id is not None:
                first = map_ids.setdefault(entry.native_id, i)
                if first != i:
                    raise ContentError(f"duplicate native map id {entry.native_id} with entries[{first}]")
            if entry.ctype == "quest" and entry.mode == "native" and entry.native_id is not None:
                first = quest_ids.setdefault(entry.native_id, i)
                if first != i:
                    raise ContentError(f"duplicate native quest_id {entry.native_id} with entries[{first}]")
            recipe = entry.recipe
            if recipe is not None and recipe.native:
                if recipe.kind in ("shop", "forge"):
                    op: tuple[object, ...] = (recipe.target, recipe.kind)
                elif recipe.kind == "upgrade":
                    op = (recipe.target, recipe.kind, recipe.level)
                else:
                    op = ()
                if op:
                    first = native_ops.setdefault(op, i)
                    if first != i:
                        label = recipe.kind if len(op) == 2 else f"{recipe.kind} level {recipe.level}"
                        raise ContentError(
                            f"duplicate native {label} recipe for target {recipe.target!r} with entries[{first}]"
                        )
            content.validate_recipe_refs(entry, by_key)
        except ContentError as exc:
            raise ContentError(f"entries[{i}]: {exc}") from exc
    # Merge/validate amulet bundles, preset chains and armor effects/traits
    # references across entries (one native_rows object per key per batch).
    content.validate_native_bundle(entries)
    return spec, entries


def _build(
    repo: RelinkRepo,
    spec: Path,
    root: Path,
    assets_dir: str | None = None,
) -> dict[str, Any]:
    metadata, entries = read_spec(spec)
    spec_assets_dir = metadata.pop("assets_dir", None)
    if assets_dir is None:
        assets_dir = spec_assets_dir
    towns = [entry.town for entry in entries if entry.ctype == content.TOWN_TYPE and entry.town is not None]
    assets_report: dict[str, Any] | None = None
    if towns:
        # Validate the merged towns batch (duplicate keys and the host 1 MiB
        # per-batch limit) before staging anything.
        content.town_batch_json(towns, mod_id=metadata["mod_id"])
        if assets_dir is not None:
            assets_report = content.check_town_assets(assets_dir, metadata["mod_id"], towns)
        else:
            assets_report = content.town_assets_unchecked(metadata["mod_id"], towns)
    elif assets_dir is not None:
        raise ContentError("assets_dir/--assets-dir is only valid when entries include at least one town")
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
    report: dict[str, Any] = {
        "ok": check.returncode == 0,
        "mod_id": metadata["mod_id"],
        "output": str(out) if check.returncode == 0 else None,
        "entries": [
            {
                "type": e.ctype,
                "id": e.native_id,
                "content_key": e.key,
                **({"part": e.part} if e.part is not None else {}),
                **({"mode": e.mode} if e.mode is not None else {}),
                **(
                    {"custom": True, "style_id": e.style.style_id}
                    if (e.ctype == content.STYLE_TYPE and e.style is not None and e.style.custom)
                    else {}
                ),
                **(
                    {
                        "town_key": e.town.key,
                        "full_key": f"{metadata['mod_id']}/{e.town.key}",
                        "carrier": e.town.carrier,
                        "npc": e.town.npc,
                    }
                    if (e.ctype == content.TOWN_TYPE and e.town is not None)
                    else {}
                ),
            }
            for e in entries
        ],
        "check": {"returncode": check.returncode, "stdout": check_stdout, "stderr": check_stderr},
    }
    if assets_report is not None:
        report["assets"] = assets_report
    return report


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
        report = _build(relink(args), spec, root, assets_dir=getattr(args, "assets_dir", None))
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
            assets = report.get("assets")
            if assets:
                if assets["checked"]:
                    count = sum(len(row["files"]) for row in assets["towns"])
                    print(
                        f"assets ok: {count} required town archive(s) found under {assets['dir']} "
                        f"({assets['layout']} layout)"
                    )
                else:
                    print("warning: private town archives were not checked; required paths (inside the mod folder):")
                    for row in assets["required"]:
                        print(f"  {row['full_key']}: " + ", ".join(row["files"]))
        else:
            print("rmtool: rmod_check failed, no mod written", file=sys.stderr)
    return int(check["returncode"])
