"""Tests for metadata-only and native-row quest/map/monster/recipe builders.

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
    BUILDER_TYPES,
    METADATA_TYPES,
    ContentError,
    create_content_mod,
    declaration,
)
from rmtool.relink import RelinkRepo  # noqa: E402

# Mock Relink host harness executed by real Lua/LuaJIT.  Loads the generated
# mod's own lib/ (upstream mhgu.lua/registry.lua/content.lua), runs main.lua and
# prints the native registration batch (if any), content_meta writes and ID
# claims for Python assertions.
_LUA_HARNESS = r'''-- Minimal mock Relink host harness for generated metadata/native content mods.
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
        error("metadata/native content mod must not write data files: " .. tostring(name))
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


def _recipe_kit_entries() -> list[dict]:
    return [
        {"type": "item", "id": 5301, "name": "Workshop Seal"},
        {"type": "weapon", "id": 31001, "name": "Workshop Edge", "weapon_kind": "gs",
         "attack": [82, 92], "kire_type": 1, "price": 200, "rarity": 2},
        {"type": "weapon", "id": 31002, "name": "Workshop Branch", "weapon_kind": "gs",
         "attack": 110, "kire_type": 1, "price": 350, "rarity": 3},
        {"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31001",
                                      "materials": [{"item": "kit:item/5301", "qty": 2}, {"item": 100, "qty": 1}]}},
        {"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/31001"}},
        {"type": "recipe", "native": {"kind": "upgrade", "target": "kit:weapon/31001", "level": 1,
                                      "materials": [{"item": 101, "qty": 2}]}},
        {"type": "recipe", "native": {"kind": "derive", "target": "kit:weapon/31001", "level": 2,
                                      "to": "kit:weapon/31002", "materials": [{"item": 102, "qty": 1}]}},
        {"type": "recipe", "name": "Seal metadata recipe", "kind": "forge", "target": "kit:item/5301",
         "materials": [{"item": "kit:item/5301", "qty": 1}], "price": 12},
    ]


class MetadataAndNativeBuilderTest(unittest.TestCase):
    """Portable tests against a fake Relink checkout."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-content-meta-", dir=str(TMP_ROOT))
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

    def assert_content_error(self, needle: str, mod_id: str = "bad-meta", **kwargs) -> str:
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

    # ------------------------------------------------------------------ metadata-only

    def test_metadata_only_quest_map_monster_recipe(self) -> None:
        rc = self.build(
            "meta-quest", ctype="quest", name="Ridge Trial", description="A metadata quest.",
            content_key="meta-quest:ridge_trial",
            metadata={"content_id": 0x7001, "category": "hub", "slot": "main", "rank": 3, "level": 5},
        )
        self.assertEqual(rc, 0)
        self.assertIn("quest metadata-only content mod", self.last_stdout)
        main = self.main_lua("meta-quest")
        expected = (
            'mhgu.quest("meta-quest:ridge_trial", {\n'
            '    name = "Ridge Trial",\n'
            '    description = "A metadata quest.",\n'
            "    content_id = 28673,\n"
            "    level = 5,\n"
            "    rank = 3,\n"
            '    category = "hub",\n'
            '    slot = "main",\n'
            "})"
        )
        self.assertIn(expected, main)
        self.assertNotIn("native =", main)
        readme = self.readme("meta-quest")
        for needle in (
            "mode: metadata-only (no native game row)",
            "Catalog `content_id`: `0x7001`",
            "**Metadata-only** declaration",
            "does **not** register a native game row",
            "Catalog IDs (`content_id` 0x100..0xffff, auto-allocated 0x7000..0xffff when omitted)",
        ):
            self.assertIn(needle, readme)

        # map / monster metadata; names are optional and content_id may be omitted.
        rc = self.build("meta-map", ctype="map", name="Ridge", metadata={"category": "hub", "size": "large", "count": 2})
        self.assertEqual(rc, 0)
        self.assertIn('mhgu.map("meta-map:map", {', self.main_lua("meta-map"))
        self.assertIn('    count = 2,\n    category = "hub",\n    size = "large",', self.main_lua("meta-map"))
        self.assertIn("Catalog `content_id`: auto-allocated at `mhgu.finalize()` from `0x7000..0xffff`", self.readme("meta-map"))

        rc = self.build("meta-monster", ctype="monster", metadata={"base_id": 0x0B39, "grade": 4})
        self.assertEqual(rc, 0)
        self.assertIn('mhgu.monster("meta-monster:monster", {', self.main_lua("meta-monster"))
        self.assertIn("base_id = 2873,\n    grade = 4,", self.main_lua("meta-monster"))
        self.assertIn("Native monster rows are not generated by the builder", self.readme("meta-monster"))

        rc = self.build(
            "meta-recipe", ctype="recipe", name="Seal Recipe",
            metadata={"content_id": 0x7010, "kind": "forge", "target": "other:item/x",
                      "item": 5301, "price": 99, "materials": [{"item": 5301, "qty": 2}, {"item": "other:item/y"}]},
        )
        self.assertEqual(rc, 0)
        self.assertIn("recipe metadata-only content mod", self.last_stdout)
        main = self.main_lua("meta-recipe")
        for fragment in (
            'mhgu.recipe("meta-recipe:recipe", {',
            '    name = "Seal Recipe",\n',
            "    content_id = 28688,\n",
            '    kind = "forge",\n',
            '    target = "other:item/x",\n',
            "    item = 5301,\n",
            "    price = 99,\n",
            '    materials = { { item = 5301, qty = 2 }, { item = "other:item/y", qty = 1 } },\n',
        ):
            self.assertIn(fragment, main)
        readme = self.readme("meta-recipe")
        for needle in (
            "Recipe metadata: kind `forge`; target `other:item/x`; item `5301`; price `99`",
            "`kind` is required and must be `shop`, `forge`, `upgrade` or `derive`",
        ):
            self.assertIn(needle, readme)

    def test_metadata_name_optional_and_no_name_lua(self) -> None:
        rc = self.build("anon-monster", ctype="monster", metadata={"content_id": 0x7005})
        self.assertEqual(rc, 0)
        main = self.main_lua("anon-monster")
        self.assertIn('mhgu.monster("anon-monster:monster", {\n    content_id = 28677,\n})', main)
        self.assertNotIn("name =", main)
        self.assertIn("Name: not set (content_meta falls back to the content key)", self.readme("anon-monster"))

    def test_metadata_validation_errors(self) -> None:
        cases = [
            ("content-id out of range", dict(ctype="quest", name="X", metadata={"content_id": 0xFF})),
            ("content-id out of range", dict(ctype="quest", name="X", metadata={"content_id": 0x10000})),
            ("base-id out of range", dict(ctype="monster", name="X", metadata={"base_id": 65536})),
            ("rarity out of range 0..10", dict(ctype="monster", name="X", metadata={"rarity": 11})),
            ("slots out of range 0..3", dict(ctype="map", name="X", metadata={"slots": 4})),
            ("count out of range 1..9999", dict(ctype="map", name="X", metadata={"count": 0})),
            ("stack out of range 1..9999", dict(ctype="quest", name="X", metadata={"stack": 10000})),
            ("defense out of range 0..9999", dict(ctype="quest", name="X", metadata={"defense": 10000})),
            ("unknown field(s): banana", dict(ctype="quest", name="X", metadata={"banana": 1})),
            ("metadata category must be a non-empty string", dict(ctype="quest", name="X", metadata={"category": 5})),
            ("metadata category must be a non-empty string", dict(ctype="quest", name="X", metadata={"category": ""})),
            ("quest metadata fields: unknown field(s): target", dict(ctype="quest", name="X", metadata={"target": "a:b"})),
            ("metadata recipe requires a 'kind' field", dict(ctype="recipe", name="X", metadata={"target": "a:b"})),
            ("recipe.kind must be one of", dict(ctype="recipe", name="X", metadata={"kind": "trade"})),
            ("recipe.target must be a namespaced content key", dict(ctype="recipe", name="X", metadata={"kind": "forge", "target": "not-a-key"})),
            ("recipe.item numeric item ID out of range", dict(ctype="recipe", name="X", metadata={"kind": "forge", "item": 0})),
            ("materials[1] must be a table/object", dict(ctype="recipe", name="X", metadata={"kind": "forge", "materials": ["bad"]})),
            ("materials[1].item is required", dict(ctype="recipe", name="X", metadata={"kind": "forge", "materials": [{"qty": 1}]})),
            ("materials[1].qty out of range 1..9999", dict(ctype="recipe", name="X", metadata={"kind": "forge", "materials": [{"item": 100, "qty": 0}]})),
            ("recipe.target 'bad-meta:item/missing' is not registered in this mod", dict(
                ctype="recipe", name="X", metadata={"kind": "forge", "target": "bad-meta:item/missing"})),
            ("recipe.materials[1].item 'bad-meta:item/missing' is not registered in this mod", dict(
                ctype="recipe", name="X", metadata={"kind": "forge", "materials": [{"item": "bad-meta:item/missing"}]})),
        ]
        for needle, kwargs in cases:
            with self.subTest(needle=needle, kwargs=kwargs):
                self.assert_content_error(needle, **kwargs)

    # ------------------------------------------------------------------ native map / quest (`content new`)

    def test_native_map_build_lua_readme_and_cli(self) -> None:
        rc = self.build(
            "native-map", ctype="map", name="Ridge", content_key="native-map:ridge",
            metadata={"content_id": 0x7002, "category": "hub"},
            native={"id": 71, "areas": 2, "names": ["リッジ", "Ridge", "Crête", "Cresta", "Grat", "Cresta", "능선", "山脊", "山脊"]},
        )
        self.assertEqual(rc, 0)
        self.assertIn("map native-row content mod", self.last_stdout)
        self.assertIn("native id=71", self.last_stdout)
        main = self.main_lua("native-map")
        for fragment in (
            'mhgu.map("native-map:ridge", {',
            '    name = "Ridge",\n',
            "    content_id = 28674,\n",
            '    category = "hub",\n',
            '    native = { id = 71, areas = 2, names = { "リッジ", "Ridge", "Crête", "Cresta", "Grat", "Cresta", "능선", "山脊", "山脊" } },\n',
        ):
            self.assertIn(fragment, main)
        readme = self.readme("native-map")
        for needle in (
            "mode: native row (`map` ID `71`)",
            "Native row fields: `71` (`id`), `2` (`areas`)",
            "Native map row: emits `mhgu.map(..., { native = { id, areas[, names] } })`",
            "all 9 language slots",
            "Offline-replay verification only",
        ):
            self.assertIn(needle, readme)

        # CLI flags: --native --id/--areas/--map-names for map.
        dest = self.tmp / "cli-mods"
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", "content", "new", "cli-map", "--type", "map", "--native",
             "--id", "72", "--areas", "3", "--name", "CLI Ridge", "--content-id", "0x7003",
             "--map-names", '["a","b","c","d","e","f","g","h","i"]', "--dest", str(dest), "--relink", str(self.relink_root)],
            cwd=REPO, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("map native-row content mod", proc.stdout)
        cli_main = (dest / "cli-map" / "main.lua").read_text(encoding="utf-8")
        self.assertIn("native = { id = 72, areas = 3, names = {", cli_main)

    def test_native_map_validation_errors(self) -> None:
        cases = [
            ("a native map row requires a non-empty name", "native-map-bad", dict(ctype="map", native={"id": 71, "areas": 2})),
            ("map.native: missing required field(s): id", "native-map-bad", dict(ctype="map", name="X", native={"areas": 2})),
            ("map.native: missing required field(s): areas", "native-map-bad", dict(ctype="map", name="X", native={"id": 71})),
            ("map.native.id out of range 28..99", "native-map-bad", dict(ctype="map", name="X", native={"id": 27, "areas": 2})),
            ("map.native.areas out of range 1..13", "native-map-bad", dict(ctype="map", name="X", native={"id": 71, "areas": 14})),
            ("map.native: unknown field(s): banana", "native-map-bad", dict(ctype="map", name="X", native={"id": 71, "areas": 2, "banana": 1})),
            ("map.native.names must have exactly 9 entries", "native-map-bad", dict(ctype="map", name="X", native={"id": 71, "areas": 2, "names": ["a", "b"]})),
            ("map.native.names[2] must be a non-empty string", "native-map-bad", dict(ctype="map", name="X", native={"id": 71, "areas": 2, "names": ["a", "", *([""] * 7)]})),
            ("map.native: missing required field(s): id", "native-map-bad", dict(ctype="map", name="X", native={"areas": 2})),
            ("map.native: missing required field(s): areas", "native-map-bad", dict(ctype="map", name="X", native={"id": 71})),
        ]
        for needle, mod_id, kwargs in cases:
            with self.subTest(needle=needle):
                self.assert_content_error(needle, mod_id=mod_id, **kwargs)

    def test_native_quest_build_lua_readme_and_cli(self) -> None:
        rc = self.build(
            "native-quest", ctype="quest", name="Ridge Hunt", content_key="native-quest:ridge_hunt",
            metadata={"content_id": 0x7004},
            native={"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0],
                    "required_species": 0x0B39, "required_map": 71, "unlock": {"kind": "always"}},
        )
        self.assertEqual(rc, 0)
        self.assertIn("quest native-row content mod", self.last_stdout)
        self.assertIn("native id=11000021", self.last_stdout)
        main = self.main_lua("native-quest")
        for fragment in (
            'mhgu.quest("native-quest:ridge_hunt", {',
            '    name = "Ridge Hunt",\n',
            "    content_id = 28676,\n",
            "    native = { quest_id = 11000021, category = \"hub\", star = 3, group = { 0, 0, 0 }, unlock = { kind = \"always\" }, required_species = 2873, required_map = 71 },\n",
        ):
            self.assertIn(fragment, main)
        readme = self.readme("native-quest")
        for needle in (
            "mode: native row (`quest` ID `11000021`)",
            "Native row fields: `11000021` (`quest_id`), `hub` (`category`), `3` (`star`)",
            "Native quest row: emits `mhgu.quest(..., { native = { quest_id, category, star, group, unlock?, ... } })`",
            "The builder mirrors the GU backend `JsonQuest` / `prepare` rules",
            "intro` cutscenes and `icons` are not emitted",
        ):
            self.assertIn(needle, readme)

        dest = self.tmp / "cli-mods"
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", "content", "new", "cli-quest", "--type", "quest", "--native",
             "--name", "CLI Quest", "--quest-id", "0x0a7d8c15", "--category", "village", "--star", "5",
             "--group", "1,2,3", "--required-species", "0x0b39,0x0b3a", "--required-map", "72",
             "--unlock", "mirror:11000001", "--prowler", "--player-start-area", "2",
             "--dest", str(dest), "--relink", str(self.relink_root)],
            cwd=REPO, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        cli_main = (dest / "cli-quest" / "main.lua").read_text(encoding="utf-8")
        self.assertIn("quest_id = 176000021", cli_main)
        self.assertIn('category = "village", star = 5, group = { 1, 2, 3 }, prowler = true', cli_main)
        self.assertIn('unlock = { kind = "mirror", quest_id = 11000001 }', cli_main)
        self.assertIn("required_species = { 2873, 2874 }, required_map = 72, player_start_area = 2", cli_main)

    def test_native_quest_validation_errors(self) -> None:
        base = {"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0]}
        cases = [
            ("quest.native: missing required field(s): quest_id", {"category": "hub", "star": 3, "group": [0, 0, 0]}),
            ("quest.native.quest_id out of range 10000000..4294967295", {**base, "quest_id": 9_999_999}),
            ("quest.native.category must be one of", {**base, "category": "event"}),
            ("quest.native.star 0 is not valid for category 'hub'", {**base, "star": 0}),
            ("quest.native.star 8 is not valid for category 'hub'", {**base, "star": 8}),
            ("quest.native.star 5 is not valid for category 'arena'", {**base, "category": "arena", "star": 5}),
            ("quest.native.group must be an array of 3 bytes", {**base, "group": [0, 0]}),
            ("quest.native.group[1] out of range 0..255", {**base, "group": [0, 256, 0]}),
            ("quest.native.unlock.kind must be one of", {**base, "unlock": {"kind": "never"}}),
            ("unlock.kind='mirror' requires quest_id", {**base, "unlock": {"kind": "mirror"}}),
            ("must differ from quest.native.quest_id", {**base, "unlock": {"kind": "mirror", "quest_id": 11000021}}),
            ("unlock.quest_id is only valid with kind='mirror'", {**base, "unlock": {"kind": "always", "quest_id": 5}}),
            ("required_species array cannot contain 0", {**base, "required_species": [2873, 0]}),
            ("quest.native.required_map out of range 28..99", {**base, "required_map": 27}),
            ("quest.native.player_start_area out of range 0..12", {**base, "player_start_area": 13}),
            ("quest.native: unknown field(s): banana", {**base, "banana": 1}),
        ]
        for needle, native in cases:
            with self.subTest(needle=needle):
                self.assert_content_error(needle, mod_id="native-quest-bad", ctype="quest", name="X", native=native)

    def test_new_types_reject_legacy_id_and_native_recipe_in_content_new(self) -> None:
        self.assert_content_error(
            "--id is not a native row ID for quest", mod_id="bad-id", ctype="quest", native_id=12, name="X")
        self.assert_content_error(
            "native recipes need a native weapon", mod_id="bad-recipe", ctype="recipe",
            native={"kind": "forge", "target": "bad-recipe:weapon/1", "materials": [{"item": 100}]})
        self.assert_content_error(
            "metadata/native fields are only supported for", mod_id="bad-native", ctype="item", native_id=5301, name="X", native={"a": 1})
        # CLI-only error paths: native recipe and native monster.
        for args, needle in (
            (["--type", "recipe", "--native", "--name", "X"], "native recipes need a native weapon"),
            (["--type", "monster", "--native", "--name", "X"], "native monster rows are not supported"),
            (["--type", "map", "--areas", "2", "--name", "X"], "--areas requires --native"),
            (["--type", "map", "--native", "--name", "X"], "--id is required for a native map row"),
            (["--type", "map", "--native", "--id", "71", "--name", "X"], "--areas is required for a native map row"),
            (["--type", "quest", "--native", "--name", "X", "--quest-id", "11000021"], "--category is required"),
            (["--type", "quest", "--native", "--id", "1", "--name", "X"], "--id is not used for quest rows"),
        ):
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "rmtool", "content", "new", "cli-bad", *args,
                 "--dest", str(self.tmp / "cli-bad"), "--relink", str(self.relink_root)],
                cwd=REPO, capture_output=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2, args)
            self.assertIn(needle, proc.stderr)

    # ------------------------------------------------------------------ batch: native recipes + keys + cross refs

    def test_batch_native_recipe_kit_build_and_report(self) -> None:
        spec = _sandbox_spec(self.tmp, "kit.json", _recipe_kit_entries(), mod_name="Recipe Kit")
        metadata, entries = batch.read_spec(spec)
        self.assertEqual(metadata["mod_id"], "kit")
        self.assertEqual([e.key for e in entries], [
            "kit:item/5301", "kit:weapon/31001", "kit:weapon/31002",
            "kit:recipe/1", "kit:recipe/2", "kit:recipe/3", "kit:recipe/4", "kit:recipe/5",
        ])
        self.assertEqual([e.mode for e in entries], [None, None, None, "native", "native", "native", "native", "metadata"])
        self.assertEqual(entries[3].recipe.kind, "forge")
        self.assertEqual(entries[3].recipe.materials, (("kit:item/5301", 2), (100, 1)))
        self.assertEqual(entries[5].recipe.level, 1)
        self.assertEqual(entries[6].recipe.to, "kit:weapon/31002")
        report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["entries"][3], {"type": "recipe", "id": None, "content_key": "kit:recipe/1", "mode": "native"})
        self.assertEqual(report["entries"][7], {"type": "recipe", "id": None, "content_key": "kit:recipe/5", "mode": "metadata"})
        main = (self.tmp / "out" / "kit" / "main.lua").read_text(encoding="utf-8")
        for fragment in (
            "    native = true,\n    kind = \"forge\",\n    target = \"kit:weapon/31001\",\n"
            "    materials = { { item = \"kit:item/5301\", qty = 2 }, { item = 100, qty = 1 } },\n",
            "    native = true,\n    kind = \"shop\",\n    target = \"kit:weapon/31001\",\n",
            "    native = true,\n    kind = \"upgrade\",\n    target = \"kit:weapon/31001\",\n"
            "    materials = { { item = 101, qty = 2 } },\n    level = 1,\n",
            "    native = true,\n    kind = \"derive\",\n    target = \"kit:weapon/31001\",\n"
            "    materials = { { item = 102, qty = 1 } },\n    level = 2,\n    to = \"kit:weapon/31002\",\n",
            "    kind = \"forge\",\n    target = \"kit:item/5301\",\n"
            "    price = 12,\n    materials = { { item = \"kit:item/5301\", qty = 1 } },\n",
        ):
            self.assertIn(fragment, main)
        readme = (self.tmp / "out" / "kit" / "README.md").read_text(encoding="utf-8")
        for needle in (
            "- recipe `kit:recipe/1` (native recipe `forge`)",
            "- recipe `kit:recipe/5` (metadata-only; no native row)",
            "- weapon `kit:weapon/31001` (native ID `31001`)",
        ):
            self.assertIn(needle, readme)

    def test_batch_native_recipe_cross_reference_errors(self) -> None:
        base = [{"type": "item", "id": 5301, "name": "Seal"},
                {"type": "weapon", "id": 31001, "name": "Edge", "weapon_kind": "gs", "attack": [82, 92]}]
        cases = [
            ("recipe.native: missing required field(s): target", [*base, {"type": "recipe", "native": {"kind": "shop"}}]),
            ("must reference an entry in this mod", base + [{"type": "recipe", "native": {"kind": "shop", "target": "other:weapon/1"}}]),
            ("is not registered in this mod", base + [{"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/999"}}]),
            ("must be a weapon, but that entry is type 'item'", base + [{"type": "recipe", "native": {"kind": "shop", "target": "kit:item/5301"}}]),
            ("recipe.materials[1].item 'kit:weapon/31001' must be an item", base + [{"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31001", "materials": [{"item": "kit:weapon/31001"}]}}]),
            ("is not registered in this mod", base + [{"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31001", "materials": [{"item": "kit:item/999"}]}}]),
            ("numeric item ID out of range", base + [{"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31001", "materials": [{"item": 0}]}}]),
            ("kind='forge' requires non-empty materials", base + [{"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31001"}}]),
            ("kind='shop' cannot declare materials", base + [{"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/31001", "materials": [{"item": 100}]}}]),
            ("kind='upgrade' requires level", base + [{"type": "recipe", "native": {"kind": "upgrade", "target": "kit:weapon/31001", "materials": [{"item": 100}]}}]),
            ("upgrade level 2 out of range 1..1", base + [{"type": "recipe", "native": {"kind": "upgrade", "target": "kit:weapon/31001", "level": 2, "materials": [{"item": 100}]}}]),
            ("kind='derive' requires to", base + [{"type": "recipe", "native": {"kind": "derive", "target": "kit:weapon/31001", "level": 1, "materials": [{"item": 100}]}}]),
            ("derive level 3 out of range 1..2", base + [{"type": "recipe", "native": {"kind": "derive", "target": "kit:weapon/31001", "level": 3, "to": "kit:weapon/31001", "materials": [{"item": 100}]}}]),
            ("recipe.to 'other:weapon/1' must reference an entry in this mod", base + [{"type": "recipe", "native": {"kind": "derive", "target": "kit:weapon/31001", "level": 1, "to": "other:weapon/1", "materials": [{"item": 100}]}}]),
            ("duplicate native shop recipe", base + [
                {"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/31001"}},
                {"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/31001"}}]),
            ("duplicate native forge recipe", base + [
                {"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31001", "materials": [{"item": 100}]}},
                {"type": "recipe", "native": {"kind": "forge", "target": "kit:weapon/31001", "materials": [{"item": 101}]}}]),
            ("duplicate native upgrade level 1 recipe", base + [
                {"type": "recipe", "native": {"kind": "upgrade", "target": "kit:weapon/31001", "level": 1, "materials": [{"item": 100}]}},
                {"type": "recipe", "native": {"kind": "upgrade", "target": "kit:weapon/31001", "level": 1, "materials": [{"item": 101}]}}]),
            ("native recipe fields belong inside native", base + [{"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/31001"}, "kind": "shop"}]),
            # metadata recipe same-namespace references
            ("recipe.target 'kit:item/999' is not registered in this mod", base + [{"type": "recipe", "name": "R", "kind": "shop", "target": "kit:item/999"}]),
            ("recipe.target 'kit:recipe/2' must be a weapon/armor/item", base + [
                {"type": "recipe", "name": "R", "kind": "shop", "target": "kit:recipe/2"},
                {"type": "recipe", "name": "R2", "kind": "shop"},
            ]),
            ("recipe.materials[1].item 'kit:weapon/31001' must be an item", base + [{"type": "recipe", "name": "R", "kind": "forge", "materials": [{"item": "kit:weapon/31001"}]}]),
        ]
        for needle, entries in cases:
            with self.subTest(needle=needle):
                self.read_spec_error(entries, needle)

    def test_batch_new_type_keys_duplicates_and_metadata_recipe_refs(self) -> None:
        spec = _sandbox_spec(self.tmp, "keys.json", [
            {"type": "quest", "name": "Q1"},
            {"type": "map", "name": "M1", "native": {"id": 71, "areas": 2}},
            {"type": "quest", "name": "Q2", "native": {"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0]}},
            {"type": "monster", "name": "Mon"},
            {"type": "recipe", "name": "R", "kind": "shop", "target": "other:item/x"},
            {"type": "item", "id": 5301, "name": "Seal"},
            {"type": "recipe", "name": "R (same mod item)", "kind": "forge", "materials": [{"item": "kit:item/5301", "qty": 2}]},
        ])
        _, entries = batch.read_spec(spec)
        self.assertEqual([(e.ctype, e.key, e.mode) for e in entries], [
            ("quest", "kit:quest/1", "metadata"),
            ("map", "kit:map/1", "native"),
            ("quest", "kit:quest/2", "native"),
            ("monster", "kit:monster/1", "metadata"),
            ("recipe", "kit:recipe/1", "metadata"),
            ("item", "kit:item/5301", None),
            ("recipe", "kit:recipe/2", "metadata"),
        ])
        self.read_spec_error([{"type": "quest", "id": 1, "name": "X"}], "have no native integer id field")
        self.read_spec_error([{"type": "map", "name": "M", "native": {"id": 71, "areas": 2}},
                              {"type": "map", "name": "M2", "native": {"id": 71, "areas": 3}}],
                             "duplicate native map id 71")
        self.read_spec_error([{"type": "quest", "name": "Q", "native": {"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0]}},
                              {"type": "quest", "name": "Q2", "native": {"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0]}}],
                             "duplicate native quest_id 11000021")
        self.read_spec_error([{"type": "quest", "name": "Q", "content_key": "kit:dup"},
                              {"type": "quest", "name": "Q2", "content_key": "kit:dup"}],
                             "duplicate content_key 'kit:dup'")
        self.read_spec_error([{"type": "monster", "name": "M", "native": {"id": 1}}], "native monster rows are not supported")
        self.read_spec_error([{"type": "map", "name": "M", "native": True}], "native must be an object")
        self.read_spec_error([{"type": "map", "name": "M", "native": {"id": 71, "areas": 2}, "areas": 2}], "unknown field(s): areas")
        self.read_spec_error([{"type": "quest", "name": "Q", "native": {"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0]}, "star": 3}], "unknown field(s): star")
        self.read_spec_error([{"type": "quest", "name": "Q", "native": {"quest_id": "11000021", "category": "hub", "star": 3, "group": [0, 0, 0]}}], "quest_id must be an integer")
        self.read_spec_error([{"type": "recipe", "native": {"kind": "shop", "target": "kit:weapon/1"}}, {"type": "weapon", "id": 31001, "name": "W", "weapon_kind": "gs", "attack": 82}], "is not registered in this mod")

    def test_batch_help_documents_new_types(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", "content", "batch", "--help"],
            cwd=REPO, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = " ".join(proc.stdout.split())
        for needle in (
            "Entry types: item, armor, weapon, style",
            "(item/armor/weapon/style)",
            "Additional entry types: quest, map, monster, recipe",
            "metadata-only unless a native row is given",
            "Monster native rows are not supported",
            "Metadata fields: content_id",
            "metadata recipe requires kind",
            "Custom styles add custom (true)",
            "controller (stock|swap_x_a|registered)",
        ):
            self.assertIn(needle, text, proc.stdout)


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealMetadataCheckTest(unittest.TestCase):
    """Run the real upstream ``rmod_check.py`` on generated metadata/native mods."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-meta-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def check_dir(self, mod_dir: Path) -> None:
        check = self.relink.run_tool("check", [str(mod_dir)], capture=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("0 error(s), 0 warning(s)", check.stdout)

    def test_real_rmod_check_accepts_metadata_and_native_mods(self) -> None:
        cases = [
            ("real-meta-quest", dict(ctype="quest", name="Real Meta Quest", content_key="real-meta-quest:q",
                                     metadata={"content_id": 0x7001, "category": "hub", "slot": "main", "rank": 3})),
            ("real-meta-map", dict(ctype="map", name="Real Meta Map", metadata={"content_id": 0x7002, "category": "hub"})),
            ("real-meta-monster", dict(ctype="monster", name="Real Meta Monster", metadata={"base_id": 0x0B39})),
            ("real-meta-recipe", dict(ctype="recipe", name="Real Meta Recipe",
                                      metadata={"kind": "forge", "target": "other:item/x", "item": 5301, "price": 10,
                                                "materials": [{"item": 5301, "qty": 2}]})),
            ("real-native-map", dict(ctype="map", name="Real Ridge",
                                     metadata={"content_id": 0x7003},
                                     native={"id": 71, "areas": 2, "names": ["a", "b", "c", "d", "e", "f", "g", "h", "i"]})),
            ("real-native-quest", dict(ctype="quest", name="Real Ridge Hunt",
                                       metadata={"content_id": 0x7004},
                                       native={"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0],
                                               "required_species": 0x0B39, "required_map": 71, "unlock": {"kind": "always"}})),
        ]
        for mod_id, kwargs in cases:
            with self.subTest(mod_id=mod_id):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = create_content_mod(self.relink, mod_id, dest=str(self.tmp), **kwargs)
                self.assertEqual(rc, 0, mod_id)
                self.check_dir(self.tmp / mod_id)

    def test_real_rmod_check_accepts_recipe_kit_batch(self) -> None:
        spec = _sandbox_spec(self.tmp, "kit.json", _recipe_kit_entries())
        report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.check_dir(self.tmp / "out" / "kit")


@unittest.skipUnless(
    _REAL_RELINK is not None and _LUA_BINS,
    "real MHGUXX-Relink checkout and lua/luajit binary required (set MHGUXX_RELINK; install lua or luajit)",
)
class RealMetadataLuaTest(unittest.TestCase):
    """Execute generated metadata/native mods against real ``lib/mhgu.lua`` with a mock host."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-meta-lua-", dir=str(TMP_ROOT))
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
            elif line.startswith("META") and "=" in line:
                _key, payload = line.split("=", 1)
                kind, mid, meta_json = payload.split("|", 2)
                out["metas"][kind] = (int(mid), json.loads(meta_json))  # type: ignore[index]
        return out

    def test_real_lua_metadata_only_batch(self) -> None:
        spec = _sandbox_spec(self.tmp, "meta.json", [
            {"type": "quest", "name": "Ridge Trial", "content_id": 0x7001, "category": "hub", "slot": "main", "rank": 3,
             "description": "Meta only"},
            {"type": "monster", "content_id": 0x7002, "base_id": 0x0B39, "grade": 4},
            {"type": "recipe", "name": "Seal Recipe", "kind": "forge", "target": "other:item/x", "item": 5301,
             "price": 99, "materials": [{"item": 5301, "qty": 2}, {"item": "other:item/y"}]},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            content_mod = batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        self.assertEqual(content_mod.name, "kit")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                self.assertIsNone(data["registered"])
                self.assertEqual(data["claims"], ["quest:28673", "monster:28674"])
                self.assertEqual(data["allocs"], ["recipe:28672"])
                metas = data["metas"]
                self.assertEqual(metas["quest"][0], 0x7001)
                self.assertEqual(metas["quest"][1], {
                    "id": "kit:quest/1", "name": "Ridge Trial", "kind": "quest", "content_id": 28673,
                    "rank": 3, "slot": "main", "category": "hub",
                })
                self.assertEqual(metas["monster"][1], {
                    "id": "kit:monster/1", "name": "kit:monster/1", "kind": "monster", "content_id": 28674,
                    "base_id": 2873, "grade": 4,
                })
                self.assertEqual(metas["recipe"][1], {
                    "id": "kit:recipe/1", "name": "Seal Recipe", "kind": "recipe", "content_id": 28672,
                    "recipe_kind": "forge", "item": 5301, "target": "other:item/x", "price": 99,
                    "materials": [{"item": 5301, "qty": 2}, {"item": "other:item/y", "qty": 1}], "kind": "forge",
                })

    def test_real_lua_native_map_and_quest(self) -> None:
        spec = _sandbox_spec(self.tmp, "native.json", [
            {"type": "map", "name": "Ridge", "content_id": 0x7002,
             "native": {"id": 71, "areas": 2, "names": ["a", "b", "c", "d", "e", "f", "g", "h", "i"]}},
            {"type": "quest", "name": "Ridge Hunt", "content_id": 0x7003,
             "native": {"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0],
                        "required_species": 0x0B39, "required_map": 71, "unlock": {"kind": "always"}}},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                self.assertEqual(data["registered"], {
                    "maps": [{"id": 71, "areas": 2, "name": "Ridge", "names": ["a", "b", "c", "d", "e", "f", "g", "h", "i"]}],
                    "quests": [{"quest_id": 11000021, "category": "hub", "star": 3, "group": [0, 0, 0],
                                "unlock": {"kind": "always"}, "required_species": 2873, "required_map": 71}],
                })
                self.assertEqual(data["claims"], ["map:28674", "quest:28675"])

    def test_real_lua_native_recipe_kit(self) -> None:
        spec = _sandbox_spec(self.tmp, "kit.json", _recipe_kit_entries())
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                batch_json = data["registered"]
                assert isinstance(batch_json, dict)
                self.assertEqual(batch_json["items"], [{
                    "id": 5301, "name": "Workshop Seal", "description": "Workshop Seal", "rarity": 1,
                    "icon_type": 20, "sell_price": 1, "max_carry": 10,
                }])
                self.assertEqual(len(batch_json["weapons"]), 1)
                weapon = batch_json["weapons"][0]
                self.assertEqual(weapon["weapon"], 0)
                produced = weapon["equipments"][0]
                self.assertEqual((produced["id"], produced["name"], produced["price"], produced["rarity"]), (31001, "Workshop Edge", 200, 2))
                self.assertEqual(produced["forge_recipe"], {"materials": [[5301, 2], [100, 1]]})
                self.assertIs(produced["shop"], True)
                self.assertEqual(produced["levels"][0], {"attack": 82, "sharpness_type": 1, "upgrade_recipe": {"materials": [[101, 2]]}})
                self.assertEqual(produced["levels"][1], {"attack": 92, "sharpness_type": 1})
                self.assertEqual(produced["derivations"], [{"level": 2, "target": 31002, "recipe": {"materials": [[102, 1]]}}])
                self.assertEqual(produced["details"], "Workshop Edge")
                # Metadata-only recipe is exported but not attached to any native row.
                self.assertEqual(data["metas"]["recipe"][1]["recipe_kind"], "forge")
                self.assertEqual(data["metas"]["recipe"][1]["target"], "kit:item/5301")


if __name__ == "__main__":
    unittest.main()
