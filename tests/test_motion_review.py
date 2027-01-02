"""Synthetic traces, no Relink installation required."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from rmtool.cli import main


class MotionReview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sample.csv"

    def report(self, data, rc=0, *extra):
        self.path.write_text("trial,time,slot,x,z\n" + data, encoding="utf-8-sig")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["motion-review", str(self.path), "--slot", "0x5a3",
                                   "--json", *extra]), rc)
        return json.loads(out.getvalue())

    def test_midnight_and_reentry(self):
        data = ("1,[23:59:59.900],1443,0,0\n1,[00:00:00.000],0x5a3,3,4\n"
                "1,[00:00:00.050],1,90,90\n1,[00:00:00.100],1443,5,5\n"
                "1,[00:00:00.500],1443,5,5\n1,[00:00:00.501],1443,50,50\n")
        result = self.report(data, 0, "--baseline", str(self.path))
        self.assertEqual(result["median_peak_delta"], 0)
        cur = result["current"]
        self.assertEqual((cur["covered"], cur["early_exits"], cur["median_peak"]), (1, 1, 2.5))
        self.assertEqual(cur["segments"][0]["exit_ms"], 150)

    def test_missing_and_single_samples(self):
        cur = self.report("1,10:00:00.000,1,0,0\n2,10:00:00.000,1443,3,0\n")["current"]
        self.assertEqual(cur["trials"], 2)
        self.assertIsNone(cur["median_peak"])

    def test_bad_samples(self):
        for data in ("1,10:00:00.000,1443,nan,3\n", "1,12:99:00.000,1,1,1\n",
                     "1,12:00:00.002,1,1,1\n1,12:00:00.001,1,1,1\n", "1,1,1\n"):
            self.assertIn("error", self.report(data, 2))
