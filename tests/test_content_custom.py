"""Tests for the ``custom=true`` style content builder.

Portable tests use a fake Relink checkout (placeholder SDK ``lib/`` files and a
stub ``rmod_check.py``).  Optional real-checkout tests run the upstream
``rmod_check.py`` on generated custom-style mods and execute the generated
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
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

from rmtool import batch  # noqa: E402
from rmtool.content import (  # noqa: E402
    CUSTOM_ART_ID_RANGE,
    CUSTOM_ART_SLOTS_RANGE,
    CUSTOM_CONTROLLERS,
    CUSTOM_SYNC_RANGE,
    STYLE_CUSTOM_ID_RANGE,
    STYLE_TYPE,
    ContentError,
    create_content_mod,
    declaration,
)
from rmtool.relink import RelinkRepo  # noqa: E402

# Mock Relink host harness executed by real Lua/LuaJIT.  It loads the generated
# mod's own ``lib/`` files (upstream mhgu.lua/registry.lua/content.lua) through
# ``rm.asset_read`` and executes ``main.lua``; custom=true styles must submit a
# native registration batch (``styles`` + optional ``controllers``) and write
# style_id content metadata.  The registered batch JSON is printed for Python
# assertions (``__no_escapes__`` is not needed: native_json emits one line).
_LUA_HARNESS = r'''-- Minimal mock Relink host harness for generated custom=true style mods.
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
        error("custom style mod must not write data files: " .. tostring(name))
    end,
}

local chunk, load_err = loadfile(mod_dir .. "/main.lua")
assert(chunk, "load main.lua failed: " .. tostring(load_err))
local ok, run_err = pcall(chunk)
assert(ok, "main.lua failed: " .. tostring(run_err))
assert(#log_errors == 0, "mhgu logged error(s): " .. table.concat(log_errors, " | "))
assert(#hooks == 0, "custom style-only mod must not install runtime hooks (got " .. #hooks .. ")")
assert(registered ~= nil, "custom=true style must submit a native registration batch")
assert(#metas == 1, "expected exactly one content_meta write (style_id), got " .. #metas)

local finalized_log
for _, line in ipairs(log_lines) do
    if line:find("mhgu: finalized:", 1, true) then finalized_log = line end
end
assert(finalized_log, "missing mhgu: finalized log line; logs:\n" .. table.concat(log_lines, "\n"))
local weapons, types, styles = finalized_log:match("mhgu: finalized: (%d+) weapon%(s%), (%d+) weapon_type%(s%), (%d+) style%(s%)")
assert(weapons == "0" and types == "0" and styles == "1",
    "expected exactly one style and no weapons/types: " .. finalized_log)

print("HARNESS_OK")
print("REGISTERED=" .. tostring(registered))
print("META=" .. tostring(metas[1].kind) .. "|" .. tostring(metas[1].id) .. "|" .. tostring(metas[1].json))
print("CLAIMS=" .. table.concat(claims, ","))
print("ALLOCS=" .. table.concat(allocs, ","))
for _, line in ipairs(log_lines) do print("HARNESS_LOG " .. line) end
'''

_FAKE_STUB_CHECK = (
    "import os, sys\n"
    "args = sys.argv[1:]\n"
    "log = os.environ.get('STUB_CHECK_LOG')\n"
    "if log:\n"
    "    with open(log, 'a', encoding='utf-8') as fh:\n"
    "        fh.write(' '.join(args) + '\\n')\n"
    "if os.environ.get('STUB_CHECK_ECHO'):\n"
    "    print('STUB_CHECK', *args)\n"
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


def _blade(frame: int, near: dict | None = None) -> dict:
    sweep = {
        "hts": "player\\hit\\test_edge", "joint": 8, "radius": 10, "spine": [1, 1],
        "rails": [[[-4, 0, 0], [-4, 0, 100]], [[0, 0, 0], [0, 0, 100]], [[4, 0, 0], [4, 0, 100]]],
    }
    if near is not None:
        sweep["near"] = near
    return {"frame": frame, "duration": 10, "template": 5, "power": 30, "sweep": sweep}


def _full_moves() -> list[dict]:
    """A valid move graph exercising hits, sweep, projectile, branches, next, air and banks."""
    return [
        {"id": 1, "button": "x+a", "motion": 5102, "steer": True, "end": 40, "art_cancel": 20,
         "hits": [{"frame": 10, "duration": 3, "template": 5, "power": 45}],
         "branches": [{"from": 15, "to": 28, "button": "x", "move_id": 2}]},
        {"id": 2, "motion": 5103, "steer": True, "end": 42, "rate": 110, "next": 5,
         "hits": [{"frame": 12, "duration": 4, "template": 6, "power": 65}]},
        {"id": 3, "motion": 5111, "end": 60, "hits": [
            {"frame": 12, "duration": 3, "template": 5, "power": 55},
            {"frame": 32, "duration": 4, "template": 6, "power": 120, "hitstop": 5, "stun": 12}]},
        {"id": 4, "motion": 5111, "end": 48, "stamina": 90, "steer": True, "upright": True,
         "hits": [{"frame": 23, "duration": 5, "template": 6, "power": 105}]},
        {"id": 5, "button": "x", "motion": 5102, "end": 45,
         "hits": [_blade(1), _blade(11, {"direct": [0, 0, 10]}), _blade(21, {"wide": [0, 0, 10]}),
                  _blade(31, {"offset": [0, 0, 10]})]},
        {"id": 6, "button": "b", "motion": 5104, "end": 30,
         "air": {"forward": 5.0, "vertical": 10.0, "gravity": 1.0},
         "hits": [{"frame": 5, "duration": 2, "template": 5, "power": 20}]},
        {"id": 7, "button": "r", "motion": 5105, "end": 30,
         "air": {"forward": 0.0, "vertical": 0.0, "gravity": 1.0, "from_air": True},
         "hits": [{"frame": 5, "duration": 2, "template": 5, "power": 20}]},
        {"id": 8, "motion": 5106, "end": 35, "art_cancel": 10,
         "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 40,
                   "projectile": {"hts": "player\\hit\\test_shot", "origin": [0, 10, 0],
                                  "velocity": [0, 0, 30], "gravity": 0.1, "radius": 5}}]},
        {"id": 9, "button": "zr", "motion": 8102, "end": 50,
         "hits": [{"frame": 10, "duration": 3, "template": 5, "power": 50}]},
    ]


def _full_arts() -> list[dict]:
    return [
        {"id": 1001, "name": "Twin Arc", "details": "Two successive strikes.", "cost": 100, "move_id": 3},
        {"id": 1002, "name": "Lift", "cost": 10, "move_id": 4, "sp": {"template": 1, "cost": 30}},
        {"id": 1003, "name": "Shot", "cost": 20, "move_id": 8},
    ]


def _full_custom_kwargs(**overrides) -> dict:
    kwargs = dict(
        ctype=STYLE_TYPE,
        name="Full Custom",
        description="Moves test.",
        custom=True,
        controller="registered",
        controller_input="stock",
        style_id=60002,
        art_slots=3,
        kinds="gs",
        arts=[1, 2, 3],
        motion_banks=["player\\mot\\demo_extra"],
        moves=_full_moves(),
        hunter_arts=_full_arts(),
        sync=1,
    )
    kwargs.update(overrides)
    return kwargs


class CustomStyleBuilderTest(unittest.TestCase):
    """Portable tests against a fake Relink checkout + stub ``rmod_check``."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-content-custom-", dir=str(TMP_ROOT))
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

    # ------------------------------------------------------------------ helpers

    def build(self, mod_id: str, **kwargs) -> int:
        kwargs = {**self._minimal_kwargs(), "ctype": STYLE_TYPE, "dest": str(self.dest), **kwargs}
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            rc = create_content_mod(self.relink, mod_id, **kwargs)
        self.last_stdout = captured.getvalue()
        return rc

    def render(self, mod_id: str = "custom-style", **kwargs):
        kwargs.setdefault("ctype", STYLE_TYPE)
        return declaration(mod_id, **{**self._minimal_kwargs(), **kwargs})

    def _minimal_kwargs(self) -> dict:
        return dict(name="Test Custom", custom=True, controller="stock", style_id=60001, art_slots=0, kinds="gs")

    def main_lua(self, mod_id: str) -> str:
        return (self.dest / mod_id / "main.lua").read_text(encoding="utf-8")

    def readme(self, mod_id: str) -> str:
        return (self.dest / mod_id / "README.md").read_text(encoding="utf-8")

    def assert_content_error(self, needle: str, mod_id: str = "bad-custom", **kwargs) -> str:
        kwargs.setdefault("dest", str(self.dest))
        kwargs = {**self._minimal_kwargs(), "art_slots": 1, "ctype": STYLE_TYPE, **kwargs}
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(self.relink, mod_id, **kwargs)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        self.assertFalse((self.dest / mod_id).exists(), "destination must not be created on validation error")
        return message

    # ------------------------------------------------------------------ minimal output / required fields

    def test_minimal_custom_style_lua_readme_and_summary(self) -> None:
        rc = self.build("cross-grip", name="Cross Grip", description="Swap X and A.", controller="swap_x_a", style_id=60001)
        self.assertEqual(rc, 0)
        main = self.main_lua("cross-grip")
        expected_style = (
            'mhgu.style("cross-grip:style", {\n'
            '    name = "Cross Grip",\n'
            '    description = "Swap X and A.",\n'
            "    custom = true,\n"
            '    controller = "swap_x_a",\n'
            "    style_id = 60001,\n"
            "    kinds = { 7 },\n"
            "    art_slots = 0,\n"
            "})"
        )
        self.assertIn(expected_style, main)
        self.assertNotIn("base =", main)
        self.assertNotIn("motion_banks", main)
        self.assertIn("mhgu.finalize()", main)
        self.assertIn("custom=true styles use explicit style_id", main)
        self.assertIn("custom style content mod; key=cross-grip:style, controller=swap_x_a, kinds=7 (gs), style id=60001, art_slots=0, moves=0, hunter arts=0", self.last_stdout)
        readme = self.readme("cross-grip")
        for needle in (
            "custom = true",
            "`style_id = 60001`",
            "Controller: `swap_x_a` (no separate `controllers` row)",
            "Weapon kinds: 7 (gs)",
            "exactly one hunter kind 7..11 / 13..21",
            "Moves: 0 declared",
            "Hunter Arts: 0 declared",
            "`custom = true` native style",
            "**not** auto-allocate `style_id`",
            "Offline-replay verification only",
        ):
            self.assertIn(needle, readme)

    def test_registered_controller_emits_input_and_readme_line(self) -> None:
        entry = self.render("reg-style", controller="registered", controller_input="stock", art_slots=1)
        self.assertEqual(entry.style.controller, "registered")
        self.assertEqual(entry.style.controller_input, "stock")
        self.assertIn('    controller = "registered",\n    controller_input = "stock",\n', entry.lua)
        # Static style still supports controller-less output and rejects mixed flags.
        static = declaration("static-style", ctype=STYLE_TYPE, name="Static", base="valor", kinds="ls")
        self.assertEqual(static.style.base, "valor")
        self.assertFalse(static.style.custom)
        self.assertNotIn("custom = true", static.lua)

    def test_custom_requires_explicit_native_fields(self) -> None:
        message = self.assert_content_error("--style-id is required for custom=true style", style_id=None)
        self.assertIn("10..65535", message)
        self.assert_content_error("--art-slots is required for custom=true style", art_slots=None)
        self.assert_content_error("--controller is required for custom=true style", controller=None)
        self.assert_content_error("--controller is required for custom=true style", controller="")
        self.assert_content_error("--controller must be one of", controller="auto")
        self.assert_content_error("--controller-input is required when --controller registered", controller="registered")
        self.assert_content_error("--controller-input is only valid with --controller registered", controller="stock", controller_input="stock")
        self.assert_content_error("--controller-input must be one of", controller="registered", controller_input="auto")
        self.assert_content_error("custom=true style cannot use --base", base="guild")
        self.assert_content_error("custom=true style cannot use --base", base="valor")
        self.assert_content_error("custom=true style requires exactly one hunter kind", kinds="gs,ls")
        self.assert_content_error("custom=true style requires exactly one hunter kind", kinds="")
        self.assert_content_error("custom=true style requires exactly one hunter kind", kinds=[])
        self.assert_content_error("kind 12 (unused GU class 5)", kinds=12)
        self.assert_content_error("--style-id out of range 10..65535", style_id=9)
        self.assert_content_error("--style-id out of range 10..65535", style_id=65536)
        self.assert_content_error("--art-slots out of range 0..3", art_slots=4)

    def test_custom_mode_rejected_for_other_types_and_static_rejects_custom_fields(self) -> None:
        self.assert_content_error("--custom=true is only valid with --type style", ctype="item", native_id=5301, name="X", custom=True)
        self.assert_content_error("controller requires custom=true style", custom=False, controller="stock")
        self.assert_content_error("moves requires custom=true style", custom=False, controller=None, moves=[])
        self.assert_content_error("sync requires custom=true style", custom=False, controller=None, sync=1)
        self.assert_content_error("--custom=true is only valid with --type style", ctype="item", native_id=5301, name="X", custom=True)
        message = self.assert_content_error("only valid with --type style", ctype="item", native_id=5301, name="X", custom=True)
        self.assertIn("--type style", message)

    def test_custom_arts_filter_range_and_uniqueness(self) -> None:
        self.assertEqual(self.render("arts-ok", arts=[1, 190]).style.arts, (1, 190))
        self.assertEqual(self.render("arts-str", arts="2,3").style.arts, (2, 3))
        self.assertEqual(self.render("arts-none", arts="").style.arts, ())
        self.assert_content_error("out of range 1..190 for custom=true styles", arts=0)
        self.assert_content_error("out of range 1..190 for custom=true styles", arts=191)
        self.assert_content_error("out of range 1..190 for custom=true styles", arts=[1, 65535])
        self.assert_content_error("duplicate Hunter Art ID", arts=[5, 5])
        # Static styles keep their broader 0..65535 filter.
        self.assertEqual(declaration("s", ctype=STYLE_TYPE, name="S", arts=[0, 65535]).style.arts, (0, 65535))
        # hunter_arts (private arts) require at least one slot and valid IDs.
        self.assert_content_error("hunter_arts require art_slots >= 1", art_slots=0, moves=_full_moves(), hunter_arts=_full_arts())
        self.assertEqual(
            self.render(
                "ha-ok", art_slots=3, moves=_full_moves(), hunter_arts=_full_arts(),
                motion_banks=["player\\mot\\demo_extra"],
            ).style.sync,
            None,
        )

    def test_sync_range_and_requires_moves(self) -> None:
        self.assert_content_error("sync requires at least one move", moves=[], sync=1)
        self.assert_content_error("--sync out of range 1..3", moves=_full_moves(), sync=0)
        self.assert_content_error("--sync out of range 1..3", moves=_full_moves(), sync=4)
        self.assert_content_error("--sync must be an integer 1..3", moves=_full_moves(), sync="fast")
        entry = self.render(
            "sync-ok", art_slots=3, moves=_full_moves(), hunter_arts=_full_arts(),
            motion_banks=["player\\mot\\demo_extra"], sync=3,
        )
        self.assertEqual(entry.style.sync, 3)
        self.assertIn("    sync = 3,", entry.lua)

    # ------------------------------------------------------------------ move / art graph validation

    def test_move_validation_rejects_bad_shapes(self) -> None:
        minimal_move = {"id": 1, "button": "x", "motion": 5102, "end": 30}
        cases = [
            ("moves must be an array", {"moves": "bad"}),
            ("moves[0] must be a table/object", {"moves": ["bad"]}),
            ("unknown field(s): banana", {"moves": [{**minimal_move, "banana": 1}]}),
            ("missing required field(s): motion", {"moves": [{"id": 1, "end": 30}]}),
            ("moves[0].id out of range 0..255", {"moves": [{**minimal_move, "id": 256}]}),
            ("moves[0].end out of range 1..3600", {"moves": [{**minimal_move, "end": 3601}]}),
            ("start must be < end", {"moves": [{**minimal_move, "start": 30, "end": 30}]}),
            ("moves[0].blend out of range 0..60", {"moves": [{**minimal_move, "blend": 61}]}),
            ("moves[0].rate out of range 10..400", {"moves": [{**minimal_move, "rate": 9}]}),
            ("moves[0].button must be one of", {"moves": [{**minimal_move, "button": "y"}]}),
            ("moves[0].replace out of range 0..799", {"moves": [{**minimal_move, "replace": 800}]}),
            ("motion bank 8 is not available", {"moves": [{**minimal_move, "motion": 8102}]}),
            ("slot 256 out of range 0..255 for bank 0", {"moves": [{**minimal_move, "motion": 256}]}),
            ("slot 128 out of range 0..127 for bank 8", {"moves": [{**minimal_move, "motion": 8128}], "motion_banks": ["player\\mot\\demo_extra"]}),
            ("duplicate move id", {"moves": [minimal_move, {**minimal_move, "button": "b"}]}),
            ("duplicate button route 'x'", {"moves": [minimal_move, {**minimal_move, "id": 2}]}),
            ("duplicate replace route 5", {"moves": [{**minimal_move, "button": None, "replace": 5}, {**minimal_move, "id": 2, "button": "b", "replace": 5}]}),
            ("art_cancel must be inside the move window", {"moves": [{**minimal_move, "art_cancel": 30}]}),
            ("art_cancel must be inside the move window", {"moves": [{**minimal_move, "art_cancel": 0, "start": 1}]}),
        ]
        for needle, overrides in cases:
            with self.subTest(needle=needle, overrides=overrides):
                self.assert_content_error(needle, **overrides)

    def test_hit_window_validation(self) -> None:
        base = {"id": 1, "motion": 5102, "end": 40}
        cases = [
            ("missing required field(s): power", {"moves": [{**base, "hits": [{"frame": 5, "duration": 2, "template": 5}]}]}),
            ("moves[0].hits[0].power out of range 1..32767", {"moves": [{**base, "hits": [{"frame": 5, "duration": 2, "template": 5, "power": 0}]}]}),
            ("moves[id=1].hits[0].duration must be >= 1", {"moves": [{**base, "hits": [{"frame": 5, "duration": 0, "template": 5, "power": 10}]}]}),
            ("moves[id=1].hits[0].frame 40 must be within", {"moves": [{**base, "hits": [{"frame": 40, "duration": 1, "template": 5, "power": 10}]}]}),
            ("unsorted, overlaps", {"moves": [{**base, "hits": [{"frame": 5, "duration": 5, "template": 5, "power": 10}, {"frame": 8, "duration": 2, "template": 5, "power": 10}]}]}),
            ("extends past end", {"moves": [{**base, "end": 10, "hits": [{"frame": 8, "duration": 5, "template": 5, "power": 10}]}]}),
            ("moves[id=1].hits must be sorted by frame", {"moves": [{**base, "hits": [{"frame": 10, "duration": 2, "template": 5, "power": 10, "secondary": True}, {"frame": 5, "duration": 2, "template": 5, "power": 10}]}]}),
            ("moves[0].hits[0].stun out of range 0..127", {"moves": [{**base, "hits": [{"frame": 5, "duration": 2, "template": 5, "power": 10, "stun": 128}]}]}),
            ("moves[0].hits[0].hitstop out of range 0..255", {"moves": [{**base, "hits": [{"frame": 5, "duration": 2, "template": 5, "power": 10, "hitstop": 256}]}]}),
        ]
        for needle, overrides in cases:
            with self.subTest(needle=needle):
                self.assert_content_error(needle, **overrides)

    def test_sweep_and_projectile_validation(self) -> None:
        base = {"id": 1, "motion": 5102, "end": 40}
        good_blade = _blade(2)
        cases = [
            ("sweep.hts must start with 'player\\\\hit\\\\'", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "sweep": {**good_blade["sweep"], "hts": "player\\mot\\bad"}}]}]}),
            ("sweep.joint out of range 0..254", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "sweep": {**good_blade["sweep"], "joint": 255}}]}]}),
            ("sweep.radius must be > 0", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "sweep": {**good_blade["sweep"], "radius": 0}}]}]}),
            ("sweep.spine[1] out of range 0..2", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "sweep": {**good_blade["sweep"], "spine": [0, 3]}}]}]}),
            ("sweep.rails must be an array of 3", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "sweep": {**good_blade["sweep"], "rails": good_blade["sweep"]["rails"][:2]}}]}]}),
            ("sweep.near must have exactly one", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "sweep": {**good_blade["sweep"], "near": {"direct": [0, 0, 1], "wide": [0, 0, 1]}}}]}]}),
            ("sweep.near must have exactly one", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "sweep": {**good_blade["sweep"], "near": {"banana": [0, 0, 1]}}}]}]}),
            ("cannot combine sweep and projectile", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "sweep": good_blade["sweep"], "projectile": {"hts": "player\\hit\\x", "origin": [0, 0, 0], "velocity": [0, 0, 1], "radius": 1}}]}]}),
            ("projectile.velocity must not be [0, 0, 0]", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "projectile": {"hts": "player\\hit\\x", "origin": [0, 0, 0], "velocity": [0, 0, 0], "radius": 1}}]}]}),
            ("projectile cannot be secondary", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "secondary": True, "projectile": {"hts": "player\\hit\\x", "origin": [0, 0, 0], "velocity": [0, 0, 1], "radius": 1}}]}]}),
            ("duration must be <= 600 for projectiles", {"moves": [{**base, "end": 700, "hits": [{"frame": 2, "duration": 601, "template": 5, "power": 10, "projectile": {"hts": "player\\hit\\x", "origin": [0, 0, 0], "velocity": [0, 0, 1], "radius": 1}}]}]}),
            ("projectile.origin[0] out of range -512.0..512.0", {"moves": [{**base, "hits": [{"frame": 2, "duration": 2, "template": 5, "power": 10, "projectile": {"hts": "player\\hit\\x", "origin": [600, 0, 0], "velocity": [0, 0, 1], "radius": 1}}]}]}),
        ]
        for needle, overrides in cases:
            with self.subTest(needle=needle):
                self.assert_content_error(needle, **overrides)

    def test_branch_air_and_reachability_validation(self) -> None:
        b = {"id": 1, "button": "x", "motion": 5102, "end": 40}
        b2 = {"id": 2, "motion": 5103, "end": 40}
        cases = [
            ("from=10 to=9 must satisfy", {"moves": [{**b, "branches": [{"from": 10, "to": 9, "button": "a", "move_id": 2}]}, b2]}),
            ("from=5 to=40 must satisfy", {"moves": [{**b, "branches": [{"from": 5, "to": 40, "button": "a", "move_id": 2}]}, b2]}),
            ("overlaps another branch on button", {"moves": [{**b, "branches": [{"from": 5, "to": 10, "button": "a", "move_id": 2}, {"from": 10, "to": 12, "button": "a", "move_id": 2}]}, b2]}),
            ("must match the source move's air/ground state", {"moves": [{**b, "air": {"forward": 1.0, "vertical": 2.0, "gravity": 1.0}, "branches": [{"from": 5, "to": 10, "button": "a", "move_id": 2}]}, b2]}),
            ("unreachable move(s): 2", {"moves": [b, b2]}),
            ("duplicate button route 'x'", {"moves": [b, {**b2, "button": "x"}]}),
            ("automatic next loop", {"moves": [{**b, "next": 2}, {**b2, "next": 1}]}),
            ("next 9 must be a free non-air-start move", {"moves": [{**b, "next": 9}, b2]}),
            ("cannot be an air-start move", {"moves": [b, {**b2, "button": "b", "air": {"forward": 0.0, "vertical": 0.0, "gravity": 1.0, "from_air": True}}], "hunter_arts": [{"id": 200, "name": "A", "cost": 10, "move_id": 2}]}),
            ("already reachable", {"moves": [b, {**b2, "button": "a"}], "hunter_arts": [{"id": 200, "name": "A", "cost": 10, "move_id": 2}]}),
            ("does not reference a declared move", {"moves": [b], "hunter_arts": [{"id": 200, "name": "A", "cost": 10, "move_id": 9}]}),
            ("duplicate art id", {"moves": [b, b2, {**b2, "id": 3}], "hunter_arts": [{"id": 200, "name": "A", "cost": 10, "move_id": 2}, {"id": 200, "name": "B", "cost": 10, "move_id": 3}]}),
            ("cannot be an air-start move", {"moves": [{**b, "button": "b", "air": {"forward": 0.0, "vertical": 0.0, "gravity": 1.0, "from_air": True}}], "hunter_arts": [{"id": 200, "name": "A", "cost": 10, "move_id": 1}]}),
        ]
        for needle, overrides in cases:
            with self.subTest(needle=needle):
                self.assert_content_error(needle, **overrides)

    def test_air_rules_and_motion_banks(self) -> None:
        air_base = {"id": 1, "button": "b", "motion": 5102, "end": 30}
        cases = [
            ("air.vertical must be > 0 unless from_air=true", {"moves": [{**air_base, "air": {"forward": 0.0, "vertical": 0.0, "gravity": 1.0}}]}),
            ("from_air=true cannot be combined with replace", {"moves": [{**air_base, "replace": 3, "air": {"forward": 0.0, "vertical": 0.0, "gravity": 1.0, "from_air": True}}]}),
            ("air cannot be combined with art_cancel", {"moves": [{**air_base, "art_cancel": 5, "air": {"forward": 1.0, "vertical": 2.0, "gravity": 1.0}}]}),
            ("air.gravity out of range 0.01..10.0", {"moves": [{**air_base, "air": {"forward": 1.0, "vertical": 2.0, "gravity": 0.0}}]}),
            ("air.forward out of range -60.0..60.0", {"moves": [{**air_base, "air": {"forward": 61.0, "vertical": 2.0, "gravity": 1.0}}]}),
            ("duplicate button route 'b'", {"moves": [
                {**air_base, "air": {"forward": 1.0, "vertical": 2.0, "gravity": 1.0}},
                {**air_base, "id": 2, "air": {"forward": 1.0, "vertical": 3.0, "gravity": 1.0}},
            ]}),
            ("motion_banks[0] 'player\\\\mot\\\\demo_extra' is unused", {"moves": [{"id": 1, "button": "x", "motion": 5102, "end": 30}], "motion_banks": ["player\\mot\\demo_extra"]}),
            ("must start with 'player\\\\mot\\\\'", {"moves": _full_moves(), "motion_banks": ["player\\hit\\bad"], "hunter_arts": _full_arts()}),
            ("duplicates 'player\\\\mot\\\\demo_extra'", {"moves": _full_moves(), "motion_banks": ["player\\mot\\demo_extra", "player\\mot\\demo_extra"], "hunter_arts": _full_arts()}),
        ]
        for needle, overrides in cases:
            with self.subTest(needle=needle):
                self.assert_content_error(needle, **overrides)

    def test_hunter_art_field_validation(self) -> None:
        moves = [{"id": 1, "button": "x", "motion": 5102, "end": 30}, {"id": 2, "motion": 5103, "end": 30}]
        base_art = {"id": 191, "name": "Art", "cost": 10, "move_id": 2}
        cases = [
            ("hunter_arts[0].id out of range 191..65535", {"moves": moves, "hunter_arts": [{**base_art, "id": 190}]}),
            ("hunter_arts[0].name must be a non-empty string", {"moves": moves, "hunter_arts": [{**base_art, "name": ""}]}),
            ("hunter_arts[0].name must be 1..63 UTF-8 bytes", {"moves": moves, "hunter_arts": [{**base_art, "name": "x" * 64}]}),
            ("hunter_arts[0].details must be at most 384 UTF-8 bytes", {"moves": moves, "hunter_arts": [{**base_art, "details": "x" * 385}]}),
            ("hunter_arts[0].cost out of range 1..65535", {"moves": moves, "hunter_arts": [{**base_art, "cost": 0}]}),
            ("hunter_arts[0].sp.cost must be >= the normal art cost", {"moves": moves, "hunter_arts": [{**base_art, "cost": 30, "sp": {"template": 1, "cost": 20}}]}),
            ("hunter_arts[0].sp.template out of range 1..190", {"moves": moves, "hunter_arts": [{**base_art, "sp": {"template": 191, "cost": 10}}]}),
            ("hunter_arts[0].sp: missing required field(s): cost", {"moves": moves, "hunter_arts": [{**base_art, "sp": {"template": 1}}]}),
            ("at most 64 entries", {"moves": moves, "hunter_arts": [{**base_art, "id": 191 + i, "name": f"A{i}", "move_id": 2} for i in range(65)]}),
        ]
        for needle, overrides in cases:
            with self.subTest(needle=needle):
                self.assert_content_error(needle, **overrides)

    def test_full_program_lua_and_style_spec(self) -> None:
        entry = declaration("full-style", **_full_custom_kwargs())
        style = entry.style
        assert style is not None
        self.assertTrue(style.custom)
        self.assertEqual(style.controller, "registered")
        self.assertEqual(style.controller_input, "stock")
        self.assertEqual(style.style_id, 60002)
        self.assertEqual(style.art_slots, 3)
        self.assertEqual(style.kinds, (7,))
        self.assertEqual(style.arts, (1, 2, 3))
        self.assertEqual(style.sync, 1)
        self.assertEqual(style.motion_banks, ("player\\mot\\demo_extra",))
        self.assertEqual(len(style.moves), 9)
        self.assertEqual(len(style.hunter_arts), 3)
        lua = entry.lua
        for fragment in (
            '    custom = true,\n    controller = "registered",\n    controller_input = "stock",\n',
            '    style_id = 60002,\n    kinds = { 7 },\n    art_slots = 3,\n    arts = { 1, 2, 3 },\n',
            '    motion_banks = { "player\\\\mot\\\\demo_extra" },\n',
            "    sync = 1,\n",
            '        { id = 1, button = "x+a", motion = 5102, ["end"] = 40, steer = true,',
            'hits = { { frame = 10, duration = 3, template = 5, power = 45 } }',
            'branches = { { from = 15, to = 28, button = "x", move_id = 2 } }, art_cancel = 20 }',
            'sweep = { hts = "player\\\\hit\\\\test_edge", joint = 8, radius = 10.0, spine = { 1, 1 }, rails = {',
            'near = { direct = { 0.0, 0.0, 10.0 } }',
            'projectile = { hts = "player\\\\hit\\\\test_shot", origin = { 0.0, 10.0, 0.0 }, velocity = { 0.0, 0.0, 30.0 }, gravity = 0.1, radius = 5.0 }',
            'air = { forward = 5.0, vertical = 10.0, gravity = 1.0 }',
            'air = { forward = 0.0, vertical = 0.0, gravity = 1.0, from_air = true }',
            '        { id = 1001, name = "Twin Arc", details = "Two successive strikes.", cost = 100, move_id = 3 },',
            '        { id = 1002, name = "Lift", cost = 10, sp = { template = 1, cost = 30 }, move_id = 4 },',
        ):
            self.assertIn(fragment, lua)

    def test_full_program_build_and_readme(self) -> None:
        rc = self.build("full-style", **_full_custom_kwargs())
        self.assertEqual(rc, 0)
        readme = self.readme("full-style")
        for needle in (
            "`style_id = 60002`",
            "Controller: `registered` with `controller_input = \"stock\"`",
            "Global style ID: `60002` (explicitly required for `custom=true`",
            "Moves: 9 declared",
            "Hunter Arts: 3 declared",
            "Motion banks: `player\\mot\\demo_extra`",
            "Multiplayer sync replay: `sync = 1`",
            "Compatible vanilla Hunter Arts filter: 1, 2, 3",
            "Validation mirrors `mhgu.lua` `validate_style` / `native_batch` and the GU backend",
            "Author-provided assets",
            "select the style in 道具箱",
        ):
            self.assertIn(needle, readme)

    # ------------------------------------------------------------------ batch + CLI

    def test_custom_style_batch_entry_and_report(self) -> None:
        spec = {
            "mod_id": "kit",
            "entries": [
                {"type": "style", "name": "Static", "base": "valor", "kinds": ["ls"]},
                {"type": "style", "id": "cross-grip", "name": "Cross Grip", "custom": True, "controller": "registered",
                 "controller_input": "stock", "style_id": 60001, "art_slots": 2, "arts": [1, 2, 3],
                 "motion_banks": ["player\\mot\\demo_extra"], "moves": _full_moves(), "hunter_arts": _full_arts(), "sync": 1},
            ],
        }
        spec_path = self.tmp / "custom-spec.json"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        metadata, entries = batch.read_spec(spec_path)
        self.assertEqual(metadata["mod_id"], "kit")
        self.assertEqual([e.key for e in entries], ["kit:style/1", "kit:style/cross-grip"])
        self.assertFalse(entries[0].style.custom)
        self.assertTrue(entries[1].style.custom)
        report = batch._build(self.relink, spec_path, self.tmp / "batch-out")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["entries"][0], {"type": "style", "id": None, "content_key": "kit:style/1"})
        self.assertEqual(report["entries"][1]["content_key"], "kit:style/cross-grip")
        self.assertTrue(report["entries"][1]["custom"])
        self.assertEqual(report["entries"][1]["style_id"], 60001)
        main = (self.tmp / "batch-out" / "kit" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('base = "valor"', main)
        self.assertIn("custom = true", main)
        self.assertIn('controller_input = "stock"', main)
        readme = (self.tmp / "batch-out" / "kit" / "README.md").read_text(encoding="utf-8")
        self.assertIn("custom style native row; style_id `60001`", readme)
        self.assertIn("(no native ID)", readme)

    def test_custom_style_batch_errors(self) -> None:
        def read_error(entry: dict) -> str:
            spec_path = self.tmp / "bad-spec.json"
            spec_path.write_text(json.dumps({"mod_id": "kit", "entries": [entry]}), encoding="utf-8")
            with self.assertRaises(ContentError) as ctx:
                batch.read_spec(spec_path)
            return str(ctx.exception)

        self.assertIn("base", read_error({"type": "style", "name": "X", "custom": True, "controller": "stock",
                                          "style_id": 60001, "art_slots": 0, "base": "guild"}))
        self.assertIn("moves must be an array", read_error({"type": "style", "name": "X", "custom": True, "controller": "stock",
                                                            "style_id": 60001, "art_slots": 0, "moves": "bad"}))
        self.assertIn("motion_banks must be", read_error({"type": "style", "name": "X", "custom": True, "controller": "stock",
                                                          "style_id": 60001, "art_slots": 0, "motion_banks": 5}))
        self.assertIn("sync must be", read_error({"type": "style", "name": "X", "custom": True, "controller": "stock",
                                                  "style_id": 60001, "art_slots": 0, "sync": True}))
        self.assertIn("custom must be a boolean", read_error({"type": "style", "name": "X", "custom": "yes"}))
        self.assertIn("unknown field", read_error({"type": "style", "name": "X", "custom": True, "banana": 1}))
        # null optional fields are accepted/omitted like other batch optional fields.
        spec_path = self.tmp / "null-spec.json"
        spec_path.write_text(json.dumps({"mod_id": "kit", "entries": [
            {"type": "style", "name": "X", "custom": True, "controller": "stock", "style_id": 60001, "art_slots": 0,
             "arts": None, "moves": None, "hunter_arts": None, "motion_banks": None, "sync": None}
        ]}), encoding="utf-8")
        _, entries = batch.read_spec(spec_path)
        self.assertTrue(entries[0].style.custom)

    def test_cli_custom_style_flags_and_errors(self) -> None:
        moves_path = self.tmp / "moves.json"
        arts_path = self.tmp / "arts.json"
        moves_path.write_text(json.dumps(_full_moves()), encoding="utf-8")
        arts_path.write_text(json.dumps(_full_arts()), encoding="utf-8")
        dest = self.tmp / "cli-mods"
        base_cmd = [sys.executable, "-B", "-m", "rmtool", "content", "new", "--relink", str(self.relink_root)]
        proc = subprocess.run(
            base_cmd + [
                "cli-custom", "--type", "style", "--custom", "--name", "CLI Custom", "--controller", "registered",
                "--controller-input", "stock", "--style-id", "60003", "--art-slots", "3", "--kinds", "gs",
                "--arts", "1,2", "--motion-banks", "player\\mot\\demo_extra",
                "--moves-file", str(moves_path), "--hunter-arts-file", str(arts_path), "--sync", "1",
                "--dest", str(dest),
            ],
            cwd=REPO, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("custom style content mod", proc.stdout)
        self.assertIn("moves=9, hunter arts=3", proc.stdout)
        main = (dest / "cli-custom" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('controller = "registered"', main)
        self.assertIn('controller_input = "stock"', main)
        self.assertIn("sync = 1", main)
        self.assertIn("player\\\\mot\\\\demo_extra", main)
        for args, needle in (
            (["--type", "style", "--custom", "--name", "X", "--controller", "stock", "--art-slots", "0"],
             "style-id is required for custom=true style"),
            (["--type", "style", "--custom", "--name", "X", "--controller", "stock", "--style-id", "60001"],
             "art-slots is required for custom=true style"),
            (["--type", "style", "--custom", "--name", "X", "--style-id", "60001", "--art-slots", "0"],
             "controller is required for custom=true style"),
            (["--type", "item", "--id", "5301", "--name", "X", "--custom"], "--custom is only valid with --type style"),
        ):
            proc = subprocess.run(
                base_cmd + ["cli-bad", *args, "--dest", str(dest)],
                cwd=REPO, capture_output=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn(needle, proc.stderr)
            self.assertFalse((dest / "X").exists())


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealCustomCheckTest(unittest.TestCase):
    """Run the real upstream ``rmod_check.py`` on generated custom-style mods."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-custom-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_real_rmod_check_accepts_custom_style_mods(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            rc = create_content_mod(
                self.relink, "real-custom-min", ctype=STYLE_TYPE, name="Real Custom Min", custom=True,
                controller="stock", style_id=60011, art_slots=0, dest=str(self.tmp),
            )
        self.assertEqual(rc, 0, captured.getvalue())
        check = self.relink.run_tool("check", [str(self.tmp / "real-custom-min")], capture=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("0 error(s), 0 warning(s)", check.stdout)
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            rc = create_content_mod(
                self.relink, "real-custom-full", dest=str(self.tmp), **_full_custom_kwargs(
                    name="Real Custom Full", description="Full moves", style_id=60012,
                ),
            )
        self.assertEqual(rc, 0, captured.getvalue())
        check = self.relink.run_tool("check", [str(self.tmp / "real-custom-full")], capture=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("0 error(s), 0 warning(s)", check.stdout)
        main = (self.tmp / "real-custom-full" / "main.lua").read_text(encoding="utf-8")
        self.assertIn("moves = {", main)
        self.assertIn("hunter_arts = {", main)
        self.assertIn("motion_banks = {", main)


@unittest.skipUnless(
    _REAL_RELINK is not None and _LUA_BINS,
    "real MHGUXX-Relink checkout and lua/luajit binary required (set MHGUXX_RELINK; install lua or luajit)",
)
class RealCustomLuaTest(unittest.TestCase):
    """Execute generated custom-style mods against real ``lib/mhgu.lua`` with a mock host."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-custom-lua-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.harness = self.tmp / "harness.lua"
        self.harness.write_text(_LUA_HARNESS, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_mod(self, mod_dir: Path) -> dict:
        binary = _LUA_BINS[0]
        proc = subprocess.run(
            [binary, str(self.harness), str(mod_dir)],
            capture_output=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out: dict[str, object] = {"raw": proc.stdout}
        for line in proc.stdout.splitlines():
            if line.startswith("REGISTERED="):
                out["registered"] = json.loads(line[len("REGISTERED="):])
            elif line.startswith("META="):
                kind, mid, payload = line[len("META="):].split("|", 2)
                out["meta"] = json.loads(payload)
                out["meta_kind"] = kind
                out["meta_id"] = int(mid)
            elif line.startswith("CLAIMS="):
                out["claims"] = [part for part in line[len("CLAIMS="):].split(",") if part]
        return out

    def test_real_lua_minimal_stock_style_batch(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = create_content_mod(
                self.relink, "lua-custom-stock", ctype=STYLE_TYPE, name="Lua Custom", description="Stock controller",
                custom=True, controller="stock", style_id=60021, art_slots=1, kinds="ls", arts=[1, 190],
                dest=str(self.tmp),
            )
        self.assertEqual(rc, 0)
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                harness = self.tmp / "harness.lua"
                proc = subprocess.run([lua, str(harness), str(self.tmp / "lua-custom-stock")],
                                      capture_output=True, encoding="utf-8", timeout=30)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                data = self.run_mod(self.tmp / "lua-custom-stock")
                batch_json = data["registered"]
                assert isinstance(batch_json, dict)
                self.assertNotIn("controllers", batch_json)
                self.assertEqual(batch_json["styles"], [{
                    "id": 60021, "weapon": 7, "name": "Lua Custom", "details": "Stock controller",
                    "controller": "stock", "art_slots": 1, "arts": [1, 190],
                }])
                self.assertEqual(data["meta_kind"], "style_id")
                self.assertEqual(data["meta_id"], 60021)
                self.assertEqual(data["meta"], {
                    "id": "lua-custom-stock:style", "name": "Lua Custom", "style_id": 60021, "base": None,
                    "art_slots": 1, "arts": [1, 190], "kinds": [14], "custom": True,
                })
                self.assertEqual(data["claims"], ["style_id:60021"])

    def test_real_lua_registered_full_program_batch(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = create_content_mod(self.relink, "lua-custom-full", dest=str(self.tmp), **_full_custom_kwargs(
                name="Lua Full", description="Registered + moves", style_id=60022,
            ))
        self.assertEqual(rc, 0)
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                data = self.run_mod(self.tmp / "lua-custom-full")
                batch_json = data["registered"]
                assert isinstance(batch_json, dict)
                self.assertEqual(batch_json["controllers"], [{"id": 60022, "weapon": 0, "art_slots": 3, "input": "stock"}])
                self.assertEqual(len(batch_json["styles"]), 1)
                style = batch_json["styles"][0]
                self.assertEqual((style["id"], style["weapon"], style["name"], style["details"]), (60022, 0, "Lua Full", "Registered + moves"))
                self.assertEqual((style["controller"], style["art_slots"], style["arts"]), ("registered", 3, [1, 2, 3]))
                self.assertEqual(style["motion_banks"], ["player\\mot\\demo_extra"])
                self.assertEqual(style["sync"], 1)
                self.assertEqual(len(style["moves"]), 9)
                self.assertEqual(len(style["hunter_arts"]), 3)
                # Air, branch, next, sweep, projectile, art_cancel and hit fields survive the mhgu encoder.
                moves = {move["id"]: move for move in style["moves"]}
                self.assertEqual(moves[1]["button"], "x+a")
                self.assertTrue(moves[1]["steer"])
                self.assertEqual(moves[1]["art_cancel"], 20)
                self.assertEqual(moves[1]["branches"], [{"from": 15, "to": 28, "button": "x", "move_id": 2}])
                self.assertEqual(moves[2]["next"], 5)
                self.assertEqual(moves[2]["rate"], 110)
                self.assertEqual(moves[6]["air"], {"forward": 5.0, "vertical": 10.0, "gravity": 1.0})
                self.assertEqual(moves[7]["air"], {"forward": 0.0, "vertical": 0.0, "gravity": 1.0, "from_air": True})
                self.assertEqual(moves[8]["hits"][0]["projectile"], {
                    "hts": "player\\hit\\test_shot", "origin": [0.0, 10.0, 0.0],
                    "velocity": [0.0, 0.0, 30.0], "gravity": 0.1, "radius": 5.0,
                })
                self.assertEqual(len(moves[5]["hits"]), 4)
                self.assertEqual(moves[5]["hits"][1]["sweep"]["near"], {"direct": [0.0, 0.0, 10.0]})
                self.assertEqual(moves[5]["hits"][0]["sweep"]["rails"][0], [[-4.0, 0.0, 0.0], [-4.0, 0.0, 100.0]])
                self.assertEqual(style["hunter_arts"][1], {
                    "id": 1002, "name": "Lift", "cost": 10, "sp": {"template": 1, "cost": 30}, "move_id": 4,
                })
                self.assertEqual(data["meta"]["custom"], True)
                self.assertEqual(data["meta"]["style_id"], 60022)
                self.assertEqual(data["claims"], ["style_id:60022"])


if __name__ == "__main__":
    unittest.main()
