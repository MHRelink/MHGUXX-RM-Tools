"""Locate an upstream MHGUXX-Relink checkout and invoke its RM SDK tools.

The RM API, its SDK scripts and its documentation live in MHGUXX-Relink.  This
module only discovers that checkout and runs the upstream scripts; it never
edits the Relink tree and never copies game data.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

#: Upstream Runtime Mods SDK entry points used by rmtool.
TOOL_SCRIPTS = {
    "new": "rmod_new.py",
    "list": "rmod_list.py",
    "check": "rmod_check.py",
    "audit": "rmod_audit.py",
    "pack": "rmod_pack.py",
    "compat": "rmod_compat.py",
    "identity": "rmod_identity.py",
}

#: Tools that every supported Relink checkout must provide.
CORE_TOOLS = ("new", "list", "check", "audit", "pack")

#: Marker file used to recognise a Relink checkout (public SDK entry point).
SDK_MARKER = Path("sdk/runtime-mod/rmod_check.py")

#: Author-facing docs used by ``rmtool doctor`` / ``info`` / ``api``.
API_DOC = Path("docs/RUNTIME-MODS-API.md")
GUIDE_DOC = Path("docs/RUNTIME-MODS-GUIDE.md")
MONSTERS_DOC = Path("docs/RUNTIME-MODS-MONSTERS.md")
SDK_README = Path("sdk/runtime-mod/README.md")


class RelinkError(RuntimeError):
    """Base class for Relink lookup/invocation errors."""


class RelinkNotFound(RelinkError):
    """No usable MHGUXX-Relink checkout could be located."""


class RelinkToolMissing(RelinkError):
    """The Relink checkout lacks one of the expected SDK tools."""


def _repo_root() -> Path:
    """Repository root of this tool (the directory above ``rmtool/``)."""
    return Path(__file__).resolve().parents[1]


def _is_relink_root(path: Path) -> bool:
    return path.is_dir() and (path / SDK_MARKER).is_file()


def _normalise_root(raw: str | os.PathLike[str]) -> Path | None:
    """Resolve a candidate path to a checkout root, or return None."""
    try:
        path = Path(raw).expanduser().resolve()
    except OSError:
        return None
    if _is_relink_root(path):
        return path
    # Accept a path to sdk/runtime-mod inside a checkout as a convenience.
    if path.name == "runtime-mod" and path.parent.name == "sdk":
        root = path.parent.parent
        if _is_relink_root(root):
            return root
    return None


def discover_relink(
    explicit: str | os.PathLike[str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> "RelinkRepo":
    """Find a MHGUXX-Relink checkout.

    An explicitly supplied ``--relink`` or ``MHGUXX_RELINK`` path is strict: if
    it is not a Relink checkout, no fallback discovery is attempted.  Otherwise
    the current directory (and parents) followed by sibling ``MHGUXX-Relink``
    checkouts are tried.
    """
    for source, raw in (("--relink", explicit), ("MHGUXX_RELINK", os.environ.get("MHGUXX_RELINK"))):
        if raw:
            root = _normalise_root(raw)
            if root is not None:
                return RelinkRepo(root)
            raise RelinkNotFound(
                f"{source} 指向的路径不是 MHGUXX-Relink 检出（需要 sdk/runtime-mod/rmod_check.py）：{raw}"
            )

    cwd_path = Path(cwd).expanduser().resolve() if cwd is not None else Path.cwd().resolve()
    seen: set[Path] = set()
    candidates: list[tuple[str, Path]] = []
    for parent in (cwd_path, *cwd_path.parents):
        candidates.append(("cwd", parent))
    root = _repo_root()
    for parent in (root.parent, *root.parents):
        candidates.append(("sibling", parent / "MHGUXX-Relink"))
    for source, raw in candidates:
        try:
            path = raw.expanduser().resolve()
        except OSError:
            continue
        if path in seen:
            continue
        seen.add(path)
        if _is_relink_root(path):
            return RelinkRepo(path)
    raise RelinkNotFound(
        "找不到 MHGUXX-Relink 检出（需要存在 sdk/runtime-mod/rmod_check.py）。\n"
        "请通过 --relink PATH、环境变量 MHGUXX_RELINK，或把当前目录放在 Relink 检出内后重试。"
    )


@dataclass(frozen=True)
class RelinkRepo:
    """A validated MHGUXX-Relink checkout."""

    root: Path

    @property
    def sdk_dir(self) -> Path:
        return self.root / "sdk" / "runtime-mod"

    def tool_path(self, name: str) -> Path:
        try:
            script = TOOL_SCRIPTS[name]
        except KeyError as exc:  # pragma: no cover - programming error
            raise RelinkToolMissing(f"unknown SDK tool: {name}") from exc
        return self.sdk_dir / script

    def has_tool(self, name: str) -> bool:
        return self.tool_path(name).is_file()

    def missing_core_tools(self) -> list[str]:
        return [name for name in CORE_TOOLS if not self.has_tool(name)]

    def has_doc(self, relative: str | Path) -> bool:
        return (self.root / relative).is_file()

    def git_version(self) -> str:
        """Best-effort Relink version string (never raises)."""
        try:
            proc = subprocess.run(
                ["git", "-C", str(self.root), "describe", "--tags", "--always", "--dirty"],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return "unknown"
        text = (proc.stdout or "").strip()
        return text if proc.returncode == 0 and text else "unknown"

    def run_tool(
        self,
        name: str,
        args: list[str],
        *,
        capture: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """Run an upstream SDK script with the caller's cwd and environment."""
        path = self.tool_path(name)
        if not path.is_file():
            raise RelinkToolMissing(
                f"Relink 检出缺少 sdk/runtime-mod/{TOOL_SCRIPTS.get(name, name)}：{self.root}"
            )
        env = os.environ.copy()
        env.setdefault("PYTHONUTF8", "1")
        if capture:
            return subprocess.run(
                [sys.executable, str(path), *args],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
        return subprocess.run([sys.executable, str(path), *args], env=env)
