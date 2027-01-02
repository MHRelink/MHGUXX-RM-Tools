"""Cross-platform starter templates for ``rmtool new``.

Simple templates delegate to the upstream ``rmod_new.py`` (Lua / C native / C
WASM).  The ``wasm-rust`` template copies the upstream Rust example (no
external crates) and rewrites it for the requested mod id, adding a portable
``build.py`` so Linux and Windows users do not need a POSIX shell.

The three ``lua-provider`` / ``lua-consumer`` / ``lua-controller`` templates
are local (generated from this module, no upstream example files needed):
they demonstrate the dependency ``[mod] provides`` alias contract and an
independent Lua controller V1 (``rm.register_controller_v1``).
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

#: Local templates generated from embedded text (no upstream example inputs).
LOCAL_TEMPLATES = ("lua-provider", "lua-consumer", "lua-controller")

#: Alias published by ``lua-provider`` and required by ``lua-consumer``.
PROVIDER_ALIAS = "rm-example-lib"

#: Templates whose ``[mod] provides`` alias is fixed to :data:`PROVIDER_ALIAS`.
ALIAS_TEMPLATES = ("lua-provider", "lua-consumer")

TEMPLATES = (*SIMPLE_TEMPLATES, *EXAMPLE_TEMPLATES, "wasm-rust", *LOCAL_TEMPLATES)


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

#: Shared marker tokens in local template text (single-pass substitution, so
#: ``--name`` values containing ``@MOD_ID@``-like text are never re-expanded).
_LOCAL_TOKEN_RE = re.compile(r"@(MOD_ID|NAME)@")

_LOCAL_PROVIDER_MAIN = r'''-- lua-provider starter: dependency-provider library mod.
--
-- [mod] provides = rm-example-lib publishes the alias that consumers declare as
-- [dependencies] rm-example-lib = >=1.0.0 (see the lua-consumer template). The alias is a
-- load-order/version contract only: the loader waits for a matching provider before loading
-- consumers, but it does not share Lua modules or code between mods. Publish your own API
-- through a shared key, an event or a documented hook contract.
--
-- Rename the alias in mod.ini and in every consumer together if you need a different name.
-- Bump the mod `version` when the contract changes and update consumers' version ranges.

local MOD_ID = '@MOD_ID@'
local SHARED_KEY = 'rm-example-lib.api'

local function publish()
    local payload = string.format('{"provider":"%s","version":"1.0.0"}', MOD_ID)
    local ok, err = rm.shared_set(SHARED_KEY, payload)
    assert(ok, MOD_ID .. ': rm.shared_set failed: ' .. tostring(err))
    rm.log('info', MOD_ID .. ': provider ready (provides rm-example-lib, shared key ' .. SHARED_KEY .. ')')
end

publish()
'''

_LOCAL_CONSUMER_MAIN = r'''-- lua-consumer starter: consumer of the rm-example-lib alias.
--
-- [dependencies] rm-example-lib = >=1.0.0 makes the loader wait for a matching provider
-- (the lua-provider template declares [mod] provides = rm-example-lib). The alias resolves
-- to provider mod ids at load time; if no matching provider is installed, the runtime
-- refuses to load this mod (rmod_check alone reports the missing provider as one warning).
--
-- The provider is reached through the shared key rm-example-lib.api; the dependency alias
-- itself is a load-order/version contract, not a module loader.

local MOD_ID = '@MOD_ID@'
local SHARED_KEY = 'rm-example-lib.api'
local POLL_LIMIT = 60

local polls = 0
local poll_handle = nil

local function probe()
    local raw, err = rm.shared_get(SHARED_KEY)
    if raw == nil then
        rm.log('warn', MOD_ID .. ': rm-example-lib has not published ' .. SHARED_KEY .. ' yet (' .. tostring(err) .. ')')
        return false
    end
    rm.log('info', MOD_ID .. ': consumer ready, provider payload = ' .. raw)
    return true
end

local function watch()
    polls = polls + 1
    if probe() then
        if poll_handle then rm.event_remove(poll_handle) end
        poll_handle = nil
        return
    end
    if polls >= POLL_LIMIT then
        if poll_handle then rm.event_remove(poll_handle) end
        poll_handle = nil
        rm.log('warn', MOD_ID .. ': gave up waiting for rm-example-lib after ' .. POLL_LIMIT .. ' frames')
    end
end

if not probe() then
    local handle, err = rm.event('host.frame', watch)
    if handle then
        poll_handle = handle
    else
        rm.log('warn', MOD_ID .. ': cannot watch host.frame for provider data: ' .. tostring(err))
    end
end
'''

_LOCAL_CONTROLLER_MAIN = r'''-- lua-controller starter: independent RM controller V1 in Lua.
--
-- rm.register_controller_v1(update, hud, monster_hook) registers ONE controller per mod
-- during init. update(dt) runs before host.frame each frame; hud(width, height, menu_open)
-- runs in the foreground draw pass (HUD helpers are valid only there); monster_hook(event)
-- receives RmMonsterHookV1 events this mod subscribes to via monsters[].hooks or
-- monster_overrides[].hooks. Any callback may be nil, but at least one is required.
--
-- This is the controller side only: it does not create a monster, species or weapon style.
-- A playable custom monster still needs hand-written GU resources and a monsters[] /
-- monster_overrides[] batch (see docs/RUNTIME-MODS-MONSTERS.md); native monster content
-- remains unsupported/hand-written. Native v17/v18 uses the independent export
-- rm_native_register_controller_v1(api, &spec) with RmControllerV1; WASM uses
-- rm_register_controller_v1(flags, &exchange). RmHostApi v17 layout is unchanged
-- (v18 appends capability_query/lifecycle_register/environment_get after 992 B, 1016 B total).

local MOD_ID = '@MOD_ID@'
local elapsed = 0
local ticks = 0

local function update(dt)
    -- Runs once per host frame, before host.frame callbacks; dt is in seconds.
    -- Keep it cheap: do not block or re-enter; Lua errors count against the mod error budget.
    elapsed = elapsed + (dt or 0)
end

local function hud(width, height, menu_open)
    -- Foreground draw pass; skip drawing while the F1/menu overlay is open.
    if menu_open then return end
    local text = string.format('%s  %.1fs  ticks=%d', MOD_ID, elapsed, ticks)
    rm.hud_text(16, height - 36, 18, 0xffffffff, text)
end

local function monster_hook(event)
    -- Only called for events this mod subscribes to; without a subscription this never runs.
    if event.event == rm.HOOK_TICK and event.args[1] == 1 then
        ticks = ticks + 1
    end
    -- Return nil to delegate to the native logic; return 1..4 unsigned 32-bit values to decide.
    -- Returning 0 is NOT delegation: it is a concrete decision.
    return nil
end

local ok, err = rm.register_controller_v1(update, hud, monster_hook)
assert(ok, MOD_ID .. ': register_controller_v1 failed: ' .. tostring(err))

-- Optional subscription so monster_hook receives TICK events from an existing species.
-- Check the species id and hook numbers for your game version before uncommenting; without
-- it update/hud still run and the controller is still valid.
-- assert(rm.register_content([[{"monster_overrides":[{"id":43,"slots":[],"hooks":[5]}]}]]))

rm.log('info', MOD_ID .. ': controller registered (update + hud + monster hook)')
'''

_LOCAL_PROVIDER_README = r'''# @NAME@

Dependency-provider starter generated by `rmtool new --template lua-provider` (mod id `@MOD_ID@`).

- `[mod] provides = rm-example-lib`: this mod publishes the alias `rm-example-lib`.
  Consumers declare `[dependencies] rm-example-lib = >=1.0.0` (see the `lua-consumer` template).
- The alias is a **load-order and version contract** only: the loader waits for a matching
  provider before loading consumers; it does not share Lua modules or code between mods.
- `main.lua` writes a small JSON record to the shared key `rm-example-lib.api` with
  `rm.shared_set`; the consumer template reads it back with `rm.shared_get`.
- Edit `provides` (in `mod.ini`) and the consumer's `[dependencies]` together if you rename
  the alias. Bump `version` when the contract changes and update consumer ranges.

## Pair with the consumer starter

```sh
rmtool new @MOD_ID@ --template lua-provider --dest runtime_mods
rmtool new my-addon --template lua-consumer --dest runtime_mods
rmtool check runtime_mods/@MOD_ID@ runtime_mods/my-addon
rmtool deps runtime_mods --json
rmtool load-plan runtime_mods --json
```

`rmtool new` runs `rmod_check` automatically; this provider alone reports 0 errors / 0 warnings.
When the sibling consumer is present, `deps`/`load-plan` resolve `rm-example-lib` to this mod
and order this provider before the consumer.

## Scope

- "Provider" here means a **startup/dependency provider**: the template demonstrates `[mod]
  provides` and a tiny runtime record. RM content providers for `effect_presets` /
  `trait_presets` (custom template implementations) still have to be written by hand; this
  template does not provide content templates or register any content batch.
- `provides` does not create a native monster, a style or any other content. Native monsters
  remain unsupported/hand-written (see `docs/AUTHORING.md` and `docs/RUNTIME-MODS-MONSTERS.md`).
- Verified headlessly with real `rmod_check` and `rmtool deps`/`load-plan`; not run in the real game.
'''

_LOCAL_CONSUMER_README = r'''# @NAME@

Dependency-consumer starter generated by `rmtool new --template lua-consumer` (mod id `@MOD_ID@`).

- `[dependencies] rm-example-lib = >=1.0.0`: the loader must find a matching provider before
  this mod loads. The `lua-provider` template declares `[mod] provides = rm-example-lib`.
- `main.lua` reads the provider record from the shared key `rm-example-lib.api`
  (`rm.shared_get`) and falls back to polling `host.frame` for up to 60 frames; adapt the
  key/contract to your own provider.
- `[load_order]` is not required for the dependency; the alias edge already orders the
  provider before this mod. Add `[recommends]`/`[suggests]`/`[soft_conflicts]` only for
  advisory-only relationships (see `rmtool preset show manifest-tiers-provides`).

## Pair with the provider starter

```sh
rmtool new my-lib --template lua-provider --dest runtime_mods
rmtool new @MOD_ID@ --template lua-consumer --dest runtime_mods
rmtool check runtime_mods/my-lib runtime_mods/@MOD_ID@
rmtool deps runtime_mods --json
rmtool load-plan runtime_mods --json
```

Expected checks:

- Provider + consumer as siblings: both `rmod_check` 0 errors / 0 warnings; `deps` and
  `load-plan` resolve `rm-example-lib` to the provider, order provider -> consumer and report
  no warnings/problems.
- Consumer **alone** (no provider sibling): `rmod_check` reports **0 errors / 1 warning**
  (`required dependency 'rm-example-lib' is not in a sibling mod folder ...`), `deps` exits 1
  with `missing-dependency`, and the runtime refuses to load the consumer. This is expected:
  install the provider (or create both in the same directory).
- `rmtool new` itself still exits 0 for the consumer-alone case and prints the checker warning.

## Scope

- `[dependencies]` resolves exact mod ids first; otherwise every sibling that declares the
  alias is a candidate. Alias resolution is done by the loader, `rmod_check`, `rmtool deps`
  and `rmtool load-plan`.
- This template is a startup/dependency consumer; it does not provide RM content templates
  (`effect_presets` / `trait_presets`) and does not register native monsters.
- Verified headlessly with real `rmod_check` and `deps`/`load-plan`; not run in the real game.
'''

_LOCAL_CONTROLLER_README = r'''# @NAME@

Independent Lua controller starter generated by `rmtool new --template lua-controller` (mod id `@MOD_ID@`).

- Registers one **RM general controller V1** per mod during init:
  `rm.register_controller_v1(update, hud, monster_hook)`. Any callback may be `nil`, but at
  least one is required; success returns `true`, failure returns `nil, err`.
- `update(dt)` runs before `host.frame` each frame (`dt` seconds); `hud(width, height, menu_open)`
  runs in the foreground draw pass and is the only place HUD helpers (`rm.hud_text` etc.) are
  valid; `monster_hook(event)` receives the 64-byte `RmMonsterHookV1` event for events this mod
  subscribes to (`monsters[].hooks` / `monster_overrides[].hooks`).
- This skeleton is a no-op update/HUD counter. The optional `monster_overrides` subscription
  is commented out: uncomment it after checking a species id and hook number for your game version.
- Lifecycle: register once in init; with no content batches the controller activates when init
  succeeds; with batches it activates only after **all** batches succeed (a failed batch or
  registration leaves it inactive). Every mod has at most one controller; there is no hot
  unload. Callbacks must not block or re-enter; Lua errors count against the mod error budget.
- Independent controller vs native monster: this template is the **controller side only**. It
  does not create a species, model, motion graph, hit data or quest spawn. A custom monster
  still requires hand-written GU resources plus a `monsters[]`/`monster_overrides[]` batch
  (see `docs/RUNTIME-MODS-MONSTERS.md`); there is no native monster content builder and no
  headless verification of a playable monster.
- Native / WASM equivalents: Native C looks up the independent export
  `rm_native_register_controller_v1` via `rm_native_lookup(api, ...)` and fills `RmControllerV1`
  (`runtime/mod_native_content.h`; `RmHostApi` v17 layout unchanged; v18 only appends
  capability_query/lifecycle_register/environment_get after 992 B, 1016 B total); WASM calls
  `rm_register_controller_v1(flags, exchange)` and exports `rmod_update_v1` / `rmod_hud_v1` /
  `rmod_monster_hook_v1`. This Lua starter uses the same controller V1 API.

## Check

```sh
rmtool new @MOD_ID@ --template lua-controller --dest runtime_mods
rmtool check runtime_mods/@MOD_ID@
rmtool preset show controller-v1-lua
```

`rmtool new` runs `rmod_check` automatically: 0 errors / 0 warnings. Headless validation covers
real `rmod_check`, a real Lua interpreter mock-host load (callbacks registered and dispatched),
and the preset; real-game behavior is not verified by the headless test.

## Scope

- Not a provider for `effect_presets` / `trait_presets` or any RM content template; no
  `rm.register_content` batch is emitted (the commented subscription is the only optional batch).
- Native monsters remain unsupported/hand-written in `rmtool content`; see `docs/AUTHORING.md`.
'''

_LOCAL_MAIN = {
    "lua-provider": _LOCAL_PROVIDER_MAIN,
    "lua-consumer": _LOCAL_CONSUMER_MAIN,
    "lua-controller": _LOCAL_CONTROLLER_MAIN,
}

_LOCAL_README = {
    "lua-provider": _LOCAL_PROVIDER_README,
    "lua-consumer": _LOCAL_CONSUMER_README,
    "lua-controller": _LOCAL_CONTROLLER_README,
}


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
    "lua-provider": "Dependency provider (provides rm-example-lib)",
    "lua-consumer": "Dependency consumer ([dependencies] rm-example-lib)",
    "lua-controller": "Independent Lua controller (register_controller_v1)",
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
    "lua-provider": "依赖提供者（provides = rm-example-lib）",
    "lua-consumer": "依赖消费者（[dependencies] rm-example-lib）",
    "lua-controller": "独立 Lua 控制器（register_controller_v1）",
}


def _sources(name: str) -> tuple[str, ...]:
    if name in LOCAL_TEMPLATES:
        return ()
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
    abi: int | None = None,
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
    if abi is not None and simple_kind != "native":
        raise TemplateError("--abi / --v18 仅适用于 --kind native 模板")
    if abi is not None and abi not in (5, 18):
        raise TemplateError("--abi 仅支持 5 或 18")
    if simple_kind is not None:
        if kind and kind != simple_kind:
            raise TemplateError("--template " + template + " 与 --kind " + kind + " 不匹配")
        args = [mod_id, "--kind", simple_kind]
        if abi is not None:
            args += ["--abi", str(abi)]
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
    if template in LOCAL_TEMPLATES:
        if kind and kind != "lua":
            raise TemplateError("--template " + template + " 仅支持 lua 本地模板")
        return _create_local(
            repo,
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


def _render_local(text: str, mod_id: str, display_name: str) -> str:
    """Fill ``@MOD_ID@`` / ``@NAME@`` in a local template in one pass."""
    values = {"MOD_ID": mod_id, "NAME": display_name}
    return _LOCAL_TOKEN_RE.sub(lambda match: values[match.group(1)], text)


def _local_ini(
    template: str,
    mod_id: str,
    display_name: str,
    *,
    author: str | None,
    description: str | None,
) -> str:
    lines = [
        "[mod]",
        "id = " + mod_id,
        "name = " + display_name,
        "version = 1.0.0",
    ]
    if author:
        lines.append("author = " + _clean_text(author))
    if description:
        lines.append("description = " + _clean_text(description))
    lines += ["kind = lua", "api = 1", "game = 1.4.0", "lua = main.lua"]
    if template == "lua-provider":
        lines.append("provides = " + PROVIDER_ALIAS)
    text = "\n".join(lines) + "\n"
    if template == "lua-consumer":
        text += (
            "\n[dependencies]\n"
            + PROVIDER_ALIAS
            + " = >=1.0.0\n"
            "\n# Advisory-only sections are optional; see `rmtool preset show manifest-tiers-provides`.\n"
        )
    return text


def _create_local(
    repo: RelinkRepo,
    template: str,
    mod_id: str,
    *,
    dest: str | None,
    name: str | None,
    author: str | None,
    description: str | None,
) -> int:
    """Create a local template (no upstream example inputs) and run ``rmod_check``."""
    if template in ALIAS_TEMPLATES and mod_id == PROVIDER_ALIAS:
        raise TemplateError(
            "模板 "
            + template
            + " 使用依赖别名 '"
            + PROVIDER_ALIAS
            + "'，MOD_ID 不能与该别名相同；请换一个 mod id，或在生成后同时修改 mod.ini 的 provides / [dependencies]"
        )
    dest_root = Path(dest).expanduser() if dest else Path(".")
    out = dest_root / mod_id
    if out.exists():
        raise TemplateError("目标目录已存在: " + str(out))
    display_name = _clean_text(name) if name else mod_id
    out.mkdir(parents=True)
    try:
        (out / "locales").mkdir()
        _write_text(
            out / "mod.ini",
            _local_ini(template, mod_id, display_name, author=author, description=description),
        )
        _write_text(out / "main.lua", _render_local(_LOCAL_MAIN[template], mod_id, display_name))
        _write_text(out / "README.md", _render_local(_LOCAL_README[template], mod_id, display_name))
        for lang in ("en", "zh"):
            _write_text(out / "locales" / (lang + ".ini"), "name = " + display_name + "\n")
    except OSError:
        shutil.rmtree(out, ignore_errors=True)
        raise
    result = repo.run_tool("check", [str(out)])
    if result.returncode != 0:
        return int(result.returncode)
    print("created " + str(out) + " (" + template + " local template; see README.md)")
    return 0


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
