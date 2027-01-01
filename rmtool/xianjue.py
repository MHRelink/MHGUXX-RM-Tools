"""Validate portable Xianjue scene submissions against a port's motion markers."""
import json
import re

PHASES = ("charge", "ray", "vent", "burst", "end")
IDENTITY = r" actor=(?P<actor>[0-9a-fA-F]{8}) cycle=(?P<cycle>\d+)"
ROW = re.compile(r"stage=(\d+) frame=(\d+) route=(-?\d+) vertices=(\d+) submit=(-?\d+)"
                 rf"(?:{IDENTITY})?")
STOP = re.compile("stop=interrupted" + IDENTITY)


def markers(path):
    config = json.loads(path.read_text(encoding="utf-8"))
    frames = [config.get(k) for k in PHASES]
    if not all(type(i) is int and 0 < i < 256 for i in frames) or sorted(set(frames)) != frames:
        raise ValueError("expected five increasing Xianjue motion markers")
    return frames


def inspect_log(lines, frames, module):
    """Track each actor independently. Never fill a missing stage from a different playback."""
    cycles = []
    interrupted = []
    pending = {}
    finished = set()
    tagged = None
    prefix = f"[rm:{module}] XJFX "
    for number, line in enumerate(lines, 1):
        if prefix not in line:
            continue
        message = line.partition(prefix)[2].strip()
        if message.endswith((" rejected", " unavailable")):
            raise ValueError(f"Xianjue line {number}: {message}")
        if not message.startswith(("stage=", "stop=")):
            continue
        stop = message.startswith("stop=")
        match = (STOP if stop else ROW).fullmatch(message)
        if not match:
            raise ValueError(f"malformed Xianjue record at line {number}: {message}")
        actor = (match["actor"] or "").lower()
        if tagged is not None and tagged != bool(actor):
            raise ValueError(f"mixed tagged and legacy Xianjue records at line {number}")
        tagged = bool(actor)
        cycle = int(match["cycle"]) if actor else None
        where = f"Xianjue line {number}"
        if actor:
            where += f" actor={actor} cycle={cycle}"
            if actor == "00000000" or cycle > 0xffffffff:
                raise ValueError(f"{where}: invalid identity")
            if (actor, cycle) in finished:
                raise ValueError(f"{where}: playback already closed")
        current = pending.setdefault(actor, [])
        if current and current[0].get("cycle") != cycle:
            raise ValueError(f"{where}: previous cycle {current[0]['cycle']} missing "
                             f"{PHASES[len(current)]} or interruption")
        if stop:
            if not current:
                raise ValueError(f"{where}: interruption without an active playback")
            interrupted.append(pending.pop(actor))
            finished.add((actor, cycle))
            continue
        stage, tick, route, count, rc = map(int, match.groups()[:5])
        if not (1 <= stage <= 4 and frames[stage-1] <= tick < frames[stage]):
            raise ValueError(f"{where}: stage {stage} outside motion window at frame {tick}")
        if rc or route != 8 or not 0 < count <= 6144 or count % 3:
            raise ValueError(f"{where}: body submission failed at stage {stage} "
                             f"(route={route}, vertices={count}, submit={rc})")
        if stage != len(current) + 1:
            raise ValueError(f"{where}: expected {PHASES[len(current)]}, got {PHASES[stage-1]}")
        row = dict(phase=PHASES[stage-1], frame=tick, vertices=count)
        if tagged:
            row.update(actor=actor, cycle=cycle)
        if tick != frames[stage-1]:
            row["delay_frames"] = tick - frames[stage-1]
        current.append(row)
        if stage == 4:
            cycles.append(pending.pop(actor))
            if tagged:
                finished.add((actor, cycle))
    if not cycles:
        raise ValueError(f"no complete Xianjue body playback "
                         f"({len(interrupted)} interrupted, {len(pending)} truncated)")
    return {"cycles": cycles, "interrupted": interrupted, "truncated": list(pending.values()),
            "identity": "actor/cycle" if tagged else "legacy single stream",
            "evidence": "scene submissions only"}


def verify_assets(mod, config):
    frames = markers(config)
    for name in ("native655.bin", "Xianjue-NOTICE.txt", "MulanPSL-2.0.txt"):
        path = mod / name
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"missing Xianjue asset: {name}")
    if (mod / "native655.bin").stat().st_size != 768 * 644 * 4:
        raise ValueError("unexpected Xianjue RGBA atlas length")
    return dict(zip(PHASES, frames))
