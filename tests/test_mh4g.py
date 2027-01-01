"""Synthetic ARC headers, registration and output checks. No game data."""
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import zlib

from rmtool import mh4g
from rmtool.cli import main


def arc(path, version, rows):
    path.parent.mkdir(exist_ok=True, parents=True)
    data = bytearray(struct.pack("<4sHHI", b"ARC\0", version, len(rows), 0))
    data.extend(bytes(len(rows) * 80))
    for i, (name, sig) in enumerate(rows):
        compressed = zlib.compress(sig)
        struct.pack_into("<64s4I", data, 12 + 80 * i, name.encode(), i, len(compressed), len(sig), len(data))
        data.extend(compressed)
    path.write_bytes(data)


class MonsterPort(unittest.TestCase):
    def setUp(self):
        tmp = Path(__file__).resolve().parents[1] / ".work/tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        box = tempfile.TemporaryDirectory(dir=str(tmp))
        self.addCleanup(box.cleanup)
        self.root = Path(box.name)
        tools = self.root / "tools"
        tools.mkdir()
        for name in ("registry", "build_menu"):
            (tools / (name + ".py")).touch()
        self.port = self.root / "ports/demo"
        self.port.mkdir(parents=True)
        self.record = dict(module="demo", species=257, source="MH4G", state="active",
                           quests=[dict(id=123, map=17, stars=3)], icon=dict(code=22, path="icon/demo"))
        (self.port / "port.json").write_text(json.dumps(self.record))
        (self.port / "recipe.py").write_text("raise AssertionError()")
        (self.port / "hunt_data.py").write_text("raise AssertionError()\nHUNTS = {257:(99, 3, 1)}")
        self.assets = self.root / "04_assets"
        data = self.assets / "MH4G romfs/000400000011D700/data"
        self.source = data / "em003.arc"
        arc(self.source, 19, [("m", b"MOD\0"), ("a", b"LMT\0"), ("e", b"EMC\0")])
        arc(data / "em_data.arc", 19, [(r"enemy\em003\data\em003", t) for t in (b"emd\0", b"etd\0")])
        arc(data / "quest01.arc", 19, [(r"quest\m99", b"test")])
        arc(data / "core_common.arc", 19, [(r"lyt\common\texture\cmn_micon_BM_MQ_NOMIP", b"TEX\0")])
        (self.assets / "MHGU_romfs/romfs/nativeNX/arc/enemy").mkdir(parents=True)
        code = self.assets / "MH4G exefs/exefs_up/code.bin"
        code.parent.mkdir(parents=True)
        with code.open("wb") as f:
            f.truncate(16134144)
        self.de = self.root / "allocations.toml"
        self.de.write_text('[[monster]]\nname = "another" # 4U em003\nem_id=258\n')
        env = patch.dict("os.environ", {"MH_PORT_ROOT": str(self.root), "MHGUXX_MONSTER_PORTS": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        import os
        os.environ.pop("MHGU_DE_ALLOCATIONS", None)

    def invoke(self, *args, rc=0):
        out = io.StringIO()
        with redirect_stdout(out):
            status = main(["ports", "mh4g", *map(str, args), "--json"])
        self.assertEqual(status, rc, out.getvalue())
        return json.loads(out.getvalue())

    def test_recipe_not_executed(self):
        self.assertEqual(self.invoke()["recipes"], ["demo"])
        report = self.invoke("demo")
        self.assertEqual((report["source"], report["target"]), ("em003", "em001_01"))
        self.invoke("demo", "--source", "em001", rc=2)

    def test_missing_data(self):
        self.source.unlink()
        self.invoke("demo", rc=2)

    def test_archive_bounds(self):
        data = bytearray(self.source.read_bytes())
        struct.pack_into("<I", data, 88, len(data))
        self.source.write_bytes(data)
        self.invoke("demo", rc=2)

    def test_no_build_on_missing_motion(self):
        arc(self.source, 19, [("m", b"MOD\0")])
        out = self.root / "out"
        result = self.invoke("demo", "--build-to", out, rc=1)
        self.assertIn("LMT", str(result["problems"]))
        self.assertFalse(out.exists())

    def test_existing_destination(self):
        self.invoke("demo", "--build-to", self.port, rc=2)

    @unittest.skipIf(sys.version_info < (3, 11), "TOML reference requires 3.11")
    def test_reference_never_enables_build(self):
        summary = self.invoke("--survey", "--de", self.de)["summary"]
        self.assertEqual(summary, {"source-present": 1})
        args = ["another", "--de", self.de]
        self.invoke(*args, rc=2)
        self.assertFalse(self.invoke(*args, "--source", "em003")["recipe"])
        self.invoke(*args, "--source", "em003", "--build-to", self.root / "out", rc=2)

    def test_verify_missing_bindings_and_wrong_map(self):
        folder = self.root / "runtime_mods/demo"
        nx = folder / "romfs/nativeNX"
        arc(nx / "arc/enemy/em001_01.arc", 17, [("mesh", b"MRL\0")])
        arc(nx / "loc/arc/quest/q123.arc", 17, [("q", b"data")])
        ext = nx / "loc/quest/questData/questData_123.ext"
        ext.parent.mkdir(parents=True)
        ext.write_bytes(bytes(369))
        monster = dict(id=257, template=1, resources=[dict(slot=17, path="mesh"), dict(slot=0, path="mesh"), dict(slot=0, path="absent")],
                       icon_texture=self.record["icon"])
        (folder / "content.json").write_text(json.dumps(dict(monsters=[monster], quests=[])))
        self.record["ranks"] = [2, 4]
        self.record["quests"][0]["rem"] = 91257
        (self.port / "port.json").write_text(json.dumps(self.record))
        with patch.object(mh4g.universal, "build", return_value=dict(id="demo", problems=[], warnings=[])):
            report = self.invoke("demo", "--stage", self.root, rc=1)
        for text in ("repeated", "absent", "icon", "map", "qdl", "registration", "expected MOD", "expected PEL", "reward ranks", "rem_791257", "rem_891257", "rem_991257"):
            self.assertIn(text, str(report["problems"]))

    def trace(self, extra=""):
        path = self.root / "trial.log"
        path.write_text(
            "[rm] register_content demo: registered (rc=0)\n"
            "[quickhunt] in town: ordered quest 123, departing\n"
            "[rm:zz-hunt-observe] hunt t=1 id=257 ev=51 act=515 hp=800 a=1 b=0 c=0 d=0\n"
            "[rm:zz-hunt-observe] hunt t=2 id=258 ev=53 act=515 hp=700 a=0 b=0 c=0 d=100\n"
            "[rm:zz-hunt-observe] hunt t=3 id=257 ev=23 act=515 hp=800 a=7 b=90 c=0 d=1\n"
            "[rm:zz-hunt-observe] hunt t=4 id=257 ev=53 act=515 hp=717 a=7 b=1 c=90 d=83\n"
            "[rm:zz-hunt-observe] hunt t=5 id=257 ev=34 act=515 hp=717 a=0 b=16777216 c=1 d=0\n"
            + extra)
        return path

    def test_trace_resolved_damage_and_part_masks(self):
        path = self.trace("[exit] code 0 (closed normally)\n")
        trace = self.invoke("demo", "--hunt-log", path, "--expected-hp", "800")["trace"]
        self.assertEqual(trace["resolved_damage"], 83)
        self.assertEqual(trace["part_stages"], [0]*7 + [1])
        self.assertIsNone(trace["terminal_event"])
        self.invoke("demo", "--hunt-log", path, "--expected-hp", "10", rc=1)

    def test_trace_distinguishes_forced_action_and_aborted_exit(self):
        path = self.trace("[em] emact 0000 7:73\n[rm:demo] beam frame=140 attack=26\n")
        report = self.invoke("demo", "--hunt-log", path, rc=1)
        self.assertEqual(report["trace"]["beam_calls"], {"26": 1})
        self.assertTrue(report["trace"]["forced_action"])
        self.assertFalse(report["trace"]["normal_exit"])

    def test_trace_refuses_mixed_hunts(self):
        self.invoke("demo", "--hunt-log", self.trace(
            "[quickhunt] in town: ordered quest 123, departing\n"), rc=2)

    def test_trace_reports_hp_changes_outside_damage_callbacks(self):
        path = self.trace(
            "[rm:zz-hunt-observe] hunt t=6 id=257 ev=5 act=2749 hp=567 a=1 b=0 c=0 d=0\n"
            "[rm:zz-hunt-observe] hunt t=7 id=257 ev=53 act=2727 hp=559 a=0 b=1 c=8 d=8\n"
            "[exit] code 0 (closed normally)\n")
        trace = self.invoke("demo", "--hunt-log", path)["trace"]
        self.assertEqual(trace["net_gap"], 150)
        self.assertEqual(trace["sampled_changes"], [
            dict(tick=6, previous=717, observed=567, action=2749)])

    def test_trace_marks_assisted_damage(self):
        path = self.trace("[rm:zz-hunt-observe] test_scale raw=42 request=126\n"
                          "[exit] code 0 (closed normally)\n")
        report = self.invoke("demo", "--hunt-log", path)
        self.assertEqual(report["trace"]["scale_requests"], 1)
        self.assertIn("balance", str(report["warnings"]))

    def test_reaction_requires_exact_path(self):
        reg = self.root/"ports/black-gravios"
        reg.mkdir()
        (reg/"port.json").write_text(json.dumps(dict(self.record,module="black-gravios",
                                                      species=261,quests=[dict(id=12000261)])))
        path = self.trace()
        original = path.read_text().replace("demo:", "black-gravios:").replace(
            "quest 123,", "quest 12000261,").replace("id=257 ", "id=261 ")
        original += ("[rm:zz-hunt-observe] hunt t=6 id=261 ev=5 act=290 hp=717 a=1 b=0 c=0 d=0\n"
                     "[rm:zz-hunt-observe] hunt t=6 id=261 ev=3 act=290 hp=717 a=0 b=0 c=0 d=0\n"
                     "[rm:zz-hunt-observe] hunt t=7 id=261 ev=5 act=2749 hp=567 a=1 b=0 c=0 d=0\n"
                     "[rm:zz-hunt-observe] hunt t=8 id=261 ev=5 act=2727 hp=567 a=1 b=0 c=0 d=0\n"
                     "[exit] code 0 (closed normally)\n")
        for ending, expected in ((2727,0),(2728,150)):
            path.write_text(original.replace("act=2727", f"act={ending}"))
            result = self.invoke("black-gravios","--hunt-log",path)["trace"]
            self.assertEqual((result["net_gap"],result["unexplained_gap"]), (150,expected))

    def test_lab_needs_offline_copy_and_supported_port(self):
        lab = self.root/"lab"
        self.invoke("demo","--new-lab",lab,rc=2)
        self.invoke("demo","--new-lab",lab,"--offline-copy",rc=2)
        self.invoke("demo","--scale","2",rc=2)
        self.assertFalse(lab.exists())

    def test_new_lab_never_replaces_existing_home(self):
        from rmtool.hunt_assist import prepare
        lab = self.root/"lab"
        prepare(lab,1)
        with self.assertRaises(FileExistsError):
            prepare(lab,3)
        script = "runtime_mods/zz-hunt-observe/main.lua"
        self.assertNotIn("test_scale", (lab/script).read_text())
        prepare(self.root/"boost",3)
        self.assertIn("test_scale", (self.root/"boost"/script).read_text())

    def pair_fixture(self):
        from rmtool import hunt_pair as p
        registry = self.root / "ports/black-gravios"
        registry.mkdir()
        (registry / "port.json").write_text(json.dumps(dict(self.record, module="black-gravios", species=261)))
        self.stage = self.root / "stage"
        self.mod = self.stage / "runtime_mods/black-gravios"
        self.mod.mkdir(parents=True)
        content = dict(quests=[dict(quest_id=12000261, required_species=261)],
                       monsters=[dict(id=261, template=5)])
        (self.mod / "content.json").write_text(json.dumps(content))
        self.donor = self.root / "04_assets/MHGU_romfs/romfs/nativeNX/loc/arc/quest/q0010715.arc"
        self.donor.parent.mkdir(parents=True)
        point = struct.pack("<fIII4f", 1, 1, 0, 1, 0, 10, 20, 30)
        self.donor.write_bytes(p.pack_quest({(p.BOSS+"b_m17em082_00", p.SPAWN): point}))
        ext = bytearray(369)
        ext[:8] = p.GU_HEADER
        struct.pack_into("<I", ext, 12, 12000261)
        ext[20] = 17
        for off in (32, 100):
            struct.pack_into("<H", ext, off, 261)
        qdl = p.GU_HEADER + struct.pack("<I16s", p.SPAWN, p.BLACK.encode())
        qdl += struct.pack("<I16s", p.SPAWN, b"b_m00em000_00") * 4 + bytes(200)
        self.records = {(p.BOSS+p.BLACK, p.SPAWN): point, p.QDL: qdl, p.EXT: ext}
        (self.mod / p.ARC).parent.mkdir(parents=True)
        (self.mod / p.ARC).write_bytes(p.pack_quest(self.records))
        for key, suffix in ((p.EXT, ".ext"), (p.QDL, ".qdl")):
            path = self.mod / "romfs/nativeNX" / (key[0].replace("\\", "/")+suffix)
            path.parent.mkdir(parents=True)
            path.write_bytes(self.records[key])
        check = patch.object(mh4g.universal, "build", return_value=dict(id="black-gravios", problems=[]))
        check.start()
        self.addCleanup(check.stop)

    def test_pair_order_and_read_only_source(self):
        from rmtool import hunt_pair as p
        self.pair_fixture()
        original = {f: f.read_bytes() for f in self.mod.rglob("*") if f.is_file()}
        for order, extra in (([261, 5], []), ([5, 261], ["--normal-first"])):
            lab = self.root / str(order[0])
            args = ["black-gravios", "--new-lab", lab, "--offline-copy", "--pair-stage", self.stage, *extra]
            self.assertEqual(self.invoke(*args)["pair_order"], order)
            copy = lab / "runtime_mods/black-gravios"
            rows = []
            mh4g.archive(copy / p.ARC, 17, members=rows)
            self.assertEqual(rows[0][:2], (p.BOSS+p.NORMAL, p.SPAWN))
            self.assertEqual(rows[-1][:2], p.EXT)
            ext, qdl = rows[-1][2], rows[-2][2]
            self.assertEqual([struct.unpack_from("<H", ext, i)[0] for i in (32,100,113)], [261]+order)
            self.assertEqual(ext[178], 5)
            self.assertEqual([qdl[i:i+16].rstrip(b"\0").decode() for i in (12,32)],
                             [f"b_m17em005_0{species >> 8}" for species in order])
            for name, kind, value in rows[-2:]:
                rel = name.replace("\\", "/")+(".ext" if kind == p.EXT[1] else ".qdl")
                self.assertEqual((copy / "romfs/nativeNX" / rel).read_bytes(), value)
            script = (lab / "runtime_mods/zz-hunt-observe/main.lua").read_text()
            self.assertIn("local paired = true", script)
            self.assertIn('"id":5,"slots":[],"hooks":[1,51]', script)
            self.assertNotIn("test_scale", script)
            self.invoke(*args, rc=2)
            (lab / "control.txt").touch()
            result = self.invoke("black-gravios", "--assist", lab, "--offline-copy", "--attack", rc=2)
            self.assertIn("observation only", str(result["problems"]))
        self.assertEqual(original, {f: f.read_bytes() for f in self.mod.rglob("*") if f.is_file()})

    def test_pair_rejects_wrong_layout_and_unsafe_destinations(self):
        from rmtool import hunt_pair as p
        self.pair_fixture()
        lab = self.root / "pair"
        args = ["black-gravios", "--new-lab", lab, "--offline-copy"]
        pair = ["--pair-stage", self.stage]
        self.invoke(*args, "--normal-first", rc=2)
        self.invoke(*args, *pair, "--scale", 2, rc=2)
        self.invoke("black-gravios", "--new-lab", self.stage/"nested", "--offline-copy", *pair, rc=2)
        self.assertFalse((self.stage/"nested").exists())
        for rows in (dict(reversed(list(self.records.items()))),
                     self.records | {p.EXT: bytes(369)},
                     self.records | {p.QDL: bytes(308)}):
            (self.mod / p.ARC).write_bytes(p.pack_quest(rows))
            self.invoke(*args, *pair, rc=2)
            self.assertFalse(lab.exists())
        (self.mod / p.ARC).write_bytes(p.pack_quest(self.records))
        self.donor.write_bytes(p.pack_quest({(p.BOSS+"b_m17em082_00", p.SPAWN): bytes(32)}))
        self.invoke(*args, *pair, rc=2)
        self.assertFalse(lab.exists())

    def test_hunter_guards(self):
        from rmtool.hunt_assist import protection
        player = bytearray(0x2780)
        with self.assertRaises(ValueError):
            protection(0,player)
        struct.pack_into("<3H",player,0x13d4,1,55,100)
        struct.pack_into("<2I",player,0x2774,70,100)
        self.assertEqual(protection(0,player),["poke 2b40 41f00000","poke 13d4 640001","poke 2774 64"])

    def test_lab_rejects_normal_home(self):
        from rmtool.hunt_assist import Lab
        with self.assertRaises(FileNotFoundError):
            Lab(self.root)

    def test_signal_beats_game_footer(self):
        path = self.trace("[exit] code 0 (closed normally)\n")
        path.with_suffix(".status").write_text("42 start\nTERM now\n143 now\n")
        trace = self.invoke("demo","--hunt-log",path,rc=1)["trace"]
        self.assertTrue(trace["game_closed"] and trace["sigterm_seen"])
        self.assertFalse(trace["normal_exit"])

    def test_index_recorded_burst(self):
        from rmtool.hunt_film import index_burst
        log = self.root/"shots.log"
        lines = []
        for i in range(3):
            (self.root/f"take_{i}.png").write_bytes(b"\x89PNG\r\n\x1a\n"+bytes(8)+struct.pack(">II",320,180))
            lines.append(f"[vk] saved shots/take_{i}.png (320x180)\n")
        lines.insert(1,"[rm:black-gravios] beam frame=140 attack=26\n[rm:black-gravios] vent PCM submitted\n")
        log.write_text("".join(lines))
        result = index_burst(log,self.root,"take",3)
        self.assertEqual(result["cues"],[dict(frame=1,cue="vent")])
        with self.assertRaises(ValueError):
            index_burst(log,self.root,"take",4)
        log.write_text("".join(lines).replace("vent PCM submitted","vent PCM declined"))
        with self.assertRaises(ValueError):
            index_burst(log,self.root,"take",3)

    def test_burst_rejects_unsafe_names_and_wrong_mode(self):
        from rmtool.hunt_film import index_burst
        with self.assertRaises(ValueError):
            index_burst(self.root/"x",self.root,"../one",1)
        self.invoke("demo","--burst",self.root,"take","10",rc=2)

    def test_timeline_header_offsets(self):
        lmt = struct.pack("<4sHH5I",b"LMT\0",67,2,0,16,0,0,433)
        psl = struct.pack("<4sHH3I",b"PSL\0",2,2,0,16,433)
        self.assertEqual(mh4g.durations(lmt),{1:433})
        self.assertEqual(mh4g.durations(lmt),mh4g.durations(psl))
        with self.assertRaises(ValueError):
            mh4g.durations(lmt[:-1])

    def test_forced_motion_with_smoke(self):
        log = self.trace("[rm:zz-motion-lab] lab motion 103 -> 792 (3/24)\n"
                         "[rm:demo] smoke216 PCM submitted\n[exit] code 0 (closed normally)\n")
        pose = self.root/"samples.pose"
        pose.write_text("".join(f"(1, 19) 792 {n} (0, 0, 0)\n" for n in (0,1,1,2)))
        report = self.invoke("demo","--hunt-log",log,"--motion-trace",pose,"792","2")
        self.assertTrue(report["trace"]["forced_action"])
        self.assertEqual(report["trace"]["pcm_by_name"],{"smoke216":1})
        self.assertEqual(report["motion"]["distinct"],3)
        for mid,last in ((791,2),(792,3)):
            self.invoke("demo","--hunt-log",log,"--motion-trace",pose,mid,last,rc=2)
        pose.write_text(pose.read_text()*2)
        self.invoke("demo","--hunt-log",log,"--motion-trace",pose,"792","2",rc=2)

    def test_private_pel_preserves_gravios_beam(self):
        rows = {r"effect\pel\em\em005_00c": {"PEL"}}
        problems = []
        mh4g.check_beam_tables("black-gravios", {17:"private"}, rows, problems)
        self.assertEqual(len(problems), 1)
        self.assertIn("em005_00u", problems[0])
        rows[r"effect\pel\em\em005_00u"] = {"PEL"}
        mh4g.check_beam_tables("black-gravios", {17:"private"}, rows, problems)
        self.assertEqual(len(problems), 1)

    def test_index_motion_handoff(self):
        log = self.trace(
            "[setmo] 5 act 0302bb0a layer 0 motion 318 flags 0 blend 6.00 start 0.000 | frame 73.000 len 120.000 res 0\n"
            "[setmo] 6 act 0302bb0a layer 1 motion ffff flags 0 blend 6.00 start 0.000 | frame 0.000 len 0.000 res 0\n"
            "[mot] 6 act 0302bb0a pos 1 2 | +4fc 0.000>1.000\n"
            "[mot] 7 act 0302bb0a pos 1 2 | +4fc 123.000>124.000\n"
            "[setmo] 8 act bb0aa10a layer 0 motion 319 flags 0 blend 6.00 start 0.000 | frame 124.000 len 124.000 res 0\n"
            "[exit] code 0 (closed normally)\n")
        first, second = self.invoke("demo","--hunt-log",log,"--motion-index")["motion_index"]
        self.assertEqual((first["action"], first["motion"]), ("10/187","3/24"))
        self.assertEqual((first["exit_frame"], first["end"], first["last"]),(124,124,124))
        self.assertNotIn("end",second)
        self.invoke("demo","--hunt-log",self.trace("[exit] code 0 (closed normally)\n"),"--motion-index",rc=2)

    def test_handoff_ends_before_next_layer_zero(self):
        log = self.trace(
            "[setmo] 1 act 0302a10a layer 0 motion 318 flags 0 start 0.000 | frame 0.000 len 8.000 res 0\n"
            "[mot] 2 act 0302a10a pos 1 2 | +4fc 0.000>1.000\n"
            "[mot] 3 act 0302a10a pos 1 2 | +4fc 123.000>124.000\n"
            "[setmo] 4 act a10a0302 layer 0 motion 5 flags 0 start 0.000 | frame 124.000 len 124.000 res 0\n"
            "[exit] code 0 (closed normally)\n")
        args = ("demo","--hunt-log",log,"--expect-handoff","10/161","3/24","124")
        self.assertEqual(self.invoke(*args)["handoff"]["next_action"],"2/3")
        log.write_text(log.read_text().replace("frame 124.000","frame 110.000"))
        self.invoke(*args,rc=2)


class GraviosSourceTests(unittest.TestCase):
    def test_only_direct_commands(self):
        from rmtool.gravios import motions
        words = {0: 0, 4: 24, 8: 3, 12: 0x318, 16: 0, 20: 28, 24: 0x307, 28: 0x318}
        self.assertEqual(motions(words.get, 0, 24, 24, 32), {0: "3/7", 16: "3/24"})
        for ptr in (20, 25, 32):
            words[4] = ptr
            with self.assertRaises(ValueError):
                motions(words.get, 0, 24, 24, 32)

    def test_unknown_revision(self):
        from rmtool.gravios import audit
        self.assertEqual(audit(b"other"), {"status": "unknown executable"})

    def test_model_dependency(self):
        from rmtool.gravios import model_layers
        blob = bytearray(640)
        blob[:4] = b"EFL\0"
        struct.pack_into("<H", blob, 16, 1)
        struct.pack_into("<II", blob, 48, 16 << 8, (208 << 8) | 5)
        struct.pack_into("<I", blob, 64, 4)
        blob[336:340] = b"mesh"
        struct.pack_into("<I", blob, 512, 0x6064)
        self.assertEqual(model_layers(blob), [dict(emitter=0, mask=4, model="mesh", group=6)])
        with self.assertRaises(ValueError):
            model_layers(blob[:515])
        blob[52] = 0
        self.assertEqual(model_layers(blob), [])

    def test_shared_emitter_mask(self):
        from rmtool.gravios import select_emitters
        data = bytearray(128)
        data[:8] = bytes.fromhex("45464c0006031220")
        struct.pack_into("<HH", data, 16, 2, 1)
        struct.pack_into("<II", data, 48, 40 << 8, 5)
        struct.pack_into("<II", data, 64, 40 << 8, 6)
        struct.pack_into("<I", data, 80, 48)
        struct.pack_into("<I", data, 88, 0xffffffff)
        filtered = select_emitters(data, [1])
        self.assertEqual(filtered[48:68], data[64:84])
        self.assertEqual(filtered[88:], data[88:])
        self.assertEqual(filtered[16], 1)
        for indices in ([], [2], [-1], [0, 0]):
            with self.assertRaises(ValueError):
                select_emitters(data, indices)

    def test_private_beam_has_both_material_and_mesh(self):
        from rmtool.gravios import check_body
        mesh = r"effect\base\em005_01_804"
        members = {mesh: ["MOD", "MRL"], r"effect\base\em005_01_805_NOMIP": ["TEX"]}
        rows = [dict(emitter=i, model=mesh, mask=1, group=0) for i in (4, 9)]
        problems = []
        self.assertEqual(check_body(rows, members, problems), rows)
        self.assertFalse(problems)
        members[mesh].pop()
        rows[0]["mask"] = 0
        check_body(rows, members, problems)
        self.assertEqual(len(problems), 2)
