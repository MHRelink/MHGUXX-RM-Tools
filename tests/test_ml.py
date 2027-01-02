"""Unit tests for the zero-dependency MHRelink Micro-ML suite (rmtool ml)."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from rmtool import cli
from rmtool.ml import check_motion, diagnose_log, list_models, match_function_code


class TestMicroMLSuite(unittest.TestCase):
    def test_all_four_models_bundled_and_compact(self) -> None:
        models = list_models()
        names = {m["name"] for m in models}
        self.assertEqual(
            names,
            {
                "relink-log-diagnoser",
                "relink-addr-matcher",
                "relink-motion-anomaly",
                "relink-trinity-3in1",
            },
        )
        total_bytes = sum(m["bytes"] for m in models)
        self.assertLess(total_bytes, 1_200_000, f"expected compact INT8 models, got {total_bytes} B")

    def test_log_diagnoser_and_entity_enrichment(self) -> None:
        sample = (
            "[main] MHGUXX-Relink 1.2-preview\n"
            "[hook] ok depart @ 0x008c02a4 (h=1)\n"
            "[dispatch] WARN: fnhook_call_original bypassed counter-support for em086 weapon=0 style=5\n"
        )
        for use_trinity in (False, True):
            res = diagnose_log(sample, use_trinity=use_trinity)
            self.assertEqual(res["predictions"][0]["id"], "hook_conflict_or_swallowed")
            self.assertGreater(res["predictions"][0]["confidence"], 0.5)
            joined_ent = " ".join(res["entities"])
            self.assertIn("天彗龙", joined_ent)
            self.assertIn("大剑", joined_ent)
            self.assertIn("勇气风格", joined_ent)
            self.assertIn("FN_TOWN_DEPART", joined_ent)

    def test_addr_matcher_ranks_matching_function_first(self) -> None:
        q = """
        static void f_008c02a4(Cpu *c) {
            uint32_t v = LD32(c->r[0] + 0x13c4);
            if (COND_EQ) { ST32(c->r[1] + 0x514, v); guest_call(c, 0x41e204); }
            c->r[13] = c->r[13] + 0x20;
            return;
        }
        """
        cands = [
            ("f_00100000", "static void f_00100000(Cpu *c) { float f = F32(c->r[2]); return; }"),
            (
                "f_008c02b0",
                """
                static void f_008c02b0(Cpu *c) {
                    uint32_t v = LD32(c->r[0] + 0x13c4);
                    if (COND_EQ) { ST32(c->r[1] + 0x514, v); guest_call(c, 0x41e210); }
                    c->r[13] = c->r[13] + 0x20;
                    return;
                }
                """,
            ),
            ("f_00200000", "static void f_00200000(Cpu *c) { switch (c->r[3]) { case 1: ST8(c->r[4], 1); break; } }"),
        ]
        for use_trinity in (False, True):
            res = match_function_code(q, cands, use_trinity=use_trinity, top_k=3)
            self.assertEqual(res["matches"][0]["name"], "f_008c02b0")
            self.assertGreater(res["matches"][0]["similarity"], 0.85)

    def test_motion_anomaly_detects_single_field_spike(self) -> None:
        normal = {"duration_frames": 45, "motion_value": 42, "hitbox_radius_max": 115, "hitstop_frames": 4}
        buggy = {"duration_frames": 45, "motion_value": 42, "hitbox_radius_max": 9999, "hitstop_frames": 4}
        for use_trinity in (False, True):
            r_norm = check_motion(normal, use_trinity=use_trinity)
            r_bug = check_motion(buggy, use_trinity=use_trinity)
            self.assertFalse(r_norm["anomaly"])
            self.assertTrue(r_bug["anomaly"])
            top2 = {f["field"] for f in r_bug["top_fields"][:2]}
            self.assertIn("hitbox_radius_max", top2)

    def test_cli_ml_info_and_diagnose_json(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["ml", "info", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(len(data["models"]), 4)

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "log.txt"
            p.write_text("[handshake] RMHS_BLOCK: Quest Join Blocked: missing required mod\n", encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli.main(["ml", "diagnose", str(p), "--trinity", "--json"])
            self.assertEqual(rc2, 0)
            out = json.loads(buf2.getvalue())
            self.assertEqual(out["predictions"][0]["id"], "handshake_blocked")

    def test_personal_feedback_adapt_and_reset(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            old_home = os.environ.get("RMTOOL_ML_HOME")
            os.environ["RMTOOL_ML_HOME"] = str(tdp / "ml_home")
            try:
                log_p = tdp / "custom_err.txt"
                log_p.write_text("[custom-mod] mysterious plugin error code Z99\n", encoding="utf-8")
                mot_p = tdp / "custom_move.json"
                mot_p.write_text(json.dumps({"duration_frames": 48, "motion_value": 55, "hitbox_radius_max": 140}), encoding="utf-8")

                # Record feedback for both log and motion
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main(["ml", "feedback", "log", str(log_p), "--label", "audio_or_effects_error", "--json"])
                self.assertEqual(rc, 0)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main(["ml", "feedback", "motion", str(mot_p), "--json"])
                self.assertEqual(rc, 0)

                # Adapt personal models
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main(["ml", "adapt", "--steps", "25", "--json"])
                self.assertEqual(rc, 0)
                ad = json.loads(buf.getvalue())
                self.assertEqual(len(ad["updated"]), 2)

                # Diagnose now uses personal model and learns user's feedback label
                res = diagnose_log(log_p.read_text(encoding="utf-8"), use_trinity=False)
                self.assertEqual(res["source"], "personal")
                self.assertEqual(res["predictions"][0]["id"], "audio_or_effects_error")

                # Reset reverts cleanly to factory weights
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main(["ml", "reset", "--clear-feedback", "--json"])
                self.assertEqual(rc, 0)
                res2 = diagnose_log(log_p.read_text(encoding="utf-8"), use_trinity=False)
                self.assertEqual(res2["source"], "factory")
            finally:
                if old_home is None:
                    os.environ.pop("RMTOOL_ML_HOME", None)
                else:
                    os.environ["RMTOOL_ML_HOME"] = old_home


if __name__ == "__main__":
    unittest.main()
