"""Regression tests for locale preview, safe writes and CLI validation."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from rmtool import locale
from rmtool.cli import main


class LocaleFillTests(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(os.getenv("RMTOOL_TEST_TMP") or Path(__file__).resolve().parents[1] / ".work/tmp")
        base.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(tmp.cleanup)
        self.mod = Path(tmp.name) / "中文 demo"
        self.loc = self.mod / "locales"
        self.loc.mkdir(parents=True)
        self.en = self.loc / "en.ini"
        self.zh = self.loc / "zh.ini"
        self.en.write_bytes(b"title = Title\nhello = Hello\nbye = Bye\n")
        self.original = "title = 标题\r\nhello = \r\n[other]\r\nbye = hidden".encode()
        self.zh.write_bytes(self.original)

    def test_preview_write_and_repeat(self) -> None:
        preview = StringIO()
        with redirect_stdout(preview):
            self.assertEqual(main(["locale", "fill", str(self.mod), "--replace-empty", "--json"]), 0)
        result = json.loads(preview.getvalue())
        self.assertEqual(result["values"], {"bye": "Bye", "hello": "Hello"})
        change = result["changes"]["zh"]
        self.assertEqual(change["added"], ["bye"])
        self.assertEqual(change["replaced"], ["hello"])
        self.assertEqual(self.zh.read_bytes(), self.original)
        data, code = locale.fill(self.mod, write=True, replace_empty=True)
        self.assertEqual(code, 0)
        self.assertTrue(data["changed"])
        content = self.zh.read_bytes()
        self.assertTrue(content.startswith(self.original.replace(b"hello = ", b"hello = Hello")))
        self.assertIn(b"\r\n[mod]\r\n", content)
        self.assertNotIn(b"\n", content.replace(b"\r\n", b""))
        self.assertEqual(locale.report(self.mod)[1], 0)
        self.assertFalse(locale.fill(self.mod, write=True, replace_empty=True)[0]["changed"])
        self.assertEqual(self.zh.read_bytes(), content)

    def test_empty_only_is_opt_in(self) -> None:
        self.zh.write_bytes(b"title =\nhello = hi\nbye =")
        self.assertFalse(locale.fill(self.mod, write=True)[0]["changed"])
        data, _ = locale.fill(self.mod, replace_empty=True, write=True)
        self.assertEqual(data["changes"]["zh"]["replaced"], ["title", "bye"])
        self.assertEqual(self.zh.read_bytes(), b"title = Title\nhello = hi\nbye = Bye")

    def test_invalid_later_target_prevents_changes(self) -> None:
        for data in (b"bad", b"x=1\nx=2", b"\xff"):
            (self.loc / "ja.ini").write_bytes(data)
            with self.assertRaises(locale.LocaleError):
                locale.fill(self.mod, to="zh,ja", write=True)
            self.assertEqual(self.zh.read_bytes(), self.original)

    def test_write_failure_restores_existing_and_new_files(self) -> None:
        ja = self.loc / "ja.ini"
        ja.write_bytes(b"title = demo\n")
        original = Path.replace

        def fail_one(source: Path, target: Path) -> Path:
            if target == ja:
                raise PermissionError("busy")
            return original(source, target)

        with patch.object(Path, "replace", fail_one), self.assertRaisesRegex(locale.LocaleError, "busy"):
            locale.fill(self.mod, to="zh,ko,ja", create=True, write=True)
        self.assertEqual(self.zh.read_bytes(), self.original)
        self.assertEqual(ja.read_bytes(), b"title = demo\n")
        self.assertEqual(set(self.loc.iterdir()), {self.en, self.zh, ja})

    def test_rollback_keeps_concurrent_edits_and_original(self) -> None:
        ja = self.loc / "ja.ini"
        ja.write_bytes(b"title = demo\n")
        original = Path.replace

        def edit_during_commit(source: Path, target: Path) -> Path:
            if target == ja:
                self.zh.write_bytes(b"title = user edit")
                raise PermissionError("busy")
            return original(source, target)

        with patch.object(Path, "replace", edit_during_commit), self.assertRaisesRegex(
            locale.LocaleError, "original saved in"
        ) as failure:
            locale.fill(self.mod, to="zh,ja", write=True)
        self.assertEqual(self.zh.read_bytes(), b"title = user edit")
        saved, = set(self.loc.iterdir()) - {self.zh, self.en, ja}
        self.assertIn(str(saved), str(failure.exception))
        self.assertEqual(saved.read_bytes(), self.original)

    def test_linked_file_rejected(self) -> None:
        try:
            (self.loc / "ja.ini").symlink_to(self.zh)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(locale.LocaleError, "linked"):
            locale.fill(self.mod, to="ja", write=True)
        self.assertEqual(self.zh.read_bytes(), self.original)

    def test_read_only_target_does_not_leave_staging_files(self) -> None:
        self.zh.chmod(0o444)
        self.addCleanup(self.zh.chmod, 0o644)
        with self.assertRaisesRegex(locale.LocaleError, "read-only"):
            locale.fill(self.mod, to="ja,zh", create=True, write=True)
        self.assertEqual(set(self.loc.iterdir()), {self.en, self.zh})
        self.assertEqual(self.zh.read_bytes(), self.original)

    def test_reparse_point_is_rejected_even_if_not_a_symlink(self) -> None:
        from types import SimpleNamespace
        info = SimpleNamespace(st_mode=0, st_file_attributes=0x400)
        with patch.object(Path, "lstat", return_value=info):
            with self.assertRaisesRegex(locale.LocaleError, "linked"):
                locale.fill(self.mod, to="zh", write=True)

    def test_empty_reference_and_invalid_arguments(self) -> None:
        self.en.write_bytes(b"title =\n")
        self.assertIn("empty value", locale.report(self.mod)[0]["errors"][0])
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["locale", "fill", str(self.mod), "--write", "--json"]), 2)
        self.assertFalse(json.loads(output.getvalue())["ok"])
        self.assertEqual(self.zh.read_bytes(), self.original)
        for command in ("locale", "content"):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                main([command])
            self.assertEqual(error.exception.code, 2)
