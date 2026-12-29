"""Tests for the hardened ``rmtool.ports`` helpers.

Covers ``doctor`` (required files vs optional toolchains/Relink header),
``check_json`` (structured ``registry.py check`` wrapper) and the ``build``
preflight/dry-run validation.  Everything runs against fake Monster-Ports and
Relink checkouts under ``$RMTOOL_TEST_TMP`` / ``$TMPDIR`` / ``.work/tmp``; no
game data, network or real upstream checkout is required.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rmtool import ports

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

#: Scripts written for a healthy fake checkout (all PORTS_SCRIPTS entries).
_TOOL_MARKERS = {
    "registry": "STUB_REGISTRY",
    "build-menu": "STUB_BUILD_MENU",
    "build-port": "STUB_BUILD_PORT",
    "map-port": "STUB_MAP_PORT",
    "quest": "STUB_QUEST",
    "fourth-gen": "STUB_FOURTH_GEN",
    "pub-quests": "STUB_PUB_QUESTS",
    "arc-tool": "STUB_ARC_TOOL",
    "texwrite": "STUB_TEXWRITE",
    "tower-icons": "STUB_TOWER_ICONS",
    "source-check": "STUB_SOURCE_CHECK",
}

_FAKE_REGISTRY = """\
import os
import sys

args = sys.argv[1:]
print("STUB_REGISTRY", *args, flush=True)
if args and args[0] == "check":
    if os.environ.get("STUB_REGISTRY_FAIL"):
        print("Registry error: demo: broken registry", file=sys.stderr, flush=True)
        sys.exit(int(os.environ.get("STUB_REGISTRY_RC") or "1"))
    if "--mods" in args:
        print("Checked local build: demo-mod", flush=True)
    print("OK: 2 modules, 3 active hunts", flush=True)
sys.exit(int(os.environ.get("STUB_REGISTRY_RC") or "0"))
"""

_FAKE_BUILD_PORT = """\
import os
import sys

print("STUB_BUILD_PORT", *sys.argv[1:], flush=True)
print("CWD=" + os.getcwd(), flush=True)
"""


def _codes(issues: list[dict[str, str]], severity: str | None = None) -> list[str]:
    return [issue["code"] for issue in issues if severity is None or issue["severity"] == severity]


def _snapshot(root: Path) -> list[str]:
    """Sorted relative paths of everything under ``root`` (for no-write asserts)."""
    return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


class PortsExtraTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-ports-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.ports = self.tmp / "MHGUXX-Monster-Ports"
        self.relink = self.tmp / "MHGUXX-Relink"
        self.sdk = self.tmp / "relink-runtime"
        self.assets_root = self.tmp / "assets-root"
        self.ndk = self.tmp / "android-ndk"
        self.cc = self.tmp / "fake-gcc"
        self.cc.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self._make_ports()
        self._make_relink()
        self.sdk.mkdir(parents=True)
        (self.sdk / "mod_native.h").write_text("/* fake mod_native.h */\n", encoding="utf-8")
        self.assets_root.mkdir()
        self._make_ndk(self.ndk)
        # Isolate discovery from the host environment (empty string is falsy).
        self._env = mock.patch.dict(
            os.environ,
            {
                "MHGUXX_MONSTER_PORTS": "",
                "MHGUXX_RELINK": "",
                "ANDROID_NDK_HOME": "",
                "ANDROID_NDK_ROOT": "",
                "ANDROID_NDK": "",
                "NDK_ROOT": "",
                "NDK_HOME": "",
                "ANDROID_HOME": "",
                "ANDROID_SDK_ROOT": "",
                "STUB_REGISTRY_FAIL": "",
                "STUB_REGISTRY_RC": "",
            },
        )
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)

    # ------------------------------------------------------------------ fixtures

    def _make_ports(self) -> None:
        tools = self.ports / "tools"
        tools.mkdir(parents=True)
        for name, script in ports.PORTS_SCRIPTS.items():
            if name == "registry":
                text = _FAKE_REGISTRY
            elif name == "build-port":
                text = _FAKE_BUILD_PORT
            else:
                marker = _TOOL_MARKERS[name]
                text = (
                    "import os\nimport sys\n\n"
                    f"print('{marker}', *sys.argv[1:], flush=True)\n"
                    "print('CWD=' + os.getcwd(), flush=True)\n"
                )
            (tools / script).write_text(text, encoding="utf-8")
        port = self.ports / "ports" / "pink-rathian"
        port.mkdir(parents=True)
        (port / "recipe.py").write_text('MOD = "pink-rathian"\nLIBRARY = "pink_rathian"\nVERSION = "0.2.0"\n', encoding="utf-8")
        (port / "port.json").write_text(
            json.dumps({"module": "pink-rathian", "name": "Pink Rathian", "state": "active"}),
            encoding="utf-8",
        )

    def _make_relink(self) -> None:
        sdk = self.relink / "sdk" / "runtime-mod"
        sdk.mkdir(parents=True)
        (sdk / "rmod_check.py").write_text("print('STUB_CHECK')\n", encoding="utf-8")
        runtime = self.relink / "runtime"
        runtime.mkdir()
        (runtime / "mod_native.h").write_text("/* fake mod_native.h */\n", encoding="utf-8")

    def _make_ndk(self, ndk: Path) -> None:
        ndk.mkdir(parents=True, exist_ok=True)
        host = {"win32": "windows-x86_64", "linux": "linux-x86_64", "darwin": "darwin-x86_64"}.get(sys.platform)
        if host is None:
            return
        bin_dir = ndk / "toolchains" / "llvm" / "prebuilt" / host / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        (bin_dir / ("clang.exe" if os.name == "nt" else "clang")).write_text("", encoding="utf-8")

    # ------------------------------------------------------------------ helpers

    def healthy_doctor(self, **kwargs: object) -> dict[str, object]:
        kwargs.setdefault("relink", str(self.relink))
        kwargs.setdefault("ndk", str(self.ndk))
        return ports.doctor(str(self.ports), **kwargs)

    def valid_build_args(self, out: Path | None = None) -> list[str]:
        target = out if out is not None else self.tmp / "dist" / "pink-rathian"
        return [
            "pink-rathian",
            "--root",
            str(self.assets_root),
            "--sdk",
            str(self.sdk),
            "--cc",
            str(self.cc),
            "--ndk",
            str(self.ndk),
            "--out",
            str(target),
        ]

    def assert_cwd_line(self, stdout: str, expected: Path) -> None:
        lines = [line[4:] for line in stdout.splitlines() if line.startswith("CWD=")]
        self.assertTrue(lines, f"no CWD line in output: {stdout!r}")
        actual = os.path.normcase(str(Path(lines[-1]).resolve()))
        wanted = os.path.normcase(str(expected.resolve()))
        self.assertEqual(actual, wanted)

    # ================================================================== doctor

    def test_doctor_ok_report(self) -> None:
        report = self.healthy_doctor()
        self.assertEqual(report["tool"], "rmtool")
        self.assertEqual(report["command"], "ports")
        self.assertEqual(report["action"], "doctor")
        self.assertTrue(report["ok"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["missing"], [])
        self.assertNotIn("fatal", report)
        self.assertEqual(ports.doctor_exit_code(report), 0)

        checks = {check["name"]: check for check in report["checks"]}
        for name in (
            "tools/registry.py",
            "tools/build_port.py",
            "tools/build_menu.py",
            "tools/map_port.py",
            "ports/",
            "ports/*/port.json",
            "optional tools",
            "python",
            "git",
            "cc",
            "make",
            "ndk",
            "relink",
            "relink header",
        ):
            self.assertIn(name, checks, f"missing doctor check {name!r}")
            self.assertIn(checks[name]["status"], ("ok", "warn"), f"{name}: {checks[name]}")
            self.assertTrue(checks[name]["detail"])
        for name in (
            "tools/registry.py",
            "tools/build_port.py",
            "tools/build_menu.py",
            "tools/map_port.py",
            "ports/",
            "ports/*/port.json",
            "optional tools",
            "relink",
            "relink header",
        ):
            self.assertEqual(checks[name]["status"], "ok", f"{name}: {checks[name]}")
        if sys.platform in ("win32", "linux", "darwin"):
            self.assertEqual(checks["ndk"]["status"], "ok", checks["ndk"])
        self.assertIn("pink-rathian", checks["ports/*/port.json"]["detail"])
        self.assertEqual(checks["relink header"]["detail"], f"found: {self.relink.resolve() / 'runtime' / 'mod_native.h'}")

        # JSON contract: pure JSON round-trip (what `ports doctor --json` prints).
        self.assertEqual(json.loads(json.dumps(report)), report)

        text = ports.format_doctor(report)
        self.assertIn(f"Monster-Ports: {self.ports.resolve()}", text)
        self.assertIn("[OK  ] tools/registry.py: found: tools/registry.py", text)
        self.assertIn("[OK  ] relink header: found:", text)
        self.assertTrue(text.splitlines()[-1].startswith("ports doctor: OK"), text)
        self.assertNotIn("[MISS]", text)

    def test_doctor_json_contract(self) -> None:
        report = self.healthy_doctor()
        self.assertEqual(
            set(report),
            {"tool", "command", "action", "ok", "root", "checks", "missing", "warnings"},
        )
        for check in report["checks"]:
            self.assertEqual(set(check), {"name", "status", "detail"})
            self.assertIn(check["status"], ("ok", "warn", "missing"))
            self.assertIsInstance(check["detail"], str)
        self.assertEqual(json.loads(json.dumps(report, ensure_ascii=False)), report)

        # Missing required item: same schema, ok=false, exit 1.
        (self.ports / "tools" / "map_port.py").unlink()
        missing = self.healthy_doctor()
        self.assertEqual(
            set(missing),
            {"tool", "command", "action", "ok", "root", "checks", "missing", "warnings"},
        )
        self.assertFalse(missing["ok"])
        self.assertEqual(json.loads(json.dumps(missing, ensure_ascii=False)), missing)
        self.assertEqual(ports.doctor_exit_code(missing), 1)

        # Fatal (no checkout): documented fatal/error extras, exit 2.
        fatal = ports.doctor(str(self.tmp / "no-ports"))
        self.assertEqual(
            set(fatal),
            {"tool", "command", "action", "ok", "root", "checks", "missing", "warnings", "fatal", "error"},
        )
        self.assertEqual(json.loads(json.dumps(fatal, ensure_ascii=False)), fatal)
        self.assertEqual(ports.doctor_exit_code(fatal), 2)

    def test_doctor_optional_tool_missing_is_warning(self) -> None:
        (self.ports / "tools" / "quest.py").unlink()
        report = self.healthy_doctor()
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing"], [])
        self.assertIn("optional tools", report["warnings"])
        self.assertEqual(ports.doctor_exit_code(report), 0)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["optional tools"]["status"], "warn")
        self.assertIn("quest", checks["optional tools"]["detail"])
        text = ports.format_doctor(report)
        self.assertIn("[WARN] optional tools:", text)
        self.assertIn("ports doctor: OK (", text)

    def test_doctor_missing_required_tool_is_exit_1(self) -> None:
        (self.ports / "tools" / "build_port.py").unlink()
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["tools/build_port.py"])
        self.assertNotIn("tools/build_port.py", report["warnings"])
        self.assertEqual(ports.doctor_exit_code(report), 1)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["tools/build_port.py"]["status"], "missing")
        self.assertIn("tools/build_port.py", checks["tools/build_port.py"]["detail"])
        text = ports.format_doctor(report)
        self.assertIn("[MISS] tools/build_port.py:", text)
        self.assertIn("ports doctor: 1 missing required item(s)", text)

    def test_doctor_missing_ports_dir_is_exit_1(self) -> None:
        shutil.rmtree(self.ports / "ports")
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertIn("ports/", report["missing"])
        self.assertIn("ports/*/port.json", report["missing"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_missing_registry_data_is_exit_1(self) -> None:
        shutil.rmtree(self.ports / "ports" / "pink-rathian")  # ports/ stays, now empty
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["ports/*/port.json"])
        self.assertEqual(ports.doctor_exit_code(report), 1)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertIn("no ports/<module>/port.json", checks["ports/*/port.json"]["detail"])

    def test_doctor_module_dir_without_port_json_is_exit_1(self) -> None:
        (self.ports / "ports" / "empty-module").mkdir()
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["ports/*/port.json"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertIn("ports/empty-module/port.json", checks["ports/*/port.json"]["detail"])

    def test_doctor_invalid_port_json_is_exit_1(self) -> None:
        (self.ports / "ports" / "pink-rathian" / "port.json").write_text("{not json", encoding="utf-8")
        report = self.healthy_doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["ports/*/port.json"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertIn("invalid JSON", checks["ports/*/port.json"]["detail"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_missing_registry_marker_reports_missing_not_fatal(self) -> None:
        # _is_ports_root() needs tools/registry.py; doctor still inspects the dir
        # because it looks like a checkout (tools/ and ports/ exist).
        (self.ports / "tools" / "registry.py").unlink()
        report = self.healthy_doctor()
        self.assertNotIn("fatal", report)
        self.assertFalse(report["ok"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["missing"], ["tools/registry.py"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_missing_build_menu_marker_reports_missing_not_fatal(self) -> None:
        (self.ports / "tools" / "build_menu.py").unlink()
        report = self.healthy_doctor()
        self.assertNotIn("fatal", report)
        self.assertFalse(report["ok"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["missing"], ["tools/build_menu.py"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_fatal_missing_checkout(self) -> None:
        missing = self.tmp / "no-ports"
        report = ports.doctor(str(missing))
        self.assertTrue(report["ok"] is False)
        self.assertTrue(report["fatal"])
        self.assertIsNone(report["root"])
        self.assertEqual(report["checks"], [])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["warnings"], [])
        self.assertIn("Monster-Ports", report["error"])
        self.assertEqual(ports.doctor_exit_code(report), 2)
        self.assertEqual(json.loads(json.dumps(report)), report)
        text = ports.format_doctor(report)
        self.assertIn("Monster-Ports: (not found)", text)
        self.assertIn("ports doctor: FATAL:", text)

    def test_doctor_fatal_empty_directory(self) -> None:
        empty = self.tmp / "empty-dir"
        empty.mkdir()
        report = ports.doctor(str(empty))
        self.assertTrue(report["fatal"])
        self.assertFalse(report["ok"])
        self.assertIsNone(report["root"])
        self.assertEqual(ports.doctor_exit_code(report), 2)

    def test_doctor_cwd_discovery(self) -> None:
        nested = self.ports / "ports" / "pink-rathian"
        report = ports.doctor(cwd=str(nested), relink=str(self.relink), ndk=str(self.ndk))
        self.assertNotIn("fatal", report)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertTrue(report["ok"])

    def test_doctor_env_broken_checkout_reports_missing(self) -> None:
        # A broken checkout referenced through MHGUXX_MONSTER_PORTS is inspected
        # (exit 1, missing registry.py) rather than treated as no checkout.
        (self.ports / "tools" / "registry.py").unlink()
        with mock.patch.dict(os.environ, {"MHGUXX_MONSTER_PORTS": str(self.ports)}):
            report = ports.doctor(relink=str(self.relink), ndk=str(self.ndk))
        self.assertNotIn("fatal", report)
        self.assertFalse(report["ok"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["missing"], ["tools/registry.py"])
        self.assertEqual(ports.doctor_exit_code(report), 1)

    def test_doctor_accepts_ports_repo_object(self) -> None:
        repo = ports.discover_ports(explicit=str(self.ports))
        report = ports.doctor(repo, relink=str(self.relink), ndk=str(self.ndk))
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertTrue(report["ok"])

    def test_doctor_relink_not_found_is_warning(self) -> None:
        report = self.healthy_doctor(relink=str(self.tmp / "no-relink"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing"], [])
        self.assertIn("relink", report["warnings"])
        self.assertIn("relink header", report["warnings"])
        self.assertEqual(ports.doctor_exit_code(report), 0)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["relink"]["status"], "warn")
        self.assertEqual(checks["relink header"]["status"], "warn")
        self.assertIn("optional", checks["relink"]["detail"])

    def test_doctor_relink_header_missing_is_warning(self) -> None:
        (self.relink / "runtime" / "mod_native.h").unlink()
        report = self.healthy_doctor()
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing"], [])
        self.assertIn("relink header", report["warnings"])
        self.assertNotIn("relink", report["warnings"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["relink"]["status"], "ok")
        self.assertEqual(checks["relink header"]["status"], "warn")
        self.assertIn("runtime/mod_native.h", checks["relink header"]["detail"])
        self.assertEqual(ports.doctor_exit_code(report), 0)

    def test_doctor_ndk_missing_is_warning(self) -> None:
        report = self.healthy_doctor(ndk=str(self.tmp / "no-ndk"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing"], [])
        self.assertIn("ndk", report["warnings"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["ndk"]["status"], "warn")
        self.assertIn("--ndk directory not found", checks["ndk"]["detail"])
        self.assertEqual(ports.doctor_exit_code(report), 0)

    def test_doctor_ndk_discovered_from_environment(self) -> None:
        with mock.patch.dict(os.environ, {"ANDROID_NDK_HOME": str(self.ndk)}):
            report = ports.doctor(str(self.ports), relink=str(self.relink))
        checks = {check["name"]: check for check in report["checks"]}
        self.assertTrue(report["ok"])
        if sys.platform in ("win32", "linux", "darwin"):
            self.assertEqual(checks["ndk"]["status"], "ok", checks["ndk"])
        self.assertIn(str(self.ndk.resolve()), checks["ndk"]["detail"])

    def test_doctor_no_writes(self) -> None:
        ports_before = _snapshot(self.ports)
        relink_before = _snapshot(self.relink)
        self.healthy_doctor()
        self.assertEqual(_snapshot(self.ports), ports_before)
        self.assertEqual(_snapshot(self.relink), relink_before)

    # ================================================================== check_json

    def test_check_json_success(self) -> None:
        report = ports.check_json(str(self.ports), ["--mods", "out/runtime_mods"])
        self.assertEqual(
            set(report),
            {"tool", "command", "action", "ok", "returncode", "root", "args", "stdout", "stderr", "summary"},
        )
        self.assertEqual(report["tool"], "rmtool")
        self.assertEqual(report["command"], "ports")
        self.assertEqual(report["action"], "check")
        self.assertTrue(report["ok"])
        self.assertEqual(report["returncode"], 0)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["args"], ["--mods", "out/runtime_mods"])
        self.assertIn("STUB_REGISTRY check --mods out/runtime_mods", report["stdout"])
        self.assertIn("Checked local build: demo-mod", report["stdout"])
        self.assertEqual(report["stderr"], "")
        self.assertEqual(report["summary"], {"modules": 2, "active_hunts": 3})
        self.assertNotIn("fatal", report)
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_check_json_args_passthrough_forms(self) -> None:
        report = ports.check_json(["--base", "origin/main", "--mods", "out/x"], explicit=str(self.ports))
        self.assertEqual(report["args"], ["--base", "origin/main", "--mods", "out/x"])
        self.assertIn("STUB_REGISTRY check --base origin/main --mods out/x", report["stdout"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["summary"], {"modules": 2, "active_hunts": 3})

        repo = ports.discover_ports(explicit=str(self.ports))
        report = ports.check_json(repo, ["--base", "main"])
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["args"], ["--base", "main"])
        self.assertIn("STUB_REGISTRY check --base main", report["stdout"])
        self.assertTrue(report["ok"])

    def test_check_json_failure(self) -> None:
        with mock.patch.dict(os.environ, {"STUB_REGISTRY_FAIL": "1"}):
            report = ports.check_json([], explicit=str(self.ports))
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 1)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["args"], [])
        self.assertIn("STUB_REGISTRY check", report["stdout"])
        self.assertIn("Registry error: demo: broken registry", report["stderr"])
        self.assertIsNone(report["summary"])
        self.assertNotIn("fatal", report)
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_check_json_custom_exit_code_preserved(self) -> None:
        with mock.patch.dict(os.environ, {"STUB_REGISTRY_RC": "3"}):
            report = ports.check_json(["--mods", "out/x"], explicit=str(self.ports))
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 3)

    def test_check_json_missing_checkout_is_fatal_exit_2(self) -> None:
        report = ports.check_json(["--mods", "out/x"], explicit=str(self.tmp / "no-ports"))
        self.assertEqual(
            set(report),
            {"tool", "command", "action", "ok", "returncode", "root", "args", "stdout", "stderr", "summary", "fatal", "error"},
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 2)
        self.assertIsNone(report["root"])
        self.assertEqual(report["args"], ["--mods", "out/x"])
        self.assertEqual(report["stdout"], "")
        self.assertIn("Monster-Ports", report["stderr"])
        self.assertIsNone(report["summary"])
        self.assertTrue(report["fatal"])
        self.assertIn("Monster-Ports", report["error"])
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_check_json_missing_registry_tool_is_exit_2(self) -> None:
        (self.ports / "tools" / "registry.py").unlink()
        repo = ports.PortsRepo(self.ports)
        report = ports.check_json(repo, ["--base", "main"])
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 2)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertEqual(report["args"], ["--base", "main"])
        self.assertTrue(report["fatal"])
        self.assertIn("registry", report["error"])

    def test_check_json_cwd_discovery(self) -> None:
        nested = self.ports / "ports" / "pink-rathian"
        report = ports.check_json([], cwd=str(nested))
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["root"], str(self.ports.resolve()))
        self.assertIn("STUB_REGISTRY check", report["stdout"])

    def test_check_json_registry_trailer_format(self) -> None:
        # check_json relies on the "OK: N modules, M active hunts" trailer; the
        # fake registry prints the same shape as the real tools/registry.py.
        report = ports.check_json(["--mods", "out/runtime_mods"], explicit=str(self.ports))
        lines = [line for line in report["stdout"].splitlines() if line.strip()]
        self.assertEqual(lines[-1], "OK: 2 modules, 3 active hunts")

    def test_check_json_no_writes(self) -> None:
        before = _snapshot(self.ports)
        ports.check_json([], explicit=str(self.ports))
        self.assertEqual(_snapshot(self.ports), before)

    # ================================================================== build preflight

    def test_preflight_valid_full_args(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        args = self.valid_build_args()
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(issues, [])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        self.assertFalse(out.exists())

        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("dry-run: ports build", text)
        self.assertIn(f"Monster-Ports: {self.ports.resolve()}", text)
        self.assertIn("target: pink-rathian", text)
        self.assertIn("issues: none", text)
        self.assertIn("validation: OK", text)
        self.assertNotIn("errors:", text)
        self.assertNotIn("warnings:", text)
        self.assertIn("would run", text)
        self.assertIn("build_port.py", text)
        self.assertIn("pink-rathian", text)
        self.assertIn("--out", text)
        self.assertIn(str(out), text)
        self.assertNotIn("--dry-run", text)
        self.assertFalse(out.exists(), "dry-run must not create --out or its parent")
        self.assertFalse(out.parent.exists(), "dry-run must not create --out parent")

    def test_preflight_valid_equals_form_and_reordered_module(self) -> None:
        out = self.tmp / "dist" / "eq"
        args = [
            f"--sdk={self.sdk}",
            "--root",
            str(self.assets_root),
            f"--cc={self.cc}",
            f"--ndk={self.ndk}",
            f"--out={out}",
            "pink-rathian",
        ]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(issues, [])
        self.assertFalse(out.exists())

    def test_preflight_valid_stray_dry_run_token_ignored(self) -> None:
        args = [*self.valid_build_args(), "--dry-run"]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(issues, [])
        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("validation: OK", text)
        self.assertIn("would run", text)
        self.assertNotIn("--dry-run", text)

    def test_preflight_relative_paths_resolve_against_ports_root(self) -> None:
        # build_port.py runs with cwd=<ports root>, so relative --sdk/--root/
        # --ndk/--out are relative to the checkout, not to rmtool's cwd.
        (self.ports / "sdk").mkdir()
        (self.ports / "sdk" / "mod_native.h").write_text("/* fake */\n", encoding="utf-8")
        (self.ports / "assets").mkdir()
        (self.ports / "ndk").mkdir()
        args = [
            "pink-rathian",
            "--root",
            "assets",
            "--sdk",
            "sdk",
            "--cc",
            str(self.cc),
            "--ndk",
            "ndk",
            "--out",
            "rel-out",
        ]
        self.assertEqual(ports.preflight_build(self.ports, args), [])
        (self.ports / "rel-out").mkdir()
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("rel-out", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_missing_out_is_error(self) -> None:
        args = [
            "pink-rathian",
            "--root",
            str(self.assets_root),
            "--sdk",
            str(self.sdk),
            "--cc",
            str(self.cc),
            "--ndk",
            str(self.ndk),
        ]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["missing-out"])
        self.assertEqual(set(issues[0]), {"severity", "code", "message"})
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("errors:", text)
        self.assertIn("[ERROR] missing-out:", text)
        self.assertIn("--out", text)
        self.assertIn("validation: FAILED (1 error(s))", text)
        self.assertNotIn("would run", text)

    def test_preflight_empty_out_is_error(self) -> None:
        issues = ports.preflight_build(self.ports, ["pink-rathian", "--out="])
        errors = [issue for issue in issues if issue["severity"] == "error"]
        self.assertEqual([issue["code"] for issue in errors], ["missing-out"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_out_exists_is_error(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        out.mkdir(parents=True)
        issues = ports.preflight_build(self.ports, self.valid_build_args(out=out))
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertIn("--out already exists", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_out_existing_file_is_error(self) -> None:
        out = self.tmp / "dist" / "existing-file"
        out.parent.mkdir(parents=True)
        out.write_text("x", encoding="utf-8")
        issues = ports.preflight_build(self.ports, self.valid_build_args(out=out))
        self.assertEqual(_codes(issues, "error"), ["out-exists"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_out_parent_is_file_is_error(self) -> None:
        blocker = self.tmp / "blocker"
        blocker.write_text("not a dir", encoding="utf-8")
        issues = ports.preflight_build(self.ports, self.valid_build_args(out=blocker / "pink-rathian"))
        self.assertEqual(_codes(issues, "error"), ["out-parent-not-directory"])
        self.assertIn("not a directory", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_invalid_module_is_error(self) -> None:
        out = self.tmp / "dist" / "bad"
        issues = ports.preflight_build(self.ports, ["nope", *self.valid_build_args(out=out)[1:]])
        self.assertEqual(_codes(issues, "error"), ["module-not-found"])
        self.assertIn("nope", issues[0]["message"])
        self.assertIn("ports/nope/recipe.py", issues[0]["message"])
        self.assertIn("pink-rathian", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_build_plan(self.ports, ["nope", *self.valid_build_args(out=out)[1:]])
        self.assertIn("validation: FAILED", text)
        self.assertIn("module-not-found", text)
        self.assertNotIn("would run", text)

    def test_preflight_module_without_recipe_is_error(self) -> None:
        # Registry-only entries (port.json but no recipe.py) cannot be built.
        only = self.ports / "ports" / "registry-only"
        only.mkdir()
        (only / "port.json").write_text(json.dumps({"module": "registry-only"}), encoding="utf-8")
        issues = ports.preflight_build(self.ports, ["registry-only", "--out", str(self.tmp / "dist" / "x")])
        self.assertEqual(_codes(issues, "error"), ["module-not-found"])
        self.assertIn("available: pink-rathian", issues[0]["message"])

    def test_preflight_invalid_module_name_is_error(self) -> None:
        for module in ("../pink-rathian", "ports/pink-rathian", ".", ".."):
            with self.subTest(module=module):
                issues = ports.preflight_build(self.ports, [module, "--out", str(self.tmp / "dist" / "x")])
                self.assertIn("invalid-module", _codes(issues, "error"))
                self.assertEqual(ports.preflight_exit_code(issues), 2)

    def test_preflight_bad_sdk_is_error(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        base = self.valid_build_args(out=out)
        sdk_index = base.index("--sdk") + 1

        empty_sdk = self.tmp / "empty-sdk"
        empty_sdk.mkdir()
        args = list(base)
        args[sdk_index] = str(empty_sdk)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["sdk-missing-header"])
        self.assertIn("mod_native.h", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        missing_sdk = self.tmp / "no-such-sdk"
        args = list(base)
        args[sdk_index] = str(missing_sdk)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["sdk-not-found"])
        self.assertIn("--sdk directory not found", issues[0]["message"])

        file_sdk = self.tmp / "sdk-file"
        file_sdk.write_text("x", encoding="utf-8")
        args = list(base)
        args[sdk_index] = str(file_sdk)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["sdk-not-found"])

    def test_preflight_bad_root_is_error(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        base = self.valid_build_args(out=out)
        root_index = base.index("--root") + 1
        args = list(base)
        args[root_index] = str(self.tmp / "no-such-root")
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["root-not-found"])
        self.assertIn("--root directory not found", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        file_root = self.tmp / "root-file"
        file_root.write_text("x", encoding="utf-8")
        args = list(base)
        args[root_index] = str(file_root)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["root-not-found"])

    def test_preflight_bad_ndk_is_error(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        base = self.valid_build_args(out=out)
        ndk_index = base.index("--ndk") + 1
        args = list(base)
        args[ndk_index] = str(self.tmp / "no-such-ndk")
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["ndk-not-found"])
        self.assertIn("--ndk directory not found", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)

        file_ndk = self.tmp / "ndk-file"
        file_ndk.write_text("x", encoding="utf-8")
        args = list(base)
        args[ndk_index] = str(file_ndk)
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), ["ndk-not-found"])

    def test_preflight_unknown_and_malformed_args_are_errors(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        cases = [
            ("unknown option", ["pink-rathian", "--out", str(out), "--bogus"], "unknown-argument"),
            ("short option", ["pink-rathian", "--out", str(out), "-x"], "unknown-argument"),
            ("missing value", ["pink-rathian", "--out"], "missing-value"),
            ("missing module", ["--out", str(out)], "missing-module"),
            ("extra positional", ["pink-rathian", "extra", "--out", str(out)], "unexpected-argument"),
        ]
        for label, args, code in cases:
            with self.subTest(case=label):
                issues = ports.preflight_build(self.ports, args)
                self.assertIn(code, _codes(issues, "error"), issues)
                self.assertEqual(ports.preflight_exit_code(issues), 2)
                text = ports.format_build_plan(self.ports, args, issues)
                self.assertIn("validation: FAILED", text)
                self.assertNotIn("would run", text)

    def test_preflight_missing_optional_flags_warn_only(self) -> None:
        # Only MODULE + --out are hard requirements; the task contract validates
        # --sdk/--ndk/--root "when provided", so omitted real-build flags warn.
        out = self.tmp / "dist" / "minimal"
        args = ["pink-rathian", "--out", str(out)]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(
            _codes(issues, "warning"),
            ["missing-sdk", "missing-root", "missing-ndk", "missing-cc"],
        )
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("warnings:", text)
        self.assertIn("[WARN] missing-sdk:", text)
        self.assertIn("validation: OK (4 warning(s))", text)
        self.assertIn("would run", text)
        self.assertFalse(out.exists())

    def test_preflight_partial_optional_flags(self) -> None:
        out = self.tmp / "dist" / "partial"
        args = [
            "pink-rathian",
            "--root",
            str(self.assets_root),
            "--sdk",
            str(self.sdk),
            "--cc",
            str(self.cc),
            "--out",
            str(out),
        ]
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(_codes(issues, "warning"), ["missing-ndk"])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        text = ports.format_build_plan(self.ports, args, issues)
        self.assertIn("validation: OK (1 warning(s))", text)

    def test_preflight_missing_port_json_is_warning(self) -> None:
        (self.ports / "ports" / "pink-rathian" / "port.json").unlink()
        issues = ports.preflight_build(self.ports, self.valid_build_args())
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(_codes(issues, "warning"), ["module-not-registered"])
        self.assertIn("port.json", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 0)

    def test_preflight_unresolvable_cc_is_warning(self) -> None:
        out = self.tmp / "dist" / "pink-rathian"
        base = self.valid_build_args(out=out)
        cc_index = base.index("--cc") + 1
        # Bare PATH command not present here: a warning, never a hard error.
        args = list(base)
        args[cc_index] = "definitely-no-such-compiler-xyz"
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(_codes(issues, "warning"), ["cc-not-found"])
        self.assertEqual(ports.preflight_exit_code(issues), 0)
        # Path-like --cc that does not exist: also only a warning.
        args = list(base)
        args[cc_index] = str(self.tmp / "no-such-cc")
        issues = ports.preflight_build(self.ports, args)
        self.assertEqual(_codes(issues, "error"), [])
        self.assertEqual(_codes(issues, "warning"), ["cc-not-found"])
        self.assertEqual(ports.preflight_exit_code(issues), 0)

    def test_preflight_missing_build_runner_is_error(self) -> None:
        bare = self.tmp / "bare-root"
        (bare / "ports" / "pink-rathian").mkdir(parents=True)
        (bare / "ports" / "pink-rathian" / "recipe.py").write_text("MOD = 'pink-rathian'\n", encoding="utf-8")
        (bare / "ports" / "pink-rathian" / "port.json").write_text("{}", encoding="utf-8")
        out = self.tmp / "dist" / "bare"
        issues = ports.preflight_build(str(bare), ["pink-rathian", "--out", str(out)])
        self.assertIn("build-port-missing", _codes(issues, "error"))
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_build_plan(str(bare), ["pink-rathian", "--out", str(out)], issues)
        self.assertIn("tools/build_port.py", text)
        self.assertIn("validation: FAILED", text)

    def test_preflight_missing_checkout_is_error(self) -> None:
        out = self.tmp / "dist" / "pink"
        missing = self.tmp / "no-ports"
        args = ["pink-rathian", "--out", str(out)]
        issues = ports.preflight_build(str(missing), args)
        self.assertEqual(_codes(issues, "error"), ["ports-not-found"])
        self.assertIn("Monster-Ports", issues[0]["message"])
        self.assertEqual(ports.preflight_exit_code(issues), 2)
        text = ports.format_build_plan(str(missing), args, issues)
        self.assertIn("Monster-Ports: (not found)", text)
        self.assertIn("ports-not-found", text)
        self.assertNotIn("would run", text)

        # None + explicit= performs strict discovery like --ports.
        issues = ports.preflight_build(None, args, explicit=str(missing))
        self.assertEqual(_codes(issues, "error"), ["ports-not-found"])
        self.assertIn("Monster-Ports", issues[0]["message"])

    def test_preflight_and_format_no_writes(self) -> None:
        before = _snapshot(self.ports)
        out = self.tmp / "dist" / "pink-rathian"
        args = self.valid_build_args(out=out)
        issues = ports.preflight_build(self.ports, args)
        ports.format_build_plan(self.ports, args, issues)
        self.assertEqual(_snapshot(self.ports), before)
        self.assertFalse(out.exists())
        self.assertFalse(out.parent.exists())

    def test_existing_build_passthrough_unchanged(self) -> None:
        repo = ports.discover_ports(explicit=str(self.ports))
        proc = repo.run_tool("build-port", ["pink-rathian", "--out", "/abs/out"], capture=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STUB_BUILD_PORT pink-rathian --out /abs/out", proc.stdout)
        self.assert_cwd_line(proc.stdout, self.ports)
        builtin = repo.run_tool("registry", ["check", "--mods", "out/runtime_mods"], capture=True)
        self.assertEqual(builtin.returncode, 0)
        self.assertIn("STUB_REGISTRY check --mods out/runtime_mods", builtin.stdout)


if __name__ == "__main__":
    unittest.main()
