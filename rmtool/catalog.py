"""Machine-readable RM API catalog extracted from a MHGUXX-Relink checkout.

Everything here is read-only and derived from the authoritative Relink sources:

* ``runtime/**/*.c``              → registered named hook points and host events
* ``tools/check_host_symbols.py`` → expected host exports (AST-evaluated literals, not executed)
* ``sdk/runtime-mod/wasm/rmod_wasm.h`` → WASM imports (``RM_IMPORT``)
* ``docs/RUNTIME-MODS-*.md``     → ``rm.*`` Lua API names and content batch root fields
* ``sdk/runtime-mod/mod.ini.example`` → manifest keys per section

The modules intentionally avoid executing upstream Python files; missing sources
produce empty sections instead of failing the whole catalog.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from .relink import RelinkRepo

SECTIONS = ("hooks", "events", "exports", "wasm_imports", "lua_api", "manifest", "content_fields", "capabilities")

_REQUIRED_MANIFEST_KEYS = {"id", "name", "version", "kind", "api", "game"}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _runtime_c_files(repo: RelinkRepo) -> list[Path]:
    runtime = repo.root / "runtime"
    if not runtime.is_dir():
        return []
    return sorted([*runtime.rglob("*.c"), *runtime.rglob("*.h")])


def hooks(repo: RelinkRepo) -> list[str]:
    """Registered named hook points (``rm_host_point_register("name", ...)``)."""
    names: set[str] = set()
    for path in _runtime_c_files(repo):
        text = _read(path)
        names.update(re.findall(r'rm_host_point_register\("([^"]+)"', text))
    return sorted(names)


def events(repo: RelinkRepo) -> list[str]:
    """Host-emitted events plus named points (the game emits events at named points)."""
    names: set[str] = set()
    for path in _runtime_c_files(repo):
        text = _read(path)
        names.update(re.findall(r'(?:runtime_mods_events_emit|rm_host_event_emit)\("([^"]+)"', text))
    names.update(hooks(repo))
    return sorted(names)


def exports(repo: RelinkRepo) -> list[str]:
    """Host exports expected by the upstream host-symbol ABI guard.

    The list is assembled from literal assignments to ``EXPORTS`` in
    ``tools/check_host_symbols.py`` using ``ast`` (the script is never executed).
    """
    path = repo.root / "tools" / "check_host_symbols.py"
    text = _read(path)
    if not text:
        return []
    names: list[str] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None
    if tree is not None:
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "EXPORTS" for t in node.targets):
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    continue
                if isinstance(value, (list, tuple)):
                    names = [str(item) for item in value]
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == "EXPORTS":
                if isinstance(node.op, ast.Add):
                    try:
                        value = ast.literal_eval(node.value)
                    except (ValueError, SyntaxError):
                        continue
                    if isinstance(value, (list, tuple)):
                        names.extend(str(item) for item in value)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                call = node.value
                if not isinstance(call.func, ast.Attribute) or not isinstance(call.func.value, ast.Name):
                    continue
                if call.func.value.id != "EXPORTS" or call.func.attr not in ("append", "extend") or not call.args:
                    continue
                try:
                    value = ast.literal_eval(call.args[0])
                except (ValueError, SyntaxError):
                    continue
                if call.func.attr == "append" and isinstance(value, str):
                    names.append(value)
                elif call.func.attr == "extend" and isinstance(value, (list, tuple)):
                    names.extend(str(item) for item in value)
    if not names:
        # Fallback if the upstream script is refactored: collect quoted identifiers.
        names = re.findall(r'"((?:rm_native_|runtime_mods_|ryu_|g_config|hle_|ldn_|room_)[A-Za-z0-9_]+)"', text)
    seen: set[str] = set()
    ordered: list[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def wasm_imports(repo: RelinkRepo) -> list[dict[str, str]]:
    """WASM imports declared with ``RM_IMPORT("name")`` in rmod_wasm.h."""
    path = repo.sdk_dir / "wasm" / "rmod_wasm.h"
    text = _read(path)
    entries: list[dict[str, str]] = []
    for match in re.finditer(r'RM_IMPORT\("([^"]+)"\)\s*(.*?);', text, re.S):
        name = match.group(1)
        signature = " ".join(match.group(2).split())
        entries.append({"name": name, "declaration": signature})
    return entries


def lua_api(repo: RelinkRepo) -> list[dict[str, object]]:
    """``rm.*`` names mentioned in the RM API/GUIDE docs with occurrence counts."""
    counts: dict[str, int] = {}
    for rel in ("docs/RUNTIME-MODS-API.md", "docs/RUNTIME-MODS-GUIDE.md"):
        text = _read(repo.root / rel)
        for name in re.findall(r"\brm\.([A-Za-z_][A-Za-z0-9_]*)", text):
            counts[name] = counts.get(name, 0) + 1
    return [{"name": name, "docs": counts[name]} for name in sorted(counts)]


def manifest(repo: RelinkRepo) -> list[dict[str, object]]:
    """Manifest keys and sample values parsed from ``sdk/runtime-mod/mod.ini.example``.

    ``mod.ini.example`` comments out optional keys and sections, so comment
    markers are stripped before parsing.  Dynamic dependency sections (keys are
    arbitrary mod ids) are skipped; ``[mod]`` and ``[load_order]`` keys are kept.
    """
    path = repo.sdk_dir / "mod.ini.example"
    text = _read(path)
    section = "mod"
    keys: list[dict[str, object]] = []
    seen: set[tuple[str, str]] = set()
    kept_sections = {"mod", "load_order"}
    for raw in text.splitlines():
        body = raw.strip()
        if not body or body.startswith(";"):
            continue
        if body.startswith("#"):
            body = body.lstrip("#").strip()
        body = body.split("#", 1)[0].strip()
        if not body:
            continue
        match = re.fullmatch(r"\[([^\]]+)\]", body)
        if match:
            section = match.group(1).strip()
            continue
        match = re.match(r"([A-Za-z0-9_][A-Za-z0-9_.-]*)\s*=\s*(.*)$", body)
        if not match:
            continue
        key = match.group(1).strip()
        sample = re.sub(r"\s+#.*$", "", match.group(2)).strip()
        if section not in kept_sections:
            continue
        if (section, key) in seen:
            continue
        seen.add((section, key))
        entry: dict[str, object] = {"section": section, "key": key, "sample": sample}
        if section == "mod":
            entry["required"] = key in _REQUIRED_MANIFEST_KEYS
        keys.append(entry)
    return keys


def content_fields(repo: RelinkRepo) -> list[str]:
    """Root fields accepted by a content batch, from the authoritative API doc."""
    text = _read(repo.root / "docs" / "RUNTIME-MODS-API.md")
    match = re.search(r"根对象只接受\s*\d+\s*个字段[：:]([^\n]+)", text)
    if not match:
        return []
    fields: list[str] = []
    for name in re.findall(r"`([a-z_][a-z0-9_]*)`", match.group(1)):
        if name not in fields:
            fields.append(name)
    return fields


def capabilities(repo: RelinkRepo) -> list[dict[str, object]]:
    """V18 capability IDs declared with ``#define RM_CAP_*`` in ``runtime/mod_capabilities.h``."""
    text = _read(repo.root / "runtime" / "mod_capabilities.h")
    entries: list[dict[str, object]] = []
    seen: set[int] = set()
    for match in re.finditer(
        r"^\s*#define\s+(RM_CAP_(?!FLAG_)[A-Z0-9_]+)\s+(0x[0-9a-fA-F]+)u?(?:\s*//\s*(.*))?$",
        text,
        re.M,
    ):
        macro = match.group(1)
        cap_id = int(match.group(2), 16)
        comment = (match.group(3) or "").strip()
        if cap_id in seen:
            continue
        seen.add(cap_id)
        entries.append(
            {
                "id": f"0x{cap_id:04x}",
                "macro": macro,
                "description": comment,
            }
        )
    entries.sort(key=lambda item: int(str(item["id"]), 16))
    return entries


def build_catalog(repo: RelinkRepo, sections: list[str] | tuple[str, ...] | None = None) -> dict[str, object]:
    """Build the selected catalog sections plus basic metadata."""
    selected = list(sections) if sections else list(SECTIONS)
    unknown = [name for name in selected if name not in SECTIONS]
    if unknown:
        raise ValueError("unknown catalog section(s): " + ", ".join(unknown))
    data: dict[str, object] = {
        "tool": "rmtool",
        "relink_version": repo.git_version(),
        "sections": selected,
    }
    builders = {
        "hooks": hooks,
        "events": events,
        "exports": exports,
        "wasm_imports": wasm_imports,
        "lua_api": lua_api,
        "manifest": manifest,
        "content_fields": content_fields,
        "capabilities": capabilities,
    }
    for name in selected:
        data[name] = builders[name](repo)
    return data
