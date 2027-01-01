"""Index a Relink screenshot burst using frame order, not host wall clock."""
import re


def index_burst(log, folder, name, expected):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or not 1 <= expected <= 36000:
        raise ValueError("invalid burst name or length")
    pattern = re.compile(r"\[vk\] saved shots/"+re.escape(name)+r"_(\d+)\.png \((\d+)x(\d+)\)")
    audio = re.compile(r"\[rm:black-gravios\] (charge|ray|gas|smoke216|vent) PCM submitted")
    hit = re.compile(r"\[rm:black-gravios\] beam frame=140 attack=(26|57)\b")
    frames = 0
    seen = set()
    size = None
    cues = []
    hits = []
    with log.open(encoding="utf8",errors="replace") as stream:
        for line in stream:
            frame = pattern.search(line)
            if frame:
                i,w,h = map(int,frame.groups())
                if i >= expected or i in seen or (size and size != [w,h]):
                    raise ValueError("nonconsecutive or resized screenshot burst")
                path = folder / f"{name}_{i}.png"
                with path.open("rb") as png:
                    header = png.read(24)
                    if (header[:8]!=b"\x89PNG\r\n\x1a\n" or len(header)!=24 or
                            header[16:24]!=w.to_bytes(4,"big")+h.to_bytes(4,"big")):
                        raise ValueError(f"invalid PNG header: {path.name}")
                seen.add(i)
                frames += 1
                size = [w,h]
            elif 0 < frames < expected:
                sound = audio.search(line)
                attack = hit.search(line)
                if sound:
                    cues.append(dict(frame=frames, cue=sound[1]))
                if attack:
                    hits.append(dict(frame=frames, attack=int(attack[1])))
    if frames != expected:
        raise ValueError(f"expected {expected} frames, got {frames}")
    if [c["frame"] for c in cues if c["cue"]=="vent"] != [h["frame"] for h in hits]:
        raise ValueError("burst attack and vent playback differ")
    return dict(name=name, frames=frames, size=size, cues=cues, hits=hits)
