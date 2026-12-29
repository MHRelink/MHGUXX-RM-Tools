"""Read-only Forge/RM coexistence scanner (M4 optional, non-core).

Boundary
--------
``rmtool coexist`` is an **optional, informational, read-only** helper.  It
only *detects* whether legacy Forge artifacts and Runtime Mods (RM API) appear
to share the same directory tree and prints coexistence hints.  It does **not**
develop, package, validate, load or execute Forge plugins/NROs, does not
modify any file, and no Forge code is included in RM-Tools.  Forge and RM are
two independent loaders; this scan only reports presence, never load order or
actual hook conflicts.  Related tools for the RM side: ``rmtool check``,
``rmtool audit`` and ``rmtool deps``; upstream coexistence rules live in
``MHGUXX-Relink docs/FORGE-COEXISTENCE.md``.

CLI
---
``rmtool coexist [PATH ...] [--json]``

* ``PATH ...``: directories to scan; with no path the current directory
  (``.``) is scanned.  Paths may be relative, nested or overlapping; results
  are deduplicated by absolute path.  A path that does not exist or is not a
  directory is fatal (exit 2).  Scanning is recursive with bounded traversal
  (see "Safety and bounds").
* ``--json``: print the machine-readable report (with ``--json`` a fatal error
  also prints an error report on stdout; the human error line goes to stderr).
* Exit codes: ``0`` scan completed (even when both RM and Forge are present;
  warnings never fail), ``2`` fatal (no roots, missing/invalid/unreadable
  root).  ``both_present`` is informational only.

Report schema (JSON)
--------------------
::

    {
      "tool": "rmtool 0.1.0",
      "command": "coexist",
      "ok": true,
      "roots": ["/abs/root", ...],
      "rm": {
        "count": 2,
        "mods": [{"id": "hello-f1", "path": "/abs/runtime_mods/hello-f1", "kind": "lua"}, ...],
        "dirs": ["/abs/runtime_mods", ...]
      },
      "forge": {
        "count": 3,
        "artifacts": [{"path": "/abs/mods/.../forgebench.nro", "type": "nro"}, ...],
        "dirs": ["/abs/mods", ...]
      },
      "both_present": false,
      "warnings": ["..."],
      "errors": []
    }

All paths are absolute and resolved.  Lists are deterministic: ``roots`` keeps
the requested order (deduplicated); ``rm.mods`` is sorted by path;
``rm.dirs`` / ``forge.dirs`` are sorted; ``forge.artifacts`` is sorted by
artifact type (``nro``, ``mods-dir``, ``plugins-dir``, ``forge-dir``,
``launcher-metadata``) then path; warnings/errors are deterministic.

* ``rm.mods``: every directory containing a ``mod.ini`` file.  ``id`` is the
  manifest ``[mod] id`` when present and non-empty, else the directory name;
  ``kind`` is ``lua`` / ``native`` / ``wasm`` from ``[mod] kind``
  (case-insensitive), falling back to the ``lua`` / ``wasm`` / ``native``
  entry key when ``kind`` is missing/unrecognized, else ``unknown``.  Manifest
  validity is deliberately not judged here (that is ``rmtool check``'s job).
* ``rm.dirs``: directories that hold RM mods (the parent of each mod folder
  when inside a scanned root, or the mod folder itself when a root is a single
  mod), plus every visited directory named ``runtime_mods`` (so an empty
  ``runtime_mods/`` root is still visible).
* ``forge.artifacts``: Forge plugin/mod artifacts.  ``type`` is one of:
  ``nro`` (a ``.nro`` file), ``mods-dir`` (a Forge ``mods/`` layout
  directory), ``plugins-dir`` (a Forge ``plugins/`` directory),
  ``forge-dir`` (a ``forge`` / ``forge-*`` / ``forge_*`` directory that looks
  like a Forge distribution), or ``launcher-metadata`` (a
  ``recomplauncher.json`` file).
* ``forge.dirs``: each directory artifact's own path plus the parent
  directory of each ``nro`` artifact (``launcher-metadata`` parents are not
  listed; launcher metadata is not a Forge plugin/mod layout).
* ``forge.count``: ``len(forge.artifacts)`` (``nro`` files plus recognized
  layout directories plus launcher metadata; it is **not** a count of Forge
  "mods").
* ``both_present``: at least one RM mod **and** at least one Forge plugin/mod
  artifact (``nro`` / ``mods-dir`` / ``plugins-dir`` / ``forge-dir``).
  ``launcher-metadata`` alone does **not** make ``both_present`` true, but it
  is still counted in ``forge.count`` / listed in ``forge.artifacts`` and
  explained in a warning.

Heuristics
----------
Detection is deliberately evidence-based to avoid flagging ordinary source
trees:

* **RM mod**: a directory that directly contains a regular file named
  ``mod.ini`` (case-insensitive).  Upstream layout: ``runtime_mods/<id>/mod.ini``
  (also commonly ``build/runtime_mods/<id>`` or a mod-root such as the SDK
  ``examples/`` directory or an author's ``mods/<id>/`` source folder).
* **``nro``**: any regular file whose name ends in ``.nro``
  (case-insensitive), wherever it appears under the scanned roots.  Upstream
  Forge plugins live at e.g. ``mods/nativeNX/plugins/*.nro`` or
  ``mods/<Name>/romfs/nativeNX/plugins/*.nro``; loose ``mhgu-sdk.nro`` /
  ``forgebench.nro`` files are also detected.  An ``.nro`` inside an RM mod
  directory may be an ``rm_native_forge_v1`` scoped companion or bundled
  asset; it is still reported as a ``nro`` artifact (with a warning).
* **``mods-dir``**: a directory named ``mods`` (case-insensitive) that
  contains at least one ``nro`` descendant, at least one ``romfs`` descendant
  that is **not** an RM mod's own romfs overlay (a ``romfs`` inside a folder
  that has ``mod.ini`` is an RM overlay, not Forge layout evidence), an
  immediate ``nativeNX`` child (``mods/nativeNX/...``), or a qualified
  ``plugins`` directory.  An empty ``mods/`` directory, or one holding only
  RM source mods without Forge evidence, is not flagged.
* **``plugins-dir``**: a directory named ``plugins`` (case-insensitive) that
  contains at least one ``nro`` descendant, has an ancestor directory named
  ``nativeNX`` or ``mods`` (covers ``mods/nativeNX/plugins``,
  ``mods/<Name>/romfs/nativeNX/plugins`` and ``romfs/nativeNX/plugins``), or
  whose direct parent is a ``forge`` / ``forge-*`` directory.  A bare
  ``plugins/`` directory with no NRO and no Forge context is ignored, as is a
  ``plugins/`` folder inside an RM mod outside a Forge path.
* **``forge-dir``**: a directory named ``forge`` or starting with
  ``forge-`` / ``forge_`` that contains (anywhere below it) an ``nro`` file,
  a ``romfs`` / ``nativeNX`` / ``mods`` directory, or a qualified ``plugins``
  directory (RM mod ``romfs``/``nativeNX``/``mods`` overlays inside a
  ``forge-*`` RM mod are ignored, just like the ``mods-dir`` rule).  This
  evidence requirement means non-artifact ``forge-*`` names such as the RM
  example ``forge-bridge`` or Forge plugin C sources (``poc/forge-bench``)
  are **not** flagged.
* **``launcher-metadata``**: a regular file named ``recomplauncher.json``
  (case-insensitive).  Launcher metadata is not a Forge plugin/mod by itself;
  it is only noted as informational metadata.
* **Legacy ``mhgu-sdk`` content plugins (``mhgu-sdk.nro`` /
  ``mhgu_sdk_runtime.nro``)**: files with those exact names (case-insensitive)
  remain ``nro`` artifacts (the JSON artifact schema stays ``{path, type}``)
  and additionally emit a dedicated warning.  Legacy mhgu-sdk content and RM
  registrations share the same GU tables, and a later conflicting ID in the
  same table is rejected: use distinct content IDs and back up the entire save
  directory before switching or mixing modes (upstream
  ``docs/FORGE-COEXISTENCE.md`` §2 and ``docs/RUNTIME-MODS-API.md`` §5.3.8).
  ``super-wzk/mhgu-mods`` ships this legacy SDK content; the warning is
  advisory only (no ``.nro`` is parsed) and does not change ``both_present``
  (the file already counts as an ``nro`` artifact).

Safety and bounds
-----------------
* Read-only: directories are listed with ``os.scandir`` and ``mod.ini`` files
  are read (at most ``MOD_INI_MAX_BYTES`` bytes, UTF-8 with replacement)
  purely to classify RM mods.  No file is written, created, deleted, renamed
  or executed; ``.nro`` files and ``recomplauncher.json`` contents are never
  read.  Nothing is imported or executed from the scanned tree.
* Symlinks are **not followed** (file or directory); each one is counted and
  reported in an aggregated warning.  This prevents symlink loops and avoids
  escaping the scanned roots.  An explicitly passed root that is itself a
  symlink to a directory is resolved and scanned (its resolved target is
  reported in ``roots``); Windows reparse points/junctions inside a scan are
  skipped like symlinks.
* Traversal is breadth-first and bounded: ``max_depth`` directory levels
  (default 10; a directory at depth 10 is listed, deeper directories are not
  descended), ``max_dirs`` directories inspected (default 3000), and
  ``max_entries`` directory entries inspected (default 30000).  Hitting a
  bound stops descending/scanning and adds a warning; it is never fatal.
* Noise directories are skipped by name for subdirectories only (an explicitly
  passed root is always scanned): VCS/editor/tool caches, build outputs, game
  data/cache and vendored trees -- see ``SKIP_DIRS`` and ``SKIP_DIR_PREFIXES``
  (``.git``, ``.work``, ``.venv``, ``node_modules``, ``__pycache__``,
  ``third_party``, ``dist``, ``generated``, ``data``, ``cache``, ``target``,
  ``obj``/``obj-*``, ``build-*``, ...).  ``build`` itself is **not** skipped
  because the upstream dev game folder is ``build/`` (with ``runtime_mods/``
  and ``mods/`` inside it); its ``data/`` and ``cache/`` children are skipped.
* Unreadable subdirectories produce a warning and the scan continues; an
  unreadable **root** is fatal (exit 2).  No permission checks are bypassed.
* No Forge formats, plugin signatures, NRO headers/versions or load order are
  validated; this is a naming/layout heuristic scan only.  It is not a
  security boundary, a virus scanner or a replacement for reading upstream
  ``docs/FORGE-COEXISTENCE.md`` and testing both loaders in game.

Registration and symlink safety are covered by ``tests/test_coexist.py`` and
``tests/test_rmtool.py``; temporary fixtures live under ``.work/tmp``.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from collections import deque
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import __version__

TOOL_VERSION = f"rmtool {__version__}"
COMMAND = "coexist"

# --------------------------------------------------------------------------- public constants

#: Traversal bounds (see module docstring).  Exposed so tests can exercise the
#: truncation warnings with tiny limits; the CLI uses the defaults.
DEFAULT_MAX_DEPTH = 10
DEFAULT_MAX_DIRS = 3000
DEFAULT_MAX_ENTRIES = 30000

#: Only the first N bytes of a ``mod.ini`` are read for classification.
MOD_INI_MAX_BYTES = 64 * 1024

KINDS = ("lua", "native", "wasm")

#: Forge artifact types, in report/human sort order.
ARTIFACT_TYPES = ("nro", "mods-dir", "plugins-dir", "forge-dir", "launcher-metadata")

#: Known legacy ``mhgu-sdk`` content plugin NRO names (case-insensitive).
#: They are still reported as ``nro`` artifacts and also trigger the legacy
#: mhgu-sdk coexistence warning (shared GU tables / same-table ID conflicts /
#: back up the save directory; see docs/FORGE-COEXISTENCE.md §2).
LEGACY_SDK_NRO_NAMES = frozenset({"mhgu-sdk.nro", "mhgu_sdk_runtime.nro"})

#: Subdirectory names skipped during traversal (lower-case comparison).  These
#: are tool/VCS/build/game-noise directories; an explicitly passed root is
#: never skipped, only its children.
SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".work",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".eggs",
        ".idea",
        ".vscode",
        ".vs",
        ".gradle",
        ".cache",
        "third_party",
        "dist",
        "generated",
        "data",
        "cache",
        "target",
        "coverage",
        "obj",
    }
)

#: Subdirectory name prefixes skipped during traversal (lower-case
#: comparison): ``obj-*`` build dirs and ``build-*`` build trees.  Plain
#: ``build`` is intentionally not skipped (upstream dev game folder).
SKIP_DIR_PREFIXES = ("obj-", "build-")


class CoexistError(RuntimeError):
    """Fatal coexistence-scan problem (no roots, missing/invalid/unreadable root).

    ``roots`` holds the resolved roots that were valid (``[]`` when none were);
    ``errors`` holds one message per invalid root (or the unreadable-root
    message).  The CLI turns this into exit code 2 and, with ``--json``, an
    :func:`error_report` payload on stdout plus the error line on stderr.
    """

    def __init__(self, message: str, *, roots: Sequence[str] | None = None, errors: Sequence[str] | None = None):
        super().__init__(message)
        self.roots = [str(item) for item in (roots or [])]
        self.errors = [str(item) for item in (errors or [message])]


# --------------------------------------------------------------------------- path helpers


def _is_under(path: str, parent: str) -> bool:
    """Return True when *path* equals *parent* or is below it (string paths)."""
    if path == parent:
        return True
    prefix = parent if parent.endswith(os.sep) else parent + os.sep
    return path.startswith(prefix)


def _has_ancestor(path: str, context: set[str]) -> bool:
    """Return True when a strict ancestor directory of *path* is in *context*."""
    parent = os.path.dirname(path)
    while parent and parent != path:
        if parent in context:
            return True
        upper = os.path.dirname(parent)
        if upper == parent:
            break
        parent = upper
    return False


def _is_link(entry: os.DirEntry[str]) -> bool:
    """True for symlinks and Windows reparse points/junctions (never followed)."""
    if entry.is_symlink():
        return True
    if os.name == "nt":
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            return True  # metadata unreadable: skip rather than risk following
        attributes = getattr(info, "st_file_attributes", 0)
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        if attributes & reparse:
            return True
    return False


# --------------------------------------------------------------------------- manifest parsing


def _parse_mod_meta(text: str) -> dict[str, str]:
    """Parse ``[mod]`` keys from ``mod.ini`` text (same grammar as upstream).

    Mirrors :func:`rmtool.inspect.parse_mod_ini`: inline ``#`` comments are
    stripped, unknown sections are ignored and malformed lines are skipped.
    """
    sections: dict[str, dict[str, str]] = {}
    current = "mod"
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch(r"\[([^\]]+)\]", line)
        if match:
            current = match.group(1).strip()
            sections.setdefault(current, {})
            continue
        match = re.match(r"([^=]+?)\s*=\s*(.*)$", line)
        if match:
            sections.setdefault(current, {})[match.group(1).strip()] = match.group(2).strip()
    return sections.get("mod", {})


def _read_mod_meta(path: str) -> tuple[dict[str, str], str | None]:
    """Read at most :data:`MOD_INI_MAX_BYTES` of *path*; return (manifest, error)."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(MOD_INI_MAX_BYTES)
    except OSError as exc:
        return {}, f"{path}: {exc}"
    text = data.decode("utf-8", errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    return _parse_mod_meta(text), None


def _classify_kind(meta: Mapping[str, str]) -> str:
    """Classify an RM mod as lua/native/wasm (fallback: entry key, else unknown)."""
    raw = str(meta.get("kind") or "").strip().lower()
    if raw in KINDS:
        return raw
    for kind in KINDS:
        if str(meta.get(kind) or "").strip():
            return kind
    return "unknown"


# --------------------------------------------------------------------------- root handling


def _coerce_roots(roots: Any) -> list[str]:
    if roots is None:
        return []
    if isinstance(roots, (str, os.PathLike)):
        return [os.fspath(roots)]
    return [os.fspath(item) if isinstance(item, os.PathLike) else str(item) for item in roots]


def _resolve_roots(roots: Any) -> list[Path]:
    """Validate and resolve scan roots; raise :class:`CoexistError` if any is invalid."""
    raw_list = _coerce_roots(roots)
    if not raw_list:
        raise CoexistError("no scan roots given (pass at least one directory)")
    resolved: list[Path] = []
    errors: list[str] = []
    seen: set[str] = set()
    for raw in raw_list:
        text = raw.strip()
        if not text:
            errors.append("empty root path")
            continue
        path = Path(text).expanduser()
        try:
            exists = path.exists()
        except OSError as exc:
            errors.append(f"root not accessible: {text}: {exc}")
            continue
        if not exists:
            errors.append(f"root not found: {text}")
            continue
        if not path.is_dir():
            errors.append(f"root is not a directory: {text}")
            continue
        try:
            resolved_path = path.resolve()
        except OSError as exc:
            errors.append(f"cannot resolve root: {text}: {exc}")
            continue
        key = str(resolved_path)
        if key not in seen:
            seen.add(key)
            resolved.append(resolved_path)
    if errors:
        raise CoexistError("; ".join(errors), roots=[str(item) for item in resolved], errors=errors)
    return resolved


# --------------------------------------------------------------------------- scanner


class _WalkState:
    """Mutable collections gathered while walking the scan roots."""

    def __init__(self) -> None:
        self.mod_dirs: set[str] = set()
        self.mod_ini_files: dict[str, str] = {}
        self.nro_files: set[str] = set()
        self.launcher_files: set[str] = set()
        self.mods_dirs: set[str] = set()
        self.plugins_dirs: set[str] = set()
        self.forge_named_dirs: set[str] = set()
        self.runtime_mods_dirs: set[str] = set()
        self.romfs_dirs: set[str] = set()
        self.native_nx_dirs: set[str] = set()
        self.unreadable: list[str] = []
        self.skipped_links: list[str] = []
        self.depth_limited = 0
        self.dirs_limited = False
        self.entries_limited = False

    def record_dir(self, path: str) -> None:
        """Record a directory's layout role by name (does not inspect contents)."""
        name = os.path.basename(path).lower()
        if name == "mods":
            self.mods_dirs.add(path)
        elif name == "runtime_mods":
            self.runtime_mods_dirs.add(path)
        elif name == "plugins":
            self.plugins_dirs.add(path)
        elif name == "romfs":
            self.romfs_dirs.add(path)
        elif name == "nativenx":
            self.native_nx_dirs.add(path)
        elif name == "forge" or name.startswith(("forge-", "forge_")):
            self.forge_named_dirs.add(path)


def _walk_roots(
    resolved_roots: list[Path],
    state: _WalkState,
    *,
    max_depth: int,
    max_dirs: int,
    max_entries: int,
) -> None:
    """Bounded, symlink-safe breadth-first walk filling *state* (read-only)."""
    root_strings = [str(root) for root in resolved_roots]
    for root in root_strings:
        state.record_dir(root)
    queue: deque[tuple[str, int, bool]] = deque((root, 0, True) for root in root_strings)
    visited: set[str] = set()
    dirs_visited = 0
    entries_seen = 0
    stop = False
    while queue and not stop:
        dirpath, depth, is_root = queue.popleft()
        if dirpath in visited:
            continue
        visited.add(dirpath)
        if dirs_visited >= max_dirs:
            state.dirs_limited = True
            break
        dirs_visited += 1
        try:
            iterator = os.scandir(dirpath)
        except OSError as exc:
            if is_root:
                message = f"cannot read root: {dirpath}: {exc}"
                raise CoexistError(message, roots=root_strings, errors=[message]) from exc
            state.unreadable.append(f"cannot scan directory: {dirpath}: {exc}")
            continue
        with iterator:
            for entry in iterator:
                entries_seen += 1
                if entries_seen > max_entries:
                    state.entries_limited = True
                    stop = True
                    break
                if _is_link(entry):
                    state.skipped_links.append(entry.path)
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    is_file = False if is_dir else entry.is_file(follow_symlinks=False)
                except OSError as exc:
                    state.unreadable.append(f"cannot stat entry: {entry.path}: {exc}")
                    continue
                if is_dir:
                    lower = entry.name.lower()
                    if lower in SKIP_DIRS or lower.startswith(SKIP_DIR_PREFIXES):
                        continue
                    state.record_dir(entry.path)
                    if depth < max_depth:
                        queue.append((entry.path, depth + 1, False))
                    else:
                        state.depth_limited += 1
                elif is_file:
                    lower = entry.name.lower()
                    if lower == "mod.ini":
                        state.mod_dirs.add(dirpath)
                        state.mod_ini_files[dirpath] = entry.path
                    elif lower.endswith(".nro"):
                        state.nro_files.add(entry.path)
                    elif lower == "recomplauncher.json":
                        state.launcher_files.add(entry.path)
                # Other entry types (FIFO, socket, device) are ignored.


def _rm_overlay(romfs: str, anchor: str, mod_dirs: set[str]) -> bool:
    """True when a ``romfs`` dir below *anchor* belongs to an RM mod.

    A Forge data mod is ``mods/<Name>/romfs/...`` with no ``mod.ini``.  RM mods
    may also carry a ``romfs/`` resource overlay, so a ``romfs`` inside a
    folder that has ``mod.ini`` (or under a ``mods`` / ``forge*`` dir that is
    itself an RM mod) is not Forge layout evidence.
    """
    parent = os.path.dirname(romfs)
    while True:
        if parent in mod_dirs:
            return True
        if parent == anchor:
            return False
        upper = os.path.dirname(parent)
        if upper == parent:
            return False
        parent = upper


def _discover_rm_mods(
    mod_dirs: Iterable[str], mod_ini_files: Mapping[str, str]
) -> tuple[list[dict[str, str]], list[str]]:
    """Build the sorted ``rm.mods`` list and any unreadable-``mod.ini`` warnings."""
    mods: list[dict[str, str]] = []
    warnings: list[str] = []
    for mdir in sorted(mod_dirs):
        # Use the actual directory entry name so case-insensitive mod.ini detection
        # (e.g. MOD.INI on a case-sensitive filesystem) can still read the manifest.
        meta, error = _read_mod_meta(mod_ini_files.get(mdir, os.path.join(mdir, "mod.ini")))
        if error is not None:
            warnings.append(f"cannot read mod.ini: {error}")
        mod_id = str(meta.get("id") or "").strip() or os.path.basename(mdir) or mdir
        mods.append({"id": mod_id, "path": mdir, "kind": _classify_kind(meta)})
    return mods, warnings


def _classify_forge(
    state: _WalkState, mods: list[dict[str, str]]
) -> tuple[list[dict[str, str]], list[str], int, list[str]]:
    """Classify Forge artifacts.

    Returns ``(artifacts, forge_dirs, presence_count, scoped_nro_paths)`` where
    ``presence_count`` excludes ``launcher-metadata`` and ``scoped_nro_paths``
    are ``.nro`` artifacts found inside RM mod directories.
    """
    # --- plugins dirs: nro inside, or Forge-context ancestor (nativeNX/mods), or direct child of forge*.
    plugin_context = state.native_nx_dirs | state.mods_dirs
    plugins_qualified: set[str] = set()
    for pdir in state.plugins_dirs:
        if any(_is_under(nro, pdir) for nro in state.nro_files):
            plugins_qualified.add(pdir)
        elif _has_ancestor(pdir, plugin_context):
            plugins_qualified.add(pdir)
        elif (
            os.path.dirname(pdir) in state.forge_named_dirs
            and os.path.dirname(pdir) not in state.mod_dirs
        ):
            plugins_qualified.add(pdir)

    # --- mods dirs: nro under, non-RM-overlay romfs under, immediate nativeNX child, or qualified plugins.
    mods_qualified: set[str] = set()
    for mdir in state.mods_dirs:
        if any(_is_under(nro, mdir) for nro in state.nro_files):
            mods_qualified.add(mdir)
            continue
        if any(
            _is_under(romfs, mdir) and not _rm_overlay(romfs, mdir, state.mod_dirs)
            for romfs in state.romfs_dirs
        ):
            mods_qualified.add(mdir)
            continue
        if any(_is_under(pdir, mdir) for pdir in plugins_qualified):
            mods_qualified.add(mdir)
            continue
        if any(os.path.dirname(native_nx) == mdir for native_nx in state.native_nx_dirs):
            mods_qualified.add(mdir)

    # --- forge/forge-* dirs: require concrete Forge evidence somewhere below.
    forge_qualified: set[str] = set()
    for fdir in state.forge_named_dirs:
        if any(_is_under(nro, fdir) for nro in state.nro_files):
            forge_qualified.add(fdir)
        elif any(_is_under(pdir, fdir) for pdir in plugins_qualified):
            forge_qualified.add(fdir)
        elif any(
            _is_under(romfs, fdir) and not _rm_overlay(romfs, fdir, state.mod_dirs)
            for romfs in state.romfs_dirs
        ):
            forge_qualified.add(fdir)
        elif any(
            _is_under(native_nx, fdir) and not _rm_overlay(native_nx, fdir, state.mod_dirs)
            for native_nx in state.native_nx_dirs
        ):
            forge_qualified.add(fdir)
        elif any(
            _is_under(mdir, fdir) and not _rm_overlay(mdir, fdir, state.mod_dirs)
            for mdir in state.mods_dirs
        ):
            forge_qualified.add(fdir)

    artifacts: list[dict[str, str]] = []
    artifacts.extend({"path": path, "type": "nro"} for path in sorted(state.nro_files))
    artifacts.extend({"path": path, "type": "mods-dir"} for path in sorted(mods_qualified))
    artifacts.extend({"path": path, "type": "plugins-dir"} for path in sorted(plugins_qualified))
    artifacts.extend({"path": path, "type": "forge-dir"} for path in sorted(forge_qualified))
    artifacts.extend({"path": path, "type": "launcher-metadata"} for path in sorted(state.launcher_files))
    order = {name: index for index, name in enumerate(ARTIFACT_TYPES)}
    artifacts.sort(key=lambda item: (order[item["type"]], item["path"]))

    forge_dirs: set[str] = set()
    for artifact in artifacts:
        if artifact["type"] == "launcher-metadata":
            continue
        if artifact["type"] == "nro":
            forge_dirs.add(os.path.dirname(artifact["path"]))
        else:
            forge_dirs.add(artifact["path"])

    rm_paths = [mod["path"] for mod in mods]
    scoped_nro = sorted(
        nro for nro in state.nro_files if any(_is_under(nro, mpath) for mpath in rm_paths)
    )
    presence_count = sum(1 for artifact in artifacts if artifact["type"] != "launcher-metadata")
    return artifacts, sorted(forge_dirs), presence_count, scoped_nro


def _format_path_list(paths: Sequence[str], limit: int = 5) -> str:
    shown = ", ".join(paths[:limit])
    if len(paths) > limit:
        shown += f" (+{len(paths) - limit} more)"
    return shown


def _legacy_sdk_warning(paths: Sequence[str]) -> str:
    """Advisory warning for known legacy ``mhgu-sdk`` content plugin NROs."""
    return (
        f"{len(paths)} legacy mhgu-sdk content plugin(s) detected: {_format_path_list(sorted(paths))} "
        "(mhgu-sdk.nro / mhgu_sdk_runtime.nro, shipped by super-wzk/mhgu-mods and older content packs): "
        "legacy mhgu-sdk content and RM registrations share the same GU tables, and a later conflicting ID "
        "in the same table is rejected — use distinct content IDs and back up the entire save directory "
        "before switching or mixing modes; see upstream docs/FORGE-COEXISTENCE.md §2 and "
        "docs/RUNTIME-MODS-API.md §5.3.8"
    )


def scan(
    roots: Any,
    *,
    max_depth: int = DEFAULT_MAX_DEPTH,
    max_dirs: int = DEFAULT_MAX_DIRS,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> dict[str, Any]:
    """Scan *roots* read-only for RM mods and Forge artifacts.

    ``roots`` is a directory path, or a sequence of directory paths (relative
    paths resolve against the current working directory; symlinked roots are
    resolved).  At least one root is required; a missing, non-directory or
    unreadable root raises :class:`CoexistError` (the CLI maps this to exit 2
    and an :func:`error_report` payload with ``--json``).  An empty directory
    is a valid root: the scan succeeds with zero mods/artifacts.

    The optional ``max_depth`` / ``max_dirs`` / ``max_entries`` limits bound
    the breadth-first walk (see the module docstring); exceeding them adds a
    warning, never an error.  Returns the JSON-serialisable report described
    in the module docstring (``ok`` is always ``True`` when this returns).
    """
    if max_depth < 0:
        raise ValueError("max_depth must be >= 0")
    if max_dirs < 1:
        raise ValueError("max_dirs must be >= 1")
    if max_entries < 0:
        raise ValueError("max_entries must be >= 0")

    resolved_roots = _resolve_roots(roots)
    state = _WalkState()
    _walk_roots(
        resolved_roots,
        state,
        max_depth=max_depth,
        max_dirs=max_dirs,
        max_entries=max_entries,
    )

    # --- warnings from the walk (deterministic order)
    warnings: list[str] = []
    if state.unreadable:
        warnings.extend(sorted(state.unreadable))
    if state.skipped_links:
        links = sorted(state.skipped_links)
        warnings.append(
            f"skipped {len(links)} symlink(s)/reparse point(s) (not followed; avoids loops and scanning outside roots): "
            + _format_path_list(links)
        )
    if state.depth_limited:
        warnings.append(
            f"scan depth limit reached (max_depth={max_depth}): {state.depth_limited} director"
            f"{'y' if state.depth_limited == 1 else 'ies'} not descended; results may be incomplete"
        )
    if state.dirs_limited:
        warnings.append(f"scan directory limit reached (max_dirs={max_dirs}); results may be incomplete")
    if state.entries_limited:
        warnings.append(f"scan entry limit reached (max_entries={max_entries}); results may be incomplete")

    # --- RM mods
    mods, manifest_warnings = _discover_rm_mods(state.mod_dirs, state.mod_ini_files)
    warnings.extend(manifest_warnings)

    # --- known legacy mhgu-sdk content plugins (exact NRO names; advisory only).
    legacy_sdk_paths = sorted(
        nro for nro in state.nro_files if os.path.basename(nro).lower() in LEGACY_SDK_NRO_NAMES
    )
    if legacy_sdk_paths:
        warnings.append(_legacy_sdk_warning(legacy_sdk_paths))

    root_strings = [str(root) for root in resolved_roots]
    rm_dirs: set[str] = set(state.runtime_mods_dirs)
    for mod in mods:
        mdir = mod["path"]
        parent = os.path.dirname(mdir)
        if parent and any(_is_under(parent, root) for root in root_strings):
            rm_dirs.add(parent)
        else:
            rm_dirs.add(mdir)

    # --- Forge artifacts
    artifacts, forge_dirs, presence_count, scoped_paths = _classify_forge(state, mods)
    both_present = bool(mods) and presence_count > 0

    # --- informational / coexistence warnings
    if state.launcher_files:
        launchers = sorted(state.launcher_files)
        warnings.append(
            "launcher metadata detected: "
            + _format_path_list(launchers)
            + " (recomplauncher.json is launcher metadata, not a Forge plugin/mod; listed as "
            "'launcher-metadata' and does not by itself make both_present true)"
        )
    if scoped_paths:
        warnings.append(
            f"{len(scoped_paths)} .nro artifact(s) are inside RM mod directories (possibly "
            "rm_native_forge_v1 scoped companions or bundled assets; still counted as Forge artifacts "
            "for both_present): " + _format_path_list(scoped_paths)
        )
    if both_present:
        warnings.append(
            f"both Runtime Mods ({len(mods)}) and Forge artifacts ({presence_count}) detected: both loaders "
            "coexist independently, but the same hook point, UI/input, or content ID may be touched twice — "
            "review conflicts manually"
        )
        warnings.append(
            "RM rm.hook/rm.REPLACE/rm.AROUND/rm.patch_* and Forge detours are not bridged (unbridged order: "
            "port -> RM BEFORE/AROUND -> Forge detour -> original -> RM AFTER); RM REPLACE over a Forge detour "
            "is refused unless rm.OVERRIDE is used; prefer one owner per feature"
        )
        warnings.append(
            "read-only coexistence check only: Forge artifacts were detected, not validated, loaded or "
            "modified; no Forge code is included in RM-Tools. See rmtool check/audit/deps and upstream "
            "docs/FORGE-COEXISTENCE.md"
        )
    elif not mods and presence_count == 0:
        warnings.append("no Runtime Mods (mod.ini) or Forge plugin/mod artifacts detected under the scanned roots")

    return {
        "tool": TOOL_VERSION,
        "command": COMMAND,
        "ok": True,
        "roots": root_strings,
        "rm": {"count": len(mods), "mods": mods, "dirs": sorted(rm_dirs)},
        "forge": {"count": len(artifacts), "artifacts": artifacts, "dirs": forge_dirs},
        "both_present": both_present,
        "warnings": warnings,
        "errors": [],
    }


# --------------------------------------------------------------------------- output


def error_report(roots: Sequence[str], errors: Sequence[str]) -> dict[str, Any]:
    """Build the JSON payload for a fatal scan error (``ok: false``, exit 2)."""
    messages = [str(item) for item in errors] or ["coexist scan failed"]
    return {
        "tool": TOOL_VERSION,
        "command": COMMAND,
        "ok": False,
        "roots": [str(item) for item in roots],
        "rm": {"count": 0, "mods": [], "dirs": []},
        "forge": {"count": 0, "artifacts": [], "dirs": []},
        "both_present": False,
        "warnings": [],
        "errors": messages,
    }


def format_text(report: Mapping[str, Any]) -> str:
    """Render a scan report as a human-readable summary."""
    roots = [str(root) for root in (report.get("roots") or [])]
    rm = report.get("rm") if isinstance(report.get("rm"), Mapping) else {}
    forge = report.get("forge") if isinstance(report.get("forge"), Mapping) else {}
    rm_mods = [mod for mod in (rm.get("mods") or []) if isinstance(mod, Mapping)]
    rm_dirs = [str(item) for item in (rm.get("dirs") or [])]
    artifacts = [artifact for artifact in (forge.get("artifacts") or []) if isinstance(artifact, Mapping)]
    forge_dirs = [str(item) for item in (forge.get("dirs") or [])]
    warnings = [str(item) for item in (report.get("warnings") or [])]
    errors = [str(item) for item in (report.get("errors") or [])]

    lines: list[str] = []
    lines.append("coexist: read-only Forge/RM coexistence scan")
    lines.append("roots: " + (", ".join(roots) if roots else "(none)"))
    lines.append(f"RM mods: {rm.get('count', len(rm_mods))}")
    for mod in rm_mods:
        lines.append(f"  - {mod.get('id')}  kind={mod.get('kind')}  {mod.get('path')}")
    lines.append("  RM dirs: " + (", ".join(rm_dirs) if rm_dirs else "(none)"))
    lines.append(f"Forge artifacts: {forge.get('count', len(artifacts))}")
    for artifact in artifacts:
        lines.append(f"  - {artifact.get('type')}  {artifact.get('path')}")
    lines.append("  Forge dirs: " + (", ".join(forge_dirs) if forge_dirs else "(none)"))
    both = bool(report.get("both_present"))
    lines.append(f"both_present: {'yes' if both else 'no'}")
    if warnings:
        lines.append("warnings:")
        for warning in warnings:
            lines.append(f"  - {warning}")
    else:
        lines.append("warnings: none")
    if errors:
        lines.append("errors:")
        for error in errors:
            lines.append(f"  - {error}")
    else:
        lines.append("errors: none")
    lines.append("Notes:")
    lines.append(
        "  - Read-only: detects artifacts only; never writes, loads, executes or validates Forge "
        "plugins/NROs; no Forge code is included in RM-Tools."
    )
    lines.append(
        "  - Forge and Runtime Mods (RM) are independent loaders that coexist at runtime; this scan "
        "reports presence only, not load order or hook conflicts."
    )
    lines.append("  - 只读检测：不修改、不加载、不验证 Forge；Forge 与 RM 独立共存；同时存在时请人工复核冲突。")
    if both:
        lines.append("  - Both present: review conflicts manually (same hook point/UI/input/content ID); see warnings above.")
    lines.append("Next:")
    lines.append("  - RM mods: rmtool check MOD_DIR | rmtool audit MOD_DIR | rmtool deps ROOT")
    lines.append("  - Coexistence rules: MHGUXX-Relink docs/FORGE-COEXISTENCE.md (external upstream; not bundled here)")
    if errors and not report.get("ok"):
        lines.append("coexist: FAILED (see errors above)")
    else:
        lines.append("coexist: OK (read-only scan; warnings do not fail; both_present is informational)")
    return "\n".join(lines)


def _print_error(message: str) -> None:
    print(f"rmtool: error: {message}", file=sys.stderr)


def run(args: Any) -> int:
    """Execute ``rmtool coexist``; returns 0 (scan completed) or 2 (fatal)."""
    as_json = bool(getattr(args, "json", False))
    raw_paths = _coerce_roots(getattr(args, "paths", None))
    effective = raw_paths or ["."]
    try:
        report = scan(effective)
    except CoexistError as exc:
        message = str(exc)
        _print_error(message)
        if as_json:
            print(json.dumps(error_report(exc.roots, exc.errors), ensure_ascii=False, indent=2))
        return 2
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_text(report))
    return 0
