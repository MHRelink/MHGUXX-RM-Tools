# M2 首版记录：RM Workbench（C++/ImGui + SDL3，Linux + Windows 跨平台）

## 实现

- `workbench/`：C++17 桌面工作台；Dear ImGui **1.92.8**（核心 + `imgui_impl_sdl3` + `imgui_impl_sdlrenderer3` + `imgui_stdlib`，MIT）vendor 到 `third_party/imgui/`；`nlohmann/json` **3.11.3** 单头 vendor 到 `third_party/nlohmann/`；SDL3 **3.4.18** 通过 CMake FetchContent（SHA-256 `9c75cf16…`）或 `-DRM_USE_SYSTEM_SDL3=ON` 使用系统 SDL3（3.4.22）。
- `workbench/src/rmtool_bridge.{h,cpp}`：`python -m rmtool ... --json` 桥接（`PYTHONPATH` 指向 `rmtool/` 源码、`PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`；`popen/_popen` 跨平台捕获输出；不写临时文件/`/tmp`）。
- `workbench/src/main.cpp`：SDL3 窗口 + SDL_Renderer（2D；非 Vulkan 依赖）+ ImGui；首屏：
  - Workspace 扫描（单 mod / `runtime_mods` / `examples`；深度≤3；跳过 `.git/target/build/__pycache__/node_modules`）；Mod 列表 `id [kind] - name`。
  - **Manifest** 标签页：编辑并保存 `mod.ini`（显式 Save 才写文件）。
  - **Check** 标签页：`check --json` 按目标展示 errors/warnings + 原始输出。
  - **Inspect** 标签页：`inspect --json` 展示 Lua/WASM/Native/AOT 检查。
  - **API Catalog** 标签页：搜索 + 分节过滤 hooks/events/exports/wasm_imports/lua_api/manifest/content_fields；Ctrl+点击复制。
  - 日志面板、Reload、Catalog 刷新；`--self-test`（无窗口自检）；`--screenshot PATH`（`SDL_RenderReadPixels`+`SDL_SaveBMP`，默认渲染 3 帧后保存）；`--frames N`；`io.IniFilename=nullptr`（不写 `imgui.ini`）。
- CI：`.github/workflows/workbench.yml`（ubuntu-latest + windows-latest：CMake FetchContent 构建 SDL3 + Workbench；clone 公开 `MHGUXX-Relink`；运行 `--self-test`）。

## 验证（本地 Linux）

- 构建路径 A（系统 SDL3 3.4.22）：`cmake -DRM_USE_SYSTEM_SDL3=ON` → `rmworkbench` 1.3 MB；成功。
- 构建路径 B（FetchContent 静态 SDL3 3.4.18）：CMake configure 16.3s，385 targets 构建成功；`rmworkbench` 5.8 MB；成功。
- `--self-test --relink <Relink 1.0-preview-8-g3fe0704b> --workspace <Relink>/sdk/runtime-mod/examples`：
  `workbench self-test OK: mods=19 selected=hello-f1 hooks=21 events=23 exports=59 wasm_imports=181 lua_api=182 manifest=20 content_fields=15`（rc=0）。
- GUI 冒烟：
  - 离屏软件渲染：`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software ... --frames 5` → rc=0。
  - 真实显示（Wayland 会话）：`--frames 30` → rc=0。
  - 截图：`--screenshot .work/workbench-final.bmp --frames 3` → 1360×860；转 PNG 存 `docs/evidence/2026-12-29-m2-workbench.png`（Manifest/Check/Inspect/API Catalog 四个标签可见，19 个 mod 列出，hello-f1 等）。
- 未执行 mod 代码；只读 `mod.ini`/WASM/Native；未写 `/tmp`；`.work/` 临时构建目录已清理（gitignored）。

## 未验证 / 后续

- **Windows 端**：通过临时个人镜像跑 `workbench.yml`（见下节）；Linux 端已本地实测；未在真实 Windows 桌面交互测试。
- 未实现：Audit/Pack 按钮、原生文件对话框、外部/内置代码编辑器、启动 Relink + 日志采集、API 详情/插入片段、Monster-Ports 面板、中文 UI（当前英文；`--cjk-font` 可加载 CJK 字体）、键盘快捷键等。

## 跨平台 CI（M2 提交 `6ae3a19`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`（org `MHRelink` Actions 仍禁用）：
  - `RM Workbench build`（`.github/workflows/workbench.yml`）run **`52520252287`**：**ubuntu-latest + windows-latest 均 success**（CMake FetchContent 静态 SDL3 3.4.18 + ImGui/nlohmann → 构建 `rmworkbench` → clone 公开 `MHGUXX-Relink` → `--self-test`：mods=19/hello-f1/catalog 计数/check+inspect OK）；Windows 端编译使用 runner 的 MinGW-w64 g++，Linux 端使用 clang/g++（X11 依赖通过 apt 安装）。
  - `RM tools tests` run `52519035222`：6/6 jobs success（ubuntu/windows × Python 3.10/3.12/3.13，31 tests）。
  - 临时镜像已删除。
- 首次 CI 暴露并修复：① vendor 的 nlohmann 头需 `-I third_party`（不是 `-I third_party/nlohmann`；本机因系统装有 nlohmann 未暴露）；② Linux FetchContent SDL3 需 X11/Wayland 开发库（workflow 安装 `libx11-dev … libxtst-dev libxrender-dev libxinerama-dev` 等）。
- 本地（Linux）`rmworkbench --self-test`、离屏/真实显示 GUI、截图均通过；未在真实 Windows 桌面交互测试（仅 CI 构建+无窗口自测）。

## M2 后续：Audit / Pack / 中文 UI（2026-12-29 晚）

- **Audit 标签页**：`rmtool audit --json`（真实输出为 JSON 数组：`dir/id/version/kind/api/game/risk/errors/warnings/hits/files`）；按目标显示 risk（high/medium/low 着色）、errors/warnings、`hits` 的 `severity/category → file:line`、文件列表；只读不阻止加载。
- **Pack 标签页**：输出路径默认 `rmtool-out/<id>.rmod`（可编辑；`rmtool-out/` 已 gitignore）；`Pack` 调 `rmtool --relink … pack pack MOD -o OUT`，随后 `Verify` 调 `pack verify OUT`；显示输出/退出码；未签名归档。仅点击 Pack 才写文件。
- **中文 UI / CJK 字体**：自动探测系统 CJK 字体（本机 `/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc`；Windows 微软雅黑/黑体/宋体/等线；macOS PingFang/STHeiti）；成功加载则启用中文文案（`tr()`），失败回落英文；`--cjk-font PATH` 指定字体，`--no-cjk-font` 强制英文。日志显示 `[ui] CJK font: …`。
- **`--self-test` 扩展**：catalog + inspect + check + **audit** + **pack/verify**（pack 写入当前目录 `.work/workbench-selftest/<id>.rmod`，校验后删除文件/目录；不写 `/tmp`）。
- 本地验证（Linux，`--relink <Relink>`、`--workspace <Relink>/sdk/runtime-mod/examples`）：
  - `--self-test`：`workbench self-test OK: mods=19 selected=hello-f1 hooks=21 events=23 exports=59 wasm_imports=181 lua_api=182 manifest=20 content_fields=15 audit=medium pack=ok`（rc=0）。
  - 中文 UI 截图：`.work/workbench-zh.png` → `docs/evidence/2026-12-29-m2-workbench-zh.png`（1360×860；标签：清单/检查/审计/体检/打包/API 目录；日志 `[ui] CJK font: /usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc`）。
  - 未实现：文件对话框/外部编辑器/Relink 启动+日志/API 详情插入/Ports 面板/Pack 签名密钥。

## 跨平台 CI（M2 后续提交 `32588fb`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`：`RM Workbench build` run **`52522386553`**：**ubuntu-latest + windows-latest 均 success**（构建后运行扩展的 `--self-test`，含 audit + pack/verify；Windows 上 pack/verify 经 MinGW 构建的 Workbench + `python -m rmtool` 通过）；`RM tools tests` run **`52522386341`**：6/6 jobs success（31 tests）。临时仓库已删除。
- 本地 Linux 已再次验证 `--self-test` 与中文 UI 截图；`.work/` 清理；`/tmp` 无我方文件。

## M2 后续 2：API 详情/文档检索、Ports 面板、原生目录选择（2026-12-29 晚）

- **API Catalog 详情**：选中条目后显示原文；`Copy`/Ctrl+点击复制；`Search docs` 调 `rmtool api --json --limit 12 <query>` 在 Relink 文档/SDK/示例中检索并显示 `file:line text`；`Clear` 清除。
- **Ports 标签页**：`--ports`/路径输入框 + `...` 目录选择；`Load ports` 调 `rmtool ports list --json`，以 8 列表格只读展示 registry 模块（module/state/maintainer/species/quest/era/map/rem）；不执行构建。
- **原生目录选择**：Relink / Workspace / Ports 路径旁的 `...` 按钮调用 SDL3 `SDL_ShowOpenFolderDialog`；回调异步更新路径；取消/不可用只记日志，不影响已有路径。
- **`--self-test` 扩展**：新增 `rmtool api --json` 检索校验（`api_matches=12`）；传 `--ports` 时另校验 `ports list --json`（`ports=6`）。
- 本地验证（Linux）：
  - `--self-test`（无 ports）：`… audit=medium pack=ok api_matches=12`；
  - `--self-test --ports <Monster-Ports>`：`… api_matches=12 ports=6`；
  - 新中文截图 `docs/evidence/2026-12-29-m2-workbench-zh.png`（7 个标签：清单/检查/审计/体检/打包/API 目录/移植工具）。
- 未实现：外部编辑器/代码编辑器、Relink 启动+日志采集、API 插入代码片段、Ports 构建按钮、Pack 签名密钥、快捷键/主题细节。

## 跨平台 CI（M2 后续 2 提交 `2233970`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`：`RM Workbench build` run **`52527229274`**：**ubuntu-latest + windows-latest 均 success**（构建 + `--self-test`，含 api 检索 `api_matches=12`）；`RM tools tests` run **`52527229096`**：6/6 jobs success（31 tests）。临时仓库已删除。
- 本地 Linux：`--self-test`（api_matches=12；带 `--ports` 时 ports=6）、离屏中文 UI 截图通过；`.work/` 清理；`/tmp` 无我方文件。

## M2 后续 3：Run 页（Install / Launch Relink / 日志 / 打开目录）（2026-12-29 晚）

- **Run 标签页**：
  - `Relink executable` + `Game root`：默认探测 `<relink>/build/mhguxx-relink[.exe]` 与其目录（本机 Relink 有 `build/mhguxx-relink`）；`--relink-exe`/`--game-dir` 可覆盖；exe 用原生文件选择，game root 用原生目录选择。
  - `Install selected mod -> runtime_mods`：复制到 `<game>/runtime_mods/<id>`；目标已存在需勾选 `Overwrite installed mod`；不改存档、不写 `enabled.txt`；日志提示重启 Relink 生效。
  - `Launch Relink`：`rmwb::launch_detached`（POSIX double-fork+setsid+execv；Windows `CreateProcessW` + `DETACHED_PROCESS` + `CREATE_NEW_PROCESS_GROUP`），cwd=game root，stdout/stderr 重定向到 `.work/workbench-logs/relink-YYYYMMDD-HHMMSS.log`；`Refresh log` 读尾部 16KB；`Open log file` / `Open game folder` / `Open mod folder` 用 `SDL_OpenURL(file://…)`。
  - 可执行文件解析：含路径按 cwd 解析；裸命令名搜索 `PATH`（Windows 自动补 `.exe`）。
- **`--self-test` 扩展**：在 `.work/workbench-selftest/` 下创建假 game root → `install_mod` 校验 `<fake>/runtime_mods/<id>/mod.ini` → 清理；用当前 Python `-c "print('workbench-launch-ok')"` 验证 detached 启动+日志重定向（轮询日志直到出现标记，最多 2s）→ 清理；输出增加 `install=ok launch=ok`。
- 本地验证（Linux）：
  - `--self-test`：`… pack=ok install=ok launch=ok api_matches=12`（rc=0）；
  - `--self-test --ports <Monster-Ports>`：`… install=ok launch=ok api_matches=12 ports=6`；
  - 构建成功；未在真实 Relink 上点击 Launch/Install（本地 Relink `build/mhguxx-relink` 存在，但启动游戏需要游戏数据/桌面会话；仅验证了 detached 启动/日志/安装复制逻辑）。
- 未实现：外部编辑器/代码编辑器、API 插入代码片段、Ports 构建按钮（仅只读列表/加载）、Pack 签名密钥管理、实时日志 tail/错误高亮、快捷键/主题细节。

## 跨平台 CI（M2 后续 3 提交 `025cb66`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`：`RM Workbench build` run **`52530071611`**：**ubuntu-latest + windows-latest 均 success**（构建 + `--self-test`，含假游戏根 install 与 Python detached launch/日志捕获 `install=ok launch=ok`）；`RM tools tests` run **`52530071513`**：6/6 jobs success（31 tests）。临时仓库已删除。
- 本地 Linux：`--self-test`（`install=ok launch=ok api_matches=12`；带 `--ports` 时 `ports=6`）通过；`.work/` 清理；`/tmp` 无我方文件。

## M2 后续 4：源码 Files 页/外部编辑器、Pack 签名与 Keygen、Ports check/render（2026-12-29 晚）

- **源码（Files）标签页**：扫描 mod 目录 `.lua/.ini/.json/.md/.c/.h/.rs/.toml/.txt/.jsonc/.xml`（深度≤2；跳过 `.git/target/build/__pycache__/node_modules/data`）；只读预览（≤96KB；二进制提示）；`Open selected in editor`：有 `--editor`/`RM_WORKBENCH_EDITOR` 时 detached 启动编辑器（日志写 `.work/workbench-logs/editor-*.log`），否则 `SDL_OpenURL(file://…)` 用系统默认程序；`Refresh files`/`Open folder`。
- **Pack 签名**：`pack_key`/`pack_pub` 输入 + 文件选择；Pack 追加 `--ed25519-key`、Verify 追加 `--ed25519-pub`；`Keygen (ed25519)` 调 `rmtool pack keygen --out DIR`（默认 `keys`）并自动填入 `ed25519.key`/`ed25519.pub`，提示备份私钥；输出显示 `signed=ed25519`/`signature: ed25519 signature: ok`。
- **Ports 操作**：`Check registry`（`ports check [--mods DIR]`）与 `Render hunts.tsv`（`ports render --out FILE`，默认 `rmtool-out/hunts.tsv`，自动建父目录）；输出显示在 Ports 页。
- **`--self-test` 扩展**：keygen → signed pack → verify（校验输出含 `signed=ed25519`，`pack=signed`）；带 `--ports` 时 ports list → check（`ports_check=ok`）→ render（写 `.work/workbench-selftest/hunts.tsv` 并删除，`ports_render=ok`）。
- 本地验证（Linux）：
  - 无 ports：`… audit=medium pack=signed install=ok launch=ok api_matches=12`；
  - 带 ports：`… pack=signed install=ok launch=ok api_matches=12 ports=6 ports_check=ok ports_render=ok`；
  - 中文 UI 截图更新为 9 标签（清单/检查/审计/体检/源码/打包/API 目录/移植工具/运行）：`docs/evidence/2026-12-29-m2-workbench-zh.png`。
- 未实现：内置代码编辑器（只读预览+外部编辑器）、API 一键插入片段、Ports 构建/菜单/换图按钮（仍 CLI）、实时日志 tail/错误高亮、快捷键/主题细节。

## 跨平台 CI（M2 后续 4 提交 `8c36c8f`）

- 首次 CI 暴露：`rmod_pack keygen`/ed25519 签名依赖 Python `cryptography`（本机已装，CI runner 未装 → keygen failed）；已在 `workbench.yml` 增加 `python -m pip install cryptography`，并在 Workbench 日志中对缺失情况追加 `[hint] ... pip install cryptography`。
- 临时个人镜像 `MEKCCK/rm-tools-ci`：`RM Workbench build` run **`52537554686`**：**ubuntu-latest + windows-latest 均 success**（构建 + `--self-test`：keygen + signed pack/verify `pack=signed`、install、detached launch、api）；`RM tools tests` run **`52537554808`**：6/6 jobs success（31 tests）。临时仓库已删除。
- 本地 Linux：`--self-test`（`pack=signed install=ok launch=ok api_matches=12`；带 `--ports` 时 `ports=6 ports_check=ok ports_render=ok`）通过；中文 UI 9 标签截图已更新；`.work/` 清理；`/tmp` 无我方文件。

## M2 后续 5：Ports 自定义命令、Run 日志自动刷新/高亮、快捷键（2026-12-29 晚）

- **Ports 自定义命令**：`ports_command` 输入框 + `Run command`；`split_command_line` 支持单/双引号与反斜杠转义；首 token 白名单 `info/list/check/render/reserve/build/menu/map-port/run`；参数原样透传（相对路径相对 Monster-Ports 根）；输出显示在 Ports 页/日志。支持 `build pink-rathian --root … --sdk … --cc … --ndk … --out …`、`menu …`、`map-port …`、`run <tool> …`。
- **Run 日志自动刷新 + 高亮**：`Auto refresh (0.75s)` 默认开，按 `ImGui::GetTime()` 轮询 `read_file_tail`；最多显示 400 行；错误（error/fatal/failed/bad-/crash/[rm]…load）红色、warning/hint 黄色。
- **快捷键**：`F5` 重载 Workspace + Catalog；`Ctrl+S` 保存 mod.ini；`Ctrl+Enter` Check；`Ctrl+Shift+Enter` Inspect；`Ctrl+Shift+A` Audit。
- **`--self-test` 扩展**：带 `--ports` 时额外运行自定义命令 `list`，校验输出包含 `anjanath`（`ports_cmd=ok`）。
- 本地验证（Linux）：
  - 无 ports：`… pack=signed install=ok launch=ok api_matches=12`；
  - 带 ports：`… pack=signed install=ok launch=ok api_matches=12 ports=6 ports_check=ok ports_render=ok ports_cmd=ok`；
  - 构建成功；未在真实桌面点击测试 Ports 构建命令（透传链路已由 `list` 自检及命令行验证覆盖）。
- 未实现：内置代码编辑器、API 一键插入片段、Ports 图形化表单（通用命令输入框已支持）、自绘内容批次编辑器、主题切换。

## 跨平台 CI（M2 后续 5 提交 `c81a22a`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`：`RM Workbench build` run **`52538781152`**：**ubuntu-latest + windows-latest 均 success**（构建 + `--self-test`：signed pack/install/launch/api）；`RM tools tests` run **`52538781294`**：6/6 jobs success（31 tests）。临时仓库已删除。
- 本地 Linux：`--self-test`（无 ports 与带 ports 含 `ports_cmd=ok`）通过；`.work/` 清理；`/tmp` 无我方文件。

## M2 后续 6：内置轻量编辑器、深/浅主题（2026-12-29 晚）

- **Files 内置编辑器**：`file_edit`（`std::string` + `ImGui::InputTextMultiline`）可编辑 ≤96KB 文本文件；`Save file` 显式写回、`Reload file` 重读、`[已修改]/[modified]` 标记；切换文件时未保存修改丢弃并写日志；二进制/超限仍只读预览；外部编辑器仍可用。
- **主题**：`--theme dark|light`、顶栏 `主题` 按钮、`Ctrl+T`；`apply_theme()` 应用深色/浅色配色（`StyleColorsLight` + 自定义强调色）；浅色截图 `docs/evidence/2026-12-29-m2-workbench-light.png`。
- **快捷键上下文**：`Ctrl+S` 在清单页保存 `mod.ini`，在源码页保存当前文件（`active_tab` 跟踪）；`Ctrl+T` 切主题；F5/Ctrl+Enter/Ctrl+Shift+Enter/Ctrl+Shift+A 保持。
- 本地验证（Linux）：
  - `--self-test`（带 ports）：`… pack=signed install=ok launch=ok api_matches=12 ports=6 ports_check=ok ports_render=ok ports_cmd=ok`（rc=0）；
  - 离屏截图：深色 `2026-12-29-m2-workbench-zh.png`、浅色 `2026-12-29-m2-workbench-light.png` 均正常；
  - 未在真实桌面交互测试内置编辑器保存/主题按钮（编译+离屏渲染+自检覆盖其余链路）。
- 未实现：API 一键插入片段、Ports 图形化表单、语法高亮/撤销、M3 内容/参数构建器。

## 跨平台 CI（M2 后续 6 提交 `38fabb8`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`：`RM Workbench build` run **`52540222112`**：**ubuntu-latest + windows-latest 均 success**（构建 + `--self-test`）；`RM tools tests` run **`52540222274`**：6/6 jobs success（31 tests）。临时仓库已删除。
- 本地 Linux：`--self-test` 通过；深/浅主题离屏截图通过；`.work/` 清理；`/tmp` 无我方文件。
