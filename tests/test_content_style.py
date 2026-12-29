"""Tests for the static style content builder (``content new --type style``).

Portable tests use a fake Relink checkout (placeholder SDK ``lib/`` files and a
stub ``rmod_check.py``) like ``test_content_extra.py``; they need no game data,
network access or real upstream checkout.  Optional real-checkout tests run the
upstream ``rmod_check.py`` on generated style mods and execute the generated
``main.lua`` against the real ``lib/mhgu.lua`` / ``lib/registry.lua`` /
``lib/content.lua`` with a mock ``rm`` host under Lua and/or LuaJIT.  They are
skipped unless a real checkout is found (``MHGUXX_RELINK`` /
``RMTOOL_TEST_REAL_RELINK`` or a sibling checkout) and a ``lua`` / ``luajit``
binary is on ``PATH``.

Temporary directories are created under ``$RMTOOL_TEST_TMP`` / ``$TMPDIR``
(the Makefile points it at ``.work/tmp``), never the system temp dir.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

from rmtool import batch  # noqa: E402
from rmtool.content import (  # noqa: E402
    CONTENT_TYPES,
    DEFAULT_STYLE_BASE,
    DEFAULT_STYLE_KINDS,
    LOCALES,
    STYLE_ART_ID_RANGE,
    STYLE_ART_SLOTS_RANGE,
    STYLE_BASE_IDS,
    STYLE_BASES,
    STYLE_CUSTOM_ID_RANGE,
    STYLE_KIND_RANGE,
    STYLE_TYPE,
    TYPES,
    WEAPON_KIND_IDS,
    WEAPON_KINDS,
    ContentError,
    StyleSpec,
    create_content_mod,
    declaration,
    lua_string,
)
from rmtool.relink import RelinkRepo  # noqa: E402

# Mock Relink host harness executed by real Lua/LuaJIT.  It reads the generated
# mod's own ``lib/`` files (upstream mhgu.lua/registry.lua/content.lua) through
# ``rm.asset_read`` and executes ``main.lua``:
#   normal          full mock host (content_claim/alloc/meta/hook/register_content), real asset_read
#   inspect         full mock host + preloaded mhgu module exposed for registry-entry inspection
#   minimal         only rm.asset_read + rm.log (local registry fallback allocator)
#   minimal-inspect minimal host + preloaded mhgu module for registry-entry inspection
# For every mode it asserts finalize succeeded with exactly one style and no
# weapons, no runtime hooks, no native registration batch and no data writes.
_LUA_HARNESS = r'''-- Minimal mock Relink host harness for generated mhgu.style content mods.
-- Usage: lua harness.lua <mod_dir> [normal|inspect|minimal|minimal-inspect] [key=value ...]
local mod_dir = assert(arg[1], "usage: lua harness.lua <mod_dir> [mode] [key=value ...]")
local mode = arg[2] or "normal"
assert(mode == "normal" or mode == "inspect" or mode == "minimal" or mode == "minimal-inspect",
    "unknown mode: " .. tostring(mode))
local expect = {}
for i = 3, #arg do
    local k, v = arg[i]:match("^([^=]+)=(.*)$")
    assert(k, "bad expectation (want key=value): " .. arg[i])
    expect[k] = v
end

local log_lines, log_errors = {}, {}
local metas, hooks, data_writes, claims, allocs = {}, {}, {}, {}, {}
local claimed, registered = {}, nil
local full_host = (mode == "normal" or mode == "inspect")
local inspect = (mode == "inspect" or mode == "minimal-inspect")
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

local host = {
    log = function(level, msg)
        level = tostring(level)
        msg = tostring(msg)
        log_lines[#log_lines + 1] = level .. ": " .. msg
        if level == "error" then log_errors[#log_errors + 1] = msg end
    end,
    asset_read = read_file,
}
if full_host then
    host.AFTER, host.BEFORE, host.AROUND = 1, 2, 3
    host.hook = function(target, phase, prio, fn)
        hooks[#hooks + 1] = tostring(target) .. ":" .. tostring(phase)
        return #hooks, nil
    end
    host.hook_remove = function() return true end
    host.register_content = function(batch)
        registered = batch
        return true
    end
    host.content_claim = function(kind, id)
        local k = tostring(kind) .. ":" .. tostring(id)
        if claimed[k] then return nil, "already claimed: " .. k end
        claimed[k] = true
        claims[#claims + 1] = k
        return true
    end
    host.content_alloc = function(kind, first, last)
        for id = first, last do
            local k = tostring(kind) .. ":" .. tostring(id)
            if not claimed[k] then
                claimed[k] = true
                allocs[#allocs + 1] = k
                return id
            end
        end
        return nil, "range exhausted"
    end
    host.content_meta = function(kind, id, json)
        metas[#metas + 1] = { kind = tostring(kind), id = id, json = json }
        return true
    end
    host.data_write = function(name, body)
        data_writes[#data_writes + 1] = tostring(name)
        return true
    end
end

rm = host

local preloaded = nil
if inspect then
    -- Execute the real lib/mhgu.lua once, then let main.lua's loader see the
    -- same module instance so its finalized registry entry can be inspected.
    preloaded = assert(load(read_file("lib/mhgu.lua")))()
    assert(type(preloaded) == "table" and preloaded.style and preloaded.finalize, "lib/mhgu.lua did not return the module")
    _G.__harness_mhgu = preloaded
    local real_read = host.asset_read
    host.asset_read = function(rel)
        if rel == "lib/mhgu.lua" then return "return __harness_mhgu\n" end
        return real_read(rel)
    end
end

local chunk, load_err = loadfile(mod_dir .. "/main.lua")
assert(chunk, "load main.lua failed: " .. tostring(load_err))
local ok, run_err = pcall(chunk)
assert(ok, "main.lua failed: " .. tostring(run_err))

assert(#log_errors == 0, "mhgu logged error(s): " .. table.concat(log_errors, " | "))
assert(#hooks == 0, "style-only mod must not install runtime hooks (got " .. #hooks .. ")")
assert(registered == nil, "static (non-custom) style must not submit a native registration batch")
assert(#data_writes == 0, "style-only mod must not write data files")
assert(#metas == (full_host and 1 or 0), "unexpected content_meta count: " .. #metas)

local finalized_log
for _, line in ipairs(log_lines) do
    if line:find("mhgu: finalized:", 1, true) then finalized_log = line end
end
assert(finalized_log, "missing mhgu: finalized log line; logs:\n" .. table.concat(log_lines, "\n"))
local weapons, types, styles = finalized_log:match("mhgu: finalized: (%d+) weapon%(s%), (%d+) weapon_type%(s%), (%d+) style%(s%)")
assert(weapons == "0" and types == "0" and styles == "1",
    "expected exactly one style and no weapons/types: " .. finalized_log)

local summary = {
    mode = mode,
    finalized = "1",
    styles = styles or "",
    hooks = tostring(#hooks),
    register = registered and "1" or "0",
    data_write = tostring(#data_writes),
    meta = tostring(#metas),
    claims = table.concat(claims, ","),
    allocs = table.concat(allocs, ","),
}

local function parse_meta(json)
    return {
        key = json:match('"id":"([^"]*)"'),
        style_id = json:match('"style_id":(%d+)'),
        base = json:match('"base":([^,]+)'),
        art_slots = json:match('"art_slots":([^,]+)'),
        arts = json:match('"arts":%[([^%]]*)%]'),
        kinds = json:match('"kinds":%[([^%]]*)%]'),
        custom = json:match('"custom":(%a+)'),
    }
end

local entry = nil
if inspect then
    assert(preloaded.is_finalized(), "mhgu.is_finalized() is false after main.lua")
    local entries = preloaded.entries("style")
    assert(#entries == 1, "expected 1 style registry entry, got " .. #entries)
    entry = entries[1]
    assert(entry.kind == "style", "entry kind: " .. tostring(entry.kind))
    assert(entry.state == "ready", "entry state: " .. tostring(entry.state))
    assert(preloaded.get("style", entry.id) == entry, "mhgu.get('style', id) did not return the entry")
    assert(preloaded.style_entry(entry.id) == entry, "mhgu.style_entry(id) did not return the entry")
    local v = entry.values
    summary.key = entry.id
    summary.def_base = entry.def.base ~= nil and tostring(entry.def.base) or "nil"
    summary.base_name = entry.def.base ~= nil and tostring(entry.def.base) or ""
    summary.base = v.base_index ~= nil and tostring(v.base_index) or "null"
    summary.kinds = table.concat(v.kinds or {}, ",")
    summary.art_slots = v.want_art_slots ~= nil and tostring(v.want_art_slots) or "null"
    summary.arts = table.concat(v.arts or {}, ",")
    summary.style_id = v.style_id ~= nil and tostring(v.style_id) or "null"
    summary.apply_style = v.apply_style and "true" or "false"
    summary.custom = entry.def.custom and "true" or "false"
    if full_host then
        local meta = assert(parse_meta(metas[1].json), "could not parse content_meta JSON: " .. tostring(metas[1].json))
        assert(meta.key == summary.key, "meta id mismatch: " .. tostring(meta.key))
        assert(meta.style_id == summary.style_id, "meta style_id mismatch: " .. tostring(meta.style_id))
        assert(meta.base == summary.base, "meta base mismatch: " .. tostring(meta.base))
        assert(meta.art_slots == summary.art_slots, "meta art_slots mismatch: " .. tostring(meta.art_slots))
        assert(meta.arts == summary.arts, "meta arts mismatch: " .. tostring(meta.arts))
        assert(meta.kinds == summary.kinds, "meta kinds mismatch: " .. tostring(meta.kinds))
        assert(meta.custom == "false", "meta custom must be false")
    end
elseif full_host then
    local meta = assert(parse_meta(metas[1].json), "could not parse content_meta JSON: " .. tostring(metas[1].json))
    summary.key = meta.key
    summary.base = meta.base
    summary.kinds = meta.kinds
    summary.art_slots = meta.art_slots
    summary.arts = meta.arts
    summary.style_id = meta.style_id
    summary.custom = meta.custom
end

local order = {
    "mode", "key", "def_base", "base_name", "base", "kinds", "art_slots", "arts", "style_id",
    "apply_style", "custom", "meta", "claims", "allocs", "hooks", "register", "data_write", "finalized", "styles",
}
local parts = {}
for _, k in ipairs(order) do
    if summary[k] ~= nil then
        local v = tostring(summary[k])
        assert(not v:find("%s"), "summary value for " .. k .. " contains whitespace: " .. v)
        parts[#parts + 1] = k .. "=" .. v
    end
end

for k, want in pairs(expect) do
    local got = summary[k]
    assert(got ~= nil, "harness summary has no field '" .. k .. "'")
    assert(tostring(got) == want, string.format("expectation %s=%s failed (got %s)", k, want, tostring(got)))
end

print("HARNESS_OK " .. table.concat(parts, " "))
for _, line in ipairs(log_lines) do
    print("HARNESS_LOG " .. line)
end
'''


def _real_relink_root() -> Path | None:
    """Locate a real MHGUXX-Relink checkout for the optional real tests."""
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
    """Return available ``lua`` / ``luajit`` executables (empty if none)."""
    found: list[str] = []
    for name in ("lua", "luajit"):
        path = shutil.which(name)
        if path:
            found.append(path)
    return found


_REAL_RELINK = _real_relink_root()
_LUA_BINS = _lua_binaries()


class StyleBuilderTest(unittest.TestCase):
    """Pure tests against a fake Relink checkout + stub ``rmod_check``."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-content-style-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink_root = self.tmp / "MHGUXX-Relink"
        sdk = self.relink_root / "sdk" / "runtime-mod"
        self.lib_dir = sdk / "lib"
        self.lib_dir.mkdir(parents=True)
        self.lib_texts = {
            "mhgu.lua": "-- fake mhgu.lua\n",
            "content.lua": "-- fake content.lua\n",
            "registry.lua": "-- fake registry.lua\n",
        }
        for name, text in self.lib_texts.items():
            (self.lib_dir / name).write_text(text, encoding="utf-8")
        (sdk / "rmod_check.py").write_text(
            "import os, sys\n"
            "args = sys.argv[1:]\n"
            "log = os.environ.get('STUB_CHECK_LOG')\n"
            "if log:\n"
            "    with open(log, 'a', encoding='utf-8') as fh:\n"
            "        fh.write(' '.join(args) + '\\n')\n"
            "if os.environ.get('STUB_CHECK_ECHO'):\n"
            "    print('STUB_CHECK', *args)\n"
            "sys.exit(int(os.environ.get('STUB_CHECK_RC', '0')))\n",
            encoding="utf-8",
        )
        self.relink = RelinkRepo(self.relink_root)
        self.dest = self.tmp / "mods"
        self.last_stdout = ""

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ helpers

    def build(self, mod_id: str, **kwargs) -> int:
        kwargs.setdefault("ctype", STYLE_TYPE)
        kwargs.setdefault("name", "Test Style")
        kwargs.setdefault("dest", str(self.dest))
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            rc = create_content_mod(self.relink, mod_id, **kwargs)
        self.last_stdout = captured.getvalue()
        return rc

    def main_lua(self, mod_id: str) -> str:
        return (self.dest / mod_id / "main.lua").read_text(encoding="utf-8")

    def readme(self, mod_id: str) -> str:
        return (self.dest / mod_id / "README.md").read_text(encoding="utf-8")

    def mod_ini(self, mod_id: str) -> str:
        return (self.dest / mod_id / "mod.ini").read_text(encoding="utf-8")

    def render(self, mod_id: str = "style-mod", **kwargs):
        kwargs.setdefault("ctype", STYLE_TYPE)
        kwargs.setdefault("name", "Test Style")
        return declaration(mod_id, **kwargs)

    def assert_content_error(self, needle: str, mod_id: str = "bad-style", *, add_name: bool = True, **kwargs) -> str:
        kwargs.setdefault("ctype", STYLE_TYPE)
        kwargs.setdefault("dest", str(self.dest))
        if add_name:
            kwargs.setdefault("name", "Test Style")
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(self.relink, mod_id, **kwargs)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        self.assertFalse((self.dest / mod_id).exists(), "destination must not be created on validation error")
        return message

    # ------------------------------------------------------------------ defaults / emitted Lua

    def test_style_defaults_minimal_output(self) -> None:
        rc = self.build("guild-style", name="Guild Style")
        self.assertEqual(rc, 0)
        expected = (
            "-- Generated by `rmtool content new` (M3 content builder).\n"
            "-- Declarative content via the upstream mhgu helper library; IDs must not collide with vanilla or other mods.\n"
            "-- Styles have no native integer ID: `style_id` (10..65535) is the global style identity, auto-allocated when omitted.\n"
            "local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()\n\n"
            'mhgu.style("guild-style:style", {\n'
            '    name = "Guild Style",\n'
            '    base = "guild",\n'
            "    kinds = { 7 },\n"
            "})\n\n"
            "mhgu.finalize()\n"
        )
        self.assertEqual(self.main_lua("guild-style"), expected)
        self.assertNotIn("mhgu.item(", expected)
        self.assertNotIn("mhgu.equipment(", expected)
        self.assertNotIn("mhgu.weapon(", expected)
        self.assertNotIn("style_id =", expected)
        self.assertNotIn("art_slots", expected)
        self.assertNotIn("arts =", expected)
        self.assertIn("created", self.last_stdout)
        self.assertIn("style content mod", self.last_stdout)
        self.assertIn("key=guild-style:style", self.last_stdout)
        self.assertIn("base=guild", self.last_stdout)
        self.assertIn("kinds=7 (gs)", self.last_stdout)
        self.assertIn("style id=auto", self.last_stdout)
        ini = self.mod_ini("guild-style")
        for line in ("[mod]", "id = guild-style", "name = guild-style", "version = 1.0.0", "kind = lua", "api = 1", "game = 1.4.0", "lua = main.lua"):
            self.assertIn(line, ini)
        readme = self.readme("guild-style")
        for needle in (
            "# guild-style",
            "Generated by `rmtool content new` (style). Directory: `guild-style`.",
            "- Content key: `guild-style:style`; type: `style`; native ID: none (styles have no native integer ID; `--id` is ignored).",
            "- Name: plain string (no locale table).",
            "- Description: not set.",
            '- Base style: `guild` (native GU index 0; emitted as `base = "guild"`).',
            "- Weapon kinds: 7 (gs) (emitted as numeric `kinds = { ... }`).",
            "- Hunter Art slots: not set (no `art_slots` field; native `art_capacity` stays unchanged).",
            "- Compatible Hunter Arts: not set (no `arts` field; native `art_compatible` stays unchanged).",
            "- Global style ID: auto-allocated at `mhgu.finalize()` from 10..65535",
            "## Notes",
            "Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
        ):
            self.assertIn(needle, readme)

    def test_style_full_params_and_locales(self) -> None:
        rc = self.build(
            "valor-ls",
            name="Valor Long Sword",
            name_locales={"zh": "勇气太刀"},
            description="Native Valor base for long swords",
            description_locales={"zh": "勇气太刀风格"},
            base="valor",
            kinds="ls,sns",
            art_slots=3,
            arts="100, 200",
            style_id=60001,
            content_key="my-ns:valor_ls",
            mod_name="Valor LS Style",
            author="Tester",
            mod_description="Style builder full-parameter test",
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("valor-ls")
        self.assertIn(
            'mhgu.style("my-ns:valor_ls", {\n'
            '    name = { en = "Valor Long Sword", zh = "勇气太刀" },\n'
            '    description = { en = "Native Valor base for long swords", zh = "勇气太刀风格" },\n'
            '    base = "valor",\n'
            "    kinds = { 14, 8 },\n"
            "    art_slots = 3,\n"
            "    arts = { 100, 200 },\n"
            "    style_id = 60001,\n"
            "})",
            main,
        )
        self.assertNotIn("valor-ls:style", main)
        self.assertIn("created", self.last_stdout)
        self.assertIn("key=my-ns:valor_ls", self.last_stdout)
        self.assertIn("base=valor", self.last_stdout)
        self.assertIn("kinds=14 (ls), 8 (sns)", self.last_stdout)
        self.assertIn("style id=60001", self.last_stdout)
        readme = self.readme("valor-ls")
        for needle in (
            "# Valor LS Style",
            "Directory: `valor-ls`",
            "- Content key: `my-ns:valor_ls`; type: `style`; native ID: none (styles have no native integer ID; `--id` is ignored).",
            "- Name: locale table with languages: en, zh (emitted as `name = { ... }`).",
            "- Description: locale table with languages: en, zh (emitted as `description = { ... }`).",
            '- Base style: `valor` (native GU index 5; emitted as `base = "valor"`).',
            "- Weapon kinds: 14 (ls), 8 (sns) (emitted as numeric `kinds = { ... }`).",
            "- Hunter Art slots: 3 (emitted as `art_slots = 3`; overrides native `art_capacity` while the style is active, and 0 disables `art_ready`).",
            "- Compatible Hunter Arts: 100, 200 (emitted as numeric `arts = { 100, 200 }`; a non-empty list filters native `art_compatible` while the style is active).",
            "- Global style ID: `60001` (emitted as `style_id = 60001`; claimed through `rm.content_claim` when the host provides it and written to `style_id` content metadata).",
        ):
            self.assertIn(needle, readme)
        ini = self.mod_ini("valor-ls")
        for line in ("id = valor-ls", "name = Valor LS Style", "author = Tester", "description = Style builder full-parameter test"):
            self.assertIn(line, ini)

    def test_style_lua_fields_are_only_accepted_style_fields(self) -> None:
        entry = self.render(
            "fields",
            native_id=12345,
            base="adept",
            kinds=[14, 8],
            art_slots=2,
            arts=[1, 2],
            style_id=60002,
            description="Desc",
            icon_type=99,
            rarity=7,
            sell_price=9,
            max_carry=5,
            part=3,
            model_id=8,
            price=999,
            weapon_kind="cb",
            attacks=[1, 2],
            kire_types=[1, 2],
            kire_levels=[1, 1],
            slots=[1],
            affinities=[1],
            defenses=[1],
        )
        self.assertEqual(entry.ctype, "style")
        self.assertIsNone(entry.native_id)
        self.assertIsNone(entry.part)
        self.assertIsNone(entry.armor_series)
        self.assertEqual(
            entry.style,
            StyleSpec(base="adept", base_index=4, kinds=(14, 8), art_slots=2, arts=(1, 2), style_id=60002),
        )
        self.assertEqual(
            entry.lua,
            'mhgu.style("fields:style", {\n'
            '    name = "Test Style",\n'
            '    description = "Desc",\n'
            '    base = "adept",\n'
            "    kinds = { 14, 8 },\n"
            "    art_slots = 2,\n"
            "    arts = { 1, 2 },\n"
            "    style_id = 60002,\n"
            "})",
        )
        for forbidden in ("native =", "icon_type", "sell_price", "max_carry", "part =", "model_id", "price =", "attack", "kire_type", "affinity"):
            self.assertNotIn(forbidden, entry.lua)
        self.assertIsNone(self.render("no-native").native_id)
        self.assertIsNone(self.render("ignored-native", native_id=99999).native_id)

    # ------------------------------------------------------------------ base styles

    def test_style_base_names_and_indices(self) -> None:
        self.assertEqual(STYLE_BASES, ("guild", "striker", "alchemy", "aerial", "adept", "valor"))
        self.assertEqual(STYLE_BASE_IDS, {"guild": 0, "striker": 1, "alchemy": 2, "aerial": 3, "adept": 4, "valor": 5})
        for index, name in enumerate(STYLE_BASES):
            # exact name, uppercase name, integer index, numeric string, padded string
            for value in (name, name.upper(), index, str(index), f" {index} "):
                with self.subTest(base=value):
                    entry = self.render(f"base-{name}-{type(value).__name__}-{index}", base=value)
                    self.assertIsNotNone(entry.style)
                    self.assertEqual(entry.style.base, name)
                    self.assertEqual(entry.style.base_index, index)
                    self.assertIn(f'    base = "{name}",\n', entry.lua)
        # End-to-end build for a few styles, including the default.
        for mod_id, base in (("base-valor", "valor"), ("base-striker", 1), ("base-aerial", "AERIAL"), ("base-default", DEFAULT_STYLE_BASE)):
            rc = self.build(mod_id, base=base)
            self.assertEqual(rc, 0)
            expected_name = base.lower() if isinstance(base, str) else STYLE_BASES[base]
            self.assertIn(f'    base = "{expected_name}",', self.main_lua(mod_id))

    def test_style_base_omitted_is_metadata_only(self) -> None:
        for label, base in (("none", None), ("empty", ""), ("space", "   ")):
            with self.subTest(base=base):
                entry = self.render(f"base-omitted-{label}", base=base)
                self.assertEqual(entry.style.base, None)
                self.assertEqual(entry.style.base_index, None)
                self.assertNotIn("base =", entry.lua)
                self.assertNotIn("apply =", entry.lua)
        rc = self.build("no-base", base=None)
        self.assertEqual(rc, 0)
        main = self.main_lua("no-base")
        self.assertNotIn("base =", main)
        readme = self.readme("no-base")
        self.assertIn(
            "- Base style: not set (no `base` field; `mhgu.style` leaves `apply` false and does not patch the native style byte).",
            readme,
        )
        self.assertIn("base=none", self.last_stdout)

    def test_style_base_validation(self) -> None:
        cases = [
            ("unknown", {"base": "foo"}, "--base must be one of guild, striker, alchemy, aerial, adept, valor or an integer 0..5"),
            ("unknown-none", {"base": "none"}, "--base must be one of guild, striker, alchemy, aerial, adept, valor"),
            ("high", {"base": 6}, "--base out of range 0..5: 6"),
            ("low", {"base": -1}, "--base out of range 0..5: -1"),
            ("high-str", {"base": "6"}, "--base out of range 0..5: 6"),
            ("float", {"base": 1.5}, "--base must be one of"),
            ("float-str", {"base": "5.0"}, "--base must be one of"),
            ("bool", {"base": True}, "--base must be one of"),
            ("list", {"base": [5]}, "--base must be one of"),
            ("dict", {"base": {"valor": 5}}, "--base must be one of"),
        ]
        for label, kwargs, needle in cases:
            message = self.assert_content_error(needle, mod_id=f"base-bad-{label}", **kwargs)
            self.assertIn("--base", message)

    # ------------------------------------------------------------------ kinds

    def test_style_kinds_all_aliases_and_numeric_ranges(self) -> None:
        expected_ids = {
            "gs": 7, "sns": 8, "hammer": 9, "lance": 10, "hbg": 11,
            "lbg": 13, "ls": 14, "sa": 15, "gl": 16, "bow": 17,
            "db": 18, "hh": 19, "ig": 20, "cb": 21,
        }
        self.assertEqual(WEAPON_KIND_IDS, expected_ids)
        self.assertEqual(set(WEAPON_KINDS), set(expected_ids))
        self.assertEqual(STYLE_KIND_RANGE, (7, 21))
        # Upstream mhgu.lua KIND_ALIASES (the only aliases it accepts as strings).
        self.assertEqual({k: expected_ids[k] for k in ("gs", "ls", "hbg", "lbg", "gl", "bow", "cb")},
                         {"gs": 7, "ls": 14, "hbg": 11, "lbg": 13, "gl": 16, "bow": 17, "cb": 21})
        for alias, kind in expected_ids.items():
            with self.subTest(alias=alias):
                entry = self.render(f"alias-{alias}", kinds=alias)
                self.assertEqual(entry.style.kinds, (kind,))
                self.assertIn(f"    kinds = {{ {kind} }},\n", entry.lua)
        for kind in range(STYLE_KIND_RANGE[0], STYLE_KIND_RANGE[1] + 1):
            with self.subTest(kind=kind):
                entry = self.render(f"numeric-{kind}", kinds=kind)
                self.assertEqual(entry.style.kinds, (kind,))
                self.assertIn(f"    kinds = {{ {kind} }},\n", entry.lua)

    def test_style_kinds_forms_and_deduplication(self) -> None:
        cases = [
            ("comma", "ls,sns", (14, 8)),
            ("comma-spaces", " ls , bow ", (14, 17)),
            ("comma-numeric", "7,21", (7, 21)),
            ("comma-mixed", "gs, 8, cb", (7, 8, 21)),
            ("list", ["gs", "ls"], (7, 14)),
            ("list-mixed", [21, "sns", "21"], (21, 8)),
            ("scalar-int", 14, (14,)),
            ("numeric-str", "14", (14,)),
            ("hex-str", "0xe", (14,)),
            ("dupes", "gs,7,gs", (7,)),
            ("dupes-aliases", "ls,14", (14,)),
        ]
        for label, kinds, expected in cases:
            with self.subTest(label=label):
                entry = self.render(f"kinds-{label}", kinds=kinds)
                self.assertEqual(entry.style.kinds, expected)
        self.assertEqual(self.render("kinds-default").style.kinds, (7,))
        entry = self.render("kinds-order", kinds="cb,gs,cb,7,bow")
        self.assertEqual(entry.style.kinds, (21, 7, 17))
        self.assertIn("    kinds = { 21, 7, 17 },\n", entry.lua)

    def test_style_kinds_omitted_allows_all_kinds(self) -> None:
        for label, kinds in (("none", None), ("empty", ""), ("space", "   "), ("empty-list", []), ("empty-tuple", ())):
            with self.subTest(kinds=kinds):
                entry = self.render(f"kinds-all-{label}", kinds=kinds)
                self.assertEqual(entry.style.kinds, ())
                self.assertNotIn("kinds =", entry.lua)
        rc = self.build("all-kinds", kinds="")
        self.assertEqual(rc, 0)
        self.assertNotIn("kinds =", self.main_lua("all-kinds"))
        self.assertIn(
            "- Weapon kinds: not restricted (no `kinds` field; the style accepts every hunter kind 7..21).",
            self.readme("all-kinds"),
        )
        self.assertIn("kinds=all", self.last_stdout)

    def test_style_kinds_validation(self) -> None:
        cases = [
            ("unknown", {"kinds": "banana"}, "unknown weapon kind alias 'banana'"),
            ("uppercase", {"kinds": "LS"}, "unknown weapon kind alias 'LS'"),
            ("unknown-in-list", {"kinds": ["gs", "banana"]}, "--kinds (entry 2): unknown weapon kind alias 'banana'"),
            ("low", {"kinds": 6}, "--kinds out of range 7..21: 6"),
            ("high", {"kinds": "22"}, "--kinds out of range 7..21: 22"),
            ("zero", {"kinds": 0}, "--kinds out of range 7..21: 0"),
            ("negative", {"kinds": "-1"}, "--kinds out of range 7..21: -1"),
            ("list-low", {"kinds": [7, 3]}, "--kinds (entry 2) out of range 7..21: 3"),
            ("comma-high", {"kinds": "gs,22"}, "--kinds out of range 7..21: 22"),
            ("double-comma", {"kinds": "gs,,ls"}, "empty value in comma-separated list"),
            ("trailing-comma", {"kinds": "gs,"}, "empty value in comma-separated list"),
            ("leading-comma", {"kinds": ",gs"}, "empty value in comma-separated list"),
            ("float", {"kinds": 7.5}, "--kinds must be a hunter-kind alias"),
            ("float-in-list", {"kinds": [7, 7.5]}, "--kinds (entry 2) must be a hunter-kind alias"),
            ("bool", {"kinds": True}, "--kinds must be a hunter-kind alias"),
            ("bool-in-list", {"kinds": [7, False]}, "--kinds (entry 2) must be a hunter-kind alias"),
            ("dict", {"kinds": {1: 7}}, "--kinds must be a hunter-kind alias"),
            ("bytes", {"kinds": b"gs"}, "--kinds must be a hunter-kind alias"),
        ]
        for label, kwargs, needle in cases:
            message = self.assert_content_error(needle, mod_id=f"kinds-bad-{label}", **kwargs)
            self.assertIn("--kinds", message)

    def test_style_weapon_kinds_alias(self) -> None:
        self.assertEqual(self.render("wk-only", weapon_kinds="ls").style.kinds, (14,))
        self.assertEqual(self.render("wk-comma", weapon_kinds="ls,bow").style.kinds, (14, 17))
        # weapon_kinds overrides the default `gs` and also wins when `kinds` is explicit None.
        self.assertEqual(self.render("wk-overrides-default", weapon_kinds="cb").style.kinds, (21,))
        self.assertEqual(self.render("wk-overrides-none", kinds=None, weapon_kinds="bow").style.kinds, (17,))
        self.assertEqual(self.render("wk-same", kinds="ls", weapon_kinds="ls").style.kinds, (14,))
        self.assertEqual(self.render("wk-empty", weapon_kinds="").style.kinds, ())
        with self.assertRaises(ContentError) as ctx:
            self.render("wk-conflict", kinds="ls", weapon_kinds="cb")
        self.assertIn("--kinds and --weapon-kinds conflict", str(ctx.exception))
        # End-to-end through create_content_mod.
        rc = self.build("weapon-kinds-alias", weapon_kinds="sa,ig")
        self.assertEqual(rc, 0)
        self.assertIn("    kinds = { 15, 20 },", self.main_lua("weapon-kinds-alias"))

    # ------------------------------------------------------------------ art slots

    def test_style_art_slots(self) -> None:
        self.assertEqual(STYLE_ART_SLOTS_RANGE, (0, 3))
        for value, expected in ((0, "0"), (1, "1"), (2, "2"), (3, "3"), ("0", "0"), ("3", "3")):
            with self.subTest(art_slots=value):
                entry = self.render(f"slots-{value}-{type(value).__name__}", art_slots=value)
                self.assertEqual(entry.style.art_slots, int(value))
                self.assertIn(f"    art_slots = {expected},\n", entry.lua)
        for label, value in (("none", None), ("empty", ""), ("space", "   ")):
            entry = self.render(f"slots-omitted-{label}", art_slots=value)
            self.assertIsNone(entry.style.art_slots)
            self.assertNotIn("art_slots =", entry.lua)
        rc = self.build("zero-art-slots", art_slots=0)
        self.assertEqual(rc, 0)
        self.assertIn("    art_slots = 0,", self.main_lua("zero-art-slots"))
        self.assertIn(
            "- Hunter Art slots: 0 (emitted as `art_slots = 0`; overrides native `art_capacity` while the style is active, and 0 disables `art_ready`).",
            self.readme("zero-art-slots"),
        )

    def test_style_art_slots_validation(self) -> None:
        cases = [
            ("low", {"art_slots": -1}, "--art-slots out of range 0..3: -1"),
            ("high", {"art_slots": 4}, "--art-slots out of range 0..3: 4"),
            ("high-str", {"art_slots": "4"}, "--art-slots out of range 0..3: 4"),
            ("float", {"art_slots": 1.5}, "--art-slots must be an integer"),
            ("bad-str", {"art_slots": "x"}, "--art-slots must be an integer"),
            ("bool", {"art_slots": True}, "--art-slots must be an integer"),
            ("list", {"art_slots": [1]}, "--art-slots must be an integer"),
        ]
        for label, kwargs, needle in cases:
            message = self.assert_content_error(needle, mod_id=f"slots-bad-{label}", **kwargs)
            self.assertIn("--art-slots", message)

    # ------------------------------------------------------------------ arts

    def test_style_arts(self) -> None:
        self.assertEqual(STYLE_ART_ID_RANGE, (0, 65535))
        cases = [
            ("list", [100, 200], (100, 200)),
            ("comma", "100, 200", (100, 200)),
            ("boundaries", [0, 65535], (0, 65535)),
            ("boundaries-str", "0,65535", (0, 65535)),
            ("scalar", 100, (100,)),
            ("single-str", "100", (100,)),
            ("ordered-keep", [3, 1, 2, 1], (3, 1, 2, 1)),
        ]
        for label, arts, expected in cases:
            with self.subTest(label=label):
                entry = self.render(f"arts-{label}", arts=arts)
                self.assertEqual(entry.style.arts, expected)
        entry = self.render("arts-two", arts=[100, 200])
        self.assertIn("    arts = { 100, 200 },\n", entry.lua)
        entry = self.render("arts-scalar", arts=7)
        self.assertIn("    arts = { 7 },\n", entry.lua)
        for label, value in (("none", None), ("empty", ""), ("space", "   "), ("empty-list", []), ("empty-tuple", ())):
            entry = self.render(f"arts-omitted-{label}", arts=value)
            self.assertEqual(entry.style.arts, ())
            self.assertNotIn("arts =", entry.lua)
        rc = self.build("with-arts", arts="100,200")
        self.assertEqual(rc, 0)
        self.assertIn("    arts = { 100, 200 },", self.main_lua("with-arts"))
        self.assertIn(
            "- Compatible Hunter Arts: 100, 200 (emitted as numeric `arts = { 100, 200 }`; a non-empty list filters native `art_compatible` while the style is active).",
            self.readme("with-arts"),
        )

    def test_style_arts_validation(self) -> None:
        cases = [
            ("low", {"arts": -1}, "--arts out of range 0..65535: -1"),
            ("high", {"arts": 65536}, "--arts out of range 0..65535: 65536"),
            ("high-str", {"arts": "65536"}, "--arts out of range 0..65535: 65536"),
            ("list-low", {"arts": [100, -1]}, "--arts (entry 2) out of range 0..65535: -1"),
            ("list-high", {"arts": [65536]}, "--arts (entry 1) out of range 0..65535: 65536"),
            ("comma-bad", {"arts": "100,x"}, "--arts (entry 2) must be an integer"),
            ("trailing-comma", {"arts": "100,"}, "empty value in comma-separated list"),
            ("double-comma", {"arts": "100,,200"}, "empty value in comma-separated list"),
            ("float", {"arts": 1.5}, "--arts must be an integer or a sequence of integers"),
            ("bool", {"arts": True}, "--arts must be an integer or a sequence of integers"),
            ("dict", {"arts": {"id": 1}}, "--arts must be an integer or a sequence of integers"),
            ("none-item", {"arts": [None, 1]}, "--arts (entry 1) must be an integer"),
        ]
        for label, kwargs, needle in cases:
            message = self.assert_content_error(needle, mod_id=f"arts-bad-{label}", **kwargs)
            self.assertIn("--arts", message)

    # ------------------------------------------------------------------ style_id

    def test_style_id(self) -> None:
        self.assertEqual(STYLE_CUSTOM_ID_RANGE, (10, 65535))
        for mod_id, value, expected in (
            ("sid-min", 10, "10"),
            ("sid-max", 65535, "65535"),
            ("sid-60001", 60001, "60001"),
            ("sid-str", "60001", "60001"),
            ("sid-list-min", 11, "11"),
        ):
            with self.subTest(mod_id=mod_id):
                entry = self.render(mod_id, style_id=value)
                self.assertEqual(entry.style.style_id, int(value))
                self.assertIn(f"    style_id = {expected},\n", entry.lua)
        for label, value in (("none", None), ("empty", ""), ("space", "   ")):
            entry = self.render(f"sid-omitted-{label}", style_id=value)
            self.assertIsNone(entry.style.style_id)
            self.assertNotIn("style_id =", entry.lua)
        rc = self.build("explicit-style-id", style_id=60001)
        self.assertEqual(rc, 0)
        self.assertIn("    style_id = 60001,", self.main_lua("explicit-style-id"))
        self.assertIn("style id=60001", self.last_stdout)
        self.assertIn(
            "- Global style ID: `60001` (emitted as `style_id = 60001`; claimed through `rm.content_claim` when the host provides it and written to `style_id` content metadata).",
            self.readme("explicit-style-id"),
        )

    def test_style_id_validation(self) -> None:
        cases = [
            ("low-9", {"style_id": 9}, "--style-id out of range 10..65535: 9"),
            ("zero", {"style_id": 0}, "--style-id out of range 10..65535: 0"),
            ("negative", {"style_id": -1}, "--style-id out of range 10..65535: -1"),
            ("high", {"style_id": 65536}, "--style-id out of range 10..65535: 65536"),
            ("high-str", {"style_id": "65536"}, "--style-id out of range 10..65535: 65536"),
            ("bad-str", {"style_id": "abc"}, "--style-id must be an integer"),
            ("float", {"style_id": 60001.5}, "--style-id must be an integer"),
            ("bool", {"style_id": True}, "--style-id must be an integer"),
            ("list", {"style_id": [60001]}, "--style-id must be an integer"),
        ]
        for label, kwargs, needle in cases:
            message = self.assert_content_error(needle, mod_id=f"sid-bad-{label}", **kwargs)
            self.assertIn("--style-id", message)

    # ------------------------------------------------------------------ name / description / locales

    def test_style_name_description_and_localization(self) -> None:
        # Locales only (no plain name) with a plain description defaulting to absent.
        rc = self.build("zh-only", name=None, name_locales={"zh": "只有中文"}, description_locales={"zh": "中文说明"})
        self.assertEqual(rc, 0)
        main = self.main_lua("zh-only")
        self.assertIn('    name = { zh = "只有中文" },', main)
        self.assertIn('    description = { zh = "中文说明" },', main)
        self.assertNotIn("en =", main)

        # Plain name + explicit en wins; plain description merges as en.
        rc = self.build(
            "merge-style",
            name="Plain Name",
            name_locales={"en": "Explicit Name", "zh": "中文名"},
            description="  Raw description  ",
            description_locales={"es": "Descripción"},
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("merge-style")
        self.assertIn('    name = { en = "Explicit Name", zh = "中文名" },', main)
        self.assertIn('    description = { en = "  Raw description  ", es = "Descripción" },', main)
        self.assertNotIn("Plain Name", main)

        # All locales in canonical order.
        locales = {lang: f"Style-{lang}" for lang in reversed(LOCALES)}
        rc = self.build("all-locales", name_locales=locales)
        self.assertEqual(rc, 0)
        expected = "    name = { " + ", ".join(f'{lang} = "Style-{lang}"' for lang in LOCALES) + " },"
        self.assertIn(expected, self.main_lua("all-locales"))
        self.assertNotIn("description =", self.main_lua("all-locales"))
        self.assertIn("Name: locale table with languages: en, es, zh, ko, ja, fr, de, ru", self.readme("all-locales"))

        # Escaping uses lua_string for names/descriptions.
        raw_name = 'Say "hi"\nnext\t\\'
        raw_desc = 'desc "quoted"\n'
        rc = self.build("escape-style", name_locales={"en": raw_name, "zh": "引号\"与\\反斜杠"}, description_locales={"en": raw_desc})
        self.assertEqual(rc, 0)
        main = self.main_lua("escape-style")
        self.assertIn(f"en = {lua_string(raw_name)}", main)
        self.assertIn('description = { en = "desc \\"quoted\\"\\n" },', main)

    def test_style_name_and_locale_validation(self) -> None:
        for mod_id, kwargs in (
            ("no-name", {}),
            ("blank-name", {"name": "   "}),
            ("empty-locales", {"name": "", "name_locales": {}}),
            ("none-name", {"name": None, "name_locales": {}}),
        ):
            message = self.assert_content_error("--name is required", mod_id=mod_id, add_name=False, **kwargs)
            self.assertIn("--name-locale", message)
        self.assert_content_error("--name must be a string", mod_id="name-int", add_name=False, name=123)
        self.assert_content_error("--description must be a string", mod_id="desc-int", name="N", description=123)
        for bad_key in ("xx", "zh-CN", "EN", "zhT", "pt"):
            message = self.assert_content_error("unknown language key", mod_id=f"loc-{bad_key}", name_locales={bad_key: "X"})
            self.assertIn("en, es, zh, ko, ja, fr, de, ru", message)
        self.assert_content_error("must be a mapping", mod_id="loc-type", name="N", name_locales=[("en", "X")])
        self.assert_content_error("must be a non-empty string", mod_id="loc-int", name="N", name_locales={"en": 1})
        self.assert_content_error("must be non-empty", mod_id="loc-empty", name="N", name_locales={"en": " "})
        self.assert_content_error("must be non-empty", mod_id="desc-empty", name="N", description_locales={"en": " "})
        self.assert_content_error("unknown language key", mod_id="desc-key", name="N", description_locales={"zz": "X"})

    # ------------------------------------------------------------------ content key / mod id / dest

    def test_style_content_key_mod_id_and_dest(self) -> None:
        # Default content key is <mod-id-lower>:style.
        rc = self.build("Mixed.Case", name="Key Style")
        self.assertEqual(rc, 0)
        self.assertIn('mhgu.style("mixed.case:style", {', self.main_lua("Mixed.Case"))
        # Explicit override.
        rc = self.build("key-override", name="Key Override", content_key="my-ns:valor_style")
        self.assertEqual(rc, 0)
        main = self.main_lua("key-override")
        self.assertIn('mhgu.style("my-ns:valor_style", {', main)
        self.assertNotIn("key-override:style", main)
        self.assertIn("- Content key: `my-ns:valor_style`; type: `style`", self.readme("key-override"))
        # Invalid key.
        self.assert_content_error("--content-key must be non-empty", mod_id="bad-key", content_key='a"b')
        self.assert_content_error("--content-key must be non-empty", mod_id="bad-key-empty", content_key="   ")
        self.assert_content_error("--content-key must be non-empty", mod_id="bad-key-upper", content_key="Bad:Key")
        # Invalid mod id.
        self.assert_content_error("must match", mod_id="Bad ID")
        self.assert_content_error("unsafe mod id", mod_id="con")
        # Leading '.' mod id cannot form a default namespaced key; explicit key still works.
        message = self.assert_content_error("default content key", mod_id=".hidden")
        self.assertIn("--content-key", message)
        rc = self.build(".hidden", name="Hidden", content_key="demo:hidden_style")
        self.assertEqual(rc, 0)
        self.assertIn('mhgu.style("demo:hidden_style", {', self.main_lua(".hidden"))
        # Existing destination is rejected.
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(self.relink, "Mixed.Case", ctype="style", name="Dup", dest=str(self.dest))
        self.assertIn("already exists", str(ctx.exception))

    # ------------------------------------------------------------------ README notes / limits

    def test_style_readme_notes_document_usage_and_limits(self) -> None:
        rc = self.build("readme-style", name="Readme Style")
        self.assertEqual(rc, 0)
        readme = self.readme("readme-style")
        for needle in (
            # lifecycle / registry-only behavior
            "Styles have no native game-row ID: the content key defaults to `<mod-id>:style`; `style_id` (10..65535; GU",
            "native styles are 0..5) is the global numeric style identity and is auto-allocated when omitted.",
            # static builder scope / no callbacks
            "This builder emits a static (non-`custom`) Lua style only: `name`/`description`, optional `base`, `kinds`,",
            "It does not emit `custom=true` native style rows, `moves`/`hunter_arts`/",
            "`motion_banks`, a `controller`/`controller_input`, a `gauge` HUD, `commands`, `rules`, `notes` or Lua callbacks",
            "(`on_frame`/`on_hit`/`on_equip`/`on_unequip`/`on_damage`/`on_settle`); hand-write `mhgu.style(...)` or start",
            "from the `content-style-weapon` preset / `examples/regdemo` for those.",
            # binding requirement
            "A style declaration alone activates nothing: bind it from a hand-written non-native weapon in the same mod",
            "(`mhgu.weapon(..., { style = \"<key>\", ... })`; native weapons with `native = true` cannot bind a Lua style, and",
            "`mhgu.finalize()` validates the weapon kind against `kinds`). While that weapon is equipped, the base style index",
            "is patched into hunter record `+0x4d9` and restored on unequip; `art_slots`/`arts` drive the GU `art_capacity`/",
            "`art_ready`/`art_compatible` hooks. With no weapon in the mod, `mhgu.finalize()` installs no hooks and produces no",
            "native registration batch: only the `mhgu` style registry entry and `style_id` content metadata (`rm.content_meta`",
            '/ `rm.content_list("style_id")`) are produced.',
            # defaults / omission
            "Defaults: `base` defaults to `guild` (index 0) and `kinds` defaults to `gs` (kind 7), mirroring the weapon",
            "Pass `--base \"\"` (`base=None`) to omit the base override, and `--kinds \"\"` (`kinds=()`",
            "or an empty sequence) to omit `kinds` and allow every hunter kind 7..21.",
            # validation / upstream alignment
            "Builder validation follows upstream `mhgu.lua` (`STYLE_FIELDS` / `validate_style` / `check_kind_value` /",
            "all 14 builder aliases (`gs`, `ls`, `sns`, `db`, `hammer`, `hh`, `lance`, `gl`, `sa`, `cb`, `ig`, `lbg`, `hbg`,",
            "`mhgu.lua` itself only accepts the verified aliases `gs`, `ls`, `hbg`, `lbg`, `gl`,",
            "`bow`, `cb`, so the builder resolves aliases and emits numeric kinds); `art_slots` 0..3; `arts` IDs 0..65535;",
            "Numeric kind 12 (GU class 5) is unused by the game and by `content new --type weapon`, but",
            "accepts it in `kinds`. `custom=true` styles use stricter `arts` 1..190 and are out of scope here.",
            # install / check / locales
            "Install by copying this folder into `runtime_mods/<id>/`",
            "`log.txt` for `[rm] ... registered` / `mhgu: finalized: ... 1 style(s)` / style activation messages.",
            "Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
            "builder accepts exactly `en, es, zh, ko, ja, fr, de, ru`.",
        ):
            self.assertIn(needle, readme)

    # ------------------------------------------------------------------ backward compatibility

    def test_item_armor_weapon_output_unchanged(self) -> None:
        # Exact legacy item main.lua: no style header line, same declaration/formatting.
        rc = self.build(
            "compat-item",
            ctype="item",
            native_id=5301,
            name="Workshop Seal",
            description="A sample seal",
            icon_type=20,
            rarity=2,
            sell_price=3,
            max_carry=10,
        )
        self.assertEqual(rc, 0)
        expected_item = (
            "-- Generated by `rmtool content new` (M3 content builder).\n"
            "-- Declarative content via the upstream mhgu helper library; IDs must not collide with vanilla or other mods.\n"
            "local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()\n\n"
            'mhgu.item("compat-item:item", {\n'
            '    name = "Workshop Seal",\n'
            '    description = "A sample seal",\n'
            "    native = { id = 5301, rarity = 2, icon_type = 20, sell_price = 3, max_carry = 10 },\n"
            "})\n\n"
            "mhgu.finalize()\n"
        )
        self.assertEqual(self.main_lua("compat-item"), expected_item)
        self.assertIn("(item content mod; key=compat-item:item, native id=5301)", self.last_stdout)

        rc = self.build("compat-armor", ctype="armor", native_id=1401, name="Workshop Helm", model_id=2, defense=15)
        self.assertEqual(rc, 0)
        main = self.main_lua("compat-armor")
        self.assertIn('mhgu.equipment("compat-armor:armor", {', main)
        self.assertIn("        id = 1401, part = 0, model_id = 2,", main)
        self.assertIn("        levels = { { defense = 15 } },", main)
        self.assertNotIn("Styles have no native integer ID", main)
        self.assertIn("(armor content mod; key=compat-armor:armor, native id=1401)", self.last_stdout)

        rc = self.build("compat-weapon", ctype="weapon", native_id=31001, name="Workshop Edge", weapon_kind="ls", attack=300, kire_type=2)
        self.assertEqual(rc, 0)
        main = self.main_lua("compat-weapon")
        self.assertIn('mhgu.weapon("compat-weapon:weapon", {', main)
        self.assertIn('    kind = "ls", data_id = 31001, native = true,', main)
        self.assertIn("    levels = { { attack = 300, kire_type = 2 } },", main)
        self.assertNotIn("Styles have no native integer ID", main)
        self.assertIn("(weapon content mod; key=compat-weapon:weapon, native id=31001)", self.last_stdout)

    def test_style_parameters_ignored_for_other_types(self) -> None:
        style_flags = dict(base="valor", kinds="ls", weapon_kinds="cb", art_slots=3, arts=[1, 2], style_id=60001)
        rc = self.build("item-style-flags", ctype="item", native_id=5301, name="Seal", **style_flags)
        self.assertEqual(rc, 0)
        main = self.main_lua("item-style-flags")
        self.assertIn('mhgu.item("item-style-flags:item", {', main)
        for forbidden in ("mhgu.style", "base =", "kinds =", "art_slots", "style_id", "arts ="):
            self.assertNotIn(forbidden, main)
        rc = self.build("weapon-style-flags", ctype="weapon", native_id=31001, name="Edge", **style_flags)
        self.assertEqual(rc, 0)
        main = self.main_lua("weapon-style-flags")
        self.assertIn('mhgu.weapon("weapon-style-flags:weapon", {', main)
        for forbidden in ("mhgu.style", "art_slots", "style_id"):
            self.assertNotIn(forbidden, main)

    def test_non_style_requires_native_id_but_style_does_not(self) -> None:
        for ctype in TYPES:
            with self.subTest(ctype=ctype):
                with self.assertRaises(ContentError) as ctx:
                    create_content_mod(self.relink, f"no-id-{ctype}", ctype=ctype, name="No ID", dest=str(self.dest))
                self.assertIn("--id is required for item/armor/weapon content", str(ctx.exception))
                self.assertFalse((self.dest / f"no-id-{ctype}").exists())
                with self.assertRaises(ContentError) as ctx_none:
                    create_content_mod(self.relink, f"none-id-{ctype}", ctype=ctype, native_id=None, name="No ID", dest=str(self.dest))
                self.assertIn("--id is required", str(ctx_none.exception))
        rc = self.build("no-id-style", name="No Native ID")
        self.assertEqual(rc, 0)
        self.assertNotIn("native =", self.main_lua("no-id-style"))

    def test_content_types_and_batch_safety(self) -> None:
        # ``TYPES`` stays the legacy 3-wide set; ``content batch`` accepts the full ``CONTENT_TYPES``.
        self.assertEqual(TYPES, ("item", "armor", "weapon"))
        self.assertEqual(STYLE_TYPE, "style")
        self.assertEqual(CONTENT_TYPES, ("item", "armor", "weapon", "style"))
        self.assertEqual(DEFAULT_STYLE_BASE, "guild")
        self.assertEqual(DEFAULT_STYLE_KINDS, "gs")
        spec_path = self.tmp / "style-batch.json"
        spec_path.write_text(
            json.dumps({"mod_id": "kit", "entries": [{"type": "style", "name": "Batch Style"}]}),
            encoding="utf-8",
        )
        metadata, entries = batch.read_spec(spec_path)
        self.assertEqual(metadata["mod_id"], "kit")
        self.assertEqual([(entry.ctype, entry.key, entry.native_id) for entry in entries],
                         [(STYLE_TYPE, "kit:style/1", None)])
        # Unknown batch types list every builder type.
        spec_path.write_text(
            json.dumps({"mod_id": "kit", "entries": [{"type": "banana", "name": "Bad"}]}),
            encoding="utf-8",
        )
        with self.assertRaises(ContentError) as ctx:
            batch.read_spec(spec_path)
        self.assertIn("type must be one of: item, armor, weapon, style", str(ctx.exception))
        # Unknown type still lists all single-entry builder types.
        message = self.assert_content_error("--type must be one of: item, armor, weapon, style", mod_id="bad-type", ctype="banana")
        self.assertIn("style", message)

    # ------------------------------------------------------------------ checker / errors

    def test_style_checker_failure_missing_lib_and_dest(self) -> None:
        check_log = self.tmp / "check-calls.log"
        with mock.patch.dict(os.environ, {"STUB_CHECK_LOG": str(check_log), "STUB_CHECK_RC": "0"}):
            rc = self.build("checked-style", name="Checked Style", style_id=60001)
        self.assertEqual(rc, 0)
        self.assertIn("created", self.last_stdout)
        self.assertIn("checked-style", self.last_stdout)
        self.assertEqual(check_log.read_text(encoding="utf-8").splitlines(), [str(self.dest / "checked-style")])

        with mock.patch.dict(os.environ, {"STUB_CHECK_RC": "3"}):
            rc = self.build("failed-style", name="Failed Style")
        self.assertEqual(rc, 3)
        self.assertNotIn("created", self.last_stdout)
        self.assertTrue((self.dest / "failed-style" / "main.lua").is_file())

        no_lib = self.tmp / "NoLibRelink"
        (no_lib / "sdk" / "runtime-mod").mkdir(parents=True)
        (no_lib / "sdk" / "runtime-mod" / "rmod_check.py").write_text("import sys\n", encoding="utf-8")
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(RelinkRepo(no_lib), "nolib-style", ctype="style", name="No Lib", dest=str(self.dest))
        self.assertIn("missing lib", str(ctx.exception))
        self.assertFalse((self.dest / "nolib-style").exists())


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealStyleCheckTest(unittest.TestCase):
    """Optional real upstream ``rmod_check.py`` validation of generated style mods."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-style-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.dest = self.tmp / "mods"
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_real_rmod_check_accepts_static_style_mods(self) -> None:
        cases = [
            ("real-valor-ls", dict(name="Valor Long Sword", base="valor", kinds="ls", art_slots=3, arts=[100, 200], style_id=60001)),
            ("real-default-guild", dict(name="Default Guild Style")),
            ("real-no-base-all-kinds", dict(name="Metadata Only", base=None, kinds="")),
            ("real-numeric-kinds", dict(name="Numeric Kinds", base=4, kinds=[12, 14, 21], art_slots=0, arts="0,65535")),
            (
                "real-localized",
                dict(
                    name_locales={"zh": "本地化风格"},
                    description_locales={"ja": "説明", "zh": "说明"},
                    content_key="real:custom_style",
                ),
            ),
        ]
        for mod_id, kwargs in cases:
            with self.subTest(mod_id=mod_id):
                with contextlib.redirect_stdout(io.StringIO()) as captured:
                    rc = create_content_mod(self.relink, mod_id, ctype=STYLE_TYPE, dest=str(self.dest), **kwargs)
                self.assertEqual(rc, 0, captured.getvalue())
                out = captured.getvalue()
                self.assertIn("created", out)
                self.assertIn("style content mod", out)
                self.assertIn(mod_id, out)
                mod_dir = self.dest / mod_id
                for relative in ("mod.ini", "main.lua", "README.md", "lib/mhgu.lua", "lib/content.lua", "lib/registry.lua"):
                    self.assertTrue((mod_dir / relative).is_file(), relative)
                main = (mod_dir / "main.lua").read_text(encoding="utf-8")
                self.assertIn("mhgu.style(", main)
                self.assertIn("mhgu.finalize()", main)
                self.assertNotIn("native =", main)
                # Run the real checker with captured output and assert a clean 0 errors / 0 warnings result.
                check = self.relink.run_tool("check", [str(mod_dir)], capture=True)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertIn("0 error(s), 0 warning(s)", check.stdout)
                self.assertIn("rmod_check: 0 error(s), 0 warning(s)", check.stdout)


@unittest.skipUnless(
    _REAL_RELINK is not None and _LUA_BINS,
    "real MHGUXX-Relink checkout and lua/luajit binaries are required",
)
class RealStyleLuaTest(unittest.TestCase):
    """Optional real ``lib/mhgu.lua`` execution with a mock ``rm`` host under Lua/LuaJIT."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-style-lua-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.dest = self.tmp / "mods"
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self.harness = self.tmp / "style_harness.lua"
        self.harness.write_text(_LUA_HARNESS, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def build(self, mod_id: str, **kwargs) -> Path:
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            rc = create_content_mod(self.relink, mod_id, ctype=STYLE_TYPE, dest=str(self.dest), **kwargs)
        self.assertEqual(rc, 0, captured.getvalue())
        return self.dest / mod_id

    def run_harness(self, mod_dir: Path, mode: str, *expectations: str, lua: str | None = None) -> str:
        binary = lua or _LUA_BINS[0]
        proc = subprocess.run(
            [binary, str(self.harness), str(mod_dir), mode, *expectations],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Lua harness failed ({binary}, mode={mode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("HARNESS_OK ", proc.stdout)
        return proc.stdout

    def test_real_lua_full_params_and_minimal_host(self) -> None:
        mod = self.build(
            "lua-valor-ls",
            name="Valor Long Sword",
            name_locales={"zh": "勇气太刀"},
            description="Native Valor base for long swords",
            base="valor",
            kinds="ls",
            art_slots=3,
            arts="100,200",
            style_id=60001,
        )
        main = (mod / "main.lua").read_text(encoding="utf-8")
        self.assertIn('mhgu.style("lua-valor-ls:style", {', main)
        for lua in _LUA_BINS:
            with self.subTest(lua=Path(lua).name):
                out = self.run_harness(
                    mod,
                    "inspect",
                    "key=lua-valor-ls:style",
                    "def_base=valor",
                    "base_name=valor",
                    "base=5",
                    "kinds=14",
                    "art_slots=3",
                    "arts=100,200",
                    "style_id=60001",
                    "apply_style=true",
                    "custom=false",
                    "meta=1",
                    "claims=style_id:60001",
                    "allocs=",
                    "hooks=0",
                    "register=0",
                    "data_write=0",
                    "finalized=1",
                    "styles=1",
                    lua=lua,
                )
                self.assertIn("mhgu: content meta set for style_id 60001", out)
                self.assertIn(
                    "mhgu: finalized: 0 weapon(s), 0 weapon_type(s), 1 style(s), 0 setting(s), 0 hud(s), 0 metadata entries",
                    out,
                )
                # Same mod without module inspection: real asset_read loader + finalize.
                normal = self.run_harness(
                    mod,
                    "normal",
                    "key=lua-valor-ls:style",
                    "base=5",
                    "kinds=14",
                    "art_slots=3",
                    "arts=100,200",
                    "style_id=60001",
                    "custom=false",
                    "meta=1",
                    "claims=style_id:60001",
                    "allocs=",
                    "hooks=0",
                    "register=0",
                    "data_write=0",
                    "finalized=1",
                    "styles=1",
                    lua=lua,
                )
                self.assertIn("HARNESS_LOG info: mhgu: content meta set for style_id 60001", normal)
                # Minimal host (only asset_read + log): explicit style_id is kept via the local registry allocator.
                minimal = self.run_harness(
                    mod,
                    "minimal-inspect",
                    "style_id=60001",
                    "base=5",
                    "apply_style=true",
                    "meta=0",
                    "claims=",
                    "allocs=",
                    "hooks=0",
                    "register=0",
                    "finalized=1",
                    lua=lua,
                )
                self.assertNotIn("content meta set", minimal)

    def test_real_lua_auto_style_id_and_minimal_host(self) -> None:
        mod = self.build("lua-auto-guild", name="Auto Guild")
        self.assertNotIn("style_id =", (mod / "main.lua").read_text(encoding="utf-8"))
        for lua in _LUA_BINS:
            with self.subTest(lua=Path(lua).name):
                out = self.run_harness(
                    mod,
                    "inspect",
                    "key=lua-auto-guild:style",
                    "def_base=guild",
                    "base_name=guild",
                    "base=0",
                    "kinds=7",
                    "art_slots=null",
                    "arts=",
                    "style_id=10",
                    "apply_style=true",
                    "custom=false",
                    "meta=1",
                    "claims=",
                    "allocs=style_id:10",
                    "hooks=0",
                    "register=0",
                    "finalized=1",
                    lua=lua,
                )
                self.assertIn("mhgu: content meta set for style_id 10", out)
                # Minimal host: no content_claim/content_alloc/content_meta; mhgu falls back to its local allocator.
                minimal = self.run_harness(
                    mod,
                    "minimal-inspect",
                    "style_id=10",
                    "base=0",
                    "kinds=7",
                    "apply_style=true",
                    "meta=0",
                    "claims=",
                    "allocs=",
                    "hooks=0",
                    "register=0",
                    "finalized=1",
                    lua=lua,
                )
                self.assertNotIn("content meta set", minimal)
                normal = self.run_harness(
                    mod,
                    "minimal",
                    "meta=0",
                    "claims=",
                    "allocs=",
                    "hooks=0",
                    "register=0",
                    "styles=1",
                    "finalized=1",
                    lua=lua,
                )
                self.assertIn("mhgu: finalized: 0 weapon(s), 0 weapon_type(s), 1 style(s)", normal)
                self.assertNotIn("content meta set", normal)

    def test_real_lua_numeric_kinds_arts_and_zero_art_slots(self) -> None:
        mod = self.build(
            "lua-numeric",
            name="Numeric Kinds",
            base=4,
            kinds=[12, 14, 21],
            art_slots=0,
            arts=[0, 65535],
        )
        main = (mod / "main.lua").read_text(encoding="utf-8")
        for line in ('    base = "adept",', "    kinds = { 12, 14, 21 },", "    art_slots = 0,", "    arts = { 0, 65535 },"):
            self.assertIn(line, main)
        for lua in _LUA_BINS:
            with self.subTest(lua=Path(lua).name):
                self.run_harness(
                    mod,
                    "inspect",
                    "def_base=adept",
                    "base_name=adept",
                    "base=4",
                    "kinds=12,14,21",
                    "art_slots=0",
                    "arts=0,65535",
                    "style_id=10",
                    "apply_style=true",
                    "custom=false",
                    "meta=1",
                    "claims=",
                    "allocs=style_id:10",
                    "hooks=0",
                    "register=0",
                    lua=lua,
                )

    def test_real_lua_no_base_all_kinds_metadata_only(self) -> None:
        mod = self.build("lua-no-base", name="No Base", base=None, kinds="")
        main = (mod / "main.lua").read_text(encoding="utf-8")
        self.assertNotIn("base =", main)
        self.assertNotIn("kinds =", main)
        for lua in _LUA_BINS:
            with self.subTest(lua=Path(lua).name):
                out = self.run_harness(
                    mod,
                    "inspect",
                    "def_base=nil",
                    "base_name=",
                    "base=null",
                    "kinds=",
                    "art_slots=null",
                    "arts=",
                    "style_id=10",
                    "apply_style=false",
                    "custom=false",
                    "meta=1",
                    "claims=",
                    "allocs=style_id:10",
                    "hooks=0",
                    "register=0",
                    lua=lua,
                )
                self.assertIn("mhgu: content meta set for style_id 10", out)
                normal = self.run_harness(
                    mod,
                    "normal",
                    "base=null",
                    "kinds=",
                    "art_slots=null",
                    "arts=",
                    "style_id=10",
                    "custom=false",
                    "meta=1",
                    "claims=",
                    "allocs=style_id:10",
                    "hooks=0",
                    "register=0",
                    lua=lua,
                )
                self.assertIn("mhgu: content meta set for style_id 10", normal)

    def test_real_lua_every_base_style(self) -> None:
        for name, index in STYLE_BASE_IDS.items():
            with self.subTest(base=name):
                mod = self.build(f"lua-base-{name}", name=f"Base {name}", base=name, kinds="ls")
                for lua in _LUA_BINS:
                    self.run_harness(
                        mod,
                        "inspect",
                        f"key=lua-base-{name}:style",
                        f"def_base={name}",
                        f"base_name={name}",
                        f"base={index}",
                        "kinds=14",
                        "apply_style=true",
                        "custom=false",
                        "hooks=0",
                        "register=0",
                        lua=lua,
                    )

    def test_real_lua_upstream_accepts_alias_and_numeric_style_fields(self) -> None:
        """Raw `mhgu.style` probe: alias strings and numeric kinds/base indexes both pass `validate_style`."""
        probe = r'''-- Raw lib/mhgu.lua probe: alias strings (mhgu KIND_ALIASES) and numeric kinds/base indexes are accepted.
local sdk_dir = assert(arg[1])
rm = {
    log = function(level, msg) if level == "error" then error("rm.log error: " .. tostring(msg)) end end,
    asset_read = function(rel)
        local fh = assert(io.open(sdk_dir .. "/" .. rel, "rb"))
        local data = fh:read("*a")
        fh:close()
        return data
    end,
}
local mhgu = assert(load(rm.asset_read("lib/mhgu.lua")))()
mhgu.style("probe:alias", { name = "Alias Kind", base = "valor", kinds = { "ls" }, art_slots = 3, arts = { 100, 200 } })
mhgu.style("probe:numeric", { name = "Numeric Kind", base = 5, kinds = { 14 }, art_slots = 0 })
mhgu.finalize()
assert(mhgu.is_finalized(), "mhgu.finalize() did not finalize")
local entries = mhgu.entries("style")
assert(#entries == 2, "expected 2 style entries, got " .. #entries)
local a = assert(mhgu.style_entry("probe:alias"), "alias style_entry missing")
local n = assert(mhgu.style_entry("probe:numeric"), "numeric style_entry missing")
assert(a.values.base_index == 5 and a.values.kinds[1] == 14, "alias style values mismatch")
assert(a.values.want_art_slots == 3 and a.values.arts[1] == 100 and a.values.arts[2] == 200, "alias arts mismatch")
assert(n.values.base_index == 5 and n.values.kinds[1] == 14 and n.values.want_art_slots == 0, "numeric style values mismatch")
assert(a.values.style_id == 10 and n.values.style_id == 11, "local style_id allocation mismatch")
print(string.format("PROBE_OK alias_kinds=%d numeric_kinds=%d base=%d style_ids=%d,%d",
    a.values.kinds[1], n.values.kinds[1], a.values.base_index, a.values.style_id, n.values.style_id))
'''
        script = self.tmp / "probe.lua"
        script.write_text(probe, encoding="utf-8")
        sdk_dir = _REAL_RELINK / "sdk" / "runtime-mod"  # type: ignore[operator]
        for lua in _LUA_BINS:
            with self.subTest(lua=Path(lua).name):
                proc = subprocess.run(
                    [lua, str(script), str(sdk_dir)],
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                )
                self.assertEqual(proc.returncode, 0, f"probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
                self.assertIn("PROBE_OK alias_kinds=14 numeric_kinds=14 base=5 style_ids=10,11", proc.stdout)


if __name__ == "__main__":
    unittest.main()
