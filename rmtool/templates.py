"""Cross-platform starter templates for ``rmtool new``.

Simple templates delegate to the upstream ``rmod_new.py`` (Lua / C native / C
WASM).  The ``wasm-rust`` template copies the upstream Rust example (no
external crates) and rewrites it for the requested mod id, adding a portable
``build.py`` so Linux and Windows users do not need a POSIX shell.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .relink import RelinkRepo

SIMPLE_TEMPLATES = {
    "lua": "lua",
    "lua-hello": "lua",
    "native": "native",
    "native-c": "native",
    "wasm": "wasm",
    "wasm-c": "wasm",
}
TEMPLATES = (*SIMPLE_TEMPLATES, "wasm-rust")

_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,48}$")

_BUILD_PY = '''#!/usr/bin/env python3
"""Build this Rust WASM mod (Linux / Windows / macOS; needs Rust + wasm32-unknown-unknown)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE / "{target}"


def main() -> int:
    try:
        subprocess.run(
            ["cargo", "build", "--release", "--target", "wasm32-unknown-unknown"],
            cwd=str(HERE),
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        print("build failed: " + str(exc), file=sys.stderr)
        print("install Rust and run: rustup target add wasm32-unknown-unknown", file=sys.stderr)
        return 1
    release = HERE / "target" / "wasm32-unknown-unknown" / "release"
    candidates = sorted(release.glob("*.wasm"))
    if not candidates:
        print("no .wasm produced under " + str(release), file=sys.stderr)
        return 1
    shutil.copyfile(candidates[0], TARGET)
    print("built " + str(TARGET))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_README = """# {name}

Runtime Mods (RM API) WASM starter (Rust, `no_std`, no external crates), generated from
the upstream `sdk/runtime-mod/examples/wasm-rust` template.

- id: `{mod_id}`
- wasm: `{mod_id}.wasm`
- build: `python build.py` (Linux / Windows; needs Rust with `wasm32-unknown-unknown`)
- check: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`
  or `python <path-to-MHGUXX-Relink>/sdk/runtime-mod/rmod_check.py .`
- The prebuilt `{mod_id}.wasm` was copied from the upstream example; rebuild locally after editing `src/lib.rs`.
"""


class TemplateError(RuntimeError):
    """Invalid template request or missing upstream template source."""


def _clean_text(value: str) -> str:
    return " ".join(str(value).split())


def create(
    repo: RelinkRepo,
    mod_id: str,
    *,
    template: str | None = None,
    kind: str | None = None,
    dest: str | None = None,
    name: str | None = None,
    author: str | None = None,
    description: str | None = None,
) -> int:
    """Create a starter mod; returns the process exit code."""
    if not template and not kind:
        raise TemplateError("需要 --kind lua|native|wasm 或 --template " + "|".join(TEMPLATES))
    if template is None:
        template = kind
    assert template is not None
    if template not in TEMPLATES:
        raise TemplateError("未知模板 '" + template + "'；可用: " + ", ".join(TEMPLATES))
    simple_kind = SIMPLE_TEMPLATES.get(template)
    if simple_kind is not None:
        if kind and kind != simple_kind:
            raise TemplateError("--template " + template + " 与 --kind " + kind + " 不匹配")
        args = [mod_id, "--kind", simple_kind]
        if dest:
            args += ["--dest", dest]
        if name:
            args += ["--name", name]
        if author:
            args += ["--author", author]
        if description:
            args += ["--description", description]
        return int(repo.run_tool("new", args).returncode)
    if kind and kind != "wasm":
        raise TemplateError("--template wasm-rust 需要 kind=wasm")
    return _create_wasm_rust(repo, mod_id, dest=dest, name=name, author=author, description=description)


def _create_wasm_rust(
    repo: RelinkRepo,
    mod_id: str,
    *,
    dest: str | None,
    name: str | None,
    author: str | None,
    description: str | None,
) -> int:
    if not _ID_RE.match(mod_id):
        raise TemplateError("mod id 必须匹配 [A-Za-z0-9._-]{1,48}: " + mod_id)
    src = repo.sdk_dir / "examples" / "wasm-rust"
    if not src.is_dir():
        raise TemplateError("上游示例不存在: " + str(src) + "（需要带 wasm-rust 示例的 MHGUXX-Relink 检出）")
    dest_root = Path(dest).expanduser() if dest else Path(".")
    out = dest_root / mod_id
    if out.exists():
        raise TemplateError("目标目录已存在: " + str(out))
    out.mkdir(parents=True)
    crate = re.sub(r"[^A-Za-z0-9_-]", "_", mod_id) or "mod"
    display_name = _clean_text(name) if name else mod_id
    try:
        cargo = (src / "Cargo.toml").read_text(encoding="utf-8")
        lib = (src / "src" / "lib.rs").read_text(encoding="utf-8")
    except OSError as exc:
        raise TemplateError("无法读取上游 wasm-rust 示例: " + str(exc)) from exc
    cargo = re.sub(r'(?m)^name\s*=\s*"wasm-rust"\s*$', 'name = "' + crate + '"', cargo, count=1)
    (out / "Cargo.toml").write_text(cargo, encoding="utf-8", newline="\n")
    (out / "src").mkdir()
    (out / "src" / "lib.rs").write_text(lib, encoding="utf-8", newline="\n")
    (out / "build.py").write_text(_BUILD_PY.format(target=mod_id + ".wasm"), encoding="utf-8", newline="\n")
    (out / "README.md").write_text(
        _README.format(mod_id=mod_id, name=display_name), encoding="utf-8", newline="\n"
    )
    ini = [
        "[mod]",
        "id = " + mod_id,
        "name = " + display_name,
        "version = 1.0.0",
    ]
    if author:
        ini.append("author = " + _clean_text(author))
    if description:
        ini.append("description = " + _clean_text(description))
    ini += [
        "kind = wasm",
        "wasm = " + mod_id + ".wasm",
        "api = 1",
        "game = 1.4.0",
    ]
    (out / "mod.ini").write_text("\n".join(ini) + "\n", encoding="utf-8", newline="\n")
    prebuilt = src / "wasm-rust.wasm"
    if prebuilt.is_file():
        shutil.copyfile(prebuilt, out / (mod_id + ".wasm"))
    result = repo.run_tool("check", [str(out)])
    if result.returncode != 0:
        return int(result.returncode)
    print("created " + str(out) + " (wasm-rust template; build with: python build.py)")
    return 0
