# Agent integration guide — MCP server, manifest, config and `agent call`

This document is the full reference for exposing `rmtool` to external AI agents. For the
agent-facing quickstart and safety checklist see [AGENT.md](../AGENT.md); for measured
handshake/demo/test outputs see [evidence/2026-12-31-agent-mcp.md](evidence/2026-12-31-agent-mcp.md).

## Contents

1. [Architecture](#architecture)
2. [Quick start](#quick-start)
3. [Connecting MCP clients](#connecting-mcp-clients) — Claude Desktop, Cursor, DeepSeek Harness, generic JSON-RPC
4. [Protocol details](#protocol-details)
5. [Envelope, exit codes and `isError`](#envelope-exit-codes-and-iserror)
6. [Security model](#security-model)
7. [Tool reference](#tool-reference)
8. [Error handling and troubleshooting](#error-handling-and-troubleshooting)
9. [Limits and non-goals](#limits-and-non-goals)
10. [Additive CLI changes and compatibility](#additive-cli-changes-and-compatibility)
11. [Development and tests](#development-and-tests)

## Architecture

```
external AI agent / MCP client
        │  MCP JSON-RPC 2.0 over stdio (newline or Content-Length framed)
        ▼
  rmtool mcp  ──►  declarative tool registry (rmtool/agent.py)
        │            • JSON Schema validation (additionalProperties=false)
        │            • --allow-write gate + symlink-safe --root confinement
        │            • per-call timeout, UTF-8 env, no shell
        ▼
  [python, "-B", "-m", "rmtool", (--relink …), (--ports …), *mapped args, "--json"]
        │
        ▼
  rmtool CLI command (doctor/check/release/content/pack/…)  ──►  upstream Relink SDK scripts
        │
        ▼
  JSON stdout + stderr  ──►  envelope {tool, ok, exit_code, result, …}  ──►  MCP result
```

`rmtool agent call TOOL --args JSON` uses the exact same registry, policy, subprocess runner and
envelope without any MCP client. `rmtool agent manifest` exports the registry as a stable JSON
document (`rmtool-agent-manifest/1`); `rmtool agent config` prints a ready-to-paste
`mcpServers` entry. No tool maps to a shell command or an arbitrary file read/write.

New module: `rmtool/agent.py` (stdlib only). CLI wiring: `rmtool/cli.py` (`mcp`, `agent
manifest|config|call`, plus additive `new --json`, `content new --json`, `pack --json` and
`api --section`). Demo client: `examples/agent/mcp_client.py`. Tests: `tests/test_agent_mcp.py`.

## Quick start

```bash
# environment + registry
python3 -B -m rmtool doctor --json
python3 -B -m rmtool agent manifest --json > manifest.json
python3 -B -m rmtool agent manifest            # human table: 29 tools (21 read-only, 8 write)

# machine-specific MCP client entry (absolute --root/--relink paths, current Python)
python3 -B -m rmtool agent config --root /path/to/workspace --relink /path/to/MHGUXX-Relink

# same dispatcher without MCP (for shell agents)
python3 -B -m rmtool agent call presets --args '{"id": "workflow-explain"}' --json
python3 -B -m rmtool agent call check --args '{"mod": "mods/my-mod"}' --root /path/to/workspace --relink /path/to/MHGUXX-Relink --json

# MCP server (normally spawned by the MCP client)
python3 -B -m rmtool mcp --root /path/to/workspace --relink /path/to/MHGUXX-Relink

# stdlib demo client: handshake + tools/list + presets call; --self-check for the full read-only check
python3 examples/agent/mcp_client.py --root /path/to/workspace --relink /path/to/MHGUXX-Relink
python3 examples/agent/mcp_client.py --self-check
```

`rmtool mcp` options:

| Option | Default | Meaning |
|---|---|---|
| `--transport stdio` | `stdio` | Only stdio is implemented (no HTTP/SSE listener). |
| `--root DIR` | cwd | Allowed filesystem root for every tool path argument; repeatable. Relative `--root` values resolve against the server cwd. Roots must already exist. |
| `--allow-write` | off | Enables the 8 write tools. Without it they return a policy error (`isError=true`, exit 2). |
| `--timeout SECONDS` | `120` | Per-tool subprocess timeout; must be positive. On expiry the subprocess is killed and the envelope carries `timed_out: true`, `exit_code: 2`. |
| `--relink PATH` | auto | Trusted MHGUXX-Relink checkout passed to every tool (forwarded as global `--relink`). Auto-discovery (`MHGUXX_RELINK`, cwd, sibling) is used when omitted. Not confined by `--root`. |
| `--ports PATH` | auto | Trusted MHGUXX-Monster-Ports checkout forwarded as global `--ports`. Not confined by `--root`. |
| `--log-file FILE` | stderr | Append JSONL diagnostic events to `FILE` instead of writing human diagnostics to stderr. With `--log-file`, stderr stays empty on normal operation. |

Exit codes: `0` on EOF/clean shutdown, `2` for startup errors (bad `--root`, bad `--log-file`,
invalid option values; message on stderr, nothing on stdout), `130` on Ctrl-C.

`rmtool agent call` options: `TOOL` (required), `--args JSON`, `--args-file FILE` (mutually
exclusive; default `{}`), `--root DIR` (repeatable; default cwd), `--allow-write`, `--relink`,
`--ports`, `--json`. `--args-file` is read directly (it is a CLI convenience, not a tool
argument; it may live outside the roots). Exit codes: `0` ok, `1` tool failure with structured
result, `2` fatal/policy/usage (with `--json`, a full envelope is still printed to stdout; in
human mode the error goes to stderr).

## Connecting MCP clients

Run `rmtool agent config` on the machine that will run the server and copy its `mcpServers`
output into the client configuration. The generated entry has this shape:

```json
{
  "mcpServers": {
    "mhgu-rm-tools": {
      "command": "/path/to/python3",
      "args": [
        "-B", "-m", "rmtool", "mcp",
        "--root", "/absolute/workspace",
        "--relink", "/absolute/MHGUXX-Relink"
      ],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONPATH": "/path/to/MHGUXX-RM-Tools"
      }
    }
  }
}
```

- `--root` is always emitted as an absolute path (default: the cwd where `agent config` ran);
  `--relink`/`--ports` are included when given (absolute); `--allow-write` is added only when
  requested; `--timeout`/`--log-file` are added only when provided programmatically
  (`agent_config.config_data(..., timeout=, log_file=)`; the CLI flags are `--relink`, `--ports`,
  `--root`, `--allow-write`, `--python`).
- `command` defaults to the current interpreter (`sys.executable`); `--python EXE` overrides it.
- `env.PYTHONPATH` points at this checkout so `-m rmtool` works even when `rmtool` was not
  `pip install`ed and the client starts the server from an arbitrary cwd. It is harmless when
  `rmtool` is installed. `PYTHONUTF8=1` keeps output UTF-8 on Windows.
- The demo client and `agent call` additionally set `PYTHONIOENCODING=utf-8`.

### Codex

To print the [Codex MCP configuration](https://developers.openai.com/codex/mcp/) for this
checkout, run the following in the RM Tools directory.

```bash
python3 -B -m rmtool agent config --format codex --root /path/to/workspace --relink /path/to/MHGUXX-Relink
```

Review the two TOML tables for `mhgu-rm-tools`. Add them once to the intended `config.toml`,
replacing an existing entry for this server if present. The command only prints the snippet.
Keep machine-specific paths local. The default JSON output and the read-only defaults are unchanged.
For the `compat` tool, set `MHGUXX_COMPAT` to the absolute path of a trusted compatibility checkout
in the generated `[mcp_servers.mhgu-rm-tools.env]` table. Use TOML literal strings for Windows paths.

Check the entry with `codex mcp get mhgu-rm-tools`. In a fresh session, confirm that the tools
appear and run a read-only call on a staged module. The standalone client above also tests the
server without changing any Codex settings.

### Claude Desktop

Add the `mcpServers` entry to `claude_desktop_config.json` and restart Claude Desktop:

| OS | Path |
|---|---|
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json` |
| Linux | `~/.config/Claude/claude_desktop_config.json` |

Claude Desktop merges `env` over the inherited environment and treats the server as a local
stdio subprocess; `mhgu-rm-tools` becomes the server name shown in the tools/approval UI. The
`mcpServers` JSON shape is the standard one accepted by Claude Desktop; this repository's tests
exercise the same JSON-RPC handshake the client sends (`initialize` → `notifications/initialized`
→ `tools/list` → `tools/call`) but do not automate the Claude Desktop GUI.

### Cursor

Cursor uses the same `mcpServers` format in `.cursor/mcp.json` (project) or `~/.cursor/mcp.json`
(global). Paste the `agent config` output; Cursor lists the 29 tools under the `mhgu-rm-tools`
server and prompts for approval per tool call depending on your Cursor settings. Read-only tools
are safe to auto-approve; keep write tools behind manual approval.

### DeepSeek Harness (DSH)

DSH connects external MCP servers through the `@deepseek-ai/dsh-mcp-client` package (one entry
per server). From the installed package README: configure `serverName`, `transport: stdio`,
`command`, `args`, optional `env`, `cwd`; tools are exposed as
`mcp__<serverName>__<tool>` — with `serverName: mhgu-rm-tools` that is
`mcp__mhgu-rm-tools__check`, `mcp__mhgu-rm-tools__presets`, …; the server's `instructions` join
the model's system prompt as literal text; stdio negotiation starts a temporary probe process
before the serving process. A minimal configuration-only bundle entry (YAML) or profile entry:

```yaml
- id: mcp-mhgu-rm-tools
  name: '@deepseek-ai/dsh-mcp-client'
  config:
    serverName: mhgu-rm-tools
    transport: stdio
    command: /path/to/python3          # from `rmtool agent config` -> command
    args:                              # from `rmtool agent config` -> args
      - '-B'
      - '-m'
      - rmtool
      - mcp
      - '--root'
      - /absolute/workspace
      - '--relink'
      - /absolute/MHGUXX-Relink
    env:                               # from `rmtool agent config` -> env
      PYTHONUTF8: '1'
      PYTHONPATH: /path/to/MHGUXX-RM-Tools
    failOnStartupError: true           # optional: reject activation if the server cannot start
    toolCallTimeoutMs: 180000          # optional: > server --timeout (default 120000 ms)
```

Notes for DSH:

- DSH's MCP client selects the newest protocol it supports and falls back to supported legacy
  revisions; `rmtool mcp` negotiates to `2025-06-18` (it accepts `2025-03-26`/`2024-11-05` too and
  answers other requested revisions with `2025-06-18`). The server advertises only the `tools`
  capability; it does not implement resources, prompts, sampling or elicitation.
- DSH's default `toolCallTimeoutMs` is `60,000` — **below** the server's default `--timeout 120`
  seconds. Raise `toolCallTimeoutMs` (for example to `180000`) or lower the server `--timeout`
  for long-running calls such as a full `catalog` or `release`.
- The configuration fields above follow the installed `@deepseek-ai/dsh-mcp-client` README
  (checked 2026-12-31). A live DSH↔`rmtool mcp` session was **not** run from the `agent-mcp`
  worktree; the handshake tested here is the standard stdio MCP exchange shown in the evidence
  doc.
- DSH's MCP tool names use the `mcp__mhgu-rm-tools__` prefix; the `tools/call` name on the wire is
  the bare tool name (`check`, `presets`, …).

### Generic JSON-RPC client

Any client that can spawn a subprocess and exchange MCP messages works. `examples/agent/mcp_client.py`
is a complete stdlib example (spawn, handshake, framing, `tools/list`, `tools/call`, clean shutdown,
`--self-check`). A minimal newline-delimited exchange:

```
→ {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"my-agent","version":"1.0"}}}
← {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-06-18","capabilities":{"tools":{"listChanged":false}},"serverInfo":{"name":"mhgu-rm-tools","title":"MHGUXX-RM-Tools","version":"0.1.0"},"instructions":"MHGUXX-Relink Runtime Mods …"}}
→ {"jsonrpc":"2.0","method":"notifications/initialized"}
→ {"jsonrpc":"2.0","id":2,"method":"tools/list"}
← {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"doctor","title":"Environment doctor", …}]}}
→ {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"presets","arguments":{"id":"workflow-explain"}}}
← {"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"{ … pretty envelope … }"}],"structuredContent":{…},"isError":false}}
```

## Protocol details

- **Transport**: stdio. Client writes requests to the server's stdin; the server writes responses
  to stdout. stdout carries **only** JSON-RPC messages (one per line, or a `Content-Length` frame).
  Diagnostics (startup, `initialize`, `tool_call`, `rpc_error`, `parse_error`, `stop`, …) go to
  stderr by default or to a JSONL `--log-file` (`{"ts":"…Z","event":"…", …}` records).
- **JSON-RPC 2.0**: `{"jsonrpc":"2.0","id":<string|number>,"method":…,"params":…}`; responses echo
  `id`. Notifications (no `id`) never receive a response. Requests with `id: null` are treated as
  requests and answered with `id: null`.
- **Framing** — newline-delimited JSON is the default (MCP `2025-06-18` stdio transport): one
  compact JSON object per line. Older clients that send LSP-style `Content-Length: N\r\n\r\n<body>`
  frames are detected automatically; the server **mirrors the framing of each incoming message**
  (a framed request gets a framed response; a line request gets a line response), so a session
  can even mix both. Extra headers (e.g. `Content-Type`) and blank lines are tolerated.
  Framing errors (bad `Content-Length`, truncated body) stop the stream after a `-32700` error.
- **Protocol versions**: supported `2025-06-18` (default/latest), `2025-03-26`, `2024-11-05`.
  `initialize` echoes the requested version when supported, otherwise returns `2025-06-18`
  (per MCP version negotiation; clients then fall back to the returned version). The server does
  not require `initialize` before other methods, but clients should send it first as usual.
- **Capabilities**: `{"tools": {"listChanged": false}}`. No resources/prompts/logging/sampling/
  elicitation/completions capabilities and no server-initiated requests or notifications.
  `tools/list` returns all 29 tools in one page (no cursor/pagination; `listChanged=false`).
- **Methods**:

  | Method | Result |
  |---|---|
  | `initialize` | `{protocolVersion, capabilities:{tools:{listChanged:false}}, serverInfo:{name:"mhgu-rm-tools", title:"MHGUXX-RM-Tools", version:"0.1.0"}, instructions}` |
  | `notifications/initialized` | notification → no response (any notification method is ignored) |
  | `ping` | `{}` |
  | `tools/list` | `{tools:[{name, title, description, inputSchema, annotations}]}` (all 29; write tools are listed even without `--allow-write`, calling them is denied) |
  | `tools/call` | `{content:[{type:"text", text}], structuredContent:<envelope>, isError:<bool>}` |
  | anything else (request) | JSON-RPC error `-32601 Method not found` |
  | anything else (notification) | ignored |

- **`tools/call` params**: `{"name": "<tool>", "arguments": {…}}`; `arguments` may be omitted or
  `null` (treated as `{}`) and must otherwise be a JSON object. Unknown tools and schema
  violations are JSON-RPC errors (`-32602`), **not** tool results. Schema validation happens
  before the write-policy check; the tool registry uses a JSON-Schema subset (`type`, `enum`,
  `properties`, `required`, `additionalProperties:false`, `items`, `minItems`/`maxItems`,
  `minimum`/`maximum`, `minLength`/`maxLength`, `pattern`; `meta` values are free-form).
- **`tools/call` result**:
  - `structuredContent` is always the envelope described below.
  - `content[0]` is `{"type":"text","text": …}`. For normal results (`isError=false`) the text is
    the pretty-printed JSON envelope (capped at 200 000 characters; `structuredContent` is not
    truncated). For error results (`isError=true`) the text is the human error message (policy
    denial, fatal error, timeout, missing JSON) — the structured details remain in
    `structuredContent`.
  - `isError` follows the table below.
- **Error codes**: `-32700` parse error (invalid JSON / bad framing; `id: null`), `-32600` invalid
  request (non-object, missing/wrong `method`/`jsonrpc`), `-32601` unknown method, `-32602`
  invalid params (unknown tool, invalid arguments, malformed `initialize`/`tools/call` params),
  `-32603` internal error. After any JSON-RPC error the connection remains usable; a parse error
  does not close the server.
- **Log file events**: `start` (server, version, roots, allow_write, relink, ports, timeout,
  tools), `initialize` (requested/protocol/client), `notification`, `tool_call` (tool, ok,
  exit_code, is_error, duration_ms, error), `rpc_error` (method, code, error), `parse_error`,
  `framing_error`, `internal_error`, `stop` (messages, tool_calls). With `--log-file`, nothing is
  written to stderr on the happy path; startup failures still go to stderr (and the process exits
  2 before the protocol starts).

## Envelope, exit codes and `isError`

Every tool call (MCP `structuredContent`, or `rmtool agent call --json` stdout) produces:

| Field | Type | Presence | Meaning |
|---|---|---|---|
| `tool` | string | always | Tool name (`"?"` for usage errors before a tool is resolved). |
| `ok` | bool | always | `exit_code == 0`. |
| `exit_code` | int | always | Process exit code of the `rmtool` subprocess (`2` for policy/timeout/exec errors). |
| `result` | any | always | Parsed JSON stdout, or `null` when stdout was empty/invalid JSON or the call failed before running. |
| `stdout` | string | only when stdout was not valid JSON | Raw stdout, capped at 8000 chars (`… [truncated N chars]`). Not included when `result` parsed successfully (keeps the envelope compact). |
| `stderr` | string | when non-empty | Raw stderr, capped at 8000 chars. |
| `error` | string | on policy/fatal/no-JSON/timeout/exec errors | One human-readable message (first `errors[]`/`error` from the JSON result, else the first stderr lines without the `rmtool: error: ` prefix). Absent for normal findings and for exit-1 structured failures such as upstream `new`/`pack` errors and `release` output-exists. |
| `warnings` | string[] | optional | From `result.warnings` when present; otherwise from non-empty stderr lines on exit 0. Capped (20 items × 500 chars). |
| `timed_out` | bool | only on timeout | `true` alongside `error: "tool timed out after Ns"`. |
| `duration_ms` | int | always | Wall-clock duration of the call (including subprocess start; includes any preflight probe for `ci_init`). |

Classification (the single source of truth is `agent.envelope_is_error` / `agent.call_exit_code`):

| Condition | `isError` (MCP) | `agent call` exit | Notes |
|---|---|---|---|
| `ok=true` and JSON result | false | 0 | Normal success. |
| `exit_code=1` and JSON result | **false** | 1 | Findings/review failure: `check`/`audit`/`deps`/`load_plan`/`log_review`/`compat`/`universal`/`locale_report`/`index_verify`/`release` problems, `explain --check`, `api` no match, `new` target-exists (upstream exit 1 with `--json` wrapper), `pack` upstream exit 1, `install` verification failure. `error` is absent; read `result.errors` / `result.ok`. |
| `error` set (policy denial, outside root, timeout, exec error, no JSON, exit ≥ 2) | **true** | 2 | Includes exit-1-without-JSON and exit-0-without-JSON. |
| `exit_code ≥ 2` with JSON result | **true** | 2 | Fatal tool error (e.g. `content new` validation error, `release` output exists, `ci_init` workflow exists, `batch` invalid spec, `index_verify` missing index): `result` carries the tool's error payload and `error` the extracted message. |
| `exit_code` not in {0,1} | **true** | 2 | Any other non-zero exit. |

`agent call` exits: `0` ok, `1` tool failure with structured result (`exit_code=1` and JSON result),
`2` fatal/policy/usage/no-JSON. Unknown tool, invalid arguments, non-object arguments, invalid
`--args`/`--args-file` JSON, bad `--root`, missing `--allow-write` usage, etc. are `agent call`
usage/policy errors: exit 2; with `--json` an envelope `{tool, ok:false, exit_code:2, result:null,
error:"…"}` is printed to stdout, in human mode the message goes to stderr.

Status of a write tool can be `ok=false, exit_code=1, isError=false` (upstream `new`/`pack`/`install`
failures) — inspect `result.errors`/`result.ok`, then `agent call` exits 1. Everything with an
`error` field or `exit_code ≥ 2` is `isError=true` / exit 2.

## Security model

### Roots

- `--root DIR` is repeatable and defaults to the process cwd (for the server: the cwd the client
  spawned it in; for `agent call`/`agent config`: the cwd of that command). Each root must exist
  and be a directory; roots are resolved to absolute paths (symlinks in the root path itself are
  resolved).
- Every tool path argument is declared in the registry and resolved before the command is built:
  relative paths resolve against the **first** `--root`; absolute paths are used as-is; then
  `Path.resolve(strict=False)` resolves symlinks and `..`, and the result must be inside a root
  (`os.path.commonpath` compare after `normcase`, so Windows drive letters and case differences
  are handled; a different drive is denied).
- Path arguments are passed to the CLI as **absolute** paths, so the tool subprocess's cwd
  (the server cwd) cannot change their meaning. Relative paths in examples are relative to the
  first `--root`, not to the server cwd.
- Confinement applies to **read and write** arguments and to path-like non-mod inputs: `mod`,
  `target`, `siblings`, `mods[]`, `paths[]`, `dir`, `index`, `pub`, `sig`, `key`, `sign_key`,
  `sig_out`, `key`, `hmac_key`, `index_sig`, `spec_path`, `moves_file`, `hunter_arts_file`,
  `amulet_file`, `assets_dir`, `dest`, `out`. Files that do not exist yet are resolved through
  their existing parents (`strict=False`), so creating a new output inside a root works while a
  symlinked parent pointing outside is denied.
- Symlink escapes are denied for reads and writes. Example: `check` on a root-level symlink
  `escape-link → /outside/mod` returns `path outside allowed roots: mod='escape-link' resolved to
  /outside/mod`. `new` with `force=true` resolves the target and refuses to remove a symlink whose
  target is outside the roots; it never deletes outside the roots.
- **Derived outputs** that the CLI would otherwise create relative to the process cwd are made
  explicit and confined: `release` passes `--out <first root>/dist` when `out` is omitted;
  `install` passes `--dest <first root>/runtime_mods`; `pack` passes `-o <mod>/out.rmod`;
  `new` and `content_new` require `dest`; `content_batch` requires `out`; `coexist`/`list` default
  to the first root instead of `.`; `ci_init` without `out` probes `ci init --dry-run --json` and
  denies the call when the derived git-repository workflow path is outside the roots (pass
  `out` inside a root, or make the repository root a root).
- `--relink`, `--ports` and `--log-file` are **operator** options (trusted launcher input), not
  tool arguments and not confined by `--root`: real checkouts commonly live in a sibling
  directory, and the log file is chosen by the operator. A tool call cannot change them.

### Write gate and destructive operations

- `--allow-write` is required for all 8 write tools; read-only tools are never affected. The
  denial is returned as a tool result (`isError=true`, `exit_code=2`, `result=null`, error
  `policy denied: '<tool>' is a write tool; restart with --allow-write to enable write tools`)
  rather than a JSON-RPC error, so clients see a structured policy failure.
- `new.force=true` is implemented in the agent layer: it removes an existing `<dest>/<mod_id>`
  (directory/file/symlink inside a root) before calling `rmtool new`, because `rmtool new` /
  the upstream templates never overwrite. `dest` is required and `mod_id` must match
  `(?!\.{1,2}$)(?!.*\.$)[A-Za-z0-9._-]{1,48}` (no separators, no `.`/`..`, no trailing dot), so the
  target is always a direct child of a confined `dest`.
- `release.force`, `index.force`, `ci_init.force`, `pack.force`, `install.force` are forwarded to
  the existing rmtool semantics (overwrite/remove existing outputs/targets). Without `force`,
  existing outputs are refused (`release`/`index`/`ci_init` fatal exit 2; `install` exit 1
  structured). `content_new` / `content_batch` never overwrite an existing mod directory.
- Annotations: read-only tools have `readOnlyHint=true, destructiveHint=false,
  idempotentHint=true, openWorldHint=false`. Write tools have `readOnlyHint=false`; `new`,
  `release`, `index`, `ci_init`, `pack`, `install` have `destructiveHint=true` (force/overwrite
  possible), `content_new`/`content_batch` have `destructiveHint=false`. Only `pack` is marked
  `idempotentHint=true` among write tools (re-packing identical inputs overwrites with identical
  bytes); the rest are `false`. `openWorldHint=false` for every tool: no network, no external
  services, no game process.

### Execution

- No shell. The subprocess argv is `[sys.executable, "-B", "-m", "rmtool", (--relink …),
  (--ports …), *mapped_args, "--json"]`; arguments are passed as an argv list (mod ids, names,
  metadata and paths are never interpolated into a shell command).
- Environment: inherited env plus `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, and `PYTHONPATH`
  prefixed with this repository root (so `-m rmtool` resolves to this checkout). Subprocess cwd
  is the server/CLI cwd (the client's spawned cwd); all path arguments are absolute after
  policy resolution.
- Timeout: `--timeout` (default 120 s) applies to every `rmtool` subprocess. On expiry the
  process is killed (`subprocess.run` timeout); the envelope gets `timed_out: true`,
  `exit_code: 2`, `error: "tool timed out after Ns"`, and `isError=true`. On Windows the direct
  `rmtool` child is terminated; a grandchild upstream SDK script is expected to exit on its own
  shortly after (no job-object process-tree kill).
- Output capture: stdout/stderr are captured as UTF-8 (`errors="replace"`), parsed as JSON;
  raw stdout/stderr in the envelope are capped at 8000 characters, `content[0].text` at 200 000,
  `warnings` at 20 × 500. `structuredContent.result` is the full parsed JSON (e.g. a full
  `catalog` can be large — pass `sections` to keep it small).
- What tools may touch: `inspect`/`check`/`audit`/`deps`/`load_plan`/`motion_review`/`log_review`/`compat`/`universal`/`locale_report`/`coexist`/
  `release_review` read the workspace and (for check/audit/release) run upstream SDK scripts from
  the trusted `--relink` checkout; `new`/`content_*`/`release`/`index`/`pack`/`install` write only
  inside the roots (plus `--out`/`--dest` confined as above); `ci_init` writes the workflow path
  confined as above; `pack`/`install`/`release` run `rmod_pack.py` from the trusted checkout;
  `ci_init` runs no Relink tool. No tool reads game data, touches saves, starts the game or uses
  the network. `inspect` never executes mod code.

### Trust boundaries and approvals

- The server is a local stdio child of the MCP client; there is no network listener, TLS, auth,
  OAuth or multi-user isolation. Anyone who can spawn the process with `--allow-write` can write
  inside the roots; treat `--allow-write` as a capability grant.
- MCP clients decide when to ask the human. Keep write tools behind manual approval; the server
  cannot see the human and never prompts.
- `--relink` is trusted code: `rmtool` executes `rmod_check.py`/`rmod_audit.py`/`rmod_pack.py`/
  `rmod_new.py`/`rmod_list.py` from that checkout as subprocesses (as the existing CLI always
  has). Only point `--relink` at a checkout you trust. The roots/workspace content is treated as
  data (mod.ini, Lua, WASM, JSON specs are parsed/read, not executed), but `content new`/`batch`
  run upstream `rmod_check` on generated mods and `release`/`pack` run upstream pack/verify.
- Agents can still exfiltrate data they read from tools through their own model channel; this
  interface is not a data-loss-prevention boundary.

## Tool reference

All tools: `additionalProperties: false`; unknown keys are rejected (`-32602`). Path arguments
are confined as described above. "Relink" = the tool needs a resolved MHGUXX-Relink checkout
(`--relink`/`MHGUXX_RELINK`/cwd/sibling); tools without Relink work offline. Examples assume the
server/CLI already has `--root <workspace>` and `--relink <checkout>`; output envelopes are shown
abbreviated. Authoritative schemas: `rmtool agent manifest --json` → `tools[].inputSchema` and
`rmtool mcp` → `tools/list`.

`rmtool agent call <tool> --args '<JSON>' --json` is equivalent to MCP `tools/call`; add
`--allow-write` for write tools. Non-`--json` `agent call` prints a human summary and pretty
result.

### Read-only tools (21)

#### `doctor`

Environment doctor. **Args**: none. **CLI**: `rmtool doctor --json`. Checks Python ≥ 3.9,
git/rustc/cargo/clang/wamrc, rust targets, Relink checkout/version/SDK tools/docs, optional
Monster-Ports. Works without Relink (a missing checkout is an error check → exit 1 with JSON).
**Example**: `agent call doctor --json` → `result.ok=true/false`, `result.checks[]` (group/name/
status/detail); exit 0 clean, 1 errors (still `isError=false`).

#### `info`

Relink/Ports info. **Args**: none. **CLI**: `rmtool info --json`. Needs Relink (fatal exit 2 with
no JSON if missing → `error` set). `result`: `{tool, relink:{root, version, tools, api:{files,
lines, docs, doc_lines}}, ports: null|{root, version, tools}}`.

#### `catalog`

Machine-readable RM API catalog. **Args**: `sections?`: array of
`hooks|events|exports|wasm_imports|lua_api|manifest|content_fields` (min 1; default all).
**CLI**: `rmtool catalog [sections…] --json`. Large when all sections are requested; pass
`sections` to keep results small. Exit 0, or 2 fatal for unknown section (schema enum already
rejects unknown values with `-32602`; only applicable when invoked via CLI).

#### `api`

Search RM API docs/SDK/examples. **Args**: `query` (required string; whitespace-separated terms
must all match; empty string lists API doc headings), `section?` (`docs`, `sdk`, `examples`,
`all`, or a relative path prefix such as `docs/RUNTIME-MODS-API.md` or `sdk/runtime-mod/lib`),
`limit?` (1..500, default 80). **CLI**: `rmtool api [--limit N] [--section X] QUERY --json`.
`result`: `{tool, query, count, matches:[{file, line, text}], section?}` (`section` echoed only
when provided). Exit 0 when matches exist, 1 with JSON when none (`isError=false`), 2 fatal for
missing Relink. `limit` applies to matches *within* `section`.

#### `check`

Static mod check. **Args**: `mod` (required path: mod dir or its `mod.ini`). **CLI**:
`rmtool check MOD --json`. Runs upstream `rmod_check.py`; `result`: `{tool, command:"check", ok,
returncode, targets, results:[{target, errors[], warnings[], hints[]}], stdout, stderr}`. Exit 0
clean, 1 findings (`isError=false`), 2 fatal (missing Relink, etc. — no JSON).

#### `inspect`

Static inspection. **Args**: `mod` (required path). **CLI**: `rmtool inspect MOD --json`.
Manifest + WASM imports/exports, native format/symbols or Lua entry; never executes mod code.
Exit 0 when `result.ok=true`, 1 when inspection finds problems (`isError=false`), 2 fatal.

#### `audit`

Risk audit. **Args**: `mod` (required path). **CLI**: `rmtool audit MOD --json`. Upstream
`rmod_audit.py` JSON array: `[{dir, id, version, kind, api, game, risk, errors, warnings, hits,
files}]`. Exit 0 low/medium, 1 when the upstream audit reports errors or exits 1
(`isError=false`), 2 fatal.

#### `explain`

Explain errors/topics. **Args**: `list?` (bool), `query?` (array of strings), `check?` (path: run
check on this mod and explain each error/warning). **CLI**: `rmtool explain [query…] [--list]
[--check MOD] --json`. Modes: `list=true` → `{tool, topics:[…]}` (exit 0); `query` → `{tool,
query, matches:[{id, title, patterns, cause, fix, see, score?}]}` (exit 0; **no match → fatal
exit 2, stderr only, no JSON** → envelope `error` + `isError=true`); `check` → `{tool, command:
"explain", mode:"check", ok, returncode, targets, results:[{target, errors:[…], warnings:[…]}],
stdout, stderr}` with topics embedded; exit follows `rmod_check` (0/1, 1 is `isError=false`).
If both `check` and `list`/`query` are given, `check` mode wins.

#### `deps`

Dependency analysis. **Args**: `target` (required path: mod dir/mod.ini or a directory of
sibling mods), `siblings?` (path; default: parent of a mod dir, else target). **CLI**: `rmtool
deps TARGET [--siblings DIR] --json`. Read-only (mod.ini/enabled.txt only). `result`: report with
`ok`, `mods`, `aliases`, `edges`, `conflicts`, `soft_conflicts`, `advisories`, `order`,
`load_order`, `cycles`, `issues`, `errors`, `warnings`. Exit 0 ok, 1 problems (`isError=false`),
2 fatal (`DepsError`: missing target, no mods, etc. — stderr only, no JSON → `error` set).

#### `load_plan`

Load plan. **Args**: `mods` (required array of paths, min 1: mod dirs and/or a mods root),
`siblings?` (path: an additional mods root appended to the roots when not already listed).
**CLI**: `rmtool load-plan ROOT… --json` (note the CLI spelling `load-plan`; the tool name is
`load_plan`). Read-only. `result`: `{ok, mods, aliases, edges, order, advisories, problems}`.
Exit 0 ok, 1 blocking problems (`isError=false`), 2 fatal (bad root → stderr only).

#### `motion_review`

Read-only. Supply a local `trace` CSV and a numeric `slot`. Optional `baseline` takes another CSV. `window_ms` defaults to 400. See [motion review](MOTION-REVIEW.md) for sampling and coverage.

#### `log_review`

Read one Relink run. Supply `log` (required path) and optionally `baseline` (another log path).
Both are confined to the configured roots. No SDK or write access is needed.

```sh
python -m rmtool agent call log_review --root . --args '{"log":"mixed.log","baseline":"solo.log"}' --json
```

The equivalent CLI is `rmtool log-review mixed.log --baseline solo.log --json`.
The report contains `loads`, `exits`, `writes`, `runtime_errors`, `problems` and `warnings`.
Exit markers retain their line numbers in order. Relink can log code 0 before its shutdown
handlers finish. A subsequent fatal message or abnormal status remains a finding. Code 31
indicates a planned restart. An empty `exits` list gives no evidence of normal shutdown.
Check the process return code independently.
Comparison adds `baseline_count` to each runtime error and a `baseline_only` list.
It requires two distinct logs with one successful RM load summary each. A matching
error still returns exit 1 with `isError=false`, `ok=false`. Keep logs and reports local
as they may contain personal information. See [runtime preflight](AUTHORING.md).

#### `compat`

Set `MHGUXX_COMPAT` to an **absolute path** to a trusted MHGUXX-Mod-Compatibility checkout
in the server environment. Its `tools/compat.py` runs under the same Python interpreter
(Python 3.10+ for the registry). The client supplies a nonempty `mods` array of published IDs.
The MCP tool cannot choose the checkout or a script. Installed profiles, captures and order
comparisons remain available via the CLI. Unknown IDs require separate review against team
reservations. A clean report for published versions does not certify a development build.

```sh
MHGUXX_COMPAT=/path/to/MHGUXX-Mod-Compatibility python -m rmtool agent call compat --args '{"mods":["rise-db","gu-levels"]}' --json
```

#### `universal`

Check a single native mod in a dedicated `stage` under an allowed root. Optional `resources`
are exact keys relative to that stage, such as `runtime_mods/example/icon.png`. The check
reads both library headers and never runs those libraries. Only the CLI can create a ZIP.

```sh
python -m rmtool agent call universal --root . --args '{"stage":"stage","resources":["runtime_mods/example/icon.png"]}' --json
```

#### `locale_report`

Locale comparison. **Args**: `mod` (required path), `ref?` (two-letter language, default `en`),
`langs?` (array of two-letter expected language codes; default: languages present on disk).
**CLI**: `rmtool locale report MOD [--ref LANG] [--langs en,zh] --json`. `result`: `{mod,
reference, languages, files:{lang:{keys, missing, extra, empty, duplicates, parse_errors}},
missing_languages, warnings, errors, ok, …}`. Exit 0 clean, 1 issues (`isError=false`), 2 fatal
(`LocaleError` → JSON `{ok:false, errors:[…]}` with exit 2 → `isError=true`).

#### `templates`

Starter template gallery. **Args**: `kind?` (`lua|native|wasm`). **CLI**: `rmtool templates
[--kind K] --json`. `result`: `{sdk, templates:[{name, kind, description, description_zh,
available, missing, sources}]}`. Exit 0 even when templates are unavailable (`available:false`
lists the missing SDK inputs). Needs Relink (exit 2 fatal if missing).

#### `presets`

Curated preset/snippet library. **Args**: `id?` (preset id). **CLI**: no `id` → `rmtool preset
list --json`; with `id` → `rmtool preset show ID --json`. No Relink needed. `result`:
`{tool, command:"preset", action:"list", count, presets:[{id, title, category, summary, tags}]}`
or `{…, action:"show", preset:{id, title, category, summary, body, notes, …}}`. Unknown `id` →
fatal exit 2, stderr only (no JSON) → `error` + `isError=true`.

#### `release_review`

Read-only release review. **Args**: `mod` (required path), `siblings?` (path). **CLI**: `rmtool
release MOD --report-only [--siblings DIR] --json`. Runs check/audit/inspect/locale/deps; **writes
nothing** (no `dist/`, no archive, no reports — verified by test). `result`: `{tool, command:
"release", ok, mode:"report", mod, checks:{check, audit, inspect, locale, deps}, archive:null,
errors, warnings, manual_checklist}`. Exit 0 ready, 1 blocking issues (`isError=false`), 2 fatal.

#### `index_verify`

Verify a detached Ed25519 index signature. **Args**: `index` (required path), `pub` (required
path to public key PEM), `sig?` (path; default `<index>.sig`, i.e. `index.json.sig`). **CLI**:
`rmtool index-verify INDEX --pub PUB [--sig SIG] --json`. Verified over the exact index bytes;
needs `cryptography` (fatal exit 2 if missing). `result`: `{tool, command:"index-verify", ok,
mode, index:{path, sha256, size, count}, signature:{path, algorithm, verified}, public_key,
errors, warnings}`. Exit 0 valid, 1 verification failure with JSON (`isError=false`; includes
missing/malformed signature, bad key, mismatch, invalid index, missing public-key **file**),
2 fatal (missing index, missing `--pub` option — no JSON → `error` + `isError=true`).

#### `coexist`

Forge/RM coexistence scan. **Args**: `paths?` (array of paths, min 1; default: the first
`--root`). **CLI**: `rmtool coexist [paths…] --json`. Read-only, never writes/executes. `result`:
report with `{ok, roots, rm:{dirs, mods, …}, forge:{…}, both_present, warnings, errors, …}`.
Exit 0 when the scan completes (even with both present), 2 for missing/invalid/unreadable roots
(with JSON error report; `isError=true` because exit 2). Default covers the first root, never
the process cwd.

#### `list`

List installed mods. **Args**: `dir?` (path; default: the first `--root`). **CLI**: `rmtool list
[dir] --json` (upstream `rmod_list.py`). `result`: upstream JSON (the fake/real upstream returns
an object with a `mods` list; shape is upstream-defined). Exit follows upstream (0; `--check` is
not exposed by the tool). Needs Relink.

### Write tools (8) — require `--allow-write`

Write tools are listed in `tools/list` even without `--allow-write`; calling one returns
`isError=true`, `exit_code=2`, `result=null`, error `policy denied: '<tool>' is a write tool;
restart with --allow-write to enable write tools`. Confirm with the user before calling.

#### `new`

Scaffold a mod. **Args**: `mod_id` (required; safe single-directory id), `dest` (required path:
mod is created at `<dest>/<mod_id>`), `template?` (one of the `templates` names), `kind?`
(`lua|native|wasm`; `rmtool new --kind` delegates to `rmod_new.py`), `name?`, `author?`,
`description?`, `force?` (bool; agent-layer removal of an existing `<dest>/<mod_id>` before
scaffolding). When neither `template` nor `kind` is given, the tool defaults to `--kind lua` so
both stay optional in the schema. **CLI**: `rmtool new MOD_ID [--template NAME | --kind K]
--dest DIR [--name …] [--author …] [--description …]` (with `--json` added by the runner).
`result` (additive `rmtool new --json`): `{tool, command:"new", ok, returncode, mod_id, dest,
template, output?, stderr?, errors?}`. Exit 0 ok, 1 upstream failure (`ok=false, errors:[…]`,
`isError=false`, `agent call` exit 1, e.g. target already exists), 2 fatal (missing Relink,
missing template inputs, template errors; the `--json` wrapper emits an error payload →
`result` present with `{ok:false, errors:[…]}`, `error` set, `isError=true`). Unknown
`template`/`kind` enum values are rejected earlier as invalid arguments (`-32602`/usage exit 2).
`dest` and `mod_id` are validated before anything runs; `force` never deletes outside the roots.

**Example**: `agent call new --args '{"mod_id":"scaffold","dest":"mods","template":"lua","name":"Scaffold"}' --allow-write --json`

#### `content_new`

Build one Lua content mod. **Args**: `mod_id` (required), `dest` (required path), `type`
(required: `item|armor|weapon|style|quest|map|monster|recipe|amulet|effect_preset|trait_preset|
town`), plus builder flags mirroring `rmtool content new`:

| Group | Arguments |
|---|---|
| Common | `name?`, `name_locale?` (object `{lang: text}`), `description?`, `description_locale?` (object), `content_key?`, `mod_name?`, `author?`, `mod_description?` |
| item | `native_id?` (2991..65534), `icon_type?`, `rarity?`, `sell_price?`, `max_carry?` |
| armor | `native_id?` (1287..65535), `part?` (0..4), `model_id?`, `price?`, `defense?` (`"12"` or `"12,14,16"`), `rarity?`, `shop?` (bool → `--shop`/`--no-shop`), `effects?[]`, `traits?[]` |
| weapon | `native_id?` (256..65535), `weapon_kind?` (alias, default `gs`), `attack?`, `kire_type?`, `kire_level?`, `slots?`, `affinity?`, `defense?`, `rarity?`, `price?`, `effects?[]`, `traits?[]` |
| style | `base?` (`guild|striker|alchemy|aerial|adept|valor`, `0..5`, or `""` to omit), `kinds?` (`"gs"`, `"gs,ls"`, or `""` for all), `art_slots?`, `arts?` (`"1,2"`), `style_id?`, `custom?`, `controller?` (`stock|swap_x_a|registered`), `controller_input?` (`stock|swap_x_a`), `moves_file?`, `hunter_arts_file?`, `motion_banks?`, `sync?` |
| metadata/native quest·map·monster·recipe | `native?` (bool; native map/quest row), `native_id?` (native map id 28..99), `areas?`, `map_names?` (9 strings), `quest_id?`, `category?`, `star?`, `group?` (`"0,0,0"`), `unlock?` (`always|locked|mirror:ID`), `required_species?[]`, `required_map?`, `player_start_area?`, `prowler?`, `content_id?` (0x100..0xffff; integer), `meta?` (object; values JSON-encoded). `content_id`/`meta` are only valid for quest/map/monster/recipe (and native rows); item/armor/weapon/style/amulet/preset/town reject them with exit 2. |
| amulet | `amulet_file?` (JSON bundle file, required for `amulet`) |
| effect_preset / trait_preset | `template?` xor `preset?`, `params?` (object) |
| town | `key?` (1..31 `[a-z0-9_-]`), `carrier?` (1..4), `npc?`, `assets_dir?` (pre-check only) |

`meta` values are JSON-encoded before `--meta KEY=VALUE` (strings stay strings, numbers/booleans/
arrays/objects keep their type); `name_locale`/`description_locale` become repeated
`--name-locale LANG=TEXT`/`--description-locale`. `--id` is exposed as `native_id` (not `id`).
**CLI**: `rmtool content new MOD_ID --type TYPE --dest DIR …` (additive `--json`).
`result` (additive `rmtool content new --json`): `{tool, command:"content", action:"new", ok,
returncode, mod_id, type, dest, output?, stderr?, errors?}`; `output` includes the builder
summary and the upstream `rmod_check` output. Exit 0 ok; 2 on validation errors (`result.ok=false,
result.errors:[…]`, `error` set, `isError=true`, `agent call` exit 2) or missing Relink; 1 only
if the generated mod fails `rmod_check` (structured, `isError=false`). Never overwrites an
existing `<dest>/<mod_id>`.

**Examples**:
```json
{"mod_id":"item-mod","dest":"mods","type":"item","native_id":5301,"name":"Seal of Test",
 "name_locale":{"en":"Seal of Test","zh":"测试护符"},"rarity":3}
```
```json
{"mod_id":"style-mod","dest":"mods","type":"style","name":"Valor LS","base":"valor",
 "kinds":"ls","style_id":42}
```

#### `content_batch`

Build one content mod from a JSON batch spec. **Args**: `spec_path` (required path to a UTF-8
JSON file `{mod_id, entries:[…]}`), `out` (required path: parent directory; mod at
`<out>/<mod_id>`), `assets_dir?` (path: town archive pre-check only). **CLI**: `rmtool content
batch SPEC --out DIR [--assets-dir DIR] --json` (native JSON already). `result`: batch report
`{ok, output, entries, check:{stdout, stderr, returncode, ok?, …}, assets?, …}`. Exit 0 ok, 1
when the generated mod fails `rmod_check` (`isError=false`), 2 fatal (bad/missing spec, missing
Relink; batch emits `{ok:false, error}` JSON → `error` set, `isError=true`). Never overwrites an
existing mod directory.

**Example**: `agent call content_batch --args '{"spec_path":"specs/kit.json","out":"mods"}' --allow-write --json`

#### `release`

Release pipeline. **Args**: `mod` (required path), `out?` (path; default `<first root>/dist`),
`archive?` (bool: deterministic `<out>/<id>-<version>-release.zip` bundle + `SHA256SUMS`),
`archive_name?` (plain file name inside `out`, pattern `^[A-Za-z0-9][A-Za-z0-9._-]*$`, requires
`archive`), `with_index?` (bool: `<out>/index.json`; signed with `key`/`pub`), `key?` (Ed25519
private key PEM), `pub?` (Ed25519 public key PEM; requires `key`), `siblings?` (path), `force?`
(bool: overwrite existing archive/reports/index/bundle). `report_only` is **not** exposed (use
`release_review`). **CLI**: `rmtool release MOD --out DIR [--archive] [--archive-name NAME]
[--with-index] [--key K --pub P] [--siblings DIR] [--force] --json`.
`result`: full release report `{tool, command:"release", ok, mode:"pack", mod, checks, archive:
{path, sha256, size, signed, verified}, errors, warnings, bundle:null|{path, sha256, size,
entries, …}, index:null|{path, count, entries, signature:null|{path, alg, signed}, …},
manual_checklist}`. Exit 0 ok; 1 validation/verify/index failure with JSON
(`isError=false`); 2 fatal **without JSON** (`result:null`, `error` extracted from stderr,
`isError=true`): existing outputs without `force` (refused before any upstream tool runs; pass
`force=true`), bad flag combinations (`--archive`/`--archive-name`/`--with-index` with
`--report-only`), missing Relink, missing key files, bad `--out`. Signing the
index (`--with-index --key`) uses real Ed25519 (`cryptography`); the archive signature is
produced and verified by upstream `rmod_pack.py`. If `key` is given without `pub`, the archive is
signed but not independently verified (warning in `result.warnings`).

**Example**: `agent call release --args '{"mod":"mods/demo-mod","out":"release-signed","archive":true,"with_index":true,"key":"keys/ed25519.key","pub":"keys/ed25519.pub"}' --allow-write --json`

#### `index`

Build and optionally sign an index. **Args**: `dir` (required path: directory of `*.rmod`),
`out?` (path; default `<dir>/index.json`), `sign_key?` (Ed25519 private key PEM; writes detached
signature `<out>.sig`), `sig_out?` (path; default `<out>.sig`; only with `sign_key`), `key?`
(HMAC key file; verify HMAC-signed archives), `pub?` (Ed25519 public key PEM; verify signed
archives; exclusive with `key`), `force?` (overwrite existing index/signature; removes a stale
sibling signature when not signing). **CLI**: `rmtool index DIR [--out FILE] [--sign-key K]
[--sig-out FILE] [--key K | --pub P] [--force] --json`. `result`: `{tool, command:"index", ok,
returncode, dir, out, entries:[{id, version, file, sha256, size, signed, signature, …}], count,
skipped, signature:null|{path, alg:"ed25519", signed:true}, stdout, stderr, errors, warnings}`.
Exit 0 ok; 1 skipped/invalid archives or invalid index output
(`isError=false`); 2 fatal **with a JSON error payload** (`result` present, `error` extracted,
`isError=true`): existing index/signature without `force`, missing Relink, bad `--key`/`--pub`
combination, signing failures (including missing `cryptography` for `sign_key`); inspect
`result.errors`.

#### `ci_init`

Generate GitHub Actions CI. **Args**: `mod` (required path: mod dir or its `mod.ini`), `out?`
(path; default `<repo root>/.github/workflows/rm-mod.yml`; relative `out` resolves against the
repo root), `relink_ref?` (default `master`), `mod_path?` (repo-relative mod path; required
outside git), `sign?` (bool; executable Ed25519 signing workflow using `RM_SIGNING_KEY_B64` /
`RM_PUBLIC_KEY_B64`), `force?` (overwrite existing workflow), `dry_run?` (print YAML, write
nothing). **CLI**: `rmtool ci init MOD [--out PATH] [--relink-ref REF] [--mod-path REL]
[--sign] [--force] [--dry-run] --json`. No Relink needed. `result`: `{tool, command:"ci",
ok, mode:"init", path, mod_path, workflow, written, relink_ref, sign, secrets:[…]}` (on error:
`{tool, command:"ci", ok:false, mode:"init", path:null, error, errors:[…], …}`). Exit 0 ok;
2 fatal **with a JSON error payload** (`result` present, `error` set, `isError=true`): invalid
`--relink-ref`/`--mod-path`/layout errors, existing workflow without `force` (pass `force=true`),
and `ci init` errors such as "not inside a git repository" when `mod_path` is omitted. **Policy
preflight**: when `out` is omitted and `dry_run` is false, the agent layer probes
`ci init --dry-run --json` and denies the call (`policy denied: … outside allowed roots …; pass
out=... inside a --root`) if the derived workflow path would be outside the roots (e.g. the git
repository root is above the configured `--root`).

**Example**: `agent call ci_init --args '{"mod":"mods/demo-mod","out":"out/rm-mod.yml","mod_path":".","sign":true}' --allow-write --json`

#### `pack`

Pack/sign an archive via upstream `rmod_pack.py pack`. **Args**: `mod` (required path), `out?`
(path; default `<mod>/out.rmod`; passed as `-o`), `key?` (Ed25519 private key PEM → `--ed25519-key`),
`pub?` (Ed25519 public key PEM → `--ed25519-pub`, forwarded; verification is done by
`release`/`install`/upstream `pack verify`), `hmac_key?` (legacy HMAC shared-secret key file →
`--key`; local/offline only), `force?` (bool → `--force`). **CLI**: `rmtool pack pack MOD -o OUT
[--ed25519-key K] [--ed25519-pub P] [--key HMAC] [--force]` with additive `--json` (the agent
always adds it): the runner captures upstream output and emits `{tool, command:"pack", ok,
returncode, stdout, stderr, errors?}` (no raw passthrough in `--json` mode). Exit 0 ok; 1 upstream
pack failure (`ok=false`, `errors` extracted from stderr, `isError=false`, `agent call` exit 1);
2 fatal **with a JSON error payload** (`result` present, `error` extracted, `isError=true`):
missing Relink and upstream `die(..., 2)` cases (e.g. `mod` is not a directory); `result.stdout`/
`result.stderr` keep the upstream text. Without `--json`, `rmtool pack` still passes everything
through to `rmod_pack.py` unchanged.

**Example**: `agent call pack --args '{"mod":"mods/demo-mod","out":"dist/demo-mod-1.0.0.rmod","key":"keys/ed25519.key"}' --allow-write --json`

#### `install`

Install from an index. **Args**: `index` (required path to `index.json`), `mod_id` (required safe
id), `dest?` (path; default `<first root>/runtime_mods`), `index_sig?` (path: detached Ed25519
index signature), `pub?` (path: Ed25519 public key PEM; verifies archives and, with `index_sig`,
the index signature; exclusive with `key`), `key?` (path: HMAC key file; exclusive with `pub`),
`force?` (bool: overwrite an existing target directory), `dry_run?` (bool: verify only, write
nothing). **CLI**: `rmtool install INDEX ID --dest DIR [--index-sig FILE] [--pub P | --key K]
[--force] [--dry-run] --json`. `result`: `{tool, command:"install", ok, mode:"dry-run"|"install",
index:{…}, index_dir, index_signature, mod_id, dest, target, already_exists, archive:{…},
installed, verified, check:{ok, returncode, errors, warnings, …}, stdout, stderr, errors,
warnings}`. Exit 0 ok; 1 structured failure (missing/unsafe archive, sha256/signature/index-sig
verification failure, target exists without `force`, installed target fails `rmod_check`;
`isError=false`); 2 fatal **with a JSON error payload** (`result` present, `error` set, `isError=true`):
missing Relink, bad args, existing target that is not a directory, etc. `dry_run` returns `mode:"dry-run"`,
`installed:false`, and leaves the filesystem untouched.

**Example**: `agent call install --args '{"index":"dist/index.json","mod_id":"demo-mod","dest":"installed","dry_run":true}' --allow-write --json`

## Error handling and troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `policy denied: '<tool>' is a write tool; restart with --allow-write to enable write tools` | Start `rmtool mcp`/`agent call` with `--allow-write` (and have the user approve the write). |
| `policy denied: path outside allowed roots: <arg>='<value>' resolved to <abs> (allowed roots: …)` | The path is outside every `--root`. Use a path inside a root, or have the operator add `--root DIR` and restart the server. Relative paths resolve against the **first** root, not the server cwd. |
| `policy denied: … ci_init default output …; pass out=... inside a --root` | `ci init` without `out` writes to the git repository root, which is above `--root`. Pass `out` inside a root or make the repository root a root. |
| `--root is not an existing directory` / `only stdio` / `invalid choice` | Startup or usage error (exit 2, nothing on stdout): fix the option; roots must exist; only `--transport stdio` exists. |
| JSON-RPC `-32602 Unknown tool: X` | Tool name typo; call `tools/list` or `rmtool agent manifest` (29 tools: 21 read-only + 8 write). |
| JSON-RPC `-32602 Invalid arguments for X: …` | Argument schema violation: unknown property (`additionalProperties:false`), missing required property, wrong type/enum/pattern. `agent call` reports the same as a usage error (exit 2). |
| JSON-RPC `-32601 Method not found: X` | Only `initialize`, `ping`, `tools/list`, `tools/call` are implemented (+ notifications ignored). Resources/prompts/logging/completion methods are not supported. |
| JSON-RPC `-32700 Parse error` | Invalid JSON or framing mismatch. Default is newline-delimited JSON; if you send `Content-Length` frames the server mirrors that framing. Check for stray prints/banners on the stream you write to the server. |
| `tool timed out after Ns` (`timed_out:true`, `isError=true`) | Raise `--timeout` (and the client's own call timeout, e.g. DSH `toolCallTimeoutMs`, default 60 s < server default 120 s), or narrow the call (`catalog` with `sections`, `release_review` on one mod). |
| Environment shows no Relink / `Relink checkout not found` (`不是 MHGUXX-Relink 检出`) | Pass `--relink /path/to/MHGUXX-Relink` (or set `MHGUXX_RELINK`); `doctor` shows what was discovered. Read-only tools that need no Relink: `doctor`, `presets`, `explain --list`/query, `deps`, `load_plan`, `coexist`, `locale_report`, `index_verify`, `ci_init`. |
| `index_verify`/`index`/`release --with-index --key` says `cryptography` is missing | `python -m pip install cryptography` in the interpreter running the server (optional dependency; only Ed25519 signing/verification needs it). |
| `new`/`pack` failure shows `isError=false`, `exit_code=1`, `ok=false` | Upstream exit-1 failure reported with structured JSON (`result.errors`). Inspect `result.errors`/`result.ok`; `agent call` exits 1. Exit-2 fatal failures do set `error` and `isError=true`. |
| `new` target exists / `release` output exists / `ci_init` workflow exists / `install` target exists | Pass `force=true` where supported (destructive; approve with the user); `content_new`/`content_batch` never overwrite. |
| Client shows no tools / server exits immediately | Run the exact `command`+`args` from `agent config` by hand (append `--log-file /tmp/mcp.jsonl` or read stderr); check `command` exists, `env.PYTHONPATH` points to the repo (or `rmtool` is installed), `--root` exists. With `--log-file`, startup/tool events are JSONL and stderr is quiet on success. |
| stderr contains `rmtool mcp: …` lines | Normal diagnostics (not protocol data): startup, initialize, `tool_call`, `rpc_error`, `parse_error`, `stop`. Use `--log-file` to route them to JSONL instead. |
| Windows: `-m rmtool` not found when the client spawns the server | The generated config sets `env.PYTHONPATH` to the repo root and uses an absolute `command`; if you edited it, keep both or `pip install -e .`. Use `sys.executable`/`--python` to pick the right interpreter. |
| `catalog`/`release` result is huge | Pass `sections` to `catalog`; `structuredContent` is not truncated, `content[0].text` is capped at 200 000 chars. Raw non-JSON stdout/stderr are capped at 8000 chars in the envelope. |

Protocol errors are recoverable: after `-32602`/`-32601`/`-32700`/`-32600` the server keeps
serving; a framing error closes the stream after the `-32700` response.

## Limits and non-goals

- **Synchronous only**: no MCP progress notifications, cancellation (`notifications/cancelled` is
  ignored), streaming, sampling, elicitation, resources, prompts or completions. A slow tool
  blocks that request until it finishes or `--timeout` fires; other requests are processed
  sequentially (the server handles one message at a time).
- **Local stdio only**: no HTTP/SSE/Streamable HTTP transport, no authentication, no OAuth, no
  multi-user session isolation. Run one server process per client/workspace (or use multiple
  `mcpServers` entries with different `--root`/`--allow-write`).
- **No arbitrary filesystem or shell tool**: only the 29 registered tools; no "run command",
  "read any file" or "write any file" tool. Reads/writes happen only through tool semantics,
  confined to `--root`. (`--args-file` in `agent call` is a CLI-side convenience, not an MCP
  tool argument.)
- **Not a sandbox against hostile inputs**: `--relink` upstream scripts are executed as trusted
  code; `--root` confinement is about *where* tools may operate, not about containing malicious
  mod content or a malicious client. `inspect` never executes mod code; no tool starts the game,
  touches saves or uses the network.
- **MCP implementation scope**: stdlib-only JSON-RPC implementation targeting `2025-06-18`
  (negotiating `2025-03-26`/`2024-11-05`), newline and `Content-Length` framing, the `tools`
  capability only. Newer/future protocol revisions are answered with `2025-06-18`; clients that
  do not accept that fallback will not work. No `outputSchema` is advertised (results are
  described by the manifest and this document); `structuredContent` is always provided.
- **Timeouts**: `subprocess.run` kills the direct `rmtool` child on timeout; on Windows a
  grandchild upstream SDK script is not killed via a job object and should exit on its own
  shortly after. Client-side timeouts (e.g. DSH's 60 s default) are independent of `--timeout`.
- **Output caps**: `stdout`/`stderr` raw in the envelope 8000 chars; `content[0].text` 200 000
  chars; `warnings` 20 × 500; `structuredContent.result` untruncated (use `sections`/narrow
  arguments for large catalogs).
- **Upstream dependency**: semantics/exit codes of `check`, `audit`, `list`, `new`, `pack` follow
  the MHGUXX-Relink checkout `--relink` points at; `new --json`/`content new --json`/`pack --json`
  wrap upstream output, and a radically different upstream output format would show up as raw
  `stdout`/`stderr` with `error`/`isError=true`. Verified here against a fake Relink fixture; the
  optional real-checkout tests run when `MHGUXX_RELINK` (or `RMTOOL_TEST_REAL_RELINK`/sibling)
  points at a real checkout.
- **Client support**: Claude Desktop/Cursor use the standard `mcpServers` JSON; DeepSeek Harness
  uses `@deepseek-ai/dsh-mcp-client` (`serverName`, `transport: stdio`, `command`, `args`, `env`,
  `toolCallTimeoutMs`). Those GUI/agent integrations were not exercised live from this worktree;
  the protocol behaviour they rely on is covered by `tests/test_agent_mcp.py` and
  `examples/agent/mcp_client.py --self-check`. See the DeepSeek Harness notes above for the
  60 s default client timeout.
- **Read-only commands stay read-only**: `release_review` never writes; `check`/`audit`/`inspect`/
  `deps`/`load_plan`/`motion_review`/`log_review`/`compat`/`universal`/`locale_report`/`coexist`/`list`/`templates`/`catalog`/`api` never write.

## Additive CLI changes and compatibility

Existing CLI invocations behave exactly as before (all 743 pre-existing tests pass unchanged).
The agent work adds:

| Change | Kind | Notes |
|---|---|---|
| `rmtool mcp` | new command | MCP stdio server; options in the table above. |
| `rmtool agent manifest [--json]` | new command | JSON manifest (`rmtool-agent-manifest/1`) or human summary table. |
| `rmtool agent config [--relink] [--ports] [--root]… [--allow-write] [--python]` | new command | Prints the `mcpServers` JSON; no server is started. |
| `rmtool agent call TOOL [--args JSON \| --args-file FILE] [--root]… [--allow-write] [--relink] [--ports] [--json]` | new command | Same dispatcher/policy/envelope as MCP; exit 0/1/2. |
| `rmtool new --json` | additive flag | Captures upstream `rmod_new.py`/template output and prints one JSON report (`{tool, command:"new", ok, returncode, mod_id, dest, template, output?, stderr?, errors?}`). Without `--json` output is unchanged. |
| `rmtool content new --json` | additive flag | Captures builder + `rmod_check` output and prints one JSON report (`{tool, command:"content", action:"new", ok, returncode, mod_id, type, dest, output?, stderr?, errors?}`). Without `--json` output is unchanged. |
| `rmtool pack … --json` | additive flag | Consumed by `rmtool`: captures the upstream `rmod_pack.py` run and prints `{tool, command:"pack", ok, returncode, stdout, stderr, errors?}`. Without `--json` raw passthrough is unchanged. |
| `rmtool api --section SECTION` | additive flag | Filter matches to `docs`/`sdk`/`examples`/`all` or a relative path prefix; JSON output adds `"section"` only when the flag is used. Without it, output is unchanged. |

`--json` for `new`/`content new` captures stdout/stderr at the OS file-descriptor level
(`os.dup`/`os.dup2` on descriptors 1/2) so output from child upstream scripts is included; the
descriptors are restored before the JSON report is printed. On platforms where descriptor
duplication is unavailable this would raise and surface as exit 2 (`--json` mode only).

## Development and tests

```bash
# focused agent tests (fake Relink, no game data/network/real checkout needed)
TMPDIR="$PWD/.work/tmp" python3 -m unittest discover -s tests -p 'test_agent_mcp.py'

# optional path: point at a real Relink checkout to unskip the 3 RealRelinkAgentTest cases
MHGUXX_RELINK=/path/to/MHGUXX-Relink python3 -m unittest discover -s tests -p 'test_agent_mcp.py'

# full suite (832 tests = 743 existing + 89 agent)
TMPDIR="$PWD/.work/tmp" python3 -m unittest discover -s tests

# demo client self-check (read-only; never passes --allow-write)
python3 examples/agent/mcp_client.py --self-check

git diff --check
```

`tests/test_agent_mcp.py` covers: manifest schema/counts/annotations/path args `additionalProperties:false`;
`agent config` args/defaults/relative roots/optional flags; manifest/config/call subprocess
round-trips; read-only `agent call` envelopes and exit codes for every family (`presets`,
`explain`, `check`, `inspect`, `audit`, `deps`, `load_plan`, `locale_report`, `coexist`,
`release_review`, `index_verify`, `templates`, `catalog`, `api`, `doctor`, `info`, `list`);
write denial for all 8 write tools; outside-root/traversal/symlink-escape denial for reads and
writes; multiple roots; relative paths against the first root; `new` scaffold + `force` (and
symlink-target safety); `content_new` item/metadata/style/armor + failure payloads; `content_batch`;
`pack`/`index`/`install` cycle (dry-run, real, overwrite refusal, force); `release` archive/index
bundle, unsigned + signed (fake keys) + real Ed25519 keys with `index_verify`; `ci_init` dry-run/
write/force and default-out root preflight (git); MCP handshake/negotiation, ping, notifications
ignored, tools/list↔manifest equality, tools/call shapes, exit-1-is-not-isError, write denial,
outside root, `-32602`/`-32601`/`-32700`/`-32600`, stdout purity + stderr diagnostics, JSONL log
file, Content-Length framing + per-message mirroring, timeout, relative/multiple roots,
`--allow-write` end-to-end chain; example client self-check (24 checks), default/`--call`/framed/
findings/write-denied/write-allowed/bad-args modes; optional real Relink: doctor/info/MCP, real
examples check/review/list, real `new`+`check` in a temp root.

Windows compatibility: `sys.executable`, `pathlib`, `os.pathsep`, `TMPDIR` under `.work/tmp`,
no POSIX-only paths or shell commands; the symlink-escape tests skip when symlinks are not
available (unprivileged Windows); `ci_init` layout tests skip when `git` is missing; crypto tests
skip when `cryptography` is missing; real-Relink tests skip when no checkout is found.
