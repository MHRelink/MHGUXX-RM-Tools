"""Measure horizontal travel in a recorded RM motion slot, without game access."""
from __future__ import annotations

import csv
import math
import re
from statistics import median


def _time(value):
    match = re.fullmatch(r"\[?([01]\d|2[0-3]):([0-5]\d):([0-5]\d)\.(\d{3})\]?", value)
    if not match or value.startswith("[") != value.endswith("]"):
        raise ValueError("expected HH:MM:SS.mmm")
    h, m, s, ms = map(int, match.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def _slot(value):
    return int(value, 16 if value.lower().startswith("0x") else 10)


def summarize(path, slot, window):
    if not 1 <= window <= 60000 or not 0 <= slot <= 65535:
        raise ValueError("expected slot 0..65535 and window-ms 1..60000")
    if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("expected a regular CSV file up to 32 MiB")
    segments = []
    current = trial = previous = None
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream, strict=True)
        fields = rows.fieldnames or []
        if not {"trial", "time", "slot", "x", "z"} <= set(fields) or len(set(fields)) != len(fields):
            raise ValueError("expected unique columns including trial,time,slot,x,z")
        for row in rows:
            try:
                label = row["trial"]
                if not label or len(label) > 64 or None in row or None in row.values():
                    raise ValueError("invalid trial or row width")
                if label != trial:
                    if label in seen:
                        raise ValueError("non-contiguous trial")
                    seen.add(label)
                    trial, current, previous = label, None, None
                ms = _time(row["time"])
                if previous is not None and ms < previous:
                    if previous - ms < 43200000:
                        raise ValueError("time runs backwards")
                    ms += 86400000
                    if ms < previous:
                        raise ValueError("time runs backwards")
                previous = ms
                motion = _slot(row["slot"])
                x, z = float(row["x"]), float(row["z"])
                if not 0 <= motion <= 65535 or not all(math.isfinite(v) and abs(v) <= 1e12 for v in (x,z)):
                    raise ValueError("invalid slot or coordinates")
            except ValueError as exc:
                raise ValueError(f"CSV line {rows.line_num}: {exc}") from exc
            if motion != slot:
                if current is not None and ms - start <= window:
                    current["exit_ms"] = ms - start
                current = None
                continue
            if current is None:
                if len(segments) >= 1000:
                    raise ValueError("split captures exceeding 1000 motion segments")
                start, x0, z0 = ms, x, z
                current = dict(trial=trial, start=row["time"], last_ms=0, peak=0.0,
                               end=0.0, samples=0, exit_ms=None, covered=False)
                segments.append(current)
            elapsed = ms - start
            if elapsed >= window:
                current["covered"] = True
            if elapsed <= window:
                distance = math.hypot(x-x0, z-z0)
                current.update(last_ms=elapsed, peak=max(current["peak"], distance),
                               end=distance, samples=current["samples"] + 1)
    peaks = [s["peak"] for s in segments if s["last_ms"] > 0]
    return dict(trials=len(seen), segments=segments, measurable=len(peaks),
                covered=sum(s["covered"] for s in segments),
                early_exits=sum(s["exit_ms"] is not None for s in segments),
                median_peak=median(peaks) if peaks else None)


def compare(path, slot, window, baseline=None):
    report = dict(slot=slot, window_ms=window, current=summarize(path, slot, window))
    if baseline is not None:
        report["baseline"] = summarize(baseline, slot, window)
        a, b = report["current"]["median_peak"], report["baseline"]["median_peak"]
        report["median_peak_delta"] = a-b if a is not None and b is not None else None
    return report
