"""Command line interface for MHGUXX-RM-Tools (``rmtool``)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__
from . import agent as agent_mod
from . import apiindex
from . import batch
from . import catalog as catalog_mod
from . import ci as ci_mod
from . import coexist as coexist_mod
from . import content as content_mod
from . import load_plan
from . import mh4g
from . import preflight
from . import deps as deps_mod
from . import distribution as distribution_mod
from . import explain as explain_mod
from . import inspect as inspect_mod
from . import locale as locale_mod
from . import ports as ports_mod
from . import presets as presets_mod
from . import release as release_mod
from . import templates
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


def _capture_process_output(func):
    """Run ``func()`` while capturing stdout/stderr at the OS descriptor level.

    Python-level ``redirect_stdout`` misses child processes (upstream SDK tools
    inherit file descriptor 1/2), so the ``--json`` modes of ``new`` and
    ``content new`` capture the descriptors instead and emit one clean JSON
    document after restoring them.  Returns ``(value, stdout_text, stderr_text)``.
    """
    sys.stdout.flush()
    sys.stderr.flush()
    saved_out, saved_err = os.dup(1), os.dup(2)
    try:
        with tempfile.TemporaryFile(mode="w+b") as out_file, tempfile.TemporaryFile(mode="w+b") as err_file:
            error: BaseException | None = None
            try:
                os.dup2(out_file.fileno(), 1)
                os.dup2(err_file.fileno(), 2)
                try:
                    value = func()
                finally:
                    try:
                        sys.stdout.flush()
                        sys.stderr.flush()
                    except (OSError, ValueError):
                        pass
                    os.dup2(saved_out, 1)
                    os.dup2(saved_err, 2)
            except BaseException as exc:  # restore descriptors before re-raising
                error = exc
            out_file.seek(0)
            err_file.seek(0)
            stdout = out_file.read().decode("utf-8", errors="replace")
            stderr = err_file.read().decode("utf-8", errors="replace")
            if error is not None:
                raise error
            return value, stdout, stderr
    finally:
        os.close(saved_out)
        os.close(saved_err)


def _error_lines(text: str, limit: int = 5) -> list[str]:
    """First few non-empty error lines, without the ``rmtool: error:`` prefix."""
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("rmtool: error: "):
            line = line[len("rmtool: error: "):]
        if line:
            lines.append(line)
        if len(lines) >= limit:
            break
    return lines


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


def cmd_templates(args: argparse.Namespace) -> int:
    repo = _relink(args)
    rows = templates.gallery(repo, args.kind)
    if args.json:
        print(json.dumps({"sdk": str(repo.sdk_dir), "templates": rows}, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            if not row["available"]:
                status = "missing " + ", ".join(row["missing"])
            elif not row["sources"]:
                status = "ready (local)"
            else:
                status = "ready"
            print(f"{row['name']:16} {row['kind']:7} {row['description']} [{status}]")
        print("Create: rmtool new MOD_ID --template NAME --dest DIR")
        print("Local templates (lua-provider, lua-consumer, lua-controller) need no upstream example inputs; they still run rmod_check.")
    return 0


def cmd_new(args: argparse.Namespace) -> int:
    if getattr(args, "json", False):
        return _cmd_new_json(args)
    abi = 18 if getattr(args, "v18", False) else getattr(args, "abi", None)
    try:
        return templates.create(
            _relink(args),
            args.mod_id,
            template=args.template,
            kind=args.kind,
            abi=abi,
            dest=args.dest,
            name=args.name,
            author=args.author,
            description=args.description,
        )
    except (templates.TemplateError, OSError, UnicodeError) as exc:
        _print_error(str(exc))
        return 2


def _cmd_new_json(args: argparse.Namespace) -> int:
    """Additive ``rmtool new --json`` report (used by the agent ``new`` tool)."""
    template = args.template or args.kind
    abi = 18 if getattr(args, "v18", False) else getattr(args, "abi", None)
    try:
        repo = _relink(args)
        code, out, err = _capture_process_output(
            lambda: templates.create(
                repo,
                args.mod_id,
                template=args.template,
                kind=args.kind,
                abi=abi,
                dest=args.dest,
                name=args.name,
                author=args.author,
                description=args.description,
            )
        )
    except (RelinkError, templates.TemplateError, OSError, UnicodeError) as exc:
        payload = {
            "tool": TOOL_VERSION,
            "command": "new",
            "ok": False,
            "returncode": 2,
            "mod_id": args.mod_id,
            "dest": args.dest,
            "template": template,
            "errors": [str(exc)],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2
    code = int(code)
    payload: dict[str, object] = {
        "tool": TOOL_VERSION,
        "command": "new",
        "ok": code == 0,
        "returncode": code,
        "mod_id": args.mod_id,
        "dest": args.dest or ".",
        "template": template,
    }
    detail = out.strip()
    if detail:
        payload["output"] = detail
    if err.strip():
        payload["stderr"] = err.strip()
    if code != 0:
        payload["errors"] = _error_lines(err or out) or [f"rmtool new failed with exit code {code}"]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return code


def cmd_list(args: argparse.Namespace) -> int:
    tool_args: list[str] = []
    if args.json:
        tool_args.append("--json")
    if args.check:
        tool_args.append("--check")
    tool_args += list(args.roots)
    return _run_tool("list", args, tool_args)


def _parse_check_json(text: str) -> list[dict[str, object]]:
    """Parse rmod_check.py's human output into per-target errors/warnings."""
    return release_mod.parse_check_json(text)


def cmd_check(args: argparse.Namespace) -> int:
    tool_args = (["-q"] if args.quiet else []) + list(args.targets)
    if not args.json:
        return _run_tool("check", args, tool_args)
    repo = _relink(args)
    proc = repo.run_tool("check", tool_args, capture=True)
    results = _parse_check_json(proc.stdout or "")
    for result in results:
        messages = list(result["errors"]) + list(result["warnings"])
        result["hints"] = explain_mod.check_hints(messages)
    payload = {
        "tool": TOOL_VERSION,
        "command": "check",
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "targets": list(args.targets),
        "results": results,
        "stdout": proc.stdout or "",
        "stderr": proc.stderr or "",
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return int(proc.returncode)


def cmd_audit(args: argparse.Namespace) -> int:
    tool_args = (["--json"] if args.json else []) + list(args.targets)
    return _run_tool("audit", args, tool_args)


def cmd_compat_report(args: argparse.Namespace) -> int:
    tool_args = list(getattr(args, "compat_args", [])) or ["--help"]
    return _run_tool("compat", args, tool_args)


def cmd_identity(args: argparse.Namespace) -> int:
    tool_args = list(getattr(args, "identity_args", [])) or ["--help"]
    return _run_tool("identity", args, tool_args)


def cmd_pack(args: argparse.Namespace) -> int:
    tool_args = list(args.pack_args)
    if not tool_args:
        tool_args = ["--help"]
    if not getattr(args, "json", False):
        return _run_tool("pack", args, tool_args)
    # Additive ``rmtool pack --json``: capture the upstream rmod_pack.py run and
    # print one JSON report instead of forwarding raw upstream text.  Without
    # ``--json`` the historical passthrough behaviour is unchanged.
    try:
        proc = _relink(args).run_tool("pack", tool_args, capture=True)
    except (RelinkError, OSError) as exc:
        payload = {
            "tool": TOOL_VERSION,
            "command": "pack",
            "ok": False,
            "returncode": 2,
            "stdout": "",
            "stderr": str(exc),
            "errors": [str(exc)],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2
    code = int(proc.returncode)
    payload: dict[str, object] = {
        "tool": TOOL_VERSION,
        "command": "pack",
        "ok": code == 0,
        "returncode": code,
        "stdout": proc.stdout or "",
        "stderr": proc.stderr or "",
    }
    if code != 0:
        payload["errors"] = _error_lines(proc.stderr or proc.stdout or "") or [f"rmtool pack failed with exit code {code}"]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return code


# --------------------------------------------------------------------------- release pipeline (M4)


def cmd_release(args: argparse.Namespace) -> int:
    return release_mod.run(args, _relink)


def cmd_index(args: argparse.Namespace) -> int:
    return distribution_mod.run_index(args, _relink)


def cmd_install(args: argparse.Namespace) -> int:
    return distribution_mod.run_install(args, _relink)


def cmd_index_verify(args: argparse.Namespace) -> int:
    return distribution_mod.run_index_verify(args)


# --------------------------------------------------------------------------- author CI workflow (M4)


def cmd_ci_init(args: argparse.Namespace) -> int:
    return ci_mod.run(args)


def cmd_ci_keys(args: argparse.Namespace) -> int:
    return ci_mod.run_keys(args)


def cmd_ci_secrets(args: argparse.Namespace) -> int:
    return ci_mod.run_secrets(args)


def _api_section_match(relative: str, section: str | None) -> bool:
    """Return True when an API search hit in *relative* belongs to *section*.

    ``section`` is ``docs``, ``sdk``, ``examples``, ``all`` or a path prefix
    (e.g. ``docs/RUNTIME-MODS-API.md``, ``sdk/runtime-mod/lib``).  ``None``
    matches everything, preserving the historical behaviour of ``rmtool api``.
    """
    if section is None:
        return True
    token = str(section).strip().replace("\\", "/").strip("/")
    if not token or token.lower() == "all":
        return True
    rel = relative.replace("\\", "/")
    low = token.lower()
    if low in ("docs", "doc", "documentation"):
        return rel.startswith("docs/")
    if low == "sdk":
        return rel.startswith("sdk/")
    if low == "examples":
        return "/examples/" in rel or rel.startswith("examples/")
    return rel == token or rel.startswith(token.rstrip("/") + "/")


def cmd_api(args: argparse.Namespace) -> int:
    import json

    repo = _relink(args)
    query = " ".join(args.query).strip()
    section = getattr(args, "section", None)
    if not query:
        items = apiindex.headings(repo)
        if section is not None:
            items = [item for item in items if _api_section_match(str(item["file"]), section)]
        if args.json:
            payload: dict[str, object] = {"tool": TOOL_VERSION, "query": "", "count": len(items), "matches": items}
            if section is not None:
                payload["section"] = section
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        print(f"API headings ({apiindex.API_DOC_REL}):")
        for item in items:
            print(f"{item['file']}:{item['line']}: {item['text']}")
        return 0
    # With --section the raw match limit is applied after filtering so the
    # requested number of in-section matches is returned when available.
    search_limit = args.limit if section is None else max(args.limit * 1000, args.limit)
    matches = apiindex.search(repo, query, limit=search_limit)
    if section is not None:
        matches = [item for item in matches if _api_section_match(str(item["file"]), section)][: args.limit]
    if args.json:
        payload = {"tool": TOOL_VERSION, "query": query, "count": len(matches), "matches": matches}
        if section is not None:
            payload["section"] = section
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if matches else 1
    for item in matches:
        print(f"{item['file']}:{item['line']}: {item['text']}")
    if not matches:
        print(f"rmtool: no matches for {query!r} in RM API docs/SDK/examples", file=sys.stderr)
        return 1
    return 0


# --------------------------------------------------------------------------- RM API catalog


def cmd_catalog(args: argparse.Namespace) -> int:
    repo = _relink(args)
    try:
        data = catalog_mod.build_catalog(repo, args.sections or None)
    except ValueError as exc:
        _print_error(str(exc))
        print("available sections: " + ", ".join(catalog_mod.SECTIONS), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    print(f"{TOOL_VERSION}  relink {data['relink_version']}")
    for section in data["sections"]:
        value = data.get(section)
        if section == "manifest":
            assert isinstance(value, list)
            print(f"manifest keys ({len(value)}):")
            for item in value:
                assert isinstance(item, dict)
                suffix = "  (required)" if item.get("required") else ""
                print(f"  [{item['section']}] {item['key']} = {item['sample']}{suffix}")
        elif section == "wasm_imports":
            assert isinstance(value, list)
            print(f"wasm_imports ({len(value)}):")
            print("  " + ", ".join(str(item["name"]) for item in value))
        elif section == "lua_api":
            assert isinstance(value, list)
            print(f"lua_api ({len(value)}):")
            print("  " + ", ".join(str(item["name"]) for item in value))
        else:
            assert isinstance(value, list)
            print(f"{section} ({len(value)}):")
            print("  " + ", ".join(str(item) for item in value))
    return 0


# --------------------------------------------------------------------------- mod inspection


def cmd_inspect(args: argparse.Namespace) -> int:
    repo = _relink(args)
    data = inspect_mod.inspect_target(repo, args.target)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0 if data.get("ok") else 1
    meta = data.get("meta") or {}
    print(f"target: {data.get('target')}  ok={data.get('ok')}")
    print(f"  id={meta.get('id')} name={meta.get('name')} version={meta.get('version')} kind={meta.get('kind')}")
    checks = data.get("checks") or {}
    if isinstance(checks, dict):
        for kind, info in checks.items():
            if not isinstance(info, dict):
                continue
            if kind == "wasm" and info.get("imports") is not None:
                imports = info.get("imports") or []
                exports = info.get("exports") or []
                print(f"  wasm: {info.get('file')} ({info.get('size', 0)} B, {len(imports)} imports, {len(exports)} exports)")
                print("    exports: " + ", ".join(str(e.get("name")) for e in exports))
                if info.get("unknown_imports"):
                    print("    unknown imports: " + ", ".join(str(x) for x in info["unknown_imports"]))
            elif kind == "native":
                symbol = info.get("symbol_check") or {}
                print(
                    f"  native: {info.get('file')} ({info.get('size', 0)} B, format={info.get('format')}, "
                    f"rmod_init={symbol.get('rmod_init')}, tool={symbol.get('tool')})"
                )
            elif kind == "lua":
                print(f"  lua: {info.get('entry')} exists={info.get('exists')}")
    for item in data.get("errors") or []:
        print("error: " + str(item))
    for item in data.get("warnings") or []:
        print("warning: " + str(item))
    return 0 if data.get("ok") else 1


# --------------------------------------------------------------------------- content builder (M3)


def _parse_locale_items(items: list[str] | None) -> dict[str, str] | None:
    out: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise content_mod.ContentError(f"locale must be LANG=TEXT: {item!r}")
        lang, text = item.split("=", 1)
        out[lang.strip()] = text
    return out or None


def _auto_int(value: str) -> int:
    try:
        return int(value, 0)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer: {value!r}") from None


def _parse_meta_items(items: list[str] | None) -> dict[str, object] | None:
    """Parse repeatable ``--meta KEY=VALUE`` items (JSON scalars/arrays/objects)."""
    out: dict[str, object] = {}
    for item in items or []:
        if "=" not in item:
            raise content_mod.ContentError(f"--meta must be KEY=VALUE: {item!r}")
        key, raw = item.split("=", 1)
        key = key.strip()
        raw = raw.strip()
        if not key:
            raise content_mod.ContentError(f"--meta has an empty key: {item!r}")
        if key in out:
            raise content_mod.ContentError(f"duplicate --meta key {key!r}")
        out[key] = _parse_meta_value(raw)
    return out or None


def _parse_meta_value(raw: str) -> object:
    lowered = raw.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    try:
        return int(raw, 0)
    except ValueError:
        pass
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _read_json_file(label: str, path: str) -> object:
    try:
        return json.loads(Path(path).expanduser().read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise content_mod.ContentError(f"{label} cannot be read ({path}): {exc}") from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise content_mod.ContentError(f"{label} must be valid JSON ({path}): {exc}") from exc


def _parse_json_arg(label: str, raw: str) -> object:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise content_mod.ContentError(f"{label} must be JSON: {exc}") from exc


def _parse_int_list(label: str, raw: str) -> list[int]:
    tokens = [part.strip() for part in raw.split(",")]
    if any(not token for token in tokens):
        raise content_mod.ContentError(f"{label} has an empty value in comma-separated list: {raw!r}")
    try:
        return [int(token, 0) for token in tokens]
    except ValueError:
        raise content_mod.ContentError(f"{label} must be comma-separated integers: {raw!r}") from None


def _parse_required_species(raw: str) -> int | list[int]:
    values = _parse_int_list("--required-species", raw)
    return values[0] if len(values) == 1 else values


def _parse_name_list(flag: str, raw: str | None) -> list[str] | None:
    """Parse a comma-separated binding-name list (``--effects``/``--traits``)."""
    if raw is None or not raw.strip():
        return None
    tokens = [part.strip() for part in raw.split(",")]
    if any(not token for token in tokens):
        raise content_mod.ContentError(f"{flag} has an empty value in comma-separated list: {raw!r}")
    return tokens


def _parse_unlock(raw: str) -> dict[str, object]:
    token = raw.strip()
    if token in ("always", "locked"):
        return {"kind": token}
    if token.startswith("mirror:"):
        try:
            quest_id = int(token.split(":", 1)[1], 0)
        except ValueError:
            raise content_mod.ContentError("--unlock mirror:<QUEST_ID> requires an integer quest ID") from None
        return {"kind": "mirror", "quest_id": quest_id}
    raise content_mod.ContentError(f"--unlock must be always, locked or mirror:QUEST_ID: {raw!r}")


def cmd_content_new(args: argparse.Namespace) -> int:
    if not getattr(args, "json", False):
        return _content_new_impl(args)
    # Additive ``content new --json`` report (used by the agent ``content_new``
    # tool): capture Python prints and upstream rmod_check output at the fd
    # level, then emit one JSON document.  Without --json behaviour is unchanged.
    try:
        code, out, err = _capture_process_output(lambda: _content_new_impl(args))
    except (RelinkError, OSError, UnicodeError) as exc:
        payload = {
            "tool": TOOL_VERSION,
            "command": "content",
            "action": "new",
            "ok": False,
            "returncode": 2,
            "mod_id": args.mod_id,
            "type": args.type,
            "dest": args.dest,
            "errors": [str(exc)],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2
    code = int(code)
    payload: dict[str, object] = {
        "tool": TOOL_VERSION,
        "command": "content",
        "action": "new",
        "ok": code == 0,
        "returncode": code,
        "mod_id": args.mod_id,
        "type": args.type,
        "dest": args.dest or ".",
    }
    detail = out.strip()
    if detail:
        payload["output"] = detail
    if err.strip():
        payload["stderr"] = err.strip()
    if code != 0:
        payload["errors"] = _error_lines(err or out) or [f"rmtool content new failed with exit code {code}"]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return code


def _content_new_impl(args: argparse.Namespace) -> int:
    try:
        repo = _relink(args)
        name_locales = _parse_locale_items(args.name_locale)
        description_locales = _parse_locale_items(args.description_locale)
        ctype = args.type
        custom = bool(args.custom)
        if custom and ctype != content_mod.STYLE_TYPE:
            raise content_mod.ContentError("--custom is only valid with --type style")
        town_key_arg = args.town_key
        carrier_arg = args.carrier
        npc_arg = bool(args.npc)
        assets_dir_arg = args.assets_dir
        if ctype != content_mod.TOWN_TYPE and (
            town_key_arg is not None or carrier_arg is not None or npc_arg or assets_dir_arg is not None
        ):
            raise content_mod.ContentError(
                "--town-key/--key, --carrier, --npc and --assets-dir are only valid with --type town"
            )
        if ctype == content_mod.TOWN_TYPE:
            if args.native_id is not None:
                raise content_mod.ContentError(
                    "--id is not a native row ID for town: GU assigns a per-session slot from the mod id and local "
                    "town key; use --town-key/--key for the local key"
                )
            if args.content_key is not None:
                raise content_mod.ContentError(
                    "--content-key is not used for town: GU towns have no content key; pass the local key with "
                    "--town-key/--key (full key becomes <mod-id>/<key>)"
                )
            if args.description not in (None, ""):
                raise content_mod.ContentError(
                    "--description is not supported for --type town (GU's towns manifest has no description field)"
                )
            if name_locales or description_locales:
                raise content_mod.ContentError(
                    "--name-locale/--description-locale are not supported for --type town (GU town names are plain "
                    "strings, up to 79 UTF-8 bytes)"
                )
            if args.meta or args.content_id is not None:
                raise content_mod.ContentError(
                    "--meta/--content-id are not supported for --type town (towns have no catalog metadata/content_id; "
                    "GU assigns per-session slots from the mod id + local key)"
                )
            if args.native:
                raise content_mod.ContentError(
                    "--native is not used for --type town: --type town already emits the GU `towns` registration "
                    "batch directly through rm.register_content"
                )
            if args.amulet_file is not None:
                raise content_mod.ContentError("--amulet-file is only valid with --type amulet")
            if args.template is not None or args.preset is not None or args.params is not None:
                raise content_mod.ContentError(
                    "--template/--preset/--params are only valid with --type effect_preset or --type trait_preset"
                )
            if args.effects is not None or args.traits is not None:
                raise content_mod.ContentError("--effects/--traits are only valid with --type armor or --type weapon")
            if any(
                value is not None
                for value in (
                    args.controller, args.controller_input, args.moves_file, args.hunter_arts_file,
                    args.motion_banks, args.sync,
                )
            ):
                raise content_mod.ContentError(
                    "--controller/--controller-input/--moves-file/--hunter-arts-file/--motion-banks/--sync are only "
                    "valid with --type style"
                )
            if any(
                value is not None
                for value in (
                    args.areas, args.map_names, args.quest_id, args.category, args.star, args.group,
                    args.unlock, args.required_species, args.required_map, args.player_start_area,
                )
            ) or args.prowler:
                raise content_mod.ContentError(
                    "--areas/--map-names/--quest-id/--category/--star/--group/--unlock/--required-species/"
                    "--required-map/--player-start-area/--prowler are not valid with --type town"
                )
            if town_key_arg is None:
                raise content_mod.ContentError(
                    "--town-key (or --key) is required for --type town (local key 1..31 bytes of [a-z0-9_-])"
                )
            if carrier_arg is None:
                raise content_mod.ContentError(
                    "--carrier is required for --type town (retail village template 1..4; 1 = Bherna)"
                )
            if args.name is None:
                raise content_mod.ContentError(
                    "--name is required for --type town (nonblank UTF-8 up to 79 bytes without control characters)"
                )
            return content_mod.create_content_mod(
                repo,
                args.mod_id,
                ctype=ctype,
                name=args.name,
                dest=args.dest,
                mod_name=args.mod_name,
                author=args.author,
                mod_description=args.mod_description,
                town_key=town_key_arg,
                carrier=carrier_arg,
                npc=npc_arg,
                assets_dir=assets_dir_arg,
            )
        base: object = args.base
        if ctype == content_mod.STYLE_TYPE and base is None:
            base = None if custom else content_mod.DEFAULT_STYLE_BASE
        moves = None
        if args.moves_file:
            moves = _read_json_file("--moves-file", args.moves_file)
            if not isinstance(moves, list):
                raise content_mod.ContentError("--moves-file must contain a JSON array of move objects")
        hunter_arts = None
        if args.hunter_arts_file:
            hunter_arts = _read_json_file("--hunter-arts-file", args.hunter_arts_file)
            if not isinstance(hunter_arts, list):
                raise content_mod.ContentError("--hunter-arts-file must contain a JSON array of Hunter Art objects")
        metadata = _parse_meta_items(args.meta) or {}
        if args.content_id is not None:
            if "content_id" in metadata:
                raise content_mod.ContentError("content_id given twice (--content-id and --meta content_id=...)")
            metadata["content_id"] = args.content_id
        native_arg = None
        native_id_arg: int | None = args.native_id
        effects_arg = None
        traits_arg = None
        template_arg = None
        preset_arg = None
        params_arg = None
        if ctype == content_mod.AMULET_TYPE:
            native_id_arg = None
            if args.native_id is not None:
                raise content_mod.ContentError(
                    "--id is not a native row ID for amulet: tiers carry their own native tier IDs 11..255 inside "
                    "native.tiers[].id; the content key is only a local label"
                )
            if args.native:
                raise content_mod.ContentError(
                    "--native is not used for amulet: pass --amulet-file FILE with the amulets bundle "
                    "{tiers, skill_pools, slot_pools} (tier IDs live in native.tiers[].id)"
                )
            if args.amulet_file is None:
                raise content_mod.ContentError(
                    "--amulet-file FILE is required for --type amulet (JSON object with tiers/skill_pools/slot_pools)"
                )
            native_arg = _read_json_file("--amulet-file", args.amulet_file)
        elif ctype in content_mod.PRESET_TYPES:
            native_id_arg = None
            if args.native_id is not None:
                raise content_mod.ContentError(
                    f"--id is not used for {ctype}: the preset name is the content key (--content-key/key); "
                    "the native preset row is generated automatically"
                )
            if args.native:
                raise content_mod.ContentError(
                    f"--native is not used for {ctype}: pass --template NAME or --preset NAME (plus optional --params JSON); "
                    "the native preset row is generated automatically"
                )
            template_arg = args.template
            preset_arg = args.preset
            if args.params is not None:
                params_arg = _parse_json_arg("--params", args.params)
                if not isinstance(params_arg, dict):
                    raise content_mod.ContentError("--params must be a JSON object of template parameters")
        else:
            if args.amulet_file is not None:
                raise content_mod.ContentError("--amulet-file is only valid with --type amulet")
            if args.template is not None or args.preset is not None or args.params is not None:
                raise content_mod.ContentError(
                    "--template/--preset/--params are only valid with --type effect_preset or --type trait_preset"
                )
        if ctype in ("armor", "weapon"):
            effects_arg = _parse_name_list("--effects", args.effects)
            traits_arg = _parse_name_list("--traits", args.traits)
        elif args.effects is not None or args.traits is not None:
            if ctype == "item":
                raise content_mod.ContentError(
                    "--effects/--traits are not supported for item: the GU item manifest (`runtime/gu/src/item/manifest.rs` "
                    "`JsonItemEntry`) has `deny_unknown_fields` and no `effects`/`traits` fields, and items are not equipment "
                    "binding targets (`EquipmentTarget` covers weapon/armor); bind presets/templates on a native `armor` or "
                    "`weapon` row instead"
                )
            raise content_mod.ContentError("--effects/--traits are only valid with --type armor or --type weapon")
        if ctype in content_mod.METADATA_TYPES:
            native_id_arg = None
            if args.native:
                if ctype == "map":
                    if args.native_id is None:
                        raise content_mod.ContentError("--id is required for a native map row (28..99)")
                    if args.areas is None:
                        raise content_mod.ContentError("--areas is required for a native map row (1..13)")
                    native_arg = {"id": args.native_id, "areas": args.areas}
                    if args.map_names is not None:
                        native_arg["names"] = _parse_json_arg("--map-names", args.map_names)
                elif ctype == "quest":
                    if args.native_id is not None:
                        raise content_mod.ContentError("--id is not used for quest rows; pass --quest-id for a native quest")
                    if args.quest_id is None:
                        raise content_mod.ContentError("--quest-id is required for a native quest row (>= 10000000)")
                    if args.category is None:
                        raise content_mod.ContentError("--category is required for a native quest row (village|hub|arena|training|special_permit)")
                    if args.star is None:
                        raise content_mod.ContentError("--star is required for a native quest row")
                    if args.group is None:
                        raise content_mod.ContentError("--group is required for a native quest row (three bytes 0..255, e.g. 0,0,0)")
                    native_arg = {
                        "quest_id": args.quest_id,
                        "category": args.category,
                        "star": args.star,
                        "group": _parse_int_list("--group", args.group),
                    }
                    if args.prowler:
                        native_arg["prowler"] = True
                    if args.unlock is not None:
                        native_arg["unlock"] = _parse_unlock(args.unlock)
                    if args.required_species is not None:
                        native_arg["required_species"] = _parse_required_species(args.required_species)
                    if args.required_map is not None:
                        native_arg["required_map"] = args.required_map
                    if args.player_start_area is not None:
                        native_arg["player_start_area"] = args.player_start_area
                elif ctype == "recipe":
                    raise content_mod.ContentError(
                        "native recipes need a native weapon in the same mod; `content new` builds one declaration — "
                        "use `content batch` with a weapon entry + native recipe, or hand-write mhgu.recipe(...)"
                    )
                elif ctype == "monster":
                    raise content_mod.ContentError(
                        "native monster rows are not supported by the builder; only metadata-only monster declarations "
                        "are generated (use mhgu.native_rows / native batches for playable monsters)"
                    )
            else:
                if args.native_id is not None:
                    raise content_mod.ContentError(
                        f"--id is not a native row ID for metadata-only {ctype}; use --content-id for the catalog ID, "
                        "or --native for a native row (map/quest/recipe)"
                    )
                for flag, value in (
                    ("--areas", args.areas), ("--quest-id", args.quest_id), ("--star", args.star),
                    ("--group", args.group), ("--unlock", args.unlock),
                    ("--required-species", args.required_species), ("--required-map", args.required_map),
                    ("--player-start-area", args.player_start_area), ("--map-names", args.map_names),
                ):
                    if value is not None:
                        raise content_mod.ContentError(f"{flag} requires --native (native map/quest row)")
                if args.prowler:
                    raise content_mod.ContentError("--prowler requires --native (native quest row)")
                if args.category is not None:
                    metadata["category"] = args.category
        elif args.native:
            raise content_mod.ContentError(
                "--native is only valid for quest/map/recipe (custom styles use --custom; native recipes require batch)"
            )
        return content_mod.create_content_mod(
            repo,
            args.mod_id,
            ctype=ctype,
            native_id=native_id_arg,
            name=args.name,
            description=args.description,
            name_locales=name_locales,
            description_locales=description_locales,
            content_key=args.content_key,
            dest=args.dest,
            mod_name=args.mod_name,
            author=args.author,
            mod_description=args.mod_description,
            icon_type=args.icon_type,
            rarity=args.rarity,
            sell_price=args.sell_price,
            max_carry=args.max_carry,
            part=args.part,
            model_id=args.model_id,
            price=args.price,
            defenses=args.defense,
            shop=args.shop,
            weapon_kind=args.weapon_kind,
            attacks=args.attack,
            kire_types=args.kire_type,
            kire_levels=args.kire_level,
            slots=args.slots,
            affinities=args.affinity,
            base=base,
            kinds=args.kinds,
            art_slots=args.art_slots,
            arts=args.arts,
            style_id=args.style_id,
            custom=custom,
            controller=args.controller,
            controller_input=args.controller_input,
            moves=moves,
            hunter_arts=hunter_arts,
            motion_banks=args.motion_banks,
            sync=args.sync,
            metadata=metadata or None,
            native=native_arg,
            effects=effects_arg,
            traits=traits_arg,
            template=template_arg,
            preset=preset_arg,
            params=params_arg,
        )
    except content_mod.ContentError as exc:
        _print_error(str(exc))
        return 2


# --------------------------------------------------------------------------- error explanations (M3)


def _print_topic(topic: dict, *, with_score: bool = False) -> None:
    suffix = f" (score {topic['score']})" if with_score and "score" in topic else ""
    print(f"[{topic['id']}] {topic['title']}{suffix}")
    print("  原因: " + topic["cause"])
    print("  修复: " + topic["fix"])
    print("  参考: " + "; ".join(topic["see"]))


def cmd_explain(args: argparse.Namespace) -> int:
    if args.check:
        repo = _relink(args)
        proc = repo.run_tool("check", list(args.check), capture=True)
        results = _parse_check_json(proc.stdout or "")
        payload = {
            "tool": TOOL_VERSION,
            "command": "explain",
            "mode": "check",
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "targets": list(args.check),
            "results": [],
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
        }
        seen_topics: dict[str, dict] = {}
        for result in results:
            errors = explain_mod.explain_messages(list(result.get("errors", [])))
            warnings = explain_mod.explain_messages(list(result.get("warnings", [])))
            for entry in errors + warnings:
                for topic in entry["topics"]:
                    seen_topics.setdefault(topic["id"], topic)
            payload["results"].append({"target": result.get("target"), "errors": errors, "warnings": warnings})
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return int(proc.returncode)
        print(f"explain check: {', '.join(args.check)}")
        for result in payload["results"]:
            print(f"target: {result['target']}")
            for kind in ("errors", "warnings"):
                for entry in result[kind]:
                    print(f"  {kind[:-1]}: {entry['message']}")
                    if entry["topics"]:
                        for topic in entry["topics"]:
                            print(f"    -> [{topic['id']}] {topic['title']}")
                    else:
                        print("    -> (no topic match; see rmtool explain --list)")
        if seen_topics:
            print("")
            print("topics:")
            for topic_id in sorted(seen_topics):
                topic = next(t for t in explain_mod.TOPICS if t["id"] == topic_id)
                _print_topic(topic)
                print("")
        return int(proc.returncode)

    query = " ".join(args.query).strip()
    if args.list or not query:
        topics = explain_mod.list_topics()
        if args.json:
            print(json.dumps({"tool": TOOL_VERSION, "topics": topics}, ensure_ascii=False, indent=2))
            return 0
        print("rmtool explain topics (use: rmtool explain <error text | topic id>):")
        for topic in topics:
            print(f"  {topic['id']:<18} {topic['title']}")
        return 0
    matches = explain_mod.explain(query)
    if not matches:
        _print_error("no matching topic; run `rmtool explain --list` or paste the raw error text")
        return 2
    if args.json:
        print(json.dumps({"tool": TOOL_VERSION, "query": query, "matches": matches}, ensure_ascii=False, indent=2))
        return 0
    for index, topic in enumerate(matches):
        if index:
            print("")
        _print_topic(topic)
    return 0


# --------------------------------------------------------------------------- dependency analysis (M3)


def cmd_deps(args: argparse.Namespace) -> int:
    try:
        report = deps_mod.analyze(args.target, siblings=args.siblings)
    except deps_mod.DepsError as exc:
        _print_error(str(exc))
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(deps_mod.format_text(report))
    return 0 if report["ok"] else 1


# --------------------------------------------------------------------------- Forge coexistence (M4 optional)


def cmd_coexist(args: argparse.Namespace) -> int:
    return coexist_mod.run(args)


# --------------------------------------------------------------------------- localization (M3)


def cmd_locale_report(args: argparse.Namespace) -> int:
    try:
        report, code = locale_mod.report(args.mod, ref=args.ref, langs=args.langs)
    except (locale_mod.LocaleError, OSError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False))
        else:
            _print_error(str(exc))
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return code
    print(f"locale report: {report['mod']} (ref={report['reference']}, languages={', '.join(report['languages']) or 'none'}, keys={report['key_count']})")
    for lang in report["languages"]:
        info = report["files"][lang]
        bits = [f"{info['keys']} keys"]
        if info["missing"]:
            bits.append(f"missing {len(info['missing'])}: {', '.join(info['missing'])}")
        if info["extra"]:
            bits.append(f"extra {len(info['extra'])}: {', '.join(info['extra'])}")
        if info["empty"]:
            bits.append(f"empty {len(info['empty'])}: {', '.join(info['empty'])}")
        if info["duplicates"]:
            bits.append(f"duplicates: {'; '.join(info['duplicates'])}")
        if info["parse_errors"]:
            bits.append(f"parse errors: {'; '.join(info['parse_errors'])}")
        print(f"  {lang}.ini: " + "; ".join(bits))
    for lang in report["missing_languages"]:
        print(f"  missing expected language: locales/{lang}.ini")
    for warning in report["warnings"]:
        print(f"  warning: {warning}")
    for error in report["errors"]:
        print(f"  error: {error}")
    print("locale report: " + ("OK" if report["ok"] else f"{len(report['errors'])} issue(s)"))
    return code


def cmd_locale_fill(args: argparse.Namespace) -> int:
    try:
        result, code = locale_mod.fill(
            args.mod, ref=args.ref, to=args.to, write=args.write, create=args.create,
            replace_empty=args.replace_empty,
        )
    except (locale_mod.LocaleError, OSError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False))
        else:
            _print_error(str(exc))
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code
    mode = "write" if args.write else "dry-run (pass --write to apply)"
    print(f"locale fill: {result['mod']} (ref={result['reference']}, {mode})")
    for lang in result["targets"]:
        change = result["changes"][lang]
        status = change["status"]
        added = change["added"]
        if status == "skipped-missing":
            print(f"  {lang}.ini: skipped (missing; pass --create to create it)")
        elif not added and not change["replaced"]:
            print(f"  {lang}.ini: clean")
        else:
            print(f"  {lang}.ini: {status}")
            if added:
                print(f"    added: {', '.join(added)}")
            if change["replaced"]:
                print(f"    replaced empty: {', '.join(change['replaced'])}")
    if not args.write and any(c["added"] or c["replaced"] for c in result["changes"].values()):
        print("locale fill: dry-run only; nothing written")
    elif result["changed"]:
        print("locale fill: files updated; review and translate the filled values")
    else:
        print("locale fill: nothing to do")
    return code


# --------------------------------------------------------------------------- presets / template gallery (M3)


def _parse_preset_vars(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise presets_mod.PresetError(f"--var must be KEY=VALUE: {item!r}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise presets_mod.PresetError(f"--var needs a placeholder name: {item!r}")
        out[key] = value
    return out


def cmd_preset_list(args: argparse.Namespace) -> int:
    items = presets_mod.list_presets()
    if getattr(args, "json", False):
        print(json.dumps({"tool": TOOL_VERSION, "command": "preset", "action": "list", "count": len(items), "presets": items}, ensure_ascii=False, indent=2))
        return 0
    print(presets_mod.format_preset_list())
    return 0


def cmd_preset_show(args: argparse.Namespace) -> int:
    try:
        values = _parse_preset_vars(args.var)
        preset = presets_mod.get_preset(args.preset_id, values or None)
    except presets_mod.PresetError as exc:
        _print_error(str(exc))
        return 2
    if getattr(args, "json", False):
        print(json.dumps({"tool": TOOL_VERSION, "command": "preset", "action": "show", "preset": preset}, ensure_ascii=False, indent=2))
        return 0
    print(presets_mod.format_preset(preset))
    return 0


def cmd_preset_templates(args: argparse.Namespace) -> int:
    items = presets_mod.list_templates()
    if getattr(args, "json", False):
        print(json.dumps({"tool": TOOL_VERSION, "command": "preset", "action": "templates", "count": len(items), "templates": items}, ensure_ascii=False, indent=2))
        return 0
    print(presets_mod.format_templates())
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


def cmd_ports_list(args: argparse.Namespace) -> int:
    ports = _ports(args)
    extra = list(getattr(args, "args", None) or [])
    tool_args = ["list", *extra]
    if not args.json:
        return int(ports.run_tool("registry", tool_args).returncode)
    proc = ports.run_tool("registry", tool_args, capture=True)
    modules: list[dict[str, object]] = []
    for line in (proc.stdout or "").splitlines():
        if not line.strip():
            continue
        columns = line.split("\t")
        if len(columns) < 8:
            columns = line.split()
        if len(columns) >= 8:
            def number(value: str) -> object:
                return int(value) if value.isdigit() else value

            modules.append(
                {
                    "module": columns[0],
                    "state": columns[1],
                    "maintainer": columns[2],
                    "species": number(columns[3]),
                    "quest_id": number(columns[4]),
                    "era": columns[5],
                    "map": number(columns[6]),
                    "rem": number(columns[7]),
                }
            )
        else:
            modules.append({"raw": line})
    payload = {
        "tool": TOOL_VERSION,
        "command": "ports list",
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "modules": modules,
        "stdout": proc.stdout or "",
        "stderr": proc.stderr or "",
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return int(proc.returncode)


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


def cmd_ports_doctor(args: argparse.Namespace) -> int:
    report = ports_mod.doctor(
        explicit=getattr(args, "ports", None),
        relink=getattr(args, "relink", None),
        ndk=getattr(args, "ndk", None),
    )
    if getattr(args, "json", False):
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(ports_mod.format_doctor(report))
    return ports_mod.doctor_exit_code(report)


def cmd_ports_check(args: argparse.Namespace) -> int:
    if getattr(args, "json", False):
        report = ports_mod.check_json(
            list(getattr(args, "args", None) or []),
            explicit=getattr(args, "ports", None),
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(report["returncode"])
    return _run_ports_tool("registry", args, ["check", *getattr(args, "args", [])])


def cmd_ports_build(args: argparse.Namespace) -> int:
    tool_args = list(getattr(args, "args", None) or [])
    if getattr(args, "dry_run", False):
        explicit = getattr(args, "ports", None)
        issues = ports_mod.preflight_build(explicit, tool_args)
        print(ports_mod.format_build_plan(explicit, tool_args, issues))
        return ports_mod.preflight_exit_code(issues)
    return _run_ports_tool("build-port", args, tool_args)


def cmd_ports_menu(args: argparse.Namespace) -> int:
    tool_args = list(getattr(args, "args", None) or [])
    if getattr(args, "dry_run", False):
        explicit = getattr(args, "ports", None)
        issues = ports_mod.preflight_menu(explicit, tool_args)
        print(ports_mod.format_menu_plan(explicit, tool_args, issues))
        return ports_mod.preflight_exit_code(issues)
    return _run_ports_tool("build-menu", args, tool_args)


def cmd_ports_map_port(args: argparse.Namespace) -> int:
    tool_args = list(getattr(args, "args", None) or [])
    if getattr(args, "dry_run", False):
        explicit = getattr(args, "ports", None)
        issues = ports_mod.preflight_map_port(explicit, tool_args)
        print(ports_mod.format_map_port_plan(explicit, tool_args, issues))
        return ports_mod.preflight_exit_code(issues)
    return _run_ports_tool("map-port", args, tool_args)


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

    p = sub.add_parser("templates", help="list starter templates (upstream, example and local) and missing SDK inputs")
    _add_common_relink(p)
    p.add_argument("--kind", choices=("lua", "native", "wasm"), help="filter by mod kind")
    p.add_argument("--json", action="store_true", help="machine-readable inventory")
    p.set_defaults(func=cmd_templates)

    p = sub.add_parser("new", help="scaffold a Runtime Mod (rmod_new.py kinds, curated examples, wasm-rust or local provider/consumer/controller)")
    _add_common_relink(p)
    p.add_argument("mod_id", metavar="MOD_ID", help="mod id (directory name / [mod] id)")
    p.add_argument("--kind", choices=("lua", "native", "wasm"), help="starter kind (delegates to upstream rmod_new.py; local templates are lua-only)")
    p.add_argument("--abi", type=int, choices=(5, 18), help="native ABI starter version (5 or 18; delegates to rmod_new.py --abi)")
    p.add_argument("--v18", action="store_true", help="shorthand for --abi 18 with --kind native (V18 capability/lifecycle/environment scaffold)")
    p.add_argument("--template", choices=templates.TEMPLATES, help="starter template: " + ", ".join(templates.TEMPLATES))
    p.add_argument("--dest", metavar="DIR", help="destination root (upstream: rmod_new.py --dest)")
    p.add_argument("--name", help="display name")
    p.add_argument("--author", help="author metadata")
    p.add_argument("--description", help="description metadata")
    p.add_argument("--json", action="store_true", help="machine-readable result (additive; default: upstream human output)")
    p.set_defaults(func=cmd_new)

    _add_common_relink(load_plan.add_parser(sub))
    preflight.add_parsers(sub)

    p = sub.add_parser("list", help="list installed Runtime Mods (delegates to rmod_list.py)")
    _add_common_relink(p)
    p.add_argument("--json", action="store_true", help="JSON output (upstream)")
    p.add_argument("--check", action="store_true", help="non-zero exit on problems (upstream)")
    p.add_argument("roots", nargs="*", metavar="ROOT", help="mod directories / roots (default: upstream)")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("check", help="static RM check (delegates to rmod_check.py; --json wraps the result)")
    _add_common_relink(p)
    p.add_argument("-q", "--quiet", action="store_true", help="quiet mode (upstream -q)")
    p.add_argument("--json", action="store_true", help="machine-readable result with parsed errors/warnings")
    p.add_argument("targets", nargs="+", metavar="MOD_DIR", help="mod directory/directories")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("audit", help="risk/audit report (delegates to rmod_audit.py)")
    _add_common_relink(p)
    p.add_argument("--json", action="store_true", help="JSON report (upstream)")
    p.add_argument("targets", nargs="+", metavar="MOD_DIR", help="mod directory/directories")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("pack", help="pack/sign/verify/index/install (rmod_pack.py arguments are passed through)")
    _add_common_relink(p)
    p.add_argument("--json", action="store_true", help="capture upstream output as one JSON report (additive; default: raw passthrough)")
    p.set_defaults(func=cmd_pack)

    p = sub.add_parser("compat-report", help="validate/summarize V18 compatibility.json (delegates to rmod_compat.py)")
    _add_common_relink(p)
    p.set_defaults(func=cmd_compat_report)

    p = sub.add_parser("identity", help="manage V18 .identity/mapping.json (delegates to rmod_identity.py)")
    _add_common_relink(p)
    p.set_defaults(func=cmd_identity)

    rel = sub.add_parser(
        "release",
        help="M4: validate a mod, pack/sign/verify it, write release.json + RELEASE.md and optionally a deterministic release bundle",
        description=(
            "Run check, audit, inspect, locale and deps; by default pack + verify "
            "<out>/<mod-id>-<version>.rmod and write release.json + RELEASE.md. "
            "With --archive also build a deterministic <out>/<mod-id>-<version>-release.zip "
            "containing the produced artifacts plus a sha256sum-compatible SHA256SUMS manifest "
            "(fixed timestamps/order/modes; the bundle sha256/size is recorded under 'bundle' "
            "in release.json); --archive-name overrides the plain file name inside --out. "
            "With --with-index also generate <out>/index.json via upstream pack index; "
            "with --key, sign it into the detached <out>/index.json.sig. "
            "With --report-only nothing is written. With --verify-archive FILE, verify a "
            "release bundle read-only (SHA256SUMS + entries + cross-file consistency; no Relink "
            "checkout or writes; MOD_DIR is optional and only cross-checks mod id/version). "
            "Exit 0 ok, 1 validation/verification failure, 2 fatal."
        ),
    )
    _add_common_relink(rel)
    rel.add_argument("mod", metavar="MOD_DIR", nargs="?", default=None, help="mod directory (or its mod.ini); optional with --verify-archive")
    rel.add_argument("--out", metavar="DIR", default=None, help="output directory, cwd-relative (default: dist)")
    rel.add_argument(
        "--key",
        metavar="PRIVATE.pem",
        help="Ed25519 private key PEM for signing the archive and, with --with-index, the index (rmod_pack.py keygen)",
    )
    rel.add_argument("--pub", metavar="PUBLIC.pem", help="Ed25519 public key PEM to verify the signature (requires --key)")
    rel.add_argument("--report-only", action="store_true", help="run validations and print the checklist; write nothing")
    rel.add_argument("--force", action="store_true", help="overwrite existing archive/reports/index/release bundle in --out")
    rel.add_argument(
        "--archive",
        action="store_true",
        help=(
            "also build a deterministic release bundle <out>/<mod-id>-<version>-release.zip "
            "(produced artifacts + SHA256SUMS; pack mode only, cannot be combined with --report-only)"
        ),
    )
    rel.add_argument(
        "--archive-name",
        metavar="FILE",
        help=(
            "release bundle file name inside --out (default: <mod-id>-<version>-release.zip; "
            "plain name only, no path separators or '..'; requires --archive)"
        ),
    )
    rel.add_argument(
        "--verify-archive",
        metavar="FILE",
        help=(
            "read-only verification of a release bundle: SHA256SUMS + entries + cross-file "
            "consistency; needs no Relink checkout and writes nothing. MOD_DIR is optional "
            "(cross-checks the bundle's mod id/version). Exit 0 valid, 1 invalid, 2 fatal"
        ),
    )
    rel.add_argument(
        "--with-index",
        action="store_true",
        help=(
            "also generate <out>/index.json via upstream pack index; with --key also sign it "
            "into <out>/index.json.sig (pack mode only; cannot be combined with --report-only)"
        ),
    )
    rel.add_argument("--siblings", metavar="DIR", help="sibling mods root for dependency analysis (default: parent of MOD_DIR)")
    rel.add_argument("--json", action="store_true", help="machine-readable report")
    rel.set_defaults(func=cmd_release)

    p = sub.add_parser(
        "index",
        help="M4: build (and optionally sign) an index.json for a directory of .rmod archives",
        description=(
            "Verify every *.rmod in DIR with the upstream index tool and write an index.json "
            "(default: DIR/index.json; pass --pub or --key to verify archive signatures). "
            "Pass --sign-key PRIVATE.pem to also write a detached Ed25519 signature "
            "(ed25519:<base64> over the exact index bytes; default <out>.sig = index.json.sig; "
            "--sig-out overrides). Signing happens only when upstream index succeeds (exit 0 "
            "and a valid index); skipped/invalid archives leave no signature. Refuses to "
            "overwrite an existing index or signature unless --force; --force without "
            "--sign-key removes a stale sibling signature. Exit 0 ok, 1 skipped/invalid "
            "archives or invalid index output, 2 fatal."
        ),
    )
    _add_common_relink(p)
    p.add_argument("dir", metavar="DIR", help="directory containing .rmod archives")
    p.add_argument("--out", metavar="FILE", help="index path (default: DIR/index.json; cwd-relative)")
    p.add_argument(
        "--sign-key",
        metavar="PRIVATE.pem",
        help="Ed25519 private key PEM to sign the generated index into a detached <out>.sig signature",
    )
    p.add_argument(
        "--sig-out",
        metavar="FILE",
        help="detached signature path for --sign-key (default: <out>.sig, e.g. index.json.sig)",
    )
    p.add_argument("--key", metavar="HMAC_KEY_FILE", help="HMAC key file to verify HMAC-signed archives (exclusive with --pub; independent of --sign-key)")
    p.add_argument("--pub", metavar="PUBLIC.pem", help="Ed25519 public key PEM to verify signed archives (exclusive with --key; independent of --sign-key)")
    p.add_argument("--force", action="store_true", help="overwrite an existing index/signature; remove a stale signature when not signing")
    p.add_argument("--json", action="store_true", help="machine-readable report")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser(
        "install",
        help="M4: install a mod from an index.json into runtime_mods (optionally verifying a signed index)",
        description=(
            "Validate INDEX + ID, verify the archive sha256 and signature (--pub/--key), then "
            "install <id> from the index into --dest (default: runtime_mods, cwd-relative) and "
            "run rmod_check on the installed target. With --index-sig FILE and --pub PUBLIC.pem, "
            "verify the detached Ed25519 index signature over the exact INDEX bytes before the "
            "index is parsed or any upstream tool/write runs. --dry-run verifies only and writes "
            "nothing. Refuses to overwrite an existing target unless --force. Exit 0 ok, 1 "
            "missing/unsafe/verification/install/check failure, 2 fatal."
        ),
    )
    _add_common_relink(p)
    p.add_argument("index", metavar="INDEX", help="path to index.json produced by rmtool index / release --with-index")
    p.add_argument("mod_id", metavar="ID", help="mod id to install ([A-Za-z0-9._-]{1,48}, no path separators or '..')")
    p.add_argument("--dest", metavar="DIR", default=None, help="destination mods directory, cwd-relative (default: runtime_mods)")
    p.add_argument(
        "--index-sig",
        metavar="FILE",
        help="detached Ed25519 index signature file (ed25519:<base64>) to verify with --pub before reading INDEX",
    )
    p.add_argument("--key", metavar="HMAC_KEY_FILE", help="HMAC key file to verify HMAC-signed archives (exclusive with --pub)")
    p.add_argument("--pub", metavar="PUBLIC.pem", help="Ed25519 public key PEM to verify signed archives and, with --index-sig, the index signature (exclusive with --key; required by --index-sig)")
    p.add_argument("--force", action="store_true", help="overwrite an existing target directory")
    p.add_argument("--dry-run", action="store_true", help="verify the archive and report the planned target; write nothing")
    p.add_argument("--json", action="store_true", help="machine-readable report")
    p.set_defaults(func=cmd_install)

    p = sub.add_parser(
        "index-verify",
        help="M4: verify a detached Ed25519 signature over an index.json (read-only; no Relink checkout needed)",
        description=(
            "Verify the detached Ed25519 signature (ed25519:<base64>, default INDEX.sig = index.json.sig) "
            "over the exact INDEX bytes with --pub PUBLIC.pem, and check the index structure (format 1, "
            "mods list). Read-only: writes nothing, needs no Relink checkout and does not verify archive "
            "signatures, SHA-256 entries or mod contents. Exit 0 valid, 1 verification failure (missing/"
            "malformed signature, bad public key, mismatch, invalid index), 2 fatal (missing INDEX, "
            "missing --pub, missing cryptography, usage errors)."
        ),
    )
    p.add_argument("index", metavar="INDEX", help="index.json file produced by rmtool index / release --with-index")
    p.add_argument(
        "--sig",
        metavar="FILE",
        help="detached Ed25519 index signature file (default: <INDEX>.sig, e.g. index.json.sig)",
    )
    p.add_argument("--pub", metavar="PUBLIC.pem", help="Ed25519 public key PEM used to verify the index signature (required)")
    p.add_argument("--json", action="store_true", help="machine-readable report")
    p.set_defaults(func=cmd_index_verify)

    ci_p = sub.add_parser(
        "ci",
        help="M4: author CI for a mod repository (GitHub Actions workflow) and manage its signing keys/secrets",
        description=(
            "Generate a GitHub Actions workflow (check/audit/pack/verify on Linux + Windows) for an author mod repository. "
            "The default workflow is secret-free (signing is a commented recipe); --sign generates an executable "
            "Ed25519 signing/verification workflow using repository secrets RM_SIGNING_KEY_B64 + RM_PUBLIC_KEY_B64. "
            "`ci keys` generates a matching Ed25519 key pair + base64 secret files; `ci secrets` sets, revokes or "
            "inspects both repository secrets through the GitHub CLI (gh)."
        ),
    )
    csub = ci_p.add_subparsers(dest="ci_command", required=True, metavar="ACTION")
    p = csub.add_parser(
        "init",
        help="write .github/workflows/rm-mod.yml (or print it with --dry-run)",
        description=(
            "Generate a GitHub Actions workflow that clones the public MHGUXX-Relink SDK and runs "
            "rmod_check, rmod_audit, rmod_pack pack/verify on ubuntu-latest + windows-latest, then "
            "uploads dist/*.rmod. No dependency on the private RM-Tools repository. The default output "
            "has no secret references (signing is a commented recipe); --sign emits executable Ed25519 "
            "signing/verification steps using GitHub Secrets RM_SIGNING_KEY_B64 + RM_PUBLIC_KEY_B64 "
            "(base64-encoded PEM keys; unsigned fallback when neither is set). See docs/AUTHORING.md."
        ),
    )
    p.add_argument("mod", nargs="?", default=".", metavar="MOD_DIR", help="mod directory (or its mod.ini; default: current directory)")
    p.add_argument(
        "--out",
        metavar="PATH",
        default=None,
        help="workflow path (default: <repo root>/.github/workflows/rm-mod.yml; relative paths resolve against the repo root, or MOD_DIR outside git)",
    )
    p.add_argument("--relink-ref", metavar="REF", default="master", help="MHGUXX-Relink git ref to clone: branch, tag or commit (default: master)")
    p.add_argument("--mod-path", metavar="REL", default=None, help="mod path relative to the repository root (override; required outside git)")
    p.add_argument("--force", action="store_true", help="overwrite an existing workflow file")
    p.add_argument(
        "--sign",
        action="store_true",
        help=(
            "generate the executable Ed25519 signing workflow (GitHub Secrets RM_SIGNING_KEY_B64 + "
            "RM_PUBLIC_KEY_B64, base64-encoded PEM keys; unsigned fallback when neither is set)"
        ),
    )
    p.add_argument("--dry-run", action="store_true", help="print the workflow YAML without writing anything")
    p.add_argument("--json", action="store_true", help="machine-readable report")
    p.set_defaults(func=cmd_ci_init)

    p = csub.add_parser(
        "keys",
        help="generate an Ed25519 signing key pair + single-line base64 secret files for CI",
        description=(
            "Generate an Ed25519 key pair in DIR in the same PEM format as `rmtool pack keygen`: "
            "ed25519.key (private, 0600), ed25519.pub (public), plus single-line base64 files "
            "ed25519.key.b64 / ed25519.pub.b64 holding the values for GitHub repository secrets "
            "RM_SIGNING_KEY_B64 / RM_PUBLIC_KEY_B64. Prints the SHA-256 fingerprint of the public PEM and "
            "next steps; private key material (PEM or base64) is never printed and --json excludes it. "
            "Existing files are refused unless --force. Exit 0 ok, 2 fatal (arguments, existing files, "
            "missing cryptography, write error)."
        ),
    )
    p.add_argument("--out", metavar="DIR", required=True, help="directory to write ed25519.key, ed25519.pub and the .b64 secret files")
    p.add_argument("--force", action="store_true", help="overwrite existing key/secret files in --out (rotate: use a new DIR when possible)")
    p.add_argument("--json", action="store_true", help="machine-readable report (never includes private key material)")
    p.set_defaults(func=cmd_ci_keys)

    p = csub.add_parser(
        "secrets",
        help="set, revoke or inspect the CI signing secrets (RM_SIGNING_KEY_B64 / RM_PUBLIC_KEY_B64) via gh",
        description=(
            "Manage the two GitHub Actions repository secrets RM_SIGNING_KEY_B64 + RM_PUBLIC_KEY_B64 used by the "
            "`ci init --sign` workflow, through the GitHub CLI (gh): set both from a key pair directory (base64 PEM "
            "piped via stdin; never on the command line, never printed), revoke both (--revoke; existing signatures "
            "remain valid, retire the old trust anchor) or inspect which are configured (--status; names only, "
            "never values). The action defaults to "
            "set and may also be given positionally (`ci secrets set|status|revoke`). --dry-run validates local "
            "inputs and prints planned gh commands without calling gh. The key pair is validated (Ed25519 + "
            "matching public key) before any secret is set. gh output is scrubbed of secret material. Exit codes: "
            "0 ok, 1 gh operation/verification failure (including partial set/revoke), 2 fatal (bad arguments, "
            "invalid/mismatched keys, missing gh)."
        ),
    )
    p.add_argument(
        "action",
        nargs="?",
        choices=("set", "status", "revoke"),
        default=None,
        help="action to perform (default: set; same as --status / --revoke)",
    )
    p.add_argument("--repo", metavar="OWNER/REPO", required=True, help="GitHub repository whose Actions secrets to manage")
    p.add_argument(
        "--key-dir",
        metavar="DIR",
        default=None,
        help="directory containing ed25519.key + ed25519.pub (required for set; e.g. from `rmtool ci keys --out DIR`)",
    )
    p.add_argument(
        "--revoke",
        action="store_true",
        help="delete both signing secrets via gh (existing signatures stay valid; retire the old trust anchor)",
    )
    p.add_argument(
        "--status",
        action="store_true",
        help="list which of the two signing secrets are configured (gh secret list; names only, never values)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="validate local inputs and print the planned gh commands without calling gh (not valid with --status)",
    )
    p.add_argument(
        "--no-verify",
        action="store_true",
        help="after set, skip the gh secret list verification of the two secret names",
    )
    p.add_argument("--json", action="store_true", help="machine-readable report (never includes secret values)")
    p.set_defaults(func=cmd_ci_secrets)

    p = sub.add_parser("api", help="search RM API docs / SDK / examples (read-only)")
    _add_common_relink(p)
    p.add_argument("--limit", type=int, default=80, help="maximum matches (default 80)")
    p.add_argument("--section", metavar="SECTION", help="limit to docs|sdk|examples|all or a path prefix (e.g. docs/RUNTIME-MODS-API.md)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("query", nargs="*", metavar="TERM", help="search terms (all must match; no terms = API headings)")
    p.set_defaults(func=cmd_api)

    p = sub.add_parser("catalog", help="machine-readable RM API catalog extracted from Relink docs/SDK/runtime")
    _add_common_relink(p)
    p.add_argument("--json", action="store_true", help="machine-readable catalog (recommended)")
    p.add_argument(
        "sections",
        nargs="*",
        metavar="SECTION",
        help="subset: " + ", ".join(catalog_mod.SECTIONS) + " (default: all)",
    )
    p.set_defaults(func=cmd_catalog)

    p = sub.add_parser("inspect", help="static inspection of a mod (manifest + WASM/Native artifact; never executes mod code)")
    _add_common_relink(p)
    p.add_argument("--json", action="store_true", help="machine-readable report")
    p.add_argument("target", metavar="MOD_DIR", help="mod directory (or its mod.ini)")
    p.set_defaults(func=cmd_inspect)

    deps_p = sub.add_parser("deps", help="M3: dependency/version/conflict/load-order analyzer (mod dir or sibling root)")
    deps_p.add_argument("target", metavar="TARGET", help="mod directory (or its mod.ini) or a directory of sibling mods")
    deps_p.add_argument("--siblings", metavar="DIR", default=None, help="sibling mods root (default: parent of a mod dir, else TARGET)")
    deps_p.add_argument("--json", action="store_true", help="machine-readable JSON report")
    deps_p.set_defaults(func=cmd_deps)

    coexist_p = sub.add_parser(
        "coexist",
        help="M4 optional: read-only scan for Forge artifacts and RM mods (coexistence hint)",
        description=(
            "Read-only, informational scan of directories for Runtime Mods (mod.ini) and legacy Forge artifacts: "
            ".nro files, Forge mods/ layouts (.nro or romfs), Forge plugins/ dirs, forge/forge-* layout dirs and "
            "recomplauncher.json launcher metadata. Known legacy mhgu-sdk content plugins (mhgu-sdk.nro / "
            "mhgu_sdk_runtime.nro) are flagged with shared-GU-table, same-table ID-conflict and back-up-save "
            "advice. Reports whether both are present and prints coexistence hints. "
            "It never writes, loads, executes or validates Forge plugins/NROs and includes no Forge code; both "
            "loaders run independently, so review conflicts manually. Exit 0 when the scan completes (even with "
            "both present; warnings do not fail), exit 2 for missing/invalid/unreadable roots. RM checks: "
            "rmtool check / audit / deps; upstream coexistence rules: MHGUXX-Relink docs/FORGE-COEXISTENCE.md."
        ),
    )
    coexist_p.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help="directory/directories to scan (default: current directory '.')",
    )
    coexist_p.add_argument("--json", action="store_true", help="machine-readable report")
    coexist_p.set_defaults(func=cmd_coexist)

    explain_p = sub.add_parser("explain", help="M3: explain rmod_check/runtime/pack errors (cause + fix)")
    _add_common_relink(explain_p)
    explain_p.add_argument("query", nargs="*", help="raw error text or topic id")
    explain_p.add_argument("--list", action="store_true", help="list all topics")
    explain_p.add_argument("--check", nargs="+", metavar="MOD_DIR", help="run check on MOD_DIR(s) and explain each error/warning")
    explain_p.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    explain_p.set_defaults(func=cmd_explain)

    locale_p = sub.add_parser("locale", help="M3 localization: report/fill locales/*.ini (en/es/zh/ko/ja/fr/de/ru)")
    lsub = locale_p.add_subparsers(dest="locale_command", required=True, metavar="ACTION")
    p = lsub.add_parser("report", help="compare locales/*.ini against a reference language")
    p.add_argument("mod", metavar="MOD_DIR", help="mod directory containing locales/")
    p.add_argument("--ref", default="en", help="reference language (default en)")
    p.add_argument("--langs", metavar="CODES", help="expected languages, comma-separated (e.g. en,zh,ja)")
    p.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    p.set_defaults(func=cmd_locale_report)
    p = lsub.add_parser("fill", help="append missing keys to target locales from a reference language")
    p.add_argument("mod", metavar="MOD_DIR", help="mod directory containing locales/")
    p.add_argument("--from", dest="ref", default="en", help="reference language (default en)")
    p.add_argument("--to", metavar="CODES", help="target languages, comma-separated (default: all present except reference)")
    p.add_argument("--write", action="store_true", help="actually modify locale files (default: dry-run)")
    p.add_argument("--create", action="store_true", help="create target files that do not exist yet")
    p.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    p.add_argument("--replace-empty", action="store_true", help="also fill empty values without changing translations")
    p.set_defaults(func=cmd_locale_fill)

    content = sub.add_parser("content", help="M3 content/parameter builder (generates a Lua content mod via mhgu helpers)")
    _add_common_relink(content)
    csub = content.add_subparsers(dest="content_command", required=True, metavar="ACTION")
    p = batch.add_parser(csub)
    _add_common_relink(p)
    p.set_defaults(func=lambda args: batch.run(args, _relink))

    p = csub.add_parser(
        "new",
        help="create a Lua content mod for item/armor/weapon/style/custom style/quest/map/monster/recipe/amulet/effect_preset/trait_preset/town and run rmod_check",
    )
    _add_common_relink(p)
    p.add_argument("mod_id", metavar="MOD_ID", help="mod id (directory name / [mod] id)")
    p.add_argument(
        "--type", choices=content_mod.BUILDER_TYPES, required=True,
        help="content type (item/armor/weapon/style; quest/map/monster/recipe; amulet native bundle; effect_preset/trait_preset RM content presets; style --custom for custom=true; town custom offline GU town)",
    )
    p.add_argument("--id", dest="native_id", type=int, default=None, metavar="NATIVE_ID",
                   help="native game ID (required for item/armor/weapon: item 2991..65534, armor 1287..65535, weapon data_id 256..65535; "
                        "map native id 28..99 with --native; ignored for style and metadata-only types)")
    p.add_argument("--name", default=None, help="display name (optional for metadata-only/native quest/map/monster/recipe; required for others unless --name-locale)")
    p.add_argument("--name-locale", action="append", default=[], metavar="LANG=TEXT",
                   help="localized name entry (repeatable; en/es/zh/ko/ja/fr/de/ru)")
    p.add_argument("--description", default="", help="item/equipment description (or use --description-locale)")
    p.add_argument("--description-locale", action="append", default=[], metavar="LANG=TEXT",
                   help="localized description entry (repeatable; en/es/zh/ko/ja/fr/de/ru)")
    p.add_argument("--content-key", metavar="KEY", help="content key (default: <mod-id>:<type>; not used for town — pass --town-key/--key)")
    p.add_argument("--dest", metavar="DIR", help="destination root (default: current directory)")
    p.add_argument("--mod-name", help="mod display name (default: mod id)")
    p.add_argument("--author", default="", help="mod author metadata")
    p.add_argument("--mod-description", default="", help="mod description metadata")
    p.add_argument("--icon-type", type=int, default=20, help="item icon_type (default 20)")
    p.add_argument("--rarity", type=int, default=1, help="rarity 0..20 (native weapons 1..11, default 1)")
    p.add_argument("--sell-price", type=int, default=1, help="item sell_price (default 1)")
    p.add_argument("--max-carry", type=int, default=10, help="item max_carry (default 10)")
    p.add_argument("--part", type=int, default=0, help="armor part 0..4 (default 0)")
    p.add_argument("--model-id", type=int, default=1, help="model id (default 1)")
    p.add_argument("--price", type=int, default=180, help="shop price (default 180)")
    p.add_argument("--defense", type=str, default=None, metavar="N[,N...]",
                   help="armor defense per level (default 12) or weapon level defense; accepts N or N,N,N")
    p.add_argument("--shop", action=argparse.BooleanOptionalAction, default=True, help="armor shop flag (default on)")
    p.add_argument("--weapon-kind", choices=content_mod.WEAPON_KINDS, default="gs", help="weapon kind (default gs)")
    p.add_argument("--attack", type=str, default=None, metavar="N[,N...]",
                   help="weapon attack per level (default 82); N or N,N,N")
    p.add_argument("--kire-type", type=str, default=None, metavar="N[,N...]",
                   help="weapon kire_type per level (default 1); N or N,N,N")
    p.add_argument("--base", default=None, metavar="STYLE",
                   help="static style base: guild|striker|alchemy|aerial|adept|valor or 0..5 (default guild for static styles; "
                        "pass \"\" to omit base; custom=true styles must omit base)")
    p.add_argument("--kinds", default=content_mod.DEFAULT_STYLE_KINDS, metavar="K[,K...]",
                   help="style weapon kinds/aliases (gs,ls,sns,db,hammer,hh,lance,gl,sa,cb,ig,lbg,hbg,bow) or 7..21; pass \"\" for all kinds (default gs; style only)")
    p.add_argument("--art-slots", dest="art_slots", type=int, default=None, metavar="N",
                   help="style Hunter Art slots 0..3 (optional for static styles; required for --custom)")
    p.add_argument("--arts", default=None, metavar="ID[,ID...]",
                   help="style Hunter Art IDs: static styles compatible list 0..65535; --custom vanilla filter 1..190 unique (comma-separated)")
    p.add_argument("--style-id", dest="style_id", type=int, default=None, metavar="ID",
                   help="global custom style ID 10..65535 (optional/auto-allocated from 10 for static styles; required for --custom)")
    p.add_argument("--custom", action="store_true",
                   help="style only: emit a custom=true native style row (requires --style-id, --controller and --art-slots; "
                        "exactly one --kinds entry; optional --arts filter 1..190, --moves-file, --hunter-arts-file, --motion-banks, --sync)")
    p.add_argument("--controller", choices=content_mod.CUSTOM_CONTROLLERS, default=None,
                   help="custom style controller: stock|swap_x_a|registered (required with --custom)")
    p.add_argument("--controller-input", dest="controller_input", choices=content_mod.CUSTOM_CONTROLLER_INPUTS, default=None,
                   help="local controller input for --controller registered: stock|swap_x_a")
    p.add_argument("--moves-file", metavar="FILE",
                   help="custom style: JSON file with an array of move objects (moves[] schema; see AUTHORING.md)")
    p.add_argument("--hunter-arts-file", metavar="FILE",
                   help="custom style: JSON file with an array of Hunter Art objects (hunter_arts[] schema)")
    p.add_argument("--motion-banks", metavar="PATH[,PATH...]",
                   help="custom style: comma-separated private LMT paths under player\\mot\\ (motion banks 8..15)")
    p.add_argument("--sync", type=int, default=None, metavar="N",
                   help="custom style: optional multiplayer action replay version 1..3 (requires moves)")
    p.add_argument("--native", action="store_true",
                   help="quest/map: emit a native row instead of metadata-only (map: --id + --areas; quest: --quest-id, --category, --star, --group); "
                        "recipe native rows require `content batch` with a native weapon")
    p.add_argument("--amulet-file", metavar="FILE",
                   help="amulet: JSON file with the native amulets bundle {tiers?, skill_pools?, slot_pools?} "
                        "(required for --type amulet; tier id 11..255 + name, optional details/price/rarity; "
                        "skill pools need pool 0..7 + skill_type/min_value/max_value; slot pools need pool 0..3 + 4 probs summing <= 100)")
    p.add_argument("--template", metavar="NAME",
                   help="effect_preset/trait_preset: provider template name (XOR --preset); mhgu:* names must be a known builtin template "
                        "(effects: draw_group/material_anim/bone_gimmick/sound_bank/particle; traits: bladescale/evade_reload/chaotic_affinity/deviant_gauge/enhanced_close_coating); "
                        "other names must be provided by another mod")
    p.add_argument("--preset", metavar="NAME",
                   help="effect_preset/trait_preset: base RM content preset name in the same store (XOR --template; not the `rmtool preset` snippet library)")
    p.add_argument("--params", metavar="JSON",
                   help="effect_preset/trait_preset: optional JSON object of template parameters (no null/empty objects; numbers within +/-4294967295)")
    p.add_argument("--effects", metavar="NAME[,NAME...]",
                   help="armor or native weapon: comma-separated effect binding names emitted in the native row's effects[] (bare names are "
                        "effect preset refs; use `content batch` JSON for detailed {template, preset, params} bindings). Not supported for "
                        "item (GU JsonItemEntry has no effects/traits fields and items are not equipment targets)")
    p.add_argument("--traits", metavar="NAME[,NAME...]",
                   help="armor or native weapon: comma-separated trait binding names emitted in the native row's traits[] (Auto: trait preset "
                        "first, then template, e.g. mhgu:bladescale); native weapons are emitted as raw `weapons` rows via mhgu.native_rows")
    p.add_argument("--content-id", dest="content_id", type=_auto_int, default=None, metavar="ID",
                   help="metadata/native quest/map/monster/recipe: catalog content_id 0x100..0xffff (auto-allocated 0x7000..0xffff when omitted)")
    p.add_argument("--meta", action="append", default=[], metavar="KEY=VALUE",
                   help="metadata-only quest/map/monster/recipe (or catalog fields on native rows): repeatable field, e.g. "
                        "--meta category=hub --meta 'materials=[{\"item\":5301,\"qty\":2}]'")
    p.add_argument("--areas", type=int, default=None, metavar="N", help="native map: area count 1..13 (required with --native --type map)")
    p.add_argument("--map-names", metavar="JSON", help="native map: JSON array of 9 localized names (jpn,eng,fre,spa,ger,ita,kor,chT,chS)")
    p.add_argument("--quest-id", type=_auto_int, default=None, metavar="ID", help="native quest: quest_id >= 10000000 (required with --native --type quest)")
    p.add_argument("--category", default=None, metavar="CAT",
                   help="native quest category (village|hub|arena|training|special_permit) or metadata category field")
    p.add_argument("--star", type=int, default=None, metavar="N", help="native quest star rank (category-specific range)")
    p.add_argument("--group", default=None, metavar="A,B,C", help="native quest rQuestGroup bytes 0..255, e.g. 0,0,0")
    p.add_argument("--unlock", default=None, metavar="always|locked|mirror:ID", help="native quest unlock rule (default always)")
    p.add_argument("--required-species", default=None, metavar="ID[,ID...]", help="native quest required species ID(s) 1..65535 (0 = none)")
    p.add_argument("--required-map", type=int, default=None, metavar="ID", help="native quest required custom map ID 28..99")
    p.add_argument("--player-start-area", type=int, default=None, metavar="N", help="native quest player start area 0..12")
    p.add_argument("--prowler", action="store_true", help="native quest: mark as Prowler quest")
    p.add_argument(
        "--town-key", "--key", dest="town_key", metavar="KEY", default=None,
        help="town only (required): local GU town key 1..31 bytes of [a-z0-9_-]; the host qualifies it as "
             "<mod-id>/<key>. Alias: --key",
    )
    p.add_argument(
        "--carrier", type=int, default=None, metavar="N",
        help="town only (required): retail village template carrier 1..4 (1 = Bherna; 5 = Palico Ranch is not accepted)",
    )
    p.add_argument(
        "--npc", action="store_true", default=False,
        help="town only: set npc=true; also requires npc.arc and redirects only the matching NPC archive (default off)",
    )
    p.add_argument(
        "--assets-dir", dest="assets_dir", metavar="DIR", default=None,
        help="town only: pre-check that the required private archives exist under DIR (expected at "
             "romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]} inside the mod folder; accepted roots: mod root, "
             "romfs/, nativeNX/, arc/, rtown/, the rtown/<mod-id>/ folder or the single town folder; presence only; "
             "no files are created). Missing files exit 2 before anything is written; default only writes README "
             "instructions.",
    )
    p.add_argument("--kire-level", type=str, default=None, metavar="N[,N...]", help="optional weapon kire_level per level")
    p.add_argument("--slots", type=str, default=None, metavar="N[,N...]", help="optional weapon slots per level")
    p.add_argument("--affinity", type=str, default=None, metavar="N[,N...]", help="optional weapon affinity per level")
    p.add_argument("--json", action="store_true", help="machine-readable result (additive; default: human summary + rmod_check output)")
    p.set_defaults(func=cmd_content_new)

    # Monster-Ports existing tools (vertical builders stay in MHGUXX-Monster-Ports).
    preset_p = sub.add_parser("preset", help="M3: curated snippets/presets and template gallery")
    preset_p.set_defaults(func=cmd_preset_list)
    psub = preset_p.add_subparsers(dest="preset_command", metavar="ACTION")
    p = psub.add_parser("list", help="list curated presets (hooks/events/settings/ui/content/workflow/diagnostics)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_preset_list)
    p = psub.add_parser("show", help="show one preset; substitute {{key}} placeholders from --var")
    p.add_argument("preset_id", metavar="ID", help="preset id (see `rmtool preset list`)")
    p.add_argument("--var", action="append", default=[], metavar="KEY=VALUE", help="placeholder value (repeatable, e.g. --var mod_id=my-mod)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_preset_show)
    p = psub.add_parser("templates", help="template gallery for `rmtool new --template`")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_preset_templates)

    ports = sub.add_parser("ports", help="reuse existing MHGUXX-Monster-Ports tools (registry/builders)")
    _add_common_ports(ports)
    _add_common_relink(ports)
    ports.set_defaults(func=cmd_ports_info)
    psub = ports.add_subparsers(dest="ports_command", metavar="ACTION")
    _add_common_ports(mh4g.parser(psub))

    p = psub.add_parser("doctor", help="check Monster-Ports checkout, optional toolchains and Relink header")
    _add_common_ports(p)
    _add_common_relink(p)
    p.add_argument("--ndk", metavar="PATH", default=argparse.SUPPRESS, help="Android NDK root (or ANDROID_NDK*/NDK_*)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_ports_doctor)

    p = psub.add_parser("info", help="show Monster-Ports checkout and available tools")
    _add_common_ports(p)
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_ports_info)

    p = psub.add_parser("list", help="registry.py list (--json wraps as structured modules)")
    _add_common_ports(p)
    p.add_argument("--json", action="store_true", help="machine-readable modules list")
    p.set_defaults(func=cmd_ports_list)

    p = psub.add_parser("check", help="registry.py check [--mods DIR] [--base REF] (--json wraps the result)")
    _add_common_ports(p)
    _add_common_relink(p)
    p.add_argument("--json", action="store_true", help="capture registry.py check stdout/stderr as JSON")
    p.set_defaults(func=cmd_ports_check)

    p = psub.add_parser("render", help="registry.py render --out FILE")
    _add_common_ports(p)
    p.set_defaults(func=cmd_ports_registry("render"))

    p = psub.add_parser("reserve", help="registry.py reserve ...")
    _add_common_ports(p)
    p.set_defaults(func=cmd_ports_registry("reserve"))

    p = psub.add_parser("build", help="build a monster port RM mod (build_port.py ...; --dry-run validates only)")
    _add_common_ports(p)
    p.add_argument("--dry-run", action="store_true", help="validate arguments and print the build command without running build_port.py")
    p.set_defaults(func=cmd_ports_build)

    p = psub.add_parser("menu", help="build the Pub menu RM mod (build_menu.py ...; --dry-run validates only)")
    _add_common_ports(p)
    p.add_argument("--dry-run", action="store_true", help="validate arguments and print the command without running build_menu.py")
    p.set_defaults(func=cmd_ports_menu)

    p = psub.add_parser("map-port", help="convert a Hub quest to another map (map_port.py ...; --dry-run validates only)")
    _add_common_ports(p)
    p.add_argument("--dry-run", action="store_true", help="validate arguments and print the command without running map_port.py")
    p.set_defaults(func=cmd_ports_map_port)

    p = psub.add_parser("run", help="run any Monster-Ports tool (registry/build_menu/build_port/map_port/...)")
    _add_common_ports(p)
    _add_common_relink(p)
    p.add_argument("tool", metavar="TOOL", help="tool name: " + ", ".join(PORTS_SCRIPTS))
    p.set_defaults(func=cmd_ports_run)

    # External AI agent access: MCP stdio server + manifest/config/call.
    p = sub.add_parser(
        "mcp",
        help="run the MCP (Model Context Protocol) stdio server exposing the read-only/write tool registry to AI agents",
        description=(
            "Stdio JSON-RPC 2.0 MCP server (protocol 2025-06-18, with 2025-03-26/2024-11-05 negotiation; newline-delimited "
            "JSON, Content-Length framing auto-detected and mirrored). stdout carries protocol messages only; diagnostics go "
            "to stderr or --log-file JSONL. Read-only by default: the 8 write tools require --allow-write. Every tool path "
            "argument must resolve inside a --root (repeatable; default cwd). Each tool call runs "
            "`python -B -m rmtool ... --json` as a subprocess without a shell and a --timeout. See AGENT.md and "
            "docs/AGENT-INTEGRATION.md."
        ),
    )
    _add_common_relink(p)
    _add_common_ports(p)
    p.add_argument("--transport", choices=("stdio",), default="stdio", help="transport (only stdio is supported)")
    p.add_argument(
        "--root",
        action="append",
        default=None,
        metavar="DIR",
        help="allowed filesystem root for tool path arguments (repeatable; default: current directory)",
    )
    p.add_argument("--allow-write", action="store_true", help="enable the 8 write tools (default: read-only)")
    p.add_argument(
        "--timeout",
        type=float,
        default=agent_mod.DEFAULT_TIMEOUT,
        metavar="SECONDS",
        help=f"per-tool subprocess timeout in seconds (default: {agent_mod.DEFAULT_TIMEOUT:g})",
    )
    p.add_argument("--log-file", metavar="FILE", help="append JSONL diagnostic events to FILE instead of stderr")
    p.set_defaults(func=agent_mod.cmd_mcp)

    agent_p = sub.add_parser(
        "agent",
        help="external AI agent access: manifest, MCP client config, and direct tool calls",
        description=(
            "Agent-facing interface shared with `rmtool mcp`: `manifest` prints the declarative tool registry (JSON Schema, "
            "annotations, safety model); `config` prints a ready-to-paste mcpServers JSON entry; `call` runs one tool "
            "directly with the same policy/envelope as MCP (no MCP client needed). Exit 0 ok, 1 tool failure with a "
            "structured result, 2 fatal/policy/usage."
        ),
    )
    agent_p.set_defaults(func=lambda _args, _parser=agent_p: (_parser.print_help(), 0)[1])
    asub = agent_p.add_subparsers(dest="agent_command", metavar="ACTION")
    p = asub.add_parser("manifest", help="print the agent manifest: tools, JSON Schemas, annotations, safety model")
    p.add_argument("--json", action="store_true", help="JSON manifest (default: human summary table)")
    p.set_defaults(func=agent_mod.cmd_agent_manifest)
    p = asub.add_parser("config", help="print an MCP client config (mcpServers JSON or Codex TOML)")
    p.add_argument("--format", choices=("json", "codex"), default="json",
                   help="print mcpServers JSON (default) or a Codex config.toml snippet")
    _add_common_relink(p)
    _add_common_ports(p)
    p.add_argument("--root", action="append", default=None, metavar="DIR", help="allowed root (repeatable; default: cwd; emitted as an absolute path)")
    p.add_argument("--allow-write", action="store_true", help="enable write tools in the generated server config")
    p.add_argument("--python", metavar="EXE", default=None, help="Python executable for the MCP server command (default: current interpreter)")
    p.set_defaults(func=agent_mod.cmd_agent_config)
    p = asub.add_parser("call", help="call one tool directly with the same policy/envelope as MCP")
    p.add_argument("tool", metavar="TOOL", help="tool name (see `rmtool agent manifest`)")
    p.add_argument("--args", metavar="JSON", default=None, help="tool arguments as a JSON object (default: {})")
    p.add_argument("--args-file", metavar="FILE", default=None, help="read tool arguments (JSON object) from FILE")
    _add_common_relink(p)
    _add_common_ports(p)
    p.add_argument("--root", action="append", default=None, metavar="DIR", help="allowed root (repeatable; default: cwd)")
    p.add_argument("--allow-write", action="store_true", help="enable write tools (default: read-only)")
    p.add_argument("--json", action="store_true", help="print the result envelope as JSON (same shape as MCP structuredContent)")
    p.set_defaults(func=agent_mod.cmd_agent_call)

    from .ml import runner as ml_runner

    ml_p = sub.add_parser(
        "ml",
        help="offline micro-ML assistants (log diagnoser, cross-version addr matcher, motion anomaly, 3-in-1 trinity)",
    )
    ml_p.set_defaults(func=lambda _args, _parser=ml_p: (_parser.print_help(), 0)[1])
    mlsub = ml_p.add_subparsers(dest="ml_command", metavar="ACTION")

    p = mlsub.add_parser("info", help="list bundled .rmnet micro-models (params, size, quant)")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ml_runner.cmd_ml_info)

    p = mlsub.add_parser("diagnose", help="diagnose a Relink log.txt with offline micro-model + MHGU entity lookup")
    p.add_argument("log_file", metavar="LOG", help="path to log.txt")
    p.add_argument("--trinity", action="store_true", help="use the 3-in-1 unified model instead of specialist")
    p.add_argument("--top", type=int, default=3, help="number of top predictions (default: 3)")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ml_runner.cmd_ml_diagnose)

    p = mlsub.add_parser("match-addr", help="match a recompiled C function against candidate .c files (MHGU <-> MHXX)")
    p.add_argument("query_c", metavar="QUERY_C", help="file containing the query recompiled C function")
    p.add_argument("target", metavar="TARGET", help="target .c file or directory of generated .c files")
    p.add_argument("--trinity", action="store_true", help="use the 3-in-1 unified model instead of specialist")
    p.add_argument("--top", type=int, default=5, help="number of top candidate matches (default: 5)")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ml_runner.cmd_ml_match_addr)

    p = mlsub.add_parser("check-motion", help="check a monster/weapon motion JSON record for out-of-distribution anomalies")
    p.add_argument("motion_json", metavar="MOTION_JSON", help="path to motion/hitbox JSON object")
    p.add_argument("--trinity", action="store_true", help="use the 3-in-1 unified model instead of specialist")
    p.add_argument("--top", type=int, default=3, help="number of top anomalous fields (default: 3)")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ml_runner.cmd_ml_check_motion)

    p = mlsub.add_parser("feedback", help="record a user-verified log or motion sample into local feedback.jsonl")
    p.add_argument("kind", choices=("log", "motion"), help="feedback domain")
    p.add_argument("file", metavar="FILE", help="path to log.txt or motion.json")
    p.add_argument("--label", default=None, help="correct log class id (for kind=log)")
    p.add_argument("--anomaly", action="store_true", help="mark motion sample as anomaly (default: normal)")
    p.add_argument("--note", default="", help="optional short note")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ml_runner.cmd_ml_feedback)

    p = mlsub.add_parser("adapt", help="incrementally adapt personal .rmnet models from local feedback.jsonl")
    p.add_argument("--steps", type=int, default=35, help="adaptation steps (default: 35)")
    p.add_argument("--lr", type=float, default=1.5e-3, help="adaptation learning rate (default: 1.5e-3)")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ml_runner.cmd_ml_adapt)

    p = mlsub.add_parser("reset", help="remove personal adapted .rmnet overrides and revert to factory weights")
    p.add_argument("--clear-feedback", action="store_true", help="also delete local feedback.jsonl")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ml_runner.cmd_ml_reset)

    from .ai import runner as ai_runner

    ai_p = sub.add_parser(
        "ai",
        help="train, simulate, and export micro-neural Monster AI policies for RmMonsterHookV1 (event 43/44)",
    )
    ai_p.set_defaults(func=lambda _args, _parser=ai_p: (_parser.print_help(), 0)[1])
    aisub = ai_p.add_subparsers(dest="ai_command", metavar="ACTION")

    p = aisub.add_parser("init", help="generate a declarative Monster AI move/personality JSON template")
    p.add_argument("--monster-id", default="custom-wyvern", help="monster identifier (default: custom-wyvern)")
    p.add_argument("--name", default=None, help="human-readable monster name")
    p.add_argument("-o", "--out", default="monster_ai.json", help="output JSON path (default: monster_ai.json)")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ai_runner.cmd_ai_init)

    p = aisub.add_parser("train", help="train or fine-tune an INT8 .rmnet Monster AI brain from spec + CSV/JSONL/JSON traces")
    p.add_argument("spec", metavar="SPEC_JSON", help="path to monster_ai.json")
    p.add_argument("-o", "--out", default="monster_brain.rmnet", help="output .rmnet path")
    p.add_argument("--traces", default=None, metavar="FILE", help="optional CSV, JSONL, or JSON array combat traces for imitation learning")
    p.add_argument("--trace-weight", type=int, default=4, help="repeat weight for imported traces (default: 4)")
    p.add_argument("--resume", default=None, metavar="BRAIN_RMNET", help="resume/fine-tune from an existing monster_ai .rmnet file")
    p.add_argument("--hidden", default=None, help="override hidden layer sizes, e.g. 64,32 or 128,64 (ignored when --resume)")
    p.add_argument("--samples", type=int, default=2400, help="synthetic state samples from spec (0 = pure traces; default: 2400)")
    p.add_argument("--epochs", type=int, default=40, help="training epochs (default: 40)")
    p.add_argument("--lr", type=float, default=None, help="learning rate override (default: 3.5e-3, or 1.5e-3 with --resume)")
    p.add_argument("--seed", type=int, default=42, help="RNG seed")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ai_runner.cmd_ai_train)

    p = aisub.add_parser("sim", help="run offline combat sandbox probes and anti-spam diversity check on a .rmnet brain")
    p.add_argument("brain", metavar="BRAIN_RMNET", help="path to trained monster_brain.rmnet")
    p.add_argument("--steps", type=int, default=400, help="simulated combat turns (default: 400)")
    p.add_argument("--seed", type=int, default=42, help="RNG seed")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ai_runner.cmd_ai_sim)

    p = aisub.add_parser("export", help="export a trained .rmnet brain as zero-dependency Lua or C99 header code")
    p.add_argument("brain", metavar="BRAIN_RMNET", help="path to trained monster_brain.rmnet")
    p.add_argument("--target", choices=("lua", "c"), required=True, help="export language (lua or c)")
    p.add_argument("-o", "--out", required=True, help="output .lua or .h path")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=ai_runner.cmd_ai_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    # Python otherwise encodes redirected Windows output using the ANSI code page.
    if argv is None and os.name == "nt" and not os.environ.get("PYTHONIOENCODING"):
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = build_parser()
    args, extras = parser.parse_known_args(argv)
    if extras:
        # Raw passthrough commands collect unknown tokens in their original order:
        # ``pack`` forwards to rmod_pack.py; ``ports <action>`` forwards the rest
        # to the selected Monster-Ports tool.
        raw_attr: str | None = None
        if getattr(args, "command", None) == "pack":
            raw_attr = "pack_args"
        elif getattr(args, "command", None) == "compat-report":
            raw_attr = "compat_args"
        elif getattr(args, "command", None) == "identity":
            raw_attr = "identity_args"
        elif getattr(args, "command", None) == "ports" and getattr(args, "ports_command", None) not in (None, "mh4g"):
            raw_attr = "args"
        if raw_attr is None:
            parser.error("unrecognized arguments: " + " ".join(extras))
        setattr(args, raw_attr, list(extras))
    if getattr(args, "command", None) == "pack" and not getattr(args, "pack_args", None):
        args.pack_args = []
    if getattr(args, "command", None) == "compat-report" and not getattr(args, "compat_args", None):
        args.compat_args = []
    if getattr(args, "command", None) == "identity" and not getattr(args, "identity_args", None):
        args.identity_args = []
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
