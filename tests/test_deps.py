"""Dependency graph tests with an isolated, deliberately non-SemVer SDK."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TMP = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))

FAKE_LIST = """
import configparser
import sys
from types import SimpleNamespace

assert sys.flags.isolated and sys.dont_write_bytecode and sys.flags.utf8_mode

def discover(roots):
    root, = roots
    if (root / 'mod.ini').is_file():
        return [(root.parent, root)]
    return [(root, d) for d in sorted(root.iterdir()) if (d / 'mod.ini').is_file()]

def parse(text):
    reader = configparser.ConfigParser(delimiters=('=',), strict=False, interpolation=None,
                                       inline_comment_prefixes=('#', ';'))
    reader.optionxform = str
    reader.read_string('[mod]\\n' + text)
    return {name: dict(reader[name]) for name in reader.sections()}, []

rc = SimpleNamespace(
    parse_ini_sections=parse,
    parse_version=lambda v: v if v.startswith('sdk-') else None,
    range_valid=lambda r: (r != 'bad', 'bad SDK syntax'),
    range_matches=lambda v, r: r in ('*', 'match-' + v),
)
"""


class DependencyTests(unittest.TestCase):
    def setUp(self) -> None:
        TMP.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix="deps-", dir=str(TMP))
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.sdk = self.base / "可信 SDK" / "sdk" / "runtime-mod"
        self.sdk.mkdir(parents=True)
        (self.sdk / "rmod_check.py").write_text("", encoding="utf-8")
        (self.sdk / "rmod_list.py").write_text(FAKE_LIST, encoding="utf-8")
        self.root = self.base / "作者 工作区"
        self.root.mkdir()

    def mod(self, name: str, text: str = "", root: Path | None = None) -> Path:
        path = (root or self.root) / name
        path.mkdir(parents=True)
        (path / "mod.ini").write_text(f"[mod]\nid = {name}\nversion = sdk-1\n{text}", encoding="utf-8")
        return path

    def invoke(self, *args: str, rc: int = 0, sdk: bool = True) -> str:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(REPO))
        env.pop("MHGUXX_RELINK", None)
        options = ["--relink", str(self.sdk)] if sdk else []
        result = subprocess.run([sys.executable, "-m", "rmtool", *options, "deps", *args],
                                cwd=self.root, capture_output=True, encoding="utf-8", env=env)
        self.assertEqual(result.returncode, rc, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout

    def report(self, *roots: Path, rc: int = 0) -> dict:
        return json.loads(self.invoke("--json", *map(str, roots or (self.root,)), rc=rc))

    def test_sdk_ranges_enabled_priority_and_optional_off(self) -> None:
        self.mod("Lib")
        self.mod("user", "[dependencies]\nLib=match-sdk-1 ; note\n[optional_dependencies]\nold=match-sdk-2")
        self.mod("z")
        self.mod("auto")
        self.mod("old", "[dependencies]\nmissing=*")
        self.mod("shared")
        preferences = "\ufeffuser # first\nz\nLib\n# off: old ; disabled\nold\nstale"
        path = self.root / "enabled.txt"
        path.write_text(preferences, encoding="utf-8")
        data = self.report()
        self.assertTrue(data["ok"])
        self.assertEqual(data["order"], ["z", "Lib", "user", "auto"])
        self.assertEqual(len(data["mods"]), 5)
        self.assertEqual([edge["status"] for edge in data["edges"]], ["ok", "disabled"])
        self.assertEqual(data["edges"][0]["found"], "sdk-1")
        self.assertEqual(path.read_text(encoding="utf-8"), preferences)

    def test_failure_propagation_and_conflict(self) -> None:
        self.mod("app", "[dependencies]\nbase=*")
        self.mod("base", "[dependencies]\nmissing=*")
        self.mod("other", "[optional_dependencies]\nbase=*\nabsent=*")
        self.mod("lib")
        self.mod("mismatch", "[optional_dependencies]\nlib=match-sdk-2")
        self.mod("blocked", "[conflicts]\nlib=match-sdk-1")
        self.mod("clear", "[conflicts]\nlib=match-sdk-2")
        data = self.report(rc=1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["order"], ["clear", "lib", "other"])
        edges = {(e["source"], e["target"]): e["status"] for e in data["edges"]}
        self.assertEqual(edges[("app", "base")], "failed")
        self.assertEqual(edges[("mismatch", "lib")], "version-mismatch")
        self.assertEqual(edges[("blocked", "lib")], "conflict")
        self.assertEqual(edges[("clear", "lib")], "clear")
        self.assertEqual(edges[("other", "absent")], "absent")
        self.assertEqual(edges[("other", "base")], "failed")

    def test_disabled_required_and_ignored_conflict(self) -> None:
        self.mod("lib")
        self.mod("requires", "[dependencies]\nlib=*")
        self.mod("conflicting", "[conflicts]\nlib=*")
        (self.root / "enabled.txt").write_text("# off: lib\n", encoding="utf-8")
        data = self.report(rc=1)
        self.assertEqual(data["order"], ["conflicting"])
        self.assertEqual(len(data["problems"]), 1)
        self.assertIn("disabled", data["problems"][0])

    def test_mixed_cycle_blocks_dependents_only(self) -> None:
        self.mod("a", "[load_order]\nbefore=b\nbefore=elsewhere\n[dependencies]\nb=*")
        self.mod("b")
        self.mod("dependent", "[load_order]\nafter=a")
        self.mod("independent")
        data = self.report(rc=1)
        self.assertEqual(data["order"], ["independent"])
        self.assertIn("cycle", data["problems"][0])
        self.assertEqual(len(data["edges"]), 4)
        self.assertEqual([m["status"] for m in data["mods"]].count("blocked"), 3)
        self.assertEqual([e["status"] for e in data["edges"]].count("blocked"), 3)

    def test_invalid_and_duplicate_declarations(self) -> None:
        self.mod("bad-range", "[dependencies]\nlib=bad")
        self.mod("bad-version", "version = nonsense")
        self.mod("dup", "[dependencies]\nlib=*\nlib=*")
        self.mod("self", "[conflicts]\nself=*")
        self.mod("lib")
        data = self.report(rc=1)
        self.assertEqual(data["order"], ["lib"])
        messages = "\n".join(data["problems"])
        for fragment in ("bad SDK syntax", "invalid version", "duplicate dependency", "self"):
            self.assertIn(fragment, messages)

    def test_select_roots_without_implicit_siblings_or_duplicates(self) -> None:
        user = self.mod("user", "[dependencies]\nlib=*")
        lib = self.mod("lib")
        second = self.mod("lib", root=self.base / "second")
        self.assertEqual(self.report(user, rc=1)["edges"][0]["status"], "missing")
        self.assertEqual(self.report(self.root, user, lib)["order"], ["lib", "user"])
        data = self.report(self.root, second, rc=1)
        self.assertEqual(data["order"], [])
        self.assertIn("duplicate enabled mod id", data["problems"][0])

    def test_json_errors_and_no_implicit_sdk(self) -> None:
        trap = self.root / "sdk" / "runtime-mod"
        trap.mkdir(parents=True)
        for filename in ("rmod_check.py", "rmod_list.py"):
            (trap / filename).write_text("open('executed', 'w').close()", encoding="utf-8")
        error = json.loads(self.invoke(".", "--json", rc=2, sdk=False))
        self.assertIn("trusted", error["error"])
        self.assertFalse((self.root / "executed").exists())
        self.assertIn("not a directory", self.report(self.base / "absent", rc=2)["error"])
        (self.sdk / "rmod_list.py").write_text("# obsolete SDK", encoding="utf-8")
        self.assertIn("incompatible SDK", self.report(rc=2)["error"])

    def test_human_and_graphviz(self) -> None:
        self.mod("app", "[load_order]\nafter=lib")
        self.mod("lib")
        self.assertIn("Load order: lib -> app", self.invoke("."))
        self.assertIn('"app" -> "lib"', self.invoke(".", "--dot"))
