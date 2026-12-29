"""Tests for rmtool using fake Relink and Monster-Ports checkouts.

No game data, network, or real upstream checkout is required.  Temporary
directories are created under ``$TMPDIR`` (the Makefile points it at
``.work/tmp`` so nothing is written to the user's /tmp).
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
            "if os.environ.get('STUB_CHECK_STANDARD'):\n"
            "    target = args[-1] if args else 'mod'\n"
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
            "import os, sys\nprint('STUB_REGISTRY', *sys.argv[1:])\nprint('CWD=' + os.getcwd())\n"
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


if __name__ == "__main__":
    unittest.main()
