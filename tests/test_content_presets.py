"""Tests for RM content presets (``effect_presets``/``trait_presets``) and armor bindings.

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
    BUILTIN_EFFECT_TEMPLATES,
    BUILTIN_TRAIT_TEMPLATES,
    PRESET_TYPES,
    ContentError,
    create_content_mod,
    declaration,
)
from rmtool.relink import RelinkRepo  # noqa: E402

_LUA_HARNESS = r'''-- Minimal mock Relink host harness for generated preset/armor content mods.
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
        error("preset/armor content mod must not write data files: " .. tostring(name))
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


def _preset_kit_entries() -> list[dict]:
    return [
        {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle", "params": {"count": 4}},
        {"type": "trait_preset", "content_key": "kit:base", "template": "mhgu:bladescale"},
        {"type": "trait_preset", "content_key": "kit:boost", "preset": "kit:base", "params": {"restore": 8}},
        {"type": "armor", "id": 1401, "name": "Helm", "part": 0, "defense": 12,
         "effects": ["kit:spark"], "traits": ["kit:boost", "mhgu:evade_reload"]},
    ]


class PresetBuilderTest(unittest.TestCase):
    """Portable tests against a fake Relink checkout."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-content-presets-", dir=str(TMP_ROOT))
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

    def assert_content_error(self, needle: str, mod_id: str = "bad-preset", **kwargs) -> str:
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

    def test_preset_builder_types_registered(self) -> None:
        self.assertEqual(PRESET_TYPES, ("effect_preset", "trait_preset"))
        for ctype in PRESET_TYPES:
            self.assertIn(ctype, BUILDER_TYPES)
        self.assertIn("mhgu:particle", BUILTIN_EFFECT_TEMPLATES)
        self.assertIn("mhgu:bladescale", BUILTIN_TRAIT_TEMPLATES)

    def test_effect_preset_declaration(self) -> None:
        entry = declaration(
            "kit", ctype="effect_preset", content_key="kit:spark",
            template="mhgu:particle", params={"count": 4, "color": [1.0, 0.5], "enabled": True},
        )
        self.assertEqual(entry.ctype, "effect_preset")
        self.assertEqual(entry.mode, "native")
        self.assertEqual(entry.key, "kit:spark")
        self.assertIsNone(entry.native_id)
        self.assertEqual(entry.native_rows, (("effect_presets", {"kit:spark": {
            "template": "mhgu:particle", "params": {"count": 4, "color": [1.0, 0.5], "enabled": True}}}),))
        self.assertIn("mhgu.native_rows({", entry.lua)
        self.assertIn('["kit:spark"] = { template = "mhgu:particle", params = { count = 4, color = { 1.0, 0.5 }, enabled = true } },', entry.lua)
        self.assertNotIn("trait_presets", entry.lua)

    def test_trait_preset_declaration_defaults(self) -> None:
        entry = declaration("kit", ctype="trait_preset", template="mhgu:bladescale")
        self.assertEqual(entry.key, "kit:trait_preset")
        self.assertEqual(entry.lua, 'mhgu.native_rows({\n    trait_presets = {\n        ["kit:trait_preset"] = { template = "mhgu:bladescale" },\n    },\n})')
        entry = declaration("kit", ctype="effect_preset", preset="other:base", params={"x": -3})
        self.assertEqual(entry.key, "kit:effect_preset")
        self.assertIn('["kit:effect_preset"] = { preset = "other:base", params = { x = -3 } },', entry.lua)

    def test_preset_build_single_mod(self) -> None:
        rc = self.build("demo-preset", ctype="trait_preset", content_key="demo:boost",
                        template="mhgu:bladescale", params={"restore": 8})
        self.assertEqual(rc, 0)
        self.assertIn(
            "created " + str(self.dest / "demo-preset")
            + " (trait_preset preset content mod; name=demo:boost, template=mhgu:bladescale)",
            self.last_stdout,
        )
        main = self.main_lua("demo-preset")
        self.assertEqual(main.count("mhgu.native_rows({"), 1)
        self.assertIn('["demo:boost"] = { template = "mhgu:bladescale", params = { restore = 8 } },', main)
        readme = self.readme("demo-preset")
        for needle in (
            "Preset name (content key): `demo:boost`; type: `trait_preset`; mode: native `trait_presets` map entry",
            "- Template provider: `mhgu:bladescale` (emitted as `template = \"mhgu:bladescale\"`",
            "- Params: `{ restore = 8 }`",
            "Presets are **not** template implementations",
            "effects `mhgu:draw_group`, `mhgu:material_anim`, `mhgu:bone_gimmick`, `mhgu:sound_bank`, `mhgu:particle`",
            "traits `mhgu:bladescale`, `mhgu:evade_reload`, `mhgu:chaotic_affinity`, `mhgu:deviant_gauge`",
            "`mhgu:enhanced_close_coating`",
            "`template` and `preset` are mutually exclusive (one is required); `params` must be a non-empty JSON object",
            "`MAX_PRESET_DEPTH = 8`",
            "Preset registration is process-wide",
            "Offline-replay verification only",
            "`[rm] register_content <id>: registered (rc=0)`",
            "Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
        ):
            self.assertIn(needle, readme)

    # ------------------------------------------------------------------ preset validation

    def test_preset_validation_errors(self) -> None:
        cases: list[tuple[str, dict]] = [
            ("cannot specify both template and preset", dict(ctype="effect_preset", template="mhgu:particle", preset="other:base")),
            ("must specify either template or preset", dict(ctype="effect_preset")),
            ("must specify either template or preset", dict(ctype="trait_preset", template=None, preset=None)),
            ("must be a non-empty preset/template name string", dict(ctype="effect_preset", template="")),
            ("must be a non-empty preset/template name string", dict(ctype="effect_preset", template=5)),
            ("must be a non-empty preset/template name string without NUL", dict(ctype="effect_preset", template="mhgu:particle\x00")),
            ("must be shorter than 128 UTF-8 bytes", dict(ctype="effect_preset", template="t" * 128)),
            ("must be shorter than 128 UTF-8 bytes", dict(ctype="trait_preset", preset="p" * 128)),
            ("unknown builtin mhgu:* template 'mhgu:nope'", dict(ctype="effect_preset", template="mhgu:nope")),
            ("builtin trait template, not a effect template", dict(ctype="effect_preset", template="mhgu:bladescale")),
            ("builtin effect template, not a trait template", dict(ctype="trait_preset", template="mhgu:particle")),
            ("uses the reserved mhgu:* namespace, which only holds builtin template names", dict(ctype="effect_preset", preset="mhgu:particle")),
            ("uses the reserved mhgu:* namespace, which only holds builtin template names", dict(ctype="trait_preset", preset="mhgu:bladescale")),
            ("params must be a JSON object/table", dict(ctype="effect_preset", template="mhgu:particle", params=[1, 2])),
            ("params must be a JSON object/table", dict(ctype="effect_preset", template="mhgu:particle", params="x")),
            ("must not be an empty object/table", dict(ctype="effect_preset", template="mhgu:particle", params={})),
            ("params.a must not be null", dict(ctype="effect_preset", template="mhgu:particle", params={"a": None})),
            ("params.a[2] must not be null", dict(ctype="effect_preset", template="mhgu:particle", params={"a": [1, None]})),
            ("params.a must not be an empty object/table", dict(ctype="effect_preset", template="mhgu:particle", params={"a": {}})),
            ("object keys must not contain NUL", dict(ctype="effect_preset", template="mhgu:particle", params={"a\x00b": 1})),
            ("params.a numeric magnitude exceeds 4294967295", dict(ctype="effect_preset", template="mhgu:particle", params={"a": 4294967296})),
            ("params.a numeric magnitude exceeds 4294967295", dict(ctype="effect_preset", template="mhgu:particle", params={"a": -4294967296})),
            ("params.a.b numeric magnitude exceeds 4294967295", dict(ctype="effect_preset", template="mhgu:particle", params={"a": {"b": 4294967296}})),
            ("uses the reserved mhgu:* namespace", dict(ctype="effect_preset", content_key="mhgu:spark", template="mhgu:particle")),
            ("entries have no display name/description", dict(ctype="effect_preset", name="Preset", template="mhgu:particle")),
            ("entries have no display name/description", dict(ctype="effect_preset", description="desc", template="mhgu:particle")),
            ("has no catalog metadata", dict(ctype="effect_preset", template="mhgu:particle", metadata={"content_id": 0x7001})),
            ("takes template/preset/params fields, not native", dict(ctype="effect_preset", template="mhgu:particle", native={"x": 1})),
            ("--id is not used for effect_preset", dict(ctype="effect_preset", template="mhgu:particle", native_id=1)),
            ("--custom/--controller/--moves/--hunter-arts/--motion-banks/--sync are only valid with --type style", dict(ctype="effect_preset", template="mhgu:particle", controller="stock")),
            ("--effects/--traits are only valid with --type armor or --type weapon", dict(ctype="effect_preset", template="mhgu:particle", effects=["kit:x"])),
            ("--template/--preset/--params are only valid with --type effect_preset or --type trait_preset", dict(ctype="item", native_id=5301, name="Seal", template="mhgu:particle")),
            ("--template/--preset/--params are only valid with --type effect_preset or --type trait_preset", dict(ctype="quest", name="Q", metadata={"kind": "forge"}, template="mhgu:particle")),
            ("--effects/--traits are not supported for item", dict(ctype="item", native_id=5301, name="Seal", effects=["kit:x"])),
        ]
        for needle, kwargs in cases:
            with self.subTest(needle=needle, kwargs=kwargs):
                self.assert_content_error(needle, **kwargs)
        # Non-ASCII identifiers count in UTF-8 bytes against the 127-byte limit.
        self.assert_content_error("must be shorter than 128 UTF-8 bytes", ctype="effect_preset", template="é" * 64)
        # Valid boundary values and external providers pass through.
        for template in ("mhgu:particle", "mhgu:draw_group", "provider:custom", "t" * 127):
            with self.subTest(template=template):
                entry = declaration("kit", ctype="effect_preset", template=template)
                self.assertIn(template, entry.lua)
        for template in ("mhgu:bladescale", "mhgu:enhanced_close_coating", "provider:custom"):
            entry = declaration("kit", ctype="trait_preset", template=template)
            self.assertIn(template, entry.lua)
        entry = declaration("kit", ctype="effect_preset", template="mhgu:particle",
                            params={"int": 4294967295, "neg": -4294967295, "float": 1.5, "empty_list": [], "list": [1, -2.5]})
        self.assertIn("empty_list = {  },", entry.lua)

    def test_params_depth_limit_matches_native_json(self) -> None:
        # batch root depth 0 -> effect_presets map 1 -> preset object 2 -> params root 3.
        # A table at depth 15 is accepted; tables at depth 16 fail native_json (assert depth < 16).
        entry = declaration("kit", ctype="effect_preset", template="mhgu:particle", params=_nested_params(13))
        self.assertIn("a = { a = {", entry.lua)
        with self.assertRaises(ContentError) as ctx:
            declaration("kit", ctype="effect_preset", template="mhgu:particle", params=_nested_params(14))
        self.assertIn("table nesting exceeds mhgu.lua native_json depth limit", str(ctx.exception))

    def test_preset_chain_validation(self) -> None:
        # 8 presets in a chain (effect kit:p1 -> ... -> kit:p8 -> template) are accepted.
        def chain(count: int) -> list[dict]:
            entries = [{"type": "effect_preset", "content_key": f"kit:p{count}", "template": "mhgu:particle"}]
            for index in range(count - 1, 0, -1):
                entries.append({"type": "effect_preset", "content_key": f"kit:p{index}", "preset": f"kit:p{index + 1}"})
            return entries

        declarations, main = self.write_batch("chain8", chain(8))
        self.assertEqual(len(declarations), 8)
        self.assertIn('["kit:p1"] = { preset = "kit:p2" },', main)
        self.assertIn("mhgu.native_rows({", main)
        self.read_spec_error(chain(9), "preset chain in effect_presets exceeds max depth 8")
        # Cycles (self and multi-node).
        self.read_spec_error([
            {"type": "effect_preset", "content_key": "kit:a", "preset": "kit:a"},
        ], "cyclic preset reference in effect_presets: kit:a -> kit:a")
        self.read_spec_error([
            {"type": "trait_preset", "content_key": "kit:a", "preset": "kit:b"},
            {"type": "trait_preset", "content_key": "kit:b", "preset": "kit:a"},
        ], "cyclic preset reference in trait_presets: kit:a -> kit:b -> kit:a")
        # Cross-store reference in the same batch is rejected (effect and trait presets resolve separately).
        self.read_spec_error([
            {"type": "effect_preset", "content_key": "kit:e", "preset": "kit:t"},
            {"type": "trait_preset", "content_key": "kit:t", "template": "mhgu:bladescale"},
        ], "effect_presets entry 'kit:e' references preset 'kit:t', which is declared in trait_presets")
        self.read_spec_error([
            {"type": "trait_preset", "content_key": "kit:t", "preset": "kit:e"},
            {"type": "effect_preset", "content_key": "kit:e", "template": "mhgu:particle"},
        ], "trait_presets entry 'kit:t' references preset 'kit:e', which is declared in effect_presets")
        # External preset references are passed through (resolved at runtime by another mod).
        declarations, main = self.write_batch("external", [
            {"type": "effect_preset", "content_key": "kit:e", "preset": "other:base", "params": {"x": 1}},
            {"type": "trait_preset", "content_key": "kit:t", "preset": "other:base"},
        ])
        self.assertEqual([e.key for e in declarations], ["kit:e", "kit:t"])
        self.assertIn('["kit:e"] = { preset = "other:base", params = { x = 1 } },', main)
        # The same preset name may exist in both stores (separate maps); each chain resolves in its own store.
        declarations, main = self.write_batch("both", [
            {"type": "effect_preset", "content_key": "kit:base", "template": "mhgu:particle"},
            {"type": "effect_preset", "content_key": "kit:top", "preset": "kit:base"},
            {"type": "trait_preset", "content_key": "kit:base", "template": "mhgu:bladescale"},
            {"type": "trait_preset", "content_key": "kit:top", "preset": "kit:base"},
        ])
        self.assertEqual([(e.ctype, e.key) for e in declarations], [
            ("effect_preset", "kit:base"), ("effect_preset", "kit:top"),
            ("trait_preset", "kit:base"), ("trait_preset", "kit:top"),
        ])
        self.assertIn("effect_presets = {", main)
        self.assertIn("trait_presets = {", main)

    # ------------------------------------------------------------------ armor bindings

    def test_armor_bindings_string_and_detailed(self) -> None:
        entry = declaration("kit", ctype="armor", native_id=1401, name="Helm",
                            effects=["kit:spark"], traits=["kit:boost", "mhgu:bladescale"])
        self.assertEqual(entry.effects, ("kit:spark",))
        self.assertEqual(entry.traits, ("kit:boost", "mhgu:bladescale"))
        self.assertIn('        effects = { "kit:spark" },', entry.lua)
        self.assertIn('        traits = { "kit:boost", "mhgu:bladescale" },', entry.lua)

        detailed = declaration(
            "kit", ctype="armor", native_id=1402, name="Mail", part=1,
            effects=[
                {"template": "mhgu:particle", "params": {"count": 3}},
                {"preset": "kit:spark"},
            ],
            traits=[
                {"template": "mhgu:bladescale", "params": {"restore": 8}},
                {"preset": "kit:boost"},
            ],
        )
        self.assertEqual(detailed.effects, (
            {"template": "mhgu:particle", "params": {"count": 3}},
            {"preset": "kit:spark"},
        ))
        self.assertIn(
            '        effects = { { template = "mhgu:particle", params = { count = 3 } }, { preset = "kit:spark" } },',
            detailed.lua,
        )
        self.assertIn(
            '        traits = { { template = "mhgu:bladescale", params = { restore = 8 } }, { preset = "kit:boost" } },',
            detailed.lua,
        )

    def test_armor_bindings_build_and_readme(self) -> None:
        rc = self.build("demo-armor", ctype="armor", native_id=1401, name="Helm",
                        effects=["demo:spark"], traits=["mhgu:bladescale"])
        self.assertEqual(rc, 0)
        main = self.main_lua("demo-armor")
        self.assertIn('        effects = { "demo:spark" },', main)
        self.assertIn('        traits = { "mhgu:bladescale" },', main)
        readme = self.readme("demo-armor")
        for needle in (
            "- Armor effect bindings (`native.effects`): `demo:spark` (bare strings are preset references;",
            "- Armor trait bindings (`native.traits`): `mhgu:bladescale` (bare strings use the Auto shorthand: trait preset first, then template name).",
            "Armor effect/trait bindings: emitted inside the native `armor` row as `effects` / `traits` arrays",
            "A bare string in `effects` is a preset reference",
            "a bare string in `traits` is the Auto shorthand",
            "a missing provider or bad params drops that",
        ):
            self.assertIn(needle, readme)

    def test_batch_presets_armor_merge(self) -> None:
        entries = _preset_kit_entries()
        spec = _sandbox_spec(self.tmp, "preset-kit.json", entries)
        _, declarations = batch.read_spec(spec)
        self.assertEqual([(e.ctype, e.key) for e in declarations], [
            ("effect_preset", "kit:spark"), ("trait_preset", "kit:base"), ("trait_preset", "kit:boost"),
            ("armor", "kit:armor/1401/0"),
        ])
        main = self.write_batch("kit", entries)[1]
        self.assertEqual(main.count("mhgu.native_rows({"), 1)
        self.assertLess(main.index('mhgu.equipment("kit:armor/1401/0"'), main.index("mhgu.native_rows({"))
        self.assertIn('        effects = { "kit:spark" },', main)
        self.assertIn('        traits = { "kit:boost", "mhgu:evade_reload" },', main)
        self.assertIn('["kit:spark"] = { template = "mhgu:particle", params = { count = 4 } },', main)
        self.assertIn('["kit:base"] = { template = "mhgu:bladescale" },', main)
        self.assertIn('["kit:boost"] = { preset = "kit:base", params = { restore = 8 } },', main)
        readme = (self.dest / "kit" / "README.md").read_text(encoding="utf-8")
        for needle in (
            "- effect_preset `kit:spark` (native `effect_presets` preset; template `mhgu:particle`; merged into one `mhgu.native_rows` call)",
            "- trait_preset `kit:base` (native `trait_presets` preset; template `mhgu:bladescale`; merged into one `mhgu.native_rows` call)",
            "- trait_preset `kit:boost` (native `trait_presets` preset; preset `kit:base`; merged into one `mhgu.native_rows` call)",
            "- armor `kit:armor/1401/0` (native ID `1401`; 1 effect binding(s), 2 trait binding(s))",
        ):
            self.assertIn(needle, readme)

    def test_batch_presets_report(self) -> None:
        spec = _sandbox_spec(self.tmp, "preset-report.json", [
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
            {"type": "armor", "id": 1401, "name": "Helm", "effects": ["kit:spark"]},
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["entries"], [
            {"type": "effect_preset", "id": None, "content_key": "kit:spark", "mode": "native"},
            {"type": "armor", "id": 1401, "content_key": "kit:armor/1401/0", "part": 0},
        ])

    def test_armor_binding_errors(self) -> None:
        cases: list[tuple[str, dict]] = [
            ("armor.effects must be an array", dict(ctype="armor", native_id=1401, name="H", effects="kit:spark")),
            ("armor.effects[1] must be a non-empty preset/template name string without NUL", dict(ctype="armor", native_id=1401, name="H", effects=[""])),
            ("armor.effects[1]: unknown field(s): kind", dict(ctype="armor", native_id=1401, name="H", effects=[{"template": "mhgu:particle", "kind": 1}])),
            ("armor.effects[1]: cannot specify both template and preset", dict(ctype="armor", native_id=1401, name="H", effects=[{"template": "mhgu:particle", "preset": "kit:x"}])),
            ("armor.effects[1]: must specify either template or preset", dict(ctype="armor", native_id=1401, name="H", effects=[{"params": {"count": 1}}])),
            ("armor.effects[1]: must specify either template or preset", dict(ctype="armor", native_id=1401, name="H", effects=[{"template": None, "preset": None}])),
            ("armor.effects[1].template must be a non-empty preset/template name string without NUL", dict(ctype="armor", native_id=1401, name="H", effects=[{"template": ""}])),
            ("bare effect bindings resolve as effect presets only", dict(ctype="armor", native_id=1401, name="H", effects=["mhgu:particle"])),
            ("builtin trait template, not a effect template", dict(ctype="armor", native_id=1401, name="H", effects=[{"template": "mhgu:bladescale"}])),
            ("unknown builtin mhgu:* template 'mhgu:nope'", dict(ctype="armor", native_id=1401, name="H", traits=["mhgu:nope"])),
            ("builtin effect template, not a trait template", dict(ctype="armor", native_id=1401, name="H", traits=["mhgu:particle"])),
            ("builtin effect template, not a trait template", dict(ctype="armor", native_id=1401, name="H", traits=[{"template": "mhgu:particle"}])),
            ("uses the reserved mhgu:* namespace", dict(ctype="armor", native_id=1401, name="H", effects=[{"preset": "mhgu:particle"}])),
            ("armor.effects[1].params must be a JSON object/table", dict(ctype="armor", native_id=1401, name="H", effects=[{"template": "mhgu:particle", "params": [1]}])),
            ("armor.effects[1].params must not be an empty object/table", dict(ctype="armor", native_id=1401, name="H", effects=[{"template": "mhgu:particle", "params": {}}])),
            ("armor.traits[1].params.x must not be null", dict(ctype="armor", native_id=1401, name="H", traits=[{"template": "mhgu:bladescale", "params": {"x": None}}])),
            ("armor.effects[1].template: unknown builtin mhgu:* template 'mhgu:spark'", dict(ctype="armor", native_id=1401, name="H", effects=[{"template": "mhgu:spark"}])),
        ]
        for needle, kwargs in cases:
            with self.subTest(needle=needle, kwargs=kwargs):
                self.assert_content_error(needle, **kwargs)
        # External presets/templates are passed through (providers may come from other mods).
        entry = declaration("kit", ctype="armor", native_id=1401, name="H",
                            effects=["other:spark"], traits=["other:boost"])
        self.assertEqual(entry.effects, ("other:spark",))
        self.assertEqual(entry.traits, ("other:boost",))
        entry = declaration("kit", ctype="armor", native_id=1401, name="H",
                            effects=[{"template": "provider:fx", "params": {"a": 1}}],
                            traits=[{"preset": "provider:boost"}])
        self.assertEqual(entry.traits, ({"preset": "provider:boost"},))

    def test_batch_armor_binding_cross_store_errors(self) -> None:
        self.read_spec_error([
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:bladescale"},
            {"type": "armor", "id": 1401, "name": "Helm", "effects": ["kit:boost"]},
        ], "armor 'kit:armor/1401/0': effects[1] 'kit:boost' is declared as trait_presets in this batch")
        self.read_spec_error([
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
            {"type": "armor", "id": 1401, "name": "Helm", "traits": ["kit:spark"]},
        ], "armor 'kit:armor/1401/0': traits[1] 'kit:spark' is declared as effect_presets in this batch")
        self.read_spec_error([
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
            {"type": "armor", "id": 1401, "name": "Helm", "effects": [{"preset": "kit:spark"}], "traits": ["kit:spark"]},
        ], "traits[1] 'kit:spark' is declared as effect_presets in this batch")
        # Same-batch matching references are accepted, including detailed bindings.
        declarations, _ = self.write_batch("cross-ok", [
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle"},
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:bladescale"},
            {"type": "armor", "id": 1401, "name": "Helm", "effects": [{"preset": "kit:spark"}], "traits": [{"preset": "kit:boost"}]},
        ])
        self.assertEqual(declarations[-1].effects, ({"preset": "kit:spark"},))

    def test_batch_preset_entry_errors(self) -> None:
        self.read_spec_error([{"type": "effect_preset", "id": 1, "template": "mhgu:particle"}],
                             "effect_preset entries have no native integer id field (the content key IS the preset name)")
        self.read_spec_error([{"type": "effect_preset", "name": "X", "template": "mhgu:particle"}],
                             "effect_preset entries have no display name/description")
        self.read_spec_error([{"type": "effect_preset", "template": "mhgu:particle", "content_id": 0x7001}],
                             "effect_preset has no catalog metadata")
        self.read_spec_error([{"type": "effect_preset", "template": "mhgu:particle", "native": {"x": 1}}],
                             "effect_preset takes template/preset/params fields, not a native object")
        self.read_spec_error([{"type": "trait_preset", "template": 5}], "trait_preset template must be a string or null")
        self.read_spec_error([{"type": "trait_preset", "template": "mhgu:bladescale", "params": [1]}],
                             "trait_preset params must be a JSON object or null")
        self.read_spec_error([{"type": "effect_preset", "template": "mhgu:particle", "zap": 1}],
                             "effect_preset entry: unknown field(s): zap")
        self.read_spec_error([{"type": "effect_preset", "content_key": 5, "template": "mhgu:particle"}],
                             "content_key must be a string without NUL")
        self.read_spec_error([{"type": "effect_preset", "key": "kit:a", "content_key": "kit:b", "template": "mhgu:particle"}],
                             "accept only one of content_key or key")
        self.read_spec_error([
            {"type": "effect_preset", "content_key": "kit:dup", "template": "mhgu:particle"},
            {"type": "effect_preset", "content_key": "kit:dup", "template": "mhgu:draw_group"},
        ], "duplicate content_key 'kit:dup'")
        # Default keys are per type and per occurrence.
        spec = _sandbox_spec(self.tmp, "preset-defaults.json", [
            {"type": "effect_preset", "template": "mhgu:particle"},
            {"type": "trait_preset", "template": "mhgu:bladescale"},
            {"type": "effect_preset", "template": "mhgu:draw_group"},
        ])
        _, declarations = batch.read_spec(spec)
        self.assertEqual([e.key for e in declarations],
                         ["kit:effect_preset/1", "kit:trait_preset/1", "kit:effect_preset/2"])
        # Batch armor binding type checks run before declaration validation.
        self.read_spec_error([{"type": "armor", "id": 1401, "name": "H", "effects": "kit:spark"}],
                             "effects must be an array of binding names/objects or null")
        self.read_spec_error([{"type": "armor", "id": 1401, "name": "H", "effects": [5]}],
                             "effects[1] must be a preset/template name string or a {template|preset, params?} object")
        self.read_spec_error([{"type": "armor", "id": 1401, "name": "H", "traits": [{"template": "mhgu:bladescale", "kind": 1}]}],
                             "traits[1]: unknown field(s): kind")
        self.read_spec_error([{"type": "armor", "id": 1401, "name": "H", "effects": [{"template": 5}]}],
                             "effects[1].template must be a string or null")
        self.read_spec_error([{"type": "armor", "id": 1401, "name": "H", "traits": [{"template": "mhgu:bladescale", "params": "x"}]}],
                             "traits[1].params must be an object or null")

    # ------------------------------------------------------------------ CLI / help

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", *args],
            cwd=REPO, capture_output=True, encoding="utf-8",
        )

    def test_cli_content_new_presets_and_armor_bindings(self) -> None:
        proc = self.run_cli(
            "content", "new", "cli-effect", "--type", "effect_preset", "--content-key", "cli-effect:spark",
            "--template", "mhgu:particle", "--params", '{"count": 4}',
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(
            "created " + str(self.dest / "cli-effect")
            + " (effect_preset preset content mod; name=cli-effect:spark, template=mhgu:particle)",
            proc.stdout,
        )
        main = (self.dest / "cli-effect" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('["cli-effect:spark"] = { template = "mhgu:particle", params = { count = 4 } },', main)
        readme = (self.dest / "cli-effect" / "README.md").read_text(encoding="utf-8")
        self.assertIn("Preset name (content key): `cli-effect:spark`; type: `effect_preset`", readme)
        self.assertIn("- Template provider: `mhgu:particle`", readme)
        self.assertIn("- Params: `{ count = 4 }`", readme)

        # Default key: <mod>:<type>; preset ref (chain) variant.
        proc = self.run_cli(
            "content", "new", "cli-trait", "--type", "trait_preset", "--template", "mhgu:bladescale",
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("name=cli-trait:trait_preset, template=mhgu:bladescale", proc.stdout)
        self.assertIn('["cli-trait:trait_preset"] = { template = "mhgu:bladescale" },',
                      (self.dest / "cli-trait" / "main.lua").read_text(encoding="utf-8"))
        proc = self.run_cli(
            "content", "new", "cli-chain", "--type", "trait_preset", "--content-key", "cli-chain:boost",
            "--preset", "other:base", "--params", '{"restore": 8}',
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("name=cli-chain:boost, preset=other:base", proc.stdout)
        readme = (self.dest / "cli-chain" / "README.md").read_text(encoding="utf-8")
        self.assertIn("- Base preset: `other:base`", readme)

        # Armor with --effects/--traits.
        proc = self.run_cli(
            "content", "new", "cli-armor", "--type", "armor", "--id", "1401", "--name", "Helm",
            "--effects", "cli-effect:spark", "--traits", "mhgu:bladescale",
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        main = (self.dest / "cli-armor" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('        effects = { "cli-effect:spark" },', main)
        self.assertIn('        traits = { "mhgu:bladescale" },', main)
        readme = (self.dest / "cli-armor" / "README.md").read_text(encoding="utf-8")
        self.assertIn("- Armor effect bindings (`native.effects`): `cli-effect:spark`", readme)

    def test_cli_preset_and_binding_errors(self) -> None:
        cases = [
            (["content", "new", "x", "--type", "effect_preset", "--template", "mhgu:particle", "--preset", "other:base",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "cannot specify both template and preset"),
            (["content", "new", "x", "--type", "effect_preset",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "must specify either template or preset"),
            (["content", "new", "x", "--type", "effect_preset", "--template", "mhgu:nope",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "unknown builtin mhgu:* template 'mhgu:nope'"),
            (["content", "new", "x", "--type", "effect_preset", "--template", "mhgu:particle", "--params", "[1, 2]",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--params must be a JSON object"),
            (["content", "new", "x", "--type", "effect_preset", "--template", "mhgu:particle", "--params", "{bad",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--params must be JSON"),
            (["content", "new", "x", "--type", "effect_preset", "--template", "mhgu:particle", "--params", '{"a": null}',
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "must not be null"),
            (["content", "new", "x", "--type", "effect_preset", "--template", "mhgu:particle", "--name", "Preset",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "entries have no display name/description"),
            (["content", "new", "x", "--type", "trait_preset", "--template", "mhgu:bladescale", "--meta", "content_id=0x7001",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "has no catalog metadata"),
            (["content", "new", "x", "--type", "trait_preset", "--template", "mhgu:bladescale", "--id", "5",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--id is not used for trait_preset"),
            (["content", "new", "x", "--type", "trait_preset", "--template", "mhgu:bladescale", "--native",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--native is not used for trait_preset"),
            (["content", "new", "x", "--type", "item", "--id", "5301", "--name", "Seal", "--template", "mhgu:particle",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--template/--preset/--params are only valid with --type effect_preset or --type trait_preset"),
            (["content", "new", "x", "--type", "armor", "--id", "1401", "--name", "Helm", "--effects", "mhgu:particle",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "bare effect bindings resolve as effect presets only"),
            (["content", "new", "x", "--type", "armor", "--id", "1401", "--name", "Helm", "--traits", "mhgu:particle",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "builtin effect template, not a trait template"),
            (["content", "new", "x", "--type", "item", "--id", "5301", "--name", "Seal", "--effects", "kit:spark",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--effects/--traits are not supported for item"),
            (["content", "new", "x", "--type", "armor", "--id", "1401", "--name", "Helm", "--traits", "kit:a,,kit:b",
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

    def test_help_documents_presets_and_bindings(self) -> None:
        proc = self.run_cli("content", "new", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = " ".join(proc.stdout.split())
        for needle in (
            "effect_preset",
            "trait_preset",
            "provider template name (XOR --preset)",
            "base RM content preset name in the same store",
            "--params JSON",
            "effect binding names emitted in the native row's effects[]",
            "trait binding names emitted in the native row's traits[]",
            "Auto: trait preset first, then template",
        ):
            self.assertIn(needle, text, proc.stdout)
        proc = self.run_cli("content", "batch", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = " ".join(proc.stdout.split())
        for needle in (
            "Content preset types: effect_preset, trait_preset",
            "the preset name; template xor preset",
            "multiple entries merge into one effect_presets/trait_presets map",
            "Armor entries accept optional effects/traits arrays",
            "effect strings are presets; trait strings are trait presets first, then templates",
        ):
            self.assertIn(needle, text, proc.stdout)


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealPresetCheckTest(unittest.TestCase):
    """Run the real upstream ``rmod_check.py`` on generated preset/armor-binding mods."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-preset-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def check_dir(self, mod_dir: Path) -> None:
        check = self.relink.run_tool("check", [str(mod_dir)], capture=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("0 error(s), 0 warning(s)", check.stdout)

    def test_real_rmod_check_accepts_preset_and_binding_mods(self) -> None:
        cases = [
            ("real-effect-preset", dict(ctype="effect_preset", content_key="real-effect:spark",
                                        template="mhgu:particle", params={"count": 4})),
            ("real-trait-preset", dict(ctype="trait_preset", content_key="real-trait:boost",
                                       template="mhgu:bladescale", params={"restore": 8})),
            ("real-preset-chain", dict(ctype="trait_preset", content_key="real-chain:boost", preset="other:base")),
            ("real-armor-bindings", dict(ctype="armor", native_id=1401, name="Bound Helm",
                                         effects=["real:spark"], traits=["mhgu:bladescale"])),
        ]
        for mod_id, kwargs in cases:
            with self.subTest(mod_id=mod_id):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = create_content_mod(self.relink, mod_id, dest=str(self.tmp), **kwargs)
                self.assertEqual(rc, 0, mod_id)
                self.check_dir(self.tmp / mod_id)
        spec = _sandbox_spec(self.tmp, "preset-kit.json", _preset_kit_entries())
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.check_dir(self.tmp / "out" / "kit")
        # Detailed bindings + nested params/list values.
        detailed = _sandbox_spec(self.tmp, "preset-detailed.json", [
            {"type": "effect_preset", "content_key": "kit:fx", "template": "mhgu:particle",
             "params": {"count": 3, "color": [1.0, 0.5, 0.25], "enabled": True}},
            {"type": "armor", "id": 1402, "name": "Detailed Mail", "part": 1,
             "effects": [{"template": "mhgu:particle", "params": {"count": 2}}, {"preset": "kit:fx"}],
             "traits": [{"template": "mhgu:bladescale", "params": {"restore": 9}}, {"preset": "kit:boost"}]},
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:evade_reload"},
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, detailed, self.tmp / "out2")
        self.assertTrue(report["ok"], report)
        self.check_dir(self.tmp / "out2" / "kit")


@unittest.skipUnless(
    _REAL_RELINK is not None and _LUA_BINS,
    "real MHGUXX-Relink checkout and lua/luajit binary required (set MHGUXX_RELINK; install lua or luajit)",
)
class RealPresetLuaTest(unittest.TestCase):
    """Execute generated preset/armor-binding mods against real ``lib/mhgu.lua``."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-preset-lua-", dir=str(TMP_ROOT))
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

    def test_real_lua_preset_only_batch(self) -> None:
        spec = _sandbox_spec(self.tmp, "presets.json", [
            {"type": "effect_preset", "content_key": "kit:spark", "template": "mhgu:particle",
             "params": {"count": 4, "color": [1.0, 0.5], "enabled": True}},
            {"type": "trait_preset", "content_key": "kit:base", "template": "mhgu:bladescale"},
            {"type": "trait_preset", "content_key": "kit:boost", "preset": "kit:base", "params": {"restore": 8}},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                self.assertEqual(data["registered"], {
                    "effect_presets": {"kit:spark": {"template": "mhgu:particle",
                                                     "params": {"count": 4, "color": [1.0, 0.5], "enabled": True}}},
                    "trait_presets": {
                        "kit:base": {"template": "mhgu:bladescale"},
                        "kit:boost": {"preset": "kit:base", "params": {"restore": 8}},
                    },
                })
                self.assertEqual(data["claims"], [])
                self.assertEqual(data["allocs"], [])
                self.assertEqual(data["metas"], {})
                self.assertEqual(data["hooks"], 0)

    def test_real_lua_armor_with_preset_bindings(self) -> None:
        spec = _sandbox_spec(self.tmp, "preset-armor.json", _preset_kit_entries())
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        expected_batch = {
            "armor": [{
                "id": 1401, "part": 0, "model_id": 1, "name": "Helm", "details": "Helm",
                "male_wearable": True, "female_wearable": True, "blade_wearable": True, "gunner_wearable": True,
                "price": 180, "shop": True, "levels": [{"defense": 12}],
                "effects": ["kit:spark"], "traits": ["kit:boost", "mhgu:evade_reload"],
            }],
            "effect_presets": {"kit:spark": {"template": "mhgu:particle", "params": {"count": 4}}},
            "trait_presets": {
                "kit:base": {"template": "mhgu:bladescale"},
                "kit:boost": {"preset": "kit:base", "params": {"restore": 8}},
            },
        }
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                self.assertEqual(data["registered"], expected_batch)
                self.assertEqual(data["claims"], [])
                self.assertEqual(data["allocs"], ["equipment:28672"])
                self.assertEqual(data["metas"]["equipment"][0], 28672)
                self.assertEqual(data["metas"]["equipment"][1], {
                    "id": "kit:armor/1401/0", "name": "Helm", "kind": "equipment", "content_id": 28672,
                })
                self.assertEqual(data["hooks"], 0)

    def test_real_lua_detailed_bindings(self) -> None:
        spec = _sandbox_spec(self.tmp, "preset-detailed.json", [
            {"type": "effect_preset", "content_key": "kit:fx", "template": "mhgu:particle",
             "params": {"count": 3, "color": [1.0, 0.5, 0.25], "enabled": True}},
            {"type": "trait_preset", "content_key": "kit:boost", "template": "mhgu:evade_reload"},
            {"type": "armor", "id": 1402, "name": "Detailed Mail", "part": 1,
             "effects": [{"template": "mhgu:particle", "params": {"count": 2}}, {"preset": "kit:fx"}],
             "traits": [{"template": "mhgu:bladescale", "params": {"restore": 9}}, {"preset": "kit:boost"}]},
        ])
        _, entries = batch.read_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            batch.content.write_mod(self.relink, self.tmp / "mods", "kit", entries, command="batch")
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "mods" / "kit")
                registered = data["registered"]
                assert isinstance(registered, dict)
                armor = registered["armor"][0]
                self.assertEqual(armor["effects"], [
                    {"template": "mhgu:particle", "params": {"count": 2}}, {"preset": "kit:fx"},
                ])
                self.assertEqual(armor["traits"], [
                    {"template": "mhgu:bladescale", "params": {"restore": 9}}, {"preset": "kit:boost"},
                ])
                self.assertEqual(registered["effect_presets"], {
                    "kit:fx": {"template": "mhgu:particle",
                               "params": {"count": 3, "color": [1.0, 0.5, 0.25], "enabled": True}},
                })
                self.assertEqual(registered["trait_presets"], {"kit:boost": {"template": "mhgu:evade_reload"}})
                self.assertEqual(data["allocs"], ["equipment:28672"])


if __name__ == "__main__":
    unittest.main()
