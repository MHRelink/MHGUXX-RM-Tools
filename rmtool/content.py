"""Content-batch builders for RM API mods (M3).

Generates a complete Lua content mod from a validated set of parameters:
``mod.ini``, ``main.lua`` (using the upstream ``mhgu`` helper library), the
required ``lib/{content,registry,mhgu}.lua`` files copied from the Relink SDK,
and a README.  The generated mod is checked with upstream ``rmod_check.py``.

Capabilities
------------
* ``item`` / ``armor`` / ``weapon`` declarations built on the upstream
  ``mhgu.item`` / ``mhgu.equipment`` / ``mhgu.weapon`` helpers.
* Localized names and descriptions: upstream accepts either a plain string or a
  locale table (``name = { en = "...", zh = "..." }``,
  ``description = { ... }``).  ``name_locales`` / ``description_locales`` emit
  such tables for the allowed languages ``en, es, zh, ko, ja, fr, de, ru``; a
  plain ``name`` / ``description`` is merged as ``en`` when ``en`` is absent.
  Upstream ``mhgu.lua`` resolves the table with ``mhgu.locale`` (default
  ``zh``) using the fallback order ``zh``, ``en``, ``ja``, ``zhT``, ``ko``, then
  any string value.  Text is Lua-escaped with :func:`lua_string`.
* Multi-level weapons: ``levels = { { attack = 82, kire_type = 1 }, ... }`` with
  optional ``kire_level``, ``slots``, ``affinity`` and ``defense`` per level.
  ``attacks``, ``kire_types``, ``kire_levels``, ``slots``, ``affinities`` and
  ``defenses`` accept an int (broadcast to every level), a sequence of ints, or
  a comma-separated string (CLI convenience).  The level count is the length of
  ``attacks`` (a scalar ``attacks`` / legacy ``attack`` means one level);
  explicit sequences must match that count.  Upstream ``mhgu.lua`` accepts the
  Lua-facing names ``kire_type`` / ``kire_level`` and translates them to the
  native ``sharpness_type`` / ``sharpness_level`` keys when it builds the GU
  registration batch.
* Multi-level armor: ``levels = { { defense = 12 }, { defense = 20 } }`` via
  ``defenses`` (an int means one level, a sequence means one level per value;
  the legacy scalar ``defense`` still defaults to 12).

Upstream alignment and limits
-----------------------------
Field names and accepted ranges were verified against
``sdk/runtime-mod/lib/mhgu.lua`` (``STAT_KEYS`` / ``check_stat_row``),
``docs/RUNTIME-MODS-API.md`` §5.2 / §5.3.8, and the GU backend manifest code.
Builder validation follows the documented ``mhgu`` metadata ranges; the native
GU backend applies additional limits at registration time (for example native
weapon ``kire_level <= 12``, ``kire_type < 164`` without an exact sharpness
table, weapon rarity ``1..11``, armor level ``defense <= 255`` and
non-decreasing, at most 21 armor levels).  ``rmod_check.py`` only validates the
manifest/Lua statically, so those native limits are documented in the generated
README for single-entry builds. JSON batches enforce them before staging any files.

This is intentionally a bounded slice: item / armor / weapon declarations with
safe, documented fields.  Complex content (styles, controllers, quests, maps,
monsters, amulets, presets) still belongs in hand-written content or dedicated
builders; see ``docs/ROADMAP.md``.
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .relink import RelinkRepo

TYPES = ("item", "armor", "weapon")

#: CLI shorthand. lib/mhgu.lua accepts only seven strings, the rest use kind = class + 7.
WEAPON_KINDS = ("gs", "ls", "sns", "db", "hammer", "hh", "lance", "gl", "sa", "cb", "ig", "lbg", "hbg", "bow")
_NUMERIC_KINDS = {"sns": 8, "hammer": 9, "lance": 10, "sa": 15, "db": 18, "hh": 19, "ig": 20}

#: Locale keys accepted in localized ``name`` / ``description`` tables.
#: Order is canonical for emitted Lua tables and CLI error messages.
LOCALES = ("en", "es", "zh", "ko", "ja", "fr", "de", "ru")

#: Default armor defense for a single-level armor piece (legacy ``defense``).
DEFAULT_ARMOR_DEFENSE = 12

_REQUIRED_LIBS = ("mhgu.lua", "content.lua", "registry.lua")
_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,48}$")
_RESERVED_NAME = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.IGNORECASE)
# lib/registry.lua Registry.split_id uses lowercase ASCII namespaced IDs.
_KEY_RE = re.compile(r"[a-z0-9_][a-z0-9_.-]*:[a-z0-9_][a-z0-9_./-]*")

#: Ranges accepted by upstream mhgu.lua weapon-level validation and by this
#: builder.  ``attack``/``defense`` ranges are stricter than mhgu.lua's raw
#: numeric ranges, matching the builder's documented CLI ranges.
_WEAPON_LEVEL_RANGES: dict[str, tuple[int, int]] = {
    "attack": (0, 9999),
    "kire_type": (0, 255),
    "kire_level": (0, 20),
    "slots": (0, 3),
    "affinity": (-100, 100),
    "defense": (0, 255),
}
_ARMOR_DEFENSE_RANGE = (0, 9999)


class ContentError(RuntimeError):
    """Invalid builder parameters or missing SDK helpers."""


def validate_mod_id(mod_id: str) -> None:
    """Require a single, portable directory name even when running on Linux."""
    if not _ID_RE.fullmatch(mod_id):
        raise ContentError("mod id must match [A-Za-z0-9._-]{1,48}: " + mod_id)
    if mod_id.endswith(".") or _RESERVED_NAME.fullmatch(mod_id):
        raise ContentError("unsafe mod id for a cross-platform directory: " + mod_id)


def validate_mod_metadata(field: str, value: object) -> str:
    """Validate a ``mod.ini`` metadata value and return its single-line form.

    ``field`` is the batch/CLI metadata name (``mod_name``, ``author`` or
    ``mod_description``).  Upstream ``rmod_check``/the runtime parse each
    ``mod.ini`` line as ``key = value`` and treat whitespace followed by ``#``
    or ``;`` as an inline comment; a value containing that sequence (or a
    control character/newline) would be silently truncated or rejected there.
    Such values are rejected here before anything is written.  Valid values
    keep the previous whitespace collapsing (runs become one space).
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ContentError(f"metadata {field} must be a string: {value!r}")
    for ch in value:
        code = ord(ch)
        if code < 32 or 0x7F <= code <= 0x9F:
            raise ContentError(
                f"metadata {field} must be a single line without control characters or newlines "
                f"(found U+{code:04X}) because mod.ini/rmod_check store metadata on one line: {value!r}"
            )
    text = " ".join(value.split())
    if " #" in text or " ;" in text:
        raise ContentError(
            f"metadata {field} must not contain inline comment sequences ' #' or ' ;': "
            f"mod.ini parsing would silently truncate the value at the comment: {value!r}"
        )
    return text


@dataclass(frozen=True)
class Declaration:
    ctype: str
    native_id: int
    key: str
    lua: str
    name: tuple[str, dict[str, str]]
    description: tuple[str, dict[str, str]]
    level_summary: str | None
    level_note: str | None
    part: int | None = None
    # Shared series fields in runtime/gu/src/equipment/manifest.rs::merge_into.
    armor_series: tuple[int, int, tuple[int, ...], bool] | None = None


def lua_string(value: str) -> str:
    """Quote a Python string as a safe double-quoted Lua string literal."""
    escaped = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return '"' + escaped + '"'


def _require_int(name: str, value: object, low: int, high: int) -> int:
    try:
        number = int(str(value), 0)
    except (TypeError, ValueError) as exc:
        raise ContentError(f"--{name} must be an integer: {value!r}") from exc
    if not (low <= number <= high):
        raise ContentError(f"--{name} out of range {low}..{high}: {number}")
    return number


def _parse_level_values(flag: str, value: object, low: int, high: int) -> tuple[bool, list[int]] | None:
    """Normalize an int-or-sequence level parameter.

    Returns ``(True, [n])`` for a scalar integer (broadcast across levels),
    ``(False, values)`` for an explicit sequence (or comma-separated string),
    or ``None`` when *value* is ``None`` (or an empty/whitespace CLI string).
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ContentError(f"--{flag} must be an integer or a sequence of integers: {value!r}")
    if isinstance(value, int):
        return True, [_require_int(flag, value, low, high)]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        tokens = [part.strip() for part in text.split(",")]
        if any(not token for token in tokens):
            raise ContentError(f"--{flag} has an empty value in comma-separated list: {value!r}")
        if len(tokens) == 1:
            return True, [_require_int(flag, tokens[0], low, high)]
        parsed = [_require_int(f"{flag} (level {index})", token, low, high) for index, token in enumerate(tokens, 1)]
        return False, parsed
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        values = list(value)
        if not values:
            return False, []
        parsed = [_require_int(f"{flag} (level {index})", item, low, high) for index, item in enumerate(values, 1)]
        return False, parsed
    raise ContentError(f"--{flag} must be an integer or a sequence of integers: {value!r}")


def _broadcast_level_values(flag: str, parsed: tuple[bool, list[int]] | None, levels: int) -> list[int] | None:
    """Broadcast a scalar across *levels* or require an explicit sequence to match."""
    if parsed is None:
        return None
    is_scalar, values = parsed
    if is_scalar:
        return [values[0]] * levels
    if len(values) != levels:
        raise ContentError(
            f"--{flag} length mismatch: got {len(values)} value(s), expected {levels} weapon level(s) "
            f"from --attack (pass one scalar to broadcast or {levels} per-level value(s))"
        )
    return values


def _normalize_locales(flag: str, value: object) -> dict[str, str]:
    """Validate a ``{lang: text}`` mapping and return a fresh dict (possibly empty)."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ContentError(f"--{flag} must be a mapping of LANG to text (e.g. en=Text): {value!r}")
    allowed = ", ".join(LOCALES)
    locales: dict[str, str] = {}
    for lang, text in value.items():
        if not isinstance(lang, str) or lang not in LOCALES:
            raise ContentError(f"--{flag}: unknown language key {lang!r} (allowed: {allowed})")
        if not isinstance(text, str):
            raise ContentError(f"--{flag}: text for language {lang!r} must be a non-empty string: {text!r}")
        if not text.strip():
            raise ContentError(f"--{flag}: text for language {lang!r} must be non-empty")
        locales[lang] = text
    return locales


def _plain_text(field: str, value: object, *, collapse: bool) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ContentError(f"--{field} must be a string: {value!r}")
    return " ".join(value.split()) if collapse else value


def _prepare_name(name: object, name_locales: object) -> tuple[str, dict[str, str]]:
    """Return ``(plain, locales)`` for the name field.

    ``locales`` is non-empty when a locale table must be emitted; a plain name
    is then merged as ``en`` only when no explicit ``en`` entry exists.
    """
    locales = _normalize_locales("name-locale", name_locales)
    plain = _plain_text("name", name, collapse=True)
    if locales:
        if plain and "en" not in locales:
            locales["en"] = plain
        return plain, locales
    if not plain:
        raise ContentError("--name is required (or provide at least one --name-locale)")
    return plain, {}


def _prepare_description(description: object, description_locales: object) -> tuple[str, dict[str, str]]:
    """Return ``(plain, locales)`` for the description field.

    A plain description is merged as ``en`` only when locale entries are given;
    with no locale entries the legacy plain-string behavior is preserved.
    """
    locales = _normalize_locales("description-locale", description_locales)
    plain = _plain_text("description", description, collapse=False)
    if locales:
        if plain.strip() and "en" not in locales:
            locales["en"] = plain
        return plain, locales
    return plain, {}


def _lua_locale_table(locales: dict[str, str]) -> str:
    pairs = [f"{lang} = {lua_string(locales[lang])}" for lang in LOCALES if lang in locales]
    return "{ " + ", ".join(pairs) + " }"


def _text_field_lines(name: tuple[str, dict[str, str]], description: tuple[str, dict[str, str]]) -> list[str]:
    name_plain, name_locales = name
    desc_plain, desc_locales = description
    name_lua = _lua_locale_table(name_locales) if name_locales else lua_string(name_plain)
    lines = [f"    name = {name_lua},"]
    if desc_locales:
        lines.append(f"    description = {_lua_locale_table(desc_locales)},")
    elif desc_plain:
        lines.append(f"    description = {lua_string(desc_plain)},")
    return lines


def _armor_defense_levels(*, defense: object, defenses: object) -> list[int]:
    """Return the armor defense value for every level (default single level 12)."""
    parsed = _parse_level_values("defense", defenses, *_ARMOR_DEFENSE_RANGE)
    if parsed is None:
        parsed = _parse_level_values("defense", defense, *_ARMOR_DEFENSE_RANGE)
    if parsed is None:
        return [DEFAULT_ARMOR_DEFENSE]
    is_scalar, values = parsed
    if is_scalar:
        return values
    if not values:
        raise ContentError("--defense must define at least one armor level")
    return values


def _weapon_levels(
    *,
    attack: object,
    kire_type: object,
    attacks: object,
    kire_types: object,
    kire_levels: object,
    slots: object,
    affinities: object,
    defense: object,
    defenses: object,
) -> list[dict[str, int]]:
    """Build validated per-level weapon stat rows using upstream mhgu field names."""
    parsed_attacks = _parse_level_values("attack", attacks, *_WEAPON_LEVEL_RANGES["attack"])
    if parsed_attacks is None:
        attack_values = [_require_int("attack", attack, *_WEAPON_LEVEL_RANGES["attack"])]
    elif parsed_attacks[0]:
        attack_values = [parsed_attacks[1][0]]
    else:
        attack_values = parsed_attacks[1]
        if not attack_values:
            raise ContentError("--attack must define at least one weapon level")
    levels = len(attack_values)

    parsed_kire_types = _parse_level_values("kire-type", kire_types, *_WEAPON_LEVEL_RANGES["kire_type"])
    if parsed_kire_types is None:
        kire_type_values = [_require_int("kire-type", kire_type, *_WEAPON_LEVEL_RANGES["kire_type"])] * levels
    else:
        broadcast_kire_types = _broadcast_level_values("kire-type", parsed_kire_types, levels)
        assert broadcast_kire_types is not None
        kire_type_values = broadcast_kire_types

    kire_level_values = _broadcast_level_values(
        "kire-level",
        _parse_level_values("kire-level", kire_levels, *_WEAPON_LEVEL_RANGES["kire_level"]),
        levels,
    )
    slot_values = _broadcast_level_values(
        "slots",
        _parse_level_values("slots", slots, *_WEAPON_LEVEL_RANGES["slots"]),
        levels,
    )
    affinity_values = _broadcast_level_values(
        "affinity",
        _parse_level_values("affinity", affinities, *_WEAPON_LEVEL_RANGES["affinity"]),
        levels,
    )
    # Weapon-level defense: ``defenses`` (multi-level) wins over legacy ``defense``.
    # Historically ``defense`` defaulted to 12 (the armor default) and was forwarded
    # for every content type, so a scalar ``defense=12`` is treated as that old
    # armor-only default and omitted from weapon levels; use ``defenses=12`` (or any
    # other ``defense`` value) to declare weapon-level defense explicitly.
    parsed_defense = _parse_level_values("defense", defenses, *_WEAPON_LEVEL_RANGES["defense"])
    if parsed_defense is None:
        parsed_defense = _parse_level_values("defense", defense, *_WEAPON_LEVEL_RANGES["defense"])
        if parsed_defense is not None and parsed_defense[0] and parsed_defense[1] == [DEFAULT_ARMOR_DEFENSE]:
            parsed_defense = None
    defense_values = _broadcast_level_values("defense", parsed_defense, levels)

    rows: list[dict[str, int]] = []
    for index in range(levels):
        row: dict[str, int] = {"attack": attack_values[index], "kire_type": kire_type_values[index]}
        if kire_level_values is not None:
            row["kire_level"] = kire_level_values[index]
        if slot_values is not None:
            row["slots"] = slot_values[index]
        if affinity_values is not None:
            row["affinity"] = affinity_values[index]
        if defense_values is not None:
            row["defense"] = defense_values[index]
        rows.append(row)
    return rows


def _content_key(mod_id: str, ctype: str, value: str | None) -> str:
    if value is None:
        return default_content_key(mod_id, ctype)
    key = value.strip()
    if len(key) > 96 or not _KEY_RE.fullmatch(key):
        raise ContentError("--content-key must be non-empty and use lowercase namespace:path (up to 96 bytes, see lib/registry.lua)")
    return key


def default_content_key(mod_id: str, suffix: str) -> str:
    """Return the default ``<mod-id-lower>:<suffix>`` content key.

    Mod ids may start with ``.`` or ``-`` (valid portable folder names) but
    content-key namespaces must start with ``[a-z0-9_]``.  In that edge case,
    tell the caller to pass an explicit key instead of surfacing the generic
    format error.
    """
    key = f"{mod_id.lower()}:{suffix}"
    if len(key) > 96 or not _KEY_RE.fullmatch(key):
        raise ContentError(
            f"default content key {key!r} is invalid for mod id {mod_id!r}: content keys must start "
            "with a lowercase letter, digit or '_' before ':'; pass --content-key explicitly "
            "(or a content_key field in batch JSON) or choose a mod id starting with a letter, digit or '_'"
        )
    return key


def _item_lua(
    key: str,
    *,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    native_id: int,
    icon_type: int,
    rarity: int,
    sell_price: int,
    max_carry: int,
) -> str:
    fields = [
        f"id = {native_id}",
        f"rarity = {rarity}",
        f"icon_type = {icon_type}",
        f"sell_price = {sell_price}",
        f"max_carry = {max_carry}",
    ]
    lines = [f"mhgu.item({lua_string(key)}, {{", *_text_field_lines(name, description)]
    lines.append(f"    native = {{ {', '.join(fields)} }},")
    lines.append("})")
    return "\n".join(lines)


def _armor_lua(
    key: str,
    *,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    native_id: int,
    part: int,
    model_id: int,
    price: int,
    defenses: list[int],
    shop: bool,
) -> str:
    lines = [f"mhgu.equipment({lua_string(key)}, {{", *_text_field_lines(name, description)]
    lines += [
        "    native = {",
        f"        id = {native_id}, part = {part}, model_id = {model_id},",
        "        male_wearable = true, female_wearable = true, blade_wearable = true, gunner_wearable = true,",
        f"        price = {price}, shop = {'true' if shop else 'false'},",
    ]
    if len(defenses) == 1:
        lines.append(f"        levels = {{ {{ defense = {defenses[0]} }} }},")
    else:
        lines.append("        levels = {")
        lines.extend(f"            {{ defense = {value} }}," for value in defenses)
        lines.append("        },")
    lines += [
        "    },",
        "})",
    ]
    return "\n".join(lines)


def _weapon_level_lua(row: dict[str, int]) -> str:
    parts = [f"attack = {row['attack']}", f"kire_type = {row['kire_type']}"]
    for field in ("kire_level", "slots", "affinity", "defense"):
        if field in row:
            parts.append(f"{field} = {row[field]}")
    return "{ " + ", ".join(parts) + " }"


def _weapon_lua(
    key: str,
    *,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    data_id: int,
    weapon_kind: str,
    model_id: int,
    price: int,
    rarity: int,
    levels: list[dict[str, int]],
) -> str:
    lines = [f"mhgu.weapon({lua_string(key)}, {{", *_text_field_lines(name, description)]
    kind = str(_NUMERIC_KINDS[weapon_kind]) if weapon_kind in _NUMERIC_KINDS else lua_string(weapon_kind)
    lines += [
        f"    kind = {kind}, data_id = {data_id}, native = true,",
        f"    price = {price}, model_id = {model_id}, rarity = {rarity},",
    ]
    if len(levels) == 1:
        lines.append(f"    levels = {{ {_weapon_level_lua(levels[0])} }},")
    else:
        lines.append("    levels = {")
        lines.extend(f"        {_weapon_level_lua(row)}," for row in levels)
        lines.append("    },")
    lines.append("})")
    return "\n".join(lines)


def _locale_names(locales: dict[str, str]) -> str:
    return ", ".join(lang for lang in LOCALES if lang in locales)


def _build_readme(
    *,
    mod_display: str,
    mod_id: str,
    ctype: str,
    key: str,
    native_id: object,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    level_summary: str | None,
    level_note: str | None,
) -> str:
    name_plain, name_locales = name
    desc_plain, desc_locales = description
    declared = [f"- Content key: `{key}`; type: `{ctype}`; native ID: `{native_id}`."]
    if name_locales:
        declared.append(f"- Name: locale table with languages: {_locale_names(name_locales)} (emitted as `name = {{ ... }}`).")
    else:
        declared.append("- Name: plain string (no locale table).")
    if desc_locales:
        declared.append(
            f"- Description: locale table with languages: {_locale_names(desc_locales)} (emitted as `description = {{ ... }}`)."
        )
    elif desc_plain:
        declared.append("- Description: plain string.")
    else:
        declared.append("- Description: not set.")
    if level_summary:
        declared.append(level_summary)

    notes = [
        f"- Native ID used: `{native_id}`. Game IDs must not collide with vanilla rows, other mods or existing saves; check",
        "  `docs/RUNTIME-MODS-API.md` §5.3.8 and back up saves before testing.",
        "- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then check",
        "  `log.txt` for `[rm] ... registered` / load messages.",
        "- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
        "- Localized `name`/`description` tables are resolved by upstream `mhgu.lua` (`mhgu.locale`, default `zh`; fallback",
        "  order `zh`, `en`, `ja`, `zhT`, `ko`, then any string value). `rmod_check` does not validate locale text; the",
        f"  builder accepts exactly `{', '.join(LOCALES)}`.",
    ]
    if level_note:
        notes.append(level_note)

    return (
        f"# {mod_display}\n\n"
        f"Generated by `rmtool content new` ({ctype}). Directory: `{mod_id}`.\n\n"
        "- `mod.ini`: kind=lua, entry `main.lua`.\n"
        f"- `main.lua`: declarative `{ctype}` content via `lib/mhgu.lua`; calls `mhgu.finalize()`.\n"
        "- `lib/`: upstream `mhgu.lua` / `content.lua` / `registry.lua` copies from the Relink SDK.\n\n"
        "## Declared content\n\n"
        + "\n".join(declared)
        + "\n\n## Notes\n\n"
        + "\n".join(notes)
        + "\n"
    )


def declaration(
    mod_id: str,
    *,
    ctype: str,
    native_id: int,
    name: str | None = None,
    description: str | None = "",
    name_locales: dict[str, str] | None = None,
    description_locales: dict[str, str] | None = None,
    content_key: str | None = None,
    icon_type: int = 20,
    rarity: int = 1,
    sell_price: int = 1,
    max_carry: int = 10,
    part: int = 0,
    model_id: int = 1,
    price: int = 180,
    defense: int | Sequence[int] | None = None,
    defenses: int | Sequence[int] | None = None,
    shop: bool = True,
    weapon_kind: str = "gs",
    attack: int = 82,
    kire_type: int = 1,
    attacks: int | Sequence[int] | None = None,
    kire_types: int | Sequence[int] | None = None,
    kire_levels: int | Sequence[int] | None = None,
    slots: int | Sequence[int] | None = None,
    affinities: int | Sequence[int] | None = None,
    native_limits: bool = True,
) -> Declaration:
    """Render a validated registration. Batches also enforce GU backend limits."""
    if ctype not in TYPES:
        raise ContentError("--type must be one of: " + ", ".join(TYPES))
    name_info = _prepare_name(name, name_locales)
    description_info = _prepare_description(description, description_locales)
    key = _content_key(mod_id, ctype, content_key)
    part_v = None
    armor_series = None
    level_summary: str | None = None
    level_note: str | None = None

    if ctype == "item":
        native_id_v = _require_int("id", native_id, 2991, 65534)
        icon_type_v = _require_int("icon-type", icon_type, 0, 255)
        rarity_v = _require_int("rarity", rarity, 0, 20)
        sell_v = _require_int("sell-price", sell_price, 0, 999999)
        carry_v = _require_int("max-carry", max_carry, 1, 99)
        body = _item_lua(
            key,
            name=name_info,
            description=description_info,
            native_id=native_id_v,
            icon_type=icon_type_v,
            rarity=rarity_v,
            sell_price=sell_v,
            max_carry=carry_v,
        )
    elif ctype == "armor":
        native_id_v = _require_int("id", native_id, 1287, 65535)
        part_v = _require_int("part", part, 0, 4)
        model_v = _require_int("model-id", model_id, 0, 65535)
        price_v = _require_int("price", price, 0, 999999)
        defense_levels = _armor_defense_levels(defense=defense, defenses=defenses)
        if native_limits:
            if len(defense_levels) > 21:
                raise ContentError("armor supports at most 21 levels")
            for value in defense_levels:
                _require_int("defense", value, 0, 255)
            if any(a > b for a, b in zip(defense_levels, defense_levels[1:])):
                raise ContentError("armor defense must be non-decreasing")
        armor_series = (model_v, price_v, tuple(defense_levels), shop)
        body = _armor_lua(
            key,
            name=name_info,
            description=description_info,
            native_id=native_id_v,
            part=part_v,
            model_id=model_v,
            price=price_v,
            defenses=defense_levels,
            shop=shop,
        )
        level_summary = (
            f"- Armor levels: {len(defense_levels)} declared; defense values: "
            + ", ".join(str(value) for value in defense_levels)
            + "."
        )
        level_note = (
            "- Armor `levels` are emitted as `{ defense = N }` rows, matching upstream `mhgu.equipment` native armor rows.\n"
            "  Upstream GU native limits (enforced at registration, not by `rmod_check`): 1..21 levels, non-decreasing\n"
            "  `defense`, and `defense <= 255` (u8); the builder validates `defense` 0..9999 per mhgu metadata."
        )
    else:
        if weapon_kind not in WEAPON_KINDS:
            raise ContentError("--kind must be one of: " + ", ".join(WEAPON_KINDS))
        native_id_v = _require_int("id", native_id, 256, 65535)
        model_v = _require_int("model-id", model_id, 0, 65535)
        price_v = _require_int("price", price, 0, 999999)
        rarity_v = _require_int("rarity", rarity, 0, 20)
        weapon_levels = _weapon_levels(
            attack=attack,
            kire_type=kire_type,
            attacks=attacks,
            kire_types=kire_types,
            kire_levels=kire_levels,
            slots=slots,
            affinities=affinities,
            defense=defense,
            defenses=defenses,
        )
        if native_limits:
            _require_int("rarity", rarity_v, 1, 11)
            if len(weapon_levels) > 255:
                raise ContentError("weapon supports at most 255 levels")
            for row in weapon_levels:
                _require_int("kire-type", row["kire_type"], 0, 163)
                if "kire_level" in row:
                    _require_int("kire-level", row["kire_level"], 0, 12)
        body = _weapon_lua(
            key,
            name=name_info,
            description=description_info,
            data_id=native_id_v,
            weapon_kind=weapon_kind,
            model_id=model_v,
            price=price_v,
            rarity=rarity_v,
            levels=weapon_levels,
        )
        level_fields = ["attack", "kire_type"] + [
            field
            for field in ("kire_level", "slots", "affinity", "defense")
            if any(field in row for row in weapon_levels)
        ]
        level_summary = (
            f"- Weapon levels: {len(weapon_levels)} declared; fields per level: "
            + ", ".join(f"`{field}`" for field in level_fields)
            + " (optional stats appear only when provided)."
        )
        level_note = (
            "- Weapon `levels` follow upstream `mhgu.weapon`: `attack` and `kire_type` per level, plus optional\n"
            "  `kire_level`, `slots`, `affinity` and `defense`. At registration `mhgu.lua` maps `kire_type`/`kire_level`\n"
            "  to the native `sharpness_type`/`sharpness_level` keys. Upstream GU native limits (enforced at registration,\n"
            "  not by `rmod_check`): rarity 1..11, `kire_level <= 12`, `kire_type < 164` without an exact sharpness table,\n"
            "  `defense <= 255`, and 1..255 levels; builder validation uses the mhgu metadata ranges (e.g. `kire_level` 0..20)."
        )
    return Declaration(ctype, native_id_v, key, body, name_info, description_info,
                       level_summary, level_note, part_v, armor_series)


def write_mod(
    repo: RelinkRepo,
    dest_root: Path,
    mod_id: str,
    entries: list[Declaration],
    *,
    command: str,
    mod_name: str | None = None,
    author: str = "",
    mod_description: str = "",
) -> Path:
    """Write a new mod from validated declarations. The caller runs the SDK check."""
    validate_mod_id(mod_id)
    mod_display = validate_mod_metadata("mod_name", mod_name) or mod_id
    author_text = validate_mod_metadata("author", author)
    description_text = validate_mod_metadata("mod_description", mod_description)
    lib_src = repo.sdk_dir / "lib"
    missing = [name for name in _REQUIRED_LIBS if not (lib_src / name).is_file()]
    if missing:
        raise ContentError("Relink SDK is missing lib/: " + ", ".join(missing) + f" (under {lib_src})")

    out = dest_root / mod_id
    if os.path.lexists(out):
        raise ContentError("destination already exists: " + str(out))
    out.mkdir(parents=True)
    (out / "lib").mkdir()
    for lib in _REQUIRED_LIBS:
        shutil.copyfile(lib_src / lib, out / "lib" / lib)

    ini = ["[mod]", f"id = {mod_id}", f"name = {mod_display}", "version = 1.0.0"]
    if author_text:
        ini.append("author = " + author_text)
    if description_text:
        ini.append("description = " + description_text)
    ini += ["kind = lua", "api = 1", "game = 1.4.0", "lua = main.lua"]
    (out / "mod.ini").write_bytes(("\n".join(ini) + "\n").encode("utf-8"))

    main_lua = (
        f"-- Generated by `rmtool content {command}` (M3 content builder).\n"
        "-- Declarative content via the upstream mhgu helper library; IDs must not collide with vanilla or other mods.\n"
        "local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()\n\n"
        + "\n\n".join(entry.lua for entry in entries)
        + "\n\nmhgu.finalize()\n"
    )
    (out / "main.lua").write_bytes(main_lua.encode("utf-8"))
    if command == "new":
        entry = entries[0]
        readme = _build_readme(
            mod_display=mod_display,
            mod_id=mod_id,
            ctype=entry.ctype,
            key=entry.key,
            native_id=entry.native_id,
            name=entry.name,
            description=entry.description,
            level_summary=entry.level_summary,
            level_note=entry.level_note,
        )
    else:
        inventory = "\n".join(f"- {entry.ctype} `{entry.key}` (native ID `{entry.native_id}`)" for entry in entries)
        readme = f"""# {mod_display}

Generated by `rmtool content {command}`. Directory: `{mod_id}`.

- `mod.ini`: kind=lua, entry `main.lua`.
- `main.lua`: declarative content via `lib/mhgu.lua`, finalized with `mhgu.finalize()`.
- `lib/`: upstream `mhgu.lua` / `content.lua` / `registry.lua` copies from the Relink SDK.

## Registrations

{inventory}

## Notes

- Game IDs must not collide with vanilla rows, other mods or existing saves. Check
  `docs/RUNTIME-MODS-API.md` §5.3.8 and back up saves before testing.
- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then check
  `log.txt` for `[rm] ... registered` / load messages.
- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.
"""
    (out / "README.md").write_bytes(readme.encode("utf-8"))
    return out


def create_content_mod(
    repo: RelinkRepo,
    mod_id: str,
    *,
    ctype: str,
    native_id: int,
    name: str | None = None,
    description: str | None = "",
    name_locales: dict[str, str] | None = None,
    description_locales: dict[str, str] | None = None,
    content_key: str | None = None,
    dest: str | None = None,
    mod_name: str | None = None,
    author: str = "",
    mod_description: str = "",
    icon_type: int = 20,
    rarity: int = 1,
    sell_price: int = 1,
    max_carry: int = 10,
    part: int = 0,
    model_id: int = 1,
    price: int = 180,
    defense: int | Sequence[int] | None = None,
    defenses: int | Sequence[int] | None = None,
    shop: bool = True,
    weapon_kind: str = "gs",
    attack: int = 82,
    kire_type: int = 1,
    attacks: int | Sequence[int] | None = None,
    kire_types: int | Sequence[int] | None = None,
    kire_levels: int | Sequence[int] | None = None,
    slots: int | Sequence[int] | None = None,
    affinities: int | Sequence[int] | None = None,
) -> int:
    """Create a content mod and run upstream rmod_check; returns exit code.

    Existing callers passing ``name``, ``description`` plus one scalar value for
    ``attack`` / ``kire_type`` / ``defense`` keep the original single-level Lua
    output.  The new parameters are keyword-only and optional.

    Args:
        repo: Located MHGUXX-Relink checkout whose SDK ``lib/`` exists.
        mod_id: Mod id / output directory name (``[A-Za-z0-9._-]{1,48}``).
        ctype: ``item``, ``armor`` or ``weapon``.
        native_id: Native game row id (item 2991..65534, armor 1287..65535,
            weapon ``data_id`` 256..65535).
        name: Plain display name (whitespace collapsed).  Required unless
            ``name_locales`` supplies at least one language; when both are given
            the plain name is added as ``en`` if ``en`` is absent.
        description: Plain description.  With ``description_locales`` present
            it is added as ``en`` if ``en`` is absent; without locale entries
            the legacy plain-string behavior is preserved.
        name_locales: Locale mapping (keys exactly ``en, es, zh, ko, ja, fr,
            de, ru``; non-empty string values).  Emits ``name = { en = "...",
            ... }`` ordered by ``LOCALES``.
        description_locales: Same for ``description``.
        defenses: Armor defense per level (int or sequence); for weapons, the
            optional per-level ``defense`` stat.  ``defense`` remains accepted
            as the scalar/legacy spelling; when both are given ``defenses``
            wins (so a CLI can forward ``--defense`` lists here safely).  For
            weapons a bare legacy ``defense=12`` (the old armor default that
            CLI callers used to forward for every type) is ignored so existing
            weapon calls keep their output; pass ``defenses=12`` to request
            weapon defense 12 explicitly.
        attacks: Weapon ``attack`` per level (int, sequence, or comma-separated
            string).  Defaults to one level from ``attack``; the level count is
            ``len(attacks)`` (a scalar means one level).
        kire_types: Weapon ``kire_type`` per level (0..255); scalar broadcasts;
            defaults to legacy ``kire_type`` broadcast across all levels.
        kire_levels: Optional per-level ``kire_level`` (0..20); scalar
            broadcasts; omitted from emitted levels when not provided.
        slots: Optional per-level ``slots`` (0..3); scalar broadcasts.
        affinities: Optional per-level ``affinity`` (-100..100); scalar
            broadcasts.

    Returns:
        0 when the mod was generated and ``rmod_check`` passed; otherwise the
        checker's exit code.

    Raises:
        ContentError: Invalid parameters, missing SDK ``lib/`` files, or an
            existing destination directory.
    """
    validate_mod_id(mod_id)
    entry = declaration(
        mod_id, ctype=ctype, native_id=native_id, name=name, description=description,
        name_locales=name_locales, description_locales=description_locales, content_key=content_key,
        icon_type=icon_type, rarity=rarity, sell_price=sell_price, max_carry=max_carry, part=part,
        model_id=model_id, price=price, defense=defense, defenses=defenses, shop=shop,
        weapon_kind=weapon_kind, attack=attack, kire_type=kire_type, attacks=attacks,
        kire_types=kire_types, kire_levels=kire_levels, slots=slots, affinities=affinities,
        native_limits=False,
    )
    try:
        out = write_mod(repo, Path(dest or ".").expanduser(), mod_id, [entry], command="new",
                        mod_name=mod_name, author=author, mod_description=mod_description)
        result = repo.run_tool("check", [str(out)])
    except OSError as exc:
        raise ContentError(str(exc)) from exc
    if result.returncode != 0:
        return int(result.returncode)
    print(f"created {out} ({entry.ctype} content mod; key={entry.key}, native id={entry.native_id})")
    return 0
