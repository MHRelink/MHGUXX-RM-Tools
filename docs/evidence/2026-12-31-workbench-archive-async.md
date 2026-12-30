# RM Workbench 发布异步化：归档/校验/索引校验进度与取消、自动预填索引校验、大归档基准（2026-12-31）

> 触发：Workbench 发布页的 `release --archive`（含 `--with-index`/`--key`/`--pub`）、只打包 `release`（不归档）、只读 `release --verify-archive`、只读 `index-verify` 四个动作此前都在 UI 线程同步执行（无进度、无取消、期间界面冻结）；上一批（`2026-12-31-workbench-release-complete.md`）明确把“异步进度/取消、`index-verify` 自动预填、大归档性能”列为未做项。本批在独立 worktree `.work/ui-archive-async`（分支 `feat/archive-async`，基 `main = a0567b8`，任务 `task-83`）补齐：**四个动作改为后台 worker 线程 + 不确定动画进度条 + 已用时间 + `取消` 按钮（终止子进程树）**；**归档 `--with-index` 成功与 `verify-archive` 成功后自动预填 `校验索引签名` 面板**（不覆盖手填路径，另有显式 `从归档结果填入索引校验` 按钮）；**36 MiB 夹具基准**；新增 QA 启动参数与 6 张 1360×860 中文 dark 截图；`--self-test` 追加 **`archive_async=ok prefill=ok large_archive=ok`**（在 `agent=ok` 之后，旧 token/顺序不变）。
>
> 只改 `workbench/src/main.cpp`、`workbench/src/rmtool_bridge.h/.cpp`、`docs/evidence/`（本证据 + 6 张 PNG）；**未改** `rmtool/`（Python）、`tests/`、`workbench/CMakeLists.txt`、`third_party/`、顶层 `README.md`/`docs/ROADMAP.md`/`docs/TUTORIAL.md`/`docs/CHANGELOG.md`/`docs/AUTHORING.md`、`workbench/README.md`、Relink 检出、其他 worktree；不 push；不写 `/tmp`（`TMPDIR` 指向 worktree `.work/tmp`）。建议文档文字见 §6。

## 1. 交付内容

### 1.1 异步进度 + 取消（四个动作统一）

- **动作**：`release --archive`（归档，含 `--with-index`/`--key`/`--pub`/`--archive-name`/`--out`/`--force`/`--siblings`）、只打包 `release`（不归档）、`release --verify-archive FILE`、`index-verify <index> [--sig] --pub`。
  - 旧同步函数 `run_release_archive` / `run_release_pack` / `run_release_verify` / `run_index_verify` **保留**（同步语义/返回值/日志/状态完全不变；`--release-archive-demo`/`--release-pack-demo`/`--verify-archive`/`--verify-index` 与既有 self-test 继续走同步路径）；新增 `start_release_archive` / `start_release_pack` / `start_release_verify` / `start_index_verify` 供 UI 按钮与 `--*-async-demo` 启动参数使用。两条路径共用同一套 `prepare_*`（校验/argv/清空旧结果）与 `apply_*_outcome`（成功/失败/致命/取消的状态与日志），因此**异步完成时写入的字段、内联结果、日志行、状态字符串与同步完全一致**（仅多出取消分支与自动预填日志）。
- **worker 线程**（`AppState::async`，`AsyncJob`）：`start_async_job` 把 CLI 调用放到 `std::thread`，worker 只调用 `rmwb::run_rmtool_json_cancellable` 并把原始结果（`launched`/`cancelled`/`result`/`exit_code`/`error`）在 `done.store(true, release)` 之前写好；UI 线程在 `poll_async_job`（`draw_ui` 顶部、每帧）看到 `done` 后 `join()`，复制结果、清空 worker 槽，再调用 `apply_*_outcome` 修改 `AppState`/日志/状态。所有 `AppState`/日志/ImGui 状态只在 UI 线程读写；worker 只读不可变的 job 元数据 + `cancel_requested` 原子标志。
- **不冻结 UI**：运行期间每帧继续绘制；顶部（发布页工具栏下方）显示运行条 `draw_release_async_strip`：
  - 脉搏圆点 + `正在运行：<动作>`（`打包发布归档（--archive）` / `仅打包发布（不归档）` / `校验发布归档` / `校验索引签名`）+ `已用 N.N 秒`（英文 `elapsed N.Ns`）+ 右侧红色 `取消` 按钮 + 自绘**不确定动画进度条**（圆角轨道 + 每帧移动的高亮段 + 尾随圆点，1.8 s 循环；不使用 ImGui 进度控件，无百分比/虚假进度）+ 说明行 `CLI 在后台线程运行，界面保持响应。取消会终止子进程树；不保留部分结果。`
  - 运行中相关按钮禁用（`BeginDisabled`）：主按钮（归档/只打包/评审）、`校验归档`、`验证索引签名`、`生成索引`/`安装预检`/`安装`/`预览工作流`/`写入工作流`/`复制 YAML`（`release_header_controls` 新增 `disabled` 参数）、`Use Pack key`、`生成密钥（pack keygen）`；`校验索引签名` 面板的 `从归档结果填入索引校验` 随组禁用；输入框仍可编辑（运行中的 argv 已在启动时捕获，改动只影响下一次运行）。禁用按钮 hover 会提示“另一项发布操作正在运行；请等待完成，或点击进度条中的“取消””。
  - 相关区块运行中显示提示而非旧结果：`校验发布归档` 展开时显示“正在后台线程运行：进度条、已用时间与“取消”按钮见上方运行条…”，`校验索引签名` 同理；归档/只打包运行中不显示陈旧内联结果（启动即清空另一个写动作的内联结果与本动作旧内联结果，`*_ran=false`）。
- **取消**（`取消` 按钮 / `--async-cancel-after MS`）：
  - 置位 `async.cancel_requested`（原子）；`rmwb::run_rmtool_cancellable` 在 ~50 ms 内发现并终止子进程树，随后 `poll_async_job` join worker 并调用 `apply_*_outcome(..., cancelled=true)`。
  - 语义：`*_ran=true`、`*_ok=false`、`*_cancelled=true`、`*_error="cancelled"`、`*_exit_code=-1`、**结果 JSON 不保存**（`release_verify_result`/`release_index_verify_result` 保持 null；归档/只打包不改写 `release_result`，保留上一次成功报告，不产生“部分结果”）；内联/状态行：`release archive cancelled: child process terminated; no result recorded` / `release pack cancelled: …` / `verify-archive cancelled: …` / `index-verify cancelled: …`（琥珀色）；`status` 分别为 `release archive cancelled` / `release pack cancelled` / `verify-archive cancelled` / `index-verify cancelled`；日志追加 `[release] <mod>: CANCELLED (pack+archive)` / `[release] <mod>: CANCELLED (pack-only)` / `[verify-archive] verify-archive cancelled: …` / `[index-verify] index-verify cancelled: …` + `command:` 回显（不含部分结果）。`verify-archive`/`index-verify` 为只读，取消不写任何文件；UI 在结果区显示琥珀色取消行 + “已取消：子进程树已被终止，未记录校验结果…”提示，随后按钮恢复可用。
  - **staging 清理**：`rmtool release` 在 `<out parent>/.<out name>.rmtool-release-*` 暂存（发布前不落最终产物）。`prepare_*` 记录该 `--out` 的 staging 作用域并快照运行前已存在的同名目录；**归档/只打包被取消**时只删除本次运行新建的 staging 目录（`[release] cancelled run: cleaned N staging dir(s) under <parent> (no partial stage kept)`），保留运行前已有目录（不误删其他 CLI 的 staging）；`reset_release`/退出时仍在运行的归档/只打包同样在 join 后清理（`[release] cancelled running action: cleaned N staging dir(s) …`）。本批夹具中在 collect/pack 阶段取消后 `dist/` 未发布、`.dist.rmtool-release-*` 被清理；若在发布阶段之后才被终止，已发布的 `.rmod`/`release.json`/ZIP 会留在 `--out`（重跑用 `--force`）；`verify-archive`/`index-verify` 无 staging/无写入。
- **防重复/并发**：同一时刻只允许一个后台 Release 动作（`async_action_running`）。运行中再次点击/调用任何异步 starter 或同步 wrapper 都会被 `async_refuse_if_busy` 拒绝：`status="<动作> refused: another action is running"`，日志 `[<tag>] <动作> refused: <正在运行的动作用英文 key> is still running; wait for it to finish or cancel it first`，不启动第二个 CLI、不改动正在运行的 job/结果（自检在只打包运行中依次尝试 `start_release_archive`/`start_release_verify`/`start_index_verify`/`run_release_archive` 均被拒绝且 pack-only 结果仍正常）。
- **切模组/重扫/保存/退出**：`reset_release()` 首先 `cancel_async_action()`（取消 + join + 丢弃结果；归档/只打包清理 staging），随后清空结果；`main` 循环结束后（窗口关闭、`--frames`/截图提前结束等）同样 `cancel_async_action()`，不会留下运行中的 worker/子进程（`AsyncJob` 析构另有 cancel+join 兜底，避免 `std::terminate`）。`--frames`/截图在运行中结束时子进程被终止（`--archive-async-demo` 截图后不留下运行中的归档进程）。
- **自动评审**：后台动作运行期间跳过 `release_mod != mod` 的同步只读自动评审（避免阻塞 UI 与抢写 `release_result`）；归档/只打包完成后 `release_mod=mod` 不再补评审；`verify-archive`/`index-verify` 完成后下一帧自动只读评审照旧运行（截图/行为与旧 `--verify-archive` 一致）。
- **桥接层（`rmtool_bridge.h/.cpp`）**：
  - 既有同步 API **不变**（`run_rmtool`/`run_rmtool_json`/`launch_detached`/`read_file_tail` 签名与行为保持；`run_rmtool` 仅把 root/python/环境准备抽成共用 `prepare_run_env`，命令/引号/退出码语义不变）。
  - 新增 `bool run_rmtool_cancellable(const BridgeOptions&, const std::vector<std::string>& args, const std::atomic<bool>& cancel, std::string& output, int& exit_code, bool& cancelled, std::string& error)` 与 `bool run_rmtool_json_cancellable(...)`（与 `run_rmtool_json` 相同的 `--ports`/`--relink` 前缀 + JSON 解析；取消时返回 false 且 `cancelled=true`、`out=null`）。
  - **POSIX**：`fork` + `execvp`（无 shell）+ 合并 stdout/stderr 管道；子进程 `setpgid(0,0)` 自成进程组（父进程也 `setpgid(pid,pid)` 防竞态）；`poll` 50 ms 循环读输出并检查 `cancel`；取消时 `kill(-pid, SIGTERM)`（整组，含 `rmod_pack.py` 等孙进程）→ 400 ms 宽限后 `kill(-pid, SIGKILL)` → 3 s 硬上限；`waitpid` 回收；`exit_code` 为 `128+signal`（正常为退出码）。取消前已捕获的输出保留。
  - **Windows**：`CreateProcessW(..., CREATE_NO_WINDOW | CREATE_SUSPENDED)` 挂入 Job Object（`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`）后 `ResumeThread`；`PeekNamedPipe` + `WaitForSingleObject(20 ms)` 读输出并检查 `cancel`；取消时 `TerminateJobObject(job, 1)`（整棵进程树；Job 创建失败时退回 `TerminateProcess`）→ 2 s 宽限；`GetExitCodeProcess` 取退出码，最后关闭 Job 句柄。沿用既有 NUL stdin/UTF-8 参数引号逻辑。
  - 桥接层自检用 `__main__.py` 假 `rmtool` 包直接调用新 API：正常 JSON 运行；以及 “python 父进程 + 长时间 sleep 子进程” 的进程树任务中途取消 → `cancelled=true`、保留已捕获输出、父子 PID 均被终止（POSIX `kill(pid,0)`/`/proc/<pid>/stat` 僵尸判断，Windows `OpenProcess`+`GetExitCodeProcess`）。

### 1.2 `校验索引签名` 自动预填 + 显式 `从归档结果填入索引校验`

- **字段追踪**：`release_index_verify_index_prefill` / `_sig_prefill` / `_pub_prefill` 记录“上一次自动填入的值”。字段为空、或仍等于其 tracker → 视为自动字段（可被后续预填覆盖）；任何其它非空值 → 用户手填，**自动预填永不覆盖**（`release_index_prefill_source` 记录当前可用的种子来源：`archive` / `verify` / 空）。
- **归档 `--with-index` 成功**（`apply_release_archive_outcome`）：`index.path` → 绝对路径填入 `索引文件`；`index.signature.path`（缺省 `<index>.sig`）→ `签名文件`；`index.signature.signed=true` 且 `--pub` 或 Pack 页公钥非空 → `公钥`（优先归档 `--pub`，否则 `pack_pub`；`--key` 无 `--pub` 时索引已签名但 pub 为空则不自动填，已有手填 pub 保留）。未签名索引只填索引；自动签名/公钥在“新结果未签名或无 pub”时被清空（仅当它们仍是自动值）。**归档无 `--with-index`/无索引**：不预填并从 archive 结果替换时清空 `archive` 来源。自动预填有字段变化时自动展开 `校验索引签名` 面板，并在归档命令回显之后写一行日志：`[index-verify] prefilled from archive result: index=… sig=… pub=… (auto; only empty/previously auto-filled fields changed, user-typed paths kept)`（只列自动字段）。无字段变化（全部手填/已是最新）不写日志、不强制展开。
- **`verify-archive` 成功**且归档同目录存在 `index.json`（签名索引还要求 `index.json.sig` 或报告中的签名文件存在）时（`index_verify_prefill_from_verify`）：索引/签名指向 `<bundle dir>/index.json` + `<bundle dir>/index.json.sig`，pub 取归档 `--pub` 或 Pack 页公钥；自动展开面板并写 `[index-verify] prefilled from verify-archive result: …`。归档内嵌索引但同目录缺 `index.json`/`.sig` 时不预填（verify-archive 只做格式检查，`index-verify` 需要磁盘上的真实文件），并清掉过期的 `verify` 来源；`verify-archive` 失败/取消不动字段与来源。
- **显式按钮**：`校验索引签名` 标题行新增次按钮 **`从归档结果填入索引校验`**（英文 `Fill from archive result`；折叠/展开均可见；运行中随组禁用）。点击后强制用当前存储的 archive/verify 结果覆盖 `索引文件`/`签名文件`（无签名结果清空签名），`公钥` 仅在结果有 pub 时覆盖、否则保留已填/已 pin 的 `--pub`；自动展开；日志 `[index-verify] prefilled from archive result (explicit): index=… sig=… pub=… (explicit: user-typed index/signature overridden)`（无 pub 候选时 `(pinned --pub kept: …)` 或 `(no --pub/Pack public key available; fill --pub before verifying)`）；`status="index verify prefilled from archive result"`。没有成功归档/校验结果时点击返回 false：`status="index verify prefill unavailable"`，日志 `[index-verify] prefilled from archive result failed: no successful archive --with-index or verify-archive result with an index is available`；不执行任何命令、不写文件。
- **重置/切换语义**：`reset_release()` 清空结果、`release_index_prefill_source` 与 `*_cancelled`、`release_index_verify_open`；三个路径输入与 tracker 保留（与旧行为“路径输入保留”一致；自动填入的路径也作为输入保留，后续新结果仍可更新它们；显式按钮在有新结果前不可用）；手填路径照旧保留。
- **面板提示**：自动填入生效（索引字段等于其 tracker）时，在 `校验索引签名` 输入区上方显示绿色小字“索引/签名已从上一次成功的归档（--with-index）或校验发布归档结果自动填入。手填路径不会被覆盖；“从归档结果填入索引校验”可显式覆盖。”；`verify-archive` 结果卡下方在可预填时显示绿色“已在下方的“校验索引签名”自动填入索引路径…”（若用户手填字段未被覆盖则显示灰色“可在…点击“从归档结果填入索引校验”填入，不会覆盖你手填的路径”）。
- 归档/只打包动作清空对方结果、只读评审替换 `release_result`、`reset_release` 时同步维护 `release_index_prefill_source`，避免显式按钮使用过期来源；`verify-archive` 仍不认证签名、`index-verify` 仍只校验索引签名 + 结构（边界不变）。

### 1.3 大归档基准与性能结论

夹具：`.work/fixtures/large/hello-f1` = `hello-f1` 副本 + `assets/payload_0..5.bin`（各 6 MiB 确定性伪随机数据，共 **36 MiB / 37,748,736 B**；上游 `rmod_pack` 对单文件有 8 MiB 上限，且 deflate 对可压缩数据会缩到 ~200 KiB，因此用 6 个不可压缩分片才能得到 ~36 MiB 的 `.rmod`/发布 ZIP）。系统 SDL3 3.4.22 Release 构建；`TMPDIR` 指向 worktree `.work/tmp`；`--relink` 为真实 Relink 检出（只读）。

| 操作（36 MiB 夹具，Linux，ext4/overlay） | 耗时 | 子进程峰值 RSS（`wait4`） | 产物 |
| --- | --- | --- | --- |
| 同步 `release --archive`（CLI，`/usr/bin/time` 等价 `wait4`） | 1.74–3.18 s（中位 1.82 s；5 次） | 68–70 MiB | `.rmod` 37,763,048 B + `big.zip` 37,768,957 B（4 条目）+ `release.json`/`RELEASE.md` |
| 同步 `release --verify-archive big.zip`（只读） | 0.37–0.46 s（中位 0.38 s；5 次，热缓存）；冷缓存/高负载 1.6–2.1 s | 61–62 MiB（冷缓存实测 74 MiB） | 无写入；`sha256`/条目/manifest/跨文件一致 |
| 同步 `release <mod> --out …`（只打包，无 `--archive`） | 1.54–2.78 s（中位 1.96 s；5 次） | 68–70 MiB | `.rmod` 37,763,048 B + `release.json`/`RELEASE.md`（无 ZIP） |
| Workbench 异步归档 / 异步校验（自检 36 MiB 夹具，`--self-test` 内实测；含自检前序负载/冷缓存） | 归档 3.46–3.60 s；verify 0.80–0.89 s（两轮） | — | 自检断言 bundle > 30 MiB、4 条目、sha256、日志/内联/结果与同步一致 |
| `--verify-archive`（小夹具 10,518 B） / `index-verify`（383 B 索引） | 0.14–0.17 s / 0.15–0.19 s（3 次） | 25–26 MiB / 35 MiB | 只读 |

> 说明：基准在共享构建机上测得（12 核；其他 worktree 同时在编译/跑测试，`load average` 约 9–13），取多次运行的中位数/范围；页缓存冷/热差异明显（首次冷缓存 `--verify-archive` 约 1.6–2.1 s、热缓存约 0.38–0.46 s；归档约 1.74–3.18 s；`--self-test` 两轮在自检前序负载下测得 3.46–3.60 s / 0.80–0.89 s）。文件为 `.work/` 夹具，未提交；所有数字为**本机实测**，不是承诺值。

**结论：未改 Python/C++ 性能路径**。理由：
- 36 MiB 归档/校验在 1.7–3.6 s / 0.37–2.1 s 量级、子进程峰值 RSS 约 62–74 MiB（约 1.6–2× 归档大小），对桌面发布流程可接受；用户可见的卡顿已由后台 worker + 进度条/取消解决。
- 分析到的潜在优化（供后续批次）：`rmtool/release.py::_build_bundle` 对 `.rmod` 先 `_hash_file`、再 `read_bytes()` 写入 ZIP、最后对 ZIP 再 `_hash_file`（约 3 读 1 写 + 2 次哈希）；`verify_bundle` 把所有条目读入 `contents: dict[str, bytes]` 再逐条 sha256（峰值内存 ~2× 归档；可改为流式读取 .rmod 并边读边 sha256/CRC）。这些改动会触及 Python 契约与 832 个既有测试，本批“优化仅在明确必要时”判断为**不必要**，故 `rmtool/` 零改动，Python 测试计数不变（832）。
- 自检对大夹具的断言只检查功能/完整性（bundle > 30 MiB、4 entries、sha256 一致、结果/日志/内联）并打印实测耗时，不做脆弱的绝对时间阈值；性能回归以本表与自检 stderr 的 `large fixture … async archive X.XXs, async verify-archive X.XXs` 行为准。

### 1.4 启动参数（`--help` 已列出；均在未显式 `--tab` 时自动打开 Release 页）

| 参数 | 行为 |
| --- | --- |
| `--archive-async-demo` | 勾选 `打包发布归档（--archive）` 并在启动时把归档动作放到后台 worker（动画进度条 + 已用时间 + `取消`；同样写 `--out`/默认 `dist`；可配 `--archive-name`/`--archive-with-index`/`--archive-key`/`--archive-pub`；用于截图/QA） |
| `--pack-async-demo` | 勾选 `仅打包发布（不归档）` 并在启动时异步运行只打包（`.rmod` + `release.json` + `RELEASE.md`，无 ZIP） |
| `--verify-async-demo FILE` | 填入 `校验发布归档` 并在启动时异步运行只读 `verify-archive`（可配 `--pack-pub` 观察 pub 预填） |
| `--index-verify-async-demo FILE` | 填入 `校验索引签名` 并在启动时异步运行只读 `index-verify`（可配 `--index-verify-sig`/`--index-verify-pub`） |
| `--async-cancel-after MS` | QA/截图：后台动作启动后 MS 毫秒自动请求取消（worker 终止子进程树、清理 staging、记录 cancelled 状态）；与上述 `--*-async-demo` 组合 |
| `--shot-after-ms MS` | QA/截图：配 `--screenshot` 时持续渲染到“启动后至少 MS 毫秒”再保存该帧（`--frames` 仍为最小帧数）；用于确定性捕获运行中 / 已取消 / 已完成状态 |

旧启动参数（`--release-archive-demo`/`--release-pack-demo`/`--verify-archive`/`--verify-index`/`--release-keygen-demo` 等）语义不变（仍同步在首帧前完成）；`--frames` 无 `--shot-after-ms` 时行为不变。截图/QA 使用真实 CLI 与正常构建（无 `-DRM_WB_QA`）。

### 1.5 纯辅助与 `--self-test`

- 纯辅助：`AsyncAction`/`async_action_key`、`async_now_seconds`、`format_elapsed_seconds`、`elapsed_label`（中英）、`IndexVerifyPrefill`/`index_verify_pub_candidate`/`index_verify_prefill_from_archive`/`index_verify_prefill_from_verify`/`index_verify_prefill_for_state`/`apply_index_verify_prefill`/`auto_prefill_index_verify`/`apply_index_verify_fill_from_result`、`ReleaseStageScope`/`make_release_stage_scope`/`cleanup_release_stage_scope`、`async_action_running`/`async_refuse_if_busy`/`start_async_job`/`cancel_async_action`/`poll_async_job`。
- 状态级：`prepare_release_archive`/`apply_release_archive_outcome`/`start_release_archive`、`prepare_release_pack`/`apply_release_pack_outcome`/`start_release_pack`、`prepare_release_verify`/`apply_release_verify_outcome`/`start_release_verify`、`prepare_index_verify`/`apply_index_verify_outcome`/`start_index_verify`；同步 `run_*` 改为同一 `prepare_*` + `apply_*_outcome` 的薄封装（旧断言全部保留并通过）。
- `--self-test` 末尾追加 **`archive_async=ok prefill=ok large_archive=ok`**（在 `agent=ok` 之后；旧 token 顺序/写法不变；无 `--ports` 时 `ports=…` 段位置不变）：
  - `self_test_release_async_pure`：耗时格式化/本地化、动作 key、pub 候选、archive/verify 预填候选（签名/未签名/缺 `signature.path`/相对路径/无索引/null）、自动 vs 显式合并策略（空/自动字段被填；手填索引/签名/pub 保留；自动签名在未签名结果下清空手填签名保留；显式覆盖索引/签名、无候选 pub 保留 pinned pub；不可用候选 no-op）。
  - `self_test_release_async`（`.work/workbench-selftest/release-async-*` 夹具，全部清理）：
    1. 假 `rmtool` 包（桥接层直接调用 `run_rmtool_json_cancellable`）正常 JSON 运行 + 进程树取消（父子 PID 均死、已捕获输出保留）。
    2. 36 MiB 夹具：异步归档（计时、bundle > 30 MiB/4 条目/日志/内联/状态）、异步 `verify-archive`（计时、sha256/条目一致、输出目录只读不变）、取消运行中的 verify（cancelled 状态、无结果、无写入）、取消运行中的大归档（cancelled 状态、旧报告不变、仅追加日志、**无 `.…rmtool-release-*` staging 残留**）。
    3. 未签名 `--with-index` 预填：手填 index 保留、不强行展开/不写预填日志、显式按钮覆盖、无结果时显式按钮失败；签名 `--with-index`（有 `cryptography` 时）：index+sig+pub 自动、手填 index/pinned pub 保留且自动 sig 更新、显式覆盖（含 pub）、`--key` 无 `--pub` 时自动 pub 清空/手填 pub 保留、未签名后续结果清空自动 sig/pub；`verify-archive` 预填（同目录 index+sig、Pack pub 回退、手填签名保留、显式覆盖、同目录缺 index 文件不预填且清 verify 来源）。
    4. 异步只打包 + 运行中重复/并发启动拒绝（archive/verify/index-verify/sync archive 均拒绝，运行中结果不受影响）。
    5. 异步 `index-verify`：取消（cancelled、无结果）、缺索引致命（rc=2、无 JSON、错误行）、OK（有 `cryptography` 时；结果/日志/命令回显无 `--relink`/`--ports`、输出目录只读）。
    6. `reset_release` 在运行中：取消 + join、不应用/不记录结果、路径输入保留、显式来源清空、归档 staging 清理且不发布 `--out`。
  - `cryptography` 缺失时：仅跳过签名归档/verify-pub/index-verify-OK 分支并显式打印 stderr 跳过说明；未签名归档预填、verify 预填（无 pub）、取消、只打包、大夹具、假进程树等仍真实执行。本机 `cryptography 51.0.1`，全部真实执行。

## 2. 截图（6 张 1360×860，中文 dark，Linux 离屏 + 系统 SDL3 3.4.22）

夹具（worktree `.work/` 内，gitignored，不提交；完成后已清理）：
- `.work/fixtures/ws/hello-f1`：`$RELINK/sdk/runtime-mod/examples/hello-f1` 副本；`.work/fixtures/large/hello-f1`：同上 + `assets/payload_0..5.bin`（6×6 MiB = 36 MiB 确定性伪随机，不可压缩）。
- `.work/fixtures/keys/ed25519.{key,pub}`：`rmtool pack keygen --out .work/fixtures/keys` 生成的一次性测试密钥（不提交）。
- `.work/fixtures/prebuilt/signed/{async-signed.zip,index.json,index.json.sig,…}`：`release ws/hello-f1 --archive --with-index --key … --pub … --archive-name async-signed.zip --out …`（10,518 B，6 条目，签名+验签）。
- `.work/fixtures/prebuilt/large-archive/big.zip`：`release large/hello-f1 --archive --archive-name big.zip --out …`（37,768,849 B，4 条目；只读校验用）。
- 截图 cwd：`.work/shots/async-{running,cancelled,cancelled-archive,complete,prefill,large-complete}-run`；`--out` 留空 → 各 cwd 的 `dist/`。`BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-async/rmworkbench`，`ROOT`=worktree，`RELINK`=真实 Relink。

| 文件（`docs/evidence/`） | 命令要点 | 内容 |
| --- | --- | --- |
| `2026-12-31-workbench-archive-async-running.png` | cwd=`async-running-run`：`--workspace $ROOT/.work/fixtures/large --select hello-f1 --tab release --archive-name big.zip --archive-async-demo --shot-after-ms 800 --frames 3 --screenshot running.bmp` | 36 MiB 归档运行中（800 ms）：顶部运行条 `正在运行：打包发布归档（--archive）`、`已用 0.8 秒`、动画进度条（移动高亮段 + 尾随圆点）、红色 `取消` 按钮、说明行；主按钮/校验归档/验证索引签名/生成索引/Use Pack key/keygen 均禁用（灰）；归档 4 行选项可见（`--archive-name big.zip`、`--with-index` 未勾选、`--key`/`--pub` 空）；评审区显示 `尚未运行。`；日志仅启动 2 行（`[ui] CJK font`、`[catalog] loaded`）。进程退出后 staging 被清理、`dist/` 未发布（运行中截图由 `cancel_async_action` 收尾）。 |
| `2026-12-31-workbench-archive-async-cancelled.png` | cwd=`async-cancelled-run`：`--workspace $ROOT/.work/fixtures/ws --select hello-f1 --tab release --verify-async-demo $ROOT/.work/fixtures/prebuilt/large-archive/big.zip --async-cancel-after 250 --shot-after-ms 1400 --frames 3 --screenshot cancelled.bmp` | 只读校验大归档在 250 ms 被取消（截于 1400 ms）：运行条消失；`校验发布归档` 展开，琥珀色 `verify-archive cancelled: child process terminated; no result recorded` + “已取消：子进程树已被终止，未记录校验结果。未写入任何文件（只读检查）；需要时请重新点击“校验归档”。”；无结果卡/无 `release_verify_result`；按钮恢复可用；`校验索引签名` 折叠（含新 `从归档结果填入索引校验` 按钮）；自动只读评审基线（`发布就绪 / 风险: 中 / 仅报告 / 1 警告`）；日志 5 行：取消行 + `[verify-archive] command: release --verify-archive …/big.zip --json` + `[release] hello-f1: READY (report-only, rc=0)`。 |
| `2026-12-31-workbench-archive-async-cancelled-archive.png` | cwd=`async-cancelled-archive-run`：`--workspace $ROOT/.work/fixtures/large --select hello-f1 --tab release --archive-name cancel.zip --archive-async-demo --async-cancel-after 500 --shot-after-ms 2600 --frames 3 --screenshot cancelled-archive.bmp` | 36 MiB 归档在 500 ms 被取消（截于 2600 ms）：归档行下方琥珀色 `release archive cancelled: child process terminated; no result recorded`；无归档结果/无部分报告（`release_result` 未被替换，自动评审为 report-only 基线）；日志 6 行：`[ui] CJK font`、`[catalog] loaded`、`[release] hello-f1: CANCELLED (pack+archive)`、`[release] command: release … --archive --archive-name cancel.zip --json`、`[release] cancelled run: cleaned 1 staging dir(s) under …/async-cancelled-archive-run (no partial stage kept)` + `[release] hello-f1: READY (report-only, rc=0)`；`.dist.rmtool-release-*` staging 已清理、`dist/` 未发布；按钮恢复可用。 |
| `2026-12-31-workbench-archive-async-complete.png` | cwd=`async-complete-run`：`--workspace $ROOT/.work/fixtures/ws --select hello-f1 --tab release --archive-name async-complete.zip --archive-with-index --archive-key $ROOT/.work/fixtures/keys/ed25519.key --archive-pub $ROOT/.work/fixtures/keys/ed25519.pub --archive-async-demo --shot-after-ms 1800 --frames 3 --screenshot complete.bmp` | 签名归档 + 索引异步完成：绿色内联 `release archive OK: …/async-complete.zip (10563 bytes, 6 entries, sha256 d9be780f…f86603) · index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`；摘要胶囊 `发布就绪 / 风险: 中 / 已生成归档 / ZIP 6 条目 / 索引 1 模组 / ed25519 已签名 / 1 警告`、`ok=true mode=pack rc=0`；`归档:`/`索引:`/`发布归档:`/`归档条目 (6)`（含 `index.json`/`index.json.sig`）；`校验索引签名` 自动展开并已由归档结果预填 `index.json`/`index.json.sig`/`ed25519.pub`（绿色自动填入说明 + 标题行 `从归档结果填入索引校验`）；日志 8 行含 `[release] command: … --with-index --archive-name async-complete.zip … --key … --pub … --json` 与 `[index-verify] prefilled from archive result: index=… sig=… pub=… (auto; …)`。 |
| `2026-12-31-workbench-archive-async-prefill.png` | cwd=`async-prefill-run`：`--workspace $ROOT/.work/fixtures/ws --select hello-f1 --tab release --verify-async-demo $ROOT/.work/fixtures/prebuilt/signed/async-signed.zip --pack-pub $ROOT/.work/fixtures/keys/ed25519.pub --shot-after-ms 1600 --frames 3 --screenshot prefill.bmp` | 只读 `verify-archive` 成功后自动预填：`校验发布归档` 结果卡（`归档校验通过 / rc=0 / 6 条目 / 索引 1 模组 / 索引已签名（仅格式检查）`、`mode=verify-archive`、sha256/条目/`.rmod`/索引摘要、两条格式检查警告）+ 绿色“已在下方的“校验索引签名”自动填入索引路径（归档同目录的 index.json + 签名）；如公钥为空请填写 --pub，再点击“验证索引签名”。”；下方 `校验索引签名` 展开，`索引文件` = `…/prebuilt/signed/index.json`、`公钥（--pub）` = `…/fixtures/keys/ed25519.pub`（Pack 公钥回退）、`签名文件（--sig）` = `…/prebuilt/signed/index.json.sig`，绿色自动填入说明；标题行 `验证索引签名` + `从归档结果填入索引校验`；日志含 `[verify-archive] verify-archive OK: …/async-signed.zip (10518 bytes, 6 entries, sha256 …)`、`[verify-archive] command: release --verify-archive … --json`、`[index-verify] prefilled from verify-archive result: index=… pub=… (auto; …)`、`[release] hello-f1: READY (report-only, rc=0)`。 |
| `2026-12-31-workbench-archive-async-large-complete.png` | cwd=`async-large-complete-run`：`--workspace $ROOT/.work/fixtures/large --select hello-f1 --tab release --archive-name big.zip --archive-async-demo --shot-after-ms 5000 --frames 3 --screenshot large-complete.bmp` | 36 MiB 归档异步完成（截于 5000 ms，实测归档约 1.7–3.6 s）：绿色内联 `release archive OK: …/big.zip (37768957 bytes, 4 entries, sha256 bed1453a…70c4d728)`；摘要胶囊 `发布就绪 / 风险: 中 / 已生成归档 / ZIP 4 条目 / 1 警告`；`归档: …/hello-f1-1.0.0.rmod (37763048 bytes) · sha256 49657e4d…d6eef4 · signed=false verified=false`、`发布归档: …/big.zip (37768957 bytes, 4 条目) · sha256 bed1453a…`、`归档条目 (4): RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, release.json · manifest SHA256SUMS (sha256 a6242aaf…)`；日志 6 行含 `[release] bundle: …/big.zip (sha256 …, 37768957 bytes, entries=4: RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, release.json)` 与 `[release] command: … --archive --archive-name big.zip --json`。 |

截图命令（在 worktree 根；`ROOT=$PWD`、`RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`、`BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-async/rmworkbench`）：

```sh
# 夹具（不提交）
mkdir -p .work/fixtures/{ws,large,prebuilt,keys}
cp -r "$RELINK/sdk/runtime-mod/examples/hello-f1" .work/fixtures/ws/hello-f1
cp -r "$RELINK/sdk/runtime-mod/examples/hello-f1" .work/fixtures/large/hello-f1
# large: 6 x 6 MiB deterministic pseudo-random assets (payload_0..5.bin)
TMPDIR=$PWD/.work/tmp python3 -B -m rmtool --relink "$RELINK" pack keygen --out .work/fixtures/keys
TMPDIR=$PWD/.work/tmp python3 -B -m rmtool --relink "$RELINK" release .work/fixtures/ws/hello-f1 --archive --with-index \
  --archive-name async-signed.zip --out .work/fixtures/prebuilt/signed --key .work/fixtures/keys/ed25519.key --pub .work/fixtures/keys/ed25519.pub --json
TMPDIR=$PWD/.work/tmp python3 -B -m rmtool --relink "$RELINK" release .work/fixtures/large/hello-f1 --archive \
  --archive-name big.zip --out .work/fixtures/prebuilt/large-archive --json
export SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software TMPDIR=$PWD/.work/tmp
mkdir -p .work/shots/{async-running-run,async-cancelled-run,async-cancelled-archive-run,async-complete-run,async-prefill-run,async-large-complete-run}
(cd .work/shots/async-running-run && "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/large" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --archive-name big.zip --archive-async-demo --shot-after-ms 800 --frames 3 --screenshot "$ROOT/.work/shots/running.bmp")
(cd .work/shots/async-cancelled-run && "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --verify-async-demo "$ROOT/.work/fixtures/prebuilt/large-archive/big.zip" --async-cancel-after 250 --shot-after-ms 1400 --frames 3 --screenshot "$ROOT/.work/shots/cancelled.bmp")
(cd .work/shots/async-cancelled-archive-run && "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/large" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --archive-name cancel.zip --archive-async-demo --async-cancel-after 500 --shot-after-ms 2600 --frames 3 --screenshot "$ROOT/.work/shots/cancelled-archive.bmp")
(cd .work/shots/async-complete-run && "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --archive-name async-complete.zip --archive-with-index --archive-key "$ROOT/.work/fixtures/keys/ed25519.key" --archive-pub "$ROOT/.work/fixtures/keys/ed25519.pub" \
  --archive-async-demo --shot-after-ms 1800 --frames 3 --screenshot "$ROOT/.work/shots/complete.bmp")
(cd .work/shots/async-prefill-run && "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --verify-async-demo "$ROOT/.work/fixtures/prebuilt/signed/async-signed.zip" --pack-pub "$ROOT/.work/fixtures/keys/ed25519.pub" \
  --shot-after-ms 1600 --frames 3 --screenshot "$ROOT/.work/shots/prefill.bmp")
(cd .work/shots/async-large-complete-run && "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/large" --rmtool-root "$ROOT" --select hello-f1 --tab release \
  --archive-name big.zip --archive-async-demo --shot-after-ms 5000 --frames 3 --screenshot "$ROOT/.work/shots/large-complete.bmp")
# BMP -> PNG (PIL) 后复制为 docs/evidence/2026-12-31-workbench-archive-async-*.png
```

产物（一次真实运行；确定性归档字节可复现）：`async-complete-run/dist`：`async-complete.zip` 10,563 B（sha256 `d9be780f2d77e538a3c511a1b22d6bef49b0cf4ab0f9a9bafa4b41efa3f86603`，6 条目，manifest `SHA256SUMS` sha256 `09c48ae288a89ba47bf279fb566c3d55cb89ed59b7ed41b9c680d578b1b8be78`）、`hello-f1-1.0.0.rmod` 2,032 B（sha256 `3527827d96f2e2381791023104e5afaf8e90a30aba564ea36cf9b34db62e218d`，`signed=true verified=true`）、`index.json` 383 B、`index.json.sig` 97 B、`release.json` 4,086 B、`RELEASE.md` 3,520 B；`async-large-complete-run/dist`：`big.zip` 37,768,957 B（sha256 `bed1453acb6996327d6465737f16d865b218d95fa68f9f6683d5d05870c4d728`，4 条目，manifest sha256 `a6242aafee31e0ce2e3c1a60c593fbe432a6f792a7c0487b7dd8f122d59850fc`）、`hello-f1-1.0.0.rmod` 37,763,048 B（sha256 `49657e4d9e27ac3175f56dd43e7d9feadb83ea9c9a3b8ad0b36edcc8a0d6eef4`，`signed=false verified=false`）、`release.json` 3,142 B、`RELEASE.md` 2,623 B。`prebuilt/signed/async-signed.zip` 10,518 B（6 条目）。

## 3. 改动文件

- 修改：`workbench/src/main.cpp`（`AsyncJob`/`AsyncAction`/`format_elapsed_seconds`/`elapsed_label`/预填与 staging 辅助；`AppState` 新增 `async`/`qa_*`/`*_cancelled`/`release_index_verify_*_prefill`/`release_index_prefill_source`/`release_stage_*`；`reset_release` 先取消+join 并清来源/staging/取消标记；四个 `run_*` 重构为 `prepare_*`+`apply_*_outcome` 薄封装并新增 `start_*`/`cancel_async_action`/`poll_async_job`/`start_async_job`；`draw_release_async_strip`；`draw_release_tab` 运行条/禁用/自动评审跳过/取消内联/`index_prefill_visible` 布局；`draw_release_verify_section` 运行中/已取消/自动预填提示；`draw_release_index_verify_section` `从归档结果填入索引校验` 按钮/自动填入说明/运行中/已取消；`release_header_controls` 增 `disabled`；`release_review` 维护预填来源；`--self-test` 新增 `self_test_release_async_pure`/`self_test_release_async`/`self_test_wait_async`/`async_wait_process_dead`/`async_pseudo_random` + 末尾 `archive_async=ok prefill=ok large_archive=ok`；`print_usage`；`main` 新启动参数/异步 demo 钩子/`--shot-after-ms` 截图循环/退出清理）。
- 修改：`workbench/src/rmtool_bridge.h`（`<atomic>` + `run_rmtool_cancellable`/`run_rmtool_json_cancellable` 声明）、`workbench/src/rmtool_bridge.cpp`（`prepare_run_env` 共用；POSIX 进程组 `fork/execvp+poll+SIGTERM/SIGKILL`；Windows Job Object 取消；同步 API 行为不变）。
- 新增：本证据 + `docs/evidence/2026-12-31-workbench-archive-async-{running,cancelled,cancelled-archive,complete,prefill,large-complete}.png`（6 张 1360×860）。
- **未改**：`rmtool/`（Python 全部）、`tests/`、`workbench/CMakeLists.txt`、`workbench/src/` 其他文件、`third_party/`、`.github/`、`workbench/README.md`、顶层 `README.md`/`docs/ROADMAP.md`/`docs/TUTORIAL.md`/`docs/AUTHORING.md`/`docs/CHANGELOG.md`、Relink 检出、其他 worktree/main worktree；未 push。

## 4. 验证

### 4.1 构建

```sh
cd /home/elite/Projects/MHGUXX-RM-Tools
TMPDIR=$PWD/.work/ui-archive-async/.work/tmp cmake -S .work/ui-archive-async/workbench -B .work/build-ui-async -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
TMPDIR=$PWD/.work/ui-archive-async/.work/tmp cmake --build .work/build-ui-async -j 12
```

→ 成功（系统 SDL3 3.4.22；`main.cpp`/`rmtool_bridge.cpp` 无 warning/error）；`workbench/CMakeLists.txt` 未改。另用 `g++ -std=c++17 -Wall -Wextra -fsyntax-only` 检查 `rmtool_bridge.cpp` 无告警。

### 4.2 `--self-test`（worktree 根执行，绝对路径）

```sh
BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-async/rmworkbench
RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink
PORTS=/home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src
TMPDIR=$PWD/.work/tmp $BIN --self-test --relink "$RELINK" --workspace "$RELINK/sdk/runtime-mod/examples" --rmtool-root "$PWD" --ports "$PORTS"
```

→ rc 0（`cryptography 51.0.1`；异步/取消/预填/大夹具全部真实执行）：

```
workbench self-test OK: mods=23 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok archive_async=ok prefill=ok large_archive=ok
```

自检 stderr 实测行：

```
self-test: release_async: large fixture 36 MiB (6 x 6 MiB): async archive 3.60s, async verify-archive 0.80s
```

不带 `--ports` 同命令（rc 0，无 `ports=…` 段）：

```
workbench self-test OK: mods=23 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok archive_async=ok prefill=ok large_archive=ok
```

> 注：当前本地 Relink 检出 examples 扫描到 `mods=23`（与上批一致；本批未改 Relink，仅只读 examples 与运行 CLI；检出里 `mhxx/runtime/config.*` 的未提交改动非本批操作）；`--self-test` 全部通过。旧 token 从 `pack=signed` 到 `agent=ok` 顺序/写法不变，新 token 仅追加在末尾。

`--self-test-authoring` / `--self-test-locale` / `--self-test-install`：

```
authoring self-test OK: mods=23 ready=21 templates=14 available=14 edges=2 problems=2
locale self-test OK: languages=2 preview=6 write=false
install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok
```

（`authoring` 的 `problems=2` 为当前上游 examples 既有数据问题，rc0，与本批无关。）

### 4.3 16-tab 冒烟

`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software TMPDIR=$PWD/.work/tmp $BIN --relink "$RELINK" --workspace "$RELINK/sdk/runtime-mod/examples" --rmtool-root "$ROOT" --select hello-f1 --tab N --frames 3`（`N=0..15`）与 16 个命名别名（`manifest/check/load-plan/audit/inspect/files/locales/builder/pack/catalog/ports/run/diagnostics/release/coexist/agent`）全部 **rc 0**（32 次），stderr 为空；cwd 为空夹具，无新文件写出。`--help` 列出全部新参数。

### 4.4 全量 Python 测试（未改 Python/测试）

```
TMPDIR=$PWD/.work/tmp env -u MHGUXX_RELINK python3 -B -m unittest discover -s tests
→ Ran 832 tests in 132.063s
OK (skipped=49)          # rc 0

MHGUXX_RELINK="$RELINK" TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests
→ Ran 832 tests in 133.622s
OK                        # rc 0（0 skipped）
```

计数：`git diff --name-only a0567b8 -- rmtool tests` 为空；`tests/test_*.py` 未改。

### 4.5 其他检查

- `git diff --check` 干净；worktree 仅 `workbench/src/main.cpp`、`workbench/src/rmtool_bridge.h/.cpp`、本证据 + 6 张 PNG 变更/新增；`rmtool/`、`tests/`、`workbench/CMakeLists.txt`、`workbench/README.md`、顶层文档、`.github/` 未改。
- 本批未改 Relink 检出（仅只读 `examples/hello-f1` 与运行 CLI）；`git -C $RELINK status --short` 当前显示 `mhxx/runtime/config.c/h/config_store.c` 已有未提交改动（非本批操作，本批未写入 Relink）；examples 下无 `.work`。
- 不写 `/tmp`：`TMPDIR=$PWD/.work/tmp`；CLI 临时文件走 `tempfile`/`TMPDIR`；自检夹具/密钥/大夹具在 `.work/workbench-selftest/` 后清理；截图夹具/产物在 `.work/fixtures`、`.work/shots` 后清理（完成后已删除）；密钥样本仅在 `.work/fixtures`（gitignored）；取消的 staging 目录由工作台清理（自检验证无残留；截图运行目录检查无 `.…rmtool-release-*`/`dist/` 残留）。
- 运行中/取消/完成三种截图均通过真实 CLI + 启动参数驱动；截图进程退出时若归档仍在运行由 `cancel_async_action` 终止并清理 staging。

## 5. 限制与未验证

- **取消语义**：取消 = 终止子进程树 + 不记录结果；**已发布**的归档产物（若在 CLI 发布阶段之后才取消）仍留在 `--out`，需自行删除或 `--force` 重跑；staging 清理只覆盖 `.<out name>.rmtool-release-*` 且只删本次运行新建的目录（运行前已存在的同名目录保留；若 CLI 在极其异常的情况下把 staging 放在别处则不会清理）。取消发生在 `collect/pack` 阶段时 `verify` 的 `.rmod` 临时文件随 staging 删除（截图/自检实测 `dist/` 未发布、无 staging 残留）；**未测试**在 `os.replace` 发布瞬间取消的竞态（可能出现部分发布文件，UI 仍不显示结果）。
- **取消/进度粒度**：进度条是**不确定动画**（无百分比/阶段/分区进度；CLI 不输出进度协议）；`已用时间` 从 worker 启动（含 Python 启动）算起，每帧刷新；取消响应 ~50 ms 轮询 + 进程终止/回收（POSIX SIGTERM→400 ms→SIGKILL；Windows TerminateJobObject→2 s 宽限）；`取消` 后到 UI 显示 cancelled 通常 < 0.5–1 s（极端卡死进程最长 3 s 硬上限）。无“取消中…”中间态（点击后立即置 `cancelling <action>` 状态/日志，下一次 poll 即进入 cancelled；若子进程恰好先完成，则以取消优先、不记录结果）。
- **并发/线程**：同一时刻仅一个后台 Release 动作（跨动作互斥）；`Index/Install/Author CI` 等其它同步动作在后台动作运行期间同样禁用（header controls），但非 Release 页的同步动作（Check/Pack 页/诊断等）不会被阻止，可与后台 Release 并行（它们不写 Release 输出/不共享 `release_result`）；后台动作期间切换模组/重扫/保存会取消并丢弃正在运行的动作（不应用到新选择）。
- **自动预填边界**：只有“成功”的 `release --archive --with-index`（`ok=true` 且 index 记录完整）或“成功”的 `verify-archive`（且归档同目录存在 index 文件）才预填；失败/致命/取消不预填、不清手填值；“手填 vs 自动”以“字段是否等于上次自动填入值”判定（若用户手输恰好等于自动值，会被视为自动并在下次预填时替换；把字段清空后下次结果仍会重新填入）；`verify-archive` 不认证签名，预填的 pub 来自归档 `--pub` 或 Pack 页公钥（可能为空，需要手填）；`index-verify` 仍只验证索引签名 + 结构，不验证归档/条目/内容；`--with-index`/`--key`/`--pub` 仍仅归档模式；只打包/只读评审不预填；显式按钮在 `reset_release` 清空结果后不可用（需新结果或手填），自动填入的路径输入在 reset 后保留（与旧“路径输入保留”一致），旧自动 tracker 保留以便后续新结果更新；`--key` 无 `--pub` 且无 Pack pub 时 pub 留空/保留手填值。
- **大归档基准**：数字来自本机共享构建机（`load average` 6–10、页缓存冷热差异大）；夹具为 6×6 MiB 伪随机文件（单文件 < 上游 8 MiB 限制），不能代表大量小文件、超大单文件（上游限制 8 MiB/文件）、慢磁盘/网络盘或 Windows 文件系统；仅测归档/校验/只打包，未测 install/多归档索引；峰值 RSS 来自 `wait4` 子进程（`rmtool` + 上游子进程整体子树的最大单进程 RSS，不含 C++ Workbench 本身 ~40–60 MiB）；未做 Python/上游性能优化（分析见 §1.3），未改 `rmtool/`；自检只打印实测耗时，不做绝对时间断言（仅断言产物 > 30 MiB/4 条目/sha256 一致与功能正确）。
- **平台/交互**：Linux 离屏 + 系统 SDL3 + 真实 CLI + 启动参数驱动验证；Windows 的分支（CreateProcessW + Job Object + PeekNamedPipe 取消、`async_wait_process_dead` 的 `OpenProcess` 路径）**本机未编译/未实机运行**（按既有 Windows 桥接模式编写，随 CI 的 Windows 构建/测试验证）；未在真实 Windows/macOS 桌面点击 `取消`/`从归档结果填入索引校验`/新按钮；`--shot-after-ms`/`--async-cancel-after` 仅用于截图/QA；`--*-async-demo` 启动即真实运行并写盘/写日志（仅用于截图/QA），正常桌面使用为按钮点击；`--frames` 在运行中结束（无 `--shot-after-ms`）会取消并清理归档。
- **布局**：1360×860 中文 dark 验证；运行条占一行卡片高度（归档模式 4 行 + 运行条后评审区相应变矮/滚动）；`verify-archive` 结果 + 自动预填 `校验索引签名` 同时展开时 `dist_h` 取剩余高度（评审区保留 80 px），1360×860 下两张卡与预填字段完整可见；更小窗口/英文/浅色未单独截图（新文案均有 `tr()` 英文）；长路径在输入框内截断（tooltip/日志/命令回显完整）；显式按钮位于 `校验索引签名` 标题行右侧。
- **未做/后续**：无真实进度百分比/阶段（可解析子进程输出或让 CLI 输出进度协议）；无取消后的自动重试/清理“已发布但半套”的产物；无多任务队列/跨动作并行；不持久化历史/耗时统计；`verify-archive` 仍不认证签名、`verified` 语义不变；大归档性能优化（流式 verify / 去掉重复读+哈希）留给后续并需配套 Python 测试；未在 Windows 实机验证取消与进程树终止。

## 6. 建议文档文字（本批未改 README/顶层文档，由 Lead 合并后同步）

**`workbench/README.md`**（发布页条目/启动参数表/自检/截图/限制中追加；以下为建议文字）：

> **2026-12-31 发布异步化 + 自动预填 + 大归档基准**：发布页四个长动作（`release --archive`（含 `--with-index`/`--key`/`--pub`）、只打包 `release`、只读 `verify-archive`、只读 `index-verify`）改为后台 worker 线程执行：界面不冻结，工具栏下方显示不确定动画进度条 + 动作名 + `已用 N.N 秒` + 红色 `取消` 按钮；运行中相关动作按钮禁用（重复/并发启动被拒绝：`<动作> refused: another action is running`），`取消` 立即终止子进程树（POSIX 进程组 `setpgid` + SIGTERM→SIGKILL；Windows Job Object `TerminateJobObject`；`rmtool_bridge` 新增 `run_rmtool_cancellable`/`run_rmtool_json_cancellable`，旧同步 API 不变），取消后状态 `*_cancelled`/`status="release archive cancelled"` 等、不记录部分结果（旧 `release_result` 保留）、归档/只打包清理本次 staging `.…rmtool-release-*`；切模组/重扫/保存/退出时取消并 join worker。成功/失败/致命的字段、内联文案、日志与同步路径完全一致（旧 `run_*`/`--release-archive-demo`/`--verify-archive` 等同步参数行为不变）。`校验索引签名` 新增自动预填：`release --archive --with-index` 成功 → `index.json` + `index.json.sig` + `--pub`/Pack 公钥（仅空/上次自动值，手填不覆盖，自动展开并日志 `[index-verify] prefilled from archive result: …`）；`verify-archive` 成功且归档同目录存在 `index.json`（+`.sig`）→ 同理（`prefilled from verify-archive result`）；标题行新增显式 `从归档结果填入索引校验`（强制覆盖索引/签名；无候选 pub 时保留 pinned `--pub`；不执行命令）。`--self-test` 末尾追加 `archive_async=ok prefill=ok large_archive=ok`（在 `agent=ok` 之后；旧 token 顺序不变）；新增启动参数 `--archive-async-demo`/`--pack-async-demo`/`--verify-async-demo FILE`/`--index-verify-async-demo FILE`/`--async-cancel-after MS`/`--shot-after-ms MS`；6 张 1360×860 截图；36 MiB 夹具基准（归档 ~1.7–3.6 s、verify ~0.38–2.1 s（热/冷缓存）、峰值 RSS 约 62–74 MiB；未改 Python，`rmtool/` 零改动，832 tests 不变）；详见 [`2026-12-31-workbench-archive-async.md`](2026-12-31-workbench-archive-async.md)。**限制**：进度条为不确定动画（无百分比/阶段）；取消不删除已发布产物；自动预填只在成功结果后、以“字段==上次自动值”判定手填；Windows 取消分支未实机验证；`verify-archive` 仍不认证签名、`index-verify` 仍仅校验索引签名+结构、`verified` 语义不变。

**顶层 `README.md` / `docs/ROADMAP.md` / `docs/TUTORIAL.md` / `docs/CHANGELOG.md`**：

> - **Workbench 发布异步化（2026-12-31 第十七批）**：归档/只打包/`verify-archive`/`index-verify` 后台 worker + 不确定进度条 + 已用时间 + `取消`（终止子进程树、无部分结果、清理 staging、防重复/并发、reset/退出 join）；`--with-index` 归档与 `verify-archive` 成功后自动预填 `校验索引签名`（手填不覆盖；显式 `从归档结果填入索引校验`）；36 MiB 大归档基准（归档 1.7–3.6 s、verify 0.37–2.1 s、峰值 RSS 约 62–74 MiB；未改 Python）；`--self-test` 追加 `archive_async=ok prefill=ok large_archive=ok`；新启动参数 6 个；6 张 1360×860 截图；证据 `2026-12-31-workbench-archive-async.md`。**剩余/后续**：百分比/阶段进度、发布阶段竞态取消的清理、多任务队列、流式 verify/去重复读哈希的 Python 性能优化、Windows 实机取消验证。

## 合并与最终 CI（2026-12-31）

- 合并 `feat/archive-async`（`b6b3206`）到 `main`（当时含 provider/controller 模板、Builder 12 类型）→ `cb5bf77`；`workbench/src/main.cpp` 冲突：保留 async 块 + Builder 新增块；补回 Builder 自测函数结尾 `return true; }`；`AsyncJob` 增加仅复制结果/元数据的拷贝构造/赋值（不复制线程/原子标志），使 Builder 纯测试的 `AppState` 临时拷贝可编译；`Builder` 纯测试里 `fresh()` 的 `AppState` 语义不变。
- 合并后重建 `.work/build-main`：`--self-test --ports` rc0 → `... agent=ok builder_more=ok archive_async=ok prefill=ok large_archive=ok replace=ok multfind=ok`（含 36 MiB 异步归档/校验实测打印）；`--self-test-authoring` `mods=23 ready=21 templates=17 available=17 edges=2 problems=2`；16-tab 冒烟 rc0；全量 Python 默认 **850 tests OK（56 skipped）**、`MHGUXX_RELINK` **850 OK（0 skipped）**。
- **公开仓库 Actions（`743c51b`）**：`RM tools tests` run **`52854219336`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；850 tests）；`RM Workbench build` run **`52854219341`** **ubuntu-latest + windows-latest 均 success**（Windows 上 async Job Object 取消/大归档自检、Builder 12 类型、替换/正则/多文件搜索、Agent 页全部编译+自检通过）。
- 未验证：真实 Windows/macOS 桌面点击取消/替换/输入法（CI 仅构建+自检）；真实进度百分比/阶段；`verify` 流式优化未做（基准显示当前可接受）。
