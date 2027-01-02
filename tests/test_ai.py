"""Unit tests for `rmtool ai` Monster AI trainer, offline sandbox, and Lua/C exporters."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from rmtool import cli
from rmtool.ai import default_ai_spec, export_c, export_lua, simulate_brain, train_monster_ai
from rmtool.ai.trainer import _train_pure_python
from rmtool.ai.spec import sample_training_data


class TestMonsterAITrainer(unittest.TestCase):
    def test_end_to_end_init_train_sim_export_cli(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            spec_p = tdp / "wyvern.json"
            brain_p = tdp / "wyvern.rmnet"
            lua_p = tdp / "wyvern_ai.lua"
            c_p = tdp / "wyvern_ai.h"

            # 1. init
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["ai", "init", "--monster-id", "test-wyvern", "-o", str(spec_p), "--json"])
            self.assertEqual(rc, 0)
            self.assertTrue(spec_p.exists())

            # 2. train (with imitation trace)
            trace_p = tdp / "traces.jsonl"
            trace_p.write_text(
                json.dumps({"distance": 150, "angle_deg": 5, "hp_ratio": 0.9, "move_id": "bite"}) + "\n"
                + json.dumps({"distance": 1150, "angle_deg": 10, "hp_ratio": 0.7, "move_id": "fireball"}) + "\n",
                encoding="utf-8",
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main([
                    "ai", "train", str(spec_p), "-o", str(brain_p),
                    "--traces", str(trace_p), "--samples", "900", "--epochs", "25", "--json",
                ])
            self.assertEqual(rc, 0)
            tr = json.loads(buf.getvalue())
            self.assertGreater(tr["params"], 2500)
            self.assertGreater(tr["i8_top1"], 0.70)
            self.assertTrue(brain_p.exists())

            # 3. sim
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["ai", "sim", str(brain_p), "--steps", "200", "--json"])
            self.assertEqual(rc, 0)
            sim = json.loads(buf.getvalue())
            self.assertGreater(sim["diversity_score"], 0.65)
            self.assertLess(sim["repeat_rate"], 0.25)

            # 4. export Lua
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["ai", "export", str(brain_p), "--target", "lua", "-o", str(lua_p), "--json"])
            self.assertEqual(rc, 0)
            lua_src = lua_p.read_text(encoding="utf-8")
            self.assertIn("function M.pick_move", lua_src)
            self.assertIn("action_id = 10", lua_src)

            # 5. export C99 header and compile-check if cc is available
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["ai", "export", str(brain_p), "--target", "c", "-o", str(c_p), "--json"])
            self.assertEqual(rc, 0)
            c_src = c_p.read_text(encoding="utf-8")
            self.assertIn("test_wyvern_ai_pick", c_src)

            cc = shutil.which("clang") or shutil.which("gcc")
            if cc:
                driver = tdp / "test_driver.c"
                exe = tdp / "test_driver"
                driver.write_text(
                    '#include <stdio.h>\n#include "wyvern_ai.h"\n'
                    'int main(void) {\n'
                    '  float st[16] = {0.1f, 0.0f, 1.0f, 0.0f, 0.8f, 0,0,0,0,0,0,0, 0.5f, 0,0,0};\n'
                    '  int idx = -1;\n'
                    '  int32_t act = test_wyvern_ai_pick(st, -1, NULL, 0.5f, &idx);\n'
                    '  printf("%d %d\\n", (int)act, idx);\n'
                    '  return (act > 0 && idx >= 0 && idx < TEST_WYVERN_NUM_MOVES) ? 0 : 1;\n'
                    '}\n',
                    encoding="utf-8",
                )
                subprocess.run([cc, "-std=c99", "-O2", "-I", str(tdp), str(driver), "-lm", "-o", str(exe)], check=True)
                out = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
                self.assertTrue(out.stdout.strip())

    def test_csv_pure_traces_and_resume_finetune(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            spec_p = tdp / "spec.json"
            csv_p = tdp / "fights.csv"
            brain1 = tdp / "v1.rmnet"
            brain2 = tdp / "v2.rmnet"

            spec_p.write_text(json.dumps(default_ai_spec("csv-wyvern", "CSV Wyvern")), encoding="utf-8")
            csv_rows = [
                "distance,angle_deg,hp_ratio,enraged,move_id",
                "160,5,0.9,false,bite",
                "200,15,0.85,false,bite",
                "260,120,0.8,false,tail_spin",
                "950,8,0.6,true,charge",
                "1100,12,0.5,true,fireball",
                "400,10,0.15,true,nova",
            ]
            csv_p.write_text("\n".join(csv_rows) + "\n", encoding="utf-8")

            # Train from scratch on pure CSV (--samples 0) with custom --hidden 48,24
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main([
                    "ai", "train", str(spec_p), "-o", str(brain1),
                    "--traces", str(csv_p), "--trace-weight", "10", "--samples", "0",
                    "--hidden", "48,24", "--epochs", "20", "--json",
                ])
            self.assertEqual(rc, 0)
            r1 = json.loads(buf.getvalue())
            self.assertFalse(r1["resumed"])
            self.assertEqual(r1["samples"], 60)

            # Incremental fine-tuning with --resume
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli.main([
                    "ai", "train", str(spec_p), "-o", str(brain2),
                    "--resume", str(brain1), "--traces", str(csv_p),
                    "--samples", "200", "--epochs", "15", "--lr", "0.001", "--json",
                ])
            self.assertEqual(rc2, 0)
            r2 = json.loads(buf2.getvalue())
            self.assertTrue(r2["resumed"])
            self.assertEqual(r2["params"], r1["params"])

    def test_pure_python_trainer_fallback(self) -> None:
        spec = default_ai_spec("pure-test", "Pure Test")
        xs, ys = sample_training_data(spec, n_samples=120, seed=7)
        layers, top1 = _train_pure_python(xs, ys, [16, 12], epochs=6, lr=5e-3, seed=7)
        self.assertEqual(len(layers), 3)
        self.assertGreaterEqual(top1, 0.0)


if __name__ == "__main__":
    unittest.main()
