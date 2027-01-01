# 变更记录 / Changelog

本文件记录 `MHGUXX-RM-Tools` 的公开里程碑；详细证据见 `docs/evidence/`、完整功能见 `README.md`、计划见 `docs/ROADMAP.md`。

## Unreleased

- `log-review` 识别运行时回调失败、内容注册拒绝和 Hook 停用，可用 `--baseline` 对照单装与混装。新增只读 MCP 工具 `log_review`。见[验证流程](docs/AUTHORING.md)和[调用示例](docs/AGENT-INTEGRATION.md)。

- CLI 新增可选的团队兼容库适配器、单次运行日志分析和双端原生 ZIP 检查与打包。见[创作指南](docs/AUTHORING.md)。

## 0.1.0 — 2026-12-30/31（首个公开预览；2026-12-31 仓库转为公开）

**定位**：只服务 `MHGUXX-Relink` **Runtime Mods（RM API）** 的模组开发工具链（CLI + Workbench；不含 Forge/MHguSDK，不含资产/模型编辑器，不含游戏数据）。

### 新增 / 完成

- **CLI 核心**：`doctor/info/new/list/check/audit/pack/api/catalog/inspect/ports/explain/locale/content/preset`；`rmtool` 统一入口、`--json` 可脚本化输出、透传上游 SDK 工具；`pack keygen`/签名/验签/索引/安装/发行包装。
- **依赖/加载计划**：`deps`/`load-plan`/`explain`/`presets` 对齐 Relink 六类依赖段（`dependencies`/`optional_dependencies`/`conflicts`/`recommends`/`suggests`/`soft_conflicts`）、`[mod] provides` 别名、多 provider、advisory 不失败、环参与者+边、`--dot` 导出。
- **内容构建器**：`content new`/`batch` 支持 `item`/`armor`/`weapon`/静态与 `custom=true` 风格、`quest`/`map`/`monster`/`recipe` 元数据与原生 `map`/`quest`/`recipe`、`amulet` 原生 bundle、`effect_preset`/`trait_preset`、护甲/原生武器 `effects`/`traits` 绑定、`town` 自定义村庄（`towns` 批次 + 资源预检）。原生 `monster`/独立 `controller` 仍手写并记录阻塞。
- **发布/签名/CI**：`release --with-index`/索引签名、`release --archive` 确定性归档 + `SHA256SUMS` + `--verify-archive`、`ci init --sign` 可执行 Ed25519 工作流、`ci keys`/`ci secrets`（set/status/revoke/dry-run/JSON，base64 仅 stdin、脱敏）、真实 GitHub Actions 三态/轮换/吊销验证。
- **分发/共存**：`index`/`install`（路径/哈希/签名/安装后复检）、`coexist` 只读 Forge 产物/旧 SDK 提示、`rmod_*` 静态检查包装、示例与模板（17 模板 + 29 预设 + `examples/tiers-demo`；2026-12-31 增 3 个本地模板与 controller 预设）。
- **RM Workbench**：C++17/ImGui 1.92.8/SDL3；15 标签（清单/检查/加载计划/审计/体检/源码/本地化/构建/打包/API 目录/移植工具/运行/诊断/发布/共存）、深/浅色设计系统、源码编辑（撤销重做/查找/跳行/复制/行号+语法高亮预览）、依赖图（环/别名/冲突/建议）、工作区总览、发布归档/校验、共存只读页、Builder 字段、Ports 表单、API Catalog、安全安装、Run/日志。
- **安全/审计**：本地密钥/凭据不入库；CI 仅安装 `cryptography`；`--sign` 无 secret 回落 warning、单 secret fail-fast；`ci secrets` 输出去敏；`--verify-archive` 只保证内部完整性（身份仍靠 pin 公钥签名验证）。

### 验证（公开前）

- 单元测试：**850 tests**（公开时 727 + `index-verify` 16 + Agent/MCP 89 + provider/controller 模板 18；Linux/Windows × Python 3.10/3.12/3.13；默认 56 skipped；`MHGUXX_RELINK` 下 850 OK）。
- Workbench：Linux/Windows 构建 + `--self-test*`（含 `find=ok`/`graph=ok`/`editor=ok`/`archive=ok` 等）；Linux 离屏截图/QA 注入。
- Relink 侧独立验证：`make ci`（`test-runtime-mod` 2650×2、native-ABI v17/992B、docs-links、license-bundle）与 `test-gu-content`。
- 真实上游对照：Relink `090755ba`/`03aa086a`（20 examples、67 exports/195 WASM imports/193 lua API）；`rmod_check` 0/0、`mhgu.lua` mock host（Lua 5.5.1 & LuaJIT）；`ci` 真实临时仓库已删。

### 2026-12-31 增补

- **Workbench 发布索引/签名（第十五批）**：发布页归档模式新增 `--with-index` 索引 + `--key`/`--pub` Ed25519 签名（生成 `index.json`/`index.json.sig` 并纳入归档；`--pub` 无 `--key` 前置拒绝，`--key` 无 `--pub` 未验签警告；结果卡/日志/Copy summary 显示 signed/ed25519/verified 与 bundle 条目；`--verify-archive` 对签名仅格式检查、不认证签名）；`--self-test` 追加 `archive_sign=ok`；新增 `--archive-with-index`/`--archive-key`/`--archive-pub`；4 张截图；证据 `docs/evidence/2026-12-31-workbench-release-sign.md`。
- **Workbench 发布补全（2026-12-31 第十六批）**：`--siblings` 字段、只打包不归档（`release` 无 `--archive`）、归档第四行 `Use Pack key` + `生成密钥（pack keygen）`、独立 `校验索引签名` 面板（`rmtool index-verify`，只读/无 Relink/不写文件）；`--self-test` 追加 `release_pack=ok index_verify=ok`；新增 12 个启动参数；5 张截图；证据 `docs/evidence/2026-12-31-workbench-release-complete.md`；743 tests 不变。
- **Workbench 源码编辑器替换/正则/多文件查找（2026-12-31 第二十一批）**：查找栏 `替换为`/`替换`/`全部替换`/`正则`（ECMAScript、`$1–$9`/`$&`/`$$`、单步撤销/重做、无效正则保护、只读禁用、5000 上限）；Files `工作区搜索`（只读扫描+点击跳转只读高亮）；`--replace`/`--regex`/`--match-case`/`--multifind`；`--self-test` 追加 `replace=ok multfind=ok`；6 张截图；850 tests 不变；证据 `docs/evidence/2026-12-31-workbench-replace.md`。
- **Workbench 发布异步化 + 自动预填 + 大归档基准（2026-12-31 第二十批）**：归档/只打包/verify-archive/index-verify 后台 worker + 不确定进度条 + 已用时间 + `取消`（进程树终止/无部分结果/staging 清理/并发拒绝）；`--with-index` 归档与 `verify-archive` 成功自动预填校验索引路径（手填保护 + 显式填入按钮）；36 MiB 基准（归档 1.74–3.18 s、verify 0.37–0.46 s 热缓存）；`--self-test` 追加 `archive_async=ok prefill=ok large_archive=ok`；6 张截图；证据 `docs/evidence/2026-12-31-workbench-archive-async.md`。
- **Workbench Builder 新类型表单（2026-12-31 第十九批）**：单条内容表单覆盖 `content new` 全 12 类（item/armor/weapon/style/quest/map/monster/recipe/amulet/effect_preset/trait_preset/town）；town 资源预检/quest/map 原生或 metadata/monster/recipe metadata/amulet/presets；旧四类不变；`--builder-demo` 全 12 类 + `--builder-demo-run`；`--self-test` 追加 `builder_more=ok`；6 张截图；850 tests 不变；证据 `docs/evidence/2026-12-31-workbench-builder-types.md`。
- **模板 provider 生态 + 独立 controller（2026-12-31 第十八批）**：本地模板 `lua-provider`/`lua-consumer`（`provides = rm-example-lib` + `[dependencies]`，`deps`/`load-plan` 别名解析/排序；consumer 单独 0 error/1 预期 warning）与 `lua-controller`（`rm.register_controller_v1` 骨架）、预设 `controller-v1-lua`；模板 17 / 预设 29；AUTHORING 边界（原生 monster 仍手写）；`test_provider_controller_templates.py` **18 tests**；全量 **850 tests**；证据 `docs/evidence/2026-12-31-provider-controller-templates.md`。
- **外部 AI Agent 接入（2026-12-31 第十七批）**：`rmtool mcp` MCP stdio 服务器（MCP 2025-06-18，行/Content-Length 帧；25 工具=17 只读+8 写入；默认只读、`--allow-write`；`--root` 路径限制、无 shell；`isError`/信封）；`agent manifest/config/call`；`examples/agent/mcp_client.py`（`--self-check` 24/24）；`AGENT.md` + `docs/AGENT-INTEGRATION.md`；Workbench 第 16 个标签「AI 接入」（配置/复制/工具清单/只读探针/写入开关，`--tab 15`/`agent`，`--self-test` 追加 `agent=ok`）；`test_agent_mcp.py` **89 tests**；全量 **832 tests**（默认 49 skipped；`MHGUXX_RELINK` 832 OK/0 skipped）；证据 `docs/evidence/2026-12-31-agent-mcp.md`、`2026-12-31-workbench-agent.md`。
- **索引签名独立校验（2026-12-31）**：新增只读 `rmtool index-verify INDEX [--sig FILE] [--pub PUBLIC.pem] [--json]`（精确字节 Ed25519 验签 + 索引结构校验；无需 Relink/不写文件；exit 0/1/2；warning 明确不验证归档/内容）；`test_index_verify.py` 16 tests；全量 **743 tests**；证据 `docs/evidence/2026-12-31-index-verify-cli.md`。
- **上游同步（Relink PR #82/#83/#84，2026-12-31）**：`xianjue-fx` 原生怪物贴身特效示例（`34caff4e`）、`monster_attack`/`precise_roll` 只读 C11 helper 示例（`59585756`）合并；`catalog` 计数不变，示例 **22 顶层 / 23 递归**，`--self-test` `mods=23`、`--self-test-authoring` `mods=23 ready=21 ... problems=2`；`test_coexist` 真实检出嵌套目录断言修复（`88a8a0c`）；证据 `docs/evidence/2026-12-31-relink-pr82-sync.md`、`docs/evidence/2026-12-31-relink-pr83-84-sync.md`。

### 上游同步（2026-12-31）

- Relink PR #82 `xianjue-fx` 原生怪物贴身特效示例合并（`34caff4e`）；工具无需改代码，`catalog` 计数不变（67 exports / 195 wasm_imports / 193 lua_api），递归示例 21（20 顶层 + 构建模板）、Workbench `--self-test` `mods=21`、`--self-test-authoring` `mods=21 ready=19 ... problems=2`；证据 `docs/evidence/2026-12-31-relink-pr82-sync.md`。

### 已知限制

见 `README.md`「后续计划」与 `docs/ROADMAP.md`「仍待做」：Windows/macOS 真机交互、`--with-index`/签名归档 UI、town native 旅行 UI/Workbench 表单、`item` 绑定（后端不支持）、模板 provider、原生 monster/独立 controller、真实游戏内验收等。
