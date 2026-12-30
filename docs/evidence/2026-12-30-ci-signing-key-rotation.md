# `ci init --sign` 密钥轮换 / 吊销真实演练（2026-12-30）

> 目的：在真实临时作者仓库演练「双 secret 同时更新」的密钥轮换、更新不配套的失败保护、以及撤销签名 secret 后的未签名回落；核对旧版本归档仍可用旧公钥验签。临时仓库 `MEKCCK/rm-sign-ci-rotate`（`hello-f1`，workflow 由 `rmtool ci init --sign` 生成，基线 `main` = `6fb4799`）与测试密钥 K1/K2 均已删除；证据仅记录运行 ID/结果，不含密钥。

## 1. 步骤与结果

| 状态 | Secrets / 动作 | Run | 结果 | 证据 |
|---|---|---|---|---|
| **R1** | K1 私钥 + K1 公钥；push | `52731145059` | ubuntu+windows **success**；产物已签名 | `verify --ed25519-pub k1.pub` → `signature: ed25519 signature: ok`；用 `k2.pub` 验 → `ed25519 signature mismatch` |
| **R2a** | **不配套轮换**：私钥换 K2、公钥仍 K1；push | `52731325816` | 两 OS **failure**（Verify signed archive 步骤） | 日志 `error: ed25519 signature mismatch` + `##[error]Process completed with exit code 1.`；证明必须同时更新两个 secret |
| **R2b** | 私钥 K2 + 公钥 K2；push | `52731506322` | 两 OS **success**；新产物用 K2 签名 | 新产物 `verify --ed25519-pub k2.pub` → ok；用 `k1.pub` → mismatch；**R1 旧产物仍可用 `k1.pub` 验签通过**（旧版本信任锚不受影响） |
| **R3** | **吊销**：删除两个 secret；push | `52731692837` | 两 OS **success**；产物未签名 | 两 OS 日志 `##[warning]Neither RM_SIGNING_KEY_B64 nor RM_PUBLIC_KEY_B64 is set; packing an UNSIGNED archive...`；zip 不含 `rmod.pack.sig`；`verify` 无 `--pub` → ok；R1/R2 旧产物未改动 |

## 2. 与 AUTHORING 轮换流程对照

- 「双公布窗口」：先发布新公钥 K2 + 指纹；本演练确认旧产物在轮换后仍只认 K1、新产物只认 K2（`R2b`）——符合“旧版本保留旧公钥，直到停止支持”。
- 「同时更新两个 secret」：`R2a` 演示只改私钥时的中间态会 fail-fast（verify 阶段 mismatch，不误产“看似成功”的归档）；生产轮换应按 AUTHORING 步骤在一次操作里同时更新 `RM_SIGNING_KEY_B64` 与 `RM_PUBLIC_KEY_B64`。
- 「泄露吊销」：删除两个 secret 后立即回落到未签名 + warning（`R3`），不再用泄露私钥签名；但**已发布的旧签名不会自动失效**，仍需按 AUTHORING 公告/重签/移除旧指纹——自动化吊销/重签脚本仍未实现（当前为文档流程 + 人工改 secrets）。
- 旧公钥/旧产物：`R1` 产物在轮换后仍用 `k1.pub` 验证通过；如需强制淘汰，只能停止分发旧公钥/旧归档。

## 3. 限制

- 未测试 fork PR 路径（同前一批：无第二账号/不能自 fork；`pull_request` 无 secrets 与无 secret 状态走同一 unsigned 分支，已在 `2026-12-30-ci-signing-real-actions.md` 的 A2/R3 验证）。
- 未实现 `rmtool ci rotate` / 一键吊销脚本；本演练确认现有 `--sign` 工作流 + `gh secret set/delete` 流程可用。
- 临时仓库、K1/K2 私钥/公钥及 base64 文件已清除；未写入任何真实密钥。

## 4. 结论

密钥轮换流程（同时换两个 secret）与吊销回落（删两个 secret → unsigned+warning）已在真实 GitHub Actions 验证；不配套更新会明确失败；旧版本归档仍可被旧公钥验证。待补：自动化吊销/重签脚本与 fork PR 实跑。
