"""Tests for rmtool.deps (M3 dependency/version/conflict/load-order analyzer).

Standalone unittest suite: no game data, network or real upstream checkout is
required.  Temporary fixtures live under ``$RMTOOL_TEST_TMP`` / ``$TMPDIR`` /
the repo's ``.work/tmp`` (never the system ``/tmp``).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from rmtool import deps  # noqa: E402

TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

TOP_LEVEL_KEYS = [
    "tool",
    "command",
    "target",
    "siblings",
    "ok",
    "mods",
    "aliases",
    "edges",
    "conflicts",
    "soft_conflicts",
    "advisories",
    "load_order",
    "order",
    "cycles",
    "issues",
    "errors",
    "warnings",
]
MOD_KEYS = ["id", "dir", "version", "kind", "provides"]
EDGE_KEYS = ["from", "to", "range", "optional", "installed", "installed_version", "satisfied", "issue"]
ALIAS_EDGE_KEYS = EDGE_KEYS + ["alias", "providers"]
CONFLICT_KEYS = ["from", "to", "range", "installed", "installed_version", "conflict"]
ALIAS_CONFLICT_KEYS = CONFLICT_KEYS + ["alias", "providers"]
SOFT_CONFLICT_KEYS = ["from", "to", "range", "installed", "installed_version", "conflict"]
ADVISORY_KEYS = ["from", "to", "range", "tier", "installed", "installed_version", "satisfied", "issue"]
ALIAS_ADVISORY_KEYS = ADVISORY_KEYS + ["alias", "providers"]
ISSUE_KEYS = ["severity", "code", "mod", "peer", "range", "message"]


class DepsTestCase(unittest.TestCase):
    """Shared fixture helpers: each test gets a fresh temporary sibling root."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-deps-", dir=str(TMP_ROOT))
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ fixtures

    def write_mod(
        self,
        folder: str,
        *,
        mod_id: str | None = None,
        version: str | None = "1.0.0",
        kind: str | None = "lua",
        deps: dict[str, str | None] | None = None,
        optional: dict[str, str | None] | None = None,
        conflicts: dict[str, str | None] | None = None,
        recommends: dict[str, str | None] | None = None,
        suggests: dict[str, str | None] | None = None,
        soft_conflicts: dict[str, str | None] | None = None,
        provides: list[str] | str | None = None,
        after: list[str] | str | None = None,
        before: list[str] | str | None = None,
        extra: str = "",
        root: Path | None = None,
    ) -> Path:
        """Create a sibling mod folder with a minimally well-formed manifest."""
        mod_dir = (root or self.root) / folder
        mod_dir.mkdir(parents=True, exist_ok=True)
        lines = ["[mod]", f"id = {folder if mod_id is None else mod_id}"]
        if version is not None:
            lines.append(f"version = {version}")
        if kind is not None:
            lines.append(f"kind = {kind}")
        if provides is not None:
            joined = ", ".join(provides) if isinstance(provides, (list, tuple)) else str(provides)
            lines.append(f"provides = {joined}")
        for section, entries in (
            ("dependencies", deps),
            ("optional_dependencies", optional),
            ("conflicts", conflicts),
            ("recommends", recommends),
            ("suggests", suggests),
            ("soft_conflicts", soft_conflicts),
        ):
            if entries:
                lines.append(f"[{section}]")
                for key, value in entries.items():
                    lines.append(f"{key} = {'' if value is None else value}")
        order_lines: list[str] = []
        for key, values in (("after", after), ("before", before)):
            if values:
                joined = ", ".join(values) if isinstance(values, (list, tuple)) else str(values)
                order_lines.append(f"{key} = {joined}")
        if order_lines:
            lines.append("[load_order]")
            lines.extend(order_lines)
        if extra:
            lines.append(extra)
        (mod_dir / "mod.ini").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return mod_dir

    def raw_mod(self, folder: str, content: str | bytes) -> Path:
        mod_dir = self.root / folder
        mod_dir.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            (mod_dir / "mod.ini").write_bytes(content)
        else:
            (mod_dir / "mod.ini").write_text(content, encoding="utf-8")
        return mod_dir

    def analyze(self, target: str | Path | None = None, **kwargs) -> dict:
        if target is None:
            resolved: str | Path = self.root
        elif isinstance(target, Path):
            resolved = target if target.is_absolute() else self.root / target
        elif os.path.isabs(target):
            resolved = target
        else:
            resolved = self.root / target
        return deps.analyze(resolved, **kwargs)

    # ------------------------------------------------------------------ assertions

    def issues_with(self, report: dict, code: str) -> list[dict]:
        return [issue for issue in report["issues"] if issue["code"] == code]

    def dir_of(self, folder: str) -> str:
        return str((self.root / folder).resolve())

    def mod_ids(self, report: dict) -> list[str]:
        return [mod["id"] for mod in report["mods"]]

    def edge_tuples(self, report: dict) -> list[tuple]:
        return [
            (e["from"], e["to"], e["range"], e["optional"], e["installed"], e["installed_version"], e["satisfied"], e["issue"])
            for e in report["edges"]
        ]


class StructureAndSuccessTests(DepsTestCase):
    def test_satisfied_chain_order_and_schema(self) -> None:
        self.write_mod("base", version="1.2.0", kind="native")
        self.write_mod("lib", version="2.1.0", deps={"base": ">=1.0.0, <2.0.0"})
        self.write_mod(
            "app",
            version="1.0.0",
            deps={"lib": "^2.0.0"},
            optional={"base": "~1.2.0"},
            after=["lib"],
            before=["other"],
        )
        self.write_mod("other", version="1.0.0")

        report = self.analyze("app")

        self.assertEqual(list(report.keys()), TOP_LEVEL_KEYS)
        self.assertEqual(report["tool"], "rmtool")
        self.assertEqual(report["command"], "deps")
        self.assertEqual(report["target"], self.dir_of("app"))
        self.assertEqual(report["siblings"], str(self.root.resolve()))
        self.assertIs(report["ok"], True)

        self.assertEqual(self.mod_ids(report), ["app", "base", "lib", "other"])
        for mod in report["mods"]:
            self.assertEqual(list(mod.keys()), MOD_KEYS)
            self.assertEqual(mod["dir"], self.dir_of(mod["id"]))
            self.assertEqual(mod["kind"], "native" if mod["id"] == "base" else "lua")
        self.assertEqual(report["mods"][0]["dir"], self.dir_of("app"))

        for edge in report["edges"]:
            self.assertEqual(list(edge.keys()), EDGE_KEYS)
        self.assertEqual(
            self.edge_tuples(report),
            [
                ("app", "lib", "^2.0.0", False, True, "2.1.0", True, None),
                ("app", "base", "~1.2.0", True, True, "1.2.0", True, None),
                ("lib", "base", ">=1.0.0, <2.0.0", False, True, "1.2.0", True, None),
            ],
        )
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(report["load_order"], [{"mod": "app", "after": ["lib"], "before": ["other"]}])
        self.assertEqual(report["order"], ["base", "lib", "app", "other"])
        self.assertEqual(report["cycles"], [])
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])

        # Deterministic JSON-serialisable output; explicit siblings arg agrees.
        first = json.dumps(report, ensure_ascii=False, sort_keys=True)
        again = deps.analyze(str(self.root / "app"), siblings=str(self.root))
        second = json.dumps(again, ensure_ascii=False, sort_keys=True)
        self.assertEqual(first, second)

        # A path to mod.ini itself is accepted like its folder.
        via_file = deps.analyze(self.root / "app" / "mod.ini")
        self.assertEqual(via_file, report)

    def test_empty_range_and_optional_absent_are_ok(self) -> None:
        self.write_mod("lib", version="3.4.5")
        app = self.write_mod("app", deps={"lib": None}, optional={"opt": None})

        report = self.analyze(app)

        self.assertIs(report["ok"], True)
        self.assertEqual(
            self.edge_tuples(report),
            [
                ("app", "lib", "*", False, True, "3.4.5", True, None),
                ("app", "opt", "*", True, False, None, False, "missing-dependency"),
            ],
        )
        self.assertEqual([i["code"] for i in report["issues"]], ["missing-dependency"])
        self.assertEqual(report["issues"][0]["severity"], "warning")
        self.assertIn("mod.ini: optional dependency 'opt' is not installed (skipped)", report["issues"][0]["message"])
        self.assertEqual(report["order"], ["lib", "app"])

    def test_load_order_before_pulls_peer_dependencies(self) -> None:
        self.write_mod("app", before=["other"])
        self.write_mod("other", deps={"base": ">=1.0.0"})
        self.write_mod("base", version="1.0.0")

        report = self.analyze("app")

        self.assertIs(report["ok"], True)
        self.assertEqual(self.mod_ids(report), ["app", "base", "other"])
        self.assertEqual(report["order"], ["app", "base", "other"])
        self.assertEqual(report["load_order"], [{"mod": "app", "after": [], "before": ["other"]}])


class DependencyFailureTests(DepsTestCase):
    def test_missing_required_dependency(self) -> None:
        self.write_mod("app", deps={"ghost": ">=1.0.0"})
        # An unrelated broken sibling must not leak into the target's scope.
        self.write_mod("broken", version="not-semver")

        report = self.analyze("app")

        self.assertIs(report["ok"], False)
        self.assertEqual(self.mod_ids(report), ["app"])
        self.assertEqual(report["order"], ["app"])
        self.assertEqual(
            report["issues"],
            [
                {
                    "severity": "error",
                    "code": "missing-dependency",
                    "mod": "app",
                    "peer": "ghost",
                    "range": ">=1.0.0",
                    "message": (
                        "mod.ini: required dependency 'ghost' is not in a sibling mod folder "
                        "(it must be installed; runtime refuses to load without it)"
                    ),
                }
            ],
        )
        self.assertEqual(list(report["issues"][0].keys()), ISSUE_KEYS)
        self.assertEqual(
            self.edge_tuples(report),
            [("app", "ghost", ">=1.0.0", False, False, None, False, "missing-dependency")],
        )
        self.assertEqual(
            report["errors"],
            [
                "app: mod.ini: required dependency 'ghost' is not in a sibling mod folder "
                "(it must be installed; runtime refuses to load without it)"
            ],
        )
        self.assertEqual(report["warnings"], [])

    def test_version_mismatch_and_range_forms(self) -> None:
        self.write_mod("lib", version="1.5.0")
        self.write_mod("app-bad", deps={"lib": ">=2.0.0"})
        self.write_mod("app-exact", deps={"lib": "1.5.0"})
        self.write_mod("app-interval", deps={"lib": "[1.0.0, 2.0.0)"})
        self.write_mod("app-wild", deps={"lib": "1.5.x"})
        self.write_mod("app-caret", deps={"lib": "^1.0.0"})
        self.write_mod("app-tilde", deps={"lib": "~1.5.0"})
        self.write_mod("app-or", deps={"lib": ">=2.0.0 || <2.0.0"})
        self.write_mod("app-and", deps={"lib": ">=1.0.0 <2.0.0"})

        bad = self.analyze("app-bad")
        self.assertIs(bad["ok"], False)
        self.assertEqual(
            self.edge_tuples(bad),
            [("app-bad", "lib", ">=2.0.0", False, True, "1.5.0", False, "version-mismatch")],
        )
        self.assertEqual(self.mod_ids(bad), ["app-bad", "lib"])
        self.assertEqual(bad["order"], ["lib", "app-bad"])
        self.assertEqual([i["code"] for i in bad["issues"]], ["version-mismatch"])
        self.assertEqual(
            bad["issues"][0]["message"],
            "mod.ini: required dependency 'lib' needs >=2.0.0, sibling is 1.5.0",
        )
        self.assertEqual(bad["errors"], ["app-bad: mod.ini: required dependency 'lib' needs >=2.0.0, sibling is 1.5.0"])

        # Bare exact and Maven interval ranges are valid (documented + runtime C semantics).
        for name, rng in (
            ("app-exact", "1.5.0"),
            ("app-interval", "[1.0.0, 2.0.0)"),
            ("app-wild", "1.5.x"),
            ("app-caret", "^1.0.0"),
            ("app-tilde", "~1.5.0"),
            ("app-or", ">=2.0.0 || <2.0.0"),
            ("app-and", ">=1.0.0 <2.0.0"),
        ):
            with self.subTest(app=name):
                report = self.analyze(name)
                self.assertIs(report["ok"], True)
                self.assertEqual(
                    self.edge_tuples(report),
                    [(name, "lib", rng, False, True, "1.5.0", True, None)],
                )
                # Scoping: other apps sharing `lib` (including app-bad) are not reported.
                self.assertEqual(self.mod_ids(report), [name, "lib"])
                self.assertEqual(report["order"], ["lib", name])
                self.assertEqual(report["issues"], [])

        # Sibling-root mode covers everything and sees app-bad's mismatch only.
        root_report = self.analyze()
        self.assertIs(root_report["ok"], False)
        self.assertEqual(len(root_report["errors"]), 1)
        self.assertIn("app-bad: ", root_report["errors"][0])
        self.assertEqual(root_report["order"][0], "lib")
        self.assertEqual(len(root_report["order"]), 9)

    def test_optional_dependency_states(self) -> None:
        self.write_mod("opt-ok", version="1.2.0")
        self.write_mod("opt-bad", version="1.0.0")
        self.write_mod("broken", version="nope")
        self.write_mod(
            "app",
            optional={
                "opt-ok": ">=1.0.0",
                "opt-missing": ">=1.0.0",
                "opt-bad": ">=2.0.0",
                "broken": ">=1.0.0",
            },
        )

        report = self.analyze("app")

        self.assertIs(report["ok"], True)  # optional problems are warnings only
        self.assertEqual(report["errors"], [])
        self.assertEqual(
            self.edge_tuples(report),
            [
                ("app", "opt-ok", ">=1.0.0", True, True, "1.2.0", True, None),
                ("app", "opt-missing", ">=1.0.0", True, False, None, False, "missing-dependency"),
                ("app", "opt-bad", ">=2.0.0", True, True, "1.0.0", False, "version-mismatch"),
                ("app", "broken", ">=1.0.0", True, True, "nope", False, "peer-invalid"),
            ],
        )
        self.assertEqual(
            [(i["severity"], i["code"], i["peer"]) for i in report["issues"]],
            [
                ("warning", "missing-dependency", "opt-missing"),
                ("warning", "version-mismatch", "opt-bad"),
                ("warning", "peer-invalid", "broken"),
            ],
        )
        messages = [i["message"] for i in report["issues"]]
        self.assertEqual(messages[0], "mod.ini: optional dependency 'opt-missing' (>=1.0.0) is not installed (skipped)")
        self.assertEqual(messages[1], "mod.ini: optional dependency 'opt-bad' needs >=2.0.0, sibling is 1.0.0")
        self.assertIn("optional dependency 'broken' is present but cannot load: invalid version 'nope'", messages[2])
        self.assertTrue(all(w.startswith("app: ") for w in report["warnings"]))
        # Present, valid optional peers are ordered before the dependent; the
        # invalid peer is out of scope (reported through peer-invalid only).
        self.assertEqual(self.mod_ids(report), ["app", "opt-bad", "opt-ok"])
        self.assertEqual(report["order"], ["opt-bad", "opt-ok", "app"])

        # Optional dependency on a malformed peer is likewise only a warning.
        self.write_mod("app2", optional={"broken": ">=1.0.0"})
        report2 = self.analyze("app2")
        self.assertIs(report2["ok"], True)
        self.assertEqual(report2["errors"], [])
        self.assertEqual([i["code"] for i in report2["issues"]], ["peer-invalid"])
        self.assertEqual(report2["issues"][0]["severity"], "warning")

    def test_required_dependency_on_invalid_peers(self) -> None:
        self.write_mod("broken-version", version="nope")
        self.write_mod("broken-utf8")
        (self.root / "broken-utf8" / "mod.ini").write_bytes(b"\xff\xfe[mod]\n")
        self.write_mod("broken-syntax", extra="this line has no equals sign")
        self.write_mod(
            "app",
            deps={"broken-version": ">=1.0.0", "broken-utf8": ">=1.0.0", "broken-syntax": ">=1.0.0"},
        )

        report = self.analyze("app")

        self.assertIs(report["ok"], False)
        self.assertEqual(self.mod_ids(report), ["app"])
        self.assertEqual(
            self.edge_tuples(report),
            [
                ("app", "broken-version", ">=1.0.0", False, True, "nope", False, "peer-invalid"),
                ("app", "broken-utf8", ">=1.0.0", False, True, None, False, "peer-invalid"),
                ("app", "broken-syntax", ">=1.0.0", False, True, "1.0.0", False, "peer-invalid"),
            ],
        )
        self.assertEqual([i["code"] for i in report["issues"]], ["peer-invalid"] * 3)
        self.assertTrue(all(i["severity"] == "error" for i in report["issues"]))
        messages = [i["message"] for i in report["issues"]]
        self.assertIn("required dependency 'broken-version' is installed but cannot load: invalid version 'nope'", messages[0])
        self.assertIn("required dependency 'broken-utf8' is installed but cannot load: not valid UTF-8", messages[1])
        self.assertIn("required dependency 'broken-syntax' is installed but cannot load: line 5: expected key = value", messages[2])
        self.assertEqual(report["order"], ["app"])

        # Root mode also reports the peers' own manifest errors.
        root_report = self.analyze()
        self.assertIs(root_report["ok"], False)
        self.assertEqual(self.mod_ids(root_report), ["app", "broken-syntax", "broken-utf8", "broken-version"])
        root_codes = {(i["mod"], i["code"]) for i in root_report["issues"]}
        self.assertIn(("broken-syntax", "bad-manifest"), root_codes)
        self.assertIn(("broken-utf8", "bad-manifest"), root_codes)
        self.assertIn(("broken-version", "bad-version"), root_codes)
        self.assertEqual(root_report["order"], ["app"])  # invalid peers excluded from order


class ConflictTests(DepsTestCase):
    def test_conflicts(self) -> None:
        self.write_mod("bad", version="2.1.0")
        self.write_mod("clear", version="1.0.0")
        self.write_mod("broken", version="nope")
        self.write_mod("app", conflicts={"bad": ">=2.0.0"})
        self.write_mod("app-clear", conflicts={"clear": ">=2.0.0"})
        self.write_mod("app-missing", conflicts={"ghost": ">=1.0.0"})
        self.write_mod("app-broken", conflicts={"broken": ">=1.0.0"})
        self.write_mod("app-self", conflicts={"app-self": ">=1.0.0"})

        active = self.analyze("app")
        self.assertIs(active["ok"], False)
        self.assertEqual(self.mod_ids(active), ["app"])
        self.assertEqual(active["order"], ["app"])
        self.assertEqual(
            active["conflicts"],
            [{"from": "app", "to": "bad", "range": ">=2.0.0", "installed": True, "installed_version": "2.1.0", "conflict": True}],
        )
        self.assertEqual(list(active["conflicts"][0].keys()), CONFLICT_KEYS)
        self.assertEqual([i["code"] for i in active["issues"]], ["conflict"])
        self.assertEqual(
            active["issues"][0]["message"],
            "mod.ini: conflicts with sibling 'bad' version 2.1.0 (range >=2.0.0)",
        )

        clear = self.analyze("app-clear")
        self.assertIs(clear["ok"], True)
        self.assertEqual(
            clear["conflicts"],
            [{"from": "app-clear", "to": "clear", "range": ">=2.0.0", "installed": True, "installed_version": "1.0.0", "conflict": False}],
        )
        self.assertEqual(clear["issues"], [])

        missing = self.analyze("app-missing")
        self.assertIs(missing["ok"], True)
        self.assertEqual(
            missing["conflicts"],
            [{"from": "app-missing", "to": "ghost", "range": ">=1.0.0", "installed": False, "installed_version": None, "conflict": False}],
        )
        self.assertEqual(missing["issues"], [])

        broken = self.analyze("app-broken")
        self.assertIs(broken["ok"], True)  # invalid target cannot conflict; warning only
        self.assertEqual(
            broken["conflicts"],
            [{"from": "app-broken", "to": "broken", "range": ">=1.0.0", "installed": True, "installed_version": "nope", "conflict": False}],
        )
        self.assertEqual([i["code"] for i in broken["issues"]], ["peer-invalid"])
        self.assertEqual(broken["issues"][0]["severity"], "warning")
        self.assertIn(
            "conflict target 'broken' is installed but cannot load: invalid version 'nope' (use MAJOR.MINOR.PATCH[-pre]); no conflict",
            broken["issues"][0]["message"],
        )

        self_conflict = self.analyze("app-self")
        self.assertIs(self_conflict["ok"], False)
        self.assertEqual(self_conflict["order"], [])
        self.assertEqual(
            self_conflict["conflicts"],
            [{"from": "app-self", "to": "app-self", "range": ">=1.0.0", "installed": True, "installed_version": "1.0.0", "conflict": True}],
        )
        self.assertEqual([i["code"] for i in self_conflict["issues"]], ["self-conflict"])
        self.assertEqual(
            self_conflict["issues"][0]["message"],
            "mod.ini: [conflicts] 'app-self' refers to this mod itself",
        )

    def test_conflict_with_multiple_declarations_and_root(self) -> None:
        self.write_mod("bad", version="2.1.0")
        self.write_mod("app", conflicts={"bad": ">=2.0.0", "ghost": ">=1.0.0"})

        report = self.analyze("app")

        self.assertIs(report["ok"], False)
        self.assertEqual([c["to"] for c in report["conflicts"]], ["bad", "ghost"])
        self.assertEqual([c["conflict"] for c in report["conflicts"]], [True, False])
        self.assertEqual([i["code"] for i in report["issues"]], ["conflict"])

        root_report = self.analyze()
        self.assertEqual(self.mod_ids(root_report), ["app", "bad"])
        # Conflicts do not add ordering edges: discovery order only.
        self.assertEqual(root_report["order"], ["app", "bad"])
        self.assertEqual(len(root_report["errors"]), 1)


class SelfAndCycleTests(DepsTestCase):
    def test_self_dependency(self) -> None:
        self.write_mod("selfdep", deps={"selfdep": ">=1.0.0"})
        self.write_mod("optself", optional={"optself": ">=1.0.0"})

        required = self.analyze("selfdep")
        self.assertIs(required["ok"], False)
        self.assertEqual(required["order"], [])
        self.assertEqual(
            self.edge_tuples(required),
            [("selfdep", "selfdep", ">=1.0.0", False, True, "1.0.0", False, "self-dependency")],
        )
        self.assertEqual([i["code"] for i in required["issues"]], ["self-dependency"])
        self.assertEqual(required["issues"][0]["peer"], "selfdep")
        self.assertEqual(required["issues"][0]["range"], ">=1.0.0")
        self.assertEqual(
            required["issues"][0]["message"],
            "mod.ini: [dependencies] 'selfdep' refers to this mod itself",
        )

        optional = self.analyze("optself")
        self.assertIs(optional["ok"], False)
        self.assertEqual(
            self.edge_tuples(optional),
            [("optself", "optself", ">=1.0.0", True, True, "1.0.0", False, "self-dependency")],
        )
        self.assertEqual([i["code"] for i in optional["issues"]], ["self-dependency"])
        self.assertEqual(
            optional["issues"][0]["message"],
            "mod.ini: [optional_dependencies] 'optself' refers to this mod itself",
        )

    def test_load_order_self_is_a_warning(self) -> None:
        self.write_mod("loopy", after=["loopy"], before=["loopy"])

        report = self.analyze("loopy")

        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["order"], ["loopy"])
        self.assertEqual(report["cycles"], [])
        self.assertEqual(report["load_order"], [{"mod": "loopy", "after": ["loopy"], "before": ["loopy"]}])
        self.assertEqual([i["code"] for i in report["issues"]], ["load-order-self", "load-order-self"])
        self.assertTrue(all(i["severity"] == "warning" for i in report["issues"]))

    def test_dependency_cycles(self) -> None:
        self.write_mod("a", deps={"b": ">=1.0.0"})
        self.write_mod("b", deps={"a": ">=1.0.0"})
        # Three-node cycle with v-prefixed versions in the fixtures.
        self.write_mod("c", version="v1.0.0", deps={"d": ">=1.0.0"})
        self.write_mod("d", version="1.0.0", deps={"e": ">=1.0.0"})
        self.write_mod("e", version="1.0.0", deps={"c": ">=1.0.0"})
        # Optional-dependency cycle also stalls the runtime's ordering pass.
        self.write_mod("opt1", optional={"opt2": ">=1.0.0"})
        self.write_mod("opt2", optional={"opt1": ">=1.0.0"})

        two = self.analyze("a")
        self.assertIs(two["ok"], False)
        self.assertEqual(two["cycles"], [["a", "b", "a"]])
        self.assertEqual(two["order"], ["a", "b"])  # cycle members appended in discovery order
        self.assertEqual(self.edge_tuples(two), [
            ("a", "b", ">=1.0.0", False, True, "1.0.0", True, None),
            ("b", "a", ">=1.0.0", False, True, "1.0.0", True, None),
        ])
        self.assertEqual([i["code"] for i in two["issues"]], ["dependency-cycle"])
        cycle_issue = two["issues"][0]
        self.assertEqual(cycle_issue["mod"], "a")
        self.assertEqual(cycle_issue["peer"], "b")
        self.assertEqual(
            cycle_issue["message"],
            "mod.ini: dependency cycle: a -> b -> a (a requires b; b requires a)",
        )
        self.assertEqual(
            two["errors"],
            ["a: mod.ini: dependency cycle: a -> b -> a (a requires b; b requires a)"],
        )

        three = self.analyze("c")
        self.assertIs(three["ok"], False)
        self.assertEqual(three["cycles"], [["c", "d", "e", "c"]])
        self.assertEqual(three["order"], ["c", "d", "e"])
        self.assertEqual([i["code"] for i in three["issues"]], ["dependency-cycle"])
        self.assertEqual(
            three["issues"][0]["message"],
            "mod.ini: dependency cycle: c -> d -> e -> c (c requires d; d requires e; e requires c)",
        )

        optional = self.analyze("opt1")
        self.assertIs(optional["ok"], False)
        self.assertEqual(optional["cycles"], [["opt1", "opt2", "opt1"]])
        self.assertEqual([i["code"] for i in optional["issues"]], ["dependency-cycle"])

        # Scoping: the three independent cycles do not leak into each other.
        self.assertEqual(self.mod_ids(two), ["a", "b"])
        self.assertEqual(self.mod_ids(three), ["c", "d", "e"])
        self.assertEqual(self.mod_ids(optional), ["opt1", "opt2"])

    def test_load_order_and_mixed_cycles(self) -> None:
        self.write_mod("x", before=["y"])
        self.write_mod("y", before=["x"])
        # Mixed: p requires q (p waits q); q declares after p (q waits p).
        self.write_mod("p", deps={"q": ">=1.0.0"})
        self.write_mod("q", after=["p"])

        load_order_cycle = self.analyze("x")
        self.assertIs(load_order_cycle["ok"], False)
        self.assertEqual(load_order_cycle["edges"], [])
        self.assertEqual(load_order_cycle["cycles"], [["x", "y", "x"]])
        self.assertEqual(load_order_cycle["order"], ["x", "y"])
        self.assertEqual([i["code"] for i in load_order_cycle["issues"]], ["load-order-cycle"])
        self.assertEqual(
            load_order_cycle["issues"][0]["message"],
            "mod.ini: load-order cycle: x -> y -> x (y before x; x before y)",
        )
        self.assertEqual(
            load_order_cycle["load_order"],
            [
                {"mod": "x", "after": [], "before": ["y"]},
                {"mod": "y", "after": [], "before": ["x"]},
            ],
        )

        mixed = self.analyze("p")
        self.assertIs(mixed["ok"], False)
        self.assertEqual(self.edge_tuples(mixed), [("p", "q", ">=1.0.0", False, True, "1.0.0", True, None)])
        self.assertEqual(mixed["cycles"], [["p", "q", "p"]])
        self.assertEqual([i["code"] for i in mixed["issues"]], ["dependency-cycle"])
        self.assertEqual(
            mixed["issues"][0]["message"],
            "mod.ini: dependency cycle: p -> q -> p (p requires q; q after p)",
        )

    def test_multiple_cycles_in_root(self) -> None:
        self.write_mod("m", deps={"n": ">=1.0.0"})
        self.write_mod("n", deps={"m": ">=1.0.0"})
        self.write_mod("u", deps={"v": ">=1.0.0"})
        self.write_mod("v", deps={"u": ">=1.0.0"})

        report = self.analyze()

        self.assertIs(report["ok"], False)
        self.assertEqual(report["cycles"], [["m", "n", "m"], ["u", "v", "u"]])
        self.assertEqual(report["order"], ["m", "n", "u", "v"])
        self.assertEqual([i["code"] for i in report["issues"]], ["dependency-cycle", "dependency-cycle"])
        self.assertEqual(
            [i["message"] for i in report["issues"]],
            [
                "mod.ini: dependency cycle: m -> n -> m (m requires n; n requires m)",
                "mod.ini: dependency cycle: u -> v -> u (u requires v; v requires u)",
            ],
        )


class LoadOrderTests(DepsTestCase):
    def test_load_order_missing_and_invalid_targets(self) -> None:
        self.write_mod("lib", version="1.0.0")
        self.write_mod("broken", version="nope")
        self.write_mod("app", after=["lib", "ghost"], before=["broken"])

        report = self.analyze("app")

        self.assertIs(report["ok"], True)  # load_order targets are soft (warnings only)
        self.assertEqual(report["errors"], [])
        self.assertEqual(self.mod_ids(report), ["app", "lib"])
        self.assertEqual(report["order"], ["lib", "app"])
        self.assertEqual(
            report["load_order"],
            [{"mod": "app", "after": ["lib", "ghost"], "before": ["broken"]}],
        )
        self.assertEqual(
            [(i["severity"], i["code"], i["peer"]) for i in report["issues"]],
            [
                ("warning", "load-order-missing", "ghost"),
                ("warning", "load-order-invalid", "broken"),
            ],
        )
        self.assertEqual(
            report["issues"][0]["message"],
            "mod.ini: [load_order] after references 'ghost', which is not installed; ignored by the runtime",
        )
        self.assertIn(
            "mod.ini: [load_order] before references 'broken', which cannot load: "
            "invalid version 'nope' (use MAJOR.MINOR.PATCH[-pre]); ignored by the runtime",
            report["issues"][1]["message"],
        )
        self.assertEqual(report["warnings"][0], "app: " + report["issues"][0]["message"])

        # Whitespace-separated tokens and duplicate tokens (deduplicated).
        self.raw_mod(
            "app-space",
            "[mod]\n"
            "id = app-space\n"
            "version = 1.0.0\n"
            "[load_order]\n"
            "after = lib ghost lib\n"
            "before = broken broken\n",
        )
        spaced = self.analyze("app-space")
        self.assertIs(spaced["ok"], True)
        self.assertEqual(spaced["load_order"], [{"mod": "app-space", "after": ["lib", "ghost"], "before": ["broken"]}])
        self.assertEqual(
            [(i["code"], i["peer"]) for i in spaced["issues"]],
            [("load-order-missing", "ghost"), ("load-order-invalid", "broken")],
        )

    def test_load_order_bad_ids_and_unknown_keys(self) -> None:
        self.write_mod("lib", version="1.0.0")
        self.raw_mod(
            "badorder",
            "[mod]\n"
            "id = badorder\n"
            "version = 1.0.0\n"
            "[load_order]\n"
            "sideways = lib\n"
            "after = lib, bad!id\n"
            "before = also-bad!\n",
        )

        report = self.analyze("badorder")

        self.assertIs(report["ok"], False)
        self.assertEqual(self.mod_ids(report), ["badorder", "lib"])  # lib pulled in by valid token
        self.assertEqual(report["order"], ["lib"])  # invalid manifest excluded
        self.assertEqual(report["load_order"], [{"mod": "badorder", "after": ["lib"], "before": []}])
        self.assertEqual(
            [(i["code"], i["peer"]) for i in report["issues"]],
            [
                ("bad-manifest", None),
                ("bad-id", "bad!id"),
                ("bad-id", "also-bad!"),
            ],
        )
        self.assertEqual(
            report["issues"][0]["message"],
            "mod.ini: unknown [load_order] key 'sideways' (after|before)",
        )
        self.assertEqual(
            report["issues"][1]["message"],
            "mod.ini: [load_order] after has bad mod id 'bad!id'",
        )
        self.assertEqual(
            report["issues"][2]["message"],
            "mod.ini: [load_order] before has bad mod id 'also-bad!'",
        )

    def test_reverse_load_order_includes_mods_constraining_target(self) -> None:
        self.write_mod("lib", version="1.0.0")
        self.write_mod("user", after=["lib"])
        self.write_mod("first", before=["lib"])
        self.write_mod("broken", version="nope")

        # Target `lib`: both mods that constrain it are pulled in and ordered.
        lib_report = self.analyze("lib")
        self.assertIs(lib_report["ok"], True)
        self.assertEqual(self.mod_ids(lib_report), ["first", "lib", "user"])
        self.assertEqual(lib_report["order"], ["first", "lib", "user"])
        self.assertEqual(
            lib_report["load_order"],
            [
                {"mod": "first", "after": [], "before": ["lib"]},
                {"mod": "user", "after": ["lib"], "before": []},
            ],
        )
        self.assertEqual(lib_report["issues"], [])

        # Target `user`: its dependency `lib` is in scope; `first` (which only
        # constrains the shared dependency) is not pulled in.
        user_report = self.analyze("user")
        self.assertIs(user_report["ok"], True)
        self.assertEqual(self.mod_ids(user_report), ["lib", "user"])
        self.assertEqual(user_report["order"], ["lib", "user"])
        self.assertEqual(user_report["load_order"], [{"mod": "user", "after": ["lib"], "before": []}])
        self.assertEqual(user_report["issues"], [])

        # Target `first`: `first` loads before `lib`.
        first_report = self.analyze("first")
        self.assertIs(first_report["ok"], True)
        self.assertEqual(self.mod_ids(first_report), ["first", "lib"])
        self.assertEqual(first_report["order"], ["first", "lib"])
        self.assertEqual(first_report["load_order"], [{"mod": "first", "after": [], "before": ["lib"]}])
        self.assertEqual(first_report["issues"], [])

        # Root mode sees the unrelated broken mod; scoped mode above did not.
        root_report = self.analyze()
        self.assertIs(root_report["ok"], False)
        self.assertEqual(self.mod_ids(root_report), ["broken", "first", "lib", "user"])
        self.assertEqual(root_report["order"], ["first", "lib", "user"])


class ManifestErrorTests(DepsTestCase):
    def test_malformed_manifest_is_an_issue_not_a_crash(self) -> None:
        self.raw_mod(
            "app",
            "[mod]\n"
            "id = app\n"
            "version = 1.0.0\n"
            "[weird]\n"
            "x = y\n"
            "this line has no equals sign\n"
            "[mod\n",
        )

        report = self.analyze("app")

        self.assertIs(report["ok"], False)
        self.assertEqual(list(report.keys()), TOP_LEVEL_KEYS)
        self.assertEqual(self.mod_ids(report), ["app"])
        self.assertEqual(report["mods"][0]["version"], "1.0.0")
        self.assertEqual(report["order"], [])
        self.assertEqual([i["code"] for i in report["issues"]], ["bad-manifest"] * 3)
        self.assertTrue(all(i["severity"] == "error" for i in report["issues"]))
        messages = [i["message"] for i in report["issues"]]
        self.assertIn("mod.ini: line 6: expected key = value", messages)
        self.assertIn("mod.ini: line 7: bad section header", messages)
        self.assertIn("mod.ini: unknown section [weird]", messages)

    def test_non_utf8_and_missing_fields(self) -> None:
        self.raw_mod("binary", b"\xff\xfe[mod]\n")
        self.raw_mod("noversion", "[mod]\nid = noversion\nkind = lua\n")
        self.raw_mod("noid", "[mod]\nversion = 1.0.0\n")
        self.raw_mod("empty", "")

        binary = self.analyze("binary")
        self.assertIs(binary["ok"], False)
        self.assertEqual(self.mod_ids(binary), ["binary"])  # id falls back to folder name
        self.assertEqual(binary["mods"][0]["version"], "")
        self.assertEqual([i["code"] for i in binary["issues"]], ["bad-manifest"])
        self.assertEqual(binary["issues"][0]["message"], "mod.ini: not valid UTF-8")
        self.assertEqual(binary["order"], [])

        noversion = self.analyze("noversion")
        self.assertIs(noversion["ok"], False)
        self.assertEqual(noversion["mods"][0]["version"], "")
        self.assertEqual([i["code"] for i in noversion["issues"]], ["bad-manifest"])
        self.assertEqual(noversion["issues"][0]["message"], "mod.ini: missing required field 'version'")
        self.assertEqual(noversion["order"], [])

        noid = self.analyze("noid")
        self.assertIs(noid["ok"], False)
        self.assertEqual(self.mod_ids(noid), ["noid"])
        self.assertEqual([i["code"] for i in noid["issues"]], ["bad-manifest"])
        self.assertEqual(noid["issues"][0]["message"], "mod.ini: missing required field 'id'")

        empty = self.analyze("empty")
        self.assertIs(empty["ok"], False)
        self.assertEqual(self.mod_ids(empty), ["empty"])
        self.assertEqual([i["code"] for i in empty["issues"]], ["bad-manifest", "bad-manifest"])
        self.assertEqual(
            [i["message"] for i in empty["issues"]],
            ["mod.ini: missing required field 'id'", "mod.ini: missing required field 'version'"],
        )

    def test_crlf_and_inline_comments(self) -> None:
        self.write_mod("lib", version="1.5.0")
        self.raw_mod(
            "app",
            "[mod]\r\n"
            "id = app\r\n"
            "version = 2.0.0 # trailing comment\r\n"
            "kind = lua ; another comment\r\n"
            "[dependencies]\r\n"
            "lib = >=1.0.0, <2.0.0  # range comment\r\n",
        )

        report = self.analyze("app")

        self.assertIs(report["ok"], True)
        self.assertEqual(report["mods"][0]["version"], "2.0.0")
        self.assertEqual(
            self.edge_tuples(report),
            [("app", "lib", ">=1.0.0, <2.0.0", False, True, "1.5.0", True, None)],
        )
        self.assertEqual(report["order"], ["lib", "app"])

    def test_bad_ids_versions_ranges_and_duplicate_dependencies(self) -> None:
        self.write_mod("lib", version="1.0.0")
        self.write_mod("good", version="1.0.0")
        self.raw_mod(
            "app",
            "[mod]\n"
            "id = app\n"
            "version = 1.0.0\n"
            "[dependencies]\n"
            "lib = >=oops\n"
            "good = >=1.0.0\n"
            "[optional_dependencies]\n"
            "bad dep = >=1.0.0\n",
        )

        report = self.analyze("app")

        self.assertIs(report["ok"], False)
        self.assertEqual(self.mod_ids(report), ["app", "good"])
        self.assertEqual(report["order"], ["good"])  # app's manifest is fatally invalid
        self.assertEqual(
            self.edge_tuples(report),
            [("app", "good", ">=1.0.0", False, True, "1.0.0", True, None)],
        )
        self.assertEqual(
            [(i["code"], i["peer"], i["range"]) for i in report["issues"]],
            [
                ("bad-range", "lib", ">=oops"),
                ("bad-id", "bad dep", ">=1.0.0"),
            ],
        )
        self.assertEqual(
            report["issues"][0]["message"],
            "mod.ini: [dependencies] bad version range for 'lib' ('>=oops'): invalid version 'oops' in '>=oops'",
        )
        self.assertEqual(
            report["issues"][1]["message"],
            "mod.ini: [optional_dependencies] bad mod id 'bad dep'",
        )

        # Bad [mod] version.
        self.write_mod("badver", version="1.2.3.4")
        badver = self.analyze("badver")
        self.assertIs(badver["ok"], False)
        self.assertEqual(badver["mods"][0]["version"], "1.2.3.4")
        self.assertEqual([i["code"] for i in badver["issues"]], ["bad-version"])
        self.assertEqual(
            badver["issues"][0]["message"],
            "mod.ini: invalid version '1.2.3.4' (use MAJOR.MINOR.PATCH[-pre])",
        )
        self.assertEqual(badver["order"], [])

        # Bad [mod] id syntax (folder matches the invalid id, so no id-mismatch).
        self.write_mod("bad id", mod_id="bad id")
        badid = self.analyze("bad id")
        self.assertIs(badid["ok"], False)
        self.assertEqual(self.mod_ids(badid), ["bad id"])
        self.assertEqual([i["code"] for i in badid["issues"]], ["bad-id"])
        self.assertEqual(
            badid["issues"][0]["message"],
            "mod.ini: id may only use [A-Za-z0-9._-], up to 48 chars",
        )

        # id != folder name.
        self.write_mod("folder-name", mod_id="other-id")
        mismatch = self.analyze("folder-name")
        self.assertIs(mismatch["ok"], False)
        self.assertEqual(self.mod_ids(mismatch), ["other-id"])
        self.assertEqual([i["code"] for i in mismatch["issues"]], ["id-mismatch"])
        self.assertEqual(
            mismatch["issues"][0]["message"],
            "mod.ini: id 'other-id' does not match folder name 'folder-name'",
        )

        # Duplicate dependency entries (across sections, runtime duplicate rule).
        self.raw_mod(
            "dupdep",
            "[mod]\n"
            "id = dupdep\n"
            "version = 1.0.0\n"
            "[dependencies]\n"
            "lib = >=1.0.0\n"
            "[optional_dependencies]\n"
            "lib = >=1.0.0\n",
        )
        dupdep = self.analyze("dupdep")
        self.assertIs(dupdep["ok"], False)
        self.assertEqual(self.mod_ids(dupdep), ["dupdep", "lib"])
        self.assertEqual(dupdep["edges"][0]["to"], "lib")  # first declaration retained
        self.assertEqual([i["code"] for i in dupdep["issues"]], ["duplicate-dependency"])
        self.assertEqual(dupdep["issues"][0]["message"], "mod.ini: duplicate dependency entry 'lib'")
        self.assertEqual(dupdep["order"], ["lib"])


class DuplicateIdTests(DepsTestCase):
    def test_duplicate_ids_in_siblings(self) -> None:
        lib_dir = self.write_mod("lib", version="1.0.0")
        self.write_mod("lib-copy", mod_id="lib", version="9.9.9")
        self.write_mod("app", deps={"lib": ">=1.0.0"})

        # Target depends on the duplicated id: canonical (first folder) wins.
        app_report = self.analyze("app")
        self.assertIs(app_report["ok"], False)
        self.assertEqual(self.mod_ids(app_report), ["app", "lib", "lib"])
        self.assertEqual(
            [mod["dir"] for mod in app_report["mods"]],
            [self.dir_of("app"), self.dir_of("lib"), self.dir_of("lib-copy")],
        )
        self.assertEqual(
            self.edge_tuples(app_report),
            [("app", "lib", ">=1.0.0", False, True, "1.0.0", True, None)],
        )
        self.assertEqual(app_report["order"], ["lib", "app"])  # duplicate loser excluded
        self.assertEqual(
            [(i["code"], i["mod"], i["peer"]) for i in app_report["issues"]],
            [("id-mismatch", "lib", None), ("duplicate-id", "lib", None)],
        )
        self.assertEqual(
            app_report["issues"][0]["message"],
            "mod.ini: id 'lib' does not match folder name 'lib-copy'",
        )
        self.assertEqual(
            app_report["issues"][1]["message"],
            f"duplicate mod id 'lib' (also at {lib_dir.resolve()})",
        )

        # Target is the canonical mod itself / the duplicate loser / the root.
        for target in ("lib", "lib-copy"):
            with self.subTest(target=target):
                report = self.analyze(target)
                self.assertIs(report["ok"], False)
                self.assertEqual(self.mod_ids(report), ["lib", "lib"])
                self.assertEqual(report["order"], ["lib"])
                self.assertEqual([i["code"] for i in report["issues"]], ["id-mismatch", "duplicate-id"])

        root_report = self.analyze()
        self.assertIs(root_report["ok"], False)
        self.assertEqual(self.mod_ids(root_report), ["app", "lib", "lib"])
        self.assertEqual(root_report["order"], ["lib", "app"])
        self.assertEqual(
            self.edge_tuples(root_report),
            [("app", "lib", ">=1.0.0", False, True, "1.0.0", True, None)],
        )
        self.assertEqual(len(root_report["errors"]), 2)


class TargetResolutionTests(DepsTestCase):
    def test_mod_dir_vs_root_dir_and_explicit_siblings(self) -> None:
        installed = self.root / "installed"
        workspace = self.root / "workspace"
        # Installed set: lib 2.0.0 plus an unrelated invalid mod.
        lib_dir = installed / "lib"
        lib_dir.mkdir(parents=True)
        (lib_dir / "mod.ini").write_text("[mod]\nid = lib\nversion = 2.0.0\nkind = lua\n", encoding="utf-8")
        extra_dir = installed / "extra"
        extra_dir.mkdir()
        (extra_dir / "mod.ini").write_text("[mod]\nid = extra\nversion = nope\nkind = lua\n", encoding="utf-8")
        # Target mod lives outside the installed root.
        app_dir = workspace / "app"
        app_dir.mkdir(parents=True)
        (app_dir / "mod.ini").write_text(
            "[mod]\nid = app\nversion = 1.0.0\nkind = lua\n[dependencies]\nlib = ^2.0.0\n", encoding="utf-8"
        )

        # Explicit siblings: target resolves against the installed root.
        scoped = deps.analyze(app_dir, siblings=installed)
        self.assertIs(scoped["ok"], True)
        self.assertEqual(scoped["target"], str(app_dir.resolve()))
        self.assertEqual(scoped["siblings"], str(installed.resolve()))
        self.assertEqual(self.mod_ids(scoped), ["app", "lib"])  # unrelated invalid `extra` not in scope
        self.assertEqual(scoped["order"], ["lib", "app"])
        self.assertEqual(
            self.edge_tuples(scoped),
            [("app", "lib", "^2.0.0", False, True, "2.0.0", True, None)],
        )
        # String siblings and mod.ini target agree.
        self.assertEqual(deps.analyze(str(app_dir / "mod.ini"), siblings=str(installed)), scoped)

        # Without --siblings the parent (workspace) has no lib: required dep missing.
        missing = deps.analyze(app_dir)
        self.assertIs(missing["ok"], False)
        self.assertEqual(missing["siblings"], str(workspace.resolve()))
        self.assertEqual([i["code"] for i in missing["issues"]], ["missing-dependency"])

        # Root target (installed): all mods in scope, including the invalid one.
        root_report = deps.analyze(installed)
        self.assertEqual(root_report["target"], str(installed.resolve()))
        self.assertEqual(root_report["siblings"], str(installed.resolve()))
        self.assertEqual(deps.analyze(installed, siblings=installed), root_report)
        self.assertIs(root_report["ok"], False)
        self.assertEqual(self.mod_ids(root_report), ["extra", "lib"])
        self.assertEqual(root_report["order"], ["lib"])  # invalid extra excluded
        self.assertEqual([i["code"] for i in root_report["issues"]], ["bad-version"])

        # Root target plus explicit different siblings: union of both roots.
        merged = deps.analyze(installed, siblings=workspace)
        self.assertEqual(merged["siblings"], str(workspace.resolve()))
        self.assertEqual(self.mod_ids(merged), ["app", "extra", "lib"])
        self.assertEqual(merged["order"], ["lib", "app"])
        self.assertEqual(
            self.edge_tuples(merged),
            [("app", "lib", "^2.0.0", False, True, "2.0.0", True, None)],
        )
        self.assertEqual([i["code"] for i in merged["issues"]], ["bad-version"])
        self.assertEqual([i["mod"] for i in merged["issues"]], ["extra"])

    def test_fatal_errors_and_read_only(self) -> None:
        empty = self.root / "empty"
        empty.mkdir()
        (empty / "nested").mkdir()  # not a mod (no mod.ini)

        cases = [
            (empty, {}, "no mods found"),
            (self.root / "missing", {}, "target not found"),
        ]
        notes = self.root / "notes.txt"
        notes.write_text("not a mod\n", encoding="utf-8")
        cases.append((notes, {}, "not a directory"))

        mod_dir = self.write_mod("app")
        cases.append((mod_dir, {"siblings": self.root / "missing-siblings"}, "siblings directory not found"))
        cases.append((mod_dir, {"siblings": notes}, "siblings is not a directory"))

        for target, kwargs, fragment in cases:
            with self.subTest(target=str(target), kwargs=kwargs):
                with self.assertRaises(deps.DepsError) as ctx:
                    deps.analyze(target, **kwargs)
                self.assertIsInstance(ctx.exception, RuntimeError)
                self.assertIn(fragment, str(ctx.exception))

        # The analyzer is read-only: no files are created or changed.
        before = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        report = deps.analyze(mod_dir)
        after = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        self.assertEqual(before, after)
        self.assertIs(report["ok"], True)

    def test_determinism_and_json_round_trip(self) -> None:
        # Create folders in non-sorted order; constraints still yield stable output.
        self.write_mod("z-last", version="1.0.0")
        self.write_mod("a-first", version="1.0.0", deps={"z-last": ">=1.0.0"})
        self.write_mod("m-middle", version="1.0.0")

        first = self.analyze()
        second = self.analyze()
        self.assertEqual(first, second)
        self.assertEqual(self.mod_ids(first), ["a-first", "m-middle", "z-last"])
        self.assertEqual(first["order"], ["m-middle", "z-last", "a-first"])
        self.assertEqual(
            first["order"],
            self.analyze()["order"],
        )
        dumped = json.dumps(first, ensure_ascii=False, sort_keys=True)
        self.assertEqual(dumped, json.dumps(second, ensure_ascii=False, sort_keys=True))
        self.assertEqual(json.loads(dumped), first)


class TierAndProvidesTests(DepsTestCase):
    """Tiered dependencies (recommends/suggests/soft_conflicts) and provides aliases."""

    def test_provides_alias_satisfies_required_and_orders_provider_first(self) -> None:
        lib_a = self.write_mod("lib-a", version="1.0.0", provides=["shared-lib"])
        user = self.write_mod("user", deps={"shared-lib": ">=1.0.0"})

        report = self.analyze("user")

        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(self.mod_ids(report), ["lib-a", "user"])
        self.assertEqual(report["mods"][0]["provides"], ["shared-lib"])
        self.assertEqual(report["mods"][1]["provides"], [])
        self.assertEqual(report["aliases"], {"shared-lib": ["lib-a"]})
        self.assertEqual(
            report["edges"],
            [
                {
                    "from": "user",
                    "to": "shared-lib",
                    "range": ">=1.0.0",
                    "optional": False,
                    "installed": True,
                    "installed_version": "1.0.0",
                    "satisfied": True,
                    "issue": None,
                    "alias": True,
                    "providers": [{"id": "lib-a", "version": "1.0.0"}],
                }
            ],
        )
        self.assertEqual(list(report["edges"][0].keys()), ALIAS_EDGE_KEYS)
        self.assertEqual(report["order"], ["lib-a", "user"])
        self.assertEqual(report["cycles"], [])
        self.assertEqual(report["soft_conflicts"], [])
        self.assertEqual(report["advisories"], [])
        self.assertEqual(report["issues"], [])
        # Scoping: target user pulls the alias provider into scope.
        self.assertEqual(report["target"], str(user.resolve()))
        self.assertIs(deps.analyze(lib_a)["ok"], True)

    def test_multi_provider_required_uses_any_matching_provider(self) -> None:
        self.write_mod("prov-a", version="1.0.0", provides="shared-lib")
        self.write_mod("prov-b", version="2.0.0", provides="shared-lib")
        self.write_mod("user", deps={"shared-lib": ">=2.0.0"})

        report = self.analyze("user")

        self.assertIs(report["ok"], True)
        self.assertEqual(report["aliases"], {"shared-lib": ["prov-a", "prov-b"]})
        edge = report["edges"][0]
        self.assertTrue(edge["alias"])
        self.assertTrue(edge["satisfied"])
        self.assertEqual(edge["installed_version"], "2.0.0")
        self.assertEqual(
            edge["providers"],
            [{"id": "prov-a", "version": "1.0.0"}, {"id": "prov-b", "version": "2.0.0"}],
        )
        # The dependent waits for a matching provider (prov-b), not every provider.
        self.assertEqual(report["order"], ["prov-a", "prov-b", "user"])
        self.assertEqual(report["issues"], [])

        # No provider matches the range -> version-mismatch with providers listed.
        self.write_mod("user2", deps={"shared-lib": ">=3.0.0"})
        bad = self.analyze("user2")
        self.assertIs(bad["ok"], False)
        edge = bad["edges"][0]
        self.assertEqual(edge["issue"], "version-mismatch")
        self.assertIn("required dependency alias 'shared-lib' needs >=3.0.0, providers: prov-a 1.0.0, prov-b 2.0.0", bad["issues"][0]["message"])

    def test_exact_mod_id_wins_over_alias_provider(self) -> None:
        self.write_mod("shared-lib", version="0.5.0")
        self.write_mod("prov", version="2.0.0", provides="shared-lib")
        self.write_mod("user", deps={"shared-lib": ">=2.0.0"})

        report = self.analyze("user")

        self.assertIs(report["ok"], False)
        edge = report["edges"][0]
        self.assertNotIn("alias", edge)
        self.assertNotIn("providers", edge)
        self.assertEqual(edge["installed_version"], "0.5.0")
        self.assertEqual(edge["issue"], "version-mismatch")
        self.assertEqual(list(edge.keys()), EDGE_KEYS)
        self.assertEqual(
            report["issues"][0]["message"],
            "mod.ini: required dependency 'shared-lib' needs >=2.0.0, sibling is 0.5.0",
        )
        # Exact id wins for scope/ordering too: only the exact shared-lib is in scope.
        self.assertEqual(report["order"], ["shared-lib", "user"])
        self.assertEqual(report["aliases"], {"shared-lib": ["prov"]})

    def test_missing_and_invalid_alias_providers(self) -> None:
        # No exact id and no provider: historical missing-target message/shape.
        self.write_mod("lonely", deps={"shared-lib": ">=1.0.0"})
        missing = self.analyze("lonely")
        self.assertIs(missing["ok"], False)
        edge = missing["edges"][0]
        self.assertNotIn("alias", edge)
        self.assertEqual(edge["installed"], False)
        self.assertEqual(edge["issue"], "missing-dependency")
        self.assertIn("required dependency 'shared-lib' is not in a sibling mod folder", missing["issues"][0]["message"])

        # Only an invalid provider exists: alias edge lists it and reports peer-invalid.
        self.write_mod("bad-prov", version="nope", provides="shared-lib")
        self.write_mod("user", deps={"shared-lib": ">=1.0.0"})
        invalid = self.analyze("user")
        self.assertIs(invalid["ok"], False)
        edge = invalid["edges"][0]
        self.assertTrue(edge["alias"])
        self.assertTrue(edge["installed"])
        self.assertFalse(edge["satisfied"])
        self.assertEqual(edge["issue"], "peer-invalid")
        self.assertEqual(edge["providers"], [{"id": "bad-prov", "version": "nope"}])
        self.assertIn("required dependency alias 'shared-lib' has no loadable provider", invalid["issues"][0]["message"])
        self.assertIn("bad-prov: invalid version 'nope'", invalid["issues"][0]["message"])

    def test_optional_alias_states(self) -> None:
        self.write_mod("opt-a", version="1.2.0", provides="shared-opt")
        self.write_mod("app", optional={"shared-opt": ">=1.0.0"})
        ok = self.analyze("app")
        self.assertIs(ok["ok"], True)
        self.assertEqual(ok["edges"][0]["alias"], True)
        self.assertTrue(ok["edges"][0]["satisfied"])
        self.assertEqual(ok["order"], ["opt-a", "app"])

        self.write_mod("app-missing", optional={"other-opt": "*"})
        missing = self.analyze("app-missing")
        self.assertIs(missing["ok"], True)
        self.assertEqual(missing["edges"][0]["installed"], False)
        self.assertEqual(missing["edges"][0]["issue"], "missing-dependency")
        # No exact id and no provider: plain missing-target message (alias cannot be inferred).
        self.assertIn("optional dependency 'other-opt' is not installed (skipped)", missing["issues"][0]["message"])

        self.write_mod("bad-opt", version="nope", provides="bad-shared")
        self.write_mod("app-bad", optional={"bad-shared": ">=1.0.0"})
        bad = self.analyze("app-bad")
        self.assertIs(bad["ok"], True)
        self.assertEqual(bad["edges"][0]["issue"], "peer-invalid")
        self.assertIn("optional dependency alias 'bad-shared' has no loadable provider", bad["issues"][0]["message"])

    def test_conflict_alias_and_exact_precedence(self) -> None:
        self.write_mod("bad-a", version="1.0.0", provides="shared-bad")
        self.write_mod("bad-b", version="0.5.0", provides="shared-bad")
        self.write_mod("guard", conflicts={"shared-bad": ">=1.0.0"})

        report = self.analyze("guard")

        self.assertIs(report["ok"], False)
        entry = report["conflicts"][0]
        self.assertTrue(entry["alias"])
        self.assertTrue(entry["conflict"])
        self.assertEqual(entry["installed_version"], "1.0.0")
        self.assertEqual(
            entry["providers"],
            [{"id": "bad-a", "version": "1.0.0"}, {"id": "bad-b", "version": "0.5.0"}],
        )
        self.assertEqual(list(entry.keys()), ALIAS_CONFLICT_KEYS)
        self.assertEqual(
            report["issues"][0]["message"],
            "mod.ini: conflicts with alias 'shared-bad' (provider bad-a 1.0.0, range >=1.0.0)",
        )
        self.assertEqual(report["issues"][0]["code"], "conflict")

        # Exact id wins over alias providers; an exact non-matching version clears it.
        self.write_mod("shared-bad", version="0.5.0")
        cleared = self.analyze("guard")
        self.assertIs(cleared["ok"], True)
        entry = cleared["conflicts"][0]
        self.assertNotIn("alias", entry)
        self.assertNotIn("providers", entry)
        self.assertEqual(entry["installed_version"], "0.5.0")
        self.assertFalse(entry["conflict"])
        self.assertEqual(list(entry.keys()), CONFLICT_KEYS)

    def test_recommends_suggests_soft_conflicts_are_advisory(self) -> None:
        self.write_mod("nice", version="1.5.0", provides="nice-lib")
        self.write_mod("rival", version="2.0.0")
        self.write_mod("friend", version="1.0.0")
        self.write_mod("rec-bad", version="1.0.0")
        self.write_mod(
            "user",
            recommends={"nice-lib": ">=1.0.0", "rec-bad": ">=2.0.0"},
            suggests={"hint-lib": "*"},
            soft_conflicts={"rival": ">=1.0.0", "friend": ">=2.0.0"},
        )

        report = self.analyze("user")

        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["edges"], [])
        self.assertEqual(report["conflicts"], [])
        # soft_conflicts: active rival + clear friend.
        self.assertEqual(
            report["soft_conflicts"],
            [
                {
                    "from": "user",
                    "to": "rival",
                    "range": ">=1.0.0",
                    "installed": True,
                    "installed_version": "2.0.0",
                    "conflict": True,
                },
                {
                    "from": "user",
                    "to": "friend",
                    "range": ">=2.0.0",
                    "installed": True,
                    "installed_version": "1.0.0",
                    "conflict": False,
                },
            ],
        )
        self.assertEqual(list(report["soft_conflicts"][0].keys()), SOFT_CONFLICT_KEYS)
        # advisories: recommends satisfied/mismatch + suggests missing.
        self.assertEqual(len(report["advisories"]), 3)
        rec_ok, rec_bad, sug = report["advisories"]
        self.assertEqual(rec_ok["tier"], "recommends")
        self.assertTrue(rec_ok["alias"])
        self.assertTrue(rec_ok["satisfied"])
        self.assertIsNone(rec_ok["issue"])
        self.assertEqual(rec_ok["providers"], [{"id": "nice", "version": "1.5.0"}])
        self.assertEqual(rec_bad["tier"], "recommends")
        self.assertFalse(rec_bad["satisfied"])
        self.assertEqual(rec_bad["issue"], "recommends-mismatch")
        self.assertEqual(rec_bad["installed_version"], "1.0.0")
        self.assertNotIn("alias", rec_bad)
        self.assertEqual(sug["tier"], "suggests")
        self.assertFalse(sug["installed"])
        self.assertEqual(sug["issue"], "suggests-missing")
        self.assertEqual(list(report["advisories"][0].keys()), ALIAS_ADVISORY_KEYS)
        self.assertEqual(list(report["advisories"][1].keys()), ADVISORY_KEYS)
        self.assertEqual(list(report["advisories"][2].keys()), ADVISORY_KEYS)
        # Advisory warnings only (never errors); order: soft_conflicts then advisories.
        self.assertEqual(
            [(i["severity"], i["code"], i["peer"]) for i in report["issues"]],
            [
                ("warning", "soft-conflict", "rival"),
                ("warning", "recommends-mismatch", "rec-bad"),
                ("warning", "suggests-missing", "hint-lib"),
            ],
        )
        self.assertEqual(report["issues"][0]["message"], "mod.ini: [soft_conflicts] conflicts with sibling 'rival' version 2.0.0 (range >=1.0.0); advisory only, runtime warns and continues")
        self.assertEqual(report["issues"][1]["message"], "mod.ini: [recommends] 'rec-bad' needs >=2.0.0, sibling is 1.0.0 (advisory only)")
        self.assertEqual(report["issues"][2]["message"], "mod.ini: [suggests] 'hint-lib' * is not in a sibling mod folder or provided as an alias (hint; advisory only)")
        self.assertTrue(all(w.startswith("user: ") for w in report["warnings"]))
        self.assertEqual(report["errors"], [])
        # Advisory/soft-conflict targets are not pulled into the user's order scope
        # (aliases still list declared providers from the sibling root).
        self.assertEqual(report["order"], ["user"])
        self.assertEqual(report["aliases"], {"nice-lib": ["nice"]})

    def test_advisory_self_references_are_warnings(self) -> None:
        # A target may appear in only one of the six sections, so use one mod per tier.
        self.write_mod("self-rec", recommends={"self-rec": "*"})
        self.write_mod("self-sug", suggests={"self-sug": "*"})
        self.write_mod("self-soft", soft_conflicts={"self-soft": "*"})

        rec = self.analyze("self-rec")
        self.assertIs(rec["ok"], True)
        self.assertEqual(rec["errors"], [])
        self.assertEqual([(i["severity"], i["code"]) for i in rec["issues"]], [("warning", "self-dependency")])
        self.assertIn("refers to this mod itself (advisory only)", rec["issues"][0]["message"])
        self.assertEqual(rec["advisories"][0]["issue"], "self-dependency")
        self.assertFalse(rec["advisories"][0]["satisfied"])

        sug = self.analyze("self-sug")
        self.assertIs(sug["ok"], True)
        self.assertEqual([(i["severity"], i["code"]) for i in sug["issues"]], [("warning", "self-dependency")])
        self.assertEqual(sug["advisories"][0]["issue"], "self-dependency")

        soft = self.analyze("self-soft")
        self.assertIs(soft["ok"], True)
        self.assertEqual([(i["severity"], i["code"]) for i in soft["issues"]], [("warning", "self-conflict")])
        self.assertEqual(soft["soft_conflicts"][0]["conflict"], False)
        self.assertEqual(soft["advisories"], [])

    def test_duplicate_target_across_six_sections_is_an_error(self) -> None:
        self.write_mod("lib")
        self.raw_mod(
            "dupall",
            "[mod]\n"
            "id = dupall\n"
            "version = 1.0.0\n"
            "[dependencies]\n"
            "lib = >=1.0.0\n"
            "[recommends]\n"
            "lib = >=1.0.0\n"
            "[suggests]\n"
            "lib = >=1.0.0\n",
        )

        report = self.analyze("dupall")

        self.assertIs(report["ok"], False)
        self.assertEqual(
            [(i["code"], i["peer"]) for i in report["issues"]],
            [("duplicate-dependency", "lib"), ("duplicate-dependency", "lib")],
        )
        self.assertEqual(report["issues"][0]["message"], "mod.ini: duplicate dependency entry 'lib'")
        # First declaration (dependencies) is retained; later ones are ignored.
        self.assertEqual(len(report["edges"]), 1)
        self.assertEqual(report["edges"][0]["to"], "lib")
        self.assertEqual(report["advisories"], [])
        self.assertEqual(report["order"], ["lib"])

    def test_provides_validation_errors(self) -> None:
        self.write_mod("bad-alias", provides="bad!alias")
        self.write_mod("dup-alias", provides="a, a")
        self.write_mod("self-alias", provides="self-alias")
        self.write_mod("too-many", provides=[f"alias-{i}" for i in range(17)])
        self.raw_mod("empty-provides", "[mod]\nid = empty-provides\nversion = 1.0.0\nprovides =   \n")

        root = self.analyze()

        self.assertIs(root["ok"], False)
        by_mod: dict[str, list[dict]] = {}
        for issue in root["issues"]:
            by_mod.setdefault(str(issue["mod"]), []).append(issue)
        self.assertEqual([i["code"] for i in by_mod["bad-alias"]], ["bad-provides"])
        self.assertIn("[mod] provides has bad alias 'bad!alias'", by_mod["bad-alias"][0]["message"])
        self.assertEqual([i["code"] for i in by_mod["dup-alias"]], ["bad-provides"])
        self.assertIn("[mod] provides has duplicate alias 'a'", by_mod["dup-alias"][0]["message"])
        self.assertEqual([i["code"] for i in by_mod["self-alias"]], ["bad-provides"])
        self.assertIn("[mod] provides alias 'self-alias' duplicates mod id", by_mod["self-alias"][0]["message"])
        self.assertEqual([i["code"] for i in by_mod["too-many"]], ["bad-provides"])
        self.assertIn("too many [mod] provides aliases (17; max 16)", by_mod["too-many"][0]["message"])
        self.assertEqual([i["code"] for i in by_mod["empty-provides"]], ["bad-provides"])
        self.assertIn("[mod] provides is empty", by_mod["empty-provides"][0]["message"])
        # All invalid mods are excluded from the order graph.
        self.assertEqual(root["order"], [])
        self.assertEqual(root["errors"], [f"{i['mod']}: {i['message']}" for i in root["issues"]])
        # Valid alias tokens from invalid mods remain listed as declarations; invalid
        # tokens are filtered and invalid providers never resolve a dependency.
        self.assertNotIn("bad!alias", root["aliases"])
        self.assertIn("alias-0", root["aliases"])
        self.assertIn("a", root["aliases"])

    def test_self_alias_is_hard_error_but_exact_sibling_id_wins(self) -> None:
        self.write_mod("solo", provides="shared-solo", deps={"shared-solo": ">=1.0.0"})

        report = self.analyze("solo")

        self.assertIs(report["ok"], False)
        self.assertEqual([i["code"] for i in report["issues"]], ["self-dependency"])
        self.assertEqual(report["issues"][0]["message"], "mod.ini: [dependencies] 'shared-solo' refers to this mod itself (alias)")
        edge = report["edges"][0]
        self.assertTrue(edge["alias"])
        self.assertEqual(edge["issue"], "self-dependency")
        self.assertFalse(edge["satisfied"])
        self.assertEqual(report["order"], [])

        # An exact sibling id (even if it is another mod) wins: not a self alias.
        self.write_mod("shared-solo", version="1.0.0")
        self.write_mod("solo2", provides="shared-solo", deps={"shared-solo": ">=1.0.0"})
        exact = self.analyze("solo2")
        self.assertIs(exact["ok"], True)
        edge = exact["edges"][0]
        self.assertNotIn("alias", edge)
        self.assertEqual(edge["installed_version"], "1.0.0")
        self.assertTrue(edge["satisfied"])

    def test_alias_order_after_before_and_diagnostics(self) -> None:
        self.write_mod("base", provides="shared-base")
        self.write_mod("app", after=["shared-base"])
        self.write_mod("early", before=["shared-base"])
        self.write_mod("ghost-after", after=["missing-alias"])
        self.write_mod("bad-prov", version="nope", provides="bad-shared")
        self.write_mod("bad-after", after=["bad-shared"])
        self.write_mod("self-after", provides="loop-alias", after=["loop-alias"])

        base_report = self.analyze("app")
        self.assertIs(base_report["ok"], True)
        self.assertEqual(self.mod_ids(base_report), ["app", "base"])
        self.assertEqual(base_report["order"], ["base", "app"])
        self.assertEqual(base_report["load_order"], [{"mod": "app", "after": ["shared-base"], "before": []}])
        self.assertEqual(base_report["issues"], [])

        early_report = self.analyze("early")
        self.assertIs(early_report["ok"], True)
        self.assertEqual(early_report["order"], ["early", "base"])

        ghost = self.analyze("ghost-after")
        self.assertIs(ghost["ok"], True)
        self.assertEqual([i["code"] for i in ghost["issues"]], ["load-order-missing"])
        self.assertIn("references 'missing-alias', which is not installed", ghost["issues"][0]["message"])

        bad = self.analyze("bad-after")
        self.assertIs(bad["ok"], True)
        self.assertEqual([i["code"] for i in bad["issues"]], ["load-order-invalid"])
        self.assertIn("references alias 'bad-shared', whose providers cannot load", bad["issues"][0]["message"])

        self_alias = self.analyze("self-after")
        self.assertIs(self_alias["ok"], True)
        self.assertEqual([i["code"] for i in self_alias["issues"]], ["load-order-self"])
        self.assertIn("references this mod itself via alias 'loop-alias' (ignored)", self_alias["issues"][0]["message"])

    def test_examples_tiers_demo(self) -> None:
        """The checked-in examples/tiers-demo fixture resolves without false errors."""
        report = deps.analyze(REPO / "examples" / "tiers-demo")
        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["cycles"], [])
        self.assertEqual(report["order"], ["lib-a", "lib-b", "nice", "rival", "user"])
        self.assertEqual(
            report["aliases"],
            {"nice-lib": ["nice"], "shared-extra": ["lib-b"], "shared-lib": ["lib-a"]},
        )
        self.assertEqual(
            {m["id"]: m["provides"] for m in report["mods"]},
            {"lib-a": ["shared-lib"], "lib-b": ["shared-extra"], "nice": ["nice-lib"], "rival": [], "user": []},
        )
        req = next(e for e in report["edges"] if e["from"] == "user")
        self.assertEqual((req["to"], req["alias"], req["satisfied"], req["issue"]), ("shared-lib", True, True, None))
        self.assertEqual(
            [(a["to"], a["satisfied"], a["issue"]) for a in report["advisories"]],
            [("nice-lib", True, None), ("hint-lib", False, "suggests-missing")],
        )
        self.assertEqual([(s["to"], s["conflict"]) for s in report["soft_conflicts"]], [("rival", True)])
        self.assertEqual([i["code"] for i in report["issues"]], ["soft-conflict", "suggests-missing"])
        self.assertEqual(report["warnings"], [
            "user: mod.ini: [soft_conflicts] conflicts with sibling 'rival' version 2.0.0 (range >=1.0.0); advisory only, runtime warns and continues",
            "user: mod.ini: [suggests] 'hint-lib' * is not in a sibling mod folder or provided as an alias (hint; advisory only)",
        ])

    def test_alias_cycles_report_participants_and_edges(self) -> None:
        # [load_order] cycle through cross-provided aliases.
        self.write_mod("alias-a", provides="cyc-b", after=["cyc-a"])
        self.write_mod("alias-b", provides="cyc-a", after=["cyc-b"])
        order_cycle = self.analyze()
        self.assertIs(order_cycle["ok"], False)
        self.assertEqual(order_cycle["cycles"], [["alias-a", "alias-b", "alias-a"]])
        self.assertEqual([i["code"] for i in order_cycle["issues"]], ["load-order-cycle"])
        self.assertEqual(
            order_cycle["issues"][0]["message"],
            "mod.ini: load-order cycle: alias-a -> alias-b -> alias-a "
            "(alias-a after alias 'cyc-a' -> alias-b; alias-b after alias 'cyc-b' -> alias-a)",
        )

        # Required cycle through aliases (fresh root: separate class instance not available here,
        # so use a dedicated sub-root with --siblings).
        other = self.root / "alias-required"
        other.mkdir()
        self.write_mod("a", root=other, provides="a-alias", deps={"b-alias": "*"})
        self.write_mod("b", root=other, provides="b-alias", deps={"a-alias": "*"})
        req_cycle = deps.analyze(other)
        self.assertIs(req_cycle["ok"], False)
        self.assertEqual(req_cycle["cycles"], [["a", "b", "a"]])
        self.assertEqual([i["code"] for i in req_cycle["issues"]], ["dependency-cycle"])
        self.assertEqual(
            req_cycle["issues"][0]["message"],
            "mod.ini: dependency cycle: a -> b -> a "
            "(a requires alias 'b-alias' -> b; b requires alias 'a-alias' -> a)",
        )
        self.assertEqual(req_cycle["order"], ["a", "b"])

    def test_multi_provider_does_not_create_false_cycle_and_or_wait(self) -> None:
        # app requires alias 'shared' (providers p1, p2); p2 requires app.
        # The loader waits for ANY matching provider, so p1 unlocks app, then p2 loads.
        self.write_mod("p1", provides="shared")
        self.write_mod("p2", provides="shared", deps={"app": ">=1.0.0"})
        self.write_mod("app", deps={"shared": ">=1.0.0"})

        report = self.analyze("app")

        self.assertIs(report["ok"], True)
        self.assertEqual(report["order"], ["p1", "app", "p2"])
        self.assertEqual(report["cycles"], [])
        self.assertEqual(report["errors"], [])

        # When only the cyclic provider matches the range, it is a real cycle.
        root2 = self.root / "alias-cycle-range"
        root2.mkdir()
        self.write_mod("p1", root=root2, version="1.0.0", provides="shared")
        self.write_mod("p2", root=root2, version="2.0.0", provides="shared", deps={"app": ">=1.0.0"})
        self.write_mod("app", root=root2, deps={"shared": ">=2.0.0"})
        cyclic = deps.analyze(root2)
        self.assertIs(cyclic["ok"], False)
        self.assertEqual(cyclic["cycles"], [["app", "p2", "app"]])
        self.assertEqual([i["code"] for i in cyclic["issues"]], ["dependency-cycle"])
        self.assertEqual(
            cyclic["issues"][0]["message"],
            "mod.ini: dependency cycle: app -> p2 -> app (app requires alias 'shared' -> p2; p2 requires app)",
        )


class FormatTextTests(DepsTestCase):
    def test_format_text_success(self) -> None:
        self.write_mod("base", version="1.2.0")
        self.write_mod("lib", version="2.1.0", deps={"base": ">=1.0.0"})
        self.write_mod(
            "app",
            deps={"lib": "^2.0.0"},
            optional={"base": "~1.2.0"},
            after=["lib"],
            before=["other"],
        )
        self.write_mod("other", version="1.0.0")

        report = self.analyze("app")
        text = deps.format_text(report)
        lines = text.splitlines()

        self.assertEqual(lines[0], f"target: {self.dir_of('app')}")
        self.assertEqual(lines[1], f"siblings: {self.root.resolve()}")
        self.assertIn("mods: 4", lines)
        self.assertIn(f"  app 1.0.0 (lua)  {self.dir_of('app')} [target]", lines)
        self.assertIn("dependencies: 3 (3 OK, 0 MISSING, 0 UNSAT)", lines)
        self.assertIn("  [OK     ] app -> lib ^2.0.0 (installed 2.1.0)", lines)
        self.assertIn("  [OK     ] app -> base ~1.2.0 (optional, installed 1.2.0)", lines)
        self.assertIn("conflicts: none", lines)
        self.assertIn("load_order: 1", lines)
        self.assertIn("  app: after lib; before other", lines)
        self.assertIn("order: base -> lib -> app -> other", lines)
        self.assertIn("cycles: none", lines)
        self.assertIn("issues: none", lines)
        self.assertIn("result: ok (0 errors, 0 warnings)", lines)
        self.assertEqual(text, deps.format_text(json.loads(json.dumps(report))))

    def test_format_text_failures(self) -> None:
        self.write_mod("lib", version="1.0.0")
        self.write_mod("bad", version="2.1.0")
        self.write_mod(
            "app",
            deps={"lib": ">=2.0.0", "ghost": ">=1.0.0"},
            conflicts={"bad": ">=1.0.0"},
            after=["ghost"],
        )

        report = self.analyze("app")
        text = deps.format_text(report)

        self.assertIn("dependencies: 2 (0 OK, 1 MISSING, 1 UNSAT)", text)
        self.assertIn("  [MISSING] app -> ghost >=1.0.0 (not installed, missing-dependency)", text)
        self.assertIn("  [UNSAT  ] app -> lib >=2.0.0 (installed 1.0.0, version-mismatch)", text)
        self.assertIn("conflicts: 1 (1 active)", text)
        self.assertIn("  [CONFLICT] app -> bad >=1.0.0 (installed 2.1.0)", text)
        self.assertIn("  app: after ghost", text)
        self.assertIn("order: lib -> app", text)
        self.assertIn("issues: 3 error(s), 1 warning(s)", text)
        self.assertIn(
            "  error   [app] mod.ini: required dependency 'ghost' is not in a sibling mod folder "
            "(it must be installed; runtime refuses to load without it)",
            text,
        )
        self.assertIn("  warning [app] mod.ini: [load_order] after references 'ghost', which is not installed", text)
        self.assertIn("result: FAIL (3 errors, 1 warning)", text)

        # Defensive: a minimal/partial report still formats.
        minimal = deps.format_text({"ok": True})
        self.assertIn("mods: none", minimal)
        self.assertIn("dependencies: none", minimal)
        self.assertIn("order: (none)", minimal)
        self.assertIn("result: ok (0 errors, 0 warnings)", minimal)

        # Cycle and load-order display.
        self.write_mod("x", before=["y"])
        self.write_mod("y", before=["x"])
        cycle_text = deps.format_text(self.analyze("x"))
        self.assertIn("cycles: 1", cycle_text)
        self.assertIn("  x -> y -> x", cycle_text)
        self.assertIn("load_order: 2", cycle_text)
        self.assertIn("  x: before y", cycle_text)
        self.assertIn("result: FAIL (1 error, 0 warnings)", cycle_text)


    def test_format_text_tiers_aliases_and_advisories(self) -> None:
        self.write_mod("lib-a", version="1.0.0", provides="shared-lib")
        self.write_mod("nice", version="1.5.0", provides="nice-lib")
        self.write_mod("rival", version="2.0.0")
        self.write_mod(
            "user",
            deps={"shared-lib": ">=1.0.0"},
            recommends={"nice-lib": ">=1.0.0"},
            suggests={"hint-lib": "*"},
            soft_conflicts={"rival": ">=1.0.0"},
        )

        report = self.analyze("user")
        text = deps.format_text(report)
        self.assertIn("  lib-a 1.0.0 (lua)  provides=shared-lib  " + self.dir_of("lib-a"), text)
        self.assertIn("  user 1.0.0 (lua)  " + self.dir_of("user") + " [target]", text)
        self.assertIn("aliases: 2", text)
        self.assertIn("  nice-lib -> nice", text)
        self.assertIn("  shared-lib -> lib-a", text)
        self.assertIn("dependencies: 1 (1 OK, 0 MISSING, 0 UNSAT)", text)
        self.assertIn("  [OK     ] user -> shared-lib >=1.0.0 (alias, installed 1.0.0, providers: lib-a 1.0.0)", text)
        self.assertIn("soft_conflicts: 1 (1 active)", text)
        self.assertIn("  [SOFT-CONFLICT] user -> rival >=1.0.0 (installed 2.0.0)", text)
        self.assertIn("advisories: 2 (1 advisory)", text)
        self.assertIn("  [OK  ] recommends user -> nice-lib >=1.0.0 (alias, installed 1.5.0, providers: nice 1.5.0)", text)
        self.assertIn("  [WARN] suggests user -> hint-lib * (not installed, suggests-missing)", text)
        # Advisory/soft-conflict targets are not pulled into the user's order scope.
        self.assertIn("order: lib-a -> user", text)
        self.assertIn("result: ok (0 errors, 2 warnings)", text)


class RangeHelperTests(unittest.TestCase):
    """Unit tests for the semver/range helpers (upstream-compatible + documented forms)."""

    def test_parse_version(self) -> None:
        cases = {
            "1": "1.0.0",
            "1.2": "1.2.0",
            "1.2.3": "1.2.3",
            "v1.2.3": "1.2.3",
            "V1.2.3": "1.2.3",
            " 1.2.3 ": "1.2.3",
            "1.2.3-beta.1": "1.2.3-beta.1",
            "1.2.3+build.5": "1.2.3",
            "1.2.3-rc.1+meta": "1.2.3-rc.1",
            "999999.999999.999999": "999999.999999.999999",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                parsed = deps.parse_version(raw)
                self.assertIsNotNone(parsed)
                self.assertEqual(repr(parsed), expected)
        for raw in ("", "abc", "1.2.3.4", "1.2.3-", "1000000.0.0", "1..2", "-1.0.0", "1.2.x", None, 123):
            with self.subTest(raw=raw):
                self.assertIsNone(deps.parse_version(raw))  # type: ignore[arg-type]

        self.assertEqual(deps.parse_version("1.2").parts, 2)
        self.assertEqual(deps.parse_version("1").parts, 1)
        self.assertEqual(deps.parse_version("1.2.3").parts, 3)

    def test_ver_cmp_prerelease_order(self) -> None:
        ordered = [
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
            "1.0.1",
            "1.1.0",
            "2.0.0",
        ]
        parsed = [deps.parse_version(v) for v in ordered]
        for i in range(len(parsed) - 1):
            with self.subTest(pair=(ordered[i], ordered[i + 1])):
                self.assertEqual(deps.ver_cmp(parsed[i], parsed[i + 1]), -1)  # type: ignore[arg-type]
                self.assertEqual(deps.ver_cmp(parsed[i + 1], parsed[i]), 1)  # type: ignore[arg-type]
        self.assertEqual(deps.ver_cmp(parsed[0], deps.parse_version("1.0.0-alpha")), 0)  # type: ignore[arg-type]
        # Numeric identifiers sort before alphanumeric ones.
        self.assertEqual(deps.ver_cmp(deps.parse_version("1.0.0-1"), deps.parse_version("1.0.0-alpha")), -1)  # type: ignore[arg-type]

    def test_range_matches_forms(self) -> None:
        cases = [
            # exact (bare and =)
            ("1.2.3", "1.2.3", True),
            ("1.2.3", "=1.2.3", True),
            ("1.2.3", "==1.2.3", True),
            ("1.2.4", "1.2.3", False),
            # wildcards
            ("1.2.9", "1.2.x", True),
            ("1.3.0", "1.2.x", False),
            ("1.9.0", "1.x", True),
            ("2.0.0", "1.*", False),
            # comparisons
            ("1.0.0", ">=1.0.0", True),
            ("0.9.9", ">=1.0.0", False),
            ("2.0.0", ">1.0.0", True),
            ("1.0.0", ">1.0.0", False),
            ("2.0.0", "<=2.0.0", True),
            ("2.0.1", "<=2.0.0", False),
            ("1.9.9", "<2.0.0", True),
            ("2.0.0", "<2.0.0", False),
            # caret (npm 0.x rules)
            ("1.9.0", "^1.2.0", True),
            ("2.0.0", "^1.2.0", False),
            ("0.2.5", "^0.2.0", True),
            ("0.3.0", "^0.2.0", False),
            ("0.0.3", "^0.0.3", True),
            ("0.0.4", "^0.0.3", False),
            ("0.0.9", "^0.0", True),
            ("0.1.0", "^0.0", False),
            ("0.9.9", "^0", True),
            ("1.0.0", "^0", False),
            # tilde
            ("1.9.0", "~1", True),
            ("2.0.0", "~1", False),
            ("1.2.9", "~1.2.3", True),
            ("1.3.0", "~1.2.3", False),
            # Maven intervals (with and without spaces; documented/runtime-compatible)
            ("1.0.0", "[1.0.0,2.0.0)", True),
            ("1.5.0", "[1.0.0, 2.0.0)", True),
            ("2.0.0", "[1.0.0,2.0.0)", False),
            ("1.5.0", "(1.0.0,2.0.0]", True),
            ("1.0.0", "(1.0.0,2.0.0]", False),
            ("2.0.0", "(1.0.0,2.0.0]", True),
            ("1.0.0", "[1.0.0]", True),
            ("1.0.1", "[1.0.0]", False),
            ("5.0.0", "[1.0.0,)", True),
            ("0.5.0", "[,1.0.0]", True),
            # AND / OR / any
            ("1.2.3", ">=1.0.0, <2.0.0", True),
            ("1.2.3", ">=1.0.0 <2.0.0", True),
            ("2.5.0", ">=1.0.0, <2.0.0", False),
            ("1.2.3", ">=3.0.0 || <2.0.0", True),
            ("2.5.0", ">=3.0.0 || <2.0.0", False),
            ("1.2.3", "*", True),
            ("1.2.3", "", True),
            ("1.2.3", "  ", True),
            ("1.2.3", None, True),
            # prereleases: release > prerelease
            ("1.0.0-rc.1", ">=1.0.0", False),
            ("1.0.0-rc.1", ">=1.0.0-rc.0", True),
            ("1.0.0", ">=1.0.0-rc.1", True),
            ("1.0.0-rc.1", "[1.0.0-rc.1]", True),
            ("1.0.0-rc.2", "^1.0.0-rc.1", True),
        ]
        for version, rng, expected in cases:
            with self.subTest(version=version, rng=rng):
                self.assertEqual(deps.range_matches(version, rng), expected)

        with self.assertRaises(ValueError):
            deps.range_matches("not-a-version", ">=1.0.0")
        for bad in ("bogus", ">=oops", "[1.0.0", "(1.0.0)", "[1.0.0, bogus)", "foo.x", ">=1.0.0, bogus", "bogus || >=1.0.0"):
            with self.subTest(rng=bad):
                with self.assertRaises(ValueError):
                    deps.range_matches("1.0.0", bad)

    def test_range_valid_full_validation(self) -> None:
        for good in (
            "",
            "*",
            "1.2.3",
            "1.2.x",
            ">=1.0.0, <2.0.0",
            ">=1.0.0 <2.0.0",
            ">=1.0.0 || <0.5.0",
            "[1.0.0,2.0.0)",
            "[1.0.0, 2.0.0)",
            "(1.0.0,2.0.0]",
            "[1.0.0]",
            "^1.2.0",
            "~1.2.0",
            "||",
        ):
            with self.subTest(rng=good):
                self.assertEqual(deps.range_valid(good), (True, ""))

        bad_cases = {
            "bogus": "invalid version 'bogus'",
            ">=oops": "invalid version 'oops'",
            "[1.0.0": "unterminated interval",
            "(1.0.0)": "single-version interval needs [x]",
            "[1.0.0, bogus)": "invalid upper bound",
            "[bogus,2.0.0)": "invalid lower bound",
            "foo.x": "invalid wildcard version",
            ">=1.0.0, bogus": "invalid version 'bogus'",  # no short-circuit on the first AND token
            "bogus || >=1.0.0": "invalid version 'bogus'",
            ">=1.0.0 || bogus": "invalid version 'bogus'",
            ">=": "invalid version",
        }
        for rng, fragment in bad_cases.items():
            with self.subTest(rng=rng):
                ok, why = deps.range_valid(rng)
                self.assertIs(ok, False)
                self.assertIn(fragment, why)


if __name__ == "__main__":
    unittest.main()
