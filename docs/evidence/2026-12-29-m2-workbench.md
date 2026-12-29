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
