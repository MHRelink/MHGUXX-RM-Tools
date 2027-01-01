import json
from pathlib import Path
import tempfile
import unittest

from rmtool.xianjue import PHASES, inspect_log, verify_assets


class SceneTests(unittest.TestCase):
    times = [29, 100, 122, 140, 156]

    def playback(self, actor=None, cycle=7):
        tag = f" actor={actor} cycle={cycle}" if actor else ""
        return [f"[rm:a] XJFX stage={i} frame={f} route=8 vertices=54 submit=0{tag}"
                for i, f in enumerate(self.times[:-1], 1)]

    def test_paths(self):
        rows = self.playback()
        self.assertEqual(len(inspect_log(rows * 2, self.times, "a")["cycles"]), 2)
        for bad in [rows[:-1], rows[::-1], [r.replace("route=8", "route=7") for r in rows],
                    [r.replace("submit=0", "submit=-1") for r in rows],
                    [r.replace("frame=100", "frame=122") for r in rows],
                    [r.replace("vertices=54", "vertices=6147") for r in rows]]:
            with self.assertRaises(ValueError):
                inspect_log(bad, self.times, "a")
        with self.assertRaises(ValueError):
            inspect_log(rows, self.times, "b")

    def test_legacy_tail_and_missing_stage(self):
        rows = self.playback()
        result = inspect_log(rows + rows[:2], self.times, "a")
        self.assertEqual(result["identity"], "legacy single stream")
        self.assertEqual(result["truncated"][0], result["cycles"][0][:2])
        for gap in [rows[1:], rows[:1] + rows[2:], rows[:3] + rows]:
            with self.subTest(gap=gap), self.assertRaisesRegex(ValueError, "expected"):
                inspect_log(rows + gap, self.times, "a")

    def test_interleaved_actors_and_late_marker(self):
        a = self.playback("0c123450")
        b = self.playback("0D123450")
        a[1] = a[1].replace("frame=100", "frame=103")
        rows = [line for pair in zip(a, b) for line in pair]
        rows.insert(2, "[rm:b] XJFX stage=1 frame=29 route=8 vertices=0 submit=-1")
        result = inspect_log(rows, self.times, "a")
        self.assertEqual(result["identity"], "actor/cycle")
        first, second = result["cycles"]
        self.assertEqual({r["actor"] for r in first}, {"0c123450"})
        self.assertEqual({r["actor"] for r in second}, {"0d123450"})
        self.assertEqual(first[1]["delay_frames"], 3)
        self.assertNotIn("delay_frames", second[1])
        with self.assertRaisesRegex(ValueError, "actor=0d123450 cycle=7: expected charge"):
            inspect_log(a[:1] + b[1:], self.times, "a")

    def test_interrupted_and_truncated_are_separate(self):
        a = self.playback("0c123450")
        b = self.playback("0d123450")
        stop = "[rm:a] XJFX stop=interrupted actor=0c123450 cycle=7"
        for length in range(1, 4):
            rows = b[:1] + a[:length] + [stop] + self.playback("0c123450", 8)[:2]
            with self.subTest(length=length), self.assertRaisesRegex(
                    ValueError, "1 interrupted, 2 truncated"):
                inspect_log(rows, self.times, "a")
            result = inspect_log(rows + b[1:], self.times, "a")
            self.assertEqual(len(result["cycles"]), 1)
            self.assertEqual([len(c) for c in result["interrupted"]], [length])
            self.assertEqual(result["interrupted"][0][0]["cycle"], 7)
            self.assertEqual(result["truncated"][0][0]["cycle"], 8)

    def test_success_does_not_hide_errors(self):
        complete = self.playback("0c123450", 6)
        a = self.playback("0c123450")
        stop = "[rm:a] XJFX stop=interrupted actor=0c123450 cycle=7"
        cases = [
            ([a[1]], "expected charge"),
            ([a[0], a[2]], "expected ray"),
            ([a[0], a[0]], "expected ray"),
            ([a[0], self.playback("0c123450", 8)[0]], "missing ray"),
            ([a[0], stop, a[1]], "already closed"),
            ([stop], "without an active playback"),
            (a + [stop], "already closed"),
            ([a[0], stop.replace("cycle=7", "cycle=8")], "missing ray"),
            ([a[0], a[0].replace("submit=0", "submit=-1")], "submission failed"),
            ([a[0].replace("vertices=54", "vertices=53")], "submission failed"),
            ([a[0].replace("route=8", "route=-1")], "submission failed"),
            ([a[0].replace("frame=29", "frame=100")], "outside motion window"),
            ([a[0].replace("0c123450", "00000000")], "invalid identity"),
            ([a[0].replace(" cycle=7", "")], "malformed"),
            ([self.playback()[0]], "mixed tagged and legacy"),
            (["[rm:a] XJFX atlas rejected"], "atlas rejected"),
            (["[rm:a] XJFX scene or camera unavailable"], "camera unavailable"),
        ]
        for bad, reason in cases:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, reason):
                inspect_log(complete + bad, self.times, "a")

    def test_atlas(self):
        with tempfile.TemporaryDirectory() as temp:
            mod = Path(temp)
            config = mod / "xianjue.json"
            config.write_text(json.dumps(dict(zip(PHASES, self.times))))
            for name in ("Xianjue-NOTICE.txt", "MulanPSL-2.0.txt", "native655.bin"):
                (mod / name).write_bytes(b"x")
            with self.assertRaises(ValueError):
                verify_assets(mod, config)
            (mod / "native655.bin").write_bytes(bytes(768*644*4))
            self.assertEqual(verify_assets(mod, config)["burst"], 140)
            config.write_text(json.dumps(dict(zip(PHASES, reversed(self.times)))))
            with self.assertRaises(ValueError):
                verify_assets(mod, config)
