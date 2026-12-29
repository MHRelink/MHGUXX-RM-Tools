# MHGUXX-RM-Tools

**MHGUXX-Relink Runtime Mods (RM API) 模组开发工具**

面向 [MHGUXX-Relink](https://github.com/MHRelink/MHGUXX-Relink) **Runtime Mods（RM API）** 作者的开发工具仓库：项目脚手架、API 检索、静态校验/审核、打包/签名/安装、现成怪物移植工具的统一复用入口，以及 **RM Workbench 桌面工作台**（M2 + M3 首版）。

> **范围（RM-only）**
> - 只服务 **RM API** 模组：`runtime_mods/<id>/`、`mod.ini`、Lua `rm.*`、WASM（`rmod_wasm.h`）、Native（`RmHostApi` v17 / `mod_native*.h`）、内容注册/控制器/怪物/UI/事件/音频等。
> - **不包含 Forge**：不做 Forge `.nro` 插件/内容 NRO、不依赖 MHguSDK/Forge、不带 Forge 打包。Forge 与 RM 是两套独立加载器（`runtime/runtime_mod.c`：*Forge is untouched and unbridged*）；`forge-bridge`/`rm.forge_content`/`obtain.forge` 分别是历史命名、兼容别名和游戏内工房配方，均不代表 Forge 依赖。未来最多做一个可选的“Forge 共存提示”，不进核心流程。
> - **不做资产/模型编辑器**：ARC/纹理/模型/音频查看与编辑不属于本仓库核心；本仓库只做 RM 模组开发。
> - 不包含任何游戏数据或游戏文件；需要自备合法游戏 dump 与 `MHGUXX-Relink` 源码。

## 从示例开始 · Start with an example

在本仓库根目录运行。将 `../MHGUXX-Relink` 换成你信任的 Relink 源码目录。以下命令只向新目录生成示例，最后一条预览待补翻译。<br>
Run from this repository with a trusted Relink checkout. The commands create two new mod folders and preview the missing translations.

```sh
python -m rmtool --relink ../MHGUXX-Relink templates --kind lua
python -m rmtool --relink ../MHGUXX-Relink new demo-settings --template lua-f1 --dest rmtool-out
python -m rmtool --relink ../MHGUXX-Relink content batch examples/workshop-kit.json --out rmtool-out
python -m rmtool load-plan rmtool-out --json
python -m rmtool --relink ../MHGUXX-Relink check rmtool-out/workshop-kit --json
python -m rmtool locale fill rmtool-out/demo-settings --to ja --create --replace-empty --json
```

- **构建 / Builder** · 在模板页查看当前 SDK 可用的起点，或在 JSON 批量构建页打开[混合示例](examples/workshop-kit.json)。一份清单生成一个模组。已有目录会保留。<br>
  Browse SDK templates or open the mixed example in JSON batch. Each specification creates one mod. Existing destinations are refused.
- **加载计划 / Load plan** · 查看工作区内已启用模组的依赖、冲突与预计加载顺序。命令行还支持 `--dot`。**检查 / Check** 显示 SDK 原始诊断和匹配的修复建议。<br>
  Review enabled mods, declared conflicts and predicted order. Use `--dot` for Graphviz. Check shows the SDK diagnostics and suggested fixes.
- **本地化 / Locales** · 预览后确认写入。命令行需加 `--write` 才修改文件。补齐后请翻译参考文本。<br>
  Review and confirm before writing. CLI writes require `--write`. Translate the copied reference strings afterwards.

[字段、退出码和限制 / Fields, exit codes and limits](docs/AUTHORING.md) · [工作台 / Workbench](workbench/README.md) · [验证记录 / Verification](docs/evidence/2026-12-29-authoring.md)

![RM Workbench 模板页 / Template gallery](docs/evidence/2026-12-29-gallery.png)

## 与其他仓库的关系

- **`MHGUXX-Relink`**（权威来源）：RM 运行时、SDK（`sdk/runtime-mod/`：`rmod_*.py`、`mod_api.h`、`rmod_wasm.h`、`lib/*.lua`、`examples/`）和在线文档（`docs/RUNTIME-MODS-*.md`）。`rmtool` 只定位并调用它，不改写、不复制 SDK 规则。
- **`MHGUXX-Monster-Ports`**（现成垂直工具，**直接复用，不搬代码**）：怪物移植构建器与登记/目录工具继续留在该仓库维护；`rmtool ports` 作为统一入口，按需发现并调用：
  - `tools/registry.py`：登记/冲突检查/`hunts.tsv` 渲染/`check --mods`
  - `tools/build_menu.py`：酒馆菜单 Native RM 模组双平台构建 + ZIP 打包
  - `tools/build_port.py`：按 `ports/<id>/recipe.py` 生成怪物移植 RM 模组
  - `tools/map_port.py`、`quest.py`、`fourth_gen.py`、`pub_quests.py`：任务/地图/4G 狩猎资源生成
  - `tools/arc_tool.py`、`texwrite.py`、`tower_icons.py`：移植用资产辅助（不是 RM API 核心）
  - `tools/source_check.py`、`tests/`、CI
- **Forge / MHguSDK**：无关；不要求、不调用、不打包。

## 平台支持（Linux + Windows）

**Linux 与 Windows 都是一等支持平台**（macOS 暂不在 M0 范围内；后续可加）：

- `rmtool` 用 Python 3.9+ 标准库实现，不依赖 POSIX shell；路径用 `pathlib.Path`，支持 Windows 盘符/反斜杠/含空格路径。
- Windows 可直接 `py -3 -m rmtool ...` / `python -m rmtool ...`，或 `pip install -e .` 后使用 `rmtool` 命令。
- 子进程显式 `PYTHONUTF8=1` 运行上游 Python 工具；捕获输出按 UTF-8 解码，避免 Windows 代码页导致中文/错误信息乱码。
- Monster-Ports 的 `build_menu.py`/`build_port.py` 本身按 host 平台（`win32`/`linux`/`darwin`）选择 NDK 工具链；Windows/Linux 上都通过 `--cc` 传 MinGW-w64 GCC、`--ndk` 传 Android NDK。
- CI：`.github/workflows/tests.yml` 在 **ubuntu-latest + windows-latest** × Python 3.10/3.12/3.13 上运行 `python -m unittest discover -s tests -v`（无游戏数据）。
- `wasm-rust` 模板生成的 `build.py` 只用 Python + `cargo`，Linux/Windows 都能重建，不依赖 `sh`；`catalog`/`check --json` 均为纯 Python，无平台专有逻辑。
- `Makefile` 是 Linux/macOS/MSYS2 的便利入口；Windows 原生环境直接用上面的 `python -m ...` 命令即可，二者等价。

### Windows 快速开始（PowerShell / cmd）

```powershell
# 在仓库根目录；也可先 pip install -e . 后把 py -3 -m rmtool 换成 rmtool
py -3 -m rmtool doctor --relink C:\path\to\MHGUXX-Relink --ports C:\path\to\MHGUXX-Monster-Ports
py -3 -m rmtool info   --relink C:\path\to\MHGUXX-Relink
py -3 -m rmtool new my-mod --kind lua --dest runtime_mods --relink C:\path\to\MHGUXX-Relink
py -3 -m rmtool --ports C:\path\to\MHGUXX-Monster-Ports ports list
py -3 -m unittest discover -s tests -v
```

## 当前进度（M0 + M1 + M2 + M3 首版）

- 私有仓库 `MHRelink/MHGUXX-RM-Tools`；`rmtool` CLI（Python 3.9+ 标准库，无第三方依赖；Linux + Windows）：
  - `doctor`：检查 Python、Relink 检出/核心 SDK/文档、可选工具链（git/Rust/wasm32/clang/wamrc）、以及可选的 Monster-Ports 检出/工具。
  - `info`：显示 Relink / Monster-Ports 检出、版本、工具与 RM API 文档统计。
  - `new` / `list` / `check` / `audit` / `pack`：代理上游 `rmod_new.py` / `rmod_list.py` / `rmod_check.py` / `rmod_audit.py` / `rmod_pack.py`。
  - `api`：只读检索 Relink 的 RM API 文档、SDK 头文件/Lua 库/示例（`--json` 可用）。
  - `catalog`：**机器可读 RM API 目录**（M1）：从 Relink 权威来源提取 `hooks`、`events`、`exports`、`wasm_imports`、`lua_api`、`manifest`、`content_fields`；支持 `--json` 与按 section 过滤。当前真实 Relink 计数：21 hooks / 23 events / 59 exports / 181 WASM imports / 182 `rm.*` / 20 manifest keys / 15 content fields。
  - `new --template`（M1）：`lua`/`lua-hello`、`native`/`native-c`、`wasm`/`wasm-c` 走 `rmod_new.py`；`wasm-rust` 从上游示例生成并经 `build.py` 跨平台重建（Linux/Windows；无需 POSIX shell）；另有上游 Lua 示例模板：`lua-f1`、`lua-f1-page`、`lua-ui`、`lua-events`、`lua-hit-logger`、`lua-content`（注册/内容示例）、`lua-weapon`（武器示例）——复制并改写 `mod.ini`/README 后自动 `rmod_check`。
  - `templates [--kind lua|native|wasm] [--json]` 显示模板名称、说明和缺少的 SDK 文件。
  - `load-plan PATH... [--json | --dot]` 读取所选模组和启停配置，推算加载顺序。
  - `content batch SPEC --out DIR [--json]` 校验 JSON 和 SDK 结果后生成混合内容模组。
  - `explain [QUERY...] | --list | --check MOD_DIR [--json]`（M3）：错误解释/诊断助手；内置 19 个主题（bad-game/bad-api/bad-version/bad-id/bad-section/bad-manifest/bad-entry/bad-wasm/bad-native/bad-lua/lua-unknown-api/locale/deps/content/runtime-init/pack/audit-risk/not-found），把 `rmod_check` 原文映射到原因+修复+参考；`--check` 运行检查并逐条给出主题提示（退出码沿用 check）。
  - `locale report MOD_DIR [--ref en] [--langs en,zh,...] [--json]`（M3）：按上游 `rmod_check` 规则比较 `locales/*.ini`（语言 `en/es/zh/ko/ja/fr/de/ru`），报告缺失/多余/空值/重复键/解析错误/未知语言/缺失语言；有问题返回 1。
  - `locale fill MOD_DIR [--from en] [--to zh,ja,...] [--write] [--create] [--replace-empty] [--json]`（M3）：把参考语言缺失的键**追加**到目标语言（默认 dry-run；`--write` 才写；`--create` 创建缺失语言文件，`--replace-empty` 可补已有空值），追加值带 `# TODO translate` 标记；保留已有内容/注释。
  - `deps TARGET [--siblings DIR] [--json]`（M3）：依赖/版本范围/冲突/加载顺序分析（可传单个 mod 或 siblings 根目录）；输出模组、依赖边（OK/MISSING/UNSAT）、冲突、load_order、拓扑顺序、cycles、issues；exit 0/1/2；不依赖 Relink 检出。`rmod_check` 仍是运行时可加载性的最终权威（deps 按文档/runtime 范围语法，修复上游 range 兼容差异）。
  - `preset list|show ID [--var k=v ...]|templates [--json]`（M3）：**27 个精选代码/命令预设**（hooks/events/F1 settings/UI/content/workflow/diagnostics）+ **14 个模板画廊**（覆盖 `rmtool new --template` 全部模板，含别名与注意事项）；纯只读、无网络/文件写入。
  - `content new`（M3 首版 + 扩展）：`item`/`armor`/`weapon` 内容构建器，生成完整 Lua 内容模组（`mod.ini`、`main.lua` 基于 `lib/mhgu.lua`、复制 `lib/{mhgu,content,registry}.lua`、README）并自动 `rmod_check`；支持本地化名称/描述（`--name-locale LANG=TEXT`、`--description-locale`，en/es/zh/ko/ja/fr/de/ru）、多级武器（`--attack 82,92`、`--kire-type`、`--kire-level`、`--slots`、`--affinity`、`--defense` 逗号列表）、多级防具（`--defense 12,20`）；Workbench 提供 **构建（Builder）** 标签页。
  - `inspect [--json]`（M1）：静态体检 mod 目录（不执行 mod 代码）：解析 `mod.ini`、检查 Lua 入口；WASM 解析二进制 imports/exports，要求导出 `rmod_init`，并与 `catalog` 的 181 个已知导入交叉核对（未知导入仅警告）；Native 识别 PE/ELF/Mach-O 并在有 `llvm-nm`/`nm` 时检查 `rmod_init` 符号；AOT 文件缺失警告。
  - `check --json`（M1）：包装 `rmod_check.py` 输出，返回按目标分组的 `errors`/`warnings`/`hints` 及原始 `stdout`（保留原退出码）。
  - `ports`：复用 Monster-Ports 现成工具——`info`、`list`（`--json` 结构化模块清单）、`check`、`render`、`reserve`、`build`、`menu`、`map-port`，以及通用 `run TOOL`。
- **RM Workbench（M2 + M3）**：`workbench/` 下的 C++17 + Dear ImGui 1.92.8 + SDL3 桌面工作台（SDL_Renderer3，Linux + Windows 跨平台；CMake + FetchContent 固定 SDL3 3.4.18 / 可选用系统 SDL3；ImGui/nlohmann 已 vendor）。功能（11 个标签）：Workspace Mod 列表、`mod.ini` 编辑/保存、Check/Audit/Inspect、**诊断（Explain check / Locale report + fill / Deps）**、源码内置编辑/预览+外部编辑器、深/浅主题、**内容构建器（Builder: item/armor/weapon → Lua 内容模组）**、Pack/Verify+ed25519 签名/keygen、API Catalog 搜索/过滤/条目文档检索/复制 + **Copy snippet**、Ports 只读列表+check/render/自定义命令 + **Build port 表单**、**Run 页（安装 mod 到 `runtime_mods`、启动 Relink、日志捕获到 `.work/workbench-logs/`、自动刷新+错误高亮、打开目录）**、快捷键（F5/Ctrl+S/Ctrl+T/Ctrl+Enter…）、原生文件/目录选择、日志；**中文 UI**（自动探测系统 CJK 字体，无则回落英文；`--cjk-font`/`--no-cjk-font`）；`--self-test` 无窗口自检（catalog/check/audit/inspect/explain/locale/deps/keygen+signed pack/verify/install/launch+日志/builder；带 `--ports` 时 ports list/check/render/custom command；临时文件写 `.work/` 后清理）、`--screenshot`/`--tab`/`--select`；不写 `imgui.ini`/不写 `/tmp`/不执行 mod 代码（诊断页唯一写操作是显式 `Fill missing keys (write)`）。中文截图见 `docs/evidence/2026-12-29-m2-workbench-zh.png`；M3 诊断页截图见 `docs/evidence/2026-12-29-m3-diagnostics.png`。
- 测试：`make test` 或 `python -m unittest discover -s tests -v`（假 Relink + 假 Monster-Ports，无游戏数据；临时目录走 `.work/tmp` 或 `RMTOOL_TEST_TMP`，不写系统临时目录）；Workbench 自检/构建见 `workbench/README.md`。
- 真机/真仓库联调：
  - M0：当前 `MHGUXX-Relink`（`1.0-preview-8-g3fe0704b`）与 `MHGUXX-Monster-Ports` 跑通 `doctor/info/api/ports info/list/check/render/new/check/audit/pack/verify`，见 [`docs/evidence/2026-12-29-m0.md`](docs/evidence/2026-12-29-m0.md)。
  - M2 首版 + 后续：Linux 构建（系统 SDL3 + FetchContent SDL3 两条路径）成功；`--self-test` 通过（19 mods、hello-f1、catalog 21/23/59/181/182/20/15、check+inspect+audit=medium、pack=signed（keygen+ed25519）、install=ok、launch=ok、builder=ok、explain=ok、locale=ok、deps=ok、api_matches=12；带 `--ports` 时 ports=6 + ports_check=ok + ports_render=ok + ports_cmd=ok）；离屏/真实显示 GUI 冒烟通过；中文 UI 截图 `docs/evidence/2026-12-29-m2-workbench-zh.png`（英文版 `2026-12-29-m2-workbench.png`）；见 [`docs/evidence/2026-12-29-m2-workbench.md`](docs/evidence/2026-12-29-m2-workbench.md)。
  - M3 批次（deps/presets/content 扩展/诊断页）：`deps` 在真实 `examples/` 根目录扫描 19 mods、`dep-user -> dep-lib` OK/顺序正确；`preset` 27 预设 + 14 模板；`content new` 本地化/多级武器/多级防具 + 真实 `rmod_check 0/0`；Workbench 诊断页 Explain/Locale/Deps 同屏（截图）；`--self-test` 含 `explain=ok locale=ok deps=ok`；见 [`docs/evidence/2026-12-29-m3-batch.md`](docs/evidence/2026-12-29-m3-batch.md)。
  - M1 首版 + 补充：`catalog` 真实计数（21/23/59/181/182/20/15）；8 个模板（`lua-f1`/`lua-f1-page`/`lua-ui`/`lua-events`/`lua-hit-logger`/`lua-content`/`lua-weapon`/`wasm-rust`）全部生成并通过 `rmod_check 0/0`（`wasm-rust` 另经 `python build.py` 实际编出 wasm）；`inspect` 对 `wasm-rust` 模板识别 8 imports/4 exports（`rmod_init` 在列）、未知导入/缺 `rmod_init`/坏 magic/缺文件均按预期报错或警告；`check --json` 有效/无效 mod 正确解析；`ports list --json` 真实输出 6 个模块。见 [`docs/evidence/2026-12-29-m1.md`](docs/evidence/2026-12-29-m1.md)。

后续计划：**M3 收尾**（更多内容/参数构建器：风格/控制器/任务/地图/怪物/护石/预设；Workbench 构建表单暴露本地化/多级参数；API 片段直接插入文件；审计/冲突摘要聚合）、分发/审核/文档（M4）。详见 [`docs/ROADMAP.md`](docs/ROADMAP.md)。

## 快速开始

要求：Python 3.9+；一个 `MHGUXX-Relink` 检出；可选一个 `MHGUXX-Monster-Ports` 检出（用 `ports` 工具时需要）。

```bash
# 0. 定位仓库：--relink/--ports、环境变量 MHGUXX_RELINK/MHGUXX_MONSTER_PORTS、
#    当前目录向上、或本仓库同级的 MHGUXX-Relink / MHGUXX-Monster-Ports。
python3 -m rmtool doctor --relink /path/to/MHGUXX-Relink --ports /path/to/MHGUXX-Monster-Ports
python3 -m rmtool info   --relink /path/to/MHGUXX-Relink --ports /path/to/MHGUXX-Monster-Ports

# 1. 新建 RM 模组（委托上游 rmod_new.py；--kind lua|native|wasm）
python3 -m rmtool new my-mod --kind lua --dest runtime_mods --relink /path/to/MHGUXX-Relink

# 1b. M1：新建 wasm-rust 模板（跨平台 build.py）；查机器可读 API 目录
python3 -m rmtool new my-rust --template wasm-rust --dest runtime_mods --relink /path/to/MHGUXX-Relink
python3 -m rmtool catalog --json --relink /path/to/MHGUXX-Relink
python3 -m rmtool catalog hooks exports --relink /path/to/MHGUXX-Relink

# 2. 校验 / 审核 / 列表 / 打包（参数原样透传，保持上游行为）
python3 -m rmtool check runtime_mods/my-mod --relink /path/to/MHGUXX-Relink
python3 -m rmtool check --json runtime_mods/my-mod --relink /path/to/MHGUXX-Relink
python3 -m rmtool inspect runtime_mods/my-mod --relink /path/to/MHGUXX-Relink
python3 -m rmtool audit runtime_mods/my-mod --relink /path/to/MHGUXX-Relink
python3 -m rmtool list  --check runtime_mods --relink /path/to/MHGUXX-Relink
python3 -m rmtool --relink /path/to/MHGUXX-Relink pack pack runtime_mods/my-mod -o my-mod.rmod
python3 -m rmtool --relink /path/to/MHGUXX-Relink pack verify my-mod.rmod

# 3. 检索 API（rm.* / HOOK_* / 内容字段 / 示例）
python3 -m rmtool api rm.hook --limit 10 --relink /path/to/MHGUXX-Relink
python3 -m rmtool api HOOK_DAMAGE --json --relink /path/to/MHGUXX-Relink

# 4. 复用 Monster-Ports 现成工具（从 Monster-Ports 根目录运行其脚本）
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports info
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports list
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports list --json
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports check --mods /abs/out/runtime_mods
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports render --out /abs/out/hunts.tsv
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports build pink-rathian --root /path/04_assets_parent \
    --sdk /path/to/MHGUXX-Relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /path/to/ndk --out /abs/out/port
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports run build_port --help

# 4b. M3：依赖/预设/本地化/错误解释/内容构建
python3 -m rmtool deps runtime_mods --json --relink /path/to/MHGUXX-Relink
python3 -m rmtool preset list
python3 -m rmtool preset show hook-around --var mod_id=my-mod
python3 -m rmtool preset templates
python3 -m rmtool locale report runtime_mods/my-mod
python3 -m rmtool locale fill runtime_mods/my-mod --to zh,ja --write
python3 -m rmtool explain --check runtime_mods/my-mod --relink /path/to/MHGUXX-Relink
python3 -m rmtool content new my-item --type item --id 5301 --name "Workshop Seal" \
    --dest runtime_mods --relink /path/to/MHGUXX-Relink
python3 -m rmtool content new my-weapon --type weapon --id 31005 --name "Demo Edge" --weapon-kind ls \
    --name-locale zh="演示太刀" --attack 82,92 --kire-type 1,1 --kire-level 4,6 --slots 1,2 --affinity 0,10 \
    --dest runtime_mods --relink /path/to/MHGUXX-Relink

# 5. 构建/运行 RM Workbench（Linux/Windows；CMake + ImGui + SDL3）
cmake -S workbench -B build-workbench -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-workbench -j 8
./build-workbench/rmworkbench --self-test --relink /path/to/MHGUXX-Relink \
    --workspace /path/to/MHGUXX-Relink/sdk/runtime-mod/examples
./build-workbench/rmworkbench --relink /path/to/MHGUXX-Relink --workspace /path/to/runtime_mods

# 6. 测试（Linux/macOS/MSYS2 可用 make；Windows 原生用 python -m unittest discover -s tests -v）
make test
```

说明：
- `pack` 和 `ports <action>` 后所有参数**原样按顺序透传**给对应上游脚本；因此 `--relink` / `--ports` 放在子命令**前**（或使用环境变量）。
- `ports` 工具在 Monster-Ports 检出根目录作为 cwd 运行（其脚本按仓库根解析 `tools/`、`ports/`、`menu/`）；参数里的相对路径因此相对 Monster-Ports 根目录，推荐传绝对路径。
- `rmtool` 不复制 SDK/移植构建器逻辑；`--relink`/`--ports` 显式指定路径时是严格的（路径无效就报错，不回退到其他候选）。

## 仓库结构

```
README.md                 本文件
docs/ROADMAP.md           里程碑（RM-only；含 Monster-Ports 复用）
docs/ARCHITECTURE.md      工具架构/边界/数据来源
docs/evidence/            验证/联调记录
CONTRIBUTING.md           协作约定
rmtool/                   rmtool CLI 包（Python 标准库）
  cli.py                  子命令实现
  relink.py               Relink 检出定位与 SDK 工具调用
  ports.py                Monster-Ports 检出定位与现成工具调用
  apiindex.py             RM API 文档/SDK 检索
  catalog.py              M1：机器可读 API 目录提取（只读；不执行上游 Python）
  templates.py            M1：模板（rmod_new 类、上游示例类、wasm-rust 跨平台）
  inspect.py              M1：静态体检（manifest、WASM imports/exports、Native 格式/符号）
  batch.py                单个 Lua 模组内混合注册多条内容
  load_plan.py            工作区启停、依赖顺序和 DOT 导出
  content.py              M3：内容构建器（item/armor/weapon → Lua 内容模组 + rmod_check；本地化/多级/额外统计）
  deps.py                 M3：依赖/版本范围/冲突/加载顺序分析（siblings、拓扑顺序、cycles）
  presets.py              M3：27 个精选预设 + 14 模板画廊（只读文本）
  locale.py               M3：多语言报告/填充（locales/*.ini 对照参考语言，缺失键批量补齐）
  explain.py              M3：错误解释知识库（rmod_check/运行时/打包错误 → 原因/修复/参考）
workbench/               M2 + M3：RM Workbench（C++17 + ImGui 1.92.8 + SDL3，CMake；Linux+Windows；11 标签）
third_party/             vendored ImGui 1.92.8（MIT）与 nlohmann/json 3.11.3（MIT）
tests/test_rmtool.py      CLI 单元测试（假 Relink + 假 Monster-Ports；Windows/Linux 路径兼容）
tests/test_deps.py        deps 模块/范围/图/循环/load_order 测试（31）
tests/test_presets.py     预置片段/占位符/模板画廊测试（74）
tests/test_content_extra.py 内容构建器扩展测试（本地化/多级/范围校验，26）
pyproject.toml            可选 pip install -e .（提供 rmtool 命令）；无第三方依赖
Makefile                  Linux/macOS/MSYS2 便利入口（test / doctor / api / ports-info / clean）
.github/workflows/tests.yml  Linux + Windows CI 矩阵（Python/rmtool 无游戏数据测试）
.github/workflows/workbench.yml  Linux + Windows CI：CMake 构建 Workbench + --self-test
```

## 许可

[Mulan PSL v2](LICENSE)（与 MHGUXX-Relink 一致）。

---

**English (short)**: `MHGUXX-RM-Tools` is the **Runtime Mods (RM API) authoring toolchain** for MHGUXX-Relink (Lua/WASM/Native mods only; no Forge/NRO/MHguSDK, no asset/model editors, no game data). M0 ships `rmtool` (doctor/info/new/list/check/audit/pack/api) as a thin, strict, testable orchestration layer over upstream `sdk/runtime-mod/rmod_*.py`, plus `rmtool ports ...` to reuse the existing vertical build/registry tools in `MHGUXX-Monster-Ports` without moving them. M1 adds the machine-readable API catalog/templates/inspect, and M2 ships the C++/ImGui/SDL3 RM Workbench (Linux + Windows). M3 adds template discovery, batch creation, dependency reports, localization and diagnostic hints.
