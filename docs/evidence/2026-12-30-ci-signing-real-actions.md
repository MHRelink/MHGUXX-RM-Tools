# `ci init --sign` 真实 GitHub Actions 三态验证（2026-12-30）

> 目的：在**真实临时作者仓库**验证 `rmtool ci init --sign` 生成的 workflow 的四条路径（无 secret / 仅私钥 / 仅公钥 / 双 secret），并核对产物签名与验签。基线 `main` = `41d2c32`（含 `ci-signing` 批）；Relink workflow 克隆公开 `master`（`7ba4a3ac`，含 `rmod_pack.py`）。临时仓库 `MEKCCK/rm-sign-ci-test`（`hello-f1` 模组置于仓库根，根布局自动暂存）已删除；测试私钥/公钥与 base64 文件已清除，未入库、未保留。

## 1. 方法

- 复制 `hello-f1` 到临时仓库根；`rmtool pack keygen --out .work/sign-keys` 生成 Ed25519 密钥（`cryptography 51.0.1`）；`base64 -w0` 得到 `RM_SIGNING_KEY_B64`/`RM_PUBLIC_KEY_B64`；
- `rmtool ci init <repo> --sign` 生成 `.github/workflows/rm-mod.yml`（push 触发，ubuntu + windows 矩阵）；
- 通过 `gh secret set/delete` 切换 Secrets + 空提交触发 push 运行；`gh run view --log` 检查警告/错误；`gh run download` 下载 `.rmod`，本地用 `rmod_pack.py verify --ed25519-pub` 验证；
- 不涉及 fork PR（`pull_request` 分支无 secrets 的行为与无 secret 状态同路径，未单独在 fork 上跑）。

## 2. 结果

| 状态 | Secrets | Run | 结果 | 关键证据 |
|---|---|---|---|---|
| **A（无 secret，预修复 workflow）** | 无 | `52718435735` | ubuntu+windows **success**；产物未签名 | `verify` 通过；`rmod.pack.json` 无 `signature`、无 `rmod.pack.sig`；**发现缺陷：无 `::warning` 输出**（文档/测试声称有 warning，实际 unsigned 分支未 echo） |
| **B（仅私钥）** | 只有 `RM_SIGNING_KEY_B64` | `52718690870` | 两 OS **failure**（Pack and sign 步骤 exit 1） | `::error title=RM signing misconfigured::RM_SIGNING_KEY_B64 is set but RM_PUBLIC_KEY_B64 is empty; set both repository secrets or neither.` |
| **B2（仅公钥）** | 只有 `RM_PUBLIC_KEY_B64` | `52719167584` | 两 OS **failure**（unsigned fallback 步骤 exit 1） | `::error title=RM signing misconfigured::RM_PUBLIC_KEY_B64 is set but RM_SIGNING_KEY_B64 is empty; set both repository secrets or neither.` |
| **A2（无 secret，修复后 workflow）** | 无 | `52719720239` | 两 OS **success**；产物未签名；**出现 warning** | `##[warning]Neither RM_SIGNING_KEY_B64 nor RM_PUBLIC_KEY_B64 is set; packing an UNSIGNED archive. Configure both repository secrets to enable Ed25519 signing and verification (fork PRs do not receive repository secrets).` |
| **C（双 secret，预修复 workflow）** | 两者 | `52718877672` | 两 OS **success**；产物已签名 | 下载 ubuntu/windows `.rmod`，`rmod_pack.py verify --ed25519-pub` → `signature: ed25519 signature: ok` |
| **C2（双 secret，修复后 workflow）** | 两者 | `52719911068` | 两 OS **success**；产物已签名 | 两 OS `.rmod` 均 `signature: ed25519 signature: ok`；zip 含 `rmod.pack.sig`（96B base64/文本签名文件，`rmod.pack.json` 不含密钥/签名）；日志只有 GitHub 自身 Node 20 deprecation warning（与签名无关），无 `::warning`（未签名提示仅在无 secret 分支）；Secrets 在日志中显示为 `***` |

## 3. 发现并修复的缺陷

- **问题**：`rmtool/ci.py` 的 `_SIGNED_PACK_VERIFY_STEPS` 无 secret 分支只做未签名 pack/verify，没有输出 `::warning::`；而文件注释、`AUTHORING.md`、`evidence` 与生成 workflow 顶部注释均声称“without them the workflow warns and falls back to an unsigned archive”。真实 A 运行 `annotations=0`、日志无 warning，确认缺陷。
- **修复**（本批提交）：在 unsigned pack 步骤（`if: env.RM_SIGNING_KEY_B64 == ''`）中，先保留“仅公钥→error exit 1”检查，然后在公钥也为空时输出
  `::warning title=RM signing not configured::Neither RM_SIGNING_KEY_B64 nor RM_PUBLIC_KEY_B64 is set; packing an UNSIGNED archive. Configure both repository secrets to enable Ed25519 signing and verification (fork PRs do not receive repository secrets).`
  再执行未签名 pack。
- **测试**：`test_ci.py` 新增 `test_sign_workflow_unsigned_fallback_warns`（校验 warning 文本、error 在 warning 之前、warning 不在 signed 分支）+ 既有 YAML 断言注入 warning；`test_ci` 23→**24**，全量 **551 tests OK（17 skipped）**。
- **复验**：A2（修复后无 secret）warning 在 ubuntu/windows 日志均以 `##[warning]` 出现、run 仍 success；C2（修复后双 secret）仍签名并验签通过。

## 4. 限制与后续

- 仅验证了 **push** 触发；`pull_request`/fork PR 无 secrets 走同一 unsigned 分支逻辑（与 A2 相同），但未在真实 fork PR 上单独跑；`workflow_dispatch` 未单独跑（同一 workflow）。
- 未测试多模组/子目录布局（`ci init` 的 subdir 布局由本地测试覆盖）；未测试大型模组/Windows 路径特殊字符（由既有 CI 测试覆盖 hello-f1 根布局）。
- 未测试密钥轮换实操（用新 key 对替换两个 Secrets 后重跑）；流程见 AUTHORING「签名、CI 签名与信任锚/密钥轮换」，可在后续作者仓库演练。
- 临时仓库/密钥/日志已清理；未向仓库写入任何真实密钥。

## 5. 结论

`ci init --sign` 的真实 Actions 行为与文档一致（修复 warning 后）：无 secret → warning + 未签名成功；单 secret → 明确 error 失败；双 secret → 签名 + 验签成功、日志脱敏、临时密钥清理。可把“真实 Actions secrets 三态验证”从待办移除。
