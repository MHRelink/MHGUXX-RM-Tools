# RM Workbench 发布页：`--archive` 打包归档选项 + `bundle` 摘要 + `--verify-archive` 只读校验面板（2026-12-30）

> 触发：`rmtool release` 已支持 `--archive [--archive-name FILE]`（确定性发布 ZIP + `SHA256SUMS` + `bundle` 字段）与 `release [MOD_DIR] --verify-archive FILE [--json]`（只读校验），但 Workbench 发布页仍只调用 `--report-only`，没有归档/校验 UI。本批在独立 worktree `.work/ui-release-archive`（分支 `feat/workbench-archive`，基 `main = f2b1fbf`，任务 `task-77`）完成；**只改 `workbench/src/main.cpp`、文档与证据截图**，不改 Python `rmtool/`/测试/CLI/JSON 契约/`--tab` 0..14 映射，不改既有 `--self-test`/`--self-test-*` token 与顺序（仅在 `find=ok` 后追加 `archive=ok`）；不 push。

## 1. 交付内容

### 1.1 发布页 `打包发布归档（--archive）`（`workbench/src/main.cpp`）

- 工具栏新增复选框 **`打包发布归档（--archive）`**（`state.release_archive`）。**未勾选**：主按钮仍为只读 `运行发布检查`（`rmtool release <mod> --report-only --json`），行为/文案/自动检查不变；**进入页面/切换模组时的自动检查始终只读**（即使复选框已勾选，`run_release_review` 仍只跑 `--report-only`）。**勾选**：主按钮变为 `运行发布归档`，点击才真正执行 `rmtool release <mod> --archive [--archive-name FILE] [--out DIR] [--force] --json`（写文件）。
- 勾选后展开第二行：
  - `归档名（--archive-name）` 输入框（占位 `<id>-<version>-release.zip`；仅非空时传 `--archive-name`；纯文件名/无路径分隔符/无 `..`/`.rmod` 后缀/保留名/与报告/清单/索引冲突等由 CLI 校验并以 exit 2 报错显示）。
  - `输出目录（--out）` 输入框（占位 `dist（当前工作目录）`；留空不传 `--out`，CLI 默认 `dist` 相对 Workbench 进程工作目录；非空原样传 `--out`）。
  - `覆盖已有产物（--force）` 复选框（已有 `.rmod`/`release.json`/`RELEASE.md`/同名 ZIP 时由 CLI 拒绝，需勾选才传 `--force`）。
- 归档结果复用评审区：`release_result` 存 pack 模式报告（`mode=pack`、`archive` 为 `.rmod`、`bundle` 为 ZIP），摘要卡/五项检查/手动清单照常渲染；新增：
  - 摘要胶囊：`已生成归档`（`archive` 对象）/ `未生成归档`（pack 模式但失败/无归档）/ `仅报告`（report-only）、`ZIP N 条目`（`bundle` 有效时，tooltip 含路径/sha256/大小）、错误/警告计数。
  - 摘要小字行（`TextWrapped`，过长换行）：`归档: <rmod> (<size> bytes) · sha256 … · signed=… verified=…`、`发布归档: <bundle.zip> (<size> bytes, N 条目) · sha256 …`、`归档条目 (N): RELEASE.md, SHA256SUMS, <id>-<version>.rmod, release.json · manifest SHA256SUMS (sha256 …)`。
  - 工具栏下方内联绿色结果行：`release archive OK: <zip path> (<size> bytes, N entries, sha256 …)`；失败为红色 `release archive failed (rc=1): <首个 error>`。
  - 日志：`[release] <mod>: READY|NOT READY (pack+archive, rc=N)` + `[release] bundle: <path> (sha256 …, <size> bytes, entries=N: <names>)` + `[release] command: release <mod> --archive … --json`。
  - `Copy summary`（`release_summary`）在 report-only 摘要不变的前提下，归档报告追加 `bundle: <name> (<size> bytes, entries=N)`、`bundle path:`、`bundle sha256:`、`bundle entries:`、`bundle manifest: SHA256SUMS (sha256 …)`（位于 errors/warnings 之后、`manual checklist:` 之前）。
- 错误处理：
  - 校验失败或 `--with-index` 失败（exit 1、stdout 有效 JSON）：报告进评审区（`ok=false`、errors 可见、`bundle: null`、`archive not built` 胶囊），评审区保留错误；内联/日志显示失败原因；不产生 ZIP（CLI 契约）。
  - 致命错误（exit 2、无 JSON：已有产物未 `--force`、非法归档名、`--report-only`+`--archive`、缺 Relink 等）：**保留上一次评审报告**，在归档行下方显示红色 `release archive failed (rc=2): rmtool: error: …`，日志记录 `[release] <mod>: NOT READY (pack+archive, rc=2)` + CLI 错误 + 命令。
  - 纯辅助 `release_archive_options_error(report_only, archive, archive_name)` 校验 CLI 致命组合（`--archive requires pack mode: it cannot be combined with --report-only`、`--archive-name requires --archive`）；UI 运行路径不会同时传 report-only+archive，自检另用真实 CLI 验证这两种组合均 exit 2 且不写文件。
- 不改签名/密钥 UI：不暴露 `--key`/`--pub`/`--with-index`/`--siblings`；`pack`/`index`/`install` 区段与 `Use Pack key`/签名预填逻辑不变；签名归档/索引写入仍用 CLI 或既有 Index/Install 区块。

### 1.2 发布页 `校验发布归档（--verify-archive）` 只读面板

- 位置：发布页下方滚动区第一块（`draw_release_verify_section`），可折叠；**默认折叠**，标题行即输入行：`校验发布归档` + 提示 `rmtool release --verify-archive` + `--verify-archive` 路径输入（占位 `发布归档 .zip 路径`）+ `…` 文件选择（`DialogTarget::VerifyArchive`）+ 主按钮 `校验归档`。折叠时仍可输入/选择/点击校验；点击后自动展开显示结果卡。
- 运行：`rmtool release --verify-archive <abs path> --json`（**不传 MOD_DIR**；不要求选中模组；无 `--relink` 也可——bridge 仅在配置了 relink 时前置 `--relink`，CLI verify 模式忽略它）。路径相对 Workbench 工作目录解析为绝对路径。**只读**：不写任何文件。
- 结果卡（`ui::card_begin("release-verify-result")`）：
  - 胶囊：`归档校验通过`（绿）/ `归档校验失败`（红）、`rc=0|1`、`N 条目`、`M 错误`（有错时）；右侧等宽 `mode=verify-archive`。
  - 归档行：`归档: <bundle.path>`；`sha256 <bundle.sha256> · <size> 字节 · N 条目 · manifest SHA256SUMS`；`条目 (N): RELEASE.md, SHA256SUMS, …, release.json`。
  - 摘要行：`模组: <id> <version>`、`.rmod: <file> (<size> 字节) sha256 … signed=… verified=…`、`索引: index.json (N 个模组, signed|unsigned)` 或 `索引: 无`。
  - 失败：`错误 (N)` 红色列表（`draw_release_messages` 复用；如 `SHA256SUMS: sha256 mismatch for '…'`、`archive: release.json sha256 … does not match '…'`、坏 CRC 的 `cannot read entry … Bad CRC-32`）；`警告 (N)` 琥珀色列表（签名归档/index 签名仅格式检查提示）。
  - 致命（exit 2、无 JSON：文件缺失/不可读/参数错误）：只显示红色 `verify-archive failed (rc=2): rmtool: error: archive not found: …` + 提示“未写入任何文件”。
  - 卡片下固定提示：`只读校验：未写入任何文件。仅校验清单/条目/跨文件一致性，不认证 Ed25519 签名（发布者身份请用 pack verify --ed25519-pub / install --index-sig --pub）。`
- 日志：`[verify-archive] verify-archive OK: <path> (<size> bytes, N entries, sha256 …)` 或 `verify-archive FAILED (N error(s), rc=1): <path>` + 逐条 `error:`，或致命 `verify-archive failed (rc=2): rmtool: error: …`；附 `[verify-archive] command: release --verify-archive <path> --json`。顶栏状态 `verify-archive OK` / `verify-archive failed`。
- 无模组时：发布页上半区显示空状态（`未选择模组`，提示下方校验/分发/CI 仍可用），校验区块仍显示并可运行；无 Relink 时顶栏 `Relink (未设置)`，日志命令不含 `--relink`。

### 1.3 状态与清理

- `AppState` 新增：`release_archive`（勾选）、`release_archive_name`、`release_archive_out`、`release_archive_force`、`release_archive_ran/ok/error/exit_code/log`；`release_verify_path`、`release_verify_ran/ok/result/error/log/exit_code`、`release_verify_open`（一次性展开标志）。
- `reset_release`（`load_manifest`/保存/工作区重扫 `scan_mods` 均经此路径）清除：`release_archive_ran/ok/error/exit_code/log`、`release_verify_ran/ok/result/error/log/exit_code/open`、评审缓存与 `release_result`；**可编辑选项保留**（`release_archive` 勾选、归档名/`--out`/`--force`、校验路径），与既有 Index/Install/CI 选项一致。`run_release_review` 切回只读评审时清除归档内联状态（避免摘要显示 report-only 而归档行残留 OK）；`run_release_archive` 清空 `release_error` 并把 pack 报告写入 `release_result`；`run_release_verify` 清空/更新校验状态。
- 切换工作区/重扫模组后不残留上一工作区的归档结果或“校验通过”卡片；已输入路径仍在，重新点击即可。

### 1.4 纯辅助 + 启动参数

- 纯辅助（`namespace` 内、无 ImGui/SDL 状态）：
  - `release_archive_options_error(report_only, archive, archive_name)`；
  - `build_release_args(mod, report_only, archive, archive_name, out_dir, force)`：report-only argv 逐字保持 `release <mod> --report-only --json`；归档 `release <mod> --archive [--archive-name NAME] [--out DIR] [--force] --json`（空值省略、`--json` 恒在末尾、永不同时含 `--report-only`）；
  - `build_verify_archive_args(file)` → `release --verify-archive <file> --json`；
  - `parse_bundle_summary(report)`：解析 `bundle {path,name,format,sha256,size,entries,manifest,manifest_sha256}`（release 与 verify 报告同形；`valid` 要求 path/sha256/size≥0/非空 entries；verify 中 `manifest_sha256: null` 容忍为空串）；
  - `parse_verify_archive_report(report, exit_code)`：`mode=verify-archive` + `bundle` + `errors[]` 才 `valid`；`ok = ok && exit 0 && errors 空`；解析 `mod`/`archive`/`index`/`warnings`；
  - `bundle_log_line`、`release_archive_ok_log_line`、`verify_archive_log_line`（OK/失败/致命文案）。
- 新增启动参数（`--help` 已列出）：
  - `--verify-archive FILE`：打开发布页、填入校验路径并立即运行一次只读校验（无需 `--relink`/模组；不写文件；`--tab` 可覆盖）；用于截图/QA 与快速校验。
  - `--release-archive-demo`：打开发布页、勾选 `打包发布归档` 并立即运行一次归档动作（**真实写入** `--out`/默认 cwd `dist`；仅用于截图/QA/演示，建议在 `.work/` 夹具 cwd 下使用）。
  - `--archive-name NAME`：预填可选归档名并勾选归档（本身不运行，不写文件）。
- 未新增 `-DRM_WB_QA` 脚本：现有 QA 构建/脚本不受影响；本批 4 张截图均用默认（非 QA）构建 + 上述启动参数完成。

### 1.5 `--self-test`

- 纯断言 `self_test_release_archive_pure`（选项组合/argv 逐字/bundle 与 verify JSON 解析/日志行/非法输入）。
- 真实流程 `self_test_release_archive`（`.work/workbench-selftest/` 内，全部清理；不写 `/tmp`）：
  1. report-only 评审基线：`mode=report`，`release_summary` 无 `bundle:`；
  2. `release --archive` 默认名到 `.work/workbench-selftest/release-archive-out`：`ok=true`、`mode=pack`、`bundle` 名称/路径/大小/4 条目/`SHA256SUMS` manifest、`.rmod` 记录、bundle 文件存在、条目=RELEASE.md/SHA256SUMS/`.rmod`/release.json、内联行/日志/`Copy summary` 含路径+sha256+条目；
  3. 自定义 `--archive-name selftest-custom.zip` + `--force` 覆盖：名称/路径/文件/日志；
  4. 真实 CLI 致命组合 `--report-only --archive` 与孤立 `--archive-name`：exit 2、错误文本匹配、输出目录文件列表不变（不写文件）；
  5. 已有产物未 `--force`：`run_release_archive` 返回 false、exit 2、错误含 `output already exists`+`--force`、内联/日志失败、上次 pack 报告保留；
  6. `--verify-archive` OK：`ok`、exit 0、`release_verify_open`、报告 `mode=verify-archive`、bundle 与归档记录一致、`mod` id/version、`.rmod` 文件名/sha256、无 index/errors/warnings、日志/面板；
  7. **清空 `bridge.relink` 且 `selected=-1`** 再校验：仍 OK、exit 0、不写文件（证明无需 Relink/模组）；
  8. 篡改：把 ZIP 内存储的 `.rmod` 字节中位翻 1 位（ZIP_STORED，直接定位原 `.rmod` 字节；测试注：未重算 CRC，故 CLI 先报坏 CRC，重算 CRC 的变体见截图夹具报 `SHA256SUMS` 不一致）→ 返回 false、exit 1、`ok=false`、`errors` 非空且含 `Bad CRC-32` 或 `sha256 mismatch`、bundle 记录仍可解析、bundle sha 改变、日志含 `FAILED`/`error:`；
  9. 缺文件：exit 2、无 JSON、`archive not found`、`verify-archive failed (rc=2)`；
  10. 工作区重扫 `scan_mods`：归档/校验/评审结果全部清空（`*_ran=false`、result 非对象、error/log 空、exit -1、`release_verify_open=false`），可编辑选项保留（`keep-option.zip`/路径/`--out`）；清理夹具并恢复 examples 选择。
- 输出末尾追加 `archive=ok`（`... graph=ok find=ok archive=ok`）；旧 token 顺序/写法不变。

### 1.6 截图（4 张 1360×860，中文 dark，Linux 离屏 + 系统 SDL3）

夹具（`.work/` 内，均已在下文命令前重建；不提交）：
- `.work/fixtures/ws/hello-f1`：`$RELINK/sdk/runtime-mod/examples/hello-f1` 的临时副本（真实 Relink 全程只读，未改 examples）。
- `.work/shots/archive-run/`：归档 cwd（`dist/` 写在这里）。
- `.work/fixtures/tampered-release.zip`：由 `demo-release.zip` 用 Python `zipfile` 重写、把 `hello-f1-1.0.0.rmod` 存储数据中位翻 1 位并重算 CRC → 校验报 `SHA256SUMS`/`archive` 哈希不一致（exit 1）。
- `.work/fixtures/empty/`：空工作区（无 Relink、无模组场景）。

| 文件（`docs/evidence/`） | 命令要点 | 内容 |
| --- | --- | --- |
| `2026-12-30-workbench-release-archive.png` | cwd=`archive-run`：`--relink $RELINK --workspace .work/fixtures/ws --rmtool-root $ROOT --select hello-f1 --tab release --archive-name demo-release.zip --release-archive-demo --frames 8 --screenshot archive.bmp` | `打包发布归档（--archive）` 已勾选、主按钮 `运行发布归档`、第二行 `归档名 demo-release.zip` + `输出目录 dist（当前工作目录）` + `覆盖已有产物（--force）`；绿色 `release archive OK: …/dist/demo-release.zip (7709 bytes, 4 entries, sha256 4dba7b85…f03a34b)`；摘要 `发布就绪 / 风险: 中 / 已生成归档 / ZIP 4 条目 / 1 警告`、`ok=true mode=pack rc=0`；`发布归档: …/demo-release.zip (7709 bytes, 4 条目) · sha256 …`、`归档条目 (4): RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, release.json · manifest SHA256SUMS (sha256 c277b61…d8f9b)`；下方 `校验发布归档` 标题行（折叠）；Index/Install 可见；日志 5 行含 `[release] hello-f1: READY (pack+archive, rc=0)`、`[release] bundle: …`、`[release] command: release … --archive --archive-name demo-release.zip --json` |
| `2026-12-30-workbench-release-verify-ok.png` | cwd=`verify-run`：`--select hello-f1 --tab release --verify-archive …/archive-run/dist/demo-release.zip --frames 8 --screenshot verify-ok.bmp` | 默认只读评审（`发布就绪 / 仅报告 / 1 警告`，`运行发布检查`、`打包发布归档` 未勾选）；`校验发布归档` 已展开：`归档校验通过 / rc=0 / 4 条目`、`mode=verify-archive`、归档路径、`sha256 4dba7b85… · 7709 字节 · 4 条目 · manifest SHA256SUMS`、4 条目名、`模组: hello-f1 1.0.0 \| .rmod: hello-f1-1.0.0.rmod (1832 字节) sha256 569c71ca… signed=false verified=false \| 索引: 无`、只读/不认证签名提示；日志 `[verify-archive] verify-archive OK: …` + 命令（无 MOD_DIR） |
| `2026-12-30-workbench-release-verify-fail.png` | cwd=`verify-fail-run`：`--select hello-f1 --tab release --verify-archive .work/fixtures/tampered-release.zip --frames 8 --screenshot verify-fail.bmp` | 篡改归档：`归档校验失败 / rc=1 / 4 条目 / 2 错误`、`mode=verify-archive`、归档路径 `tampered-release.zip`（sha256 `2a3bf5a9…` 已变）；`错误 (2)`：`SHA256SUMS: sha256 mismatch for 'hello-f1-1.0.0.rmod' (manifest 569c71ca…, actual f9f439d7…)`、`archive: release.json sha256 569c71ca… does not match 'hello-f1-1.0.0.rmod' (f9f439d7…)`；日志 `verify-archive FAILED (2 error(s), rc=1): …` + 两条 `[verify-archive] error:` + 命令 |
| `2026-12-30-workbench-release-verify-norel.png` | cwd=`verify-norel-run`：`env -u MHGUXX_RELINK … --workspace .work/fixtures/empty --rmtool-root $ROOT --verify-archive …/demo-release.zip --frames 8 --screenshot verify-norel.bmp`（未传 `--tab`/`--relink`/`--select`） | **无 Relink（顶栏 `Relink (未设置)`）、空工作区 0 模组（空状态 `未选择模组`）**；仍自动打开发布页并运行校验：`归档校验通过` 卡片与上一张一致；日志命令 `release --verify-archive …/demo-release.zip --json`（无 `--relink`）；下方 Index/Install/Author CI 仍可用 |

命令（在 worktree 根执行；`ROOT=$PWD`、`RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`、`BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-archive/rmworkbench`）：

```sh
# 夹具
mkdir -p .work/fixtures/ws .work/fixtures/empty .work/shots/archive-run
cp -r "$RELINK/sdk/runtime-mod/examples/hello-f1" .work/fixtures/ws/hello-f1
# 归档截图（cwd=archive-run，输出 dist/ 在夹具 cwd 下；examples 不被写）
(cd .work/shots/archive-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" \
  --select hello-f1 --tab release --archive-name demo-release.zip --release-archive-demo \
  --frames 8 --screenshot "$ROOT/.work/shots/archive.bmp")
# 篡改夹具：重写 ZIP、翻转 .rmod 中位字节并重算 CRC
python3 - <<'PY'
import zipfile, os
src='.work/shots/archive-run/dist/demo-release.zip'; dst='.work/fixtures/tampered-release.zip'
with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst+'.tmp','w') as zout:
    for info in zin.infolist():
        data=zin.read(info.filename)
        if info.filename=='hello-f1-1.0.0.rmod':
            b=bytearray(data); b[len(b)//2]^=0x5a; data=bytes(b)
        zout.writestr(info, data)
os.replace(dst+'.tmp', dst)
PY
# verify-ok / verify-fail / verify-norel
(cd .work/shots/verify-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" \
  --select hello-f1 --tab release --verify-archive "$ROOT/.work/shots/archive-run/dist/demo-release.zip" \
  --frames 8 --screenshot "$ROOT/.work/shots/verify-ok.bmp")
(cd .work/shots/verify-fail-run && SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --relink "$RELINK" --workspace "$ROOT/.work/fixtures/ws" --rmtool-root "$ROOT" \
  --select hello-f1 --tab release --verify-archive "$ROOT/.work/fixtures/tampered-release.zip" \
  --frames 8 --screenshot "$ROOT/.work/shots/verify-fail.bmp")
(cd .work/shots/verify-norel-run && env -u MHGUXX_RELINK SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software \
  "$BIN" --workspace "$ROOT/.work/fixtures/empty" --rmtool-root "$ROOT" \
  --verify-archive "$ROOT/.work/shots/archive-run/dist/demo-release.zip" \
  --frames 8 --screenshot "$ROOT/.work/shots/verify-norel.bmp")
# BMP → PNG（PIL 13.0.0）后复制为 docs/evidence/2026-12-30-workbench-release-*.png
```

截图在 worktree `.work/shots/`（已 gitignore）生成；仅 4 张 PNG 复制进 `docs/evidence/` 入库。归档产物（`.../archive-run/dist/`）中 `demo-release.zip` 7709 B、`hello-f1-1.0.0.rmod` 1832 B、`release.json` 3129 B、`RELEASE.md` 2607 B。

## 2. 改动文件

- 修改：`workbench/src/main.cpp`（AppState 归档/校验字段 + `reset_release`；纯辅助 `release_archive_options_error`/`build_release_args`/`build_verify_archive_args`/`parse_bundle_summary`/`parse_verify_archive_report`/`bundle_log_line`/`release_archive_ok_log_line`/`verify_archive_log_line`；`run_release_archive`/`run_release_verify`；`run_release_review` 清归档内联状态；`release_summary` 追加 bundle 行；`draw_release_verify_section` + `DialogTarget::VerifyArchive`；`draw_release_tab` 工具栏勾选/第二行/内联结果/摘要 bundle 行/布局高度（`archive_rows`）+ 下方插入校验区块；`print_usage`；启动参数 `--verify-archive`/`--release-archive-demo`/`--archive-name` 与启动运行钩子；`self_test_release_archive_pure`/`self_test_release_archive` + 末尾 `archive=ok`）。
- 文档：`workbench/README.md`（发布页归档/校验、启动参数表、自检、截图/运行/不写文件说明、已知限制、第十四批验证汇总）、`README.md`（工作台发布功能/启动参数/第十四批）、`docs/ROADMAP.md`（发布页描述、第十二批限制更新、第十四批、仍待做）、`docs/TUTORIAL.md`（5.2 表/只读说明/启动参数/English 摘要、6.3.1 Workbench 对应 UI）。
- 新增：`docs/evidence/2026-12-30-workbench-release-archive.md`、`docs/evidence/2026-12-30-workbench-release-{archive,verify-ok,verify-fail,verify-norel}.png`。
- 未改：`rmtool/` 全部 Python、`tests/`、`workbench/src/` 其他文件、`workbench/CMakeLists.txt`、`third_party/`、`.github/`、Relink 检出、其他 worktree；未 push。

## 3. 验证

### 3.1 构建

```
cd /home/elite/Projects/MHGUXX-RM-Tools
TMPDIR=$PWD/.work/tmp cmake -S .work/ui-release-archive/workbench -B .work/build-ui-archive -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
TMPDIR=$PWD/.work/tmp cmake --build .work/build-ui-archive -j 12
```

→ `[2/2] Linking CXX executable rmworkbench`，成功（系统 SDL3 3.4.22；`main.cpp` 无 warning/error）。`workbench/CMakeLists.txt` 未改。

### 3.2 `--self-test`（worktree 根执行，绝对路径）

```
BIN=/home/elite/Projects/MHGUXX-RM-Tools/.work/build-ui-archive/rmworkbench
RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink
PORTS=/home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src
TMPDIR=$PWD/.work/tmp $BIN --self-test \
  --relink "$RELINK" --workspace "$RELINK/sdk/runtime-mod/examples" \
  --rmtool-root "$PWD" --ports "$PORTS"
```

→ rc 0：

```
workbench self-test OK: mods=20 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok
```

不带 `--ports` 同命令：`workbench self-test OK: mods=20 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok`（无 `ports=…` 段）；全流程约 9–13 s（新增归档/校验真实 CLI 调用约 +2 s）。

`--self-test-authoring` / `--self-test-locale` / `--self-test-install`：

```
authoring self-test OK: mods=20 ready=19 templates=14 available=14 edges=2 problems=1
locale self-test OK: languages=2 preview=6 write=false
install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok
```

（`authoring` 的 `problems=1` 为既有上游 `examples/town` 未构建 native 库/id 与目录名不一致问题，rc0，与本批无关。）

### 3.3 15-tab 冒烟

`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software $BIN --relink "$RELINK" --workspace "$RELINK/sdk/runtime-mod/examples" --rmtool-root "$ROOT" --select hello-f1 --tab N --frames 3`（`N=0..14`）与 15 个命名别名（`manifest/check/load-plan/audit/inspect/files/locales/builder/pack/catalog/ports/run/diagnostics/release/coexist`）全部 **rc 0**；stderr 无 assertion/abort/segfault。

### 3.4 全量 Python 测试（未改 Python/测试）

```
TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests
→ Ran 703 tests in 64.488s / OK (skipped=42)

MHGUXX_RELINK="$RELINK" TMPDIR=$PWD/.work/tmp python3 -B -m unittest discover -s tests
→ Ran 703 tests in 61.470s / OK   （0 skipped）
```

与基线 `f2b1fbf` 一致（未新增/删除/修改测试）。

### 3.5 其他契约/回归检查

- 启动参数：`--release-archive-demo` 不传 `--tab` 时自动打开发布页并写 `dist/`（`hello-f1-1.0.0-release.zip`/`.rmod`/`release.json`/`RELEASE.md`）；`--archive-name prefill-only.zip` 不传 `--release-archive-demo` 时只预填/勾选，不写任何文件；`--verify-archive` 不传 `--tab`/`--relink`/`--select` 时自动打开发布页并只读校验（截图 4）。
- 默认发布页（无 `--archive-name`/`--verify-archive`）：仍只读评审，自动运行 `--report-only`；`校验发布归档` 默认折叠（单行标题+输入+按钮），Index/Install/Author CI 在 1360×860 下仍同屏可见（布局常量按 `archive_rows` 自适应：默认 `dist_h = min(340, avail_y*0.62)`，归档行存在时 `min(300, avail_y*0.56)`）。
- `git diff --check` 干净（见 §5）。

### 3.6 归档/校验 CLI 契约复核（真实 Relink，与 Workbench 断言一致）

- `release --archive --archive-name demo-release.zip`：rc 0；`bundle = {path: .../dist/demo-release.zip, name: "demo-release.zip", format: "zip", sha256: "4dba7b8564ac2c85d6b39f8286bfe87f8bb9ec87049059c42c66ae45f03a34b", size: 7709, entries: ["RELEASE.md","SHA256SUMS","hello-f1-1.0.0.rmod","release.json"], manifest: "SHA256SUMS", manifest_sha256: "c277b616fd7487e83ca8681fd6d8fbe835843f2b3b0670e5890b7340d8f9b"}`；`archive = {path: .../hello-f1-1.0.0.rmod, sha256: "569c71ca…7edc7a", size: 1832, signed: false, verified: false}`。
- `--verify-archive` 无 `--relink`：rc 0，`ok=true, mode="verify-archive"`，`mod={id:"hello-f1", version:"1.0.0"}`，`archive={file:"hello-f1-1.0.0.rmod", sha256: 569c71ca…, size: 1832, signed:false, verified:false}`，`index:null`，`errors:[]`，`warnings:[]`；传坏的 `--relink /nonexistent` 仍 rc 0。
- 篡改（重算 CRC 的 `.rmod` 改字节）：rc 1、`ok=false`、`bundle.sha256` 改变、`bundle.entries` 仍 4、`errors = ["SHA256SUMS: sha256 mismatch for 'hello-f1-1.0.0.rmod' (manifest 569c71ca…, actual f9f439d7…)", "archive: release.json sha256 569c71ca… does not match 'hello-f1-1.0.0.rmod' (f9f439d7…)"]`。
- 缺文件：rc 2、stdout 0 字节、stderr `rmtool: error: archive not found: …`（Workbench 卡片显示该错误行）。
- `--report-only --archive`：rc 2、无输出文件、stderr `rmtool: error: --archive requires pack mode: it cannot be combined with --report-only`；孤立 `--archive-name`：rc 2、`rmtool: error: --archive-name requires --archive`。

## 4. 限制与未验证

- **签名/密钥 UI 未改**：`--archive` 不暴露 `--key`/`--pub`/`--with-index`/`--siblings`；签名发布/索引写入仍需 CLI（`release --key --pub --with-index --archive`）或既有 Index/Install 区块（`index --sign-key`/`install --index-sig` + `--pub`）；`pack keygen`/`Use Pack key`/预填逻辑保持不变。归档/校验不改变 `.rmod`/索引签名格式或 CLI/JSON 契约（本批未改 Python）。
- **`--verify-archive` 不认证签名**：只校验 ZIP/CRC/安全条目/`SHA256SUMS`/`release.json`×`.rmod`×可选索引交叉一致；Ed25519 签名仅格式检查并警告（`verify-archive` 卡与 CLI 相同）；不运行 `rmod_pack.py verify`/`rmod_check`，不检查 `.rmod` 内部代码/行为；`SHA256SUMS` 是完整性清单而非发布者身份证明（可整体重写 ZIP 与清单的攻击者仍可能通过）。身份保证仍用 pin 公钥 `pack verify --ed25519-pub` / `install --index-sig --pub`。`--verify-archive` 不传 MOD_DIR（避免选中模组交叉校验失败；需要交叉校验请用 CLI 带 MOD_DIR）。
- **同步执行**：归档（真实 pack/verify + ZIP 构建）与校验都在 UI 线程同步运行，无后台线程/进度条/取消；examples 的 `hello-f1` 归档约 1 s 内完成，大模组/大归档耗时更长（未做性能测试/上限）。
- **`--out` 默认 `dist` 相对 Workbench 工作目录**：不是工作区/模组目录，也不是 Pack 页 `pack_out` 父目录；结果/日志/`Copy summary` 给出绝对 `bundle.path`/`archive.path`，tooltip 与占位提示 `dist（当前工作目录）` 说明默认值；需要固定位置请填 `--out`（或从目标 cwd 启动）。不自动创建/清理旧产物；改 `--archive-name` 不会删除旧名字 ZIP；已有产物未 `--force` 时 CLI 拒绝（exit 2），失败/校验失败/`--with-index` 失败时不产生 ZIP（CLI 契约）。
- **状态清理**：工作区重扫/切换模组/保存/语言写入后 `reset_release` 清除归档与校验结果（可编辑选项保留、校验区块折叠）；归档产物文件仍在磁盘上（工作台不删除已写出的产物），重新运行/校验即可恢复显示。
- **UI 布局**：1360×860 默认布局（未勾选归档、校验折叠、无结果）仍同屏显示校验标题行 + Index/Install/Author CI 三区块；勾选归档后多出归档行与结果行，评审区变矮（bundle 摘要完整可见，五项检查/手动清单滚动）；校验结果卡展开后下方 Index/Install/CI 滚动查看；更小窗口依赖两个滚动子区。只做了中文 dark 1360×860；英文/浅色未单独截图（`tr()` 已覆盖全部新文案）。
- **平台/交互**：Linux 离屏构建/CLI/截图验证；未在真实 Windows/macOS 桌面点击验证（沿用既有 CI 构建/自检路径；`SDL_ShowOpenFileDialog`/输入框/复选框路径与既有字段一致）；未新增 `-DRM_WB_QA` 注入脚本（本批用启动参数 + 真实 CLI 结果驱动截图）；未测试键盘快捷键/输入法/剪贴板粘贴到新输入框。
- **Workbench 自检不做真实 Windows/大归档**：自检真实流程只在 `.work/workbench-selftest/` 写临时归档并清理；不写 `/tmp`（Python `tempfile` 走 `TMPDIR`）；真实 Windows CI 未在本批重跑（worktree 本地 Linux 验证）。

## 5. 收尾检查

- `git diff --check` 干净；worktree 内仅 `workbench/src/main.cpp`、`workbench/README.md`、`README.md`、`docs/ROADMAP.md`、`docs/TUTORIAL.md`、`docs/evidence/2026-12-30-workbench-release-archive.md` 与 4 张 PNG 变更/新增；`.work/` 内夹具/构建/截图不提交（gitignored）。
- 未改 `rmtool/`/`tests/`/其他 worktree/main worktree/Relink 检出；未写 `/tmp`；未 push；提交在 `feat/workbench-archive`。

## 6. 文档更新（已直接写入）

- `workbench/README.md`：发布页新增归档/校验两段（功能、第二行字段、bundle 展示、结果/错误、只读校验卡片与限制）、启动参数表 3 行、`--self-test` 的 archive 覆盖与 token、`--screenshot`/运行示例/不写文件说明/已知限制（归档、校验、同步、`--out` 默认、签名 UI 未改）、Linux 端第十四批验证汇总。
- `README.md`：Workbench 发布功能行（`打包发布归档`/`校验发布归档`/bundle）、`--find` 附近新增 `--verify-archive`/`--release-archive-demo`/`--archive-name` 与自检 token、新增“Workbench 发布归档/校验（2026-12-30 第十四批）”条目（功能/自检/验证/限制/证据）。
- `docs/ROADMAP.md`：发布/审核流水线中 Workbench 发布页更新（含归档/校验）；第十二批限制“Workbench 发布页未接 `--archive`”更新；新增第十四批条目；仍待做补充进度条/取消/超大归档与 `--with-index`/签名归档 UI。
- `docs/TUTORIAL.md`：5.2 表“第 6 步 发布/索引/安装”更新；只读/写入边界与启动参数更新；English 摘要；6.3.1 末尾新增“Workbench 发布页对应 UI”块（`--archive`/`--verify-archive` 映射、无签名 UI、只读校验边界、同步/大归档/状态清理）。

## 合并后跨平台 CI（提交 `42c05c5`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并 `feat/workbench-archive` + `feat/content-town` 后：`RM tools tests` run **`52788054489`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**727 tests**）；`RM Workbench build` run **`52788054620`** **ubuntu-latest + windows-latest 均 success**（含发布页归档/校验 UI、`archive=ok`）。
- 本地合并后重建 `.work/build-final`（Release + 系统 SDL3）并复核：`--self-test --ports` → `... find=ok archive=ok`；`--self-test-authoring` `mods=20 ready=19 ... problems=1`（上游 `examples/town` 既有，rc0）；`--self-test-locale/install` 通过；全量 `python3 -m unittest discover -s tests` → **727 tests OK（46 skipped）**；设 `MHGUXX_RELINK` → **727 OK（0 skipped）**；未在真实 Windows/macOS 桌面点击验证（仅 CI 构建/自检 + Linux 离屏）；临时仓库已删。
