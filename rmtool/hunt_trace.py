"""Summarize a single Relink hunt recorded by a passive event observer."""
import re
from collections import Counter

_EVENT = re.compile(r"\[rm:zz-hunt-observe\] hunt t=(\d+) id=(\d+) ev=(\d+) act=(\d+) hp=(\d+) a=(\d+) b=(\d+) c=(\d+) d=(\d+)")


def summarize(path, port, report, expected=None):
    problems = report["problems"]
    module = port["module"]
    registered = forced = exited = False
    quest = initial = hp = terminal = None
    scaled = 0
    damage = mask = rewards = contacts = 0
    phases = [0]*8
    hp_steps = []
    action_before = flinch = candidate = None
    transitions = []
    last_tick = ride_events = direct = pcm = 0
    last_line = ""
    sample = None
    beams, actions = Counter(), set()
    pcm_by_name = Counter()
    forced_motions = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.strip():
                last_line = line.strip()[:180]
            sound = re.search(r"\[rm:"+re.escape(module)+r"\] (charge|ray|gas|smoke216|vent) PCM submitted",line)
            if sound:
                pcm_by_name[sound[1]] += 1
            probe = re.search(r"\[rm:zz-motion-lab\] lab motion (\d+) -> (\d+)",line)
            if probe:
                forced = True
                forced_motions.append(dict(original=int(probe[1]),selected=int(probe[2])))
            if f"[rm:{module}] vent PCM submitted" in line:
                pcm += 1
            if f"[rm:{module}] vent PCM declined" in line:
                problems.append("PCM submission declined")
            if f"[rm] register_content {module}: registered (rc=0)" in line:
                registered = True
            if "[exit] code 0 (closed normally)" in line:
                exited = True
            if "[rm:zz-hunt-observe] test_scale raw=" in line:
                scaled += 1
            if "[em] emact " in line:
                forced = True
            order = re.search(r"\[quickhunt\] in town: ordered quest (\d+), departing", line)
            if order:
                if quest is not None:
                    raise ValueError("use a separate log per hunt")
                quest = int(order[1])
            if f"[rm:{module}] beam " in line:
                if "failed" in line or "unavailable" in line:
                    raise ValueError("beam callback failed")
                match = re.search(r"frame=140 attack=(26|57)\b", line)
                if match and initial is not None:
                    beams[match[1]] += 1
            event = _EVENT.search(line)
            if not event:
                continue
            tick, species, ev, action, value, a, b, c, d = map(int, event.groups())
            if species != port["species"]:
                continue
            if ev == 51 and initial is None:
                if not registered or quest not in [q["id"] for q in port["quests"]]:
                    raise ValueError("model ready without matching registration and quest")
                initial = hp = sample = value
            if initial is None:
                continue
            last_tick = tick
            if ev == 3:
                flinch = (tick, a, value)
            if ev == 56:
                ride_events += 1
            if ev == 5:
                # MHGU 1.4.0: reaction 43 can pay HP outside DAMAGE_RESULT.
                # Count the observed delta only on the full sampled sequence.
                if (candidate and tick == candidate[0]+1 and action == 0x0aa7
                        and value == candidate[1]):
                    direct += 150
                    transitions.append(candidate[0])
                candidate = None
                if (quest == 12000261 and species == 261 and action_before == 0x122
                        and action == 0xabd and sample-value == 150
                        and flinch == (tick-1, 0, sample)):
                    candidate = (tick,value)
                action_before = action
                if value != sample and len(hp_steps) < 32:
                    hp_steps.append(dict(tick=tick, previous=sample, observed=value, action=action))
                sample = value
                actions.add(f"{action >> 8}/{action & 255}")
            elif ev == 34:
                mask |= c
                rewards |= d
                for i in range(8):
                    phases[i] = max(phases[i], ((a | b << 32) >> (8*i)) & 255)
            elif ev == 25:
                contacts += 1
            elif ev == 53:
                candidate = None
                damage += d
                hp = sample = value
            elif ev == 55:
                terminal = (a, b, value)
    if not initial:
        raise ValueError("missing positive MODEL_READY HP")
    if expected is not None and expected != initial:
        problems.append(f"expected {expected} HP at MODEL_READY, observed {initial}")
    # A trapped TERM may request SDL shutdown, yielding a clean game
    # footer even though the supervising process was interrupted.
    status = path.with_suffix(".status")
    signal_seen = False
    supervisor = None
    if status.is_file():
        lines = status.read_text(encoding="utf8").splitlines()
        signal_seen = any(line.startswith("TERM ") for line in lines)
        if len(lines)>1 and re.fullmatch(r"-?\d+ .+", lines[-1]):
            supervisor = int(lines[-1].split()[0])
        if signal_seen or supervisor != 0:
            problems.append("interrupted or incomplete launcher status")
    if not exited:
        problems.append("no normal exit")
    if scaled:
        report["warnings"].append("test damage scaling requested, exclude from balance results")
    if forced:
        report["warnings"].append("forced action detected, exclude from natural AI coverage")
    gap = initial - sample - damage
    if direct:
        report["warnings"].append("reaction 43 pattern matched; verify base and rank in the lab")
    if gap != direct:
        report["warnings"].append("HP delta differs from observed resolved damage")
    # HUNT_RESULT is an animation transition, not a completed reward screen.
    report["trace"] = dict(quest=quest, model_hp=initial, last_damage_hp=hp,
                           sampled_changes=hp_steps, net_gap=gap,
                           reaction43_ticks=transitions, reaction43_loss=direct,
                           unexplained_gap=gap-direct, ride_events=ride_events,
                           pcm_submissions=pcm, pcm_by_name=dict(pcm_by_name), forced_motions=forced_motions, last_tick=last_tick, last_hp=sample,
                           interrupted_tail=last_line if not exited else None,
                           scale_requests=scaled,
                           resolved_damage=damage, hunter_contacts=contacts, actions=sorted(actions),
                           part_stages=phases, broken_mask=mask, reward_mask=rewards,
                           beam_calls=dict(beams), forced_action=forced, terminal_event=terminal,
                           game_closed=exited, launcher_code=supervisor, sigterm_seen=signal_seen,
                           normal_exit=exited and not signal_seen and (not status.is_file() or supervisor == 0))


def check_motion(path, motion, last, trace):
    """Validate a single forced clip. Samples cannot prove natural AI selection."""
    if not 0 <= motion <= 65535 or last <= 0 or [
        m["selected"] for m in trace["forced_motions"]
    ] != [motion]:
        raise ValueError("expected exactly one matching motion override")
    frames = []
    ended = False
    with path.open(encoding="utf8") as stream:
        for line in stream:
            if not line.strip() or line.startswith("actor "):
                continue
            row = re.match(r"^\(\d+,\s*\d+\) (\d+) (\d+(?:\.\d+)?) \(", line)
            if not row:
                raise ValueError("invalid motion sample")
            if int(row[1]) != motion:
                ended |= bool(frames)
                continue
            frame = float(row[2])
            if ended or (frames and frame < frames[-1]):
                raise ValueError("interrupted or rewound motion")
            frames.append(frame)
    if len(set(frames)) < 3 or frames[0] != 0 or frames[-1] != last:
        raise ValueError("missing motion start, intermediate or final frame")
    return dict(id=motion, slot=motion//256, clip=motion%256, samples=len(frames),
                distinct=len(set(frames)), first=frames[0], last=frames[-1],
                max_sample_gap=max(b-a for a,b in zip(frames, frames[1:])))


_SETMO = re.compile(r"\[setmo\] \d+ act ([0-9a-fA-F]{8}) layer 0 motion ([0-9a-fA-F]+) .*?start ([\d.]+) \| frame ([\d.]+) len ([\d.]+)")
_UPDATE = re.compile(r"\[mot\] \d+ act ([0-9a-fA-F]{8}) .*?\+4fc [-.\d]+>([-.\d]+)")


def motion_index(path):
    """Relink MHGU_MOTRACE=1. Only for one large monster in the area."""
    rows = []
    current = None
    ready = False
    timestamp = None
    with path.open(encoding="utf8", errors="replace") as stream:
        for line in stream:
            if not ready:
                event = _EVENT.search(line)
                ready = bool(event and event[3] == "51")
                continue
            if "[setmo]" in line:
                match = _SETMO.search(line)
                if not match:
                    continue
                act, clip = int(match[1],16), int(match[2],16)
                tick = int(line.split("[setmo]", 1)[1].split()[0])
                # Frame and length describe the OLD motion on this layer.
                if current is not None:
                    current.update(exit_frame=float(match[4]), end=float(match[5]),
                                   duration_ms=round((tick-timestamp)/10, 1))
                timestamp = tick
                current = dict(action=f"{act&255}/{(act>>8)&255}",
                               motion=f"{clip>>8}/{clip&255}", start=float(match[3]),
                               updates=0, last=None, rewinds=0)
                rows.append(current)
            elif current and "[mot]" in line:
                update = _UPDATE.search(line)
                if update and int(update[1],16) == act:
                    frame = float(update[2])
                    if current["last"] is not None and frame < current["last"]:
                        current["rewinds"] += 1
                    current["last"] = frame
                    current["updates"] += 1
    return rows


def verify_handoff(rows, action, motion, end):
    """Require an observed last update and a subsequent layer 0 selection."""
    if end <= 0:
        raise ValueError("expected positive final frame")
    matches = [i for i,row in enumerate(rows) if (row["action"],row["motion"]) == (action,motion)]
    if len(matches) != 1:
        raise ValueError("expected a single matching motion in this action")
    i, = matches
    row = rows[i]
    if (row["start"] != 0 or row["updates"] < 2 or row["rewinds"]
            or row["last"] != end or row.get("end") != end or row.get("exit_frame") != end):
        raise ValueError("incomplete, looping or interrupted clip")
    after = rows[i+1]
    return dict(action=action, motion=motion, final_frame=end, updates=row["updates"], duration_ms=row["duration_ms"],
                next_action=after["action"], next_motion=after["motion"])


def shell_trace(lines, expected=()):
    """Audit the per-instance GU shell 13 decisions, including paired hunts."""
    prefix = "[rm:black-gravios] shell13 "
    ready, actors, models, counts = False, {}, {}, Counter()
    for number, line in enumerate(lines, 1):
        event = _EVENT.search(line)
        if event and event[3] == "51" and event[2] in ("5", "261"):
            models[event[2]] = int(event[5])
        if prefix not in line:
            continue
        message = line.partition(prefix)[2].strip()
        if message == "ready":
            ready = True
            continue
        hit = re.fullmatch(r"actor=([0-9a-fA-F]{8}) species=(5|261) param=([12]) binding=(\w+)", message)
        if not ready or not hit or hit[1] == "00000000":
            raise ValueError(f"shell13 failed or malformed at line {number}: {message}")
        actor, species, param, binding = hit.groups()
        actor = actor.lower()
        if actors.setdefault(actor, species) != species:
            raise ValueError(f"shell13 actor {actor} changed species at line {number}")
        if binding != {"261": "private", "5": "stock"}[species]:
            raise ValueError(f"shell13 unexpected binding at line {number}: {message}")
        counts[f"{species}/{param}"] += 1
    for key in expected:
        if not counts[key]:
            raise ValueError(f"missing shell13 decision for species/parameter {key}")
        if models.get(key.partition('/')[0], 0) <= 0:
            raise ValueError(f"missing MODEL_READY HP for shell13 species/parameter {key}")
    if ready:
        return dict(actors=actors, model_hp=models, instances=dict(counts),
                    evidence="shell bindings only")
