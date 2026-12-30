"""Tests for the native ``amulets`` bundle builder.

Portable tests use a fake Relink checkout (placeholder SDK ``lib/`` files and a
stub ``rmod_check.py``).  Optional real-checkout tests run the upstream
``rmod_check.py`` on generated mods and execute the generated ``main.lua``
against the real ``lib/mhgu.lua`` / ``lib/registry.lua`` / ``lib/content.lua``
with a mock ``rm`` host under Lua and/or LuaJIT.  They are skipped unless a
real checkout is found (``MHGUXX_RELINK`` / ``RMTOOL_TEST_REAL_RELINK`` or a
sibling checkout) and a ``lua`` / ``luajit`` binary is on ``PATH``.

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
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

from rmtool import batch  # noqa: E402
from rmtool.content import (  # noqa: E402
    AMULET_TYPE,
    BUILDER_TYPES,
    ContentError,
    create_content_mod,
    declaration,
)
from rmtool.relink import RelinkRepo  # noqa: E402

# Mock Relink host harness executed by real Lua/LuaJIT.  Loads the generated
# mod's own lib/ (upstream mhgu.lua/registry.lua/content.lua), runs main.lua and
# prints the native registration batch (if any), content_meta writes and ID
# claims for Python assertions.
_LUA_HARNESS = r'''-- Minimal mock Relink host harness for generated amulet/preset content mods.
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
        error("amulet/preset content mod must not write data files: " .. tostring(name))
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


def _tier(tier_id: int, name: str, **extra) -> dict:
    row = {"id": tier_id, "name": name}
    row.update(extra)
    return row


def _skill(pool: int, skill_type: int, low: int, high: int) -> dict:
    return {"pool": pool, "skill_type": skill_type, "min_value": low, "max_value": high}


def _slot(pool: int, probs: list[int]) -> dict:
    return {"pool": pool, "probs": probs}


def _bundle() -> dict:
    return {
        "tiers": [_tier(15, "Test", details="Tier", price=7777, rarity=10)],
        "skill_pools": [_skill(7, 42, 3, 10)],
        "slot_pools": [_slot(3, [10, 30, 40, 20])],
    }


def _sandbox_spec(tmp: Path, name: str, entries: list[dict], **extra) -> Path:
    spec_path = tmp / name
    spec_path.write_text(json.dumps({"mod_id": "kit", "entries": entries, **extra}), encoding="utf-8")
    return spec_path


class AmuletBuilderTest(unittest.TestCase):
    """Portable tests against a fake Relink checkout."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-content-amulet-", dir=str(TMP_ROOT))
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

    def assert_content_error(self, needle: str, mod_id: str = "bad-amulet", **kwargs) -> str:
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

    # ------------------------------------------------------------------ declaration / Lua shape

    def test_amulet_builder_type_is_registered(self) -> None:
        self.assertIn(AMULET_TYPE, BUILDER_TYPES)
        self.assertEqual(AMULET_TYPE, "amulet")

    def test_amulet_declaration_emits_native_rows(self) -> None:
        bundle = _bundle()
        entry = declaration("kit", ctype="amulet", native=bundle)
        self.assertEqual(entry.ctype, AMULET_TYPE)
        self.assertEqual(entry.mode, "native")
        self.assertEqual(entry.key, "kit:amulet")
        self.assertIsNone(entry.native_id)
        self.assertEqual(
            entry.lua,
            'mhgu.native_rows({\n'
            '    amulets = {\n'
            '        tiers = {\n'
            '            { id = 15, name = "Test", details = "Tier", price = 7777, rarity = 10 },\n'
            '        },\n'
            '        skill_pools = {\n'
            '            { pool = 7, skill_type = 42, min_value = 3, max_value = 10 },\n'
            '        },\n'
            '        slot_pools = {\n'
            '            { pool = 3, probs = { 10, 30, 40, 20 } },\n'
            '        },\n'
            '    },\n'
            '})',
        )
        self.assertEqual(entry.native_rows, (("amulets", bundle),))

    def test_amulet_defaults_and_partial_sections(self) -> None:
        entry = declaration("kit", ctype="amulet", native={
            "tiers": [{"id": 11, "name": "Plain"}],
        })
        self.assertIn(
            '            { id = 11, name = "Plain", details = "Plain", price = 0, rarity = 1 },',
            entry.lua,
        )
        self.assertNotIn("skill_pools =", entry.lua)
        self.assertNotIn("slot_pools =", entry.lua)
        # Only skill/slot pools also count as content (adding rows to native pool tables).
        entry = declaration("kit", ctype="amulet", native={
            "skill_pools": [_skill(0, 1, -128, 127)],
            "slot_pools": [_slot(0, [0, 0, 0, 0])],
        })
        self.assertIn("skill_pools = {", entry.lua)
        self.assertIn("slot_pools = {", entry.lua)
        self.assertNotIn("tiers =", entry.lua)
        self.assertIn("{ pool = 0, skill_type = 1, min_value = -128, max_value = 127 }", entry.lua)
        self.assertIn("{ pool = 0, probs = { 0, 0, 0, 0 } }", entry.lua)

    def test_amulet_content_key_is_local_label(self) -> None:
        entry = declaration("kit", ctype="amulet", content_key="kit:amulet_custom", native=_bundle())
        self.assertEqual(entry.key, "kit:amulet_custom")
        self.assertNotIn("kit:amulet_custom", entry.lua)

    def test_amulet_builds_single_mod(self) -> None:
        rc = self.build("demo-amulet", ctype="amulet", native=_bundle())
        self.assertEqual(rc, 0)
        self.assertIn(
            "created " + str(self.dest / "demo-amulet")
            + " (amulet native bundle content mod; key=demo-amulet:amulet, tiers=1, skill pools=1, slot pools=1)",
            self.last_stdout,
        )
        main = self.main_lua("demo-amulet")
        self.assertIn("mhgu.native_rows({", main)
        self.assertIn("tiers = {", main)
        self.assertIn("skill_pools = {", main)
        self.assertIn("slot_pools = {", main)
        self.assertEqual(main.count("mhgu.native_rows({"), 1)
        self.assertTrue(main.rstrip().endswith("mhgu.finalize()"))
        readme = self.readme("demo-amulet")
        for needle in (
            "type: `amulet`; mode: native `amulets` bundle",
            "- Tiers: `15` (Test) (1 declared",
            "- Skill pools: pool `7` -> skill_type `42` (3..10)",
            "- Slot pools: pool `3` -> probs `[10, 30, 40, 20]` (sum 100)",
            "Tier `id` 11..255 (0..10 are built-in GU tier indices;",
            "`price` u32 0..4294967295; `rarity` u8 0..255",
            "`pool` 0..7, `skill_type` u16 0..65535, `min_value`/`max_value` i8 -128..127",
            "exactly 4 `probs` bytes 0..255 whose sum is <= 100",
            "Duplicate tier IDs inside a bundle or across merged batch entries are rejected",
            "Offline-replay verification only",
            "Real in-game amulet rolling/UI behavior (GU 1.4.0) is not verified headlessly",
            "Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
        ):
            self.assertIn(needle, readme)

    # ------------------------------------------------------------------ validation errors

    def test_amulet_validation_errors(self) -> None:
        cases: list[tuple[str, dict]] = [
            ("amulet requires a native bundle", dict(ctype="amulet", native=None)),
            ("amulets bundle is empty", dict(ctype="amulet", native={})),
            ("amulets bundle is empty", dict(ctype="amulet", native={"tiers": [], "skill_pools": [], "slot_pools": []})),
            ("unknown field(s): banana", dict(ctype="amulet", native={"banana": []})),
            ("amulet native.tiers must be an array", dict(ctype="amulet", native={"tiers": {"id": 15}})),
            ("amulet native.tiers must be an array", dict(ctype="amulet", native={"tiers": "x"})),
            ("amulet native.tiers[1].id is required", dict(ctype="amulet", native={"tiers": [{"name": "X"}]})),
            ("amulet native.tiers[1].id out of range 11..255", dict(ctype="amulet", native={"tiers": [_tier(10, "X")]})),
            ("amulet native.tiers[1].id out of range 11..255", dict(ctype="amulet", native={"tiers": [_tier(256, "X")]})),
            ("amulet native.tiers[1].id must be an integer", dict(ctype="amulet", native={"tiers": [_tier("15", "X")]})),
            ("amulet native.tiers[1].id must be an integer", dict(ctype="amulet", native={"tiers": [_tier(True, "X")]})),
            ("duplicate amulet tier id 15", dict(ctype="amulet", native={"tiers": [_tier(15, "A"), _tier(15, "B")]})),
            ("amulet native.tiers[1].name must be a non-empty plain string", dict(ctype="amulet", native={"tiers": [{"id": 15}]})),
            ("amulet native.tiers[1].name must be a non-empty plain string", dict(ctype="amulet", native={"tiers": [{"id": 15, "name": ""}]})),
            ("amulet native.tiers[1].name must be a non-empty plain string", dict(ctype="amulet", native={"tiers": [{"id": 15, "name": {"en": "X"}}]})),
            ("amulet native.tiers[1].name must not contain NUL", dict(ctype="amulet", native={"tiers": [_tier(15, "A\x00B")]})),
            ("amulet native.tiers[1].details must be a plain string without NUL", dict(ctype="amulet", native={"tiers": [_tier(15, "A", details=5)]})),
            ("amulet native.tiers[1].details must be a plain string without NUL", dict(ctype="amulet", native={"tiers": [_tier(15, "A", details="T\x00")]})),
            ("amulet native.tiers[1]: unknown field(s): icon (allowed: details, id, name, price, rarity)", dict(ctype="amulet", native={"tiers": [_tier(15, "A", icon=1)]})),
            ("amulet native.tiers[1].price out of range 0..4294967295", dict(ctype="amulet", native={"tiers": [_tier(15, "A", price=-1)]})),
            ("amulet native.tiers[1].price out of range 0..4294967295", dict(ctype="amulet", native={"tiers": [_tier(15, "A", price=4294967296)]})),
            ("amulet native.tiers[1].rarity out of range 0..255", dict(ctype="amulet", native={"tiers": [_tier(15, "A", rarity=-1)]})),
            ("amulet native.tiers[1].rarity out of range 0..255", dict(ctype="amulet", native={"tiers": [_tier(15, "A", rarity=256)]})),
            ("amulet native.skill_pools must be an array", dict(ctype="amulet", native={"skill_pools": {"pool": 0}})),
            ("missing required field(s): skill_type, min_value, max_value", dict(ctype="amulet", native={"skill_pools": [{"pool": 0}]})),
            ("amulet native.skill_pools[1].pool out of range 0..7", dict(ctype="amulet", native={"skill_pools": [_skill(8, 1, 1, 2)]})),
            ("amulet native.skill_pools[1].skill_type out of range 0..65535", dict(ctype="amulet", native={"skill_pools": [_skill(0, 65536, 1, 2)]})),
            ("amulet native.skill_pools[1].min_value out of range -128..127", dict(ctype="amulet", native={"skill_pools": [_skill(0, 1, -129, 2)]})),
            ("amulet native.skill_pools[1].max_value out of range -128..127", dict(ctype="amulet", native={"skill_pools": [_skill(0, 1, 1, 128)]})),
            ("min_value 9 must be <= max_value 3", dict(ctype="amulet", native={"skill_pools": [_skill(0, 1, 9, 3)]})),
            ("amulet native.skill_pools[1]: unknown field(s): name", dict(ctype="amulet", native={"skill_pools": [dict(_skill(0, 1, 1, 2), name="x")]})),
            ("amulet native.slot_pools must be an array", dict(ctype="amulet", native={"slot_pools": "x"})),
            ("missing required field(s): probs", dict(ctype="amulet", native={"slot_pools": [{"pool": 0}]})),
            ("slot_pools[1].probs must contain exactly 4 probabilities", dict(ctype="amulet", native={"slot_pools": [_slot(0, [50, 50, 0])]})),
            ("slot_pools[1].probs must contain exactly 4 probabilities", dict(ctype="amulet", native={"slot_pools": [_slot(0, [20, 20, 20, 20, 20])]})),
            ("slot_pools[1].probs must be an array of exactly 4 integers", dict(ctype="amulet", native={"slot_pools": [_slot(0, "x")]})),
            ("slot_pools[1].probs[2] out of range 0..255", dict(ctype="amulet", native={"slot_pools": [_slot(0, [10, 256, 0, 0])]})),
            ("slot_pools[1].probs[1] out of range 0..255", dict(ctype="amulet", native={"slot_pools": [_slot(0, [-1, 0, 0, 0])]})),
            ("slot_pools[1].probs[1] must be an integer", dict(ctype="amulet", native={"slot_pools": [_slot(0, [True, 0, 0, 0])]})),
            ("probs sum 101 > 100", dict(ctype="amulet", native={"slot_pools": [_slot(0, [50, 30, 20, 1])]})),
            ("slot_pools[1].pool out of range 0..3", dict(ctype="amulet", native={"slot_pools": [_slot(4, [100, 0, 0, 0])]})),
            ("slot_pools[1]: unknown field(s): name", dict(ctype="amulet", native={"slot_pools": [dict(_slot(0, [100, 0, 0, 0]), name="x")]})),
            ("amulets have no catalog metadata", dict(ctype="amulet", native=_bundle(), metadata={"content_id": 0x7001})),
            ("top-level name/description/locales are not used", dict(ctype="amulet", native=_bundle(), name="Amulet")),
            ("top-level name/description/locales are not used", dict(ctype="amulet", native=_bundle(), description="desc")),
            ("top-level name/description/locales are not used", dict(ctype="amulet", native=_bundle(), name_locales={"en": "X"})),
            ("--id is not a native row ID for amulet", dict(ctype="amulet", native=_bundle(), native_id=15)),
            ("--custom/--controller/--moves/--hunter-arts/--motion-banks/--sync are only valid with --type style", dict(ctype="amulet", native=_bundle(), controller="stock")),
            ("--effects/--traits are only valid with --type armor or --type weapon", dict(ctype="amulet", native=_bundle(), effects=["kit:x"])),
            ("--template/--preset/--params are only valid with --type effect_preset or --type trait_preset", dict(ctype="amulet", native=_bundle(), template="mhgu:particle")),
        ]
        for needle, kwargs in cases:
            with self.subTest(needle=needle, kwargs=kwargs):
                self.assert_content_error(needle, **kwargs)
        # Non-object native values (batch or declaration) are rejected with a mapping error.
        with self.assertRaises(ContentError) as ctx:
            declaration("kit", ctype="amulet", native=[])  # type: ignore[arg-type]
        self.assertIn("amulet native must be a table/object", str(ctx.exception))
        with self.assertRaises(ContentError) as ctx:
            declaration("kit", ctype="amulet", native={"tiers": ["x"]})  # type: ignore[dict-item]
        self.assertIn("amulet native.tiers[1] must be a table/object", str(ctx.exception))

    # ------------------------------------------------------------------ batch merging

    def test_batch_merges_multiple_amulet_entries(self) -> None:
        entries = [
            {
                "type": "amulet",
                "native": {
                    "tiers": [_tier(15, "First", details="Tier one", price=7777, rarity=10)],
                    "skill_pools": [_skill(7, 42, 3, 10)],
                    "slot_pools": [_slot(3, [10, 30, 40, 20])],
                },
            },
            {
                "type": "amulet",
                "content_key": "kit:second_bundle",
                "native": {
                    "tiers": [_tier(16, "Second")],
                    "skill_pools": [_skill(0, 1, -2, 5)],
                },
            },
            {"type": "item", "id": 5301, "name": "Workshop Seal"},
        ]
        spec = _sandbox_spec(self.tmp, "amulet-batch.json", entries)
        _, declarations = batch.read_spec(spec)
        self.assertEqual(
            [(e.ctype, e.key) for e in declarations],
            [("amulet", "kit:amulet/1"), ("amulet", "kit:second_bundle"), ("item", "kit:item/5301")],
        )
        main = self.write_batch("kit", entries)[1]
        self.assertEqual(main.count("mhgu.native_rows({"), 1)
        rows = batch.content.validate_native_bundle(declarations)
        self.assertEqual([key for key, _ in rows], ["amulets"])
        bundle = rows[0][1]
        self.assertEqual([row["id"] for row in bundle["tiers"]], [15, 16])
        self.assertEqual(bundle["skill_pools"], [_skill(7, 42, 3, 10), _skill(0, 1, -2, 5)])
        self.assertEqual(bundle["slot_pools"], [_slot(3, [10, 30, 40, 20])])
        # All declarations share one merged mhgu.native_rows call placed after the item declaration.
        self.assertLess(main.index('mhgu.item("kit:item/5301"'), main.index("mhgu.native_rows({"))
        self.assertIn('            { id = 15, name = "First", details = "Tier one", price = 7777, rarity = 10 },', main)
        self.assertIn('            { id = 16, name = "Second", details = "Second", price = 0, rarity = 1 },', main)
        self.assertIn("            { pool = 0, skill_type = 1, min_value = -2, max_value = 5 },", main)
        readme = (self.dest / "kit" / "README.md").read_text(encoding="utf-8")
        self.assertIn("- amulet `kit:amulet/1` (native `amulets` bundle: 1 tier(s), 1 skill pool row(s), 1 slot pool row(s); merged into one `mhgu.native_rows` call)", readme)
        self.assertIn("- amulet `kit:second_bundle` (native `amulets` bundle: 1 tier(s), 1 skill pool row(s), 0 slot pool row(s); merged into one `mhgu.native_rows` call)", readme)

    def test_batch_amulet_report(self) -> None:
        spec = _sandbox_spec(self.tmp, "amulet-report.json", [
            {"type": "amulet", "native": _bundle()},
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["output"], str(self.tmp / "out" / "kit"))
        self.assertEqual(
            report["entries"],
            [{"type": "amulet", "id": None, "content_key": "kit:amulet/1", "mode": "native"}],
        )

    def test_batch_amulet_errors(self) -> None:
        good = {"type": "amulet", "native": {"tiers": [_tier(15, "A")]}}
        b = {"type": "amulet", "native": {"tiers": [_tier(16, "B")]}}
        self.read_spec_error([good, {"type": "amulet", "native": {"tiers": [_tier(15, "A2")]}}],
                             "duplicate amulet tier id 15")
        self.read_spec_error([good, {"type": "amulet", "content_key": "kit:amulet/1", "native": {"tiers": [_tier(16, "B")]}}],
                             "duplicate content_key 'kit:amulet/1'")
        self.read_spec_error([{"type": "amulet", "id": 15, "native": {"tiers": [_tier(15, "A")]}}],
                             "amulet entries have no native integer id field (tier IDs live inside native.tiers[].id)")
        self.read_spec_error([{"type": "amulet", "name": "X", "native": {"tiers": [_tier(15, "A")]}}],
                             "amulet entries have no top-level display name/description")
        self.read_spec_error([{"type": "amulet", "native": {"tiers": [_tier(15, "A")]}, "content_id": 0x7001}],
                             "amulets have no catalog metadata")
        self.read_spec_error([{"type": "amulet"}],
                             "amulet entries require a native object")
        self.read_spec_error([{"type": "amulet", "native": []}],
                             "amulet native must be an object")
        self.read_spec_error([{"type": "amulet", "native": {"tiers": [_tier(10, "A")]}}],
                             "out of range 11..255")
        self.read_spec_error([{"type": "amulet", "native": {"tiers": [_tier(15, "A")]}, "zap": 1}],
                             "amulet entry: unknown field(s): zap")
        self.read_spec_error([{"type": "amulet", "key": "kit:a", "content_key": "kit:b", "native": _bundle()}],
                             "accept only one of content_key or key")
        self.read_spec_error([{"type": "amulet", "content_key": 5, "native": _bundle()}],
                             "content_key must be a string without NUL")
        self.read_spec_error([{"type": "amulet", "native": _bundle()}, b, {"type": "amulet", "native": {"tiers": [_tier(16, "dup")]}}],
                             "duplicate amulet tier id 16")
        # Mixed duplicate key across different types is allowed (keys are per type); same type duplicate is not.
        spec = _sandbox_spec(self.tmp, "mixed-ok.json", [good, {"type": "item", "id": 5301, "name": "Seal"}])
        _, declarations = batch.read_spec(spec)
        self.assertEqual([e.key for e in declarations], ["kit:amulet/1", "kit:item/5301"])

    # ------------------------------------------------------------------ CLI

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", *args],
            cwd=REPO, capture_output=True, encoding="utf-8",
        )

    def test_cli_content_new_amulet(self) -> None:
        bundle_path = self.tmp / "amulet.json"
        bundle_path.write_text(json.dumps(_bundle()), encoding="utf-8")
        proc = self.run_cli(
            "content", "new", "cli-amulet", "--type", "amulet", "--amulet-file", str(bundle_path),
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(
            "created " + str(self.dest / "cli-amulet")
            + " (amulet native bundle content mod; key=cli-amulet:amulet, tiers=1, skill pools=1, slot pools=1)",
            proc.stdout,
        )
        main = (self.dest / "cli-amulet" / "main.lua").read_text(encoding="utf-8")
        self.assertIn("mhgu.native_rows({", main)
        self.assertIn('{ id = 15, name = "Test", details = "Tier", price = 7777, rarity = 10 },', main)
        readme = (self.dest / "cli-amulet" / "README.md").read_text(encoding="utf-8")
        self.assertIn("type: `amulet`; mode: native `amulets` bundle", readme)
        # No --name/--description/--id needed; --content-key is a local label only.
        proc = self.run_cli(
            "content", "new", "cli-amulet-key", "--type", "amulet", "--amulet-file", str(bundle_path),
            "--content-key", "cli-amulet-key:my_amulet", "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("key=cli-amulet-key:my_amulet", proc.stdout)

    def test_cli_content_new_amulet_errors(self) -> None:
        bundle_path = self.tmp / "amulet.json"
        bundle_path.write_text(json.dumps(_bundle()), encoding="utf-8")
        bad_json = self.tmp / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        empty_bundle = self.tmp / "empty.json"
        empty_bundle.write_text("{}", encoding="utf-8")
        cases = [
            (["content", "new", "x", "--type", "amulet", "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--amulet-file FILE is required for --type amulet"),
            (["content", "new", "x", "--type", "amulet", "--amulet-file", str(bundle_path), "--native",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--native is not used for amulet"),
            (["content", "new", "x", "--type", "amulet", "--amulet-file", str(bundle_path), "--id", "15",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--id is not a native row ID for amulet"),
            (["content", "new", "x", "--type", "amulet", "--amulet-file", str(bundle_path), "--name", "Amulet",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "top-level name/description/locales are not used"),
            (["content", "new", "x", "--type", "amulet", "--amulet-file", str(bundle_path), "--meta", "content_id=0x7001",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "amulets have no catalog metadata"),
            (["content", "new", "x", "--type", "amulet", "--amulet-file", str(bad_json),
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--amulet-file must be valid JSON"),
            (["content", "new", "x", "--type", "amulet", "--amulet-file", str(empty_bundle),
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "amulets bundle is empty"),
            (["content", "new", "x", "--type", "item", "--id", "5301", "--name", "Seal", "--amulet-file", str(bundle_path),
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--amulet-file is only valid with --type amulet"),
        ]
        for args, needle in cases:
            with self.subTest(needle=needle):
                shutil.rmtree(self.dest / "x", ignore_errors=True)
                proc = self.run_cli(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn(needle, proc.stderr)
                self.assertFalse((self.dest / "x").exists())

    def test_help_documents_amulet(self) -> None:
        proc = self.run_cli("content", "new", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = " ".join(proc.stdout.split())
        for needle in (
            "amulet",
            "--amulet-file",
            "native amulets bundle {tiers?, skill_pools?, slot_pools?}",
            "tier id 11..255 + name",
            "skill pools need pool 0..7 + skill_type/min_value/max_value",
            "slot pools need pool 0..3 + 4 probs summing <= 100",
        ):
            self.assertIn(needle, text, proc.stdout)
        proc = self.run_cli("content", "batch", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = " ".join(proc.stdout.split())
        for needle in (
            "Native bundle type: amulet with native {tiers, skill_pools, slot_pools}",
            "tier id 11..255",
            "multiple amulet entries merge into one amulets object",
        ):
            self.assertIn(needle, text, proc.stdout)


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealAmuletCheckTest(unittest.TestCase):
    """Run the real upstream ``rmod_check.py`` on generated amulet mods."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-amulet-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def check_dir(self, mod_dir: Path) -> None:
        check = self.relink.run_tool("check", [str(mod_dir)], capture=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("0 error(s), 0 warning(s)", check.stdout)

    def test_real_rmod_check_accepts_amulet_mods(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = create_content_mod(self.relink, "real-amulet", ctype="amulet", native=_bundle(), dest=str(self.tmp))
        self.assertEqual(rc, 0)
        self.check_dir(self.tmp / "real-amulet")
        spec = _sandbox_spec(self.tmp, "amulet-kit.json", [
            {"type": "amulet", "native": {"tiers": [_tier(15, "First", details="Tier", price=7777, rarity=10)],
                                          "skill_pools": [_skill(7, 42, 3, 10)],
                                          "slot_pools": [_slot(3, [10, 30, 40, 20])]}},
            {"type": "amulet", "content_key": "kit:second", "native": {"tiers": [_tier(16, "Second")],
                                                                       "skill_pools": [_skill(0, 1, 0, 5)]}},
            {"type": "item", "id": 5301, "name": "Workshop Seal"},
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.check_dir(self.tmp / "out" / "kit")


@unittest.skipUnless(
    _REAL_RELINK is not None and _LUA_BINS,
    "real MHGUXX-Relink checkout and lua/luajit binary required (set MHGUXX_RELINK; install lua or luajit)",
)
class RealAmuletLuaTest(unittest.TestCase):
    """Execute generated amulet mods against real ``lib/mhgu.lua`` with a mock host."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-amulet-lua-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.harness = self.tmp / "harness.lua"
        self.harness.write_text(_LUA_HARNESS, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_mod(self, mod_dir: Path) -> dict:
        binary = _LUA_BINS[0]
        proc = subprocess.run([binary, str(self.harness), str(mod_dir)],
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
                out["metas"][kind] = (int(mid), json.loads(meta_json))  # type: ignore[index]
        return out

    def test_real_lua_amulet_single_bundle(self) -> None:
        spec = _sandbox_spec(self.tmp, "amulet.json", [
            {"type": "amulet", "native": {
                "tiers": [_tier(15, "Test", details="Tier", price=7777, rarity=10), _tier(16, "Second", price=12, rarity=4)],
                "skill_pools": [_skill(7, 42, 3, 10), _skill(0, 1, -2, 5)],
                "slot_pools": [_slot(3, [10, 30, 40, 20]), _slot(0, [100, 0, 0, 0])],
            }},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        expected = {
            "tiers": [
                {"id": 15, "name": "Test", "details": "Tier", "price": 7777, "rarity": 10},
                {"id": 16, "name": "Second", "details": "Second", "price": 12, "rarity": 4},
            ],
            "skill_pools": [
                {"pool": 7, "skill_type": 42, "min_value": 3, "max_value": 10},
                {"pool": 0, "skill_type": 1, "min_value": -2, "max_value": 5},
            ],
            "slot_pools": [
                {"pool": 3, "probs": [10, 30, 40, 20]},
                {"pool": 0, "probs": [100, 0, 0, 0]},
            ],
        }
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                self.assertEqual(data["registered"], {"amulets": expected})
                self.assertEqual(data["claims"], [])
                self.assertEqual(data["allocs"], [])
                self.assertEqual(data["metas"], {})
                self.assertEqual(data["hooks"], 0)

    def test_real_lua_merged_amulet_entries(self) -> None:
        spec = _sandbox_spec(self.tmp, "amulet-merged.json", [
            {"type": "amulet", "native": {"tiers": [_tier(15, "First", details="Tier", price=7777, rarity=10)],
                                          "skill_pools": [_skill(7, 42, 3, 10)],
                                          "slot_pools": [_slot(3, [10, 30, 40, 20])]}},
            {"type": "amulet", "content_key": "kit:second", "native": {"tiers": [_tier(16, "Second")],
                                                                       "skill_pools": [_skill(0, 1, -2, 5)]}},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                self.assertEqual(data["registered"], {"amulets": {
                    "tiers": [
                        {"id": 15, "name": "First", "details": "Tier", "price": 7777, "rarity": 10},
                        {"id": 16, "name": "Second", "details": "Second", "price": 0, "rarity": 1},
                    ],
                    "skill_pools": [
                        {"pool": 7, "skill_type": 42, "min_value": 3, "max_value": 10},
                        {"pool": 0, "skill_type": 1, "min_value": -2, "max_value": 5},
                    ],
                    "slot_pools": [{"pool": 3, "probs": [10, 30, 40, 20]}],
                }})
                self.assertEqual(data["claims"], [])
                self.assertEqual(data["allocs"], [])


if __name__ == "__main__":
    unittest.main()
