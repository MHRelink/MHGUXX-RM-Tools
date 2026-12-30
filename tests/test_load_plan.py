"""Static load-plan tests. No SDK, game data or network required."""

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

class LoadPlanTests(unittest.TestCase):
    def setUp(self) -> None:
        TMP.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix="load-plan-", dir=str(TMP))
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "作者 工作区"
        self.root.mkdir()

    def mod(self, name: str, text: str = "", root: Path | None = None) -> Path:
        path = (root or self.root) / name
        path.mkdir(parents=True)
        (path / "mod.ini").write_text(f"[mod]\nid = {name}\nversion = 1.0.0\n{text}", encoding="utf-8")
        return path

    def invoke(self, *args: str, rc: int = 0) -> str:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(REPO))
        env.pop("MHGUXX_RELINK", None)
        result = subprocess.run([sys.executable, "-m", "rmtool", "load-plan", *args],
                                cwd=self.root, capture_output=True, encoding="utf-8", env=env)
        self.assertEqual(result.returncode, rc, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout

    def report(self, *roots: Path, rc: int = 0) -> dict:
        return json.loads(self.invoke("--json", *map(str, roots or (self.root,)), rc=rc))

    def test_runtime_ranges_enabled_priority_and_optional_off(self) -> None:
        self.mod("Lib")
        self.mod("user", "[dependencies]\nLib=1.0.0 ; note\n[optional_dependencies]\nold=2.0.0")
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
        self.assertEqual(data["edges"][0]["found"], "1.0.0")
        self.assertEqual(path.read_text(encoding="utf-8"), preferences)

    def test_failure_propagation_and_conflict(self) -> None:
        self.mod("app", "[dependencies]\nbase=*")
        self.mod("base", "[dependencies]\nmissing=*")
        self.mod("other", "[optional_dependencies]\nbase=*\nabsent=*")
        self.mod("lib")
        self.mod("mismatch", "[optional_dependencies]\nlib=2.0.0")
        self.mod("blocked", "[conflicts]\nlib=1.0.0")
        self.mod("clear", "[conflicts]\nlib=2.0.0")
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
        for fragment in ("bad version range", "invalid version", "duplicate dependency", "self"):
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
        self.mod("example")
        self.assertEqual(self.report()["order"], ["example"])
        self.assertFalse((self.root / "executed").exists())
        self.assertIn("not a directory", self.report(self.base / "absent", rc=2)["error"])

    def test_exact_version_and_interval_endpoints(self) -> None:
        self.mod("lib")
        self.mod("exact", "[dependencies]\nlib=1.0.0")
        self.mod("inclusive", "[dependencies]\nlib=[1.0.0, 2.0.0)")
        self.mod("exclusive", "[dependencies]\nlib=(0.0.0,1.0.0)")
        self.mod("broken", "[dependencies]\nlib=1.0.0 || [1.0.0,wrong)")
        data = self.report(rc=1)
        self.assertEqual(data["order"], ["lib", "exact", "inclusive"])
        self.assertEqual({edge["source"]: edge["status"] for edge in data["edges"]}, {
            "exact": "ok", "inclusive": "ok", "exclusive": "version-mismatch", "broken": "invalid-source"
        })
        self.assertTrue(any("bad version range" in problem for problem in data["problems"]))

    def test_human_and_graphviz(self) -> None:
        self.mod("app", "[load_order]\nafter=lib")
        self.mod("lib")
        self.assertIn("Load order: lib -> app", self.invoke("."))
        self.assertIn('"app" -> "lib"', self.invoke(".", "--dot"))

    def test_examples_tiers_demo_plan(self) -> None:
        """The checked-in examples/tiers-demo fixture plans cleanly (advisories only)."""
        data = json.loads(self.invoke("--json", str(REPO / "examples" / "tiers-demo")))
        self.assertIs(data["ok"], True)
        self.assertEqual(data["problems"], [])
        self.assertEqual(data["order"], ["lib-a", "lib-b", "nice", "rival", "user"])
        self.assertEqual(
            data["aliases"],
            {"nice-lib": ["nice"], "shared-extra": ["lib-b"], "shared-lib": ["lib-a"]},
        )
        self.assertEqual(
            data["advisories"],
            [
                "user: suggests hint-lib *: missing",
                "user: soft_conflicts rival >=1.0.0: soft-conflict (found 2.0.0)",
            ],
        )
        edges = {(e["source"], e["target"]): e for e in data["edges"]}
        self.assertEqual(edges[("user", "shared-lib")]["providers"], ["lib-a 1.0.0"])
        self.assertEqual(edges[("user", "nice-lib")]["providers"], ["nice 1.5.0"])
        self.assertEqual(edges[("user", "rival")]["status"], "soft-conflict")
        self.assertEqual(edges[("user", "shared-extra")]["status"], "ok")

    # ------------------------------------------------------------------ tiers / provides / advisories

    def test_tiers_provides_and_advisories(self) -> None:
        self.mod("lib-a", "provides = shared-lib\n")
        self.mod("nice", "provides = nice-lib\n")
        self.mod("rival")
        self.mod("early", "[load_order]\nbefore = shared-lib\n")
        self.mod(
            "user",
            "[dependencies]\nshared-lib = >=1.0.0\n"
            "[recommends]\nnice-lib = >=1.0.0\n"
            "[suggests]\nhint-lib = *\n"
            "[soft_conflicts]\nrival = >=1.0.0\n",
        )

        data = self.report()
        self.assertIs(data["ok"], True)
        self.assertEqual(data["problems"], [])
        self.assertEqual(data["order"], ["early", "lib-a", "nice", "rival", "user"])
        self.assertEqual(
            data["aliases"],
            {"nice-lib": ["nice"], "shared-lib": ["lib-a"]},
        )
        self.assertEqual({m["id"]: m["provides"] for m in data["mods"]}, {
            "early": [], "lib-a": ["shared-lib"], "nice": ["nice-lib"], "rival": [], "user": [],
        })
        edges = {(e["source"], e["target"]): e for e in data["edges"]}
        req = edges[("user", "shared-lib")]
        self.assertEqual(req["kind"], "required")
        self.assertEqual(req["status"], "ok")
        self.assertTrue(req["alias"])
        self.assertEqual(req["providers"], ["lib-a 1.0.0"])
        rec = edges[("user", "nice-lib")]
        self.assertEqual((rec["kind"], rec["status"], rec["alias"], rec["providers"]), ("recommends", "ok", True, ["nice 1.0.0"]))
        sug = edges[("user", "hint-lib")]
        self.assertEqual((sug["kind"], sug["status"]), ("suggests", "missing"))
        self.assertNotIn("alias", sug)  # no provider: plain missing target, old edge shape
        soft = edges[("user", "rival")]
        self.assertEqual((soft["kind"], soft["status"]), ("soft_conflicts", "soft-conflict"))
        self.assertNotIn("alias", soft)
        self.assertEqual(edges[("early", "shared-lib")]["kind"], "before")
        self.assertEqual(edges[("early", "shared-lib")]["status"], "ok")
        # Advisories never fail the plan; they are reported separately.
        self.assertEqual(
            data["advisories"],
            [
                "user: suggests hint-lib *: missing",
                "user: soft_conflicts rival >=1.0.0: soft-conflict (found 1.0.0)",
            ],
        )
        # The human output prints advisories but keeps exit code 0.
        human = self.invoke(".")
        self.assertIn("Load order: early -> lib-a -> nice -> rival -> user", human)
        self.assertIn("user -> shared-lib (required >=1.0.0): ok", human)
        self.assertIn("user -> rival (soft_conflicts >=1.0.0): soft-conflict", human)
        self.assertIn("Advisories:", human)
        self.assertIn("~ user: suggests hint-lib *: missing", human)

    def test_tiers_hard_failures_and_provides_validation(self) -> None:
        self.mod("prov", "provides = shared-lib\n")
        self.mod("user-mismatch", "[dependencies]\nshared-lib = >=2.0.0\n")
        self.mod("user-conflict", "[conflicts]\nshared-lib = >=1.0.0\n")
        self.mod("user-missing", "[dependencies]\nghost = >=1.0.0\n")
        self.mod("dup", "[dependencies]\nprov = *\n[recommends]\nprov = *\n")
        self.mod("bad-prov", "provides = bad!alias\n")
        self.mod("bad-range", "[dependencies]\nprov = bad\n")

        data = self.report(rc=1)
        self.assertIs(data["ok"], False)
        text = "\n".join(data["problems"])
        self.assertIn("user-mismatch: required alias 'shared-lib' >=2.0.0: version-mismatch (providers prov 1.0.0)", text)
        self.assertIn("user-conflict: conflict alias 'shared-lib' >=1.0.0: conflict (providers prov 1.0.0)", text)
        self.assertIn("user-missing: required ghost >=1.0.0: missing", text)
        self.assertIn("dup: duplicate dependency entry 'prov'", text)
        self.assertIn("bad-prov: [mod] provides has bad alias 'bad!alias'", text)
        self.assertIn("bad-range: bad version range 'bad' for prov", text)
        # Invalid mods are reported invalid, not ready; advisory edge on dup is not evaluated.
        statuses = {m["id"]: m["status"] for m in data["mods"]}
        self.assertEqual(statuses["dup"], "invalid")
        self.assertEqual(statuses["bad-prov"], "invalid")
        self.assertEqual(statuses["bad-range"], "invalid")
        self.assertEqual(statuses["user-mismatch"], "failed")
        self.assertEqual(statuses["user-conflict"], "failed")
        self.assertEqual(statuses["user-missing"], "failed")
        self.assertEqual(statuses["prov"], "ready")
        self.assertEqual(data["order"], ["prov"])

    def test_alias_order_cycle_reports_participants_and_edges(self) -> None:
        self.mod("alias-a", "provides = cyc-b\n[load_order]\nafter = cyc-a\n")
        self.mod("alias-b", "provides = cyc-a\n[load_order]\nafter = cyc-b\n")
        self.mod("independent")
        self.mod("tail", "[load_order]\nafter = alias-a\n")

        data = self.report(rc=1)
        self.assertIs(data["ok"], False)
        self.assertEqual(data["order"], ["independent"])
        self.assertEqual(len(data["problems"]), 1)
        self.assertEqual(
            data["problems"][0],
            "dependency/load-order cycle among: alias-a, alias-b, tail "
            "(alias-a after alias 'cyc-a' -> alias-b; alias-b after alias 'cyc-b' -> alias-a; tail after alias-a)",
        )
        statuses = {m["id"]: m["status"] for m in data["mods"]}
        self.assertEqual(statuses["alias-a"], "blocked")
        self.assertEqual(statuses["alias-b"], "blocked")
        self.assertEqual(statuses["tail"], "blocked")
        self.assertEqual(statuses["independent"], "ready")
        edges = {(e["source"], e["target"]): e["status"] for e in data["edges"]}
        self.assertEqual(edges[("alias-a", "cyc-a")], "blocked")
        self.assertEqual(edges[("alias-b", "cyc-b")], "blocked")
        self.assertEqual(edges[("tail", "alias-a")], "blocked")

        # Required alias cycle (separate root).
        other = self.base / "required-alias-cycle"
        other.mkdir()
        self.mod("a", "provides = a-alias\n[dependencies]\nb-alias = *\n", root=other)
        self.mod("b", "provides = b-alias\n[dependencies]\na-alias = *\n", root=other)
        req = json.loads(self.invoke("--json", str(other), rc=1))
        self.assertEqual(
            req["problems"],
            [
                "dependency/load-order cycle among: a, b "
                "(a requires alias 'b-alias' -> b; b requires alias 'a-alias' -> a)"
            ],
        )
        self.assertEqual(req["order"], [])

    def test_multi_provider_or_wait_does_not_create_false_cycle(self) -> None:
        self.mod("p1", "provides = shared\n")
        self.mod("p2", "provides = shared\n[dependencies]\napp = >=1.0.0\n")
        self.mod("app", "[dependencies]\nshared = >=1.0.0\n")

        data = self.report()
        self.assertIs(data["ok"], True)
        self.assertEqual(data["problems"], [])
        # app waits for ANY matching provider: p1 unlocks app, then p2 loads.
        self.assertEqual(data["order"], ["p1", "app", "p2"])

        # Only the cyclic provider matches the range -> real cycle.
        other = self.base / "or-range-cycle"
        other.mkdir()
        self.mod("p1", "provides = shared\n", root=other)
        self.mod("p2", "provides = shared\n[dependencies]\napp = >=1.0.0\n", root=other)
        self.mod("app", "[dependencies]\nshared = >=2.0.0\n", root=other)
        (other / "p1" / "mod.ini").write_text(
            "[mod]\nid = p1\nversion = 1.0.0\nprovides = shared\n", encoding="utf-8"
        )
        (other / "p2" / "mod.ini").write_text(
            "[mod]\nid = p2\nversion = 2.0.0\nprovides = shared\n[dependencies]\napp = >=1.0.0\n",
            encoding="utf-8",
        )
        cyclic = json.loads(self.invoke("--json", str(other), rc=1))
        self.assertIs(cyclic["ok"], False)
        self.assertEqual(cyclic["order"], ["p1"])
        self.assertEqual(
            cyclic["problems"],
            [
                "dependency/load-order cycle among: app, p2 "
                "(app requires alias 'shared' -> p2; p2 requires app)"
            ],
        )

    def test_alias_self_reference_and_exact_id_precedence(self) -> None:
        self.mod("solo", "provides = loop-alias\n[dependencies]\nloop-alias = *\n")
        self.mod("adv-self", "provides = hint-alias\n[recommends]\nhint-alias = *\n")
        data = self.report(rc=1)
        self.assertIs(data["ok"], False)
        self.assertIn("solo: required alias 'loop-alias' *: self (providers solo 1.0.0)", "\n".join(data["problems"]))
        # Advisory self-alias is an advisory only, never a problem.
        self.assertFalse(any("adv-self" in problem for problem in data["problems"]))
        self.assertIn("adv-self: recommends alias 'hint-alias' *: self (providers adv-self 1.0.0)", data["advisories"])
        self.assertEqual({m["id"]: m["status"] for m in data["mods"]}["solo"], "failed")

        # Exact id wins over an alias provider.
        other = self.base / "exact-wins"
        other.mkdir()
        self.mod("shared-lib", "", root=other)
        self.mod("prov", "provides = shared-lib\n", root=other)
        self.mod("user", "[dependencies]\nshared-lib = >=2.0.0\n", root=other)
        exact = json.loads(self.invoke("--json", str(other), rc=1))
        req = next(e for e in exact["edges"] if e["source"] == "user")
        self.assertNotIn("alias", req)
        self.assertNotIn("providers", req)
        self.assertEqual(req["status"], "version-mismatch")
        self.assertEqual(req["found"], "1.0.0")

        # Disabled providers do not satisfy aliases; a ready matching provider does.
        off_root = self.base / "disabled-provider"
        off_root.mkdir()
        self.mod("opt-a", "", root=off_root)
        self.mod("opt-b", "", root=off_root)
        self.mod("app", "", root=off_root)
        (off_root / "opt-a" / "mod.ini").write_text(
            "[mod]\nid = opt-a\nversion = 2.0.0\nprovides = shared-opt\n", encoding="utf-8"
        )
        (off_root / "opt-b" / "mod.ini").write_text(
            "[mod]\nid = opt-b\nversion = 0.5.0\nprovides = shared-opt\n", encoding="utf-8"
        )
        (off_root / "app" / "mod.ini").write_text(
            "[mod]\nid = app\nversion = 1.0.0\n[dependencies]\nshared-opt = >=1.0.0\n", encoding="utf-8"
        )
        (off_root / "enabled.txt").write_text("# off: opt-a\n", encoding="utf-8")
        disabled = json.loads(self.invoke("--json", str(off_root), rc=1))
        req = next(e for e in disabled["edges"] if e["source"] == "app")
        self.assertEqual(req["status"], "version-mismatch")
        self.assertEqual(req["providers"], ["opt-a 2.0.0", "opt-b 0.5.0"])
        # Lower the range: the ready provider opt-b satisfies it; disabled opt-a does not block.
        (off_root / "app" / "mod.ini").write_text(
            "[mod]\nid = app\nversion = 1.0.0\n[dependencies]\nshared-opt = >=0.1.0\n", encoding="utf-8"
        )
        satisfied = json.loads(self.invoke("--json", str(off_root)))
        self.assertIs(satisfied["ok"], True)
        self.assertEqual(satisfied["order"], ["opt-b", "app"])
        req = next(e for e in satisfied["edges"] if e["source"] == "app")
        self.assertEqual((req["status"], req["found"]), ("ok", "0.5.0"))


def _real_relink_root() -> Path | None:
    """Locate a real MHGUXX-Relink checkout for the optional real comparison test."""
    candidates: list[Path] = []
    for env in ("MHGUXX_RELINK", "MHGUXX_REAL_RELINK", "RMTOOL_TEST_REAL_RELINK"):
        raw = os.environ.get(env)
        if raw:
            candidates.append(Path(raw).expanduser())
    candidates += [REPO.parent / "MHGUXX-Relink", Path.cwd() / "MHGUXX-Relink", Path.home() / "MHGUXX-Relink"]
    for candidate in candidates:
        try:
            root = candidate.resolve()
        except OSError:
            continue
        sdk = root / "sdk" / "runtime-mod"
        if (sdk / "rmod_check.py").is_file() and (sdk / "rmod_list.py").is_file():
            return root
    return None


_REAL_RELINK = _real_relink_root()


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealRelinkTierTests(unittest.TestCase):
    """Optional real-checkout comparison: our deps/load-plan vs upstream rmod_check/rmod_list.

    Confirms a valid tiered/provides manifest produces no false errors in
    rmtool deps, load-plan or release --report-only, and that advisory findings
    line up with upstream warnings.
    """

    def setUp(self) -> None:
        TMP.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix="load-plan-real-", dir=str(TMP))
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "runtime_mods"
        self.relink = _REAL_RELINK
        self.env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(REPO), MHGUXX_RELINK=str(self.relink))
        self._make_mods()

    def _make_mods(self) -> None:
        mods = {
            "lib-a": "[mod]\nid = lib-a\nname = Lib A\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\nprovides = shared-lib\n",
            "lib-b": "[mod]\nid = lib-b\nname = Lib B\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\nprovides = shared-extra\n",
            "nice": "[mod]\nid = nice\nname = Nice\nversion = 1.5.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\nprovides = nice-lib\n",
            "rival": "[mod]\nid = rival\nname = Rival\nversion = 2.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n",
            "user": (
                "[mod]\nid = user\nname = User\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n"
                "[dependencies]\nshared-lib = >=1.0.0\n"
                "[recommends]\nnice-lib = >=1.0.0\n"
                "[suggests]\nhint-lib = *\n"
                "[soft_conflicts]\nrival = >=1.0.0\n"
                "[load_order]\nafter = shared-extra\n"
            ),
        }
        for folder, text in mods.items():
            d = self.root / folder
            d.mkdir(parents=True)
            (d / "mod.ini").write_text(text, encoding="utf-8")
            (d / "main.lua").write_text("-- lua\n", encoding="utf-8")

    def _run(self, argv: list[str], *, cwd: Path | None = None, rc: int | None = 0) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(argv, cwd=str(cwd or self.base), capture_output=True, encoding="utf-8", env=self.env)
        if rc is not None:
            self.assertEqual(proc.returncode, rc, proc.stdout + proc.stderr)
        return proc

    def test_real_rmod_check_and_rmod_list_accept_tiered_fixture(self) -> None:
        sdk = self.relink / "sdk" / "runtime-mod"
        check = self._run([sys.executable, str(sdk / "rmod_check.py"), "user"], cwd=self.root)
        self.assertIn("user: 0 error(s), 2 warning(s)", check.stdout, check.stdout + check.stderr)
        self.assertIn("[suggests] 'hint-lib'", check.stdout)
        self.assertIn("[soft_conflicts] conflicts with sibling 'rival'", check.stdout)
        listing = self._run([sys.executable, str(sdk / "rmod_list.py"), "--check", "."], cwd=self.root)
        self.assertNotIn("required dependency", listing.stdout)
        self.assertIn("provides: shared-lib", listing.stdout)
        # Advisory warnings are listed but --check exits 0.
        self.assertIn("suggests", listing.stdout)
        self.assertIn("soft-conflict", listing.stdout)

        # The checked-in example must also be warning-only under upstream checks.
        examples = REPO / "examples" / "tiers-demo"
        ex_check = self._run([sys.executable, str(sdk / "rmod_check.py"), str(examples / "user")])
        self.assertIn("user: 0 error(s), 2 warning(s)", ex_check.stdout, ex_check.stdout + ex_check.stderr)
        ex_list = self._run([sys.executable, str(sdk / "rmod_list.py"), "--check", str(examples)])
        self.assertIn("Problems: none", ex_list.stdout)
        self.assertIn("provides: shared-lib", ex_list.stdout)
        # Upstream's real load order matches our load-plan for the example fixture.
        self.assertIn("Load order: lib-a -> lib-b -> nice -> rival -> user", ex_list.stdout)
        deps_proc = self._run([sys.executable, "-m", "rmtool", "deps", str(examples), "--json"])
        self.assertIs(json.loads(deps_proc.stdout)["ok"], True)
        plan_proc = self._run([sys.executable, "-m", "rmtool", "load-plan", str(examples), "--json"])
        plan = json.loads(plan_proc.stdout)
        self.assertIs(plan["ok"], True)
        self.assertEqual(plan["order"], ["lib-a", "lib-b", "nice", "rival", "user"])

    def test_real_deps_load_plan_and_release_report_agree(self) -> None:
        deps_proc = self._run([sys.executable, "-m", "rmtool", "deps", str(self.root), "--json"])
        deps_report = json.loads(deps_proc.stdout)
        self.assertIs(deps_report["ok"], True)
        self.assertEqual(deps_report["errors"], [])
        self.assertEqual(deps_report["cycles"], [])
        self.assertEqual(deps_report["aliases"], {"nice-lib": ["nice"], "shared-extra": ["lib-b"], "shared-lib": ["lib-a"]})
        req = next(e for e in deps_report["edges"] if e["from"] == "user" and e["to"] == "shared-lib")
        self.assertEqual((req["alias"], req["satisfied"], req["issue"]), (True, True, None))
        self.assertEqual([(a["to"], a["tier"], a["satisfied"], a["issue"]) for a in deps_report["advisories"]], [
            ("nice-lib", "recommends", True, None),
            ("hint-lib", "suggests", False, "suggests-missing"),
        ])
        self.assertEqual([i["code"] for i in deps_report["issues"]], ["soft-conflict", "suggests-missing"])
        # No false "not in a sibling mod folder" / "not installed" errors for the alias or tiers.
        self.assertFalse(any("not in a sibling mod folder" in e or "not installed" in e for e in deps_report["errors"]))

        plan_proc = self._run([sys.executable, "-m", "rmtool", "load-plan", str(self.root), "--json"])
        plan = json.loads(plan_proc.stdout)
        self.assertIs(plan["ok"], True)
        self.assertEqual(plan["problems"], [])
        self.assertEqual(plan["order"], ["lib-a", "lib-b", "nice", "rival", "user"])
        self.assertEqual(plan["advisories"], [
            "user: suggests hint-lib *: missing",
            "user: soft_conflicts rival >=1.0.0: soft-conflict (found 2.0.0)",
        ])

        rel_proc = self._run(
            [sys.executable, "-m", "rmtool", "release", str(self.root / "user"), "--report-only", "--relink", str(self.relink), "--json"]
        )
        release = json.loads(rel_proc.stdout)
        self.assertIs(release["ok"], True, release.get("errors"))
        self.assertEqual(release["errors"], [])
        self.assertIs(release["checks"]["deps"]["ok"], True)
        self.assertIs(release["checks"]["check"]["ok"], True)
        self.assertTrue(any("suggests" in w for w in release["warnings"]))
        self.assertTrue(any("soft_conflicts" in w for w in release["warnings"]))
        self.assertFalse(any("unknown section" in w for w in release["warnings"]))
        # Advisory "not in a sibling" text is expected only for the unresolved suggests target.
        self.assertFalse(any("shared-lib" in w and ("not in a sibling" in w or "not installed" in w) for w in release["warnings"]))


if __name__ == "__main__":
    unittest.main()
