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

from .content import ContentError, validate_mod_id
from .relink import RelinkRepo

SIMPLE_TEMPLATES = {
    "lua": "lua",
    "lua-hello": "lua",
    "native": "native",
    "native-c": "native",
    "wasm": "wasm",
    "wasm-c": "wasm",
}

#: Curated upstream Lua examples copied as richer starters.  They use the
#: upstream SDK libraries/assets copied alongside the example (pure Lua, so
#: they work on Linux and Windows without shell scripts).
EXAMPLE_TEMPLATES = {
    "lua-f1": "hello-f1",
    "lua-f1-page": "f1-page",
    "lua-ui": "ui-panel",
    "lua-events": "game-events",
    "lua-hit-logger": "hit-logger",
    "lua-content": "regdemo",
    "lua-weapon": "mod-weapon",
}

TEMPLATES = (*SIMPLE_TEMPLATES, *EXAMPLE_TEMPLATES, "wasm-rust")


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


_DESCRIPTIONS = {
    "lua": "Minimal Lua mod",
    "native": "C native module",
    "wasm": "C WebAssembly module",
    "lua-f1": "F1 toggle, settings and translations",
    "lua-f1-page": "Custom F1 settings page",
    "lua-ui": "UI panel",
    "lua-events": "Game event callbacks",
    "lua-hit-logger": "Hit event logging",
    "lua-content": "Content registration",
    "lua-weapon": "Custom weapon",
    "wasm-rust": "Rust WebAssembly with a portable build.py",
}


_DESCRIPTIONS_ZH = {
    "lua": "最小 Lua 模组",
    "native": "C 原生模组",
    "wasm": "C WebAssembly 模组",
    "lua-f1": "F1 开关、设置与翻译",
    "lua-f1-page": "自定义 F1 设置页",
    "lua-ui": "界面面板",
    "lua-events": "游戏事件回调",
    "lua-hit-logger": "命中事件记录",
    "lua-content": "内容注册",
    "lua-weapon": "自定义武器",
    "wasm-rust": "Rust WebAssembly，附跨平台 build.py",
}


def _sources(name: str) -> tuple[str, ...]:
    if name in SIMPLE_TEMPLATES:
        return ("rmod_new.py",)
    if name == "wasm-rust":
        return tuple("examples/wasm-rust/" + f for f in ("Cargo.toml", "src/lib.rs", "wasm-rust.wasm"))
    return tuple(f"examples/{EXAMPLE_TEMPLATES[name]}/{f}" for f in ("mod.ini", "main.lua"))


def gallery(repo: RelinkRepo, kind: str | None = None) -> list[dict]:
    """Read only the required inputs. No SDK or example code is run."""
    rows = []
    for name in TEMPLATES:
        family = SIMPLE_TEMPLATES.get(name, "wasm" if name == "wasm-rust" else "lua")
        if kind and family != kind:
            continue
        sources = _sources(name)
        missing = [f for f in sources if not (repo.sdk_dir / f).is_file()]
        rows.append({
            "name": name, "kind": family, "description": _DESCRIPTIONS[SIMPLE_TEMPLATES.get(name, name)],
            "description_zh": _DESCRIPTIONS_ZH[SIMPLE_TEMPLATES.get(name, name)],
            "available": not missing, "missing": missing, "sources": list(sources),
        })
    return rows


def _write_text(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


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
    try:
        validate_mod_id(mod_id)
    except ContentError as exc:
        raise TemplateError(str(exc)) from exc
    missing = [f for f in _sources(template) if not (repo.sdk_dir / f).is_file()]
    if missing:
        raise TemplateError("missing SDK template inputs: " + ", ".join(missing))
    if template in EXAMPLE_TEMPLATES:
        if kind and kind != "lua":
            raise TemplateError("--template " + template + " 仅支持 lua 示例")
        return _copy_example(
            repo,
            EXAMPLE_TEMPLATES[template],
            template,
            mod_id,
            dest=dest,
            name=name,
            author=author,
            description=description,
        )
    if kind and kind != "wasm":
        raise TemplateError("--template wasm-rust 需要 kind=wasm")
    return _create_wasm_rust(repo, mod_id, dest=dest, name=name, author=author, description=description)


def _rewrite_mod_ini(
    text: str,
    mod_id: str,
    display_name: str,
    author: str | None,
    description: str | None,
) -> str:
    """Rewrite id/name (and optional author/description) in a [mod] manifest."""
    lines = text.splitlines()
    out: list[str] = []
    in_mod = False
    seen_id = False
    seen_name = False
    seen_author = False
    seen_desc = False
    name_index: int | None = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            in_mod = stripped.lower() == "[mod]"
            out.append(line)
            continue
        if in_mod and re.match(r"id\s*=", stripped):
            out.append("id = " + mod_id)
            seen_id = True
            continue
        if in_mod and re.match(r"name\s*=", stripped):
            out.append("name = " + display_name)
            seen_name = True
            name_index = len(out) - 1
            continue
        if in_mod and author is not None and re.match(r"author\s*=", stripped):
            out.append("author = " + _clean_text(author))
            seen_author = True
            continue
        if in_mod and description is not None and re.match(r"description\s*=", stripped):
            out.append("description = " + _clean_text(description))
            seen_desc = True
            continue
        out.append(line)
    # Insert missing metadata right after the name line (or after [mod]).
    insert_at = (name_index + 1) if name_index is not None else (out.index("[mod]") + 1 if "[mod]" in out else 0)
    additions: list[str] = []
    if not seen_id:
        additions.append("id = " + mod_id)
    if not seen_name:
        additions.append("name = " + display_name)
    if author is not None and not seen_author:
        additions.append("author = " + _clean_text(author))
    if description is not None and not seen_desc:
        additions.append("description = " + _clean_text(description))
    if additions:
        out[insert_at:insert_at] = additions
    return "\n".join(out).rstrip("\n") + "\n"


def _copy_example(
    repo: RelinkRepo,
    example: str,
    template: str,
    mod_id: str,
    *,
    dest: str | None,
    name: str | None,
    author: str | None,
    description: str | None,
) -> int:
    src = repo.sdk_dir / "examples" / example
    if not src.is_dir():
        raise TemplateError("上游示例不存在: " + str(src) + "（需要带 examples/" + example + " 的 MHGUXX-Relink 检出）")
    dest_root = Path(dest).expanduser() if dest else Path(".")
    out = dest_root / mod_id
    if out.exists():
        raise TemplateError("目标目录已存在: " + str(out))
    if src.resolve() in out.resolve().parents:
        raise TemplateError("the destination cannot be inside the source example")
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, out, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git", "target"))
    ini_path = out / "mod.ini"
    if ini_path.is_file():
        display_name = _clean_text(name) if name else mod_id
        _write_text(
            ini_path,
            _rewrite_mod_ini(ini_path.read_text(encoding="utf-8"), mod_id, display_name, author, description),
        )
        for readme in (out / "README.md", out / "README"):
            if readme.is_file():
                _write_text(readme, readme.read_text(encoding="utf-8").replace(example, mod_id))
    result = repo.run_tool("check", [str(out)])
    if result.returncode != 0:
        return int(result.returncode)
    print("created " + str(out) + " (" + template + " example template; see README.md)")
    return 0


def _create_wasm_rust(
    repo: RelinkRepo,
    mod_id: str,
    *,
    dest: str | None,
    name: str | None,
    author: str | None,
    description: str | None,
) -> int:
    src = repo.sdk_dir / "examples" / "wasm-rust"
    if not src.is_dir():
        raise TemplateError("上游示例不存在: " + str(src) + "（需要带 wasm-rust 示例的 MHGUXX-Relink 检出）")
    dest_root = Path(dest).expanduser() if dest else Path(".")
    out = dest_root / mod_id
    if out.exists():
        raise TemplateError("目标目录已存在: " + str(out))
    if src.resolve() in out.resolve().parents:
        raise TemplateError("the destination cannot be inside the source example")
    crate = re.sub(r"[^A-Za-z0-9_-]", "_", mod_id) or "mod"
    display_name = _clean_text(name) if name else mod_id
    try:
        cargo = (src / "Cargo.toml").read_text(encoding="utf-8")
        lib = (src / "src" / "lib.rs").read_text(encoding="utf-8")
    except OSError as exc:
        raise TemplateError("无法读取上游 wasm-rust 示例: " + str(exc)) from exc
    cargo = re.sub(r'(?m)^name\s*=\s*"wasm-rust"\s*$', 'name = "' + crate + '"', cargo, count=1)
    out.mkdir(parents=True)
    _write_text(out / "Cargo.toml", cargo)
    (out / "src").mkdir()
    _write_text(out / "src" / "lib.rs", lib)
    _write_text(out / "build.py", _BUILD_PY.format(target=mod_id + ".wasm"))
    _write_text(out / "README.md", _README.format(mod_id=mod_id, name=display_name))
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
    _write_text(out / "mod.ini", "\n".join(ini) + "\n")
    prebuilt = src / "wasm-rust.wasm"
    if prebuilt.is_file():
        shutil.copyfile(prebuilt, out / (mod_id + ".wasm"))
    result = repo.run_tool("check", [str(out)])
    if result.returncode != 0:
        return int(result.returncode)
    print("created " + str(out) + " (wasm-rust template; build with: python build.py)")
    return 0
