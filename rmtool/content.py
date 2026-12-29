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

import re
import shutil
from pathlib import Path

from .relink import RelinkRepo

TYPES = ("item", "armor", "weapon")

#: Lua ``kind`` aliases accepted by mhgu.weapon (see sdk/runtime-mod/lib/mhgu.lua).
WEAPON_KINDS = ("gs", "ls", "sns", "db", "hammer", "hh", "lance", "gl", "sa", "cb", "ig", "lbg", "hbg", "bow")

_REQUIRED_LIBS = ("mhgu.lua", "content.lua", "registry.lua")
_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,48}$")


class ContentError(RuntimeError):
    """Invalid builder parameters or missing SDK helpers."""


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
    key = (value or f"{mod_id}:{ctype}").strip()
    if not key or any(ch in key for ch in ('"', "\\", "\n", "\r")):
        raise ContentError("--content-key must be non-empty without quotes/backslashes/newlines")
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
    lines += [
        f"    kind = {lua_string(weapon_kind)}, data_id = {data_id}, native = true,",
        f"    price = {price}, model_id = {model_id}, rarity = {rarity},",
        f"    levels = {{ {{ attack = {attack}, kire_type = {kire_type} }} }},",
        "})",
    ]
    return "\n".join(lines)


def create_content_mod(
    repo: RelinkRepo,
    mod_id: str,
    *,
    ctype: str,
    native_id: int,
    name: str,
    description: str = "",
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
    defense: int = 12,
    shop: bool = True,
    weapon_kind: str = "gs",
    attack: int = 82,
    kire_type: int = 1,
) -> int:
    """Create a content mod and run upstream rmod_check; returns exit code."""
    if ctype not in TYPES:
        raise ContentError("--type must be one of: " + ", ".join(TYPES))
    if not _ID_RE.match(mod_id):
        raise ContentError("mod id must match [A-Za-z0-9._-]{1,48}: " + mod_id)
    display_name = " ".join(name.split())
    if not display_name:
        raise ContentError("--name is required")
    key = _content_key(mod_id, ctype, content_key)

    lib_src = repo.sdk_dir / "lib"
    missing = [name for name in _REQUIRED_LIBS if not (lib_src / name).is_file()]
    if missing:
        raise ContentError("Relink SDK is missing lib/: " + ", ".join(missing) + f" (under {lib_src})")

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
        defense_v = _require_int("defense", defense, 0, 9999)
        body = _armor_lua(key, name=display_name, description=description, native_id=native_id_v, part=part_v,
                          model_id=model_v, price=price_v, defense=defense_v, shop=shop)
    else:
        if weapon_kind not in WEAPON_KINDS:
            raise ContentError("--kind must be one of: " + ", ".join(WEAPON_KINDS))
        data_v = _require_int("id", native_id, 256, 65535)
        model_v = _require_int("model-id", model_id, 0, 65535)
        price_v = _require_int("price", price, 0, 999999)
        rarity_v = _require_int("rarity", rarity, 0, 20)
        attack_v = _require_int("attack", attack, 0, 9999)
        kire_v = _require_int("kire-type", kire_type, 0, 255)
        body = _weapon_lua(key, name=display_name, description=description, data_id=data_v, weapon_kind=weapon_kind,
                           model_id=model_v, price=price_v, rarity=rarity_v, attack=attack_v, kire_type=kire_v)

    dest_root = Path(dest).expanduser() if dest else Path(".")
    out = dest_root / mod_id
    if out.exists():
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
    (out / "mod.ini").write_text("\n".join(ini) + "\n", encoding="utf-8", newline="\n")

    main_lua = (
        "-- Generated by `rmtool content new` (M3 content builder).\n"
        "-- Declarative content via the upstream mhgu helper library; IDs must not collide with vanilla or other mods.\n"
        "local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()\n\n"
        + body
        + "\n\nmhgu.finalize()\n"
    )
    (out / "main.lua").write_text(main_lua, encoding="utf-8", newline="\n")
    readme = f"""# {mod_display}

Generated by `rmtool content new` ({ctype}). Directory: `{mod_id}`.

- `mod.ini`: kind=lua, entry `main.lua`.
- `main.lua`: declarative `{ctype}` content via `lib/mhgu.lua`; calls `mhgu.finalize()`.
- `lib/`: upstream `mhgu.lua` / `content.lua` / `registry.lua` copies from the Relink SDK.

## Notes

- Native ID used: `{native_id}`. Game IDs must not collide with vanilla rows, other mods or existing saves; check
  `docs/RUNTIME-MODS-API.md` §5.3.8 and back up saves before testing.
- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then check
  `log.txt` for `[rm] ... registered` / load messages.
- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.
"""
    (out / "README.md").write_text(readme, encoding="utf-8", newline="\n")

    result = repo.run_tool("check", [str(out)])
    if result.returncode != 0:
        return int(result.returncode)
    print(f"created {out} ({ctype} content mod; key={key}, native id={native_id})")
    return 0
