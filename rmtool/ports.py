"""Locate an MHGUXX-Monster-Ports checkout and invoke its existing tools.

Monster-Ports owns the vertical monster-port builders and the registry/catalog
tooling.  ``rmtool`` only discovers that checkout and calls its scripts from the
checkout root (the builders resolve ``tools/``, ``ports/`` and ``menu/``
relative to the repository root).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

#: Logical name -> script under ``tools/`` in MHGUXX-Monster-Ports.
PORTS_SCRIPTS = {
    "registry": "registry.py",
    "build-menu": "build_menu.py",
    "build-port": "build_port.py",
    "map-port": "map_port.py",
    "quest": "quest.py",
    "fourth-gen": "fourth_gen.py",
    "pub-quests": "pub_quests.py",
    "arc-tool": "arc_tool.py",
    "texwrite": "texwrite.py",
    "tower-icons": "tower_icons.py",
    "source-check": "source_check.py",
}

#: Accept both hyphenated aliases and the raw file stem (e.g. ``build_menu``).
_ALIASES = {name: name for name in PORTS_SCRIPTS}
_ALIASES.update({name.replace("-", "_"): name for name in PORTS_SCRIPTS})
_ALIASES.update({f"{name}.py": name for name in PORTS_SCRIPTS})


class PortsError(RuntimeError):
    """Base class for Monster-Ports lookup/invocation errors."""


class PortsNotFound(PortsError):
    """No usable MHGUXX-Monster-Ports checkout could be located."""


class PortsToolMissing(PortsError):
    """The Monster-Ports checkout lacks one of the expected tools."""


def _is_ports_root(path: Path) -> bool:
    return path.is_dir() and (path / "tools" / "registry.py").is_file() and (path / "tools" / "build_menu.py").is_file()


def _normalise_root(raw: str | os.PathLike[str]) -> Path | None:
    try:
        path = Path(raw).expanduser().resolve()
    except OSError:
        return None
    return path if _is_ports_root(path) else None


def discover_ports(
    explicit: str | os.PathLike[str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> "PortsRepo":
    """Find a MHGUXX-Monster-Ports checkout (never clones or downloads).

    An explicit ``--ports`` or ``MHGUXX_MONSTER_PORTS`` path is strict; without
    one, cwd and its parents followed by sibling checkouts are tried.
    """
    for source, raw in (("--ports", explicit), ("MHGUXX_MONSTER_PORTS", os.environ.get("MHGUXX_MONSTER_PORTS"))):
        if raw:
            root = _normalise_root(raw)
            if root is not None:
                return PortsRepo(root)
            raise PortsNotFound(
                f"{source} 指向的路径不是 MHGUXX-Monster-Ports 检出（需要 tools/registry.py 与 tools/build_menu.py）：{raw}"
            )

    start = Path(cwd).expanduser().resolve() if cwd is not None else Path.cwd().resolve()
    seen: set[Path] = set()
    candidates: list[Path] = [start, *start.parents]
    root = Path(__file__).resolve().parents[1]
    for parent in (root.parent, *root.parents):
        candidates.append(parent / "MHGUXX-Monster-Ports")
    for raw in candidates:
        try:
            path = raw.expanduser().resolve()
        except OSError:
            continue
        if path in seen:
            continue
        seen.add(path)
        if _is_ports_root(path):
            return PortsRepo(path)
    raise PortsNotFound(
        "找不到 MHGUXX-Monster-Ports 检出（需要 tools/registry.py 与 tools/build_menu.py）。\n"
        "请先克隆 https://github.com/MHRelink/MHGUXX-Monster-Ports，然后通过 --ports PATH、"
        "环境变量 MHGUXX_MONSTER_PORTS，或把当前目录放在检出内后重试。"
    )


@dataclass(frozen=True)
class PortsRepo:
    """A validated MHGUXX-Monster-Ports checkout."""

    root: Path

    @property
    def tools_dir(self) -> Path:
        return self.root / "tools"

    def tool_path(self, name: str) -> Path:
        key = _ALIASES.get(name)
        if key is None:
            raise PortsToolMissing(f"unknown Monster-Ports tool: {name}")
        return self.tools_dir / PORTS_SCRIPTS[key]

    def has_tool(self, name: str) -> bool:
        try:
            return self.tool_path(name).is_file()
        except PortsToolMissing:
            return False

    def available_tools(self) -> list[str]:
        return [name for name in PORTS_SCRIPTS if self.has_tool(name)]

    def run_tool(
        self,
        name: str,
        args: list[str],
        *,
        capture: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """Run a Monster-Ports tool from the checkout root.

        The scripts in Monster-Ports resolve ``tools/``, ``ports/`` and ``menu/``
        relative to the repository root, so the child process runs with
        ``cwd=self.root``.  Relative paths in ``args`` are therefore relative to
        the Monster-Ports checkout; pass absolute paths when calling from a
        different working directory.
        """
        path = self.tool_path(name)
        if not path.is_file():
            raise PortsToolMissing(f"Monster-Ports 检出缺少 tools/{PORTS_SCRIPTS.get(_ALIASES.get(name, ''), name)}：{self.root}")
        env = os.environ.copy()
        env.setdefault("PYTHONUTF8", "1")
        if capture:
            return subprocess.run(
                [sys.executable, "-B", str(path), *args],
                cwd=str(self.root),
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
        return subprocess.run([sys.executable, "-B", str(path), *args], cwd=str(self.root), env=env)


# --------------------------------------------------------------------------- doctor

#: ``tool`` value used in ``ports`` JSON reports (matches other rmtool reporters).
REPORT_TOOL = "rmtool"

#: Tools that every usable MHGUXX-Monster-Ports checkout must provide.
DOCTOR_REQUIRED_TOOLS = ("registry", "build-port", "build-menu", "map-port")

#: Version required by the upstream registry/build scripts (``BUILD.md``).
MONSTER_PORTS_MIN_PYTHON = (3, 10)

#: Runtime header directory expected from an upstream Relink checkout.
RELINK_HEADER = ("runtime", "mod_native.h")

_CC_CANDIDATES = ("x86_64-w64-mingw32-gcc", "x86_64-w64-mingw32-gcc.exe", "gcc", "cc", "clang")
_MAKE_CANDIDATES = ("make", "mingw32-make", "gmake")
_NDK_ENV_VARS = ("ANDROID_NDK_HOME", "ANDROID_NDK_ROOT", "ANDROID_NDK", "NDK_ROOT", "NDK_HOME")
_NDK_SDK_ENV_VARS = ("ANDROID_HOME", "ANDROID_SDK_ROOT")
_NDK_HOST_TRIPLES = {"win32": "windows-x86_64", "linux": "linux-x86_64", "darwin": "darwin-x86_64"}


def _add_check(checks: list[dict[str, str]], name: str, status: str, detail: str) -> None:
    checks.append({"name": name, "status": status, "detail": detail})


def _command_version(path: str) -> str | None:
    """Return the first line of ``<path> --version``, or ``None`` (never raises)."""
    try:
        proc = subprocess.run(
            [path, "--version"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()
    return lines[0].strip()[:120] if lines else None


def _compiler_target(path: str) -> str | None:
    """Return ``<path> -dumpmachine`` (e.g. ``x86_64-w64-mingw32``), or ``None``."""
    try:
        proc = subprocess.run(
            [path, "-dumpmachine"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (proc.stdout or "").strip().splitlines()
    return lines[0].strip() if proc.returncode == 0 and lines else None


def _probe_tool(names: tuple[str, ...]) -> tuple[str | None, str | None, str | None]:
    """Find the first executable from ``names`` on ``PATH``."""
    for name in names:
        path = shutil.which(name)
        if path:
            return name, path, _command_version(path)
    return None, None, None


def _looks_like_ports_dir(path: Path) -> bool:
    """True for a directory that looks like an (incomplete) Monster-Ports checkout.

    Used so ``ports doctor --ports PATH`` can report *which* required file is
    missing (exit 1) instead of treating a checkout that lacks one of the two
    marker scripts as no checkout at all (exit 2).
    """
    if not path.is_dir():
        return False
    if any((path / name).is_dir() for name in ("tools", "ports", "menu")):
        return True
    return any((path / name).is_file() for name in ("BUILD.md", "requirements.txt", "CONTRIBUTING.md"))


def _doctor_root(explicit: str | os.PathLike[str] | PortsRepo | None, cwd: str | os.PathLike[str] | None) -> tuple[Path | None, str | None]:
    """Resolve the checkout root for ``doctor``; never raises for a missing checkout."""
    if isinstance(explicit, PortsRepo):
        return (explicit.root, None) if explicit.root.is_dir() else (None, f"Monster-Ports 检出不存在：{explicit.root}")
    try:
        return discover_ports(explicit=explicit, cwd=cwd).root, None
    except (PortsError, OSError) as exc:
        error = str(exc)
    raw = explicit if explicit else os.environ.get("MHGUXX_MONSTER_PORTS")
    if raw:
        try:
            candidate = Path(raw).expanduser().resolve()
        except (OSError, RuntimeError):
            candidate = None
        if candidate is not None and _looks_like_ports_dir(candidate):
            return candidate, None
    return None, error


def _ndk_clang_path(ndk: Path) -> Path | None:
    """Host ``clang`` path inside an Android NDK root, or ``None`` on unknown hosts."""
    host = _NDK_HOST_TRIPLES.get(sys.platform)
    if not host:
        return None
    return ndk / "toolchains" / "llvm" / "prebuilt" / host / "bin" / ("clang.exe" if os.name == "nt" else "clang")


def _discover_ndk(explicit: str | os.PathLike[str] | None = None) -> tuple[Path | None, str | None]:
    """Locate an Android NDK from ``--ndk``, environment variables or ``ANDROID_HOME/ndk``.

    Returns ``(path, None)`` when found, ``(None, reason)`` for an explicitly
    supplied invalid path or stale environment variable, and ``(None, None)``
    when no NDK is configured at all.
    """
    if explicit is not None:
        raw = str(explicit)
        if not raw.strip():
            return None, "--ndk path is empty"
        try:
            path = Path(raw).expanduser().resolve()
        except (OSError, RuntimeError):
            return None, f"invalid --ndk path: {raw}"
        if not path.is_dir():
            return None, f"--ndk directory not found: {raw}"
        return path, None
    bad_env: list[str] = []
    for variable in _NDK_ENV_VARS:
        raw = os.environ.get(variable)
        if not raw:
            continue
        try:
            path = Path(raw).expanduser().resolve()
        except (OSError, RuntimeError):
            bad_env.append(f"{variable}={raw}")
            continue
        if path.is_dir():
            return path, None
        bad_env.append(f"{variable}={raw}")
    for variable in _NDK_SDK_ENV_VARS:
        raw = os.environ.get(variable)
        if not raw:
            continue
        try:
            ndk_root = Path(raw).expanduser() / "ndk"
            if ndk_root.is_dir():
                versions = sorted((p for p in ndk_root.iterdir() if p.is_dir()), key=lambda p: p.name)
                if versions:
                    return versions[-1].resolve(), None
        except (OSError, RuntimeError):
            continue
    if bad_env:
        return None, "NDK not found at environment path(s): " + ", ".join(bad_env)
    return None, None


def _discover_relink_for_doctor(
    relink: str | os.PathLike[str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> tuple[object | None, str | None]:
    """Locate a Relink checkout for the optional header check (never raises)."""
    try:
        from .relink import SDK_MARKER, RelinkError, discover_relink
    except ImportError as exc:  # pragma: no cover - relink ships with rmtool
        return None, f"Relink discovery unavailable: {exc}"
    try:
        return discover_relink(explicit=relink, cwd=cwd), None
    except RelinkError as exc:
        error = str(exc)
    except OSError as exc:
        return None, str(exc)
    if relink or os.environ.get("MHGUXX_RELINK"):
        return None, error
    # Convenience for running from a workspace that contains ``./MHGUXX-Relink``.
    try:
        base = Path(cwd).expanduser().resolve() if cwd is not None else Path.cwd().resolve()
    except (OSError, RuntimeError):
        return None, error
    child = base / "MHGUXX-Relink"
    try:
        if child.is_dir() and (child / SDK_MARKER).is_file():
            return discover_relink(explicit=child), None
    except (RelinkError, OSError):
        pass
    return None, error


def _doctor_checks(
    root: Path,
    *,
    relink: str | os.PathLike[str] | None = None,
    ndk: str | os.PathLike[str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []
    tools_dir = root / "tools"

    # Required files/scripts: a usable checkout cannot run its tools without these.
    for name in DOCTOR_REQUIRED_TOOLS:
        script = PORTS_SCRIPTS[name]
        if (tools_dir / script).is_file():
            _add_check(checks, f"tools/{script}", "ok", f"found: tools/{script}")
        else:
            _add_check(checks, f"tools/{script}", "missing", f"missing required file: tools/{script}")

    ports_dir = root / "ports"
    if ports_dir.is_dir():
        _add_check(checks, "ports/", "ok", "found directory: ports/")
    else:
        _add_check(checks, "ports/", "missing", "missing required directory: ports/")

    # registry.py load() reads one ports/<module>/port.json per module directory.
    if not ports_dir.is_dir():
        _add_check(checks, "ports/*/port.json", "missing", "ports/ directory missing; registry data is unavailable")
    else:
        module_dirs = sorted((p for p in ports_dir.iterdir() if p.is_dir()), key=lambda p: p.name)
        names = [p.name for p in module_dirs]
        missing_json = [name for name in names if not (ports_dir / name / "port.json").is_file()]
        found_json = [name for name in names if (ports_dir / name / "port.json").is_file()]
        invalid_json: list[str] = []
        for name in found_json:
            try:
                json.loads((ports_dir / name / "port.json").read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                invalid_json.append(name)
        if not names:
            _add_check(checks, "ports/*/port.json", "missing", "no ports/<module>/port.json registry entries found")
        elif missing_json and not found_json:
            _add_check(
                checks,
                "ports/*/port.json",
                "missing",
                "missing required registry data: " + ", ".join(f"ports/{name}/port.json" for name in missing_json),
            )
        elif missing_json:
            _add_check(
                checks,
                "ports/*/port.json",
                "missing",
                "registry.py requires ports/<module>/port.json in every module directory; missing: "
                + ", ".join(f"ports/{name}/port.json" for name in missing_json),
            )
        elif invalid_json:
            _add_check(
                checks,
                "ports/*/port.json",
                "missing",
                "invalid JSON in registry data: " + ", ".join(f"ports/{name}/port.json" for name in invalid_json),
            )
        else:
            _add_check(checks, "ports/*/port.json", "ok", f"{len(found_json)} module(s): {', '.join(found_json)}")

    # Optional upstream tools (only the four required scripts above are checked strictly).
    optional = [name for name in PORTS_SCRIPTS if name not in DOCTOR_REQUIRED_TOOLS]
    missing_optional = [name for name in optional if not (tools_dir / PORTS_SCRIPTS[name]).is_file()]
    if missing_optional:
        _add_check(checks, "optional tools", "warn", "missing optional tool(s): " + ", ".join(missing_optional))
    else:
        _add_check(checks, "optional tools", "ok", f"all {len(optional)} optional tool(s) present: {', '.join(optional)}")

    # Optional toolchains: never fail doctor, only warn.
    version = sys.version.split()[0]
    if sys.version_info >= MONSTER_PORTS_MIN_PYTHON:
        _add_check(checks, "python", "ok", f"Python {version}")
    else:
        minimum = ".".join(str(part) for part in MONSTER_PORTS_MIN_PYTHON)
        _add_check(checks, "python", "warn", f"Python {version} (< {minimum}; Monster-Ports scripts require Python {minimum}+)")

    name, path, tool_version = _probe_tool(("git",))
    if path:
        _add_check(checks, "git", "ok", f"{tool_version or name} ({path})")
    else:
        _add_check(checks, "git", "warn", "git not found (optional; checkout version display and registry.py check --base need it)")

    mingw_name, mingw_path, mingw_version = _probe_tool(_CC_CANDIDATES)
    if mingw_path:
        target = _compiler_target(mingw_path)
        is_mingw = mingw_name.startswith("x86_64-w64-mingw32-gcc") or bool(
            target and target.startswith("x86_64-") and "mingw" in target
        )
        if is_mingw:
            detail = f"x86_64 MinGW-w64 GCC: {mingw_path}"
            if target:
                detail += f" (target {target})"
            elif mingw_version:
                detail += f" ({mingw_version})"
            _add_check(checks, "cc", "ok", detail)
        else:
            detail = f"found {mingw_name} at {mingw_path}"
            if target:
                detail += f" (target {target})"
            elif mingw_version:
                detail += f" ({mingw_version})"
            detail += "; build_port.py/build_menu.py require x86_64 MinGW-w64 GCC (--cc)"
            _add_check(checks, "cc", "warn", detail)
    else:
        _add_check(
            checks,
            "cc",
            "warn",
            "no C compiler found (gcc/cc/clang); build_port.py/build_menu.py require x86_64 MinGW-w64 GCC (--cc)",
        )

    name, path, tool_version = _probe_tool(_MAKE_CANDIDATES)
    if path:
        _add_check(checks, "make", "ok", f"{tool_version or name} ({path})")
    else:
        _add_check(checks, "make", "warn", "make not found (optional; Monster-Ports builds are driven by Python + GCC/NDK directly)")

    ndk_path, ndk_error = _discover_ndk(ndk)
    if ndk_path is None:
        _add_check(
            checks,
            "ndk",
            "warn",
            ndk_error
            or "NDK not discovered (optional; set ANDROID_NDK_HOME / ANDROID_NDK_ROOT / ANDROID_NDK or pass --ndk; build_port.py/build_menu.py need --ndk)",
        )
    else:
        clang = _ndk_clang_path(ndk_path)
        if clang is not None and clang.is_file():
            _add_check(checks, "ndk", "ok", f"{ndk_path} (host clang: {clang})")
        elif clang is None:
            _add_check(checks, "ndk", "ok", str(ndk_path))
        else:
            _add_check(
                checks,
                "ndk",
                "warn",
                f"{ndk_path} (missing host clang: {clang}; build_port.py/build_menu.py need the NDK LLVM prebuilt for this host)",
            )

    relink_repo, relink_error = _discover_relink_for_doctor(relink, cwd)
    if relink_repo is None:
        detail = (relink_error.splitlines()[0] if relink_error else "Relink checkout not found") + (
            " (optional; pass --relink or set MHGUXX_RELINK)"
        )
        _add_check(checks, "relink", "warn", detail)
        _add_check(checks, "relink header", "warn", "not checked: no Relink checkout discovered (optional; needed for --sdk mod_native.h)")
    else:
        relink_root = getattr(relink_repo, "root")
        _add_check(checks, "relink", "ok", f"found: {relink_root}")
        header = Path(relink_root).joinpath(*RELINK_HEADER)
        if header.is_file():
            _add_check(checks, "relink header", "ok", f"found: {header}")
        else:
            _add_check(
                checks,
                "relink header",
                "warn",
                f"missing runtime/mod_native.h in {relink_root} (build_port.py/build_menu.py need it via --sdk)",
            )

    return checks


def doctor(
    explicit: PortsRepo | str | os.PathLike[str] | None = None,
    *,
    relink: str | os.PathLike[str] | None = None,
    ndk: str | os.PathLike[str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> dict[str, object]:
    """Inspect a Monster-Ports checkout without writing anything.

    Returns the ``ports doctor`` report: ``{tool, command, action, ok, root,
    checks, missing, warnings}``.  Required files/scripts and registry data can
    produce ``missing``/exit 1; optional tools, toolchains and Relink headers
    only produce ``warnings``.  A missing/invalid checkout is reported with
    ``fatal: true`` and ``error`` (exit 2 via :func:`doctor_exit_code`).
    """
    root, error = _doctor_root(explicit, cwd)
    base: dict[str, object] = {"tool": REPORT_TOOL, "command": "ports", "action": "doctor"}
    if root is None:
        return {
            **base,
            "ok": False,
            "root": None,
            "checks": [],
            "missing": [],
            "warnings": [],
            "fatal": True,
            "error": error or "Monster-Ports checkout not found",
        }
    checks = _doctor_checks(root, relink=relink, ndk=ndk, cwd=cwd)
    missing = [check["name"] for check in checks if check["status"] == "missing"]
    warnings = [check["name"] for check in checks if check["status"] == "warn"]
    return {
        **base,
        "ok": not missing,
        "root": str(root),
        "checks": checks,
        "missing": missing,
        "warnings": warnings,
    }


def doctor_exit_code(report: dict[str, object]) -> int:
    """Exit code for a :func:`doctor` report: 0 ok, 1 required missing, 2 fatal."""
    if report.get("fatal"):
        return 2
    return 0 if report.get("ok") else 1


def format_doctor(report: dict[str, object]) -> str:
    """Format a :func:`doctor` report as human-readable text (CLI ``--json`` counterpart)."""
    if report.get("fatal"):
        lines = ["Monster-Ports: (not found)", f"ports doctor: FATAL: {report.get('error', 'Monster-Ports checkout not found')}"]
        return "\n".join(lines)
    lines = [f"Monster-Ports: {report.get('root')}"]
    tags = {"ok": "OK  ", "warn": "WARN", "missing": "MISS"}
    checks = report.get("checks") or []
    for check in checks:
        if not isinstance(check, dict):
            continue
        status = str(check.get("status", ""))
        tag = tags.get(status, status.upper() or "????")
        lines.append(f"[{tag}] {check.get('name', '?')}: {check.get('detail', '')}")
    missing = report.get("missing") or []
    warnings = report.get("warnings") or []
    if report.get("ok"):
        suffix = f" ({len(warnings)} warning(s))" if warnings else ""
        lines.append(f"ports doctor: OK{suffix}")
    else:
        suffix = f", {len(warnings)} warning(s)" if warnings else ""
        lines.append(f"ports doctor: {len(missing)} missing required item(s){suffix}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- registry check


def _parse_check_summary(stdout: str) -> dict[str, int] | None:
    """Parse ``registry.py check``'s ``OK: N modules, M active hunts`` trailer.

    Returns ``None`` when the trailer is absent (e.g. a failing check printed
    ``Registry error: ...`` or argparse failed) so callers can rely on the
    value only when counts were actually reported.
    """
    matches = re.findall(r"(?m)^OK:\s*(\d+)\s+modules?,\s*(\d+)\s+active hunts?\s*$", stdout or "")
    if not matches:
        return None
    modules, hunts = matches[-1]
    return {"modules": int(modules), "active_hunts": int(hunts)}


def check_json(
    repo: PortsRepo | str | os.PathLike[str] | list[str] | tuple[str, ...] | None = None,
    args: list[str] | tuple[str, ...] | str | os.PathLike[str] | None = None,
    *,
    explicit: str | os.PathLike[str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> dict[str, object]:
    """Run ``registry.py check <args>`` and return a structured report.

    When ``--json`` is passed to ``rmtool ports check`` the CLI calls this
    helper; without ``--json`` the CLI keeps the raw passthrough behaviour.
    ``args`` are the passthrough arguments only (e.g. ``["--mods", "out/x"]``),
    excluding the leading ``check`` action and excluding rmtool's own flags.

    Accepted call forms::

        check_json(["check", ...])                         # auto-discover checkout
        check_json(["--mods", "x"], explicit=ports_path)    # explicit --ports
        check_json(repo, ["--mods", "x"])                   # pre-discovered PortsRepo
        check_json(explicit=ports_path, args=["--mods", "x"])

    The report contains ``{tool, command, action, ok, returncode, root, args,
    stdout, stderr, summary}``; a missing/invalid checkout or an unlaunchable
    tool yields ``returncode: 2`` with ``fatal: true`` and ``error``.  The
    helper never raises :class:`PortsError`; the caller exits with
    ``report["returncode"]``.
    """
    tool_args: list[str]
    target: PortsRepo | str | os.PathLike[str] | None
    if isinstance(repo, (list, tuple)):
        tool_args = [str(item) for item in repo]
        target = None
        if isinstance(args, (str, os.PathLike)):
            if explicit is None:
                explicit = args
        elif args is not None:
            raise TypeError("check_json: pass check arguments either as the first argument or via args=, not both")
    else:
        tool_args = [str(item) for item in (args or [])]
        target = repo

    base: dict[str, object] = {"tool": REPORT_TOOL, "command": "ports", "action": "check"}

    def fatal_report(message: str, root: str | None) -> dict[str, object]:
        return {
            **base,
            "ok": False,
            "returncode": 2,
            "root": root,
            "args": list(tool_args),
            "stdout": "",
            "stderr": message,
            "summary": None,
            "fatal": True,
            "error": message,
        }

    if isinstance(target, PortsRepo):
        ports_repo = target
    else:
        try:
            ports_repo = discover_ports(explicit=target if target is not None else explicit, cwd=cwd)
        except (PortsError, OSError) as exc:
            return fatal_report(str(exc), None)
    root = str(ports_repo.root)
    try:
        proc = ports_repo.run_tool("registry", ["check", *tool_args], capture=True)
    except (PortsError, OSError) as exc:
        return fatal_report(str(exc), root)
    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    return {
        **base,
        "ok": proc.returncode == 0,
        "returncode": int(proc.returncode),
        "root": root,
        "args": list(tool_args),
        "stdout": stdout,
        "stderr": stderr,
        "summary": _parse_check_summary(stdout),
    }


# --------------------------------------------------------------------------- build preflight

_BUILD_PORT_OPTIONS = ("--root", "--sdk", "--cc", "--ndk", "--out")


def _issue(severity: str, code: str, message: str) -> dict[str, str]:
    return {"severity": severity, "code": code, "message": message}


def _resolve_build_path(root: Path, raw: str) -> Path:
    """Resolve a ``build_port.py`` path argument the way the child process will.

    ``run_tool`` starts ``build_port.py`` with ``cwd=<ports root>``, so relative
    paths are relative to the Monster-Ports checkout, not to rmtool's cwd.
    """
    try:
        candidate = Path(raw).expanduser()
    except (OSError, RuntimeError):
        candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = root / candidate
    return candidate


def _looks_like_path(raw: str) -> bool:
    return "/" in raw or "\\" in raw or Path(raw).is_absolute()


def _parse_build_args(raw_args: list[str]) -> tuple[dict[str, str], list[str], list[dict[str, str]]]:
    """Parse raw ``build_port.py`` arguments ``MODULE [--root X] [--sdk X] ...``."""
    tokens = [str(item) for item in (raw_args or [])]
    values: dict[str, str] = {}
    positionals: list[str] = []
    issues: list[dict[str, str]] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--dry-run":  # rmtool's flag if a caller left it in the passthrough list
            index += 1
            continue
        if token == "--":
            positionals.extend(tokens[index + 1:])
            break
        if token.startswith("--"):
            name, sep, value = token.partition("=")
            if name in _BUILD_PORT_OPTIONS:
                if sep:
                    values[name] = value
                    index += 1
                elif index + 1 < len(tokens) and not (tokens[index + 1].startswith("-") and tokens[index + 1] != "-"):
                    values[name] = tokens[index + 1]
                    index += 2
                else:
                    issues.append(_issue("error", "missing-value", f"argument {name}: expected one argument"))
                    index += 1
                continue
            issues.append(_issue("error", "unknown-argument", f"unrecognized argument: {token}"))
            index += 1
            continue
        if token.startswith("-") and token != "-":
            issues.append(_issue("error", "unknown-argument", f"unrecognized argument: {token}"))
            index += 1
            continue
        positionals.append(token)
        index += 1
    return values, positionals, issues


def _acquire_build_root(
    ports_root: PortsRepo | str | os.PathLike[str] | None,
    *,
    explicit: str | os.PathLike[str] | None = None,
) -> tuple[Path | None, str | None]:
    if isinstance(ports_root, PortsRepo):
        if ports_root.root.is_dir():
            return ports_root.root, None
        return None, f"Monster-Ports checkout not found: {ports_root.root}"
    if ports_root is None:
        try:
            return discover_ports(explicit=explicit).root, None
        except (PortsError, OSError) as exc:
            return None, str(exc)
    raw = str(ports_root)
    try:
        root = Path(raw).expanduser().resolve()
    except (OSError, RuntimeError):
        return None, f"invalid Monster-Ports path: {raw}"
    if not root.is_dir():
        return None, (
            f"Monster-Ports checkout not found: {raw}"
            "（需要包含 tools/registry.py 与 tools/build_menu.py 的 MHGUXX-Monster-Ports 检出）"
        )
    return root, None


def _analyze_build(
    ports_root: PortsRepo | str | os.PathLike[str] | None,
    raw_args: list[str] | tuple[str, ...] | None,
    *,
    explicit: str | os.PathLike[str] | None = None,
) -> dict[str, object]:
    tokens = [str(item) for item in (raw_args or [])]
    values, positionals, issues = _parse_build_args(tokens)
    root, root_error = _acquire_build_root(ports_root, explicit=explicit)
    module: str | None = None
    if not positionals:
        issues.append(_issue("error", "missing-module", "missing required MODULE argument (e.g. pink-rathian)"))
    else:
        module = positionals[0]
        for extra in positionals[1:]:
            issues.append(_issue("error", "unexpected-argument", f"unrecognized argument: {extra}"))
    if root is None:
        issues.append(_issue("error", "ports-not-found", root_error or "Monster-Ports checkout not found"))
        return {"root": None, "module": module, "values": values, "issues": issues}

    runner = root / "tools" / "build_port.py"
    if not runner.is_file():
        issues.append(
            _issue(
                "error",
                "build-port-missing",
                f"missing build script: tools/build_port.py (looked for {runner}); this does not look like a complete Monster-Ports checkout",
            )
        )
    if module is not None:
        if "\0" in module or module in (".", "..") or "/" in module or "\\" in module or Path(module).is_absolute():
            issues.append(
                _issue("error", "invalid-module", f"invalid build target name (must be a single ports/<module> directory name): {module!r}")
            )
        else:
            recipe = root / "ports" / module / "recipe.py"
            if not recipe.is_file():
                available = sorted(p.parent.name for p in (root / "ports").glob("*/recipe.py"))
                hint = f" (available: {', '.join(available)})" if available else " (no ports/*/recipe.py targets found)"
                issues.append(
                    _issue("error", "module-not-found", f"unknown build target {module!r}: ports/{module}/recipe.py not found{hint}")
                )
            elif not (root / "ports" / module / "port.json").is_file():
                issues.append(
                    _issue(
                        "warning",
                        "module-not-registered",
                        f"ports/{module}/port.json missing; build_port.py loads the registry and may reject an unregistered module",
                    )
                )

    out_raw = values.get("--out")
    if out_raw is None:
        issues.append(_issue("error", "missing-out", "--out is required: a new output directory for the runtime_mods tree"))
    elif not out_raw.strip():
        issues.append(_issue("error", "missing-out", "--out requires a non-empty path"))
    else:
        out_path = _resolve_build_path(root, out_raw)
        if os.path.lexists(out_path):
            issues.append(
                _issue(
                    "error",
                    "out-exists",
                    f"--out already exists: {out_raw} ({out_path}); build_port.py refuses to replace existing paths",
                )
            )
        else:
            parent = out_path.parent
            if parent.exists() and not parent.is_dir():
                issues.append(_issue("error", "out-parent-not-directory", f"--out parent is not a directory: {parent}"))

    sdk_raw = values.get("--sdk")
    if sdk_raw is None:
        issues.append(
            _issue(
                "warning",
                "missing-sdk",
                "--sdk not provided; build_port.py requires --sdk pointing to the Relink runtime directory containing mod_native.h",
            )
        )
    elif not sdk_raw.strip():
        issues.append(_issue("error", "sdk-not-found", "--sdk path is empty"))
    else:
        sdk_path = _resolve_build_path(root, sdk_raw)
        if not sdk_path.is_dir():
            issues.append(_issue("error", "sdk-not-found", f"--sdk directory not found: {sdk_raw} ({sdk_path})"))
        elif not (sdk_path / "mod_native.h").is_file():
            issues.append(_issue("error", "sdk-missing-header", f"--sdk must contain mod_native.h: {sdk_path}"))

    build_root_raw = values.get("--root")
    if build_root_raw is None:
        issues.append(
            _issue("warning", "missing-root", "--root not provided; build_port.py requires --root (parent directory of 04_assets)")
        )
    elif not build_root_raw.strip():
        issues.append(_issue("error", "root-not-found", "--root path is empty"))
    else:
        build_root_path = _resolve_build_path(root, build_root_raw)
        if not build_root_path.is_dir():
            issues.append(_issue("error", "root-not-found", f"--root directory not found: {build_root_raw} ({build_root_path})"))

    ndk_raw = values.get("--ndk")
    if ndk_raw is None:
        issues.append(_issue("warning", "missing-ndk", "--ndk not provided; build_port.py requires --ndk (Android NDK root)"))
    elif not ndk_raw.strip():
        issues.append(_issue("error", "ndk-not-found", "--ndk path is empty"))
    else:
        ndk_path = _resolve_build_path(root, ndk_raw)
        if not ndk_path.is_dir():
            issues.append(_issue("error", "ndk-not-found", f"--ndk directory not found: {ndk_raw} ({ndk_path})"))

    cc_raw = values.get("--cc")
    if cc_raw is None:
        issues.append(
            _issue("warning", "missing-cc", "--cc not provided; build_port.py requires --cc (x86_64 MinGW-w64 GCC path or command)")
        )
    elif not cc_raw.strip():
        issues.append(_issue("warning", "cc-not-found", "--cc path is empty"))
    elif _looks_like_path(cc_raw):
        cc_path = _resolve_build_path(root, cc_raw)
        if not cc_path.is_file():
            issues.append(
                _issue(
                    "warning",
                    "cc-not-found",
                    f"--cc executable not found: {cc_raw} ({cc_path}); build_port.py resolves --cc with shutil.which and requires x86_64 MinGW-w64 GCC",
                )
            )
    else:
        try:
            resolved_cc = shutil.which(cc_raw)
        except OSError:
            resolved_cc = None
        if resolved_cc is None:
            issues.append(
                _issue(
                    "warning",
                    "cc-not-found",
                    f"--cc {cc_raw!r} not found on PATH here; build_port.py resolves --cc with shutil.which (it may exist on the build host)",
                )
            )
    return {"root": root, "module": module, "values": values, "issues": issues}


def preflight_build(
    ports_root: PortsRepo | str | os.PathLike[str] | None = None,
    args: list[str] | tuple[str, ...] | None = None,
    *,
    explicit: str | os.PathLike[str] | None = None,
) -> list[dict[str, str]]:
    """Validate a ``build_port.py`` invocation without running it or writing anything.

    ``ports_root`` may be a :class:`PortsRepo`, a checkout path, or ``None`` to
    discover one (optionally via ``explicit``).  ``args`` are the raw
    ``build_port.py`` arguments (``MODULE --root ... --sdk ... --cc ... --ndk
    ... --out ...``; a stray ``--dry-run`` token is ignored).

    Returns a list of issue dicts ``{severity: "error"|"warning", code,
    message}``; an empty list means no findings.  Errors (exit 2 via
    :func:`preflight_exit_code`): missing/invalid ``MODULE`` or recipe, missing
    or existing ``--out``, invalid provided ``--sdk`` (needs ``mod_native.h``),
    invalid provided ``--root``/``--ndk``, missing ``tools/build_port.py``, and
    malformed/unknown arguments.  Because the task contract only requires
    ``--sdk``/``--ndk``/``--root`` checks "when provided", omitting one of
    those (or ``--cc``) is reported as a warning, not an error; a warning is
    also emitted when a recipe exists without ``port.json`` or when ``--cc``
    cannot be resolved here (it may be a PATH command on the build host).
    """
    analysis = _analyze_build(ports_root, args, explicit=explicit)
    return analysis["issues"]  # type: ignore[return-value]


def preflight_exit_code(issues: list[dict[str, str]]) -> int:
    """Exit code for preflight issues: 2 when any error is present, else 0."""
    return 2 if any(issue.get("severity") == "error" for issue in issues) else 0


def _build_command(root: Path, raw_args: list[str] | tuple[str, ...] | None) -> list[str]:
    tokens = [str(item) for item in (raw_args or []) if str(item) != "--dry-run"]
    return [sys.executable, "-B", str(root / "tools" / "build_port.py"), *tokens]


def format_build_plan(
    ports_root: PortsRepo | str | os.PathLike[str] | None = None,
    args: list[str] | tuple[str, ...] | None = None,
    issues: list[dict[str, str]] | None = None,
    *,
    explicit: str | os.PathLike[str] | None = None,
) -> str:
    """Format ``ports build --dry-run`` output: validation findings + would-run command.

    Nothing is written or executed.  ``would run`` is printed only when no
    error issue is present (warnings still allow a valid dry-run, exit 0).
    """
    raw_args = [str(item) for item in (args or [])]
    root, _root_error = _acquire_build_root(ports_root, explicit=explicit)
    if issues is None:
        analysis = _analyze_build(ports_root, raw_args, explicit=explicit)
        issues = analysis["issues"]  # type: ignore[assignment]
        module = analysis["module"]
    else:
        issues = [dict(issue) for issue in issues]
        _values, positionals, _parse_issues = _parse_build_args(raw_args)
        module = positionals[0] if positionals else None

    errors = [issue for issue in issues if issue.get("severity") == "error"]
    warnings = [issue for issue in issues if issue.get("severity") != "error"]
    lines = ["dry-run: ports build (validation only; nothing written)"]
    lines.append(f"Monster-Ports: {root if root is not None else '(not found)'}")
    if root is not None:
        lines.append(f"cwd: {root}")
    if module:
        lines.append(f"target: {module}")
    if errors:
        lines.append("errors:")
        for issue in errors:
            lines.append(f"  [ERROR] {issue.get('code', 'error')}: {issue.get('message', '')}")
    if warnings:
        lines.append("warnings:")
        for issue in warnings:
            lines.append(f"  [WARN] {issue.get('code', 'warning')}: {issue.get('message', '')}")
    if not errors and not warnings:
        lines.append("issues: none")
    if errors:
        suffix = f", {len(warnings)} warning(s)" if warnings else ""
        lines.append(f"validation: FAILED ({len(errors)} error(s){suffix})")
    else:
        suffix = f" ({len(warnings)} warning(s))" if warnings else ""
        lines.append(f"validation: OK{suffix}")
        if root is not None:
            command = _build_command(root, raw_args)
            lines.append(f"would run (cwd {root}): {subprocess.list2cmdline(command)}")
    return "\n".join(lines)
