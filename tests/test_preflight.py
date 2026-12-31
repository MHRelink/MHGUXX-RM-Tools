"""Synthetic stages and log excerpts, no game, native execution or registry required."""
from __future__ import annotations

import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from rmtool.cli import main


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(__file__).resolve().parents[1] / ".work/tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=str(tmp))
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.stage = self.root / "测试 stage"
        self.dest = self.root / "输出.zip"
        self.mod = self.stage / "runtime_mods/example"
        self.mod.mkdir(parents=True)
        (self.mod / "mod.ini").write_text(
            "[mod]\nid=example\nversion=1.2\nkind=native\n"
            "native_windows_x86_64=x.dll\nnative_android_aarch64=libx.so\n", encoding="utf-8")
        pe = bytearray(90)
        pe[:2], pe[60], pe[64:70] = b"MZ", 64, b"PE\0\0\x64\x86"
        pe[87:90] = b"\x20\x0b\x02"
        (self.mod / "x.dll").write_bytes(pe)
        elf = bytearray(64)
        elf[:6], elf[16:20] = b"\x7fELF\x02\x01", b"\x03\0\xb7\0"
        (self.mod / "libx.so").write_bytes(elf)

    def invoke(self, *args, rc=0):
        with redirect_stdout(io.StringIO()) as output:
            code = main([*map(str, args), "--json"])
        self.assertEqual(code, rc, output.getvalue())
        return json.loads(output.getvalue())

    def test_check_then_create(self):
        asset = "mods/data/extra.bin"
        (self.stage / asset).parent.mkdir(parents=True)
        (self.stage / asset).write_bytes(b"demo")
        report = self.invoke("universal", self.stage, "--resource", asset)
        self.assertEqual(report["files"], 4)
        self.assertFalse(self.dest.exists())
        self.invoke("universal", self.stage, "--out", self.dest)
        with zipfile.ZipFile(self.dest) as archive:
            self.assertEqual(archive.read(asset), b"demo")
            self.assertIn("runtime_mods/example/x.dll", archive.namelist())
            self.assertIn("runtime_mods/example/libx.so", archive.namelist())
        before = self.dest.read_bytes()
        self.invoke("universal", self.stage, "--out", self.dest, rc=2)
        self.assertEqual(self.dest.read_bytes(), before)

    def test_bad_inputs_never_publish(self):
        (self.mod / "x.dll").write_bytes(b"MZ")
        (self.mod / "libx.so").unlink()
        (self.mod / "config.ini").touch()
        (self.stage / "enabled.txt").touch()
        result = self.invoke("universal", self.stage, "--out", self.dest,
                             "--resource", "mods/data/a", rc=1)
        self.assertGreaterEqual(len(result["problems"]), 5)
        self.assertFalse(self.dest.exists())

    def test_wrong_machine_and_id(self):
        path = self.mod / "libx.so"
        data = bytearray(path.read_bytes())
        data[18] = 62
        path.write_bytes(data)
        self.mod.rename(self.mod.with_name("different"))
        self.assertEqual(len(self.invoke("universal", self.stage, rc=1)["problems"]), 2)

    def test_nested_output_and_hidden_files(self):
        self.invoke("universal", self.stage, "--out", self.stage / "out.zip", rc=2)
        (self.mod / ".env").touch()
        self.invoke("universal", self.stage, rc=2)

    def test_partial_write_cleanup(self):
        with patch("rmtool.universal.shutil.copyfileobj", side_effect=OSError("disk full")):
            self.invoke("universal", self.stage, "--out", self.dest, rc=2)
        self.assertFalse(self.dest.exists())

    def log(self, text, rc=0):
        path = self.root / "runtime.log"
        path.write_text(text, encoding="utf-8-sig")
        return self.invoke("log-review", path, rc=rc)

    def test_load_success_does_not_hide_failure(self):
        report = self.log("[rm] Runtime Mods: 2 loaded, 0 failed\n[demo] bind_failed=1\n", 1)
        self.assertEqual(report["loads"][0]["loaded"], 2)
        self.assertIn("line 2", report["problems"][0])

    def test_write_and_shutdown_recap(self):
        detail = "hook arg conflict at hit: one set 4, two writes 5 without reading it [0]"
        data = self.log("[rm] conflict: " + detail + "\n[rm] conflict total: 4 | first: " + detail, 1)
        self.assertEqual(len(data["problems"]), 1)
        self.assertIn("one -> two [0]", data["problems"][0])
        self.assertEqual(data["writes"][0]["count"], 4)
        only = self.log("[rm] conflict total: 7 | first: " + detail, 1)
        self.assertEqual(only["writes"][0]["count"], 7)

    def test_slots_are_distinct(self):
        detail = "[rm] conflict: hook arg conflict at h: a set 1, b writes 2 without reading it "
        report = self.log(detail + "[arg0]\n" + detail + "[arg1]", 1)
        self.assertEqual(len(report["writes"]), 2)

    def test_links_rejected(self):
        try:
            (self.mod / "linked").symlink_to(self.mod / "x.dll")
        except OSError:
            self.skipTest("symlinks unavailable")
        self.invoke("universal", self.stage, "--out", self.dest, rc=2)
        self.assertFalse(self.dest.exists())

    def test_cut_only_is_advisory(self):
        report = self.log("[rm] Runtime Mods: 1 loaded, 0 failed\n"
                          "[rm] conflict: AROUND short-circuit at hit by demo: skipped")
        self.assertEqual(len(report["warnings"]), 1)

    def test_missing_summary_and_load_failure(self):
        self.assertIn("error", self.log("", 2))
        self.log("[rm] Runtime Mods: 1 loaded, 2 failed", 1)

    def test_registry_exit_and_arguments(self):
        script = self.root / "tools/compat.py"
        script.parent.mkdir()
        script.write_text("import sys,json\nprint(json.dumps(sys.argv[1:]))\nsys.exit(1)", encoding="utf-8")
        with patch.dict(os.environ, MHGUXX_COMPAT=str(self.root)):
            self.assertEqual(self.invoke("compat", "--mods", "one", "two", rc=1),
                             ["--mods", "one", "two", "--json"])
            self.invoke("compat", "--registry", self.stage, "--mods", "one", rc=2)
            args = self.invoke("compat", "--compare-orders", "a", "b", rc=1)
            self.assertEqual(args[1:3], [str(Path(s).resolve()) for s in ("a", "b")])
            script.write_text("raise SystemExit('unknown modules')", encoding="utf-8")
            self.assertIn("unknown modules", self.invoke("compat", "--enabled", "e", rc=2)["error"])
