# CI 密钥/secrets 自动化：`rmtool ci keys` + `rmtool ci secrets`（2026-12-30）

> 范围：`MHGUXX-RM-Tools`，基线 `main` = `3c521c4`，独立 worktree `.work/ci-automation` / 分支 `feat/ci-secrets` 完成；不改 `main`/其他 worktree/Relink，不 push 本仓库；README/ROADMAP 未改（建议文本见文末，由 lead 合并后统一补）。对应任务 `task-73`：把 `ci init --sign` 的密钥生成、仓库 secrets 设置/轮换/吊销/查看从手工 `pack keygen` + `gh secret set/delete/list` 自动化，并保留手工路径。

## 1. 改了什么

- `rmtool/ci.py`（`ci init` 路径/输出未改；新增约 1,240 行）：
  - `rmtool ci keys --out DIR [--force] [--json]`：用 `cryptography` 生成 Ed25519 密钥对（与 `pack keygen` 相同格式：PKCS8 私钥 PEM + SPKI 公钥 PEM），写 `ed25519.key`（0600）、`ed25519.pub`（0644）、单行 base64 无换行的 `ed25519.key.b64`（0600）/ `ed25519.pub.b64`（0644）；计算公钥 PEM 原始字节的 SHA-256 指纹；输出下一步与提示。**私钥 PEM/base64 绝不打印**（stdout/stderr/JSON 均无；`--json` 只含 `fingerprint`/`public_key_b64` 等公开字段；`public_key_b64` 可公开）。四个目标文件任一已存在即拒绝（exit 2），`--force` 才覆盖；目标为目录/`--out` 是文件/控制字符/空值等均 fatal。
  - `rmtool ci secrets`：`--repo OWNER/REPO`；默认/`set`（`--key-dir DIR`）、`--revoke`、`--status`，也支持位置参数 `ci secrets set|status|revoke`；`--dry-run`、`--no-verify`、`--json`。
    - `set`：先校验 `ed25519.key`/`ed25519.pub` 为合法 Ed25519 且**互相配套**（不配套/损坏/缺失 → exit 2，**不调用 `gh`**，避免 R2a 式“只换一个”失配）；再依次 `gh secret set RM_SIGNING_KEY_B64 --repo ...` / `gh secret set RM_PUBLIC_KEY_B64 --repo ...`，base64 值**只经 stdin**（`subprocess.run(input=...)`，argv/命令行/进程列表无密钥）；默认再 `gh secret list --repo ... --json name,updatedAt` 校验两个名字都在（`--no-verify` 跳过）；`gh` 输出在展示/写入 JSON 前擦除已知 base64/PEM 值与 PEM 块（`***REDACTED***`）；部分成功返回 exit 1 并报告 `set`/`failed`/`not_attempted` + 不一致警告与恢复指引。
    - `status`：只 `gh secret list`，报告 `secrets`（`present`/`updated_at`）、`present`/`missing`、`state`（`configured`/`incomplete`/`absent`）与警告/下一步；**从不读取/打印值**；`incomplete` 警告 workflow fail-fast；`--dry-run` 与 `--status` 互斥（exit 2）。
    - `revoke`：先 `gh secret list` 判断存在性（不存在不调用 delete，记 `already_absent`；delete 返回 404 也按已不存在容忍），删除存在的 secret，再 `gh secret list` 确认都不在；**只删 secrets，不触碰密钥文件/归档**；固定 warning：已有签名/已发布归档仍有效、需退役旧指纹/必要时轮换。
    - `--dry-run`：校验本地参数/密钥对并打印/返回计划执行的 `gh` 命令（`planned`），**不调用 `gh`、不需要 `gh`、不改仓库**（设置/吊销均适用）；`set` 的 dry-run 也会校验密钥对配套。
    - `gh` 缺失（exit 2）、未认证/401（`gh auth login` hint）、无权限/403（`repo` scope 或 fine-grained `Secrets` read/write hint）、仓库不存在/404（核对 `--repo` hint）、网络/超时等错误分类；`gh` 调用设置 `GH_PROMPT_DISABLED=1`、`NO_COLOR=1`；旧版 `gh` 不支持 `secret list --json` 时回退解析纯文本表。
    - 退出码：0 成功；1 `gh` 操作/校验失败（含部分成功、设置后校验失败/缺 secret、吊销后仍列出、吊销后校验失败）；2 致命（参数/选项组合/仓库名非法、密钥缺失/损坏/不配套/缺 `cryptography`、缺 `gh`）。`--json` 成功 25 字段、失败 26 字段（多 `error`），文档见 `rmtool/ci.py` 模块 docstring 与 `ci secrets --help`。
  - `ci init` 路径零改动：`render_workflow`/`format_message`/`run`/`_error_payload` 未改；`ci init` 帮助/描述仅补充 `ci keys`/`ci secrets` 指引。
- `rmtool/cli.py`：`ci` 子命令新增 `keys` 与 `secrets`（`cmd_ci_keys`/`cmd_ci_secrets`），更新 `ci` 帮助/描述；`init` 解析与行为不变。
- `tests/test_ci_keys.py`（新增，32 tests）：PATH 上 fake `gh`（POSIX shim / Windows `gh.cmd`，记录 argv/stdin/`GH_PROMPT_DISABLED`，维护 JSON secret 状态）覆盖 keys/secrets 全部路径；有 Relink 检出时用 `ci keys` 产物实跑上游 `rmod_pack.py pack --ed25519-key`/`verify --ed25519-pub`。
- `docs/AUTHORING.md`：`ci init` 中英文段补充 `ci keys`/`ci secrets`；签名章节新增「自动配置密钥与 secrets」小节（命令/JSON/退出码/脱敏/限制）；轮换/吊销步骤加入自动化命令并保留手工路径；验证与边界补充 `test_ci_keys` 与真实验证；英文摘要同步。
- `docs/TUTORIAL.md`：依赖表补 `cryptography`（`ci keys`/`ci secrets`）与 `gh` 行；7.4 更新真实 Actions 三态/轮换/自动化验证状态；新增 7.5「自动配置 CI 签名密钥与 secrets」命令块 + 真实输出摘要 + 真实 run 结果；英文摘要同步。
- `docs/evidence/2026-12-30-ci-secrets-automation.md`：本文件。

## 2. 本地验证

环境：Linux，Python 3.14.10，`cryptography` 51.0.1，`gh` 2.108.0；Relink 检出 `MHGUXX-Relink`（外部工作区，只读，仅用于上游 `rmod_pack.py`）。所有临时文件在 worktree `.work/tmp` 下；未用 `/tmp`。

### 2.1 `ci keys` 产物接真实上游 `rmod_pack.py`

```text
$ python3 -B -m rmtool ci keys --out .work/tmp/smoke-keys
created Ed25519 key pair in .work/tmp/smoke-keys
  private key: .work/tmp/smoke-keys/ed25519.key (0600; NEVER commit or share)
  public key: .work/tmp/smoke-keys/ed25519.pub (shareable trust anchor)
  secret value for RM_SIGNING_KEY_B64: .work/tmp/smoke-keys/ed25519.key.b64 (0600; single-line base64; never printed)
  secret value for RM_PUBLIC_KEY_B64: .work/tmp/smoke-keys/ed25519.pub.b64 (single-line base64)
  public key SHA-256 fingerprint: 1e6cfc605960727a558173041bf7c0596b89e7c84d8f0fdc1ab097fc9f2df2df
...
$ ls -l .work/tmp/smoke-keys
-rw------- 119 ed25519.key      # 与上游 keygen 相同的 119 B PKCS8 PEM
-rw------- 160 ed25519.key.b64  # 单行 base64，无换行
-rw-r--r-- 113 ed25519.pub
-rw-r--r-- 152 ed25519.pub.b64
$ python3 -B -m rmtool pack pack "$RELINK/sdk/runtime-mod/examples/hello-f1" -o .work/tmp/smoke-keys/hello.rmod --ed25519-key .work/tmp/smoke-keys/ed25519.key --relink "$RELINK"
packed hello-f1 1.0.0 (lua) -> .work/tmp/smoke-keys/hello.rmod [4 files, signed=ed25519]
$ python3 -B -m rmtool pack verify .work/tmp/smoke-keys/hello.rmod --ed25519-pub .work/tmp/smoke-keys/ed25519.pub --relink "$RELINK"
signature: ed25519 signature: ok
ok: .work/tmp/smoke-keys/hello.rmod (hello-f1 1.0.0, lua, 4 files)
```

- 同一检查已写入 `test_keys_output_works_with_upstream_pack_and_verify`：`ci keys` 产物 pack/verify 通过；错误公钥 → `ed25519 signature mismatch`（rc1）；`.b64` 解码后的 PEM 与 `ed25519.key/.pub` 逐字节一致且同样能 pack/verify（即工作流 `base64.b64decode` 后的文件）。
- `ci init` 输出不变：从 `git show HEAD:rmtool/ci.py` 加载旧模块对比 `render_workflow` 4 组参数（`(".", "master")`、`("mods/demo", "v1.0.0")`、`("mods/my mod 演示", "master")`、`(".", "abc1234")`）默认与 `sign=True` 输出**逐字节相同**（6,807/6,815/6,820/6,808 B）；`format_message` 默认消息相同；`tests/test_ci.py` 24 tests 全绿（含默认输出逐字节/JSON 字段断言）。

### 2.2 测试

```text
$ TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests -p "test_ci.py"
Ran 24 tests ... OK
$ TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests -p "test_ci_keys.py"
Ran 32 tests ... OK (skipped=1)          # 跳过的是需要 Relink 的 pack/verify 集成测试
$ MHGUXX_RELINK=$RELINK TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests -p "test_ci_keys.py"
Ran 32 tests ... OK                      # 32/32，含真实上游 pack/verify
$ TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests
Ran 680 tests in 53.572s ... OK (skipped=41)   # 基线 648 + 32 新增
$ MHGUXX_RELINK=$RELINK TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests
Ran 680 tests in 65.655s ... OK          # 真实 Relink 环境，0 skipped
$ git diff --check                        # 干净
```

`test_ci_keys.py` 覆盖点：keys 的 4 文件/权限/单行 base64/解码回 PEM/指纹/公钥 b64/私钥不落 stdout+JSON/`--force` 轮换/部分已存在/空目录/嵌套创建/`--out` 为文件/目录占名/空值/控制字符/`--help`/Relink 集成；secrets 的 set（argv 精确、base64 仅 stdin 且无换行、`GH_PROMPT_DISABLED=1`、argv 无密钥）、JSON 25 字段 schema、CLI 位置参数与默认形式、dry-run（无 `gh` 调用、无 `gh` 也可用、`planned` 3 条命令、无密钥值）、缺 `gh`（exit 2 + JSON）、认证 401、权限 403 部分失败 + **stdin 回显脱敏**（`***REDACTED***`，日志证明真实 base64 已进 stdin）、校验 list 失败、校验缺 secret、`--no-verify`、缺失/空/损坏/不配套密钥（不调用 `gh`）、非法 repo/缺 `--key-dir`、status 三态（configured/incomplete/absent）+ 位置参数 + CLI + 旧版 gh 纯文本回退（含 "no secrets found"）+ auth/404/403 hint、revoke 全量/只缺一个/幂等/404 race 容忍/部分失败/delete 后仍列出/吊销后 list 失败、选项组合、`_redact`（值 + PEM 块）、`ci`/`ci secrets`/`ci keys` `--help`。

## 3. 真实 GitHub 验证（临时仓库 `MEKCCK/rm-ci-secrets-test`，已删除）

- 仓库：private，`main` 上放 `hello-f1` + `rmtool ci init --sign` 生成的 `.github/workflows/rm-mod.yml`；`gh` 账号 `MEKCCK`（`repo`、`workflow`、`delete_repo` scope）。密钥 K1/K2 由 `rmtool ci keys` 在 `.work/tmp/real-secrets/` 生成；**验证后仓库、密钥、产物、日志全部删除，无任何密钥材料保留**（本文件不含密钥）。
- K1 公钥指纹：`e3ec23c9dbbbbab1a6fb100e8ea029edd85c7a6cab1e7c962d4dba7eb31aaec8`
- K2 公钥指纹：`ab7fc53a653f4d5b55ea045d6267a34c21690316404e888861bbb7f4cd0e1865`

| 阶段 | 命令/动作 | Run | 结果 | 证据 |
|---|---|---|---|---|
| **R0** 未设 secret 的首推 | `git push`（`978974c`） | `52759043481` | 两 OS **success**；未签名回落 | 日志 `##[warning]Neither RM_SIGNING_KEY_B64 nor RM_PUBLIC_KEY_B64 is set; packing an UNSIGNED archive...`（该 run 于 13:23:40 启动，早于 13:23:47/48 的 secret 写入） |
| **R1** 设置 K1 | `ci keys --out keys` → `ci secrets --key-dir keys --json`（`set` 两 secret、`verified=true`、`state=configured`；`updated_at` 13:23:47Z / 13:23:48Z）；`ci secrets --status` 显示 `present` + configured；push `c7249bc` | `52759141324` | 两 OS **success**；签名+验签通过 | 下载 `rm-mod-ubuntu-latest.rmod`/`rm-mod-windows-latest.rmod`（zip 内均含 `rmod.pack.sig`，6 文件）；本地 `rmtool pack verify ... --ed25519-pub keys/ed25519.pub` → `signature: ed25519 signature: ok`（两 OS 产物均通过） |
| **R2** 轮换到 K2 | `ci keys --out keys2` → `ci secrets --key-dir keys2 --json`（`set` 两 secret、`verified=true`、K2 指纹、`updated_at` 13:25:25Z / 13:25:26Z）；`--status` configured；push | `52759387298` | 两 OS **success**；新产物用 K2 签名 | 下载产物：`--ed25519-pub keys2/ed25519.pub` → `ed25519 signature: ok`；用 `keys/ed25519.pub` 验 → `error: ed25519 signature mismatch`（两 OS 均如此）；**R1 旧产物仍用 K1 公钥验签通过**（旧版本信任锚不受影响） |
| **R3** 吊销 | `ci secrets --revoke --json`（`deleted` 两 secret、`verified=true`、`state=absent`、warning 保留）；再次 `--revoke` 人类输出 `already absent`（幂等）；`--status` absent；push | `52759601300` | 两 OS **success**；未签名回落 | 日志 `##[warning]Neither RM_SIGNING_KEY_B64 nor RM_PUBLIC_KEY_B64 is set; packing an UNSIGNED archive...`；产物 zip **不含** `rmod.pack.sig`（5 文件）；无 `--pub` 的 `pack verify` → `ok` |

真实错误路径（不产生副作用）：

```text
$ python3 -B -m rmtool ci secrets --repo MEKCCK/rm-ci-secrets-nonexistent-xyz --status --json
rc=1; kind=repo_not_found; hint: verify --repo OWNER/REPO and that the token can access it
  gh stderr: failed to get secrets: HTTP 404: Not Found (https://api.github.com/repos/.../actions/secrets?per_page=100)

$ GH_TOKEN=ghp_...invalid... python3 -B -m rmtool ci secrets --repo MEKCCK/rm-ci-secrets-test --status --json
rc=1; kind=auth; hint: authenticate GitHub CLI with `gh auth login` ...
  gh stderr: failed to get secrets: HTTP 401: Bad credentials (...) Try authenticating with: gh auth login -h github.com
```

`ci secrets` 真实运行要点（JSON 摘要，均不含密钥值）：

```text
set K1:    ok=true action=set set=[RM_SIGNING_KEY_B64, RM_PUBLIC_KEY_B64] verified=true state=configured present=[both] missing=[]
status:    ok=true action=status state=configured present=[both] missing=[] secrets=[{present:true, updated_at:...}, ...]
rotate K2: ok=true action=set fingerprint=ab7fc5... set=[both] verified=true state=configured
revoke:    ok=true action=revoke deleted=[RM_SIGNING_KEY_B64, RM_PUBLIC_KEY_B64] already_absent=[] verified=true state=absent warnings=[existing signatures ... remain valid ...]
revoke #2: ok=true action=revoke deleted=[] already_absent=[both] verified=true state=absent
```

## 4. 限制

- **未实跑 fork PR**（无第二账号/不能自 fork）；fork PR 不接收 secrets 走 unsigned 分支，与既有 `2026-12-30-ci-signing-real-actions.md` 的无 secret 路径一致（R0/R3 已再次验证无 secret 回落）。
- **未实跑 GitHub Environment 保护 secrets**：`ci secrets` 只管理仓库级 secrets（`--repo OWNER/REPO`），不支持 `--env`/GHES host 前缀；需要 Environment 保护时仍用 `gh secret set --env` 手工配置。
- **`gh` 版本**：真实环境只实测 gh 2.108.0（`gh secret list --json name,updatedAt` 可用）；旧版 `gh` 无 `--json` 时的纯文本回退只由 fake `gh` 覆盖，未在旧版真实 `gh` 上运行。`gh` 认证/权限/404 的真实错误已实测（401/404）；真实 403 权限失败未刻意触发（当前 token 有 `repo` scope），由 fake `gh` 覆盖分类与脱敏。
- **原子性**：GitHub CLI 无一次原子更新多个 secret 的 API；`ci secrets set` 是两次顺序 `gh secret set`，中间窗口内启动的 workflow 会用不配套密钥，在 Verify 步骤 `ed25519 signature mismatch` fail-fast（不上传错配归档）；吊销同理为两次顺序 delete。建议无并发 run 时操作。`ci secrets` 不重签旧归档、不自动改 README/发布说明指纹；`--revoke` 后旧签名/旧归档仍有效，必须人工退役旧指纹。
- **脱敏**：擦除已知 base64/PEM 值（私钥/公钥）与 PEM 块；若 `gh` 以未知编码/变形输出密钥，无法保证识别（不要把 `gh` 原始输出直接贴公开日志；正常 `gh` 不回显 stdin）。`ci secrets` 报告与日志均不含密钥值；`ci keys` 的 `public_key_b64` 是可公开的公钥。
- **真实仓库/密钥清理**：`MEKCCK/rm-ci-secrets-test` 已 `gh repo delete --yes` 删除；`.work/tmp/real-secrets`（K1/K2、产物、JSON、日志）与 `.work/tmp/smoke-keys` 已 `rm -rf`；`find .work -name "ed25519.key*" -o -name "ed25519.pub*"` 无残留；证据只记录 run ID/指纹/结果，不含密钥。
- 未推送 `feat/ci-secrets`；未改 `main`/其他 worktree/Relink；未改 README/ROADMAP（建议文本见下）。

## 5. 建议的 README / ROADMAP 文本（未改，待合并后补）

**README.md（`ci init` 条目后补一句）**：

> 新增 `rmtool ci keys --out DIR [--force] [--json]`（生成与 `pack keygen` 同格式的 Ed25519 密钥对 + 单行 base64 的 `ed25519.key.b64`/`ed25519.pub.b64`，打印公钥 SHA-256 指纹，绝不打印私钥；已存在需 `--force`）与 `rmtool ci secrets --repo OWNER/REPO (--key-dir DIR | --revoke | --status) [--dry-run] [--no-verify] [--json]`（先校验密钥对配套；base64 仅经 stdin 写入 `RM_SIGNING_KEY_B64`/`RM_PUBLIC_KEY_B64`，不落 argv/输出；默认 `gh secret list` 校验；`--status` 只列名字；`--revoke` 删除两 secret 并警告旧签名仍有效；`--dry-run` 不调用 `gh`；`gh` 缺失/认证/权限/404 分类提示；退出码 0/1/2）；真实临时仓库 `MEKCCK/rm-ci-secrets-test`（已删）实跑 `set`→签名 run 成功→轮换→旧归档仍用旧公钥验证→`--revoke`→未签名回落，见 `evidence/2026-12-30-ci-secrets-automation.md`；AUTHORING 新增「自动配置密钥与 secrets」并更新轮换/吊销步骤，TUTORIAL 新增 7.5。

**README.md（测试/模块/证据行）**：

> `tests/test_ci_keys.py` 32 tests（`ci keys`/`ci secrets`：fake `gh` on PATH 记录 argv/stdin、set/status/revoke/dry-run/JSON schema/缺 gh/401/403/404/部分失败/不配套密钥/脱敏/旧版 gh 回退；`ci keys` 产物接真实上游 `pack`/`verify`）；全量 **680 tests**（基线 648 + 32；默认 41 skipped，`MHGUXX_RELINK` 环境 680 全通过）；`rmtool/ci.py` 说明补 `ci keys`/`ci secrets`；证据 [`evidence/2026-12-30-ci-secrets-automation.md`](docs/evidence/2026-12-30-ci-secrets-automation.md)。

**docs/ROADMAP.md（「仍待做」中的密钥泄露吊销自动化项）**：

> 密钥泄露吊销自动化已补：`rmtool ci keys` + `rmtool ci secrets`（set/status/revoke/dry-run/JSON；配套校验、base64 仅 stdin、输出脱敏、`gh` 错误分类）；真实临时仓库实跑设置→签名 run→轮换→旧归档仍用旧公钥验证→吊销→未签名回落，见 `evidence/2026-12-30-ci-secrets-automation.md`。仍待做：`ci secrets` 不管理 Environment secrets、无原子多 secret 更新（两次顺序 `gh secret set` 的中间态 fail-fast，文档已说明）、fork PR/Environment 未实跑；旧指纹退役/重签/公告仍为流程约定。

## 合并后真实 Relink 复验（2026-12-30 21:35，Lead）

- 合并到 `main`（`703 tests`）后设 `MHGUXX_RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink` 跑 `tests.test_ci_keys tests.test_release_archive tests.test_ci`：**79 tests OK**；全量 `discover`：**703 tests OK（0 skipped）**。`RealReleaseArchiveTest` 在有真实 Relink 检出时通过（此前 agent 环境未设检出路径，仅跳过）。
- 临时仓库 `MEKCCK/rm-ci-secrets-test` 与 K1/K2 密钥已删除；本文件不含密钥。

## 合并后最终 CI（提交 `dd76f8e`，临时镜像已删）

- `RM tools tests` run **`52764366761`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**703 tests**，含 `test_ci_keys` 32 与 `test_release_archive` 23）；`RM Workbench build` run **`52764366804`** **ubuntu+windows success**。
