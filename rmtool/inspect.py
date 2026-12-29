"""Static inspection of Runtime Mod packages (manifest + WASM/Native artifacts).

Pure Python, read-only: never executes mod code.  WASM parsing covers the
sections needed to list imports/exports (type/import/export); unknown sections
are skipped.  Native binaries are identified by magic and, when a symbol tool
(``llvm-nm``/``nm``) is available, checked for the ``rmod_init`` export.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from . import catalog
from .relink import RelinkRepo

NATIVE_MAGIC = (
    (b"MZ", "pe"),
    (b"\x7fELF", "elf"),
    (b"\xfe\xed\xfa\xce", "macho"),
    (b"\xce\xfa\xed\xfe", "macho"),
    (b"\xfe\xed\xfa\xcf", "macho"),
    (b"\xcf\xfa\xed\xfe", "macho"),
    (b"\xca\xfe\xba\xbe", "macho"),
)


def parse_mod_ini(path: Path) -> dict[str, dict[str, str]]:
    """Parse ``mod.ini``-style sections/keys (inline ``#`` comments removed)."""
    sections: dict[str, dict[str, str]] = {}
    current = "mod"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return sections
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
    return sections


# --------------------------------------------------------------------------- WASM reader


class WasmError(ValueError):
    pass


def _uleb(data: bytes, offset: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if offset >= len(data):
            raise WasmError("truncated LEB128")
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7
        if shift > 35:
            raise WasmError("LEB128 too long")


def _name(data: bytes, offset: int) -> tuple[str, int]:
    length, offset = _uleb(data, offset)
    end = offset + length
    if end > len(data):
        raise WasmError("truncated name")
    return data[offset:end].decode("utf-8", errors="replace"), end


def _limits(data: bytes, offset: int) -> int:
    flags, offset = _uleb(data, offset)
    _minimum, offset = _uleb(data, offset)
    if flags & 1:
        _maximum, offset = _uleb(data, offset)
    return offset


def parse_wasm(data: bytes) -> dict[str, object]:
    """Parse enough of a WASM module to report imports and exports."""
    if len(data) < 8 or data[:4] != b"\x00asm":
        raise WasmError("not a WASM binary (missing \\0asm magic)")
    version = int.from_bytes(data[4:8], "little")
    if version != 1:
        raise WasmError(f"unsupported WASM version {version}")
    imports: list[dict[str, object]] = []
    exports: list[dict[str, object]] = []
    offset = 8
    while offset < len(data):
        section_id = data[offset]
        offset += 1
        size, offset = _uleb(data, offset)
        end = offset + size
        if end > len(data):
            raise WasmError("truncated section")
        body = data[offset:end]
        offset = end
        if section_id == 2:  # import
            pos = 0
            count, pos = _uleb(body, pos)
            for _ in range(count):
                module, pos = _name(body, pos)
                name, pos = _name(body, pos)
                if pos >= len(body):
                    raise WasmError("truncated import kind")
                kind = body[pos]
                pos += 1
                kind_name = {0: "func", 1: "table", 2: "memory", 3: "global", 4: "tag"}.get(kind, f"kind{kind}")
                if kind == 0:
                    _idx, pos = _uleb(body, pos)
                elif kind == 1:
                    pos += 1  # element type
                    pos = _limits(body, pos)
                elif kind == 2:
                    pos = _limits(body, pos)
                elif kind == 3:
                    pos += 2  # value type + mutability
                elif kind == 4:
                    pos += 2  # attribute + type index
                imports.append({"module": module, "name": name, "kind": kind_name})
        elif section_id == 7:  # export
            pos = 0
            count, pos = _uleb(body, pos)
            for _ in range(count):
                name, pos = _name(body, pos)
                if pos >= len(body):
                    raise WasmError("truncated export kind")
                kind = body[pos]
                pos += 1
                index, pos = _uleb(body, pos)
                exports.append(
                    {"name": name, "kind": {0: "func", 1: "table", 2: "memory", 3: "global"}.get(kind, f"kind{kind}"), "index": index}
                )
    return {"version": version, "imports": imports, "exports": exports}


# --------------------------------------------------------------------------- target inspection


def _filesize(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _symbol_check(path: Path) -> dict[str, object]:
    """Best-effort ``rmod_init`` symbol check with a locally available tool."""
    for tool in ("llvm-nm", "nm"):
        exe = shutil.which(tool)
        if not exe:
            continue
        args = [exe]
        if tool == "nm" and path.suffix.lower() in (".so", ".dll", ".dylib"):
            args.append("-D")
        elif tool == "llvm-nm":
            args.append("--defined-only")
        try:
            proc = subprocess.run([*args, str(path)], capture_output=True, encoding="utf-8", errors="replace", timeout=10)
        except (OSError, subprocess.SubprocessError):
            continue
        names = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", proc.stdout or ""))
        return {"tool": Path(exe).name, "rmod_init": "rmod_init" in names}
    return {"tool": None, "rmod_init": None}


def inspect_target(repo: RelinkRepo, target: str | Path) -> dict[str, object]:
    """Inspect a mod directory (manifest + referenced artifact checks)."""
    path = Path(target).expanduser()
    if path.is_file() and path.name.lower() == "mod.ini":
        path = path.parent
    if not path.is_dir():
        return {"tool": "rmtool", "target": str(path), "ok": False, "errors": [f"not a directory: {path}"], "warnings": []}
    mod_dir = path.resolve()
    manifest = parse_mod_ini(mod_dir / "mod.ini")
    meta = manifest.get("mod", {})
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, object] = {}
    if not (mod_dir / "mod.ini").is_file():
        errors.append("missing mod.ini")
    tel: dict[str, object] = {"id": meta.get("id"), "name": meta.get("name"), "version": meta.get("version"), "kind": meta.get("kind")}
    mod_id = meta.get("id")
    if mod_id and mod_id != mod_dir.name:
        warnings.append(f"mod.ini id '{mod_id}' does not match folder name '{mod_dir.name}'")
    kind = meta.get("kind", "")
    if kind == "lua":
        entry = meta.get("lua", "")
        file = mod_dir / entry if entry else None
        exists = bool(file and file.is_file())
        checks["lua"] = {"entry": entry, "exists": exists}
        if not exists:
            errors.append(f"missing lua entry '{entry}'")
    elif kind == "wasm":
        entry = meta.get("wasm", "")
        file = mod_dir / entry if entry else None
        if not file or not file.is_file():
            errors.append(f"missing wasm file '{entry}'")
            checks["wasm"] = {"file": entry, "exists": False}
        else:
            try:
                parsed = parse_wasm(file.read_bytes())
            except (OSError, WasmError) as exc:
                errors.append(f"wasm parse error: {exc}")
                checks["wasm"] = {"file": entry, "exists": True, "size": _filesize(file), "error": str(exc)}
            else:
                imports = parsed["imports"]
                exports = parsed["exports"]
                export_names = [str(item["name"]) for item in exports]
                known = {str(item["name"]) for item in catalog.wasm_imports(repo)}
                rm_imports = [str(item["name"]) for item in imports if item["module"] == "rm"]
                unknown = [name for name in rm_imports if name not in known]
                non_rm = sorted({str(item["module"]) for item in imports if item["module"] != "rm"})
                if unknown:
                    warnings.append("unknown WASM imports (not in SDK rmod_wasm.h): " + ", ".join(unknown))
                for module in non_rm:
                    warnings.append("WASM imports from non-'rm' module: " + module)
                if "rmod_init" not in export_names:
                    errors.append("WASM module does not export rmod_init")
                checks["wasm"] = {
                    "file": entry,
                    "exists": True,
                    "size": _filesize(file),
                    "version": parsed["version"],
                    "imports": imports,
                    "exports": exports,
                    "known_imports": len(known),
                    "unknown_imports": unknown,
                }
        for key in ("aot", "aot_x86_64", "aot_aarch64"):
            if key in meta:
                aot = mod_dir / meta[key]
                if not aot.is_file():
                    warnings.append(f"{key} file missing: {meta[key]}")
    elif kind == "native":
        entry = meta.get("native", "")
        file = mod_dir / entry if entry else None
        if not file or not file.is_file():
            errors.append(f"missing native library '{entry}'")
            checks["native"] = {"file": entry, "exists": False}
        else:
            data = file.read_bytes()[:8]
            fmt = next((name for magic, name in NATIVE_MAGIC if data.startswith(magic)), None)
            if fmt is None:
                errors.append("native library format not recognised (expected PE/ELF/Mach-O)")
            symbol = _symbol_check(file) if fmt else {"tool": None, "rmod_init": None}
            if fmt and symbol.get("rmod_init") is False:
                warnings.append("rmod_init export not found by symbol tool (verify exports manually)")
            checks["native"] = {
                "file": entry,
                "exists": True,
                "size": _filesize(file),
                "format": fmt,
                "symbol_check": symbol,
            }
    elif kind:
        warnings.append(f"unknown mod kind '{kind}' (expected lua/native/wasm)")
    else:
        errors.append("missing mod kind")
    return {
        "tool": "rmtool",
        "target": str(mod_dir),
        "ok": not errors,
        "manifest": manifest,
        "meta": tel,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }
