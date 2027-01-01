"""Build the offline Tower Summit two-Gravios quest from a read-only stage."""
import json
from pathlib import Path
import struct
import zlib

from . import universal
from .mh4g import archive


EXT = (r"loc\quest\questData\questData_12000261", 0x1bbfd18e)
QDL = (r"loc\quest\questLink\questLink_12000261", 0x00e0bb1c)
ARC = Path("romfs/nativeNX/loc/arc/quest/q12000261.arc")
SPAWN = 0x2553701d
BOSS = "quest\\boss\\setEmMain\\"
BLACK, NORMAL = "b_m17em005_01", "b_m17em005_00"
GU_HEADER = struct.pack("<fI", 203.0, 1)


def pack_quest(rows):
    if 12 + 80 * len(rows) > 32768:
        raise ValueError("unexpected Tower quest table size")
    out = bytearray(32768)
    struct.pack_into("<4sHHI", out, 0, b"ARC\0", 17, len(rows), 0)
    for i, ((name, kind), data) in enumerate(rows.items()):
        if len(name) > 63:
            raise ValueError("invalid quest member name")
        blob = zlib.compress(data, 4)
        struct.pack_into("<64s4I", out, 12+80*i, name.encode("ascii"), kind,
                         len(blob), len(data) | 0x40000000, len(out))
        out += blob
    return out


def spawn(point):
    if not point or len(point) != 32 or struct.unpack_from("<fIII", point) != (1., 1, 0, 1):
        raise ValueError("missing or invalid Tower spawn point")
    return point


def quest_patch(mod, donor, normal_first):
    rows = []
    archive(mod / ARC, 17, members=rows)
    keys = {(name.casefold(), kind) for name, kind, _ in rows}
    if (len(keys) != len(rows) or rows[-1][:2] != EXT or ((BOSS + NORMAL).casefold(), SPAWN) in keys
            or any(sum(k == kind for _, k, _ in rows) != 1 for kind in (EXT[1], QDL[1]))):
        raise ValueError("expected a single Tower QDL and a final EXT without duplicate members")
    files = {(n, k): data for n, k, data in rows}
    if QDL not in files:
        raise ValueError("missing questLink_12000261 QDL")
    spawn(files.get((BOSS + BLACK, SPAWN)))
    ext, qdl = bytearray(files[EXT]), bytearray(files[QDL])
    if (len(ext) != 369 or ext[:8] != GU_HEADER or struct.unpack_from("<I", ext, 12)[0] != 12000261
            or ext[20] != 17 or any(struct.unpack_from("<H", ext, i)[0] != 261 for i in (32, 100))
            or any(ext[113:165]) or ext[178]):
        raise ValueError("expected a single Black Gravios in the Tower EXT")
    slots = [struct.pack("<I16s", SPAWN, name.encode()) for name in (BLACK, "b_m00em000_00")]
    if len(qdl) != 308 or qdl[:108] != GU_HEADER + slots[0] + slots[1]*4:
        raise ValueError("unexpected Tower QDL spawn slots")
    loose = {Path("romfs/nativeNX") / (key[0].replace("\\", "/") + suffix): data
             for key, suffix, data in ((EXT, ".ext", ext), (QDL, ".qdl", qdl))}
    if any((mod / path).read_bytes() != data for path, data in loose.items()):
        raise ValueError("loose Tower EXT or QDL differs from the staged ARC")

    point = {(BOSS + "b_m17em082_00", SPAWN): None}
    archive(donor, 17, payloads=point)
    normal = spawn(next(iter(point.values())))
    # Only swap spawn order. The quest target at EXT +32 must stay 261.
    ext[113:126] = ext[100:113]
    struct.pack_into("<H", ext, 113, 5)
    ext[178] = 5
    qdl[32:48] = NORMAL.encode().ljust(16, b"\0")
    if normal_first:
        ext[100:113], ext[113:126] = ext[113:126], ext[100:113]
        qdl[12:28], qdl[32:48] = qdl[32:48], qdl[12:28]
    files[EXT], files[QDL] = ext, qdl
    # Appending a spawn after the EXT causes Quickhunt to load quest 1.
    loose[ARC] = pack_quest({(BOSS + NORMAL, SPAWN): normal, **files})
    return loose


def pair_inputs(lab, stage, root, normal_first):
    assets = root / "04_assets"
    if any(lab.resolve().is_relative_to(path.resolve()) for path in (stage, assets)):
        raise ValueError("choose a new lab outside the stage and 04_assets")
    check = universal.build(stage, ["runtime_mods/black-gravios/romfs/nativeNX/arc/enemy/em005_01.arc"])
    if check.get("id") != "black-gravios" or check["problems"]:
        raise ValueError(f"expected a Black Gravios stage: {check['problems']}")
    mod = stage / "runtime_mods/black-gravios"
    content = json.loads((mod / "content.json").read_text(encoding="utf-8-sig"))
    quests = [q for q in content["quests"] if q["quest_id"] == 12000261]
    if (len(quests) != 1 or quests[0]["required_species"] != 261
            or [m["template"] for m in content["monsters"] if m["id"] == 261] != [5]):
        raise ValueError("invalid Black Gravios registration or Tower target")
    donor = assets / "MHGU_romfs/romfs/nativeNX/loc/arc/quest/q0010715.arc"
    return mod, quest_patch(mod, donor, normal_first)
