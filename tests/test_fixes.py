"""Regression tests for the PR #1 review-fix items.

Covers the wasm-rust template source guard, explain hints for missing AOT
entries and manifest syntax errors, batch JSON staging-path rewriting, mod.ini
metadata/content-key validation, and the locale hard-link fallback.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

from rmtool import batch, content, explain, templates  # noqa: E402
from rmtool import locale as locale_mod  # noqa: E402
from rmtool.cli import main as cli_main  # noqa: E402
from rmtool.relink import RelinkRepo  # noqa: E402

ITEM = {"type": "item", "id": 5301, "name": "Seal"}


class _Result:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class FakeRepo:
    """Minimal RelinkRepo stand-in for content/batch tests."""

    def __init__(
        self,
        root: Path,
        *,
        check_rc: int = 0,
        check_stdout: str | None = None,
        check_stderr: str | None = None,
    ) -> None:
        self.root = root
        self.sdk_dir = root / "sdk" / "runtime-mod"
        lib = self.sdk_dir / "lib"
        lib.mkdir(parents=True, exist_ok=True)
        for name in ("mhgu.lua", "content.lua", "registry.lua"):
            (lib / name).write_text("-- fake " + name + "\n", encoding="utf-8")
        self.check_rc = check_rc
        self.check_stdout = check_stdout
        self.check_stderr = check_stderr
        self.calls: list[tuple[str, list[str], bool]] = []

    def run_tool(self, name: str, args: list[str], *, capture: bool = False) -> _Result:
        self.calls.append((name, list(args), capture))
        target = args[0] if args else ""
        if self.check_stdout is None:
            stdout = f"{target}: 0 error(s), 0 warning(s)\n"
        else:
            stdout = self.check_stdout.format(target=target)
        stderr = "" if self.check_stderr is None else self.check_stderr.format(target=target)
        return _Result(self.check_rc, stdout, stderr)


class _TempCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="rmtool-fixes-", dir=str(TMP_ROOT))
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()


class TemplateSourceGuardTests(_TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.relink = self.tmp / "Relink"
        sdk = self.relink / "sdk" / "runtime-mod"
        self.example = sdk / "examples" / "wasm-rust"
        (self.example / "src").mkdir(parents=True)
        (self.example / "Cargo.toml").write_text(
            '[package]\nname = "wasm-rust"\nversion = "0.1.0"\nedition = "2021"\n'
            '[lib]\ncrate-type = ["cdylib"]\n',
            encoding="utf-8",
        )
        (self.example / "src" / "lib.rs").write_text("#![no_std]\n// fake rust starter\n", encoding="utf-8")
        (self.example / "wasm-rust.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
        (sdk / "rmod_check.py").write_text(
            "import sys\nsys.exit(0)\n",
            encoding="utf-8",
        )
        self.repo = RelinkRepo(self.relink)

    def _source_entries(self) -> list[str]:
        return sorted(str(path.relative_to(self.example)) for path in self.example.rglob("*"))

    def test_wasm_rust_rejects_destination_inside_source(self) -> None:
        before = self._source_entries()
        for dest in (self.example, self.example / "nested" / "deeper"):
            with self.subTest(dest=dest):
                with self.assertRaises(templates.TemplateError) as ctx:
                    templates.create(
                        self.repo, "my-wasm", template="wasm-rust", dest=str(dest), name="Nested",
                    )
                self.assertIn("inside the source example", str(ctx.exception))
                self.assertFalse((dest / "my-wasm").exists())
        self.assertEqual(self._source_entries(), before)

    def test_wasm_rust_cli_source_guard_exits_2_without_traceback(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli_main([
                "new", "my-wasm", "--template", "wasm-rust", "--dest", str(self.example),
                "--relink", str(self.relink),
            ])
        self.assertEqual(rc, 2)
        self.assertIn("inside the source example", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.assertFalse((self.example / "my-wasm").exists())

    def test_wasm_rust_allows_destinations_outside_source(self) -> None:
        before = self._source_entries()
        out = self.tmp / "mods"
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            rc = templates.create(
                self.repo, "outside-mod", template="wasm-rust", dest=str(out),
                name="Outside", author="A", description="D",
            )
        self.assertEqual(rc, 0)
        created = out / "outside-mod"
        self.assertTrue((created / "mod.ini").is_file())
        self.assertTrue((created / "outside-mod.wasm").is_file())
        self.assertTrue((created / "src" / "lib.rs").is_file())
        self.assertIn("created", stdout.getvalue())

        # A sibling of the example inside examples/ is outside the source example.
        with contextlib.redirect_stdout(io.StringIO()):
            rc = templates.create(
                self.repo, "sibling-mod", template="wasm-rust", dest=str(self.example.parent),
            )
        self.assertEqual(rc, 0)
        self.assertTrue((self.example.parent / "sibling-mod" / "mod.ini").is_file())
        self.assertEqual(self._source_entries(), before)


class ExplainHintTests(unittest.TestCase):
    def test_missing_aot_module_maps_to_bad_entry(self) -> None:
        message = "missing aot module 'x.aot'"
        matches = explain.explain(message)
        self.assertTrue(matches)
        self.assertIn(matches[0]["id"], {"bad-entry", "bad-wasm"})
        self.assertEqual(matches[0]["id"], "bad-entry")
        hints = explain.check_hints([message])
        self.assertEqual([h["id"] for h in hints], ["bad-entry"])
        self.assertEqual(hints[0]["message"], message)
        self.assertIn("AOT", hints[0]["fix"])
        self.assertTrue(hints[0]["fix_en"])

        hints = explain.check_hints([message, "missing aot module 'y.aot'"])
        self.assertEqual([h["id"] for h in hints], ["bad-entry"])
        self.assertEqual(hints[0]["message"], message)

    def test_manifest_line_syntax_maps_to_bad_manifest(self) -> None:
        for line in (1, 17):
            message = f"mod.ini: line {line}: expected key = value"
            with self.subTest(message=message):
                matches = explain.explain(message)
                self.assertTrue(matches)
                self.assertEqual(matches[0]["id"], "bad-manifest")
                hints = explain.check_hints([message])
                self.assertEqual([h["id"] for h in hints], ["bad-manifest"])
                self.assertIn("key = value", hints[0]["fix_en"])
                self.assertEqual(hints[0]["fix_en"], explain._FIX_EN["bad-manifest"])

    def test_explain_messages_shape_for_new_messages(self) -> None:
        messages = ["missing aot module 'x.aot'", "mod.ini: line 5: expected key = value"]
        entries = explain.explain_messages(messages)
        self.assertEqual([entry["message"] for entry in entries], messages)
        self.assertEqual([entry["topics"][0]["id"] for entry in entries], ["bad-entry", "bad-manifest"])
        for entry in entries:
            self.assertEqual(set(entry), {"message", "topics"})
            for topic in entry["topics"]:
                self.assertEqual(set(topic), {"id", "title", "score", "cause", "fix", "see"})
                self.assertGreaterEqual(topic["score"], 30)

    def test_no_false_positives_on_existing_real_messages(self) -> None:
        cases = {
            "missing Lua entry 'a.lua'": "bad-entry",
            "missing wasm module 'x.wasm'": "bad-entry",
            "mod.ini: missing required field 'id'": "bad-manifest",
            "kind=wasm needs wasm = <module>.wasm and/or aot/ aot_x86_64 = <module>.aot": "bad-wasm",
            "locales/zh.ini: line 3: expected key = value": "locale",
            "mod.ini: dependency cycle: a -> b -> a": "deps",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                matches = explain.explain(message)
                self.assertTrue(matches, message)
                self.assertEqual(matches[0]["id"], expected)
                hints = explain.check_hints([message])
                self.assertEqual([h["id"] for h in hints], [expected])
        self.assertEqual(explain.explain("totally unknown qwerty"), [])
        self.assertEqual(explain.check_hints(["example error"]), [])

    def test_topic_and_english_fix_tables_are_consistent(self) -> None:
        ids = [topic["id"] for topic in explain.TOPICS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(explain._FIX_EN), set(ids))
        for topic in explain.TOPICS:
            with self.subTest(topic=topic["id"]):
                for key in ("title", "cause", "fix"):
                    self.assertTrue(topic[key], (topic["id"], key))
                self.assertTrue(topic["see"], topic["id"])
                self.assertTrue(topic["patterns"], topic["id"])
                for pattern in topic["patterns"]:
                    self.assertIsNotNone(explain.re.compile(pattern))
                self.assertTrue(explain._FIX_EN[topic["id"]].strip())
                matches = explain.explain(topic["id"])
                self.assertEqual(matches[0]["id"], topic["id"])
                hints = explain.check_hints([topic["id"]])
                self.assertEqual([h["id"] for h in hints], [topic["id"]])
                self.assertEqual(hints[0]["fix_en"], explain._FIX_EN[topic["id"]])

    def test_tier_provides_and_alias_topics(self) -> None:
        cases = {
            "mod.ini: [mod] provides is empty": "bad-provides",
            "mod.ini: [mod] provides has bad alias 'bad!alias' (use [A-Za-z0-9._-], up to 48 chars)": "bad-provides",
            "mod.ini: [mod] provides alias 'x' duplicates mod id": "bad-provides",
            "too many [mod] provides aliases (17; max 16)": "bad-provides",
            "mod.ini: required dependency alias 'shared-lib' has no loadable provider: bad: invalid version 'nope'": "deps-alias",
            "mod.ini: conflicts with alias 'shared-bad' (provider bad 1.0.0, range >=1.0.0)": "deps-alias",
            "mod.ini: [load_order] after references this mod itself via alias 'loop' (ignored)": "deps-alias",
            "mod.ini: [dependencies] 'x' refers to this mod itself (alias)": "deps-alias",
            "mod.ini: [recommends] 'rec-bad' needs >=2.0.0, sibling is 1.0.0 (advisory only)": "deps-advisory",
            "mod.ini: [soft_conflicts] conflicts with sibling 'rival' version 2.0.0 (range >=1.0.0); advisory only, runtime warns and continues": "deps-advisory",
            "mod.ini: [suggests] 'hint-lib' * is not in a sibling mod folder or provided as an alias (hint; advisory only)": "deps-advisory",
            "mod.ini: [soft_conflicts] target alias 'old-hud' has no loadable provider: old: invalid manifest; no soft conflict (advisory only)": "deps-advisory",
            "mod.ini: [dependencies] 'x' refers to this mod itself": "deps",
            "mod.ini: dependency cycle: a -> b -> a (a requires b; b requires a)": "deps",
            "dependency/load-order cycle among: a, b (a requires b; b requires a)": "deps",
            "mod.ini: duplicate dependency entry 'lib'": "deps",
            "mod.ini: unknown section [recommends]": "bad-section",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                matches = explain.explain(message)
                self.assertTrue(matches, message)
                self.assertEqual(matches[0]["id"], expected, [(m["id"], m["score"]) for m in matches])
                hints = explain.check_hints([message])
                self.assertEqual([h["id"] for h in hints], [expected])
                self.assertTrue(hints[0]["fix_en"].strip())
        # Bad provides/tier messages map to the specific topic first (never bad-manifest first).
        for message, expected in (
            ("mod.ini: [mod] provides has bad alias 'bad!alias'", "bad-provides"),
            ("mod.ini: [mod] provides alias 'x' duplicates mod id", "bad-provides"),
            ("too many [mod] provides aliases (17; max 16)", "bad-provides"),
            ("mod.ini: unknown section [recommends]", "bad-section"),
            ("mod.ini: [recommends] 'x' >=1.0.0 is not in a sibling mod folder or provided as an alias (advisory only)", "deps-advisory"),
        ):
            with self.subTest(message=message):
                self.assertEqual(explain.explain(message)[0]["id"], expected)

    def test_explain_check_reports_new_topics(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rmtool-explain-", dir=str(TMP_ROOT)) as tmp:
            root = Path(tmp) / "Relink"
            sdk = root / "sdk" / "runtime-mod"
            sdk.mkdir(parents=True)
            (sdk / "rmod_check.py").write_text(
                "import sys\n"
                "mod = sys.argv[1]\n"
                "print(f'{mod}: 2 error(s), 0 warning(s)')\n"
                "print(\"  error: missing aot module 'x.aot'\")\n"
                "print('  error: mod.ini: line 5: expected key = value')\n"
                "sys.exit(1)\n",
                encoding="utf-8",
            )
            mod = Path(tmp) / "mods" / "broken"
            mod.mkdir(parents=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli_main([
                    "explain", "--check", str(mod), "--relink", str(root), "--json",
                ])
            self.assertEqual(rc, 1)
            data = json.loads(out.getvalue())
            topics = [
                [topic["id"] for topic in entry["topics"]]
                for entry in data["results"][0]["errors"]
            ]
            self.assertEqual(topics, [["bad-entry"], ["bad-manifest"]])

    def test_check_json_hints_include_new_topics(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rmtool-check-", dir=str(TMP_ROOT)) as tmp:
            root = Path(tmp) / "Relink"
            sdk = root / "sdk" / "runtime-mod"
            sdk.mkdir(parents=True)
            (sdk / "rmod_check.py").write_text(
                "import sys\n"
                "mod = sys.argv[1]\n"
                "print(f'{mod}: 2 error(s), 0 warning(s)')\n"
                "print(\"  error: missing aot module 'x.aot'\")\n"
                "print('  error: mod.ini: line 5: expected key = value')\n"
                "sys.exit(1)\n",
                encoding="utf-8",
            )
            mod = Path(tmp) / "mods" / "broken"
            mod.mkdir(parents=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli_main(["check", "--json", str(mod), "--relink", str(root)])
            self.assertEqual(rc, 1)
            data = json.loads(out.getvalue())
            hints = data["results"][0]["hints"]
            self.assertEqual([hint["id"] for hint in hints], ["bad-entry", "bad-manifest"])
            for hint in hints:
                self.assertEqual(set(hint), {"id", "message", "fix", "fix_en"})
                self.assertTrue(hint["fix"] and hint["fix_en"])


class BatchFixTests(_TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.spec = self.tmp / "kit.json"
        self.out = self.tmp / "out dir"
        self.repo = FakeRepo(self.tmp / "Relink")

    def write_spec(self, *rows: object, **metadata: object) -> None:
        self.spec.write_text(json.dumps({"mod_id": "Kit", "entries": list(rows), **metadata}), encoding="utf-8")

    def run_batch(self, *, json_mode: bool = True) -> tuple[int, str, str]:
        args = argparse.Namespace(spec=str(self.spec), out=str(self.out), json=json_mode)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = batch.run(args, lambda _args: self.repo)
        return rc, out.getvalue(), err.getvalue()

    def test_json_check_output_rewrites_staging_paths_to_output(self) -> None:
        self.repo.check_stdout = "{target}: 0 error(s), 0 warning(s)\nchecked {target}/mod.ini\n"
        self.repo.check_stderr = "diagnostic path {target}/main.lua\n"
        self.write_spec(ITEM)
        rc, stdout, stderr = self.run_batch()
        self.assertEqual(rc, 0, stdout + stderr)
        self.assertEqual(stderr, "")
        self.assertNotIn(".rmtool-content-", stdout)
        report = json.loads(stdout)
        self.assertEqual(set(report), {"ok", "mod_id", "output", "entries", "check"})
        self.assertEqual(set(report["check"]), {"returncode", "stdout", "stderr"})
        final = self.out / "Kit"
        self.assertEqual(report["output"], str(final))
        staged = self.repo.calls[0][1][0]
        self.assertIn(".rmtool-content-", staged)
        self.assertEqual(
            report["check"]["stdout"],
            f"{final}: 0 error(s), 0 warning(s)\nchecked {final}/mod.ini\n",
        )
        self.assertEqual(report["check"]["stderr"], f"diagnostic path {final}/main.lua\n")
        self.assertNotIn(".rmtool-content-", report["check"]["stdout"] + report["check"]["stderr"])
        self.assertTrue((final / "mod.ini").is_file())
        self.assertEqual(list(self.tmp.glob(".rmtool-content-*")), [])

    def test_json_check_output_rewrites_staging_paths_on_failure(self) -> None:
        self.repo.check_rc = 7
        self.repo.check_stdout = (
            "{target}: 1 error(s), 0 warning(s)\n  error: missing aot module 'x.aot'\n"
        )
        self.repo.check_stderr = "SDK diagnostic for {target}\n"
        self.write_spec(ITEM)
        rc, stdout, stderr = self.run_batch()
        self.assertEqual(rc, 7, stdout + stderr)
        self.assertEqual(stderr, "")
        self.assertNotIn(".rmtool-content-", stdout)
        report = json.loads(stdout)
        self.assertFalse(report["ok"])
        self.assertIsNone(report["output"])
        final = self.out / "Kit"
        staged = self.repo.calls[0][1][0]
        self.assertIn(".rmtool-content-", staged)
        self.assertEqual(
            report["check"]["stdout"],
            f"{final}: 1 error(s), 0 warning(s)\n  error: missing aot module 'x.aot'\n",
        )
        self.assertEqual(report["check"]["stderr"], f"SDK diagnostic for {final}\n")
        self.assertNotIn(".rmtool-content-", report["check"]["stdout"] + report["check"]["stderr"])
        self.assertFalse(final.exists())
        self.assertEqual(list(self.tmp.glob(".rmtool-content-*")), [])

    def test_non_json_output_also_uses_final_path(self) -> None:
        self.repo.check_stdout = "{target}: 0 error(s), 0 warning(s)\n"
        self.write_spec(ITEM)
        rc, stdout, stderr = self.run_batch(json_mode=False)
        self.assertEqual(rc, 0, stdout + stderr)
        self.assertEqual(stderr, "")
        final = self.out / "Kit"
        self.assertIn(f"{final}: 0 error(s), 0 warning(s)", stdout)
        self.assertNotIn(".rmtool-content-", stdout + stderr)
        self.assertIn(f"created {final}", stdout)

    def test_default_content_key_edge_for_dot_or_dash_mod_ids(self) -> None:
        for mod_id in (".hidden", "-kit"):
            with self.subTest(mod_id=mod_id):
                self.write_spec(ITEM, mod_id=mod_id)
                rc, stdout, stderr = self.run_batch()
                self.assertEqual(rc, 2, stdout + stderr)
                self.assertEqual(stderr, "")
                report = json.loads(stdout)
                self.assertFalse(report["ok"])
                self.assertIn("entries[0]", report["error"])
                self.assertIn(mod_id, report["error"])
                self.assertIn("--content-key", report["error"])
                self.assertIn("content_key", report["error"])
                self.assertFalse((self.out / mod_id).exists())
                self.assertEqual(list(self.tmp.glob(".rmtool-content-*")), [])

        # An explicit content_key works for the same portable mod id.
        self.write_spec({**ITEM, "content_key": "hidden:item/5301"}, mod_id=".hidden")
        rc, stdout, stderr = self.run_batch()
        self.assertEqual(rc, 0, stdout + stderr)
        report = json.loads(stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["entries"][0]["content_key"], "hidden:item/5301")
        out = self.out / ".hidden"
        self.assertEqual(report["output"], str(out))
        self.assertIn('mhgu.item("hidden:item/5301", {', (out / "main.lua").read_text(encoding="utf-8"))
        self.assertNotIn(".rmtool-content-", stdout)

    def test_batch_rejects_unsafe_metadata_before_staging(self) -> None:
        cases = (
            ({"mod_name": "Kit #1"}, "mod_name", "inline comment"),
            ({"author": "A ; B"}, "author", "inline comment"),
            ({"mod_description": "line1\nline2"}, "mod_description", "control characters"),
            ({"mod_name": "Tab\tName"}, "mod_name", "control characters"),
            ({"author": "A\rB"}, "author", "control characters"),
            ({"mod_name": "A\u00a0# B"}, "mod_name", "inline comment"),
        )
        for metadata, field, reason in cases:
            with self.subTest(metadata=metadata):
                self.write_spec(ITEM, **metadata)
                rc, stdout, stderr = self.run_batch()
                self.assertEqual(rc, 2, stdout + stderr)
                self.assertEqual(stderr, "")
                report = json.loads(stdout)
                self.assertFalse(report["ok"])
                self.assertIn(field, report["error"])
                self.assertIn(reason, report["error"])
                self.assertIn("mod.ini", report["error"])
                self.assertFalse((self.out / "Kit").exists())
                self.assertEqual(list(self.tmp.glob(".rmtool-content-*")), [])
                with self.assertRaises(content.ContentError):
                    batch.read_spec(self.spec)

    def test_batch_accepts_safe_metadata_verbatim(self) -> None:
        metadata = {
            "mod_name": "C# Kit",
            "author": "A;B",
            "mod_description": "Hash#tag and semi;colon",
        }
        self.write_spec(ITEM, **metadata)
        rc, stdout, stderr = self.run_batch()
        self.assertEqual(rc, 0, stdout + stderr)
        ini = (self.out / "Kit" / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("name = C# Kit\n", ini)
        self.assertIn("author = A;B\n", ini)
        self.assertIn("description = Hash#tag and semi;colon\n", ini)


class ContentFixTests(_TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.repo = FakeRepo(self.tmp / "Relink")
        self.dest = self.tmp / "mods"

    def build(self, mod_id: str, **kwargs: object) -> tuple[int, str]:
        kwargs.setdefault("ctype", "item")
        kwargs.setdefault("native_id", 5301)
        kwargs.setdefault("name", "Test")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = content.create_content_mod(self.repo, mod_id, dest=str(self.dest), **kwargs)
        return rc, out.getvalue()

    def test_metadata_inline_comments_and_controls_rejected(self) -> None:
        cases = (
            {"mod_name": "Demo #1"},
            {"author": "A ; B"},
            {"mod_description": "line1\nline2"},
            {"mod_name": "Tab\tName"},
            {"mod_description": "A\rB"},
            {"mod_description": "A\u00a0; B"},
        )
        for index, metadata in enumerate(cases):
            with self.subTest(metadata=metadata):
                mod_id = f"bad-meta-{index}"
                with self.assertRaises(content.ContentError) as ctx:
                    self.build(mod_id, **metadata)
                message = str(ctx.exception)
                field = next(iter(metadata))
                self.assertIn(field, message)
                self.assertIn("mod.ini", message)
                if "#" in str(metadata[field]) or ";" in str(metadata[field]):
                    self.assertIn("inline comment", message)
                else:
                    self.assertIn("control characters", message)
                self.assertFalse((self.dest / mod_id).exists())
        self.assertEqual(self.repo.calls, [])

    def test_metadata_valid_values_preserve_existing_output(self) -> None:
        rc, _ = self.build(
            "meta-ok",
            mod_name="C# Kit",
            author="A;B",
            mod_description="Hash#tag and semi;colon",
        )
        self.assertEqual(rc, 0)
        ini = (self.dest / "meta-ok" / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("name = C# Kit\n", ini)
        self.assertIn("author = A;B\n", ini)
        self.assertIn("description = Hash#tag and semi;colon\n", ini)
        self.assertEqual(len(self.repo.calls), 1)

        # Whitespace-only mod_name falls back to the mod id instead of writing an empty name.
        rc, _ = self.build("meta-fallback", mod_name="   ")
        self.assertEqual(rc, 0)
        self.assertIn("name = meta-fallback\n", (self.dest / "meta-fallback" / "mod.ini").read_text(encoding="utf-8"))

    def test_default_content_key_edge_for_dot_or_dash_mod_ids(self) -> None:
        for mod_id in (".hidden", "-mod", ".-mix"):
            with self.subTest(mod_id=mod_id):
                with self.assertRaises(content.ContentError) as ctx:
                    content.declaration(mod_id, ctype="item", native_id=5301, name="Test")
                message = str(ctx.exception)
                self.assertIn("default content key", message)
                self.assertIn(mod_id, message)
                self.assertIn("--content-key", message)
                self.assertIn("content_key", message)

        with self.assertRaises(content.ContentError) as ctx:
            self.build(".hidden")
        self.assertIn("--content-key", str(ctx.exception))
        self.assertFalse((self.dest / ".hidden").exists())
        self.assertEqual(self.repo.calls, [])

        rc, _ = self.build(".hidden", content_key="hidden:item")
        self.assertEqual(rc, 0)
        self.assertIn(
            'mhgu.item("hidden:item", {',
            (self.dest / ".hidden" / "main.lua").read_text(encoding="utf-8"),
        )

    def test_normal_ids_keep_backward_compatible_default_keys(self) -> None:
        declaration = content.declaration("My-Mod", ctype="armor", native_id=1401, name="Test")
        self.assertEqual(declaration.key, "my-mod:armor")
        self.assertEqual(content.default_content_key("My-Mod", "weapon/31001"), "my-mod:weapon/31001")

    def test_content_new_cli_exits_2_for_bad_metadata_and_key(self) -> None:
        relink = self.tmp / "CliRelink"
        sdk = relink / "sdk" / "runtime-mod"
        (sdk / "lib").mkdir(parents=True)
        for name in ("mhgu.lua", "content.lua", "registry.lua"):
            (sdk / "lib" / name).write_text("-- fake\n", encoding="utf-8")
        (sdk / "rmod_check.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        dest = self.tmp / "cli mods"
        cases = (
            (
                ["content", "new", "kit", "--type", "item", "--id", "5301", "--name", "X",
                 "--mod-description", "Description with # hash", "--dest", str(dest)],
                "mod_description",
            ),
            (
                ["content", "new", "kit", "--type", "item", "--id", "5301", "--name", "X",
                 "--author", "A ; B", "--dest", str(dest)],
                "author",
            ),
            (
                ["content", "new", "kit", "--type", "item", "--id", "5301", "--name", "X",
                 "--mod-description", "line1\nline2", "--dest", str(dest)],
                "mod_description",
            ),
            (
                ["content", "new", ".hidden", "--type", "item", "--id", "5301", "--name", "X",
                 "--dest", str(dest)],
                "--content-key",
            ),
        )
        for args, needle in cases:
            with self.subTest(args=args):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = cli_main(args + ["--relink", str(relink)])
                self.assertEqual(rc, 2)
                self.assertIn(needle, err.getvalue())
                self.assertNotIn("Traceback", err.getvalue())
                self.assertFalse(dest.exists())


@unittest.skipIf(os.name == "nt", "POSIX hard-link fallback path")
class LocaleHardlinkFallbackTests(_TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.mod = self.tmp / "locale mod"
        self.loc = self.mod / "locales"
        self.loc.mkdir(parents=True)
        self.en = self.loc / "en.ini"
        self.en.write_bytes(b"title = Title\nhello = Hello\nbye = Bye\n")

    def _staging_leftovers(self) -> list[str]:
        return [p.name for p in self.loc.iterdir() if not p.name.endswith(".ini")]

    def test_unsupported_hardlink_errnos_fall_back_to_exclusive_create(self) -> None:
        codes = [
            errno.EXDEV,
            errno.EPERM,
            errno.EOPNOTSUPP,
            getattr(errno, "ENOTSUP", errno.EOPNOTSUPP),
            getattr(errno, "ENOSYS", errno.EOPNOTSUPP),
        ]
        targets = ["ja", "ko", "fr", "de", "ru"]
        errors = [OSError(code, os.strerror(code) if code in errno.errorcode else "unsupported") for code in codes]
        with mock.patch.object(locale_mod.os, "link", side_effect=errors) as link:
            data, rc = locale_mod.fill(self.mod, to=",".join(targets), create=True, write=True)
        self.assertEqual(rc, 0)
        self.assertTrue(data["changed"])
        self.assertEqual(link.call_count, len(targets))
        self.assertEqual({p.name for p in self.loc.iterdir()}, {"en.ini", "ja.ini", "ko.ini", "fr.ini", "de.ini", "ru.ini"})
        self.assertEqual(self._staging_leftovers(), [])
        for lang in targets:
            text = (self.loc / f"{lang}.ini").read_text(encoding="utf-8")
            self.assertIn("title = Title", text)
            self.assertIn("hello = Hello", text)
            self.assertIn("bye = Bye", text)
        self.assertEqual(locale_mod.report(self.mod)[1], 0)

    def test_fallback_rollback_removes_new_file_and_restores_existing(self) -> None:
        zh = self.loc / "zh.ini"
        original_zh = "title = 标题\n".encode("utf-8")
        zh.write_bytes(original_zh)
        ja = self.loc / "ja.ini"
        ko = self.loc / "ko.ini"
        ko.write_bytes(b"title = old\n")
        original_replace = Path.replace

        def fail_ko(source: Path, target: Path) -> Path:
            if target == ko:
                raise PermissionError("busy")
            return original_replace(source, target)

        with mock.patch.object(locale_mod.os, "link", side_effect=OSError(errno.EPERM, "no hardlink")) as link, \
                mock.patch.object(Path, "replace", fail_ko):
            with self.assertRaisesRegex(locale_mod.LocaleError, "busy"):
                locale_mod.fill(self.mod, to="zh,ja,ko", create=True, write=True)
        self.assertEqual(link.call_count, 1)
        self.assertEqual(zh.read_bytes(), original_zh)
        self.assertFalse(ja.exists())
        self.assertEqual(ko.read_bytes(), b"title = old\n")
        self.assertEqual({p.name for p in self.loc.iterdir()}, {"en.ini", "zh.ini", "ko.ini"})

    def test_fallback_never_clobbers_a_racing_destination(self) -> None:
        ja = self.loc / "ja.ini"
        ko = self.loc / "ko.ini"

        def link_race(source: Path, target: Path) -> None:
            if Path(target) == ko:
                ko.write_bytes(b"external edit\n")
            raise OSError(errno.EPERM, "no hardlink")

        with mock.patch.object(locale_mod.os, "link", side_effect=link_race):
            with self.assertRaisesRegex(locale_mod.LocaleError, "cannot write locales"):
                locale_mod.fill(self.mod, to="ja,ko", create=True, write=True)
        self.assertFalse(ja.exists())
        self.assertEqual(ko.read_bytes(), b"external edit\n")
        self.assertEqual({p.name for p in self.loc.iterdir()}, {"en.ini", "ko.ini"})

    def test_unrelated_hardlink_error_is_not_swallowed(self) -> None:
        ja = self.loc / "ja.ini"
        with mock.patch.object(locale_mod.os, "link", side_effect=OSError(errno.EACCES, "denied")) as link:
            with self.assertRaisesRegex(locale_mod.LocaleError, "denied"):
                locale_mod.fill(self.mod, to="ja", create=True, write=True)
        self.assertEqual(link.call_count, 1)
        self.assertFalse(ja.exists())
        self.assertEqual({p.name for p in self.loc.iterdir()}, {"en.ini"})

    def test_normal_hardlink_path_is_unchanged(self) -> None:
        with mock.patch.object(locale_mod.os, "link", wraps=os.link) as link:
            data, rc = locale_mod.fill(self.mod, to="ja", create=True, write=True)
        self.assertEqual(rc, 0)
        self.assertTrue(data["changed"])
        self.assertEqual(link.call_count, 1)
        self.assertIn("title = Title", (self.loc / "ja.ini").read_text(encoding="utf-8"))
        self.assertEqual({p.name for p in self.loc.iterdir()}, {"en.ini", "ja.ini"})


if __name__ == "__main__":
    unittest.main()
