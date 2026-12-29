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
        (sdk / "rmod_check.py").write_text(
            "import os, sys\nprint('STUB_CHECK', *sys.argv[1:])\n"
            "sys.exit(int(os.environ.get('STUB_CHECK_RC', '0')))\n",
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
