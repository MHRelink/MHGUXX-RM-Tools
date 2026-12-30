# 仓库转公开与公开前打磨（2026-12-31）

> 仓库：`MHRelink/MHGUXX-RM-Tools`；公开前主分支 `38a8acb`；打磨提交 `aa740c5`；公开时间 2026-12-31 01:25（Asia/Shanghai）。

## 1. 公开前审计

| 项 | 结果 |
|---|---|
| 密钥/令牌/私钥 | 当前树 `git grep` 无 `ghp_`/`github_pat_`/AWS key/真实 `BEGIN PRIVATE KEY`（仅测试中合成占位字符串与 `tests/test_ci.py` 的“不得包含私钥”断言）；无 `ed25519.key`/`*.b64`/`*.pem` 文件入库；`keys/`、`*.rmod`、`runtime_mods/`、`.work/`、`build/`、`dist/`、`*.egg-info` 在 `.gitignore` |
| 个人/临时信息 | 非证据文档中的临时仓库名 `MEKCCK/rm-ci-*`、`MEKCCK/rm-sign-*` 替换为 `OWNER/...`（README/ROADMAP/TUTORIAL/AUTHORING 共 11 处）；`LICENSE` 版权 `MEKCCK` 保留；`docs/evidence/` 保留历史临时镜像/仓库名与截图/日志里的 `/home/elite/...` 工作区路径（均为已删除/本地临时对象，不含密钥/凭据）|
| 游戏数据/第三方 | 无游戏 dump/存档/原始资产；`third_party/` 仅 ImGui 1.92.8 / nlohmann json 3.11.3（MIT）；`LICENSE` Mulan PSL v2；`examples/` 为自包含合成夹具 |
| 私有仓库措辞 | `CONTRIBUTING.md` 由“私有仓库/组织成员”改写为公开贡献约定；README“私有仓库”改为“公开仓库（2026-12-31 起）”；ROADMAP 同步 |
| 构建/临时产物 | 仓库根 `build/`、`mhgu_rm_tools.egg-info/`、`.work/` 为本地忽略目录（公开前清理）；无未忽略的构建产物 |

## 2. 公开前打磨（`aa740c5`）

- **README**：新增 CI/许可/Python/平台徽章；新增英文 TL;DR（范围、CLI/Workbench、文档/贡献/安全/变更链接）；许可段补 CONTRIBUTING/SECURITY/CHANGELOG 与“不含游戏数据/第三方 Mod”声明；“私有仓库”改为公开仓库。
- **CONTRIBUTING.md**：公开贡献约定重写（范围、先复用不重复造、开发/测试 727、Workbench 约定、提交/PR、文档、安全/信任；移除“私有仓库/组织成员/受邀”措辞；更新测试计数）。
- **SECURITY.md**（新）：支持版本、私密漏洞报告方式（已开启 GitHub private vulnerability reporting）、禁止公开贴出的敏感内容、信任模型/不在此范围。
- **CHANGELOG.md**（新）：`0.1.0` 公开预览的功能总览、验证与已知限制。
- **`.github/ISSUE_TEMPLATE/bug_report.yml`、`feature_request.yml`、`.github/pull_request_template.md`**（新）：公开issue/PR 模板（组件/版本/Relink commit/脱敏/检查项/727 tests/无密钥数据）。
- **pyproject.toml**：补 `authors`/`keywords`/`classifiers`/`[project.urls]`（Homepage=Relink、Repository/Issues/Changelog）；TOML 解析与版本 `0.1.0` 校验通过。
- **ROADMAP**：新增「公开仓库（2026-12-31）」节；临时仓库名占位化。
- 本地检查：`python3 -m unittest discover -s tests` **727 tests OK（46 skipped）**；文档/示例相对链接 0 断链（README/CONTRIBUTING/SECURITY/CHANGELOG/docs/workbench/examples）；`rmtool --version`=0.1.0、`--help`、`doctor`（Relink OK）通过；`git diff --check` 干净。

## 3. 仓库 Actions（org 仓库已启用）

- 打磨提交 `aa740c5`：`RM tools tests` run **`52800545360`** **success**（ubuntu/windows × Python 3.10/3.12/3.13，6/6）；`RM Workbench build` run **`52800545401`** **success**（ubuntu+windows，2/2）。
- 之前提交 `38a8acb`：`RM tools tests` `52789123426` success；`RM Workbench build` `52789123299` success；`42c05c5` 的 Windows 修复已由 `52788054489`/`52788054620` 验证（见 `2026-12-30-content-town.md`）。README 徽章指向这两个 workflow，公开后有效。

## 4. 转公开与元数据

- `gh repo edit MHRelink/MHGUXX-RM-Tools --visibility public --accept-visibility-change-consequences`：`visibility=PUBLIC`、`isPrivate=false`（`gh repo view` 核对）。
- 元数据：description 双语（RM API authoring tools；RM-only, no Forge/MHguSDK, no game data）；homepage=`https://github.com/MHRelink/MHGUXX-Relink`；topics：`mhgu`、`monster-hunter-generations-ultimate`、`runtime-mods`、`modding-tools`、`python`、`imgui`、`sdl3`、`mhgu-relink`、`authoring-tools`、`modding`、`monster-hunter`。
- Private vulnerability reporting：`enabled=true`（`PUT repos/MHRelink/MHGUXX-RM-Tools/private-vulnerability-reporting` 后查询确认）。
- 匿名访问：`curl -s -o /dev/null -w '%{http_code}' https://github.com/MHRelink/MHGUXX-RM-Tools` → **200**（未登录 HTML 页面）；API 匿名查询因共享出口 IP 限流（403 rate limit），不影响仓库公开性。

## 5. 公开后匿名 clone 复验

在 workspace 临时目录执行 `GIT_TERMINAL_PROMPT=0 git clone -q https://github.com/MHRelink/MHGUXX-RM-Tools.git .work/public-clone`（`aa740c5`，匿名 HTTPS）：

- `python3 -m unittest discover -s tests`（`RMTOOL_TEST_TMP` 指向临时目录）→ **Ran 727 tests ... OK (skipped=47)**（clone 环境多 skip 1 个与 `.work` 路径相关的设计性 skip，见 `test_ci.py`；CI 为 46 skipped）。
- `python3 -B -m rmtool --version` → `rmtool 0.1.0`；`--help`、`doctor --relink <Relink>`（`doctor: OK`，Monster-Ports 可选缺失 WARN）、`catalog --help` 正常。
- 文件确认：README/CONTRIBUTING/SECURITY/CHANGELOG/LICENSE/pyproject/Makefile/workbench/rmtool/tests/third_party/examples 与公开模板均在 clone 中；clone 已删除，无残留。

## 6. 残留说明

- `docs/evidence/` 保留历史记录（含个人镜像 `MEKCCK/rm-tools-ci`/`MEKCCK/rm-ci-*` 与 `/home/elite/...` 工作区路径；仓库 `LICENSE` 版权为 `MEKCCK`）；均非密钥/凭据，且对应临时仓库已删除。
- Git 历史保留公开前开发提交（无密钥/游戏数据；含本仓库早期私有阶段 commit messages）。
- 未创建 Git tag/GitHub Release（版本 `0.1.0` 仅在 pyproject/CHANGELOG/`rmtool --version`）；如需正式 Release 可后续创建。
- 公开后工作项仍见 `docs/ROADMAP.md`「仍待做」：Workbench `--with-index`/签名归档 UI、town native 旅行 UI/Workbench town 表单、模板 provider、原生 monster/独立 controller、真实游戏/平台验证等。
