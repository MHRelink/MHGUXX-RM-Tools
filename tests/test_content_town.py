"""Tests for the custom offline town builder (``content new --type town`` / batch ``town``).

Portable tests use a fake Relink checkout (placeholder SDK ``lib/`` files and
a stub ``rmod_check.py``) and inspect the generated Lua/README and the exact
``towns`` batch JSON.  Optional real-checkout tests run the upstream
``rmod_check.py`` on generated mods and execute the generated ``main.lua``
against the real ``lib/mhgu.lua`` / ``lib/registry.lua`` / ``lib/content.lua``
with a mock ``rm`` host under Lua and/or LuaJIT.  They are skipped unless a
real checkout is found (``MHGUXX_RELINK`` / ``RMTOOL_TEST_REAL_RELINK`` or a
sibling checkout) and a ``lua`` / ``luajit`` binary is on ``PATH``.

Field rules are verified against ``runtime/gu/src/town.rs``
(``Manifest``/``prepare``), ``runtime/runtime_mod.c`` (``rm_host_town_key``),
and the upstream ``sdk/runtime-mod/examples/town/README.md``.  Note that the
archive root is ``romfs/nativeNX/arc/rtown/<mod_id>/<key>/`` (the API doc's
§5.3.8 shorthand ``rtown/<mod_id>/<key>/`` omits the ``arc/`` segment; see the
evidence document).

Temporary directories are created under ``$RMTOOL_TEST_TMP`` / ``$TMPDIR``
(the Makefile points it at ``.work/tmp``), never the system temp dir.
"""

from __future__ import annotations

import ast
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
    CONTENT_TYPES,
    TOWN_ASSET_ROOT,
    TOWN_BATCH_MAX_BYTES,
    TOWN_TYPE,
    ContentError,
    TownSpec,
    check_town_assets,
    create_content_mod,
    declaration,
    town_asset_relpaths,
    town_batch_json,
    town_batch_payload,
)
from rmtool.relink import RelinkRepo  # noqa: E402

_FAKE_STUB_CHECK = (
    "import os, sys\n"
    "sys.exit(int(os.environ.get('STUB_CHECK_RC', '0')))\n"
)

# Mock host harness executed by real Lua/LuaJIT.  Records every register_content
# call (towns go through a direct call; mhgu.finalize() adds its own batch for
# mixed mods) and supports a forced failure via TOWN_FAIL_REGISTER=1.
_LUA_HARNESS = r'''-- Minimal mock Relink host for generated town/town+content mods.
-- Usage: lua harness.lua <mod_dir>
local mod_dir = assert(arg[1], "usage: lua harness.lua <mod_dir>")
local calls, logs, log_errors, claims, metas, hooks = {}, {}, {}, {}, {}, {}
local fail = os.getenv("TOWN_FAIL_REGISTER") == "1"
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
        level = tostring(level); msg = tostring(msg)
        logs[#logs + 1] = level .. ": " .. msg
        if level == "error" then log_errors[#log_errors + 1] = msg end
    end,
    asset_read = read_file,
    AFTER = 1, BEFORE = 2, AROUND = 3,
    register_content = function(batch)
        if fail then return nil, "rejected for test" end
        calls[#calls + 1] = batch
        return true
    end,
    hook = function(target, phase, prio, fn)
        hooks[#hooks + 1] = tostring(target) .. ":" .. tostring(phase)
        return #hooks, nil
    end,
    hook_remove = function() return true end,
    content_claim = function(kind, id)
        claims[#claims + 1] = tostring(kind) .. ":" .. tostring(id)
        return true
    end,
    content_alloc = function(kind, first, last)
        claims[#claims + 1] = tostring(kind) .. ":" .. tostring(first)
        return first
    end,
    content_meta = function(kind, id, json)
        metas[#metas + 1] = tostring(kind) .. ":" .. tostring(id) .. "|" .. tostring(json)
        return true
    end,
    data_write = function(name)
        error("town/content mod must not write data files: " .. tostring(name))
    end,
}

local chunk, load_err = loadfile(mod_dir .. "/main.lua")
assert(chunk, "load main.lua failed: " .. tostring(load_err))
local ok, run_err = pcall(chunk)
if not ok then
    print("MAIN_ERROR=" .. tostring(run_err))
    os.exit(3)
end
assert(#log_errors == 0, "mhgu logged error(s): " .. table.concat(log_errors, " | "))

local finalized = false
for _, line in ipairs(logs) do
    if line:find("mhgu: finalized:", 1, true) then finalized = true end
end

print("HARNESS_OK")
print("CALLS=" .. #calls)
for index, body in ipairs(calls) do print("CALL" .. index .. "=" .. body) end
print("HOOKS=" .. #hooks)
print("CLAIMS=" .. table.concat(claims, ","))
print("METAS=" .. #metas)
print("FINALIZED=" .. (finalized and "1" or "0"))
for _, line in ipairs(logs) do print("HARNESS_LOG " .. line) end
'''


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


def _extract_town_payloads(main_lua: str) -> list[dict]:
    """Extract every direct ``rm.register_content(<json literal>)`` payload from generated Lua."""
    payloads: list[dict] = []
    for raw in re.findall(r"rm\.register_content\((\"(?:[^\"\\]|\\.)*\")\)", main_lua):
        payloads.append(json.loads(ast.literal_eval(raw)))
    return payloads


def _write_assets(base: Path, mod_id: str, key: str, *, npc: bool = False, prefix: tuple[str, ...] = ()) -> None:
    root = base.joinpath(*prefix, mod_id, key) if prefix else base / mod_id / key
    root.mkdir(parents=True, exist_ok=True)
    (root / "v.arc").write_bytes(b"v")
    (root / "a00.arc").write_bytes(b"a")
    if npc:
        (root / "npc.arc").write_bytes(b"n")


class TownBuilderTest(unittest.TestCase):
    """Portable tests against a fake Relink checkout."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-content-town-", dir=str(TMP_ROOT))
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
        self.last_stderr = ""

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def build(self, mod_id: str, **kwargs) -> int:
        kwargs.setdefault("dest", str(self.dest))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = create_content_mod(self.relink, mod_id, **kwargs)
        self.last_stdout = out.getvalue()
        self.last_stderr = err.getvalue()
        return rc

    def main_lua(self, mod_id: str) -> str:
        return (self.dest / mod_id / "main.lua").read_text(encoding="utf-8")

    def readme(self, mod_id: str) -> str:
        return (self.dest / mod_id / "README.md").read_text(encoding="utf-8")

    def assert_content_error(self, needle: str, mod_id: str = "bad-town", **kwargs) -> str:
        kwargs.setdefault("dest", str(self.dest))
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(self.relink, mod_id, **kwargs)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        self.assertFalse((self.dest / mod_id).exists(), "destination must not be created on validation error")
        return message

    def spec(self, name: str, entries: list[dict], **extra) -> Path:
        path = self.tmp / name
        path.write_text(json.dumps({"mod_id": "kit", "entries": entries, **extra}), encoding="utf-8")
        return path

    def read_spec_error(self, entries: list[dict], needle: str, **extra) -> str:
        path = self.spec("spec-error.json", entries, **extra)
        with self.assertRaises(ContentError) as ctx:
            batch.read_spec(path)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        return message

    # ------------------------------------------------------------------ constants / CLI help

    def test_town_type_and_help(self) -> None:
        self.assertEqual(TOWN_TYPE, "town")
        self.assertEqual(BUILDER_TYPES[-1], "town")
        self.assertEqual(CONTENT_TYPES, ("item", "armor", "weapon", "style"))
        self.assertEqual(TOWN_ASSET_ROOT, "romfs/nativeNX/arc/rtown")
        self.assertEqual(TOWN_BATCH_MAX_BYTES, 1 << 20)
        for args, needles in (
            (
                ["content", "new", "--help"],
                [
                    "town", "--town-key", "--key", "--carrier", "--npc", "--assets-dir",
                    "romfs/nativeNX/arc/rtown", "presence only",
                ],
            ),
            (
                ["content", "batch", "--help"],
                [
                    "Additional type: town", "key/name/carrier/npc", "assets_dir", "--assets-dir",
                    "romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]}",
                ],
            ),
        ):
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "rmtool", *args],
                cwd=REPO, capture_output=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = " ".join(proc.stdout.split())
            for needle in needles:
                self.assertIn(needle, text, proc.stdout)

    # ------------------------------------------------------------------ single town declaration / Lua / README

    def test_declaration_and_payload_shape(self) -> None:
        entry = declaration("demo", ctype="town", town_key="terrace", name="Azure Terrace", carrier=1)
        self.assertEqual(entry.ctype, TOWN_TYPE)
        self.assertEqual(entry.key, "demo:town")
        self.assertIsNone(entry.native_id)
        self.assertEqual(entry.mode, "native")
        self.assertEqual(entry.town, TownSpec(key="terrace", name="Azure Terrace", carrier=1, npc=False))
        self.assertEqual(entry.name, ("Azure Terrace", {}))
        self.assertEqual(entry.description, ("", {}))
        self.assertEqual(entry.native_rows, ())
        self.assertIsNone(entry.content_id)
        payload, encoded = town_batch_json([entry.town])
        self.assertEqual(payload, {"towns": [{"key": "terrace", "name": "Azure Terrace", "carrier": 1}]})
        self.assertEqual(encoded, '{"towns":[{"key":"terrace","name":"Azure Terrace","carrier":1}]}')
        payload, encoded = town_batch_json([TownSpec("port", "Port", 3, True)])
        self.assertEqual(payload, {"towns": [{"key": "port", "name": "Port", "carrier": 3, "npc": True}]})
        self.assertEqual(encoded, '{"towns":[{"key":"port","name":"Port","carrier":3,"npc":true}]}')
        self.assertEqual(town_batch_payload([TownSpec("_a-1", "X", 2, False)]), {"towns": [{"key": "_a-1", "name": "X", "carrier": 2}]})
        self.assertEqual(
            town_asset_relpaths(TownSpec("terrace", "Azure Terrace", 1, False), "demo"),
            (
                "romfs/nativeNX/arc/rtown/demo/terrace/v.arc",
                "romfs/nativeNX/arc/rtown/demo/terrace/a00.arc",
            ),
        )
        self.assertEqual(
            town_asset_relpaths(TownSpec("port", "Port", 3, True), "demo"),
            (
                "romfs/nativeNX/arc/rtown/demo/port/v.arc",
                "romfs/nativeNX/arc/rtown/demo/port/a00.arc",
                "romfs/nativeNX/arc/rtown/demo/port/npc.arc",
            ),
        )

    def test_content_new_town_builds_standalone_mod(self) -> None:
        rc = self.build("town-demo", ctype="town", town_key="terrace", name="Azure Terrace", carrier=1)
        self.assertEqual(rc, 0, self.last_stdout + self.last_stderr)
        mod_dir = self.dest / "town-demo"
        self.assertEqual(sorted(p.name for p in mod_dir.iterdir()), ["README.md", "main.lua", "mod.ini"])
        self.assertFalse((mod_dir / "lib").exists(), "town-only mods must not bundle mhgu libs")
        self.assertFalse((mod_dir / "romfs").exists(), "the builder must never create/fake ARC assets")
        self.assertIn(
            "created " + str(mod_dir)
            + " (town content mod; full key=town-demo/terrace, carrier=1, npc=false; assets unchecked)",
            self.last_stdout,
        )
        self.assertIn("warning: private town archives were not checked; place v.arc and a00.arc under", self.last_stdout)
        self.assertIn("town-demo/romfs/nativeNX/arc/rtown/town-demo/terrace/", self.last_stdout)
        self.assertEqual(self.last_stderr, "")
        main = self.main_lua("town-demo")
        self.assertEqual(_extract_town_payloads(main), [{"towns": [{"key": "terrace", "name": "Azure Terrace", "carrier": 1}]}])
        self.assertIn("rm.register_content(", main)
        self.assertNotIn("mhgu", main)
        self.assertNotIn("mhgu.finalize()", main)
        self.assertNotIn("rm.content_meta", main)
        self.assertNotIn("rm.content_claim", main)
        self.assertNotIn("rm.content_id", main)
        self.assertNotIn("local mhgu", main)
        self.assertIn("if not towns_ok then", main)
        self.assertIn("error(\"towns content batch rejected: \" .. tostring(towns_err), 0)", main)
        readme = self.readme("town-demo")
        for needle in (
            "Generated by `rmtool content new` (town). Directory: `town-demo`.",
            "`main.lua`: custom town registration via `rm.register_content(...)`",
            "`lib/`: not bundled",
            "- Full town key: `town-demo/terrace`",
            "- Display name: `Azure Terrace`",
            "- Carrier: `1` (retail village template 1..4; 1 = Bherna; 5 = Palico Ranch is not accepted",
            "- NPC archive: not set (`npc` omitted -> GU default false); `npc.arc` is not required.",
            "## Custom town archives",
            "romfs/nativeNX/arc/rtown/town-demo/terrace/v.arc",
            "romfs/nativeNX/arc/rtown/town-demo/terrace/a00.arc",
            "The builder never creates or copies ARC files.",
            "Missing files reject the batch at registration",
            "does not add an F1 travel menu or native request code",
            "rm_native_town_request_v1",
            "`[rm] register_content <id>: registered (rc=0)`",
            "No content key, catalog `content_id` or `content_meta` is emitted",
        ):
            self.assertIn(needle, readme)
        # npc.arc is only mentioned as "not required", never as a required path.
        self.assertNotIn("romfs/nativeNX/arc/rtown/town-demo/terrace/npc.arc", readme)
        self.assertIn("kind = lua", (mod_dir / "mod.ini").read_text(encoding="utf-8"))

    def test_content_new_carrier_and_npc_and_key_alias(self) -> None:
        rc = self.build("port-town", ctype="town", town_key="port", name='Port "Harbor" \\ 蓝', carrier=3, npc=True)
        self.assertEqual(rc, 0, self.last_stdout + self.last_stderr)
        self.assertIn("carrier=3, npc=true; assets unchecked", self.last_stdout)
        self.assertIn("v.arc and a00.arc and npc.arc under", self.last_stdout)
        main = self.main_lua("port-town")
        self.assertEqual(
            _extract_town_payloads(main),
            [{"towns": [{"key": "port", "name": 'Port "Harbor" \\ 蓝', "carrier": 3, "npc": True}]}],
        )
        readme = self.readme("port-town")
        self.assertIn("romfs/nativeNX/arc/rtown/port-town/port/v.arc", readme)
        self.assertIn("romfs/nativeNX/arc/rtown/port-town/port/a00.arc", readme)
        self.assertIn("romfs/nativeNX/arc/rtown/port-town/port/npc.arc", readme)
        self.assertIn("npc = true` -> `npc.arc` is required", readme)
        # Carrier 1 also works; npc omitted/defaults false.
        rc = self.build("carrier-one", ctype="town", town_key="terrace", name="Azure Terrace", carrier=1)
        self.assertEqual(rc, 0, self.last_stdout + self.last_stderr)
        self.assertEqual(
            _extract_town_payloads(self.main_lua("carrier-one")),
            [{"towns": [{"key": "terrace", "name": "Azure Terrace", "carrier": 1}]}],
        )

    def test_town_name_and_key_boundaries(self) -> None:
        # 79 UTF-8 bytes is accepted, 80 is rejected (Rust name.len() >= 80).
        self.assertEqual(self.build("name-ascii-79", ctype="town", town_key="t", name="x" * 79, carrier=1), 0)
        self.assert_content_error(
            "80 UTF-8 bytes exceeds the 79-byte limit",
            mod_id="name-ascii-80", ctype="town", town_key="t", name="x" * 80, carrier=1,
        )
        self.assertEqual(self.build("name-utf8-79", ctype="town", town_key="t", name="蓝" * 26 + "a", carrier=1), 0)
        self.assert_content_error(
            "80 UTF-8 bytes exceeds the 79-byte limit",
            mod_id="name-utf8-80", ctype="town", town_key="t", name="蓝" * 26 + "ab", carrier=1,
        )
        # Leading/trailing spaces are allowed as long as the name is not all whitespace.
        self.assertEqual(self.build("name-spaces", ctype="town", town_key="t", name="  Azure  ", carrier=1), 0)
        self.assert_content_error("must not be blank", mod_id="name-blank", ctype="town", town_key="t", name="   ", carrier=1)
        self.assert_content_error("must not be blank", mod_id="name-empty", ctype="town", town_key="t", name="", carrier=1)
        # Key 1..31 bytes of [a-z0-9_-]; 32 bytes and other characters are rejected.
        self.assertEqual(self.build("key-1", ctype="town", town_key="a", name="A", carrier=1), 0)
        self.assertEqual(self.build("key-31", ctype="town", town_key="a" * 31, name="A", carrier=1), 0)
        self.assertEqual(self.build("key-chars", ctype="town", town_key="-a_0-z", name="A", carrier=1), 0)
        for bad in ("", "a" * 32, "Terrace", "a b", "a/b", "a.b", "a:b", "蓝", "a\nb"):
            with self.subTest(key=bad):
                self.assert_content_error(
                    "invalid town key" if bad != "" else "invalid town key",
                    mod_id="key-bad", ctype="town", town_key=bad, name="A", carrier=1,
                )
        # Full key <mod_id>/<key> must stay under 96 bytes (GU snprintf guard);
        # the builder's mod-id limit (48) normally makes this unreachable.
        self.assertEqual(declaration("m" * 63, ctype="town", town_key="a" * 31, name="A", carrier=1).town.key, "a" * 31)
        with self.assertRaises(ContentError) as ctx:
            declaration("m" * 64, ctype="town", town_key="a" * 31, name="A", carrier=1)
        self.assertIn("full key", str(ctx.exception))
        self.assertIn("under 96 bytes", str(ctx.exception))

    def test_town_validation_errors(self) -> None:
        cases: list[tuple[str, dict, str]] = [
            ("carrier 5", dict(ctype="town", town_key="t", name="A", carrier=5), "invalid town carrier 5"),
            ("carrier 0", dict(ctype="town", town_key="t", name="A", carrier=0), "invalid town carrier 0"),
            ("carrier -1", dict(ctype="town", town_key="t", name="A", carrier=-1), "invalid town carrier -1"),
            ("carrier bool", dict(ctype="town", town_key="t", name="A", carrier=True), "carrier must be an integer 1..4"),
            ("carrier str", dict(ctype="town", town_key="t", name="A", carrier="1"), "carrier must be an integer 1..4"),
            ("name newline", dict(ctype="town", town_key="t", name="A\nB", carrier=1), "control character(s) U+000A"),
            ("name C1", dict(ctype="town", town_key="t", name="A\x85B", carrier=1), "control character(s) U+0085"),
            ("name DEL", dict(ctype="town", town_key="t", name="A\x7fB", carrier=1), "control character(s) U+007F"),
            ("name NUL", dict(ctype="town", town_key="t", name="A\x00B", carrier=1), "NUL/control characters are not allowed"),
            ("name non-str", dict(ctype="town", town_key="t", name=5, carrier=1), "invalid town name"),
            ("npc int", dict(ctype="town", town_key="t", name="A", carrier=1, npc=1), "npc must be a boolean"),
            ("npc str", dict(ctype="town", town_key="t", name="A", carrier=1, npc="true"), "npc must be a boolean"),
            ("missing key", dict(ctype="town", name="A", carrier=1), "missing required field(s): key"),
            ("missing name", dict(ctype="town", town_key="t", carrier=1), "missing required field(s): name"),
            ("missing carrier", dict(ctype="town", town_key="t", name="A"), "missing required field(s): carrier"),
            ("id", dict(ctype="town", town_key="t", name="A", carrier=1, native_id=3), "--id is not a native row ID for town"),
            ("content_key", dict(ctype="town", town_key="t", name="A", carrier=1, content_key="kit:town"), "--content-key is not used for town"),
            ("metadata", dict(ctype="town", town_key="t", name="A", carrier=1, metadata={"content_id": 0x7001}), "towns have no catalog metadata"),
            ("native", dict(ctype="town", town_key="t", name="A", carrier=1, native={"key": "t"}), "towns have no catalog metadata"),
            ("description", dict(ctype="town", town_key="t", name="A", carrier=1, description="desc"), "towns have no description field"),
            ("name_locales", dict(ctype="town", town_key="t", name="A", carrier=1, name_locales={"en": "A"}), "--name-locale/--description-locale are not supported"),
            ("effects", dict(ctype="town", town_key="t", name="A", carrier=1, effects=["kit:x"]), "--effects/--traits are only valid with --type armor or --type weapon"),
            ("template", dict(ctype="town", town_key="t", name="A", carrier=1, template="mhgu:particle"), "--template/--preset/--params are only valid with --type effect_preset or --type trait_preset"),
            ("custom", dict(ctype="town", town_key="t", name="A", carrier=1, custom=True), "--custom/--controller"),
            ("controller", dict(ctype="town", town_key="t", name="A", carrier=1, controller="stock"), "--custom/--controller"),
        ]
        for label, kwargs, needle in cases:
            with self.subTest(label=label):
                self.assert_content_error(needle, mod_id="bad-town", **kwargs)

    def test_town_unknown_fields_rejected_in_batch(self) -> None:
        base = {"type": "town", "key": "port", "name": "Port", "carrier": 1}
        for extra in (
            {"id": 1},
            {"content_key": "kit:town"},
            {"description": "x"},
            {"content_id": 0x7001},
            {"native": {"key": "port"}},
            {"effects": []},
            {"town_key": "port"},
            {"npc": True, "extra": 1},
        ):
            with self.subTest(extra=extra):
                if "id" in extra:
                    needle = "town entries have no native integer id field"
                else:
                    field = sorted(set(extra) - {"npc"})[0]
                    needle = f"unknown field(s): {field}"
                self.read_spec_error([{**base, **extra}], needle)

    # ------------------------------------------------------------------ batch merging / combination

    def test_batch_merges_multiple_towns_into_one_batch(self) -> None:
        entries = [
            {"type": "town", "key": "port", "name": "Port Town", "carrier": 3, "npc": True},
            {"type": "town", "key": "terrace", "name": "Azure Terrace", "carrier": 1},
        ]
        spec = self.spec("towns.json", entries)
        metadata, declarations = batch.read_spec(spec)
        self.assertEqual(metadata, {"mod_id": "kit"})
        self.assertEqual(
            [(e.ctype, e.key, e.town) for e in declarations],
            [
                (TOWN_TYPE, "kit:town/1", TownSpec("port", "Port Town", 3, True)),
                (TOWN_TYPE, "kit:town/2", TownSpec("terrace", "Azure Terrace", 1, False)),
            ],
        )
        report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        mod_dir = self.tmp / "out" / "kit"
        self.assertFalse((mod_dir / "lib").exists())
        main = (mod_dir / "main.lua").read_text(encoding="utf-8")
        self.assertEqual(
            _extract_town_payloads(main),
            [
                {
                    "towns": [
                        {"key": "port", "name": "Port Town", "carrier": 3, "npc": True},
                        {"key": "terrace", "name": "Azure Terrace", "carrier": 1},
                    ]
                }
            ],
        )
        self.assertEqual(main.count("rm.register_content("), 1, "all towns must merge into one batch JSON")
        readme = (mod_dir / "README.md").read_text(encoding="utf-8")
        self.assertIn("- town `kit/port` (custom GU town; carrier `3`, npc `true`; direct `rm.register_content` `towns` batch", readme)
        self.assertIn("- town `kit/terrace` (custom GU town; carrier `1`, npc `false`; direct `rm.register_content` `towns` batch", readme)
        self.assertIn("romfs/nativeNX/arc/rtown/kit/port/npc.arc", readme)
        self.assertIn("romfs/nativeNX/arc/rtown/kit/terrace/v.arc", readme)
        self.assertEqual(
            report["entries"],
            [
                {
                    "type": "town", "id": None, "content_key": "kit:town/1", "mode": "native",
                    "town_key": "port", "full_key": "kit/port", "carrier": 3, "npc": True,
                },
                {
                    "type": "town", "id": None, "content_key": "kit:town/2", "mode": "native",
                    "town_key": "terrace", "full_key": "kit/terrace", "carrier": 1, "npc": False,
                },
            ],
        )
        self.assertEqual(
            report["assets"],
            {
                "checked": False,
                "required": [
                    {
                        "full_key": "kit/port", "town_key": "port", "carrier": 3, "npc": True,
                        "files": [
                            "romfs/nativeNX/arc/rtown/kit/port/v.arc",
                            "romfs/nativeNX/arc/rtown/kit/port/a00.arc",
                            "romfs/nativeNX/arc/rtown/kit/port/npc.arc",
                        ],
                    },
                    {
                        "full_key": "kit/terrace", "town_key": "terrace", "carrier": 1, "npc": False,
                        "files": [
                            "romfs/nativeNX/arc/rtown/kit/terrace/v.arc",
                            "romfs/nativeNX/arc/rtown/kit/terrace/a00.arc",
                        ],
                    },
                ],
            },
        )

    def test_batch_duplicate_town_key_rejected(self) -> None:
        self.read_spec_error(
            [
                {"type": "town", "key": "port", "name": "First", "carrier": 1},
                {"type": "town", "key": "port", "name": "Second", "carrier": 2},
            ],
            "duplicate town key 'port' (full key kit/port) with entries[0]",
        )
        with self.assertRaises(ContentError) as ctx:
            town_batch_json([TownSpec("port", "A", 1), TownSpec("port", "B", 2)], mod_id="kit")
        self.assertIn("duplicate town key 'port' (full key kit/port)", str(ctx.exception))
        # Same local key under different entries is rejected before generation; no output.
        spec = self.spec(
            "dup.json",
            [
                {"type": "town", "key": "port", "name": "First", "carrier": 1},
                {"type": "town", "key": "port", "name": "Second", "carrier": 2},
            ],
        )
        out = self.tmp / "dup-out"
        with self.assertRaises(ContentError):
            batch._build(self.relink, spec, out)
        self.assertFalse(out.exists())

    def test_batch_mixed_town_and_item_uses_separate_register_calls(self) -> None:
        entries = [
            {"type": "town", "key": "terrace", "name": "Azure Terrace", "carrier": 1},
            {"type": "item", "id": 5301, "name": "Workshop Seal"},
        ]
        spec = self.spec("mixed.json", entries)
        report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        mod_dir = self.tmp / "out" / "kit"
        self.assertTrue((mod_dir / "lib" / "mhgu.lua").is_file())
        main = (mod_dir / "main.lua").read_text(encoding="utf-8")
        self.assertIn("local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()", main)
        self.assertIn('mhgu.item("kit:item/5301"', main)
        town_payloads = _extract_town_payloads(main)
        self.assertEqual(town_payloads, [{"towns": [{"key": "terrace", "name": "Azure Terrace", "carrier": 1}]}])
        # Direct town batch is emitted before mhgu.finalize(); the item is declared earlier via mhgu.
        self.assertLess(main.index('mhgu.item("kit:item/5301"'), main.index("rm.register_content("))
        self.assertLess(main.index("rm.register_content("), main.rindex("\nmhgu.finalize()\n"))
        self.assertTrue(main.rstrip().endswith("mhgu.finalize()"))
        readme = (mod_dir / "README.md").read_text(encoding="utf-8")
        self.assertIn("custom towns are submitted earlier as a separate direct `rm.register_content` batch", readme)
        self.assertIn("- item `kit:item/5301` (native ID `5301`)", readme)
        self.assertIn("- town `kit/terrace` (custom GU town; carrier `1`, npc `false`; direct `rm.register_content` `towns` batch", readme)
        self.assertIn("Mixed batch: the `towns` batch is a separate direct `rm.register_content` call emitted before `mhgu.finalize()`", readme)
        self.assertEqual([e["type"] for e in report["entries"]], ["town", "item"])
        self.assertEqual(report["entries"][0]["full_key"], "kit/terrace")

    def test_existing_non_town_outputs_unaffected(self) -> None:
        rc = self.build("item-demo", ctype="item", native_id=5301, name="Seal")
        self.assertEqual(rc, 0, self.last_stdout + self.last_stderr)
        main = self.main_lua("item-demo")
        self.assertIn("local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()", main)
        self.assertNotIn("towns", main)
        self.assertNotIn("rm.register_content(", main)
        self.assertTrue((self.dest / "item-demo" / "lib" / "mhgu.lua").is_file())
        self.assertIn("created " + str(self.dest / "item-demo"), self.last_stdout)
        self.assertNotIn("town archives", self.last_stdout)
        # Town-only CLI flags are rejected for other types.
        for flag, value in (("--key", "town"), ("--carrier", "1")):
            with self.subTest(flag=flag):
                self.assert_content_error(
                    "only valid with --type town", mod_id="item-flags", ctype="item", native_id=5301, name="Seal",
                    **({"town_key": "town"} if flag == "--key" else {"carrier": 1}),
                )
        self.assert_content_error("--assets-dir/assets_dir is only valid with --type town", mod_id="item-assets", ctype="item", native_id=5301, name="Seal", assets_dir=str(self.tmp))

    # ------------------------------------------------------------------ assets check

    def test_assets_dir_layouts_and_report(self) -> None:
        town = TownSpec("terrace", "Azure Terrace", 1, False)
        # Build each accepted assets_dir layout explicitly and check the layout
        # name + mod-root-relative files reported by check_town_assets.
        layouts: list[tuple[str, str, tuple[str, ...]]] = [
            # label, rel files under assets_dir
            ("mod root", "mod-root", ("romfs/nativeNX/arc/rtown/kit/terrace/v.arc", "romfs/nativeNX/arc/rtown/kit/terrace/a00.arc")),
            ("romfs", "romfs", ("nativeNX/arc/rtown/kit/terrace/v.arc", "nativeNX/arc/rtown/kit/terrace/a00.arc")),
            ("nativeNX", "nativeNX", ("arc/rtown/kit/terrace/v.arc", "arc/rtown/kit/terrace/a00.arc")),
            ("arc", "arc", ("rtown/kit/terrace/v.arc", "rtown/kit/terrace/a00.arc")),
            ("rtown", "rtown", ("kit/terrace/v.arc", "kit/terrace/a00.arc")),
            ("mod folder", "mod-folder", ("terrace/v.arc", "terrace/a00.arc")),
            ("town folder", "town-folder", ("v.arc", "a00.arc")),
        ]
        for layout, folder, rel_files in layouts:
            with self.subTest(layout=layout):
                # Each layout's root is <tmp>/layout-<folder>; build the exact
                # required files under it.
                assets_dir = self.tmp / f"layout-{folder}"
                for rel in rel_files:
                    target = assets_dir / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"x")
                report = check_town_assets(assets_dir, "kit", [town])
                self.assertTrue(report["checked"])
                self.assertEqual(report["layout"], layout)
                self.assertEqual(report["dir"], str(assets_dir.resolve()))
                self.assertEqual(report["towns"][0]["files"], list(rel_files))
                for rel in report["towns"][0]["files"]:
                    self.assertTrue((assets_dir / rel).is_file(), rel)

    def test_assets_check_missing_files_and_npc(self) -> None:
        stage = self.tmp / "stage"
        _write_assets(stage / "romfs/nativeNX/arc/rtown", "kit", "port", npc=True)
        town_npc = TownSpec("port", "Port", 3, True)
        town_plain = TownSpec("port", "Port", 3, False)
        report = check_town_assets(stage, "kit", [town_npc])
        self.assertEqual(
            report["towns"][0]["files"],
            [
                "romfs/nativeNX/arc/rtown/kit/port/v.arc",
                "romfs/nativeNX/arc/rtown/kit/port/a00.arc",
                "romfs/nativeNX/arc/rtown/kit/port/npc.arc",
            ],
        )
        (stage / "romfs/nativeNX/arc/rtown/kit/port/npc.arc").unlink()
        with self.assertRaises(ContentError) as ctx:
            check_town_assets(stage, "kit", [town_npc])
        message = str(ctx.exception)
        self.assertIn("missing required private town archive(s)", message)
        self.assertIn("kit/port/npc.arc", message)
        self.assertIn("Affected town(s): `kit/port`", message)
        # npc=false ignores the missing npc.arc.
        self.assertEqual(check_town_assets(stage, "kit", [town_plain])["towns"][0]["files"], [
            "romfs/nativeNX/arc/rtown/kit/port/v.arc",
            "romfs/nativeNX/arc/rtown/kit/port/a00.arc",
        ])
        # Empty files satisfy the presence-only check (host also checks existence only).
        (stage / "romfs/nativeNX/arc/rtown/kit/port/v.arc").write_bytes(b"")
        self.assertTrue(check_town_assets(stage, "kit", [town_plain])["checked"])
        # Missing v.arc is reported.
        (stage / "romfs/nativeNX/arc/rtown/kit/port/v.arc").unlink()
        with self.assertRaises(ContentError) as ctx:
            check_town_assets(stage, "kit", [town_plain])
        self.assertIn("v.arc", str(ctx.exception))
        # Non-directory/missing/empty dir errors.
        existing_file = stage / "romfs/nativeNX/arc/rtown/kit/port/a00.arc"
        for bad, needle in (
            (self.tmp / "nope", "does not exist"),
            (existing_file, "is not a directory"),
            ("", "must name a directory"),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ContentError) as ctx:
                    check_town_assets(bad, "kit", [town_plain])
                self.assertIn(needle, str(ctx.exception))
        with self.assertRaises(ContentError) as ctx:
            check_town_assets(stage, "kit", [])
        self.assertIn("only valid when entries include at least one town", str(ctx.exception))

    def test_content_new_assets_dir_checks_and_failure_creates_nothing(self) -> None:
        stage = self.tmp / "town-assets"
        _write_assets(stage, "town-assets", "terrace", prefix=("romfs", "nativeNX", "arc", "rtown"))
        # npc.arc is required for npc=true and was not created by _write_assets(npc=False).
        with self.assertRaises(ContentError) as ctx:
            self.build(
                "town-assets", ctype="town", town_key="terrace", name="Azure Terrace", carrier=3,
                npc=True, assets_dir=str(stage),
            )
        self.assertIn("missing required private town archive(s)", str(ctx.exception))
        self.assertIn("town-assets/terrace/npc.arc", str(ctx.exception))
        self.assertFalse((self.dest / "town-assets").exists())
        # Create npc.arc and retry.
        (stage / "romfs/nativeNX/arc/rtown/town-assets/terrace/npc.arc").write_bytes(b"n")
        rc = self.build(
            "town-assets", ctype="town", town_key="terrace", name="Azure Terrace", carrier=3,
            npc=True, assets_dir=str(stage),
        )
        self.assertEqual(rc, 0, self.last_stdout + self.last_stderr)
        self.assertIn("assets ok: 3 file(s) under mod root layout", self.last_stdout)
        self.assertNotIn("warning: private town archives were not checked", self.last_stdout)
        # Missing assets -> error before any mod dir is written.
        with self.assertRaises(ContentError) as ctx:
            self.build("town-missing", ctype="town", town_key="terrace", name="Azure Terrace", carrier=1, assets_dir=str(stage))
        self.assertIn("missing required private town archive(s)", str(ctx.exception))
        self.assertIn("town-missing/terrace/v.arc", str(ctx.exception))
        self.assertFalse((self.dest / "town-missing").exists())

    def test_batch_assets_dir_and_cli_override(self) -> None:
        stage = self.tmp / "base-assets"
        _write_assets(stage / "romfs/nativeNX/arc/rtown", "kit", "terrace", npc=False)
        entries = [{"type": "town", "key": "terrace", "name": "Azure Terrace", "carrier": 1}]
        # top-level assets_dir in the spec
        spec = self.spec("assets.json", entries, assets_dir=str(stage))
        report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["assets"]["checked"])
        self.assertEqual(report["assets"]["layout"], "mod root")
        self.assertEqual(report["assets"]["towns"][0]["full_key"], "kit/terrace")
        # CLI override: a bad spec assets_dir is ignored when the explicit good dir is passed.
        bad_spec = self.spec("assets-bad.json", entries, assets_dir=str(self.tmp / "missing-assets"))
        report = batch._build(self.relink, bad_spec, self.tmp / "out2", assets_dir=str(stage))
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["assets"]["checked"])
        # assets_dir without towns is rejected.
        item_spec = self.spec("item-only.json", [{"type": "item", "id": 5301, "name": "Seal"}], assets_dir=str(stage))
        with self.assertRaises(ContentError) as ctx:
            batch._build(self.relink, item_spec, self.tmp / "out3")
        self.assertIn("only valid when entries include at least one town", str(ctx.exception))
        self.assertFalse((self.tmp / "out3").exists())

    # ------------------------------------------------------------------ limits / edge cases

    def test_town_batch_size_limit(self) -> None:
        # 8500 max-ish rows exceeds the host's 1 MiB per-batch limit.
        many = [TownSpec(key=f"{i:031d}", name="x" * 79, carrier=1) for i in range(8500)]
        with self.assertRaises(ContentError) as ctx:
            town_batch_json(many, mod_id="kit")
        message = str(ctx.exception)
        self.assertIn("at most 1048576 bytes", message)
        self.assertIn("1 MiB", message)
        # A normal small batch is far below the limit.
        self.assertEqual(len(town_batch_json([TownSpec("a", "A", 1)], mod_id="kit")[1]), len('{"towns":[{"key":"a","name":"A","carrier":1}]}'))

    def test_assets_dir_relative_and_absolute_paths(self) -> None:
        stage = self.tmp / "rel-assets"
        _write_assets(stage / "romfs/nativeNX/arc/rtown", "kit", "terrace", npc=False)
        report = check_town_assets(str(stage), "kit", [TownSpec("terrace", "T", 1, False)])
        self.assertTrue(report["checked"])
        self.assertTrue(Path(report["dir"]).is_absolute())

    # ------------------------------------------------------------------ CLI end-to-end

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        env = dict(
            os.environ,
            TMPDIR=str(TMP_ROOT),
            RMTOOL_TEST_TMP=str(TMP_ROOT),
            PYTHONDONTWRITEBYTECODE="1",
        )
        return subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", *args],
            cwd=REPO, env=env, capture_output=True, encoding="utf-8",
        )

    def test_cli_content_new_town(self) -> None:
        proc = self.run_cli(
            "content", "new", "cli-town", "--type", "town", "--key", "terrace",
            "--name", "Azure Terrace", "--carrier", "1",
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(
            "created " + str(self.dest / "cli-town")
            + " (town content mod; full key=cli-town/terrace, carrier=1, npc=false; assets unchecked)",
            proc.stdout,
        )
        self.assertIn("warning: private town archives were not checked", proc.stdout)
        self.assertEqual(proc.stderr, "")
        main = (self.dest / "cli-town" / "main.lua").read_text(encoding="utf-8")
        self.assertEqual(
            _extract_town_payloads(main),
            [{"towns": [{"key": "terrace", "name": "Azure Terrace", "carrier": 1}]}],
        )
        # --town-key spelling, --npc and --assets-dir.
        stage = self.tmp / "cli-assets"
        _write_assets(stage / "romfs/nativeNX/arc/rtown", "cli-town-npc", "port", npc=True)
        proc = self.run_cli(
            "content", "new", "cli-town-npc", "--type", "town", "--town-key", "port",
            "--name", "Port Town", "--carrier", "3", "--npc", "--assets-dir", str(stage),
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("carrier=3, npc=true; assets ok: 3 file(s) under mod root layout", proc.stdout)
        self.assertNotIn("warning: private town archives were not checked", proc.stdout)
        main = (self.dest / "cli-town-npc" / "main.lua").read_text(encoding="utf-8")
        self.assertEqual(
            _extract_town_payloads(main),
            [{"towns": [{"key": "port", "name": "Port Town", "carrier": 3, "npc": True}]}],
        )
        # --assets-dir missing npc.arc exits 2 without writing the mod dir.
        (stage / "romfs/nativeNX/arc/rtown/cli-town-npc/port/npc.arc").unlink()
        proc = self.run_cli(
            "content", "new", "cli-town-npc-missing", "--type", "town", "--town-key", "port",
            "--name", "Port Town", "--carrier", "3", "--npc", "--assets-dir", str(stage),
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("missing required private town archive(s)", proc.stderr)
        self.assertIn("cli-town-npc-missing/port/npc.arc", proc.stderr)
        self.assertFalse((self.dest / "cli-town-npc-missing").exists())

    def test_cli_content_new_town_errors(self) -> None:
        base = [
            "content", "new", "cli-bad", "--type", "town", "--key", "terrace",
            "--name", "Azure Terrace", "--carrier", "1",
            "--dest", str(self.dest), "--relink", str(self.relink_root),
        ]
        cases: list[tuple[list[str], str]] = [
            (["content", "new", "cli-bad", "--type", "town", "--name", "A", "--carrier", "1",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--town-key (or --key) is required for --type town"),
            (["content", "new", "cli-bad", "--type", "town", "--key", "terrace", "--name", "A",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--carrier is required for --type town"),
            (["content", "new", "cli-bad", "--type", "town", "--key", "terrace", "--carrier", "1",
              "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--name is required for --type town"),
            (base + ["--content-key", "kit:town"], "--content-key is not used for town"),
            (["content", "new", "cli-bad", "--type", "town", "--id", "5", "--key", "terrace",
              "--name", "A", "--carrier", "1", "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "--id is not a native row ID for town"),
            (base + ["--meta", "content_id=0x7001"], "--meta/--content-id are not supported for --type town"),
            (base + ["--content-id", "0x7001"], "--meta/--content-id are not supported for --type town"),
            (base + ["--description", "desc"], "--description is not supported for --type town"),
            (base + ["--name-locale", "en=A"], "--name-locale/--description-locale are not supported"),
            (base + ["--native"], "--native is not used for --type town"),
            (base + ["--effects", "kit:x"], "--effects/--traits are only valid with --type armor or --type weapon"),
            (base + ["--template", "mhgu:particle"], "--template/--preset/--params are only valid with --type effect_preset or --type trait_preset"),
            (base + ["--amulet-file", "x.json"], "--amulet-file is only valid with --type amulet"),
            (base + ["--controller", "stock"], "--controller/--controller-input/--moves-file/--hunter-arts-file/--motion-banks/--sync are only valid with --type style"),
            (base + ["--moves-file", "m.json"], "--controller/--controller-input/--moves-file/--hunter-arts-file/--motion-banks/--sync are only valid with --type style"),
            (base + ["--quest-id", "10000001"], "not valid with --type town"),
            (base + ["--category", "hub"], "not valid with --type town"),
            (base + ["--prowler"], "not valid with --type town"),
            (["content", "new", "cli-bad", "--type", "town", "--key", "terrace", "--name", "A",
              "--carrier", "5", "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "invalid town carrier 5"),
            (["content", "new", "cli-bad", "--type", "town", "--key", "terrace", "--name", "",
              "--carrier", "1", "--dest", str(self.dest), "--relink", str(self.relink_root)],
             "must not be blank"),
        ]
        for args, needle in cases:
            with self.subTest(needle=needle):
                shutil.rmtree(self.dest / "cli-bad", ignore_errors=True)
                proc = self.run_cli(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn(needle, proc.stderr)
                self.assertFalse((self.dest / "cli-bad").exists())
        # Town-only flags on another type.
        for extra in (["--key", "terrace"], ["--carrier", "1"], ["--npc"], ["--assets-dir", str(self.tmp)]):
            with self.subTest(extra=extra):
                proc = self.run_cli(
                    "content", "new", "cli-item-flags", "--type", "item", "--id", "5301", "--name", "Seal",
                    "--dest", str(self.dest), "--relink", str(self.relink_root), *extra,
                )
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("only valid with --type town", proc.stderr)
                self.assertFalse((self.dest / "cli-item-flags").exists())

    def test_cli_content_batch_town_and_assets(self) -> None:
        entries = [
            {"type": "town", "key": "port", "name": "Port Town", "carrier": 3, "npc": True},
            {"type": "town", "key": "terrace", "name": "Azure Terrace", "carrier": 1},
        ]
        spec = self.spec("cli-towns.json", entries)
        out = self.tmp / "cli-out"
        proc = self.run_cli(
            "content", "batch", str(spec), "--out", str(out), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("created " + str(out / "kit") + " (2 registrations)", proc.stdout)
        self.assertIn("warning: private town archives were not checked; required paths", proc.stdout)
        self.assertIn("kit/port: romfs/nativeNX/arc/rtown/kit/port/v.arc", proc.stdout)
        self.assertFalse((out / "kit" / "lib").exists())
        # --json emits one JSON report including required assets.
        out_json = self.tmp / "cli-out-json"
        proc = self.run_cli(
            "content", "batch", str(spec), "--out", str(out_json), "--json", "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["assets"]["checked"], False)
        self.assertEqual(report["assets"]["required"][0]["full_key"], "kit/port")
        self.assertEqual(report["entries"][0]["full_key"], "kit/port")
        self.assertEqual(report["entries"][1]["npc"], False)
        # --assets-dir pre-check, human and JSON.
        stage = self.tmp / "cli-batch-assets"
        _write_assets(stage / "romfs/nativeNX/arc/rtown", "kit", "port", npc=True)
        _write_assets(stage / "romfs/nativeNX/arc/rtown", "kit", "terrace", npc=False)
        out_checked = self.tmp / "cli-out-checked"
        proc = self.run_cli(
            "content", "batch", str(spec), "--out", str(out_checked), "--assets-dir", str(stage),
            "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("assets ok: 5 required town archive(s) found", proc.stdout)
        out_checked_json = self.tmp / "cli-out-checked-json"
        proc = self.run_cli(
            "content", "batch", str(spec), "--out", str(out_checked_json), "--json",
            "--assets-dir", str(stage), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["assets"]["checked"])
        self.assertEqual(report["assets"]["layout"], "mod root")
        self.assertEqual(len(report["assets"]["towns"]), 2)
        # Missing npc.arc -> exit 2, JSON error, no mod written.
        (stage / "romfs/nativeNX/arc/rtown/kit/port/npc.arc").unlink()
        out_missing = self.tmp / "cli-out-missing"
        proc = self.run_cli(
            "content", "batch", str(spec), "--out", str(out_missing), "--json",
            "--assets-dir", str(stage), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assertIn("missing required private town archive(s)", data["error"])
        self.assertIn("kit/port/npc.arc", data["error"])
        self.assertFalse(out_missing.exists())
        # Duplicate key -> exit 2, no output.
        dup = self.spec("cli-dup.json", [entries[0], {"type": "town", "key": "port", "name": "Again", "carrier": 1}])
        out_dup = self.tmp / "cli-out-dup"
        proc = self.run_cli(
            "content", "batch", str(dup), "--out", str(out_dup), "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("duplicate town key 'port' (full key kit/port)", proc.stderr)
        self.assertFalse(out_dup.exists())
        # --assets-dir on a non-town batch is rejected.
        item_spec = self.spec("cli-item-only.json", [{"type": "item", "id": 5301, "name": "Seal"}])
        out_item = self.tmp / "cli-out-item"
        proc = self.run_cli(
            "content", "batch", str(item_spec), "--out", str(out_item), "--assets-dir", str(stage),
            "--relink", str(self.relink_root),
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("only valid when entries include at least one town", proc.stderr)
        self.assertFalse(out_item.exists())


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealTownCheckTest(unittest.TestCase):
    """Run the real upstream ``rmod_check.py`` on generated town mods."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-town-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def check_dir(self, mod_dir: Path) -> None:
        check = self.relink.run_tool("check", [str(mod_dir)], capture=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("0 error(s), 0 warning(s)", check.stdout)

    def test_real_rmod_check_accepts_town_mods(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = create_content_mod(
                self.relink, "real-town", ctype="town", town_key="terrace", name="Azure Terrace", carrier=1,
                dest=str(self.tmp),
            )
        self.assertEqual(rc, 0)
        self.check_dir(self.tmp / "real-town")
        self.assertFalse((self.tmp / "real-town" / "lib").exists())
        # Batch: two towns merged into one direct batch.
        spec = self.tmp / "towns.json"
        spec.write_text(json.dumps({
            "mod_id": "real-town-kit",
            "entries": [
                {"type": "town", "key": "port", "name": "Port Town", "carrier": 3, "npc": True},
                {"type": "town", "key": "terrace", "name": "Azure Terrace", "carrier": 1},
            ],
        }), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "out")
        self.assertTrue(report["ok"], report)
        self.check_dir(self.tmp / "out" / "real-town-kit")
        # Mixed with item: two register_content batches (towns direct + mhgu.finalize).
        mixed = self.tmp / "mixed.json"
        mixed.write_text(json.dumps({
            "mod_id": "real-town-mixed",
            "entries": [
                {"type": "town", "key": "terrace", "name": "Azure Terrace", "carrier": 1},
                {"type": "item", "id": 5301, "name": "Workshop Seal"},
            ],
        }), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, mixed, self.tmp / "out-mixed")
        self.assertTrue(report["ok"], report)
        self.check_dir(self.tmp / "out-mixed" / "real-town-mixed")
        self.assertTrue((self.tmp / "out-mixed" / "real-town-mixed" / "lib" / "mhgu.lua").is_file())


@unittest.skipUnless(
    _REAL_RELINK is not None and _LUA_BINS,
    "real MHGUXX-Relink checkout and lua/luajit binary required (set MHGUXX_RELINK; install lua or luajit)",
)
class RealTownLuaTest(unittest.TestCase):
    """Execute generated town/town+content mods against real ``lib/mhgu.lua`` with a mock host."""

    def setUp(self) -> None:
        self.relink = RelinkRepo(_REAL_RELINK)  # type: ignore[arg-type]
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-town-lua-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.harness = self.tmp / "harness.lua"
        self.harness.write_text(_LUA_HARNESS, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_mod(self, mod_dir: Path, *, fail_register: bool = False) -> tuple[int, list[dict], dict[str, object], str]:
        env = dict(os.environ)
        if fail_register:
            env["TOWN_FAIL_REGISTER"] = "1"
        proc = subprocess.run(
            [_LUA_BINS[0], str(self.harness), str(mod_dir)],
            capture_output=True, encoding="utf-8", timeout=30, env=env,
        )
        calls: list[dict] = []
        meta: dict[str, object] = {"finalized": False, "hooks": 0, "claims": [], "metas": 0}
        for line in proc.stdout.splitlines():
            call_match = re.match(r"CALL(\d+)=(.*)", line)
            if call_match:
                calls.append(json.loads(call_match.group(2)))
            elif line.startswith("FINALIZED="):
                meta["finalized"] = line.endswith("=1")
            elif line.startswith("HOOKS="):
                meta["hooks"] = int(line.split("=", 1)[1])
            elif line.startswith("CLAIMS="):
                meta["claims"] = [part for part in line.split("=", 1)[1].split(",") if part]
            elif line.startswith("METAS="):
                meta["metas"] = int(line.split("=", 1)[1])
        return proc.returncode, calls, meta, proc.stdout + proc.stderr

    def test_real_lua_town_only_one_merged_batch(self) -> None:
        spec = self.tmp / "single.json"
        spec.write_text(json.dumps({
            "mod_id": "lua-town",
            "entries": [
                {"type": "town", "key": "port", "name": "Port Town", "carrier": 3, "npc": True},
                {"type": "town", "key": "terrace", "name": 'Azure "Terrace" \\ 蓝', "carrier": 1},
            ],
        }), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "mods")
        self.assertTrue(report["ok"], report)
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                code, calls, meta, output = self.run_mod(self.tmp / "mods" / "lua-town")
                self.assertEqual(code, 0, output)
                self.assertEqual(len(calls), 1, output)
                self.assertEqual(calls[0], {
                    "towns": [
                        {"key": "port", "name": "Port Town", "carrier": 3, "npc": True},
                        {"key": "terrace", "name": 'Azure "Terrace" \\ 蓝', "carrier": 1},
                    ]
                })
                self.assertEqual(meta["hooks"], 0)
                self.assertEqual(meta["claims"], [])
                self.assertEqual(meta["metas"], 0)
                self.assertFalse(meta["finalized"])

    def test_real_lua_mixed_town_and_item_two_batches_in_order(self) -> None:
        spec = self.tmp / "mixed.json"
        spec.write_text(json.dumps({
            "mod_id": "lua-town-mixed",
            "entries": [
                {"type": "town", "key": "terrace", "name": "Azure Terrace", "carrier": 1},
                {"type": "item", "id": 5301, "name": "Workshop Seal"},
            ],
        }), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            report = batch._build(self.relink, spec, self.tmp / "mods")
        self.assertTrue(report["ok"], report)
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                code, calls, meta, output = self.run_mod(self.tmp / "mods" / "lua-town-mixed")
                self.assertEqual(code, 0, output)
                self.assertEqual(len(calls), 2, output)
                self.assertEqual(calls[0], {"towns": [{"key": "terrace", "name": "Azure Terrace", "carrier": 1}]})
                self.assertEqual(calls[1]["items"][0]["id"], 5301)
                self.assertEqual(calls[1]["items"][0]["name"], "Workshop Seal")
                self.assertTrue(meta["finalized"])
                self.assertEqual(meta["hooks"], 0)

    def test_real_lua_failed_register_errors(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = create_content_mod(
                self.relink, "lua-town-fail", ctype="town", town_key="terrace", name="Azure Terrace", carrier=1,
                dest=str(self.tmp / "mods"),
            )
        self.assertEqual(rc, 0)
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                code, calls, meta, output = self.run_mod(self.tmp / "mods" / "lua-town-fail", fail_register=True)
                self.assertNotEqual(code, 0, output)
                self.assertIn("towns content batch rejected: rejected for test", output)
                self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
