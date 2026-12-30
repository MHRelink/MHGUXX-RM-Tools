# RM Workbench 发布页：`--with-index` 索引 + `--key`/`--pub` Ed25519 签名（2026-12-31）

> 触发：`rmtool release` 已支持 `--with-index`（生成 `<out>/index.json`，配 `--key` 时签署为 `<out>/index.json.sig`，并进入 `archive` 的 `index`/`bundle` 记录与 `--verify-archive` 的 `index` 信息）以及 `--key`/`--pub` Ed25519 归档签名/验签，但 Workbench 发布页的归档流程仍只暴露 `--archive`/`--archive-name`/`--out`/`--force`，结果卡也不显示索引/签名状态。本批在独立 worktree `.work/ui-release-sign`（分支 `feat/release-sign`，基 `main = 3a69278`，任务 `task-79`）完成；**只改 `workbench/src/main.cpp`、`workbench/README.md`、新增证据/截图**，不改 Python `rmtool/`、`tests/`、CLI/JSON 契约、`--tab` 0..14 映射、Relink 检出或其他 worktree；不 push；不写 `/tmp`（`TMPDIR` 指向 worktree `.work/tmp`）。旧 `--self-test` token/顺序保持不变，仅在 `archive=ok` 后追加 `archive_sign=ok`。

## 1. 交付内容

### 1.1 发布页归档流：`--with-index` + `--key` / `--pub`（`workbench/src/main.cpp`）

- **勾选 `打包发布归档（--archive）` 后新增第三行**（`--report-only` 评审 / 未勾选归档时整行不显示，默认页面布局不变）：
  - `生成索引并签名（--with-index）` 复选框（`state.release_archive_with_index`）。tooltip 说明：传 `--with-index` 让上游 `pack index` 生成 `<out>/index.json`；同时设置 `--key` 时用同一私钥把索引签署为 `<out>/index.json.sig`；仅打包模式可用，`--report-only` 不传（自动检查始终只读）；ZIP 会包含 `index.json`（签名时含 `index.json.sig`）。
  - `签名私钥（--key）` 输入框（占位 `ed25519.key PEM`）+ `…` 文件选择（`DialogTarget::ReleaseArchiveKey`，`SDL_ShowOpenFileDialog`）。路径原样/去空白后传给 CLI（相对路径按 Workbench 工作目录解析）；**只传路径**：不读取、不显示、不复制、不写入日志/摘要/剪贴板私钥内容。
  - `验签公钥（--pub）` 输入框（占位 `ed25519.pub PEM`）+ `…` 文件选择（`DialogTarget::ReleaseArchivePub`）。
  - 行尾紧凑状态（余宽不足时省略，tooltip 仍说明）：`签名 + 验签`（`--key`+`--pub`）、`仅 --key（未验签）`（琥珀色）、`缺少 --key`（红色，只填了 `--pub`）、`未签名`（均空）。`--key` 不要求 `--with-index`：不勾选 `--with-index` 时只签署 `.rmod`（CLI 契约，状态/提示说明）；`--with-index` 不要求 `--key`：允许生成未签名索引。
  - 未新增「Use Pack key」按钮与 keygen UI：私钥/公钥需用「打包」页 `Keygen (ed25519)`/`rmtool pack keygen`（或 `rmtool ci keys`）生成后填写/选择；签名/验签需要 Python `cryptography`（本机 `51.0.1`；缺失时 CLI 报错显示，与 Pack/Index 区块一致）。
- **校验与禁用态**（`release_sign_options_check`；与 CLI 前置校验一致）：
  - `--pub` 无 `--key`：行尾红色 `缺少 --key`；点击 `运行发布归档` 时在启动 CLI 前拒绝，内联红字 `release archive failed: --pub requires --key: provide the private key used to sign the archive`、日志 `[release] release archive failed: --pub requires --key…`，不创建 `--out`、不写任何文件；上一次评审/归档报告保留（与既有归档选项错误路径一致）。自检另用真实 CLI 断言同组合 exit 2、无 JSON、无输出。
  - `--key` 无 `--pub`：**不是错误**；CLI 仍签名（`archive.signed=true, verified=false`；勾选 `--with-index` 时索引也签名 `index.json.sig`，但 `verified=false`）并在 `warnings` 追加 `signature not independently verified: the archive is signed with --key but no --pub was given`。UI：行尾琥珀色 `仅 --key（未验签）`；结果卡在索引行下方显式显示 `警告: signature not independently verified: …`（无需滚动评审区即可见）；Warnings 列表照常列出；日志追加 `[release] warning: …`；`Copy summary` 的 warnings 列表同样包含。
  - `--report-only` + `--archive`/`--with-index`：纯辅助与 CLI 均拒绝（`--archive requires pack mode…` / `--with-index requires pack mode: it cannot be combined with --report-only`）；UI 自动评审与 `运行发布检查` 始终只读，不传归档/索引/签名参数；勾选 `--with-index` 后切回未勾选 `--archive` 只运行 `--report-only`（可编辑值保留）。
  - 缺失/非法私钥、缺失公钥、公钥不匹配（`verify: error: ed25519 signature mismatch`）、索引生成/签名失败由真实 CLI 报错：exit 1 + 有效 JSON 时报告进入评审区（`ok=false`、errors、`bundle: null`、`index` 可能为 null/失败记录）并显示失败原因；exit 2 + 无 JSON（如 `private key not found: …`、`pack failed (exit 1): … Unable to load PEM…`）保留上一次报告并在归档行显示 `release archive failed (rc=2): rmtool: error: …`。
- **结果卡 / 内联结果 / 日志 / `Copy summary`**（`parse_release_index_summary` + 卡片渲染）：
  - 胶囊：`索引 N 模组`；已签名时追加 `ed25519 已签名`（绿，`verified=true`）或 `ed25519 未验签`（琥珀，`signed=true, verified=false`）；`--with-index` 请求但 `index=null` 时显示红色 `索引未生成`；并保留 `ZIP N 条目`、错误/警告计数等既有胶囊。
  - 摘要行：`归档: <rmod> (<size> bytes) · sha256 … · signed=… verified=…`（既有）→ 新增 `索引: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`（未签名：`signed=false, verified=false`；`index=null`：`未生成`；失败记录含 `returncode=N`）；`发布归档: …` 与 `归档条目 (6): RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, index.json, index.json.sig, release.json · manifest SHA256SUMS (sha256 …)`（保留既有 bundle 摘要，条目中可见 `index.json`/`index.json.sig`）；`警告: signature not independently verified…` 显式行；Warnings 列表照常。
  - 内联绿色结果行追加索引摘要：`release archive OK: <zip> (10462 bytes, 6 entries, sha256 …) · index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`；未请求 `--with-index` 时与旧文案逐字一致（4 条目）。
  - 日志：`[release] <mod>: READY|NOT READY (pack+archive, rc=N)`、`[release] bundle: …`、新增 `[release] index: <path> (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`、`[release] warning: …`（所有 CLI warnings：audit 风险、key-without-pub、多归档索引提示）、失败时既有 `[release] error: …`，以及命令回显（含 `--with-index`/`--key <路径>`/`--pub <路径>`）。
  - `Copy summary`（report-only 与普通 `--archive` 不变）：`--with-index` 报告在 bundle 行后追加 `index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`、`index path: <abs>`、`index signature: <abs> (ed25519, signed=true, verified=true)`；未签名只有 `index:` + `index path:`；warnings 中已有未验签提示。
- **`校验发布归档（--verify-archive）` 面板**：保留只读校验与全部既有内容；新增 `索引 N 模组` 胶囊、已签名时 `索引已签名（仅格式检查）`（琥珀）胶囊；`模组/.rmod/索引` 行改为 `索引: index.json (1 mods, signed=true, ed25519, signature=index.json.sig, format-only)`（无索引仍 `无`；未签名 `signed=false`）；两条签名字段警告照常显示；底部提示更新为“归档签名与可选的索引签名（index.json.sig）均仅做格式检查，不认证 Ed25519 签名”。
- **启动参数**（`--help` 已列出）：新增 `--archive-with-index`、`--archive-key FILE`、`--archive-pub FILE`（预填并勾选 `打包发布归档`，本身不运行、不写文件；探索/截图形如 `--archive-name NAME`）；与 `--release-archive-demo` 组合时按当前选项真实运行一次归档（`--release-archive-demo` 仍自动打开发布页；单独预填参数不自动切页）。`--archive-name` 行为不变。
- **状态与清理**：`AppState` 新增 `release_archive_with_index`、`release_archive_key`、`release_archive_pub`（可编辑选项，跨模组/工作区重扫保留；仅内存，不落盘/不写配置）；`reset_release` 除既有归档/校验/评审结果外不清理这些选项；`run_release_review` 仍清空归档内联状态并回到 report-only。**修复**：`--release-archive-demo` 在启动首帧前因选项错误失败（如只填 `--pub`）时，首帧自动只读评审会保留其归档失败内联行/日志（快照恢复），不会把错误吞掉；成功/CLI 失败路径因 `release_mod` 已设置本就不触发自动评审。`--with-index`/`--key`/`--pub` 只由归档动作（及 `--release-archive-demo`）传给 CLI；自动/手动只读评审永不传。
- **纯辅助**（`namespace` 内、无 ImGui/SDL 状态）：`ReleaseIndexSummary`、`ReleaseSignCheck`、`release_sign_options_check(report_only, archive, with_index, archive_name, key, pub)`、`build_release_args(...)`（新增默认参数 `with_index=false, key={}, pub={}`；report-only/普通归档旧调用逐字不变；顺序 `--archive [--with-index] [--archive-name] [--out] [--key] [--pub] --force --json`）、`parse_release_index_summary`、`index_status_detail`、`index_summary_line`、`release_index_log_line`、`verify_index_summary_line`、`release_archive_ok_log_line(bundle, index = {})`、`parse_verify_archive_report`（扩展 `index_file`/`index_alg`/`index_signature_file`）、`release_path_basename`。
- **`verified` 语义（重要）**：`release --with-index --key --pub` 用同一私钥签署 `.rmod` 与 `index.json`，并用 `--pub` 验证归档；CLI **不单独验证 `index.json.sig`**。因此结果卡索引行的 `verified=true` 表示“签名所用密钥对已通过归档验签（`--pub` 提供且匹配，`archive.verified=true`）”；`--key` 无 `--pub` 时为 `signed=true, verified=false` 并附 CLI 未验签警告。索引签名本身的密码学验证请用 `rmtool install <index> <id> --index-sig index.json.sig --pub <PUBLIC.pem>`（或 `pack verify … --ed25519-pub` 验证 `.rmod`）。`--verify-archive` 对归档/索引签名均只做格式检查，不认证签名。

### 1.2 纯辅助 + `--self-test`（`archive_sign=ok`）

- `self_test_release_archive_sign_pure`：`release_sign_options_check`（`--report-only`+`--with-index`/`--archive` 拒绝、`--pub` 无 `--key` 拒绝、`--key` 无 `--pub` 警告、report-only 忽略签名选项、孤立 `--archive-name`、未签名 `--with-index` 允许）；`build_release_args`（旧 report-only/普通归档 argv 不变；`--archive --with-index --key --pub`、含 `--archive-name`/`--out`/`--force`、未签名 `--with-index`、仅 `--key`、仅 `--pub` 组合与空白裁剪；report-only 不含打包/索引 flag）；`parse_release_index_summary`（已签名+verified、key 无 pub（signed=true/verified=false）、未签名（signature null）、`index=null`、失败 `returncode=1/count=0`、report/plain archive 无 index）；`index_summary_line`/`release_index_log_line`/`release_archive_ok_log_line`（带/不带 index）；`parse_verify_archive_report` + `verify_index_summary_line`（签名索引 format-only、未签名、无索引、验证报告补 `ed25519`）。
- `self_test_release_archive_sign`（真实 CLI，`.work/workbench-selftest/` 内；全部清理；不写 `/tmp`）：
  1. 用 `rmwb::run_rmtool(..., {"pack", "keygen", "--out", <selftest>/release-sign-keys, "--relink", <relink>}, ...)` 生成一次性 Ed25519 密钥对（`ed25519.key`/`ed25519.pub`；`cryptography` 缺失时 keygen 报 `cryptography`，显式打印 `self-test: archive_sign: Python 'cryptography' unavailable; skipping signed archive/index checks and testing unsigned --with-index only` 并只跑未签名索引流程；本机 `cryptography 51.0.1`，签名流程实际执行；CI `workbench.yml` 已安装 `cryptography`）。
  2. 未签名 `--with-index` 归档（`release-sign-unsigned-out`）：`ok=true`、rc0、`bundle` 5 条目含 `index.json` 不含 `index.json.sig`、`archive signed=false/verified=false`、`index` 记录 `count=1`/`returncode=0`/`signature=null`、`index.json` 存在且无 `index.json.sig`、内联/日志/Copy summary 含 `signed=false, verified=false`、无未验签警告。
  3. UI 前置校验 + 真实 CLI 致命组合（`release-sign-invalid-out` 不创建/不写文件）：UI 只填 `--pub` → `run_release_archive` 返回 false、错误/日志含 `--pub requires --key`、exit code 保持 `-1`、保留上次 pack 报告；真实 CLI `--archive --with-index --pub …` → exit 2、错误 `--pub requires --key: provide the private key used to sign the archive`；`--report-only --with-index` → exit 2、`--with-index requires pack mode: it cannot be combined with --report-only`；缺失私钥 `--key <missing> --pub …` → exit 2、`private key not found`；三者均无输出目录/文件。
  4. 已签名 `--with-index --key --pub` 归档（`release-sign-out`，`selftest-signed.zip`）：`ok=true`、rc0；`bundle` 6 条目含 `index.json`/`index.json.sig` 与 4 个发布产物；`archive signed=true/verified=true`；`index` 记录 `path`/`count=1`/`returncode=0`/`signature={path: …/index.json.sig, alg: ed25519, signed: true}`、`entry_files=[hello-f1-1.0.0.rmod]`；`index.json`、`index.json.sig` 存在；内联行含 `6 entries` + `index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`；日志含 `[release] index: …`、命令回显含 `--with-index --key … --pub …`；`Copy summary` 含 index/index path/index signature 行且 `bundle entries` 含 `index.json, index.json.sig`；**私钥内容（`PRIVATE KEY` 与 PEM 正文行）不出现在 state.log / 内联行 / Copy summary**（日志只出现 `--key <路径>`，与 `--sign-key` 一致）。
  5. `--verify-archive` 校验签名索引归档：`ok=true`、rc0、`bundle` 6 条目、`mod`/`.rmod` 与归档报告一致、`index={file:"index.json",count:1,signed:true,signature:"index.json.sig"}`、`errors=[]`、`warnings=2`（归档签名仅清单校验提示 + 索引签名仅格式提示）、`archive signed=true/verified=true`、日志 `[verify-archive] verify-archive OK: …`。
  6. `--key` 无 `--pub`（`release-sign-nopub-out`，`selftest-signed-nopub.zip`）：`ok=true`、rc0；`archive signed=true/verified=false`；`index signed=true/ed25519/verified=false`、`index.json.sig` 存在且 bundle 6 条目；`warnings` 含 `signature not independently verified: the archive is signed with --key but no --pub was given`；内联行 `verified=false`；日志含 `[release] warning: signature not independently verified…`；`Copy summary` 含该 warning 与 `verified=false`；无密钥内容泄漏。
  7. 工作区重扫 `scan_mods`：归档/校验/评审结果清空（`*_ran=false`、result 非对象、error/log 空、exit -1、`release_verify_open=false`），可编辑选项保留（`keep-sign.zip`、`--with-index=true`、`--key`/`--pub` 路径、`--out`、校验路径）；清理全部夹具/密钥并恢复 examples 选择。
- 输出末尾：`... graph=ok find=ok archive=ok archive_sign=ok`（旧 token/顺序不变；`archive_sign=ok` 在 `archive=ok` 之后）；`--self-test` 帮助文案更新为 `release review/archive/verify/index/sign`。

### 1.3 截图（4 张 1360×860，中文 dark，Linux 离屏 + 系统 SDL3；默认非 QA 构建 + 启动参数）

夹具（worktree `.work/` 内，gitignored，不提交；完成后已清理）：
- `.work/fixtures/ws/hello-f1`：`$RELINK/sdk/runtime-mod/examples/hello-f1` 的临时副本（真实 Relink 全程只读）。
- `.work/fixtures/keys/ed25519.{key,pub}`：`rmtool pack keygen --out .work/fixtures/keys` 生成的一次性测试密钥（不提交；截图用后清理）。
- 截图 cwd：`.work/shots/{sign-run,nopub-run,invalid-run,verify-run}`；归档输出写进各自 `dist/`（`--out` 默认 `dist` 相对 cwd）。

| 文件（`docs/evidence/`） | 命令要点 | 内容 |
| --- | --- | --- |
| `2026-12-31-workbench-release-sign.png` | cwd=`sign-run`：`--relink $RELINK --workspace .work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --archive-name demo-signed.zip --archive-with-index --archive-key $ROOT/.work/fixtures/keys/ed25519.key --archive-pub $ROOT/.work/fixtures/keys/ed25519.pub --release-archive-demo --frames 8 --screenshot sign.bmp` | 归档第三行：`生成索引并签名（--with-index）` 已勾选、`签名私钥（--key）`/`验签公钥（--pub）` 已填（长路径在输入框内截断，tooltip 显示完整路径）、行尾 `签名 + 验签`；绿色内联 `release archive OK: …/demo-signed.zip (10462 bytes, 6 entries, sha256 0b14d6…34bbab) · index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`；摘要胶囊 `发布就绪 / 风险: 中 / 已生成归档 / ZIP 6 条目 / 索引 1 模组 / ed25519 已签名 / 1 警告`、`ok=true mode=pack rc=0`；`归档: …/hello-f1-1.0.0.rmod (2032 bytes) · sha256 1df3df…b9d23 · signed=true verified=true`、`索引: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`、`发布归档: …/demo-signed.zip (10462 bytes, 6 条目) · sha256 0b14d6…`、`归档条目 (6): RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, index.json, index.json.sig, release.json · manifest SHA256SUMS (sha256 64d215…94deb)`；下方 `校验发布归档` 折叠行 + Index/Install 区；日志 7 行含 `[release] bundle:`、`[release] index: … (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`、`[release] warning: audit: risk=medium…`、`[release] command: release … --archive --with-index --archive-name demo-signed.zip --key … --pub …` |
| `2026-12-31-workbench-release-verify-signed.png` | cwd=`verify-run`：`--relink $RELINK --workspace .work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --verify-archive $ROOT/.work/shots/sign-run/dist/demo-signed.zip --frames 8 --screenshot verify.bmp` | 默认只读评审（`发布就绪 / 仅报告 / 1 警告`；`打包发布归档` 未勾选、无归档第三行）；`校验发布归档` 已展开：胶囊 `归档校验通过 / rc=0 / 6 条目 / 索引 1 模组 / 索引已签名（仅格式检查）`、`mode=verify-archive`；归档行 + `sha256 0b14d6… · 10462 字节 · 6 条目 · manifest SHA256SUMS`、`条目 (6): … index.json, index.json.sig …`；`模组: hello-f1 1.0.0 | .rmod: hello-f1-1.0.0.rmod (2032 字节) sha256 1df3df… signed=true verified=true | 索引: index.json (1 mods, signed=true, ed25519, signature=index.json.sig, format-only)`；`警告 (2)`：`archive is signed (ed25519); --verify-archive checks the manifest only, not the signature (extract the .rmod and run 'rmtool pack verify <rmod> --ed25519-pub <PUBLIC.pem>')`、`index signature (index.json.sig) is checked for format only; verify it with 'rmtool install <index.json> <id> --index-sig index.json.sig --pub <PUBLIC.pem>'`；底部只读/不认证归档与索引签名提示；日志 `[verify-archive] verify-archive OK: … (10462 bytes, 6 entries, sha256 0b14d6…)` + 命令（无 MOD_DIR） |
| `2026-12-31-workbench-release-sign-warning.png` | cwd=`nopub-run`：`--relink $RELINK --workspace .work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --archive-name demo-nopub.zip --archive-with-index --archive-key $ROOT/.work/fixtures/keys/ed25519.key --release-archive-demo --frames 8 --screenshot nopub.bmp`（**不传 `--archive-pub`**） | 仅 `--key`：行尾琥珀 `仅 --key（未验签）`；绿色内联 `release archive OK: …/demo-nopub.zip (10677 bytes, 6 entries, sha256 45595f…672b37) · index: index.json (1 mods, signed=true, ed25519, verified=false, signature=index.json.sig)`；胶囊 `ZIP 6 条目 / 索引 1 模组 / ed25519 未验签（琥珀）/ 2 警告`；`归档 … signed=true verified=false`、`索引: index.json (1 mods, signed=true, ed25519, verified=false, signature=index.json.sig)`、`归档条目 (6): … index.json, index.json.sig …`；索引行下方琥珀 `警告: signature not independently verified: the archive is signed with --key but no --pub was given`；`警告 (2)` 标题（评审区滚动可见完整两条）；日志 8 行含 `[release] warning: audit…`、`[release] warning: signature not independently verified…` |
| `2026-12-31-workbench-release-sign-invalid.png` | cwd=`invalid-run`：`--relink $RELINK --workspace .work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --archive-with-index --archive-pub $ROOT/.work/fixtures/keys/ed25519.pub --release-archive-demo --frames 8 --screenshot invalid.bmp`（**只传 `--archive-pub`、不传 `--archive-key`**） | 选项校验/错误态：`生成索引并签名` 已勾选、私钥空、公钥已填、行尾红色 `缺少 --key`；内联红字 `release archive failed: --pub requires --key: provide the private key used to sign the archive`（未启动 CLI、未写文件，`dist/` 不存在）；评审区保留 report-only 报告（`发布就绪 / 风险: 中 / 仅报告 / 1 警告`、`ok=true mode=report rc=0`）；日志 4 行含 `[release] release archive failed: --pub requires --key: provide the private key used to sign the archive` + `[release] hello-f1: READY (report-only, rc=0)` |

截图在 worktree `.work/shots/` 生成（已 gitignore）；仅 4 张 PNG 复制进 `docs/evidence/` 入库。签名归档产物：`demo-signed.zip` 10462 B（6 条目）、`hello-f1-1.0.0.rmod` 2032 B、`index.json` 383 B、`index.json.sig` 97 B、`release.json` 4024 B、`RELEASE.md` 3464 B；`demo-nopub.zip` 10677 B（6 条目）。

命令（在 worktree 根执行；`ROOT=$PWD`、`RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`、`BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-sign/rmworkbench`）：

```sh
# 夹具 + 一次性密钥（不提交）
mkdir -p .work/fixtures/ws
cp -r "$RELINK/sdk/runtime-mod/examples/hello-f1" .work/fixtures/ws/hello-f1
TMPDIR=$PWD/.work/tmp MHGUXX_RELINK="$RELINK" python3 -B -m rmtool pack keygen --out .work/fixtures/keys
# 1) 签名+索引归档
mkdir -p .work/shots/sign-run && (cd .work/shots/sign-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" \
  --select hello-f1 --tab release --archive-name demo-signed.zip --archive-with-index \
  --archive-key "$ROOT/.work/fixtures/keys/ed25519.key" --archive-pub "$ROOT/.work/fixtures/keys/ed25519.pub" \
  --release-archive-demo --frames 8 --screenshot "$ROOT/.work/shots/sign.bmp")
# 2) 只读校验签名索引归档
mkdir -p .work/shots/verify-run && (cd .work/shots/verify-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" \
  --select hello-f1 --tab release --verify-archive "$ROOT/.work/shots/sign-run/dist/demo-signed.zip" \
  --frames 8 --screenshot "$ROOT/.work/shots/verify.bmp")
# 3) 仅 --key（未验签警告）
mkdir -p .work/shots/nopub-run && (cd .work/shots/nopub-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" \
  --select hello-f1 --tab release --archive-name demo-nopub.zip --archive-with-index \
  --archive-key "$ROOT/.work/fixtures/keys/ed25519.key" --release-archive-demo \
  --frames 8 --screenshot "$ROOT/.work/shots/nopub.bmp")
# 4) 仅 --pub（缺少 --key 校验错误）
mkdir -p .work/shots/invalid-run && (cd .work/shots/invalid-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" \
  --select hello-f1 --tab release --archive-with-index \
  --archive-pub "$ROOT/.work/fixtures/keys/ed25519.pub" --release-archive-demo \
  --frames 8 --screenshot "$ROOT/.work/shots/invalid.bmp")
# BMP → PNG（PIL 13.0.0）后复制为 docs/evidence/2026-12-31-workbench-release-*.png
```

## 2. 改动文件

- 修改：`workbench/src/main.cpp`（`AppState` 新增 `release_archive_with_index`/`release_archive_key`/`release_archive_pub`；`DialogTarget::ReleaseArchiveKey/ReleaseArchivePub` + `apply_selection`；纯辅助 `ReleaseIndexSummary`/`ReleaseSignCheck`/`release_sign_options_check`/扩参 `build_release_args`/`parse_release_index_summary`/`index_status_detail`/`index_summary_line`/`release_index_log_line`/`verify_index_summary_line`/扩参 `release_archive_ok_log_line`/`parse_verify_archive_report` 索引字段/`release_path_basename`；`run_release_archive` 校验/argv/索引解析/warnings 日志/内联/Copy summary；`release_summary` 追加 index 行；`draw_release_tab` 第三行 + 状态 + 布局常量 + 结果卡片索引胶囊/行/未验签警告/自动评审保留启动失败内联；`draw_release_verify_section` 索引胶囊/摘要/提示；`print_usage`；启动参数 `--archive-with-index`/`--archive-key`/`--archive-pub`；`self_test_release_archive_sign_pure`/`self_test_release_archive_sign` + 末尾 `archive_sign=ok`）。
- 文档：`workbench/README.md`（发布页索引/签名功能、启动参数表、自检说明/ token、截图/运行/不写文件说明、已知限制、第十五批验证汇总）；新增 `docs/evidence/2026-12-31-workbench-release-sign.md` 与 4 张 PNG。
- 未改：`rmtool/` 全部 Python、`tests/`、`workbench/src/` 其他文件、`workbench/CMakeLists.txt`、`third_party/`、`.github/`、顶层 `README.md`/`docs/ROADMAP.md`/`docs/TUTORIAL.md`/`docs/AUTHORING.md`、Relink 检出、其他 worktree/main worktree；未 push。

## 3. 验证

### 3.1 构建

```
cd /home/elite/Projects/MHGUXX-RM-Tools
TMPDIR=$PWD/.work/ui-release-sign/.work/tmp cmake -S .work/ui-release-sign/workbench -B .work/build-ui-sign -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
TMPDIR=$PWD/.work/ui-release-sign/.work/tmp cmake --build .work/build-ui-sign -j 12
```

→ `[2/2] Linking CXX executable rmworkbench`，成功（系统 SDL3 3.4.22；`main.cpp` 无 warning/error）。`workbench/CMakeLists.txt` 未改。

### 3.2 `--self-test`（worktree 根执行，绝对路径）

```
BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-sign/rmworkbench
RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink
PORTS=/home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src
TMPDIR=$PWD/.work/tmp $BIN --self-test \
  --relink "$RELINK" --workspace "$RELINK/sdk/runtime-mod/examples" \
  --rmtool-root "$PWD" --ports "$PORTS"
```

→ rc 0（约 19 s；`cryptography 51.0.1` 可用，签名/验签真实流程已执行）：

```
workbench self-test OK: mods=21 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok
```

不带 `--ports` 同命令：`... graph=ok find=ok archive=ok archive_sign=ok`（无 `ports=…` 段），rc 0。

> 注：当前本地 Relink 检出已推进到 `db0a41be`（新增上游 `sdk/runtime-mod/examples/xianjue-fx`，examples 共 21 个模组），因此 `mods=21`（上一批证据为 20）；`--self-test` 全部通过。

`--self-test-authoring` / `--self-test-locale` / `--self-test-install`：

```
authoring self-test OK: mods=21 ready=19 templates=14 available=14 edges=2 problems=2
locale self-test OK: languages=2 preview=6 write=false
install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok
```

（`authoring` 的 `problems=2` 为当前上游 `examples/town` 既有未构建 native 库/id 与目录名不一致 + 新增 `xianjue-fx` 示例的既有数据问题，rc0，与本批无关；上一批证据为 `problems=1`。）

### 3.3 15-tab 冒烟

`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software $BIN --relink "$RELINK" --workspace "$RELINK/sdk/runtime-mod/examples" --rmtool-root "$ROOT" --select hello-f1 --tab N --frames 3`（`N=0..14`）与 15 个命名别名（`manifest/check/load-plan/audit/inspect/files/locales/builder/pack/catalog/ports/run/diagnostics/release/coexist`）全部 **rc 0**（30 次），stderr 无 assertion/abort/segfault。另验证默认发布页（无归档选项，`--tab release --select hello-f1`）布局不变：仍显示只读评审摘要 + `校验发布归档` 标题行 + Index/Install/Author CI 区块，不出现归档第三行、不写文件。

### 3.4 全量 Python 测试（未改 Python/测试）

```
TMPDIR=$PWD/.work/tmp env -u MHGUXX_RELINK python3 -B -m unittest discover -s tests
→ Ran 727 tests in 65.412s / OK (skipped=46)          # rc 0

MHGUXX_RELINK="$RELINK" TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests
→ Ran 727 tests in 70.845s / FAILED (failures=1)      # 见下
```

- 默认运行与基线预期一致：**727 tests OK（46 skipped）**。
- 带 `MHGUXX_RELINK` 的本地真实检出运行：**727 tests 全部执行，726 通过、1 失败**，失败为 `tests/test_coexist.py::RealCheckoutCoexistTest::test_real_examples_are_rm_only`：当前上游 Relink 检出（`db0a41be`，新增 `examples/xianjue-fx`）在 `sdk/runtime-mod/examples/xianjue-fx/examples/` 下又包含一个带 `mod.ini` 的嵌套 `examples` 目录，`coexist.scan(examples)` 返回 `rm.dirs = [examples, examples/xianjue-fx/examples]`，而测试断言只有 `[examples]`。`git diff --name-only 3a69278 -- rmtool tests` 为空（本批未改任何 Python/测试），该失败为**当前 Relink 检出数据漂移**导致、与 Workbench 改动无关；未修改 Relink/测试来规避。基线承诺的 `MHGUXX_RELINK 727 OK/0 skipped` 在上一版 Relink examples（20 模组、无 `xianjue-fx/examples`）下成立；当前检出下该断言不成立，需由 Relink/测试侧后续处理（本批范围外，已在交付说明中上报 Lead）。
- 计数：`tests/test_*.py` 共 727 个 `test_` 函数，未新增/删除/修改测试。

### 3.5 CLI 契约复核（真实 Relink，与 Workbench 断言一致）

- `release <hello-f1> --archive --with-index --key K --pub P --out <sign-run>/dist`：rc 0，`ok=true`，`mode=pack`；`archive={size:2032, sha256:1df3df7c48c308eae5ba2dd412bb244405b21c6fc31a1bb29a378a86894b9d23, signed:true, verified:true}`；`index={path: …/index.json, count:1, returncode:0, signature:{path: …/index.json.sig, alg:"ed25519", signed:true}}`；`bundle={name:"demo-signed.zip", size:10462, sha256:"0b14d61fc77a724ae47baf58872b97f599b6de123766401a29a78df7e734bbab", entries:["RELEASE.md","SHA256SUMS","hello-f1-1.0.0.rmod","index.json","index.json.sig","release.json"], manifest:"SHA256SUMS", manifest_sha256:"64d215ff10fa307bab10cba1e4207bd985ec5a3218c21e850bdc37a5be494deb"}`；`warnings` 仅 audit medium。
- `release --verify-archive …/demo-signed.zip --json`：rc 0；`ok=true`、`mode="verify-archive"`、`mod={id:"hello-f1",version:"1.0.0"}`、`archive={file:"hello-f1-1.0.0.rmod", sha256:1df3df…, size:2032, signed:true, verified:true}`、`index={file:"index.json", count:1, signed:true, signature:"index.json.sig"}`、`errors:[]`、`warnings` 2 条（归档签名仅清单检查 + 索引签名仅格式检查）、`bundle` 6 条目且 sha256 与归档报告一致。
- `--key` 无 `--pub`（`--archive --with-index --key K`）：rc 0；`archive={signed:true, verified:false}`；`index.signature={path:…, alg:"ed25519", signed:true}`；`warnings` 含 `signature not independently verified: the archive is signed with --key but no --pub was given`；bundle 6 条目。
- 未签名 `--with-index`（`--archive --with-index`）：rc 0；`archive={signed:false, verified:false}`；`index.signature=null`；bundle 5 条目（含 `index.json`、无 `index.json.sig`）；`index.json.sig` 不存在。
- `--archive --key K --pub P`（不勾选 `--with-index`）：rc 0；`archive signed=true/verified=true`；无 `index` 键；bundle 4 条目；verify-archive 也为 4 条目、`index:null`。
- `--pub` 无 `--key`：rc 2、stdout 0 字节、stderr `rmtool: error: --pub requires --key: provide the private key used to sign the archive`，不创建 `--out`。
- `--report-only --with-index`：rc 2、stdout 0 字节、stderr `rmtool: error: --with-index requires pack mode: it cannot be combined with --report-only`。
- 缺失私钥 `--key <missing> --pub P`：rc 2、stderr `rmtool: error: private key not found: …`，不创建 `--out`；非法私钥内容：rc 2、`rmtool: error: pack failed (exit 1): rmod_pack: Unable to load PEM file…`，不产生 ZIP。
- 错误公钥（与 `--key` 不配对）：rc 1、有效 JSON `ok=false`、`archive=null`、`index=null`、`bundle=null`、`errors=["verify: error: ed25519 signature mismatch"]`（UI 走 JSON 失败路径：评审区显示错误、内联红字、保留 `archive not built` 胶囊，不产生 ZIP）。
- 启动参数回归：`--archive-with-index --archive-key K --archive-pub P` 仅预填（不传 `--release-archive-demo`）时 cwd 无任何新文件、仍只读评审；`--release-archive-demo` 单独（不传索引/签名）仍产出 4 条目 `hello-f1-1.0.0-release.zip`、`release.json` 无 `index` 键（兼容旧行为）。

### 3.6 其他检查

- `git diff --check` 干净（见 §5）；工作区仅 `workbench/src/main.cpp`、`workbench/README.md`、`docs/evidence/2026-12-31-workbench-release-sign.md` 与 4 张 PNG 变更/新增；`rmtool/`、`tests/`、`workbench/src/` 其他文件、`workbench/CMakeLists.txt`、`.github/` 未改。
- 不写 `/tmp`：`TMPDIR=$PWD/.work/tmp`；归档/校验临时目录由 CLI `tempfile.mkdtemp(dir=<out parent>)` 创建在 `.work/` 夹具内；自检夹具/密钥在 `.work/workbench-selftest/` 内并在成功路径删除；未改 Relink examples。

## 4. 限制与未验证

- **`--verify-archive` 仍不认证签名**：只校验 ZIP/CRC/安全条目/`SHA256SUMS`/`release.json`×`.rmod`×可选索引交叉一致；归档签名与 `index.json.sig` 均**仅格式检查**并各自产生警告（卡片/日志/CLI 一致）；不运行 `rmod_pack.py verify`/`rmod_check`，不检查 `.rmod` 内部代码/行为。身份验证仍用 pin 公钥 `pack verify --ed25519-pub` / `install --index-sig --pub`。`SHA256SUMS` 是完整性清单而非发布者身份证明。
- **索引 `verified` 的语义**：`release --with-index --key --pub` 用同一私钥签 `.rmod` 与索引，用 `--pub` 验证归档；CLI 不单独验证 `index.json.sig`。卡片 `verified=true` 表示签名密钥对已通过归档验签（`archive.verified=true`）；`--key` 无 `--pub` 时索引 `signed=true, verified=false` 并附未验签警告。需要独立验证索引签名时用 `rmtool install <index> <id> --index-sig index.json.sig --pub <PUBLIC.pem>`；本批未自动调用该验证。
- **密钥内容不读取/不显示/不记录**：工作台只把 `--key`/`--pub` 路径传给 CLI；不读取 PEM 内容、不显示、不复制到剪贴板、不写入日志/摘要/配置。日志与命令回显只包含**路径**（`[release] command: … --key <路径> --pub <路径>`，与 Pack 页 `--ed25519-key`/Index `--sign-key` 既有行为一致）；长路径在输入框内截断（tooltip 显示完整；命令日志显示路径，长行在日志面板内按既有方式截断/滚动）。自检断言 `PRIVATE KEY`/PEM 正文不出现在 `state.log`/内联行/`Copy summary`。
- **无 keygen UI / 无 `Use Pack key`**：发布页不生成密钥、不隐式复用 Pack 私钥；请用「打包」页 `Keygen (ed25519)`、`rmtool pack keygen --out DIR` 或 `rmtool ci keys --out DIR`（与既有 Index 区块的 `Use Pack key` 不同，本批归档行未加该按钮；需要复用请手动填写/选择路径或从 CLI 传）。
- **`--with-index`/`--key`/`--pub` 仅在归档模式暴露**：CLI 也允许 pack 模式（无 `--archive`）单独 `--with-index`/`--key`，但 Workbench 发布页只有「归档」这一 pack 动作，因此未提供“只打包不归档”的入口；`--with-index` 仅在勾选 `打包发布归档` 时可见/可传，`--key`/`--pub` 字段同样只在归档模式显示（未勾选时值保留但不传，只读评审永不传）。`--siblings` 仍未暴露。归档 HMAC `--key`（`install` 侧）与本批 Ed25519 `--key` 不同，勿混淆。
- **`--pub` 无 `--key` 是 UI 前置校验**：不启动 CLI 即报 `--pub requires --key`（与 CLI exit 2 文本一致，自检同时用真实 CLI 验证）；`--key` 无 `--pub` 不是错误，由 CLI 输出警告并在卡片/内联/日志/摘要显示。
- **同步执行**：归档（pack/verify + 可选 index/sign + ZIP）与校验都在 UI 线程同步运行，无后台线程/进度条/取消；`hello-f1` 签名+索引归档约 1–2 s，大模组/大归档耗时更长（未做性能/上限测试）。签名需 Python `cryptography`；缺失时 keygen/签名失败由 CLI 报错显示（自检的签名断言会显式跳过并仅跑未签名索引流程；CI `workbench.yml` 已安装 `cryptography`，本地本机为 51.0.1）。
- **布局**：1360×860 中文 dark 验证；归档模式因新增第三行缩小下方分发/CI 区（`dist_h = min(216, max(196, avail_y*0.44))`），评审区变高以完整显示索引行、归档条目与未验签警告；`verify-archive` 在默认评审布局下展开（归档未勾选）与上一批一致；更小窗口/英文/浅色未单独截图（`tr()` 已覆盖新文案）。归档模式下 `Index/Install/Author CI` 需在下半区滚动查看；签名/校验结果卡展开时下方区块滚动。
- **评审区滚动**：归档结果卡沿用既有“摘要 + 五项检查 + 手动清单”滚动结构；`警告 (N)` 完整条目在归档模式 1360×860 下可能位于评审区折叠线下方（上一批既有行为）；本批在索引行下方显式显示未验签警告，并在日志/内联/Copy summary 同步给出，确保 key-without-pub 警告无需滚动即可见；其余 warnings（如 audit medium）仍在卡片列表与日志中。
- **平台/交互**：Linux 离屏构建/CLI/截图验证；未在真实 Windows/macOS 桌面点击验证（`SDL_ShowOpenFileDialog` 新目标 `ReleaseArchiveKey/ReleaseArchivePub` 沿用既有文件选择路径，未实机点击）；未做键盘快捷键/输入法/剪贴板粘贴到新输入框的专项测试；未新增 `-DRM_WB_QA` 脚本（本批用启动参数 + 真实 CLI 结果驱动截图，默认构建）。
- **上游环境漂移**：本地 Relink 检出 `db0a41be` 的 `examples/xianjue-fx/examples` 导致 `MHGUXX_RELINK` 全量测试 1 项 `test_coexist` 真实检出断言失败（见 §3.4），与本批改动无关；默认（CI 同款、无 `MHGUXX_RELINK`）727 tests OK/46 skipped。未修改 Relink/测试。

## 5. 收尾检查

- `git diff --check` 干净；worktree 内仅 `workbench/src/main.cpp`、`workbench/README.md`、`docs/evidence/2026-12-31-workbench-release-sign.md` 与 4 张 `docs/evidence/2026-12-31-workbench-release-*.png` 变更/新增；`.work/` 内夹具/构建/截图不提交（gitignored；本批完成后清理 `.work/fixtures`/`.work/shots`/`.work/exp` 与自检临时目录）。
- 未改 `rmtool/`/`tests/`/其他 worktree/main worktree/Relink 检出；未写 `/tmp`；未 push；提交在 `feat/release-sign`（SHA 见交付说明）。

## 6. 文档更新与建议顶层文字

- 已直接更新 `workbench/README.md`：发布页 `--with-index` + `--key`/`--pub` 第三行与校验/结果/日志/摘要/校验面板、启动参数表 3 行、`--self-test` 的 `archive_sign=ok` 覆盖、截图/运行/不写文件说明、已知限制、Linux 端第十五批验证汇总。
- **未改**顶层 `README.md`/`docs/ROADMAP.md`/`docs/TUTORIAL.md`/`docs/AUTHORING.md`（按任务约束，由 Lead 合并后同步）；建议文字见交付说明（中文，含 README 发布功能行/启动参数/自检 token、ROADMAP 发布流水线进度与仍待做、TUTORIAL 5.2 表/6.3.1 Workbench 对应 UI、AUTHORING 无需改动的说明）。
- 合并后建议：若本地/CI 的 Relink 检出继续包含 `examples/xianjue-fx/examples`，`MHGUXX_RELINK` 全量测试的 `test_coexist.RealCheckoutCoexistTest.test_real_examples_are_rm_only` 需在测试侧忽略嵌套 `examples`（或上游调整示例布局）；CI `tests.yml` 不克隆 Relink（该项跳过），`workbench.yml` 克隆公开 Relink 跑 `--self-test`（本批在当前检出 `mods=21` 下通过）。

## 合并后验证与跨平台 CI（2026-12-31）

- 合并 `feat/release-sign`（`55e0fd4`，含与 PR #82 文档/`test_coexist` 修复 `88a8a0c`）后重建 `.work/build-final`（Release + 系统 SDL3 3.4.22）：`--self-test --ports`（绝对 Relink examples + 绝对 `--ports`）→ `... graph=ok find=ok archive=ok archive_sign=ok`；`--self-test-authoring` → `mods=21 ready=19 ... problems=2`（Relink `34caff4e`+；town + xianjue 模板）；`--self-test-locale`/`--self-test-install` 通过；默认 `python3 -m unittest discover -s tests` → **727 tests OK（skipped=46）**；`MHGUXX_RELINK` → **727 tests OK（0 skipped）**（`test_coexist` 嵌套 examples 断言已在 `88a8a0c` 修复）；文档/示例链接 0 断链。
- **Windows CI 发现并修复**（`884d96d`）：`RM Workbench build` run `52813466509` 的 `workbench (windows-latest)` 在 `archive_sign` 自检失败 `signed command echo mismatch` —— `quote_port_arg` 在 Windows 对含反斜杠的 `--key`/`--pub` 路径加单引号，而自检直接搜未加引号的 `"--key " + path`。修复：用 `format_command_line({"--key", path})`/`{"--pub", path}` 生成期望片段再搜索（跨平台一致）；本地 `--self-test` 复跑通过。
- 修复后 CI（`884d96d`，公开仓库 Actions）：`RM tools tests` run **`52814395836`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；727 tests）；`RM Workbench build` run **`52814395873`** **ubuntu-latest + windows-latest 均 success**（含 `archive_sign=ok` 签名/验签真实流程；`cryptography` 可用）。
- 限制不变：未在真实 Windows/macOS 桌面点击新文件选择/输入控件；`--verify-archive` 仍不认证签名；`verified` 仅表示密钥对经归档验签；同步执行无取消/进度条；大归档未测。Windows CI 的 Win32 文件对话框/路径输入仅由构建+自检覆盖，未人工点击。
