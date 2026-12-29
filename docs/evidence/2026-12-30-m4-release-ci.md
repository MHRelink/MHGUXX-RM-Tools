# M4 首版：release 发布流水线 / 作者 CI / Ports 体检 / Workbench 发布页（2026-12-30）

关联：PR #1 合并（`abe0b3b`，评审见 `2026-12-29-pr1-review.md`）、`MHGUXX-Relink` 上游同步（merge `1c104d17`：late join #622 + autokick，`make ci` 通过；见该仓库 `docs/STATUS.md` 的「上游同步 2026-12-29」）。

## 交付

| 工作流 | 文件 | 结果 |
|---|---|---|
| release + ci（release-dev） | `rmtool/release.py`, `rmtool/ci.py`, `rmtool/cli.py`, `tests/test_release.py`（24）, `tests/test_ci.py`（16）, `tests/test_rmtool.py`（+5） | `rmtool release`（report-only 或 pack+verify+release.json/RELEASE.md，Ed25519 签名/独立验签，拒绝覆盖，失败不建输出，确定性报告）；`rmtool ci init`（作者 GitHub Actions 工作流：ubuntu+windows、克隆公开 Relink、check/audit/pack/verify/upload、根目录 `.rm-ci/<id>` 暂存、`--dry-run/--force/--relink-ref/--mod-path`） |
| ports 强化（ports-dev） | `rmtool/ports.py`, `tests/test_ports_extra.py`（53） | `ports doctor`（checkout 必备文件/可选工具链/NDK/Relink header；exit 0/1/2）；`ports check --json`（包装 registry 输出+summary+退出码，无 `--json` 原样 passthrough）；`ports build --dry-run` 预检（module/recipe/`--out`/提供的 `--root/--sdk/--ndk`；不执行、不建输出） |
| PR 评审修复（pr-fixes） | `rmtool/{templates,explain,batch,content,locale}.py`, `tests/test_fixes.py`（26） | wasm-rust 目标位于源示例内守卫；explain 增加 `missing aot module`/`mod.ini: line N` hints；batch JSON 暂存路径→最终输出；content 拒绝元数据内联注释/控制字符、`.`/`-` 开头 mod id 默认 key 明确报错；locale POSIX 硬链接回退（O_EXCL 兜底） |
| Workbench（workbench-release） | `workbench/src/*`, `workbench/README.md` | 第 14 个 **发布** 标签（`release --report-only --json`；就绪/风险/Check/Audit hits/Inspect/Locale/Deps/人工清单/Copy summary；只读）；`--tab` 数字=视觉顺序（0..13）并保留别名；`--self-test-authoring` 单行汇总；Windows NUL stdin 修复（`launch_detached`/`capture_python`）；`--self-test` 增 `release=ok` |
| Lead 集成 | `rmtool/cli.py`（ports 接线 + `--ports` 子解析器通用支持）, `tests/test_rmtool.py`（+1 ports CLI 测试）, README/AUTHORING/ROADMAP/ARCHITECTURE/CONTRIBUTING/evidence | 4 项并行接线的集成与独立验收；文档/CI |

## 验证

- 全量 Python：`make test` → **327 tests OK**（`test_rmtool` 49 + `test_batch` 10 + `test_load_plan` 9 + `test_locale_fill` 9 + `test_release` 24 + `test_ci` 16 + `test_fixes` 26 + `test_ports_extra` 53 + `test_content_extra` 26 + `test_deps` 31 + `test_presets` 74）。
- 真实 Relink（`1.0-preview-8-g3fe0704b`）：
  - `release --report-only --json hello-f1` → rc 0；`ok=true`，risk medium（仅警告），deps order `["hello-f1"]`，`archive=null`，无写入。
  - 真实签名打包：`pack keygen` → `release --key … --pub … --out .work/rel-test/dist` → rc 0；`signed=true verified=true`，sha256 与独立计算一致；产物 `RELEASE.md`/`hello-f1-1.0.0.rmod`/`release.json`；重复运行拒绝覆盖（rc 2）。
  - `ci init .work/ci-demo --relink-ref master`：生成 `.github/workflows/rm-mod.yml`（PyYAML 可解析；jobs `rm-mod`；9 steps：checkout/setup-python/clone Relink/prepare mod/check/audit/pack/verify/upload）；`--dry-run` 不写；重复拒绝（rc 2）。
  - `ports doctor`（真实本地 Monster-Ports 副本）：ok、warnings []、exit 0；`ports check --json`：`summary {modules:6, active_hunts:6}`、rc 0；`ports build --dry-run pink-rathian --sdk <Relink>/runtime ...`：validation OK、输出 would-run、不创建 `--out`；无效模块/缺失 `--out`/坏目录 rc 2。
- Workbench 独立重建（`.work/build-lead2`，系统 SDL3 3.4.22）：
  - `--self-test-install`：`overlap=blocked overwrite=guarded backup=ok rollback=ok`。
  - `--self-test-authoring`：`mods=19 ready=19 templates=14 available=14 edges=2 problems=0`。
  - `--self-test-locale`：`languages=2 preview=6 write=false`。
  - 完整 `--self-test`（无 ports）：`… audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok`（rc 0）。
  - 带 `--ports`：`… release=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok`（rc 0）。
  - 截图 `docs/evidence/2026-12-30-workbench-release.png`（`--tab release --select hello-f1`，14 标签完整；发布页含 Check/Audit hits/Inspect/Locale/Deps/6 项人工清单）；模板/加载计划截图沿用 PR 的 `2026-12-29-gallery.png`/`2026-12-29-graph.png`。
- 未验证/限制：
  - 作者 CI 工作流未在真实 GitHub 上运行（本仓库 org Actions 被禁用；仅本地 YAML 解析 + `bash -n` + 步骤模拟 + 真实 SDK 本地执行）；Windows 上工作流执行由最终 CI（本仓库 Workbench/tests 矩阵）间接覆盖，不覆盖作者仓库 workflow 本身。
  - `release` 的 `index/install` 批处理未整合；`archive.path`/`mod.dir` 为绝对路径（`release.json` 内）；报告不含时间戳；`--force` 覆盖会替换旧归档/报告。
  - `ports doctor` 不验证 registry 语义/recipe Python 依赖/完整工具链构建能力；`ports build --dry-run` 对缺失的 `--root/--sdk/--ndk/--cc` 只给 warning（真实 `build_port.py` 会要求全部必填），是否改为 error 可按需收紧；真实构建未跑（需 assets/MinGW/NDK）。
  - 真实游戏/Android 加载、发布产物在游戏内行为未验证。

## 跨平台 CI（提交 `a3bb284`，含 `59ffb74`/`194f019`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`（org Actions 仍禁用）：
  - `RM Workbench build` run **`52573943835`**：**ubuntu-latest + windows-latest 均 success**（FetchContent SDL3；`--self-test-install` / `--self-test-authoring` / `--self-test-locale` / 完整 `--self-test`；Windows 端覆盖 NUL stdin 修改编译与 `release=ok`）。
  - `RM tools tests` run **`52573943438`**：**6/6 jobs success**（ubuntu/windows × Python 3.10/3.12/3.13；**327 tests**）。
  - 首次运行（`59ffb74`）Workbench 双平台通过，tests 仅 Windows 失败 2 项：① `test_ci::test_root_mod_staging_step` 在 Windows 子进程 `bash` 命中 WSL 桩（UTF-16 输出）→ 测试改为显式定位 Git Bash，并给 prepare 脚本加 `tar` 失败时的 `git ls-files`/`cp` 回退；② `test_ports_extra::test_preflight_missing_build_runner_is_error` 期望 `tools/build_port.py` 而 Windows 下消息用反斜杠 → 消息改为跨平台正斜杠（`tools/build_port.py (looked for <path>)`）。修复后（`a3bb284`）全绿。
  - 临时仓库已删除。
- 本地 Linux：`make test` 327 OK；release/ci/ports/Workbench 独立验收（见上）；`.work/` 清理；`/tmp` 无我方文件。

> **后续更新（2026-12-30 第二批）**：作者 CI 工作流已通过真实 GitHub Actions 验证（root/子目录/空格+Unicode 路径/SHA ref/workflow_dispatch/`git ls-files` 回退，ubuntu+windows 全通过）；`index`/`install`/`release --with-index`、`ports menu/map-port --dry-run`、Workbench `Insert snippet` 与 Menu/Map-port 表单已完成。见 `docs/evidence/2026-12-30-m4-distribution-ci.md`。
