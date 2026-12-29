"""Static dependency graph for a selection of Runtime Mods.

Use the selected SDK's discovery, INI and version helpers in an isolated
interpreter. rmod_list's full analysis also checks unselected siblings and
their entry files, so it cannot describe a proposed set of enabled mods.
"""

from __future__ import annotations

import argparse
import heapq
import json
import os
import re
import runpy
import subprocess
import sys
from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from types import ModuleType

_KINDS = {"dependencies": "required", "optional_dependencies": "optional", "conflicts": "conflict"}
_ID = re.compile(r"[a-zA-Z0-9_.-]{1,48}")


def add_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "deps", help="preflight enabled dependencies, conflicts and load order",
        description="Read mod.ini and enabled.txt only. Select a trusted SDK with --relink or MHGUXX_RELINK.",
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


def _read_mod(directory: Path, enabled: bool, rc: ModuleType) -> tuple[dict, list[dict], list[str]]:
    """Keep repeated declaration lines (a normal INI dictionary loses them)."""
    mid = directory.name
    mod = {"id": mid, "directory": str(directory), "version": "", "enabled": enabled,
           "status": "ready" if enabled else "disabled"}
    try:
        text = (directory / "mod.ini").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return mod, [], [f"cannot read mod.ini: {exc}"] if enabled else []
    sections, errors = rc.parse_ini_sections(text)
    info = sections.get("mod", {})
    mod["version"] = info.get("version", "")
    if not enabled:
        return mod, [], []
    if not _ID.fullmatch(mid) or info.get("id") != mid:
        errors.append(f"missing or mismatched mod id {info.get('id')!r} in {directory}")
    try:
        parsed_version = rc.parse_version(mod["version"])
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
        fields, _ = rc.parse_ini_sections(line)
        for key, value in fields.get("mod", {}).items():
            if value.startswith(("#", ";")):
                value = ""
            if section in _KINDS:
                if key in seen:
                    errors.append(f"duplicate dependency entry {key!r}")
                seen.add(key)
                kind, targets, rng = _KINDS[section], [key], value or "*"
                valid, why = rc.range_valid(rng)
                if not valid:
                    errors.append(f"bad version range {rng!r} for {key}: {why}")
            elif section == "load_order" and key in ("before", "after"):
                kind, targets, rng = key, value.replace(",", " ").split(), ""
            else:
                errors.append(f"unexpected [{section}] key {key!r}")
                continue
            for target in targets:
                if not _ID.fullmatch(target):
                    errors.append(f"bad [{section}] mod id {target!r}")
                edges.append({"source": mid, "target": target, "kind": kind, "range": rng})
    # runtime/runtime_mod.c: RM_MAX_DEPS and RM_MAX_ORDER (per direction).
    if len(seen) > 32 or any(sum(e["kind"] == k for e in edges) > 16 for k in ("before", "after")):
        errors.append("too many declarations (max 32 dependencies and 16 per load-order direction)")
    return mod, edges, errors


def _edge_status(edge: dict, target: dict | None, rc: ModuleType) -> str:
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
        matches = rc.range_matches(target["version"], edge["range"])
    except ValueError:
        return "invalid-range"
    if kind == "conflict":
        return "conflict" if matches else "clear"
    return "ok" if matches else "version-mismatch"


def _resolve(mods: dict[str, dict], edges: list[dict], rc: ModuleType, problems: list[str]) -> list[str]:
    """Propagate required failures first. Optional and ordering edges only wait for pending mods."""
    failures: set[str] = set()
    required_by: dict[str, list[dict]] = defaultdict(list)
    for edge in edges:
        source, target, kind = edge["source"], edge["target"], edge["kind"]
        other = mods.get(target)
        edge["found"] = other["version"] if other else None
        status = _edge_status(edge, other, rc) if mods[source]["status"] == "ready" else "invalid-source"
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


def _analyse(sdk: Path, roots: list[Path]) -> dict:
    tools = runpy.run_path(str(sdk))
    rc = tools.get("rc")
    helpers = ("parse_ini_sections", "parse_version", "range_valid", "range_matches")
    if not callable(tools.get("discover")) or not all(callable(getattr(rc, key, None)) for key in helpers):
        raise ValueError(f"incompatible SDK: need rmod_list.discover and rmod_check version/INI helpers in {sdk.parent}")
    groups: dict[Path, dict[Path, None]] = defaultdict(dict)
    for root in roots:
        if not root.is_dir():
            raise ValueError(f"not a directory: {root}")
        pairs = tools["discover"]([root])
        if not pairs:
            raise ValueError(f"no mod.ini in directory or direct children: {root}")
        for parent, directory in pairs:
            groups[parent][directory] = None

    mods: list[dict] = []
    by_id: dict[str, dict] = {}
    edges: list[dict] = []
    problems: list[str] = []
    for parent, directories in groups.items():
        prefs, off = _preferences(parent)
        for directory in sorted(directories, key=lambda d: prefs.get(d.name, len(prefs))):
            mid = directory.name
            if mid not in prefs and directory not in roots and (mid.startswith(".") or mid == "shared"):
                continue
            mod, declarations, errors = _read_mod(directory, mid not in off, rc)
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
    order = _resolve(by_id, edges, rc, problems)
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
    from .relink import RelinkError, discover_relink

    try:
        explicit = getattr(args, "relink", None) or os.environ.get("MHGUXX_RELINK")
        if not explicit:
            raise ValueError("select a trusted Relink SDK with --relink or MHGUXX_RELINK")
        sdk = discover_relink(explicit).tool_path("list")
        if not sdk.is_file():
            raise ValueError(f"missing SDK tool: {sdk}")
        # Isolate SDK imports from the caller, user site, PYTHONPATH and the mod workspace.
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), str(sdk), *args.roots],
            capture_output=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode:
            raise ValueError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "SDK helper failed")
        report = json.loads(proc.stdout)
    except (RelinkError, OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"rmtool deps: {exc}", file=sys.stderr)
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


if __name__ == "__main__":
    # Internal worker. Only the explicitly selected SDK runs code.
    try:
        roots = [Path(os.path.abspath(Path(raw).expanduser())) for raw in sys.argv[2:]]
        print(json.dumps(_analyse(Path(sys.argv[1]), roots)))
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
