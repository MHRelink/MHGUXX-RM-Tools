# MHGUXX-RM-Tools

[![RM tools tests](https://github.com/MHRelink/MHGUXX-RM-Tools/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MHRelink/MHGUXX-RM-Tools/actions/workflows/tests.yml) [![RM Workbench build](https://github.com/MHRelink/MHGUXX-RM-Tools/actions/workflows/workbench.yml/badge.svg?branch=main)](https://github.com/MHRelink/MHGUXX-RM-Tools/actions/workflows/workbench.yml) [![License: MulanPSL-2.0](https://img.shields.io/badge/license-MulanPSL--2.0-blue)](LICENSE) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB) ![Linux | Windows](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-lightgrey)

**MHGUXX-Relink Runtime Mods（RM API）模组开发工具**：为 [MHGUXX-Relink](https://github.com/MHRelink/MHGUXX-Relink) 制作 Lua / WASM / Native 模组提供命令行工具 `rmtool` 和桌面工作台 **RM Workbench**。

> **English** — `MHGUXX-RM-Tools` is the public authoring toolchain for MHGUXX-Relink Runtime Mods (RM API): the `rmtool` Python CLI (scaffold, API catalog, check/audit, content builders, dependencies/load-plan, pack/sign/index/install/release, CI helpers, Forge coexistence scan, MCP/agent integration) and **RM Workbench**, a C++17/ImGui/SDL3 desktop workbench. RM-only: no Forge/NRO/MHguSDK authoring, no asset/model editors, no game data in this repository.

![RM Workbench](docs/evidence/2026-12-29-gallery.png)

## 仓库范围

- **只服务 RM API 模组**：`runtime_mods/<id>/`、`mod.ini`、Lua `rm.*`、WASM（`rmod_wasm.h`）和 Native（`RmHostApi` / `mod_native*.h`），包括内容注册、控制器、怪物、UI、事件和音频等。
- **不是 Forge 工具**：不开发或打包 Forge `.nro`/内容 NRO，不依赖 MHguSDK/Forge，不包含 `.nro` 检查或编辑器。可选的只读 `rmtool coexist` 只按文件名/目录名提示 RM 与旧 Forge 产物共存，不写文件、不执行任何内容。
- **不是资产/模型编辑器**：ARC、纹理、模型和音频的查看/编辑不属于本仓库核心。
- **不包含游戏数据**：不提供游戏文件、原始资产或第三方模组；开发与测试使用自备游戏副本、假数据和合成夹具。

## 功能

### `rmtool` 命令行

Python 3.9+ 标准库，Linux 与 Windows 通用；需要 `cryptography` 的功能（Ed25519 签名/验签）为可选依赖。

- **项目与检查**：`doctor`、`info`、`new`（Lua/Native/WASM/Rust 模板）、`templates`、`list`、`check`、`audit`、`inspect`、`pack`、`explain`。
- **API 检索**：`api` 与机器可读的 `catalog`（从 Relink 权威 SDK/文档提取 hooks、events、exports、WASM imports、Lua API、manifest 字段与内容字段）。
- **内容构建**：`content new` / `content batch` 生成 Lua 内容模组（物品、防具、武器、风格、任务、地图、怪物、随从/护石预设、自定义村庄等），并在生成后运行 `rmod_check`。
- **依赖与本地化**：`deps` / `load-plan` 解析六段依赖、`provides` 别名、advisory 和加载顺序（支持 `--json` / `--dot` / 依赖图）；`locale report/fill` 检查并补齐 `locales/*.ini`；`preset` 提供代码预设与模板画廊。
- **打包、发布与分发**：`pack keygen`、签名/验签、`release`（审核清单、`.rmod`、确定性 `.zip` 归档、`SHA256SUMS`、索引与签名）、`index` / `index-verify`、`install`（安全安装到 `runtime_mods`）和 `ci init`（生成作者 GitHub Actions 工作流）。
- **移植工具统一入口**：`ports` 只读发现并调用 [MHGUXX-Monster-Ports](https://github.com/MHRelink/MHGUXX-Monster-Ports) 的现成移植/登记/渲染脚本，不复制其代码。
- **运行日志**：用 `log-review mixed.log --baseline solo.log` 或只读 MCP 工具 `log_review` 核对加载后的回调失败，见[混装验证流程](docs/AUTHORING.md)。
- **动作轨迹**：用 `motion-review` 或只读 MCP 工具 `motion_review` 对比动作位移峰值和提前切出次数，见[轨迹复核](docs/MOTION-REVIEW.md)。
- **只读 MCP 检查**可用 `compat` 查询指定模块的团队登记，用 `universal` 校验双端暂存目录和必需资源。服务端通过 `MHGUXX_COMPAT` 指定可信仓库的绝对路径。[参数与示例](docs/AGENT-INTEGRATION.md#compat)
- **共存检查**：`coexist` 只读扫描 RM 模组与旧 Forge 产物，给出混装提示。
- **AI Agent 接入**：`rmtool mcp`（MCP stdio 服务器，默认只读，写入需显式 `--allow-write`）、`agent manifest/config/call`，支持 Codex（`rmtool agent config --format codex` 输出 TOML）、Claude、Cursor 等客户端；详见 [docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md)。

### RM Workbench

C++17 + Dear ImGui + SDL3 桌面工作台（Linux / Windows，CMake 构建），通过 `rmtool ... --json` 复用 CLI 规则：

- 16 个标签页：清单、检查、加载计划（表格/依赖图）、审计、体检、源码（编辑/查找替换/撤销重做/工作区搜索）、本地化、构建、打包、API 目录、移植工具、运行、诊断（含工作区总览）、发布（归档/索引/签名/校验）、共存与 AI 接入。
- 只读检查与写入操作分开：发布/归档等写操作仅在明确点击时运行，并可取消。
- 用法与截图见 [workbench/README.md](workbench/README.md)。

## 快速开始

要求：Python 3.9+，以及一个 `MHGUXX-Relink` 源码检出；使用 `ports` 工具时还需要一个 `MHGUXX-Monster-Ports` 检出。

```bash
# 检查环境（也可以通过 --relink/--ports 或 MHGUXX_RELINK/MHGUXX_MONSTER_PORTS 指定路径）
python3 -m rmtool doctor --relink ../MHGUXX-Relink

# 新建模组并校验
python3 -m rmtool new demo-settings --template lua-f1 --dest rmtool-out --relink ../MHGUXX-Relink
python3 -m rmtool check rmtool-out/demo-settings --relink ../MHGUXX-Relink --json
python3 -m rmtool inspect rmtool-out/demo-settings --relink ../MHGUXX-Relink
python3 -m rmtool audit rmtool-out/demo-settings --relink ../MHGUXX-Relink

# 从 JSON 清单批量生成内容模组，查看依赖与加载顺序
python3 -m rmtool content batch examples/workshop-kit.json --out rmtool-out --relink ../MHGUXX-Relink
python3 -m rmtool load-plan rmtool-out --json

# 只读发布评审与归档（默认不写文件；去掉 --report-only 才生成发布产物）
python3 -m rmtool release rmtool-out/demo-settings --relink ../MHGUXX-Relink --report-only --json

# 检索 API
python3 -m rmtool api rm.hook --limit 10 --relink ../MHGUXX-Relink
python3 -m rmtool catalog --json --relink ../MHGUXX-Relink
```

`pack` 与 `ports <action>` 后的参数会原样传给上游脚本，因此 `--relink` / `--ports` 放在子命令前（或使用环境变量）。完整命令、字段、退出码与限制见 [docs/AUTHORING.md](docs/AUTHORING.md) 和各子命令 `--help`。

安装为命令（可选）：

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
rmtool doctor --relink ../MHGUXX-Relink
```

### 构建并运行 RM Workbench

```bash
cmake -S workbench -B build-workbench -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-workbench -j 8
./build-workbench/rmworkbench --relink ../MHGUXX-Relink --workspace ../MHGUXX-Relink/sdk/runtime-mod/examples
```

Windows 上可用 MSYS2/Visual Studio 的 CMake 生成器；依赖与参数见 [workbench/README.md](workbench/README.md)。

## 与其他仓库的关系

| 仓库 | 关系 |
| --- | --- |
| [MHGUXX-Relink](https://github.com/MHRelink/MHGUXX-Relink) | 权威来源：Runtime Mods 运行时、SDK（`sdk/runtime-mod/`）与在线文档。`rmtool` 只定位并调用其中的 SDK 工具/文档，不改写、不复制规则。 |
| [MHGUXX-Monster-Ports](https://github.com/MHRelink/MHGUXX-Monster-Ports) | 现成怪物移植构建器与登记/目录工具继续在该仓库维护，`rmtool ports` 作为统一入口按需调用。 |
| Forge / MHguSDK | 无关；不要求、不调用、不打包（仅 `coexist` 提供只读混装提示）。 |

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/TUTORIAL.md](docs/TUTORIAL.md) | 从零到发布的逐步教程（中文 + English summaries） |
| [docs/AUTHORING.md](docs/AUTHORING.md) | 创作指南：字段、命令、退出码、发布/签名/CI、限制 |
| [workbench/README.md](workbench/README.md) | RM Workbench 启动参数、页面说明与截图 |
| [docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md) | MCP 服务器与外部 AI Agent 接入（工具清单、安全模型） |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 工具架构、边界与数据来源 |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 里程碑与后续计划 |
| [CHANGELOG.md](CHANGELOG.md) | 版本与变更记录 |
| [examples/](examples/) | 批量构建清单与示例配置 |

## 仓库结构

```
rmtool/            rmtool CLI 包（Python 标准库；catalog/content/deps/load_plan/pack/release/index/install/ci/ports/coexist/presets/locale/explain/agent/mcp 等）
workbench/         RM Workbench 桌面工作台（C++17 + Dear ImGui + SDL3）
docs/              创作指南、教程、架构、Agent 接入、路线图与验证记录
examples/          示例清单与配置（workshop-kit*.json、agent/mcp_client.py 等）
tests/             单元测试（假数据/合成夹具；需要真实 SDK 的用例可选运行）
third_party/       vendored ImGui 与 nlohmann/json
AGENT.md           外部 Agent 快速上手
pyproject.toml     可选 pip install -e .（提供 rmtool 命令）
Makefile           Linux/macOS/MSYS2 便利入口（test / doctor / api / ports-info / clean）
```

## 开发与测试

```bash
python3 -m unittest discover -s tests -v    # 或 make test（Linux/macOS/MSYS2）
```

CI 在 Linux 与 Windows 上运行 CLI 测试（`.github/workflows/tests.yml`）并构建/自检 Workbench（`.github/workflows/workbench.yml`）。提交前请读 [CONTRIBUTING.md](CONTRIBUTING.md)；安全相关问题请按 [SECURITY.md](SECURITY.md) 报告。

## 许可

代码以 [Mulan PSL v2](LICENSE) 发布；第三方组件许可见 `third_party/` 与各文件头。

### HUD PNG / 界面贴图检查

`python -m rmtool universal STAGE --resource runtime_mods/example/assets/window.png --json`

显式指定模组里的 PNG 时，检查文件大小（最多 8 MiB）、尺寸、块结构和 CRC。模组相对路径最多 240 个 UTF-8 字节，不能包含 `..`、冒号或反斜杠。报告中的 `textures[].module_path` 可直接传给 `ui_texture_file`，本例为 `assets/window.png`。检查不解码像素，仍需在游戏内确认显示效果。

Required module PNGs get size (up to 8 MiB), dimension, chunk and CRC checks. Module-relative paths are limited to 240 UTF-8 bytes and cannot contain `..`, colons or backslashes. Pass the reported module-relative path to `ui_texture_file`. This structural check does not decode pixels or cover the raw pixel API. Verify rendering in game.
