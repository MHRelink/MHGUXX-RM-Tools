"""Tests for effects/traits bindings on item and native weapon rows.

Schema findings (verified against the Relink checkout, read-only):

* Native weapon rows (``runtime/gu/src/equipment/manifest.rs``
  ``NativeWeaponJson``) accept ``effects``/``traits`` arrays
  (``EffectBindingJson``, same semantics as armor) and custom weapon IDs
  (>= 256) are registered by ``equipment/wide.rs::register``, which calls
  ``manager::bind_weapon(effects, traits)`` during batch apply.
  Upstream ``sdk/runtime-mod/lib/mhgu.lua`` however rejects/omits those fields
  in ``WEAPON_FIELDS``/``native_batch`` (``mhgu.weapon`` cannot emit them), so
  the builder emits a raw ``weapons`` group row through ``mhgu.native_rows``
  and replicates the ``weapon_piece`` claim/``content_meta`` side effects
  inline.
* Item rows (``runtime/gu/src/item/manifest.rs`` ``JsonItemEntry``) have
  ``deny_unknown_fields`` and no ``effects``/``traits`` fields; items are not
  equipment binding targets.  The builder rejects item bindings with a
  schema-specific error.

Portable tests use a fake Relink checkout (placeholder SDK ``lib/`` files and
a stub ``rmod_check.py``).  Optional real-checkout tests run the upstream
``rmod_check.py`` on generated mods and execute the generated ``main.lua``
against the real ``lib/mhgu.lua`` / ``lib/registry.lua`` / ``lib/content.lua``
with a mock ``rm`` host under Lua and/or LuaJIT.  Temporary directories are
created under ``$RMTOOL_TEST_TMP`` / ``$TMPDIR`` (the Makefile points it at
``.work/tmp``), never the system temp dir.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

from rmtool import batch  # noqa: E402
from rmtool.content import (  # noqa: E402
    BUILDER_TYPES,
    ContentError,
    create_content_mod,
    declaration,
)
from rmtool.relink import RelinkRepo  # noqa: E402

_LUA_HARNESS = r'''-- Minimal mock Relink host harness for generated binding content mods.
-- Usage: lua harness.lua <mod_dir>
local mod_dir = assert(arg[1], "usage: lua harness.lua <mod_dir>")
local log_lines, log_errors = {}, {}
local metas, hooks, claims, allocs = {}, {}, {}, {}
local registered = nil
local claimed = {}
local file_cache = {}

local function read_file(rel)
    if file_cache[rel] then return file_cache[rel] end
    local path = mod_dir .. "/" .. rel
    local fh, err = io.open(path, "rb")
    assert(fh, "asset_read failed for " .. tostring(rel) .. ": " .. tostring(err))
    local data = fh:read("*a")
    fh:close()
    file_cache[rel] = data
    return data
end

rm = {
    log = function(level, msg)
        level = tostring(level)
        msg = tostring(msg)
        log_lines[#log_lines + 1] = level .. ": " .. msg
        if level == "error" then log_errors[#log_errors + 1] = msg end
    end,
    asset_read = read_file,
    AFTER = 1, BEFORE = 2, AROUND = 3,
    hook = function(target, phase, prio, fn)
        hooks[#hooks + 1] = tostring(target) .. ":" .. tostring(phase)
        return #hooks, nil
    end,
    hook_remove = function() return true end,
    register_content = function(batch)
        assert(registered == nil, "one batch per mod expected")
        registered = batch
        return true
    end,
    content_claim = function(kind, id)
        local k = tostring(kind) .. ":" .. tostring(id)
        if claimed[k] then return nil, "already claimed: " .. k end
        claimed[k] = true
        claims[#claims + 1] = k
        return true
    end,
    content_alloc = function(kind, first, last)
        for id = first, last do
            local k = tostring(kind) .. ":" .. tostring(id)
            if not claimed[k] then
                claimed[k] = true
                allocs[#allocs + 1] = k
                return id
            end
        end
        return nil, "range exhausted"
    end,
    content_meta = function(kind, id, json)
        metas[#metas + 1] = { kind = tostring(kind), id = id, json = json }
        return true
    end,
    data_write = function(name, body)
        error("binding content mod must not write data files: " .. tostring(name))
    end,
}

local chunk, load_err = loadfile(mod_dir .. "/main.lua")
assert(chunk, "load main.lua failed: " .. tostring(load_err))
local ok, run_err = pcall(chunk)
assert(ok, "main.lua failed: " .. tostring(run_err))
assert(#log_errors == 0, "mhgu logged error(s): " .. table.concat(log_errors, " | "))

local finalized = false
for _, line in ipairs(log_lines) do
    if line:find("mhgu: finalized:", 1, true) then finalized = true end
end
assert(finalized, "missing finalized log line:\n" .. table.concat(log_lines, "\n"))

print("HARNESS_OK")
print("REGISTERED=" .. (registered and tostring(registered) or "NONE"))
print("HOOKS=" .. tostring(#hooks))
print("CLAIMS=" .. table.concat(claims, ","))
print("ALLOCS=" .. table.concat(allocs, ","))
for index, meta in ipairs(metas) do
    print("META" .. index .. "=" .. meta.kind .. "|" .. tostring(meta.id) .. "|" .. tostring(meta.json))
end
for _, line in ipairs(log_lines) do print("HARNESS_LOG " .. line) end
'''

_FAKE_STUB_CHECK = (
    "import os, sys\n"
    "sys.exit(int(os.environ.get('STUB_CHECK_RC', '0')))\n"
)


def _real_relink_root() -> Path | None:
    candidates: list[Path] = []
    for env in ("MHGUXX_RELINK", "RMTOOL_TEST_REAL_RELINK"):
        raw = os.environ.get(env)
        if raw:
            candidates.append(Path(raw).expanduser())
    candidates += [REPO.parent / "MHGUXX-Relink", Path.home() / "MHGUXX-Relink"]
    for candidate in candidates:
        try:
            root = candidate.resolve()
        except OSError:
            continue
        sdk = root / "sdk" / "runtime-mod"
        if (sdk / "rmod_check.py").is_file() and (sdk / "lib" / "mhgu.lua").is_file():
            return root
    return None


def _lua_binaries() -> list[str]:
    found: list[str] = []
    for name in ("lua", "luajit"):
        path = shutil.which(name)
        if path:
            found.append(path)
    return found


_REAL_RELINK = _real_relink_root()
_LUA_BINS = _lua_binaries()


def _sandbox_spec(tmp: Path, name: str, entries: list[dict], **extra) -> Path:
    spec_path = tmp / name
    spec_path.write_text(json.dumps({"mod_id": "kit", "entries": entries, **extra}), encoding="utf-8")
    return spec_path


def _nested_params(depth: int) -> dict:
    """Build exactly ``depth`` nested single-key objects (root object counts as 1)."""
    value: object = 1
    for _ in range(depth):
        value = {"a": value}
    return value  # type: ignore[return-value]


def _weapon_entry(weapon_id: int = 31001, **extra) -> dict:
    row = {"type": "weapon", "id": weapon_id, "name": "Bound Edge", "weapon_kind": "gs",
           "attack": [82, 92], "kire_type": 1, "price": 200, "rarity": 2}
    row.update(extra)
    return row


class BindingBuilderTest(unittest.TestCase):
    """Portable tests against a fake Relink checkout."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-content-bindings-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink_root = self.tmp / "MHGUXX-Relink"
        sdk = self.relink_root / "sdk" / "runtime-mod"
        self.lib_dir = sdk / "lib"
        self.lib_dir.mkdir(parents=True)
        for name in ("mhgu.lua", "content.lua", "registry.lua"):
            (self.lib_dir / name).write_text(f"-- fake {name}\n", encoding="utf-8")
        (sdk / "rmod_check.py").write_text(_FAKE_STUB_CHECK, encoding="utf-8")
        self.relink = RelinkRepo(self.relink_root)
        self.dest = self.tmp / "mods"
        self.last_stdout = ""

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def build(self, mod_id: str, **kwargs) -> int:
        kwargs.setdefault("dest", str(self.dest))
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            rc = create_content_mod(self.relink, mod_id, **kwargs)
        self.last_stdout = captured.getvalue()
        return rc

    def main_lua(self, mod_id: str) -> str:
        return (self.dest / mod_id / "main.lua").read_text(encoding="utf-8")

    def readme(self, mod_id: str) -> str:
        return (self.dest / mod_id / "README.md").read_text(encoding="utf-8")

    def assert_content_error(self, needle: str, mod_id: str = "bad-binding", **kwargs) -> str:
        kwargs.setdefault("dest", str(self.dest))
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(self.relink, mod_id, **kwargs)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        self.assertFalse((self.dest / mod_id).exists(), "destination must not be created on validation error")
        return message

    def read_spec_error(self, entries: list[dict], needle: str, **extra) -> str:
        path = _sandbox_spec(self.tmp, "spec-error.json", entries, **extra)
        with self.assertRaises(ContentError) as ctx:
            batch.read_spec(path)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        return message

    def write_batch(self, mod_id: str, entries: list[dict]) -> tuple[list, str]:
        spec = _sandbox_spec(self.tmp, f"{mod_id}.json", entries)
        _, declarations = batch.read_spec(spec)
        out = batch.content.write_mod(self.relink, self.dest, mod_id, declarations, command="batch")
        return declarations, (out / "main.lua").read_text(encoding="utf-8")

    # ------------------------------------------------------------------ declaration / raw weapon row

    def test_weapon_binding_declaration_emits_raw_weapon_group(self) -> None:
        entry = declaration(
            "kit", ctype="weapon", native_id=31001, name="Bound Edge", weapon_kind="gs",
            attacks=[82, 92], kire_types=1, price=200, rarity=2,
            effects=["kit:spark"], traits=["kit:boost", "mhgu:bladescale"],
        )
        self.assertIsNone(entry.mode)
        self.assertEqual(entry.key, "kit:weapon")
        self.assertEqual(entry.effects, ("kit:spark",))
        self.assertEqual(entry.traits, ("kit:boost", "mhgu:bladescale"))
        self.assertEqual(entry.weapon_kind, "gs")
        self.assertEqual([key for key, _ in entry.native_rows], ["weapons"])
        group = entry.native_rows[0][1][0]
        self.assertEqual(group["weapon"], 0)
        row = group["equipments"][0]
        self.assertEqual(
            {key: row[key] for key in ("id", "name", "details", "price", "model_id", "rarity")},
            {"id": 31001, "name": "Bound Edge", "details": "Bound Edge", "price": 200, "model_id": 1, "rarity": 2},
        )
        self.assertEqual(row["levels"], [{"attack": 82, "sharpness_type": 1}, {"attack": 92, "sharpness_type": 1}])
        self.assertEqual(row["effects"], ["kit:spark"])
        self.assertEqual(row["traits"], ["kit:boost", "mhgu:bladescale"])
        # The declaration body is the raw native_rows call (no mhgu.weapon entry).
        self.assertIn("mhgu.native_rows({", entry.lua)
        self.assertIn("weapons = {", entry.lua)
        self.assertIn("weapon = 0,", entry.lua)
        self.assertIn("equipments = {", entry.lua)
        self.assertIn('effects = { "kit:spark" },', entry.lua)
        self.assertIn('traits = { "kit:boost", "mhgu:bladescale" }', entry.lua)
        self.assertNotIn('mhgu.weapon("', entry.lua)

    def test_plain_weapon_declaration_unchanged(self) -> None:
        entry = declaration("kit", ctype="weapon", native_id=31001, name="Edge",
                            weapon_kind="gs", attacks=[82, 92], kire_types=1, price=200, rarity=2)
        self.assertEqual(entry.native_rows, ())
        self.assertEqual(entry.effects, ())
        self.assertEqual(entry.traits, ())
        self.assertIn('mhgu.weapon("kit:weapon", {', entry.lua)
        self.assertIn("kind = \"gs\", data_id = 31001, native = true,", entry.lua)
        self.assertNotIn("mhgu.native_rows", entry.lua)
        self.assertNotIn("effects", entry.lua)
        # Explicit empty arrays normalize to the same plain path.
        empty = declaration("kit", ctype="weapon", native_id=31001, name="Edge",
                            weapon_kind="gs", attack=82, kire_type=1, effects=[], traits=[])
        self.assertIn('mhgu.weapon("kit:weapon", {', empty.lua)
        self.assertEqual(empty.effects, ())

    def test_weapon_binding_level_mapping_and_kind_class(self) -> None:
        entry = declaration(
            "kit", ctype="weapon", native_id=32001, name="Bound Bow", weapon_kind="bow",
            attacks=[100, 120], kire_types=[2, 3], kire_levels=[1, 4], slots=[0, 2],
            affinities=[-5, 10], defenses=[3, 7],
            effects=[{"template": "mhgu:particle", "params": {"count": 2}}],
        )
        group = entry.native_rows[0][1][0]
        self.assertEqual(group["weapon"], 10)  # bow = kind 17 -> GU class 10
        row = group["equipments"][0]
        self.assertEqual(row["levels"], [
            {"attack": 100, "sharpness_type": 2, "sharpness_level": 1, "slots": 0, "affinity": -5, "defense": 3},
            {"attack": 120, "sharpness_type": 3, "sharpness_level": 4, "slots": 2, "affinity": 10, "defense": 7},
        ])
        self.assertEqual(row["effects"], [{"template": "mhgu:particle", "params": {"count": 2}}])
        self.assertNotIn("traits", row)
        # db = kind 18 -> class 11 (numeric kind alias table, not a native alias).
        db = declaration("kit", ctype="weapon", native_id=32002, name="Bound DB", weapon_kind="db",
                         attack=50, kire_type=1, traits=["mhgu:bladescale"])
        self.assertEqual(db.native_rows[0][1][0]["weapon"], 11)

    def test_weapon_binding_name_resolution_matches_text(self) -> None:
        entry = declaration(
            "kit", ctype="weapon", native_id=31001, name="English Edge", weapon_kind="gs",
            attack=82, kire_type=1,
            name_locales={"zh": "中文刀", "ja": "日本語"}, description_locales={"zh": "中文说明"},
            effects=["kit:spark"],
        )
        row = entry.native_rows[0][1][0]["equipments"][0]
        # mhgu.lua text(): default locale zh wins, then en, ja, ko, ...
        self.assertEqual(row["name"], "中文刀")
        self.assertEqual(row["details"], "中文说明")
        entry = declaration(
            "kit", ctype="weapon", native_id=31002, name="English Edge", weapon_kind="gs",
            attack=82, kire_type=1, name_locales={"ja": "日本語"}, effects=["kit:spark"],
        )
        row = entry.native_rows[0][1][0]["equipments"][0]
        # plain name is merged as en; ja is checked after en -> en wins.
        self.assertEqual(row["name"], "English Edge")
        self.assertEqual(row["details"], "English Edge")
        entry = declaration(
            "kit", ctype="weapon", native_id=31003, name=None, weapon_kind="gs",
            attack=82, kire_type=1, name_locales={"ko": "한국어"}, effects=["kit:spark"],
        )
        row = entry.native_rows[0][1][0]["equipments"][0]
        self.assertEqual(row["name"], "한국어")
        self.assertEqual(row["details"], "한국어")

    def test_weapon_binding_build_single_mod(self) -> None:
        rc = self.build(
            "demo-bw", ctype="weapon", native_id=31001, name="Bound Edge",
            attacks=[82, 92], kire_types=1, price=200, rarity=2,
            effects=["demo:spark"], traits=["mhgu:bladescale"],
        )
        self.assertEqual(rc, 0)
        self.assertIn(
            "created " + str(self.dest / "demo-bw")
            + " (weapon content mod with bindings; key=demo-bw:weapon, native id=31001, 1 effect binding(s), "
            "1 trait binding(s), raw native row via mhgu.native_rows)",
            self.last_stdout,
        )
        main = self.main_lua("demo-bw")
        self.assertEqual(main.count("mhgu.native_rows({"), 1)
        self.assertNotIn('mhgu.weapon("', main)
        self.assertIn("weapon = 0,", main)
        self.assertIn('effects = { "demo:spark" },', main)
        self.assertIn('traits = { "mhgu:bladescale" }', main)
        # Inline weapon_piece claim + content_meta replication (no mhgu.weapon entry).
        self.assertIn('rm.content_claim("weapon_piece", data_id)', main)
        self.assertIn('rm.content_meta("weapon_piece", data_id, ', main)
        self.assertIn('\\"id\\":\\"demo-bw:weapon\\",\\"name\\":\\"Bound Edge\\",\\"piece_id\\":31001,\\"kind\\":7', main)
        self.assertIn('rm.content_claim("weapon_piece", data_id)', main)
        self.assertIn('error("demo-bw:weapon: data_id 0x7919: "', main)
        readme = self.readme("demo-bw")
        for needle in (
            "- Content key: `demo-bw:weapon`; type: `weapon`; native ID: `31001`.",
            "- Native weapon effect bindings (raw `weapons` row `effects`): `demo:spark`",
            "- Native weapon trait bindings (raw `weapons` row `traits`): `mhgu:bladescale`",
            "emitted as a raw `weapons` batch",
            "`WEAPON_FIELDS`/`native_batch` do not expose those",
            "The GU backend",
            "`NativeWeaponJson`",
            "wide::register",
            "replicates `mhgu.weapon(..., { native = true })`'s",
            "`mhgu.recipe(..., { native = true })` cannot target it",
            "The `mhgu: finalized:",
            "Real in-game effect/trait behavior",
            "Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
        ):
            self.assertIn(needle, readme)

    def test_item_bindings_rejected_with_schema_reason(self) -> None:
        message = self.assert_content_error(
            "--effects/--traits are not supported for item",
            ctype="item", native_id=5301, name="Seal", effects=["kit:spark"],
        )
        for needle in (
            "runtime/gu/src/item/manifest.rs",
            "JsonItemEntry",
            "deny_unknown_fields",
            "not equipment",
            "EquipmentTarget",
            "armor",
            "weapon",
        ):
            self.assertIn(needle, message)
        for kwargs in (
            dict(ctype="item", native_id=5301, name="Seal", traits=["mhgu:bladescale"]),
            dict(ctype="item", native_id=5301, name="Seal", effects=[]),
            dict(ctype="item", native_id=5301, name="Seal", effects=[{"template": "mhgu:particle"}]),
        ):
            with self.subTest(kwargs=kwargs):
                self.assert_content_error("--effects/--traits are not supported for item", **kwargs)

    # ------------------------------------------------------------------ validation errors

    def test_weapon_binding_validation_errors(self) -> None:
        cases: list[tuple[str, dict]] = [
            ("weapon.effects must be an array", dict(ctype="weapon", native_id=31001, name="W", effects="kit:spark")),
            ("weapon.effects[1] must be a non-empty preset/template name string without NUL", dict(ctype="weapon", native_id=31001, name="W", effects=[""])),
            ("weapon.effects[1]: unknown field(s): kind", dict(ctype="weapon", native_id=31001, name="W", effects=[{"template": "mhgu:particle", "kind": 1}])),
            ("weapon.effects[1]: cannot specify both template and preset", dict(ctype="weapon", native_id=31001, name="W", effects=[{"template": "mhgu:particle", "preset": "kit:x"}])),
            ("weapon.effects[1]: must specify either template or preset", dict(ctype="weapon", native_id=31001, name="W", effects=[{"params": {"count": 1}}])),
            ("bare effect bindings resolve as effect presets only", dict(ctype="weapon", native_id=31001, name="W", effects=["mhgu:particle"])),
            ("builtin trait template, not a effect template", dict(ctype="weapon", native_id=31001, name="W", effects=[{"template": "mhgu:bladescale"}])),
            ("unknown builtin mhgu:* template 'mhgu:nope'", dict(ctype="weapon", native_id=31001, name="W", traits=["mhgu:nope"])),
            ("builtin effect template, not a trait template", dict(ctype="weapon", native_id=31001, name="W", traits=["mhgu:particle"])),
            ("uses the reserved mhgu:* namespace", dict(ctype="weapon", native_id=31001, name="W", effects=[{"preset": "mhgu:particle"}])),
            ("weapon.effects[1].params must be a JSON object/table", dict(ctype="weapon", native_id=31001, name="W", effects=[{"template": "mhgu:particle", "params": [1]}])),
            ("weapon.effects[1].params must not be an empty object/table", dict(ctype="weapon", native_id=31001, name="W", effects=[{"template": "mhgu:particle", "params": {}}])),
            ("weapon.traits[1].params.x must not be null", dict(ctype="weapon", native_id=31001, name="W", traits=[{"template": "mhgu:bladescale", "params": {"x": None}}])),
            ("weapon.effects[1].params.a numeric magnitude exceeds 4294967295", dict(ctype="weapon", native_id=31001, name="W", effects=[{"template": "mhgu:particle", "params": {"a": 4294967296}}])),
            ("--effects/--traits are only valid with --type armor or --type weapon", dict(ctype="style", name="S", effects=["kit:x"])),
            ("--effects/--traits are only valid with --type armor or --type weapon", dict(ctype="quest", name="Q", effects=["kit:x"])),
            ("--template/--preset/--params are only valid with --type effect_preset or --type trait_preset", dict(ctype="weapon", native_id=31001, name="W", template="mhgu:particle")),
        ]
        for needle, kwargs in cases:
            with self.subTest(needle=needle, kwargs=kwargs):
                self.assert_content_error(needle, **kwargs)
        # External provider names and valid detailed objects pass through.
        entry = declaration(
            "kit", ctype="weapon", native_id=31001, name="W", attack=82, kire_type=1,
            effects=["other:spark", {"template": "provider:fx", "params": {"a": 1}}],
            traits=["other:boost", {"preset": "provider:boost"}],
        )
        self.assertEqual(entry.effects, ("other:spark", {"template": "provider:fx", "params": {"a": 1}}))
        self.assertEqual(entry.traits, ("other:boost", {"preset": "provider:boost"}))

    def test_weapon_binding_params_depth_limit(self) -> None:
        # batch(0) -> weapons(1) -> group(2) -> equipments(3) -> row(4) -> effects(5) -> binding(6) -> params(7).
        # Tables at depth 15 are accepted; a table at depth 16 fails mhgu.lua native_json (assert depth < 16).
        entry = declaration("kit", ctype="weapon", native_id=31001, name="W", attack=82, kire_type=1,
                            effects=[{"template": "mhgu:particle", "params": _nested_params(9)}])
        self.assertEqual(entry.effects[0]["params"], _nested_params(9))
        with self.assertRaises(ContentError) as ctx:
            declaration("kit", ctype="weapon", native_id=31001, name="W", attack=82, kire_type=1,
                        effects=[{"template": "mhgu:particle", "params": _nested_params(10)}])
        self.assertIn("table nesting exceeds mhgu.lua native_json depth limit", str(ctx.exception))

    # ------------------------------------------------------------------ batch merging / cross refs

    def test_batch_presets_weapon_armor_merge(self) -> None:
        entries = [
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle", "params": {"count": 4}},
            {"type": "trait_preset", "content_key": "kit:base", "template": "mhgu:bladescale"},
            {"type": "trait_preset", "content_key": "kit:boost", "preset": "kit:base", "params": {"restore": 8}},
            _weapon_entry(31001, effects=["kit:spark"], traits=["kit:boost", "mhgu:evade_reload"]),
            {"type": "armor", "id": 1401, "name": "Helm", "part": 0, "defense": 12,
             "effects": ["kit:spark"], "traits": ["kit:boost"]},
            _weapon_entry(31002, name="Plain Edge", attack=90, kire_type=1, price=250, rarity=3),
        ]
        spec = _sandbox_spec(self.tmp, "bind-kit.json", entries)
        _, declarations = batch.read_spec(spec)
        self.assertEqual(
            [(e.ctype, e.key, bool(e.native_rows)) for e in declarations],
            [
                ("effect_preset", "kit:spark", True),
                ("trait_preset", "kit:base", True),
                ("trait_preset", "kit:boost", True),
                ("weapon", "kit:weapon/31001", True),
                ("armor", "kit:armor/1401/0", False),
                ("weapon", "kit:weapon/31002", False),
            ],
        )
        main = self.write_batch("kit", entries)[1]
        self.assertEqual(main.count("mhgu.native_rows({"), 1)
        self.assertIn('mhgu.weapon("kit:weapon/31002", {', main)
        self.assertNotIn('mhgu.weapon("kit:weapon/31001"', main)
        # Mixed keys under one native_rows call: weapons + presets.
        self.assertIn("    weapons = {", main)
        self.assertIn("    effect_presets = {", main)
        self.assertIn("    trait_presets = {", main)
        self.assertIn('effects = { "kit:spark" }', main)
        self.assertIn('traits = { "kit:boost", "mhgu:evade_reload" }', main)
        # Raw weapon row is emitted before/inside the merged native_rows block; claim block follows it.
        self.assertLess(main.index("    weapons = {"), main.index("rm.content_claim(\"weapon_piece\", data_id)"))
        readme = (self.dest / "kit" / "README.md").read_text(encoding="utf-8")
        for needle in (
            "- effect_preset `kit:spark` (native `effect_presets` preset; template `mhgu:particle`; merged into one `mhgu.native_rows` call)",
            "- weapon `kit:weapon/31001` (native raw weapon row; 1 effect binding(s), 2 trait binding(s); emitted via `mhgu.native_rows` with inline weapon_piece claim/content_meta)",
            "- armor `kit:armor/1401/0` (native ID `1401`; 1 effect binding(s), 1 trait binding(s))",
            "- weapon `kit:weapon/31002` (native ID `31002`)",
        ):
            self.assertIn(needle, readme)

    def test_batch_binding_report(self) -> None:
        spec = _sandbox_spec(self.tmp, "bind-report.json", [
            _weapon_entry(31001, effects=["kit:spark"]),
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["entries"], [
            {"type": "weapon", "id": 31001, "content_key": "kit:weapon/31001"},
            {"type": "effect_preset", "id": None, "content_key": "kit:spark", "mode": "native"},
        ])

    def test_batch_weapon_binding_cross_store_errors(self) -> None:
        self.read_spec_error([
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:bladescale"},
            _weapon_entry(31001, effects=["kit:boost"]),
        ], "weapon 'kit:weapon/31001': effects[1] 'kit:boost' is declared as trait_presets in this batch")
        self.read_spec_error([
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
            _weapon_entry(31001, traits=["kit:spark"]),
        ], "weapon 'kit:weapon/31001': traits[1] 'kit:spark' is declared as effect_presets in this batch")
        self.read_spec_error([
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
            _weapon_entry(31001, effects=[{"preset": "kit:spark"}], traits=["kit:spark"]),
        ], "weapon 'kit:weapon/31001': traits[1] 'kit:spark' is declared as effect_presets in this batch")
        # Direct declaration() cannot see same-batch presets; validate_native_bundle does.
        declarations = [
            declaration("kit", ctype="effect_preset", content_key="kit:spark", template="mhgu:particle"),
            declaration("kit", ctype="weapon", native_id=31001, name="W", attack=82, kire_type=1,
                        traits=["kit:spark"]),
        ]
        with self.assertRaises(ContentError) as ctx:
            batch.content.validate_native_bundle(declarations)
        self.assertIn("weapon 'kit:weapon': traits[1] 'kit:spark' is declared as effect_presets", str(ctx.exception))
        # Matching same-batch references are accepted.
        declarations, _ = self.write_batch("cross-ok", [
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:bladescale"},
            _weapon_entry(31001, effects=["kit:spark"], traits=["kit:boost"]),
        ])
        self.assertEqual(declarations[-1].effects, ("kit:spark",))
        self.assertEqual(declarations[-1].traits, ("kit:boost",))

    def test_batch_recipe_rules_with_binding_weapon(self) -> None:
        binding = _weapon_entry(31001, effects=["kit:spark"])
        plain = _weapon_entry(31002, name="Plain Edge", attack=90, kire_type=1)
        # Native recipe target must be an mhgu.weapon entry; raw binding weapons are rejected.
        self.read_spec_error([
            binding,
            {"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31001",
                                          "materials": [{"item": 100, "qty": 1}]}},
        ], "recipe target 'kit:weapon/31001' has effects/traits bindings and is emitted as a raw native weapon row")
        self.read_spec_error([
            plain,
            binding,
            {"type": "recipe", "native": {"kind": "derive", "target": "kit:weapon/31002", "level": 1,
                                          "to": "kit:weapon/31001", "materials": [{"item": 100, "qty": 1}]}},
        ], "recipe.to 'kit:weapon/31001' has effects/traits bindings and is emitted as a raw native weapon row")
        # Binding weapon + native recipe on a plain weapon in the same batch is allowed.
        spec = _sandbox_spec(self.tmp, "bind-recipe.json", [
            binding,
            plain,
            {"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31002",
                                          "materials": [{"item": 100, "qty": 1}]}},
            {"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/31002"}},
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        main = (self.tmp / "out" / "kit" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('mhgu.weapon("kit:weapon/31002", {', main)
        self.assertIn('mhgu.recipe("kit:recipe/1", {', main)
        self.assertIn("mhgu.native_rows({", main)
        self.assertIn('effects = { "kit:spark" }', main)

    def test_plain_item_armor_weapon_static_outputs_unchanged(self) -> None:
        self.build("plain-item", ctype="item", native_id=5301, name="Seal")
        item_main = self.main_lua("plain-item")
        self.assertIn('mhgu.item("plain-item:item", {', item_main)
        self.assertNotIn("mhgu.native_rows", item_main)
        self.assertNotIn("effects", item_main)
        self.build("plain-armor", ctype="armor", native_id=1401, name="Helm")
        armor_main = self.main_lua("plain-armor")
        self.assertIn('mhgu.equipment("plain-armor:armor", {', armor_main)
        self.assertIn("levels = { { defense = 12 } },", armor_main)
        self.assertNotIn("effects", armor_main)
        self.assertNotIn("mhgu.native_rows", armor_main)
        self.build("plain-weapon", ctype="weapon", native_id=31001, name="Edge")
        weapon_main = self.main_lua("plain-weapon")
        self.assertIn('mhgu.weapon("plain-weapon:weapon", {', weapon_main)
        self.assertNotIn("mhgu.native_rows", weapon_main)
        self.assertNotIn("content_claim", weapon_main)

    # ------------------------------------------------------------------ CLI / help

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", *args],
            cwd=REPO, capture_output=True, encoding="utf-8",
        )

    def test_cli_weapon_bindings_and_item_errors(self) -> None:
        proc = self.run_cli(
            "content", "new", "cli-bw", "--type", "weapon", "--id", "31001", "--name", "Bound Edge",
            "--attack", "82,92", "--kire-type", "1", "--effects", "cli:spark", "--traits", "mhgu:bladescale",
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(
            "created " + str(self.dest / "cli-bw")
            + " (weapon content mod with bindings; key=cli-bw:weapon, native id=31001, 1 effect binding(s), "
            "1 trait binding(s), raw native row via mhgu.native_rows)",
            proc.stdout,
        )
        main = (self.dest / "cli-bw" / "main.lua").read_text(encoding="utf-8")
        self.assertIn("weapons = {", main)
        self.assertIn('effects = { "cli:spark" }', main)
        self.assertIn('traits = { "mhgu:bladescale" }', main)
        self.assertIn('rm.content_claim("weapon_piece", data_id)', main)
        readme = (self.dest / "cli-bw" / "README.md").read_text(encoding="utf-8")
        self.assertIn("- Native weapon effect bindings (raw `weapons` row `effects`): `cli:spark`", readme)
        self.assertIn("- Native weapon trait bindings (raw `weapons` row `traits`): `mhgu:bladescale`", readme)

        cases = [
            (["content", "new", "x", "--type", "item", "--id", "5301", "--name", "Seal", "--effects", "kit:spark",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--effects/--traits are not supported for item"),
            (["content", "new", "x", "--type", "item", "--id", "5301", "--name", "Seal", "--traits", "mhgu:bladescale",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--effects/--traits are not supported for item"),
            (["content", "new", "x", "--type", "weapon", "--id", "31001", "--name", "W", "--effects", "mhgu:particle",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "bare effect bindings resolve as effect presets only"),
            (["content", "new", "x", "--type", "weapon", "--id", "31001", "--name", "W", "--traits", "mhgu:particle",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "builtin effect template, not a trait template"),
            (["content", "new", "x", "--type", "style", "--name", "S", "--effects", "kit:spark",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--effects/--traits are only valid with --type armor or --type weapon"),
            (["content", "new", "x", "--type", "weapon", "--id", "31001", "--name", "W", "--traits", "kit:a,,kit:b",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "has an empty value in comma-separated list"),
        ]
        for args, needle in cases:
            with self.subTest(needle=needle):
                shutil.rmtree(self.dest / "x", ignore_errors=True)
                proc = self.run_cli(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn(needle, proc.stderr)
                self.assertFalse((self.dest / "x").exists())

    def test_batch_item_and_weapon_binding_field_errors(self) -> None:
        self.read_spec_error([{"type": "item", "id": 5301, "name": "Seal", "effects": ["kit:spark"]}],
                             "--effects/--traits are not supported for item")
        self.read_spec_error([{"type": "item", "id": 5301, "name": "Seal", "traits": ["mhgu:bladescale"]}],
                             "--effects/--traits are not supported for item")
        self.read_spec_error([{"type": "item", "id": 5301, "name": "Seal", "effects": "kit:spark"}],
                             "effects must be an array of binding names/objects or null")
        self.read_spec_error([{"type": "item", "id": 5301, "name": "Seal", "effects": [5]}],
                             "effects[1] must be a preset/template name string or a {template|preset, params?} object")
        self.read_spec_error([_weapon_entry(31001, effects="kit:spark")],
                             "effects must be an array of binding names/objects or null")
        self.read_spec_error([_weapon_entry(31001, traits=[{"template": "mhgu:bladescale", "kind": 1}])],
                             "traits[1]: unknown field(s): kind")
        self.read_spec_error([_weapon_entry(31001, effects=[{"template": "mhgu:particle", "params": "x"}])],
                             "effects[1].params must be an object or null")
        self.read_spec_error([_weapon_entry(31001, effects=["mhgu:particle"])],
                             "bare effect bindings resolve as effect presets only")
        self.read_spec_error([_weapon_entry(31001, traits=["mhgu:nope"])],
                             "unknown builtin mhgu:* template 'mhgu:nope'")
        # The batch-level duplicate weapon ID check in read_spec still fires before native_rows merging.
        self.read_spec_error([_weapon_entry(31001), _weapon_entry(31001)], "duplicate weapon ID 31001")

    def test_help_documents_binding_targets(self) -> None:
        proc = self.run_cli("content", "new", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = " ".join(proc.stdout.split())
        for needle in (
            "armor or native weapon: comma-separated effect binding names",
            "Not supported for item (GU JsonItemEntry has no effects/traits fields",
            "armor or native weapon: comma-separated trait binding names",
            "native weapons are emitted as raw `weapons` rows via mhgu.native_rows",
        ):
            self.assertIn(needle, text, proc.stdout)
        proc = self.run_cli("content", "batch", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = " ".join(proc.stdout.split())
        for needle in (
            "native weapon entries also accept effects/traits",
            "emitted on a raw weapons row via mhgu.native_rows, with inline weapon_piece claim/content_meta",
            "item entries reject effects/traits (GU JsonItemEntry has no binding fields and items are not equipment targets)",
        ):
            self.assertIn(needle, text, proc.stdout)


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealBindingCheckTest(unittest.TestCase):
    """Run the real upstream ``rmod_check.py`` on generated item/weapon binding mods."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-bind-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def check_dir(self, mod_dir: Path) -> None:
        check = self.relink.run_tool("check", [str(mod_dir)], capture=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("0 error(s), 0 warning(s)", check.stdout)

    def test_real_rmod_check_accepts_weapon_binding_mods(self) -> None:
        cases = [
            ("real-bw-min", dict(ctype="weapon", native_id=31001, name="Bound Edge",
                                 effects=["real:spark"], traits=["mhgu:bladescale"])),
            ("real-bw-full", dict(ctype="weapon", native_id=31002, name="Bound Full", weapon_kind="ls",
                                  attacks=[120, 140, 160], kire_types=[1, 2, 3], kire_levels=[2, 4, 6],
                                  slots=[1, 2, 3], affinities=[0, 5, 10], defenses=[1, 2, 3],
                                  price=500, rarity=5,
                                  effects=[{"template": "mhgu:particle", "params": {"count": 3, "color": [1.0, 0.5]}},
                                           {"preset": "other:fx"}],
                                  traits=[{"template": "mhgu:bladescale", "params": {"restore": 9}},
                                          {"preset": "other:boost"}])),
        ]
        for mod_id, kwargs in cases:
            with self.subTest(mod_id=mod_id):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = create_content_mod(self.relink, mod_id, dest=str(self.tmp), **kwargs)
                self.assertEqual(rc, 0, mod_id)
                self.check_dir(self.tmp / mod_id)
        spec = _sandbox_spec(self.tmp, "bind-kit.json", [
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle", "params": {"count": 4}},
            {"type": "trait_preset", "content_key": "kit:base", "template": "mhgu:bladescale"},
            {"type": "trait_preset", "content_key": "kit:boost", "preset": "kit:base", "params": {"restore": 8}},
            _weapon_entry(31001, effects=["kit:spark"], traits=["kit:boost", "mhgu:evade_reload"]),
            {"type": "armor", "id": 1401, "name": "Helm", "part": 0, "defense": 12,
             "effects": ["kit:spark"], "traits": ["kit:boost"]},
            _weapon_entry(31002, name="Plain Edge", attack=90, kire_type=1, price=250, rarity=3),
            {"type": "item", "id": 5301, "name": "Workshop Seal"},
            {"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31002",
                                          "materials": [{"item": "kit:item/5301", "qty": 2}, {"item": 100, "qty": 1}]}},
            {"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/31002"}},
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.check_dir(self.tmp / "out" / "kit")

    def test_real_item_metadata_still_works_but_item_bindings_are_rejected(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = create_content_mod(self.relink, "real-item", ctype="item", native_id=5301,
                                    name="Workshop Seal", dest=str(self.tmp))
        self.assertEqual(rc, 0)
        self.check_dir(self.tmp / "real-item")
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(self.relink, "real-item-bad", ctype="item", native_id=5302,
                               name="Bad Item", effects=["real:spark"], dest=str(self.tmp))
        self.assertIn("--effects/--traits are not supported for item", str(ctx.exception))
        self.assertFalse((self.tmp / "real-item-bad").exists())


@unittest.skipUnless(
    _REAL_RELINK is not None and _LUA_BINS,
    "real MHGUXX-Relink checkout and lua/luajit binary required (set MHGUXX_RELINK; install lua or luajit)",
)
class RealBindingLuaTest(unittest.TestCase):
    """Execute generated binding mods against real ``lib/mhgu.lua`` with a mock host."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-bind-lua-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.harness = self.tmp / "harness.lua"
        self.harness.write_text(_LUA_HARNESS, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_mod(self, mod_dir: Path, harness: Path | None = None) -> dict:
        binary = _LUA_BINS[0]
        proc = subprocess.run([binary, str(harness or self.harness), str(mod_dir)],
                              capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out: dict[str, object] = {"metas": {}, "raw": proc.stdout}
        for line in proc.stdout.splitlines():
            if line.startswith("REGISTERED="):
                raw = line[len("REGISTERED="):]
                out["registered"] = None if raw == "NONE" else json.loads(raw)
            elif line.startswith("CLAIMS="):
                out["claims"] = [part for part in line[len("CLAIMS="):].split(",") if part]
            elif line.startswith("ALLOCS="):
                out["allocs"] = [part for part in line[len("ALLOCS="):].split(",") if part]
            elif line.startswith("HOOKS="):
                out["hooks"] = int(line[len("HOOKS="):])
            elif line.startswith("META") and "=" in line:
                _key, payload = line.split("=", 1)
                kind, mid, meta_json = payload.split("|", 2)
                out["metas"].setdefault(kind, []).append((int(mid), json.loads(meta_json)))  # type: ignore[union-attr]
        return out

    def test_real_lua_weapon_binding_rows_and_claims(self) -> None:
        spec = _sandbox_spec(self.tmp, "bind-weapon.json", [
            _weapon_entry(31001, name="Bound Edge", attack=[82, 92], kire_type=1,
                          kire_level=3, slots=[1, 2], affinity=5,
                          effects=["kit:spark"], traits=["kit:boost", "mhgu:evade_reload"]),
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle", "params": {"count": 4}},
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:bladescale"},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        expected_row = {
            "id": 31001, "name": "Bound Edge", "details": "Bound Edge",
            "price": 200, "model_id": 1, "rarity": 2,
            "levels": [
                {"attack": 82, "sharpness_type": 1, "sharpness_level": 3, "slots": 1, "affinity": 5},
                {"attack": 92, "sharpness_type": 1, "sharpness_level": 3, "slots": 2, "affinity": 5},
            ],
            "effects": ["kit:spark"],
            "traits": ["kit:boost", "mhgu:evade_reload"],
        }
        expected_batch = {
            "weapons": [{"weapon": 0, "equipments": [expected_row]}],
            "effect_presets": {"kit:spark": {"template": "mhgu:particle", "params": {"count": 4}}},
            "trait_presets": {"kit:boost": {"template": "mhgu:bladescale"}},
        }
        expected_meta = {
            "id": "kit:weapon/31001", "name": "Bound Edge", "piece_id": 31001, "kind": 7, "base_id": 1,
            "icon_slot": None, "style": None, "obtain_box": False, "box_level": 1, "obtain": None, "instance": None,
        }
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                self.assertEqual(data["registered"], expected_batch)
                self.assertEqual(data["claims"], ["weapon_piece:31001"])
                self.assertEqual(data["allocs"], [])
                self.assertEqual(data["metas"], {"weapon_piece": [(31001, expected_meta)]})
                self.assertEqual(data["hooks"], 0)

    def test_real_lua_mixed_plain_and_binding_weapon_and_recipe(self) -> None:
        spec = _sandbox_spec(self.tmp, "bind-mixed.json", [
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle", "params": {"count": 4}},
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:bladescale"},
            _weapon_entry(31001, name="Bound Edge", attack=[82, 92], kire_type=1,
                          effects=["kit:spark"], traits=["kit:boost", "mhgu:evade_reload"]),
            _weapon_entry(31002, name="Plain Edge", attack=[90, 100], kire_type=1, price=250, rarity=3),
            {"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/31002"}},
            {"type": "item", "id": 5301, "name": "Workshop Seal"},
            {"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31002",
                                          "materials": [{"item": "kit:item/5301", "qty": 1}]}},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                registered = data["registered"]
                assert isinstance(registered, dict)
                groups = registered["weapons"]
                self.assertEqual(len(groups), 2)
                # Pending mhgu.weapon groups come first (with recipes attached), raw binding groups are appended.
                plain_group = next(g for g in groups if g["equipments"][0]["id"] == 31002)
                bound_group = next(g for g in groups if g["equipments"][0]["id"] == 31001)
                plain = plain_group["equipments"][0]
                self.assertEqual(plain_group["weapon"], 0)
                self.assertIs(plain["shop"], True)
                self.assertEqual(plain["forge_recipe"], {"materials": [[5301, 1]]})
                self.assertNotIn("effects", plain)
                self.assertNotIn("traits", plain)
                self.assertEqual(bound_group, {"weapon": 0, "equipments": [{
                    "id": 31001, "name": "Bound Edge", "details": "Bound Edge", "price": 200,
                    "model_id": 1, "rarity": 2,
                    "levels": [{"attack": 82, "sharpness_type": 1}, {"attack": 92, "sharpness_type": 1}],
                    "effects": ["kit:spark"], "traits": ["kit:boost", "mhgu:evade_reload"],
                }]})
                # Raw binding weapon claims/meta inline before finalize; plain weapon claims/meta in finalize.
                self.assertEqual(data["claims"], ["weapon_piece:31001", "weapon_piece:31002"])
                metas = data["metas"]["weapon_piece"]
                self.assertEqual([meta[0] for meta in metas], [31001, 31002])
                self.assertEqual([meta[1]["id"] for meta in metas], ["kit:weapon/31001", "kit:weapon/31002"])
                self.assertEqual(metas[0][1], {
                    "id": "kit:weapon/31001", "name": "Bound Edge", "piece_id": 31001, "kind": 7, "base_id": 1,
                    "icon_slot": None, "style": None, "obtain_box": False, "box_level": 1, "obtain": None,
                    "instance": None,
                })
                self.assertEqual(registered["items"][0]["id"], 5301)
                self.assertIn("mhgu: finalized: 1 weapon(s)", data["raw"])

    def test_real_lua_weapon_and_armor_bindings_share_presets(self) -> None:
        spec = _sandbox_spec(self.tmp, "bind-mixed-targets.json", [
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle", "params": {"count": 4}},
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:bladescale"},
            _weapon_entry(31001, effects=["kit:spark"], traits=["kit:boost"]),
            {"type": "armor", "id": 1401, "name": "Helm", "part": 0, "defense": 12,
             "effects": ["kit:spark"], "traits": ["kit:boost"]},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                registered = data["registered"]
                assert isinstance(registered, dict)
                self.assertEqual(registered["weapons"][0]["equipments"][0]["effects"], ["kit:spark"])
                self.assertEqual(registered["weapons"][0]["equipments"][0]["traits"], ["kit:boost"])
                self.assertEqual(registered["armor"][0]["effects"], ["kit:spark"])
                self.assertEqual(registered["armor"][0]["traits"], ["kit:boost"])
                self.assertEqual(registered["effect_presets"], {"kit:spark": {"template": "mhgu:particle", "params": {"count": 4}}})
                self.assertEqual(registered["trait_presets"], {"kit:boost": {"template": "mhgu:bladescale"}})
                self.assertEqual(data["claims"], ["weapon_piece:31001"])
                self.assertEqual(data["allocs"], ["equipment:28672"])
                self.assertEqual(data["metas"]["weapon_piece"][0][0], 31001)
                self.assertEqual(data["metas"]["equipment"][0][0], 28672)

    def test_real_lua_weapon_binding_localized_name(self) -> None:
        spec = _sandbox_spec(self.tmp, "bind-name.json", [
            _weapon_entry(31001, name="English Edge", effects=["kit:spark"],
                          name_locales={"zh": "中文刀", "ja": "日本語"}, description_locales={"zh": "中文说明"}),
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                row = data["registered"]["weapons"][0]["equipments"][0]
                self.assertEqual((row["name"], row["details"]), ("中文刀", "中文说明"))
                self.assertEqual(data["metas"]["weapon_piece"][0][1]["name"], "中文刀")

    def test_real_lua_binding_weapon_claim_conflict_errors(self) -> None:
        # Pre-claim weapon_piece:31001; the inline claim must fail like mhgu.weapon's apply_weapons.
        conflict = self.tmp / "conflict.lua"
        conflict.write_text(_LUA_HARNESS.replace("local claimed = {}", 'local claimed = { ["weapon_piece:31001"] = true }'),
                            encoding="utf-8")
        spec = _sandbox_spec(self.tmp, "bind-conflict.json", [
            _weapon_entry(31001, effects=["kit:spark"]),
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        binary = _LUA_BINS[0]
        proc = subprocess.run([binary, str(conflict), str(self.tmp / "mods" / "kit")],
                              capture_output=True, encoding="utf-8", timeout=30)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("kit:weapon/31001: data_id 0x7919: already claimed: weapon_piece:31001", proc.stderr)

    def test_real_lua_binding_weapon_without_host_claim_support(self) -> None:
        # Hosts without content_claim/content_alloc/content_meta: the inline block is skipped and the
        # raw weapon row is still submitted (explicit data_id needs no allocation).
        minimal = self.tmp / "minimal.lua"
        source = _LUA_HARNESS
        source = re.sub(r"\n    content_claim = function\(kind, id\).*?\n    end,", "", source, flags=re.S)
        source = re.sub(r"\n    content_alloc = function\(kind, first, last\).*?\n    end,", "", source, flags=re.S)
        source = re.sub(r"\n    content_meta = function\(kind, id, json\).*?\n    end,", "", source, flags=re.S)
        self.assertNotIn("content_claim = function", source)
        self.assertNotIn("content_meta = function", source)
        minimal.write_text(source, encoding="utf-8")
        spec = _sandbox_spec(self.tmp, "bind-minimal.json", [
            _weapon_entry(31001, effects=["kit:spark"]),
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit", minimal)
                self.assertEqual(data["registered"]["weapons"][0]["equipments"][0]["effects"], ["kit:spark"])
                self.assertEqual(data["claims"], [])
                self.assertEqual(data["metas"], {})


if __name__ == "__main__":
    unittest.main()
