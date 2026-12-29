# RM Workbench（M2 首版）

`rmworkbench` 是 MHGUXX-Relink **Runtime Mods（RM API）** 作者的桌面工作台，C++17 + Dear ImGui 1.92.8 + SDL3（SDL_Renderer3；跨平台：Linux / Windows）。它不复制 SDK 规则，所有目录/检查/体检逻辑通过 `python -m rmtool ... --json` 调用本仓库的 Python CLI。

## 功能（M2 首版）

- **项目/Mod 列表**：扫描 Workspace 下的 `mod.ini`（单个 mod 目录、`runtime_mods/` 或 Relink `examples/` 均可），显示 `id [kind] - name`。
- **Manifest 标签页**：查看/编辑 `mod.ini`，`Save mod.ini` 写回文件（纯文本编辑；保存后建议重新 Check）。
- **Check 标签页**：运行 `rmtool check --json`，按目标显示 errors/warnings 与原始 `rmod_check` 输出。
- **Inspect 标签页**：运行 `rmtool inspect --json`，显示 Lua 入口、WASM imports/exports（含未知导入）、Native 格式/符号检查、AOT 提示与错误/警告。
- **API Catalog 标签页**：搜索/过滤 `rmtool catalog`（hooks/events/exports/wasm_imports/lua_api/manifest/content_fields）；Ctrl+点击条目可复制到剪贴板。
- **日志条**：显示命令结果/错误；`Reload` 重新扫描 Workspace 并刷新 catalog。
- **`--self-test`**：无窗口自检（catalog + inspect + check），供 CI/无桌面环境使用。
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
- **不会写 `imgui.ini`**（`io.IniFilename = nullptr`），不创建临时文件，不执行 mod 代码（WASM/Native 仅静态读取）。

## 已知限制（M2 首版）

- 界面文案为英文（可选 `--cjk-font PATH` 加载 CJK 字体；暂无中文 UI 文案）。
- 尚未实现：Audit/Pack 按钮、原生文件选择对话框、外部编辑器/内置代码编辑器、启动 Relink + 日志采集、API 详情/插入片段、ports 面板、自绘内容批次编辑器。
- Linux 端已本地构建 + `--self-test` + 离屏/真实显示 GUI 冒烟 + 截图；Windows 端通过 CI（FetchContent SDL3 + MSVC）构建 + `--self-test` 验证，未在真实 Windows 桌面交互测试。
