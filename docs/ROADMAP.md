# MHGUXX-RM-Tools 路线图（RM API 模组开发工具）

> 范围：只做 **MHGUXX-Relink Runtime Mods（RM API）** 模组开发链。
> 明确不做：Forge/NRO/MHguSDK 开发与打包、ARC/纹理/模型/音频/资产编辑器、游戏数据与运行时实现。
> 复用原则：**先复用现成工具，不重复造**——Relink SDK 的 `rmod_*` 和 `MHGUXX-Monster-Ports` 的 `registry/build_menu/build_port` 等继续留在原仓库；本仓库通过 `rmtool` 发现并调用它们。

## M0 — 仓库、CLI 内核与现成工具复用（已完成，2026-12-29）

- 私有仓库 `MHRelink/MHGUXX-RM-Tools` 建立；范围/架构/贡献指南。
- `rmtool` CLI（Python 3 标准库）：
  - `doctor`：Python、Relink 检出、核心 `rmod_*.py`、RM API 文档、可选工具链（git/Rust/wasm32/clang/wamrc）、可选 Monster-Ports 检出/工具。
  - `info`：Relink / Monster-Ports 版本、工具状态、文档/源码统计。
  - `new` / `list` / `check` / `audit` / `pack`：严格代理上游 SDK 工具，保持行为一致。
  - `api`：跨 `docs/RUNTIME-MODS-*.md`、`sdk/runtime-mod/` 头文件/Lua 库/示例的只读检索。
  - `ports`：复用 Monster-Ports 现成工具（`info`、`list`、`check`、`render`、`reserve`、`build`、`menu`、`map-port`、`run TOOL`）；运行 cwd 为 Monster-Ports 根；不搬代码、不改 Monster-Ports。
- **Linux + Windows 跨平台**：`rmtool` 纯 Python 标准库、无 POSIX shell 依赖；路径/编码兼容 Windows（含空格路径、UTF-8 子进程输出）；CI 矩阵 `ubuntu-latest` + `windows-latest`（Python 3.10/3.12/3.13）；`Makefile` 仅作为 Linux/macOS/MSYS2 便利入口，Windows 用 `py -3 -m ...`/`python -m ...`。
- `make test` / `python -m unittest discover -s tests -v`：假 Relink + 假 Monster-Ports 单元测试（**703 tests**：`test_rmtool` 62 + `test_batch` 10 + `test_batch_style` 25 + `test_load_plan` 17 + `test_locale_fill` 9 + `test_release` 36 + `test_distribution` 37 + `test_ci` 24 + `test_content_custom` 20 + `test_content_metadata` 17 + `test_content_amulet` 15 + `test_content_presets` 21 + `test_content_bindings` 24 + `test_ci_keys` 32 + `test_release_archive` 23 + `test_fixes` 27 + `test_ports_extra` 89 + `test_content_extra` 26 + `test_content_style` 33 + `test_coexist` 34 + `test_deps` 47 + `test_presets` 75；设置 `MHGUXX_RELINK` 时另跑 17 个真实 SDK/Lua/真实检出可选测试；tests CI 安装 `cryptography`），不依赖游戏数据/网络；临时目录 `.work/tmp`（或 `RMTOOL_TEST_TMP`），不写系统 `/tmp`。
- 真仓库联调：当前 Relink + Monster-Ports `doctor/info/api/ports list/check/render/new/check/audit/pack/verify` 通过；见 `docs/evidence/2026-12-29-m0.md`。

## M1 — RM API 目录、模板与诊断增强（首版已完成，2026-12-29）

目标：让作者在开始写代码前/写代码时就能查清「有哪些 API、怎么写、哪里错了」。

**首版已落地**：
- `rmtool catalog [--json] [SECTION...]`：从 Relink 权威源只读提取 hooks（`rm_host_point_register`，21）、events（host.* + 命名点，23）、exports（`tools/check_host_symbols.py` AST 字面量，**67** @ Relink `090755ba`）、wasm_imports（`rmod_wasm.h` 的 `RM_IMPORT`，**195**）、lua_api（文档 `rm.*`，**193**）、manifest（`mod.ini.example` 注释/可选键，21；含 `provides`）、content_fields（API 文档根字段，15）；不执行上游 Python。
- `rmtool new --template`：`lua`/`lua-hello`、`native`/`native-c`、`wasm`/`wasm-c` 委托 `rmod_new.py`；`wasm-rust` 从上游示例生成并改写 `Cargo.toml`/`mod.ini`/预构建 wasm，附带跨平台 `build.py`（Linux/Windows 均可 `python build.py`）并自动跑 `rmod_check`；另有上游 Lua 示例模板 `lua-f1`、`lua-f1-page`、`lua-ui`、`lua-events`、`lua-hit-logger`、`lua-content`（regdemo）、`lua-weapon`（mod-weapon），复制后改写 `mod.ini`/README 并自动 `rmod_check`。
- `rmtool inspect [--json]`：静态体检（不执行 mod）：`mod.ini`/Lua 入口；WASM 二进制 imports/exports 解析、要求导出 `rmod_init`、与 catalog 动态提取的已知导入（当前 195 个）交叉核对（未知导入 warning）；Native PE/ELF/Mach-O 识别 + 可选 `llvm-nm`/`nm` 检查 `rmod_init`；AOT 文件缺失 warning。
- `rmtool check --json`：包装 `rmod_check.py` 文本输出为按目标分组的 `results[].errors/warnings` + `stdout/stderr`，保留退出码；有效/无效 mod 均已实测。
- `rmtool ports list --json`：包装 Monster-Ports `registry.py list` 为结构化 modules（module/state/maintainer/species/quest_id/era/map/rem）。
- 测试：**703 tests**（含 8 个模板、inspect WASM/Lua/Native、check JSON、ports list/doctor/check-json/build+menu+map-port preflight、content 扩展 + style、batch + batch style、load-plan + tiers/provides/advisory、deps + tiers/provides/advisory、presets、locale、explain、release + --with-index + 索引签名、index/install + 索引验签、ci、coexist、PR 评审修复）。

**M1 后续（未完成）**：

- **API 目录（机器可读）**：从 Relink 文档/SDK 提取 `hooks`、`events`、`monster ops`、`content` 字段、`manifest` 键、错误码/常量、示例引用；`rmtool api --json` 可查结构；`rmtool api <symbol>` 给出用法/所在文档/示例。
- **模板库**：已完成 rmod_new 类 + 7 个 Lua 示例 + wasm-rust；**剩余**：Lua 怪物控制器最小模板、内容批次（weapon/armor/item/quest/map/monster/style）与 `content.json`/`mhgu.lua` 独立模板、native-hello/wasm-hello 带跨平台 build 的模板。
- **诊断增强**：`check --json` 与 `inspect` 已完成；**剩余**：`audit` JSON 汇总、WASM/Native 更深静态检查（依赖声明、ABI 版本、Native 导出表纯 Python 解析）。
- **Monster-Ports 工具桥接增强**：`ports list --json`、`ports doctor`（checkout 必备文件/工具链/NDK/Relink `mod_native.h` 检查）、`ports check --json`、`ports build --dry-run` 预检已完成（M4 批次；见 `docs/evidence/2026-12-30-m4-release-ci.md`）；**剩余**：`ports menu` 预检、真实构建端到端验证（需本机 assets/MinGW/NDK）。
- **兼容性**：记录/校验目标 Relink 版本与 ABI v17 / 导出 60；不满足时给出明确提示（不静默降级）。
- **非目标**：不生成 Forge NRO；不复制上游 SDK 实现；不做游戏资产。

## M2 — RM Workbench 桌面工作台（首版已完成，2026-12-29；后续迭代中）

目标：给 RM 模组作者一个本地桌面工作台（不是资产/模型查看器）。

- 技术栈：C++17 / Dear ImGui 1.92.8 / SDL3 + **SDL_Renderer3**（2D UI；Linux/Windows 跨平台；CMake；FetchContent 固定 SDL3 3.4.18 或系统 SDL3；ImGui/nlohmann json 已 vendor）。WASM/Native/Content 目录/检查逻辑通过 `python -m rmtool ... --json` 桥接，不重复实现规则；**Linux + Windows 为一等目标**。
- **首版已落地**（见 `workbench/README.md`、`docs/evidence/2026-12-29-m2-workbench.md`）：
  - Workspace 扫描（单 mod / runtime_mods / examples，深度≤3，自动跳过 .git/target/build）；Mod 列表 `id [kind] - name`。
  - Manifest 标签页：查看/编辑/保存 `mod.ini`。
  - Check 标签页：`check --json` 按目标展示 errors/warnings + 原始输出。
  - Inspect 标签页：`inspect --json` 展示 Lua/WASM/Native/AOT 检查结果。
  - API Catalog 标签页：搜索 + 分节过滤全部目录（Ctrl+点击复制条目）。
  - **Audit 标签页**（`audit --json`：risk/errors/warnings/hits/files）与 **Pack 标签页**（`pack pack/verify`，默认 `rmtool-out/<id>.rmod`，未签名）；**中文 UI**（自动探测系统 CJK 字体；`--cjk-font`/`--no-cjk-font`；无字体回落英文）。
  - **API Catalog 详情**：选中条目后可 Copy 或 Search docs（`api --json` 显示 `file:line text`）；**Ports 标签页**（`ports list --json` 只读表格）；Relink/Workspace/Ports/Game root **原生目录选择**、exe **原生文件选择**（SDL3）。
  - **Run 标签页**：自动探测/手动指定 Relink exe 与 game root；**Install selected mod → `<game>/runtime_mods/<id>`**（需勾选 Overwrite 才覆盖；不改存档/不写 `enabled.txt`）；**Launch Relink** detached 启动，stdout/stderr 重定向到 `.work/workbench-logs/relink-*.log`；**Refresh log** 读尾部 16KB；Open log/game/mod folder（`SDL_OpenURL`）；`--relink-exe`/`--game-dir` 可覆盖。
  - **源码（Files）页**：文件列表+内置轻量编辑器（编辑/保存/重载、`[已修改]`；二进制/超限只读）+**撤销/重做与语法高亮预览（2026-12-30 第九批）**+外部编辑器（`--editor`/`RM_WORKBENCH_EDITOR`，留空走系统默认程序）；**主题**：`--theme dark|light`、顶栏按钮、`Ctrl+T`（浅色截图见证据）；**Pack 签名**：`--ed25519-key`/`--ed25519-pub` + `Keygen`（`pack keygen --out DIR` 自动填路径）；**Ports 操作**：`Check registry`（`ports check [--mods]`）与 `Render hunts.tsv`（`ports render --out`）。
  - **Ports 自定义命令**：`Run command` 按 shell 风格引号拆分后透传 `ports build/menu/map-port/run ...`（首 token 白名单；输出页内显示）；**Run 日志自动刷新/高亮**（0.75s，错误红/警告黄）；**快捷键**：F5 重载、Ctrl+S 保存、Ctrl+Enter Check、Ctrl+Shift+Enter Inspect、Ctrl+Shift+A Audit。
  - `--self-test` 扩展：keygen + signed pack/verify（`pack=signed`）、假游戏根 install、detached launch/日志；带 `--ports` 时 ports list/check/render/custom `list`（`ports_check=ok ports_render=ok ports_cmd=ok`）。
  - 日志面板、Reload、Catalog 刷新；`--self-test`（无窗口，CI 用：catalog/inspect/check/audit/pack+verify，pack 写 `.work/` 后清理）、`--screenshot PATH`（截图/回归）；不写 `imgui.ini`、不写 `/tmp`、不执行 mod 代码。
  - 已做：Linux 双路径（系统 SDL3 / FetchContent）构建、19 mods 自检（Relink #79 后 examples 为 20，含需构建资源的 `examples/town`；`--self-test-authoring` 报 `mods=20 ready=19 problems=1`，仍 rc0；详见 `evidence/2026-12-30-relink-catalog-sync.md`）、离屏/真实显示 GUI 冒烟、截图；Linux+Windows CI 构建+自检（见 `workbench.yml`）。
- **M2 后续（未完成）**：
- 首期界面：
  - 项目树：打开本地整合工作区（RM mod 目录 + 可选的 Monster-Ports 配方/构建输出）；显示 `mod.ini`、Lua/WASM/Native 源文件、`content.json`、资源/示例。
  - 清单检查器：`[mod]` 元数据/依赖/版本/kind/api/game 字段可视化编辑，保存前校验。
  - API 面板：M1 目录的搜索/筛选/详情/一键插入片段。
  - 代码/片段区：打开/编辑源文件（优先调用外部编辑器或内置轻量编辑器；不重造 IDE）。
  - 诊断面板：运行 `rmod_check`/`rmod_audit`，按文件/行聚合错误与警告，点击跳转。
  - 构建/打包/运行：调用 `rmod_pack.py` 与 Monster-Ports 的 `build_menu.py`/`build_port.py`；可选启动本地 Relink + 该 mod，抓取 `log.txt`/RM 错误并回显（需要用户自备游戏与 Relink）。
- 与 `rmtool` 的关系：Workbench 通过 `rmtool` 的 JSON/CLI 或共享 Python 侧逻辑复用同一套定位/检查/检索/`ports` 调用；不重复实现 SDK/移植构建器规则。
  - API 片段直接插入文件/编辑器（目前 Copy snippet 到剪贴板）；Monster-Ports 的 menu/map-port 图形化表单（build 已有表单，其余用自定义命令）；~~代码编辑器语法高亮/撤销~~（已于 2026-12-30 第九批完成）；M3 内容/参数构建器（Builder 表单仅基础 item/armor/weapon）。
- 非目标：不做 3D 资产预览/编辑、不做 Forge 插件开发。

## M3 — 创作加速与本地测试回路（首版完成，2026-12-29）

- **内容/参数构建器（首版已完成，2026-12-29）**：
  - `rmtool content new MOD_ID --type item|armor|weapon ...`：校验参数（ID 范围/部位/武器种类等），复制上游 `lib/{mhgu,content,registry}.lua`，生成 `mod.ini` + `main.lua`（`mhgu.item`/`mhgu.equipment`/`mhgu.weapon` 声明 + `mhgu.finalize()`）+ README，并自动 `rmod_check`。
  - Workbench **构建（Builder）** 标签页：按类型显示字段 → `Generate content mod`（调 `rmtool content new`）→ 输出/打开目录；`--self-test` 增加 `builder=ok`。
  - 真实 Relink 验证：item/armor/weapon 三个生成模组均 `rmod_check 0/0`、`inspect ok=true`；**未在游戏内加载/验证数值/图标/工房行为**（需要游戏与合法存档；生成器仅保证清单/API 名称/文件结构通过上游静态检查）。
  - **扩展（2026-12-29 批次）**：本地化名称/描述（8 语言表，`--name-locale`/`--description-locale`）、多级武器/防具（`--attack/--kire-type/--kire-level/--slots/--affinity/--defense` 逗号列表，可选统计随 level 输出）、额外统计校验；真实 `mhgu.lua` 校验 + 真实 `rmod_check 0/0`；上游 GU 数值上限（如 kire_level ≤12、rarity 1..11、armor level ≤21）已在文档/README 注记但未硬拒绝（保持约定范围）。
  - **PR #1 扩展**：`content batch`（单模组混合 item/armor/weapon、多语言/多级、严格原生范围、SDK 校验后发布、拒绝覆盖）；Workbench Create 面板支持模板/批量 JSON（见 AUTHORING）。**批量 style（2026-12-30 第四批，已完成）**：`content batch` 支持 `type:"style"` 条目（混合/纯 style；`content_key`/`key`/slug `id`/默认 `<mod>:style/<n>`；`base`/`kinds`/`art_slots`/`arts`/`style_id`；数值 `id` 拒绝；示例 `examples/workshop-kit-style.json` 真实 `rmod_check 0/0`）；25 tests（21 便携 + 4 可选真实）；Workbench Create 的 JSON 批量自动支持；**单条表单本地化/多级/style 与 coexist 只读页/工作区总览已于 2026-12-30 第八批补齐**（见下）。**M3 剩余**：控制器/任务/地图/怪物/护石/预设构建器、`custom=true` 风格。
- **本地测试辅助（已由 M2 Run 页覆盖首版）**：安装到 `runtime_mods`、detached 启动 Relink、stdout/stderr 日志捕获/自动刷新/错误高亮；工作区自检；不修改存档；进一步可做无头/模拟检查与实时 tail 过滤。
- **多语言/本地化（首版已完成，2026-12-29）**：
  - `rmtool locale report MOD_DIR [--ref en] [--langs ...] [--json]`：按上游 `rmod_check` 规则（默认/mod 段 `key = value`、`#`/`;` 注释、行内注释、语言 `en/es/zh/ko/ja/fr/de/ru`）报告缺失/多余/空值/重复键/解析错误/未知语言/缺失期望语言；有问题退出 1。
  - `rmtool locale fill MOD_DIR [--from en] [--to zh,ja,...] [--write] [--create] [--json]`：把参考语言缺失键追加到目标语言（默认 dry-run；`--write` 写入；`--create` 新建缺失语言文件；追加块带 `# TODO translate` 注释；保留既有内容/注释）。
  - 真实 `hello-f1`：report OK（en/zh 6 keys）；`--langs en,zh,ja` 正确报缺失；复制后 `fill --to ja,ko --create --write` 生成 6 键并 report OK。
  - Workbench 已支持报告、预览和确认写入。`--replace-empty` 可选补空值，保留非空翻译。
- **依赖与模板**：`load-plan` 支持依赖图、版本、冲突、停用和顺序预检，导出 JSON / DOT。`templates` 和工作台模板页显示 SDK 可用性。
- **批量创作**：`content batch` 和工作台 JSON 页面支持物品、防具与武器混合生成。检查页已显示修复建议。见[指南](AUTHORING.md)及[验证记录](evidence/2026-12-29-authoring.md)。
- **依赖分析（首版已完成，2026-12-29）**：
  - `rmtool deps TARGET [--siblings DIR] [--json]`（`rmtool/deps.py`）：单 mod 或 siblings 根目录；解析 `[mod]`（含 `provides`）、`[dependencies]`/`[optional_dependencies]`/`[conflicts]`/`[recommends]`/`[suggests]`/`[soft_conflicts]` 六段与 `[load_order]`；semver + 范围（`*`、`[x]`、`[lo,hi)` 等，按文档/runtime 语法，修正上游 Python range 的已知兼容差异）；精确 id 优先/多 provider/别名参与依赖/冲突/advisory/after/before/环；advisory 仅 warning、不失败；跨段重复目标报错；环带参与者+边；输出 `mods`（含 `provides`）/`aliases`/`edges`（别名边 `alias`/`providers`）/`conflicts`/`soft_conflicts`/`advisories`/`load_order`/`order`/`cycles`/`issues`/`errors`/`warnings`；exit 0/1/2；真实 `examples/` 19 mods 扫描通过（dep-user→dep-lib OK，顺序正确）；`examples/tiers-demo/` 真实对照 `rmod_check`/`rmod_list` 通过（见第六批）。
  - 说明：`rmod_check`/运行时仍是可加载性权威；deps 对 required missing / optional 等严重度按任务约定（required missing=error，optional=warning），与上游个别 warning/error 判定可能不同；**2026-12-30 第六批**已对齐六段/provides/advisory/环语义，新增 issue codes（`bad-provides`、`recommends-*`、`suggests-*`、`soft-conflict`、`peer-invalid` 等）与 `aliases`/`soft_conflicts`/`advisories` 字段，旧 JSON 向后兼容；详见 `docs/evidence/2026-12-30-rmtools-manifest-tiers.md`。
- **预设/示例库与模板画廊（首版已完成，2026-12-29）**：
  - `rmtool preset list|show ID [--var k=v ...]|templates [--json]`（`rmtool/presets.py`）：28 个预设（hooks 3 / events 3 / settings 4 / ui 3 / content 5 / workflow 8 / diagnostics 2）+ 14 模板画廊（覆盖 `templates.TEMPLATES`，含别名与注意事项）；`{{placeholder}}` 替换；纯只读；错误退出 2。
  - 校验：18 个 Lua 预设经真实 `rmod_check 0/0`；5 个 content 预设经真实 `mhgu.lua` `finalize()`；模板/工作流命令经真实 CLI 校验；发现上游 `lua-f1-page`/`p2-panel` 使用位置参数 `rm.setting_action` 与当前运行时 table 形式不符（已写入预设/gallery 注意事项，未改上游）。
- **Workbench 诊断/片段/Ports 表单（2026-12-29 批次）**：
  - 新 **诊断** 标签页（第 11 个）：Explain check（`explain --check --json`，逐条展示 error/warning + 主题 cause/fix/see）、Locale report（逐语言缺失/多余/空值/重复/解析错误 + `Fill dry-run`/`Fill missing keys (write)`）、Deps（顺序/依赖边/冲突/issues）；切换 mod 自动刷新；`--tab NAME|N`/`--select MOD|N` 便于直达/截图。
  - API Catalog **Copy snippet**（hooks/events/lua_api/wasm_imports/manifest/exports/content_fields；复制到剪贴板）；Ports **Build port (form)**（Module/Root/SDK/CC/NDK/Out → Fill build command/Run build；menu/map-port 仍走自定义命令）。
  - `--self-test` 扩展为 `explain=ok locale=ok deps=ok`（含坏 mod 非零 JSON/cause+fix、locale dry-run/--write/复检、deps 干净路径）；保留原有检查；截图 `docs/evidence/2026-12-29-m3-diagnostics.png`。
  - 限制：诊断一次只针对当前 mod；Locale fill 不建缺失语言文件（用 CLI `--create`）、不自动翻译/备份；Copy snippet 不进文件；Ports 表单只覆盖 build；Builder 表单尚未暴露 content 新参数。
- **调试（首版已完成，2026-12-29）**：
  - `rmtool explain [QUERY...]` / `--list` / `--json`：22 个主题的知识库（bad-game、bad-api、bad-version、bad-id、bad-kind、bad-section、bad-provides、bad-manifest、bad-entry、bad-wasm、bad-native、bad-lua、lua-unknown-api、locale、deps、deps-alias、deps-advisory、content、runtime-init、pack、audit-risk、not-found）；输出原因、修复、参考文档/命令；未知查询退出 2。
  - `rmtool explain --check MOD_DIR... [--json]`：运行 `rmod_check` 并把每条 error/warning 映射到主题（优先强匹配）；退出码沿用 check；未命中条目提示 `--list`。
  - 真实 bad mod 实测：unknown section/bad id/bad api/bad game/missing Lua entry/bad version range 均命中对应主题；`--check` 输出清洁。
  - 后续：冲突与审计摘要；与 Monster-Ports registry check 联动；更多运行时错误模式。

## M4 — 分发、审核与文档（首版完成，2026-12-30）

- **发布/审核流水线（已完成首版）**：
  - `rmtool release MOD_DIR [--out DIR] [--key PEM --pub PEM] [--report-only] [--force] [--siblings DIR] [--json]`：check/audit/inspect/locale/deps 汇总；默认生成 `<id>-<version>.rmod`（可选 Ed25519 签名+独立验签）、`release.json`、`RELEASE.md`（安装/人工游戏内清单 6 项/审计 hits/sha256/签名状态/工具版本）；`--report-only` 只读；校验失败不建输出；已存在拒绝覆盖（`--force`）；报告确定性无时间戳；`--pub` 无 `--key` 致命、`--key` 无 `--pub` 警告。
  - Workbench **发布** 标签页（第 14 个）：调用 `release --report-only --json`，显示就绪状态/风险/各检查摘要/审计 hits/locale 缺失/deps 顺序/人工清单；`Copy summary`；只读不写文件。
- **作者 CI 模板（已完成并真实 GitHub Actions 验证）**：`rmtool ci init [MOD_DIR] [--relink-ref REF] [--out PATH] [--mod-path REL] [--force] [--dry-run] [--json]` 生成 `.github/workflows/rm-mod.yml`（ubuntu+windows 矩阵，克隆公开 Relink，check/audit/pack/verify，上传 `.rmod`；根目录布局用 `.rm-ci/<id>` 暂存并剔除 `.git/.github/.gitignore/...`，tar 失败回退 `git ls-files`；`runner.temp` 仅 step 级 env；无私有工具/密钥依赖；签名步骤仅注释示例）。
  - 真实运行（临时仓库 `MEKCCK/rm-ci-demo`、`rm-ci-demo-sub`，已删除）：root 布局、`mods/hello-f1` 子目录、含空格/Unicode 路径、commit SHA ref、`workflow_dispatch`、强制 `git ls-files` 回退——ubuntu-latest + windows-latest 全部通过；上传归档仅含 mod 文件；发现并修复：job 级 `runner.temp` 导致工作流无法解析、root 归档夹带 `.github/.gitignore`、注释签名缺 `cryptography` 安装步骤。
- **分发（已完成首版）**：`rmtool index DIR`（包装 `pack index`；覆盖守卫、互斥 key/pub、格式校验、坏归档 rc1）；`rmtool install INDEX ID`（安全 id/路径/sha256 校验、`--dry-run`、拒绝覆盖、安装后 `rmod_check` 复检、JSON 报告）；`release --with-index`（打包/验签/报告后生成 `out/index.json`，摘要进报告/RELEASE.md；`--report-only --with-index` 非法；索引失败 exit 1 保留产物）；真实 `hello-f1` 签名发布+索引+安装+复检实测通过，重复安装拒绝覆盖。
- **Ports 体检/预检（已完成）**：`ports doctor`（checkout 必备文件/可选工具链/NDK/Relink header）、`ports check --json`（包装 registry 输出+退出码）、`ports build --dry-run`、`ports menu --dry-run`（sdk/cc/ndk/out 必填、zip/notes 成对与 notes 文件校验、zip 新路径/互异）、`ports map-port --dry-run`（source 内部结构+quest/species 匹配、template 本地 `qNNNNNNN.arc`、数值范围、out 不与 source 重叠）；均不执行脚本/不写输出；真实本地 Monster-Ports 通过（6 模块/6 hunts；build/menu/map-port dry-run 实测）。
- **PR #1（已合并）**：批量内容 `content batch`、`load-plan`（启用/顺序/冲突/环/JSON/DOT）、`templates` 可用性、locale 预览/确认/`--replace-empty`/回滚、`check --json` 双语修复 hints、Workbench 创建/加载计划/本地化面板与安全安装（暂存/保留旧版/回滚/拒绝同路径·嵌套·链接目标）；独立评审 MERGE（202 tests + 真实 SDK 验证）。见 `docs/evidence/2026-12-29-pr1-review.md`。
- **批量 style / 共存扫描 / Workbench 签名 UI / Relink PR 合并与再同步（2026-12-30 第四批，已完成）**：
  - `rmtool coexist [PATH ...] [--json]`（可选只读 Forge/RM 共存扫描）：识别 RM `mod.ini`（lua/native/wasm）与 Forge 产物（`.nro`、`mods/` 布局、`plugins/`、`forge*` 证据目录、`recomplauncher.json`）；输出计数/`both_present`/警告；只读不执行、不验证 Forge、不跟随符号链接、有界 BFS；真实 `examples` 19 RM/0 Forge、Relink 根 107 RM/0 Forge 无误报、混合临时目录 2 RM/6 Forge `both_present=true`；34 tests（30 便携 + 4 可选真实）+ 5 CLI tests；**旧 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro` 精确识别 + 共享 GU 表/同表 ID 冲突/先备份存档警告**（JSON 结构不变，仍为 `nro` artifact）；**限制**：启发式、不验证 `.nro`/版本/加载顺序、Windows 未实跑；Workbench 只读页/旧 SDK 标记与建议已于 2026-12-30 第八批补齐；`forge.count` 为产物计数、`recomplauncher.json` 不计入 `both_present`。
  - Workbench 发布页签名字段：Index `--sign-key`（`Use Pack key` 按钮，不隐式复用）/`--sig-out`；Install `--index-sig`（显式优先；为空且 Pack pub 非空时自动识别 `<index>.sig`；无 pub 时客户端报错）；签名结果预填 Install；自检 `sign=ok`、不写 index/不安装/不写 workflow；截图 `2026-12-30-workbench-release-signing.png`。
  - `MHGUXX-Relink` PR #71–#75（slamacraft）全部评审并合并：`e12d89e2` #71 WASM LDN endpoints、`b6b05890` #72 GU 狩技容量零槽提醒、`64da44d1` #73 hook 流量/跳过统计（`MHGU_RM_HOOK_STATS=1`）、`5929e463` #74 LDN UDP 端口重叠诊断、`d59841c0` #75 LDN 状态/虚拟地址/延迟补偿开关（`rm_native_net_ldn_status_v1`/`rm.net_ldn_status`/WASM）；发现并修复 #74+#75 测试顺序交互（`tests/test_runtime_mod.c` 重绑 `&ops`，2 行；修复后 test-runtime-mod 2244/0）；`make ci` 通过；#75 分支由 maintainer 编辑更新（fast-forward，无 force）。
  - 上游再同步（第三批）：`MHGUXX-Relink` 合并 upstream 3 提交 `834b001e`（旧合并归档清理/游戏自身文件时间戳不计）、`1839fbc6`/`f60c7d69`（道具栏滚轮音效/停留 0.5 s，#621）→ `5e455a82`；冲突：`runtime/hle/itembar.c`（本 fork touch/0.6 s 等待 + 上游 HUD peek/音效 hooks 合并）、`tests/test_settings_panel.cpp`（保留 fork 测试改动 + 上游 `arcmerge` 平台桩）、`docs/STATUS.md`（保留 fork + 追加同步记录）；`make -j`、`make ci`、`test-settings-panel`、`test-gu-content` 通过；已 push。
- **上游再同步（2026-12-30）**：`MHGUXX-Relink` 合并 upstream 2 个新提交（Late join 交付/补给箱 `c3411779`/`5ac30f67`）→ merge `ea74d0c8`；仅 `docs/STATUS.md` 冲突（保留 fork + 追加同步记录）；`latejoin.c` 与 upstream 一致；`make ci` 通过；已 push。
- **Workbench 片段/表单（M2/M3 收尾，已完成）**：API Catalog `Insert snippet`（追加到可编辑 `.lua/.c/.h/.hpp/.rs`，注释头+未保存标记；非代码/未保存冲突保护；回退首个 `.lua`）；Ports `Menu (form)`、`Map-port (form)`（真实脚本参数、必填/配对/整数校验、引号；`Fill`/`Run`）；自检/截图（`2026-12-30-workbench-ports-forms.png`）；未接入 `ports --dry-run` 预检（CLI 已提供）。
- **PR 评审非阻塞修复（已完成）**：`wasm-rust` 目标位于源示例内守卫；explain 新增 `missing aot module` / `mod.ini: line N` hints；batch JSON 暂存路径改写；content 元数据内联注释/控制字符拒绝、`.``-` 开头 mod id 默认 content key 明确报错；locale POSIX 硬链接回退；Workbench `--tab` 数字=视觉顺序、`--self-test-authoring` 输出、Windows NUL stdin。
- **索引签名/验签（2026-12-30 第三批，已完成）**：`index --sign-key` 生成 `<index>.sig`（`ed25519:<base64>` 对索引原始字节）；`release --with-index --key` 自动签 `index.json.sig` 并记入 `release.json`/`RELEASE.md`；`install --index-sig + --pub` 在解析/写入前验签（篡改/错公钥/格式错 → exit 1 不触碰目标，缺 pub → fatal 2）；`--force` 处理旧签名；缺 `cryptography` 给出安装提示；真实独立验签 + 篡改测试通过；tests CI 增加 `pip install cryptography`。
- **Workbench 分发/CI/预检（2026-12-30 第三批，已完成）**：Release 页新增 **Index / Install from index / Author CI**（index 构建、索引安装预检/安装、`ci init` 预览/写入 YAML/复制；显式操作/force 复选框/错误显示）；Ports 三个表单新增 **Validate**（插入 `--dry-run` 走真实预检，不写输出）；`--self-test` 增 `ci=ok`（含真实 `ci init --dry-run` 夹具、index/install 致命错误解析、纯命令/目标/引号/JSON 解析断言）；不写 index/不安装/不写 workflow 于自检内（另有临时 harness 17 项 + 手工 CLI 验证真实写入路径）。
- **教程/示例（2026-12-30 第三批，已完成）**：`docs/TUTORIAL.md`（12 节中文+英文摘要，67 次 CLI 调用实测，仅 11 次预期非零）；新示例 `workshop-kit-localized.json`（5 entries）、`workshop-kit-armor-set.json`（7 entries）均 `rmod_check 0/0`，`enabled.txt.example` 经 `load-plan` 验证；`examples/README.md`。
- **SDK 署名 / 上游再同步 / HAP 许可 / 旧 SDK 共存提示（2026-12-30 第五批，已完成）**：
  - MIT 署名核对：`runtime/gu/LICENSE-MIT` 与 `super-wzk/mhgu-mods` 当前 `LICENSE` 逐字节相同（MIT + Copyright (c) 2026 super-wzk and mhgu-mods contributors）；`THIRD_PARTY_NOTICES`/`runtime/gu/README.md` 链接改规范上游并注明 PR #41/#42 经 fork `a3905579045-alt/mhgu-mods`、适配基准 `2a3a72b1`→`0f76432b`、之后未适配；`README.md` §许可补 mhgu-mods 段落（含 accel-axe knivesphere）；PC `build/licenses/` 与现有 Android APK `assets/licenses/` 原已含 `LICENSE.txt`/`THIRD_PARTY_NOTICES.txt`；**鸿蒙 HAP 原先不带许可文本** → 打包 `rawfile/licenses/{LICENSE,THIRD_PARTY_NOTICES}` + `make test-license-bundle`（纳入 `make ci`）+ `docs/PORT-OHOS-MIGRATION.md` 说明。
  - SDK 更新评估：`super-wzk/mhgu-mods` `11c32cc2` 相对参考 `0f76432` +52 commits/300 files，主要为 `plugins/equipment-newtype`、`crates/equipment-newtype-core`、`docs/design`、`crates/mhgu-sdk`、`mhgu-ui` 等 Newtype 装备系统/技能/UI 插件与 SDK 内部扩展；Relink 无 newtype 适配，RM API/`mod.ini`/`mhgu.*` 契约未变 → **工具不追补 API**（API 由其他开发者补齐）；只保持署名/参考提交准确；旧 `mhgu-sdk.nro` 即该旧 SDK 内容插件，已由 `coexist` 专门提示。
  - 上游再同步（第四批）：`MHGUXX-Relink` 合并 `2b59a10b`（Menu mouse：装备箱每格保持指针、道具箱网格，#610）→ `827ed104`，无冲突；`make -j`/`make ci`（`test-runtime-mod` 2244/0）通过；已 push。
- **依赖分级 / provides 别名 / advisory 工具对齐（2026-12-30 第六批，已完成）**：
  - 背景：Relink loader/`rmod_check`/`rmod_list` 落地六段依赖（新增 `[recommends]`/`[suggests]`/`[soft_conflicts]`）、`[mod] provides` 别名、精确 id 优先/多 provider、环参与者+边、启动/F1 诊断；旧 `deps`/`load-plan` 会把合法新模组误判为 `unknown section`/`missing dependency`。
  - `deps`：六段解析 + provides 校验（`bad-provides`：空/超 16/坏别名/重复/与 id 相同）+ 别名解析 + advisory（`advisories`/`soft_conflicts`；`recommends-*`/`suggests-*`/`soft-conflict`/`peer-invalid`）+ 跨段重复 `duplicate-dependency` + loader 等待模型（required/optional 任一匹配 provider；after/before 全部目标；多 provider 不产生假环）+ 环回显参与者与边（`dependency cycle: a -> b -> a (a requires b; b requires a)`；`load-order cycle` 同理）；`mods[].provides`/`aliases`/`soft_conflicts`/`advisories` 新字段；旧字段/旧边形状不变。
  - `load-plan`：同套六段/provides/别名/advisory 语法；`recommends`/`suggests`/`soft_conflicts` 作为 advisory 边（`advisories` 列表，不影响 `ok`/exit）；required 任一 provider 成功/全部失败才失败传播；`after`/`before` 支持别名；环报错 `dependency/load-order cycle among: <全部 pending 参与者> (<边列表>)`，被环阻塞依赖者标 `blocked`；新增 `aliases`/`advisories`，别名边附 `alias`/`providers`（否则保持旧边形状）。
  - `explain`：新增 `bad-provides`、`deps-alias`、`deps-advisory` 主题（共 22 个）；`deps` 覆盖带边环/别名/重复目标/自引用；`bad-section` 更新为六段+provides；`bad-provides`/别名/advisory 消息不再误落 `bad-manifest`。
  - `presets`：新增 `manifest-tiers-provides`（28 预设）；`workflow-deps`/`workflow-explain` 更新六段/provides/advisory/新主题/`load-plan` 示例。
  - 示例/文档：新增 `examples/tiers-demo/`（`lib-a`/`lib-b`/`nice`/`rival`/`user`，覆盖 provides、required/recommends/suggests/soft_conflicts、after 别名）；README/ROADMAP/AUTHORING/TUTORIAL/ARCHITECTURE/Workbench README 更新；`catalog` 真实计数更新为 21/23/60/184/183/21/15。
  - 真实对照（`examples/tiers-demo` + 临时 fixture）：`rmod_check user` **0 error / 2 warning**（suggests 缺失、soft_conflicts 命中）；`rmod_list --check` **exit 0**、`Problems: none`、`Load order: lib-a -> lib-b -> nice -> rival -> user`（与本工具 `load-plan` 一致）；`rmtool deps`/`load-plan`/`release --report-only` `ok=true`、无 false `unknown section`/`missing` 错误、advisory 仅 warning；`rmtool check`/`list --check` 仍委托上游 → 天然支持新契约。
  - 测试：`test_deps` 47（+16）、`test_load_plan` 17（+8；含 2 个可选真实对照）、`test_rmtool` 62（+1）、`test_presets` 75（+1）、`test_fixes` 27（+1）；默认 **545 tests OK（17 skipped）**、设 `MHGUXX_RELINK` **545 OK（0 skipped）**；`git diff --check` 干净；见 [`docs/evidence/2026-12-30-rmtools-manifest-tiers.md`](evidence/2026-12-30-rmtools-manifest-tiers.md)。
  - 限制：`deps`/`load-plan` 仍是静态预检（不加载模组/不验证运行期 hook 冲突）；advisory 目标的 `*-invalid`/`peer-invalid` 细分码是本工具对上游“视为缺失”的增强；Workbench 面板沿用既有 `edges`/`conflicts`/`issues`/`cycles`/`order` 展示，`aliases`/`advisories`/`soft_conflicts`/`provides` 与环边明细已由第七批 UI 在 Deps/Load-plan 渲染（见下）。
- **内容构建器扩展（2026-12-30 第八批，离线验证；Linux/Windows CI 通过）**：
  - 新增 `custom=true` 风格构建器（`content new --type style --custom` / batch `"custom":true`；显式 `style_id` 10–65535 / `art_slots` 0–3 / `controller`+`controller_input`、单 `kinds`、`arts` 1–190 过滤、`moves`/`hunter_arts`/`motion_banks`/`sync`；`stock`/`swap_x_a`/`registered`，`registered` 原子提交 `styles`+`controllers` 批次；按 `mhgu.lua` `validate_style`/`native_batch` + 后端校验镜像）。
  - 新增 `quest`/`map`/`monster`/`recipe` 元数据构建器（`mhgu.quest/map/monster/recipe` + `content_id` claim/alloc + `content_meta`；`recipe` 必填 kind/交叉引用）；`map`/`quest` 支持 `--native` 原生行（map 28–99/areas 1–13；quest_id ≥10000000、类别/星级/group/unlock/required_species/required_map/player_start_area/prowler）；`recipe` 原生行仅 batch 且需同批原生武器（shop/forge/upgrade/derive + materials）；`content batch` 支持全部新类型、`native` 对象、重复/交叉引用校验。
  - 明确不支持/手写：原生 `monster`（需资源/行为/动作图，无头不可验证）、`amulet`（tiers+skill_pools+slot_pools 原子 bundle，输入形态待定）、RM 内容预设（`effect_presets`/`trait_presets` 需模板提供者，且 `rmtool preset` 是代码片段库与 RM 预设无关）、独立 `controller`、`gauge`/`commands`/Lua 回调/`weapon.smithy`/原生 `weapon_type`。
  - 验证：真实 `rmod_check` 0/0 + 真实 `lib/mhgu.lua` mock host（Lua 5.5.1 & LuaJIT）核对原生批次 JSON/claim/content_meta；`test_content_custom` 20 + `test_content_metadata` 17（+37），默认 **588 tests OK（25 skipped）**、设 `MHGUXX_RELINK` 时 588 OK（0 skipped）；未运行 Relink `make test-gu-content`/`test-runtime-mod`（未改 Relink），真实游戏内行为未验收；证据 [`evidence/2026-12-30-content-builders.md`](evidence/2026-12-30-content-builders.md)。
- **Workbench UI 重做 + CI 可执行签名（2026-12-30 第七批）**：
  - UI：`ui_theme.h` 设计系统（深/浅 token、5 档字体、按钮/胶囊/徽标/卡片/空状态）、84px 顶栏、300px 侧栏（搜索/双行/kind 状态点）、自绘 14 标签条（分组+徽标）、可折叠等宽日志、14 页统一重排；Deps/Load-plan 渲染 `provides`/`aliases`/`advisories`/`soft_conflicts`；before/after 截图（10 张）入库 [`evidence/2026-12-30-workbench-ui-redesign.md`](evidence/2026-12-30-workbench-ui-redesign.md)；本地 + Linux/Windows CI（`RM Workbench build` 2/2、`RM tools tests` 6/6）通过；`--self-test`（`exports=65 wasm_imports=195 lua_api=193`）与 14 tab 冒烟通过。
  - CI 签名：`ci init --sign`（默认输出逐字节不变）生成 Ed25519 签名/验签步骤——GitHub Secrets `RM_SIGNING_KEY_B64`/`RM_PUBLIC_KEY_B64`；双 secret→`pip install cryptography`+临时解码+`pack --ed25519-key`+`verify --ed25519-pub`+清理；缺失→warning 回落未签名；单 secret→error；`pull_request`（非 `pull_request_target`）；JSON payload 增 `sign`/`secrets`；AUTHORING 新增「签名、CI 签名与信任锚/密钥轮换」；证据 [`evidence/2026-12-30-ci-signing-trust.md`](evidence/2026-12-30-ci-signing-trust.md)；`test_ci` 18→24、全量 **551 tests**；真实 GitHub Actions 三态已实跑（临时作者仓库 `MEKCCK/rm-sign-ci-test`，已删）：无 secret→warning+未签名成功、单 secret（仅私钥/仅公钥）→error 失败、双 secret→签名+验签通过；实跑发现无 secret 缺 `::warning` 并修复（`ci.py` + `test_sign_workflow_unsigned_fallback_warns`），见 `evidence/2026-12-30-ci-signing-real-actions.md`。**密钥轮换/吊销演练**（真实临时仓库）：K1→K2 同时换两 secret→新产物 K2 验签通过、旧产物仍用 K1 验签通过；不配套（私钥 K2+公钥 K1）→ verify `ed25519 signature mismatch` 失败；删除两 secret→unsigned+warning；见 `evidence/2026-12-30-ci-signing-key-rotation.md`。
- **CI 密钥/secrets 自动化 + 发布归档（2026-12-30 第十二批；Linux/Windows CI 通过）**：
  - `ci keys --out DIR [--force] [--json]`：与 `pack keygen` 同格式 Ed25519（119B 私钥/113B 公钥）+ 单行 base64 文件（`.b64`）+ 公钥 SHA-256 指纹；私钥 PEM/base64 不出现在 stdout/stderr/JSON；已存在需 `--force`。`ci secrets --repo OWNER/REPO (--key-dir DIR | --revoke | --status) [--dry-run] [--no-verify] [--json]`：配套校验；base64 仅经 stdin 写 `RM_SIGNING_KEY_B64`/`RM_PUBLIC_KEY_B64`；默认 `gh secret list --json` 校验；`--status` 只列名/时间/state；`--revoke` 幂等删两 secret 并 warning 旧签名仍有效；`--dry-run` 不调用 `gh`；gh 缺失/401/403/404/网络分类；部分成功 exit 1；`gh` 输出脱敏 `***REDACTED***`；旧版 gh 纯文本回退。32 tests（fake gh on PATH + 真实 `pack --ed25519-key`/`verify`）；真实临时仓库 `MEKCCK/rm-ci-secrets-test`（已删）实跑 set→R1 签名 run→轮换 K2→旧归档仍 K1 验通→revoke→unsigned 回落+warning；真实 404/无效 token 错误分类验证。证据 [`evidence/2026-12-30-ci-secrets-automation.md`](evidence/2026-12-30-ci-secrets-automation.md)。
  - `release --archive [--archive-name FILE]`：确定性 `<out>/<id>-<version>-release.zip`（仅本次产物 + 排序 `SHA256SUMS`；固定 1980 时间戳/0644/字典序/ZIP_STORED；原子 replace；`--force` 才覆盖；`--report-only` 拒绝；失败/索引失败不留 ZIP；`bundle` 字段 additive 记录 sha256/size/entries/manifest_sha256，默认行为/键序不变；ZIP 内 `release.json` 为无 `bundle` 的归档前清单）。`release [MOD_DIR] --verify-archive FILE [--json]` 只读校验（ZIP/CRC/安全扁平条目/必需文件+可选索引/`SHA256SUMS`/交叉一致；无 Relink/不写文件；exit 0/1/2）；**不验证 Ed25519 签名/发布者身份**（仍需 pin 公钥 `pack verify`/`install --index-sig --pub`）。23 tests（22 便携 + 1 可选真实 SDK；真实 Relink 下 `RealReleaseArchiveTest` 通过）。
  - 限制：无原子多 secret 更新（两次顺序 `gh secret set` 中间态 fail-fast）；仅仓库级 secrets（无 Environment/GHES）；fork PR/Environment 未实跑；旧指纹退役/重签/公告为人工流程；`--verify-archive` 不替代签名验证；跨 Python 版本/不同 `--out` 归档字节可能不同；Workbench 发布页未接 `--archive`。
- **内容构建器扩展 3（2026-12-30 第十一批，离线验证；Linux/Windows CI 通过）**：
  - schema 核实：`NativeWeaponJson` 含 `effects`/`traits`（`bind_weapon`），但上游 `mhgu.weapon` 不透传；`item` 的 `JsonItemEntry` `deny_unknown_fields` 且非 `EquipmentTarget` → 不支持。
  - 实现：`content new --type weapon --effects/--traits` 与批量 weapon 条目经 `mhgu.native_rows({weapons=[{weapon=<class>,equipments=[row]}]})` 生成原始 `weapons` 行（字段同 `mhgu.weapon` 行，`kire_type`→`sharpness_type`、`kire_level`→`sharpness_level`，内联 `weapon_piece` claim/`content_meta`，与 amulet/presets 合并一次 native_rows）；跨 store/params/深度校验复用 armor 语义；绑定武器不是 `mhgu.weapon` 条目（`weapon_entry`/`get` 不认识、`finalized` 计数不含、不能作原生 recipe `target`/`to`，构建器报错）；`item` 绑定明确报 schema 错误不硬造；无绑定静态输出不变。
  - 验证：真实 `rmod_check` 0/0 + 真实 `lib/mhgu.lua` mock-host（Lua 5.5.1 & LuaJIT）核对原始 `weapons` 行/claim/meta/行等价/claim 冲突/极简宿主；`test_content_bindings` 24（16 便携 + 8 真实；`test_content_presets`/`test_content_amulet` 4 处旧断言按新行为更新）；默认 **648 tests OK（40 skipped）**、设 `MHGUXX_RELINK` 时 648 OK（0 skipped）；真实游戏内未验收；证据 [`evidence/2026-12-30-content-item-weapon-bindings.md`](evidence/2026-12-30-content-item-weapon-bindings.md)。
- **内容构建器扩展 2（2026-12-30 第九批，离线验证；Linux/Windows CI 通过）**：
  - 新增 `amulet` 原生 `amulets` bundle 构建器（`content new --type amulet --amulet-file FILE` / 批量 `native:{tiers?,skill_pools?,slot_pools?}`；tier ID 11–255、price u32、rarity u8、name/details、skill pool 0–7 全字段+`min<=max`、slot pool 0–3+4 个 `probs` 和 ≤100；多条目合并为一个 `amulets` 对象；tier 重复/未知字段/元数据/名称拒绝）。
  - 新增 RM 内容预设 `effect_preset`/`trait_preset`（内容键即预设名；`template` XOR `preset`；内置 `mhgu:*` 模板名单与 store 匹配；`params` 按 `native_json` 限制；同批链≤8/无环/不跨 store；自定义 provider 透传）；`armor` 新增 `effects`/`traits` 绑定（字符串 preset/Auto 语义 + 批量 `{template,preset,params}` 对象；同批跨 store 校验）；`content new` 新增 `--amulet-file`/`--template`/`--preset`/`--params`/`--effects`/`--traits`；`content batch` 支持全部新类型/字段。
  - 验证：真实 `rmod_check` 0/0 + 真实 `lib/mhgu.lua` mock host（Lua 5.5.1 & LuaJIT）核对 `amulets` 合并/`effect_presets`/`trait_presets`/`armor.effects`/`traits`；新增 36 tests（`test_content_amulet` 15、`test_content_presets` 21），默认 **624 tests OK（32 skipped）**、设 `MHGUXX_RELINK` 时 624 OK（0 skipped）；未编译/运行 Relink GU 后端 Rust 校验器（ARM no_std guest 无宿主测试靶），真实游戏内行为未验收。
  - 仍手写/未支持：模板实现（自定义 effect/trait provider）、`item`/原生武器上的 `effects`/`traits`、独立 `controller`、原生 `monster`（阻塞点见证据）、`gauge`/`commands`/Lua 回调、原生 `quest.intro`/`icons`；证据 [`evidence/2026-12-30-content-amulet-presets.md`](evidence/2026-12-30-content-amulet-presets.md)。
- **Workbench 页面补齐（2026-12-30 第八批，Linux/Windows CI 构建+自检通过）**：
- **Workbench 源码编辑器增强（2026-12-30 第十批，Linux 本地构建/自检/离屏验证；Linux/Windows CI 通过）**：
  - 新增纯 `workbench/src/undo_stack.h`（`editor::UndoStack`：快照撤销/重做 + 已保存基线；100 步/8MiB 上限、去重、撤销后新编辑清空 redo、超限淘汰最旧并保留当前）与 `workbench/src/syntax_highlight.h`（Lua/JSON/INI/Plain 逐行 tokenizer、`split_lines`/`expand_tabs`/`clip_utf8_prefix`/CJK 检测）。
  - Files `##file-edit` 与 Manifest `##manifest`：`Ctrl+Z`/`Ctrl+Y`/`Ctrl+Shift+Z` + 工具栏 `撤销`/`重做`（禁用态 + tooltip）、`已修改` 按已保存基线、Save 保留历史并移动基线、切文件/重载/切模组重置历史、`InputTextMultiline` 关闭内置撤销（`NoUndoRedo`）避免双重撤销、聚焦时 `ImGui::GetInputTextState()->ReloadUserBufAndMoveToEnd()` 重载快照、外部编辑器路径框不劫持、`Insert snippet` 可撤销。
  - 只读 >96KB 文本默认带行号高亮预览（Lua/JSON/INI；其他纯文本回退；CJK 行回落正文体；横向滚动、固定行号 gutter、2048 字节/行渲染上限）；可编辑文件保留纯文本编辑器 + `高亮预览`/`返回编辑` 切换当前缓冲区只读预览；Manifest INI 预览。
  - 自检末尾追加 `editor=ok highlight=ok`（纯 UndoStack/tokenizer 断言 + `.work/workbench-selftest/editor-mod` 状态级集成夹具）；旧 token/顺序不变；`--file`/`--file-preview`/`--editor-demo` 新参数；`-DRM_WB_QA` 构建的 `RM_WB_QA=editor` 离屏键盘/工具栏注入验证（磁盘 `原文件+注释+R` 比对 + 末帧脏态/重做 tooltip）；7 张 1360×860 截图 + [`evidence/2026-12-30-workbench-editor.md`](evidence/2026-12-30-workbench-editor.md)；`rmtool/` 未改，624 tests 不变；`--ports` 由 CI（Relink examples workspace）覆盖；未 push。
- **Workbench 依赖图（2026-12-30 第十一批，Linux 本地构建/自检/离屏验证；Linux/Windows CI 通过）**：
- **Workbench 编辑器查找/跳行/复制（2026-12-30 第十三批，Linux 本地构建/自检/离屏验证；Linux/Windows CI 通过）**：
  - 新增纯 `workbench/src/editor_find.h`：`line_offsets`/`line_of_offset`（与 `split_lines` 一致）、`find_matches`（非重叠、ASCII 大小写折叠、UTF-8 安全、非 ASCII 字节精确、跨行/CRLF 行号）、`expand_tabs_mapped`（4 列制表展开 + 原始→显示字节映射）、`resolve_jump_line`（`123`/`:123`、空白、越界钳制、0/负数/非法/溢出/空）、`plan_copy`（空/NUL 拒绝、UTF-8/多行允许）、`FindState`（open/close/refresh/step 环绕/jump/选区请求/覆盖层一次性滚动/复制反馈/`count_label`）。
  - Files/Manifest 共用 `draw_editor_find_controls`：`Ctrl+F`/`查找` 打开内联查找栏（查询框全选旧查询、`n/m` 计数 `0/0`/`0/m`、`上一个`/`下一个`、`Enter`/`Shift+Enter`、`区分大小写`、`Esc` 关闭）；高亮预览 + 只读 `源码文本` 预览（新 plain 模式，替换原 `ascii_code_box` 预览路径）绘制全部匹配（浅琥珀）+ 当前匹配（强琥珀+描边）+ 跳行整行 accent 色带/行号高亮/左条，按需纵向/横向滚动且只画可见行；编辑模式用 `ImGuiInputTextState::SetSelection` + `CursorFollow` + `SetKeyboardFocusHere` 把光标/选区与滚动移到匹配/行首，`Esc` 用 `SetKeyOwner(Escape, LockThisFrame)` 只关查找栏不触发 InputText 取消/回退；`行号` 输入 + `跳转`/`Enter`（越界钳制到最后一行并提示、非法/空报错；成功保留查询+全部匹配并清当前匹配，计数 `0/m`；与查找共存/互相清反馈）；`复制全部`（可编辑缓冲含未保存修改、只读 >96KB 已读字节不含截断提示、`mod.ini`；空内容禁用、含 NUL 拒绝，永不复制二进制/占位）与 `复制路径`（绝对路径）+ 工具行/顶栏/日志反馈；`Ctrl+Z`/`Ctrl+Y` 在查询/行号输入框聚焦时不劫持编辑器撤销；`Ctrl+F` 仅 Files/Manifest 页且不劫持顶层路径编辑/外部编辑器路径框/弹窗。
  - 启动参数 `--find QUERY`/`--jump-line N|:N`/`--copy-demo`（只改 UI/剪贴板状态，不写文件）；`--self-test` 末尾追加 `find=ok`（`self_test_find_pure` + `.work/workbench-selftest/find-mod` 状态级夹具：可编辑/只读 >96KB/二进制/空文件/Manifest/NUL 复制守卫；旧 token/顺序不变）；`-DRM_WB_QA` 六段脚本（`RM_WB_QA=find|editfind|editjump|editesc|manifestfind|jumpcopy`）真实键鼠注入验证（查找计数/大小写/`Esc` 保留查询/编辑区真实选区 257..262→285..290/跳行光标 1037/剪贴板 1414 与 113 字节 `match=1`/`editesc` 不清空编辑器）；11 张 1360×860 截图 + [`evidence/2026-12-30-workbench-find.md`](evidence/2026-12-30-workbench-find.md)；`--self-test` 带绝对 `--ports` 得 `ports=6 ... graph=ok find=ok`；`authoring` 当前 `mods=20 ready=19 ... problems=1`（Relink examples 上游新增模组的既有数据问题，rc0）；`rmtool/` 未改，648 tests 不变（基 `3c521c4`）；未 push。
  - 限制：编辑区无匹配底色 overlay（`Enter`/按钮把焦点交给编辑器显示选区；切 `高亮预览` 看全部高亮）；大小写仅 ASCII；查询单行；预览 2048 字节/行渲染上限（计数/跳行仍按原始文本）；只读 >96KB `复制全部` 只复制已读字节；自定义预览无文本选区/`复制选区`；复制反馈常驻无自动消失；`Esc` 吞键仅查找栏打开时；QA 仅 Linux 离屏 + `-DRM_WB_QA` 构建，未在真实 Windows/macOS 桌面/剪贴板/输入法下验证。
  - 加载计划 `表格 / 依赖图` 切换（与 `检查工作区` 同行，表格视图行数/内容不变）+ `--graph`（独立使用等价 `--graph --tab load-plan`；显式 `--tab` 不抢页；`--tab` 0..14 映射不变）；只读 `rmtool deps --json <workspace>`，按工作区缓存，`scan_mods()` 清空；界面首次进入/刷新先 loading 帧再同步运行；错误（`依赖图加载失败`/`依赖图不可用` + exit + CLI 摘要 + 原始输出 + 重试）、0 模组空态、0 边提示、`graph running/loaded/issues/failed/unavailable/selected` 状态与日志 `[graph] ...`；仅图视图时标签徽标回退图的问题数（表格快照优先）。
  - 新增纯 `workbench/src/dep_graph.h`：JSON→模型（别名→首个 provider + 全部 candidates、可选/缺失、生效冲突/软冲突、推荐/建议、顺序边去重、未解析/无效节点、`issues` 归属、`cycles[]` + 依赖/顺序边 SCC 回退/自环、计数）；`edge_label` 中英（`->` 代替 U+2192）；确定性分层布局（SCC 凝聚 + 最长路径 + barycenter + `max_rows=7` 均衡换列 + 多列层首/末列边界放置 + 标签宽度层距 + 同层右侧嵌套弧/自环/S 曲线 + 平行边偏移）；`fit_view`/坐标变换/`distance_to_route`。
  - ImDrawList 渲染：画布顶部统计胶囊（模组/关系/别名/冲突/环/未解析/错误/警告）+ 操作提示 + `成环 N` + 环标签；层带；节点卡片（色条、id、版本·kind、`#` 加载序号、`环`/`!`/`?` 徽标、未解析虚线橙框、无效红框、成环红框+发光、选中 accent、hover）；边（必需实线/可选点线/别名虚线+标签/缺失红/硬冲突红/软冲突橙/推荐紫/建议灰/顺序灰长虚线/环红粗线、箭头、平行错开）；9 项图例与绘制共用样式；节点/边 tooltip（路径/加载顺序/provides/环/issues；关系含 range/providers/issue/别名链）；点击节点选中侧栏（`same_path` + id 回退；未解析/图外节点只提示）；左键/中键/右键拖拽平移、滚轮光标锚点缩放 0.35..2.4、`−`/`+`/`适应`。
  - 自检末尾追加 `graph=ok`（旧 token/顺序不变）：`depgraph::self_test()` 纯断言（合成 12 节点：a⇄b+自环+别名+可选+缺失+生效/未生效冲突+软冲突+建议+顺序别名+无效+未解析；SCC 回退；布局/路由/fit/标签/非法输入）+ `.work/workbench-selftest/graph-ws` 状态级夹具（8 模组真实 CLI → 11 节点/10 边/1 环/3 未解析/1 冲突/4 可选/2 别名/3 未满足；点击 `consumer` 选中、未解析不可选、`scan_mods` 清空、缺失/空工作区错误态）；`--graph` 5 张截图（examples 20 模组/1 边/1 无效；tiers 别名+顺序别名+软冲突+建议；cycle 环+硬冲突+缺失+未解析；error；no-edges）+ `RM_WB_QA=graph` 点击/tooltip 截图，共 6 张 + [`evidence/2026-12-30-workbench-graph.md`](evidence/2026-12-30-workbench-graph.md)；`rmtool/` 未改，624 tests 不变；未 push。
  - 限制：布局为确定性启发式（入边节点 >7 的目标层或跨多层边可能穿节点；同层少数互指关系弧/标签偏近）；别名多 provider 只连首个候选（tooltip 列全候选；按范围选择仍以表格/CLI 为准）；未生效冲突声明不画边；同步运行无进度条；平移/缩放/切换按钮未做离屏点击注入（点击选中已 QA 验证）；未在真实 Windows/macOS 桌面目视验证。
- **仍待做**：发布/密钥流程剩余（fork PR/Environment secrets 实跑、原子多 secret 更新、旧指纹退役/重签/公告演练；`--verify-archive` 只保内部完整性，发布者身份仍需 pin 公钥签名验证；`ci keys`/`ci secrets` 见 `evidence/2026-12-30-ci-secrets-automation.md`，`release --archive` 见 `evidence/2026-12-30-release-archive.md`）；示例站/教程站点化；与 Relink docs 单源同步；真实游戏/Android 验证发布产物；`ports` 真实构建端到端（需 assets/NDK/MinGW）；内容构建器剩余：模板 provider 生态、`item` 绑定（后端不支持，已文档化）、原生 `monster`、独立 `controller`、`gauge`/`commands`/Lua 回调（如需要）；coexist 的 Windows/真实 `.nro`/真实旧 `mhgu-sdk.nro` 验证；Workbench 真实 Windows/macOS 交互验证、工作区总览异步化/进度条与更大工作区性能、源码编辑器编辑区实时高亮/替换/正则/多文件查找/历史持久化、依赖图布局优化（大图/多 provider 边/环弧避让）与异步计算；HAP 真机/新工具链验证 license rawfile 打包。

## 跨里程碑原则

1. **上游单源**：RM API/规范/SDK 以 `MHGUXX-Relink` 为准；Monster-Ports 的垂直构建/登记以 `MHGUXX-Monster-Ports` 为准；工具只编排/索引/呈现，不另立规则。
2. **先复用**：现成工具留在原仓库，不复制/不 fork；只通过 `rmtool` 发现与调用；需要改动垂直工具时到对应仓库提 PR。
3. **无游戏数据**：仓库与 CI 不包含、不下载、不生成游戏原始资产/存档；测试用假数据/合成数据。
4. **RM-only**：不引入 Forge/NRO/MHguSDK 依赖；不复制 SDK 内部资产工具。
5. **可测试、可脚本化**：CLI 输出支持 `--json`；任务尽量可用脚本/CI 重复验证。
6. **跨平台（Linux + Windows）**：CLI/测试/Workbench 在 Linux 与 Windows 上都需可用；CI 用双平台矩阵；避免 POSIX-only shell/路径/编码假设；显式 `PYTHONUTF8`/UTF-8 解码；含空格路径需正常。
7. **临时文件在仓库 `.work/`**：本地测试/构建把 `TMPDIR` 指向 `.work/tmp`（`Makefile` 已设置）或用 `RMTOOL_TEST_TMP`，不占用用户 `/tmp`；`.work/` 已 gitignore。
