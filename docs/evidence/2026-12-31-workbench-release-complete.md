# RM Workbench 发布补全：`--siblings`、只打包不归档、Use Pack key/生成密钥、独立 `index-verify` 面板（2026-12-31）

> 触发：`rmtool release` 已支持 `--siblings DIR`、只打包不归档（不传 `--archive` 的 `release MOD [--out] [--force] [--siblings] --json`）以及 `rmtool pack keygen --out DIR`；CLI 也已提供只读 `rmtool index-verify INDEX [--sig FILE] [--pub PUBLIC.pem] [--json]`（`docs/evidence/2026-12-31-index-verify-cli.md`）。Workbench 发布页此前（`056150e`/`56f365a`）只有 `--archive` + `--with-index` + `--key`/`--pub` 归档签名与 `--verify-archive` 面板，仍缺 keygen UI/`Use Pack key`、`--siblings`、只打包不归档与独立的索引签名验证 UI。本批在独立 worktree `.work/ui-release-complete`（分支 `feat/release-complete`，基 `main = 203daa7`，任务 `task-81`）补齐；**只改 `workbench/src/main.cpp`、`workbench/README.md`、新增证据/截图**，不改 Python `rmtool/`、`tests/`、CLI/JSON 契约、`--tab` 0..14 映射、Relink 检出或其他 worktree；不 push；不写 `/tmp`（`TMPDIR` 指向 worktree `.work/tmp`）。旧 `--self-test` token/顺序保持不变，仅在 `archive_sign=ok` 之后追加 `release_pack=ok index_verify=ok`。

## 1. 交付内容

### 1.1 `--siblings DIR`（全模式第二行）

- 发布页工具栏下新增**始终显示**的第二行：`兄弟模组目录（--siblings）` 输入框 + `…` 目录选择（`DialogTarget::ReleaseSiblings`）。
  - 非空时传给 `rmtool release` 的只读评审、归档与只打包三个动作；空/空白不传（CLI 默认 MOD_DIR 父目录）；相对路径按 Workbench 工作目录解析；不在 UI 预校验存在性，缺失/不是目录由 CLI exit 2 报 `rmtool: error: siblings directory not found: …` 并显示在评审/动作错误行与日志（依赖分析 warnings/errors 透传）。
  - 归档/只打包模式下，`--out`/`--force` 与它同行；归档名（`--archive-name`）仅归档模式显示（只打包模式隐藏且不传）。`--siblings` 在 argv 中位于 `--out` 之后、`--key`/`--pub` 之前（旧无 `--siblings` 的 argv 逐字不变）。
- 纯辅助：`build_release_args(..., siblings = {})`（新尾参）；`build_release_pack_args(mod, out, force, siblings)`。
- 真实效果：`sib-peer`（`[load_order] before = hello-f1`）夹具作为 `--siblings` 时，评审/只打包/归档报告 `checks.deps.order` 从 `["hello-f1"]` 变为 `["sib-peer", "hello-f1"]`；默认（不传）仍为 `["hello-f1"]`。

### 1.2 只打包不归档（`运行发布（不归档）`）

- 工具栏新增与 `打包发布归档（--archive）` **互斥**的复选框 `仅打包发布（不归档）`（勾选一个取消另一个；两个都不勾 = 只读评审）。勾选后主按钮变为 `运行发布（不归档）`，运行：
  `rmtool release <mod> [--out DIR] [--siblings DIR] [--force] --json`（**不传** `--archive`/`--with-index`/`--key`/`--pub`/`--archive-name`/`--report-only`）。
- 只写 `.rmod` + `release.json` + `RELEASE.md`（`--out` 留空 = CLI 默认 cwd `dist`；已有产物未 `--force` 由 CLI exit 2 拒绝），不生成发布 ZIP/index；自动评审与 `运行发布检查` 仍只读 `--report-only`，行为不变。
- 归档专属选项（`--with-index`/`--key`/`--pub`/`--archive-name`）在只打包模式**不显示、不传入、值保留**；若有值，工具栏提示变为 `仅打包：索引/签名选项需勾选“打包发布归档”（已保留，不传入）`；等价地，纯自检把 dummy `--key`/`--pub`/`--archive-name` + `--with-index=true` 留在表单里运行只打包，真实 CLI 成功证明未传（若传会 exit 2）。
- 结果与错误：报告存 `release_result`（`mode=pack`，`archive` = `.rmod`，无 `bundle`/`index`），复用评审卡片/五段检查/Copy summary；摘要卡追加 `仅打包（无发布 ZIP）` 胶囊；`归档:` 行显示 `.rmod` 路径/size/sha256/signed/verified；内联行：
  - 成功：`release pack OK: <rmod> (<size> bytes, sha256 <sha>) · signed=<bool> verified=<bool> · no release ZIP (pack only)`（绿色）
  - 失败（exit 1 JSON）：`release pack failed (rc=1): <errors[0]/fallback>`（红色）
  - 致命（exit 2 / 无 JSON）：`release pack failed (rc=2): rmtool: error: …`（保留上次评审/归档报告；不写新报告）
  - 日志：`[release] <mod>: READY|NOT READY (pack-only, rc=N)`、`[release] archive: <rmod> (sha256 <sha>, <size> bytes, signed=…, verified=…)`、`[release] warning: …`、失败时 `[release] error: …`、`[release] command: release <mod> [--out] [--siblings] [--force] --json`。
  - `Copy summary`（只打包）：保留 `mode=pack`，追加 `archive: <rmod> (sha256 <sha>, <size> bytes, signed=…, verified=…)`；无 `bundle:`/`index:`。
- 失败/上次报告保护：只打包动作启动时清空归档内联结果（反之亦然），`run_release_review` 同时清空两者；首次进入页面的自动只读评审对“首帧前失败的只打包/归档”内联状态做快照恢复。

### 1.3 `Use Pack key` 与 `生成密钥（pack keygen）`（归档模式第四行）

- 归档模式新增第四行（仅勾选 `打包发布归档` 时显示；默认只读/只打包布局不出现）：
  - `使用打包页密钥（Use Pack key）`：把「打包」页的 `pack_key`/`pack_pub` 路径复制到归档 `--key`/`--pub`；不读取密钥内容；两字段都空时禁用；Pack 仅私钥 → 复制 `--key`、清空 `--pub`（琥珀提示 `--pub cleared`，运行时按仅签名未验签）；Pack 仅公钥 → 清空 `--key`、复制 `--pub`（琥珀提示 `requires --key`，运行时被前置校验拒绝）；Pack 都空 → 内联红色失败并日志 `[release] signing key copy failed`。日志只含路径：`[release] signing keys set from Pack tab: <key>, <pub> (paths only; key contents never read or logged)`；内联 note 同为路径；`state.status = "release signing keys copied from Pack tab"`（仅 key 时 `"release signing key copied from Pack tab"`）。
  - `生成密钥（pack keygen）`：运行 `rmtool pack keygen --out <abs key dir>`（带 `--relink` 前缀，与 Pack 页 keygen 一致），默认密钥目录 `<workspace>/.work/keys/release`（`resolve_release_keygen_dir`；显式字段优先，相对路径按 cwd；无 workspace 时 `<cwd>/.work/keys/release`）；生成成功后把 `ed25519.key`/`ed25519.pub` 绝对路径填入 `--key`/`--pub`，内联绿色 note `keys generated: <key> (private) + <pub> (public; back up the private key and never commit it)`，日志 `[release-keygen] keys generated in <dir>` + `private key: <key> (back it up; never commit or share)` + `public key: <pub>` + `--key/--pub filled; key contents never read or logged; keys are outside the release archive and must not be committed`；状态 `release keygen OK`。
  - **覆盖保护**：`pack keygen` 上游本身不检查覆盖（直接写 `ed25519.key`/`.pub`），因此工作台在启动 CLI 前检查：`<dir>/ed25519.key` 或 `<dir>/ed25519.pub` 任一存在且未勾选 `覆盖已有密钥` → 拒绝（内联红字 `release keygen refused: key file already exists: <path> (enable Overwrite existing keys or choose another key directory; existing files were not touched)`，日志 `[release-keygen] refused: …`，已有文件字节不变，`--key`/`--pub` 不变）；勾选 `覆盖已有密钥` 才允许覆盖并重新生成（自检比较覆盖前后私钥字节不同）。`覆盖已有密钥` 是 UI 级覆盖开关（不改变 CLI `pack keygen` 行为），tooltip 说明破坏性/先备份。
  - **Relink 保护**：密钥目录位于 `--relink` 检出内（`path_is_within` 组件前缀，`/relink2` 不误判）→ 拒绝 `refusing to write keys inside the Relink checkout: … (choose a workspace/cwd key directory)`，不创建目录/不调用 CLI（自检纯断言；自检实际写入一律在 `.work/workbench-selftest/release-complete-keys`，不碰 Relink）。
  - 密钥目录输入框（`<workspace>/.work/keys/release` 占位 + `…` 目录选择 `DialogTarget::ReleaseKeygenDir`）、`覆盖已有密钥` 复选框；`--key`/`--pub` 的手动输入/文件选择保留不变；`--with-index` 与 `--key` 的既有语义不变（仅 `--key` 可只签 `.rmod`；`--pub` 无 `--key` 仍前置拒绝）。
  - `cryptography` 缺失：`pack keygen` 失败 → 内联/日志显示 `rmod_pack: ed25519 needs the Python 'cryptography' package` + `[hint] … pip install cryptography`；自检显式打印跳过说明并只跑无需签名的检查。
  - 密钥内容不读取/不显示/不记录：工作台只填/记路径；自检读取自检生成的私钥仅用于断言 `PRIVATE KEY`/PEM 正文不出现在日志/内联/Copy summary。

### 1.4 独立索引签名验证面板（`校验索引签名`，可折叠）

- 位于 `校验发布归档` 之后、`索引` 之前的新可折叠区块（默认折叠；运行/`--verify-index` 自动展开）：标题行 `校验索引签名` + 提示 `rmtool index-verify` + 右侧主按钮 `验证索引签名`（折叠时也可用）。
- 输入（展开后两行）：
  - 第一行：`索引文件（index.json）` 输入 + `…` 文件选择（`DialogTarget::IndexVerifyIndex`）、`公钥（--pub，必需）` 输入 + `…` 文件选择（`DialogTarget::IndexVerifyPub`）、`使用打包页公钥` 按钮（复制 Pack 页 `pack_pub` 路径；Pack 公钥为空时禁用 + tooltip；日志 `[index-verify] public key set from Pack tab: <path> (path only; key contents never read or logged)`）。
  - 第二行：`签名文件（--sig）` 输入（占位 `<索引>.sig（留空 = 默认）`）+ `…` 文件选择（`DialogTarget::IndexVerifySig`，初始为该字段或派生 `<index>.sig`）+ 右侧只读派生提示 `默认: <abs index>.sig`（长路径头部省略，tooltip 完整；索引为空时 `留空 = 默认 <索引>.sig`）。
- 运行：`验证索引签名` → `rmtool index-verify <abs index> [--sig <abs sig>] --pub <abs pub> --json`：
  - 相对路径按 cwd 解析为绝对路径；`--sig` 留空时**省略** `--sig`，由 CLI 验证默认 `<index>.sig`（纯自检断言省略）；
  - **不传** `--relink`/`--ports`（`run_index_verify` 清空 bridge 前缀，命令回显即 `index-verify <index> … --json`）、**不传 MOD_DIR**；只读、不写任何文件（自检对比签名输出目录文件清单+大小不变）；
  - 空索引 → 前置拒绝 `index path required`；空 `--pub` → 前置拒绝 `--pub PUBLIC.pem is required to verify an index signature`（与 CLI exit 2 文本一致；自检另用真实 CLI 断言无 `--pub` 时 exit 2、stdout 空、stderr 同文本）；缺索引文件/非法参数 → 真实 CLI exit 2 无 JSON → 红色错误行 `index-verify failed (rc=2): rmtool: error: index not found: …`；
  - exit 0 → 有效签名 + 合法结构；exit 1 → 有效 JSON 失败报告（`index signature mismatch`、`index signature not found`、`invalid index …` 等）；exit 2 / 无 JSON → 致命错误行（保留 `release_index_verify_result = null`）。
- 结果卡（`IndexVerifySummary`）：`索引签名有效`/`索引签名校验失败` 胶囊 + `rc=N` + `索引 N 模组` + `ed25519 已验证`/`ed25519 未验证` + 错误数胶囊 + 右侧 `mode=index-verify`；小字行：`索引: <path>`、`sha256 <sha> · <size> 字节 · <count> 模组`、`签名: <sig path> · ed25519 · verified=true/false`、`公钥: <path>`；`错误:`/`警告:` 内联行（错误红色、警告琥珀；CLI 固定边界警告说明“只校验索引精确字节的分离式 Ed25519 签名与索引结构，不验证归档签名/条目 SHA-256/模组内容”）；底部只读/边界提示；未运行显示只读说明；报告格式异常显示错误行 + 提示。
- 状态：结果（`ran/ok/result/error/log/exit/open`）在工作区重扫/切模组/保存时清空；三个路径输入保留（`release_index_verify_index/sig/pub`）；`run_release_review`/只打包/归档动作不清空索引校验结果（独立面板；切模组由 `reset_release` 清空）；归档/只打包/签名动作不会自动填充该面板字段（未做自动预填，见限制）。
- 自检真实覆盖（清空 `bridge.relink` 后）：OK（默认签名、显式 `--sig`）、篡改签名 payload → rc1 `index signature mismatch`、篡改索引字节（追加换行仍合法 JSON）→ rc1 `index signature mismatch` 且 sha256 与原始不同、缺签名 → rc1 `index signature not found`、非法索引（坏 JSON）→ rc1 `invalid index` 且 count 0、缺 `--pub` 前置拒绝 + 真实 CLI exit 2、缺索引文件 → exit 2 `index not found`、`使用打包页公钥` 复制成功/空 Pack 失败、只读（输出目录不变）与日志/命令回显断言。

### 1.5 纯辅助与 `--self-test`

- 新增纯辅助（无 UI/子进程状态）：`build_release_args` 扩参 `siblings`、`build_release_pack_args`、`ReleasePackSummary`/`parse_release_pack_summary`/`release_pack_summary_line`/`release_pack_ok_log_line`、`resolve_release_keygen_dir`、`path_is_within`、`ReleaseKeygenCheck`/`release_keygen_options_check`、`IndexVerifySummary`/`resolve_abs_path_field`/`derived_index_verify_sig`/`index_verify_options_error`/`build_index_verify_args`/`parse_index_verify_report`/`index_verify_log_line`。
- 新增状态级函数：`run_release_pack`、`run_release_keygen`、`apply_release_use_pack_key`、`run_index_verify`、`apply_index_verify_use_pack_pub`。
- `--self-test` 末尾追加 **`release_pack=ok index_verify=ok`**（在 `archive_sign=ok` 之后；旧 token 顺序/写法不变）：`self_test_release_complete_pure` + `self_test_release_complete`（`.work/workbench-selftest/release-complete-*` 夹具，全部清理；真实 CLI/状态流见 §1.2–1.4 与 §4.2）。`cryptography` 缺失时显式跳过 keygen/签名/`index-verify` 成功与篡改分支（`pack-only`/report-only `--siblings`/Use Pack key dummy 路径仍执行并打印跳过说明）；本机 `cryptography 51.0.1`，全部真实执行。
- 旧行为保持：`release_sign_options_check`、`build_release_args` 旧向量、`parse_release_index_summary`、`parse_verify_archive_report`、`run_release_archive`/`run_release_review`/`run_release_verify` 既有断言全部照旧通过；未改 `--verify-archive` 卡片结构与文案。

### 1.6 启动参数（`--help` 已列出）

| 参数 | 行为 |
| --- | --- |
| `--pack-key FILE` / `--pack-pub FILE` | 仅预填 Pack 页私钥/公钥字段（Use Pack key 演示/截图；不运行） |
| `--release-siblings DIR` | 预填 `--siblings` 字段（本身不运行；评审/归档/只打包使用） |
| `--release-pack-only` | 勾选 `仅打包发布（不归档）`、取消归档（不运行） |
| `--release-pack-demo` | 勾选只打包并启动即真实运行一次 `release <mod> [--out] [--siblings] [--force] --json`（合并 `--release-siblings`；不切页时配 `--tab release`） |
| `--release-keygen-dir DIR` | 预填密钥输出目录（空 = `<workspace>/.work/keys/release`） |
| `--release-keygen-demo` | 归档模式 + 启动即运行一次 keygen（写 `.work/keys/release`、填 `--key`/`--pub`；已有密钥默认拒绝） |
| `--release-keygen-overwrite` | 勾选 `覆盖已有密钥`（允许 demo/按钮覆盖已有密钥；破坏性） |
| `--release-use-pack-key-demo` | 归档模式 + 启动即执行一次 `Use Pack key`（复制 `--pack-key`/`--pack-pub` 路径） |
| `--verify-index FILE` | 填入索引并启动即运行一次只读 `index-verify`（自动打开 Release；可配 `--index-verify-sig`/`--index-verify-pub`；无需 Relink/模组） |
| `--index-verify-sig FILE` / `--index-verify-pub FILE` | 预填索引校验签名/公钥路径 |

`--release-archive-demo`/`--archive-*` 预填参数会取消只打包模式；`--release-pack-demo` 会取消归档模式；`--release-pack-demo`/`--verify-index`/`--release-archive-demo`/`--verify-archive` 在未显式 `--tab` 时自动打开 Release 页。截图/QA 使用真实 CLI 与上述启动参数（默认构建，无 `-DRM_WB_QA`）。

## 2. 截图（5 张 1360×860，中文 dark，Linux 离屏 + 系统 SDL3 3.4.22）

夹具（worktree `.work/` 内，gitignored，不提交；完成后已清理）：
- `.work/fixtures/ws/hello-f1`：`$RELINK/sdk/runtime-mod/examples/hello-f1` 的临时副本（真实 Relink 全程只读）。
- `.work/fixtures/siblings/sib-peer/mod.ini`：`[load_order] before = hello-f1`（依赖顺序变为 `sib-peer -> hello-f1`）。
- `.work/fixtures/keys/ed25519.{key,pub}`：`rmtool pack keygen --out .work/fixtures/keys` 生成的一次性测试密钥（不提交；截图用后清理）。
- `.work/fixtures/iv-tampered/index.json`：signed `index.json` 追加换行（384 B）；`index.json.sig` 为原签名（97 B）。
- 截图 cwd：`.work/shots/{archive-sign-run,pack-run,index-verify-ok-run,index-verify-fail-run,keygen-run}`；`--out` 留空 → 各 cwd 的 `dist/`；keygen demo 写入 `.work/fixtures/ws/.work/keys/release/`（119 B 私钥 `0600` + 113 B 公钥 `0644`）。

| 文件（`docs/evidence/`） | 命令要点（`ROOT`=worktree，`RELINK`=真实 Relink，`BIN`=`.work/build-ui-complete/rmworkbench`） | 内容 |
| --- | --- | --- |
| `2026-12-31-workbench-release-complete-archive-sign.png` | cwd=`archive-sign-run`：`--relink $RELINK --workspace $ROOT/.work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --pack-key $ROOT/.work/fixtures/keys/ed25519.key --pack-pub $ROOT/.work/fixtures/keys/ed25519.pub --release-use-pack-key-demo --release-siblings $ROOT/.work/fixtures/siblings --archive-name demo-complete.zip --archive-with-index --release-archive-demo --frames 8 --screenshot archive-sign.bmp` | 归档四行：① 主按钮/复制/归档已勾选/仅打包未勾选；② `兄弟模组目录（--siblings）` 填入夹具（长路径截断、tooltip 完整）+ 归档名 `demo-complete.zip` + `--out` 空 + `--force`；③ `--with-index` 已勾选、`--key`/`--pub` 为 fixture keys、状态 `签名 + 验签`；④ `使用打包页密钥（Use Pack key）`、`生成密钥（pack keygen）`、密钥目录占位 `<workspace>/.work/keys/release`、`覆盖已有密钥` 未勾选；绿色内联 `signing key copied from Pack tab: --key … --pub …`（2 行）；绿色内联 `release archive OK: …/demo-complete.zip (10610 bytes, 6 entries, sha256 7244c857…8eb) · index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`；摘要胶囊 `发布就绪 / 风险: 中 / 已生成归档 / ZIP 6 条目 / 索引 1 模组 / ed25519 已签名 / 1 警告`、`ok=true mode=pack rc=0`；`归档: …/hello-f1-1.0.0.rmod (2032 bytes) · sha256 8664e6b2…9c7 · signed=true verified=true`、`索引: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`、`发布归档: …/demo-complete.zip (10610 bytes, 6 条目) · sha256 7244c857…`；下方 `校验发布归档`（折叠）+ `校验索引签名`（折叠）+ Index 区；日志 8 行：`[release] signing keys set from Pack tab: <key>, <pub> (paths only; key contents never read or logged)`、`[release] hello-f1: READY (pack+archive, rc=0)`、`[release] bundle: …`、`[release] index: …`、`[release] warning: audit: risk=medium…`、`[release] command: release … --archive --with-index --archive-name demo-complete.zip --out … --siblings … --key … --pub … --json` |
| `2026-12-31-workbench-release-complete-keygen.png` | cwd=`keygen-run`：`--relink $RELINK --workspace $ROOT/.work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --release-keygen-demo --frames 8 --screenshot keygen.bmp` | 归档四行 + keygen 结果：`--key`/`--pub` 填入 `<ws>/.work/keys/release/ed25519.{key,pub}`；`Use Pack key` 因 Pack 页空而禁用（灰）；绿色内联 `keys generated: <key> (private) + <pub> (public; back up the private key and never commit it)`；日志 7 行：`[release-keygen] keys generated in …/ws/.work/keys/release`、`[release-keygen] private key: … (back it up; never commit or share)`、`[release-keygen] public key: …`、`[release-keygen] --key/--pub filled; key contents never read or logged; keys are outside the release archive and must not be committed`、`[release] hello-f1: READY (report-only, rc=0)`；评审卡为自动只读基线（`仅报告 / 1 警告`） |
| `2026-12-31-workbench-release-complete-pack.png` | cwd=`pack-run`：`--relink $RELINK --workspace $ROOT/.work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --release-siblings $ROOT/.work/fixtures/siblings --release-pack-demo --frames 8 --screenshot pack.bmp` | 只打包模式：主按钮 `运行发布（不归档）`、`打包发布归档` 未勾选、`仅打包发布（不归档）` 已勾选、提示 `仅打包（无 ZIP；可选 --out / --siblings）`；第二行 `--siblings` 填入 `--out` 空 + `--force`；绿色内联 `release pack OK: …/dist/hello-f1-1.0.0.rmod (1832 bytes, sha256 569c71ca…c7a) · signed=false verified=false · no release ZIP (pack only)`；摘要胶囊 `发布就绪 / 风险: 中 / 已生成归档 / 仅打包（无发布 ZIP）/ 1 警告`、`ok=true mode=pack rc=0`；`归档: …/hello-f1-1.0.0.rmod (1832 bytes) · sha256 569c71ca… · signed=false verified=false`；无 ZIP/索引胶囊与行；评审卡可见 Check/Audit 与 audit hit `[medium] events: main.lua:26, main.lua:34`；日志 6 行：`[release] hello-f1: READY (pack-only, rc=0)`、`[release] archive: …/hello-f1-1.0.0.rmod (sha256 569c71ca…, 1832 bytes, signed=false, verified=false)`、`[release] warning: audit…`、`[release] command: release … --out … --siblings … --json`（无 `--archive`/`--with-index`/`--key`/`--pub`） |
| `2026-12-31-workbench-release-complete-index-verify-ok.png` | cwd=`index-verify-ok-run`：`--relink $RELINK --workspace $ROOT/.work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --verify-index $ROOT/.work/shots/archive-sign-run/dist/index.json --index-verify-sig $ROOT/.work/shots/archive-sign-run/dist/index.json.sig --index-verify-pub $ROOT/.work/fixtures/keys/ed25519.pub --frames 8 --screenshot iv-ok.bmp` | 默认只读评审卡（`发布就绪 / 风险: 中 / 仅报告 / 1 警告`）+ `校验发布归档` 折叠 + `校验索引签名` 展开：标题行右 `验证索引签名` 主按钮；两行输入（索引/公钥/`使用打包页公钥`、签名/默认派生提示省略显示）；结果卡胶囊 `索引签名有效 / rc=0 / 索引 1 模组 / ed25519 已验证`、`mode=index-verify`；`索引: …/dist/index.json`、`sha256 37a97f6e6949edb2… (383 字节, 1 模组)`、`签名: …/dist/index.json.sig · ed25519 · verified=true`、`公钥: …/fixtures/keys/ed25519.pub`；`警告: index-verify only checks the detached Ed25519 signature over the exact index bytes and the index structure; it does not verify archive signatures, SHA-256 entries or mod contents`；底部只读/边界提示；日志 5 行：`[index-verify] index-verify OK: …/dist/index.json (sha256 37a97f6e…, 383 bytes, 1 mods, ed25519 verified, signature …/dist/index.json.sig)`、`[index-verify] command: index-verify …/dist/index.json --sig …/index.json.sig --pub …/ed25519.pub --json`（无 `--relink`/MOD_DIR）、`[release] hello-f1: READY (report-only, rc=0)` |
| `2026-12-31-workbench-release-complete-index-verify-fail.png` | cwd=`index-verify-fail-run`：`--relink $RELINK --workspace $ROOT/.work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --verify-index $ROOT/.work/fixtures/iv-tampered/index.json --index-verify-pub $ROOT/.work/fixtures/keys/ed25519.pub --frames 8 --screenshot iv-fail.bmp`（**不传 `--index-verify-sig`**，验证默认 `<index>.sig`） | `校验索引签名` 展开：签名输入为空（占位 `<索引>.sig（留空 = 默认）`），右侧派生提示 `默认: …/iv-tampered/index.json.sig`；失败卡胶囊 `索引签名校验失败 / rc=1 / 索引 1 模组 / ed25519 未验证 / 1 错误`；`索引: …/iv-tampered/index.json`、`sha256 9291966b… (384 字节, 1 模组)`、`签名: …/iv-tampered/index.json.sig · ed25519 · verified=false`、`公钥: …/fixtures/keys/ed25519.pub`；红色内联 `错误: index signature mismatch: ed25519 signature mismatch for …/fixtures/keys/ed25519.pub`；琥珀 `警告: index-verify only checks …`；底部只读提示完整可见；日志 6 行：`[index-verify] index-verify FAILED (1 error(s), rc=1): …/iv-tampered/index.json · index signature mismatch: …`、`[index-verify] error: index signature mismatch: …`、`[index-verify] command: index-verify …/iv-tampered/index.json --pub …/ed25519.pub --json`（无 `--sig`/`--relink`）、`[release] hello-f1: READY (report-only, rc=0)` |

产物（一次真实运行；确定性归档字节可复现）：
- `archive-sign-run/dist`：`demo-complete.zip` 10610 B（sha256 `7244c8573b464b3c061d8d422244260ae71eb5ac014a3184a81a7c807072e8eb`，6 条目 `RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, index.json, index.json.sig, release.json`，manifest `SHA256SUMS` sha256 `b90516f513402d7e7e75f19625a4fd0e9e661aac858749350a398854caeec51c`）；`hello-f1-1.0.0.rmod` 2032 B（sha256 `8664e6b2c575aa947efe81162a487384675a2bf348d694d7af99afa2314ee9c7`，`signed=true verified=true`）；`index.json` 383 B（sha256 `37a97f6e6949edb2ee5f38ae2c2c0568685aaedab4b330c1e44abe8c10d3392d`）；`index.json.sig` 97 B；`release.json` 4112 B；`RELEASE.md` 3540 B；`checks.deps.order = ["sib-peer","hello-f1"]`；`warnings = ["audit: risk=medium (non-blocking; review checks.audit.hits before publishing)"]`。
- `pack-run/dist`：`hello-f1-1.0.0.rmod` 1832 B（sha256 `569c71ca48d48615ea8d6150f1958a4fd7ed62a13b8396678eccf890fe7edc7a`，`signed=false verified=false`）、`release.json` 2619 B、`RELEASE.md` 2618 B；无 `.zip`、无 `index.json`/`index.json.sig`；`checks.deps.order = ["sib-peer","hello-f1"]`。
- keygen：`.work/fixtures/ws/.work/keys/release/ed25519.key` 119 B（mode `0600`）、`ed25519.pub` 113 B（mode `0644`）；均为截图夹具，完成后随 `.work/fixtures` 清理、未提交。

截图命令（在 worktree 根；`ROOT=$PWD`、`RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`、`BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-complete/rmworkbench`）：

```sh
# 夹具（不提交）
mkdir -p .work/fixtures/ws .work/fixtures/siblings/sib-peer
cp -r "$RELINK/sdk/runtime-mod/examples/hello-f1" .work/fixtures/ws/hello-f1
printf '[mod]\nid = sib-peer\nname = Sibling Peer\nversion = 1.0.1\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\nengine = auto\n\n[load_order]\nbefore = hello-f1\n' > .work/fixtures/siblings/sib-peer/mod.ini
TMPDIR=$PWD/.work/tmp MHGUXX_RELINK="$RELINK" python3 -B -m rmtool pack keygen --out .work/fixtures/keys
# 1) 归档签名（Use Pack key + --siblings + --with-index）
mkdir -p .work/shots/archive-sign-run && (cd .work/shots/archive-sign-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --pack-key "$ROOT/.work/fixtures/keys/ed25519.key" --pack-pub "$ROOT/.work/fixtures/keys/ed25519.pub" --release-use-pack-key-demo \
  --release-siblings "$ROOT/.work/fixtures/siblings" \
  --archive-name demo-complete.zip --archive-with-index --release-archive-demo --frames 8 --screenshot "$ROOT/.work/shots/archive-sign.bmp")
# 2) keygen
mkdir -p .work/shots/keygen-run && (cd .work/shots/keygen-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --release-keygen-demo --frames 8 --screenshot "$ROOT/.work/shots/keygen.bmp")
# 3) 只打包不归档（--siblings）
mkdir -p .work/shots/pack-run && (cd .work/shots/pack-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --release-siblings "$ROOT/.work/fixtures/siblings" --release-pack-demo --frames 8 --screenshot "$ROOT/.work/shots/pack.bmp")
# 4) 索引签名 OK（显式 --sig）
mkdir -p .work/shots/index-verify-ok-run && (cd .work/shots/index-verify-ok-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --verify-index "$ROOT/.work/shots/archive-sign-run/dist/index.json" \
  --index-verify-sig "$ROOT/.work/shots/archive-sign-run/dist/index.json.sig" \
  --index-verify-pub "$ROOT/.work/fixtures/keys/ed25519.pub" --frames 8 --screenshot "$ROOT/.work/shots/iv-ok.bmp")
# 5) 索引签名失败（篡改索引 + 默认 <index>.sig）
mkdir -p .work/fixtures/iv-tampered .work/shots/index-verify-fail-run
cp .work/shots/archive-sign-run/dist/index.json .work/fixtures/iv-tampered/index.json && printf '\n' >> .work/fixtures/iv-tampered/index.json
cp .work/shots/archive-sign-run/dist/index.json.sig .work/fixtures/iv-tampered/index.json.sig
(cd .work/shots/index-verify-fail-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --verify-index "$ROOT/.work/fixtures/iv-tampered/index.json" --index-verify-pub "$ROOT/.work/fixtures/keys/ed25519.pub" \
  --frames 8 --screenshot "$ROOT/.work/shots/iv-fail.bmp")
# BMP → PNG（PIL）后复制为 docs/evidence/2026-12-31-workbench-release-complete-*.png
```

## 3. 改动文件

- 修改：`workbench/src/main.cpp`（`AppState` 新增 `release_siblings`、`release_pack_only`/`release_pack_*`、`release_archive_keygen_dir`/`release_archive_keygen_overwrite`/`release_key_note`/`release_key_note_kind`、`release_index_verify_*`；`DialogTarget` 新增 `ReleaseSiblings`/`ReleaseKeygenDir`/`IndexVerifyIndex`/`IndexVerifySig`/`IndexVerifyPub` + `apply_selection`/`pick_folder`；纯辅助 `build_release_args` 扩参 + `build_release_pack_args` + pack/keygen/index-verify 解析/日志辅助；`run_release_pack`/`run_release_keygen`/`apply_release_use_pack_key`/`run_index_verify`/`apply_index_verify_use_pack_pub`；`fetch_release_report`/`run_release_review`/`run_release_archive`/`reset_release`/`release_summary`/`draw_release_tab`（第二行 `--siblings`/输出字段、只打包模式、第四行 Use Pack key/keygen、内联两动作结果、布局 `dist_h`、`仅打包（无发布 ZIP）` 胶囊）+ 新 `draw_release_index_verify_section`；`print_usage`；main 启动参数与 demo 钩子；`self_test_release_complete_pure`/`self_test_release_complete` + 末尾 `release_pack=ok index_verify=ok`）。
- 文档：`workbench/README.md`（发布补全 blockquote、启动参数表 12 行、运行示例、自检覆盖、截图列表、限制/验证）；新增本证据 + `docs/evidence/2026-12-31-workbench-release-complete-{archive-sign,keygen,pack,index-verify-ok,index-verify-fail}.png`（5 张）。
- 未改：`rmtool/` 全部 Python、`tests/`、`workbench/src/` 其他文件、`workbench/CMakeLists.txt`、`third_party/`、`.github/`、顶层 `README.md`/`docs/ROADMAP.md`/`docs/TUTORIAL.md`/`docs/AUTHORING.md`、Relink 检出、其他 worktree/main worktree；未 push。

## 4. 验证

### 4.1 构建

```sh
cd /home/elite/Projects/MHGUXX-RM-Tools
TMPDIR=$PWD/.work/ui-release-complete/.work/tmp cmake -S .work/ui-release-complete/workbench -B .work/build-ui-complete -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
TMPDIR=$PWD/.work/ui-release-complete/.work/tmp cmake --build .work/build-ui-complete -j 12
```

→ `[2/2] Linking CXX executable rmworkbench`，成功（系统 SDL3 3.4.22；`main.cpp` 无 warning/error）。`workbench/CMakeLists.txt` 未改。

### 4.2 `--self-test`（worktree 根执行，绝对路径）

```sh
BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-complete/rmworkbench
RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink
PORTS=/home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src
TMPDIR=$PWD/.work/tmp $BIN --self-test --relink "$RELINK" --workspace "$RELINK/sdk/runtime-mod/examples" --rmtool-root "$PWD" --ports "$PORTS"
```

→ rc 0（`cryptography 51.0.1`；keygen/签名/index-verify 真实流程全部执行）：

```
workbench self-test OK: mods=23 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok
```

不带 `--ports` 同命令（rc 0，无 `ports=…` 段）：

```
workbench self-test OK: mods=23 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok
```

> 注：当前本地 Relink 检出 examples 扫描到 `mods=23`（前批证据为 21；本次未改 Relink，`git -C $RELINK status --short` 为空）；`--self-test` 全部通过。

`--self-test-authoring` / `--self-test-locale` / `--self-test-install`：

```
authoring self-test OK: mods=23 ready=21 templates=14 available=14 edges=2 problems=2
locale self-test OK: languages=2 preview=6 write=false
install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok
```

（`authoring` 的 `problems=2` 为当前上游 examples 既有数据问题，rc0，与本批无关。）

### 4.3 15-tab 冒烟

`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software $BIN --relink "$RELINK" --workspace "$RELINK/sdk/runtime-mod/examples" --rmtool-root "$ROOT" --select hello-f1 --tab N --frames 3`（`N=0..14`）与 15 个命名别名（`manifest/check/load-plan/audit/inspect/files/locales/builder/pack/catalog/ports/run/diagnostics/release/coexist`）全部 **rc 0**（30 次），stderr 为空（无 assertion/abort/segfault）；cwd 为空夹具，无新文件写出。

### 4.4 全量 Python 测试（未改 Python/测试）

```
TMPDIR=$PWD/.work/tmp env -u MHGUXX_RELINK python3 -B -m unittest discover -s tests
→ Ran 743 tests in 65.997s / OK (skipped=46)          # rc 0

MHGUXX_RELINK="$RELINK" TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests
→ Ran 743 tests in 71.231s / OK                        # rc 0（0 skipped）
```

计数：`git diff --name-only 203daa7 -- rmtool tests` 为空；`tests/test_*.py` 未改。

### 4.5 CLI 契约复核（真实 Relink / 真实夹具）

- `index-verify .work/shots/archive-sign-run/dist/index.json --sig <sig> --pub <pub>`：rc 0；人类输出 `index-verify: OK (ed25519 signature verified over the exact index bytes)`；JSON `ok=true`、`mode="index-verify"`、`index={sha256:37a97f6e…, size:383, count:1}`、`signature={path:…/index.json.sig, algorithm:"ed25519", verified:true}`、`errors:[]`、`warnings` 1 条边界提示。
- `index-verify .work/fixtures/iv-tampered/index.json --pub <pub>`（追加换行、默认 `.sig`）：rc 1；错误 `index signature mismatch: ed25519 signature mismatch for …/ed25519.pub`；`sha256 9291966b…`、`size 384`、`count 1`、`verified=false`；`warnings` 1 条。
- `index-verify <index> --json`（无 `--pub`）：rc 2、stdout 0 字节、stderr `rmtool: error: --pub PUBLIC.pem is required to verify an index signature`；`index-verify <missing>`：rc 2、stderr `rmtool: error: index not found: …`。
- `index-verify`（缺 `cryptography`）：CLI exit 2 并提示安装（既有 `test_index_verify`；本机 51.0.1 未触发）。
- `release <hello-f1> --report-only --json`：`checks.deps.order = ["hello-f1"]`；加 `--siblings .work/fixtures/siblings` → `["sib-peer","hello-f1"]`；`--siblings <missing>` → rc 2、stdout 0、stderr `rmtool: error: siblings directory not found: …`。
- `release <hello-f1> --out <fresh> --siblings .work/fixtures/siblings --relink … --json`（无 `--archive`）：rc 0；`mode="pack"`、`ok=true`、`archive={path:…/hello-f1-1.0.0.rmod, signed:false, verified:false}`、无 `bundle`/`index` 键、`deps.order=["sib-peer","hello-f1"]`；输出仅 `hello-f1-1.0.0.rmod`/`release.json`/`RELEASE.md`。
- 归档/签名/包：`release --archive --with-index --key K --pub P --siblings <fixture>` 产出 6 条目 `demo-complete.zip`（10610 B，sha256 `7244c857…`）、`.rmod` 2032 B `signed=true verified=true`、`index.json` 383 B、`index.json.sig` 97 B；`release.json` 含 `index.signature={path, alg:"ed25519", signed:true}`、`bundle.entries` 6 项、`deps.order=["sib-peer","hello-f1"]`（与 Workbench 断言一致）。
- 只打包未传归档专属字段由自检真实 CLI 成功断言（dummy `--key`/`--pub`/`--archive-name` + `--with-index` 留表单不传）；`--siblings` 缺失/只打包已有产物无 `--force` 在自检中走真实 CLI 失败路径；`--pub` 无 `--key`、`--report-only --with-index`、缺失私钥仍由既有 `archive_sign` 自检覆盖并通过。
- 只读：`index-verify` 前后 `archive-sign-run/dist` 文件清单+大小不变；`--verify-index`/`--verify-archive` 启动不写 cwd；`--release-keygen-demo` 仅写密钥目录（fixture `.work`）。

### 4.6 其他检查

- `git diff --check` 干净；worktree 仅 `workbench/src/main.cpp`、`workbench/README.md`、本证据 + 5 张 PNG 变更/新增；`rmtool/`、`tests/`、`workbench/src/` 其他文件、`workbench/CMakeLists.txt`、`.github/`、顶层文档未改；Relink 检出 `git status --short` 为空、examples 下无 `.work`。
- 不写 `/tmp`：`TMPDIR=$PWD/.work/tmp`；CLI 临时文件走 `tempfile`/`TMPDIR`；自检夹具/密钥在 `.work/workbench-selftest/` 后清理；截图夹具在 `.work/fixtures`/`.work/shots` 后清理；密钥样本仅在 `.work/fixtures`（gitignored）。

## 5. 限制与未验证

- **`--verify-archive` 仍不认证签名**：只校验 ZIP/CRC/安全条目/`SHA256SUMS`/`release.json`×`.rmod`×可选索引交叉一致；归档与索引签名仅格式检查并各自警告；不运行 `rmod_pack.py verify`/`rmod_check`。归档/内容身份仍用 `pack verify --ed25519-pub` / `install --index-sig --pub`；索引签名现在可直接用 `index-verify`（或本面板）。
- **`index-verify` 的边界**：只校验索引原始字节上的分离式 Ed25519 签名（`ed25519:<base64>`）与索引结构（format 1/mods 列表）；**不验证**归档签名、条目 SHA-256、归档内容或模组本身；不检查证书链/密钥信任（信任来自 pin 的 `--pub`）；不解析/校验条目字段完整性（交给 `install`/`index`/上游）；CLI 固定 warning 说明该边界。`--sig` 只支持单文件（默认 `<index>.sig`）；不自动从归档 ZIP 中提取 `index.json`/`.sig` 校验（需先解包或使用 `--with-index` 输出目录）。
- **`verified` 语义不变**：`release --with-index --key --pub` 用同一私钥签 `.rmod` 与 `index.json` 并用 `--pub` 验证归档；release 不单独验证 `index.json.sig`；结果卡 `verified=true` 仍表示“签名密钥对经归档验签”。索引签名本身的独立验证用本批 `校验索引签名`（或 `install --index-sig --pub`）。
- **密钥/覆盖/目录**：`生成密钥` 在 `.work`/手填目录写入真实私钥（`ed25519.key`，`0600`），是**真实密钥材料**；默认 `<workspace>/.work/keys/release`（工作区须可写；若工作区为 Relink 检出则被显式拒绝，建议用夹具/项目工作区；也可填其他本地目录）；工作台不读取/不显示/不记录密钥内容，仅路径进入输入框/内联/日志/自检摘要；密钥在归档之外、**切勿提交**；`pack keygen` 本身没有 `--force`/覆盖保护，工作台的前置拒绝只在 UI 层（直接 CLI `rmtool pack keygen` 仍会覆盖）；勾选 `覆盖已有密钥` 会不可恢复地替换旧密钥（先备份）；不生成 `.b64`/CI secrets 格式，不做密钥轮换/托管；`生成密钥` 不自动写入 Pack 页字段（Pack 页仍由 Pack 页 keygen/填写/main 参数预填；`Use Pack key` 只做 Pack→归档复制）；`--release-keygen-demo` 会真实写密钥（仅用于截图/QA，完成后清理）。
- **`--siblings`**：仅透传路径；不校验存在性（CLI 报错显示）；仅影响 deps 分析（顺序/警告/错误），不改变 `.rmod`/归档内容与校验；空字段不传；相对路径按 Workbench cwd；只读评审需要重跑（改 `--siblings` 后不会自动重评，点 `运行发布检查` 即可）。
- **只打包不归档**：`--with-index`/`--key`/`--pub`/`--archive-name` 在只打包模式不暴露、不传（值保留）；若需要“只打包 + `--with-index`/签名”请用 CLI 或勾选归档（CLI 本身允许 pack 模式带 `--with-index`/`--key`，本批未暴露该组合以保持范围）；`--out` 留空 = cwd `dist`；不生成 ZIP；已有产物要 `--force`；与归档动作互斥（切换会清掉另一动作的内联结果）。
- **同步执行**：keygen、只打包、归档（pack/verify/可选 index/sign+ZIP）、`index-verify`、`--verify-archive` 均在 UI 线程同步运行，无后台线程/进度条/取消；大模组/大归档/大索引/慢磁盘期间界面等待；未做性能/上限测试（`index.json` 为 383 B 夹具；`verify-index` 需读取整个 index 文件与签名/公钥）。
- **布局**：1360×860 中文 dark 验证；归档模式 4 行 + 内联/note 后评审区变矮（本批截图中摘要卡完整、`归档条目`/警告列表在评审区滚动查看；日志/内联/摘要另给出）；`校验索引签名` 展开且运行时 `dist` 区按 `min(394, max(336, avail_y*0.72))` 分配（失败卡+提示完整；评审区仍显示摘要卡与警告）；更小窗口/英文/浅色未单独截图（`tr()` 已覆盖新文案）；长路径输入框截断（tooltip/日志/命令回显完整）；归档模式新增一行后 `Index/Install/Author CI` 更需滚动。
- **平台/交互**：Linux 离屏构建 + 真实 CLI + 启动参数驱动截图；未在真实 Windows/macOS 桌面点击 `Use Pack key`/`生成密钥`/`仅打包发布`/`验证索引签名`/新文件·目录选择器（`SDL_ShowOpenFileDialog`/`SDL_ShowOpenFolderDialog` 沿用既有路径，未实机点击）；未新增 `-DRM_WB_QA` 注入脚本；剪贴板/输入法/键盘快捷键未针对新控件专项测试；`--release-keygen-demo`/`--release-use-pack-key-demo` 钩子仅用于截图/QA，正常桌面使用为按钮点击。
- **未实现/后续**：校验索引签名不自动填充归档运行产出的 `index.json`/`.sig`（需手填或 `--verify-index` 启动参数；可选后续）；`--verify-archive` 仍不认证签名；不暴露 `--with-index`+只打包组合；不做密钥备份/恢复/轮换向导；不做多索引批量校验/历史；不做超大归档进度/取消。
- **上游环境漂移**：当前本地 Relink examples 为 23 个模组（`authoring problems=2` 为上游既有数据）；本批未改 Relink；默认与 `MHGUXX_RELINK` 全量测试均 743 OK。

## 6. 文档更新与建议顶层文字

- 已直接更新 `workbench/README.md`：发布补全 blockquote（§1 全部功能）、启动参数表 12 行、运行示例（只打包/`--siblings`、keygen、Use Pack key、`--verify-index`）、`--self-test` 新 sub-bullet 与 token 列表、5 张截图说明、发布页/归档/校验限制与“发布补全（第十六批）”限制 bullet、Linux 端验证汇总。
- **未改**顶层 `README.md`/`docs/ROADMAP.md`/`docs/TUTORIAL.md`/`docs/CHANGELOG.md`/`docs/AUTHORING.md`（按任务约束，由 Lead 合并后同步）；建议文字如下（中文）：

**README.md（在第十五批条目后追加一条；并更新“后续计划”中已完成的发布项）**

> - **Workbench 发布补全（2026-12-31 第十六批，Linux 本地构建/自检/离屏截图验证；Linux/Windows CI 通过）**：① 全模式 `兄弟模组目录（--siblings）` 行（只读评审/归档/只打包均传；缺失目录显示 CLI exit 2 `siblings directory not found`）；② 互斥 `仅打包发布（不归档）` + 主按钮 `运行发布（不归档）` → `release <mod> [--out] [--siblings] [--force] --json`（无 `--archive`/`--with-index`/`--key`/`--pub`/`--archive-name`；只写 `.rmod`/`release.json`/`RELEASE.md`，不生成 ZIP/index；`仅打包（无发布 ZIP）` 胶囊 + 内联 `release pack OK … no release ZIP (pack only)` + 日志 `(pack-only, rc=…)`；已有产物无 `--force` → rc2 保留上次报告）；③ 归档模式第四行 `使用打包页密钥（Use Pack key）`（复制 Pack 页 key/pub 路径；空字段清空对应归档字段；仅路径）与 `生成密钥（pack keygen）`（`pack keygen --out` 到 `<workspace>/.work/keys/release`/手填目录；已有 `ed25519.key`/`.pub` 默认拒绝、勾选 `覆盖已有密钥` 才覆盖；拒绝 Relink 检出；填入 `--key`/`--pub`；内联/日志只显示路径 + 勿提交提示；不读取密钥内容；缺 `cryptography` 显示 CLI 错误+pip 提示）；④ 可折叠独立 `校验索引签名` 面板（索引/签名/公钥输入 + `…` + `使用打包页公钥` + `验证索引签名` → `rmtool index-verify <abs index> [--sig] --pub <abs pub> --json`；不传 `--relink`/MOD_DIR、只读不写；签名留空省略 `--sig` 验证默认 `<index>.sig`；空 pub 前置拒绝（=CLI exit 2 文案）；结果卡 `索引签名有效/失败` + `rc` + `索引 N 模组` + `ed25519 已验证/未验证` + `sha256/size/count/签名/公钥/警告/错误`；缺索引/参数错误显示 exit 2 错误行；不验证归档/内容）；`--self-test` 末尾追加 `release_pack=ok index_verify=ok`（在 `archive_sign=ok` 之后；旧 token 顺序不变；`cryptography` 缺失显式跳过 keygen/签名/index-verify 成功分支）；新启动参数 `--release-siblings`/`--release-pack-only`/`--release-pack-demo`/`--release-keygen-dir`/`--release-keygen-demo`/`--release-keygen-overwrite`/`--release-use-pack-key-demo`/`--verify-index`/`--index-verify-sig`/`--index-verify-pub`/`--pack-key`/`--pack-pub`；5 张 1360×860 截图；实测：`.work/build-ui-complete` 构建通过；`--self-test`（绝对 Relink examples + 绝对 `--ports`）→ `... find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok`（当前检出 `mods=23`；`cryptography 51.0.1`）；`--self-test-authoring` `mods=23 ready=21 … problems=2`（上游数据，rc0）、`--self-test-locale`、`--self-test-install` 通过；`--tab 0..14` + 15 命名别名冒烟 30 次 rc0；全量 `unittest discover -s tests` 默认 **743 tests OK（46 skipped）**、`MHGUXX_RELINK` **743 tests OK（0 skipped）**（未改 Python/测试）；`git diff --check` 干净；未改 Relink/其他 worktree、未 push。**限制**：`index-verify` 只验证索引签名+结构（不验证归档/条目/内容）；`--verify-archive` 仍不认证签名；`verified` 语义不变；keygen 覆盖保护为 UI 前置（不改变 CLI），密钥写入本地 `.work`/手填目录（真实私钥，勿提交；Relink 内拒绝）；`--with-index`/key/pub 仍仅归档模式（只打包不传）；全部同步无进度/取消；未真实 Windows/macOS 桌面点击新按钮/对话框（Linux 离屏 + 启动参数 + 真实 CLI）；证据 [`evidence/2026-12-31-workbench-release-complete.md`](2026-12-31-workbench-release-complete.md)。

- “后续计划”中“发布页 keygen UI/`Use Pack key`、`index-verify` 面板集成、`--siblings`/只打包不归档”改为已完成，保留“归档取消/进度条、超大归档性能”；“仍待做”同步移除这四项，保留“归档/校验/索引校验进度条/取消与性能、发布页自动预填 index-verify 路径”为可选后续。

**docs/ROADMAP.md（M4 发布/Workbench 段落后追加“第十六批 2026-12-31”小节）**

> - **Workbench 发布补全（2026-12-31 第十六批，已完成）**：`--siblings`（全模式第二行；只读评审/归档/只打包透传；缺失目录显示 CLI exit 2）；只打包不归档（`仅打包发布（不归档）` 互斥 + `运行发布（不归档）` → `release <mod> [--out] [--siblings] [--force] --json`，无 `--archive`/`--with-index`/`--key`/`--pub`/`--archive-name`，只写 `.rmod`/`release.json`/`RELEASE.md`；`仅打包（无发布 ZIP）` 胶囊/内联/日志）；归档第四行 `Use Pack key` + `生成密钥（pack keygen）`（默认 `<workspace>/.work/keys/release`；已有密钥默认拒绝、勾选 `覆盖已有密钥` 才覆盖；拒绝 Relink 检出；填 `--key`/`--pub`；只显示路径，勿提交）；独立 `校验索引签名` 面板（`rmtool index-verify <abs index> [--sig] --pub <abs pub> --json`；无 Relink/MOD_DIR、只读、不写文件；OK/失败卡 + 错误/警告 + 致命行；空 `--pub` 前置拒绝；默认 `<index>.sig` 派生）；`--self-test` 追加 `release_pack=ok index_verify=ok`（真实 CLI：只打包+`--siblings`、keygen/覆盖/Reflink 拒绝、Use Pack key 分支、签名归档+`--siblings`、index-verify OK/篡改/缺签名/非法/缺 pub/缺索引/只读、重扫清状态保留选项）；启动参数 12 个；5 张 1360×860 截图；证据 `evidence/2026-12-31-workbench-release-complete.md`。**剩余（非本批）**：`index-verify` 不验证归档/条目/内容（边界 warning）；`--verify-archive` 仍只做格式检查、不认证签名；`verified` 语义不变（release 不单独验证 `index.json.sig`）；只打包+`--with-index`/签名未在 UI 暴露（值保留不传）；keygen 覆盖保护为 UI 前置；同步无进度/取消；大归档/大索引性能未测；未真实 Windows/macOS 桌面点击；不自动预填归档产出的索引路径到 `校验索引签名`。

**docs/TUTORIAL.md（第 6 步/6.3.1 发布页表格行与限制段补充；6.4 可加 `index-verify` 现有段落旁注）**

> 第 6 步行：补充“归档模式另有 `兄弟模组目录（--siblings）` 与第四行 `使用打包页密钥（Use Pack key）`/`生成密钥（pack keygen）`（默认写 `<工作区>/.work/keys/release`，已有密钥默认拒绝、勾选 `覆盖已有密钥` 才覆盖；勿提交；需要 `cryptography`）；只打包不归档：勾选 `仅打包发布（不归档）` 后主按钮 `运行发布（不归档）` 运行 `release <mod> [--out] [--siblings] [--force] --json`（不传 `--archive`/`--with-index`/`--key`/`--pub`/`--archive-name`，只写 `.rmod`/`release.json`/`RELEASE.md`，不生成 ZIP/索引；`仅打包（无发布 ZIP）` 胶囊与日志 `(pack-only, rc=…)`）；独立 `校验索引签名` 面板：填 `index.json` 与必填 `--pub`（`--sig` 留空验证默认 `<index>.sig`）→ `验证索引签名` → 只读 `rmtool index-verify`，无需 Relink/模组、不写文件，OK/失败卡显示 `sha256/size/count/signature verified/warnings/errors`（只验证索引签名+结构，不验证归档/条目/内容）；`--siblings` 亦传入只读评审与归档/只打包，缺失目录会显示 exit 2 错误。”
> 限制段：补充“`index-verify` 与 `--verify-archive` 都不认证归档签名/内容（前者只验索引签名+结构，后者只验内部一致性）；`verified` 语义不变；keygen 覆盖保护为 Workbench 前置、直接 CLI 仍会覆盖；密钥在归档外、勿提交；校验/只打包/keygen 同步无进度/取消；未在真实 Windows/macOS 桌面点击新控件”。

**docs/CHANGELOG.md**

> - 2026-12-31：Workbench 发布补全——`--siblings` 行、只打包不归档（`release` 无 `--archive`）、`Use Pack key` + `生成密钥（pack keygen）`、独立 `校验索引签名` 面板（`rmtool index-verify`）；`--self-test` 追加 `release_pack=ok index_verify=ok`；5 张截图与证据；`rmtool/`/`tests/` 未改（743 tests）。

**docs/AUTHORING.md**：无需改动（本批未改 Python/CLI/JSON 契约；`release --siblings`/无 `--archive` 与 `index-verify` 已由 CLI 文档/既有证据覆盖）。

## 7. 收尾检查

- `git diff --check` 干净；worktree 内仅 `workbench/src/main.cpp`、`workbench/README.md`、`2026-12-31-workbench-release-complete.md` 与 5 张 `docs/evidence/2026-12-31-workbench-release-complete-*.png` 变更/新增；`.work/` 内夹具/截图/构建不提交（gitignored；本批完成后清理 `.work/fixtures`/`.work/shots` 与自检临时目录）。
- 未改 `rmtool/`/`tests/`/其他 worktree/main worktree/Relink 检出；未写 `/tmp`；未 push；提交在 `feat/release-complete`（SHA 见交付说明）。

## 合并后验证与 CI（2026-12-31）

- 合并 `feat/release-complete`（`1084e43` → merge `92c2632`，含 `203daa7`/`668091e`/`a462de9`）后重建 `.work/build-final`（Release + 系统 SDL3 3.4.22）：
  - `--self-test --ports`（绝对 Relink examples + 绝对 `--ports`）rc0：`mods=23 ... graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok`；
  - `--self-test-authoring`：`mods=23 ready=21 templates=14 available=14 edges=2 problems=2`（`load-plan` 语义：town + xianjue 模板；两新 helper 示例 id 匹配、缺源 DLL 不计入 load-plan 问题；源目录 `rmod_check` 各 1 个预期缺库）；
  - `--self-test-locale` `languages=2 preview=6 write=false`；`--self-test-install` `overlap=blocked overwrite=guarded backup=ok rollback=ok`。
- 全量 Python（未改 Python/测试）：默认 **743 tests OK（46 skipped）**；`MHGUXX_RELINK` 下 **743 OK（0 skipped）**（Relink `59585756`+，22 顶层/23 递归示例）；文档/示例相对链接 0 断链；`git diff --check` 干净。
- 合并冲突：仅 `workbench/README.md`（第十六批截图/说明 vs 上游 PR #83/#84 的 `--self-test-authoring mods=23` 行），保留两侧并更正为实测 `mods=23 ready=21 ... problems=2`。
- **Actions（公开仓库）**：见下方最新记录（`92c2632` 合并后运行）。

## 跨平台 CI 与 Windows 路径修复（`a9e94c5`，公开仓库 Actions）

- 合并后首次 CI（`c1bf988`）：Linux tests/Workbench 通过；**Windows Workbench** 在 `archive_sign` 之后的 `release_complete` 自检失败 `default keygen dir from workspace mismatch`。原因：自检纯断言用 POSIX 字符串比较 `fs::path` 结果（Windows 原生反斜杠；`/keys/x` 无盘符时非绝对路径）。
- 修复迭代（均仅改 `workbench/src/main.cpp` 自检断言/期望串，不改功能）：
  1. `963aa62`：纯断言改用 `generic_u8string()` + 平台绝对路径；
  2. `75b11ba`：`fresh` keygen 路径、`resolve_abs_path_field`/`derived_index_verify_sig`、keygen/command 期望改用 `format_command_line`；`--force` 负向断言简化；
  3. `a9e94c5`：命令回显中的**选中模组路径**（`state.mods[selected]` 是完整路径）在 Windows 含反斜杠会被 `quote_port_arg` 单引号包裹，期望串改为 `format_command_line({mod})`（pack-only 与签名归档两处）；并加失败时打印 expected/actual 的诊断（仅失败时 stderr）。
- 最终 CI（`a9e94c5`）：`RM tools tests` run **`52831991615`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；743 tests）；`RM Workbench build` run **`52831991652`** **ubuntu-latest + windows-latest 均 success**（含 `release_pack=ok index_verify=ok` 真实 keygen/签名/校验流程）。
- 说明：Windows 上 `quote_port_arg` 对含 `\` 的参数加单引号；`--self-test` 纯断言比较路径需用 generic/native 一致形式；真实功能（归档/只打包/密钥/index-verify）在 Linux 离屏与 Windows CI 自检均通过；仍未真实 Windows/macOS 桌面点击新按钮/对话框。
