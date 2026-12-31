# 架构说明（M0–M3）

## Runtime preflight

`preflight.py` 只为 CLI 注册三个命令。兼容规则留在外部团队库，仅在显式调用 `compat` 时执行指定检出的脚本。`log-review` 在本地逐行分析日志。`universal.py` 复用依赖分析器的清单解析，显式指定 `--out` 才写 ZIP。现有 SDK 打包、Workbench 和 MCP 权限保持不变。

## 1. 定位

`MHGUXX-RM-Tools` 是 **Runtime Mods（RM API）** 模组作者的开发工具层，不是游戏运行时、不是 SDK 的 fork、不是资产编辑器。

权威来源：
- **`MHGUXX-Relink`**：运行时、RM SDK（`sdk/runtime-mod/`：`mod_api.h`、`rmod_wasm.h`、`lib/*.lua`、`examples/`、`rmod_new.py`/`rmod_list.py`/`rmod_check.py`/`rmod_audit.py`/`rmod_pack.py`）与文档（`docs/RUNTIME-MODS-*.md`）。
- **`MHGUXX-Monster-Ports`**：现成的垂直构建/登记工具（`tools/registry.py`、`build_menu.py`、`build_port.py`、`map_port.py`、`quest.py`、`fourth_gen.py`、`pub_quests.py`、`arc_tool.py`、`texwrite.py`、`tower_icons.py`、`source_check.py`）及 `ports/` 配方、`menu/`、`tests/`、CI。

本仓库只做**作者工具/体验层**：定位并严格调用上述两处工具、索引文档、提供统一 CLI/JSON 和未来的桌面 Workbench；不复制、不 fork、不改写它们。

## 2. 边界与不做的事

- **Forge 无关**：不调用 Forge API、不读 Forge 内部状态、不生成 `.nro`/Forge 清单；`mods/nativeNX/plugins` 不在工具写入范围。上游文档/示例里的 `forge-*` 命名是历史/兼容命名，不是本工具的 Forge 集成。
- **资产工具不在核心范围**：ARC/纹理/模型/动画/音频/任务等资产编辑由 SDK 内部工具或其他仓库负责；`ports run arc-tool/texwrite/tower-icons` 只是透传 Monster-Ports 已有工具，不是本仓库开发资产编辑器。
- **不改上游仓库**：`rmtool` 不写 `MHGUXX-Relink` 或 `MHGUXX-Monster-Ports` 检出；`api` 只读；Relink 命令调用上游脚本；ports 命令调用 Monster-Ports 脚本。需要改动时到对应仓库提 PR。
- **不含游戏数据**：不下载/不打包/不生成游戏原始文件、存档；测试只用假目录/合成文本。
- **不运行不可信 mod**：M0 只做静态/工具链编排；未来的运行/测试功能必须由作者显式触发并提示风险（RM API 信任模型见上游 API 文档）。

## 3. M0 组件

```
rmtool/
  cli.py        argparse 子命令；用户交互/输出；错误码；原始参数透传
  relink.py     discover_relink()：--relink / MHGUXX_RELINK / cwd 向上 / 同级 MHGUXX-Relink
                RelinkRepo：工具路径/存在性、git 版本、run_tool()（继承调用方 cwd）
  ports.py      discover_ports()：--ports / MHGUXX_MONSTER_PORTS / cwd 向上 / 同级 MHGUXX-Monster-Ports
                PortsRepo：工具别名/存在性、run_tool()（cwd=Monster-Ports 根，python -B）
  apiindex.py   api_files()：docs/RUNTIME-MODS-*.md + sdk/runtime-mod/**（md/h/lua/c/rs）
                search() / headings() / stats()：只读检索与统计
  catalog.py    build_catalog()：从 runtime/**/*.c、tools/check_host_symbols.py（AST 字面量，不执行）、
                rmod_wasm.h、RUNTIME-MODS-API.md、mod.ini.example 提取 hooks/events/exports/
                wasm_imports/lua_api/manifest/content_fields
  templates.py  create()：简单模板委托 rmod_new.py；wasm-rust 复制上游示例、改写 Cargo/mod.ini、
                生成跨平台 build.py 与预构建 wasm；Lua 示例模板复制上游 example、改写 mod.ini/README；
                生成后跑 rmod_check
  inspect.py    inspect_target()：解析 mod.ini；WASM 二进制 sections（import/export）解析并与 catalog
                已知导入交叉核对；Native magic 识别 + 可选 llvm-nm/nm 符号检查；Lua 入口检查；不执行 mod
  content.py    create_content_mod()/validate_mod_metadata()：M3 内容构建器（item/armor/weapon/style；本地化名称/描述、多级武器/防具、可选统计；style 静态 mhgu.style 非 custom，`--base/--kinds/--art-slots/--arts/--style-id`）；
  coexist.py    只读 Forge/RM 共存扫描（mod.ini/.nro/mods/plugins/forge*/recomplauncher.json；有界 BFS、不跟随符号链接、不写不执行、不验证 Forge）；
                校验原生 ID/字段、元数据安全（拒绝控制字符/内联注释导致的 INI 截断）、默认 content key；复制 SDK lib/，生成 mod.ini/main.lua/README，并调 upstream rmod_check
  batch.py      JSON 规格一次生成混合内容模组（item/armor/weapon/style；style 键 `content_key`/`key`/slug `id`/默认 `<mod>:style/<n>`；暂存→rmod_check→发布；拒绝覆盖/重复字段/越界原生值；JSON 报告路径改写为最终输出）
  load_plan.py  enabled.txt + 六段依赖/provides 别名/advisory + loader 等待模型预测加载顺序与环（text/JSON/DOT；参与者+边；与 runtime/rmod_list 对齐）
  deps.py       analyze()/format_text()：M3 依赖/版本/冲突/advisory/load_order 分析（六段、provides 别名/多 provider、环参与者+边、advisories/soft_conflicts、issues）
  release.py    release 流水线：check/audit/inspect/locale/deps + 可选 pack/verify + --with-index + release.json/RELEASE.md（确定性、拒绝覆盖、失败不产生输出）
  distribution.py index/install 包装：index 格式/覆盖/key-pub 互斥校验 + Ed25519 索引签名/验签（`ed25519:<b64>` 对原始字节）；install 安全 id/路径/sha256 校验、`--index-sig` 前置验签、dry-run、覆盖守卫、rmod_check 复检、JSON 报告
  agent.py      2026-12-31：Agent/MCP 接入（`mcp` stdio JSON-RPC 服务器、25 工具注册表/JSON Schema/annotations/根限制/写门控、`agent manifest/config/call`、信封与 isError、line/Content-Length 帧）
  ci.py         作者 GitHub Actions 工作流生成（Linux+Windows；克隆公开 Relink；check/audit/pack/verify/upload；根目录 .rm-ci 暂存并 prune 仓库杂项，tar 失败回退 git ls-files；runner.temp 仅 step env；真实 Actions 验证）
  presets.py    list/get/render_preset() + list/get_template()：M3 28 预设 + 14 模板画廊（纯只读数据/占位符；含 manifest-tiers-provides）
  explain.py    TOPICS/explain()/explain_messages()：M3 错误解释知识库（22 主题：正则+关键词评分；含 bad-provides/deps-alias/deps-advisory；--check 用强匹配优先）；
  locale.py     report()/fill()：M3 本地化；按上游 rmod_check 规则解析 locales/*.ini（LANGS=8 语言、默认/mod 段、
                #/; 注释、行内注释），报告缺失/多余/空/重复/解析错误，dry-run/--write/--create 追加缺失键
```

### 3.1 检出定位

Relink 与 Monster-Ports 采用同一优先级：
1. 显式 `--relink` / `--ports`；
2. 环境变量 `MHGUXX_RELINK` / `MHGUXX_MONSTER_PORTS`；
3. 当前工作目录及其父目录（含标记文件）；
4. 本仓库同级/上层目录的 `MHGUXX-Relink` / `MHGUXX-Monster-Ports`。

细节：
- **显式或环境变量指定时是严格的**：路径不是对应检出就直接报错，不再回退；自动搜索（cwd/同级）找不到才报“请指定”。
- Relink 标记：`sdk/runtime-mod/rmod_check.py`；也接受 `.../sdk/runtime-mod` 路径并规范化为仓库根。
- Monster-Ports 标记：`tools/registry.py` 且 `tools/build_menu.py`。
- 不自动 clone/下载任何仓库。

### 3.2 子命令编排

- **Relink SDK**：`new`/`list`/`check`/`audit`/`pack` 把参数转发给 `RelinkRepo.run_tool()`，继承调用方 cwd（因此 `rmtool new --dest mods` 落在你当前目录下），透传 stdout/stderr/退出码；`rmtool` 不重写规则。`pack` 与 `ports <action>` 之后的参数**按原顺序原样透传**（通过 `parse_known_args` 收集 unknown tokens），因此 `--relink`/`--ports` 放在子命令前或使用环境变量。
- **Monster-Ports**：`rmtool ports <action>` 调用 `PortsRepo.run_tool()`，子进程 **cwd=Monster-Ports 根**（其脚本按根解析 `tools/`、`ports/`、`menu/`），以 `python -B` 运行避免写入 `__pycache__`；参数里的相对路径相对 Monster-Ports 根，推荐传绝对路径。
  - 映射：`ports list/check/render/reserve` → `tools/registry.py <action>`；`ports build` → `tools/build_port.py`；`ports menu` → `tools/build_menu.py`；`ports map-port` → `tools/map_port.py`；`ports run TOOL` → 任意 `tools/<script>.py`（`registry`、`build-menu`、`build-port`、`map-port`、`quest`、`fourth-gen`、`pub-quests`、`arc-tool`、`texwrite`、`tower-icons`、`source-check`，支持 `build_menu`/`.py` 等别名）。
- **`api`**：`search()` 按行匹配全部查询词（大小写不敏感），输出 `相对路径:行号: 文本`；`--json` 结构化；无查询列 `docs/RUNTIME-MODS-API.md` 标题。
- **`catalog`**（M1）：`catalog <sections>` 输出机器可读目录；`hooks` 取 `rm_host_point_register("...")`，`events` 取 `runtime_mods_events_emit`/`rm_host_event_emit` + hooks，`exports` 用 `ast` 解析 `EXPORTS` 字面量赋值（不执行上游脚本），`wasm_imports` 解析 `RM_IMPORT("...")`，`lua_api` 统计 API/GUIDE 文档的 `rm.*`，`manifest` 解析 `mod.ini.example`（含注释/可选键；跳过 dependencies 动态键），`content_fields` 解析 API 文档根对象字段。
- **`new --template`**（M1）：`wasm-rust` 生成 `build.py`（仅 Python + cargo；无 `sh`/POSIX 依赖），`Cargo.toml` 包名与 `mod.ini` id/name/wasm 改写为请求的 mod id；预构建 wasm 复制后自动 `rmod_check`。`--kind` 行为保持不变。
- **`check --json`**（M1）：捕获 `rmod_check.py` 标准输出并解析每个目标的 `errors`/`warnings`；JSON 保留 `returncode`/`ok`/`stdout`/`stderr`；普通模式仍直接透传。
- **`release`**（M4）：`release.py` 复用 `check` 解析、`audit --json`、`inspect`、`locale.report`、`deps.analyze`、upstream `pack`；`--report-only` 只读；打包模式暂存目录 → pack/verify → 写报告 → 三文件发布；`ok = check.ok && deps.ok && (locale not applicable || locale.ok)`，audit 非阻断；`--pub` 无 `--key` 致命；失败不建输出；JSON 契约供 Workbench 发布页消费。
- **`ci init`**（M4）：`ci.py` 由 git 根解析 `mod_path`（根模组用 `.rm-ci/<id>` + `git archive HEAD` 暂存，子目录模组直传）；生成矩阵工作流（`shell: bash`、`actions/upload-artifact@v4`）；`--dry-run/--force/--json`；不依赖私有工具。
- **`coexist`**（M4 可选，只读）：`coexist.py` 按文件名/目录名启发式识别 RM mod 与 Forge 产物（`.nro`、`mods/` 布局、`plugins/`、`forge*` 证据目录、`recomplauncher.json`）；旧 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro` 精确匹配并额外警告（共享 GU 表/同表 ID 冲突/先备份存档；JSON 不变）；不读 `.nro` 内容、不执行、不验证 Forge；输出计数/`both_present`/警告（`rm.hook`/`rm.REPLACE`/`rm.AROUND`/`rm.patch_*` vs Forge detours、`rm.OVERRIDE`、人工复核）；exit 0 完成扫描 / 2 路径非法；不依赖 Relink。
- **`index`/`install`**（M4）：`distribution.py` 读索引 JSON、校验格式/条目/路径/sha256；`index` 调上游 `pack index`（覆盖守卫/互斥 key|pub/格式校验/坏归档 rc1）+ 可选 Ed25519 索引签名（`--sign-key/--sig-out`；仅 rc0 有效索引签名；`--force` 清理旧签名）；`install` 调上游 `verify`（dry-run）或 `install` + `rmod_check.py` 复检，`--index-sig + --pub` 在解析/调用/写入前验签；`release --with-index` 在发布后对 `out` 跑 `pack index` 并把摘要写入 payload/RELEASE.md（`--key` 时自动签 `index.json.sig`；仅 flag 时出现 `index` 键；不改变默认输出）。
- **`ports doctor/check --json/build/menu/map-port --dry-run`**（M1/M4）：`ports.py` 追加只读 doctor（必备脚本/ports/port.json + 可选工具链/NDK/Relink header；exit 0/1/2）、`check_json` 包装、`preflight_build`/`preflight_menu`/`preflight_map_port` 与对应 `format_*_plan`；`--dry-run` 不执行脚本、不建输出；`--ports`/`--relink` 可在 action 前后（子解析器均挂 common 选项）；menu/map-port 规则镜像真实 `build_menu.py`/`map_port.py`（notes 文件、qNNNNNNN.arc、source 结构、数值范围、out 约束）。
- **`explain`**（M3）：`explain.py` 内置 22 个主题（id/title/patterns/cause/fix/see；新增 `bad-provides`/`deps-alias`/`deps-advisory`，`deps` 覆盖带边环/重复目标/自引用）；`explain(query)` 按精确 id、id/title 包含、正则 pattern、关键词评分（阈值 8）；`explain --check` 复用 `check` 的 `_parse_check_json`，每个消息优先 score≥30 的主题（最多 3 个）；JSON 输出 `results[].errors/warnings[].topics`；不依赖 Relink（`--check` 除外）。
- **`deps`**（M3，2026-12-30 第六批扩展）：`deps.py` 解析 `[mod]`/六段依赖/`[load_order]` + semver/range（文档/runtime 语法）；精确 id 优先/多 provider 的 `provides` 别名解析；advisory 不失败；环带参与者+边；`analyze()` 输出 `mods`(provides)/`aliases`/`edges`(alias/providers)/`conflicts`/`soft_conflicts`/`advisories`/`load_order`/`order`/`cycles`/`issues`；`format_text()` 人读；CLI `deps TARGET [--siblings] [--json]`，exit 0/1/2；不依赖 Relink。
- **`preset`**（M3）：`presets.py` 28 个只读预设 + 模板画廊（覆盖 `templates.TEMPLATES`；含 `manifest-tiers-provides` 与更新后的 `workflow-deps`/`workflow-explain`）；CLI `preset list|show|templates`，`--var KEY=VALUE` 替换 `{{key}}`；错误退出 2。
- **`locale report/fill`**（M3）：`locale.py` 解析 `locales/<lang>.ini`（与 `rmod_check` 一致：默认 `[mod]` 段、`#`/`;` 注释、空白后行内注释）；`report` 对照 `--ref`（默认 en）输出 JSON/文本，问题退出 1；`fill` 只追加缺失键（不改已有键/空值；`--write` 才写、`--create` 才建文件，追加块带 `# TODO translate`）；不依赖 Relink 检出。
- **`content new`**（M3）：生成完整 Lua 内容模组到 `<dest>/<mod-id>/`；`main.lua` 通过 `rm.asset_read('lib/mhgu.lua')` 加载上游 helper，声明内容后 `mhgu.finalize()`；原生 ID 校验（item 2991..65534、armor 1287..65535/part 0..4、weapon data_id 256..65535/kind 列表）；Workbench Builder 单条表单（2026-12-30 起覆盖本地化/多级/style 字段）通过 CLI 调用并显示输出；`--self-test` 真实生成 item（本地化）/多级 weapon/style 模组到 `.work/` 校验后清理，并断言无效输入错误路径。
- **`inspect [--json]`**（M1）：只读静态体检；WASM 解析 import/export section（LEB128/名称/kind；未知 section 跳过），检查 `rmod_init` 导出并按 catalog 已知导入报告未知项；Native 识别 PE/ELF/Mach-O，可选符号工具检查 `rmod_init`；`ok=false` 返回 1。
- **`ports list --json`**（M1）：捕获 `registry.py list` TSV（8 列：module/state/maintainer/species/quest_id/era/map/rem）并转结构化 JSON；普通 `ports list` 原样透传。
- **`doctor`**：固定检查清单（Python/可选工具链/Relink 检出/核心工具/文档/可选 Monster-Ports 检出与工具）；Relink 缺失或核心工具/API 文档缺失为 error；Monster-Ports 仅在显式指定/环境变量指定时缺失算 error，否则为 warn（可选复用）；`ok=false` 退出码 1。
- **`info`**：Relink/Monster-Ports 路径、git 版本、工具存在性/列表、文档/源码统计。

### 3.3 退出码约定

| 退出码 | 含义 |
|---|---|
| 0 | 成功（`api` 无查询列标题、或找到匹配） |
| 1 | 检查失败/未找到匹配（`doctor` 有 error、`api` 查询无结果、上游脚本返回 1） |
| 2 | 用法错误 / 检出未找到 / 核心工具缺失 / `new` 不支持 kind / `ports run` 工具不存在 |

### 创作与预检

- `templates.gallery` 与 `new` 共用模板名和来源清单。枚举只检查输入文件。`batch.read_spec` 严格解析字段，单条与批量共用 `content.declaration` 和 `write_mod`。批量先在同一文件系统暂存，SDK 校验成功才改名到最终目录。
- `load-plan` 复用 `deps` 的清单/版本范围/六段/provides 语义，额外支持选择多个目录。按 `enabled.txt` 和声明构造 loader 等待模型（after/before 等全部目标；required/optional 等任一匹配 provider），传播必需依赖失败，贪心发现顺序就绪；环列出全部 pending 参与者+边并标 `blocked`；advisory 只进 `advisories`。输出仅描述静态约束。
- `locale.fill` 先解析所有目标，再暂存改动和原文。写入前检查文件是否变化，失败时逆序恢复。工作台对比两次预览的键、动作和参考值。
- `check --json` 保留原始消息，为每个目标添加 `hints` 数组。知识库匹配只提供建议，不改变 SDK 退出码。

## 4. RM Workbench

`create_panel`、`deps_panel`、`locale_panel` 通过 CLI 获取数据。SDL 原生选择框把结果交给渲染线程应用。`install.cpp` 拒绝重叠目录，先暂存再切换，覆盖时保留上一份模组。

- `workbench/`：C++17 桌面应用，Dear ImGui 1.92.8（核心 + SDL3/SDLRenderer3 后端 + imgui_stdlib）+ SDL3 3.4.18（2D SDLRenderer；Linux/Windows；CMake FetchContent 或系统 SDL3）；`third_party/` vendor 固定版本（MIT；见各自 README/LICENSE）。
- `workbench/src/rmtool_bridge.*`：通过 `python -m rmtool ... --json`（`catalog`/`check`/`inspect`）获取数据；`PYTHONPATH` 指向 `rmtool/` 源码目录、`PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`；POSIX `popen` 与 Windows `CreateProcessW` 管道 捕获合并输出；不写临时文件、不写 `/tmp`。
- `workbench/src/rmtool_bridge.*`（Run 扩展）：`launch_detached()`（POSIX double-fork+setsid+execv；Windows `CreateProcessW`+`DETACHED_PROCESS`）+ `read_file_tail()`；可执行文件按路径/`PATH` 解析（Windows 补 `.exe`）。`main.cpp` Run 页：`install_mod()` 复制到 `<game>/runtime_mods/<id>`（可选 Overwrite）、`launch_relink()` 日志写 `.work/workbench-logs/relink-*.log`、`open_path()` 走 `SDL_OpenURL(file://…)`；原生文件选择用 `SDL_ShowOpenFileDialog`。
- `workbench/src/main.cpp`：SDL3 窗口/渲染器 + ImGui；首屏包含 Workspace Mod 列表、Manifest 编辑/保存、Check/Audit/Inspect 诊断、Pack/Verify、API Catalog 搜索/过滤/条目文档检索、Ports 只读列表（`ports list --json`）、Run 页（install/launch/log tail）、源码 Files 页（内置轻量编辑器 + 外部编辑器）、主题切换（`--theme`/`Ctrl+T`）、Pack 签名（`--ed25519-key`/`--ed25519-pub` + Keygen）、Ports check/render/自定义命令（`split_command_line` 引号解析 + 首 token 白名单）、Run 日志自动刷新/错误高亮、快捷键、原生文件/目录选择（`SDL_ShowOpenFolderDialog`/`SDL_ShowOpenFileDialog`）与日志；**Audit** 调 `rmtool audit --json`（JSON 数组：risk/hits/files），**Pack** 调 `rmtool pack pack/verify`（文本输出+退出码），默认输出 `rmtool-out/<id>.rmod`（未签名）；**中文 UI** 自动探测系统 CJK 字体（Linux Noto CJK/WQY、Windows 微软雅黑/黑体、macOS PingFang），失败回落英文；`--cjk-font`/`--no-cjk-font` 可覆盖。`--self-test` 不初始化 SDL（CI 用；含 audit 与 pack+verify，pack 写 `.work/workbench-selftest/` 后清理），`--screenshot PATH` 在渲染 N 帧后保存首个可用帧（`SDL_RenderReadPixels`+`SDL_SaveBMP`），`--frames N` 用于烟测；`io.IniFilename=nullptr` 避免写 `imgui.ini`。
- Release 页（M4 第三/四批）：只读评审 + Index（`--sign-key`/`--sig-out`/`--pub`/`--force`，`Use Pack key` 显式复制）/ Install from index（`--index-sig` 显式或自动派生 `<index>.sig`，无 pub 时客户端报错；`--pub`/`--force`/`--dry-run`；dest=`<game>/runtime_mods`）/ Author CI（`ci init --dry-run`/写入/复制 YAML）；成功签名路径预填 Install；自检 `ci=ok sign=ok`，自检不写 index/不安装/不写 workflow。
- 共存/总览/构建字段（2026-12-30 第八批）：第 16 个标签「共存」（`TabCoexist = 14`；`--tab 14`/`coexist`）由 `run_coexist_scan()`/`fetch_coexist_report()` 调 `rmtool coexist --json <workspace>`（`run_rmtool` 合并流 + `parse_cli_json()` 兼容 `rmtool: error: ...` + JSON 错误报告），`draw_coexist_tab()` 渲染摘要卡/RM 表/Forge 表（`is_legacy_sdk_nro` 标记旧 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro`、`path_inside_any` 标记 RM 模组内 scoped 产物）/`both_present` 与 legacy 建议/警告滚动区/错误态；只读、无写操作。诊断双子页：`draw_selected_mod_diagnostics()`（原逻辑，默认）与 `draw_overview_section()`；`run_workspace_overview()` 每命令 1 个子进程（`list --json <root>`、`check --json <mods...>`、`audit --json <mods...>`、`deps --json <root>`、`coexist --json <root>`；check/audit 上限 250），按 `from/to/mod/peer` 归属依赖/冲突/advisory/issues，`OverviewState` 逐来源记录 `ok/error`，`partial`/`failed` 真实显示；`--overview` 用一次性 `diag_overview_force` 强制选中总览子页并自动运行（不每帧 `SetSelected`，避免无法切页）。Builder 单条表单参数构造为纯函数 `build_content_builder_args()` + `parse_locale_list()`（`--kire-level`/`--slots`/`--affinity` 仅 weapon 且非空；style 仅 `--base`/`--kinds`/`--art-slots`/`--arts`/`--style-id`、不传 `--id`；旧 item/armor/weapon argv 顺序保持不变）；`--builder-demo` 仅预填 UI；`--self-test` 追加 `builder_fields=ok coexist=ok overview=ok`（旧 token 顺序不变）。`workbench/src/main.cpp` 新增共享小部件 `stat_card`/`table_pill_cell`/`table_text_cell`/`json_array_field`/`same_path`/`comparison_path`。未改 Python `rmtool/` 或任何 CLI/JSON 契约。
- 安全/边界：只读 `mod.ini` 与 WASM/Native 文件（静态解析）；不执行 mod、不修改上游仓库；仅 `Save mod.ini` 显式写用户选中的 mod 文件。共存页只读检测、不写/不加载/不验证 Forge；工作区总览只读（`list/check/audit/deps/coexist`）且不运行 mod 代码。
- CI：`.github/workflows/workbench.yml` 在 ubuntu-latest + windows-latest 上 FetchContent 构建 SDL3 + Workbench，克隆公开 `MHGUXX-Relink`，运行 `--self-test`。
- Workbench 不直接依赖 Vulkan；SDL3 自动选择渲染驱动（Linux 可走 Vulkan/OpenGL/software；Windows 走 D3D11/等）。若未来需要 GPU 3D 面板，再评估 Vulkan 后端。
- 未完成项见 `docs/ROADMAP.md` M2 后续（Audit/Pack、文件对话框、Relink 启动/日志采集、API 详情/插入、Ports 面板、中文 UI 等）。

## 5. 未来组件（M1 剩余/M3/M4）

- **API 目录（M1）**：从 Relink 文档/SDK 生成机器可读 JSON（hooks/events/ops/content 字段/manifest/常量/示例链接），`rmtool api --json` 扩展为查询接口；模板库与诊断增强复用该目录。
- **Workbench（M2）**：C++ / ImGui / SDL3 / Vulkan 桌面应用（与 Relink 一致的 UI 技术栈；只做 RM 作者工作台）。通过 `rmtool` 的 JSON/CLI 或共享 Python 侧逻辑完成定位/校验/检索/`ports` 调用；不复制上游规则，不在 Workbench 内嵌游戏运行时。首期视图：项目树、清单检查器、API 面板、诊断面板、构建/打包/运行日志。
- **Monster-Ports 复用边界**：垂直构建器（`build_menu`/`build_port`/`map_port` 等）继续由 Monster-Ports 维护；M1 只增加桥接/检查/JSON 包装。未来若某通用组件稳定且需要多处复用，再评估抽取到本仓库并让 Monster-Ports 依赖（当前不做迁移）。
- **本地测试回路（M3）**：需要用户显式配置游戏路径；只启动/收集日志，不修改存档、不内置游戏文件；运行前提示 RM mod 的信任/安全边界。

## 6. 测试与临时文件

- `make test` 导出 `TMPDIR=$(CURDIR)/.work/tmp`，使用 `unittest` + 临时假 Relink/假 Monster-Ports 目录；不依赖网络/游戏数据/上游仓库。**545 tests** 覆盖 doctor（含 strict/optional ports）、info、new/list/check/audit/pack 透传与退出码、api 搜索/标题/JSON、ports info/list/check/render/reserve/build/menu/map-port/run 与未知工具错误、catalog 各 section/过滤/未知 section、模板（lua 别名、wasm-rust 跨平台生成、Lua 示例模板、冲突与缺失参数）、`check --json` 解析与退出码、`inspect`（WASM 正常/未知导入/缺 rmod_init/坏 magic/缺文件、Lua、Native 格式）、`ports list --json` 解析、content builder（item/armor/weapon + 本地化/多级/校验，26；style 33）、batch 10、batch style 25、load-plan 17（含 tiers/provides/advisory + 2 真实对照）、locale fill 9、release 36（含索引签名）、distribution 37（含索引签名/验签）、ci 18、PR 评审修复 27、ports 扩展 89、deps 47（含 tiers/provides/advisory）、presets 75、coexist 34、CLI（含 index/install/release --with-index/--sign-key/--index-sig、style、coexist、ports dry-run）、含空格路径。
- 仓库 `.work/` 为 gitignore 的本地工作目录（临时文件/日志），不提交。
- 不用 `/tmp` 存构建/测试大文件；本地开发请把 `TMPDIR`/输出目录放在 `.work/` 下（`Makefile` 已设置）。

## 7. 平台支持（Linux + Windows）

- **Python 层（rmtool）**：仅标准库；无 `os.system`/shell 脚本依赖；路径统一 `pathlib.Path`；`subprocess` 以列表参数调用；Windows 盘符/反斜杠/空格路径与 POSIX 路径均支持；`PYTHONUTF8=1` 传给上游 Python 工具，捕获输出显式 UTF-8 解码（`errors="replace"`）避免 Windows 代码页问题。
- **入口**：`python -m rmtool` / `py -3 -m rmtool` 跨平台；`pyproject.toml` 提供可选 `rmtool` console script（`pip install -e .`）；`Makefile` 只是 Linux/macOS/MSYS2 便利封装，不要求 Windows 用户安装 `make`。
- **Monster-Ports 工具**：它们自身按 host 平台选择 NDK 工具链（`win32`/`linux`/`darwin`）；`rmtool ports` 只负责以正确 cwd 调用，Linux/Windows 均可传 `--cc`（MinGW-w64）与 `--ndk`（Android NDK）路径；含空格路径通过 argv 原样传递。
- **测试/CI**：`tests/` 使用假 Relink/假 Monster-Ports；CWD 比较使用 `os.path.normcase` + `Path.resolve()`；临时目录 `.work/tmp`（`RMTOOL_TEST_TMP` 可覆盖）；CI 矩阵 `ubuntu-latest` + `windows-latest` × Python 3.10/3.12/3.13。
- **Workbench（M2）**：C++17/ImGui/SDL3 + CMake；Linux（clang/GCC）与 Windows（MSVC/MinGW-w64）构建；避免 POSIX-only API；`popen`/`CreateProcessW`、`filesystem`、UTF-8 子进程；不写 `imgui.ini`/临时文件；后续加 macOS。
- **平台边界**：`rmod_*` 上游工具、Monster-Ports 的 4G 重建依赖（Pillow/texture2ddecoder）等由各自仓库保证；本仓库在双平台只做发现/调用/校验/检索，不假设系统 shell 工具（除可选的 git/rust/clang/wamrc 探测）。

## 8. 版本/兼容

- **外部 AI Agent / MCP（2026-12-31 第十七批）**：`rmtool/agent.py` 提供 `rmtool mcp`（stdio JSON-RPC 2.0 MCP 服务器）、`agent manifest/config/call`；工具调用经子进程 `[python,-m,rmtool,...,--json]` 走既有 CLI 契约（不在 Agent 层复制规则）；工具注册表声明 17 只读 + 8 写入、JSON Schema、annotations；默认只读、`--allow-write` 门控、所有路径 resolve 后限制在 `--root`；Workbench 第 16 个标签「AI 接入」仅调用 `agent manifest/config/call` 生成可复制配置与只读探针，不自行启动 MCP 服务。
- `rmtool` 版本见 `rmtool/__init__.py`（M0：0.1.0）。
- Relink 侧版本通过 `git describe` 探测用于 `info`/后续兼容性提示；工具不强制某个精确版本，但 M1 起模板/目录会显式声明验证过的 Relink 版本 + ABI v17/v18 基线（v18 在 v17 992 B 前缀后追加 3 个指针，1016 B；v17/v13 视图不变）。
- Monster-Ports 工具协议：`rmtool ports` 只依赖其脚本路径与 CLI 参数（`registry.py` 子命令、`build_menu.py`/`build_port.py` 等），不导入其内部模块；Monster-Ports 升级时以脚本接口为准，并在联调记录中注明验证版本。
