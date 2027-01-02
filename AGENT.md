# AGENT.md — using `rmtool` from AI agents

`rmtool` exposes its MHGUXX-Relink Runtime Mods (RM API) toolchain to external AI agents through
two equivalent interfaces built on one declarative, read-only-by-default tool registry:

1. **MCP stdio server** — `rmtool mcp` speaks Model Context Protocol (JSON-RPC 2.0 over stdio,
   protocol `2025-06-18`, negotiating `2025-03-26`/`2024-11-05`). Works with Claude Desktop,
   Cursor, DeepSeek Harness and any generic MCP client.
2. **Direct CLI** — `rmtool agent manifest`, `rmtool agent config`, `rmtool agent call TOOL --args JSON`
   for shell agents and scripts that do not have an MCP client.

Everything is **stdlib-only** (Python ≥ 3.9); `cryptography` is needed only by the tools that
already need it (`index_verify` and signed `index` / `release` / `install`).

> Full reference (client configs for Claude/Cursor/DeepSeek Harness/generic clients, protocol
> details, every tool argument, security model, troubleshooting): **[docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md)**.
> Real handshake/demo outputs and test evidence: **[docs/evidence/2026-12-31-agent-mcp.md](docs/evidence/2026-12-31-agent-mcp.md)**.

## 60-second quickstart

```bash
# 0) Confirm the environment (works without a Relink checkout; reports what is missing)
python3 -B -m rmtool doctor --json

# 1) See every tool, its JSON Schema, annotations and the safety model
python3 -B -m rmtool agent manifest --json
python3 -B -m rmtool agent manifest            # human summary table

# 2) Generate a ready-to-paste MCP client entry for THIS machine
python3 -B -m rmtool agent config --root . --relink /path/to/MHGUXX-Relink
#    -> {"mcpServers": {"mhgu-rm-tools": {"command": "...", "args": ["-B","-m","rmtool","mcp",...], "env": {...}}}}

# 3) Or call one tool directly from a shell (same dispatcher/policy/envelope as MCP)
python3 -B -m rmtool agent call presets --args '{"id": "workflow-explain"}' --json
python3 -B -m rmtool agent call check --args '{"mod": "mods/my-mod"}' --root . --relink /path/to/MHGUXX-Relink --json

# 4) Run the MCP server (normally spawned by your MCP client, not by hand)
python3 -B -m rmtool mcp --root . --relink /path/to/MHGUXX-Relink

# 5) Verify the protocol end-to-end with the stdlib demo client (read-only, exit 0/1)
python3 examples/agent/mcp_client.py --self-check
```

`--relink` / `--ports` are optional trusted operator options: without them `rmtool` falls back to
`MHGUXX_RELINK` / `MHGUXX_MONSTER_PORTS`, the current directory and sibling checkouts. Read-only
tools such as `doctor`, `presets`, `explain --list`, `deps`, `load_plan`, `coexist`,
`locale_report` and `index_verify` need no Relink checkout.

## Safety model — read this first

| Rule | What it means in practice |
|---|---|
| **Read-only by default** | 21 read-only tools are available. Some require configured checkouts. The 8 write tools (`new`, `content_new`, `content_batch`, `release`, `index`, `ci_init`, `pack`, `install`) are **refused** with `isError=true` / policy error (exit 2) unless the server/CLI was started with `--allow-write`. |
| **Roots confine every path** | Every tool path argument (mod dirs, `dest`, `out`, `key`/`pub`/`sig`, `spec_path`, `assets_dir`, …) is resolved **symlink-safe** and must stay inside one of the `--root` directories. Relative paths resolve against the **first** `--root` (default: cwd); absolute paths must already be inside a root. `..` traversal and symlinks that point outside are denied for reads *and* writes. |
| **Derived outputs stay inside roots** | Defaults are explicit and confined: `new`/`content_new` require `dest`; `release` defaults to `<first root>/dist`; `install` to `<first root>/runtime_mods`; `pack` to `<mod>/out.rmod`; `ci_init` probes its derived `.github/workflows/rm-mod.yml` path and denies it if it would land outside the roots. |
| **No shell, no arbitrary file access** | No tool takes a shell command, runs a shell, or reads/writes an arbitrary file. Each call is a subprocess `[python, "-B", "-m", "rmtool", ...] --json` (UTF-8 env, no shell) with a per-call `--timeout` (default 120 s). Tools act on the trusted local Relink checkout and workspace; upstream SDK scripts under `--relink` are trusted code. |
| **Write tools are explicit & confirmable** | Ask the user before calling any write tool. `destructiveHint=true` marks tools that can overwrite/remove with `force` (`new` with `force` removes `<dest>/<mod_id>` first; `release`, `index`, `ci_init`, `pack`, `install` overwrite or delete existing outputs only when `force=true`; `install` also overwrites the target with `force`). `content_new` / `content_batch` never overwrite an existing mod directory. |
| **Local stdio, no auth** | The MCP server is a local child process speaking stdio; there is no network listener, authentication or multi-user isolation. Treat the client's approval UI as the human gate. |
| **stdout is protocol-only** | `rmtool mcp` writes only JSON-RPC messages to stdout. Diagnostics go to stderr, or to a JSONL `--log-file` (then stderr stays quiet). Never parse stderr as protocol data. |
| **`--relink` / `--ports` / `--log-file` are operator config** | These server/CLI options are trusted inputs supplied by the human/launcher, not by tool arguments; they are not confined by `--root`. Point `--relink` only at a trustworthy MHGUXX-Relink checkout. |

## Tool matrix (29 tools: 21 read-only + 8 write)

`mode` = `read` (always available) or `write` (requires `--allow-write`). **Relink** = needs a
resolved MHGUXX-Relink checkout. Full argument schemas: `rmtool agent manifest --json` or
[docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md#tool-reference).

### Read-only (21)

| Tool | Relink | Purpose / key arguments |
|---|---|---|
| `doctor` | optional | Toolchain/Relink/Ports health check. No args. Exit 1 with JSON when checks report errors (e.g. no Relink). |
| `info` | yes | Relink root/version/SDK tools/API doc stats + optional Ports info. No args. |
| `catalog` | yes | Machine-readable RM API catalog. `sections?[]` (`hooks`, `events`, `exports`, `wasm_imports`, `lua_api`, `manifest`, `content_fields`). |
| `api` | yes | Search RM API docs/SDK/examples. `query`, `section?` (`docs`/`sdk`/`examples`/`all`/path prefix), `limit?`. Exit 1 with JSON when no match. |
| `check` | yes | Upstream `rmod_check` + parsed errors/warnings + advice hints. `mod`. Exit 1 with JSON for findings. |
| `inspect` | yes | Static mod inspection (manifest + WASM/native/Lua artifact; never executes mod code). `mod`. |
| `audit` | yes | Upstream `rmod_audit` risk report (low/medium/high + hits). `mod`. |
| `explain` | for `check` | Explain errors: `list?`, `query?[]`, `check?` (mod dir to check and explain). |
| `deps` | no | Dependency/version/conflict/advisory/load-order analysis. `target`, `siblings?`. Exit 1 with JSON for problems. |
| `load_plan` | no | Preflight load plan over mod dirs/root. `mods[]` (≥1), `siblings?`. Exit 1 with JSON for blocking problems. |
| `log_review` | no | Read one local RM `log` and optionally compare post-load errors with a `baseline` log. Keep private excerpts local. |
| `motion_review` | no | Compare sampled horizontal movement for one motion slot in local trace CSV files. |
| `compat` | no | Check `mods[]` IDs against a trusted team registry. Start the server with an absolute `MHGUXX_COMPAT` path. |
| `universal` | no | Validate `stage` and optional `resources[]` names for Windows x64 and Android ARM64. No ZIP output. |
| `locale_report` | no | Compare `locales/*.ini` against a reference language. `mod`, `ref?`, `langs?[]`. Exit 1 with JSON for issues. |
| `templates` | yes | Starter template gallery (`new --template`/`--kind`). `kind?`. |
| `presets` | no | Curated preset/snippet library: list (`{}`) or show one (`id`). |
| `release_review` | yes | Read-only release review = `release MOD --report-only --json` (check/audit/inspect/locale/deps; never writes). `mod`, `siblings?`. |
| `index_verify` | no | Verify detached Ed25519 `index.json.sig` + index structure. `index`, `pub`, `sig?`. Needs `cryptography`. Exit 1 with JSON for invalid signature. |
| `coexist` | no | Read-only Forge/RM coexistence scan. `paths?[]` (default: first `--root`). |
| `list` | yes | Upstream `rmod_list` (JSON). `dir?` (default: first `--root`). |

### Write (8) — require `--allow-write`; confirm with the user first

| Tool | Relink | Purpose / key arguments | Destructive hint |
|---|---|---|---|
| `new` | yes | Scaffold `<dest>/<mod_id>` from `template?` / `kind?` (default: minimal lua starter), then `rmod_check`. `mod_id`, `dest`, `template?`, `kind?`, `name?`, `author?`, `description?`, `force?`. | yes (`force` removes existing `<dest>/<mod_id>`) |
| `content_new` | yes | Build one Lua content mod (`item`, `armor`, `weapon`, `style`, `quest`, `map`, `monster`, `recipe`, `amulet`, `effect_preset`, `trait_preset`, `town`). `mod_id`, `dest`, `type`, plus builder flags (`native_id`, `name`, `name_locale`, `description`, `content_key`, `base`, `kinds`, `attacks`… see schema), then `rmod_check`. | no (never overwrites) |
| `content_batch` | yes | Build one Lua content mod from a JSON batch spec. `spec_path`, `out`, `assets_dir?`. | no |
| `release` | yes | Validate (`check`/`audit`/`inspect`/`locale`/`deps`), pack+verify `<out>/<id>-<version>.rmod`, write `release.json` + `RELEASE.md`; optional deterministic bundle (`archive`), optional `index.json` (`with_index`, signed with `key`/`pub`). `mod`, `out?`, `archive?`, `archive_name?`, `with_index?`, `key?`, `pub?`, `siblings?`, `force?`. | yes (`force` overwrites) |
| `index` | yes | Verify `*.rmod` in `dir` and write `index.json` (`out?`), optionally sign with `sign_key?` into `sig_out?`; verify archives with `pub?` or HMAC `key?`. `force?`. | yes (`force` overwrites/removes stale sig) |
| `ci_init` | no | Generate `.github/workflows/rm-mod.yml` (or `out?`); `sign?` emits the executable Ed25519 signing workflow. `mod`, `out?`, `relink_ref?`, `mod_path?`, `sign?`, `force?`, `dry_run?`. | yes (`force` overwrites) |
| `pack` | yes | Upstream `rmod_pack.py pack`: `mod` → `<out>` (default `<mod>/out.rmod`). `key?` = Ed25519 private key (`--ed25519-key`), `pub?` = `--ed25519-pub`, `hmac_key?` = legacy HMAC `--key`, `force?`. | yes (output archive) |
| `install` | yes | Verify + install a mod from `index` into `dest` (default `<first root>/runtime_mods`); optional `index_sig?` + `pub?`, `key?`, `force?`, `dry_run?`; runs `rmod_check` on the installed target. `index`, `mod_id`, … | yes (`force` overwrites target) |

## Envelope, exit codes and `isError`

Every tool call returns the same envelope (MCP `structuredContent`; `agent call --json` prints it):

```json
{
  "tool": "check",
  "ok": false,
  "exit_code": 1,
  "result": { "...": "parsed JSON stdout of the rmtool command, or null" },
  "stdout": "... only when stdout was not valid JSON (capped) ...",
  "stderr": "... diagnostics when non-empty (capped) ...",
  "error": "... only for policy/fatal/timeout/no-JSON failures ...",
  "warnings": ["... optional summary ..."],
  "duration_ms": 123
}
```

| Situation | `exit_code` | `ok` | `result` | `error` | MCP `isError` | `agent call` exit |
|---|---|---|---|---|---|---|
| Success with JSON (`check` clean, `presets`, `pack` OK, …) | 0 | true | JSON | – | **false** | 0 |
| Findings / review failure with JSON (`check`/`audit`/`deps`/`load_plan`/`locale_report`/`index_verify`/`release` exit 1, `api` no match) | 1 | false | JSON | – | **false** | 1 |
| Write tool refused (no `--allow-write`) | 2 | false | null | `policy denied: ...` | **true** | 2 |
| Path outside `--root` (read or write) | 2 | false | null | `policy denied: path outside allowed roots: ...` | **true** | 2 |
| Fatal tool exit 2 (`doctor` with missing Relink is exit 1; `release` output exists / `index` existing output, `content new` validation error, missing Relink for `info`/`check`, …) | 2 | false | JSON if the tool emitted one, else null | extracted error | **true** | 2 |
| Timeout | 2 (+`timed_out=true`) | false | null | `tool timed out after Ns` | **true** | 2 |
| Tool exited non-0/1 without JSON | actual / 2 | false | null | extracted error | **true** | 2 |
| Unknown tool / schema-invalid arguments / unknown method / bad JSON | JSON-RPC error: `-32602` / `-32601` / `-32700` | — | — | — | (no result) | 2 |
| `new` upstream failure (target exists, template error) | 1 | false | JSON `{ok:false, errors:[...]}` | – | **false** | 1 |
| `pack` upstream failure (e.g. bad key, exit 1) | 1 | false | JSON `{ok:false, stdout, stderr, errors:[...]}` | – | **false** | 1 |

Rules of thumb: **`ok` = exit code 0**; **`isError` = true** for policy denial, outside-root, fatal
exit 2, timeout, or missing JSON; **false** for normal findings/review failures with structured
JSON (exit 1). Always inspect `ok`, `exit_code`, `result` and `error` — do not rely on `isError`
alone. `agent call` exits `0` (ok), `1` (tool failure with structured result), `2`
(fatal/policy/usage).

## Recommended agent workflow

1. **Discover** — `doctor` (what is installed), `info` (Relink root/version), `catalog` /
   `api` / `presets` (how the RM API works; do not guess `rm.*` names).
2. **Read before write** — `templates`, `check`, `inspect`, `audit`, `explain`, `deps`,
   `load_plan`, `locale_report`, `release_review`. Start with `release_review` for a mod health
   overview.
3. **Plan and ask** — summarise findings, name the exact write tool + arguments, and get the
   user's confirmation before any write.
4. **Write** — `new` / `content_new` / `content_batch` to create; `release` / `pack` / `index` /
   `install` to publish/install; `ci_init` for CI. Use `dry_run` / `release_review` first where
   available; then re-`check` the result.
5. **Verify** — `check`, `inspect`, `release_review`, `index_verify`; report exact paths and
   exit codes.

## Example prompts agents can handle

- "Check my mod in `mods/workshop-kit` and explain every error with a fix."
- "Scaffold a Lua item mod `demo-item` under `mods/` with native id 5301 and a localized name, then check it."
- "Review `mods/workshop-kit` for release readiness; if it is clean, build the release archive and signed index, then verify the index signature."
- "Why do `lib-a` and `user` conflict? Run the load plan and dependency analysis and show the load order."
- "Find the RM API calls for hooks and events and summarise the manifest keys I must declare."
- "Pack `mods/workshop-kit` and install it from my index into `installed/`, previewing with a dry run first."
- "Generate a signed GitHub Actions workflow for my mod repository."

## Limits (short list)

- Synchronous request/response only: no MCP progress notifications, cancellation, streaming,
  sampling, elicitation, resources or prompts. Long calls block that request; use `--timeout`.
- No arbitrary file read/write or shell tool; only the 29 registered tools, confined to `--root`.
- Local stdio transport only (no HTTP/SSE, no auth, no OAuth). One server process per client.
- MCP is implemented with the Python standard library (no third-party MCP SDK dependency); it
  targets protocol revisions `2025-06-18`, `2025-03-26`, `2024-11-05` and newline/Content-Length
  framing. Future protocol revisions are negotiated down to `2025-06-18`.
- External clients must handle approvals/consent; the server cannot see the human. Newer clients
  such as DeepSeek Harness have their own per-call timeout (default 60 s) — set it above the
  server's `--timeout` or lower `--timeout` accordingly.
- Tools operate on the local, trusted Relink checkout and workspace (upstream SDK scripts are
  executed as subprocesses); they are not a sandbox against malicious `--relink`/workspace
  content or a hostile MCP client. `inspect` never executes mod code, and no tool talks to the
  network or the game.
- `new`/`content_new`/`pack` JSON modes (`--json`) are additive rmtool CLI flags added for agents;
  the non-`--json` CLI output is unchanged.

## 中文速览

- **两种接入方式**：`rmtool mcp`（MCP stdio 服务器，JSON-RPC 2.0，协议 `2025-06-18`，兼容
  `2025-03-26`/`2024-11-05`；默认按行分隔 JSON，自动识别并镜像 `Content-Length` 帧）与
  `rmtool agent call TOOL --args JSON`（无 MCP 客户端时直接调用，同一套策略/信封/退出码）。
- **先看清单**：`rmtool agent manifest --json`（29 个工具 = 21 只读 + 8 写入，含 JSON Schema、
  annotations、安全模型）；`rmtool agent config --root . --relink <Relink>` 生成可直接粘贴的
  `mcpServers` 配置。
- **安全默认**：只读工具永远可用；8 个写入工具（`new`/`content_new`/`content_batch`/`release`/
  `index`/`ci_init`/`pack`/`install`）必须显式 `--allow-write`，否则返回策略拒绝（`isError=true`，
  退出码 2）。所有路径参数（含 `dest`/`out`/`key`/`pub`/`sig`/`spec_path`）都会先解析符号链接，
  再限制在 `--root`（可重复，默认当前目录）内；相对路径相对于第一个 `--root`。无 shell、无任意
  文件读写；每次工具调用是 `python -B -m rmtool ... --json` 子进程（超时默认 120 秒）。
- **stdout 只走协议**：诊断走 stderr，或 `--log-file FILE`（JSONL，此时 stderr 保持安静）。
  写工具前先征得用户确认；`force` 会覆盖/删除（见 manifest 的 `destructiveHint`）。
- **信封与错误**：`{tool, ok, exit_code, result, stdout?, stderr?, error?, warnings?, duration_ms}`；
  `ok = exit==0`；`isError=true` 仅用于策略拒绝/越界/致命退出码 2/超时/无 JSON；退出码 1 且有
  结构化 JSON 的“发现/评审失败”是 `isError=false` 的正常结果。`agent call` 退出码：0 成功、
  1 有结构化结果失败、2 致命/策略/用法错误；未知工具与参数错误是 JSON-RPC `-32602`。
- **推荐流程**：`doctor` → `info`/`catalog`/`api` → `check`/`inspect`/`audit`/`deps`/`explain`/
  `release_review` → 与用户确认 → 写入工具（`new`/`content_new`/`content_batch`/`release`/`pack`/
  `index`/`install`/`ci_init`）→ 再 `check`/`index_verify` 复核。
- **验证**：`python3 examples/agent/mcp_client.py --self-check`（只读，24 项检查）；完整参考见
  [docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md)，实测输出见
  [docs/evidence/2026-12-31-agent-mcp.md](docs/evidence/2026-12-31-agent-mcp.md)。
- **限制**：同步调用、无进度/取消/流式/sampling/elicitation/resources/prompts；仅本地 stdio、
  无认证；不是对恶意 Relink/工作区/客户端的沙箱；不联网、不接触游戏本体。

## See also

- [docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md) — full integration guide and tool reference.
- [docs/evidence/2026-12-31-agent-mcp.md](docs/evidence/2026-12-31-agent-mcp.md) — real handshake, demo and test evidence.
- [docs/AUTHORING.md](docs/AUTHORING.md) — authoring guide for the underlying commands.
- [docs/TUTORIAL.md](docs/TUTORIAL.md) — end-to-end walkthrough of the CLI and Workbench.
- [examples/agent/mcp_client.py](examples/agent/mcp_client.py) — stdlib-only demo MCP client (`--self-check`, `--call`).
