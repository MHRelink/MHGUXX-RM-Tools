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

    @staticmethod
    def png(width=1, size=None):
        import struct
        import zlib

        def chunk(kind, body):
            return (struct.pack(">I", len(body)) + kind + body
                    + struct.pack(">I", zlib.crc32(kind + body)))

        header = bytes.fromhex("89504e470d0a1a0a") + chunk(
            b"IHDR", struct.pack(">IIBBBBB", width, 1, 8, 6, 0, 0, 0))
        body = chunk(b"IDAT", zlib.compress(bytes(5))) + chunk(b"IEND", b"")
        if size is not None:
            # Use a CRC-valid ancillary chunk to hit the exact file size.
            payload = size - len(header) - len(body) - 12
            header += chunk(b"tEXt", b"Note\0".ljust(payload, b"x"))
        return header + body

    def test_required_hud_png(self):
        png = self.png
        path = self.mod / "assets" / "icon.png"
        path.parent.mkdir()
        args = ("universal", self.stage, "--resource", path.relative_to(self.stage).as_posix())
        path.write_bytes(png(1))
        self.assertEqual(self.invoke(*args)["textures"], [
            {"module_path": "assets/icon.png", "width": 1, "height": 1}])
        for invalid in (b"bad", png(0), png(4097), png(1)[:-1], png(1)[:-2]+b"xx"):
            path.write_bytes(invalid)
            self.assertTrue(self.invoke(*args, "--out", self.dest, rc=1)["problems"])
            self.assertFalse(self.dest.exists())
        self.assertNotIn("textures", self.invoke("universal", self.stage))

    def test_hud_asset_read_limit(self):
        path = self.mod / "icon.png"
        args = ("universal", self.stage, "--resource", path.relative_to(self.stage).as_posix())
        limit = 8 * 1024 * 1024
        path.write_bytes(self.png(size=limit))
        self.assertEqual(self.invoke(*args)["textures"][0]["module_path"], "icon.png")
        path.write_bytes(self.png(size=limit + 1))
        report = self.invoke(*args, "--out", self.dest, rc=1)
        self.assertIn("8 MiB", report["problems"][0])
        self.assertNotIn("textures", report)
        self.assertFalse(self.dest.exists())

    def test_hud_module_path(self):
        # 7 + 76 * 3 + 1 + 4 = 240 UTF-8 bytes, excluding runtime_mods/example/.
        stem = "assets/" + "甲" * 76
        valid = stem + "x.PNG"
        for i, name in enumerate((valid, stem + "xx.PNG", "status..hud.png")):
            path = self.mod / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(self.png())
            args = ("universal", self.stage, "--resource", path.relative_to(self.stage).as_posix())
            if name == valid:
                self.assertEqual(self.invoke(*args)["textures"][0]["module_path"], valid)
            else:
                with self.subTest(name=name):
                    dest = self.root / f"invalid-{i}.zip"
                    report = self.invoke(*args, "--out", dest, rc=1)
                    self.assertIn(name, report["problems"][0])
                    self.assertNotIn("textures", report)
                    self.assertFalse(dest.exists())
        self.assertNotIn("textures", self.invoke("universal", self.stage))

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

    def test_post_load_error_is_grouped_even_after_successful_registration(self):
        failure = "[rm] [rm:beads] wasm hook error at 00201234 phase 3: Exception: native stack overflow"
        data = self.log("[rm] Runtime Mods: 1 loaded, 0 failed\n"
                        "[rm] register_content beads: registered (rc=0)\n"
                        "[12:00:00] " + failure + "\n" + failure, 1)
        self.assertEqual(len(data["problems"]), 1)
        self.assertEqual(data["runtime_errors"], [
            {"line": 3, "module": "beads", "operation": "wasm hook error at 00201234 phase 3",
             "reason": "Exception: native stack overflow", "count": 2}
        ])

    def test_late_crash_after_close_is_still_a_failure(self):
        summary = "[rm] Runtime Mods: 2 loaded, 0 failed\n"
        closed = "[04:02:01.123] [exit] code 0 (closed normally)\n"
        data = self.log(summary + closed + "[04:02:01.125] FATAL: example failure\n"
                        "[04:02:01.129] [exit] code 20 (a crash in the port's own code)", 1)
        self.assertEqual(data["exits"], [{"line": 2, "code": 0}, {"line": 4, "code": 20}])
        self.assertIn("FATAL: example failure", data["problems"][0])
        self.assertIn("exit 20", data["problems"][1])
        self.assertEqual(self.log(summary + "FATAL: truncated log", 1)["exits"], [])
        self.assertEqual(self.log("[exit] code 30 (cannot start)", 1)["exits"][0]["code"], 30)
        self.compare(summary + closed, summary + "[exit] code 25\n" + closed, 1)

    def test_restart_and_mod_debug_text_are_not_crashes(self):
        data = self.log("[rm] Runtime Mods: 1 loaded, 0 failed\n"
                        "[rm:demo] [exit] code 20\n[03:00:00.000] [rm:demo] FATAL: example\n"
                        "[exit] code 31 (closed to restart)")
        self.assertEqual(data["problems"], [])
        self.assertEqual(data["exits"], [{"line": 4, "code": 31}])
        self.assertIn("restart", data["warnings"][0])

    def test_other_host_errors(self):
        cases = [
            "hook error at attack phase 1: rejected",
            "wasm REPLACE error at attack: trap",
            "REPLACE error at attack: failed",
            "instruction hook at 001122aa error: stopped",
            "controller: trap",
            "event quest.end error: exception",
            "wasm event player_1 error: exception",
            "action 'apply' error: invalid",
            "wasm action 'apply' error: invalid",
            "ui panel 'status' error: invalid",
        ]
        for message in cases:
            with self.subTest(message=message):
                data = self.log("[rm] [rm:demo] " + message, 1)
                self.assertEqual(data["runtime_errors"][0]["module"], "demo")
                self.assertIn("demo", data["problems"][0])

    def test_rejected_content_and_disabled_hooks(self):
        data = self.log("[rm] Runtime Mods: 1 loaded, 0 failed\n"
                        "[rm] register_content other: rejected (rc=2) no adapter\n"
                        "[rm] disabled hooks/events for other after 3 errors", 1)
        self.assertEqual([x["reason"] for x in data["runtime_errors"]],
                         ["rc=2 no adapter", "after 3 errors"])
        self.assertEqual(len(data["problems"]), 2)

    def test_module_text_and_success_do_not_imply_host_failure(self):
        data = self.log("[rm] Runtime Mods: 1 loaded, 0 failed\n"
                        "[rm:demo] controller: running\n"
                        "[rm:demo] wasm hook error at test phase 1: example text\n"
                        "[rm] register_content demo: registered (rc=0)\n"
                        "[rm] conflict: AROUND short-circuit at menu by demo: skipped")
        self.assertEqual(data["runtime_errors"], [])
        self.assertEqual(len(data["warnings"]), 1)

    def compare(self, before, after, rc):
        baseline, target = self.root / "one.log", self.root / "two.log"
        baseline.write_text(before, encoding="utf-8")
        target.write_text(after, encoding="utf-8")
        return self.invoke("log-review", target, "--baseline", baseline, rc=rc)

    def test_baseline_is_evidence_never_an_allowlist(self):
        summary = "[rm] Runtime Mods: 1 loaded, 0 failed\n"
        err = "[rm] [rm:demo] wasm hook error at menu phase 3: trap\n"
        data = self.compare(summary + err * 2 + err.replace("menu", "idle"),
                            summary + err + err.replace("demo", "other") + err.replace("3", "2")
                            + err.replace("trap", "other") + err.replace("wasm ", ""), 1)
        self.assertEqual([x["baseline_count"] for x in data["runtime_errors"]], [2, 0, 0, 0, 0])
        self.assertEqual(data["baseline_only"][0]["operation"], "wasm hook error at idle phase 3")
        self.assertEqual(len(data["problems"]), 5)
        self.assertTrue(data["warnings"])
        clean = self.compare(summary + err, summary, 0)
        self.assertEqual(len(clean["baseline_only"]), 1)
        self.assertTrue(clean["warnings"])
        self.assertFalse(clean["problems"])

    def test_baseline_needs_two_distinct_loaded_sessions(self):
        summary = "[rm] Runtime Mods: 1 loaded, 0 failed\n"
        for invalid in (summary * 2, "[demo] bind_failed=1", summary.replace("0 failed", "1 failed"), ""):
            for before, after in ((invalid, summary), (summary, invalid)):
                with self.subTest(before=before, after=after):
                    self.assertIn("error", self.compare(before, after, 2))
        path = self.root / "one.log"
        self.invoke("log-review", path, "--baseline", path, rc=2)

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
