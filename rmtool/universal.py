"""Opt-in native two-platform profile. Operate only on an explicit clean stage."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import struct
import zlib
import zipfile

from . import deps


def library_matches(path, windows):
    """Inspect image type and machine only. Never load native code."""
    with path.open("rb") as stream:
        header = stream.read(64)
        if windows:
            if len(header) < 64 or not header.startswith(b"MZ"):
                return False
            stream.seek(int.from_bytes(header[60:64], "little"))
            pe = stream.read(26)
            return (pe.startswith(b"PE\0\0\x64\x86") and pe[24:26] == b"\x0b\x02"
                    and bool(int.from_bytes(pe[22:24], "little") & 0x2000))
        return (len(header) == 64 and header.startswith(b"\x7fELF\x02\x01")
                and header[16:20] == b"\x03\0\xb7\0")


def linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def files_in(root):
    """Do not descend into links, junctions or accidental development trees."""
    seen = set()
    pending = [root]
    while pending:
        for path in sorted(pending.pop().iterdir()):
            name = path.relative_to(root).as_posix()
            key = name.casefold()
            if (linked(path) or key in seen or path.name.startswith(".")
                    or path.name.endswith((" ", ".")) or re.search(r'[<>:"\\|?*\x00-\x1f]', path.name)
                    or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", path.name.split(".")[0], re.I)):
                raise ValueError(f"link, hidden, conflicting or non-portable path: {name}")
            seen.add(key)
            if path.is_dir():
                if path.name.casefold() in {"target", "__pycache__", "node_modules", "build"}:
                    raise ValueError(f"development directory: {name}")
                pending.append(path)
            elif path.is_file():
                yield name, path
            else:
                raise ValueError(f"not a regular file: {name}")


def write_zip(files, out):
    # Exclusive creation keeps existing releases untouched, even on a failed build.
    with out.open("xb") as stream:
        try:
            with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, path in sorted(files.items()):
                    info = zipfile.ZipInfo(name)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.file_size = path.stat().st_size
                    with path.open("rb") as src, archive.open(info, "w") as dst:
                        shutil.copyfileobj(src, dst)
            stream.flush()
        except BaseException:
            stream.close()
            out.unlink()
            raise


def hud_png(path):
    """Structural preflight only. Never decompress untrusted pixels."""
    # ui_texture_file calls rm_host_asset_read before the image decoder.
    limit = 8 * 1024 * 1024
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    length = len(raw)
    if length > limit:
        raise ValueError("file exceeds Relink's 8 MiB asset limit")
    if not raw.startswith(bytes.fromhex("89504e470d0a1a0a")):
        raise ValueError("invalid PNG signature")
    at, pixels = 8, 0
    width = height = 0
    while at + 12 <= length:
        n, kind = struct.unpack_from(">I4s", raw, at)
        end = at + 8 + n
        if end + 4 > length:
            raise ValueError("truncated PNG chunk")
        if zlib.crc32(raw[at+4:end]) != int.from_bytes(raw[end:end+4], "big"):
            raise ValueError("invalid PNG chunk CRC")
        if at == 8:
            if kind != b"IHDR" or n != 13:
                raise ValueError("missing PNG IHDR")
            width, height = struct.unpack_from(">II", raw, at+8)
            if not (1 <= width <= 4096 and 1 <= height <= 4096):
                raise ValueError("Relink image dimensions must be 1..4096")
        elif kind == b"IHDR":
            raise ValueError("duplicate PNG IHDR")
        elif kind == b"IDAT":
            pixels += n
        elif kind == b"IEND":
            if n or not pixels:
                raise ValueError("invalid PNG end or missing image data")
            return width, height
        at = end + 4
    raise ValueError("incomplete PNG")


def build(stage: Path, resources, out=None):
    if linked(stage) or not stage.is_dir():
        raise ValueError("expected a dedicated staging directory")
    if out and (out.suffix.lower() != ".zip" or out.resolve().is_relative_to(stage.resolve())):
        raise ValueError("use a new .zip outside the staging directory")
    files = dict(files_in(stage))
    problems, warnings = [], []
    report = {"files": len(files), "problems": problems, "warnings": warnings}
    manifests = [s for s in files if re.fullmatch(r"runtime_mods/[^/]+/mod\.ini", s)]
    if len(manifests) != 1:
        problems.append("expected one runtime_mods/<id>/mod.ini")
        return report
    manifest = manifests[0]
    base = manifest[:-len("mod.ini")]
    sections, errors, _ = deps._parse_ini(files[manifest].read_text(encoding="utf-8-sig"))
    problems.extend(errors)
    mod = sections["mod"]
    mid, version = mod.get("id", ""), mod.get("version", "")
    report.update(id=mid, version=version)
    if not deps.MOD_ID_RE.fullmatch(mid) or mid != manifest.split("/")[1]:
        problems.append("invalid or mismatched module id")
    if mod.get("kind") != "native" or not deps.parse_version(version):
        problems.append("expected kind=native and a valid version")
    for field, ext in (("native_windows_x86_64", ".dll"), ("native_android_aarch64", ".so")):
        lib = mod.get(field, "")
        if not lib.lower().endswith(ext) or base + lib not in files:
            problems.append(f"{field}: expected a staged {ext} at the exact declared path")
        elif not library_matches(files[base + lib], ext == ".dll"):
            problems.append(f"{field}: wrong machine or library header")
    for name, path in files.items():
        suffix = path.suffix.lower()
        if not (name.startswith(base) or re.fullmatch(r"mods/[^/]+/.+", name)
                or ("/" not in name and suffix in {".txt", ".md"})):
            problems.append(f"unexpected installation path: {name}")
        if (path.name.lower() in {"enabled.txt", "config.ini", "mhguxx-relink.ini", "cargo.toml"}
                or suffix in {".key", ".pem", ".b64", ".log", ".bak", ".tmp", ".pdb", ".py",
                              ".rs", ".c", ".cpp", ".h", ".o", ".obj", ".nro", ".exe", ".zip"}):
            problems.append(f"configuration or development file: {name}")
        elif suffix in {".ini", ".cfg"} and name != manifest:
            warnings.append(f"review possible settings overwrite: {name}")
    for resource in resources:
        if resource not in files:
            problems.append(f"missing required resource: {resource}")
        elif resource.startswith(base) and resource.lower().endswith(".png"):
            module_path = resource[len(base):]
            try:
                # Match asset_rel_ok on the exact path passed to ui_texture_file.
                if len(module_path.encode("utf-8")) > 240:
                    raise ValueError("module path exceeds 240 UTF-8 bytes")
                if not module_path or module_path.startswith("/") or any(
                        token in module_path for token in ("..", ":", "\\")):
                    raise ValueError("invalid Relink asset path")
                w, h = hud_png(files[resource])
            except ValueError as exc:
                problems.append(f"{resource}: {exc}")
            else:
                report.setdefault("textures", []).append({
                    "module_path": module_path, "width": w, "height": h})
    if out and not problems:
        write_zip(files, out)
        report["archive"] = str(out)
    return report
