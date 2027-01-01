"""Offline Quickhunt lab for the MHGU 1.4.0 Tower Summit trial."""
import math
import os
from pathlib import Path
import shutil
import struct
import time
import json

MARKER = ".hunt-assist.json"


def prepare(root, scale, *, stage=None, source_root=None, normal_first=False):
    """Only create a fresh disposable home. Never touch an installed mod."""
    if scale not in (1, 2, 3):
        raise ValueError("unsupported damage scale")
    src = Path(__file__).resolve().parents[1] / "examples/zz-hunt-observe"
    if not src.is_dir():
        import sys
        src = Path(sys.prefix) / "share/rmtool/zz-hunt-observe"
    script = (src / "main.lua").read_text(encoding="utf8")
    settings = dict(quest=12000261, scale=scale)
    if stage is not None:
        from .hunt_pair import pair_inputs
        if scale != 1 or source_root is None or script.count("local paired = false") != 1:
            raise ValueError("paired lab needs --root, the paired observer and unscaled damage")
        mod, replacements = pair_inputs(root, stage, source_root, normal_first)
        script = script.replace("local paired = false", "local paired = true")
        settings["pair_order"] = [5, 261] if normal_first else [261, 5]
    if scale != 1:
        token = " if e.event == 5 then"
        if script.count(token) != 1 or script.count("51,53,55") != 1:
            raise ValueError("observer layout changed")
        script = script.replace("51,53,55", "51,52,53,55").replace(token, f"""
 if e.event==52 and e.args[3]~=2 and e.args[4]==0 and e.hp>2500 and e.args[2]>0 then
  local dmg=math.min(e.args[2]*{scale},500)
  if dmg>e.args[2] then
   rm.log("info","test_scale raw="..e.args[2].." request="..dmg)
   return dmg
  end
 end
""" + token)
    root.mkdir()
    try:
        mods = root / "runtime_mods"
        observer = mods / src.name
        observer.mkdir(parents=True)
        (observer / "main.lua").write_text(script, encoding="utf8")
        (observer / "mod.ini").write_bytes((src / "mod.ini").read_bytes())
        if stage is not None:
            from .universal import files_in
            for name, source in files_in(mod):
                target = mods / mod.name / name
                target.parent.mkdir(parents=True, exist_ok=True)
                if Path(name) in replacements:
                    target.write_bytes(replacements[Path(name)])
                else:
                    shutil.copyfile(source, target)
        (mods / "enabled.txt").write_text("black-gravios\nzz-hunt-observe\n", encoding="ascii")
        (root / MARKER).write_text(json.dumps(settings), encoding="ascii")
    except BaseException:
        shutil.rmtree(root)
        raise
    return settings


def read(data, offset=0, fmt="I"):
    return struct.unpack_from("<"+fmt, data, offset)[0]


class Lab:
    def __init__(self, root):
        self.root = root
        self.control = root / "control.txt"
        settings = json.loads((root / MARKER).read_text())
        if "pair_order" in settings:
            raise ValueError("paired labs support observation only")
        if (settings.get("quest") != 12000261 or root.is_symlink() or
                not self.control.is_file() or self.control.is_symlink()):
            raise ValueError("expected an isolated running Black Gravios lab")
        self.sequence = 0

    def send(self, cmds):
        with self.control.open("a", encoding="ascii") as stream:
            stream.write("\n".join(cmds)+"\n")

    def get(self, *pairs):
        self.sequence += 1
        names = [f"sample{os.getpid()}_{self.sequence}_{i}" for i in range(len(pairs))]
        if not all(0x1000000 < addr < 0x70000000-size and 0 < size < 100000 for addr, size in pairs):
            raise ValueError("invalid snapshot address")
        paths = [self.root / name for name in names]
        if any(p.exists() or p.is_symlink() for p in paths):
            raise ValueError("snapshot file already exists")
        self.send([f"memsave {addr:x} {size:x} {name}" for name, (addr, size) in zip(names, pairs)])
        for _ in range(300):
            if all(p.exists() and p.stat().st_size == size for p, (_, size) in zip(paths, pairs)):
                result = [p.read_bytes() for p in paths]
                for p in paths:
                    p.unlink()
                return result
            time.sleep(.005)
        raise ValueError("Relink snapshot timed out")

    def attach(self):
        owner, manager, self.quest = map(read, self.get((0x1a85b58,4), (0x1a51fe0,4), (0x1a8ad90,4)))
        self.owner = owner
        player, actors, q = self.get((owner+28,4), (manager+28,40), (self.quest,240))
        self.player = read(player)
        if read(q,224) != 12000261 or q[80] != 2:
            raise ValueError("not in active Tower trial")
        self.enemy, = [a for a in struct.unpack("<10I",actors) if a and
                       read(self.get((a+0xb5f0,4))[0]) == 261]
        mob = self.get((self.enemy,0x7600))[0]
        self.info = read(mob,0x1428)
        self.table, self.mapping = struct.unpack_from("<2I",mob,0x494)
        base, rank = self.get((read(mob,30188)+240,4), (read(q,164)+15,1))
        return dict(base=read(base), rank=rank[0])

    def run(self, args):
        params = self.attach()
        start = time.monotonic()
        key = start
        i = 0
        with (self.root/"assist.jsonl").open("a", encoding="ascii") as log:
            log.write(json.dumps(dict(params, protect=args.protect, aim=args.aim,
                                      attack=args.attack, stop_hp=args.stop_hp))+"\n")
        while time.monotonic()-start < args.seconds and not (self.root/"stop").exists():
            pl = self.player
            p,e,d,q,m,mp,current = self.get((pl,0x2780), (self.enemy,0xb600), (self.info,1056),
                                           (self.quest,240), (self.table,6400), (self.mapping,170),
                                           (self.owner+28,4))
            if q[80] != 2 or read(d,880) <= args.stop_hp:
                break
            if (read(q,224) != 12000261 or read(current) != pl or read(e,0x1428) != self.info
                    or read(e,0xb5f0) != 261 or p[0x1054]!=1 or not 8300<=read(d,884)<=9600):
                raise ValueError("actor or quest changed")
            cmds = protection(pl,p) if args.protect else []
            if args.aim and read(p,0x2506,"H") != 64:
                cmds.extend(position(pl,p,e,m,mp,args.aim,i))
            if args.attack and time.monotonic() >= key:
                cmds.extend(["R 12","X 6 2"] if args.aim=="chest" and i%20==0 else ["X 6"])
                i += 1
                key = time.monotonic()+.18
            if cmds:
                self.send(cmds)
            time.sleep(.05)
        return params


def protection(pl,p):
    mode,life,top = struct.unpack_from("<3H",p,0x13d4)
    if mode & 255 != 1 or not 0 < life <= top <= 150:
        raise ValueError("unexpected hunter state")
    cmds = [f"poke {pl+0x2b40:x} 41f00000"]
    if life < top:
        cmds.append(f"poke {pl+0x13d4:x} {top<<16|mode:x}")
    sharp,cap = struct.unpack_from("<2I",p,0x2774)
    if sharp+20 < cap < 100000:
        cmds.append(f"poke {pl+0x2774:x} {cap:x}")
    return cmds


def position(pl,p,e,m,mp,aim,i):
    x,y,z = struct.unpack_from("<3f",e,64)
    joint = {"tail":143 if i%7<4 else 142, "head":4, "chest":0}[aim]
    a,b,c = struct.unpack_from("<3f",m,mp[joint]*160+64) if joint else (x,y+100,z)
    if not (abs(a)<3900 and abs(c)<3900 and -510<y<-105 and math.isfinite(b)):
        return []
    angle = (read(e,84,"H")+(0 if joint>100 else 32768 if joint else 31800))%65536
    theta = angle*math.pi/32768
    reach = 130 if joint else (260 if i%7<5 else 170)
    xyz = (a-reach*math.sin(theta), y+(max(2,min(640,b-y-105)) if joint else 2), c-reach*math.cos(theta))
    return [f"poke {pl+64+4*k:x} {struct.pack('>f',v).hex()}" for k,v in enumerate(xyz)] + [
        f"poke {pl+h:x} {read(p,h)&0xffff0000|angle:x}" for h in (0xfec,0x14a0)]
