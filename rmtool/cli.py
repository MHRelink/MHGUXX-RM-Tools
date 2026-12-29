"""Command line interface for MHGUXX-RM-Tools (``rmtool``)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from . import apiindex
from .ports import PORTS_SCRIPTS, PortsError, PortsRepo, discover_ports
from .relink import CORE_TOOLS, RelinkError, RelinkRepo, discover_relink

TOOL_VERSION = f"rmtool {__version__}"


# --------------------------------------------------------------------------- helpers


def _print_error(message: str) -> None:
    print(f"rmtool: error: {message}", file=sys.stderr)


def _relink(args: argparse.Namespace) -> RelinkRepo:
    return discover_relink(explicit=getattr(args, "relink", None))


def _ports(args: argparse.Namespace) -> PortsRepo:
    return discover_ports(explicit=getattr(args, "ports", None))


def _run_tool(name: str, args: argparse.Namespace, tool_args: list[str]) -> int:
    try:
        result = _relink(args).run_tool(name, tool_args)
    except (RelinkError, OSError) as exc:
        _print_error(str(exc))
        return 2
    return int(result.returncode)


def _run_ports_tool(name: str, args: argparse.Namespace, tool_args: list[str]) -> int:
    try:
        result = _ports(args).run_tool(name, tool_args)
    except (PortsError, OSError) as exc:
        _print_error(str(exc))
        return 2
    return int(result.returncode)


# --------------------------------------------------------------------------- doctor


def _tool_version(command: str) -> str | None:
    path = shutil.which(command)
    if not path:
        return None
    try:
        proc = subprocess.run([path, "--version"], capture_output=True, encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return path
    first = (proc.stdout or proc.stderr or "").strip().splitlines()
    return first[0][:120] if first else path


def _rust_targets() -> str | None:
    rustup = shutil.which("rustup")
    if not rustup:
        return None
    try:
        proc = subprocess.run([rustup, "target", "list", "--installed"], capture_output=True, encoding="utf-8", errors="replace", timeout=8)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return ", ".join(line.strip() for line in proc.stdout.splitlines() if line.strip()) or "(none)"


def _check(checks: list[dict[str, str]], group: str, name: str, status: str, detail: str) -> None:
    checks.append({"group": group, "name": name, "status": status, "detail": detail})


def cmd_doctor(args: argparse.Namespace) -> int:
    checks: list[dict[str, str]] = []

    py_ok = sys.version_info >= (3, 9)
    _check(checks, "runtime", "Python", "ok" if py_ok else "error",
           f"{sys.version.split()[0]}（需要 >= 3.9）" if not py_ok else sys.version.split()[0])

    git_version = _tool_version("git")
    _check(checks, "toolchain", "git", "ok" if git_version else "warn", git_version or "未找到（仅影响 Relink 版本显示）")

    for command, required in (("rustc", False), ("cargo", False), ("clang", False), ("wamrc", False)):
        version = _tool_version(command)
        if version:
            _check(checks, "toolchain", command, "ok", version)
        else:
            _check(checks, "toolchain", command, "warn" if not required else "error",
                   "未找到（可选：WASM/Native 构建与 AOT 需要）")

    targets = _rust_targets()
    if targets:
        wasm_ok = "wasm32-unknown-unknown" in targets or "wasm32-wasip1" in targets
        _check(checks, "toolchain", "rust targets", "ok" if wasm_ok else "warn",
               targets + ("" if wasm_ok else "（缺少 wasm32-unknown-unknown，Rust WASM 模板需要）"))
    else:
        _check(checks, "toolchain", "rust targets", "warn", "rustup 未找到或无法读取已安装 target")

    try:
        relink = discover_relink(explicit=getattr(args, "relink", None))
    except RelinkError as exc:
        _check(checks, "relink", "checkout", "error", str(exc).splitlines()[0])
    else:
        _check(checks, "relink", "checkout", "ok", str(relink.root))
        _check(checks, "relink", "version", "ok", relink.git_version())
        missing = relink.missing_core_tools()
        if missing:
            _check(checks, "relink", "SDK tools", "error", "缺少: " + ", ".join(f"rmod_{name}.py" for name in missing))
        else:
            _check(checks, "relink", "SDK tools", "ok", ", ".join(f"rmod_{name}.py" for name in CORE_TOOLS))
        if relink.has_doc("docs/RUNTIME-MODS-API.md"):
            _check(checks, "relink", "API docs", "ok", "docs/RUNTIME-MODS-API.md")
        else:
            _check(checks, "relink", "API docs", "error", "缺少 docs/RUNTIME-MODS-API.md")
        if relink.has_doc("docs/RUNTIME-MODS-GUIDE.md"):
            _check(checks, "relink", "guide", "ok", "docs/RUNTIME-MODS-GUIDE.md")
        else:
            _check(checks, "relink", "guide", "warn", "缺少 docs/RUNTIME-MODS-GUIDE.md")
        if relink.has_doc("sdk/runtime-mod/README.md"):
            _check(checks, "relink", "SDK README", "ok", "sdk/runtime-mod/README.md")
        else:
            _check(checks, "relink", "SDK README", "warn", "缺少 sdk/runtime-mod/README.md")

    explicit_ports = bool(getattr(args, "ports", None) or os.environ.get("MHGUXX_MONSTER_PORTS"))
    try:
        ports = discover_ports(explicit=getattr(args, "ports", None))
    except PortsError as exc:
        _check(checks, "ports", "Monster-Ports checkout", "error" if explicit_ports else "warn",
               str(exc).splitlines()[0] + ("" if explicit_ports else "（可选：复用现成 port/registry 工具时需要）"))
    else:
        _check(checks, "ports", "Monster-Ports checkout", "ok", str(ports.root))
        _check(checks, "ports", "version", "ok", _ports_git_version(ports))
        missing_ports = [name for name in ("registry", "build-menu", "build-port", "map-port") if not ports.has_tool(name)]
        if missing_ports:
            _check(checks, "ports", "tools", "warn", "缺少: " + ", ".join(missing_ports))
        else:
            _check(checks, "ports", "tools", "ok", f"{len(ports.available_tools())} tools: " + ", ".join(ports.available_tools()))

    errors = [c for c in checks if c["status"] == "error"]
    ok = not errors
    if args.json:
        import json

        print(json.dumps({"tool": TOOL_VERSION, "ok": ok, "checks": checks}, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    tags = {"ok": "OK", "warn": "WARN", "error": "ERR"}
    for entry in checks:
        print(f"[{tags[entry['status']]:4}] {entry['group']}/{entry['name']}: {entry['detail']}")
    print("doctor: " + ("OK" if ok else f"{len(errors)} error(s)"))
    return 0 if ok else 1


def _ports_git_version(ports: PortsRepo) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(ports.root), "describe", "--tags", "--always", "--dirty"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = (proc.stdout or "").strip()
    return text if proc.returncode == 0 and text else "unknown"


# --------------------------------------------------------------------------- info


def cmd_info(args: argparse.Namespace) -> int:
    import json

    relink = _relink(args)
    info: dict[str, object] = {
        "tool": TOOL_VERSION,
        "relink": {
            "root": str(relink.root),
            "version": relink.git_version(),
            "tools": {name: relink.has_tool(name) for name in CORE_TOOLS},
            "api": apiindex.stats(relink),
        },
        "ports": None,
    }
    try:
        ports = discover_ports(explicit=getattr(args, "ports", None))
    except PortsError:
        ports = None
    if ports is not None:
        info["ports"] = {
            "root": str(ports.root),
            "version": _ports_git_version(ports),
            "tools": ports.available_tools(),
        }
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    r = info["relink"]
    assert isinstance(r, dict)
    print(f"{TOOL_VERSION}")
    print(f"relink: {r['root']}  ({r['version']})")
    print("  tools:  " + ", ".join(f"{name}={'yes' if ok else 'no'}" for name, ok in r["tools"].items()))
    api = r["api"]
    assert isinstance(api, dict)
    print(f"  API:    {api['files']} files, {api['lines']} lines ({api['docs']} docs, {api['doc_lines']} lines)")
    p = info["ports"]
    if isinstance(p, dict):
        print(f"ports:  {p['root']}  ({p['version']})")
        print(f"  tools:  {len(p['tools'])}: {', '.join(p['tools'])}")
    else:
        print("ports:  (未找到 MHGUXX-Monster-Ports；可选，复用 port/registry 工具时需要)")
    return 0


# --------------------------------------------------------------------------- Relink SDK commands


def cmd_new(args: argparse.Namespace) -> int:
    tool_args = [args.mod_id, "--kind", args.kind]
    if args.dest:
        tool_args += ["--dest", args.dest]
    if args.name:
        tool_args += ["--name", args.name]
    if args.author:
        tool_args += ["--author", args.author]
    if args.description:
        tool_args += ["--description", args.description]
    return _run_tool("new", args, tool_args)


def cmd_list(args: argparse.Namespace) -> int:
    tool_args: list[str] = []
    if args.json:
        tool_args.append("--json")
    if args.check:
        tool_args.append("--check")
    tool_args += list(args.roots)
    return _run_tool("list", args, tool_args)


def cmd_check(args: argparse.Namespace) -> int:
    tool_args = (["-q"] if args.quiet else []) + list(args.targets)
    return _run_tool("check", args, tool_args)


def cmd_audit(args: argparse.Namespace) -> int:
    tool_args = (["--json"] if args.json else []) + list(args.targets)
    return _run_tool("audit", args, tool_args)


def cmd_pack(args: argparse.Namespace) -> int:
    tool_args = list(args.pack_args)
    if not tool_args:
        tool_args = ["--help"]
    return _run_tool("pack", args, tool_args)


def cmd_api(args: argparse.Namespace) -> int:
    import json

    repo = _relink(args)
    query = " ".join(args.query).strip()
    if not query:
        items = apiindex.headings(repo)
        if args.json:
            print(json.dumps({"tool": TOOL_VERSION, "query": "", "count": len(items), "matches": items}, ensure_ascii=False, indent=2))
            return 0
        print(f"API headings ({apiindex.API_DOC_REL}):")
        for item in items:
            print(f"{item['file']}:{item['line']}: {item['text']}")
        return 0
    matches = apiindex.search(repo, query, limit=args.limit)
    if args.json:
        print(json.dumps({"tool": TOOL_VERSION, "query": query, "count": len(matches), "matches": matches}, ensure_ascii=False, indent=2))
        return 0 if matches else 1
    for item in matches:
        print(f"{item['file']}:{item['line']}: {item['text']}")
    if not matches:
        print(f"rmtool: no matches for {query!r} in RM API docs/SDK/examples", file=sys.stderr)
        return 1
    return 0


# --------------------------------------------------------------------------- Monster-Ports commands


def cmd_ports_info(args: argparse.Namespace) -> int:
    import json

    ports = _ports(args)
    info = {
        "root": str(ports.root),
        "version": _ports_git_version(ports),
        "tools": ports.available_tools(),
    }
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    print(f"Monster-Ports: {ports.root}  ({info['version']})")
    print("tools: " + ", ".join(info["tools"]))
    for name in info["tools"]:
        print(f"  {name:12} tools/{PORTS_SCRIPTS[name]}")
    return 0


def cmd_ports_registry(action: str):
    def run(args: argparse.Namespace) -> int:
        return _run_ports_tool("registry", args, [action, *args.args])

    return run


def cmd_ports_tool(name: str):
    def run(args: argparse.Namespace) -> int:
        return _run_ports_tool(name, args, list(args.args))

    return run


def cmd_ports_run(args: argparse.Namespace) -> int:
    try:
        ports = _ports(args)
        path = ports.tool_path(args.tool)
    except PortsError as exc:
        _print_error(str(exc))
        print("available: " + ", ".join(PORTS_SCRIPTS), file=sys.stderr)
        return 2
    if not path.is_file():
        _print_error(f"Monster-Ports 检出缺少 tools/{path.name}：{ports.root}")
        return 2
    try:
        result = ports.run_tool(args.tool, list(args.args))
    except (PortsError, OSError) as exc:
        _print_error(str(exc))
        return 2
    return int(result.returncode)


# --------------------------------------------------------------------------- parser


def _add_common_ports(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--ports",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="MHGUXX-Monster-Ports checkout (default: MHGUXX_MONSTER_PORTS, cwd, sibling)",
    )


def _add_common_relink(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--relink",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="MHGUXX-Relink checkout (default: MHGUXX_RELINK, cwd, sibling)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rmtool",
        description="MHGUXX-Relink Runtime Mods (RM API) authoring tools. RM-only: no Forge, no game data.",
    )
    parser.add_argument("--relink", metavar="PATH", help="MHGUXX-Relink checkout (or MHGUXX_RELINK / cwd / sibling)")
    parser.add_argument("--ports", metavar="PATH", help="MHGUXX-Monster-Ports checkout (or MHGUXX_MONSTER_PORTS / cwd / sibling)")
    parser.add_argument("--version", action="version", version=TOOL_VERSION)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("doctor", help="check Python/Relink/SDK/Monster-Ports/toolchains")
    _add_common_relink(p)
    _add_common_ports(p)
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("info", help="show Relink and Monster-Ports checkout/tool info")
    _add_common_relink(p)
    _add_common_ports(p)
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("new", help="scaffold a Runtime Mod (delegates to Relink rmod_new.py)")
    _add_common_relink(p)
    p.add_argument("mod_id", metavar="MOD_ID", help="mod id (directory name / [mod] id)")
    p.add_argument("--kind", choices=("lua", "native", "wasm"), required=True, help="starter kind")
    p.add_argument("--dest", metavar="DIR", help="destination root (upstream: rmod_new.py --dest)")
    p.add_argument("--name", help="display name")
    p.add_argument("--author", help="author metadata")
    p.add_argument("--description", help="description metadata")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("list", help="list installed Runtime Mods (delegates to rmod_list.py)")
    _add_common_relink(p)
    p.add_argument("--json", action="store_true", help="JSON output (upstream)")
    p.add_argument("--check", action="store_true", help="non-zero exit on problems (upstream)")
    p.add_argument("roots", nargs="*", metavar="ROOT", help="mod directories / roots (default: upstream)")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("check", help="static RM check (delegates to rmod_check.py)")
    _add_common_relink(p)
    p.add_argument("-q", "--quiet", action="store_true", help="quiet mode (upstream -q)")
    p.add_argument("targets", nargs="+", metavar="MOD_DIR", help="mod directory/directories")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("audit", help="risk/audit report (delegates to rmod_audit.py)")
    _add_common_relink(p)
    p.add_argument("--json", action="store_true", help="JSON report (upstream)")
    p.add_argument("targets", nargs="+", metavar="MOD_DIR", help="mod directory/directories")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("pack", help="pack/sign/verify/index/install (rmod_pack.py arguments are passed through)")
    _add_common_relink(p)
    p.set_defaults(func=cmd_pack)

    p = sub.add_parser("api", help="search RM API docs / SDK / examples (read-only)")
    _add_common_relink(p)
    p.add_argument("--limit", type=int, default=80, help="maximum matches (default 80)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("query", nargs="*", metavar="TERM", help="search terms (all must match; no terms = API headings)")
    p.set_defaults(func=cmd_api)

    # Monster-Ports existing tools (vertical builders stay in MHGUXX-Monster-Ports).
    ports = sub.add_parser("ports", help="reuse existing MHGUXX-Monster-Ports tools (registry/builders)")
    _add_common_ports(ports)
    ports.set_defaults(func=cmd_ports_info)
    psub = ports.add_subparsers(dest="ports_command", metavar="ACTION")

    p = psub.add_parser("info", help="show Monster-Ports checkout and available tools")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_ports_info)

    p = psub.add_parser("list", help="registry.py list")
    p.set_defaults(func=cmd_ports_registry("list"))

    p = psub.add_parser("check", help="registry.py check [--mods DIR] [--base REF]")
    p.set_defaults(func=cmd_ports_registry("check"))

    p = psub.add_parser("render", help="registry.py render --out FILE")
    p.set_defaults(func=cmd_ports_registry("render"))

    p = psub.add_parser("reserve", help="registry.py reserve ...")
    p.set_defaults(func=cmd_ports_registry("reserve"))

    p = psub.add_parser("build", help="build a monster port RM mod (build_port.py ...)")
    p.set_defaults(func=cmd_ports_tool("build-port"))

    p = psub.add_parser("menu", help="build the Pub menu RM mod (build_menu.py ...)")
    p.set_defaults(func=cmd_ports_tool("build-menu"))

    p = psub.add_parser("map-port", help="convert a Hub quest to another map (map_port.py ...)")
    p.set_defaults(func=cmd_ports_tool("map-port"))

    p = psub.add_parser("run", help="run any Monster-Ports tool (registry/build_menu/build_port/map_port/...)")
    p.add_argument("tool", metavar="TOOL", help="tool name: " + ", ".join(PORTS_SCRIPTS))
    p.set_defaults(func=cmd_ports_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, extras = parser.parse_known_args(argv)
    if extras:
        # Raw passthrough commands collect unknown tokens in their original order:
        # ``pack`` forwards to rmod_pack.py; ``ports <action>`` forwards the rest
        # to the selected Monster-Ports tool.
        raw_attr: str | None = None
        if getattr(args, "command", None) == "pack":
            raw_attr = "pack_args"
        elif getattr(args, "command", None) == "ports" and getattr(args, "ports_command", None):
            raw_attr = "args"
        if raw_attr is None:
            parser.error("unrecognized arguments: " + " ".join(extras))
        setattr(args, raw_attr, list(extras))
    if getattr(args, "command", None) == "pack" and not getattr(args, "pack_args", None):
        args.pack_args = []
    if getattr(args, "command", None) == "ports" and getattr(args, "ports_command", None) and not hasattr(args, "args"):
        args.args = []
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except (RelinkError, PortsError) as exc:
        _print_error(str(exc))
        return 2
    except KeyboardInterrupt:
        return 130
