# CI 可执行签名 / 信任锚 / 密钥轮换（2026-12-30）

> 范围：`MHGUXX-RM-Tools`（基线 `cb8d898`），独立 worktree/分支 `feat/ci-signing` 完成；不改 `main`/`.work/ui-overhaul`/Relink，不 push；README/ROADMAP 暂未改（按 lead 安排合并后统一补）。对应 ROADMAP「仍待做」中的发布/CI 项：**CI 签名示例可执行化 + 信任锚/密钥轮换文档**。

## 1. 改了什么

- `rmtool ci init --sign`（`rmtool/ci.py`、`rmtool/cli.py` 仅加 `--sign`/帮助）：默认 `ci init` 输出**逐字节不变**（无 `secrets.`、签名仅注释）；`--sign` 生成可执行 Ed25519 签名/验签工作流：
  - 仓库 Secrets：`RM_SIGNING_KEY_B64`（Ed25519 私钥 PEM 的 base64）+ `RM_PUBLIC_KEY_B64`（公钥 PEM 的 base64）——base64 使多行 PEM 成为单行 secret，避免换行损坏；工作流只通过 `${{ secrets.* }}` 读取，不内嵌任何密钥材料。
  - 行为（按条件步骤）：
    * 两个 secrets 都在 → `pip install cryptography` → 用 Python `base64.b64decode` 解码到 `$RUNNER_TEMP/rm_signing.key` / `rm_signing.pub` → `rmod_pack.py pack ... --ed25519-key` → `rmod_pack.py verify ... --ed25519-pub` → 上传签名 `.rmod`；pack 后立即 `rm -f` 私钥，verify 后删除公钥临时文件。
    * 两个都缺失 → 打印 `::warning::` 并回落未签名 pack + verify（fork PR 不接收 secrets，仍可跑 check/audit/pack/verify）。
    * 只设 `RM_SIGNING_KEY_B64` 缺公钥 → 明确 `::error::` 失败；只设 `RM_PUBLIC_KEY_B64` 缺私钥 → 明确 `::error::` 失败（不会静默产出不可验证/未签名结果）。
    * 仍使用 `pull_request`（非 `pull_request_target`）；checkout/clone/prepare/check/audit/upload 步骤与默认工作流一致。
  - JSON payload 增加 `sign`（bool）与 `secrets`（`--sign` 时 `["RM_SIGNING_KEY_B64","RM_PUBLIC_KEY_B64"]`，否则 `[]`）；错误 payload 同样带 `sign`/`secrets`；`format_message` 在 `--sign` 模式下输出 secrets/信任锚/轮换提示（默认消息保持原样）。
  - `WORKFLOW_STEPS_SUMMARY` 默认不变；新增 `SIGNED_WORKFLOW_STEPS_SUMMARY`；`render_workflow(mod_path, relink_ref="master", *, sign=False)`。
- `docs/AUTHORING.md`：新增「签名、CI 签名与信任锚/密钥轮换 · Signing, CI signing and trust anchors」章节（密钥生成、归档/索引签名与验签、信任锚 SHA-256 指纹、`ci init --sign` secrets 设置（`gh secret set` 一行命令/网页）、行为与 fork/安全边界、密钥轮换/吊销步骤、验证与边界、英文摘要）；`ci init` 中英文说明补充 `--sign` 指引。
- `tests/test_ci.py`：18 → 24 tests（+6；含后续真实 Actions 发现的 unsigned warning 回归）：`--sign` YAML 结构/steps/条件/密钥名/密钥卫生/YAML 解析（PyYAML 可选）/`--sign --dry-run` 确定性/repo 独立/`--force` 签名↔未签名切换/错误 payload/`--help`/嵌入的 base64 解码命令实跑；默认 JSON payload 断言加 `sign`/`secrets`；既有默认工作流断言全部保持。

## 2. 本地验证（无真实 GitHub Actions secrets 运行）

- 默认输出不变：以 `git show HEAD:rmtool/ci.py` 加载旧模块，对比 `render_workflow` 3 组参数（`(".", "master")`、`("mods/demo", "v1.0.0")`、`("mods/my mod 演示", "master")`）逐字节相同；`render_workflow(..., sign=False)` 等于默认。
- `--sign --dry-run --json`（临时 git 仓库 `mods/demo`）：`ok=true sign=true secrets=[RM_SIGNING_KEY_B64, RM_PUBLIC_KEY_B64] written=false`；生成 YAML 7,952 bytes / 183 行；PyYAML `safe_load` 成功；12 steps：`Check out` / `Set up Python` / `Clone` / `Prepare` / `Check` / `Audit` / `Pack (unsigned fallback)` / `Install signing dependency` / `Pack and sign` / `Verify (unsigned fallback)` / `Verify signed` / `Upload`；job env 含两个 secret 引用；5 个带 `if: env.RM_SIGNING_KEY_B64 == '' / != ''`；`shell: bash` 共 9 个 run 步骤；对全部 9 个 `run` 脚本替换 `${{ matrix.os }}`/`${{ runner.temp }}` 后 `bash -n` 全部通过。
- 用真实上游 `rmod_pack.py`（Relink 检出）在临时目录做本地端到端模拟：
  - `keygen --out keys` → `ed25519.key`(119 B)/`ed25519.pub`(113 B)；用工作流里**原样的 base64 解码 one-liner**（`python -c "import base64, os, pathlib; ..."`）解码 → 与原始 PEM 逐字节一致。
  - `rmod_pack.py pack hello-f1 ... --ed25519-key $RUNNER_TEMP/rm_signing.key` → `signed=ed25519`；`verify ... --ed25519-pub $RUNNER_TEMP/rm_signing.pub` → `signature: ed25519 signature: ok`，rc0。
  - 错误公钥验证 → `ed25519 signature mismatch`，rc1（预期失败）；未签名回落 pack + 无 `--pub` verify → rc0。
  - 公钥指纹示例：`sha256(ed25519.pub)` = `02726c4e6773d34d650fda9e77e2a969871efc8e11deada25042457bf868a578`（临时测试密钥，非发布密钥）；`rm -f` 后 `$RUNNER_TEMP` 无残留。
- 测试：`python3 -B -m unittest tests.test_ci` → **24 tests OK**；全量 `python3 -B -m unittest discover -s tests` → **551 tests OK（17 skipped）**（原 545 + 6；默认 17 个可选真实检出测试 skipped）；`git diff --check` 干净。
- `rmtool ci init --help` 显示 `--sign`、两个 secret 名与 base64 说明；`ci init --sign --dry-run` 文本模式只打印 YAML 不写文件；`--force` 可在签名/未签名间切换；缺 `mod.ini` 错误 payload 含 `sign=true`/`secrets`，不建 `.github/`。

## 3. 信任锚与轮换要点（详见 AUTHORING）

- 信任锚：发布 `keys/ed25519.pub` + 其 **SHA-256 指纹**（对 PEM 原始字节）；使用者先通过可信渠道（发布说明/README/commit/公告）核对指纹，再 `pack verify --ed25519-pub` / `install --index-sig --pub`；不要信任随归档一起下载、未核对指纹的公钥。`release.json`/`RELEASE.md` 记录归档 sha256 与签名验证状态，但不替代外部固定的指纹。
- 轮换：预生成新密钥 → 双公布窗口（旧+新公钥/指纹）→ **同时**更新 `RM_SIGNING_KEY_B64` 与 `RM_PUBLIC_KEY_B64`（不配套会验签失败）→ 用新密钥签新版本/重签索引 → 旧版本保留旧公钥/签名直至停止支持；疑似泄露立即换两 secret、移除旧指纹、重签/重发并公告；不要用新私钥重签旧归档冒充原发布。
- 边界：`--sign` 只签名/验签单模组 `.rmod`，不在 CI 内生成/签名 `index.json`（索引签名用 `release --with-index --key --pub` / `index --sign-key` + `install --index-sig --pub`）；HMAC `--key` 仅本地/离线共享密钥，不用于公开发布；fork PR 无 secrets 自动降级未签名；同仓库有写权限者可读 job env secrets，生产仓库建议 Environment 保护。

## 4. 限制与待合并项

> 后续更新（2026-12-30）：真实 GitHub Actions 三态已实跑并发现/修复无 secret 缺 `::warning` 缺陷，见本文末「真实 Actions 验证」与 `evidence/2026-12-30-ci-signing-real-actions.md`；以下原限制文字保留为历史记录。

- **未在真实 GitHub Actions 上带 secrets 运行**：本机无临时作者仓库/密钥环境（也不应把测试私钥写入仓库 secrets）；已验证 = 生成的 YAML 结构/条件、PyYAML 解析、全部 run 脚本 `bash -n`、用真实上游 `rmod_pack.py` 本地执行与工作流相同的 pack/sign/verify 命令；GitHub 对 job/env secrets、`if: env.*`、fork PR 截断 secrets 的实际行为按文档与表达式推导，未实跑。首次真实使用时建议在测试仓库验证：无 secrets（应 warning+未签名成功）→ 只设私钥（应报缺公钥失败）→ 两个都设（应 signed+verify ok）。
- `--sign` 工作流不改默认无 secret 工作流；`pull_request_target` 未使用；未实现自动密钥轮换/密钥托管；指纹锚定为文档流程，CLI 不强制校验外部指纹。
- 文档：`README.md` / `docs/ROADMAP.md`（ci 说明、仍待做移除「CI 签名示例可执行化」等）按 lead 安排**未改**，合并后统一补；`docs/TUTORIAL.md` 未改。
- worktree `.work/ci-signing` 分支 `feat/ci-signing` 保留供 cherry-pick；合并时只需 `rmtool/ci.py`、`rmtool/cli.py`、`tests/test_ci.py`、`docs/AUTHORING.md`、本 evidence 文件（无图片）；与 UI 分支改动文件无重叠（除 README/ROADMAP 未触碰）。

## 跨平台 CI（提交 `512375b`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- `RM tools tests` run **`52713261618`**：**6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**550 tests**，含 `test_ci` 23）。
- `RM Workbench build` run **`52713261551`**：**ubuntu-latest + windows-latest 均 success**（含 UI 重做后构建 + `--self-test`）。
- 临时仓库已删除；本地全量 550 tests 通过（当时基线；修复 warning 后为 **551 tests**）；真实 GitHub Actions 三态已实跑，见文末与 `evidence/2026-12-30-ci-signing-real-actions.md`。


## 真实 Actions 验证（2026-12-30 后续，临时作者仓库已删）

- 详见独立证据 [`2026-12-30-ci-signing-real-actions.md`](2026-12-30-ci-signing-real-actions.md)：无 secret→`##[warning]`+未签名成功（run `52719720239`）；仅私钥/仅公钥→`##[error]` 失败（run `52718690870` / `52719167584`）；双 secret→签名+`verify --ed25519-pub` 通过（run `52719911068`；`rmod.pack.sig` 在归档内）。
- 实跑发现：unsigned 分支此前无 `::warning` 输出；已在 `rmtool/ci.py` 修复并加 `test_sign_workflow_unsigned_fallback_warns`（`test_ci` 24、全量 551）。
