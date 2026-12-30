"""Static dependency graph for a selection of Runtime Mods.

Share manifest parsing and runtime-compatible version matching with deps.
Plan a specific set of enabled mods across roots without loading any SDK
scripts, executing mod code, or including siblings the caller didn't select.

Manifest tiers mirror the loader (``runtime/runtime_mod.c`` and
``docs/evidence/2026-12-30-loader-deps-diagnostics.md`` in MHGUXX-Relink):
``[dependencies]`` (required), ``[optional_dependencies]`` (present must
match), ``[conflicts]`` (hard), ``[recommends]`` / ``[suggests]`` /
``[soft_conflicts]`` (advisory only; never fail), and ``[mod] provides``
aliases used by every dependency/conflict/advisory section and
``[load_order] after/before``.  Exact mod ids win over aliases; a name with no
exact id resolves to every provider of that alias.  Ordering and failure
propagation follow the loader wait model: after/before wait for all resolved
targets, required/optional wait until at least one matching provider is ready.
Hard problems go to ``problems`` (exit 1); advisory findings go to
``advisories`` and never change ``ok`` / exit code.  Cycles report all pending
participants and their resolved edges (``a requires b; b requires a``).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

from . import deps

_KINDS = {
    "dependencies": "required",
    "optional_dependencies": "optional",
    "conflicts": "conflict",
    "recommends": "recommends",
    "suggests": "suggests",
    "soft_conflicts": "soft_conflicts",
}
_ADVISORY_KINDS = ("recommends", "suggests", "soft_conflicts")
_EXPECTED_SECTIONS = {"mod", "load_order", *_KINDS}


def add_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "load-plan", help="preflight enabled dependencies, conflicts and load order",
        description=(
            "Read mod.ini and enabled.txt only. No Relink checkout required. "
            "Supports [dependencies], [optional_dependencies], [conflicts], [recommends], "
            "[suggests], [soft_conflicts], [mod] provides aliases and [load_order]; "
            "advisory tiers never fail the plan."
        ),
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


def _provides_errors(mod_id: str, meta: dict[str, str]) -> tuple[list[str], list[str]]:
    """Validate ``[mod] provides`` like the loader/rmod_check; return (aliases, errors)."""
    errors: list[str] = []
    aliases: list[str] = []
    if "provides" not in meta:
        return aliases, errors
    raw = meta.get("provides", "")
    tokens = [tok for tok in re.split(r"[,\s]+", raw.strip()) if tok]
    if not tokens:
        errors.append("[mod] provides is empty")
        return aliases, errors
    if len(tokens) > deps.MAX_PROVIDES:
        errors.append(f"too many [mod] provides aliases ({len(tokens)}; max {deps.MAX_PROVIDES})")
    seen: set[str] = set()
    for tok in tokens:
        if not deps.MOD_ID_RE.fullmatch(tok):
            errors.append(f"[mod] provides has bad alias '{tok}' (use [A-Za-z0-9._-], up to 48 chars)")
            continue
        if tok in seen:
            errors.append(f"[mod] provides has duplicate alias '{tok}'")
            continue
        seen.add(tok)
        if tok == mod_id:
            errors.append(f"[mod] provides alias '{tok}' duplicates mod id")
            continue
        aliases.append(tok)
    return aliases, errors


def _read_mod(directory: Path, enabled: bool) -> tuple[dict, list[dict], list[str]]:
    """Parse one mod manifest; return ``(mod, edges, errors)``.

    Keeps every declaration line (a plain INI dictionary would lose duplicate
    targets, which must be reported as errors).
    """
    mid = directory.name
    mod = {
        "id": mid,
        "directory": str(directory),
        "version": "",
        "enabled": enabled,
        "status": "ready" if enabled else "disabled",
        "provides": [],
    }
    try:
        text = (directory / "mod.ini").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return mod, [], [f"cannot read mod.ini: {exc}"] if enabled else []
    sections, parse_problems, dep_lines = deps._parse_ini(text)
    info = sections.get("mod", {})
    mod["version"] = info.get("version", "")
    mod["provides"], provide_errors = _provides_errors(mid, info)
    errors: list[str] = list(parse_problems) + provide_errors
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
    for section in sections:
        if section not in _EXPECTED_SECTIONS:
            errors.append(f"unknown section [{section}]")
    load_order = sections.get("load_order", {})
    for key in load_order:
        if key not in ("after", "before"):
            errors.append(f"unexpected [load_order] key {key!r}")

    edges: list[dict] = []
    seen: set[str] = set()
    for section, target, value in dep_lines:
        kind = _KINDS[section]
        rng = value or "*"
        if not deps.MOD_ID_RE.fullmatch(target):
            errors.append(f"bad [{section}] mod id {target!r}")
            continue
        if target in seen:
            errors.append(f"duplicate dependency entry {target!r} (also in an earlier dependency/conflict/advisory section)")
            continue
        seen.add(target)
        # Keep the declaration in the report even with a bad range: the mod is
        # invalid and its edges get status "invalid-source" (historical shape).
        edges.append({"source": mid, "target": target, "kind": kind, "range": rng})
        valid, why = deps.range_valid(rng)
        if not valid:
            errors.append(f"bad version range {rng!r} for {target}: {why}")
    # [load_order] lines are read in file order: repeated after/before keys are
    # allowed and each line contributes targets (an INI dict would lose them).
    load_order_items: list[tuple[str, str]] = []
    section = "mod"
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if section != "load_order" or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = deps._INLINE_COMMENT_RE.split(value.strip(), maxsplit=1)[0].strip()
        if key in ("after", "before"):
            load_order_items.append((key, value))
    order_counts = {"after": 0, "before": 0}
    for key, value in load_order_items:
        for target in (tok for tok in re.split(r"[,\s]+", value) if tok):
            order_counts[key] += 1
            if not deps.MOD_ID_RE.fullmatch(target):
                errors.append(f"bad [load_order] mod id {target!r}")
                continue
            edges.append({"source": mid, "target": target, "kind": key, "range": ""})
    # runtime/runtime_mod.c: RM_MAX_DEPS shared by the six tiers and RM_MAX_ORDER per direction.
    if len(seen) > 32 or order_counts["after"] > 16 or order_counts["before"] > 16:
        errors.append("too many declarations (max 32 dependencies and 16 per load-order direction)")
    return mod, edges, errors


def _target_state(source: dict, target: dict, kind: str, rng: str) -> str:
    """State of one resolved candidate target for a declaration kind."""
    if target is source:
        return "ignored" if kind in ("after", "before") else "self"
    if target["status"] != "ready":
        return target["status"]  # disabled | invalid | failed | blocked
    if kind in ("after", "before"):
        return "ok"
    try:
        matches = deps.range_matches(target["version"], rng)
    except ValueError:
        return "invalid-range"
    if kind in ("conflict", "soft_conflicts"):
        return "conflict" if matches else "clear"
    return "ok" if matches else "version-mismatch"


def _describe(edge: dict) -> str:
    """Suffix for a diagnostic: exact targets show the found version, aliases show providers."""
    providers = edge.get("providers")
    if edge.get("alias") and isinstance(providers, list) and providers:
        return f" (providers {', '.join(providers)})"
    found = edge.get("found")
    return f" (found {found})" if found else ""


def _resolve(
    mods: dict[str, dict],
    edges: list[dict],
    problems: list[str],
    advisories: list[str],
) -> list[str]:
    """Evaluate hard/ordering declarations, propagate failures, compute order.

    Advisory edges are evaluated afterwards against the final statuses and only
    append to *advisories* (never *problems* / *ok*).
    """
    alias_providers: dict[str, list[dict]] = {}
    for mod in mods.values():
        for alias in mod.get("provides", []):
            alias_providers.setdefault(alias, []).append(mod)

    def resolve(source: dict, name: str) -> tuple[bool, list[dict]]:
        """Resolve *name* to ``(is_alias, candidates)``; exact ids win."""
        if name == source["id"]:
            return False, [source]
        if name in source.get("provides", []) and name not in mods:
            return True, [source]
        exact = mods.get(name)
        if exact is not None:
            return False, [exact]
        candidates = [provider for provider in alias_providers.get(name, []) if provider is not source]
        return (True, candidates) if candidates else (False, [])

    failed: set[str] = set()

    def hard_failure(source: dict, edge: dict) -> None:
        kind = edge["kind"]
        if kind == "required":
            return edge["status"] != "ok"
        if kind == "optional":
            return edge["status"] in ("version-mismatch", "self", "invalid-range")
        if kind == "conflict":
            return edge["status"] in ("conflict", "self", "version-mismatch", "invalid-range")
        return False

    # ---- pass 1: hard tiers and ordering, mirroring _edge_status/_resolve history
    for edge in edges:
        kind = edge["kind"]
        if kind in _ADVISORY_KINDS:
            continue  # evaluated after final statuses
        source = mods[edge["source"]]
        target_name = edge["target"]
        rng = edge["range"]
        edge.pop("alias", None)
        edge.pop("providers", None)
        edge["found"] = None
        edge["_ok_targets"] = []
        edge["_candidates"] = []
        if source["status"] != "ready":
            edge["status"] = "invalid-source"
            continue
        if target_name == source["id"] and kind in ("after", "before"):
            edge["status"] = "ignored"
            continue
        alias, candidates = resolve(source, target_name)
        if alias:
            edge["alias"] = True
            edge["providers"] = [f"{p['id']} {p['version'] or '?'}" for p in candidates]
        if not candidates:
            edge["status"] = "missing" if kind == "required" else "absent"
        else:
            edge["found"] = candidates[0]["version"] or None
            edge["_candidates"] = [p["id"] for p in candidates]
            states = [(candidate, _target_state(source, candidate, kind, rng)) for candidate in candidates]
            if kind in ("required", "optional"):
                ok_targets = [candidate["id"] for candidate, state in states if state == "ok"]
                edge["_ok_targets"] = ok_targets
                if ok_targets:
                    edge["status"] = "ok"
                    matching = next(candidate for candidate, state in states if state == "ok")
                    edge["found"] = matching["version"] or None
                elif any(state == "version-mismatch" for _c, state in states):
                    edge["status"] = "version-mismatch"
                elif any(state == "invalid-range" for _c, state in states):
                    edge["status"] = "invalid-range"
                elif any(state == "self" for _c, state in states):
                    edge["status"] = "self"
                elif any(state == "disabled" for _c, state in states):
                    edge["status"] = "disabled"
                elif any(state == "invalid" for _c, state in states):
                    edge["status"] = "invalid"
                else:
                    edge["status"] = "missing"
            elif kind == "conflict":
                if any(state == "conflict" for _c, state in states):
                    edge["status"] = "conflict"
                elif any(state == "clear" for _c, state in states):
                    edge["status"] = "clear"
                elif any(state == "disabled" for _c, state in states):
                    edge["status"] = "disabled"
                elif any(state == "invalid" for _c, state in states):
                    edge["status"] = "invalid"
                elif any(state == "self" for _c, state in states):
                    edge["status"] = "self"
                else:
                    edge["status"] = "absent"
            else:  # after / before
                ok_targets = [candidate["id"] for candidate, state in states if state == "ok"]
                if ok_targets:
                    edge["status"] = "ok"
                    edge["_ok_targets"] = ok_targets
                else:
                    for preference in ("disabled", "invalid", "failed", "blocked", "invalid-range", "self"):
                        if any(state == preference for _c, state in states):
                            edge["status"] = preference
                            break
                    else:
                        edge["status"] = "absent"
        if hard_failure(source, edge):
            failed.add(source["id"])
            label = f"alias '{target_name}'" if edge.get("alias") else target_name
            problems.append(f"{source['id']}: {kind} {label} {rng}: {edge['status']}{_describe(edge)}")

    # ---- propagate required failures: a required edge is satisfied if any
    # matching provider loads; it fails only when every matching provider failed.
    changed = True
    while changed:
        changed = False
        for edge in edges:
            if edge["kind"] != "required" or edge["status"] != "ok":
                continue
            source_id = edge["source"]
            if source_id in failed:
                continue
            targets = edge.get("_ok_targets") or []
            if targets and all(target in failed for target in targets):
                failed.add(source_id)
                changed = True
                if edge.get("alias"):
                    problems.append(
                        f"{source_id}: required alias '{edge['target']}' failed "
                        f"(all providers failed: {', '.join(targets)})"
                    )
                else:
                    problems.append(f"{source_id}: required dependency {targets[0]} failed")

    for mid in failed:
        mods[mid]["status"] = "failed"

    # ---- wait model over ready, non-failed mods
    candidates = [mid for mid, mod in mods.items() if mod["status"] == "ready" and mid not in failed]
    candidate_set = set(candidates)
    and_wait: dict[str, set[str]] = {mid: set() for mid in candidates}
    or_groups: dict[str, list[set[str]]] = {mid: [] for mid in candidates}
    waits: dict[str, list[tuple[str, str]]] = {mid: [] for mid in candidates}
    for edge in edges:
        kind = edge["kind"]
        if kind in _ADVISORY_KINDS:
            continue
        source_id = edge["source"]
        target_name = edge["target"]
        if source_id not in candidate_set or edge["status"] != "ok":
            continue
        targets = [target for target in (edge.get("_ok_targets") or []) if target in candidate_set]
        if kind in ("required", "optional"):
            targets = [target for target in targets if target != source_id]
            if not targets:
                continue  # optional provider failed/absent: non-blocking
            or_groups[source_id].append(set(targets))
            verb = "optional" if kind == "optional" else "requires"
            for target in targets:
                desc = (
                    f"{source_id} {verb} alias '{target_name}' -> {target}"
                    if edge.get("alias")
                    else f"{source_id} {verb} {target}"
                )
                waits[source_id].append((target, desc))
        elif kind in ("after", "before"):
            targets = [target for target in targets if target != source_id]
            if not targets:
                continue
            for target in targets:
                desc = (
                    f"{source_id} {kind} alias '{target_name}' -> {target}"
                    if edge.get("alias")
                    else f"{source_id} {kind} {target}"
                )
                if kind == "after":
                    and_wait[source_id].add(target)
                    waits[source_id].append((target, desc))
                else:
                    and_wait[target].add(source_id)
                    waits[target].append((source_id, desc))

    ready: set[str] = set()
    order: list[str] = []
    while True:
        pick: str | None = None
        for mid in candidates:
            if mid in ready:
                continue
            if and_wait[mid] - ready:
                continue
            if any(not (group & ready) for group in or_groups[mid]):
                continue
            pick = mid
            break
        if pick is None:
            break
        ready.add(pick)
        order.append(pick)

    pending = [mid for mid in candidates if mid not in ready]
    for mid in pending:
        mods[mid]["status"] = "blocked"
    if pending:
        pending_set = set(pending)
        cycle_edges: list[str] = []
        for mid in pending:
            descs = [desc for target, desc in waits.get(mid, []) if target in pending_set]
            if not descs:
                for source_id in pending:
                    descs.extend(desc for target, desc in waits.get(source_id, []) if target == mid)
            for desc in descs:
                if desc not in cycle_edges:
                    cycle_edges.append(desc)
        suffix = f" ({'; '.join(cycle_edges)})" if cycle_edges else ""
        problems.append(f"dependency/load-order cycle among: {', '.join(pending)}{suffix}")

    # ---- post-pass: edge statuses for hard/ordering edges whose targets ended
    # up failed/blocked; keep a ready target as "ok" (runtime loads it).
    for edge in edges:
        if edge["kind"] in _ADVISORY_KINDS or edge["status"] != "ok":
            continue
        targets = edge.get("_ok_targets") or []
        if not targets:
            continue
        statuses = [mods[target]["status"] for target in targets]
        if any(status == "ready" for status in statuses):
            continue
        if any(status == "blocked" for status in statuses):
            edge["status"] = "blocked"
        elif any(status == "failed" for status in statuses):
            edge["status"] = "failed"
        else:
            edge["status"] = statuses[0]

    # ---- pass 2: advisory edges, evaluated against final statuses.
    for edge in edges:
        kind = edge["kind"]
        if kind not in _ADVISORY_KINDS:
            continue
        source = mods[edge["source"]]
        target_name = edge["target"]
        rng = edge["range"]
        edge.pop("alias", None)
        edge.pop("providers", None)
        edge["found"] = None
        edge["_ok_targets"] = []
        edge["_candidates"] = []
        if source["status"] in ("invalid", "disabled"):
            edge["status"] = "invalid-source"
            continue
        alias, candidates = resolve(source, target_name)
        if alias:
            edge["alias"] = True
            edge["providers"] = [f"{p['id']} {p['version'] or '?'}" for p in candidates]
        label = f"alias '{target_name}'" if alias else target_name
        if not candidates:
            edge["status"] = "missing" if kind in ("recommends", "suggests") else "absent"
        else:
            edge["found"] = candidates[0]["version"] or None
            edge["_candidates"] = [p["id"] for p in candidates]
            states = [(candidate, _target_state(source, candidate, kind, rng)) for candidate in candidates]
            if kind == "soft_conflicts":
                if any(state == "conflict" for _c, state in states):
                    edge["status"] = "soft-conflict"
                elif any(state == "clear" for _c, state in states) or any(state == "ready" for _c, state in states):
                    edge["status"] = "clear"
                elif any(state == "self" for _c, state in states):
                    edge["status"] = "self"
                elif any(state == "disabled" for _c, state in states):
                    edge["status"] = "disabled"
                elif any(state == "invalid" for _c, state in states):
                    edge["status"] = "invalid"
                elif any(state == "failed" for _c, state in states):
                    edge["status"] = "failed"
                else:
                    edge["status"] = "blocked"
            else:
                ok_targets = [candidate["id"] for candidate, state in states if state == "ok"]
                edge["_ok_targets"] = ok_targets
                if ok_targets:
                    edge["status"] = "ok"
                    edge["found"] = next(c["version"] for c, state in states if state == "ok") or None
                elif any(state == "version-mismatch" for _c, state in states):
                    edge["status"] = "version-mismatch"
                elif any(state == "self" for _c, state in states):
                    edge["status"] = "self"
                elif any(state == "disabled" for _c, state in states):
                    edge["status"] = "disabled"
                elif any(state == "invalid" for _c, state in states):
                    edge["status"] = "invalid"
                elif any(state == "failed" for _c, state in states):
                    edge["status"] = "failed"
                elif any(state == "blocked" for _c, state in states):
                    edge["status"] = "blocked"
                else:
                    edge["status"] = "missing"
        # Advisory findings: recommends/suggests unless satisfied; soft conflicts
        # only when active (or an ignored self reference).
        if kind == "soft_conflicts":
            if edge["status"] == "soft-conflict":
                advisories.append(f"{source['id']}: {kind} {label} {rng}: soft-conflict{_describe(edge)}")
            elif edge["status"] == "self":
                advisories.append(f"{source['id']}: {kind} {label} {rng}: self{_describe(edge)} (advisory only)")
        elif edge["status"] != "ok":
            advisories.append(f"{source['id']}: {kind} {label} {rng}: {edge['status']}{_describe(edge)}")

    # Strip internal bookkeeping so the JSON report only contains the documented keys.
    for edge in edges:
        edge.pop("_ok_targets", None)
        edge.pop("_candidates", None)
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
    advisories: list[str] = []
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
    order = _resolve(by_id, edges, problems, advisories)
    aliases: dict[str, list[str]] = {}
    for mod in by_id.values():
        for alias in mod.get("provides", []):
            aliases.setdefault(alias, []).append(mod["id"])
    return {
        "format": 1,
        "ok": not problems,
        "mods": mods,
        "aliases": {alias: aliases[alias] for alias in sorted(aliases)},
        "edges": edges,
        "order": order,
        "advisories": advisories,
        "problems": problems,
    }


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
        if report.get("advisories"):
            print("Advisories:")
            for message in report["advisories"]:
                print(f"  ~ {message}")
        for message in report["problems"]:
            print(f"  ! {message}")
    return 0 if report["ok"] else 1
