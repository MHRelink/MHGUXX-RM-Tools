# Workbench「AI 接入」页 / 外部 Agent MCP 接入（2026-12-31 第十七批）

> 配套：[`AGENT.md`](../../AGENT.md)、[`docs/AGENT-INTEGRATION.md`](../AGENT-INTEGRATION.md)、[`docs/evidence/2026-12-31-agent-mcp.md`](2026-12-31-agent-mcp.md)。本页是 Workbench 侧的入口：生成/复制 MCP 配置、查看 25 个 Agent 工具、运行只读探针、切换 `--allow-write` 与授权根目录。Workbench **只生成配置/调用 `agent manifest/config/call`**，不自行启动 MCP 服务（外部客户端启动 `rmtool mcp`）。

## 1. 页面内容（第 16 个标签 / `--tab 15` / `agent`）

- 标签栏新增 `AI 接入`（别名 `agent`、`ai`、`mcp`；原 0..14 名称/顺序/数字映射不变；16 标签在 1360×860 下单行显示）。
- 状态行：`MCP stdio`、`默认只读` 或 `允许写操作（--allow-write）`、`25 个工具`、`17 只读 / 8 写`；清单失败时显示错误 pill。
- 工具栏：`刷新清单与配置`、`复制 MCP 配置`、`复制 MCP 启动命令`、`允许写操作（--allow-write）` 复选框（默认关；切换后重新生成配置并在 note/日志提示重启 MCP 客户端）；`授权根目录（--root）` 输入（默认工作区；编辑失焦后重新生成；路径参数限制其内、先解析符号链接）。
- `MCP 配置（mcpServers JSON）`：`rmtool agent config --root <root> [--relink ...] [--ports ...] [--allow-write] --python <python>` 的真实输出（`mcpServers.mhgu-rm-tools.command/args`），下方显示可复制的 `python -B -m rmtool mcp ...` 启动命令与粘贴说明（Claude Desktop / Cursor / DeepSeek Harness / 任意 MCP stdio 客户端）。
- `暴露给 Agent 的工具`：解析 `rmtool agent manifest --json` 的 25 个工具（17 只读 / 8 写）：工具名、权限（只读/写*）、说明（截断 190 字符）；滚动；`*` 写工具需 `--allow-write` 且目标在 `--root` 内，否则策略拒绝。
- `只读探针`：`运行只读探针（agent call presets）` → 清空 bridge 的 `--relink/--ports` 前缀，调用 `rmtool agent call presets --args '{}' --root <root> [--relink] [--ports] --json`（无 MOD_DIR、不写文件）；显示 `probe OK`/`probe failed`、`exit_code` 与信封 JSON（截断 2400 字符）或错误。
- `接入说明与安全边界`：只读默认、`--allow-write` 门控、`--root` 限制、无 shell/无任意文件 IO、密钥仅路径不记录、外部客户端自理审批；文档/示例客户端路径。
- 启动参数：`--agent-probe`（打开 AI 接入页并运行一次只读探针；用于截图/QA）；`--tab agent`（打开页面，自动加载 manifest/config；不运行探针）；`--tab 0..15` 均冒烟通过。

## 2. 自检（`--self-test`）

- 末尾追加 `agent=ok`（在 `index_verify=ok` 之后；旧 token/顺序不变）：
  `... archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok`。
- 纯断言：`build_agent_config_args`（root/relink/ports/python/allow-write、空省略）、`build_agent_probe_args`（`agent call presets --args {} ... --json`）、`agent_config_command_preview`（含空配置）、`summarize_agent_manifest`（read/write 统计、异常 manifest 拒绝）。
- 真实流程：`run_agent_manifest`（25 工具/17 只读/8 写；含 catalog/check/release/index_verify）；`run_agent_config`（只读配置不含 `--allow-write`、含 `--root`/`mcp`；开启后含 `--allow-write`；再切回只读）；`run_agent_probe`（`agent call presets` 信封 `ok=true`）；写门控：`agent call new --args-file ...` 无 `--allow-write` 必须 exit 2、输出含策略提示且不创建目标目录；测试后清理夹具并恢复 `agent_root`/`allow_write`/`status`。
- 窗口外行为：`--self-test` 不写用户文件（探针只读；`agent call new` 被拒）；探针/配置/清单均走真实 CLI（通过 bridge 的 `python -m rmtool`）。

## 3. 实测输出（Linux，Relink `48c8347d`/examples 23 mods，`--ports`）

```text
$ cmake --build .work/build-agent -j 12
[2/2] Linking CXX executable rmworkbench

$ SDL_VIDEODRIVER=offscreen ... rmworkbench --relink <Relink> --workspace <Relink>/sdk/runtime-mod/examples \
    --tab agent --agent-probe --frames 8 --screenshot agent.bmp
（截图见 docs/evidence/2026-12-31-workbench-agent.png：1360×860 中文 dark）

$ rmworkbench --self-test --relink <abs> --workspace <abs>/examples --ports <abs ports>
workbench self-test OK: mods=23 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok
```

- 页面日志示例：`[agent] manifest: 25 tools (17 read-only, 8 write; write tools need --allow-write)`、`[agent] config: root=<...> (read-only)`、`[agent] command: python3 -B -m rmtool mcp --root <...> --relink <...>`、`[agent] probe: agent call presets OK (read-only, envelope ok)`；顶栏状态 `agent probe OK`。
- 截图可见：16 标签（AI 接入选中）、状态 pills、刷新/复制按钮、`允许写操作` 复选框、授权根目录、mcpServers JSON 代码框、启动命令、25 工具表（前 3 行可见，滚动）、`* 写工具…` 注记、只读探针区、日志；探针未运行时显示说明；`--agent-probe` 后显示 `probe OK`/`exit_code=0`。

## 4. 测试与 CI

- 全量 Python：默认 **832 tests OK（49 skipped）**；`MHGUXX_RELINK=<Relink>` 下 **832 tests OK（0 skipped）**（含 `test_agent_mcp.py` 89 项：3 项真实 Relink 可选在真检出下运行）。
- Workbench 自检 `... agent=ok`；`--self-test-authoring` `mods=23 ready=21 ... problems=2`；`--self-test-locale`/`--self-test-install` 通过；`--tab 0..15` 全部 rc0；`git diff --check` 干净。
- 待/未验证：未真实 Windows/macOS 桌面点击 Agent 页（Windows CI 构建+自检）；未在真实 Claude Desktop/Cursor/DeepSeek Harness 会话中粘贴验证（协议/示例客户端/DSH 配置格式按文档与 `mcp_client.py --self-check` 验证）；不托管 MCP、无取消/进度；`--root` 仅单值。

## 5. 限制

- Workbench 只生成配置与只读调用 CLI；实际 MCP 服务由外部客户端运行 `rmtool mcp`；页面不显示密钥/不做 `agent call` 写操作按钮（写工具经外部 Agent + `--allow-write` 或 CLI）。
- 所有动作同步（`agent manifest/config/call` 各一次子进程）；切根/改开关即时重生成配置；工具表描述截断；`--agent-probe` 会向日志追加 probe 记录（只读）。
- MCP 服务本体的限制见 `docs/AGENT-INTEGRATION.md` / `2026-12-31-agent-mcp.md`（仅 stdio/`tools` capability、无 progress/cancel/resources/prompts、超时仅杀直接子进程、输出上限、root 非沙箱、本地无认证）。

## 最终验证与 CI（2026-12-31，`288fff5` / `8ed7c63`）

- Workbench Agent 页合并入 `main` 后重建 `.work/build-agent`：`--self-test --ports` rc0、末尾 `... archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok`；`--self-test-authoring` `mods=23 ready=21 ... problems=2`；`--self-test-locale`/`--self-test-install` 通过；`--tab 0..15` 全部 rc0；`--tab agent --agent-probe --frames 8 --screenshot` 截图 `docs/evidence/2026-12-31-workbench-agent.png`（1360×860）。
- 全量 Python：默认 **832 tests OK（49 skipped）**；`MHGUXX_RELINK=<Relink>` **832 OK（0 skipped）**（含 `test_agent_mcp` 89 项）；`git diff --check` 干净。
- CI（公开仓库 Actions）：`RM Workbench build` `52839289987`（`288fff5`）与 `52840499136`（`8ed7c63`）**ubuntu-latest + windows-latest 均 success**；`RM tools tests` `52840499326` **6/6 success**（832 tests；Windows 清理顺序修复见 `2026-12-31-agent-mcp.md`）。
- 未验证/限制：未真实 Windows/macOS 桌面点击 Agent 页（Windows CI 构建+自检覆盖）；未在真实 Claude Desktop/Cursor/DeepSeek Harness 会话中粘贴验证（`mcp_client.py --self-check` 24/24、`agent config` 格式与 DSH 文档按客户规范核对）；Workbench 只生成配置与只读调用，不托管 MCP、无取消/进度、`--root` 仅单值；工具表描述截断 190 字符。
