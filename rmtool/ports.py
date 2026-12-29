"""Locate an MHGUXX-Monster-Ports checkout and invoke its existing tools.

Monster-Ports owns the vertical monster-port builders and the registry/catalog
tooling.  ``rmtool`` only discovers that checkout and calls its scripts from the
checkout root (the builders resolve ``tools/``, ``ports/`` and ``menu/``
relative to the repository root).
"""

from __future__ import annotations

import os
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
