"""Static dependency graph for a selection of Runtime Mods.

Share manifest parsing and runtime-compatible version matching with deps.
Plan a specific set of enabled mods across roots without loading any SDK
scripts, executing mod code, or including siblings the caller didn't select.
"""

from __future__ import annotations

import argparse
import heapq
import json
import os
import re
import sys
from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from . import deps

_KINDS = {"dependencies": "required", "optional_dependencies": "optional", "conflicts": "conflict"}


def add_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "load-plan", help="preflight enabled dependencies, conflicts and load order",
        description="Read mod.ini and enabled.txt only. No Relink checkout required.",
    )
    parser.add_argument("roots", metavar="PATH", nargs="+", help="runtime_mods root or individual mod directory")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="machine-readable graph and diagnostics")
    output.add_argument("--dot", action="store_true", help="Graphviz DOT graph on stdout")
    parser.set_defaults(func=run)
    return parser


def _preferences(root: Path) -> tuple[dict[str, int], set[str]]:
    """Runtime order: first mention wins, any '# off: ' wins over plain lines."""
    order: dict[str, int] = {}
    off: set[str] = set()
    path = root / "enabled.txt"
    if path.is_file():
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            disabled = line.startswith("# off: ")
            name = re.split(r"(?<!\S)[#;]", line[7:] if disabled else line, 1)[0].strip()
            if name:
                order.setdefault(name, len(order))
                if disabled:
                    off.add(name)
    return order, off


def _read_mod(directory: Path, enabled: bool) -> tuple[dict, list[dict], list[str]]:
    """Keep repeated declaration lines (a normal INI dictionary loses them)."""
    mid = directory.name
    mod = {"id": mid, "directory": str(directory), "version": "", "enabled": enabled,
           "status": "ready" if enabled else "disabled"}
    try:
        text = (directory / "mod.ini").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return mod, [], [f"cannot read mod.ini: {exc}"] if enabled else []
    sections, errors, _ = deps._parse_ini(text)
    info = sections.get("mod", {})
    mod["version"] = info.get("version", "")
    if not enabled:
        return mod, [], []
    if not deps.MOD_ID_RE.fullmatch(mid) or info.get("id") != mid:
        errors.append(f"missing or mismatched mod id {info.get('id')!r} in {directory}")
    try:
        parsed_version = deps.parse_version(mod["version"])
    except ValueError:  # Python's integer conversion limit on very long components.
        parsed_version = None
    if parsed_version is None:
        errors.append(f"invalid version {mod['version']!r}")
    edges: list[dict] = []
    seen: set[str] = set()
    section = "mod"
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            if section not in _KINDS and section not in ("mod", "load_order"):
                errors.append(f"unknown section [{section}]")
            continue
        if section == "mod" or "=" not in line:
            continue
        fields, _, _ = deps._parse_ini(line)
        for key, value in fields.get("mod", {}).items():
            if value.startswith(("#", ";")):
                value = ""
            if section in _KINDS:
                if key in seen:
                    errors.append(f"duplicate dependency entry {key!r}")
                seen.add(key)
                kind, targets, rng = _KINDS[section], [key], value or "*"
                valid, why = deps.range_valid(rng)
                if not valid:
                    errors.append(f"bad version range {rng!r} for {key}: {why}")
            elif section == "load_order" and key in ("before", "after"):
                kind, targets, rng = key, value.replace(",", " ").split(), ""
            else:
                errors.append(f"unexpected [{section}] key {key!r}")
                continue
            for target in targets:
                if not deps.MOD_ID_RE.fullmatch(target):
                    errors.append(f"bad [{section}] mod id {target!r}")
                edges.append({"source": mid, "target": target, "kind": kind, "range": rng})
    # runtime/runtime_mod.c: RM_MAX_DEPS and RM_MAX_ORDER (per direction).
    if len(seen) > 32 or any(sum(e["kind"] == k for e in edges) > 16 for k in ("before", "after")):
        errors.append("too many declarations (max 32 dependencies and 16 per load-order direction)")
    return mod, edges, errors


def _edge_status(edge: dict, target: dict | None) -> str:
    kind = edge["kind"]
    if edge["source"] == edge["target"]:
        return "ignored" if kind in ("after", "before") else "self"
    if not target:
        return "missing" if kind == "required" else "absent"
    if target["status"] != "ready":
        return target["status"]
    if kind in ("after", "before"):
        return "ok"
    try:
        matches = deps.range_matches(target["version"], edge["range"])
    except ValueError:
        return "invalid-range"
    if kind == "conflict":
        return "conflict" if matches else "clear"
    return "ok" if matches else "version-mismatch"


def _resolve(mods: dict[str, dict], edges: list[dict], problems: list[str]) -> list[str]:
    """Propagate required failures first. Optional and ordering edges only wait for pending mods."""
    failures: set[str] = set()
    required_by: dict[str, list[dict]] = defaultdict(list)
    for edge in edges:
        source, target, kind = edge["source"], edge["target"], edge["kind"]
        other = mods.get(target)
        edge["found"] = other["version"] if other else None
        status = _edge_status(edge, other) if mods[source]["status"] == "ready" else "invalid-source"
        edge["status"] = status
        if status == "ok" and kind == "required":
            required_by[target].append(edge)
        if status in ("conflict", "version-mismatch", "self", "invalid-range") or (
            kind == "required" and status in ("missing", "disabled", "invalid")
        ):
            failures.add(source)
            found = f" (found {edge['found']})" if edge["found"] else ""
            problems.append(f"{source}: {kind} {target} {edge['range']}: {status}{found}")
    queue = deque(mid for mid in mods if mid in failures)
    while queue:
        failed = queue.popleft()
        mods[failed]["status"] = "failed"
        for edge in required_by[failed]:
            edge["status"] = "failed"
            mid = edge["source"]
            if mid not in failures:
                problems.append(f"{mid}: required dependency {failed} failed")
                failures.add(mid)
                queue.append(mid)

    graph = {mid: set() for mid, mod in mods.items() if mod["status"] == "ready"}
    for edge in edges:
        source, target = edge["source"], edge["target"]
        if edge["status"] == "ok" and source in graph and target in graph:
            if edge["kind"] == "before":
                graph[target].add(source)
            else:
                graph[source].add(target)
    # Consume one ready mod at a time to preserve enabled.txt priority after each unlock.
    priority = {mid: i for i, mid in enumerate(graph)}
    sorter = TopologicalSorter({mid: sorted(deps) for mid, deps in graph.items()})
    try:
        sorter.prepare()
    except CycleError as exc:
        problems.append("dependency/load-order cycle: " + " -> ".join(exc.args[1]))
    ready: list[tuple[int, str]] = []
    order: list[str] = []
    while sorter.is_active():
        for mid in sorter.get_ready():
            heapq.heappush(ready, (priority[mid], mid))
        _, mid = heapq.heappop(ready)
        order.append(mid)
        sorter.done(mid)
    for mid in graph.keys() - set(order):
        mods[mid]["status"] = "blocked"
    for edge in edges:
        if edge["status"] == "ok" and mods[edge["target"]]["status"] in ("failed", "blocked"):
            edge["status"] = mods[edge["target"]]["status"]
    return order


def analyse(roots: list[Path]) -> dict:
    groups: dict[Path, dict[Path, None]] = defaultdict(dict)
    selected: set[Path] = set()
    for raw in roots:
        root = Path(os.path.abspath(raw.expanduser()))
        if root.is_file() and root.name.lower() == "mod.ini":
            root = root.parent
        if not root.is_dir():
            raise ValueError(f"not a directory: {root}")
        if (root / "mod.ini").is_file():
            selected.add(root)
            groups[root.parent][root] = None
        else:
            # Keep the actual directory names for enabled.txt, including symlink aliases.
            children = sorted(d for d in root.iterdir() if d.is_dir() and (d / "mod.ini").is_file())
            if not children:
                raise ValueError(f"no mod.ini in directory or direct children: {root}")
            groups[root].update(dict.fromkeys(children))

    mods: list[dict] = []
    by_id: dict[str, dict] = {}
    edges: list[dict] = []
    problems: list[str] = []
    for parent, directories in groups.items():
        prefs, off = _preferences(parent)
        for directory in sorted(directories, key=lambda d: prefs.get(d.name, len(prefs))):
            mid = directory.name
            if mid not in prefs and directory not in selected and (mid.startswith(".") or mid == "shared"):
                continue
            mod, declarations, errors = _read_mod(directory, mid not in off)
            mods.append(mod)
            edges.extend(declarations)
            if errors:
                mod["status"] = "invalid"
                problems.extend(f"{mid}: {msg}" for msg in errors)
            previous = by_id.get(mid)
            if previous and previous["enabled"] and mod["enabled"]:
                previous["status"] = mod["status"] = "invalid"
                problems.append(f"duplicate enabled mod id {mid}: {previous['directory']} and {directory}")
            if not previous or not previous["enabled"]:
                by_id[mid] = mod
    order = _resolve(by_id, edges, problems)
    return {"format": 1, "ok": not problems, "mods": mods, "edges": edges, "order": order, "problems": problems}


def _relation(edge: dict) -> str:
    return f"{edge['kind']} {edge['range']}".strip()


def _dot(report: dict) -> str:
    def quote(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    lines = ["digraph dependencies {", "  rankdir=LR;"]
    active = {mod["id"] for mod in report["mods"] if mod["enabled"]}
    for mod in report["mods"]:
        if not mod["enabled"] and mod["id"] in active:
            continue
        color = {"ready": "darkgreen", "disabled": "gray"}.get(mod["status"], "firebrick")
        label = f"{mod['id']} {mod['version']} ({mod['status']})"
        lines.append(f"  {quote(mod['id'])} [label={quote(label)}, color={color}];")
    for edge in report["edges"]:
        label = f"{_relation(edge)} ({edge['status']})"
        lines.append(f"  {quote(edge['source'])} -> {quote(edge['target'])} [label={quote(label)}];")
    return "\n".join([*lines, "}"])


def run(args: argparse.Namespace) -> int:
    try:
        report = analyse([Path(raw) for raw in args.roots])
    except (OSError, ValueError, RuntimeError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"rmtool load-plan: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.dot:
        print(_dot(report))
    else:
        for mod in report["mods"]:
            print(f"[{mod['status']}] {mod['id']} {mod['version']}")
        for edge in report["edges"]:
            print(f"{edge['source']} -> {edge['target']} ({_relation(edge)}): {edge['status']}")
        print("Load order: " + (" -> ".join(report["order"]) or "(none)"))
        for message in report["problems"]:
            print(f"  ! {message}")
    return 0 if report["ok"] else 1
