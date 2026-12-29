# RM Workbench（M2 首版）

`rmworkbench` 是 MHGUXX-Relink **Runtime Mods（RM API）** 作者的桌面工作台，C++17 + Dear ImGui 1.92.8 + SDL3（SDL_Renderer3；跨平台：Linux / Windows）。它不复制 SDK 规则，所有目录/检查/体检逻辑通过 `python -m rmtool ... --json` 调用本仓库的 Python CLI。

## 功能（M2 首版）

- **项目/Mod 列表**：扫描 Workspace 下的 `mod.ini`（单个 mod 目录、`runtime_mods/` 或 Relink `examples/` 均可），显示 `id [kind] - name`。
- **Manifest 标签页**：查看/编辑 `mod.ini`，`Save mod.ini` 写回文件（纯文本编辑；保存后建议重新 Check）。
- **Check 标签页**：运行 `rmtool check --json`，按目标显示 errors/warnings 与原始 `rmod_check` 输出。
- **Audit 标签页**：运行 `rmtool audit --json`，显示风险等级（high/medium/low）、errors/warnings、按严重度/类别分组的命中位置（`file:line`）与文件列表；只读、不阻止加载。
- **Inspect 标签页**：运行 `rmtool inspect --json`，显示 Lua 入口、WASM imports/exports（含未知导入）、Native 格式/符号检查、AOT 提示与错误/警告。
- **源码（Files）标签页**：列出 mod 目录内 `.lua/.ini/.json/.md/.c/.h/.rs/.toml/.txt` 等文件（深度≤2；跳过 target/build/data 等）；**内置轻量编辑器**：文本文件（≤96KB）可直接编辑（`InputTextMultiline`），`Save file` 显式保存、`Reload file` 重读、`[已修改]` 标记；二进制/超限只读预览。可选外部编辑器（`--editor` / `RM_WORKBENCH_EDITOR`，留空则系统默认程序打开）；`Refresh files` / `Open folder`。切换文件时未保存修改会丢弃并记日志。
- **构建（Builder）标签页（M3）**：选择 `item`/`armor`/`weapon`，填写 Mod ID、原生 ID、名称、描述、输出目录与内容键，以及按类型字段（item: icon/rarity/sell/max carry；armor: part/model/price/defense；weapon: kind/attack/kire/model/price/rarity）；点击 **Generate content mod** 调 `rmtool content new` 生成完整 Lua 内容模组（`mod.ini`、`main.lua`、`lib/`、`README.md`）并自动 `rmod_check`；显示输出，`Open output folder` 打开输出目录。
- **Pack 标签页**：设置输出 `.rmod` 路径（默认 `rmtool-out/<mod-id>.rmod`）；**Pack** 调 `rmtool pack pack ... -o ... [--ed25519-key KEY]`，**Verify** 调 `pack verify ... [--ed25519-pub PUB]`；可选 **Keygen (ed25519)**（`rmtool pack keygen --out DIR`，自动填入 `ed25519.key`/`ed25519.pub`，并提示备份私钥）；显示输出/退出码。未设私钥时为未签名归档；仅点击 Pack/Keygen 才写文件。**ed25519 keygen/签名依赖上游 `rmod_pack.py` 所需的 Python `cryptography` 包**（`python -m pip install cryptography`；缺失时日志给提示，未签名打包不受影响）。
- **API Catalog 标签页**：搜索/过滤 `rmtool catalog`（hooks/events/exports/wasm_imports/lua_api/manifest/content_fields）；选择条目后可 **Copy**（Ctrl+点击也可复制）或 **Search docs**（`rmtool api --json` 在 Relink 文档/SDK/示例中定位说明，显示 `file:line text`）。
- **Ports 标签页**：填写 `MHGUXX-Monster-Ports` 检出路径并 **Load ports**（`rmtool ports list --json`），以表格只读显示 registry 模块；支持 **Check registry**（`ports check [--mods DIR]`）、**Render hunts.tsv**（`ports render --out FILE`）以及 **自定义 ports 命令**（`Run command`，按 shell 风格引号拆分后原样透传：`build pink-rathian --root … --sdk … --cc … --ndk … --out …`、`menu …`、`map-port …`、`run <tool> …`；相对路径相对 Monster-Ports 根目录；首 token 仅允许 `info/list/check/render/reserve/build/menu/map-port/run`）。输出显示在页内。
- **Run 标签页（本地运行回路）**：
  - `Relink executable` / `Game root`（默认自动探测 `<relink>/build/mhguxx-relink[.exe]` 与其目录；可用 `--relink-exe`/`--game-dir` 覆盖，`...` 选文件/目录）。
  - **Install selected mod → runtime_mods**：把当前 mod 目录复制到 `<game>/runtime_mods/<id>`（已存在需勾选 `Overwrite installed mod`；不自动改存档/不写 `enabled.txt`）；重启 Relink 生效。
  - **Launch Relink**：detached 启动 exe（cwd=game root），stdout/stderr 重定向到 `.work/workbench-logs/relink-YYYYMMDD-HHMMSS.log`（不写 `/tmp`）；**Refresh log** 读尾部（最多 16KB）显示在 Run 页；**Auto refresh (0.75s)** 自动轮询（默认开）并高亮错误（红）/警告/hint（黄）行（最多 400 行）；**Open log file** / **Open game folder** 用系统默认程序打开。
  - Manifest/Ports/Run 页提供 **Open folder / Open mod folder**（`SDL_OpenURL file://…`，系统文件管理器/默认程序）。
- **文件夹选择**：Relink / Workspace / Ports / Game root 路径旁 `...` 调 SDL3 原生目录选择；Relink exe 用原生文件选择（取消/不可用不影响已有路径）。
- **中文 UI**：自动探测系统 CJK 字体（Linux Noto CJK/WQY；Windows 微软雅黑/黑体/宋体/等线；macOS PingFang/STHeiti）并切换中文界面；无 CJK 字体时回落英文UI。可用 `--cjk-font PATH` 指定字体，`--no-cjk-font` 强制英文/默认字体。
- **主题**：默认深色；`--theme dark|light` 或顶栏 `主题` 按钮 / `Ctrl+T` 切换深/浅色（浅色截图见 `docs/evidence/2026-12-29-m2-workbench-light.png`）。
- **日志条**：显示命令结果/错误；`Reload` 重新扫描 Workspace 并刷新 catalog。
- **键盘快捷键**：`F5` 重载 Workspace + Catalog；`Ctrl+S` 保存（清单页保存 `mod.ini`，源码页保存当前文件）；`Ctrl+T` 切换深/浅主题；`Ctrl+Enter` Check；`Ctrl+Shift+Enter` Inspect；`Ctrl+Shift+A` Audit（需选中 mod；输入框聚焦时也能触发）。
- **`--self-test`**：无窗口自检（catalog + inspect + check + audit + api 检索 + keygen + **signed pack/verify**（需要 `cryptography`）+ install 到假游戏根 + detached launch/日志捕获 + **Builder 生成 item 模组**（`builder=ok`）；传 `--ports` 时另测 ports list + check + render hunts.tsv + 自定义 ports 命令 `list`；临时文件全部在 `.work/workbench-selftest/` 后清理，不写 `/tmp`），供 CI/无桌面环境使用。
- **`--screenshot PATH`**：保存首个可用帧 BMP（隐含 `--frames 3`；用于文档/回归截图；不写 `/tmp`）。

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
- **不会写 `imgui.ini`**（`io.IniFilename = nullptr`），不写 `/tmp`；仅在你点击 Save / Pack / Install / Launch 时写对应文件（mod.ini / `.rmod` / game `runtime_mods` / `.work/workbench-logs`）；不执行 mod 代码（WASM/Native 仅静态读取）。

## 已知限制（M2 首版）

- 尚未实现：API 一键插入代码片段（目前是文档检索/复制）、Ports 图形化表单（目前通用命令输入框 + check/render）、多行撤销/语法高亮（内置编辑器为基础文本编辑）；M3 构建器目前覆盖 item/armor/weapon（不含风格/控制器/任务/地图/怪物/护石/预设）。
- Relink 启动不做存档/配置修改；若游戏或 exe 缺失只报错不自动下载；日志只在 `.work/workbench-logs/` 下生成。
- 中文 UI 依赖系统 CJK 字体；无字体时自动回落英文（不会出现缺字方块）。
- Linux 端已本地构建 + `--self-test`（含 audit/pack）+ 离屏/真实显示 GUI 冒烟 + 中文 UI 截图；Windows 端通过 CI（FetchContent SDL3 + MinGW-w64）构建 + `--self-test` 验证，未在真实 Windows 桌面交互测试。
