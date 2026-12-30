"""Tests for the local ``lua-provider`` / ``lua-consumer`` / ``lua-controller`` templates.

Portable tests run against a fake Relink checkout + stub ``rmod_check.py``
(no network, no game data, nothing outside ``$TMPDIR``).  Optional real tests
run when a real MHGUXX-Relink checkout (``--relink`` / ``MHGUXX_RELINK`` /
``RMTOOL_TEST_REAL_RELINK`` / sibling) and a ``lua`` or ``luajit`` binary are
available: they create templates under ``$TMPDIR`` (the Makefile points it at
``.work/tmp``), run the real upstream ``rmod_check.py``, ``rmtool deps`` /
``load-plan`` and a mock-host Lua load.

Coverage map:
* inventory / CLI choices / ``templates --json`` / preset template gallery;
* provider + consumer generation, sibling alias resolution and ordering;
* consumer-alone expected findings (rmod_check 0 errors / 1 warning, deps
  ``missing-dependency``, load-plan problem);
* controller generation, ``rmod_check`` 0/0 and mock-host callback dispatch;
* old template dispatch/inventory unchanged;
* the ``controller-v1-lua`` preset and workflow notes.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rmtool import presets, templates
from rmtool.relink import RelinkRepo

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

OLD_TEMPLATES = (
    "lua",
    "lua-hello",
    "native",
    "native-c",
    "wasm",
    "wasm-c",
    "lua-f1",
    "lua-f1-page",
    "lua-ui",
    "lua-events",
    "lua-hit-logger",
    "lua-content",
    "lua-weapon",
    "wasm-rust",
)
LOCAL_TEMPLATES = ("lua-provider", "lua-consumer", "lua-controller")
ALIAS = "rm-example-lib"

#: Mock-host Lua harness: loads provider then consumer in one process; the
#: provider's shared record must exist before the consumer probes it.
_PAIR_HARNESS = r'''-- Mock host: shared KV store + log capture; provider then consumer in one process.
local shared = {}
local logs = {}
rm = {
  shared_set = function(key, value) shared[key] = value; return true end,
  shared_get = function(key)
    if shared[key] == nil then return nil, 'shared key not found' end
    return shared[key]
  end,
  event = function(name) error('unexpected host.frame poll; provider already published: ' .. tostring(name)) end,
  event_remove = function() return true end,
  log = function(level, msg) logs[#logs + 1] = tostring(msg) end,
}
dofile(arg[1])  -- provider main.lua
dofile(arg[2])  -- consumer main.lua
assert(shared['rm-example-lib.api'] == '{"provider":"my-lib","version":"1.0.0"}', 'provider shared payload missing')
assert(#logs == 2, 'expected 2 log lines, got ' .. #logs)
assert(logs[1]:find('provider ready', 1, true), logs[1])
assert(logs[2]:find('consumer ready', 1, true) and logs[2]:find('my-lib', 1, true), logs[2])
print('PAIR_OK')
'''

#: Consumer fallback: provider publishes late; host.frame watcher removes itself.
_FALLBACK_HARNESS = r'''-- Mock host: shared key absent at init, then published on a later host.frame.
local shared = {}
local logs = {}
local frame_fn = nil
local handle = 7
local removed = 0
rm = {
  shared_get = function(key)
    if shared[key] == nil then return nil, 'shared key not found' end
    return shared[key]
  end,
  event = function(name, fn)
    assert(name == 'host.frame', 'unexpected event ' .. tostring(name))
    frame_fn = fn
    return handle
  end,
  event_remove = function(h)
    assert(h == handle, 'unexpected event handle')
    removed = removed + 1
    return true
  end,
  log = function(level, msg) logs[#logs + 1] = tostring(msg) end,
}
dofile(arg[1])  -- consumer main.lua
assert(type(frame_fn) == 'function', 'host.frame watcher not registered')
assert(#logs == 1 and logs[1]:find('has not published', 1, true), logs[1] or 'no init log')
frame_fn()
assert(#logs == 2 and removed == 0, 'expected one probe warning, removed=' .. removed)
shared['rm-example-lib.api'] = '{"provider":"late-lib","version":"1.0.0"}'
frame_fn()
assert(removed == 1, 'watcher should stop after provider publishes, removed=' .. removed)
assert(#logs == 3 and logs[3]:find('consumer ready', 1, true) and logs[3]:find('late-lib', 1, true), logs[3] or 'no ready log')
-- A stale snapshot invoked again must not remove twice (poll_handle was cleared).
frame_fn()
assert(removed == 1, 'double event_remove, removed=' .. removed)
assert(#logs == 4, 'unexpected log count ' .. #logs)
print('FALLBACK_OK')
'''

#: Consumer give-up path: stays missing for all 60 polls; watcher removes itself.
_LIMIT_HARNESS = r'''-- Mock host: shared key never appears; consumer gives up after POLL_LIMIT frames.
local logs = {}
local frame_fn = nil
local removed = 0
rm = {
  shared_get = function() return nil, 'shared key not found' end,
  event = function(name, fn) frame_fn = fn; return 9 end,
  event_remove = function() removed = removed + 1; return true end,
  log = function(level, msg) logs[#logs + 1] = tostring(msg) end,
}
dofile(arg[1])
assert(type(frame_fn) == 'function', 'host.frame watcher not registered')
for _ = 1, 59 do frame_fn() end
assert(removed == 0, 'gave up too early, removed=' .. removed)
frame_fn()
assert(removed == 1, 'expected give-up at frame 60, removed=' .. removed)
assert(logs[#logs]:find('gave up waiting', 1, true), logs[#logs] or 'no give-up log')
assert(#logs == 62, 'expected 1 init warn + 60 probe warns + 1 give-up, got ' .. #logs)
print('LIMIT_OK')
'''

#: Controller host: captures the three callbacks and verifies dispatch behavior.
_CONTROLLER_HARNESS = r'''-- Mock host: capture register_controller_v1 callbacks and dispatch them.
local captured = {}
local hud = {}
local logs = {}
rm = {
  HOOK_TICK = 5,
  register_controller_v1 = function(update, hud_fn, hook)
    captured.update, captured.hud, captured.hook = update, hud_fn, hook
    return true
  end,
  hud_text = function(x, y, px, color, text)
    hud[#hud + 1] = { x = x, y = y, px = px, color = color, text = text }
  end,
  log = function(level, msg) logs[#logs + 1] = tostring(msg) end,
}
dofile(arg[1])
assert(type(captured.update) == 'function', 'update callback not registered')
assert(type(captured.hud) == 'function', 'hud callback not registered')
assert(type(captured.hook) == 'function', 'monster_hook callback not registered')
assert(#logs == 1 and logs[1]:find('controller registered', 1, true), logs[1] or 'missing log')
captured.update(0.25)
captured.update(0.75)
captured.hud(1280, 720, false)
assert(#hud == 1, 'expected one hud_text call, got ' .. #hud)
assert(hud[1].text:find('1.0s', 1, true) and hud[1].text:find('ticks=0', 1, true), hud[1].text)
assert(hud[1].x == 16 and hud[1].y == 720 - 36 and hud[1].px == 18 and hud[1].color == 0xffffffff, 'hud coordinates/color')
captured.hud(1280, 720, true)
assert(#hud == 1, 'hud must be skipped while menu_open')
assert(captured.hook({ event = 5, args = { 1, 0, 0, 0 } }) == nil, 'monster_hook must delegate with nil')
assert(captured.hook({ event = 5, args = { 0 } }) == nil, 'non-local TICK must delegate')
captured.hud(1280, 720, false)
assert(#hud == 2 and hud[2].text:find('ticks=1', 1, true), hud[2] and hud[2].text or 'no second hud call')
print('CONTROLLER_OK')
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
    found: list[str] = []
    for name in ("lua", "luajit"):
        path = shutil.which(name)
        if path:
            found.append(path)
    return found


_REAL_RELINK = _real_relink_root()
_LUA_BINS = _lua_binaries()


class _ToolCase(unittest.TestCase):
    """Shared fixture: fake Relink + subprocess helpers."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-local-templates-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.fake = self.tmp / "fake-relink"
        sdk = self.fake / "sdk" / "runtime-mod"
        sdk.mkdir(parents=True)
        (sdk / "rmod_check.py").write_text(
            "import os, sys\n"
            "args = sys.argv[1:]\n"
            "print('STUB_CHECK', *args)\n"
            "rc = int(os.environ.get('STUB_CHECK_RC', '0'))\n"
            "if rc:\n"
            "    print('  error: stub check failure')\n"
            "    print('rmod_check: 1 error(s), 0 warning(s)')\n"
            "sys.exit(rc)\n",
            encoding="utf-8",
        )
        self.env = os.environ.copy()
        self.env["PYTHONUTF8"] = "1"
        self.env["TMPDIR"] = str(TMP_ROOT)
        self.env["RMTOOL_TEST_TMP"] = str(TMP_ROOT)
        self.env.pop("STUB_CHECK_RC", None)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_tool(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", *args],
            cwd=str(REPO),
            env=env if env is not None else self.env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def create_local(self, mod_id: str, template: str, dest: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        return self.run_tool(
            "new", mod_id, "--template", template, "--dest", str(dest), "--relink", str(self.fake), *extra,
        )


# --------------------------------------------------------------------------- portable inventory


class LocalTemplateInventoryTests(_ToolCase):
    def test_local_templates_are_registered_after_existing_ones(self) -> None:
        self.assertEqual(templates.LOCAL_TEMPLATES, LOCAL_TEMPLATES)
        self.assertEqual(templates.PROVIDER_ALIAS, ALIAS)
        self.assertEqual(templates.ALIAS_TEMPLATES, ("lua-provider", "lua-consumer"))
        # Existing 14 templates keep their order; the three local ones are appended.
        self.assertEqual(templates.TEMPLATES[:14], OLD_TEMPLATES)
        self.assertEqual(templates.TEMPLATES[14:], LOCAL_TEMPLATES)
        self.assertEqual(len(templates.TEMPLATES), 17)
        self.assertEqual(len(set(templates.TEMPLATES)), 17)
        # Old dispatch tables are unchanged; local names are not upstream aliases.
        self.assertEqual(
            templates.SIMPLE_TEMPLATES,
            {"lua": "lua", "lua-hello": "lua", "native": "native", "native-c": "native", "wasm": "wasm", "wasm-c": "wasm"},
        )
        self.assertEqual(
            templates.EXAMPLE_TEMPLATES,
            {
                "lua-f1": "hello-f1",
                "lua-f1-page": "f1-page",
                "lua-ui": "ui-panel",
                "lua-events": "game-events",
                "lua-hit-logger": "hit-logger",
                "lua-content": "regdemo",
                "lua-weapon": "mod-weapon",
            },
        )
        for name in LOCAL_TEMPLATES:
            self.assertNotIn(name, templates.SIMPLE_TEMPLATES)
            self.assertNotIn(name, templates.EXAMPLE_TEMPLATES)

    def test_gallery_reports_local_templates_ready_without_sources(self) -> None:
        repo = RelinkRepo(self.fake)
        rows = {row["name"]: row for row in templates.gallery(repo)}
        self.assertEqual(list(rows), list(templates.TEMPLATES))
        for name in LOCAL_TEMPLATES:
            row = rows[name]
            self.assertEqual(row["kind"], "lua", name)
            self.assertTrue(row["available"], name)
            self.assertEqual(row["missing"], [], name)
            self.assertEqual(row["sources"], [], name)
            self.assertTrue(row["description"], name)
            self.assertTrue(row["description_zh"], name)
        # Existing templates still declare their upstream inputs.
        self.assertEqual(rows["lua"]["sources"], ["rmod_new.py"])
        self.assertEqual(rows["lua-f1"]["sources"], ["examples/hello-f1/mod.ini", "examples/hello-f1/main.lua"])
        self.assertEqual(
            rows["wasm-rust"]["sources"],
            ["examples/wasm-rust/Cargo.toml", "examples/wasm-rust/src/lib.rs", "examples/wasm-rust/wasm-rust.wasm"],
        )
        self.assertFalse(rows["lua-f1"]["available"])
        lua_names = [row["name"] for row in templates.gallery(repo, "lua")]
        for name in LOCAL_TEMPLATES:
            self.assertIn(name, lua_names)
        for family in ("native", "wasm"):
            names = [row["name"] for row in templates.gallery(repo, family)]
            for name in LOCAL_TEMPLATES:
                self.assertNotIn(name, names)

    def test_templates_cli_json_help_and_preset_gallery_include_local_templates(self) -> None:
        result = self.run_tool("templates", "--json", "--relink", str(self.fake))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        rows = {row["name"]: row for row in data["templates"]}
        self.assertEqual(len(rows), 17)
        for name in LOCAL_TEMPLATES:
            self.assertEqual(rows[name]["kind"], "lua")
            self.assertTrue(rows[name]["available"])
            self.assertEqual(rows[name]["missing"], [])
            self.assertEqual(rows[name]["sources"], [])

        human = self.run_tool("templates", "--kind", "lua", "--relink", str(self.fake))
        self.assertEqual(human.returncode, 0, human.stderr)
        for name in LOCAL_TEMPLATES:
            self.assertIn(name, human.stdout)

        help_out = self.run_tool("new", "--help")
        self.assertEqual(help_out.returncode, 0, help_out.stderr)
        for name in LOCAL_TEMPLATES:
            self.assertIn(name, help_out.stdout)

        gallery = self.run_tool("preset", "templates", "--json")
        self.assertEqual(gallery.returncode, 0, gallery.stderr)
        entries = {entry["name"]: entry for entry in json.loads(gallery.stdout)["templates"]}
        self.assertEqual(len(entries), 17)
        for name in LOCAL_TEMPLATES:
            self.assertEqual(entries[name]["kind"], "lua")
            self.assertEqual(entries[name]["language"], "lua")
            self.assertEqual(
                entries[name]["command"], f"rmtool new --template {name} <mod-id> --dest runtime_mods"
            )
            self.assertGreaterEqual(len(entries[name]["description"]), 40)

    def test_new_local_templates_reject_bad_requests_before_writing(self) -> None:
        dest = self.tmp / "mods"
        # The fixed alias cannot be the mod id of either alias template.
        for template in ("lua-provider", "lua-consumer"):
            result = self.create_local(ALIAS, template, dest)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn(ALIAS, result.stderr)
            self.assertIn("MOD_ID", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertFalse((dest / ALIAS).exists())
        # Local templates are Lua-only.
        result = self.create_local("bad-kind", "lua-provider", dest, "--kind", "native")
        self.assertEqual(result.returncode, 2)
        self.assertIn("lua", result.stderr)
        self.assertFalse((dest / "bad-kind").exists())
        # Invalid mod ids are rejected by validate_mod_id.
        bad = self.create_local("..", "lua-controller", dest)
        self.assertEqual(bad.returncode, 2)
        self.assertNotIn("Traceback", bad.stderr)
        self.assertFalse((self.tmp / "lua-controller").exists())
        # Existing targets are refused for local templates too.
        self.assertEqual(self.create_local("taken", "lua-controller", dest).returncode, 0)
        again = self.create_local("taken", "lua-controller", dest)
        self.assertEqual(again.returncode, 2)
        self.assertIn("已存在", again.stderr)


# --------------------------------------------------------------------------- portable generation


class LocalTemplateGenerationTests(_ToolCase):
    def test_provider_generation_files_and_manifest(self) -> None:
        dest = self.tmp / "mods"
        result = self.create_local(
            "my-lib", "lua-provider", dest,
            "--name", "My Library", "--author", "Alice", "--description", "Shared library",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = dest / "my-lib"
        self.assertEqual(
            sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()),
            ["README.md", "locales/en.ini", "locales/zh.ini", "main.lua", "mod.ini"],
        )
        ini = (out / "mod.ini").read_text(encoding="utf-8")
        for line in (
            "[mod]",
            "id = my-lib",
            "name = My Library",
            "version = 1.0.0",
            "author = Alice",
            "description = Shared library",
            "kind = lua",
            "api = 1",
            "game = 1.4.0",
            "lua = main.lua",
            "provides = rm-example-lib",
        ):
            self.assertIn(line + "\n", ini)
        self.assertNotIn("[dependencies]", ini)
        main = (out / "main.lua").read_text(encoding="utf-8")
        self.assertIn("local MOD_ID = 'my-lib'", main)
        self.assertIn("local SHARED_KEY = 'rm-example-lib.api'", main)
        self.assertIn("rm.shared_set(SHARED_KEY, payload)", main)
        self.assertIn("rm.log('info'", main)
        self.assertNotIn("@MOD_ID@", main)
        self.assertNotIn("@NAME@", main)
        readme = (out / "README.md").read_text(encoding="utf-8")
        self.assertIn("# My Library", readme)
        self.assertIn("provides = rm-example-lib", readme)
        self.assertIn("lua-consumer", readme)
        self.assertIn("rm.shared_set", readme)
        self.assertIn("effect_presets", readme)
        self.assertIn("native monster", readme)
        self.assertNotIn("@MOD_ID@", readme)
        self.assertNotIn("@NAME@", readme)
        self.assertEqual((out / "locales/en.ini").read_text(encoding="utf-8"), "name = My Library\n")
        self.assertEqual((out / "locales/zh.ini").read_text(encoding="utf-8"), "name = My Library\n")
        # Fake check was invoked on the generated folder.
        self.assertIn("STUB_CHECK", result.stdout)
        self.assertIn(str(out), result.stdout)
        self.assertIn("created", result.stdout)
        self.assertIn("lua-provider local template", result.stdout)

    def test_consumer_generation_files_and_manifest(self) -> None:
        dest = self.tmp / "mods"
        result = self.create_local("my-addon", "lua-consumer", dest, "--name", "My Addon")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = dest / "my-addon"
        self.assertEqual(
            sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()),
            ["README.md", "locales/en.ini", "locales/zh.ini", "main.lua", "mod.ini"],
        )
        ini = (out / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("[dependencies]\nrm-example-lib = >=1.0.0\n", ini)
        self.assertIn("# Advisory-only sections are optional", ini)
        self.assertNotIn("provides =", ini)
        self.assertNotIn("author =", ini)
        self.assertNotIn("description =", ini)
        main = (out / "main.lua").read_text(encoding="utf-8")
        self.assertIn("local MOD_ID = 'my-addon'", main)
        self.assertIn("rm.shared_get(SHARED_KEY)", main)
        self.assertIn("rm.event('host.frame', watch)", main)
        self.assertIn("rm.event_remove(poll_handle)", main)
        self.assertIn("local POLL_LIMIT = 60", main)
        self.assertIn("rm.log('warn'", main)
        self.assertNotIn("@MOD_ID@", main)
        readme = (out / "README.md").read_text(encoding="utf-8")
        self.assertIn("# My Addon", readme)
        self.assertIn("`[dependencies] rm-example-lib = >=1.0.0`", readme)
        self.assertIn("0 errors / 1 warning", readme)
        self.assertIn("missing-dependency", readme)
        self.assertIn("lua-provider", readme)
        self.assertIn("effect_presets", readme)
        self.assertIn("STUB_CHECK", result.stdout)

    def test_controller_generation_files_and_markers(self) -> None:
        dest = self.tmp / "mods"
        result = self.create_local(
            "my-ctrl", "lua-controller", dest,
            "--name", "My Controller", "--author", "Bob", "--description", "Controller demo",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = dest / "my-ctrl"
        self.assertEqual(
            sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()),
            ["README.md", "locales/en.ini", "locales/zh.ini", "main.lua", "mod.ini"],
        )
        ini = (out / "mod.ini").read_text(encoding="utf-8")
        for line in ("id = my-ctrl", "name = My Controller", "author = Bob", "description = Controller demo", "kind = lua"):
            self.assertIn(line + "\n", ini)
        self.assertNotIn("provides =", ini)
        self.assertNotIn("[dependencies]", ini)
        main = (out / "main.lua").read_text(encoding="utf-8")
        for needle in (
            "local MOD_ID = 'my-ctrl'",
            "local function update(dt)",
            "local function hud(width, height, menu_open)",
            "local function monster_hook(event)",
            "rm.register_controller_v1(update, hud, monster_hook)",
            "assert(ok, MOD_ID .. ': register_controller_v1 failed: ' .. tostring(err))",
            "rm.HOOK_TICK",
            "rm.hud_text(16, height - 36, 18, 0xffffffff, text)",
            "return nil",
            "-- assert(rm.register_content([[{\"monster_overrides\":[{\"id\":43,\"slots\":[],\"hooks\":[5]}]}]]))",
            "rm.log('info'",
        ):
            self.assertIn(needle, main)
        # The live code must not register content or create monsters; only the commented opt-in does.
        uncommented = [line for line in main.splitlines() if "register_content" in line and not line.lstrip().startswith("--")]
        self.assertEqual(uncommented, [])
        self.assertNotIn("@MOD_ID@", main)
        readme = (out / "README.md").read_text(encoding="utf-8")
        for needle in (
            "# My Controller",
            "rm.register_controller_v1(update, hud, monster_hook)",
            "rm_native_register_controller_v1",
            "RmHostApi",
            "v17",
            "native monster",
            "monster_overrides",
            "controller-v1-lua",
        ):
            self.assertIn(needle, readme)
        self.assertNotIn("@MOD_ID@", readme)
        self.assertIn("STUB_CHECK", result.stdout)

    def test_new_json_reports_local_template_and_check_result(self) -> None:
        dest = self.tmp / "mods"
        result = self.run_tool(
            "new", "json-lib", "--template", "lua-provider", "--dest", str(dest),
            "--relink", str(self.fake), "--json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["returncode"], 0)
        self.assertEqual(data["template"], "lua-provider")
        self.assertEqual(data["mod_id"], "json-lib")
        self.assertIn("STUB_CHECK", data["output"])
        self.assertIn("lua-provider local template", data["output"])
        self.assertTrue((dest / "json-lib" / "mod.ini").is_file())

        env = self.env.copy()
        env["STUB_CHECK_RC"] = "1"
        failed = self.run_tool(
            "new", "json-bad", "--template", "lua-controller", "--dest", str(self.tmp / "bad"),
            "--relink", str(self.fake), "--json", env=env,
        )
        self.assertEqual(failed.returncode, 1)
        bad = json.loads(failed.stdout)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["returncode"], 1)
        self.assertEqual(bad["template"], "lua-controller")
        self.assertTrue(any("rmod_check" in err or "1 error" in err for err in bad["errors"]), bad["errors"])

    def test_metadata_and_single_pass_token_substitution(self) -> None:
        dest = self.tmp / "mods"
        result = self.create_local("demo.lib-1", "lua-provider", dest, "--name", "A @MOD_ID@ B")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = dest / "demo.lib-1"
        ini = (out / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("id = demo.lib-1\n", ini)
        self.assertIn("name = A @MOD_ID@ B\n", ini)
        main = (out / "main.lua").read_text(encoding="utf-8")
        self.assertIn("local MOD_ID = 'demo.lib-1'", main)
        readme = (out / "README.md").read_text(encoding="utf-8")
        # @NAME@ is replaced once; the literal @MOD_ID@ inside the name is not re-expanded.
        self.assertIn("# A @MOD_ID@ B", readme)
        self.assertIn("mod id `demo.lib-1`", readme)
        self.assertNotIn("@NAME@", readme)
        self.assertNotIn("@MOD_ID@", main)
        # Missing --name falls back to the mod id.
        self.assertEqual(self.create_local("fallback-name", "lua-controller", dest).returncode, 0)
        fallback = (dest / "fallback-name" / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("name = fallback-name\n", fallback)


# --------------------------------------------------------------------------- portable preset checks


class ControllerPresetTests(unittest.TestCase):
    def test_controller_preset_content_and_lifecycle_notes(self) -> None:
        preset = presets.get_preset("controller-v1-lua")
        self.assertEqual(preset["category"], "events")
        self.assertEqual(preset["placeholders"], ["mod_id"])
        body = presets.render_preset("controller-v1-lua", {"mod_id": "demo-ctrl"})
        self.assertNotIn("{{mod_id}}", body)
        for needle in (
            "rm.register_controller_v1(",
            "rm.hud_text(16, height - 36, 18, 0xffffffff",
            "rm.HOOK_TICK",
            "return nil",
            "monster_overrides",
            "rm.register_content",
            "rmtool new --template lua-controller demo-ctrl",
        ):
            self.assertIn(needle, body)
        notes = "\n".join(preset["notes"])
        for needle in (
            "rm.register_controller_v1(update, hud, monster_hook)",
            "only after ALL batches succeed",
            "No hot unload",
            "rm_native_register_controller_v1",
            "RmHostApi v17",
            "Independent controller vs native monster",
            "rmtool content does not generate native monsters",
            "headless",
        ):
            self.assertIn(needle, notes)
        see = "\n".join(preset["see"])
        for needle in ("RUNTIME-MODS-API.md", "RUNTIME-MODS-MONSTERS.md", "mod_native_content.h", "controller_mod.c"):
            self.assertIn(needle, see)

    def test_workflow_new_template_and_gallery_notes_cover_local_templates(self) -> None:
        notes = "\n".join(presets.get_preset("workflow-new-template")["notes"])
        for needle in (
            "lua-provider",
            "lua-consumer",
            "lua-controller",
            "provides = rm-example-lib",
            "register_controller_v1",
            "native monster",
            "rmod_new.py",
            "wasm-rust",
            "rmtool preset templates",
        ):
            self.assertIn(needle, notes)
        ids = [entry["id"] for entry in presets.list_presets()]
        self.assertIn("controller-v1-lua", ids)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 29)


# --------------------------------------------------------------------------- optional real Relink


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout is required (set MHGUXX_RELINK)")
class RealLocalTemplatesTests(unittest.TestCase):
    """Real ``rmod_check`` / ``rtool deps`` / ``load-plan`` and mock-host Lua validation."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-real-local-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = _REAL_RELINK
        assert self.relink is not None
        self.env = os.environ.copy()
        self.env["PYTHONUTF8"] = "1"
        self.env["TMPDIR"] = str(TMP_ROOT)
        self.env["RMTOOL_TEST_TMP"] = str(TMP_ROOT)
        self.env.pop("STUB_CHECK_RC", None)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_tool(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", *args],
            cwd=str(REPO),
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def create(self, mod_id: str, template: str, dest: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        return self.run_tool(
            "new", mod_id, "--template", template, "--dest", str(dest), "--relink", str(self.relink), *extra,
        )

    def rmod_check(self, *paths: Path) -> subprocess.CompletedProcess[str]:
        assert self.relink is not None
        return subprocess.run(
            [sys.executable, str(self.relink / "sdk" / "runtime-mod" / "rmod_check.py"), *[str(p) for p in paths]],
            cwd=str(REPO),
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def run_lua(self, lua: str, harness: str, *args: Path) -> subprocess.CompletedProcess[str]:
        script = self.tmp / "harness.lua"
        script.write_text(harness, encoding="utf-8")
        return subprocess.run(
            [lua, str(script), *[str(a) for a in args]],
            cwd=str(REPO),
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    # -- inventory / old dispatch ------------------------------------------------

    def test_real_templates_inventory_all_ready(self) -> None:
        result = self.run_tool("templates", "--json", "--relink", str(self.relink))
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {row["name"]: row for row in json.loads(result.stdout)["templates"]}
        self.assertEqual(len(rows), 17)
        for name in LOCAL_TEMPLATES:
            self.assertTrue(rows[name]["available"], name)
            self.assertEqual(rows[name]["missing"], [], name)
            self.assertEqual(rows[name]["sources"], [], name)
        # The shipped checkout still provides the old upstream inputs.
        for name in ("lua", "lua-f1", "lua-ui", "lua-weapon", "wasm-rust"):
            self.assertTrue(rows[name]["available"], name)
            self.assertTrue(rows[name]["sources"], name)
        gallery = self.run_tool("preset", "templates", "--json")
        self.assertEqual(gallery.returncode, 0, gallery.stderr)
        self.assertEqual(len(json.loads(gallery.stdout)["templates"]), 17)

    def test_real_old_template_dispatch_unchanged(self) -> None:
        dest = self.tmp / "old"
        simple = self.create("old-lua", "lua", dest, "--name", "Old Lua")
        self.assertEqual(simple.returncode, 0, simple.stderr)
        simple_main = (dest / "old-lua" / "main.lua").read_text(encoding="utf-8")
        simple_ini = (dest / "old-lua" / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("rm.setting_bool", simple_main)
        self.assertIn("rm.ui_panel", simple_main)
        self.assertIn("rm.log('info', 'starter mod loaded')", simple_main)
        self.assertIn("id = old-lua\n", simple_ini)
        self.assertIn("kind = lua\n", simple_ini)
        self.assertIn("old-lua: 0 error(s), 0 warning(s)", simple.stdout)
        # Curated example templates still copy the upstream main.lua byte-for-byte.
        ui = self.create("old-ui", "lua-ui", dest, "--name", "Old UI")
        self.assertEqual(ui.returncode, 0, ui.stderr)
        assert self.relink is not None
        upstream = (self.relink / "sdk" / "runtime-mod" / "examples" / "ui-panel" / "main.lua").read_bytes()
        self.assertEqual((dest / "old-ui" / "main.lua").read_bytes(), upstream)
        self.assertIn("id = old-ui\n", (dest / "old-ui" / "mod.ini").read_text(encoding="utf-8"))

    # -- provider + consumer -----------------------------------------------------

    def test_real_provider_and_consumer_siblings_clean(self) -> None:
        mods = self.tmp / "mods"
        provider = self.create("my-lib", "lua-provider", mods, "--name", "My Library")
        self.assertEqual(provider.returncode, 0, provider.stderr)
        self.assertIn("0 error(s), 0 warning(s)", provider.stdout)
        consumer = self.create("my-addon", "lua-consumer", mods, "--name", "My Addon")
        self.assertEqual(consumer.returncode, 0, consumer.stderr)
        self.assertIn("0 error(s), 0 warning(s)", consumer.stdout)

        check = self.rmod_check(mods / "my-lib", mods / "my-addon")
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("my-lib: 0 error(s), 0 warning(s)", check.stdout)
        self.assertIn("my-addon: 0 error(s), 0 warning(s)", check.stdout)
        self.assertIn("rmod_check: 0 error(s), 0 warning(s)", check.stdout)
        self.assertNotIn("warning:", check.stdout)
        self.assertNotIn("error:", check.stdout)

        deps = self.run_tool("deps", str(mods), "--json")
        self.assertEqual(deps.returncode, 0, deps.stdout + deps.stderr)
        report = json.loads(deps.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["aliases"], {ALIAS: ["my-lib"]})
        self.assertEqual(report["order"], ["my-lib", "my-addon"])
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["cycles"], [])
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(report["advisories"], [])
        alias_edges = [edge for edge in report["edges"] if edge.get("alias")]
        self.assertEqual(len(alias_edges), 1, report["edges"])
        edge = alias_edges[0]
        self.assertEqual(edge["from"], "my-addon")
        self.assertEqual(edge["to"], ALIAS)
        self.assertEqual(edge["range"], ">=1.0.0")
        self.assertTrue(edge["satisfied"])
        self.assertTrue(edge["installed"])
        self.assertEqual(edge["installed_version"], "1.0.0")
        self.assertEqual(edge["providers"], [{"id": "my-lib", "version": "1.0.0"}])
        mods_by_id = {mod["id"]: mod for mod in report["mods"]}
        self.assertEqual(mods_by_id["my-lib"]["provides"], [ALIAS])
        self.assertEqual(mods_by_id["my-addon"]["provides"], [])

        plan = self.run_tool("load-plan", str(mods), "--json")
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        planned = json.loads(plan.stdout)
        self.assertTrue(planned["ok"])
        self.assertEqual(planned["aliases"], {ALIAS: ["my-lib"]})
        self.assertEqual(planned["order"], ["my-lib", "my-addon"])
        self.assertEqual(planned["problems"], [])
        self.assertEqual(planned["advisories"], [])
        status = {mod["id"]: mod["status"] for mod in planned["mods"]}
        self.assertEqual(status, {"my-lib": "ready", "my-addon": "ready"})

    def test_real_provider_alone_and_consumer_alone_expected_findings(self) -> None:
        provider_mod = self.tmp / "provider-solo"
        provider = self.create("solo-lib", "lua-provider", provider_mod)
        self.assertEqual(provider.returncode, 0, provider.stderr)
        self.assertIn("0 error(s), 0 warning(s)", provider.stdout)
        provider_check = self.rmod_check(provider_mod / "solo-lib")
        self.assertEqual(provider_check.returncode, 0, provider_check.stdout)
        self.assertIn("0 error(s), 0 warning(s)", provider_check.stdout)

        consumer_mod = self.tmp / "consumer-solo"
        # ``rmtool new`` succeeds (rc 0) and prints the expected checker warning.
        consumer = self.create("solo-addon", "lua-consumer", consumer_mod)
        self.assertEqual(consumer.returncode, 0, consumer.stderr)
        self.assertIn("0 error(s), 1 warning(s)", consumer.stdout)
        self.assertIn("required dependency 'rm-example-lib' is not in a sibling mod folder", consumer.stdout)

        check = self.rmod_check(consumer_mod / "solo-addon")
        self.assertEqual(check.returncode, 0, check.stdout)
        self.assertIn("solo-addon: 0 error(s), 1 warning(s)", check.stdout)
        self.assertIn("required dependency 'rm-example-lib' is not in a sibling mod folder", check.stdout)
        self.assertNotIn("error:", check.stdout)

        # deps/load-plan treat the missing required provider as a hard problem.
        deps = self.run_tool("deps", str(consumer_mod), "--json")
        self.assertEqual(deps.returncode, 1, deps.stdout + deps.stderr)
        report = json.loads(deps.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["aliases"], {})
        self.assertEqual(report["order"], ["solo-addon"])
        self.assertTrue(any("required dependency 'rm-example-lib' is not in a sibling mod folder" in e for e in report["errors"]), report["errors"])
        self.assertEqual([issue["code"] for issue in report["issues"]], ["missing-dependency"])
        self.assertEqual(report["issues"][0]["severity"], "error")
        self.assertEqual(report["issues"][0]["peer"], ALIAS)
        self.assertEqual(report["issues"][0]["range"], ">=1.0.0")

        plan = self.run_tool("load-plan", str(consumer_mod), "--json")
        self.assertEqual(plan.returncode, 1, plan.stdout + plan.stderr)
        planned = json.loads(plan.stdout)
        self.assertFalse(planned["ok"])
        self.assertEqual(planned["order"], [])
        self.assertEqual(planned["problems"], ["solo-addon: required rm-example-lib >=1.0.0: missing"])
        self.assertEqual(planned["advisories"], [])

    # -- controller --------------------------------------------------------------

    def test_real_controller_rmod_check_and_optional_subscription(self) -> None:
        mods = self.tmp / "ctrl"
        result = self.create("my-ctrl", "lua-controller", mods, "--name", "My Controller")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("my-ctrl: 0 error(s), 0 warning(s)", result.stdout)
        check = self.rmod_check(mods / "my-ctrl")
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("rmod_check: 0 error(s), 0 warning(s)", check.stdout)

        wrap = self.run_tool("check", "--json", str(mods / "my-ctrl"), "--relink", str(self.relink))
        self.assertEqual(wrap.returncode, 0, wrap.stdout + wrap.stderr)
        report = json.loads(wrap.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["results"][0]["errors"], [])
        self.assertEqual(report["results"][0]["warnings"], [])

        # Uncommenting the documented optional subscription still passes rmod_check 0/0.
        opt = mods / "my-ctrl-sub"
        opt.mkdir()
        for name in ("mod.ini", "main.lua", "README.md", "locales"):
            src = mods / "my-ctrl" / name
            if src.is_dir():
                shutil.copytree(src, opt / name)
            else:
                shutil.copyfile(src, opt / name)
        ini = (opt / "mod.ini").read_text(encoding="utf-8").replace("id = my-ctrl", "id = my-ctrl-sub")
        (opt / "mod.ini").write_text(ini, encoding="utf-8")
        main = (opt / "main.lua").read_text(encoding="utf-8")
        opt_line = '-- assert(rm.register_content([[{"monster_overrides":[{"id":43,"slots":[],"hooks":[5]}]}]]))'
        self.assertIn(opt_line, main)
        (opt / "main.lua").write_text(main.replace(opt_line, opt_line[3:]), encoding="utf-8")
        sub_check = self.rmod_check(opt)
        self.assertEqual(sub_check.returncode, 0, sub_check.stdout + sub_check.stderr)
        self.assertIn("my-ctrl-sub: 0 error(s), 0 warning(s)", sub_check.stdout)

    # -- Lua mock host -----------------------------------------------------------

    def test_real_provider_and_consumer_lua_mock_host(self) -> None:
        if not _LUA_BINS:
            self.skipTest("lua/luajit binary is required for the mock-host test")
        mods = self.tmp / "lua-pair"
        self.assertEqual(self.create("my-lib", "lua-provider", mods).returncode, 0)
        self.assertEqual(self.create("my-addon", "lua-consumer", mods).returncode, 0)
        provider_main = mods / "my-lib" / "main.lua"
        consumer_main = mods / "my-addon" / "main.lua"
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                pair = self.run_lua(lua, _PAIR_HARNESS, provider_main, consumer_main)
                self.assertEqual(pair.returncode, 0, pair.stdout + pair.stderr)
                self.assertIn("PAIR_OK", pair.stdout)
                fallback = self.run_lua(lua, _FALLBACK_HARNESS, consumer_main)
                self.assertEqual(fallback.returncode, 0, fallback.stdout + fallback.stderr)
                self.assertIn("FALLBACK_OK", fallback.stdout)
                limit = self.run_lua(lua, _LIMIT_HARNESS, consumer_main)
                self.assertEqual(limit.returncode, 0, limit.stdout + limit.stderr)
                self.assertIn("LIMIT_OK", limit.stdout)

    def test_real_controller_lua_mock_host(self) -> None:
        if not _LUA_BINS:
            self.skipTest("lua/luajit binary is required for the mock-host test")
        mods = self.tmp / "lua-ctrl"
        self.assertEqual(self.create("my-ctrl", "lua-controller", mods).returncode, 0)
        main = mods / "my-ctrl" / "main.lua"
        for lua in _LUA_BINS:
            with self.subTest(lua=lua):
                result = self.run_lua(lua, _CONTROLLER_HARNESS, main)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("CONTROLLER_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
