"""Optional Pillow check for side-on 720p Black Gravios test footage."""
import argparse
from pathlib import Path
from PIL import Image


def longest_run(frame):
    # Restrict to space between the wall and muzzle. Ignore UI and sky.
    with Image.open(frame) as shot:
        if shot.size != (1280, 720):
            raise ValueError("requires a 1280x720 capture")
        roi = shot.crop((235, 145, 475, 270)).convert("RGB")
    best = run = 0
    for x in range(roi.width):
        lit = any(min(roi.getpixel((x, y))) >= 235 for y in range(roi.height))
        run = run + 1 if lit else 0
        best = max(best, run)
    return best


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("frames", nargs="+", type=Path)
    args = cli.parse_args()
    width, path = max((longest_run(path), path) for path in args.frames)
    print(f"bright span {width} px in {path.name}")
    if width < 65:
        cli.error("no extended highlight in this view, review beam and camera")
