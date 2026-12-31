"""Explicit team registry checks and single-run Relink log triage."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

from . import universal


def add_parsers(sub):
    p = sub.add_parser("compat", help="query a trusted MHGUXX-Mod-Compatibility checkout")
    p.add_argument("--registry", help="trusted checkout (default: MHGUXX_COMPAT)")
    p.add_argument("--mods", nargs="+", metavar="ID")
    p.add_argument("--installed", type=Path, help="compare installed manifests")
    scope = p.add_mutually_exclusive_group()
    scope.add_argument("--enabled", type=Path, metavar="ENABLED_TXT")
    scope.add_argument("--diagnose", type=Path, metavar="CAPTURE")
    scope.add_argument("--compare-orders", nargs=2, type=Path, metavar=("A", "B"))
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=compat)

    p = sub.add_parser("log-review", help="triage one Relink runtime log locally")
    p.add_argument("log", type=Path)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run)

    p = sub.add_parser("universal", help="check a staged Windows x64 + Android ARM64 native mod")
    p.add_argument("stage", type=Path, help="dedicated data-root staging directory")
    p.add_argument("--out", type=Path, help="also create a new installable ZIP outside the stage")
    p.add_argument("--resource", action="append", default=[], help="required staged resource path (repeatable)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run)


def error(args, message):
    if args.json:
        print(json.dumps({"error": str(message)}))
    else:
        print(f"rmtool: {message}", file=sys.stderr)
    return 2


def compat(args):
    root = args.registry if args.registry is not None else os.getenv("MHGUXX_COMPAT")
    if not root or not (Path(root) / "tools/compat.py").is_file():
        return error(args, "supply --registry pointing to a trusted checkout with tools/compat.py")
    cmd = [sys.executable, "-B", str(Path(root) / "tools/compat.py")]
    if not any((args.mods, args.installed, args.enabled, args.diagnose, args.compare_orders)):
        return error(args, "select modules, an installed directory, an enabled file or captures")
    if (args.mods and args.enabled) or (args.installed and args.compare_orders):
        return error(args, "incompatible selection options")
    if args.mods:
        cmd.extend(["--mods", *args.mods])
    if args.installed:
        cmd.extend(["--installed", str(args.installed.resolve())])
    if args.enabled:
        cmd.extend(["--enabled", str(args.enabled.resolve())])
    elif args.diagnose:
        cmd.extend(["--diagnose", str(args.diagnose.resolve())])
    elif args.compare_orders:
        cmd.extend(["--compare-orders", *(str(p.resolve()) for p in args.compare_orders)])
    if args.json:
        cmd.append("--json")
    try:
        result = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                                env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    except OSError as exc:
        return error(args, exc)
    if args.json:
        try:
            json.loads(result.stdout)
        except ValueError:
            return error(args, result.stderr.strip() or "registry returned no valid JSON")
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


SUMMARY = re.compile(r"\[rm\] Runtime Mods: (\d+) loaded, (\d+) failed")
FAILURE = re.compile(r"\binit(?:ialization)? failed\b|\bbind_failed=[1-9]\d*|"
                     r"\bhook (?:0x)?[0-9a-f]+ failed:|\b\w+_entry_refused\b", re.I)
WRITE = re.compile(r"hook (arg|result) conflict at (.+?): (.+?) set .*?, (.+?) writes\b")
CUT = re.compile(r"AROUND short-circuit at (.+?) by ([^:]+):")
RECAP = re.compile(r"\[rm\] conflict total: (\d+) \| first: (.*)")


def review(path):
    problems, warnings, loads = [], [], []
    writes = {}
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        for number, line in enumerate(stream, 1):
            prefix = f"line {number}: "
            if match := SUMMARY.search(line):
                loaded, failed = map(int, match.groups())
                loads.append({"loaded": loaded, "failed": failed})
                if failed:
                    problems.append(prefix + f"{failed} module(s) failed to load")
                continue
            recap = RECAP.search(line)
            if match := WRITE.search(line):
                kind, site, first, second = match.groups()
                slot = re.search(r"without reading it \[([^]]+)\]", line)
                label = slot[1] if slot else kind
                key = (kind, site, first, second, label)
                if key not in writes:
                    writes[key] = {"line": number, "kind": kind, "site": site, "slot": label,
                                   "earlier": first, "later": second, "count": 0}
                    problems.append(prefix + f"{kind} conflict at {site}: {first} -> {second} [{label}]")
                row = writes[key]
                if recap:
                    row["count"] = max(row["count"], int(recap[1]))
                else:
                    row["count"] += 1
            elif match := CUT.search(line):
                warnings.append(prefix + f"review short-circuit at {match[1]} by {match[2]}")
            elif recap:
                warnings.append(prefix + "conflict recap: " + recap[2][:320])
            elif "[rm] conflict:" in line:
                problems.append(prefix + line.split("[rm] ", 1)[1].strip()[:320])
            elif match := FAILURE.search(line):
                problems.append(prefix + match[0] + " (inspect module initialization)")
    if not (loads or problems or warnings):
        raise ValueError("no recognized RM diagnostics in log")
    if len(loads) != 1:
        warnings.append(f"expected one RM load summary, found {len(loads)}")
    return {"loads": loads, "writes": list(writes.values()), "problems": problems, "warnings": warnings}


def run(args):
    try:
        report = (review(args.log) if args.command == "log-review"
                  else universal.build(args.stage, args.resource, args.out))
    except (OSError, ValueError, RuntimeError) as exc:
        return error(args, exc)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for key, value in report.items():
            if key in ("warnings", "problems"):
                for item in value:
                    print(f"{key}: {item}")
            elif key in ("loads", "writes"):
                for row in value:
                    print(key + ": " + ", ".join(f"{k}={v}" for k, v in row.items()))
            else:
                print(f"{key}: {value}")
    return int(bool(report["problems"]))
