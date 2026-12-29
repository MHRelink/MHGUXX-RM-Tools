"""Content-batch builders for RM API mods (M3).

Generates a complete Lua content mod from a small set of validated parameters:
``mod.ini``, ``main.lua`` (using the upstream ``mhgu`` helper library), the
required ``lib/{content,registry,mhgu}.lua`` files copied from the Relink SDK,
and a README.  The generated mod is checked with upstream ``rmod_check.py``.

This is intentionally a first slice: item / armor / weapon declarations with
safe, documented fields.  Complex content (styles, controllers, quests, maps,
monsters, amulets, presets) still belongs in hand-written content or dedicated
builders; see ``docs/ROADMAP.md``.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .relink import RelinkRepo

TYPES = ("item", "armor", "weapon")

#: CLI shorthand. lib/mhgu.lua accepts only seven strings, the rest use kind = class + 7.
WEAPON_KINDS = ("gs", "ls", "sns", "db", "hammer", "hh", "lance", "gl", "sa", "cb", "ig", "lbg", "hbg", "bow")
_NUMERIC_KINDS = {"sns": 8, "hammer": 9, "lance": 10, "sa": 15, "db": 18, "hh": 19, "ig": 20}

_REQUIRED_LIBS = ("mhgu.lua", "content.lua", "registry.lua")
_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,48}$")
_RESERVED_NAME = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.IGNORECASE)
# lib/registry.lua Registry.split_id uses lowercase ASCII namespaced IDs.
_KEY_RE = re.compile(r"[a-z0-9_][a-z0-9_.-]*:[a-z0-9_][a-z0-9_./-]*")


class ContentError(RuntimeError):
    """Invalid builder parameters or missing SDK helpers."""


def validate_mod_id(mod_id: str) -> None:
    """Require a single, portable directory name even when running on Linux."""
    if not _ID_RE.fullmatch(mod_id):
        raise ContentError("mod id must match [A-Za-z0-9._-]{1,48}: " + mod_id)
    if mod_id.endswith(".") or _RESERVED_NAME.fullmatch(mod_id):
        raise ContentError("unsafe mod id for a cross-platform directory: " + mod_id)


@dataclass(frozen=True)
class Declaration:
    ctype: str
    native_id: int
    key: str
    lua: str
    part: int | None = None
    # Shared series fields in runtime/gu/src/equipment/manifest.rs::merge_into.
    armor_series: tuple[int, int, int, bool] | None = None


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


def _content_key(mod_id: str, ctype: str, value: str | None) -> str:
    key = value.strip() if value is not None else f"{mod_id.lower()}:{ctype}"
    if len(key) > 96 or not _KEY_RE.fullmatch(key):
        raise ContentError("--content-key must be a lowercase namespace:path (up to 96 bytes, see lib/registry.lua)")
    return key


def _item_lua(key: str, *, name: str, description: str, native_id: int, icon_type: int, rarity: int, sell_price: int, max_carry: int) -> str:
    fields = [
        f"id = {native_id}",
        f"rarity = {rarity}",
        f"icon_type = {icon_type}",
        f"sell_price = {sell_price}",
        f"max_carry = {max_carry}",
    ]
    lines = [
        f"mhgu.item({lua_string(key)}, {{",
        f"    name = {lua_string(name)},",
    ]
    if description:
        lines.append(f"    description = {lua_string(description)},")
    lines.append(f"    native = {{ {', '.join(fields)} }},")
    lines.append("})")
    return "\n".join(lines)


def _armor_lua(key: str, *, name: str, description: str, native_id: int, part: int, model_id: int,
               price: int, defense: int, shop: bool) -> str:
    lines = [
        f"mhgu.equipment({lua_string(key)}, {{",
        f"    name = {lua_string(name)},",
    ]
    if description:
        lines.append(f"    description = {lua_string(description)},")
    lines += [
        "    native = {",
        f"        id = {native_id}, part = {part}, model_id = {model_id},",
        "        male_wearable = true, female_wearable = true, blade_wearable = true, gunner_wearable = true,",
        f"        price = {price}, shop = {'true' if shop else 'false'},",
        f"        levels = {{ {{ defense = {defense} }} }},",
        "    },",
        "})",
    ]
    return "\n".join(lines)


def _weapon_lua(key: str, *, name: str, description: str, data_id: int, weapon_kind: str, model_id: int,
                price: int, rarity: int, attack: int, kire_type: int) -> str:
    lines = [
        f"mhgu.weapon({lua_string(key)}, {{",
        f"    name = {lua_string(name)},",
    ]
    if description:
        lines.append(f"    description = {lua_string(description)},")
    kind = str(_NUMERIC_KINDS[weapon_kind]) if weapon_kind in _NUMERIC_KINDS else lua_string(weapon_kind)
    lines += [
        f"    kind = {kind}, data_id = {data_id}, native = true,",
        f"    price = {price}, model_id = {model_id}, rarity = {rarity},",
        f"    levels = {{ {{ attack = {attack}, kire_type = {kire_type} }} }},",
        "})",
    ]
    return "\n".join(lines)


def declaration(
    mod_id: str,
    *,
    ctype: str,
    native_id: int,
    name: str,
    description: str = "",
    content_key: str | None = None,
    icon_type: int = 20,
    rarity: int = 1,
    sell_price: int = 1,
    max_carry: int = 10,
    part: int = 0,
    model_id: int = 1,
    price: int = 180,
    defense: int = 12,
    shop: bool = True,
    weapon_kind: str = "gs",
    attack: int = 82,
    kire_type: int = 1,
) -> Declaration:
    """Validate and render one registration without touching the filesystem."""
    if ctype not in TYPES:
        raise ContentError("--type must be one of: " + ", ".join(TYPES))
    display_name = " ".join(name.split())
    if not display_name:
        raise ContentError("--name is required")
    key = _content_key(mod_id, ctype, content_key)

    if ctype == "item":
        native_id_v = _require_int("id", native_id, 2991, 65534)
        icon_type_v = _require_int("icon-type", icon_type, 0, 255)
        rarity_v = _require_int("rarity", rarity, 0, 20)
        sell_v = _require_int("sell-price", sell_price, 0, 999999)
        carry_v = _require_int("max-carry", max_carry, 1, 99)
        body = _item_lua(key, name=display_name, description=description, native_id=native_id_v,
                         icon_type=icon_type_v, rarity=rarity_v, sell_price=sell_v, max_carry=carry_v)
    elif ctype == "armor":
        native_id_v = _require_int("id", native_id, 1287, 65535)
        part_v = _require_int("part", part, 0, 4)
        model_v = _require_int("model-id", model_id, 0, 65535)
        price_v = _require_int("price", price, 0, 999999)
        defense_v = _require_int("defense", defense, 0, 255)
        body = _armor_lua(key, name=display_name, description=description, native_id=native_id_v, part=part_v,
                          model_id=model_v, price=price_v, defense=defense_v, shop=shop)
        return Declaration(ctype, native_id_v, key, body, part_v, (model_v, price_v, defense_v, shop))
    else:
        if weapon_kind not in WEAPON_KINDS:
            raise ContentError("--kind must be one of: " + ", ".join(WEAPON_KINDS))
        native_id_v = _require_int("id", native_id, 256, 65535)
        model_v = _require_int("model-id", model_id, 0, 65535)
        price_v = _require_int("price", price, 0, 999999)
        rarity_v = _require_int("rarity", rarity, 1, 11)
        attack_v = _require_int("attack", attack, 0, 9999)
        kire_v = _require_int("kire-type", kire_type, 0, 163)
        body = _weapon_lua(key, name=display_name, description=description, data_id=native_id_v, weapon_kind=weapon_kind,
                           model_id=model_v, price=price_v, rarity=rarity_v, attack=attack_v, kire_type=kire_v)
    return Declaration(ctype, native_id_v, key, body)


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
    lib_src = repo.sdk_dir / "lib"
    missing = [name for name in _REQUIRED_LIBS if not (lib_src / name).is_file()]
    if missing:
        raise ContentError("Relink SDK is missing lib/: " + ", ".join(missing) + f" (under {lib_src})")

    out = dest_root / mod_id
    if os.path.lexists(out):
        raise ContentError("destination already exists: " + str(out))
    out.mkdir(parents=True)
    (out / "lib").mkdir()
    for name in _REQUIRED_LIBS:
        shutil.copyfile(lib_src / name, out / "lib" / name)

    mod_display = " ".join((mod_name or mod_id).split())
    ini = ["[mod]", f"id = {mod_id}", f"name = {mod_display}", "version = 1.0.0"]
    if author:
        ini.append("author = " + " ".join(author.split()))
    if mod_description:
        ini.append("description = " + " ".join(mod_description.split()))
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
    dest: str | None = None,
    mod_name: str | None = None,
    author: str = "",
    mod_description: str = "",
    **fields: Any,
) -> int:
    """Create a single-entry mod and leave it available for inspection on SDK failure."""
    validate_mod_id(mod_id)
    entry = declaration(mod_id, **fields)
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
