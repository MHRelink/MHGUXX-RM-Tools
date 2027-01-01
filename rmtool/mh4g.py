"""Plan a JP MH4G port and verify the generated Relink resource bindings."""
from __future__ import annotations

import ast
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import struct
import zlib

from .ports import discover_ports, PortsError
from . import universal


def parser(sub):
    p = sub.add_parser("mh4g", help="inspect MH4G inputs, compare DE allocations or build a registered port")
    p.add_argument("module", nargs="?", help="Monster-Ports ID, omit to list registered recipes")
    p.add_argument("--root", type=Path, default=os.getenv("MH_PORT_ROOT"), help="parent of 04_assets")
    p.add_argument("--de", type=Path, default=os.getenv("MHGU_DE_ALLOCATIONS"), help="optional local Definitive Edition allocations.toml")
    p.add_argument("--source", help="confirmed 4G ARC stem, e.g. em041 (required for a DE-only candidate)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--stage", type=Path, help="inspect an existing data-root stage")
    mode.add_argument("--build-to", type=Path, help="run trusted build_port.py into a NEW data-root stage")
    mode.add_argument("--hunt-log", type=Path, help="inspect one isolated Quickhunt event log")
    mode.add_argument("--new-lab", type=Path, help="create a NEW offline observer data root")
    p.add_argument("--pair-stage", type=Path, help="copy a Black Gravios stage into a two-monster --new-lab")
    p.add_argument("--normal-first", action="store_true", help="put ordinary Gravios in the first --pair-stage spawn slot")
    mode.add_argument("--assist", type=Path, help="control a running disposable Quickhunt lab")
    p.add_argument("--offline-copy", action="store_true", help="confirm a disposable offline save copy")
    p.add_argument("--scale", type=int, choices=(1,2,3), help="test damage multiplier for --new-lab only")
    p.add_argument("--protect", action="store_true", help="restore HP, refresh invulnerability and sharpness")
    p.add_argument("--attack", action="store_true", help="repeat weapon inputs")
    p.add_argument("--aim", choices=("head","chest","tail"))
    p.add_argument("--seconds", type=int, help="assist time limit (default 60)")
    p.add_argument("--stop-hp", type=int, help="stop inputs at this monster HP")
    p.add_argument("--expect-handoff", nargs=3, metavar=("ACTION","MOTION","END"), help="check one non-looping layer 0 clip and its exit")
    p.add_argument("--motion-index", action="store_true", help="list layer 0 clips from a single-monster MHGU_MOTRACE log")
    p.add_argument("--motion-trace", nargs=3, metavar=("POSE","ID","LAST"),
                   help="check one forced motion against sampled ID and final frame")
    p.add_argument("--expect-shell", action="append", choices=("261/1","261/2","5/1","5/2"),
                   help="require a black-gravios --hunt-log species/parameter binding (repeatable)")
    p.add_argument("--check-xianjue", action="store_true", help="require a complete portable body FX sequence in --hunt-log")
    p.add_argument("--burst", nargs=3, metavar=("SHOTS","PREFIX","COUNT"),
                   help="verify a screenshot sequence and index Black Gravios sound cues")
    p.add_argument("--expected-hp", type=int, help="expected MODEL_READY HP for this specific hunt")
    p.add_argument("--sdk", type=Path, help="Relink runtime directory containing mod_native.h")
    p.add_argument("--cc", default=os.getenv("MHGU_WINDOWS_CC", "x86_64-w64-mingw32-gcc"))
    p.add_argument("--ndk", type=Path, default=os.getenv("ANDROID_NDK_HOME"))
    p.add_argument("--survey", action="store_true", help="probe DE source hints without building")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run)
    return p


def archive(path, version, timelines=None, effects=None, payloads=None, members=None):
    """Index paths and four-byte signatures, including same-name members of different types."""
    size = path.stat().st_size
    remaining = 32 * 1024 * 1024  # Bound full extraction of small quest archives.
    rows = defaultdict(list)
    with path.open("rb") as f:
        magic, actual, count, _ = struct.unpack("<4sHHI", f.read(12))
        end = 12 + count * 80
        if (magic, actual) != (b"ARC\0", version) or not count or end > size:
            raise ValueError(f"{path.name}: expected ARC v{version}")
        for raw, kind, length, flags, offset in struct.iter_unpack("<64s4I", f.read(count * 80)):
            name = raw.partition(b"\0")[0].decode("ascii")
            if not name or offset < end or length == 0 or offset + length > size:
                raise ValueError(f"{path.name}: invalid entry {name}")
            f.seek(offset)
            data = f.read(min(length, 8192))
            try:
                tag = zlib.decompressobj().decompress(data, 4)
            except zlib.error:
                if length != flags & 0x1fffffff:
                    raise ValueError(f"{path.name}: cannot read {name}") from None
                tag = data[:4]
            capture = effects is not None and name in effects and tag == b"EFL\0"
            selected = payloads is not None and (name, kind) in payloads
            timeline = timelines is not None and tag in (b"LMT\0", b"PSL\0")
            if members is not None or capture or selected or timeline:
                limit = flags & 0x1fffffff
                if not 8 <= limit <= remaining or length > 32*1024*1024:
                    raise ValueError(f"{name}: member size out of range")
                f.seek(offset)
                raw = f.read(length)
                try:
                    full = raw if raw.startswith(tag) else zlib.decompressobj().decompress(raw,limit+1)
                except zlib.error as exc:
                    raise ValueError(f"{name}: invalid compressed member") from exc
                if len(full)!=limit:
                    raise ValueError(f"{name}: truncated member")
                if members is not None:
                    members.append((name, kind, full))
                    remaining -= limit
                if selected:
                    if payloads[name, kind] is not None:
                        raise ValueError(f"duplicate ARC member {name} kind={kind:#x}")
                    payloads[name, kind] = full
                elif capture:
                    from .gravios import model_layers
                    effects[name] = model_layers(full)
                elif timeline:
                    timelines[name,tag[:3].decode()] = durations(full)
            rows[name].append(tag.rstrip(b"\0").decode("ascii", "replace"))
    return rows


def durations(data):
    magic, version, count = struct.unpack_from("<4sHH",data)
    if (magic,version) not in ((b"LMT\0",67),(b"PSL\0",2)):
        return {}
    delta = 8 if magic==b"LMT\0" else 0
    indexed = {}
    for i,(ptr,) in enumerate(struct.iter_unpack("<I",data[8:8+4*count])):
        if ptr:
            if ptr < 8+4*count or ptr+delta+4>len(data):
                raise ValueError(f"invalid timeline pointer at {i}")
            indexed[i] = struct.unpack_from("<I",data,ptr+delta)[0]
    if len(data)<8+4*count:
        raise ValueError("truncated timeline table")
    return indexed


def hunt(folder, species):
    # Only read the literal HUNTS table. Planning never imports a recipe.
    tree = ast.parse((folder / "hunt_data.py").read_text(encoding="utf-8-sig"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "HUNTS"
                                                for t in node.targets):
            quest, source, _ = ast.literal_eval(node.value)[species]
            return quest, f"em{source:03d}"
    raise ValueError("missing literal HUNTS table")


def references(path):
    if path is None:
        return {}
    try:
        import tomllib
    except ImportError:
        raise ValueError("--de requires Python 3.11+") from None
    text = path.read_text(encoding="utf-8-sig")
    rows = tomllib.loads(text)["monster"]
    # Only surface explicit comments as leads, never as confirmed recipe inputs.
    hints = dict(re.findall(r'(?m)^name\s*=\s*"([a-z0-9_]+)"[ \t]*#[^\n]*?\b4U (em[0-9]{3})\b', text))
    return {r["name"].replace("_", "-"): dict(r, hint=hints.get(r["name"])) for r in rows}


def stem(species):
    return f"em{species & 255:03d}_{species >> 8:02d}"


def source_scan(assets, source, quest, report):
    if not re.fullmatch(r"em[0-9]{3}", source or ""):
        raise ValueError("supply a verified --source emNNN, never infer it from the GU species")
    data = assets / "MH4G romfs/000400000011D700/data"
    problems = report["problems"]
    code = assets / "MH4G exefs/exefs_up/code.bin"
    if not code.is_file() or code.stat().st_size != 16134144:
        problems.append("expected MH4G JP 1.2 exefs_up/code.bin (16134144 bytes)")
    timelines = {} if source == "em041" else None
    effects = {r"effect\efl\em\em040\em040_202": None} if source == "em041" else None
    entries = archive(data / (source + ".arc"), 19, timelines, effects)
    if effects:
        report["source_projectile_models"] = effects
    if timelines is not None:
        reactions = timelines.get((r"enemy\em040\mot\em040_3", "LMT"), {})
        report["source_clip_frames"] = {f"3/{i}": reactions.get(i)
                                        for i in (3, 5, 7, 23, 24, 25, 114)}
    tags = Counter(t for types in entries.values() for t in types)
    report["source"] = source
    report["members"] = {k: tags[k] for k in ("MOD", "MRL", "LMT", "TEX", "EMC", "EFL", "MADP")}
    for tag in ("MOD", "LMT", "EMC"):
        if not tags[tag]:
            problems.append(f"{source}: missing {tag}, review shared source assets")
    table = archive(data / "em_data.arc", 19)
    path = rf"enemy\{source}\data\{source}"
    for kind in ("emd", "etd"):
        if kind not in table.get(path, ()):
            problems.append(f"{source}: missing {kind} in em_data.arc")
    if quest is not None:
        report["source_quest"] = quest
        if rf"quest\m{quest}" not in archive(data / "quest01.arc", 19):
            problems.append(f"missing 4G quest m{quest}")
        if r"lyt\common\texture\cmn_micon_BM_MQ_NOMIP" not in archive(data / "core_common.arc", 19):
            problems.append("missing 4G icon atlas")


def check_beam_tables(module, bindings, entries, problems):
    # Private actor bindings do not replace the template's projectile lookups.
    if module == "black-gravios" and (16 in bindings or 17 in bindings):
        for suffix in ("c", "u"):
            stock = "effect\\pel\\em\\em005_00" + suffix
            if "PEL" not in entries.get(stock, ()):
                problems.append(f"missing Gravios template PEL for beam playback: {stock}")


def verify(stage, port, report):
    check = universal.build(stage, [])
    report["problems"].extend(check["problems"])
    report["warnings"].extend(check["warnings"])
    if check.get("id") != port["module"]:
        raise ValueError("stage module differs from registry")
    mod = stage / "runtime_mods" / port["module"]
    nx = mod / "romfs/nativeNX"
    content = json.loads((mod / "content.json").read_text(encoding="utf-8-sig"))
    matches = [m for m in content["monsters"] if m["id"] == port["species"]]
    if len(matches) != 1:
        raise ValueError("expected one content.json monster matching registered species")
    monster = matches[0]
    report["template"] = monster["template"]
    timelines = {}
    payloads = None
    if port["module"] == "black-gravios":
        from .gravios import beam_members, check_projectiles
        payloads = beam_members()
    entries = archive(nx / "arc/enemy" / (stem(port["species"]) + ".arc"), 17, timelines,
                      payloads=payloads)
    problems = report["problems"]
    # A path can have both MOD and MRL records. Resolve the expected type too.
    types = {0: "MOD", 1: "MOD", 3: "XFS", 16: "PEL", 17: "PEL", 26: "HDE", 28: "HTS", 30: "BDD",
             31: "BDD", 32: "DTB", 33: "DTT", 34: "DTP", 37: "EMC"}
    types.update({i: "LMT" for i in range(4, 9)})
    types.update({i: "PSL" for i in range(18, 23)})
    slots = set()
    for row in monster["resources"]:
        slot, path = row["slot"], row["path"]
        if type(slot) is not int:
            raise ValueError("resource slot must be an integer")
        if not 0 <= slot <= 50 or slot in slots:
            problems.append(f"invalid or repeated resource slot {slot}")
        slots.add(slot)
        if path not in entries:
            problems.append(f"slot {slot} missing from target ARC: {path}")
        elif slot in types and types[slot] not in entries[path]:
            problems.append(f"slot {slot}: expected {types[slot]} at {path}")
    bindings = {r["slot"]:r["path"] for r in monster["resources"]}
    check_beam_tables(port["module"], bindings, entries, problems)
    if payloads is not None:
        check_projectiles(payloads, entries, bindings, check.get("version"), report)
    compared = 0
    for bank in range(5):
        motion = timelines.get((bindings.get(4+bank),"LMT"),{})
        effects = timelines.get((bindings.get(18+bank),"PSL"),{})
        for clip in sorted(motion.keys() & effects.keys()):
            compared += 1
            if motion[clip] != effects[clip]:
                problems.append(f"clip {bank}/{clip}: LMT {motion[clip]} vs PSL {effects[clip]} frames")
    report["paired_timelines"] = compared
    ranks = [row["rank"] for row in content.get("rewards", []) if row["species"] == port["species"]]
    if sorted(ranks) != sorted(port.get("ranks", [])):
        problems.append("capture and break reward ranks differ from registry")
    report["reward_ranks"] = sorted(ranks)
    report["slots"] = len(slots)
    if not slots:
        problems.append("no resource bindings")
    icon = monster["icon_texture"]
    icon_path = icon["path"].replace("\\", "/")
    if (icon_path != port["icon"]["path"] or icon["code"] != port["icon"]["code"]
            or not (nx / (icon_path + ".tex")).is_file()):
        problems.append("icon registration or texture mismatch")
    for q in port["quests"]:
        qid = q["id"]
        matches = [r for r in content["quests"] if r["quest_id"] == qid]
        if (len(matches) != 1 or matches[0].get("required_species") != port["species"]
                or matches[0].get("star") != q["stars"]):
            problems.append(f"quest {qid}: check registration, species and rank")
        if len(matches) == 1 and port["icon"]["code"] not in matches[0].get("icons", []):
            problems.append(f"quest {qid}: registered monster icon missing")
        quest_entries = archive(nx / f"loc/arc/quest/q{qid}.arc", 17)
        if "rem" in q:
            # Tower hunts store the reserved five-digit number after the bank digit.
            for bank in (7, 8, 9):
                key = fr"quest\rem\rem_{bank}{q['rem']:05d}"
                if key not in quest_entries:
                    problems.append(f"quest {qid}: missing reserved reward table {key}")
        ext = (nx / f"loc/quest/questData/questData_{qid}.ext").read_bytes()
        if (len(ext) != 369 or struct.unpack_from("<I", ext, 12)[0] != qid
                or ext[20] != q["map"] or any(struct.unpack_from("<H", ext, i)[0] != port["species"]
                                              for i in (32, 100))):
            problems.append(f"quest {qid}: EXT layout, map or target mismatch")
        if not (nx / f"loc/quest/questLink/questLink_{qid}.qdl").is_file():
            problems.append(f"quest {qid}: missing qdl")


def inspect(args, report):
    repo = discover_ports(explicit=getattr(args, "ports", None))
    if args.expect_shell and (not args.hunt_log or args.module != "black-gravios"):
        raise ValueError("--expect-shell requires black-gravios --hunt-log")
    if args.check_xianjue and not args.hunt_log:
        raise ValueError("--check-xianjue requires --hunt-log")
    if args.expect_handoff:
        args.motion_index = True
    if args.motion_index and not args.hunt_log:
        raise ValueError("--motion-index requires --hunt-log")
    if args.motion_trace and not args.hunt_log:
        raise ValueError("--motion-trace requires --hunt-log")
    if args.burst and (not args.hunt_log or args.module != "black-gravios"):
        raise ValueError("--burst requires black-gravios --hunt-log")
    if args.expected_hp is not None and not args.hunt_log:
        raise ValueError("--expected-hp requires --hunt-log")
    refs = references(args.de)
    ports = {}
    for path in sorted((repo.root / "ports").glob("*/port.json")):
        port = json.loads(path.read_text(encoding="utf-8-sig"))
        if port["module"] != path.parent.name:
            raise ValueError(f"registry folder mismatch: {path.parent.name}")
        ports[port["module"]] = port
    recipes = {name for name, port in ports.items() if port.get("source") == "MH4G"
               and port["state"] == "active" and (repo.root / "ports" / name / "recipe.py").is_file()}
    name = args.module
    if args.survey and (name or not args.root or not args.de):
        raise ValueError("--survey requires --root and --de without a module")
    if args.scale is not None and not args.new_lab:
        raise ValueError("--scale requires --new-lab")
    if args.normal_first and not args.pair_stage:
        raise ValueError("--normal-first requires --pair-stage")
    if args.pair_stage and (not args.new_lab or not args.root or args.scale is not None):
        raise ValueError("--pair-stage requires --new-lab and --root without --scale")
    if (args.protect or args.attack or args.aim or args.seconds is not None or args.stop_hp is not None) and not args.assist:
        raise ValueError("assist options require --assist")
    if args.new_lab or args.assist:
        from .hunt_assist import Lab, prepare
        if (name != "black-gravios" or ports.get(name,{}).get("species") != 261 or
                args.source or args.survey or not args.offline_copy):
            raise ValueError("requires black-gravios and --offline-copy")
        if args.new_lab:
            settings = prepare(args.new_lab, args.scale or 1, stage=args.pair_stage,
                               source_root=args.root, normal_first=args.normal_first)
            report["lab"] = str(args.new_lab)
            if args.pair_stage:
                report["pair_order"] = settings["pair_order"]
        else:
            if not (args.protect or args.attack or args.aim):
                raise ValueError("select --protect, --attack or --aim")
            args.seconds = 60 if args.seconds is None else args.seconds
            args.stop_hp = 0 if args.stop_hp is None else args.stop_hp
            if not 1<=args.seconds<=2400 or not 0<=args.stop_hp<=9600:
                raise ValueError("invalid duration or stop HP")
            report["assist"] = Lab(args.assist).run(args)
        return
    if args.hunt_log:
        from .hunt_trace import summarize
        if name not in ports or ports[name].get("source") != "MH4G" or args.source:
            raise ValueError("--hunt-log requires a registered MH4G module without --source")
        summarize(args.hunt_log, ports[name], report, args.expected_hp)
        if name == "black-gravios":
            from .hunt_trace import shell_trace
            with args.hunt_log.open(encoding="utf-8", errors="replace") as stream:
                trace = shell_trace(stream, args.expect_shell or ())
            if trace:
                report["shell13"] = trace
        if args.check_xianjue:
            from .xianjue import markers, inspect_log
            times = markers(repo.root / "ports" / name / "xianjue.json")
            with args.hunt_log.open(encoding="utf-8", errors="replace") as stream:
                report["xianjue"] = inspect_log(stream, times, name)
        if args.motion_index:
            from .hunt_trace import motion_index
            report["motion_index"] = motion_index(args.hunt_log)
            if not report["motion_index"]:
                raise ValueError("no layer 0 motion records after MODEL_READY, enable MHGU_MOTRACE=1")
        if args.expect_handoff:
            from .hunt_trace import verify_handoff
            action, clip, end = args.expect_handoff
            report["handoff"] = verify_handoff(report["motion_index"], action, clip, int(end))
        if args.motion_trace:
            from .hunt_trace import check_motion
            path, motion, last = args.motion_trace
            report["motion"] = check_motion(Path(path), int(motion), int(last), report["trace"])
        if args.burst:
            from .hunt_film import index_burst
            folder, prefix, count = args.burst
            report["burst"] = index_burst(args.hunt_log,Path(folder),prefix,int(count))
        return
    if not name:
        if args.stage or args.build_to or args.source:
            raise ValueError("select a module first")
        report["recipes"] = sorted(recipes)
        if args.de:
            report["reference_only"] = {key: refs[key]["hint"] for key in sorted(refs.keys() - ports.keys())}
        if args.root:
            data = args.root / "04_assets/MH4G romfs/000400000011D700/data"
            report["source_archives"] = sum(p.is_file() for p in data.glob("em[0-9][0-9][0-9].arc"))
        if args.survey:
            survey = []
            for key, hint in report["reference_only"].items():
                row = {"module": key, "hint": hint, "target": stem(refs[key]["em_id"]),
                       "status": "unconfirmed", "problems": []}
                survey.append(row)
                if not hint:
                    continue
                try:
                    source_scan(args.root / "04_assets", hint, None, row)
                except (ValueError, OSError, struct.error) as exc:
                    row["problems"].append(str(exc))
                row["status"] = "incomplete" if row["problems"] else "source-present"
            report["survey"] = survey
            report["summary"] = dict(Counter(row["status"] for row in survey))
        return
    if not args.root:
        raise ValueError("set --root to the parent of 04_assets")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name):
        raise ValueError("invalid module ID")
    assets = args.root.resolve() / "04_assets"
    report["module"] = name
    ref = refs.get(name)
    if args.de and not ref:
        report["warnings"].append("no DE record for this module")
    if ref:
        report["reference"] = {k: ref[k] for k in ("em_id", "hint", "standin_id", "quest_maps",
                               "ai_stage_maps", "quests", "save") if k in ref}
    problems = report["problems"]
    if name in recipes:
        port = ports[name]
        species = port["species"]
        quest, source = hunt(repo.root / "ports" / name, species)
        if args.source and args.source != source:
            raise ValueError(f"source conflicts with registered hunt: {source}")
        report.update(recipe=True, hunt=quest, quests=[q["id"] for q in port["quests"]])
        if ref and ref["em_id"] != species:
            report["warnings"].append("DE species differs from Relink, retaining Relink registration")
        if name == "stygian-zinogre":
            for rel in ("gu-native/exefs/main", "private_arc/stygian_313/combat.arm",
                        "private_arc/stygian_313/em057_01.arc"):
                if not (assets / rel).is_file():
                    problems.append("missing private input: " + rel)
    elif ref and name not in ports:
        if args.stage or args.build_to:
            raise ValueError("reference only: no registered recipe to build or verify")
        species, quest, source = ref["em_id"], None, args.source
        if not source and ref.get("hint"):
            raise ValueError(f"confirm DE comment against the source, then pass --source {ref['hint']}")
        if ref.get("hint") and source != ref["hint"]:
            report["warnings"].append("explicit source differs from DE comment")
        report.update(recipe=False, review=["confirm GU donor and actions", "reserve IDs before authoring",
                                             "map routes, quest and reward data", "test spawn, combat and exit"])
        report["warnings"].append("DE reference only, no Relink registration or build")
    else:
        raise ValueError("no active MH4G recipe or matching DE candidate")
    report["target"] = stem(species)
    report["owners"] = [key for key, row in ports.items() if row.get("species") == species and key != name]
    if report["owners"]:
        problems.append("species already registered by another module")
    source_scan(assets, source, quest, report)
    if name == "black-gravios" and source == "em041":
        from .gravios import audit
        code = assets / "MH4G exefs/exefs_up/code.bin"
        if code.is_file() and code.stat().st_size == 16134144:
            report["source_commands"] = audit(code.read_bytes())
            if report["source_commands"]["status"] == "unknown executable":
                report["warnings"].append("Gravios source command audit skipped for unverified code.bin")
    gu = assets / "MHGU_romfs/romfs/nativeNX"
    enemy = gu / "arc/enemy"
    if not enemy.is_dir():
        problems.append("missing GU nativeNX/arc/enemy")
    elif (enemy / (stem(species) + ".arc")).exists():
        problems.append("target enemy ARC already exists in GU")
    if ref and isinstance(ref.get("standin_id"), int):
        standin = stem(ref["standin_id"])
        report["standin_arc_present"] = (enemy / (standin + ".arc")).is_file()
    if args.build_to and not problems:
        out = args.build_to.absolute()
        if os.path.lexists(out) or out.resolve().is_relative_to(assets.resolve()):
            raise ValueError("choose a new stage outside 04_assets")
        sdk = args.sdk
        if not sdk and os.getenv("MHGU_RELINK_SDK"):
            sdk = Path(os.environ["MHGU_RELINK_SDK"]) / "runtime"
        if not sdk or not args.ndk:
            raise ValueError("supply --sdk and --ndk")
        proc = repo.run_tool("build-port", [name, "--root", str(args.root.resolve()), "--sdk",
                             str(sdk.resolve()), "--cc", args.cc, "--ndk", str(args.ndk.resolve()),
                             "--out", str(out)], capture=True)
        if proc.returncode:
            raise ValueError("build failed: " + (proc.stderr or proc.stdout)[-1200:])
        report["built"] = True
    if args.stage or (args.build_to and not problems):
        verify(args.stage or args.build_to, port, report)
        config = repo.root / "ports" / name / "xianjue.json"
        if config.exists():
            from .xianjue import verify_assets
            report["xianjue_markers"] = verify_assets((args.stage or args.build_to) / "runtime_mods" / name, config)


def run(args):
    report = {"problems": [], "warnings": []}
    try:
        inspect(args, report)
        rc = int(bool(report["problems"]))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError, struct.error, PortsError) as exc:
        report["problems"].append(str(exc))
        rc = 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for key, value in report.items():
            if key not in ("warnings", "problems") or value:
                if key == "survey":
                    for item in value:
                        print(item["module"], item["hint"] or "?", item["target"], item["status"],
                              *item["problems"])
                elif key != "reference_only" or not args.survey:
                    print(f"{key}: {value}")
    return rc
