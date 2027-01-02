"""Agent integration for MHGUXX-RM-Tools: MCP stdio server, tool registry and CLI.

External AI agents can reach the ``rmtool`` toolchain in two equivalent ways:

* ``rmtool mcp`` runs a stdlib-only Model Context Protocol (MCP) server over
  stdio (JSON-RPC 2.0; newline-delimited by default, Content-Length framing
  auto-detected and mirrored for older clients).
* ``rmtool agent call TOOL --args JSON`` runs the same declarative tool
  registry and policy from a shell without an MCP client.

Safety model (see ``AGENT.md`` and ``docs/AGENT-INTEGRATION.md``):

* Read-only by default.  The eight write tools are refused with a policy error
  unless the server/CLI was started with ``--allow-write``.
* Every filesystem path argument is resolved (symlink-safe) and confined to the
  configured ``--root`` directories (default: the current directory).  Relative
  paths resolve against the first root.
* Tools never receive a shell: each call is a subprocess of
  ``[sys.executable, "-B", "-m", "rmtool", ...]`` with a UTF-8 environment and a
  timeout (``--timeout``, default 120 s).
* stdout carries protocol messages only; diagnostics go to stderr or a JSONL
  ``--log-file``.

This module is stdlib-only.  ``cryptography`` is needed only for the tools that
already need it (``index_verify`` and signed ``index``/``release``/``install``).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from . import __version__
from . import catalog as catalog_mod
from . import content as content_mod
from . import templates as templates_mod

# --------------------------------------------------------------------------- constants

TOOL_VERSION = f"rmtool {__version__}"
MANIFEST_SCHEMA = "rmtool-agent-manifest/1"
SERVER_NAME = "mhgu-rm-tools"
MCP_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
DEFAULT_TIMEOUT = 120.0
#: Maximum characters kept for raw (non-JSON) stdout / stderr in an envelope.
MAX_RAW_CHARS = 8000
#: Maximum characters of the JSON-RPC ``content[0].text`` (structuredContent is not truncated).
MAX_TEXT_CHARS = 200000
MAX_WARNINGS = 20
MAX_WARNING_CHARS = 500
REPO_ROOT = Path(__file__).resolve().parents[1]

INSTRUCTIONS = (
    "MHGUXX-Relink Runtime Mods (RM API) authoring toolchain, exposed over MCP. "
    "Read-only tools (doctor, info, catalog, api, check, inspect, audit, explain, deps, load_plan, motion_review, log_review, compat, universal, "
    "locale_report, templates, presets, release_review, index_verify, coexist, list) are always available. "
    "Write tools (new, content_new, content_batch, release, index, ci_init, pack, install) are refused "
    "with a policy error unless the server was started with --allow-write; ask the user before using them. "
    "Every filesystem path argument resolves against the first --root and must stay inside one of the "
    "configured roots (symlinks are resolved first). "
    "Each tools/call runs `python -B -m rmtool ... --json` as a subprocess (no shell) and returns a JSON "
    "envelope in structuredContent: {tool, ok, exit_code, result, stdout?, stderr?, error?, warnings?, duration_ms}. "
    "isError=true means policy denial, a fatal tool exit (exit 2), a timeout, or missing JSON; a tool that "
    "exits 1 with a structured JSON result (findings, failed review, invalid signature) is a normal result "
    "with isError=false and ok=false. Prefer read-only tools first; start with doctor and info to discover "
    "the Relink checkout, then check/inspect/audit/deps/explain before any write."
)

# --------------------------------------------------------------------------- errors


class AgentError(RuntimeError):
    """Base class for agent-layer failures."""


class PolicyError(AgentError):
    """Path confinement or write-policy denial (fatal: exit code 2 / isError true)."""


class InvalidArguments(AgentError):
    """Invalid tool call arguments (MCP -32602; ``agent call`` usage error, exit 2)."""


# --------------------------------------------------------------------------- context and policy


@dataclass(frozen=True)
class CallContext:
    """Server/CLI execution context shared by every tool call."""

    roots: tuple[Path, ...]
    allow_write: bool = False
    relink: str | None = None
    ports: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    cwd: str | None = None


def _operator_path(raw: str | os.PathLike[str] | None) -> str | None:
    """Resolve an operator-supplied server option (``--relink``/``--ports``)."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return str(Path(text).expanduser().resolve(strict=False))
    except (OSError, RuntimeError):
        return text


def resolve_roots(raw_roots: Sequence[str] | None = None, *, base: str | os.PathLike[str] | None = None) -> tuple[Path, ...]:
    """Resolve ``--root`` values to existing absolute directories (default: cwd)."""
    cwd = Path(base).expanduser().resolve() if base is not None else Path.cwd().resolve()
    if not raw_roots:
        return (cwd,)
    roots: list[Path] = []
    for raw in raw_roots:
        text = str(raw).strip()
        if not text:
            raise PolicyError("--root requires a non-empty directory path")
        path = Path(text).expanduser()
        if not path.is_absolute():
            path = cwd / path
        try:
            resolved = path.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise PolicyError(f"invalid --root {raw!r}: {exc}") from exc
        if not resolved.is_dir():
            raise PolicyError(f"--root is not an existing directory: {raw} (resolved: {resolved})")
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


def make_context(
    *,
    roots: Sequence[str] | None = None,
    allow_write: bool = False,
    relink: str | None = None,
    ports: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    cwd: str | os.PathLike[str] | None = None,
) -> CallContext:
    """Build a validated :class:`CallContext` from CLI/server options."""
    try:
        timeout_value = float(timeout)
    except (TypeError, ValueError) as exc:
        raise PolicyError(f"invalid --timeout value: {timeout!r}") from exc
    if not (timeout_value > 0) or timeout_value == float("inf") or timeout_value != timeout_value:
        raise PolicyError("--timeout must be a positive number of seconds")
    return CallContext(
        roots=resolve_roots(roots, base=cwd),
        allow_write=bool(allow_write),
        relink=_operator_path(relink),
        ports=_operator_path(ports),
        timeout=timeout_value,
        cwd=str(cwd) if cwd is not None else None,
    )


def _norm(path: Path) -> str:
    return os.path.normcase(str(path))


def _is_within(path: Path, roots: Sequence[Path]) -> bool:
    """True when *path* is inside one of *roots* (both already resolved)."""
    target = _norm(path)
    for root in roots:
        root_text = _norm(root)
        try:
            common = os.path.commonpath([root_text, target])
        except ValueError:  # different drives on Windows
            continue
        if common == root_text:
            return True
    return False


def resolve_confined(raw: str | os.PathLike[str], roots: Sequence[Path], *, label: str = "path") -> Path:
    """Resolve a tool path argument (symlink-safe) and require it to stay inside *roots*."""
    text = str(raw).strip()
    if not text:
        raise PolicyError(f"{label}: empty path")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path(roots[0]) / path
    try:
        resolved = path.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise PolicyError(f"{label}: cannot resolve {raw!r}: {exc}") from exc
    if not _is_within(resolved, roots):
        allowed = ", ".join(str(root) for root in roots)
        raise PolicyError(
            f"path outside allowed roots: {label}={raw!r} resolved to {resolved} "
            f"(allowed roots: {allowed}); use a path inside a --root or add --root"
        )
    return resolved


# --------------------------------------------------------------------------- JSON Schema (subset) validation


_TYPE_CHECKS: dict[str, Callable[[Any], bool]] = {
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
}


def _loc(path: str, text: str) -> str:
    return f"{path}: {text}" if path else text


def _validate_value(value: Any, schema: dict[str, Any], path: str, errors: list[str]) -> None:
    """Validate *value* against the JSON Schema subset used by the tool registry."""
    expected = schema.get("type")
    if expected is not None:
        types = expected if isinstance(expected, list) else [expected]
        if not any(_TYPE_CHECKS.get(name, lambda _v: True)(value) for name in types):
            errors.append(_loc(path, f"expected {'/'.join(str(t) for t in types)}, got {type(value).__name__}"))
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(_loc(path, f"must be one of {schema['enum']!r}"))
        return
    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append(_loc(path, f"shorter than {schema['minLength']} character(s)"))
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append(_loc(path, f"longer than {schema['maxLength']} character(s)"))
        if "pattern" in schema and not re.search(str(schema["pattern"]), value):
            errors.append(_loc(path, f"does not match pattern {schema['pattern']!r}"))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(_loc(path, f"must be >= {schema['minimum']}"))
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(_loc(path, f"must be <= {schema['maximum']}"))
    if isinstance(value, list):
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            errors.append(_loc(path, f"needs at least {schema['minItems']} item(s)"))
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            errors.append(_loc(path, f"allows at most {schema['maxItems']} item(s)"))
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                _validate_value(item, item_schema, f"{path}[{index}]", errors)
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        for required in schema.get("required") or []:
            if required not in value:
                errors.append(_loc(path, f"missing required property {required!r}"))
        additional = schema.get("additionalProperties", True)
        for key, item in value.items():
            child = f"{path}.{key}" if path else str(key)
            if key in properties:
                _validate_value(item, properties[key], child, errors)
            elif additional is False:
                errors.append(_loc(path, f"unknown property {key!r}"))
            elif isinstance(additional, dict):
                _validate_value(item, additional, child, errors)


def validate_arguments(tool: "Tool", arguments: Any) -> list[str]:
    """Validate ``arguments`` against ``tool.schema``; returns a list of problems."""
    if not isinstance(arguments, dict):
        return ["arguments must be a JSON object"]
    errors: list[str] = []
    _validate_value(arguments, tool.schema, "", errors)
    return errors


def normalize_paths(tool: "Tool", arguments: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
    """Return a copy of *arguments* with declared path arguments resolved and confined."""
    normalized: dict[str, Any] = dict(arguments)
    for name in tool.path_args:
        if name not in normalized or normalized[name] is None:
            continue
        value = normalized[name]
        if isinstance(value, list):
            normalized[name] = [str(resolve_confined(item, ctx.roots, label=name)) for item in value]
        else:
            normalized[name] = str(resolve_confined(value, ctx.roots, label=name))
    return normalized


# --------------------------------------------------------------------------- tool registry


@dataclass(frozen=True)
class Tool:
    """One declarative agent tool: schema, annotations, path policy and CLI mapping."""

    name: str
    title: str
    description: str
    schema: dict[str, Any]
    annotations: dict[str, bool]
    write: bool
    build: Callable[[dict[str, Any], CallContext], list[str]]
    path_args: tuple[str, ...] = ()
    prepare: Callable[[dict[str, Any], CallContext], None] | None = None


def _annotations(*, write: bool, destructive: bool = False, idempotent: bool = True) -> dict[str, bool]:
    return {
        "readOnlyHint": not write,
        "destructiveHint": bool(destructive),
        "idempotentHint": bool(idempotent),
        "openWorldHint": False,
    }


def _field(description: str, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"description": description}
    out.update(extra)
    return out


def _str(description: str, **extra: Any) -> dict[str, Any]:
    return _field(description, type="string", **extra)


def _int(description: str, **extra: Any) -> dict[str, Any]:
    return _field(description, type="integer", **extra)


def _bool(description: str, **extra: Any) -> dict[str, Any]:
    return _field(description, type="boolean", **extra)


def _enum(values: Iterable[str], description: str, **extra: Any) -> dict[str, Any]:
    return _field(description, type="string", enum=list(values), **extra)


def _path(description: str, **extra: Any) -> dict[str, Any]:
    return _str(
        description + " Relative paths resolve against the first --root; absolute paths must be inside a --root.",
        **extra,
    )


def _path_array(description: str, **extra: Any) -> dict[str, Any]:
    return _field(
        description + " Each item resolves against the first --root; absolute paths must be inside a --root.",
        type="array",
        items={"type": "string"},
        **extra,
    )


def _schema(properties: dict[str, Any], required: Sequence[str] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def _build_simple(name: str, *, flags: Sequence[tuple[str, str]] = (), positional: Sequence[str] = ()) -> Callable[[dict[str, Any], CallContext], list[str]]:
    """Build a CLI argv for a mostly pass-through tool."""

    def build(params: dict[str, Any], ctx: CallContext) -> list[str]:
        args = [name]
        for key in positional:
            value = params.get(key)
            if value is None:
                continue
            if isinstance(value, list):
                args.extend(str(item) for item in value)
            else:
                args.append(str(value))
        for key, flag in flags:
            value = params.get(key)
            if value is None:
                continue
            if isinstance(value, bool):
                if value:
                    args.append(flag)
            elif isinstance(value, list):
                for item in value:
                    args += [flag, str(item)]
            else:
                args += [flag, str(value)]
        return args

    return build


# ---- path / prepare helpers for write tools

#: Safe single-directory mod id: no path separators, no "."/"..", no trailing dot
#: (Windows strips it), max 48 chars — used where the id becomes a path component.
_MOD_ID_PATTERN = r"^(?!\.{1,2}$)(?!.*\.$)[A-Za-z0-9._-]{1,48}$"
_SAFE_FILE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"


def _prepare_new(params: dict[str, Any], ctx: CallContext) -> None:
    """Implement ``force`` for ``new``: remove an existing ``dest/mod_id`` target first.

    ``rmtool new`` itself never overwrites (upstream ``rmod_new.py`` and the
    example templates refuse an existing directory), so the agent layer removes
    the confined target when the caller explicitly asks for ``force``.
    """
    if not params.get("force"):
        return
    target = Path(params["dest"]) / params["mod_id"]
    resolved = resolve_confined(str(target), ctx.roots, label="new target")
    if target.is_symlink():
        target.unlink()
    elif resolved.is_dir():
        shutil.rmtree(resolved)
    elif resolved.exists():
        resolved.unlink()


_CI_PROBE_TIMEOUT = 60.0


def _run_probe(cli_args: Sequence[str], ctx: CallContext) -> dict[str, Any] | None:
    """Run a read-only ``--json`` probe (used to discover a derived output path)."""
    argv = _base_args(ctx) + list(cli_args) + ["--json"]
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=_base_env(),
            cwd=ctx.cwd,
            timeout=min(ctx.timeout, _CI_PROBE_TIMEOUT),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout or "")
    except (json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _prepare_ci_init(params: dict[str, Any], ctx: CallContext) -> None:
    """Check the implicit ``ci init`` output path before any write happens.

    Without ``out`` the workflow is written to ``<repo root>/.github/workflows/rm-mod.yml``
    (or ``<mod>/.github/...`` outside git).  The repository root can be above a
    configured ``--root``, so probe the derived path with ``--dry-run --json`` and
    deny the call when it would land outside the roots.
    """
    if params.get("dry_run") or params.get("out") is not None:
        return
    payload = _run_probe(["ci", "init", params["mod"], "--dry-run"], ctx)
    if payload is None:
        return  # let the real call report the error
    derived = payload.get("path")
    if not isinstance(derived, str) or not derived:
        return
    try:
        resolve_confined(derived, ctx.roots, label="ci_init default output")
    except PolicyError as exc:
        raise PolicyError(f"policy denied: {exc}; pass out=... inside a --root") from exc


# ---- builders


def _build_api(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["api", params["query"]]
    if params.get("limit") is not None:
        args += ["--limit", str(params["limit"])]
    if params.get("section"):
        args += ["--section", str(params["section"])]
    return args


def _build_explain(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["explain", *[str(item) for item in params.get("query") or []]]
    if params.get("list"):
        args.append("--list")
    if params.get("check") is not None:
        args += ["--check", params["check"]]
    return args


def _build_deps(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["deps", params["target"]]
    if params.get("siblings") is not None:
        args += ["--siblings", params["siblings"]]
    return args


def _build_load_plan(params: dict[str, Any], ctx: CallContext) -> list[str]:
    roots = [str(item) for item in params["mods"]]
    siblings = params.get("siblings")
    if siblings is not None and siblings not in roots:
        roots.append(str(siblings))
    return ["load-plan", *roots]


def _build_motion_review(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["motion-review", params["trace"], "--slot", str(params["slot"])]
    if params.get("window_ms") is not None:
        args += ["--window-ms", str(params["window_ms"])]
    if params.get("baseline") is not None:
        args += ["--baseline", params["baseline"]]
    return args


def _build_log_review(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["log-review", params["log"]]
    if params.get("baseline") is not None:
        args += ["--baseline", params["baseline"]]
    return args


def _build_compat(params: dict[str, Any], ctx: CallContext) -> list[str]:
    # The registry includes a Python program. Only the server operator can
    # choose that checkout. Never search the client workspace for it.
    root = os.environ.get("MHGUXX_COMPAT")
    if not root or not Path(root).is_absolute():
        raise PolicyError("set MHGUXX_COMPAT to the absolute path of a trusted registry at server startup")
    return ["compat", "--registry", root, "--mods", *params["mods"]]


def _build_universal(params: dict[str, Any], ctx: CallContext) -> list[str]:
    # Resource names are keys in the stage inventory. Bind each to its option
    # explicitly. ZIP output is deliberately absent from the MCP surface.
    return ["universal", params["stage"], *("--resource=" + key for key in params.get("resources", []))]


def _build_locale_report(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["locale", "report", params["mod"]]
    if params.get("ref") is not None:
        args += ["--ref", str(params["ref"])]
    langs = params.get("langs")
    if langs:
        args += ["--langs", ",".join(str(item) for item in langs)]
    return args


def _build_presets(params: dict[str, Any], ctx: CallContext) -> list[str]:
    if params.get("id") is not None:
        return ["preset", "show", str(params["id"])]
    return ["preset", "list"]


def _build_release_review(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["release", params["mod"], "--report-only"]
    if params.get("siblings") is not None:
        args += ["--siblings", params["siblings"]]
    return args


def _build_index_verify(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["index-verify", params["index"], "--pub", params["pub"]]
    if params.get("sig") is not None:
        args += ["--sig", params["sig"]]
    return args


def _build_coexist(params: dict[str, Any], ctx: CallContext) -> list[str]:
    paths = params.get("paths") or [str(ctx.roots[0])]
    return ["coexist", *[str(item) for item in paths]]


def _build_list(params: dict[str, Any], ctx: CallContext) -> list[str]:
    target = params.get("dir") or str(ctx.roots[0])
    return ["list", str(target)]


def _build_new(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["new", params["mod_id"]]
    if params.get("template") is not None:
        args += ["--template", str(params["template"])]
    if params.get("kind") is not None:
        args += ["--kind", str(params["kind"])]
    if params.get("template") is None and params.get("kind") is None:
        # `rmtool new` itself requires --kind or --template; the agent tool defaults
        # to the minimal upstream lua starter so both stay optional in the schema.
        args += ["--kind", "lua"]
    args += ["--dest", params["dest"]]
    for key, flag in (("name", "--name"), ("author", "--author"), ("description", "--description")):
        if params.get(key) is not None:
            args += [flag, str(params[key])]
    return args


def _build_content_new(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["content", "new", params["mod_id"], "--type", params["type"], "--dest", params["dest"]]
    if params.get("name") is not None:
        args += ["--name", str(params["name"])]
    for lang, text in (params.get("name_locale") or {}).items():
        args += ["--name-locale", f"{lang}={text}"]
    if params.get("description") is not None:
        args += ["--description", str(params["description"])]
    for lang, text in (params.get("description_locale") or {}).items():
        args += ["--description-locale", f"{lang}={text}"]
    if params.get("content_key") is not None:
        args += ["--content-key", str(params["content_key"])]
    if params.get("mod_name") is not None:
        args += ["--mod-name", str(params["mod_name"])]
    if params.get("author") is not None:
        args += ["--author", str(params["author"])]
    if params.get("mod_description") is not None:
        args += ["--mod-description", str(params["mod_description"])]
    if params.get("native_id") is not None:
        args += ["--id", str(params["native_id"])]
    for key, flag in (
        ("icon_type", "--icon-type"),
        ("rarity", "--rarity"),
        ("sell_price", "--sell-price"),
        ("max_carry", "--max-carry"),
        ("part", "--part"),
        ("model_id", "--model-id"),
        ("price", "--price"),
        ("defense", "--defense"),
        ("weapon_kind", "--weapon-kind"),
        ("attack", "--attack"),
        ("kire_type", "--kire-type"),
        ("kire_level", "--kire-level"),
        ("slots", "--slots"),
        ("affinity", "--affinity"),
        ("base", "--base"),
        ("kinds", "--kinds"),
        ("art_slots", "--art-slots"),
        ("arts", "--arts"),
        ("style_id", "--style-id"),
        ("controller", "--controller"),
        ("controller_input", "--controller-input"),
        ("moves_file", "--moves-file"),
        ("hunter_arts_file", "--hunter-arts-file"),
        ("motion_banks", "--motion-banks"),
        ("sync", "--sync"),
        ("amulet_file", "--amulet-file"),
        ("template", "--template"),
        ("preset", "--preset"),
    ):
        value = params.get(key)
        if value is not None:
            args += [flag, str(value)]
    if params.get("params") is not None:
        args += ["--params", _json_compact(params["params"])]
    for key, flag in (("effects", "--effects"), ("traits", "--traits")):
        values = params.get(key)
        if values:
            args += [flag, ",".join(str(item) for item in values)]
    if params.get("content_id") is not None:
        args += ["--content-id", str(params["content_id"])]
    for key, value in (params.get("meta") or {}).items():
        args += ["--meta", f"{key}={_json_compact(value)}"]
    if params.get("areas") is not None:
        args += ["--areas", str(params["areas"])]
    if params.get("map_names") is not None:
        args += ["--map-names", _json_compact(params["map_names"])]
    if params.get("quest_id") is not None:
        args += ["--quest-id", str(params["quest_id"])]
    for key, flag in (("category", "--category"), ("star", "--star"), ("group", "--group"), ("unlock", "--unlock")):
        value = params.get(key)
        if value is not None:
            args += [flag, str(value)]
    if params.get("required_species"):
        args += ["--required-species", ",".join(str(item) for item in params["required_species"])]
    for key, flag in (("required_map", "--required-map"), ("player_start_area", "--player-start-area")):
        value = params.get(key)
        if value is not None:
            args += [flag, str(value)]
    for key, flag in (
        ("shop", "--shop"),
        ("native", "--native"),
        ("custom", "--custom"),
        ("prowler", "--prowler"),
        ("npc", "--npc"),
    ):
        if params.get(key) is True:
            args.append(flag)
    if params.get("shop") is False:
        args.append("--no-shop")
    if params.get("key") is not None:
        args += ["--key", str(params["key"])]
    if params.get("carrier") is not None:
        args += ["--carrier", str(params["carrier"])]
    if params.get("assets_dir") is not None:
        args += ["--assets-dir", params["assets_dir"]]
    return args


def _build_content_batch(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["content", "batch", params["spec_path"], "--out", params["out"]]
    if params.get("assets_dir") is not None:
        args += ["--assets-dir", params["assets_dir"]]
    return args


def _build_release(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["release", params["mod"]]
    args += ["--out", params.get("out") or str(ctx.roots[0] / "dist")]
    if params.get("archive"):
        args.append("--archive")
    if params.get("archive_name") is not None:
        args += ["--archive-name", str(params["archive_name"])]
    if params.get("with_index"):
        args.append("--with-index")
    for key, flag in (("key", "--key"), ("pub", "--pub"), ("siblings", "--siblings")):
        if params.get(key) is not None:
            args += [flag, params[key]]
    if params.get("force"):
        args.append("--force")
    return args


def _build_index(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["index", params["dir"]]
    for key, flag in (
        ("out", "--out"),
        ("sign_key", "--sign-key"),
        ("sig_out", "--sig-out"),
        ("key", "--key"),
        ("pub", "--pub"),
    ):
        if params.get(key) is not None:
            args += [flag, params[key]]
    if params.get("force"):
        args.append("--force")
    return args


def _build_ci_init(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["ci", "init", params["mod"]]
    if params.get("out") is not None:
        args += ["--out", params["out"]]
    if params.get("relink_ref") is not None:
        args += ["--relink-ref", str(params["relink_ref"])]
    if params.get("mod_path") is not None:
        args += ["--mod-path", str(params["mod_path"])]
    for key, flag in (("sign", "--sign"), ("force", "--force"), ("dry_run", "--dry-run")):
        if params.get(key) is True:
            args.append(flag)
    return args


def _build_pack(params: dict[str, Any], ctx: CallContext) -> list[str]:
    mod = params["mod"]
    args = ["pack", "pack", mod]
    out = params.get("out")
    if out is None:
        out = str(Path(mod) / "out.rmod")
    args += ["-o", str(out)]
    if params.get("key") is not None:
        args += ["--ed25519-key", params["key"]]
    if params.get("pub") is not None:
        args += ["--ed25519-pub", params["pub"]]
    if params.get("hmac_key") is not None:
        args += ["--key", params["hmac_key"]]
    if params.get("force"):
        args.append("--force")
    return args


def _build_install(params: dict[str, Any], ctx: CallContext) -> list[str]:
    args = ["install", params["index"], params["mod_id"]]
    dest = params.get("dest")
    if dest is None:
        dest = str(ctx.roots[0] / "runtime_mods")
    args += ["--dest", str(dest)]
    for key, flag in (("index_sig", "--index-sig"), ("pub", "--pub"), ("key", "--key")):
        if params.get(key) is not None:
            args += [flag, params[key]]
    if params.get("force"):
        args.append("--force")
    if params.get("dry_run"):
        args.append("--dry-run")
    return args


def _json_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


# ---- tool definitions

_CONTENT_NEW_PROPS: dict[str, Any] = {
    "mod_id": _str("Mod id / output directory name under dest.", pattern=_MOD_ID_PATTERN),
    "dest": _path("Destination root directory; the mod is written to <dest>/<mod_id> (write; must be inside a --root)."),
    "type": _enum(
        content_mod.BUILDER_TYPES,
        "Content type: item, armor, weapon, style (static or custom=true), quest, map, monster, recipe, "
        "amulet (native bundle), effect_preset, trait_preset, town (custom offline GU town).",
    ),
    "name": _str("Display name (optional for metadata-only and native quest/map/monster/recipe; required for others unless name_locale is given)."),
    "name_locale": _field(
        "Localized names as an object mapping language code to text (en/es/zh/ko/ja/fr/de/ru).",
        type="object",
        additionalProperties={"type": "string"},
    ),
    "description": _str("Plain description."),
    "description_locale": _field(
        "Localized descriptions as an object mapping language code to text.",
        type="object",
        additionalProperties={"type": "string"},
    ),
    "content_key": _str("Content key (default: <mod-id>:<type>; not used for town, where key/carrier apply)."),
    "mod_name": _str("Mod display name in mod.ini (default: mod id)."),
    "author": _str("Mod author metadata."),
    "mod_description": _str("Mod description metadata."),
    "native_id": _int("Native game ID: item 2991..65534, armor 1287..65535, weapon data_id 256..65535; map native id 28..99 with native=true; ignored for style and metadata-only types."),
    "icon_type": _int("Item icon_type (default 20)."),
    "rarity": _int("Rarity 0..20 (native weapons 1..11; default 1)."),
    "sell_price": _int("Item sell_price (default 1)."),
    "max_carry": _int("Item max_carry (default 10)."),
    "part": _int("Armor part 0..4 (default 0)."),
    "model_id": _int("Model id (default 1)."),
    "price": _int("Shop price (default 180)."),
    "defense": _str("Armor defense per level or weapon level defense: N or comma-separated N,N,N."),
    "shop": _bool("Armor shop flag (default true)."),
    "weapon_kind": _enum(content_mod.WEAPON_KINDS, "Weapon kind alias (default gs)."),
    "attack": _str("Weapon attack per level: N or comma-separated N,N,N."),
    "kire_type": _str("Weapon kire_type per level: N or comma-separated N,N,N."),
    "kire_level": _str("Weapon kire_level per level: N or comma-separated N,N,N."),
    "slots": _str("Weapon slots per level: N or comma-separated N,N,N."),
    "affinity": _str("Weapon affinity per level: N or comma-separated N,N,N."),
    "base": _str("Style base: guild|striker|alchemy|aerial|adept|valor or 0..5; pass \"\" to omit base (custom styles must omit it)."),
    "kinds": _str("Style weapon kinds/aliases, e.g. gs or \"gs,ls\"; pass \"\" for all kinds (default gs)."),
    "art_slots": _int("Style Hunter Art slots 0..3 (required with custom=true)."),
    "arts": _str("Style Hunter Art IDs, comma-separated (static 0..65535; custom filter 1..190)."),
    "style_id": _int("Global style id 10..65535 (required for custom=true; optional/auto for static styles)."),
    "custom": _bool("Style only: emit a custom=true native style row (requires style_id, controller, art_slots; exactly one kind)."),
    "controller": _enum(content_mod.CUSTOM_CONTROLLERS, "Custom style controller: stock|swap_x_a|registered."),
    "controller_input": _enum(content_mod.CUSTOM_CONTROLLER_INPUTS, "Local controller input for controller=registered: stock|swap_x_a."),
    "moves_file": _path("Custom style: JSON file with an array of move objects (read; must be inside a --root)."),
    "hunter_arts_file": _path("Custom style: JSON file with an array of Hunter Art objects (read; must be inside a --root)."),
    "motion_banks": _str("Custom style: comma-separated private LMT paths under player\\mot\\ (motion banks 8..15)."),
    "sync": _int("Custom style: optional multiplayer action replay version 1..3 (requires moves)."),
    "native": _bool("Emit a native row instead of metadata-only (map: native_id + areas; quest: quest_id, category, star, group)."),
    "amulet_file": _path("Amulet: JSON file with the native amulets bundle {tiers?, skill_pools?, slot_pools?} (read; inside a --root)."),
    "template": _str("effect_preset/trait_preset: provider template name (XOR preset)."),
    "preset": _str("effect_preset/trait_preset: base RM content preset name in the same store (XOR template)."),
    "params": _field(
        "effect_preset/trait_preset: JSON object of template parameters (no null/empty objects; numbers within +/-4294967295).",
        type="object",
    ),
    "effects": _field("Armor or weapon: effect binding names emitted in the native row's effects[] (presets/templates).", type="array", items={"type": "string"}, minItems=1),
    "traits": _field("Armor or weapon: trait binding names emitted in the native row's traits[] (Auto: preset first, then template).", type="array", items={"type": "string"}, minItems=1),
    "content_id": _int("Metadata/native quest/map/monster/recipe: catalog content_id 0x100..0xffff (auto-allocated 0x7000..0xffff when omitted)."),
    "meta": _field(
        "Metadata-only/native rows: extra fields as an object (values are JSON-encoded and forwarded as --meta KEY=VALUE).",
        type="object",
        additionalProperties=True,
    ),
    "areas": _int("Native map: area count 1..13 (required with native=true and type=map)."),
    "map_names": _field("Native map: array of 9 localized names (jpn,eng,fre,spa,ger,ita,kor,chT,chS).", type="array", items={"type": "string"}, minItems=9, maxItems=9),
    "quest_id": _int("Native quest: quest_id >= 10000000 (required with native=true and type=quest)."),
    "category": _str("Native quest category (village|hub|arena|training|special_permit) or metadata category field."),
    "star": _int("Native quest star rank."),
    "group": _str("Native quest rQuestGroup bytes 0..255, e.g. \"0,0,0\" (required with native=true and type=quest)."),
    "unlock": _str("Native quest unlock rule: always|locked|mirror:QUEST_ID."),
    "required_species": _field("Native quest required species ID(s) 1..65535 (0 = none).", type="array", items={"type": "integer"}, minItems=1),
    "required_map": _int("Native quest required custom map ID 28..99."),
    "player_start_area": _int("Native quest player start area 0..12."),
    "prowler": _bool("Native quest: mark as Prowler quest."),
    "key": _str("Town only: local GU town key 1..31 bytes of [a-z0-9_-] (host qualifies it as <mod-id>/<key>).", pattern=r"^[a-z0-9_-]{1,31}$"),
    "carrier": _int("Town only: retail village template carrier 1..4 (1 = Bherna; 5 = Palico Ranch is not accepted)."),
    "npc": _bool("Town only: set npc=true and redirect only the matching NPC archive (requires assets including npc.arc)."),
    "assets_dir": _path("Town only: root to pre-check required private archives under (presence only; read; inside a --root)."),
}

_TOOLS: list[Tool] = [
    # ---------------------------------------------------------------- read-only tools
    Tool(
        name="doctor",
        title="Environment doctor",
        description=(
            "Check the local toolchain: Python, git/rustc/cargo/clang/wamrc, MHGUXX-Relink checkout and SDK tools, "
            "API docs, optional MHGUXX-Monster-Ports. Works without a Relink checkout (reports it as an error). "
            "Use this first to confirm what is available."
        ),
        schema=_schema({}),
        annotations=_annotations(write=False),
        write=False,
        build=_build_simple("doctor"),
    ),
    Tool(
        name="info",
        title="Relink and Ports info",
        description=(
            "Show the discovered MHGUXX-Relink checkout (root, git version, SDK tools, API doc stats) and the optional "
            "MHGUXX-Monster-Ports checkout. Requires a Relink checkout (fatal exit 2 otherwise)."
        ),
        schema=_schema({}),
        annotations=_annotations(write=False),
        write=False,
        build=_build_simple("info"),
    ),
    Tool(
        name="catalog",
        title="RM API catalog",
        description=(
            "Machine-readable RM API catalog extracted from the Relink docs, SDK headers/Lua libraries and runtime: "
            "hooks, events, manifest keys, WASM imports, Lua API, content fields and more. Restrict with sections to "
            "keep the result small."
        ),
        schema=_schema(
            {
                "sections": _field(
                    "Catalog sections to include (default: all).",
                    type="array",
                    items={"type": "string", "enum": list(catalog_mod.SECTIONS)},
                    minItems=1,
                ),
            }
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_simple("catalog", positional=("sections",)),
    ),
    Tool(
        name="api",
        title="Search RM API docs",
        description=(
            "Search RM API documentation, SDK headers/Lua libraries and examples for lines matching all query terms "
            "(exit 1 with JSON when nothing matches). Restrict with section to docs, sdk, examples, all or a path "
            "prefix such as docs/RUNTIME-MODS-API.md. Omit query terms via \"\" to list API doc headings."
        ),
        schema=_schema(
            {
                "query": _str("Search terms (all whitespace-separated terms must match; empty string lists API headings)."),
                "section": _str("Optional area/path filter: docs, sdk, examples, all, or a relative path prefix under the Relink checkout."),
                "limit": _int("Maximum matches (default 80, 1..500).", minimum=1, maximum=500),
            },
            required=("query",),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_api,
    ),
    Tool(
        name="check",
        title="Static mod check",
        description=(
            "Run the upstream rmod_check.py static check on a mod directory (or its mod.ini) and return the parsed "
            "errors/warnings plus advice hints. Exit 0 clean, exit 1 findings (structured JSON; isError=false)."
        ),
        schema=_schema({"mod": _path("Mod directory (or its mod.ini) to check.")}, required=("mod",)),
        annotations=_annotations(write=False),
        write=False,
        build=_build_simple("check", positional=("mod",)),
        path_args=("mod",),
    ),
    Tool(
        name="inspect",
        title="Inspect mod",
        description=(
            "Static inspection of a mod: mod.ini metadata plus WASM imports/exports, native artifact headers or Lua "
            "entry presence. Never executes mod code. Exit 1 when the inspection finds problems (structured JSON)."
        ),
        schema=_schema({"mod": _path("Mod directory (or its mod.ini) to inspect.")}, required=("mod",)),
        annotations=_annotations(write=False),
        write=False,
        build=_build_simple("inspect", positional=("mod",)),
        path_args=("mod",),
    ),
    Tool(
        name="audit",
        title="Risk audit",
        description=(
            "Run the upstream rmod_audit.py risk/audit report on a mod directory: risk level (low/medium/high), "
            "errors, warnings and hit locations. Exit 1 with structured JSON when the audit reports errors."
        ),
        schema=_schema({"mod": _path("Mod directory (or its mod.ini) to audit.")}, required=("mod",)),
        annotations=_annotations(write=False),
        write=False,
        build=_build_simple("audit", positional=("mod",)),
        path_args=("mod",),
    ),
    Tool(
        name="explain",
        title="Explain errors",
        description=(
            "Explain rmod_check/runtime/pack errors: list all topics (list=true), match raw error text or a topic id "
            "(query), or run check on a mod and explain every error/warning (check). Returns causes, fixes and "
            "references; exits 2 (no JSON) when a query matches no topic."
        ),
        schema=_schema(
            {
                "list": _bool("List all explanation topics."),
                "check": _path("Run check on this mod directory and explain each error/warning."),
                "query": _field("Raw error text or topic id terms to look up.", type="array", items={"type": "string"}, minItems=1),
            }
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_explain,
        path_args=("check",),
    ),
    Tool(
        name="deps",
        title="Dependency analysis",
        description=(
            "Analyze declared dependencies, versions, conflicts, provides aliases, advisories and load order for a "
            "mod directory or a sibling mods root. Read-only: parses mod.ini and enabled.txt only; never loads or "
            "executes mod code. Exit 1 with a structured report when the analysis finds problems."
        ),
        schema=_schema(
            {
                "target": _path("Mod directory (or its mod.ini) or a directory of sibling mods."),
                "siblings": _path("Optional sibling mods root (default: parent of a mod dir, else target)."),
            },
            required=("target",),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_deps,
        path_args=("target", "siblings"),
    ),
    Tool(
        name="load_plan",
        title="Load plan",
        description=(
            "Preflight dependency/conflict/load-order plan over mod directories and/or a mods root. Read-only: reads "
            "mod.ini and enabled.txt only. Exit 1 with a structured report when there are blocking problems."
        ),
        schema=_schema(
            {
                "mods": _path_array("Mod directories and/or a mods root to include (at least one).", minItems=1),
                "siblings": _path("Optional additional mods root to include in the plan (ignored when already listed in mods)."),
            },
            required=("mods",),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_load_plan,
        path_args=("mods", "siblings"),
    ),
    Tool(
        name="motion_review",
        title="Review motion travel",
        description="Measure sampled XZ travel per continuous slot in local RM trace CSV files.",
        schema=_schema({
            "trace": _path("CSV with trial,time,slot,x,z."),
            "slot": _int("Motion slot number, 0..65535."),
            "window_ms": _int("Sampling window, 1..60000 milliseconds, default 400."),
            "baseline": _path("Optional earlier trace with the same route."),
        }, required=("trace", "slot")),
        annotations=_annotations(write=False),
        write=False,
        build=_build_motion_review,
        path_args=("trace", "baseline"),
    ),
    Tool(
        name="log_review",
        title="Review runtime log",
        description=(
            "Triage one local Relink log. Optionally compare host runtime errors with a standalone session. "
            "A matching baseline error is still a finding. Reports can contain private log excerpts."
        ),
        schema=_schema(
            {
                "log": _path("Log of one Relink run."),
                "baseline": _path("Optional second log from a separate run with the same test route."),
            },
            required=("log",),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_log_review,
        path_args=("log", "baseline"),
    ),
    Tool(
        name="compat",
        title="Check registered mods",
        description=(
            "Check published module IDs against the operator's trusted MHGUXX_COMPAT checkout. "
            "Development reservations and unregistered versions require separate review."
        ),
        schema=_schema(
            {
                "mods": _field(
                    "Registered module IDs, such as rise-db.",
                    type="array", minItems=1,
                    items={"type": "string", "pattern": r"^(?![.]{1,2}$)[A-Za-z0-9_.][A-Za-z0-9_.-]{0,47}$"},
                ),
            },
            required=("mods",),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_compat,
    ),
    Tool(
        name="universal",
        title="Check a native dual-platform stage",
        description=(
            "Validate one staged Windows x64 and Android ARM64 RM, including optional required resources. "
            "Reads library headers without loading code or creating an archive."
        ),
        schema=_schema(
            {
                "stage": _path("Directory containing runtime_mods and optional mods."),
                "resources": _field(
                    "Exact file names relative to the stage, with forward slashes.",
                    type="array", items={"type": "string", "minLength": 1},
                ),
            },
            required=("stage",),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_universal,
        path_args=("stage",),
    ),
    Tool(
        name="locale_report",
        title="Locale report",
        description=(
            "Compare locales/*.ini of a mod against a reference language: missing/extra/empty/duplicate keys and "
            "parse errors. Exit 1 with a structured report when issues are found."
        ),
        schema=_schema(
            {
                "mod": _path("Mod directory containing locales/."),
                "ref": _str("Reference language (default en).", pattern=r"^[a-z]{2}$"),
                "langs": _field("Expected languages, e.g. [\"en\",\"zh\",\"ja\"] (default: languages present on disk).", type="array", items={"type": "string", "pattern": r"^[a-z]{2}$"}, minItems=1),
            },
            required=("mod",),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_locale_report,
        path_args=("mod",),
    ),
    Tool(
        name="templates",
        title="Starter templates",
        description=(
            "List starter templates for `rmtool new` (lua/native/wasm upstream starters, curated Lua examples, "
            "wasm-rust) and which SDK inputs are missing for each."
        ),
        schema=_schema({"kind": _enum(("lua", "native", "wasm"), "Filter by starter family.")}),
        annotations=_annotations(write=False),
        write=False,
        build=_build_simple("templates", flags=(("kind", "--kind"),)),
    ),
    Tool(
        name="presets",
        title="Preset library",
        description=(
            "Curated snippet/preset library: with no id, list preset ids and metadata; with id, show one preset "
            "(code/template + notes + placeholders). No Relink checkout needed."
        ),
        schema=_schema({"id": _str("Preset id to show (see the id-less list first), e.g. workflow-explain.")}),
        annotations=_annotations(write=False),
        write=False,
        build=_build_presets,
    ),
    Tool(
        name="release_review",
        title="Release read-only review",
        description=(
            "Read-only release review: runs check, audit, inspect, locale and deps and returns the release checklist "
            "report without writing anything (equivalent to `rmtool release MOD --report-only --json`). Exit 1 when "
            "blocking issues exist. Use before release or as a broad mod health check."
        ),
        schema=_schema(
            {
                "mod": _path("Mod directory (or its mod.ini) to review."),
                "siblings": _path("Optional sibling mods root for dependency analysis (default: parent of the mod dir)."),
            },
            required=("mod",),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_release_review,
        path_args=("mod", "siblings"),
    ),
    Tool(
        name="index_verify",
        title="Verify index signature",
        description=(
            "Verify a detached Ed25519 signature (ed25519:<base64>, default INDEX.sig) over the exact index.json "
            "bytes with a public key, and check the index structure. Read-only; needs no Relink checkout; requires "
            "the optional cryptography package. Exit 0 valid, exit 1 invalid (structured JSON), exit 2 fatal."
        ),
        schema=_schema(
            {
                "index": _path("index.json file produced by `rmtool index` / `release --with-index`."),
                "pub": _path("Ed25519 public key PEM used to verify the index signature."),
                "sig": _path("Detached signature file (default: <index>.sig, e.g. index.json.sig)."),
            },
            required=("index", "pub"),
        ),
        annotations=_annotations(write=False),
        write=False,
        build=_build_index_verify,
        path_args=("index", "pub", "sig"),
    ),
    Tool(
        name="coexist",
        title="Forge/RM coexistence scan",
        description=(
            "Read-only informational scan of directories for Runtime Mods (mod.ini) and legacy Forge artifacts "
            "(.nro, Forge mods/plugins layouts, recomplauncher.json), with coexistence hints. Defaults to the first "
            "--root when paths is omitted. Never writes or executes anything."
        ),
        schema=_schema({"paths": _path_array("Directories to scan (default: the first --root).", minItems=1)}),
        annotations=_annotations(write=False),
        write=False,
        build=_build_coexist,
        path_args=("paths",),
    ),
    Tool(
        name="list",
        title="List installed mods",
        description=(
            "List installed Runtime Mods under a root via the upstream rmod_list.py (structured JSON). Defaults to "
            "the first --root. Read-only."
        ),
        schema=_schema({"dir": _path("Mods root or mod directory to list (default: the first --root).")}),
        annotations=_annotations(write=False),
        write=False,
        build=_build_list,
        path_args=("dir",),
    ),
    # ---------------------------------------------------------------- write tools (--allow-write)
    Tool(
        name="new",
        title="Scaffold a mod",
        description=(
            "WRITE: scaffold a new Runtime Mod at <dest>/<mod_id> from a starter template or upstream kind "
            "(lua/native/wasm), then run rmod_check. Needs --allow-write. Refuses an existing target unless force=true "
            "(force removes the existing <dest>/<mod_id> first). Write tool; confirm with the user before calling."
        ),
        schema=_schema(
            {
                "mod_id": _str("Mod id / directory name under dest ([A-Za-z0-9._-]{1,48}).", pattern=_MOD_ID_PATTERN),
                "dest": _path("Destination root directory; the mod is created at <dest>/<mod_id> (write; inside a --root)."),
                "template": _enum(templates_mod.TEMPLATES, "Starter template name (see the templates tool); defaults to the minimal lua starter when neither template nor kind is given."),
                "kind": _enum(("lua", "native", "wasm"), "Starter kind delegated to upstream rmod_new.py (alternative to template; default lua when neither is given)."),
                "name": _str("Display name."),
                "author": _str("Author metadata."),
                "description": _str("Description metadata."),
                "force": _bool("Remove an existing <dest>/<mod_id> target before scaffolding (agent-layer; destructive)."),
            },
            required=("mod_id", "dest"),
        ),
        annotations=_annotations(write=True, destructive=True, idempotent=False),
        write=True,
        build=_build_new,
        path_args=("dest",),
        prepare=_prepare_new,
    ),
    Tool(
        name="content_new",
        title="Build one content mod",
        description=(
            "WRITE: create a Lua content mod for one builder type (item/armor/weapon/style/quest/map/monster/recipe/"
            "amulet/effect_preset/trait_preset/town) at <dest>/<mod_id>, then run rmod_check. Needs --allow-write. "
            "The schema mirrors `rmtool content new` flags; use content_batch for multi-entry mods. Write tool; "
            "confirm with the user before calling."
        ),
        schema=_schema(_CONTENT_NEW_PROPS, required=("mod_id", "dest", "type")),
        annotations=_annotations(write=True, destructive=False, idempotent=False),
        write=True,
        build=_build_content_new,
        path_args=("dest", "moves_file", "hunter_arts_file", "amulet_file", "assets_dir"),
    ),
    Tool(
        name="content_batch",
        title="Build content mods from a batch spec",
        description=(
            "WRITE: build one Lua content mod from a JSON batch specification (entries: item/armor/weapon/style/"
            "quest/map/monster/recipe/amulet/effect_preset/trait_preset/town) at <out>/<mod_id> and run rmod_check. "
            "Needs --allow-write. Write tool; confirm with the user before calling."
        ),
        schema=_schema(
            {
                "spec_path": _path("UTF-8 JSON spec file with mod_id and a non-empty entries array (read; inside a --root)."),
                "out": _path("Parent directory of the new mod (write; inside a --root)."),
                "assets_dir": _path("Town batches only: root to pre-check required private archives under (presence only)."),
            },
            required=("spec_path", "out"),
        ),
        annotations=_annotations(write=True, destructive=False, idempotent=False),
        write=True,
        build=_build_content_batch,
        path_args=("spec_path", "out", "assets_dir"),
    ),
    Tool(
        name="release",
        title="Release pipeline",
        description=(
            "WRITE: validate a mod (check/audit/inspect/locale/deps), pack and verify <out>/<id>-<version>.rmod, "
            "write release.json + RELEASE.md, optionally build a deterministic release bundle (archive=true) and/or "
            "index.json (with_index=true, signed with key=). Needs --allow-write. Existing outputs need force=true. "
            "Write tool; confirm with the user before calling."
        ),
        schema=_schema(
            {
                "mod": _path("Mod directory (or its mod.ini) to release."),
                "out": _path("Output directory (default: <first --root>/dist)."),
                "archive": _bool("Also build the deterministic <out>/<id>-<version>-release.zip bundle."),
                "archive_name": _str("Release bundle file name inside out (plain name, no path separators; requires archive=true).", pattern=_SAFE_FILE_PATTERN),
                "with_index": _bool("Also generate <out>/index.json (and sign it into index.json.sig when key is given)."),
                "key": _path("Ed25519 private key PEM for signing the archive and index (read; inside a --root)."),
                "pub": _path("Ed25519 public key PEM to verify the signature (requires key; read; inside a --root)."),
                "siblings": _path("Sibling mods root for dependency analysis (default: parent of the mod dir)."),
                "force": _bool("Overwrite existing archive/reports/index/bundle in out (destructive)."),
            },
            required=("mod",),
        ),
        annotations=_annotations(write=True, destructive=True, idempotent=False),
        write=True,
        build=_build_release,
        path_args=("mod", "out", "key", "pub", "siblings"),
    ),
    Tool(
        name="index",
        title="Build and sign an index",
        description=(
            "WRITE: verify every *.rmod in dir with the upstream index tool and write index.json (default "
            "dir/index.json), optionally signing the exact index bytes with sign_key= into <out>.sig or sig_out=. "
            "Needs --allow-write. Existing index/signature need force=true (destructive). Write tool; confirm with "
            "the user before calling."
        ),
        schema=_schema(
            {
                "dir": _path("Directory containing .rmod archives to index."),
                "out": _path("Index file path (default: <dir>/index.json; write; inside a --root)."),
                "sign_key": _path("Ed25519 private key PEM to sign the generated index into a detached signature (read)."),
                "sig_out": _path("Detached signature path for sign_key (default: <out>.sig; write; inside a --root)."),
                "key": _path("HMAC key file to verify HMAC-signed archives (exclusive with pub; read)."),
                "pub": _path("Ed25519 public key PEM to verify signed archives (exclusive with key; read)."),
                "force": _bool("Overwrite an existing index/signature; remove a stale signature when not signing (destructive)."),
            },
            required=("dir",),
        ),
        annotations=_annotations(write=True, destructive=True, idempotent=False),
        write=True,
        build=_build_index,
        path_args=("dir", "out", "sign_key", "sig_out", "key", "pub"),
    ),
    Tool(
        name="ci_init",
        title="Generate GitHub Actions CI",
        description=(
            "WRITE: generate a GitHub Actions workflow (.github/workflows/rm-mod.yml) for a mod repository; sign=true "
            "emits the executable Ed25519 signing workflow using repository secrets. Needs --allow-write. dry_run=true "
            "prints the YAML without writing. The default output path is derived from the git repository root and must "
            "stay inside a --root (pass out= to choose an explicit path). Write tool; confirm with the user before calling."
        ),
        schema=_schema(
            {
                "mod": _path("Mod directory (or its mod.ini)."),
                "out": _path("Workflow path (default: <repo root>/.github/workflows/rm-mod.yml; relative paths resolve against the repo root)."),
                "relink_ref": _str("MHGUXX-Relink git ref to clone in CI: branch, tag or commit (default master)."),
                "mod_path": _str("Mod path relative to the repository root (override; required outside git)."),
                "sign": _bool("Generate the executable Ed25519 signing/verification workflow (GitHub Secrets RM_SIGNING_KEY_B64 + RM_PUBLIC_KEY_B64)."),
                "force": _bool("Overwrite an existing workflow file (destructive)."),
                "dry_run": _bool("Print the workflow YAML without writing anything."),
            },
            required=("mod",),
        ),
        annotations=_annotations(write=True, destructive=True, idempotent=False),
        write=True,
        build=_build_ci_init,
        path_args=("mod", "out"),
        prepare=_prepare_ci_init,
    ),
    Tool(
        name="pack",
        title="Pack/sign an archive",
        description=(
            "WRITE: pack a mod into a .rmod archive via the upstream rmod_pack.py pack command at <out> (default: "
            "<mod>/out.rmod). key= signs with Ed25519 (--ed25519-key); hmac_key= signs with a legacy HMAC key "
            "(--key); pub= is forwarded as --ed25519-pub. Needs --allow-write. Write tool; confirm with the user "
            "before calling."
        ),
        schema=_schema(
            {
                "mod": _path("Mod directory (or its mod.ini) to pack."),
                "out": _path("Output .rmod archive path (default: <mod>/out.rmod; write; inside a --root)."),
                "key": _path("Ed25519 private key PEM to sign the archive (--ed25519-key; read)."),
                "pub": _path("Ed25519 public key PEM (--ed25519-pub; read; verification is done by `rmtool pack verify`)."),
                "hmac_key": _path("Legacy HMAC shared-secret key file (--key; read; local/offline only)."),
                "force": _bool("Overwrite an existing output archive (destructive)."),
            },
            required=("mod",),
        ),
        annotations=_annotations(write=True, destructive=True, idempotent=True),
        write=True,
        build=_build_pack,
        path_args=("mod", "out", "key", "pub", "hmac_key"),
    ),
    Tool(
        name="install",
        title="Install from an index",
        description=(
            "WRITE: install a mod from an index.json into <dest> (default: <first --root>/runtime_mods), verifying the "
            "archive sha256/signature, optionally verifying a detached Ed25519 index signature (index_sig= + pub=), "
            "then running rmod_check on the installed target. Needs --allow-write. dry_run=true verifies without "
            "writing; existing targets need force=true (destructive). Write tool; confirm with the user before calling."
        ),
        schema=_schema(
            {
                "index": _path("Path to index.json produced by `rmtool index` / `release --with-index`."),
                "mod_id": _str("Mod id to install ([A-Za-z0-9._-]{1,48}, no path separators or '..').", pattern=_MOD_ID_PATTERN),
                "dest": _path("Destination mods directory (default: <first --root>/runtime_mods; write; inside a --root)."),
                "index_sig": _path("Detached Ed25519 index signature file to verify with pub before reading the index."),
                "pub": _path("Ed25519 public key PEM to verify signed archives and, with index_sig, the index signature."),
                "key": _path("HMAC key file to verify HMAC-signed archives (exclusive with pub)."),
                "force": _bool("Overwrite an existing target directory (destructive)."),
                "dry_run": _bool("Verify only and report the planned target; write nothing."),
            },
            required=("index", "mod_id"),
        ),
        annotations=_annotations(write=True, destructive=True, idempotent=False),
        write=True,
        build=_build_install,
        path_args=("index", "dest", "index_sig", "pub", "key"),
    ),
]

TOOLS: tuple[Tool, ...] = tuple(_TOOLS)
TOOLS_BY_NAME: dict[str, Tool] = {tool.name: tool for tool in TOOLS}
READ_ONLY_TOOL_NAMES: tuple[str, ...] = tuple(tool.name for tool in TOOLS if not tool.write)
WRITE_TOOL_NAMES: tuple[str, ...] = tuple(tool.name for tool in TOOLS if tool.write)


# --------------------------------------------------------------------------- subprocess execution


def _base_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    repo = str(REPO_ROOT)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = repo + (os.pathsep + existing if existing else "")
    return env


def _base_args(ctx: CallContext) -> list[str]:
    args = [sys.executable, "-B", "-m", "rmtool"]
    if ctx.relink:
        args += ["--relink", ctx.relink]
    if ctx.ports:
        args += ["--ports", ctx.ports]
    return args


def _cap(text: str, limit: int = MAX_RAW_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


def _decode(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _warnings_from(result: Any, stderr: str, exit_code: int) -> list[str]:
    """Collect a compact warning list: result.warnings first, else exit-0 stderr lines."""
    warnings: list[str] = []
    if isinstance(result, dict) and isinstance(result.get("warnings"), list):
        for item in result["warnings"]:
            text = item if isinstance(item, str) else _json_compact(item)
            text = text.strip()
            if text:
                warnings.append(text[:MAX_WARNING_CHARS])
            if len(warnings) >= MAX_WARNINGS:
                break
        return warnings
    if exit_code == 0 and stderr.strip():
        for line in stderr.splitlines():
            text = line.strip()
            if text:
                warnings.append(text[:MAX_WARNING_CHARS])
            if len(warnings) >= MAX_WARNINGS:
                break
    return warnings


def _error_from(result: Any, stderr: str, exit_code: int) -> str:
    """Extract one human-readable error line for the envelope's ``error`` field."""
    if isinstance(result, dict):
        errors = result.get("errors")
        if isinstance(errors, list):
            for item in errors:
                text = item if isinstance(item, str) else _json_compact(item)
                if text.strip():
                    return _cap(text.strip(), MAX_WARNING_CHARS)
        for key in ("error", "message"):
            value = result.get(key)
            if isinstance(value, str) and value.strip():
                return _cap(value.strip(), MAX_WARNING_CHARS)
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    if lines:
        joined = " ".join(lines[:3])
        if joined.startswith("rmtool: error: "):
            joined = joined[len("rmtool: error: "):]
        return _cap(joined, MAX_WARNING_CHARS)
    return f"tool exited with code {exit_code}"


def _envelope_from_process(tool: str, exit_code: int, stdout: str, stderr: str, started: float) -> dict[str, Any]:
    duration = int(round((time.monotonic() - started) * 1000))
    exit_code = int(exit_code)
    result: Any = None
    parsed = False
    if stdout.strip():
        try:
            result = json.loads(stdout)
            parsed = True
        except (json.JSONDecodeError, ValueError):
            parsed = False
    envelope: dict[str, Any] = {
        "tool": tool,
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "result": result if parsed else None,
    }
    if not parsed and stdout:
        envelope["stdout"] = _cap(stdout)
    if stderr:
        envelope["stderr"] = _cap(stderr)
    if not parsed or exit_code >= 2:
        envelope["error"] = _error_from(result if parsed else None, stderr, exit_code)
    warnings = _warnings_from(result if parsed else None, stderr, exit_code)
    if warnings:
        envelope["warnings"] = warnings
    envelope["duration_ms"] = duration
    return envelope


def _error_envelope(tool: str, message: str, started: float, *, code: int = 2) -> dict[str, Any]:
    return {
        "tool": tool,
        "ok": False,
        "exit_code": code,
        "result": None,
        "error": message,
        "duration_ms": int(round((time.monotonic() - started) * 1000)),
    }


def execute_tool(tool_name: str, arguments: Any, ctx: CallContext) -> dict[str, Any]:
    """Validate, apply policy and run one tool; returns the result envelope.

    Raises :class:`InvalidArguments` for unknown tools or schema-invalid
    arguments (MCP -32602 / ``agent call`` usage error).  Write-policy denials,
    outside-root paths and subprocess failures are returned as envelopes with
    ``ok=false``, ``exit_code=2`` and an ``error`` message.
    """
    started = time.monotonic()
    tool = TOOLS_BY_NAME.get(tool_name)
    if tool is None:
        raise InvalidArguments(f"unknown tool: {tool_name!r} (see `rmtool agent manifest`)")
    errors = validate_arguments(tool, arguments)
    if errors:
        raise InvalidArguments(f"invalid arguments for {tool_name!r}: " + "; ".join(errors))
    if tool.write and not ctx.allow_write:
        return _error_envelope(
            tool_name,
            f"policy denied: {tool_name!r} is a write tool; restart with --allow-write to enable write tools",
            started,
        )
    try:
        params = normalize_paths(tool, arguments, ctx)
    except PolicyError as exc:
        return _error_envelope(tool_name, f"policy denied: {exc}", started)
    if tool.prepare is not None:
        try:
            tool.prepare(params, ctx)
        except PolicyError as exc:
            return _error_envelope(tool_name, f"policy denied: {exc}", started)
        except OSError as exc:
            return _error_envelope(tool_name, f"{tool_name}: {exc}", started)
    try:
        cli_args = tool.build(params, ctx)
    except PolicyError as exc:
        return _error_envelope(tool_name, f"policy denied: {exc}", started)
    argv = _base_args(ctx) + [str(item) for item in cli_args] + ["--json"]
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=_base_env(),
            cwd=ctx.cwd,
            timeout=ctx.timeout,
        )
    except subprocess.TimeoutExpired as exc:
        envelope = _error_envelope(tool_name, f"tool timed out after {ctx.timeout:g}s", started)
        envelope["timed_out"] = True
        partial_err = _decode(getattr(exc, "stderr", None))
        if partial_err:
            envelope["stderr"] = _cap(partial_err)
        return envelope
    except OSError as exc:
        return _error_envelope(tool_name, f"cannot run rmtool: {exc}", started)
    return _envelope_from_process(tool_name, proc.returncode, proc.stdout or "", proc.stderr or "", started)


def envelope_is_error(envelope: dict[str, Any]) -> bool:
    """MCP ``isError``: true for policy denial, fatal exit, timeout, or missing JSON."""
    if envelope.get("error"):
        return True
    if envelope.get("result") is None:
        return True
    return envelope.get("exit_code") not in (0, 1)


def call_exit_code(envelope: dict[str, Any]) -> int:
    """``rmtool agent call`` process exit: 0 ok, 1 tool failure with structured result, 2 fatal/policy/no-JSON."""
    if envelope.get("error"):
        return 2
    code = envelope.get("exit_code")
    if code == 0:
        return 0
    if code == 1 and envelope.get("result") is not None:
        return 1
    return 2


# --------------------------------------------------------------------------- manifest / config


def manifest_data() -> dict[str, Any]:
    """Return the stable ``rmtool-agent-manifest/1`` document."""
    tool_rows = []
    for tool in TOOLS:
        tool_rows.append(
            {
                "name": tool.name,
                "title": tool.title,
                "description": tool.description,
                "inputSchema": tool.schema,
                "annotations": dict(tool.annotations),
                "write": tool.write,
            }
        )
    return {
        "schema": MANIFEST_SCHEMA,
        "tool": {"name": "rmtool", "version": __version__, "python": ">=3.9"},
        "mcp": {
            "transport": "stdio",
            "server_name": SERVER_NAME,
            "protocol_versions": list(MCP_PROTOCOL_VERSIONS),
            "default_protocol_version": DEFAULT_PROTOCOL_VERSION,
            "framing": ["newline-delimited-json", "content-length"],
            "command": ["python", "-B", "-m", "rmtool", "mcp"],
            "config_command": "rmtool agent config",
            "call_command": "rmtool agent call TOOL --args JSON",
            "instructions": INSTRUCTIONS,
        },
        "safety": {
            "read_only_default": True,
            "roots": {
                "flag": "--root",
                "repeatable": True,
                "default": "cwd",
                "confinement": "every tool path argument is resolved (symlink-safe) and must stay inside one of the roots",
                "relative_paths": "resolve against the first --root",
            },
            "allow_write": {"flag": "--allow-write", "default": False, "write_tools_denied_without": True},
            "no_shell": True,
            "timeout_seconds": {"flag": "--timeout", "default": DEFAULT_TIMEOUT},
            "max_output_chars": MAX_RAW_CHARS,
            "read_only_tools": list(READ_ONLY_TOOL_NAMES),
            "write_tools": list(WRITE_TOOL_NAMES),
        },
        "tools": tool_rows,
    }


def format_manifest(data: dict[str, Any]) -> str:
    """Human-readable summary table for ``rmtool agent manifest``."""
    tool_info = data["tool"]
    mcp = data["mcp"]
    safety = data["safety"]
    lines = [
        f"rmtool agent manifest ({data['schema']})",
        f"tool: {tool_info['name']} {tool_info['version']} (Python {tool_info['python']})",
        f"mcp: {mcp['transport']} server '{mcp['server_name']}'; protocols {', '.join(mcp['protocol_versions'])}; framing {', '.join(mcp['framing'])}",
        f"config: {mcp['config_command']}    call: {mcp['call_command']}",
        (
            "safety: read-only by default; "
            f"{len(safety['write_tools'])} write tools require {safety['allow_write']['flag']}; "
            f"paths confined to {safety['roots']['flag']} roots (default cwd); no shell; "
            f"timeout {safety['timeout_seconds']['default']:g}s"
        ),
        f"tools: {len(data['tools'])} ({len(safety['read_only_tools'])} read-only, {len(safety['write_tools'])} write)",
        "",
        f"{'name':<15} {'mode':<5} {'destructive':<11} description",
        f"{'-' * 15} {'-' * 5} {'-' * 11} {'-' * 60}",
    ]
    for row in data["tools"]:
        mode = "write" if row["write"] else "read"
        destructive = "yes" if row["annotations"].get("destructiveHint") else "no"
        desc = " ".join(str(row["title"]).split())
        lines.append(f"{row['name']:<15} {mode:<5} {destructive:<11} {desc}")
    lines += [
        "",
        "Machine-readable: rmtool agent manifest --json",
        "Example:         rmtool agent call presets --args '{\"id\": \"workflow-explain\"}' --json",
    ]
    return "\n".join(lines)


def config_data(
    *,
    roots: Sequence[Path],
    python: str | None = None,
    relink: str | None = None,
    ports: str | None = None,
    allow_write: bool = False,
    timeout: float | None = None,
    log_file: str | None = None,
) -> dict[str, Any]:
    """Return a ready-to-paste ``{"mcpServers": {...}}`` MCP client configuration."""
    args = ["-B", "-m", "rmtool", "mcp"]
    for root in roots:
        args += ["--root", str(root)]
    relink_path = _operator_path(relink)
    if relink_path:
        args += ["--relink", relink_path]
    ports_path = _operator_path(ports)
    if ports_path:
        args += ["--ports", ports_path]
    if allow_write:
        args.append("--allow-write")
    if timeout is not None:
        args += ["--timeout", f"{float(timeout):g}"]
    if log_file:
        args += ["--log-file", str(Path(log_file).expanduser().resolve(strict=False))]
    entry = {
        "command": str(python) if python else sys.executable,
        "args": args,
        "env": {"PYTHONUTF8": "1", "PYTHONPATH": str(REPO_ROOT)},
    }
    return {"mcpServers": {SERVER_NAME: entry}}


# --------------------------------------------------------------------------- MCP stdio server


class _RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class _FramingError(Exception):
    pass


class _Log:
    """Diagnostics sink: JSONL file when ``--log-file`` is set, otherwise human lines on stderr."""

    def __init__(self, log_file: str | None = None) -> None:
        self._handle = None
        self._path: Path | None = None
        if log_file:
            path = Path(log_file).expanduser()
            if not path.is_absolute():
                path = Path.cwd() / path
            try:
                if path.parent and not path.parent.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                self._handle = path.open("a", encoding="utf-8")
                self._path = path
            except OSError as exc:
                raise PolicyError(f"cannot open --log-file {log_file}: {exc}") from exc

    @property
    def to_stderr(self) -> bool:
        return self._handle is None

    def event(self, event: str, message: str | None = None, **fields: Any) -> None:
        if self._handle is not None:
            record: dict[str, Any] = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event}
            if message:
                record["message"] = message
            record.update(fields)
            try:
                self._handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                self._handle.flush()
            except OSError:
                pass
            return
        text = f"rmtool mcp: {message or event}"
        if fields:
            shown = " ".join(f"{key}={_short(fields[key])}" for key in sorted(fields))
            if shown:
                text += f" ({shown})"
        try:
            print(text, file=sys.stderr)
            sys.stderr.flush()
        except (OSError, ValueError):
            pass

    def close(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            except OSError:
                pass
            self._handle = None


def _short(value: Any, limit: int = 120) -> str:
    if isinstance(value, (list, tuple)):
        text = ",".join(str(item) for item in value)
    elif isinstance(value, bool):
        text = "true" if value else "false"
    else:
        text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."


def _iter_messages(stream: Any) -> Iterable[tuple[str, bytes]]:
    """Yield ``("line"|"framed", body_bytes)`` from a binary stream.

    Newline-delimited JSON is the default (MCP 2025-06-18 stdio transport).
    A message whose first header line is ``Content-Length: N`` is read as an
    LSP-style framed message (older MCP clients); extra headers and blank lines
    are tolerated and the framing is mirrored in the response.
    """
    while True:
        line = stream.readline()
        if not line:
            return
        if not line.strip():
            continue
        if line.lstrip().lower().startswith(b"content-length:"):
            raw_length = line.split(b":", 1)[1].strip()
            try:
                length = int(raw_length)
            except ValueError as exc:
                raise _FramingError(f"invalid Content-Length header: {line!r}") from exc
            if length < 0:
                raise _FramingError(f"invalid Content-Length value: {length}")
            header_count = 0
            while True:
                header = stream.readline()
                if not header:
                    raise _FramingError("unexpected EOF inside Content-Length headers")
                if header in (b"\r\n", b"\n"):
                    break
                header_count += 1
                if header_count > 64 or len(header) > 65536:
                    raise _FramingError("malformed Content-Length headers")
            chunks: list[bytes] = []
            remaining = length
            while remaining > 0:
                chunk = stream.read(remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            body = b"".join(chunks)
            if len(body) != length:
                raise _FramingError(f"unexpected EOF in Content-Length body (wanted {length} bytes, got {len(body)})")
            yield "framed", body
        else:
            yield "line", line


def _write_message(stream: Any, message: dict[str, Any], framing: str) -> None:
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if framing == "framed":
        stream.write(b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body)
    else:
        stream.write(body + b"\n")
    stream.flush()


def _rpc_result(msg_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _rpc_error(msg_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": error}


def _pretty(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, indent=2)
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + "\n... [truncated; full envelope in structuredContent]"
    return text


class MCPServer:
    """Stdio JSON-RPC 2.0 MCP server exposing the declarative tool registry."""

    def __init__(self, ctx: CallContext, log: _Log) -> None:
        self.ctx = ctx
        self.log = log
        self.messages = 0
        self.tool_calls = 0

    # ---- protocol methods

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        """Return a response dict, or ``None`` for notifications / client responses."""
        if not isinstance(message, dict):
            return _rpc_error(None, -32600, "Invalid Request: expected a JSON object")
        if "method" not in message:
            if "id" in message and ("result" in message or "error" in message):
                return None  # response to a server-initiated request; we send none
            return _rpc_error(message.get("id"), -32600, "Invalid Request: missing method")
        is_notification = "id" not in message
        msg_id = message.get("id")
        method = message.get("method")
        if is_notification:
            # MCP notifications (notifications/initialized, cancelled, progress, unknown): never answered.
            self.log.event("notification", method=str(method))
            return None
        if message.get("jsonrpc") != "2.0":
            return _rpc_error(msg_id, -32600, 'Invalid Request: jsonrpc must be "2.0"')
        if not isinstance(method, str) or not method:
            return _rpc_error(msg_id, -32600, "Invalid Request: method must be a non-empty string")
        params = message.get("params")
        try:
            result = self._dispatch(method, params)
        except _RpcError as exc:
            self.log.event("rpc_error", method=method, code=exc.code, error=exc.message)
            return _rpc_error(msg_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # pragma: no cover - defensive: never corrupt the protocol stream
            self.log.event("internal_error", method=method, error=str(exc), traceback=traceback.format_exc())
            return _rpc_error(msg_id, -32603, f"Internal error: {exc}")
        return _rpc_result(msg_id, result)

    def _dispatch(self, method: str, params: Any) -> Any:
        if method == "initialize":
            return self._initialize(params)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self._tools_list()}
        if method == "tools/call":
            return self._tools_call(params)
        raise _RpcError(-32601, f"Method not found: {method}")

    def _initialize(self, params: Any) -> dict[str, Any]:
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise _RpcError(-32602, "initialize params must be an object")
        requested = params.get("protocolVersion")
        if not isinstance(requested, str) or not requested:
            requested = DEFAULT_PROTOCOL_VERSION
        chosen = requested if requested in MCP_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        client_info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        self.log.event(
            "initialize",
            requested_protocol=requested,
            protocol=chosen,
            client=_short(client_info.get("name", "")) if client_info else "",
        )
        return {
            "protocolVersion": chosen,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "title": "MHGUXX-RM-Tools", "version": __version__},
            "instructions": INSTRUCTIONS,
        }

    def _tools_list(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "title": tool.title,
                "description": tool.description,
                "inputSchema": tool.schema,
                "annotations": dict(tool.annotations),
            }
            for tool in TOOLS
        ]

    def _tools_call(self, params: Any) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise _RpcError(-32602, "tools/call params must be an object")
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise _RpcError(-32602, "tools/call requires a string 'name'")
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise _RpcError(-32602, "tools/call 'arguments' must be an object")
        tool = TOOLS_BY_NAME.get(name)
        if tool is None:
            raise _RpcError(-32602, f"Unknown tool: {name}")
        errors = validate_arguments(tool, arguments)
        if errors:
            raise _RpcError(-32602, f"Invalid arguments for {name}: " + "; ".join(errors))
        self.tool_calls += 1
        envelope = execute_tool(name, arguments, self.ctx)
        is_error = envelope_is_error(envelope)
        if is_error:
            text = str(envelope.get("error") or "tool call failed")
        else:
            text = _pretty(envelope)
        self.log.event(
            "tool_call",
            tool=name,
            ok=envelope.get("ok"),
            exit_code=envelope.get("exit_code"),
            is_error=is_error,
            duration_ms=envelope.get("duration_ms"),
            error=_short(envelope.get("error")) if envelope.get("error") else "",
        )
        return {
            "content": [{"type": "text", "text": text}],
            "structuredContent": envelope,
            "isError": is_error,
        }

    # ---- stdio loop

    def _process_payload(self, payload: bytes) -> dict[str, Any] | None:
        try:
            text = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else str(payload)
        except UnicodeDecodeError as exc:
            self.log.event("parse_error", error=f"invalid UTF-8: {exc}")
            return _rpc_error(None, -32700, f"Parse error: invalid UTF-8: {exc}")
        try:
            message = json.loads(text)
        except (json.JSONDecodeError, ValueError) as exc:
            self.log.event("parse_error", error=str(exc))
            return _rpc_error(None, -32700, f"Parse error: {exc}")
        return self.handle_message(message)

    def serve(self, stdin: Any = None, stdout: Any = None) -> int:
        """Serve MCP messages until EOF; returns the process exit code."""
        in_stream = stdin if stdin is not None else sys.stdin.buffer
        out_stream = stdout if stdout is not None else sys.stdout.buffer
        self.log.event(
            "start",
            message="MCP stdio server ready",
            server=SERVER_NAME,
            version=__version__,
            roots=[str(root) for root in self.ctx.roots],
            allow_write=self.ctx.allow_write,
            relink=self.ctx.relink or "",
            ports=self.ctx.ports or "",
            timeout=self.ctx.timeout,
            tools=len(TOOLS),
        )
        try:
            messages = _iter_messages(in_stream)
            while True:
                try:
                    framing, payload = next(messages)
                except StopIteration:
                    break
                except _FramingError as exc:
                    self.log.event("framing_error", error=str(exc))
                    try:
                        _write_message(out_stream, _rpc_error(None, -32700, f"Parse error: {exc}"), "line")
                    except (BrokenPipeError, OSError):
                        pass
                    break
                self.messages += 1
                response = self._process_payload(payload)
                if response is not None:
                    try:
                        _write_message(out_stream, response, framing)
                    except (BrokenPipeError, OSError):
                        break
        except KeyboardInterrupt:
            self.log.event("stop", message="interrupted", messages=self.messages, tool_calls=self.tool_calls)
            return 130
        finally:
            self.log.event("stop", message="EOF", messages=self.messages, tool_calls=self.tool_calls)
        return 0


# --------------------------------------------------------------------------- CLI entry points


def _human_call(env: dict[str, Any]) -> None:
    """Print a compact human summary for ``rmtool agent call`` (without --json)."""
    if envelope_is_error(env):
        status = "error"
    elif env.get("ok"):
        status = "ok"
    else:
        status = "failed"
    print(f"{env.get('tool')}: {status} (exit {env.get('exit_code')}, {env.get('duration_ms')} ms)")
    if env.get("error"):
        print(f"error: {env['error']}", file=sys.stderr)
    result = env.get("result")
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif env.get("stdout"):
        print(env["stdout"])
    if env.get("warnings"):
        for warning in env["warnings"]:
            print(f"warning: {warning}", file=sys.stderr)
    if env.get("stderr") and not env.get("error"):
        print(env["stderr"], file=sys.stderr)


def cmd_mcp(args: Any) -> int:
    """Handle ``rmtool mcp``."""
    transport = getattr(args, "transport", "stdio") or "stdio"
    if transport != "stdio":
        print(f"rmtool: error: unsupported --transport {transport!r} (only stdio is available)", file=sys.stderr)
        return 2
    try:
        ctx = make_context(
            roots=getattr(args, "root", None),
            allow_write=bool(getattr(args, "allow_write", False)),
            relink=getattr(args, "relink", None),
            ports=getattr(args, "ports", None),
            timeout=getattr(args, "timeout", DEFAULT_TIMEOUT),
        )
    except PolicyError as exc:
        print(f"rmtool: error: {exc}", file=sys.stderr)
        return 2
    try:
        log = _Log(getattr(args, "log_file", None))
    except PolicyError as exc:
        print(f"rmtool: error: {exc}", file=sys.stderr)
        return 2
    try:
        return MCPServer(ctx, log).serve()
    finally:
        log.close()


def cmd_agent_manifest(args: Any) -> int:
    """Handle ``rmtool agent manifest``."""
    data = manifest_data()
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(format_manifest(data))
    return 0


def _codex_config(data: dict[str, Any]) -> str:
    """Render only the command, string array and environment from config_data."""
    entry = data["mcpServers"][SERVER_NAME]

    def literal(value: str | list[str]) -> str:
        # JSON double-quoted strings and arrays work in TOML too. Keep non-BMP
        # characters intact (no surrogate escapes) and quote the DEL control.
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")

    table = f"mcp_servers.{SERVER_NAME}"
    lines = [
        f"[{table}]",
        f"command = {literal(entry['command'])}",
        f"args = {literal(entry['args'])}",
        "",
        f"[{table}.env]",
    ]
    lines.extend(f"{key} = {literal(value)}" for key, value in entry["env"].items())
    return "\n".join(lines)


def cmd_agent_config(args: Any) -> int:
    """Handle ``rmtool agent config``."""
    try:
        roots = resolve_roots(getattr(args, "root", None))
        python_exe = getattr(args, "python", None) or sys.executable
        if not str(python_exe).strip():
            raise PolicyError("--python requires a non-empty executable path")
        data = config_data(
            roots=roots,
            python=str(python_exe),
            relink=getattr(args, "relink", None),
            ports=getattr(args, "ports", None),
            allow_write=bool(getattr(args, "allow_write", False)),
        )
    except PolicyError as exc:
        print(f"rmtool: error: {exc}", file=sys.stderr)
        return 2
    if getattr(args, "format", "json") == "codex":
        print(_codex_config(data))
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_agent_call(args: Any) -> int:
    """Handle ``rmtool agent call``; exit 0 ok, 1 tool failure, 2 fatal/policy/usage."""
    tool_name = str(getattr(args, "tool", "") or "")
    as_json = bool(getattr(args, "json", False))
    started = time.monotonic()

    def fail(message: str) -> int:
        env = _error_envelope(tool_name or "?", message, started)
        if as_json:
            print(json.dumps(env, ensure_ascii=False, indent=2))
        else:
            print(f"rmtool: error: {message}", file=sys.stderr)
        return 2

    raw_args = getattr(args, "args", None)
    args_file = getattr(args, "args_file", None)
    if raw_args is not None and args_file is not None:
        return fail("--args and --args-file are mutually exclusive")
    try:
        ctx = make_context(
            roots=getattr(args, "root", None),
            allow_write=bool(getattr(args, "allow_write", False)),
            relink=getattr(args, "relink", None),
            ports=getattr(args, "ports", None),
        )
    except PolicyError as exc:
        return fail(str(exc))
    if args_file is not None:
        try:
            text = Path(args_file).expanduser().read_text(encoding="utf-8-sig")
        except OSError as exc:
            return fail(f"cannot read --args-file {args_file}: {exc}")
        try:
            arguments: Any = json.loads(text)
        except json.JSONDecodeError as exc:
            return fail(f"--args-file is not valid JSON: {exc}")
    elif raw_args is not None:
        try:
            arguments = json.loads(str(raw_args))
        except json.JSONDecodeError as exc:
            return fail(f"--args is not valid JSON: {exc}")
    else:
        arguments = {}
    if not isinstance(arguments, dict):
        return fail("tool arguments must be a JSON object")
    try:
        env = execute_tool(tool_name, arguments, ctx)
    except InvalidArguments as exc:
        return fail(str(exc))
    code = call_exit_code(env)
    if as_json:
        print(json.dumps(env, ensure_ascii=False, indent=2))
    else:
        _human_call(env)
    return code
