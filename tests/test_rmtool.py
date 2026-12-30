"""Tests for rmtool using fake Relink and Monster-Ports checkouts.

No game data, network, or real upstream checkout is required.  Temporary
directories are created under ``$TMPDIR`` (the Makefile points it at
``.work/tmp`` so nothing is written to the user's /tmp).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:  # ``unittest discover -s tests`` imports test modules as top-level modules.
    from test_release import (
        HAS_CRYPTO,
        _FAKE_AUDIT,
        _FAKE_CHECK,
        _FAKE_PACK,
        _verify_index_signature_independent,
    )
except ImportError:  # ``python -m unittest tests.test_rmtool`` (namespace package).
    from tests.test_release import (
        HAS_CRYPTO,
        _FAKE_AUDIT,
        _FAKE_CHECK,
        _FAKE_PACK,
        _verify_index_signature_independent,
    )

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)


class RMtoolTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = self.tmp / "MHGUXX-Relink"
        self.ports = self.tmp / "MHGUXX-Monster-Ports"
        self._make_relink()
        self._make_ports()
        self.env = os.environ.copy()
        self.env["MHGUXX_RELINK"] = str(self.relink)
        self.env["MHGUXX_MONSTER_PORTS"] = str(self.ports)
        self.env["PYTHONUTF8"] = "1"
        self.env.pop("STUB_CHECK_RC", None)
        self.env.pop("STUB_PORTS_RC", None)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ fixtures

    def _make_relink(self) -> None:
        sdk = self.relink / "sdk" / "runtime-mod"
        docs = self.relink / "docs"
        sdk.mkdir(parents=True)
        docs.mkdir(parents=True)
        (docs / "RUNTIME-MODS-API.md").write_text(
            "# RM API\n\n## Hooks\n\nrm.hook(address, phase, callback) registers a hook\n"
            "rm.event(name, prio, callback)\n\n## Events\n\nrm.hook examples\n",
            encoding="utf-8",
        )
        (docs / "RUNTIME-MODS-GUIDE.md").write_text("Tutorial: use rm.hook in main.lua\n", encoding="utf-8")
        (sdk / "README.md").write_text("SDK README\n", encoding="utf-8")
        lib = sdk / "lib"
        lib.mkdir()
        for name in ("mhgu.lua", "content.lua", "registry.lua"):
            (lib / name).write_text("-- fake " + name + "\n", encoding="utf-8")
        (docs / "RUNTIME-MODS-API.md").write_text(
            "# RM API\n\n## Hooks\n\nrm.hook(address, phase, callback) registers a hook\n"
            "rm.event(name, prio, callback)\n\n## Events\n\nrm.hook examples\n\n"
            "根对象只接受 15 个字段：`items`、`armor`、`weapons`、`amulets`、`effect_presets`、"
            "`trait_presets`、`quests`、`maps`、`monsters`、`monster_overrides`、`rewards`、`icons`、"
            "`resources`、`styles`、`controllers`。\n",
            encoding="utf-8",
        )
        (sdk / "rmod_check.py").write_text(
            "import os, sys\nargs = sys.argv[1:]\n"
            "target = args[-1] if args else 'mod'\n"
            "if os.environ.get('STUB_CHECK_REAL'):\n"
            "    print(target + ': 2 error(s), 1 warning(s)')\n"
            "    print(\"  error: mod.ini: game '1.3.0' is not 1.4.0\")\n"
            "    print(\"  error: missing Lua entry 'main.lua'\")\n"
            "    print('  warning: entry: rm.foo is not a known rm.* API')\n"
            "    print('rmod_check: 2 error(s), 1 warning(s)')\n"
            "    sys.exit(1)\n"
            "if os.environ.get('STUB_CHECK_STANDARD'):\n"
            "    print(target + ': 1 error(s), 0 warning(s)')\n"
            "    print('  error: example error')\n"
            "    print('  warning: example warning')\n"
            "    print('rmod_check: 1 error(s), 1 warning(s)')\n"
            "    sys.exit(1)\n"
            "print('STUB_CHECK', *args)\n"
            "sys.exit(int(os.environ.get('STUB_CHECK_RC', '0')))\n",
            encoding="utf-8",
        )
        # catalog fixtures: exports in the upstream checker shape (literal AST only)
        (self.relink / "tools").mkdir()
        (self.relink / "tools" / "check_host_symbols.py").write_text(
            'EXPORTS = ["runtime_mods_init", "rm_native_call_origin"]\n'
            'EXPORTS.append("rm_native_monster_op_v1")\n'
            'EXPORTS.extend(["rm_native_pcm_v1", "rm_native_scene_submit_v1"])\n',
            encoding="utf-8",
        )
        runtime = self.relink / "runtime"
        runtime.mkdir()
        (runtime / "runtime_mod_gameplay.c").write_text(
            'static void init(void) {\n'
            '    rm_host_point_register("game.update", 1, 1);\n'
            '    rm_host_point_register("game.hit", 2, 2);\n'
            '    runtime_mods_events_emit("host.frame", 0);\n'
            '    runtime_mods_events_emit("host.settings_save", 0);\n'
            '}\n',
            encoding="utf-8",
        )
        wasm = sdk / "wasm"
        wasm.mkdir()
        (wasm / "rmod_wasm.h").write_text(
            '#define RM_IMPORT(name) __attribute__((import_module("rm"), import_name(name)))\n'
            'RM_IMPORT("rm_log") extern void rm_log(int level, const char *msg, int len);\n'
            'RM_IMPORT("rm_hook_add") extern int rm_hook_add(const char *p, int pl, int phase, int prio, int f);\n',
            encoding="utf-8",
        )
        (sdk / "mod.ini.example").write_text(
            "[mod]\n"
            "id = my-mod\n"
            "name = My Mod\n"
            "version = 1.0.0\n"
            "author = Your Name\n"
            "kind = lua\n"
            "api = 1\n"
            "game = 1.4.0\n"
            "lua = main.lua\n"
            "# memory_max = 0\n"
            "\n"
            "[dependencies]\n"
            "some-lib = >=1.0.0\n"
            "\n"
            "[load_order]\n"
            "after = some-lib\n",
            encoding="utf-8",
        )
        example = sdk / "examples" / "wasm-rust"
        (example / "src").mkdir(parents=True)
        (example / "Cargo.toml").write_text(
            '[package]\nname = "wasm-rust"\nversion = "0.1.0"\nedition = "2021"\n'
            '[lib]\ncrate-type = ["cdylib"]\n',
            encoding="utf-8",
        )
        (example / "src" / "lib.rs").write_text("#![no_std]\n// fake rust starter\n", encoding="utf-8")
        (example / "wasm-rust.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
        (example / "mod.ini").write_text(
            "[mod]\nid = wasm-rust\nname = WASM Rust\nversion = 1.0.0\nkind = wasm\n"
            "wasm = wasm-rust.wasm\napi = 1\ngame = 1.4.0\n",
            encoding="utf-8",
        )
        # curated Lua examples copied by --template lua-ui / lua-f1
        ui_panel = sdk / "examples" / "ui-panel"
        ui_panel.mkdir(parents=True)
        (ui_panel / "mod.ini").write_text(
            "[mod]\nid = ui-panel\nname = Custom UI Panel\nversion = 1.0.0\nkind = lua\n"
            "api = 1\ngame = 1.4.0\nlua = main.lua\n",
            encoding="utf-8",
        )
        (ui_panel / "main.lua").write_text("-- upstream ui-panel example\n", encoding="utf-8")
        (ui_panel / "README.md").write_text("# ui-panel example\n", encoding="utf-8")
        hello = sdk / "examples" / "hello-f1"
        hello.mkdir(parents=True)
        (hello / "mod.ini").write_text(
            "[mod]\nid = hello-f1\nname = Hello F1\nversion = 1.0.0\nkind = lua\n"
            "api = 1\ngame = 1.4.0\nlua = main.lua\n",
            encoding="utf-8",
        )
        (hello / "main.lua").write_text("-- upstream hello-f1 example\n", encoding="utf-8")
        (sdk / "rmod_new.py").write_text(
            "import pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "print('STUB_NEW', *args)\n"
            "mod_id = args[0]\n"
            "dest = args[args.index('--dest') + 1] if '--dest' in args else '.'\n"
            "out = pathlib.Path(dest) / mod_id\n"
            "out.mkdir(parents=True, exist_ok=True)\n"
            "(out / 'mod.ini').write_text('[mod]\\nid = ' + mod_id + '\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        for name, marker in (
            ("rmod_list.py", "STUB_LIST"),
            ("rmod_audit.py", "STUB_AUDIT"),
            ("rmod_pack.py", "STUB_PACK"),
        ):
            (sdk / name).write_text(
                f"import sys\nprint('{marker}', *sys.argv[1:])\n",
                encoding="utf-8",
            )

    def _make_ports(self) -> None:
        tools = self.ports / "tools"
        tools.mkdir(parents=True)
        (tools / "registry.py").write_text(
            "import os, sys\n"
            "if os.environ.get('STUB_REGISTRY_TSV') and sys.argv[1:] == ['list']:\n"
            "    print('demo-mod\\tactive\\tAlice\\t180\\t12000100\\tmh.modern\\t17\\t91180')\n"
            "    sys.exit(0)\n"
            "print('STUB_REGISTRY', *sys.argv[1:])\nprint('CWD=' + os.getcwd())\n"
            "sys.exit(int(os.environ.get('STUB_PORTS_RC', '0')))\n",
            encoding="utf-8",
        )
        for stem, marker in (
            ("build_menu.py", "STUB_BUILD_MENU"),
            ("build_port.py", "STUB_BUILD_PORT"),
            ("map_port.py", "STUB_MAP_PORT"),
        ):
            (tools / stem).write_text(
                "import os, sys\n"
                f"print('{marker}', *sys.argv[1:])\n"
                "print('CWD=' + os.getcwd())\n",
                encoding="utf-8",
            )

    # ------------------------------------------------------------------ helpers

    def run_tool(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "rmtool", *args],
            cwd=str(REPO),
            env=env if env is not None else self.env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def env_without(self, *names: str) -> dict[str, str]:
        env = self.env.copy()
        for name in names:
            env.pop(name, None)
        return env

    def assert_cwd(self, stdout: str, expected: Path) -> None:
        """Compare the CWD printed by a stub in a Windows/Linux-safe way."""
        lines = [line[4:] for line in stdout.splitlines() if line.startswith("CWD=")]
        self.assertTrue(lines, f"no CWD line in output: {stdout!r}")
        actual = os.path.normcase(str(Path(lines[-1]).resolve()))
        wanted = os.path.normcase(str(expected.resolve()))
        self.assertEqual(actual, wanted)

    # ------------------------------------------------------------------ tests: doctor/info

    def test_doctor_json_ok(self) -> None:
        proc = self.run_tool("doctor", "--relink", str(self.relink), "--ports", str(self.ports), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        groups = {entry["group"] for entry in data["checks"]}
        self.assertIn("relink", groups)
        self.assertIn("ports", groups)
        self.assertFalse([entry for entry in data["checks"] if entry["status"] == "error"])

    def test_doctor_missing_relink_is_error(self) -> None:
        proc = self.run_tool("doctor", "--relink", str(self.tmp / "missing"), "--json")
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assertTrue(any(e["group"] == "relink" and e["status"] == "error" for e in data["checks"]))

    def test_doctor_ports_missing_is_optional_when_not_explicit(self) -> None:
        env = self.env_without("MHGUXX_MONSTER_PORTS")
        proc = self.run_tool("doctor", "--relink", str(self.relink), "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        ports = [e for e in data["checks"] if e["group"] == "ports"]
        self.assertTrue(ports and all(e["status"] in ("warn", "ok") for e in ports))

    def test_doctor_explicit_missing_ports_is_error(self) -> None:
        proc = self.run_tool("doctor", "--relink", str(self.relink), "--ports", str(self.tmp / "no-ports"), "--json")
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assertTrue(any(e["group"] == "ports" and e["status"] == "error" for e in data["checks"]))

    def test_info_json(self) -> None:
        proc = self.run_tool("info", "--relink", str(self.relink), "--ports", str(self.ports), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["relink"]["root"], str(self.relink.resolve()))
        self.assertEqual(data["ports"]["root"], str(self.ports.resolve()))
        self.assertIn("registry", data["ports"]["tools"])
        self.assertGreaterEqual(data["relink"]["api"]["files"], 3)
        self.assertGreater(data["relink"]["api"]["lines"], 0)

    def test_info_without_ports(self) -> None:
        env = self.env_without("MHGUXX_MONSTER_PORTS")
        proc = self.run_tool("info", "--relink", str(self.relink), "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIsNone(json.loads(proc.stdout)["ports"])

    # ------------------------------------------------------------------ tests: Relink SDK wrappers

    def test_new_delegates_and_creates_starter(self) -> None:
        dest = self.tmp / "mods"
        proc = self.run_tool(
            "new", "demo-mod", "--kind", "lua", "--dest", str(dest), "--name", "Demo",
            "--author", "A", "--description", "D", "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_NEW", proc.stdout)
        self.assertIn("demo-mod", proc.stdout)
        self.assertIn("--kind lua", proc.stdout)
        self.assertIn("--name Demo", proc.stdout)
        self.assertIn("--author A", proc.stdout)
        self.assertIn("--description D", proc.stdout)
        self.assertTrue((dest / "demo-mod" / "mod.ini").is_file())

    def test_check_passthrough_and_exit_code(self) -> None:
        env = self.env.copy()
        env["STUB_CHECK_RC"] = "1"
        proc = self.run_tool("check", "-q", "mod-a", "--relink", str(self.relink), env=env)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("STUB_CHECK -q mod-a", proc.stdout)

    def test_list_audit_pack_passthrough(self) -> None:
        proc = self.run_tool("list", "--json", "--check", "root1", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_LIST --json --check root1", proc.stdout)

        proc = self.run_tool("audit", "--json", "mod-a", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_AUDIT --json mod-a", proc.stdout)

        # ``--relink`` after ``pack`` belongs to rmod_pack args; keep the global before the command.
        proc = self.run_tool("--relink", str(self.relink), "pack", "pack", "mod-a", "-o", "out.rmod")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_PACK pack mod-a -o out.rmod", proc.stdout)

    def test_pack_no_args_shows_upstream_help(self) -> None:
        proc = self.run_tool("--relink", str(self.relink), "pack")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_PACK --help", proc.stdout)

    # ------------------------------------------------------------------ tests: API search

    def test_api_search_human_and_json(self) -> None:
        proc = self.run_tool("api", "rm.hook", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("docs/RUNTIME-MODS-API.md:5:", proc.stdout)
        self.assertIn("rm.hook(address, phase, callback)", proc.stdout)

        proc = self.run_tool("api", "rm.hook", "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["query"], "rm.hook")
        self.assertGreaterEqual(data["count"], 2)
        self.assertTrue(any(m["file"] == "docs/RUNTIME-MODS-API.md" for m in data["matches"]))

    def test_api_no_match_returns_one(self) -> None:
        proc = self.run_tool("api", "definitely_no_such_symbol_xyz", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.strip(), "")

    def test_api_no_query_lists_headings(self) -> None:
        proc = self.run_tool("api", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Hooks", proc.stdout)
        self.assertIn("Events", proc.stdout)
        proc = self.run_tool("api", "--json", "--relink", str(self.relink))
        data = json.loads(proc.stdout)
        self.assertEqual(data["query"], "")
        self.assertGreaterEqual(data["count"], 3)

    # ------------------------------------------------------------------ tests: Monster-Ports reuse

    def test_ports_info_json(self) -> None:
        proc = self.run_tool("ports", "--ports", str(self.ports), "info", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["root"], str(self.ports.resolve()))
        self.assertIn("registry", data["tools"])
        self.assertIn("build-menu", data["tools"])

    def test_ports_list_runs_from_ports_root(self) -> None:
        proc = self.run_tool("--ports", str(self.ports), "ports", "list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_REGISTRY list", proc.stdout)
        self.assert_cwd(proc.stdout, self.ports)

    def test_ports_registry_passthrough(self) -> None:
        proc = self.run_tool("--ports", str(self.ports), "ports", "check", "--mods", "out/runtime_mods")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_REGISTRY check --mods out/runtime_mods", proc.stdout)

        env = self.env.copy()
        env["STUB_PORTS_RC"] = "1"
        proc = self.run_tool("ports", "--ports", str(self.ports), "render", "--out", "hunts.tsv", env=env)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("STUB_REGISTRY render --out hunts.tsv", proc.stdout)

        proc = self.run_tool("--ports", str(self.ports), "ports", "reserve", "--id", "x", "--era", "old")
        self.assertIn("STUB_REGISTRY reserve --id x --era old", proc.stdout)

    def test_ports_builders_passthrough(self) -> None:
        proc = self.run_tool("--ports", str(self.ports), "ports", "build", "pink-rathian", "--out", "/abs/out")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_BUILD_PORT pink-rathian --out /abs/out", proc.stdout)
        self.assert_cwd(proc.stdout, self.ports)

        proc = self.run_tool("--ports", str(self.ports), "ports", "menu", "--out", "/abs/menu")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_BUILD_MENU --out /abs/menu", proc.stdout)

        proc = self.run_tool("--ports", str(self.ports), "ports", "map-port", "--quest", "12000257")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_MAP_PORT --quest 12000257", proc.stdout)

    def test_ports_run_generic_and_unknown(self) -> None:
        proc = self.run_tool("--ports", str(self.ports), "ports", "run", "build_port", "pink-rathian")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_BUILD_PORT pink-rathian", proc.stdout)

        proc = self.run_tool("--ports", str(self.ports), "ports", "run", "no-such-tool")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("available:", proc.stderr)

    def test_ports_doctor_check_build_cli(self) -> None:
        mod_dir = self.ports / "ports" / "demo"
        mod_dir.mkdir(parents=True)
        (mod_dir / "port.json").write_text('{"module":"demo"}\n', encoding="utf-8")
        (mod_dir / "recipe.py").write_text("# recipe\n", encoding="utf-8")

        proc = self.run_tool("ports", "doctor", "--ports", str(self.ports), "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["action"], "doctor")
        self.assertEqual(data["missing"], [])
        self.assertTrue(data["checks"])
        proc = self.run_tool("ports", "doctor", "--ports", str(self.tmp / "no-ports"), "--json")
        self.assertEqual(proc.returncode, 2)
        self.assertTrue(json.loads(proc.stdout).get("fatal"))

        proc = self.run_tool("ports", "check", "--ports", str(self.ports), "--json", "--mods", "some-out")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["action"], "check")
        self.assertEqual(data["args"], ["--mods", "some-out"])
        self.assertIn("STUB_REGISTRY check --mods some-out", data["stdout"])
        self.assertIsNone(data["summary"])
        env = {**self.env, "STUB_PORTS_RC": "3"}
        proc = self.run_tool("ports", "check", "--ports", str(self.ports), "--json", env=env)
        self.assertEqual(proc.returncode, 3)
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assertEqual(data["returncode"], 3)

        out = self.tmp / "build-out"
        proc = self.run_tool(
            "ports", "build", "--ports", str(self.ports), "--dry-run", "demo", "--out", str(out)
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("would run", proc.stdout)
        self.assertIn("validation: OK", proc.stdout)
        self.assertNotIn("STUB_BUILD_PORT", proc.stdout)
        self.assertFalse(out.exists())
        proc = self.run_tool("ports", "build", "--ports", str(self.ports), "--dry-run", "demo")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--out", proc.stdout)
        proc = self.run_tool(
            "ports", "build", "--ports", str(self.ports), "--dry-run", "ghost", "--out", str(out)
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("module", proc.stdout.lower())

    def test_ports_menu_map_port_dry_run_cli(self) -> None:
        sdk = self.tmp / "sdk"
        sdk.mkdir()
        (sdk / "mod_native.h").write_text("// ABI header\n", encoding="utf-8")
        ndk = self.tmp / "ndk"
        ndk.mkdir()
        out = self.tmp / "menu-out"
        proc = self.run_tool(
            "ports", "menu", "--ports", str(self.ports), "--dry-run",
            "--sdk", str(sdk), "--cc", "definitely-no-such-compiler-xyz", "--ndk", str(ndk), "--out", str(out),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("dry-run: ports menu", proc.stdout)
        self.assertIn("validation: OK", proc.stdout)
        self.assertIn("build_menu.py", proc.stdout)
        self.assertFalse(out.exists())

        proc = self.run_tool(
            "ports", "menu", "--ports", str(self.ports), "--dry-run",
            "--sdk", str(sdk), "--cc", "gcc", "--ndk", str(ndk), "--out", str(out),
            "--zip", str(self.tmp / "menu.zip"),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("missing-notes", proc.stdout)
        self.assertFalse((self.tmp / "menu.zip").exists())

        proc = self.run_tool(
            "ports", "menu", "--ports", str(self.ports), "--dry-run",
            "--sdk", str(sdk), "--cc", "gcc", "--ndk", str(ndk),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--out", proc.stdout)

        map_out = self.tmp / "map-out"
        proc = self.run_tool(
            "ports", "map-port", "--ports", str(self.ports), "--dry-run",
            "--source", str(self.tmp / "no-such-mod"), "--template", str(self.tmp / "q0011210.arc"),
            "--quest", "12000257", "--species", "257", "--map", "23", "--out", str(map_out),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("dry-run: ports map-port", proc.stdout)
        self.assertIn("source-not-found", proc.stdout)
        self.assertFalse(map_out.exists())

        proc = self.run_tool("ports", "map-port", "--ports", str(self.ports), "--dry-run", "--source", str(self.tmp))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("validation: FAILED", proc.stdout)

    def test_ports_missing_explicit_is_error(self) -> None:
        proc = self.run_tool("--ports", str(self.tmp / "no-ports"), "ports", "list")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Monster-Ports", proc.stderr)

    # ------------------------------------------------------------------ tests: catalog / templates / check --json

    def test_catalog_json(self) -> None:
        proc = self.run_tool("catalog", "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["hooks"], ["game.hit", "game.update"])
        self.assertEqual(data["events"], ["game.hit", "game.update", "host.frame", "host.settings_save"])
        self.assertEqual(
            data["exports"],
            ["runtime_mods_init", "rm_native_call_origin", "rm_native_monster_op_v1", "rm_native_pcm_v1", "rm_native_scene_submit_v1"],
        )
        self.assertEqual([entry["name"] for entry in data["wasm_imports"]], ["rm_log", "rm_hook_add"])
        self.assertIn("hook", [entry["name"] for entry in data["lua_api"]])
        self.assertEqual(len(data["content_fields"]), 15)
        manifest = {(entry["section"], entry["key"]): entry for entry in data["manifest"]}
        self.assertTrue(manifest[("mod", "id")]["required"])
        self.assertTrue(manifest[("mod", "author")]["required"] is False)
        self.assertEqual(manifest[("mod", "memory_max")]["sample"], "0")
        self.assertEqual(manifest[("load_order", "after")]["sample"], "some-lib")
        self.assertNotIn(("dependencies", "some-lib"), manifest)

    def test_catalog_section_filter_and_unknown(self) -> None:
        proc = self.run_tool("catalog", "hooks", "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["sections"], ["hooks"])
        self.assertIn("hooks", data)
        self.assertNotIn("exports", data)
        proc = self.run_tool("catalog", "nope", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("available sections", proc.stderr)

    def test_new_template_wasm_rust_cross_platform(self) -> None:
        dest = self.tmp / "mods"
        proc = self.run_tool(
            "new", "demo-rust", "--template", "wasm-rust", "--dest", str(dest), "--name", "Demo Rust",
            "--author", "A", "--description", "D", "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = dest / "demo-rust"
        self.assertTrue((out / "mod.ini").is_file())
        self.assertTrue((out / "build.py").is_file())
        self.assertTrue((out / "demo-rust.wasm").is_file())
        self.assertTrue((out / "src" / "lib.rs").is_file())
        self.assertFalse((out / "build.sh").exists())
        ini = (out / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("id = demo-rust", ini)
        self.assertIn("name = Demo Rust", ini)
        self.assertIn("wasm = demo-rust.wasm", ini)
        self.assertIn("author = A", ini)
        self.assertIn("description = D", ini)
        cargo = (out / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('name = "demo-rust"', cargo)
        self.assertNotIn("wasm-rust", cargo)
        self.assertIn("STUB_CHECK", proc.stdout)
        # build.py must be valid Python on every platform (no shell dependency).
        compile((out / "build.py").read_text(encoding="utf-8"), str(out / "build.py"), "exec")

    def test_templates_inventory_and_partial_sdk(self) -> None:
        sdk = self.relink / "sdk/runtime-mod"
        (sdk / "examples/wasm-rust/src/lib.rs").unlink()
        result = self.run_tool("templates", "--kind", "wasm", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {r["name"]: r for r in json.loads(result.stdout)["templates"]}
        self.assertEqual(set(rows), {"wasm", "wasm-c", "wasm-rust"})
        self.assertTrue(rows["wasm-c"]["available"])
        self.assertEqual(rows["wasm-rust"]["missing"], ["examples/wasm-rust/src/lib.rs"])
        self.assertFalse(rows["wasm-rust"]["available"])
        out = self.tmp / "new folder"
        result = self.run_tool("new", "broken", "--template", "wasm-rust", "--dest", str(out))
        self.assertEqual(result.returncode, 2)
        self.assertIn("lib.rs", result.stderr)
        self.assertFalse(out.exists())

    def test_templates_reject_recursion_and_reserved_destinations(self) -> None:
        src = self.relink / "sdk/runtime-mod/examples/ui-panel"
        for mod_id, dest in (("recurse", src), ("CON", self.tmp), ("..", self.tmp)):
            result = self.run_tool("new", mod_id, "--template", "lua-ui", "--dest", str(dest))
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
        self.assertFalse((src / "recurse").exists())

    def test_new_template_validation(self) -> None:
        dest = self.tmp / "mods"
        proc = self.run_tool("new", "x", "--template", "wasm-rust", "--kind", "lua", "--dest", str(dest), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        proc = self.run_tool("new", "x", "--dest", str(dest), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        proc = self.run_tool("new", "ok-mod", "--template", "lua", "--dest", str(dest), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--kind lua", proc.stdout)
        self.assertTrue((dest / "ok-mod" / "mod.ini").is_file())

    def test_check_json_wraps_rmod_check_output(self) -> None:
        env = self.env.copy()
        env["STUB_CHECK_STANDARD"] = "1"
        proc = self.run_tool("check", "--json", "mod-a", "--relink", str(self.relink), env=env)
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assertEqual(data["returncode"], 1)
        self.assertEqual(data["targets"], ["mod-a"])
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["target"], "mod-a")
        self.assertEqual(data["results"][0]["errors"], ["example error"])
        self.assertEqual(data["results"][0]["warnings"], ["example warning"])
        self.assertIn("rmod_check: 1 error(s)", data["stdout"])

    # ------------------------------------------------------------------ tests: M1 remaining

    def test_new_example_template_lua_ui(self) -> None:
        dest = self.tmp / "mods"
        proc = self.run_tool(
            "new", "my-ui", "--template", "lua-ui", "--dest", str(dest), "--name", "My UI",
            "--author", "A", "--description", "D", "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = dest / "my-ui"
        self.assertTrue((out / "main.lua").is_file())
        ini = (out / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("id = my-ui", ini)
        self.assertIn("name = My UI", ini)
        self.assertIn("author = A", ini)
        self.assertIn("description = D", ini)
        self.assertIn("lua = main.lua", ini)
        self.assertNotIn("id = ui-panel", ini)
        readme = (out / "README.md").read_text(encoding="utf-8")
        self.assertIn("my-ui", readme)
        self.assertNotIn("ui-panel", readme)

    def test_new_example_template_lua_f1(self) -> None:
        dest = self.tmp / "mods"
        proc = self.run_tool("new", "f1-demo", "--template", "lua-f1", "--dest", str(dest), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("id = f1-demo", (dest / "f1-demo" / "mod.ini").read_text(encoding="utf-8"))

    @staticmethod
    def _wasm(imports: list[tuple[str, str]], exports: list[str]) -> bytes:
        def uleb(value: int) -> bytes:
            out = bytearray()
            while True:
                byte = value & 0x7F
                value >>= 7
                if value:
                    out.append(byte | 0x80)
                else:
                    out.append(byte)
                    return bytes(out)

        def name(text: str) -> bytes:
            raw = text.encode("utf-8")
            return uleb(len(raw)) + raw

        def section(section_id: int, payload: bytes) -> bytes:
            return bytes([section_id]) + uleb(len(payload)) + payload

        imports_payload = uleb(len(imports))
        for module, field in imports:
            imports_payload += name(module) + name(field) + b"\x00\x00"
        exports_payload = uleb(len(exports))
        for export in exports:
            exports_payload += name(export) + b"\x00\x00"
        return b"\x00asm\x01\x00\x00\x00" + section(2, imports_payload) + section(7, exports_payload)

    def _write_wasm_mod(self, name: str, data: bytes, wasm_name: str = "mod.wasm") -> Path:
        mod = self.tmp / name
        mod.mkdir()
        (mod / "mod.ini").write_text(
            f"[mod]\nid = {name}\nname = {name}\nversion = 1.0.0\nkind = wasm\nwasm = {wasm_name}\n"
            "api = 1\ngame = 1.4.0\n",
            encoding="utf-8",
        )
        (mod / wasm_name).write_bytes(data)
        return mod

    def test_inspect_wasm_ok_and_unknown_import(self) -> None:
        data = self._wasm([("rm", "rm_log"), ("rm", "rm_hook_add")], ["rmod_init", "on_frame"])
        mod = self._write_wasm_mod("wasm-ok", data)
        proc = self.run_tool("inspect", "--json", str(mod), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        wasm = report["checks"]["wasm"]
        self.assertEqual(wasm["version"], 1)
        self.assertEqual([item["name"] for item in wasm["imports"]], ["rm_log", "rm_hook_add"])
        self.assertEqual([item["name"] for item in wasm["exports"]], ["rmod_init", "on_frame"])
        self.assertEqual(wasm["unknown_imports"], [])

        unknown = self._write_wasm_mod("wasm-unknown", self._wasm([("rm", "rm_future_thing")], ["rmod_init"]))
        proc = self.run_tool("inspect", "--json", str(unknown), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["checks"]["wasm"]["unknown_imports"], ["rm_future_thing"])
        self.assertTrue(any("unknown WASM imports" in warning for warning in report["warnings"]))

    def test_inspect_wasm_errors(self) -> None:
        missing_export = self._write_wasm_mod("wasm-no-init", self._wasm([], ["on_frame"]))
        proc = self.run_tool("inspect", "--json", str(missing_export), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(any("rmod_init" in error for error in report["errors"]))

        bad = self._write_wasm_mod("wasm-bad", b"not a wasm")
        proc = self.run_tool("inspect", "--json", str(bad), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(any("wasm parse error" in error for error in report["errors"]))

        missing_file = self.tmp / "wasm-missing"
        missing_file.mkdir()
        (missing_file / "mod.ini").write_text(
            "[mod]\nid = wasm-missing\nname = x\nversion = 1.0.0\nkind = wasm\nwasm = nope.wasm\napi = 1\ngame = 1.4.0\n",
            encoding="utf-8",
        )
        proc = self.run_tool("inspect", "--json", str(missing_file), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(json.loads(proc.stdout)["ok"])

    def test_inspect_lua_and_native(self) -> None:
        lua = self.tmp / "lua-mod"
        lua.mkdir()
        (lua / "mod.ini").write_text(
            "[mod]\nid = lua-mod\nname = Lua\nversion = 1.0.0\nkind = lua\nlua = main.lua\napi = 1\ngame = 1.4.0\n",
            encoding="utf-8",
        )
        (lua / "main.lua").write_text("rm.log(0, 'hi')\n", encoding="utf-8")
        proc = self.run_tool("inspect", "--json", str(lua), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertTrue(report["checks"]["lua"]["exists"])

        native = self.tmp / "native-mod"
        native.mkdir()
        (native / "mod.ini").write_text(
            "[mod]\nid = native-mod\nname = Native\nversion = 1.0.0\nkind = native\nnative = lib.so\napi = 1\ngame = 1.4.0\n",
            encoding="utf-8",
        )
        # Minimal ELF magic; symbol tool (if present) may warn, but format is recognised.
        (native / "lib.so").write_bytes(b"\x7fELF" + b"\x00" * 60)
        proc = self.run_tool("inspect", "--json", str(native), "--relink", str(self.relink))
        report = json.loads(proc.stdout)
        self.assertTrue(report["checks"]["native"]["exists"])
        self.assertEqual(report["checks"]["native"]["format"], "elf")
        self.assertIn(proc.returncode, (0, 1))  # ok may be false only if symbol check errors; format must be elf

    def test_ports_list_json(self) -> None:
        env = self.env.copy()
        env["STUB_REGISTRY_TSV"] = "1"
        proc = self.run_tool("--ports", str(self.ports), "ports", "list", "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["modules"]), 1)
        mod = data["modules"][0]
        self.assertEqual(mod["module"], "demo-mod")
        self.assertEqual(mod["state"], "active")
        self.assertEqual(mod["maintainer"], "Alice")
        self.assertEqual(mod["species"], 180)
        self.assertEqual(mod["quest_id"], 12000100)
        self.assertEqual(mod["era"], "mh.modern")
        self.assertEqual(mod["map"], 17)
        self.assertEqual(mod["rem"], 91180)

    # ------------------------------------------------------------------ tests: M3 dependency analyzer

    def _mod_ini(self, root: Path, name: str, *, version: str = "1.0.0", extra: str = "") -> Path:
        mod = root / name
        mod.mkdir(parents=True)
        (mod / "mod.ini").write_text(
            f"[mod]\nid = {name}\nname = {name}\nversion = {version}\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n" + extra,
            encoding="utf-8",
        )
        (mod / "main.lua").write_text("-- test\n", encoding="utf-8")
        return mod

    def test_deps_cli(self) -> None:
        root = self.tmp / "mods"
        self._mod_ini(root, "lib", version="2.1.0")
        app = self._mod_ini(root, "app", extra="[dependencies]\nlib = [2.0.0,3.0.0)\nbase = >=1.0.0\n")
        proc = self.run_tool("deps", str(app), "--json")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["order"], ["lib", "app"])
        mdeps = [e for e in report["edges"] if e["to"] == "lib"][0]
        self.assertTrue(mdeps["installed"] and mdeps["satisfied"])
        missing = [e for e in report["edges"] if e["to"] == "base"][0]
        self.assertFalse(missing["installed"])
        self.assertTrue(any(i["code"] == "missing-dependency" for i in report["issues"]))
        proc = self.run_tool("deps", str(app))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("MISSING", proc.stdout)
        self.assertIn("result: FAIL", proc.stdout)

        # add missing dep -> ok (exit 0) and root mode works
        self._mod_ini(root, "base", version="1.2.0")
        proc = self.run_tool("deps", str(root), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(set(report["order"]), {"base", "lib", "app"})
        self.assertLess(report["order"].index("lib"), report["order"].index("app"))

        # conflict/cycle makes exit 1; fatal target exit 2
        self._mod_ini(root, "cyc", extra="[dependencies]\ncyc2 = *\n")
        self._mod_ini(root, "cyc2", extra="[dependencies]\ncyc = *\n")
        proc = self.run_tool("deps", str(root), "--json")
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(json.loads(proc.stdout)["cycles"])
        proc = self.run_tool("deps", str(self.tmp / "does-not-exist"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not found", proc.stderr)
        empty = self.tmp / "empty-root"
        empty.mkdir()
        proc = self.run_tool("deps", str(empty))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("no mods found", proc.stderr)

    def test_deps_cli_tiers_provides_and_advisories(self) -> None:
        root = self.tmp / "tier-mods"
        self._mod_ini(root, "lib-a", version="1.0.0", extra="provides = shared-lib\n")
        self._mod_ini(root, "nice", version="1.5.0", extra="provides = nice-lib\n")
        self._mod_ini(root, "rival", version="2.0.0")
        self._mod_ini(
            root,
            "user",
            extra=(
                "[dependencies]\nshared-lib = >=1.0.0\n"
                "[recommends]\nnice-lib = >=1.0.0\n"
                "[suggests]\nhint-lib = *\n"
                "[soft_conflicts]\nrival = >=1.0.0\n"
            ),
        )
        proc = self.run_tool("deps", str(root / "user"), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIs(report["ok"], True)
        self.assertEqual(report["aliases"], {"nice-lib": ["nice"], "shared-lib": ["lib-a"]})
        self.assertEqual(report["mods"][0]["provides"], ["shared-lib"])
        req = report["edges"][0]
        self.assertEqual((req["to"], req["alias"], req["satisfied"], req["issue"]), ("shared-lib", True, True, None))
        self.assertEqual(req["providers"], [{"id": "lib-a", "version": "1.0.0"}])
        self.assertEqual([a["issue"] for a in report["advisories"]], [None, "suggests-missing"])
        self.assertEqual([s["conflict"] for s in report["soft_conflicts"]], [True])
        self.assertEqual([i["code"] for i in report["issues"]], ["soft-conflict", "suggests-missing"])
        self.assertEqual(report["errors"], [])
        self.assertEqual([w.split("[", 1)[1].split("]", 1)[0] for w in report["warnings"]], ["soft_conflicts", "suggests"])

        proc = self.run_tool("deps", str(root / "user"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for needle in (
            "provides=shared-lib",
            "aliases: 2",
            "shared-lib -> lib-a",
            "(alias, installed 1.0.0, providers: lib-a 1.0.0)",
            "soft_conflicts: 1 (1 active)",
            "[SOFT-CONFLICT] user -> rival",
            "advisories: 2 (1 advisory)",
            "[OK  ] recommends user -> nice-lib",
            "[WARN] suggests user -> hint-lib",
            "result: ok (0 errors, 2 warnings)",
        ):
            self.assertIn(needle, proc.stdout, needle)

        # Unknown/old-only section list from the old tool: [recommends] is valid now.
        self._mod_ini(root, "dup", extra="[dependencies]\nlib-a = *\n[recommends]\nlib-a = *\n")
        proc = self.run_tool("deps", str(root), "--json")
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        self.assertIn("duplicate dependency entry 'lib-a'", "\n".join(report["errors"]))
        self.assertFalse(any("unknown section" in e for e in report["errors"]))

    # ------------------------------------------------------------------ tests: M3 error explanations

    def test_check_hints_are_strong_bilingual_and_deduplicated(self) -> None:
        from rmtool.explain import check_hints
        hints = check_hints(["missing Lua entry 'a.lua'", "missing Lua entry 'b.lua'", "example error"])
        self.assertEqual([h["id"] for h in hints], ["bad-entry"])
        self.assertIn("a.lua", hints[0]["message"])
        self.assertIn("文件", hints[0]["fix"])
        self.assertIn("filename", hints[0]["fix_en"])

    def test_explain_topics(self) -> None:
        proc = self.run_tool("explain", "bad-game", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["matches"][0]["id"], "bad-game")
        self.assertIn("game = 1.4.0", data["matches"][0]["fix"])

        cases = {
            "mod.ini: api '2' is not supported (host supports api = 1)": "bad-api",
            "mod.ini: game '1.3.0' is not 1.4.0": "bad-game",
            "missing Lua entry 'main.lua'": "bad-entry",
            "mod.ini: dependency cycle: a -> b -> a": "deps",
            "mod.ini: dependency cycle: a -> b -> a (a requires b; b requires a)": "deps",
            "dependency/load-order cycle among: a, b (a requires b; b requires a)": "deps",
            "mod.ini: [mod] provides is empty": "bad-provides",
            "mod.ini: [mod] provides has bad alias 'bad!alias' (use [A-Za-z0-9._-], up to 48 chars)": "bad-provides",
            "mod.ini: required dependency alias 'shared-lib' has no loadable provider: bad: invalid version 'nope'": "deps-alias",
            "mod.ini: conflicts with alias 'shared-bad' (provider bad 1.0.0, range >=1.0.0)": "deps-alias",
            "mod.ini: [recommends] 'rec-bad' needs >=2.0.0, sibling is 1.0.0 (advisory only)": "deps-advisory",
            "mod.ini: [soft_conflicts] conflicts with sibling 'rival' version 2.0.0 (range >=1.0.0); advisory only, runtime warns and continues": "deps-advisory",
            "mod.ini: [suggests] 'hint-lib' * is not in a sibling mod folder or provided as an alias (hint; advisory only)": "deps-advisory",
            "mod.ini: unknown section [recommends]": "bad-section",
            "mod.ini: [dependencies] 'x' refers to this mod itself": "deps",
            "mod.ini: [dependencies] 'x' refers to this mod itself (alias)": "deps-alias",
            "locales/zh.ini: duplicate key 'x'": "locale",
            "archive is signed with ed25519; verify with --ed25519-pub, not --key": "pack",
            "kind=wasm needs wasm = <module>.wasm and/or aot/ aot_x86_64 = <module>.aot": "bad-wasm",
        }
        for message, expected in cases.items():
            proc = self.run_tool("explain", message, "--json")
            self.assertEqual(proc.returncode, 0, (message, proc.stderr))
            ids = [m["id"] for m in json.loads(proc.stdout)["matches"]]
            self.assertIn(expected, ids, (message, ids))

        proc = self.run_tool("explain", "--list", "--json")
        self.assertEqual(proc.returncode, 0)
        topics = json.loads(proc.stdout)["topics"]
        self.assertGreaterEqual(len(topics), 15)
        ids = {t["id"] for t in topics}
        for required in (
            "bad-game", "bad-api", "bad-version", "bad-id", "bad-lua", "bad-wasm", "deps", "locale",
            "content", "runtime-init", "pack", "audit-risk", "bad-provides", "deps-alias", "deps-advisory",
        ):
            self.assertIn(required, ids)

        proc = self.run_tool("explain")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("bad-game", proc.stdout)

        proc = self.run_tool("explain", "totally unknown qwerty")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("no matching topic", proc.stderr)

    def test_explain_check(self) -> None:
        env = {**self.env, "STUB_CHECK_REAL": "1"}
        proc = self.run_tool("explain", "--check", str(self.relink / "mods" / "x"), "--relink", str(self.relink), "--json", env=env)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "check")
        self.assertFalse(data["ok"])
        result = data["results"][0]
        err_ids = [[t["id"] for t in e["topics"]] for e in result["errors"]]
        self.assertTrue(any("bad-game" in ids for ids in err_ids), err_ids)
        self.assertTrue(any("bad-entry" in ids for ids in err_ids), err_ids)
        warn_ids = [[t["id"] for t in e["topics"]] for e in result["warnings"]]
        self.assertTrue(any("lua-unknown-api" in ids or "bad-lua" in ids for ids in warn_ids), warn_ids)

        proc = self.run_tool("explain", "--check", str(self.relink / "mods" / "x"), "--relink", str(self.relink), env=env)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("bad-game", proc.stdout)
        self.assertIn("修复:", proc.stdout)

    # ------------------------------------------------------------------ tests: M3 presets / template gallery

    def test_preset_cli(self) -> None:
        proc = self.run_tool("preset", "list", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["command"], "preset")
        self.assertEqual(data["action"], "list")
        self.assertGreaterEqual(data["count"], 12)
        ids = [p["id"] for p in data["presets"]]
        self.assertEqual(len(ids), len(set(ids)))
        for expected in ("hook-around", "event-host-frame", "f1-setting-bool", "content-item-lua", "workflow-locale", "workflow-pack-sign", "workflow-explain", "workflow-deps", "manifest-tiers-provides"):
            self.assertIn(expected, ids)

        proc = self.run_tool("preset")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("hook-around", proc.stdout)

        proc = self.run_tool("preset", "show", "hook-around", "--var", "mod_id=demo-mod", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        preset = json.loads(proc.stdout)["preset"]
        self.assertIn("demo-mod", preset["body"])
        self.assertNotIn("{{mod_id}}", preset["body"])

        proc = self.run_tool("preset", "show", "hook-around")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("rm.hook", proc.stdout)
        self.assertIn("{{mod_id}}", proc.stdout)

        proc = self.run_tool("preset", "templates", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        templates = json.loads(proc.stdout)["templates"]
        self.assertEqual(len(templates), 17)
        self.assertEqual({t["name"] for t in templates}, {"lua", "lua-hello", "native", "native-c", "wasm", "wasm-c", "wasm-rust", "lua-f1", "lua-f1-page", "lua-ui", "lua-events", "lua-hit-logger", "lua-content", "lua-weapon", "lua-provider", "lua-consumer", "lua-controller"})
        for entry in templates:
            self.assertEqual(entry["command"], f"rmtool new --template {entry['name']} <mod-id> --dest runtime_mods")

        proc = self.run_tool("preset", "show", "no-such-preset")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown preset", proc.stderr)
        proc = self.run_tool("preset", "show", "hook-around", "--var", "badformat")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("KEY=VALUE", proc.stderr)

    # ------------------------------------------------------------------ tests: M3 locale tool

    def _locale_mod(self, name: str, files: dict[str, str]) -> Path:
        mod = self.tmp / name
        loc = mod / "locales"
        loc.mkdir(parents=True)
        for filename, text in files.items():
            (loc / filename).write_text(text, encoding="utf-8", newline="\n")
        return mod

    def test_locale_report_fill(self) -> None:
        en = (
            "# English strings\n"
            "name = Demo\n"
            "label.greet = Greet\n"
            "help.greet = Help text\n"
            "choice.a = Choice A\n"
        )
        mod = self._locale_mod(
            "loc-mod",
            {
                "en.ini": en,
                "fr.ini": en,
                "zh.ini": "name = 演示\nhelp.greet = 帮助文本\nchoice.a = 选项 A\nextra = 额外\n",
            },
        )
        proc = self.run_tool("locale", "report", str(mod), "--json")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["languages"], ["en", "fr", "zh"])
        self.assertEqual(report["key_count"], 4)
        self.assertEqual(report["files"]["fr"]["missing"], [])
        self.assertEqual(report["files"]["zh"]["missing"], ["label.greet"])
        self.assertEqual(report["files"]["zh"]["extra"], ["extra"])
        self.assertIn("locales/zh.ini: missing 1 key(s): label.greet", "\n".join(report["errors"]))

        proc = self.run_tool("locale", "report", str(mod), "--langs", "en,zh,ja", "--json")
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        self.assertEqual(report["missing_languages"], ["ja"])

        # dry-run fill does not modify the file
        before = (mod / "locales" / "zh.ini").read_text(encoding="utf-8")
        proc = self.run_tool("locale", "fill", str(mod), "--to", "zh", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertFalse(result["changed"])
        self.assertEqual(result["changes"]["zh"]["status"], "would-update")
        self.assertEqual(result["changes"]["zh"]["added"], ["label.greet"])
        self.assertEqual((mod / "locales" / "zh.ini").read_text(encoding="utf-8"), before)

        proc = self.run_tool("locale", "fill", str(mod), "--to", "zh", "--write", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertTrue(result["changed"])
        self.assertEqual(result["changes"]["zh"]["status"], "updated")
        zh = (mod / "locales" / "zh.ini").read_text(encoding="utf-8")
        self.assertIn("label.greet = Greet", zh)
        self.assertIn("# TODO translate", zh)
        proc = self.run_tool("locale", "report", str(mod), "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])

        # create a missing language file
        proc = self.run_tool("locale", "fill", str(mod), "--to", "ja", "--create", "--write")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ja = (mod / "locales" / "ja.ini").read_text(encoding="utf-8")
        for key in ("name = Demo", "label.greet = Greet", "help.greet = Help text", "choice.a = Choice A"):
            self.assertIn(key, ja)
        proc = self.run_tool("locale", "report", str(mod), "--langs", "en,zh,ja", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # without --create, missing target is skipped
        proc = self.run_tool("locale", "fill", str(mod), "--to", "ko", "--json")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)["changes"]["ko"]["status"], "skipped-missing")
        self.assertFalse((mod / "locales" / "ko.ini").exists())

    def test_locale_report_issues(self) -> None:
        mod = self._locale_mod(
            "loc-issues",
            {
                "en.ini": "a = 1\nbadline\nb = 2\na = 3\n",
                "zh.ini": "a = \n[extra]\nx = 1\n",
                "xx.ini": "a = 1\n",
            },
        )
        proc = self.run_tool("locale", "report", str(mod), "--json")
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["unknown_files"], ["xx.ini"])
        en = report["files"]["en"]
        self.assertTrue(en["parse_errors"])
        self.assertTrue(en["duplicates"])
        zh = report["files"]["zh"]
        self.assertEqual(zh["missing"], ["b"])
        self.assertEqual(zh["empty"], ["a"])
        self.assertTrue(any("section" in w for w in report["warnings"]))
        self.assertTrue(any("unknown language" in e for e in report["errors"]))

        proc = self.run_tool("locale", "fill", str(mod), "--to", "zh", "--write")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("unknown language file", proc.stderr)
        (mod / "locales" / "xx.ini").unlink()
        proc = self.run_tool("locale", "fill", str(mod), "--to", "zh", "--write")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("locales/en.ini", proc.stderr)

        proc = self.run_tool("locale", "report", str(self.tmp / "nope"))
        self.assertEqual(proc.returncode, 2)
        proc = self.run_tool("locale", "report", str(mod), "--ref", "xx")
        self.assertEqual(proc.returncode, 2)
        proc = self.run_tool("locale", "fill", str(mod), "--to", "xx")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown language", proc.stderr)

    # ------------------------------------------------------------------ tests: M3 content builder

    def test_content_builder_item_armor_weapon(self) -> None:
        dest = self.tmp / "content-mods"
        proc = self.run_tool(
            "content", "new", "demo-item", "--type", "item", "--id", "5301", "--name", "Workshop Seal",
            "--description", "A sample seal", "--icon-type", "20", "--rarity", "2", "--sell-price", "3",
            "--max-carry", "10", "--dest", str(dest), "--mod-name", "Demo Items", "--author", "A",
            "--mod-description", "D", "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_CHECK", proc.stdout)
        out = dest / "demo-item"
        for relative in ("mod.ini", "main.lua", "README.md", "lib/mhgu.lua", "lib/content.lua", "lib/registry.lua"):
            self.assertTrue((out / relative).is_file(), relative)
        ini = (out / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("id = demo-item", ini)
        self.assertIn("name = Demo Items", ini)
        self.assertIn("author = A", ini)
        self.assertIn("description = D", ini)
        self.assertIn("kind = lua", ini)
        main = (out / "main.lua").read_text(encoding="utf-8")
        self.assertIn("rm.asset_read('lib/mhgu.lua')", main)
        self.assertIn('mhgu.item("demo-item:item"', main)
        self.assertIn("id = 5301", main)
        self.assertIn("rarity = 2", main)
        self.assertIn("icon_type = 20", main)
        self.assertIn("sell_price = 3", main)
        self.assertIn("max_carry = 10", main)
        self.assertIn("mhgu.finalize()", main)

        proc = self.run_tool(
            "content", "new", "demo-armor", "--type", "armor", "--id", "1401", "--name", "Workshop Helm",
            "--part", "0", "--model-id", "2", "--price", "180", "--defense", "15", "--dest", str(dest),
            "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        main = (dest / "demo-armor" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('mhgu.equipment("demo-armor:armor"', main)
        self.assertIn("id = 1401, part = 0, model_id = 2", main)
        self.assertIn("price = 180, shop = true", main)
        self.assertIn("defense = 15", main)

        proc = self.run_tool(
            "content", "new", "demo-weapon", "--type", "weapon", "--id", "31001", "--name", "Workshop Edge",
            "--weapon-kind", "ls", "--attack", "300", "--kire-type", "2", "--rarity", "3", "--price", "500",
            "--model-id", "7", "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        main = (dest / "demo-weapon" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('mhgu.weapon("demo-weapon:weapon"', main)
        self.assertIn('kind = "ls", data_id = 31001, native = true', main)
        self.assertIn("price = 500, model_id = 7, rarity = 3", main)
        self.assertIn("attack = 300, kire_type = 2", main)

    def test_content_builder_localized_levels(self) -> None:
        dest = self.tmp / "content-extra"
        proc = self.run_tool(
            "content", "new", "cli-weapon", "--type", "weapon", "--id", "31005", "--name", "CLI Weapon",
            "--name-locale", "zh=命令行武器", "--description-locale", "zh=测试描述", "--weapon-kind", "ls",
            "--attack", "82,92,102", "--kire-type", "1,1,2", "--kire-level", "4,6,8", "--slots", "1,2,3",
            "--affinity", "0,10,20", "--defense", "5,8,10", "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        main = (dest / "cli-weapon" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('name = { en = "CLI Weapon", zh = "命令行武器" }', main)
        self.assertIn('description = { zh = "测试描述" }', main)
        self.assertIn("{ attack = 82, kire_type = 1, kire_level = 4, slots = 1, affinity = 0, defense = 5 }", main)
        self.assertIn("{ attack = 102, kire_type = 2, kire_level = 8, slots = 3, affinity = 20, defense = 10 }", main)

        proc = self.run_tool(
            "content", "new", "cli-armor", "--type", "armor", "--id", "1402", "--name", "CLI Helm",
            "--defense", "12,20", "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        main = (dest / "cli-armor" / "main.lua").read_text(encoding="utf-8")
        self.assertIn("{ defense = 12 },", main)
        self.assertIn("{ defense = 20 },", main)

        # invalid locale key and mismatched level counts are rejected with exit 2
        proc = self.run_tool(
            "content", "new", "bad-loc", "--type", "item", "--id", "5301", "--name", "x",
            "--name-locale", "xx=bad", "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("locale", proc.stderr)
        proc = self.run_tool(
            "content", "new", "bad-levels", "--type", "weapon", "--id", "31006", "--name", "x",
            "--attack", "82,92", "--kire-type", "1,2,3", "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("length", proc.stderr.lower())

    def test_content_builder_style_cli(self) -> None:
        dest = self.tmp / "content-style"
        proc = self.run_tool(
            "content", "new", "valor-ls", "--type", "style", "--name", "Valor LS", "--base", "valor",
            "--kinds", "ls", "--art-slots", "3", "--arts", "100,200", "--style-id", "60001",
            "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        main = (dest / "valor-ls" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('mhgu.style("valor-ls:style", {', main)
        self.assertIn('base = "valor"', main)
        self.assertIn("kinds = { 14 }", main)
        self.assertIn("art_slots = 3", main)
        self.assertIn("arts = { 100, 200 }", main)
        self.assertIn("style_id = 60001", main)
        self.assertIn("mhgu.finalize()", main)

        proc = self.run_tool(
            "content", "new", "guild-style", "--type", "style", "--name", "Guild Style",
            "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        main = (dest / "guild-style" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('base = "guild"', main)
        self.assertIn("kinds = { 7 }", main)

        proc = self.run_tool(
            "content", "new", "meta-style", "--type", "style", "--name", "Meta Style",
            "--base", "", "--kinds", "", "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        main = (dest / "meta-style" / "main.lua").read_text(encoding="utf-8")
        self.assertNotIn("base =", main)
        self.assertNotIn("kinds =", main)

        # item/armor/weapon still require --id
        proc = self.run_tool(
            "content", "new", "no-id", "--type", "item", "--name", "x", "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--id", proc.stderr)
        # style ignores --id; incompatible flags are rejected with clear messages
        proc = self.run_tool(
            "content", "new", "id-style", "--type", "style", "--id", "999", "--name", "Style",
            "--dest", str(dest), "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for args, needle in (
            (["--base", "foo"], "--base"),
            (["--kinds", "banana"], "--kinds"),
            (["--style-id", "9"], "--style-id"),
            (["--art-slots", "4"], "--art-slots"),
            (["--arts", "70000"], "--arts"),
        ):
            proc = self.run_tool(
                "content", "new", "bad-style", "--type", "style", "--name", "Bad", *args,
                "--dest", str(dest), "--relink", str(self.relink),
            )
            self.assertEqual(proc.returncode, 2, (args, proc.stdout, proc.stderr))
            self.assertIn(needle, proc.stderr)

    def test_content_builder_validation(self) -> None:
        dest = self.tmp / "content-mods"
        cases = [
            (["content", "new", "bad-item", "--type", "item", "--id", "10", "--name", "x", "--dest", str(dest)], "out of range"),
            (["content", "new", "bad-armor", "--type", "armor", "--id", "1401", "--name", "x", "--part", "9", "--dest", str(dest)], "out of range"),
            (["content", "new", "bad-kind", "--type", "weapon", "--id", "31001", "--name", "x", "--weapon-kind", "banana", "--dest", str(dest)], "invalid choice"),
            (["content", "new", "Bad ID", "--type", "item", "--id", "5301", "--name", "x", "--dest", str(dest)], "must match"),
        ]
        for args, needle in cases:
            proc = self.run_tool(*args, "--relink", str(self.relink))
            self.assertEqual(proc.returncode, 2, (args, proc.stdout, proc.stderr))
            self.assertIn(needle, proc.stderr)

        proc = self.run_tool("content", "new", "dup-mod", "--type", "item", "--id", "5301", "--name", "x", "--dest", str(dest), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.run_tool("content", "new", "dup-mod", "--type", "item", "--id", "5301", "--name", "x", "--dest", str(dest), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("already exists", proc.stderr)

        no_lib = self.tmp / "NoLibRelink"
        (no_lib / "sdk" / "runtime-mod").mkdir(parents=True)
        (no_lib / "sdk" / "runtime-mod" / "rmod_check.py").write_text("import sys\nprint('STUB_CHECK', *sys.argv[1:])\n", encoding="utf-8")
        proc = self.run_tool("content", "new", "nolib-mod", "--type", "item", "--id", "5301", "--name", "x", "--dest", str(dest), "--relink", str(no_lib))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("missing lib", proc.stderr)

    def test_paths_with_spaces(self) -> None:
        """Windows paths often contain spaces; keep argv/path handling intact."""
        relink = self.tmp / "MHGUXX Relink (x64)"
        ports = self.tmp / "MHGUXX Monster-Ports (private)"
        shutil.copytree(self.relink, relink)
        shutil.copytree(self.ports, ports)
        proc = self.run_tool("doctor", "--relink", str(relink), "--ports", str(ports), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        proc = self.run_tool("--ports", str(ports), "ports", "list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assert_cwd(proc.stdout, ports)


class ReleaseCiCliTest(unittest.TestCase):
    """CLI tests for the M4 ``release`` and ``ci init`` subcommands.

    Uses the same fake Relink tools as ``tests/test_release.py`` (fake
    check/audit JSON + token-signing pack/keygen) so no crypto, game data or
    real Relink checkout is needed.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-cli-m4-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink = self.tmp / "MHGUXX-Relink"
        sdk = self.relink / "sdk" / "runtime-mod"
        sdk.mkdir(parents=True)
        (sdk / "rmod_check.py").write_text(_FAKE_CHECK, encoding="utf-8")
        (sdk / "rmod_audit.py").write_text(_FAKE_AUDIT, encoding="utf-8")
        (sdk / "rmod_pack.py").write_text(_FAKE_PACK, encoding="utf-8")
        self.env = os.environ.copy()
        self.env["MHGUXX_RELINK"] = str(self.relink)
        self.env["MHGUXX_MONSTER_PORTS"] = str(self.tmp / "no-ports")
        self.env["PYTHONUTF8"] = "1"
        for name in (
            "STUB_CMD_LOG", "STUB_PACK_FAIL", "STUB_PACK_PARTIAL", "STUB_PACK_NO_ARCHIVE",
            "STUB_VERIFY_RC", "STUB_AUDIT_RC", "STUB_AUDIT_INVALID",
        ):
            self.env.pop(name, None)
        self.cmd_log = self.tmp / "cmd.log"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_cli(
        self, *args: str, env: dict[str, str] | None = None, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        run_env = dict(self.env if env is None else env)
        pythonpath = run_env.get("PYTHONPATH", "")
        if str(REPO) not in pythonpath.split(os.pathsep):
            run_env["PYTHONPATH"] = str(REPO) + (os.pathsep + pythonpath if pythonpath else "")
        return subprocess.run(
            [sys.executable, "-m", "rmtool", *args],
            cwd=str(cwd or REPO),
            env=run_env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def clear_log(self) -> None:
        if self.cmd_log.exists():
            self.cmd_log.unlink()

    def write_mod(
        self,
        name: str = "hello-f1",
        *,
        root: Path | None = None,
        game: str = "1.4.0",
        main_lua: str = "-- demo\nrm.log(0, 'hi')\n",
        locales: bool = True,
    ) -> Path:
        mod = (root if root is not None else self.tmp / "mods") / name
        mod.mkdir(parents=True, exist_ok=True)
        (mod / "mod.ini").write_text(
            f"[mod]\nid = {name}\nname = {name} title\nversion = 1.0.0\nkind = lua\n"
            f"api = 1\ngame = {game}\nlua = main.lua\n",
            encoding="utf-8",
        )
        (mod / "main.lua").write_text(main_lua, encoding="utf-8")
        if locales:
            loc = mod / "locales"
            loc.mkdir(exist_ok=True)
            (loc / "en.ini").write_text("name = Demo\nhelp = Help\n", encoding="utf-8")
            (loc / "zh.ini").write_text("name = 演示\nhelp = 帮助\n", encoding="utf-8")
        return mod

    # ------------------------------------------------------------------ help texts

    def test_release_and_ci_help(self) -> None:
        proc = self.run_cli("release", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for needle in (
            "MOD_DIR", "--report-only", "--out", "--key", "--pub", "--force",
            "--with-index", "--siblings", "--json", "index.json.sig",
        ):
            self.assertIn(needle, proc.stdout, needle)
        proc = self.run_cli("index", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for needle in (
            "DIR", "--out", "--sign-key", "--sig-out", "--key", "--pub", "--force",
            "--json", "exclusive", "index.json.sig",
        ):
            self.assertIn(needle, proc.stdout, needle)
        proc = self.run_cli("install", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for needle in (
            "INDEX", "ID", "--dest", "--index-sig", "--key", "--pub", "--force",
            "--dry-run", "--json", "exclusive",
        ):
            self.assertIn(needle, proc.stdout, needle)
        proc = self.run_cli("ci", "init", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for needle in ("MOD_DIR", "--out", "--relink-ref", "--mod-path", "--force", "--dry-run", "--json"):
            self.assertIn(needle, proc.stdout, needle)
        proc = self.run_cli("ci", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("init", proc.stdout)
        proc = self.run_cli("--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("release", proc.stdout)
        self.assertIn("index", proc.stdout)
        self.assertIn("install", proc.stdout)
        self.assertIn("ci", proc.stdout)

    # ------------------------------------------------------------------ release CLI

    def test_release_report_only_cli(self) -> None:
        good = self.write_mod("hello-f1")
        env = {**self.env, "STUB_CMD_LOG": str(self.cmd_log)}
        proc = self.run_cli("release", str(good), "--report-only", "--json", "--relink", str(self.relink), env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["tool"], "rmtool 0.1.0")
        self.assertEqual(payload["command"], "release")
        self.assertEqual(payload["mode"], "report")
        self.assertTrue(payload["ok"])
        self.assertIsNone(payload["archive"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["mod"]["id"], "hello-f1")
        self.assertEqual(payload["mod"]["kind"], "lua")
        self.assertEqual(payload["mod"]["risk"], "low")
        self.assertTrue(payload["checks"]["check"]["ok"])
        self.assertEqual(payload["checks"]["audit"]["risk"], "low")
        self.assertEqual(payload["checks"]["locale"]["languages"], ["en", "zh"])
        self.assertEqual(payload["checks"]["deps"]["order"], ["hello-f1"])
        self.assertTrue(payload["manual_checklist"])
        self.assertFalse((self.tmp / "dist").exists(), "report-only must not create dist/")
        self.assertFalse(self.cmd_log.exists(), "report-only must not invoke pack/keygen")

        # Human checklist.
        proc = self.run_cli("release", str(good), "--report-only", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("release: hello-f1 1.0.0 (lua, api 1, game 1.4.0)", proc.stdout)
        self.assertIn("mode: report-only (no files written)", proc.stdout)
        self.assertIn("archive: none (report-only)", proc.stdout)
        self.assertIn("manual checklist:", proc.stdout)
        self.assertIn("release: OK (report-only)", proc.stdout)
        self.assertFalse((self.tmp / "dist").exists())

        # Bad mod: valid JSON, ok=false, exit 1; human checklist exits 1 with FAILED.
        bad = self.write_mod("bad-mod", game="1.3.0", locales=False)
        proc = self.run_cli("release", str(bad), "--report-only", "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "report")
        self.assertIsNone(payload["archive"])
        self.assertTrue(any(m.startswith("check: ") for m in payload["errors"]), payload["errors"])
        self.assertFalse(payload["checks"]["check"]["ok"])
        proc = self.run_cli("release", str(bad), "--report-only", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("release: FAILED", proc.stdout)
        self.assertIn("check: mod.ini: game is not 1.4.0", proc.stdout)
        self.assertFalse((self.tmp / "dist").exists())

    def test_release_pack_signed_unsigned_and_overwrite_cli(self) -> None:
        mod = self.write_mod("signed-cli")
        # Keygen through the existing raw pack passthrough.
        keys = self.tmp / "keys"
        proc = self.run_cli("--relink", str(self.relink), "pack", "keygen", "--out", str(keys))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        key, pub = keys / "ed25519.key", keys / "ed25519.pub"
        self.assertTrue(key.is_file() and pub.is_file())

        out_dir = self.tmp / "dist"
        env = {**self.env, "STUB_CMD_LOG": str(self.cmd_log)}
        proc = self.run_cli(
            "release", str(mod), "--out", str(out_dir), "--key", str(key), "--pub", str(pub),
            "--json", "--relink", str(self.relink), env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        archive = payload["archive"]
        self.assertTrue(archive["signed"])
        self.assertTrue(archive["verified"])
        archive_path = out_dir / "signed-cli-1.0.0.rmod"
        self.assertEqual(archive["path"], str(archive_path.resolve()))
        self.assertEqual(archive["sha256"], hashlib.sha256(archive_path.read_bytes()).hexdigest())
        self.assertEqual(archive["size"], archive_path.stat().st_size)
        self.assertTrue((out_dir / "release.json").is_file())
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("# Release: signed-cli 1.0.0", markdown)
        self.assertIn(archive["sha256"], markdown)
        self.assertIn("verified: yes", markdown)
        self.assertEqual(json.loads((out_dir / "release.json").read_text(encoding="utf-8")), payload)
        entries = [json.loads(line) for line in self.cmd_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(entries[0][0], "pack")
        self.assertIn("--ed25519-key", entries[0])
        self.assertEqual(entries[1][0], "verify")
        self.assertIn("--ed25519-pub", entries[1])

        # Re-run without --force: exit 2, stderr only, outputs untouched.
        before = archive_path.read_bytes()
        proc = self.run_cli("release", str(mod), "--out", str(out_dir), "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("output already exists", proc.stderr)
        self.assertIn("--force", proc.stderr)
        self.assertEqual(archive_path.read_bytes(), before)

        # --force re-packs (unsigned this time) and overwrites all three artifacts.
        proc = self.run_cli(
            "release", str(mod), "--out", str(out_dir), "--force", "--json", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["archive"]["signed"])
        self.assertFalse(payload["archive"]["verified"])
        self.assertIn("unsigned", (out_dir / "RELEASE.md").read_text(encoding="utf-8"))
        # Staging directories are cleaned up.
        self.assertEqual(list(self.tmp.glob(".*.rmtool-release-*")), [])

    def test_release_fatal_cli(self) -> None:
        mod = self.write_mod("fatal-cli")
        keys = self.tmp / "keys"
        self.run_cli("--relink", str(self.relink), "pack", "keygen", "--out", str(keys))
        proc = self.run_cli(
            "release", str(mod), "--report-only", "--pub", str(keys / "ed25519.pub"), "--json",
            "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("--pub requires --key", proc.stderr)
        proc = self.run_cli("release", str(self.tmp / "no-such-mod"), "--report-only", "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("mod directory not found", proc.stderr)
        # A bad explicit Relink checkout is fatal and clean (no traceback).
        env = {**self.env, "MHGUXX_RELINK": str(self.tmp / "missing-relink")}
        proc = self.run_cli("release", str(mod), "--report-only", "--json", env=env, cwd=self.tmp)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("MHGUXX-Relink", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    # ------------------------------------------------------------------ release --with-index CLI

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_release_with_index_cli(self) -> None:
        mod = self.write_mod("release-index-cli")
        keys = self.tmp / "keys"
        proc = self.run_cli("--relink", str(self.relink), "pack", "keygen", "--out", str(keys))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        key, pub = keys / "ed25519.key", keys / "ed25519.pub"
        out_dir = self.tmp / "dist"
        env = {**self.env, "STUB_CMD_LOG": str(self.cmd_log)}

        proc = self.run_cli(
            "release", str(mod), "--out", str(out_dir), "--key", str(key), "--pub", str(pub),
            "--with-index", "--json", "--relink", str(self.relink), env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "pack")
        self.assertTrue(payload["archive"]["signed"])
        self.assertTrue(payload["archive"]["verified"])
        index = payload["index"]
        index_path = out_dir / "index.json"
        sig_path = out_dir / "index.json.sig"
        self.assertEqual(
            sorted(path.name for path in out_dir.iterdir()),
            ["RELEASE.md", "index.json", "index.json.sig", "release-index-cli-1.0.0.rmod", "release.json"],
        )
        self.assertEqual(index["path"], str(index_path.resolve()))
        self.assertEqual(index["count"], 1)
        self.assertEqual(index["returncode"], 0)
        self.assertEqual(
            index["signature"],
            {"path": str(sig_path.resolve()), "alg": "ed25519", "signed": True},
        )
        self.assertTrue(sig_path.is_file())
        _verify_index_signature_independent(self, index_path, sig_path, pub)
        entry = index["entries"][0]
        self.assertEqual(entry["id"], "release-index-cli")
        self.assertEqual(entry["file"], "release-index-cli-1.0.0.rmod")
        self.assertEqual(entry["sha256"], payload["archive"]["sha256"])
        self.assertTrue(entry["signed"])
        self.assertEqual(entry["signature"], "ed25519")
        self.assertEqual(json.loads((out_dir / "release.json").read_text(encoding="utf-8")), payload)
        self.assertEqual(json.loads(index_path.read_text(encoding="utf-8"))["mods"], index["entries"])
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("## Index", markdown)
        self.assertIn("- status: OK", markdown)
        self.assertIn(f"- signature: `{sig_path.resolve()}` (alg `ed25519`, signed)", markdown)
        self.assertIn("--index-sig", markdown)
        self.assertIn(entry["sha256"], markdown)
        entries = [json.loads(line) for line in self.cmd_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual([item[0] for item in entries], ["pack", "verify", "index"])
        self.assertEqual(entries[2][:2], ["index", str(out_dir.resolve())])
        self.assertIn("--ed25519-pub", entries[2])
        self.assertIn(str(pub.resolve()), entries[2])

        # Without --force the existing archive/index are refused (fatal 2, stderr only).
        before = index_path.read_bytes()
        sig_before = sig_path.read_bytes()
        proc = self.run_cli(
            "release", str(mod), "--out", str(out_dir), "--with-index", "--json", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("output already exists", proc.stderr)
        self.assertIn("--force", proc.stderr)
        self.assertEqual(index_path.read_bytes(), before)
        self.assertEqual(sig_path.read_bytes(), sig_before)

        # --force without --key re-packs/re-indexes unsigned and removes the
        # now-stale signature (no signature can appear valid for the new index).
        proc = self.run_cli(
            "release", str(mod), "--out", str(out_dir), "--with-index", "--force", "--json",
            "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["index"]["returncode"], 0)
        self.assertIsNone(payload["index"]["signature"])
        self.assertFalse(sig_path.exists())
        self.assertEqual(list(self.tmp.glob(".*.rmtool-release-*")), [])

        # Human output carries the index lines.
        proc = self.run_cli(
            "release", str(mod), "--out", str(out_dir), "--with-index", "--force", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f"index: {index_path.resolve()}", proc.stdout)
        self.assertIn("mods: 1", proc.stdout)
        self.assertIn("signature: none", proc.stdout)
        self.assertIn("release: OK (packed)", proc.stdout)

        # --with-index cannot be combined with --report-only (fatal 2, stderr only).
        proc = self.run_cli(
            "release", str(mod), "--report-only", "--with-index", "--json", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("--with-index", proc.stderr)
        self.assertIn("--report-only", proc.stderr)

        # Index failure (stale invalid archive in out) -> exit 1, report on stdout,
        # archive + reports + index written with ok=false.
        fail_out = self.tmp / "dist-fail"
        fail_out.mkdir(parents=True)
        (fail_out / "stale-bad.rmod").write_text("not an archive", encoding="utf-8")
        proc = self.run_cli(
            "release", str(mod), "--out", str(fail_out), "--with-index", "--json", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNotNone(payload["archive"])
        self.assertEqual(payload["index"]["returncode"], 1)
        self.assertTrue(any("stale-bad.rmod" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue((fail_out / "index.json").is_file())
        self.assertTrue((fail_out / "release.json").is_file())
        self.assertIn("- status: FAILED (see Errors)", (fail_out / "RELEASE.md").read_text(encoding="utf-8"))

        # Index failure via upstream rc 2 -> exit 1 with recorded returncode 2.
        rc_out = self.tmp / "dist-rc2"
        proc = self.run_cli(
            "release", str(mod), "--out", str(rc_out), "--with-index", "--json", "--relink", str(self.relink),
            env={**self.env, "STUB_INDEX_RC": "2"},
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["index"]["returncode"], 2)
        self.assertTrue(any("index failed (exit 2)" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse((rc_out / "index.json").exists())
        self.assertTrue((rc_out / "release.json").is_file())

    # ------------------------------------------------------------------ index / install CLI

    def _pack_cli_archive(self, mod: Path, out: Path) -> Path:
        proc = self.run_cli("--relink", str(self.relink), "pack", "pack", str(mod), "-o", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(out.is_file())
        return out

    def test_index_cli(self) -> None:
        dist = self.tmp / "dist"
        dist.mkdir()
        mod = self.write_mod("index-cli", locales=False)
        self._pack_cli_archive(mod, dist / "index-cli-1.0.0.rmod")

        # JSON success: default out = DIR/index.json.
        proc = self.run_cli("index", str(dist), "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["command"], "index")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["returncode"], 0)
        self.assertEqual(payload["dir"], str(dist.resolve()))
        self.assertEqual(payload["out"], str((dist / "index.json").resolve()))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["skipped"], 0)
        self.assertEqual(payload["errors"], [])
        entry = payload["entries"][0]
        self.assertEqual(entry["id"], "index-cli")
        self.assertEqual(entry["file"], "index-cli-1.0.0.rmod")
        self.assertFalse(entry["signed"])
        self.assertEqual(entry["signature"], "none")
        self.assertTrue((dist / "index.json").is_file())

        # Human success (with --force to overwrite the index we just wrote).
        proc = self.run_cli("index", str(dist), "--force", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("archives: 1", proc.stdout)
        self.assertIn("- index-cli 1.0.0 (lua, api 1, game 1.4.0) index-cli-1.0.0.rmod [signed: none]", proc.stdout)
        self.assertIn("index: OK (1 mod(s) -> ", proc.stdout)

        # Refusing to overwrite without --force: fatal 2 with structured JSON error payload.
        proc = self.run_cli("index", str(dist), "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("output already exists", proc.stderr)
        self.assertIn("--force", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertEqual(payload["entries"], [])
        self.assertEqual(payload["count"], 0)
        self.assertTrue(payload["errors"])

        # Human fatal: stderr only, stdout empty.
        proc = self.run_cli("index", str(dist), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("output already exists", proc.stderr)

        # --key and --pub are mutually exclusive (fatal 2).
        proc = self.run_cli(
            "index", str(dist), "--key", str(self.tmp / "hmac.key"), "--pub", str(self.tmp / "pub.pem"),
            "--json", "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("mutually exclusive", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)

        # A corrupt archive in DIR: exit 1, index written with the good entry, skipped reported.
        (dist / "bad-cli.rmod").write_text("junk", encoding="utf-8")
        proc = self.run_cli("index", str(dist), "--force", "--json", "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 1)
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["skipped"], 1)
        self.assertTrue(any("bad-cli.rmod" in message for message in payload["errors"]), payload["errors"])
        self.assertTrue((dist / "index.json").is_file())

        # Missing directory: fatal 2, stderr only without --json.
        proc = self.run_cli("index", str(self.tmp / "no-such-dir"), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("directory not found", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

        # Bad Relink checkout: fatal 2, no traceback.
        env = {**self.env, "MHGUXX_RELINK": str(self.tmp / "missing-relink")}
        proc = self.run_cli("index", str(dist), "--force", "--json", env=env, cwd=self.tmp)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("MHGUXX-Relink", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["returncode"], 2)
        self.assertNotIn("Traceback", proc.stderr)

    def test_install_cli(self) -> None:
        dist = self.tmp / "dist"
        dist.mkdir()
        mod = self.write_mod("install-cli", locales=False)
        arc = self._pack_cli_archive(mod, dist / "install-cli-1.0.0.rmod")
        proc = self.run_cli("index", str(dist), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        index = dist / "index.json"
        dest = self.tmp / "runtime_mods"
        target = dest / "install-cli"

        # --dry-run: verify only, writes nothing.
        proc = self.run_cli(
            "install", str(index), "install-cli", "--dest", str(dest), "--dry-run", "--json",
            "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["command"], "install")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "dry-run")
        self.assertFalse(payload["installed"])
        self.assertTrue(payload["verified"])
        self.assertIsNone(payload["check"])
        self.assertFalse(payload["already_exists"])
        self.assertEqual(payload["archive"]["file"], arc.name)
        self.assertEqual(payload["archive"]["sha256"], hashlib.sha256(arc.read_bytes()).hexdigest())
        self.assertEqual(payload["dest"], str(dest.resolve()))
        self.assertEqual(payload["target"], str(target.resolve()))
        self.assertFalse(dest.exists(), "dry-run must not create the destination")

        # Actual install: files copied + rmod_check reported.
        proc = self.run_cli(
            "install", str(index), "install-cli", "--dest", str(dest), "--json", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "install")
        self.assertTrue(payload["installed"])
        self.assertTrue(payload["verified"])
        self.assertTrue(payload["check"]["ok"])
        self.assertEqual(payload["check"]["returncode"], 0)
        self.assertEqual(payload["check"]["errors"], [])
        self.assertTrue((target / "mod.ini").is_file())
        self.assertTrue((target / "main.lua").is_file())
        self.assertEqual((target / "main.lua").read_text(encoding="utf-8"), (mod / "main.lua").read_text(encoding="utf-8"))

        # Repeating without --force is refused (exit 1, JSON report on stdout, already_exists).
        proc = self.run_cli(
            "install", str(index), "install-cli", "--dest", str(dest), "--json", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["already_exists"])
        self.assertFalse(payload["installed"])
        self.assertIsNone(payload["check"])
        self.assertTrue(any("target already exists" in message and "--force" in message for message in payload["errors"]), payload["errors"])

        # Human failure summary.
        proc = self.run_cli("install", str(index), "install-cli", "--dest", str(dest), "--relink", str(self.relink))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("install: install-cli", proc.stdout)
        self.assertIn("(already exists)", proc.stdout)
        self.assertIn("install: FAILED (1 error(s))", proc.stdout)
        self.assertNotIn("Next steps:", proc.stdout)

        # --force overwrites; human success includes enabled.txt next steps.
        proc = self.run_cli(
            "install", str(index), "install-cli", "--dest", str(dest), "--force", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("installed: yes", proc.stdout)
        self.assertIn("Next steps:", proc.stdout)
        self.assertIn("enabled.txt is optional", proc.stdout)
        self.assertIn("# off: install-cli", proc.stdout)
        self.assertIn(f"install: OK (installed {target.resolve()})", proc.stdout)

        # Default --dest is cwd-relative runtime_mods.
        game_dir = self.tmp / "game"
        game_dir.mkdir()
        proc = self.run_cli(
            "install", str(index), "install-cli", "--json", "--relink", str(self.relink), cwd=game_dir
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["dest"], str((game_dir / "runtime_mods").resolve()))
        self.assertEqual(payload["target"], str((game_dir / "runtime_mods" / "install-cli").resolve()))
        self.assertTrue((game_dir / "runtime_mods" / "install-cli" / "mod.ini").is_file())

        # Unsafe id: fatal 2, structured JSON error payload + stderr, nothing written.
        proc = self.run_cli(
            "install", str(index), "../evil", "--dest", str(dest), "--json", "--relink", str(self.relink)
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("invalid mod id", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["installed"])
        self.assertIsNone(payload["archive"])
        self.assertTrue(payload["errors"])
        self.assertFalse((self.tmp / "evil").exists())

        # Missing index: fatal 2.
        proc = self.run_cli(
            "install", str(self.tmp / "missing-index.json"), "install-cli", "--dest", str(dest),
            "--json", "--relink", str(self.relink),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("index not found", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["errors"], [f"index not found: {(self.tmp / 'missing-index.json').resolve()}"])

        # Missing positionals: argparse usage error (exit 2).
        proc = self.run_cli("install", str(index))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("ID", proc.stderr)

    # ------------------------------------------------------------------ signed index / index-sig CLI

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_signed_index_and_install_index_sig_cli(self) -> None:
        env = {**self.env, "STUB_CMD_LOG": str(self.cmd_log)}
        keys = self.tmp / "signed-index-keys"
        proc = self.run_cli("--relink", str(self.relink), "pack", "keygen", "--out", str(keys))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        key, pub = keys / "ed25519.key", keys / "ed25519.pub"
        mod = self.write_mod("signed-cli-mod", locales=False)
        dist = self.tmp / "signed-index-dist"
        dist.mkdir()
        arc = dist / "signed-cli-mod-1.0.0.rmod"
        proc = self.run_cli(
            "--relink", str(self.relink), "pack", "pack", str(mod), "-o", str(arc),
            "--ed25519-key", str(key), env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        # rmtool index --sign-key writes the detached signature; --pub verifies
        # the signed archive in the same run (options are independent).
        proc = self.run_cli(
            "index", str(dist), "--sign-key", str(key), "--pub", str(pub),
            "--json", "--relink", str(self.relink), env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        index = dist / "index.json"
        sig = dist / "index.json.sig"
        self.assertEqual(
            payload["signature"],
            {"path": str(sig.resolve()), "alg": "ed25519", "signed": True},
        )
        self.assertTrue(index.is_file())
        self.assertTrue(sig.is_file())
        _verify_index_signature_independent(self, index, sig, pub)

        # install --index-sig + --pub verifies the index signature before any
        # archive check/install; --dry-run writes nothing.
        dest = self.tmp / "runtime_mods"
        proc_dry = self.run_cli(
            "install", str(index), "signed-cli-mod", "--dest", str(dest),
            "--index-sig", str(sig), "--pub", str(pub), "--dry-run", "--json",
            "--relink", str(self.relink), env=env,
        )
        self.assertEqual(proc_dry.returncode, 0, proc_dry.stderr)
        self.assertEqual(proc_dry.stderr, "")
        dry = json.loads(proc_dry.stdout)
        self.assertTrue(dry["ok"])
        self.assertEqual(
            dry["index_signature"],
            {"path": str(sig.resolve()), "alg": "ed25519", "verified": True},
        )
        self.assertTrue(dry["archive"]["signed"])
        self.assertTrue(dry["archive"]["verified"])
        self.assertFalse(dry["installed"])
        self.assertFalse(dest.exists())

        # Human output mentions the verified index signature.
        proc_human = self.run_cli(
            "install", str(index), "signed-cli-mod", "--dest", str(dest),
            "--index-sig", str(sig), "--pub", str(pub), "--dry-run",
            "--relink", str(self.relink), env=env,
        )
        self.assertEqual(proc_human.returncode, 0, proc_human.stderr)
        self.assertIn(f"index signature: {sig.resolve()} (ed25519, verified)", proc_human.stdout)
        self.assertFalse(dest.exists())

        # Actual install verifies the signed index and installs the signed archive.
        proc = self.run_cli(
            "install", str(index), "signed-cli-mod", "--dest", str(dest),
            "--index-sig", str(sig), "--pub", str(pub), "--json",
            "--relink", str(self.relink), env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            payload["index_signature"],
            {"path": str(sig.resolve()), "alg": "ed25519", "verified": True},
        )
        self.assertTrue(payload["installed"])
        self.assertTrue(payload["verified"])
        self.assertTrue(payload["check"]["ok"])
        self.assertTrue((dest / "signed-cli-mod" / "mod.ini").is_file())

        # Tampered index byte: exit 1 signature mismatch, no upstream call/writes.
        tampered = dist / "tampered-index.json"
        tampered.write_bytes(index.read_bytes() + b" ")
        dest_tampered = self.tmp / "runtime_mods_tampered"
        self.clear_log()
        proc = self.run_cli(
            "install", str(tampered), "signed-cli-mod", "--dest", str(dest_tampered),
            "--index-sig", str(sig), "--pub", str(pub), "--json",
            "--relink", str(self.relink), env=env,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["index_signature"])
        self.assertFalse(payload["installed"])
        self.assertTrue(any("ed25519 signature mismatch" in message for message in payload["errors"]), payload["errors"])
        self.assertFalse(dest_tampered.exists())
        self.assertFalse(self.cmd_log.exists() and self.cmd_log.read_text(encoding="utf-8").strip())

        # --index-sig requires --pub (fatal 2, structured JSON error payload).
        proc = self.run_cli(
            "install", str(index), "signed-cli-mod", "--dest", str(dest),
            "--index-sig", str(sig), "--json", "--relink", str(self.relink), env=env,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--index-sig requires --pub", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["index_signature"])
        self.assertIn("--index-sig requires --pub", " ".join(payload["errors"]))

    def test_missing_cryptography_cli_hints_and_release_index_failure(self) -> None:
        # Shadow ``cryptography`` on PYTHONPATH so the lazy import fails even
        # when the real package is installed (and reproduces absence locally).
        shadow = self.tmp / "no-crypto-shadow"
        shadow.mkdir()
        (shadow / "cryptography.py").write_text(
            'raise ImportError("simulated missing cryptography package")\n',
            encoding="utf-8",
        )
        shadow_env = self.env.copy()
        existing = shadow_env.get("PYTHONPATH", "")
        shadow_env["PYTHONPATH"] = str(shadow) + (os.pathsep + existing if existing else "")

        # Under the shadow, the fake pack keygen falls back to test-token keys
        # (as it does on environments where cryptography is genuinely absent).
        keys = self.tmp / "nocrypto-keys"
        proc = self.run_cli("--relink", str(self.relink), "pack", "keygen", "--out", str(keys), env=shadow_env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        key, pub = keys / "ed25519.key", keys / "ed25519.pub"

        # rmtool index --sign-key: fatal 2 with the pip hint, structured JSON,
        # signature null, and no upstream index call.
        dist = self.tmp / "nocrypto-dist"
        dist.mkdir()
        self.clear_log()
        proc = self.run_cli(
            "index", str(dist), "--sign-key", str(key), "--json", "--relink", str(self.relink),
            env={**shadow_env, "STUB_CMD_LOG": str(self.cmd_log)},
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("python -m pip install cryptography", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["signature"])
        self.assertTrue(any("python -m pip install cryptography" in m for m in payload["errors"]), payload["errors"])
        self.assertFalse((dist / "index.json").exists())
        self.assertFalse(self.cmd_log.exists() and self.cmd_log.read_text(encoding="utf-8").strip())

        # rmtool install --index-sig: fatal 2 with the pip hint (before reading
        # the signature/parsing the index), structured JSON, nothing written.
        index = dist / "index.json"
        index.write_text(json.dumps({"format": 1, "mods": []}), encoding="utf-8")
        dest = self.tmp / "runtime_mods_nocrypto"
        proc = self.run_cli(
            "install", str(index), "hello-f1", "--dest", str(dest),
            "--index-sig", str(self.tmp / "missing.sig"), "--pub", str(pub), "--json",
            "--relink", str(self.relink), env=shadow_env,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("python -m pip install cryptography", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["index_signature"])
        self.assertTrue(any("python -m pip install cryptography" in m for m in payload["errors"]), payload["errors"])
        self.assertFalse(dest.exists())

        # rmtool release --with-index --key: signing failure is an index failure
        # (exit 1), archive/index/reports persist, no signature file, error hint.
        mod = self.write_mod("nocrypto-release", locales=False)
        out_dir = self.tmp / "dist-nocrypto"
        self.clear_log()
        proc = self.run_cli(
            "release", str(mod), "--out", str(out_dir), "--key", str(key), "--pub", str(pub),
            "--with-index", "--json", "--relink", str(self.relink),
            env={**shadow_env, "STUB_CMD_LOG": str(self.cmd_log)},
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNotNone(payload["archive"])
        self.assertEqual(payload["index"]["returncode"], 0)
        self.assertIsNone(payload["index"]["signature"])
        self.assertTrue(any(
            "index: failed to sign index" in message
            and "python -m pip install cryptography" in message
            for message in payload["errors"]
        ), payload["errors"])
        self.assertTrue((out_dir / "nocrypto-release-1.0.0.rmod").is_file())
        self.assertTrue((out_dir / "index.json").is_file())
        self.assertFalse((out_dir / "index.json.sig").exists())
        self.assertTrue((out_dir / "release.json").is_file())
        self.assertEqual(json.loads((out_dir / "release.json").read_text(encoding="utf-8")), payload)
        markdown = (out_dir / "RELEASE.md").read_text(encoding="utf-8")
        self.assertIn("- status: FAILED (see Errors)", markdown)
        self.assertIn("- signature: none", markdown)
        self.assertIn("failed to sign index", markdown)
        entries = [json.loads(line) for line in self.cmd_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual([item[0] for item in entries], ["pack", "verify", "index"])

    # ------------------------------------------------------------------ ci init CLI

    @unittest.skipUnless(shutil.which("git"), "git is required for ci init layout tests")
    def test_ci_init_cli(self) -> None:
        def git_repo(name: str, *, mod_ini: bool = True, subdir: str | None = None) -> Path:
            repo = self.tmp / name
            repo.mkdir(parents=True)
            init = subprocess.run(
                ["git", "init", "-q", str(repo)], capture_output=True, encoding="utf-8", errors="replace"
            )
            self.assertEqual(init.returncode, 0, init.stderr)
            target = repo / subdir if subdir else repo
            target.mkdir(parents=True, exist_ok=True)
            if mod_ini:
                self.write_mod(target.name, root=target.parent, locales=False)
            return repo

        env = {**self.env, "GIT_CEILING_DIRECTORIES": str(TMP_ROOT.resolve())}

        # Typical author repo: mod.ini at the repo root -> mod path ".".
        repo = git_repo("author-repo")
        proc = self.run_cli("ci", "init", str(repo), "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["tool"], "rmtool 0.1.0")
        self.assertEqual(payload["command"], "ci")
        self.assertEqual(payload["mode"], "init")
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["written"])
        self.assertEqual(payload["mod_path"], ".")
        self.assertEqual(payload["relink_ref"], "master")
        workflow_path = repo / ".github" / "workflows" / "rm-mod.yml"
        self.assertEqual(payload["path"], str(workflow_path.resolve()))
        self.assertEqual(payload["workflow"], workflow_path.read_text(encoding="utf-8"))
        self.assertIn("MHRelink/MHGUXX-Relink", payload["workflow"])
        self.assertIn("ubuntu-latest, windows-latest", payload["workflow"])
        self.assertIn("actions/upload-artifact@v4", payload["workflow"])

        # Existing workflow: refused with exit 2; --force overwrites.
        proc = self.run_cli("ci", "init", str(repo), "--json", env=env)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("workflow already exists", proc.stderr)
        error_payload = json.loads(proc.stdout)
        self.assertFalse(error_payload["ok"])
        self.assertFalse(error_payload["written"])
        proc = self.run_cli("ci", "init", str(repo), "--force", "--relink-ref", "v1.2.3", "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["relink_ref"], "v1.2.3")
        self.assertIn('RELINK_REF: "v1.2.3"', workflow_path.read_text(encoding="utf-8"))

        # Dry-run: prints YAML, writes nothing.
        repo2 = git_repo("dry-run-repo")
        proc = self.run_cli("ci", "init", str(repo2), "--dry-run", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("name: RM mod checks", proc.stdout)
        self.assertNotIn("created ", proc.stdout)
        self.assertFalse((repo2 / ".github").exists())

        # Subdirectory mod layout: mod path is relative to the repo root.
        repo3 = git_repo("subdir-repo", subdir="mods/sub-mod")
        proc = self.run_cli("ci", "init", str(repo3 / "mods" / "sub-mod"), "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["mod_path"], "mods/sub-mod")
        self.assertEqual(payload["path"], str((repo3 / ".github" / "workflows" / "rm-mod.yml").resolve()))
        self.assertIn('MOD_PATH: "mods/sub-mod"', payload["workflow"])

        # Outside git: error without --mod-path; works with --mod-path (output under MOD_DIR).
        plain = self.write_mod("plain-mod", root=self.tmp / "plain-root", locales=False)
        proc = self.run_cli("ci", "init", str(plain), "--json", env=env)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not inside a git repository", proc.stderr)
        self.assertFalse(json.loads(proc.stdout)["ok"])
        self.assertFalse((plain / ".github").exists())
        proc = self.run_cli(
            "ci", "init", str(plain), "--mod-path", ".", "--out", "ci/rm-mod.yml", "--json", env=env
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mod_path"], ".")
        self.assertEqual(payload["path"], str((plain / "ci" / "rm-mod.yml").resolve()))
        self.assertTrue((plain / "ci" / "rm-mod.yml").is_file())

        # Invalid --relink-ref and --mod-path are fatal (exit 2).
        proc = self.run_cli("ci", "init", str(repo2), "--relink-ref", "bad ref", "--json", env=env)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--relink-ref", proc.stderr)
        self.assertFalse(json.loads(proc.stdout)["ok"])
        proc = self.run_cli("ci", "init", str(repo2), "--mod-path", "../escape", "--json", env=env)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--mod-path", proc.stderr)


class CoexistCliTest(unittest.TestCase):
    """CLI tests for the M4 optional read-only ``coexist`` subcommand.

    Pure temp fixtures (no game data, no Forge code, no real Relink checkout).
    The subcommand must not require ``--relink`` or write anything.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-cli-coexist-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.env = os.environ.copy()
        for name in ("MHGUXX_RELINK", "MHGUXX_MONSTER_PORTS", "RMTOOL_TEST_REAL_RELINK"):
            self.env.pop(name, None)
        self.env["PYTHONUTF8"] = "1"
        pythonpath = self.env.get("PYTHONPATH", "")
        if str(REPO) not in pythonpath.split(os.pathsep):
            self.env["PYTHONPATH"] = str(REPO) + (os.pathsep + pythonpath if pythonpath else "")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ helpers

    def run_cli(
        self, *args: str, cwd: Path | None = None, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "rmtool", *args],
            cwd=str(cwd or REPO),
            env=self.env if env is None else env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def write_mod(self, root: Path, folder: str, *, kind: str = "lua") -> Path:
        mod = root / folder
        mod.mkdir(parents=True, exist_ok=True)
        (mod / "mod.ini").write_text(
            f"[mod]\nid = {folder.rsplit('/', 1)[-1]}\nversion = 1.0.0\nkind = {kind}\n",
            encoding="utf-8",
        )
        return mod

    def write_file(self, path: Path, data: bytes | str = b"fake") -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
        return path

    def snapshot(self, root: Path) -> list[tuple[str, int, int, int]]:
        rows: list[tuple[str, int, int, int]] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            filenames.sort()
            for name in dirnames + filenames:
                path = Path(dirpath) / name
                info = path.lstat()
                rows.append((path.relative_to(root).as_posix(), info.st_mode, info.st_size, info.st_mtime_ns))
        return rows

    # ------------------------------------------------------------------ help / dispatch

    def test_coexist_help_and_top_level_listing(self) -> None:
        proc = self.run_cli("coexist", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        for needle in (
            "usage: rmtool coexist [-h] [--json] [PATH ...]",
            "PATH",
            "--json",
            "Read-only",
            "Forge",
            "mod.ini",
            ".nro",
            "recomplauncher.json",
            "never writes",
            "validates Forge",
            "rmtool check",
            "audit",
            "deps",
            "FORGE-COEXISTENCE",
            "default: current directory",
            "when the scan completes",
            "for missing/invalid/unreadable roots",
        ):
            self.assertIn(needle, proc.stdout, needle)
        proc = self.run_cli("--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("coexist", proc.stdout)
        self.assertIn("read-only scan for Forge artifacts and RM mods", proc.stdout)
        # A typo'd command is still rejected by argparse.
        proc = self.run_cli("coexistx")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("invalid choice", proc.stderr)

    # ------------------------------------------------------------------ scan results / exit 0

    def test_coexist_mixed_json_human_and_option_order(self) -> None:
        game = self.tmp / "game"
        self.write_mod(game, "runtime_mods/hello-f1", kind="lua")
        self.write_file(game / "mods" / "ForgeBench" / "romfs" / "nativeNX" / "plugins" / "forgebench.nro", b"\x7fNRO0 fake")
        self.write_file(game / "mods" / "nativeNX" / "plugins" / "loose.nro", b"\x7fNRO0 fake")
        self.write_file(game / "recomplauncher.json", "{}\n")

        proc = self.run_cli("coexist", str(game), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(
            list(payload.keys()),
            ["tool", "command", "ok", "roots", "rm", "forge", "both_present", "warnings", "errors"],
        )
        self.assertEqual(payload["tool"], "rmtool 0.1.0")
        self.assertEqual(payload["command"], "coexist")
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["roots"], [str(game.resolve())])
        self.assertEqual(list(payload["rm"].keys()), ["count", "mods", "dirs"])
        self.assertEqual(payload["rm"]["count"], 1)
        self.assertEqual(payload["rm"]["mods"][0]["id"], "hello-f1")
        self.assertEqual(payload["rm"]["mods"][0]["kind"], "lua")
        self.assertEqual(payload["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
        self.assertEqual(list(payload["forge"].keys()), ["count", "artifacts", "dirs"])
        self.assertEqual(payload["forge"]["count"], 6)  # 2 nro + mods-dir + 2 plugins-dir + launcher
        self.assertEqual(
            [artifact["type"] for artifact in payload["forge"]["artifacts"]],
            ["nro", "nro", "mods-dir", "plugins-dir", "plugins-dir", "launcher-metadata"],
        )
        self.assertIs(payload["both_present"], True)
        self.assertEqual(len(payload["warnings"]), 4)
        self.assertIn("launcher metadata detected", payload["warnings"][0])
        self.assertIn("both Runtime Mods (1) and Forge artifacts (5) detected", payload["warnings"][1])
        self.assertIn("rm.OVERRIDE", payload["warnings"][2])
        self.assertIn("read-only coexistence check only", payload["warnings"][3])
        self.assertEqual(payload["errors"], [])

        # --json may come before or after PATH; both produce the same report.
        proc_before = self.run_cli("coexist", "--json", str(game))
        self.assertEqual(proc_before.returncode, 0, proc_before.stderr)
        self.assertEqual(json.loads(proc_before.stdout), payload)

        proc = self.run_cli("coexist", str(game))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        for needle in (
            "coexist: read-only Forge/RM coexistence scan",
            "roots: " + str(game.resolve()),
            "RM mods: 1",
            "  - hello-f1  kind=lua  ",
            "Forge artifacts: 6",
            "both_present: yes",
            "warnings:",
            "launcher metadata detected",
            "both Runtime Mods (1) and Forge artifacts (5) detected",
            "review conflicts manually",
            "rm.OVERRIDE",
            "Read-only: detects artifacts only; never writes, loads, executes or validates Forge",
            "只读检测：不修改、不加载、不验证 Forge",
            "rmtool check MOD_DIR | rmtool audit MOD_DIR | rmtool deps ROOT",
            "MHGUXX-Relink docs/FORGE-COEXISTENCE.md",
            "  - Both present: review conflicts manually",
            "coexist: OK (read-only scan; warnings do not fail; both_present is informational)",
        ):
            self.assertIn(needle, proc.stdout, needle)

    def test_coexist_rm_only_forge_only_multi_root_and_empty(self) -> None:
        rm_root = self.tmp / "rm-game"
        self.write_mod(rm_root, "runtime_mods/demo", kind="lua")
        legacy_root = self.tmp / "legacy"
        self.write_file(
            legacy_root / "mods" / "ForgeBench" / "romfs" / "nativeNX" / "plugins" / "forgebench.nro",
            b"\x7fNRO0 fake",
        )
        empty = self.tmp / "empty"
        empty.mkdir()

        # RM-only: exit 0, no warnings, both_present false.
        proc = self.run_cli("coexist", str(rm_root), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertIs(payload["ok"], True)
        self.assertIs(payload["both_present"], False)
        self.assertEqual(payload["rm"]["count"], 1)
        self.assertEqual(payload["forge"]["count"], 0)
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["errors"], [])
        proc = self.run_cli("coexist", str(rm_root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Forge artifacts: 0", proc.stdout)
        self.assertIn("both_present: no", proc.stdout)
        self.assertIn("warnings: none", proc.stdout)
        self.assertIn("coexist: OK", proc.stdout)

        # Forge-only: exit 0, no warnings, both_present false.
        proc = self.run_cli("coexist", str(legacy_root), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertIs(payload["ok"], True)
        self.assertIs(payload["both_present"], False)
        self.assertEqual(payload["rm"]["count"], 0)
        self.assertEqual(payload["forge"]["count"], 3)  # nro + mods-dir + plugins-dir
        self.assertEqual(payload["warnings"], [])
        proc = self.run_cli("coexist", str(legacy_root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("RM mods: 0", proc.stdout)
        self.assertIn("both_present: no", proc.stdout)
        self.assertIn("warnings: none", proc.stdout)

        # Multiple roots: both present -> exit 0 (informational), warnings only.
        proc = self.run_cli("coexist", str(rm_root), str(legacy_root), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertIs(payload["ok"], True)
        self.assertIs(payload["both_present"], True)
        self.assertEqual(payload["roots"], [str(rm_root.resolve()), str(legacy_root.resolve())])
        self.assertEqual(payload["rm"]["count"], 1)
        self.assertEqual(payload["forge"]["count"], 3)
        self.assertEqual(len(payload["warnings"]), 3)
        self.assertIn("both Runtime Mods (1) and Forge artifacts (3) detected", payload["warnings"][0])
        self.assertEqual(payload["errors"], [])
        proc = self.run_cli("coexist", str(rm_root), str(legacy_root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("both_present: yes", proc.stdout)
        self.assertIn("warnings:", proc.stdout)
        self.assertIn("coexist: OK", proc.stdout)

        # Empty directory: scan completes with 0/0 and an informational warning, exit 0.
        proc = self.run_cli("coexist", str(empty), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["rm"], {"count": 0, "mods": [], "dirs": []})
        self.assertEqual(payload["forge"], {"count": 0, "artifacts": [], "dirs": []})
        self.assertIs(payload["both_present"], False)
        self.assertEqual(
            payload["warnings"],
            ["no Runtime Mods (mod.ini) or Forge plugin/mod artifacts detected under the scanned roots"],
        )
        proc = self.run_cli("coexist", str(empty))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("RM mods: 0", proc.stdout)
        self.assertIn("no Runtime Mods (mod.ini) or Forge plugin/mod artifacts detected", proc.stdout)
        self.assertIn("coexist: OK", proc.stdout)

    # ------------------------------------------------------------------ fatal (exit 2)

    def test_coexist_fatal_missing_file_and_json(self) -> None:
        missing = self.tmp / "missing"
        good = self.tmp / "good"
        good.mkdir()
        file_path = self.write_file(self.tmp / "not-a-dir.txt", "x\n")

        # Human fatal: exit 2, error on stderr, nothing on stdout.
        proc = self.run_cli("coexist", str(missing))
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertTrue(proc.stderr.startswith("rmtool: error: root not found: " + str(missing)), proc.stderr)

        # JSON fatal: exit 2, stderr error line, schema-complete error report on stdout.
        proc = self.run_cli("coexist", str(missing), "--json")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("rmtool: error: root not found: " + str(missing), proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(
            list(payload.keys()),
            ["tool", "command", "ok", "roots", "rm", "forge", "both_present", "warnings", "errors"],
        )
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["roots"], [])
        self.assertEqual(payload["rm"], {"count": 0, "mods": [], "dirs": []})
        self.assertEqual(payload["forge"], {"count": 0, "artifacts": [], "dirs": []})
        self.assertIs(payload["both_present"], False)
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["errors"], ["root not found: " + str(missing)])

        # A file is not a directory -> fatal 2 (human and JSON).
        proc = self.run_cli("coexist", str(file_path))
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("root is not a directory: " + str(file_path), proc.stderr)
        proc = self.run_cli("coexist", "--json", str(file_path))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("root is not a directory: " + str(file_path), proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["errors"], ["root is not a directory: " + str(file_path)])

        # Multiple roots where one is missing: fatal 2; valid roots are still listed.
        proc = self.run_cli("coexist", str(good), str(missing), "--json")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("rmtool: error: root not found: " + str(missing), proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["roots"], [str(good.resolve())])
        self.assertEqual(payload["errors"], ["root not found: " + str(missing)])

        # Empty PATH argument is invalid too.
        proc = self.run_cli("coexist", "", "--json")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("empty root path", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["errors"], ["empty root path"])

    # ------------------------------------------------------------------ cwd / relative / symlinks / read-only

    def test_coexist_default_relative_paths_and_no_relink_required(self) -> None:
        work = self.tmp / "work"
        game = work / "game"
        self.write_mod(game, "runtime_mods/demo", kind="lua")

        # No PATH -> current directory "."; a bogus MHGUXX_RELINK must not matter (no --relink).
        env = {**self.env, "MHGUXX_RELINK": str(self.tmp / "no-such-relink")}
        before = self.snapshot(game)
        proc = self.run_cli("coexist", "--json", cwd=game, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["roots"], [str(game.resolve())])
        self.assertEqual(payload["rm"]["count"], 1)
        self.assertEqual(payload["rm"]["dirs"], [str((game / "runtime_mods").resolve())])
        self.assertEqual(payload["forge"]["count"], 0)
        self.assertIs(payload["both_present"], False)
        self.assertEqual(payload["errors"], [])
        self.assertEqual(self.snapshot(game), before, "coexist CLI modified the scanned tree")

        proc = self.run_cli("coexist", cwd=game, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("roots: " + str(game.resolve()), proc.stdout)
        self.assertIn("RM mods: 1", proc.stdout)
        self.assertIn("Forge artifacts: 0", proc.stdout)
        self.assertIn("both_present: no", proc.stdout)

        # Relative PATH resolves against the current working directory.
        proc = self.run_cli("coexist", "game", "--json", cwd=work)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["roots"], [str(game.resolve())])
        self.assertEqual(payload["rm"]["count"], 1)
        self.assertEqual(payload["warnings"], [])

        # A symlink loop in the scanned tree is skipped (never followed, never hangs).
        try:
            os.symlink(str(game), str(game / "runtime_mods" / "loop"), target_is_directory=True)
        except OSError:
            pass  # symlinks unavailable (e.g. unprivileged Windows): loop assertion skipped
        else:
            proc = self.run_cli("coexist", "game", "--json", cwd=work)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["rm"]["count"], 1)  # real mod only, not via the loop
            self.assertEqual(len(payload["warnings"]), 1)
            self.assertIn("symlink", payload["warnings"][0])
            self.assertIn("not followed", payload["warnings"][0])
            self.assertIn(str(game.resolve() / "runtime_mods" / "loop"), payload["warnings"][0])
            self.assertEqual(payload["errors"], [])


if __name__ == "__main__":
    unittest.main()
