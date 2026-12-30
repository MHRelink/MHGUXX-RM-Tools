# 贡献约定 / Contributing

本仓库 `MHRelink/MHGUXX-RM-Tools` 是 **MHGUXX-Relink Runtime Mods（RM API）** 的公开模组开发工具仓库，欢迎 issue、讨论与 pull request。参与即表示同意遵守本仓库 [LICENSE](LICENSE)（Mulan PSL v2）与下述约定。

## 范围 / Scope

- 只做 **RM API 模组开发工具**（`runtime_mods/`、Lua/WASM/Native、内容注册/控制器/UI/事件/打包/审核/工作台）。
- **不要引入 Forge/MHguSDK 依赖**、不要做 Forge NRO/插件打包；`forge-bridge` 等上游示例名不代表 Forge 集成。
- **不要加入游戏数据、存档、游戏原始资产**或第三方未授权代码；测试用假数据/合成数据。
- 外部 AI Agent 接入见 [AGENT.md](AGENT.md) 与 [docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md)：`rmtool mcp` 默认只读、`--allow-write` 才开写工具、路径限制在 `--root` 内；不要在 Agent 工具/文档中引入绕过 root/写门控或记录密钥的实现。
- 不改 `MHGUXX-Relink` / `MHGUXX-Monster-Ports` 上游行为；需要改上游能力时到对应仓库提 PR。

## 先复用，不重复造

- Relink SDK 已有 `rmod_new/list/check/audit/pack.py`：继续作为权威 CLI，`rmtool` 只做定位/参数透传/统一入口。
- Monster-Ports 已有垂直构建/登记工具（`registry.py`、`build_menu.py`、`build_port.py`、`map_port.py`、`quest.py`、`fourth_gen.py`、`pub_quests.py`、`arc_tool.py`、`texwrite.py`、`tower_icons.py`）：**继续留在该仓库**，通过 `rmtool ports ...` 调用；不要复制到本仓库或 fork 后各改各的。
- 新增通用能力前先确认两处上游是否已有；已有就包装/索引/补 UX，不重写规则。若确实需要抽取共享库，先在 issue/讨论中达成一致，再改 Monster-Ports 依赖方式。

## 开发

```bash
make test                  # Linux/macOS/MSYS2：假 Relink + 假 Monster-Ports 单元测试；TMPDIR=.work/tmp
python -m unittest discover -s tests -v   # 跨平台等价命令（Windows 直接用这个）
make doctor RELINK=../MHGUXX-Relink PORTS=../MHGUXX-Monster-Ports
python3 -m rmtool api rm.hook --relink ../MHGUXX-Relink
python3 -m rmtool --ports ../MHGUXX-Monster-Ports ports list
```

- Python 3.9+，**标准库优先**；新增第三方依赖需先讨论（CLI 核心保持零依赖；`cryptography` 仅签名/密钥相关可选命令需要；Monster-Ports 的 4G 重建依赖在其自身 requirements）。
- 输出/错误信息清晰、可脚本化；需要机器读取的命令提供 `--json`。
- 临时文件/日志放 `.work/`（已 gitignore）；不要往 `/tmp` 塞大文件/构建产物。
- 新增/修改行为必须附测试（`tests/`；当前 **832 tests**：默认 49 skipped，设置 `MHGUXX_RELINK` 时运行真实 SDK 可选测试（含 Agent/MCP 89 项，见 `tests/test_agent_mcp.py`））；测试不得依赖真实游戏 dump、真实上游仓库或网络。
- 显式 `--relink`/`--ports` 路径应严格校验；自动发现只作为便利回退。
- 代码风格：类型标注、`from __future__ import annotations`、无裸 `except`；用法/环境错误用退出码 2；透传上游退出码。

## Workbench（C++/ImGui）

```bash
cmake -S workbench -B build-workbench -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
cmake --build build-workbench -j 8
./build-workbench/rmworkbench --self-test --relink ../MHGUXX-Relink --workspace ../MHGUXX-Relink/sdk/runtime-mod/examples
```

- Workbench 只是 RM API 作者 UI；业务规则（catalog/check/inspect）仍由 `python -m rmtool ... --json` 提供，不在 C++ 重复实现。
- C++17；Linux + Windows（MSVC/MinGW-w64）；跨平台 API（`std::filesystem`、`popen`/`CreateProcessW`）；UI 文案用 `tr("English", "中文")`，中文仅在成功加载系统/指定 CJK 字体时启用，否则回落英文（不出现缺字方块）。
- 不写 `imgui.ini`、不执行 mod 代码。预览只读，写入必须来自显式操作。安装暂存于目标同盘，隔离测试写 `.work/`。
- 第三方依赖固定版本并 vendor 在 `third_party/`（ImGui 1.92.8、nlohmann/json 3.11.3，均 MIT）；新增依赖/升级需先讨论并更新许可证与 README。
- CI：`.github/workflows/tests.yml`（Linux + Windows Python 矩阵）、`.github/workflows/workbench.yml`（Linux + Windows 构建 + `--self-test*`）；改动后本地至少跑一次 `make test`、`--self-test` 与（有显示时）`--screenshot` 冒烟。

## 提交 / Pull request

- 提交信息用祈使句/短说明，例如：`rmtool: add ports passthrough`、`docs: add M1 API catalog plan`。
- 一个提交聚焦一件事；同时更新相关 README/ROADMAP/ARCHITECTURE/CHANGELOG。
- 合并前本地跑 `make test`；涉及上游工具/文档变更时注明验证所用 Relink / Monster-Ports 提交或版本。
- PR 请填写 `.github/pull_request_template.md` 的检查项；不要提交密钥、`ed25519.key`/`*.b64`、`config.ini`、存档或游戏数据。CI 会在 Linux + Windows 上运行测试与 Workbench 构建/自检。

## 文档

- 用户文档：`README.md`；计划：`docs/ROADMAP.md`；设计：`docs/ARCHITECTURE.md`；变更：`CHANGELOG.md`。
- 里程碑/验证记录放 `docs/evidence/`，注明使用的 Relink / Monster-Ports 版本、命令、结果与未验证项。

## 安全/信任

- 漏洞与敏感问题请按 [SECURITY.md](SECURITY.md) 私下报告，不要在公开 issue 中贴密钥、存档、日志中的敏感路径或未公开漏洞细节。
- RM mod 具有宿主 API 权限（可读写存档、钩子、内容注册等）；工具默认只做静态检查/打包，不执行不可信 WASM/Native 代码。
- 未来“运行/测试”功能必须由用户显式触发，并提示只使用可信模组；不要自动执行下载来的 mod。
