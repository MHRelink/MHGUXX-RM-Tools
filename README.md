# MHGUXX-RM-Tools

[![RM tools tests](https://github.com/MHRelink/MHGUXX-RM-Tools/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MHRelink/MHGUXX-RM-Tools/actions/workflows/tests.yml) [![RM Workbench build](https://github.com/MHRelink/MHGUXX-RM-Tools/actions/workflows/workbench.yml/badge.svg?branch=main)](https://github.com/MHRelink/MHGUXX-RM-Tools/actions/workflows/workbench.yml) [![License: MulanPSL-2.0](https://img.shields.io/badge/license-MulanPSL--2.0-blue)](LICENSE) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB) ![Linux | Windows](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-lightgrey)

**English (TL;DR)** — `MHGUXX-RM-Tools` is the public **authoring toolchain for MHGUXX-Relink Runtime Mods (RM API)**: `rmtool` (Python CLI: scaffold, API catalog, check/audit, dependency/load-plan, content builders, pack/sign/index/install/release/archive, CI/secrets automation, coexist scan) and **RM Workbench** (C++17/ImGui/SDL3 desktop GUI). RM-only: no Forge/NRO/MHguSDK dependencies, no asset/model editors, and no game data in this repository. Docs: [README](README.md) · [Authoring](docs/AUTHORING.md) · [Tutorial](docs/TUTORIAL.md) · [Workbench](workbench/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md).

**MHGUXX-Relink Runtime Mods (RM API) 模组开发工具**

面向 [MHGUXX-Relink](https://github.com/MHRelink/MHGUXX-Relink) **Runtime Mods（RM API）** 作者的开发工具仓库：项目脚手架、API 检索、静态校验/审核、打包/签名/安装、现成怪物移植工具的统一复用入口，以及 **RM Workbench 桌面工作台**（M2–M4）。

> **范围（RM-only）**
> - 只服务 **RM API** 模组：`runtime_mods/<id>/`、`mod.ini`、Lua `rm.*`、WASM（`rmod_wasm.h`）、Native（`RmHostApi` v17 / `mod_native*.h`）、内容注册/控制器/怪物/UI/事件/音频等。
> - **不包含 Forge**：不做 Forge `.nro` 插件/内容 NRO、不依赖 MHguSDK/Forge、不带 Forge 打包。Forge 与 RM 是两套独立加载器（`runtime/runtime_mod.c`：*Forge is untouched and unbridged*）；`forge-bridge`/`rm.forge_content`/`obtain.forge` 分别是历史命名、兼容别名和游戏内工房配方，均不代表 Forge 依赖。已提供可选、只读的 `rmtool coexist` 共存提示（仅按文件名/目录名检测产物，不做 Forge 开发/打包/验证，不进核心流程）。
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
- **加载计划 / Load plan** · 查看工作区内已启用模组的依赖、冲突与预计加载顺序。命令行还支持 `--dot`；**Workbench 加载计划**新增 `表格` / `依赖图` 切换与 `--graph`（`rmtool deps --json <workspace>` 分层图：别名→提供者、可选/缺失/冲突/建议/顺序边、环红高亮+环标签、未解析节点、平移/缩放/适应、点击节点选中模组、tooltip；见 [`docs/evidence/2026-12-30-workbench-graph.md`](docs/evidence/2026-12-30-workbench-graph.md)）。**检查 / Check** 显示 SDK 原始诊断和匹配的修复建议。<br>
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
- **Forge / MHguSDK**：无关；不要求、不调用、不打包（唯一例外：可选只读 `rmtool coexist` 仅检测产物并提示，不读 `.nro` 内容、不执行、不修改）。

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

## 当前进度（M0 + M1 + M2 + M3 + M4 首版）

- 公开仓库 `MHRelink/MHGUXX-RM-Tools`（2026-12-31 起 public）；`rmtool` CLI（Python 3.9+ 标准库，无第三方依赖；Linux + Windows）：
  - `doctor`：检查 Python、Relink 检出/核心 SDK/文档、可选工具链（git/Rust/wasm32/clang/wamrc）、以及可选的 Monster-Ports 检出/工具。
  - `info`：显示 Relink / Monster-Ports 检出、版本、工具与 RM API 文档统计。
  - `new` / `list` / `check` / `audit` / `pack`：代理上游 `rmod_new.py` / `rmod_list.py` / `rmod_check.py` / `rmod_audit.py` / `rmod_pack.py`。
  - `api`：只读检索 Relink 的 RM API 文档、SDK 头文件/Lua 库/示例（`--json` 可用）。
  - `catalog`：**机器可读 RM API 目录**（M1）：从 Relink 权威来源提取 `hooks`、`events`、`exports`、`wasm_imports`、`lua_api`、`manifest`、`content_fields`；支持 `--json` 与按 section 过滤。当前真实 Relink 计数：21 hooks / 23 events / **67** exports / **195** WASM imports / **193** `rm.*` / 21 manifest keys / 15 content fields（`rmtool catalog --json` 动态提取；含 `provides` 与 PR #71–#80 新增导出/导入；2026-12-30 Relink `090755ba` 快照）。
  - `new --template`（M1）：`lua`/`lua-hello`、`native`/`native-c`、`wasm`/`wasm-c` 走 `rmod_new.py`；`wasm-rust` 从上游示例生成并经 `build.py` 跨平台重建（Linux/Windows；无需 POSIX shell）；另有上游 Lua 示例模板：`lua-f1`、`lua-f1-page`、`lua-ui`、`lua-events`、`lua-hit-logger`、`lua-content`（注册/内容示例）、`lua-weapon`（武器示例）——复制并改写 `mod.ini`/README 后自动 `rmod_check`。
  - `templates [--kind lua|native|wasm] [--json]` 显示模板名称、说明和缺少的 SDK 文件。
  - `load-plan PATH... [--json | --dot]` 读取所选模组和启停配置，按 loader 等待模型推算加载顺序：支持六类依赖/冲突/建议段、`[mod] provides` 别名（精确 id 优先/多 provider）、advisory 不失败（`advisories` 列表）、失败传播、环参与者+边与 `blocked` 状态；`--json` 含 `aliases`/`advisories`/每边 `alias`/`providers`（仅别名边）。
  - `content batch SPEC --out DIR [--json]` 校验 JSON 和 SDK 结果后生成混合内容模组（`item`/`armor`/`weapon`/`style` 可混合；`style` 支持静态与 `custom=true` 原生风格；新增 `quest`/`map`/`monster`/`recipe` 元数据条目，`map`/`quest`/`recipe` 可带 `native` 原生行（`recipe` 仅 batch 且需同批原生武器）；新增 `town` 自定义村庄条目（`{"type":"town","key":...,"name":...,"carrier":1..4[,"npc":true]}`；顶层 `assets_dir`/`--assets-dir` 预检）；示例 `examples/workshop-kit-style.json`；`custom`/原生行为离线验证，见 `docs/evidence/2026-12-30-content-builders.md`）。
  - `explain [QUERY...] | --list | --check MOD_DIR [--json]`（M3）：错误解释/诊断助手；内置 22 个主题（bad-game/bad-api/bad-version/bad-id/bad-kind/bad-section/bad-provides/bad-manifest/bad-entry/bad-wasm/bad-native/bad-lua/lua-unknown-api/locale/deps/deps-alias/deps-advisory/content/runtime-init/pack/audit-risk/not-found）；新覆盖 `[mod] provides` 校验、别名/多 provider 依赖冲突、recommends/suggests/soft_conflicts 提示与带参与者+边的环报错，把 `rmod_check` 原文映射到原因+修复+参考；`--check` 运行检查并逐条给出主题提示（退出码沿用 check）。
  - `locale report MOD_DIR [--ref en] [--langs en,zh,...] [--json]`（M3）：按上游 `rmod_check` 解析规则比较 `locales/*.ini`（语言 `en/es/zh/ko/ja/fr/de/ru`），报告缺失/多余/空值/重复键/解析错误/未知语言/缺失语言；有问题返回 1（比上游更严格：`rmod_check` 对无 section 文件的重复键/空值不报错，本工具会报）。
  - `locale fill MOD_DIR [--from en] [--to zh,ja,...] [--write] [--create] [--replace-empty] [--json]`（M3）：把参考语言缺失的键**追加**到目标语言（默认 dry-run；`--write` 才写；`--create` 创建缺失语言文件，`--replace-empty` 可补已有空值），追加值带 `# TODO translate` 标记；保留已有内容/注释。
  - `deps TARGET [--siblings DIR] [--json]`（M3，2026-12-30 第六批扩展）：依赖/版本/冲突/advisory/加载顺序分析（单个 mod 或 siblings 根目录）；解析六段（`[dependencies]`/`[optional_dependencies]`/`[conflicts]`/`[recommends]`/`[suggests]`/`[soft_conflicts]`）+ `[mod] provides` 别名（精确 id 优先；无精确 id 时解析为全部 provider；required/optional 任一匹配 provider 即满足、conflicts/soft_conflicts 任一匹配触发、after/before 等待全部目标；别名参与环检测）；advisory 仅 warning、永不失败；同一目标跨六段重复报错；环报错带参与者与边（`a -> b -> a (a requires b; b requires a)`）；输出 `mods`（含 `provides`）、`aliases`、`edges`（别名边附 `alias`/`providers`）、`conflicts`、`soft_conflicts`、`advisories`、`load_order`、`order`、`cycles`、`issues`、`errors`、`warnings`；`--json` 向后兼容（旧字段/旧边形状不变，新字段/新 issue codes 见 `docs/AUTHORING.md`）；exit 0/1/2；不依赖 Relink 检出。`rmod_check`/运行时仍是可加载性最终权威（deps 按文档/runtime 范围语法与分级语义对齐）。
  - `coexist [PATH ...] [--json]`（M4 可选，只读）：扫描 RM mod（`mod.ini`；kind lua/native/wasm）与旧 Forge 产物（`.nro`、含 `.nro`/`romfs` 的 `mods/` 布局、`plugins/`、`forge`/`forge-*`、`recomplauncher.json` 启动器元数据），报告 `rm`/`forge` 计数、`both_present` 与共存提示（`rm.hook`/`rm.REPLACE`/`rm.AROUND`/`rm.patch_*` vs Forge detours、`rm.OVERRIDE`、人工复核）；**旧 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro`**（`super-wzk/mhgu-mods` 旧 SDK 内容插件）按 basename 精确识别并单独警告：旧 mhgu-sdk 内容与 RM 共享 GU 表、同表后写入的冲突 ID 会被拒绝 → 用不同内容 ID、切换/混用前备份整个存档（JSON 结构不变：仍为 `nro` artifact；见上游 `docs/FORGE-COEXISTENCE.md` §2、`docs/RUNTIME-MODS-API.md` §5.3.8）；只读、不验证/不加载/不修改 Forge、不执行任何文件；有界 BFS（深度 10/3000 目录/30000 条目）、不跟随符号链接、跳过 `.git`/`.work`/`obj*`/`data`/`cache` 等；exit 0 扫描完成（`both_present` 仅提示；警告不失败）、exit 2 缺失/非目录/不可读路径；不依赖 Relink 检出、无需 `--relink`；指向 `rmtool check/audit/deps` 与上游 `docs/FORGE-COEXISTENCE.md`。
  - `preset list|show ID [--var k=v ...]|templates [--json]`（M3）：**28 个精选代码/命令预设**（hooks/events/F1 settings/UI/content/workflow/diagnostics；新增依赖分级/provides 示例 `manifest-tiers-provides`）+ **14 个模板画廊**（覆盖 `rmtool new --template` 全部模板，含别名与注意事项）；纯只读、无网络/文件写入。
  - `content new`（M3 首版 + 扩展）：`item`/`armor`/`weapon`/`style` 内容构建器，生成完整 Lua 内容模组（`mod.ini`、`main.lua` 基于 `lib/mhgu.lua`、复制 `lib/{mhgu,content,registry}.lua`、README）并自动 `rmod_check`；支持本地化名称/描述（`--name-locale LANG=TEXT`、`--description-locale`，en/es/zh/ko/ja/fr/de/ru）、多级武器（`--attack 82,92`、`--kire-type`、`--kire-level`、`--slots`、`--affinity`、`--defense` 逗号列表）、多级防具（`--defense 12,20`）；**`--type style`**（静态：`--base guild|striker|alchemy|aerial|adept|valor|0..5`、`--kinds`、`--art-slots`、`--arts`、`--style-id`；**`--custom`**：`custom=true` 原生风格，显式 `style_id` 10–65535、单 `kinds`、`--art-slots`、`--controller`/`--controller-input`、`--arts` 1–190，可选 `--moves`/`--hunter-arts`/`--motion-banks`/`--sync`，生成 `styles`/`controllers` 原生批次）；新增 `--type quest|map|monster|recipe`（默认**仅元数据**；`map`/`quest` 支持 `--native` 原生行，`recipe` 原生行仅 batch 且需同批原生武器；原生 `monster` 不支持）；**`amulet` 原生 bundle**（`--type amulet --amulet-file FILE`；`tiers`/`skill_pools`/`slot_pools`，tier ID 11–255、skill pool 0–7、slot pool 0–3 且 4 个 `probs` 和 ≤100）与 **RM 内容预设** `effect_preset`/`trait_preset`（内容键即预设名；`template` XOR `preset`；`mhgu:*` 内置模板校验；`params` 按 `mhgu.lua` `native_json` 限制；同批链≤8/无环/不跨 store）；护甲 `armor` 与**原生武器** `weapon` 支持 `--effects`/`--traits` 绑定预设/模板（批量可给字符串或 `{template,preset,params}`；原生武器因 `mhgu.weapon` 不接受 `effects`/`traits`，经 `mhgu.native_rows` 生成原始 `weapons` 行并内联 `weapon_piece` claim/`content_meta`；此类武器不是 `mhgu.weapon` 条目/不能作原生 recipe 目标，构建器报错）；`item` 不支持绑定（后端 `JsonItemEntry` `deny_unknown_fields` 无该字段，构建器明确报错）。模板实现（自定义 effect/trait provider）、独立 `controller`、原生 `monster`、`gauge`/`commands`/Lua 回调仍手写；`rmtool preset` 是代码片段库，与 RM 内容预设无关。**`--type town`** 自定义离线村庄：`--key/--town-key`、`--carrier 1..4`、`--name`、`--npc`、`--assets-dir`；全部 `town` 合并为一个 `towns` 批次在 `mhgu.finalize()` 前直接 `rm.register_content`（纯 town 不捆绑 `lib/`；与 item 等混合时独立 towns 调用）；校验镜像 GU（key 1–31 字节 `[a-z0-9_-]`、完整键 `<mod-id>/<key>`、name 非空 UTF-8 ≤79B 无控制字符、carrier 1–4、`npc` 布尔、未知/重复/缺失拒绝、单批 ≤1 MiB）；README 列资源路径 `romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]}`；`--assets-dir` 仅存在性预检（缺失 exit 2 不落盘；默认 warning+README）；不生成旅行 UI/native 代码、不伪造资源、真实游戏内待实机。Workbench 提供 **构建（Builder）** 标签页。
  - `inspect [--json]`（M1）：静态体检 mod 目录（不执行 mod 代码）：解析 `mod.ini`、检查 Lua 入口；WASM 解析二进制 imports/exports，要求导出 `rmod_init`，并与 `catalog` 动态提取的已知导入（当前 195 个）交叉核对（未知导入仅警告）；Native 识别 PE/ELF/Mach-O 并在有 `llvm-nm`/`nm` 时检查 `rmod_init` 符号；AOT 文件缺失警告。
  - `check --json`（M1）：包装 `rmod_check.py` 输出，返回按目标分组的 `errors`/`warnings`/`hints` 及原始 `stdout`（保留原退出码）。
  - `ports`：复用 Monster-Ports 现成工具——`info`、`list`（`--json` 结构化模块清单）、`check`（`--json` 包装 registry 输出）、`render`、`reserve`、`build`/`menu`/`map-port`（均支持 `--dry-run` 参数预检、不执行不写文件）、`run TOOL`；`ports doctor [--ndk PATH] [--relink PATH] [--json]` 检查 checkout 必备文件/工具链/NDK/Relink `runtime/mod_native.h`（只读，exit 0/1/2）。
  - `release MOD_DIR [--out DIR] [--key PRIVATE.pem --pub PUBLIC.pem] [--report-only] [--force] [--siblings DIR] [--with-index] [--json]`（M4）：发布/审核清单流水线——依次 check / audit / inspect / locale / deps；`--report-only` 只读输出（exit 0/1/2）；默认在 `--out`（默认 `dist`）生成 `<id>-<version>.rmod`（可选 Ed25519 签名）、`release.json` 与 `RELEASE.md`（身份/校验摘要/审计 hits/归档 sha256 与签名状态/安装与 6 项人工游戏内清单）；`--with-index` 额外对最终输出目录生成 `index.json`，且提供 `--key` 时用同一 Ed25519 私钥签名生成 `index.json.sig`（记录在报告/清单/`RELEASE.md` 中；`--report-only --with-index` 为致命错误）；已存在产物拒绝覆盖（`--force` 才覆盖）；先校验后打包，失败不产生输出；`--pub` 无 `--key` 为致命错误，`--key` 无 `--pub` 给出未独立验签警告；报告确定性（无时间戳）。**`--archive [--archive-name FILE]`** 额外生成确定性 `<out>/<id>-<version>-release.zip`（仅本次产物：`.rmod`/`release.json`/`RELEASE.md`/可选 `index.json`/`index.json.sig` + 排序 `SHA256SUMS`；固定 1980 时间戳/0644/字典序/ZIP_STORED；`--force` 才覆盖；`--report-only` 不可组合；失败/索引失败不留 ZIP；`bundle` 字段记录归档 sha256/size/entries，不改变默认流程与 `archive` 字段）；**`--verify-archive FILE`** 只读校验（`SHA256SUMS`/条目/`release.json`×`.rmod`×索引交叉一致；无需 Relink、不写文件；exit 0/1/2；不验证 Ed25519 签名/发布者身份——身份仍用 pin 公钥 `pack verify`/`install --index-sig --pub`）。
  - `index DIR [--relink PATH] [--out FILE] [--sign-key PRIVATE.pem] [--sig-out FILE] [--key HMAC_KEY_FILE | --pub PUBLIC.pem] [--force] [--json]`（M4）：包装上游 `pack index` 生成/校验索引（默认 `DIR/index.json`）；拒绝覆盖已有索引（`--force` 才覆盖）；校验 `format=1` 与 `mods` 条目；坏归档时保留上游索引并 exit 1；`--key`/`--pub` 互斥；**`--sign-key` 用 Ed25519 私钥对索引原始字节签名**（默认写 `<out>.sig`，内容 `ed25519:<base64>\n`；`--force` 覆盖/清理旧签名；`--sig-out` 仅配合 `--sign-key`；签名仅在上游 rc0 且索引有效时写入；缺 `cryptography` 提示安装）；输出 entries/count/skipped/signature/JSON 报告。
  - `index-verify INDEX [--sig FILE] [--pub PUBLIC.pem] [--json]`（M4，2026-12-31 补全）：只读独立校验 `index.json.sig`（`ed25519:<base64>` 对 `index.json` 精确字节）并校验索引结构（format 1/mods 列表）；`--sig` 默认 `<INDEX>.sig`；无需 Relink 检出、不写文件；exit 0 有效 / 1 校验失败（缺签名/格式/公钥/不匹配/索引非法）/ 2 致命（缺 INDEX/`--pub`/`cryptography`）；**只验证索引签名与结构，不验证归档签名/SHA-256/内容**；JSON 字段 `tool/command/tool_version/ok/mode/index/signature/public_key/errors/warnings`。
  - `install INDEX ID [--relink PATH] [--dest DIR] [--pub PUBLIC.pem | --key HMAC_KEY_FILE] [--index-sig FILE] [--force] [--dry-run] [--json]`（M4）：从索引安全安装到 `runtime_mods/<id>`（默认）——校验 mod id/归档文件名/路径穿越/索引 sha256；**`--index-sig` + `--pub` 在解析索引/任何写入前验证 Ed25519 索引签名**（篡改/错误公钥/格式错误 → exit 1 且不触碰目标；缺 `--pub` → fatal 2）；`--dry-run` 只验证与报告计划、不写文件；已存在目标拒绝覆盖除非 `--force`；安装后以 `rmod_check.py` 复检目标（`ok = installed && verified && check_ok`）；输出安装/校验/索引签名/检查报告与 `enabled.txt` 下一步提示。
  - `ci init [MOD_DIR] [--out PATH] [--relink-ref REF] [--mod-path REL] [--sign] [--force] [--dry-run] [--json]`（M4）：为作者模组仓库生成 `.github/workflows/rm-mod.yml`；`--sign` 追加可执行 Ed25519 签名/验签步骤（GitHub Secrets `RM_SIGNING_KEY_B64`/`RM_PUBLIC_KEY_B64`，缺省回落未签名并 warning；见 AUTHORING「签名、CI 签名与信任锚/密钥轮换」）——Linux + Windows 矩阵克隆公开 `MHGUXX-Relink`（默认 `master`，可 `--relink-ref`），跑 `rmod_check`/`rmod_audit`/`rmod_pack pack+verify` 并上传 `.rmod` 产物；根目录布局自动用 `git archive` 暂存到 `.rm-ci/<id>`，并剔除 `.git/.github/.gitignore/.gitattributes/.gitmodules/.rm-ci/dist` 等仓库/CI 杂项（`tar` 不可用时回退 `git ls-files`）；`RELINK_DIR` 等 `runner.temp` 表达式仅在 step 级 env；不依赖私有 RM-Tools/密钥（签名步骤仅注释示例，含注释版 `pip install cryptography`）；`--dry-run` 只打印，已存在需 `--force`。**已在真实 GitHub Actions 验证**：根目录布局、子目录布局、含空格/Unicode 路径、commit SHA、`workflow_dispatch`、`git ls-files` 回退在 ubuntu-latest + windows-latest 均通过（临时仓库已删）。**密钥/secrets 自动化**：`ci keys --out DIR [--force] [--json]`（生成与 `pack keygen` 同格式 Ed25519 + 单行 base64 文件 + 公钥 SHA-256 指纹；私钥不落 stdout/JSON；已存在需 `--force`）与 `ci secrets --repo OWNER/REPO (--key-dir DIR | --revoke | --status) [--dry-run] [--no-verify] [--json]`（先校验公私钥配套；base64 仅经 stdin 写入 `RM_SIGNING_KEY_B64`/`RM_PUBLIC_KEY_B64`，不落 argv/日志；默认 `gh secret list --json` 校验；`--status` 只列名字；`--revoke` 删两 secret 并警告旧签名仍有效；`--dry-run` 不调用 `gh`；`gh` 缺失/401/403/404 分类；退出码 0/1/2）；真实临时仓库实跑 set→签名→轮换→旧归档仍旧公钥验收→revoke→unsigned 回落。
- **RM Workbench（M2–M4）**：`workbench/` 下的 C++17 + Dear ImGui 1.92.8 + SDL3 桌面工作台（SDL_Renderer3，Linux + Windows 跨平台；CMake + FetchContent 固定 SDL3 3.4.18 / 可选用系统 SDL3；ImGui/nlohmann 已 vendor）。**15 个标签**（视觉顺序）：清单、检查、加载计划、审计、体检、源码、本地化、构建、打包、API 目录、移植工具、运行、诊断、发布、**共存**（2026-12-30 新增，`--tab 14`/`coexist`；原 0..13 的名称/顺序/数字映射不变）。功能：Workspace Mod 列表、`mod.ini` 编辑/保存、Check/Audit/Inspect、**加载计划**（`load-plan`）、**本地化**（`locale report` + 预览/确认写入/`--replace-empty`）、**创建**（`templates` 可用性 + 从模板新建 + `content batch` JSON 批量）、**诊断**（Explain check / Locale report+fill / Deps + **工作区总览** 跨模组批量 `list`/`check`/`audit`/`deps`/`coexist` 摘要，真实部分/失败状态；`--overview` 直达）、**共存**（只读 `coexist --json` 页：RM 模组 vs Forge 产物表、`both_present` 状态、旧 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro` 标记与共享 GU 表/同表冲突/备份建议、警告/错误/空状态；不写/不加载/不验证 Forge）、**发布**（默认 `release --report-only --json` 清单/风险/人工检查表/Copy summary；**2026-12-30 新增** `打包发布归档（--archive）` 复选框 + 可选归档名/`--out`/`--force`，勾选后主按钮运行 `release --archive` 并在摘要/日志/Copy summary 显示 `bundle` ZIP 路径/sha256/大小/条目；下方 `校验发布归档`（`--verify-archive`）只读面板：输入/文件选择/校验按钮 + OK·失败卡片（篡改/缺文件原因），无需 Relink/选中模组、不写文件；**Index / Install from index / Author CI** 分发与 CI 操作区；Index 支持可选 `--sign-key`/`--sig-out` 与 `Use Pack key`，Install 支持 `--index-sig` 自动派生/显式覆盖与 `--pub` 校验，Author CI 支持 `--dry-run` 预览/写入/复制 YAML）、源码内置编辑/预览（**2026-12-30 增强**：撤销/重做 `Ctrl+Z`/`Ctrl+Y`/`Ctrl+Shift+Z` + 工具栏 `撤销`/`重做`，已保存基线脏状态；行号 + Lua/JSON/INI 语法高亮只读预览，只读 >96KB 默认可切换纯文本；可编辑文件保留纯文本编辑 + `高亮预览` 切换当前缓冲区；Manifest `mod.ini` 同样支持撤销/重做 + INI 高亮预览；`--file`/`--file-preview`/`--editor-demo` 新参数）+外部编辑器、深/浅主题、内容构建器（Builder：单条表单含 item/armor/weapon/style、本地化 `--name-locale`/`--description-locale`、多级 `--attack`/`--defense`/`--kire-type`/`--kire-level`/`--slots`/`--affinity`、style `--base`/`--kinds`/`--art-slots`/`--arts`/`--style-id`，无效输入显示客户端/CLI 错误；`--builder-demo` 预填演示）、Pack/Verify+ed25519 签名/keygen、API Catalog 搜索/过滤/条目文档检索/复制 + **Copy snippet / Insert snippet（追加到可编辑代码文件）**、Ports 只读列表+check/render/自定义命令 + **Build / Menu / Map-port 表单（Fill / Validate(--dry-run) / Run）**、Run 页（安装 mod 到 `runtime_mods`、启动 Relink、日志捕获/自动刷新/错误高亮、打开目录）、快捷键（F5/Ctrl+S/Ctrl+T/Ctrl+Enter…）、原生文件/目录选择、安全安装（暂存/保留上一版/失败回滚/拒绝同路径·嵌套·链接目标）。**中文 UI**（自动探测 CJK 字体；`--cjk-font`/`--no-cjk-font`）；`--tab NAME|N`（数字=视觉顺序 0..14；0..13 不变）/`--select`；`--overview` 打开诊断总览并启动时自动批量运行 `list/check/audit/deps/coexist`；`--builder-demo item|armor|weapon|style` 预填构建演示（不写文件）；`--file PATH`/`--file-preview`/`--editor-demo`（Files 预选文件/高亮预览/不落盘演示编辑，用于截图/QA）、`--find`/`--jump-line`/`--copy-demo`（查找/跳行/复制演示）、`--verify-archive FILE`（发布页校验面板直跑，只读、无需 Relink/模组）、`--release-archive-demo`（勾选归档并运行一次 `release --archive` 演示，真实写入 `--out`/默认 `dist`）、`--archive-name NAME`（预填归档名并勾选归档）；`--self-test` 无窗口自检（catalog/check/audit/inspect/explain/locale/deps/release/**release archive/verify**/ci/sign/keygen+signed pack/verify/install/launch+日志/builder 本地化·多级·style 与错误路径/coexist/overview/**editor 撤销重做 + highlight tokenizer + find/jump/copy + archive**；带 `--ports` 时 ports list/check/render/custom command/实时 Build `--dry-run` 预检；临时文件写 `.work/` 后清理）；另有 `--self-test-install`、`--self-test-authoring`、`--self-test-locale`；`--screenshot`；不写 `imgui.ini`/不写 `/tmp`/不执行 mod 代码（写操作仅显式按钮：Save/Pack/Install/Launch/Fill missing keys/新建/写入安装）。**UI 重做（2026-12-30）**：统一设计系统 `workbench/src/ui_theme.h`（深/浅 token、5 档字体、主/次/危险按钮、胶囊/徽标/卡片/空状态/等宽输出盒）、84px 顶栏、可搜索双行侧栏、自绘 15 标签条（分组 + 状态徽标）、可折叠等宽日志、重排发布/诊断/加载计划/Ports 等页，并渲染 `provides`/`aliases`/`advisories`/`soft_conflicts` 字段；详见 [`docs/evidence/2026-12-30-workbench-ui-redesign.md`](docs/evidence/2026-12-30-workbench-ui-redesign.md)（10 张 after 截图）。**页面补齐（2026-12-30）**：新增「共存」只读页（第 15 标签/`--tab 14`）；「诊断」新增「工作区总览」批量检查子页；Builder 单条表单补齐本地化/多级武器·防具/style 字段与错误显示；`--overview`/`--builder-demo`；自检追加 `builder_fields=ok coexist=ok overview=ok`；详见 [`docs/evidence/2026-12-30-workbench-pages.md`](docs/evidence/2026-12-30-workbench-pages.md)（7 张 1360×860 截图：coexist/coexist-rm-only/coexist-error/overview/overview-partial/builder-weapon/builder-style）。**依赖图（2026-12-30 第十一批，Linux 本地构建/自检/离屏验证）**：加载计划 `表格/依赖图` 切换 + `--graph`；只读 `rmtool deps --json <workspace>` 分层图（`workbench/src/dep_graph.h` 纯模型/环/SCC/布局/路由/标签）：必需/可选/别名→提供者/缺失红/硬·软冲突/推荐·建议/顺序边、箭头、未解析虚线节点、无效模组 `!`、成环节点+环边红高亮+嵌套弧+顶部环标签、层带、9 项图例、平行边错开、平移/滚轮缩放/`−`/`+`/`适应`、点击节点选中侧栏模组、节点与边 tooltip、loading/error/空态、按工作区缓存（`scan_mods` 清空）；自检末尾追加 `graph=ok`（纯断言 + `.work/workbench-selftest/graph-ws` 真实 CLI 夹具：a⇄b 环/别名/可选/孤立/未满足/冲突 + 错误态 + 点击选中 + 缓存清空）；`-DRM_WB_QA` + `RM_WB_QA=graph` 离屏点击验证；6 张 1360×860 截图 + [`docs/evidence/2026-12-30-workbench-graph.md`](docs/evidence/2026-12-30-workbench-graph.md)；旧 `--tab` 0..14/既有 token 顺序不变，`rmtool/` 未改，624 tests 不变；未 push。
- **Workbench 源码编辑器增强（2026-12-30 第十批，Linux/Windows CI 通过）**：纯 `UndoStack`（100 步/8MiB 快照历史 + 已保存基线）+ Lua/JSON/INI/Plain 逐行 tokenizer；Files/Manifest 撤销/重做工具栏与 `Ctrl+Z`/`Ctrl+Y`/`Ctrl+Shift+Z`（关闭 ImGui 内置撤销、聚焦时重载活动 InputText；`Ctrl+S` 保持）、已保存基线脏状态、`Insert snippet` 可撤销；只读 >96KB 默认行号+高亮预览、可编辑文件 `高亮预览`/`返回编辑` 切换当前缓冲区、Manifest INI 预览；`--file`/`--file-preview`/`--editor-demo`；自检末尾追加 `editor=ok highlight=ok`（旧 token/顺序不变）；`-DRM_WB_QA` 离屏键盘/工具栏注入验证；详见 [`docs/evidence/2026-12-30-workbench-editor.md`](docs/evidence/2026-12-30-workbench-editor.md)（7 张 1360×860 截图：lua-preview/lua-edit/json-preview/ini-preview/readonly-preview/en-lua-preview/qa-toolbar-undo-redo）。**依赖图（2026-12-30 第十一批）**：加载计划 `表格/依赖图` 切换 + `--graph`；`dep_graph.h` 纯模型/环/SCC/布局/路由 + 分层图、别名→提供者、可选/缺失/冲突/建议/顺序边、红环高亮、未解析节点、平移/缩放/适应、点击选中、tooltip、loading/error/空态；自检追加 `graph=ok`；详见 [`docs/evidence/2026-12-30-workbench-graph.md`](docs/evidence/2026-12-30-workbench-graph.md)（6 张 1360×860 截图）。截图：中文主界面 `2026-12-29-m2-workbench-zh.png`、M3 诊断页 `2026-12-29-m3-diagnostics.png`、M4 发布页 `2026-12-30-workbench-release.png`、发布分发/CI 区 `2026-12-30-workbench-release-dist.png`、发布签名字段 `2026-12-30-workbench-release-signing.png`、Ports 表单+预检 `2026-12-30-workbench-ports-validate.png`、模板页 `2026-12-29-gallery.png`、加载计划 `2026-12-29-graph.png`；UI 重做 after：`2026-12-30-workbench-redesign-{manifest,diagnostics,release,loadplan,ports,check,run,deps-tiers,light,en}.png`。
- 测试：`make test` 或 `python -m unittest discover -s tests -v`（**743 tests**：`test_rmtool` 62 + `test_batch` 10 + `test_batch_style` 25 + `test_load_plan` 17 + `test_locale_fill` 9 + `test_release` 36 + `test_distribution` 37 + `test_ci` 24 + `test_content_custom` 20 + `test_content_metadata` 17 + `test_content_amulet` 15 + `test_content_presets` 21 + `test_content_bindings` 24 + `test_content_town` 24 + `test_ci_keys` 32 + `test_release_archive` 23 + `test_index_verify` 16 + `test_fixes` 27 + `test_ports_extra` 89 + `test_content_extra` 26 + `test_content_style` 33 + `test_coexist` 34 + `test_deps` 47 + `test_presets` 75；假 Relink + 假 Monster-Ports，无游戏数据；临时目录走 `.work/tmp` 或 `RMTOOL_TEST_TMP`，不写系统临时目录；设置 `MHGUXX_RELINK` 时额外运行 17 个真实 SDK/Lua/真实检出可选测试（content_style 7 + batch_style 4 + coexist 4 + load_plan 真实对照 2；默认 46 skipped；2026-12-31 实测默认 743 OK/46 skipped、设 `MHGUXX_RELINK` 743 OK/0 skipped（含真实 SDK `RealReleaseArchiveTest`））；tests CI 安装 `cryptography` 以覆盖 Ed25519 签名测试）；Workbench 自检/构建见 `workbench/README.md`。
- 真机/真仓库联调：
  - M0：当前 `MHGUXX-Relink`（`1.0-preview-8-g3fe0704b`）与 `MHGUXX-Monster-Ports` 跑通 `doctor/info/api/ports info/list/check/render/new/check/audit/pack/verify`，见 [`docs/evidence/2026-12-29-m0.md`](docs/evidence/2026-12-29-m0.md)。
  - M2 首版 + 后续：Linux 构建（系统 SDL3 + FetchContent SDL3 两条路径）成功；`--self-test` 通过（当时 19 mods、hello-f1、catalog 21/23/59/181/182/20/15；2026-12-30 Relink `090755ba` 后动态为 20 mods/67 exports/195 imports/193 lua、`--self-test-authoring` 报告 `problems=1` 来自新增 `examples/town` 未构建；**2026-12-31 Relink PR #82/#83/#84 后递归为 23 mods（22 顶层 + `xianjue-fx/examples/relink` 构建模板）、`--self-test-authoring` `mods=23 ready=21 ... problems=2`（`load-plan` 级别：town + xianjue 模板；两个新原生示例 id 匹配、缺源 DLL 不计入 load-plan 问题，但源目录 `rmod_check` 各报 1 个预期缺库；rc0），`catalog` 计数不变（67/195/193）**；详见 `docs/evidence/2026-12-30-relink-catalog-sync.md`、`docs/evidence/2026-12-31-relink-pr82-sync.md`、`docs/evidence/2026-12-31-relink-pr83-84-sync.md`；check+inspect+audit=medium、pack=signed（keygen+ed25519）、install=ok、launch=ok、builder=ok、explain=ok、locale=ok、deps=ok、api_matches=12；带 `--ports` 时 ports=6 + ports_check=ok + ports_render=ok + ports_cmd=ok）；离屏/真实显示 GUI 冒烟通过；中文 UI 截图 `docs/evidence/2026-12-29-m2-workbench-zh.png`（英文版 `2026-12-29-m2-workbench.png`）；见 [`docs/evidence/2026-12-29-m2-workbench.md`](docs/evidence/2026-12-29-m2-workbench.md)。
  - **PR #1 评审/合并**（Akumi-xu：批量构建、加载计划、本地化、工作台安全安装）：独立评审 verdict **MERGE**（202 tests、真实 batch/`mhgu.lua`/load-plan/locale/install 验证；无阻塞问题，10 条非阻塞跟进）；已合并 `abe0b3be42`；见 [`docs/evidence/2026-12-29-pr1-review.md`](docs/evidence/2026-12-29-pr1-review.md)。
  - **CI 密钥/secrets 自动化 + 发布归档（2026-12-30 第十二批，离线+真实 Actions 验证；Linux/Windows CI 通过）**：① `ci keys`/`ci secrets`（见上，32 tests；真实临时仓库 `OWNER/rm-ci-secrets-test` 已删实跑 set/status/轮换/revoke/错误分类；输出脱敏、base64 仅 stdin、不配套密钥拒绝）；② `release --archive` 确定性发布归档 + `SHA256SUMS` + `--verify-archive` 只读校验（23 tests；`bundle` 字段 additive，默认流程不变；`--verify-archive` 不替代签名验证）；本地真实 Relink 下 `RealReleaseArchiveTest` 通过；证据 [`evidence/2026-12-30-ci-secrets-automation.md`](docs/evidence/2026-12-30-ci-secrets-automation.md)、[`evidence/2026-12-30-release-archive.md`](docs/evidence/2026-12-30-release-archive.md)。
  - **上游同步：monster_attack / precise_roll 助手与示例（Relink PR #83/#84，2026-12-31）**：Relink `59585756` 合并 PR #83（`lib/monster_attack.h` + `examples/monster-attack-trace`，怪物身体攻击→本地猎人接触只读追踪）与 #84（`lib/precise_roll.h` + `examples/precise-roll`，精确翻滚重叠观测）；均为只读 C11 helper（无宿主 ABI/运行时改动，源码 Mulan PSL-2.0），Linux clang/ASan/UBSan 测试通过并新增 `test-sdk-helpers` 接入 `make ci`/Linux CI；RM-Tools `catalog` 不变（67/195/193），示例 **22 顶层 / 23 递归**；`--self-test` `mods=23`、`--self-test-authoring` `mods=23 ready=21 ... problems=2`（`load-plan`：town + xianjue 模板；两新原生示例 id 匹配、缺源 DLL 不计入 load-plan 问题，源目录 `rmod_check` 各 1 个预期缺库错误 `trace.dll`/`roll.dll`；默认 15 示例列表不变）；真实检出 `test_coexist` 34 tests OK；证据 [`evidence/2026-12-31-relink-pr83-84-sync.md`](docs/evidence/2026-12-31-relink-pr83-84-sync.md)。
  - **上游同步：xianjue-fx 怪物贴身特效示例（Relink PR #82，2026-12-31）**：Relink `34caff4e` 新增 `sdk/runtime-mod/examples/xianjue-fx/`（原生 v17 场景图集/提交 + V2 观察回调 + 可选 Windows Vulkan 深度描边；源码仅 MulanPSL-2.0；不改运行时/ABI/默认渲染，`catalog` 仍 67 exports/195 wasm/193 lua/21 manifest/15 content_fields）；示例递归 **21 mods**（20 顶层 + `xianjue-fx/examples/relink` 构建模板），Workbench `--self-test` `mods=21`、`--self-test-authoring` `mods=21 ready=19 ... problems=2`（town 未构建 + xianjue 模板 id/缺 DLL，rc0）；`rmtool list`（包装上游 `rmod_list`）仍列 20 顶层 mod，`coexist`/Workbench 递归 21；模板源目录直接 `rmod_check` 报 2 expected error（构建产物在 `build/runtime_mods/`）；`rmtool catalog`/`check`/`audit`/`inspect` 无需代码改动；证据 [`evidence/2026-12-31-relink-pr82-sync.md`](docs/evidence/2026-12-31-relink-pr82-sync.md)。
  - **内容构建器扩展 4：自定义村庄 `town`（2026-12-30 第十四批，离线验证；Linux/Windows CI 通过）**：新增 `content new --type town` 与批量 `{"type":"town",...}`；多 town 合并为一个 `towns` 批次直接 `rm.register_content`（混合批次保留独立 towns 调用；纯 town 不捆绑/不加载 `lib/`）；校验镜像 GU `town.rs`/`rm_host_town_key`；`assets_dir`/`--assets-dir` 7 种布局存在性预检（缺失 exit 2 不落盘；默认 warning+README）；无 `content_id`/`content_meta`、无资源伪造；真实 `rmod_check` 0/0 + Lua 5.5.1 & LuaJIT mock host（`CALLS=1/2`）；新增 `test_content_town` 24 tests（20 便携 + 4 真实），全量 **727 tests**；未生成进入/切换自定义村庄的 native 请求/F1 菜单（上游 `examples/town` 为 native 旅行参考）、native C/Android 构建器、Workbench town 表单、资源内容/载体校验；真实进村/加载/存档/联机待实机；证据 [`evidence/2026-12-30-content-town.md`](docs/evidence/2026-12-30-content-town.md)。
  - **Workbench 发布补全（2026-12-31 第十六批，Linux 本地构建/自检/离屏截图验证；Linux/Windows CI 通过）**：① `--siblings DIR`（全模式第二行，输入+目录选择；只读评审/归档/只打包均传；缺失目录 CLI exit 2）；② 只打包不归档（`仅打包发布（不归档）` 与归档互斥；主按钮 `运行发布（不归档）` → `release <mod> [--out] [--siblings] [--force] --json`，无 `--archive`/`--with-index`/`--key`/`--pub`/`--archive-name`；`仅打包（无发布 ZIP）` 胶囊 + 内联 `release pack OK … no release ZIP (pack only)`，无 ZIP/index）；③ 归档第四行 `使用打包页密钥（Use Pack key）` 复制 Pack 页 key/pub 路径 + `生成密钥（pack keygen）`（默认 `<workspace>/.work/keys/release`；已有密钥默认拒绝、勾选 `覆盖已有密钥` 才覆盖；拒绝写入 Relink 检出；只显示路径+勿提交，不读取/显示/记录密钥内容；缺 `cryptography` 提示）；④ 独立 `校验索引签名` 面板（`rmtool index-verify`：索引/公钥/默认 `<index>.sig` 路径+选择器、`使用打包页公钥`、`验证索引签名` → 只读、无 Relink/MOD_DIR、不写文件；`索引签名有效/失败` 卡含 sha256/size/count/ed25519 verified、errors/warnings 与致命错误行；**只验证索引签名与结构，不验证归档/内容**；`--verify-archive` 仍仅格式/内部一致性）；`--self-test` 末尾追加 `release_pack=ok index_verify=ok`（在 `archive_sign=ok` 之后；旧 token/顺序不变）；新增 12 个启动参数（`--release-siblings`、`--release-pack-only/--release-pack-demo`、`--release-keygen-dir/--release-keygen-demo/--release-keygen-overwrite`、`--release-use-pack-key-demo`、`--verify-index/--index-verify-sig/--index-verify-pub`、`--pack-key/--pack-pub`）；5 张 1360×860 截图 [`evidence/2026-12-31-workbench-release-complete.md`](docs/evidence/2026-12-31-workbench-release-complete.md)；限制：全部同步无进度/取消、`--with-index`/签名仅归档模式（未暴露只打包+索引/签名）、未自动预填归档索引到校验面板、未真实 Windows/macOS 桌面点击、大归档/索引未压测；`--self-test-authoring` 现 `mods=23 ready=21 ... problems=2`（见上游同步）。
  - **Workbench 发布索引/签名（2026-12-31 第十五批，Linux 本地构建/自检/离屏截图验证；Linux/Windows CI 通过）**：发布页归档模式新增第三行 `生成索引并签名（--with-index）` 复选框 + `签名私钥（--key）`/`验签公钥（--pub）` 路径/文件选择 + 紧凑状态（`签名 + 验签`/`仅 --key（未验签）`/`缺少 --key`/`未签名`）；`--pub` 无 `--key` 在启动 CLI 前拒绝 + 真实 CLI exit 2，`--key` 无 `--pub` 允许并显式警告未验签（`signed=true, verified=false`）；`--with-index --key --pub` 生成 `index.json`/`index.json.sig` 并纳入归档（6 条目）与 `bundle`；结果卡/日志/`Copy summary` 显示 `索引 N 模组`、`ed25519 已签名/未验签`、`index.json (... signed/verified/signature)`；`--verify-archive` 增加索引摘要/`format-only` 提示（仍不认证签名）；`--self-test` 末尾追加 `archive_sign=ok`（在 `archive=ok` 之后；旧 token 顺序不变），新增 `--archive-with-index`/`--archive-key`/`--archive-pub`；4 张 1360×860 截图；限制：`verified` 仅表示密钥对经归档验签（release 不单独验证 `index.json.sig`；独立验签用 `install --index-sig --pub`）、无 keygen UI/`Use Pack key`、`--with-index`/签名仅归档模式、未暴露 `--siblings`/只打包不归档、同步执行、未真实 Windows/macOS 桌面点击；证据 [`evidence/2026-12-31-workbench-release-sign.md`](docs/evidence/2026-12-31-workbench-release-sign.md)。
  - **Workbench 发布归档/校验（2026-12-30 第十四批，Linux 本地构建/自检/离屏截图验证；Linux/Windows CI 通过）**：发布页工具栏 `打包发布归档（--archive）` 复选框 + 勾选后第二行 `归档名（--archive-name）`/`输出目录（--out）`/`覆盖已有产物（--force）`；不勾选时主按钮仍为只读 `Run release review`（`--report-only`），进入页面/切换模组的自动检查始终只读；勾选后主按钮运行 `release <mod> --archive … --json`（显式点击才写文件），结果复用评审卡片并显示 `bundle` ZIP 路径/sha256/大小/条目/`SHA256SUMS` manifest 与 `ZIP N 条目` 胶囊，`Copy summary`/日志追加 bundle 信息；致命错误（已有产物未 `--force`、非法归档名、`--report-only`+`--archive` 等）在归档行显示 CLI 错误并写日志，不覆盖上一次评审。同页新增可折叠 `校验发布归档`（`--verify-archive`）面板：输入/文件选择/`校验归档` 按钮 + 结果卡（`归档校验通过/失败`、`rc`、条目、归档 sha256/大小、`.rmod`/索引摘要、错误/警告列表）；运行 `release --verify-archive FILE --json`（不传 MOD_DIR、无需 Relink/模组/不写文件），篡改/坏 CRC/缺文件分别显示失败原因或致命错误行；只读校验不认证 Ed25519 签名。工作区重扫/切换模组/保存清除结果而保留可编辑选项。纯辅助 `release_archive_options_error`/`build_release_args`/`build_verify_archive_args`/`parse_bundle_summary`/`parse_verify_archive_report` + 日志行；`--self-test` 末尾追加 `archive=ok`（真实 `release --archive` 默认/自定义名/`--force`/已有产物 fatal、CLI 致命组合不写文件、`--verify-archive` OK/无 Relink 无模组/篡改失败/缺文件 fatal、工作区重扫清状态；旧 token/顺序不变）；新增启动参数 `--verify-archive FILE`/`--release-archive-demo`/`--archive-name NAME`。验证：`.work/build-ui-archive`（Release + 系统 SDL3 3.4.22）构建；绝对 Relink examples + 绝对 `--ports` 自检 `... find=ok archive=ok`；`--self-test-authoring`（`mods=20 ready=19 … problems=1` 为上游 `examples/town` 既有问题）/`--self-test-locale`/`--self-test-install`；`--tab 0..14` + 15 命名别名冒烟 rc0；全量 `703 tests OK`（默认 skipped=42；设 `MHGUXX_RELINK` 703 OK/0 skipped；未改 Python）；4 张 1360×860 截图见 [`evidence/2026-12-30-workbench-release-archive.md`](docs/evidence/2026-12-30-workbench-release-archive.md)。限制：签名/密钥 UI 未改（`--archive` 不暴露 `--key`/`--pub`/`--with-index`）；`--verify-archive` 不认证签名；归档/校验同步无进度条；大归档未测；未真实 Windows 桌面点击。
  - **内容构建器扩展 3：原生武器绑定（2026-12-30 第十一批，离线验证；Linux/Windows CI 通过）**：经 GU 后端 schema 核实，`weapon` 行支持 `effects`/`traits`（`NativeWeaponJson` + `bind_weapon`）；`content new --type weapon --effects/--traits` 与批量 weapon 条目经 `mhgu.native_rows` 生成原始 `weapons` 行（`kire_type`→`sharpness_type`、`kire_level`→`sharpness_level`，内联 `weapon_piece` claim/`content_meta`，与 amulet/presets 合并为一次 native_rows）；带绑定武器不是 `mhgu.weapon` 条目（`weapon_entry`/`get` 不认识、`finalized` 计数不含、不能作原生 recipe `target`/`to`，构建器报错）；`item` 绑定后端不支持（`JsonItemEntry` `deny_unknown_fields` 且非 `EquipmentTarget`；构建器明确报错不硬造）。真实 `rmod_check` 0/0 + 真实 `lib/mhgu.lua` mock-host（Lua 5.5.1 & LuaJIT）核对原始 `weapons` 行/claim/meta/行等价/claim 冲突/极简宿主；新增 `test_content_bindings` 24 tests（16 便携 + 8 真实），全量 **648 tests**；无绑定静态输出不变；真实游戏内未验收；证据 [`evidence/2026-12-30-content-item-weapon-bindings.md`](docs/evidence/2026-12-30-content-item-weapon-bindings.md)。
  - **内容构建器扩展 2：护石/预设/护甲绑定（2026-12-30 第九批，离线验证；Linux/Windows CI 通过）**：新增 **`amulet` 原生 bundle** 构建器（`content new --type amulet --amulet-file FILE` / 批量 `native:{tiers?,skill_pools?,slot_pools?}`；tier ID 11–255、skill pool 0–7 全字段+`min<=max`、slot pool 0–3+4 个 `probs` 和 ≤100；多条目合并为一个 `amulets` 对象）；新增 RM 内容预设 `effect_preset`/`trait_preset`（`template` XOR `preset`、内置 `mhgu:*` 模板名单与 store 匹配、`params` 按 `native_json` 限制、同批链≤8/无环/不跨 store）；`armor` 新增 `effects`/`traits` 绑定（字符串语义 + `{template,preset,params}` 对象；同批跨 store 校验）；`content batch` 支持全部新类型/字段；新增 **36 tests**（`test_content_amulet` 15、`test_content_presets` 21；含真实 `rmod_check` + `lib/mhgu.lua` mock-host），全量 **624 tests**；原生 `monster`/独立 `controller`/模板 provider/`item`+武器 `effects`/`traits` 仍手写（阻塞点见证据）；真实游戏内未验收；证据 [`evidence/2026-12-30-content-amulet-presets.md`](docs/evidence/2026-12-30-content-amulet-presets.md)。
  - **内容构建器扩展（2026-12-30 第八批，Linux/Windows CI 通过）**：`content new`/`batch` 新增 **`custom=true` 原生风格**（`--type style --custom`；显式 `style_id` 10–65535、`art_slots` 0–3、`controller`/`controller_input`、单 `kinds`、`arts` 1–190、`moves`/`hunter_arts`/`motion_banks`/`sync`；`registered` 控制器原子提交 `styles`+`controllers` 批次）与 `quest`/`map`/`monster`/`recipe` **元数据**、`map`/`quest` **原生行**、`recipe` **原生行**（仅 batch，需同批原生武器）；原生 `monster`、`amulet`、RM 内容预设、独立 `controller` 仍手写。真实 `rmod_check` 0/0 + 真实 `lib/mhgu.lua` mock-host（Lua 5.5.1 & LuaJIT）验证原生批次/claim/content_meta；`test_content_custom` 20 + `test_content_metadata` 17（+37），全量 **588 tests**（默认 25 skipped；设 `MHGUXX_RELINK` 0 skipped）；真实游戏内未验收；证据 [`evidence/2026-12-30-content-builders.md`](docs/evidence/2026-12-30-content-builders.md)。
  - **Workbench 页面补齐（2026-12-30 第八批，Linux/Windows CI 构建+自检通过）**：① 新增第 15 个标签「共存」（`--tab 14`/`coexist`，只读包装 `rmtool coexist --json <workspace>`）：摘要卡（RM/Forge/同时存在/旧 SDK/警告）、RM 模组与 Forge 产物表（NRO/mods/plugins/forge/launcher 类型、`legacy mhgu-sdk`/`位于 RM 模组`/元数据标记、相对路径+tooltip）、`both_present` 建议、旧 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro` 共享 GU 表/同表 ID 冲突/备份建议、警告滚动区、错误/空状态；首次进入自动扫描；不写/不加载/不验证 Forge。② Builder 单条表单补齐本地化（`--name-locale`/`--description-locale`，`;` 分隔）、多级（`--attack`/`--defense`/`--kire-type`/`--kire-level`/`--slots`/`--affinity`）、`--type style`（`--base`/`--kinds`/`--art-slots`/`--arts`/`--style-id`）；纯函数 argv 构造 + 客户端校验 + CLI 错误输出；`--builder-demo` 预填演示。③ 诊断新增「工作区总览」子页（`--overview` 直达）：每命令 1 个子进程批量运行 `list`/`check`/`audit`/`deps`/`coexist`，摘要卡 + 每模组 `检查`/`审计`/`依赖(边/冲突/建议/问题)` 表；失败来源/未检查行/截断/无 Relink 部分状态真实显示（不把失败当 OK）。④ 自检追加 `builder_fields=ok coexist=ok overview=ok` 与 `.work/` 夹具（本地化/多级/style 真实生成 + 无效输入、混合 coexist 夹具 + 致命错误、overview 四模组归属与无 Relink partial/缺失工作区 failed）；旧 token 顺序不变；未改 Python/CLI（本批验证时 550 tests；其后内容构建器+warning 修复批次后全量 588 tests）。⑤ 7 张 1360×860 截图 + [`docs/evidence/2026-12-30-workbench-pages.md`](docs/evidence/2026-12-30-workbench-pages.md)；`workbench/README.md`/`README.md`/`docs/ROADMAP.md`/`docs/ARCHITECTURE.md`/`docs/AUTHORING.md`/`docs/TUTORIAL.md` 同步。未 push。
  - **Workbench UI 重做 + CI 可执行签名（2026-12-30 第七批）**：① Workbench 设计系统 `workbench/src/ui_theme.h`（深/浅 token、5 档字体含 CJK/等宽、主/次/幽灵/危险按钮、胶囊/徽标/卡片/空状态）；84px 顶栏（状态胶囊+可编辑路径）、300px 侧栏（搜索+双行行+kind/状态点/计数）、自绘 14 标签条（分组+状态徽标）、可折叠等宽日志、14 页统一重排；Deps/Load-plan 渲染 `provides`/`aliases`/`advisories`/`soft_conflicts`；before/after 截图入库 [`evidence/2026-12-30-workbench-ui-redesign.md`](docs/evidence/2026-12-30-workbench-ui-redesign.md)；Linux/Windows CI 构建 + self-test 通过。② `ci init --sign` 生成可执行 Ed25519 签名/验签工作流（`RM_SIGNING_KEY_B64`/`RM_PUBLIC_KEY_B64`，缺省回落未签名 warning、单 secret 报错、运行期临时解码并清理）；AUTHORING 新增信任锚/密钥轮换章节 + [`evidence/2026-12-30-ci-signing-trust.md`](docs/evidence/2026-12-30-ci-signing-trust.md)；`test_ci` 18→24、全量 551 tests；**真实 GitHub Actions 三态已实跑**（无 secret→`::warning`+未签名成功；单 secret→`::error` 失败；双 secret→签名+验签通过），并发现/修复无 secret 缺 warning 缺陷；见 [`evidence/2026-12-30-ci-signing-real-actions.md`](docs/evidence/2026-12-30-ci-signing-real-actions.md)。
  - **依赖分级/provides 工具支持（2026-12-30 第六批）**：`rmtool deps`/`load-plan` 对齐 Relink loader/`rmod_check`/`rmod_list` 新契约——六类依赖/冲突/建议段、`[mod] provides` 别名（精确 id 优先/多 provider/alias 参与依赖/冲突/advisory/after/before/环）、advisory 永不失败（`advisories` 独立列表；`ok`/exit code 不受影响）、跨段重复报错、环带参与者+边（`dependency/load-plan cycle ... (a requires b; b requires a)`；`load-plan` 列出全部 pending 参与者与边）；`deps` 新增 `aliases`/`soft_conflicts`/`advisories` 与 issue codes（`bad-provides`、`recommends-*`、`suggests-*`、`soft-conflict`、`peer-invalid` 等），旧 JSON/旧边形状向后兼容；`load-plan` 新增 `aliases`/`advisories`、advisory 边（`recommends`/`suggests`/`soft_conflicts`）与别名 `alias`/`providers`；`explain` 新增 `bad-provides`/`deps-alias`/`deps-advisory` 主题并更新 `deps`/`bad-section` 映射（22 主题）；`preset` 新增 `manifest-tiers-provides`（28 预设）并更新 `workflow-deps`/`workflow-explain`；新示例 `examples/tiers-demo/`（5 模组：provides/required/recommends/suggests/soft_conflicts/after 别名）；文档计数更新为真实 `catalog` 值（21 hooks/23 events/60 exports/184 WASM imports/183 `rm.*`/21 manifest/15 content fields）；真实 Relink 对照：`rmod_check user` 0 error/2 warning、`rmod_list --check` 退出 0 且 `Load order` 与 `load-plan` 一致、`deps`/`load-plan`/`release --report-only` 无 false error；`test_deps` 47（+16）、`test_load_plan` 17（+8，含 2 个可选真实对照）、`test_rmtool` 62、`test_presets` 75、`test_fixes` 27；全量默认 545 OK/17 skipped、真实 Relink 545 OK/0 skipped；见 [`docs/evidence/2026-12-30-rmtools-manifest-tiers.md`](docs/evidence/2026-12-30-rmtools-manifest-tiers.md)。
  - **M4 SDK 署名/上游同步/HAP 许可/旧 SDK 共存提示（2026-12-30 第五批）**：`super-wzk/mhgu-mods` MIT 署名核对（`runtime/gu/LICENSE-MIT` 与上游 LICENSE 逐字节相同；`THIRD_PARTY_NOTICES`/`runtime/gu/README.md` 链接改为规范上游并注明 PR #41/#42 经 fork、适配基准 `2a3a72b1`→`0f76432b`；`README.md` §许可补 mhgu-mods 段落；HAP 原先不带许可文本 → 在 `rawfile/licenses/` 打包 `LICENSE` + `THIRD_PARTY_NOTICES`，`make test-license-bundle` 纳入 `make ci`；PC/Android 原已带）；SDK 评估：`mhgu-mods` 当前 `11c32cc2` 相对 `0f76432` +52 commits/300 files 主要为 Newtype 装备系统/技能/UI 插件与 SDK 内部扩展，RM API/`mod.ini`/`mhgu.*` 契约未变 → **工具不追补 API**（API 由其他开发者补齐），只保持署名/版本引用准确；`coexist` 新增旧 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro` 精确识别与共享 GU 表/同表 ID 冲突/先备份存档警告（`test_coexist` 34）；`MHGUXX-Relink` 再同步上游 `2b59a10b`（Menu mouse 装备箱指针/道具箱网格，#610）→ `827ed104`，另 `a4184f54`（署名文档）、`a9330ee5`（HAP 许可）；`make ci` 通过；见 [`docs/evidence/2026-12-30-sdk-attribution-sync.md`](docs/evidence/2026-12-30-sdk-attribution-sync.md)。
  - **M4 批量 style / coexist / Workbench 签名 UI（2026-12-30 第四批）**：`content batch` 支持 `style` 条目（混合/纯 style；显式 `content_key`/`key`/slug `id`/默认 `<mod>:style/<n>`；`examples/workshop-kit-style.json` 真实 `rmod_check 0/0`）；可选只读 `rmtool coexist`（真实 examples 19 RM/0 Forge、Relink 根 107 RM/0 Forge/无误报、混合临时目录 2 RM/6 Forge/`both_present=true`；30+5 tests）；Workbench 发布页 Index `--sign-key`/`--sig-out` + Install `--index-sig`（自动派生/预填/守卫；自检 `sign=ok`；截图 `2026-12-30-workbench-release-signing.png`）；`MHGUXX-Relink` PR #71–#75 全部合并（`d59841c0`，含 #74+#75 测试顺序交互修复；`make ci` 通过）并再同步 upstream 3 提交至 `5e455a82`（`make ci`/`test-settings-panel`/`test-gu-content` 通过）；见 [`docs/evidence/2026-12-30-m4-batch-style-coexist-prs.md`](docs/evidence/2026-12-30-m4-batch-style-coexist-prs.md)。
  - **M4 签名/风格/教程/Workbench 分发（2026-12-30 第三批）**：Ed25519 索引签名（`index --sign-key`/`release --with-index --key` 生成 `index.json.sig`；独立 `cryptography` 验签；`install --index-sig --pub` 验签安装；篡改索引 → exit 1 且不触碰目标）；`content new --type style`（真实 `rmod_check 0/0` + 真实 `mhgu.lua` `finalize`/Lua/LuaJIT harness 33 tests，静态 style 需非 native 武器绑定）；`docs/TUTORIAL.md` + 3 个新示例（localized 5 entries、armor-set 7 entries 均 `rmod_check 0/0`、`enabled.txt.example` 经 `load-plan` 验证）；Workbench 发布页 Index/Install from index/Author CI + Ports 表单 `Validate (--dry-run)`，自检 `ci=ok`；`MHGUXX-Relink` 再同步 upstream 2 提交（`ea74d0c8`，`make ci` 通过）；见 [`docs/evidence/2026-12-30-m4-signing-style-tutorial.md`](docs/evidence/2026-12-30-m4-signing-style-tutorial.md) 与 [`docs/TUTORIAL.md`](docs/TUTORIAL.md)。
  - **M4 分发/CI/Workbench 后续（2026-12-30 第二批）**：`release --with-index` 真实签名打包 → `index.json`/`release.json`/`RELEASE.md`/`.rmod`；`index` 包装（拒绝覆盖/`--force`/Ed25519 校验）；`install --dry-run` 与真实安装到 `runtime_mods`（sha256/验签/`rmod_check` 复检 0/0、重复拒绝覆盖）；作者 CI 在真实 GitHub Actions 验证（root、subdir、空格/Unicode 路径、SHA ref、`workflow_dispatch`、`git ls-files` 回退，ubuntu+windows 全通过，临时仓库已删）；`ports menu/map-port --dry-run` 真实预检；Workbench Catalog `Insert snippet` + Ports Menu/Map-port 表单（14 标签）；见 [`docs/evidence/2026-12-30-m4-distribution-ci.md`](docs/evidence/2026-12-30-m4-distribution-ci.md)。
  - **M4 首版（release/ci/ports/发布页）**：`release` 真实 `hello-f1` report OK / 签名打包 sha256+verify 通过 / 重复拒绝覆盖；`ci init` 生成 YAML（后续已用真实 GitHub Actions 验证，见上）；`ports doctor`/`check --json`/`build --dry-run` 对真实 Monster-Ports 可用（6 模块/6 hunts）；Workbench 14 标签重建，`--self-test-install/authoring/locale` 与完整 `--self-test`（含 `release=ok`）通过；PR 评审非阻塞项（templates 守卫、explain hints、batch 路径、元数据/content-key 校验、locale 硬链接回退、Windows NUL stdin、`--tab` 顺序等）已修；见 [`docs/evidence/2026-12-30-m4-release-ci.md`](docs/evidence/2026-12-30-m4-release-ci.md)。
  - M3 批次（deps/presets/content 扩展/诊断页）：`deps` 在真实 `examples/` 根目录扫描 19 mods、`dep-user -> dep-lib` OK/顺序正确；`preset` 27 预设 + 14 模板；`content new` 本地化/多级武器/多级防具 + 真实 `rmod_check 0/0`；Workbench 诊断页 Explain/Locale/Deps 同屏（截图）；`--self-test` 含 `explain=ok locale=ok deps=ok`；见 [`docs/evidence/2026-12-29-m3-batch.md`](docs/evidence/2026-12-29-m3-batch.md)。
  - M1 首版 + 补充：`catalog` 真实计数（21/23/59/181/182/20/15）；8 个模板（`lua-f1`/`lua-f1-page`/`lua-ui`/`lua-events`/`lua-hit-logger`/`lua-content`/`lua-weapon`/`wasm-rust`）全部生成并通过 `rmod_check 0/0`（`wasm-rust` 另经 `python build.py` 实际编出 wasm）；`inspect` 对 `wasm-rust` 模板识别 8 imports/4 exports（`rmod_init` 在列）、未知导入/缺 `rmod_init`/坏 magic/缺文件均按预期报错或警告；`check --json` 有效/无效 mod 正确解析；`ports list --json` 真实输出 6 个模块。见 [`docs/evidence/2026-12-29-m1.md`](docs/evidence/2026-12-29-m1.md)。

后续计划：**M4 收尾**（文档与 Relink 单源同步、真实游戏/Android 验证发布产物、fork PR/Environment secrets 与原子多 secret 更新、旧指纹退役/重签流程演练、coexist 的 Windows/真实 `.nro`/旧 SDK 样本验证、Workbench 真实 Windows/macOS 交互验证）、**M3 收尾**（模板 provider 生态、`item` 绑定（后端不支持）、原生 monster/独立 controller（如需要）；town 的 native 旅行配对/F1 菜单、Workbench town 等新类型表单、资源内容/载体校验；发布页归档/索引校验自动预填与进度条/取消、超大归档性能、只打包+索引/签名组合；跨模组总览异步化/进度条（当前同步、check/audit 上限 250））。详见 [`docs/ROADMAP.md`](docs/ROADMAP.md)。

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

# 4c. M4：发布审核、作者 CI、Ports 体检（release 默认写 dist/；--report-only 不写）
python3 -m rmtool release runtime_mods/my-mod --relink /path/to/MHGUXX-Relink --report-only --json
python3 -m rmtool release runtime_mods/my-mod --relink /path/to/MHGUXX-Relink --key keys/ed25519.key --pub keys/ed25519.pub --out dist
python3 -m rmtool release runtime_mods/my-mod --relink /path/to/MHGUXX-Relink --out dist --force
python3 -m rmtool ci init /path/to/my-mod-repo --relink-ref master --dry-run
python3 -m rmtool content batch examples/workshop-kit-style.json --out runtime_mods --relink /path/to/MHGUXX-Relink
python3 -m rmtool coexist /path/to/game_dir --json
python3 -m rmtool content new my-style --type style --name "Valor LS" --base valor --kinds ls --art-slots 3 --dest runtime_mods --relink /path/to/MHGUXX-Relink
python3 -m rmtool release runtime_mods/my-mod --relink /path/to/MHGUXX-Relink --out dist --with-index --key keys/ed25519.key --pub keys/ed25519.pub --json
python3 -m rmtool index dist --relink /path/to/MHGUXX-Relink --sign-key keys/ed25519.key --pub keys/ed25519.pub --force --json
python3 -m rmtool install dist/index.json my-mod --relink /path/to/MHGUXX-Relink --index-sig dist/index.json.sig --pub keys/ed25519.pub --dest runtime_mods --dry-run --json
python3 -m rmtool index dist --relink /path/to/MHGUXX-Relink --pub keys/ed25519.pub --json
python3 -m rmtool install dist/index.json my-mod --relink /path/to/MHGUXX-Relink --pub keys/ed25519.pub --dest runtime_mods --dry-run --json
python3 -m rmtool install dist/index.json my-mod --relink /path/to/MHGUXX-Relink --pub keys/ed25519.pub --dest runtime_mods --json
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports doctor --relink /path/to/MHGUXX-Relink --json
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports menu --dry-run --sdk /path/to/MHGUXX-Relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /path/to/android-ndk --out /path/new-build/runtime_mods
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports map-port --dry-run --source runtime_mods/pink-rathian --template /abs/q0011210.arc --quest 12000257 --species 257 --map 23 --out /path/new-build/runtime_mods
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports check --json
python3 -m rmtool --ports /path/to/MHGUXX-Monster-Ports ports build --dry-run pink-rathian --root /path/04_assets_parent --sdk /path/to/MHGUXX-Relink/runtime --out /path/out

# 4b. M3：依赖/预设/本地化/错误解释/内容构建
python3 -m rmtool deps runtime_mods --json
python3 -m rmtool deps examples/tiers-demo
python3 -m rmtool load-plan examples/tiers-demo --json
python3 -m rmtool preset list
python3 -m rmtool preset show hook-around --var mod_id=my-mod
python3 -m rmtool preset show manifest-tiers-provides --var mod_id=my-mod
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
docs/TUTORIAL.md          从零到发布的分步教程（中文 + English summaries）
CONTRIBUTING.md           协作约定
examples/                 示例清单（workshop-kit*.json、workshop-kit-style.json、enabled.txt.example；见 examples/README.md）
rmtool/                   rmtool CLI 包（Python 标准库；Ed25519 签名可选依赖 cryptography）
  cli.py                  子命令实现
  relink.py               Relink 检出定位与 SDK 工具调用
  ports.py                Monster-Ports 检出定位/现成工具调用 + doctor/check_json/preflight_build
  apiindex.py             RM API 文档/SDK 检索
  catalog.py              M1：机器可读 API 目录提取（只读；不执行上游 Python）
  templates.py            M1：模板（rmod_new 类、上游示例类、wasm-rust 跨平台）
  inspect.py              M1：静态体检（manifest、WASM imports/exports、Native 格式/符号）
  batch.py                单个 Lua 模组内混合注册多条内容（item/armor/weapon/style）
  load_plan.py            工作区启停、六段依赖/provides/别名/advisory、loader 等待模型顺序与环参与者+边、DOT 导出
  content.py              M3：内容构建器（item/armor/weapon/静态 style/custom=true 风格/quest/map/monster/recipe 元数据/原生 map+quest+recipe/amulet 原生 bundle/effect_preset+trait_preset/armor effects+traits → Lua 内容模组 + rmod_check）
  coexist.py              M4 可选：只读 Forge/RM 共存扫描（mod.ini/.nro/mods/plugins/forge*/recomplauncher.json；有界 BFS；不写不执行；不验证 Forge）
  deps.py                 M3：依赖/版本范围/冲突/advisory/load_order 分析（六段、provides 别名、多 provider、拓扑顺序、环参与者+边、issues）
  release.py              M4：发布/审核清单（check/audit/inspect/locale/deps + 可选 pack/verify + --with-index + release.json/RELEASE.md）
  distribution.py         M4：`index`/`install` 安全包装（覆盖守卫/路径与 sha256 校验/dry-run/安装后 rmod_check）+ Ed25519 索引签名/验签（`ed25519:<b64>`）
  ci.py                   M4：作者 GitHub Actions 工作流生成（ci init；Linux+Windows check/audit/pack/verify；真实 GitHub 验证）
  presets.py              M3：28 个精选预设 + 14 模板画廊（只读文本）
  locale.py               M3：多语言报告/填充（locales/*.ini 对照参考语言，缺失键批量补齐）
  explain.py              M3：错误解释知识库（22 主题；rmod_check/运行时/打包错误含 provides/别名/advisory/环 → 原因/修复/参考）
workbench/               M2–M4：RM Workbench（C++17 + ImGui 1.92.8 + SDL3，CMake；Linux+Windows；15 标签，含 coexist 只读页/工作区总览）
third_party/             vendored ImGui 1.92.8（MIT）与 nlohmann/json 3.11.3（MIT）
tests/test_rmtool.py      CLI 单元测试（假 Relink + 假 Monster-Ports；Windows/Linux 路径兼容；62）
tests/test_batch.py       批量内容构建测试（10）
tests/test_batch_style.py 批量 style 条目测试（25；21 便携 + 4 可选真实 SDK/Lua）
tests/test_coexist.py     coexist 只读扫描测试（34；30 便携 + 4 可选真实检出；含旧 mhgu-sdk 插件警告）
tests/test_load_plan.py   加载计划/启停/图/tiers/provides/advisory 测试（17；15 便携 + 2 可选真实 Relink 对照）
tests/test_locale_fill.py 本地化预览/写入/回退测试（9）
tests/test_release.py     发布流水线 + --with-index/索引签名测试（36）
tests/test_release_archive.py release --archive 确定性归档/SHA256SUMS/verify/tamper/密钥排除测试（23；22 便携 + 1 可选真实 SDK）
tests/test_index_verify.py   index-verify 独立索引签名校验测试（16；ok/json/篡改/错 key/格式/结构/只读/致命）
tests/test_distribution.py index/install 包装 + 索引签名/验签测试（37）
tests/test_content_style.py style 构建器测试（33；26 便携 + 7 可选真实 SDK/Lua）
tests/test_ci.py          作者 CI 工作流生成测试（24；含真实 Actions 修复回归、--sign Ed25519 签名/无 secret warning/secret 卫生/YAML 校验）
tests/test_ci_keys.py     ci keys/ci secrets 自动化测试（32；fake gh/脱敏/错误分类/配套校验/真实 pack+verify 可选）
tests/test_fixes.py       PR 评审跟进修复测试（27；含 explain 新主题/映射）
tests/test_ports_extra.py Ports doctor/check/build+menu+map-port 预检测试（89）
tests/test_deps.py        deps 模块/范围/图/循环/load_order/tiers/provides/advisory 测试（47）
tests/test_presets.py     预置片段/占位符/模板画廊测试（75；含 manifest-tiers-provides）
tests/test_content_extra.py 内容构建器扩展测试（本地化/多级/范围校验，26）
tests/test_content_custom.py custom=true 风格构建测试（20；17 便携 + 3 可选真实 SDK/Lua）
tests/test_content_metadata.py quest/map/monster/recipe 元数据与原生行构建测试（17；12 便携 + 5 可选真实 SDK/Lua）
tests/test_content_amulet.py 护石 amulet 原生 bundle 构建测试（15；12 便携 + 3 可选真实 SDK/Lua）
tests/test_content_presets.py RM 内容预设/护甲 effects+traits 绑定构建测试（21；17 便携 + 4 可选真实 SDK/Lua）
tests/test_content_bindings.py 原生武器 effects+traits 绑定/原始 weapons 行/claim+meta/recipe 限制测试（24；16 便携 + 8 可选真实 SDK/Lua）
tests/test_content_town.py 自定义村庄 towns 批次/校验/资源预检/混合构建测试（24；20 便携 + 4 可选真实 SDK/Lua）
pyproject.toml            可选 pip install -e .（提供 rmtool 命令）；无第三方依赖
Makefile                  Linux/macOS/MSYS2 便利入口（test / doctor / api / ports-info / clean）
.github/workflows/tests.yml  Linux + Windows CI 矩阵（Python/rmtool 无游戏数据测试）
.github/workflows/workbench.yml  Linux + Windows CI：CMake 构建 Workbench + --self-test-install/--self-test-authoring/--self-test-locale/--self-test
```

## 许可与参与

- 代码许可：[Mulan PSL v2](LICENSE)（与 MHGUXX-Relink 一致）；第三方组件许可见 `third_party/` 与各文件头。
- 贡献：[CONTRIBUTING.md](CONTRIBUTING.md)（范围/开发/测试/PR 约定）；安全报告：[SECURITY.md](SECURITY.md)；变更记录：[CHANGELOG.md](CHANGELOG.md)。
- 本仓库**不包含**游戏数据、游戏原始资产、第三方 Mod 或 Forge/MHguSDK 代码；测试使用假数据/合成夹具；真实模组/资源由作者自备并遵守各自许可。

---

**English (short)**: `MHGUXX-RM-Tools` is the **Runtime Mods (RM API) authoring toolchain** for MHGUXX-Relink (Lua/WASM/Native mods only; no Forge/NRO/MHguSDK, no asset/model editors, no game data). M0 ships `rmtool` (doctor/info/new/list/check/audit/pack/api) as a thin, strict, testable orchestration layer over upstream `sdk/runtime-mod/rmod_*.py`, plus `rmtool ports ...` to reuse the existing vertical build/registry tools in `MHGUXX-Monster-Ports` without moving them. M1 adds the machine-readable API catalog/templates/inspect, and M2 ships the C++/ImGui/SDL3 RM Workbench (Linux + Windows). M3 adds template discovery, batch creation, dependency reports, localization and diagnostic hints. M4 adds a release/review pipeline (`release`), author CI workflow generation (`ci init`, verified on real GitHub Actions), distribution (`index`/`install`, optional Ed25519 index signing/verification), Ports doctor/check/preflight, a style content builder, a tutorial and validated examples, and Workbench Release distribution/CI actions with signing/verification fields, Catalog snippet insertion and Ports forms with `--dry-run` validation, `content batch` style entries, an optional read-only Forge/RM coexistence scanner (`coexist`) that detects `.nro`/Forge `mods/`/`plugins/` artifacts alongside RM `mod.ini` mods without validating, loading or modifying Forge, and tiered-dependency/provides support in `deps`/`load-plan`/`explain`/`presets` (six sections, `[mod] provides` aliases with exact-id precedence and multi-provider rules, non-failing `recommends`/`suggests`/`soft_conflicts` advisories, cycle participants+edges, and `examples/tiers-demo`).
