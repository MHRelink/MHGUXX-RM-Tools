# RM Workbench

`rmworkbench` 是 MHGUXX-Relink **Runtime Mods（RM API）** 作者的桌面工作台，C++17 + Dear ImGui 1.92.8 + SDL3（SDL_Renderer3；跨平台：Linux / Windows）。它不复制 SDK 规则，所有目录/检查/体检逻辑通过 `python -m rmtool ... --json` 调用本仓库的 Python CLI。

## 创作流程 · Authoring

1. 指定可信的 Relink 源码目录和自己的工作区，点击「重新加载」。在「构建」里选择「模板」「单条内容」或「JSON 批量构建」。输出目录默认是当前目录下的 `rmtool-out`。生成后切到输出目录再重新加载。
2. 「依赖」检查本次扫描出的全部模组，按编号显示预计顺序。切换到「检查」查看单个模组的 SDK 诊断和修复建议。预检只读磁盘上的文件，编辑后先保存。
3. 「本地化」可预览变动的键和参考文本。用「运行」页安装前请检查来源和目录，并仅加载可信模组。

Select a trusted Relink checkout. Open Builder to choose a template, a single entry or a JSON batch. Reload the output folder to see new mods. Dependencies checks all scanned mods on disk. Check shows per-mod SDK diagnostics and matching fixes. Review the Locales preview before writing.

| 启动参数 / Flag | 用途 / Action |
| --- | --- |
| `--templates` | 打开模板列表 / Browse SDK templates |
| `--batch examples/workshop-kit.json` | 预览清单 / Preview the specification without building |
| `--deps-report` | 检查工作区依赖 / Check workspace dependencies |
| `--check-report` | 检查首个模组 / Validate the first mod |
| `--self-test-authoring` | 只读测试模板和依赖 / Headless template and dependency checks |

详见[创作指南 / Authoring guide](../docs/AUTHORING.md)。

## 功能

- **项目/Mod 列表**：扫描 Workspace 下的 `mod.ini`（单个 mod 目录、`runtime_mods/` 或 Relink `examples/` 均可），显示 `id [kind] - name`。
- **Manifest 标签页**：查看/编辑 `mod.ini`，`Save mod.ini` 写回文件（纯文本编辑；保存后建议重新 Check）。
- **Check 标签页**：运行 `rmtool check --json`，按目标显示 errors/warnings 与原始 `rmod_check` 输出。
- **本地化（Locales）标签页**：选定参考语言和目标语言，检查 `locales/*.ini`，预览缺失键，确认后写入。详见[补齐语言文件](#补齐语言文件)。
- **Audit 标签页**：运行 `rmtool audit --json`，显示风险等级（high/medium/low）、errors/warnings、按严重度/类别分组的命中位置（`file:line`）与文件列表；只读、不阻止加载。
- **Inspect 标签页**：运行 `rmtool inspect --json`，显示 Lua 入口、WASM imports/exports（含未知导入）、Native 格式/符号检查、AOT 提示与错误/警告。
- **源码（Files）标签页**：列出 mod 目录内 `.lua/.ini/.json/.md/.c/.h/.rs/.toml/.txt` 等文件（深度≤2；跳过 target/build/data 等）；**内置轻量编辑器**：文本文件（≤96KB）可直接编辑（`InputTextMultiline`），`Save file` 显式保存、`Reload file` 重读、`[已修改]` 标记；二进制/超限只读预览。可选外部编辑器（`--editor` / `RM_WORKBENCH_EDITOR`，留空则系统默认程序打开）；`Refresh files` / `Open folder`。切换文件时未保存修改会丢弃并记日志。
- **构建（Builder）标签页（M3）**：选择 `item`/`armor`/`weapon`，填写 Mod ID、原生 ID、名称、描述、输出目录与内容键，以及按类型字段（item: icon/rarity/sell/max carry；armor: part/model/price/defense；weapon: kind/attack/kire/model/price/rarity）；点击 **Generate content mod** 调 `rmtool content new` 生成完整 Lua 内容模组（`mod.ini`、`main.lua`、`lib/`、`README.md`）并自动 `rmod_check`；显示输出，`Open output folder` 打开输出目录。
- **Pack 标签页**：设置输出 `.rmod` 路径（默认 `rmtool-out/<mod-id>.rmod`）；**Pack** 调 `rmtool pack pack ... -o ... [--ed25519-key KEY]`，**Verify** 调 `pack verify ... [--ed25519-pub PUB]`；可选 **Keygen (ed25519)**（`rmtool pack keygen --out DIR`，自动填入 `ed25519.key`/`ed25519.pub`，并提示备份私钥）；显示输出/退出码。未设私钥时为未签名归档；仅点击 Pack/Keygen 才写文件。**ed25519 keygen/签名依赖上游 `rmod_pack.py` 所需的 Python `cryptography` 包**（`python -m pip install cryptography`；缺失时日志给提示，未签名打包不受影响）。
- **API Catalog 标签页**：搜索/过滤 `rmtool catalog`（hooks/events/exports/wasm_imports/lua_api/manifest/content_fields）；选择条目后可 **Copy**（Ctrl+点击也可复制）或 **Search docs**（`rmtool api --json` 在 Relink 文档/SDK/示例中定位说明，显示 `file:line text`）。
- **Ports 标签页**：填写 `MHGUXX-Monster-Ports` 检出路径并 **Load ports**（`rmtool ports list --json`），以表格只读显示 registry 模块；支持 **Check registry**（`ports check [--mods DIR]`）、**Render hunts.tsv**（`ports render --out FILE`）以及 **自定义 ports 命令**（`Run command`，按 shell 风格引号拆分后原样透传：`build pink-rathian --root … --sdk … --cc … --ndk … --out …`、`menu …`、`map-port …`、`run <tool> …`；相对路径相对 Monster-Ports 根目录；首 token 仅允许 `info/list/check/render/reserve/build/menu/map-port/run`）。输出显示在页内。
- **Run 标签页（本地运行回路）**：
  - `Relink executable` / `Game root`（默认自动探测 `<relink>/build/mhguxx-relink[.exe]` 与其目录；可用 `--relink-exe`/`--game-dir` 覆盖，`...` 选文件/目录）。
  - **Install selected mod → runtime_mods**：把当前模组复制到 `<game>/runtime_mods/<源目录名>`。同路径、父子嵌套、链接或目录联接、缺少常规 `mod.ini` 的已有目标会被拒绝。覆盖前需勾选 `Overwrite installed mod`。先在游戏根目录暂存完整副本，再切换目录。切换失败时尝试回退，日志会提示无法恢复的备份路径。覆盖成功后，旧版保留在 `<game>/.rmworkbench-install-*/previous/<源目录名>/`，可按运行页和日志显示的路径找回。安装不改存档或 `enabled.txt`，重启 Relink 生效。
  - **Launch Relink**：detached 启动 exe（cwd=game root），stdout/stderr 重定向到 `.work/workbench-logs/relink-YYYYMMDD-HHMMSS.log`（不写 `/tmp`）；**Refresh log** 读尾部（最多 16KB）显示在 Run 页；**Auto refresh (0.75s)** 自动轮询（默认开）并高亮错误（红）/警告/hint（黄）行（最多 400 行）；**Open log file** / **Open game folder** 用系统默认程序打开。
  - Manifest/Ports/Run 页提供 **Open folder / Open mod folder**（`SDL_OpenURL file://…`，系统文件管理器/默认程序）。
- **文件夹选择**：Relink / Workspace / Ports / Game root 路径旁 `...` 调 SDL3 原生目录选择；Relink exe 用原生文件选择（取消/不可用不影响已有路径）。
- **中文 UI**：自动探测系统 CJK 字体（Linux Noto CJK/WQY；Windows 微软雅黑/黑体/宋体/等线；macOS PingFang/STHeiti）并切换中文界面；无 CJK 字体时回落英文UI。可用 `--cjk-font PATH` 指定字体，`--no-cjk-font` 强制英文/默认字体。
- **主题**：默认深色；`--theme dark|light` 或顶栏 `主题` 按钮 / `Ctrl+T` 切换深/浅色（浅色截图见 `docs/evidence/2026-12-29-m2-workbench-light.png`）。
- **日志条**：显示命令结果/错误；`Reload` 重新扫描 Workspace 并刷新 catalog。
- **键盘快捷键**：`F5` 重载 Workspace + Catalog；`Ctrl+S` 保存（清单页保存 `mod.ini`，源码页保存当前文件）；`Ctrl+T` 切换深/浅主题；`Ctrl+Enter` Check；`Ctrl+Shift+Enter` Inspect；`Ctrl+Shift+A` Audit（需选中 mod；输入框聚焦时也能触发）。
- **`--self-test`**：无窗口自检（catalog + inspect + check + audit + api 检索 + keygen + **signed pack/verify**（需要 `cryptography`）+ install 到假游戏根 + detached launch/日志捕获 + **Builder 生成 item 模组**（`builder=ok`）；传 `--ports` 时另测 ports list + check + render hunts.tsv + 自定义 ports 命令 `list`；临时文件全部在 `.work/workbench-selftest/` 后清理，不写 `/tmp`），供 CI/无桌面环境使用。
- **`--screenshot PATH`**：保存首个可用帧 BMP（隐含 `--frames 3`；用于文档/回归截图；不写 `/tmp`）。
- **`--self-test-install`**：在 `.work/` 独立夹具中验证同目录、双向嵌套、覆盖保护、备份与交换失败回退。无需游戏目录或 Relink 源码。

### Installation and rollback

The **Run** tab stages the selected mod before installing it into `<game>/runtime_mods/<source-folder>`. Source and destination must be separate directories. Linked files, redirected install targets and existing targets without a regular `mod.ini` are rejected. **Overwrite installed mod** applies to one attempt. The previous folder is retained at `<game>/.rmworkbench-install-*/previous/<source-folder>/`. If switching fails, Workbench attempts to restore it and logs the backup path if recovery fails. Restart Relink to load the change. The installer leaves save files and `enabled.txt` untouched.

Run `rmworkbench --self-test-install` for isolated path and rollback checks in `.work/`. No game installation or Relink checkout is needed.

## 补齐语言文件

1. 选择模组，在「本地化」页选参考语言，默认 `en`。点击「检查语言文件」查看各语言的键数、缺失、多余、空值、重复与解析错误。悬停在非零问题数上可查看对应键名或错误行。报告覆盖已有文件，勾选目标语言后也会列出缺失的目标文件。
2. 默认仅向已有的其他语言补齐缺失键。勾选目标语言可缩小范围。需要新增语言时同时勾选「新建缺失的语言文件」。需要用参考值替换已有空值时开启「替换已有空值」。已翻译的非空值保留。
3. 点击「预览补齐」，逐语言核对文件和键名。请先保存或重读源码页中尚未保存的语言文件。点击「写入预览内容」后再点「确认写入」，工作台会重新预览。改动清单有变化时需重新确认。刷新模组或修改选项后，旧预览失效。
4. 写入后会刷新报告。在源码页逐项翻译补齐的参考文本。键完整只代表结构检查通过，无法判断翻译质量。

### Locales

Select a reference language (default `en`) and run **Run report** to inspect all language files. Hover over issue counts for details. **Preview fill** lists the proposed keys without writing. By default it targets existing languages other than the reference. Select specific languages to narrow the scope, enable **Create missing files** to add languages, or opt into **Replace empty values**. Nonempty translations are preserved.

Save or reload pending locale edits in **Files** before choosing **Apply preview…** and confirming **Write files**. A changed plan requires another review. Translate the copied text in **Files** after the report refreshes.

The following two commands require a mod with `mod.ini` and `locales/en.ini`. Neither command writes translations or requires a Relink checkout. With multiple mods, the localized `hello-f1` example is preferred.

```bash
# 仅检查本地化桥接，预览向 ja 添加缺失键及替换空值
# Headless report and dry-run for ja, including creation and empty-value replacement
./build-workbench/rmworkbench --self-test-locale --workspace /path/to/mod

# 打开本地化页并运行只读报告 / Open the Locales tab with a report
./build-workbench/rmworkbench --locale-report --workspace /path/to/mod
```

## 构建

依赖：CMake 3.20+、C++17 编译器（Linux: clang/GCC；Windows: MSVC 2022 或 MinGW-w64）、Ninja 或 Make。SDL3 3.4.18 由 CMake FetchContent 获取（SHA-256 固定）；本机已装 SDL3 时也可用系统版本：

```bash
# Linux，使用系统 SDL3（开发机）
cmake -S workbench -B build-workbench -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
cmake --build build-workbench -j 8

# 通用（Linux/Windows，FetchContent 静态 SDL3；CI 使用）
cmake -S workbench -B build-workbench -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-workbench -j 8
```

ImGui 1.92.8（核心 + SDL3 + SDLRenderer3 后端 + `imgui_stdlib`）与 nlohmann/json 3.11.3 头文件已 vendor 在 `third_party/`（许可证见各自目录）。

## 运行

```bash
# 无窗口自检（CI；需要 Relink 检出）
./build-workbench/rmworkbench --self-test \
  --relink /path/to/MHGUXX-Relink \
  --workspace /path/to/MHGUXX-Relink/sdk/runtime-mod/examples

# 桌面窗口
./build-workbench/rmworkbench \
  --relink /path/to/MHGUXX-Relink \
  --workspace /path/to/runtime_mods
```

- `--relink` 也可用 `MHGUXX_RELINK`，`--workspace` 默认当前目录；`--rmtool-root` 默认编译期源码目录，也可用 `RMTOOL_HOME`；`--python` 默认 `python3`（Linux）/`python`（Windows），也可用 `RMTOOL_PYTHON`。
- 截图/回归：`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software ./rmworkbench --screenshot shot.bmp --frames 3 --relink ... --workspace ...`（Linux）。正常桌面运行默认使用 SDL3 自动选择的渲染器（Linux/Wayland 下可用 Vulkan 等）；本工作台是 2D UI，不依赖 Vulkan SDK。
- **不会写 `imgui.ini`**（`io.IniFilename = nullptr`）。本地化报告和预览只读，确认后才会修改语言文件。保存、生成、打包、安装、启动和自检等操作会按相应功能写入文件。工作台对 WASM 和 Native 仅做静态读取。

## 已知限制

- 尚未实现：API 一键插入代码片段（目前是文档检索/复制）、Ports 图形化表单（目前通用命令输入框 + check/render）、多行撤销/语法高亮（内置编辑器为基础文本编辑）；M3 构建器目前覆盖 item/armor/weapon（不含风格/控制器/任务/地图/怪物/护石/预设）。
- Relink 启动不做存档/配置修改；若游戏或 exe 缺失只报错不自动下载；日志只在 `.work/workbench-logs/` 下生成。
- 中文 UI 依赖系统 CJK 字体；无字体时自动回落英文（不会出现缺字方块）。
- Linux 端已本地构建 + `--self-test`（含 audit/pack）+ 离屏/真实显示 GUI 冒烟 + 中文 UI 截图；Windows 端通过 CI（FetchContent SDL3 + MinGW-w64）构建 + `--self-test` 验证，未在真实 Windows 桌面交互测试。
