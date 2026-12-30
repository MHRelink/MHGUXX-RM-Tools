# 安全策略 / Security Policy

## 支持的版本

| 版本 | 状态 |
| --- | --- |
| `0.1.x`（当前 `main` / 预览） | 接收安全报告与修复 |
| 更早/未发布分支 | 不保证 |

## 报告安全问题

- **请优先使用 GitHub 的私密漏洞报告**：仓库 **Security → Report a vulnerability**（Private vulnerability reporting）；或联系维护者 `@MEKCCK`（如无响应再开 issue 仅说明“已私下报告”）。
- **不要在公开 issue/PR 中**贴出：私钥、`ed25519.key`、`*.b64`、GitHub token、存档、游戏数据、未公开漏洞的可利用细节。
- 请尽量包含：受影响版本/提交、复现步骤、影响范围、最小化 PoC（脱敏）、是否与 `rmtool`/`rmworkbench`/`ci init` 生成工作流/`coexist`/签名验签相关。
- 我们会在确认后评估严重性、修复并在发布说明中致谢（如你愿意）。

## 范围与信任模型

- 本仓库是**作者侧离线工具**：`inspect`/`audit`/`check`/`catalog`/`api` 只读静态分析，不执行 mod 代码；`coexist` 只读扫描目录，不加载/执行/验证 Forge 产物；`rmtool` 自身不下载或执行第三方 mod。
- Workbench 仅在用户显式点击（保存/打包/安装/运行发布/归档/校验等）时调用 CLI 或写文件；内置预览只读；测试夹具写 `.work/`，不写 `/tmp`，不写 `imgui.ini`。
- `rmtool` CLI 核心零第三方依赖（标准库）；`cryptography` 仅用于 Ed25519 密钥/签名/验签相关命令；`ci secrets` 通过 `gh` 写入 GitHub 仓库 secret（base64 仅经 stdin），不会把密钥值写入日志/JSON/仓库。
- RM mod 本身在游戏宿主中拥有较高权限（存档、hooks、内容注册等）；本工具不承诺沙箱化 mod 或游戏宿主。**只运行你信任的模组**；真实存档请先备份（见 `docs/RUNTIME-MODS-API.md` 与 `docs/AUTHORING.md`）。
- 第三方依赖/许可：见 `third_party/`、`LICENSE` 与仓库内说明（ImGui 1.92.8、nlohmann/json 3.11.3，均 MIT；本仓库整体 Mulan PSL v2）。

## 不在此范围

- 游戏本体、`MHGUXX-Relink` 运行时/Forge/加载器本身的漏洞（请报告到对应仓库）。
- 第三方 Mod、Monster-Ports 构建工具或外部 SDK（Effekseer 等）自身的漏洞；请同时报告上游。
- 需要物理接触/已完全控制本机的攻击、或仅影响已明确标注“实验性”且默认关闭的可选功能（`EFFEKSEER=1`）的纯理论问题：仍欢迎报告，但按实际影响评估。
