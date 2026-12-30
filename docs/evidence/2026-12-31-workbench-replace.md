# Workbench 编辑器：替换 / 正则 / 全部替换 + 工作区多文件搜索（2026-12-31）

> 触发：Workbench 源码编辑器（Files / Manifest）已有查找、跳行、复制与高亮预览，但仍只能逐处手动改文本；跨模组找 `rm.log` 之类的调用只能靠外部 grep。本批在独立 worktree `.work/ui-editor-replace`（分支 `feat/editor-replace`，基 `main = a0567b8`）完成；**只改 `workbench/src/`、`docs/evidence/` 与截图**，不改 Python `rmtool/`、不改 `tests/`、不改 `--tab` 0..15 名称/顺序/映射、不改旧 `--self-test` token 与顺序（仅在 `agent=ok` 后追加 `replace=ok multfind=ok`）；未 push。

## 1. 交付内容

### 1.1 纯辅助头 `workbench/src/editor_find.h`（扩展；仍无 ImGui/SDL 依赖）

- **匹配上限**：`kMaxFindMatches = 5000`；`find_matches_capped(text, query, case, max, *truncated)` 保留原 `find_matches` 语义（非重叠、从左到右、ASCII 折叠、UTF-8 字节边界），超过 5000 处时截断并置 `truncated`；`count_label` 在截断时显示 `n/5000+` / `0/5000+`（未截断时与旧行为完全一致）。
- **正则（`正则` 开关）**：`std::regex` **ECMAScript** 语法；`compile/匹配` 一律捕获 `std::regex_error`（编译期与运行期如 `error_complexity`/`error_stack`），返回 `ok=false` + `error`（`<code>: what()` 或代码名）+ `error_code`，**绝不抛出到 UI**。
  - 语法/语义：默认无 multiline / dotall 标志 → `^`/`$` 锚定**整段文本**；`.` 匹配**一个字节**（`a中b` 为 1+3+1 字节）；`\w`/`\d`/`\b` 为 ASCII；支持 ECMAScript 前瞻 `(?=...)`、分组、`\d+` 等；无 lookbehind。
  - 大小写：`区分大小写` 关闭时用 `icase`；仅折叠 ASCII（与字面查找一致），非 ASCII 字节精确比较。
  - 零宽匹配（`^`、`$`、`a*`、`b*`、`\b` 等）由 `std::regex_iterator` 驱动，空匹配后前进 1 字节，**不会死循环**；`^` 空文本产生 1 个零宽匹配。
  - 空查询/空模式 → 无匹配（与空字面查询一致，不报错）；非法正则 → `ok=false`、matches 为空。
  - `regex_find_matches`（`Match{start,length,line}`，行号由 `line_offsets` 二分）；`regex_find_hits` 额外保留捕获组文本（`groups[0]` 整个匹配，`groups[g]` 第 g 组）。
- **替换模板（仅正则模式）**：`$1`..`$9`（单数字捕获组）、`$&`（整个匹配）、`$$`（字面 `$`）；其余字面字符原样。`validate_replacement` 在**任何编辑之前**拒绝：结尾悬空 `$`、`$0`、`$x`、超出捕获组数的 `$n`（如 1 组时 `$2`/`$9`）。`$10` 解释为 `$1` + 字面 `0`；`$$5` 为字面 `$` + `5`；未参与匹配的可选组展开为空。**字面模式不展开 `$`**（`$1`/`$&`/`$$` 原样插入），`替换内容` 可留空（删除匹配）。
- **`replace_current_match`（`替换`）**：`current` 为匹配下标（`<0` 取第一处；越界/无匹配/空查询/非法正则/非法模板均失败且 `text` 保持原样）。在匹配字节区间插入展开后的替换文本；`next_current` 指向**编辑后文本**中下一个匹配：
  - 非零宽匹配：`start + repl.size()` 起的第一处（相同文本替换也会前进；空替换时可在原位置匹配后移文本）；
  - 零宽匹配：`start + max(repl.size(), 1)` 起的第一处（`^` 插入后不会停留原位；`a*` 空替换同样前进 1 字节）；
  - 无更后匹配 → `-1`（调用方显示 `0/N`，下一次显式「下一个」再环绕）。
- **`replace_all_matches`（`全部替换`）**：在**原始文本+原始匹配表**上一次性拼接输出（不重扫替换文本，插入内容不会被再次匹配/替换，零宽匹配不会循环）；字面/正则、空替换、UTF-8、纯辅助支持多行替换文本。匹配数超过 `max_matches` 时整次拒绝（`truncated=true`、`text` 原样、`count=0`），**绝不做部分替换**；无匹配/非法正则/非法模板同样无改动。`next_current`：替换后仍有匹配为 0，否则 -1。
- **`FindState` 新字段**（旧字段/默认行为不变）：`regex_mode`、`replace_text`、`applied_regex`、`regex_error`、`regex_error_code`、`matches_truncated`、`replace_notice`、`replace_notice_error`。`refresh_find` 统一走 `match_set`（字面/正则+上限）；查询/大小写/正则切换 → 重置当前、清跳行/替换反馈；正则出错 → matches 空、current=-1、`regex_error` 填好。`open_find`/`close_find` 清 `replace_notice`；`reset_find` 清零全部（含新字段）。

### 1.2 纯辅助头 `workbench/src/editor_search.h`（新增；无 ImGui/SDL 依赖）

- **扫描范围**：`run_workspace_search(workspace, mod_paths, query, regex, case, caps)`；只扫描 `mod_paths` 中**位于 `workspace` 内**的模组目录（`weakly_canonical` + `lexically_relative` 判定；工作区外模组计入 `skipped_outside` 并跳过）；**不跟随符号链接**（目录/文件 symlink 跳过）。
- **文件过滤**：扩展名（大小写不敏感）`.lua .ini .json .c .h .cpp .md .txt`；跳过目录名（大小写不敏感）`.git .svn .hg .work build obj node_modules target __pycache__ dist`；含 NUL 字节的文件判为二进制跳过（`skipped_binary`，不搜索）；非文本扩展名不读。
- **上限（`SearchCaps` 默认值，UI/自检均使用）**：单文件 **512 KiB**、扫描总字节 **32 MiB**、文件数 **5000**、命中 **1000**；单文件超限 → `skipped_large++` 且 `truncated=true`；总字节/文件数到顶 → 停止并 `truncated=true`；不可读文件 → `skipped_unreadable++` 且 `truncated=true`；第 1001 条命中 → 只保留前 1000 条并 `truncated=true`（恰好 1000 条不算截断）。`files_scanned` 只计真正读取并搜索的文本文件。
- **匹配**：字面（ASCII 折叠）或 ECMAScript 正则复用 `editor_find.h` 的同一实现；非法正则/空查询在扫描前报错（`ok=false`、`error`/`error_code`、`hits` 为空、`files_scanned=0`）；运行期正则异常清空命中并返回错误（不崩溃）；`^` 等零宽模式每个文件产生 1 条零宽命中（安全）。
- **命中与摘要**：`SearchHit{mod_path, mod_label, file, line(0-based), column(0-based 字节列), length, snippet}`；`mod_label` 为相对 workspace 的路径（或目录名）；`file` 为相对模组的 `/` 路径；`snippet` 单行、`\t`→空格、去尾部 `\r`、≤180 字节，长行以匹配列为中心开窗并加 `…`、按 UTF-8 边界截断。`WorkspaceSearchResult` 含 `ok/truncated/error/error_code/hits/files_scanned/files_matched/mods_matched/bytes_scanned/skipped_*`。
- `make_search_snippet`、`read_search_text_file`、`search_extension_allowed`、`search_dir_skipped` 导出供自检；`SearchState`（`open/focus_query/query/regex_mode/case_sensitive/ran/result/selected/notice/notice_error/notice_warn`）+ `open_search/close_search/reset_search`。

### 1.3 替换 / 正则 / 全部替换（Files 与 Manifest 共用查找栏，`main.cpp`）

- **既有查找不变**：Ctrl+F 打开/聚焦、`Enter` 下一个、`Shift+Enter` 上一个、`n/m` 计数、`区分大小写`、`Esc` 关闭、预览高亮（全部/当前/跳行）、编辑模式选区/光标/滚动、`行号` 跳转、`复制全部`/`复制路径` 全部保留；**查找栏第 2 行布局/坐标未变**（旧 QA 脚本仍可用）。
- **新第 3 行**（查找栏打开时显示）：`替换为` 输入框（hint `替换内容（留空 = 删除）`）→ `替换` → `全部替换` → `正则` 复选 → 反馈文字。
  - `替换`：替换当前匹配并前进到下一处（编辑模式把选区移到下一处；高亮预览模式只移动当前高亮/滚动）。无当前匹配（跳转清掉 `0/m`）时按第一处替换。替换框内 `Enter` 等同点击 `替换`。
  - `全部替换`：一次替换全部匹配；仅提交**一个** UndoStack 快照（Ctrl+Z 一步恢复全部）；替换后若有剩余匹配选第一处，否则 `0/0`。
  - `正则`：同时切换查找与替换；查询/case/正则任一变化都重新计算匹配并更新计数/高亮/错误/状态。
  - **非法正则**：红色反馈（第 1 行 `正则无效`、计数 `0/0` 红色、第 2 行 `正则无效 (error_paren)`、第 3 行完整 `正则无效：<code>: <what>`、顶栏 `查找：正则无效`、日志 `[find] invalid regex ...`）；匹配为空、当前 -1、`替换`/`全部替换` 禁用（悬停提示 `正则无效：请先修正表达式`）；`apply_editor_replace` 二次拒绝，缓冲/历史不变。
  - **非法替换模板**：`替换模板无效：group $2 exceeds ...` / `unsupported '$0' ...` / `dangling '$' ...` 红色；不编辑、不记历史、`[replace]` 日志为拒绝原因。
  - **空替换**：允许（删除匹配）；`全部替换` 删除全部匹配。
  - **只读禁用**：Files 的 `>96KB` 只读文本与二进制/不可读文件（后者查找整栏禁用）；`替换为` 输入框、`替换`、`全部替换` 均 `BeginDisabled`，悬停提示 `只读预览不可替换（仅可编辑的 Files 与 Manifest 可用）`；第 3 行灰字 `只读预览：替换已禁用`；`apply_editor_replace` 再次拒绝（红色 `只读预览不可替换`、status `replace unavailable`、日志 `[replace] read-only preview...`），缓冲区/预览/历史不变。可编辑缓冲区处于 `高亮预览` 时仍允许替换（改的是可编辑缓冲，预览即时更新）；Manifest `mod.ini` 始终可编辑。
  - **撤销/重做**：替换经 `file_commit_edit` / `manifest_commit_edit` 入 `UndoStack`（每步一个快照，上限沿用 100 步/8MiB）；Ctrl+Z/Ctrl+Y、工具栏撤销/重做均可恢复；新增 `refresh_find_after_restore` 在恢复快照后重算匹配（当前匹配仍有效则保留，`-1` 且重新出现匹配则取第一处）、清替换反馈、请求预览滚动；并追加 `[editor] undo/redo <label>` 日志。文件 `已修改` pill / Manifest `已修改` 与 `dirty()` 同步；替换不自动写盘，仍需显式保存（Ctrl+S / 保存按钮）。
  - **状态/日志**：`replace 1: <query> -> <repl>`（中文 `已替换 1 处：...`）、`replace all N: ...`（`已全部替换 N 处：...`）；`[replace] 1 match in <file>: '<q>' -> '<r>' (next n/m)`、`[replace] all N in <file>: ...`；错误状态 `replace regex invalid / replace template invalid / replace no matches / replace too many matches / replace unavailable` 均有中文标签与配色。
  - **上限**：查找/替换共用 5000 匹配上限；`n/matches_truncated` 时计数 `n/5000+`、`全部替换` 禁用（提示 `匹配超过上限 5000 处：已取消全部替换，请缩小查询范围`），`apply_editor_replace` 也拒绝且不做部分替换；`替换` 单处仍可用（在前 5000 处内）。
  - **UTF-8**：字面查询/替换按完整字节匹配与插入；正则字面 UTF-8（如 `中文`、`(中)` 捕获）按字节序列匹配、捕获组边界完整，替换不破坏周边 UTF-8；见 §5 关于 `.`/字节类的限制。

### 1.4 工作区多文件搜索面板（Files 标签页，`main.cpp` + `editor_search.h`）

- **入口**：Files 工具栏新增 `工作区搜索` 按钮（在 `打开目录` 右侧）切换面板；面板位于文件列表/预览分割上方，宽 1022、高 214。
- **面板第 1 行**：查询框（`搜索工作区文本文件…`，Enter 搜索）、`正则`、`区分大小写`、`搜索`（主按钮）、`关闭`。
- **第 2 行状态/摘要**：左侧为状态提示——未搜索：范围/上限说明；成功：绿色 `只读扫描 · N 个文件已扫描`；截断：琥珀 `结果已截断（上限：1000 条 / 5000 文件 / 总计 32MB / 单文件 512KB）`；无命中：琥珀 `无匹配 · N 个文件已扫描`；空工作区：`工作区下没有可搜索的文本文件`；错误：红色 `请输入搜索关键词` / `工作区不存在` / `正则无效：<code>: <what>`。右侧摘要固定为 **`N 匹配 / M 文件 / K 模组`**（截断追加 `（已截断）`；悬停提示上限/跳过规则）。
- **结果表**：列 `模组 / 文件:行 / 片段`（行号 1-based 展示；片段单行、长行居中窗口）；每行 24px、可滚动；悬停显示 `mod / file:line`、列/字节数与完整片段 + “点击在 Files 编辑器中打开该命中（只读预览并高亮所在行；不写文件）”；点击行调用 `open_search_result_action`：
  - 在 `state.mods` 找到命中模组（`same_path`）→ `state.selected` 切模组 → `load_manifest`（重载 mod.ini、重建该模组文件列表）→ 选中命中文件 → `load_file_preview` → 强制 `file_highlight_view=true`（只读高亮预览）→ 设置 `highlight_line=scroll_line=命中行`（0-based；预览绘制时滚动并消费 `scroll_line`，`highlight_line` 保留显示整行 accent 色带/行号高亮）→ 面板保持打开并选中该行（`search.selected`），`notice` 绿色 `已打开 mod/file:line`。
  - 若命中文件比 Files 列表深度更深，打开时补入 `mod_files` 并排序（刷新文件后恢复按列表规则）；重读后若文件已不可作为文本读取则报错且不改变当前打开状态；模组已不在 `state.mods`（如工作区重扫/移除）时红色 `该模组已不在工作区，请重新搜索`、status `search open failed`，不切换。
  - 打开结果**只读**：不保存、不写文件、不改历史（`file_modified` 保持 false；`file_history` 仅随加载重置为基线）；`file_find.open=false`、matches 为空，仅显示跳行高亮。
- **状态/日志**：搜索成功 status `search N hits`（中文 `搜索：N 个匹配`；截断 `search N hits (truncated)` → `搜索：N 个匹配（已截断）`；0 命中 → `搜索：无匹配`）；错误 `search regex invalid` / `search empty query` / `search workspace missing`；打开结果 `open match mod/file:line`（`已打开匹配 ...`）；日志 `[search] '<query>' [regex] [case]: N hits / M files / K mods (scanned F files, B bytes[, truncated])`、`[search] opened mod/file:line`、错误/打开失败均有 `[search]` 记录。
- **重置/焦点**：工作区重扫 `scan_mods` → `reset_search`（清查询/开关/结果/选中/通知，旧结果不可能再被点击打开）；关闭面板保留查询/开关/结果（再次打开可见）；查询框聚焦时 Ctrl+Z/Y 不劫持编辑器（`workspace_search_active` 门控）；`Ctrl+F`/`Esc` 查找栏行为不变。

### 1.5 新增启动参数（只增不改；`--help` 已列出）

- `--replace TEXT`：预填查找/替换栏的替换框（通常配 `--find`；单独使用也会打开查找栏，查询为空 `0/0`；不写文件）。
- `--regex`：本次启动的查找栏（`--find`/`--replace`）与 `--multifind` 以 ECMAScript 正则模式启动。
- `--match-case`：本次启动的查找栏与 `--multifind` 以区分大小写启动。
- `--multifind QUERY`：打开发 Files 工作区搜索面板并立即执行一次只读搜索（隐含 `--tab files`，除非显式 `--tab`；配 `--regex`/`--match-case`；用于截图/QA/批查）。
- 既有 `--find` / `--jump-line` / `--copy-demo` / `--file` / `--file-preview` / `--tab` 0..15 等行为不变；`--find` 现在同时预填 `--replace`/`--regex`/`--match-case` 状态。

### 1.6 QA 注入（仅 `-DRM_WB_QA` 构建；默认构建不含）

`RM_WB_QA=replace|replaceall|badregex|multfind` 四段新脚本（旧 `find/editfind/editjump/editesc/manifestfind/jumpcopy` 保留且坐标未变），向 SDL 队列注入真实鼠标/键盘/文本事件；`qa_dump_replace` / `qa_dump_search` 打印查找/替换/工作区搜索/预览/历史/日志状态。坐标按 1360×860 中文 dark 像素标定：替换行 y=352（输入 610..815、`替换` 822..872、`全部替换` 880..947、`正则` 953..1012）；搜索面板行 1 y=230（查询 340..643、`搜索` 812..866、`关闭` 866..910）；结果行中心 y=308/340/372/404。脚本不写盘。

## 2. 改动文件

- 修改：`workbench/src/editor_find.h`（匹配上限、正则、替换模板/替换当前/全部替换、`FindState` 扩展）。
- 新增：`workbench/src/editor_search.h`（多文件扫描/摘要/片段/`SearchState`）。
- 修改：`workbench/src/main.cpp`（`apply_editor_replace`、`refresh_find_after_restore`、`note_find_regex_feedback`、`run_workspace_search_action`、`open_search_result_action`；查找栏第 3 行 + 第 2 行错误/截断显示；`draw_workspace_search_panel`；Files 工具栏按钮/面板；Manifest/Files 撤销重做刷新与日志；`status_label`/`status_color` 新状态；`--replace/--regex/--match-case/--multifind`；QA 脚本/转储；`self_test_replace_pure/state`、`self_test_search_pure/state` + 末尾 `replace=ok multfind=ok`）。
- 新增：`docs/evidence/2026-12-31-workbench-replace.md` + 6 张截图（见 §3）。
- 未改：`rmtool/`、`tests/`、`workbench/src/` 其他文件、`workbench/CMakeLists.txt`、`third_party/`、`.github/`、顶层 README/ROADMAP/TUTORIAL/CHANGELOG、`workbench/README.md`（建议文案见 §6）、Relink 检出；未 push。

## 3. 截图（1360×860，Linux `SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software`，中文 dark；Relink examples 23 模组，`--select hello-f1`）

| 文件 | 场景 / 命令要点 | 内容 |
| --- | --- | --- |
| `2026-12-31-workbench-replace-bar.png` | 默认构建：`--select hello-f1 --file main.lua --file-preview --find local --replace let`（`.work/shots/final-replace-bar.bmp`） | 高亮预览 + 查找/替换栏：查询 `local`、计数 `1/4`、`替换为 let`、`替换`/`全部替换` 可用、`正则` 未勾选、提示 `Enter 替换当前 · 正则 $1/$&/$$ · 全部替换一步撤销`；预览第 25 行 `local` 当前匹配强琥珀、第 26 行 `local` 浅琥珀（另 2 处在下方），行号为 25..31；顶栏 `查找 1/4: local`；日志 `[find] opened in main.lua (query 'local')` |
| `2026-12-31-workbench-replace-regex.png` | QA 构建：`RM_WB_QA=replace`，`--file main.lua --file-preview --find "(first_frame)"`，frames 30（`.work/shots/qa-replace.bmp`） | 真实键鼠：点 `正则`（字面 `(first_frame)` 0 匹配 → 正则 3 匹配）→ 点替换框 → 键入 `$1_ready` → 点 `替换`。截图：`正则` 勾选、计数 `2/3`、`已替换 1 处`、`已修改` pill；预览第 25 行 `local first_frame_ready = true`（`first_frame` 仍浅琥珀高亮）、第 27 行 `if first_frame then` 为当前匹配（强琥珀）、第 28 行浅琥珀；顶栏 `已替换 1 处：(first_frame) -> $1_ready`；日志 `[replace] 1 match in main.lua: '(first_frame)' -> '$1_ready' (next 2/3)` |
| `2026-12-31-workbench-replace-all-undo.png` | QA 构建：`RM_WB_QA=replaceall`，`--file main.lua --file-preview --find local --replace let`，frames 30（`.work/shots/qa-replaceall.bmp`） | 真实点击 `全部替换` → 4 处 `local`→`let`，一次快照，`0/0` 琥珀 + `无匹配 · Esc 关闭`；Ctrl+Z → 恢复 4 处 `local`、`已修改` 消失、计数 `1/4`、提示清空、`[editor] undo main.lua`；Ctrl+Y → 再次替换。截图停在 redo 后：`已修改` pill、顶栏 `已重做 main.lua`、预览第 25/26 行 `let first_frame = true` / `let ev, err = ...`、`撤销` 可用/`重做` 禁用；日志三行 `[replace] all 4 in main.lua: 'local' -> 'let'`、`[editor] undo main.lua`、`[editor] redo main.lua` |
| `2026-12-31-workbench-replace-invalid-regex.png` | QA 构建：`RM_WB_QA=badregex`，`--file main.lua --file-preview --find "("`，frames 26（`.work/shots/qa-badregex.bmp`） | 字面 `(` 原本可匹配；点 `正则` 后非法：第 1 行红字 `正则无效`、计数 `0/0` 红、第 2 行 `正则无效 (error_paren)` 红、第 3 行红字 `正则无效：error_paren: Mismatched '(' and ')' in regular expression`、`替换`/`全部替换` 禁用并悬停显示 `正则无效：请先修正表达式`；顶栏红 `查找：正则无效`；无 `已修改`、`撤销` 禁用、预览内容未变；日志 `[find] invalid regex in main.lua: error_paren: ...`（无 `[replace]`） |
| `2026-12-31-workbench-multifind-results.png` | 默认构建：`--select hello-f1 --file main.lua --file-preview --multifind "rm.log"`（`.work/shots/final-multifind.bmp`） | 工作区搜索面板：查询 `rm.log`、`搜索`/`关闭`；绿色 `只读扫描 · 78 个文件已扫描` + 摘要 `83 匹配 / 17 文件 / 11 模组`；结果表前 4 行（`dep-lib main.lua:3`、`dep-user main.lua:7`、`game-events main.lua:6`、`hello-f1 main.lua:29`）与 `片段` 列；下方 Files 预览仍显示 hello-f1 `main.lua`（只读高亮）；顶栏 `搜索：83 个匹配`；日志 `[search] 'rm.log': 83 hits / 17 files / 11 mods (scanned 78 files, 386282 bytes)` |
| `2026-12-31-workbench-multifind-open.png` | QA 构建：`RM_WB_QA=multfind`，`--file main.lua --file-preview --multifind "rm.log"`，frames 24（`.work/shots/qa-multfind.bmp`） | 真实点击 `搜索`（重扫 83/17/11）→ 点击结果第 2 行 `dep-user/main.lua:7`：左侧模组切到 `dep-user`、文件列表只剩 `main.lua`/`mod.ini` 且 `main.lua` 选中；面板该行高亮、通知 `已打开 dep-user/main.lua:7`、摘要不变；预览打开 `dep-user/main.lua` 只读高亮预览并滚到第 7 行（accent 色带 + 行号高亮：`rm.log('info', 'dep-user sees dep-lib ' .. v)`）；顶栏 `已打开匹配 dep-user/main.lua:7`；无 `已修改`；日志 `[search] opened dep-user/main.lua:7` |

QA 运行命令（cwd = worktree；`QBIN=.work/build-ui-replace-qa/rmworkbench`；`BASE="--relink $RELINK --workspace $RELINK/sdk/runtime-mod/examples --rmtool-root $PWD --select hello-f1 --file main.lua --file-preview"`；全部 rc0）：
`RM_WB_QA=replace $QBIN $BASE --find "(first_frame)" --frames 30 --screenshot ...`、`RM_WB_QA=replaceall $QBIN $BASE --find local --replace let --frames 30 ...`、`RM_WB_QA=badregex $QBIN $BASE --find "(" --frames 26 ...`、`RM_WB_QA=multfind $QBIN $BASE --multifind "rm.log" --frames 24 ...`。

QA 断言摘要（`qa_dump_replace` / `qa_dump_search`，stderr；文件在 `.work/shots/qa-*.log`）：
- `replace`：`regex-on` regex=1 query=`(first_frame)` current=0 matches=3 count=1/3 modified=0；`typed` replace=`$1_ready`；`after-replace` current=1 count=2/3 modified=1 undo_depth=1 first_frame_ready=1 notice=`已替换 1 处` status=`replace 1: (first_frame) -> $1_ready` log_replace=1、buffer_bytes 1414→1420。
- `badregex`：`bad` regex=1 regex_error=1 regex_code=`error_paren` current=-1 matches=0 count=0/0 modified=0 undo_depth=0 buffer_bytes=1414 无 `[replace]` log_badregex=1 status=`find regex invalid`；`after-hover` 完全相同（悬停禁用按钮无副作用）。
- `replaceall`：`all` current=-1 matches=0 count=0/0 modified=1 undo_depth=1 buffer_bytes=1406 let_first=1 notice=`已全部替换 4 处` status=`replace all 4: local -> let` log_replace=1；`undo` current=0 matches=4 count=1/4 modified=0 undo_depth=0 redo_depth=1 buffer_bytes=1414 local_first=1 notice='' status=`undo main.lua` log_undo=1；`redo` current=-1 matches=0 modified=1 undo_depth=1 redo_depth=0 let_first=1 status=`redo main.lua` log_redo=1。
- `multfind`：`rerun` hits=83 files=17 mods=11 scanned=78 truncated=0 selected=-1 notice=`只读扫描 · 78 个文件已扫描` status=`search 83 hits` mod=`hello-f1` file=`main.lua`；`opened` selected=1 mod=`dep-user` file=`main.lua` highlight=6 scroll_line=-1（已被预览消费）preview_view=1 modified=0 notice=`已打开 dep-user/main.lua:7` status=`open match dep-user/main.lua:7` log_opened=1。

另：只读禁用态用 `.work/tmp/ro-ws/ro-mod/big.lua`（>96KB，`--find alpha --replace beta`）离屏核对：第 3 行输入/按钮灰显禁用、`正则` 仍可用、反馈灰字 `只读预览：替换已禁用`、预览 `1/2761`、无 `已修改`；未入 6 张证据图。

## 4. 验证

- **构建**（worktree 根）：`TMPDIR=$PWD/.work/tmp cmake -S workbench -B .work/build-ui-replace -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON && TMPDIR=$PWD/.work/tmp cmake --build .work/build-ui-replace -j 12` → 成功（系统 SDL3；`main.cpp` 无 warning/error）。QA 构建：`-B .work/build-ui-replace-qa ... -DCMAKE_CXX_FLAGS=-DRM_WB_QA` → 成功；默认构建不含 QA 脚本（`#ifdef RM_WB_QA`）。
- **`--self-test`**（绝对 Relink `/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink` + 绝对 examples + 绝对 `--ports /home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src`；`--rmtool-root "$PWD"`）→ rc0，末尾追加 `replace=ok multfind=ok`（旧 token 与顺序不变）：
  `workbench self-test OK: mods=23 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok replace=ok multfind=ok`
  - `self_test_replace_pure`：ECMAScript 匹配（捕获/行号/`\d+`/`^`/`$`/`.` 字节语义/UTF-8 字面/lookahead/零宽 `a*`/`b*`/空文本/大小写/上限/非法模式与错误码映射）；模板 `$1`/`$&`/`$$`/`$10`/非法 `$0`/`$2`/`$x`/悬空 `$`；`replace_current`（字面前进/末尾清当前/相同替换前进/空替换删除/`$1` 字面/`current=-1`/越界/无匹配/空查询/UTF-8；正则 `$1`/`$&`/多组/`$$`/零宽 `^`/`a*`/空替换/`\d+`/非法模板/非法正则/UTF-8 捕获）；`replace_all`（字面/不重匹配插入/正则 `$1`/`$&`/多行纯辅助/零宽 `-b-c-`/`-a--c-`/UTF-8/字面 `$1`/超上限拒绝/恰好上限/无匹配/空查询/非法模板/非法正则）；`FindState`（字面/正则/零宽/非法正则/5000 上限与 `1/5000+`/恰好 5000 不截断/`reset_find`）。
  - `self_test_replace_state`（`.work/workbench-selftest/replace-mod`）：Manifest 字面替换 → `已替换`/`[replace]`/`已修改`/撤销/重做/再撤销；Manifest 正则 `$1` → `id = replace-renamed-mod`；Manifest 字面全部替换 3 处 → 单快照/撤销恢复；Files `main.lua` 编辑模式替换当前（下一处选区）/撤销/重做/高亮预览模式（不排选区）；正则 `$1`（`first_frame_ready`，2/3，撤销后保留仍有效的 current=1）；`$&`（`[alpha]`，`0/1`）；字面 `(` 可匹配 → 切正则 `error_paren` 红色错误/步进拒绝/替换拒绝且缓冲与历史不变；非法模板 `$2`/`$0`/`abc$` 均拒绝且无历史；零宽 `^` 全部替换（`-- ` 前缀，1 处）；字面全部替换 5 处 `local`→`let`（单快照，撤销一步恢复 5 处，计数 1/5）；空替换删除；只读 >96KB `big.lua` 拒绝替换（预览/缓冲不变、历史仍为加载基线、红色通知）；二进制 `blob.lua` 拒绝；空文件无匹配/空查询拒绝；`many.lua` 5005 个 `x` → 上限 5000/`1/5000+`/全部替换拒绝（无部分替换）/单处替换可用/撤销恢复 5000+。
  - `self_test_search_pure`（`.work/workbench-selftest/multfind-ws` + outside 兄弟目录 + caps 夹具）：扩展名/跳过目录过滤；片段（短行/制表符/CR/长行开窗/UTF-8 边界）；文件读取（文本/NUL 二进制/超单文件上限/缺失）；主夹具字面大小写不敏感 16 命中/15 扫描/11 文件/2 模组，二进制/跳过目录/非文本/工作区外模组零命中，`skipped_binary=1`、`skipped_outside=1`、`truncated=false`；大小写敏感 `ALPHA` → beta/main.lua:2；小写 `alpha` 大小写敏感 12 命中/11 文件；正则 `alpha\s*=\s*\d+` 大小写敏感 4 命中/4 文件/2 模组、忽略大小写 5 命中（含 `ALPHA`）；零宽 `^` 每文件 1 条（15 条）；非法正则（`error_paren`）/空查询/缺失工作区/空模组列表；`SearchState` open/close/reset；上限：恰好 max_hits 不截断、超 max_hits 截断（字面/正则）、文件数上限、总字节上限、单文件 >512KB 跳过并截断。
  - `self_test_search_state`：`run_workspace_search_action` 16/11/2、`files_scanned=15`、只读（夹具文件字节不变）；`open_search_result_action` 打开 beta 命中 → 切模组/`main.lua`/只读高亮预览/`highlight_line=0`/面板选中/通知/状态/日志；第二处 line=1；切回 alpha 命中 line=2；越界下标拒绝；模组从 `state.mods` 移除后点击 → 红色错误/status `search open failed`/不改变当前文件；非法正则错误态；空查询；`needle` 截断态（1000/1/1、`search 1000 hits (truncated)`、警告通知/日志）；正则+case 4 命中；0 命中空态；`scan_mods` 重扫清空搜索状态（旧结果不可打开）；清理并恢复 examples 选择。
- **`--self-test-authoring`**：`authoring self-test OK: mods=23 ready=21 templates=14 available=14 edges=2 problems=2`（rc0；`problems=2` 为共享 Relink examples 既有数据问题，与依赖图/Agent 证据一致，非本批引入）。
- **`--self-test-locale`**：`locale self-test OK: languages=2 preview=6 write=false`。
- **`--self-test-install`**：`install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok`。
- **16 标签冒烟**（离屏、默认构建、`--relink`/`--workspace` examples、`--select hello-f1`、`--frames 3`）：`--tab 0..15` 全部 rc0、stderr 无 `imgui/assert/abort/error`；16 个命名别名（`manifest check load-plan audit inspect files locales builder pack catalog ports run diagnostics release coexist agent`）全部 rc0；`--tab 16` rc2 并提示 `0..15`（`tab16 rc=2`）。
- **新增参数冒烟**（默认构建，离屏，rc0）：`--find "(first_frame)" --regex --replace '$1_ready'`、`--find ALPHA --match-case`、`--replace zzz`（空查询打开栏）、`--multifind "(" --regex`（红色正则错误态，截图 `.work/shots/multi-bad.png` 核对）、`--multifind ""`（空查询错误态）；均无 stderr 输出。
- **RM-Tools 全量测试**（worktree 根，`TMPDIR=$PWD/.work/tmp`）：默认 `python3 -B -m unittest discover -s tests` → `Ran 832 tests` / `OK (skipped=49)`；`MHGUXX_RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink` → `Ran 832 tests` / `OK`（0 skipped）。与基一致（未改 Python/测试）。
- **`git diff --check`** 干净；构建/夹具/截图均在 worktree `.work/` 内（`.work/ui-editor-replace/.work/`）；未写 `/tmp`。

## 5. 限制与剩余

- **不做多文件替换**：工作区搜索只读，无“全部替换/替换选中文件”按钮；替换仅限当前 Files/Manifest 编辑器缓冲；打开搜索结果后需手动切换编辑模式再替换/保存。
- **正则引擎/语义**：`std::regex` ECMAScript，**按字节**在 `std::string` 上匹配——`.` 匹配 1 字节，`[一二]` 等字符类按字节拆分（多字节字符需用字面 UTF-8 或 `(?:中文|...)` 序列）；`.`/字节类替换可能切开 UTF-8（如 `a中b` 用 `.`→`x` 得 `xxxxx`）；字面 UTF-8 模式、捕获组与周围文本完整保留。无 multiline/dotall 标志（`^`/`$` 锚定整段文本；跨行匹配用 `\s`/`[\s\S]` 等），无 lookbehind；`icase` 仅折叠 ASCII。`std::regex` 无超时/步数限制，灾难性回溯模式（如 `(a+)+$` 配长串）可能卡住一帧甚至更久；未做正则超时/中断（建议避免嵌套量词；匹配数上限 5000 只限制结果数量，不限制回溯时间）。
- **替换语法**：正则模式 `$1`..`$9` 单数字捕获组（`$10` = `$1`+`0`）、`$&`、`$$`；`$0`/`$x`/悬空 `$`/超出组数一律红色拒绝；字面模式不展开 `$`。UI 替换框为单行（不能输入换行；纯辅助支持多行替换）。不支持大小写转换（`\u`/`\l`）、条件替换、脚本化替换。
- **匹配/替换上限**：查找与替换共用 5000 匹配上限；`n/5000+` 时 `全部替换` 禁用并拒绝（不做部分替换），`替换` 仅在前 5000 处内工作；5000 上限对字面/正则一致；只读 >96KB 预览的搜索文本含 `... (truncated...)` 提示行（不参与 `alpha` 之类的匹配除外）。
- **撤销/重做**：每次替换/全部替换占 1 个快照（沿用 100 步/8MiB 上限，超限淘汰最旧）；替换不自动保存，`Ctrl+S`/保存按钮才写盘；替换后的匹配重新计算，`替换` 前进/`全部替换` 选第一处；撤销后当前匹配若仍有效则保留原下标（例如 `$1` 替换后撤销停在原下一处 `2/3`），`全部替换` 撤销后回到 `1/N`；替换反馈不跨查询/正则/大小写变更或关闭面板保留（撤销/重做清空）。
- **只读/预览**：Files 的 `>96KB` 只读文本与二进制/不可读文件禁用替换（`替换为`/`替换`/`全部替换` 灰显 + tooltip + 第 3 行 `只读预览：替换已禁用`；二进制整栏查找禁用）；可编辑缓冲区的高亮预览允许替换（改缓冲、不写盘）；Manifest 始终可编辑（含 NUL 的 mod.ini 仍可替换，复制守卫另算）。
- **工作区搜索范围/上限**：仅扫描 `state.mods`（工作区扫描到的模组）内、扩展名白名单的文本文件；跳过 `.git .svn .hg .work build obj node_modules target __pycache__ dist` 目录；symlink 不跟随；NUL 文件跳过；单文件 512KiB、总量 32MiB、5000 文件、1000 命中；超限/跳过超大/不可读文件会置 `truncated` 并在摘要追加 `（已截断）`、通知/状态/日志提示；命中只保留前 1000 条（不提供分页/继续扫描）；扫描为同步单帧，大工作区可能短暂卡顿；不索引、不做增量/后台任务；不扫描工作区外路径、不扫描 `.git` 历史、不搜二进制/压缩包、不搜无白名单扩展名文件。
- **搜索结果语义**：一条命中 = 一个匹配（同一行多处各一条）；片段只显示单行、≤180 字节（长行以匹配列为中心开窗，`…` 标记），行号 1-based 展示、跳转按 0-based；点击打开时**强制只读高亮预览**（可编辑文件也先进预览；`返回编辑` 可切回）；`scroll_line` 被预览消费、`highlight_line` 保留整行色带；面板保持打开并选中行；如果命中文件在 Files 列表深度限制（`scan_mod_files` 深度 ≤2）之外，打开时临时补入列表，点 `刷新文件` 后按原规则消失（文件仍打开）；结果按模组顺序 + 目录遍历顺序，不保证跨平台稳定排序；工作区重扫清空面板状态（不保留旧结果）。
- **UI/焦点**：`Ctrl+F`/`Esc` 仅作用于查找栏（旧行为不变）；工作区搜索面板用 `工作区搜索` 按钮/`关闭` 收起（Esc 不单独关面板）；搜索/替换输入框聚焦时 Ctrl+Z/Y 不被编辑器劫持；`替换`/`全部替换` 无全局快捷键（替换框 Enter = 替换当前；全部替换需点击）；查找栏打开时预览区高度减少（新增第 3 行），工作区面板打开时下方文件列表/预览变矮（1360×860 下仍可见 4 行结果 + 约 8–10 行预览）；未做响应式窄屏优化（<1200px 时第 2/3 行提示自动省略/滚动）。
- **QA/平台**：QA 仅 Linux 离屏 + `-DRM_WB_QA` 构建，不随默认构建发布；未在真实 Windows/macOS 桌面交互/输入法下验证（`std::regex`/`filesystem`/SDL 事件注入；Windows CI 只覆盖构建+`--self-test`）；`--self-test` 在 Windows 上对 `\w`/`std::regex` 错误码只断言非空/映射辅助函数，不依赖 `what()` 文案；未跑 Windows CI（本批未 push）。
- **未做**：多文件替换/批量替换预览、整词/多行正则开关、搜索历史/收藏、结果分页/过滤（仅当前模组/仅某扩展名）、查找替换持久化、编辑区实时匹配底色 overlay（沿用既有：编辑模式靠选区/预览高亮）、预览内鼠标选区/复制选区、替换后自动保存、语法感知替换/重命名、Unicode 大小写折叠、正则超时/取消、后台异步扫描/进度条。

## 6. 建议文档文案（未改顶层 README / ROADMAP / TUTORIAL / CHANGELOG / `workbench/README.md`）

- `workbench/README.md` 启动参数表新增：
  - `--replace TEXT`：预填查找/替换栏的替换内容（配合 `--find`；正则模式支持 `$1`–`$9`/`$&`/`$$`；不写文件；用于截图/QA）。
  - `--regex`：本次启动的查找栏与 `--multifind` 使用 ECMAScript 正则。
  - `--match-case`：本次启动的查找栏与 `--multifind` 区分大小写。
  - `--multifind QUERY`：打开 Files 工作区搜索面板并执行一次只读多文件搜索（隐含 `--tab files`；结果可点击打开 `mod/file:line`；不写文件；用于截图/QA）。
- `workbench/README.md` 功能/限制段补充：查找栏新增第 3 行 `替换为/替换/全部替换/正则`（Files 可编辑缓冲与 Manifest；只读 >96KB/二进制禁用；全部替换单步撤销；5000 匹配上限；`$1`–`$9`/`$&`/`$$`；ECMAScript 按字节语义）；Files 工具栏 `工作区搜索` 面板（只读扫描工作区模组 `.lua/.ini/.json/.c/.h/.cpp/.md/.txt`，跳过 `.git/.svn/.hg/.work/build/obj/node_modules/target/__pycache__/dist` 与二进制/symlink；上限 512KiB/文件、32MiB、5000 文件、1000 命中；`N 匹配 / M 文件 / K 模组`；点击结果打开只读高亮预览并定位行；不做多文件替换）。
- `README.md`/`TUTORIAL.md`：在 Workbench 源码编辑/查找章节补一段“替换与正则 + 多文件搜索”的操作步骤与示例（`Ctrl+F` → `替换为` → `替换`/`全部替换`；`正则` + `$1`/`$&`；`工作区搜索` 输入 `rm.log` → 点击结果定位）。
- `docs/ROADMAP.md`：把“替换/全部替换、正则、多文件搜索面板”标记完成；剩余项列“多文件替换、正则 flags/超时、结果分页/过滤、后台扫描”。
- `CHANGELOG.md`：`feat(workbench): replace/replace-all + ECMAScript regex + multi-file workspace search (replace=ok multfind=ok)`。

## 合并与最终 CI（2026-12-31）

- 合并 `feat/editor-replace`（`4f31d47`）到 `main`（含 provider/controller 模板、Builder 12 类型、发布异步）→ `27b9e62`；`workbench/src/main.cpp` 冲突：保留 async 自测调用 + 替换/多文件搜索自测调用；token 顺序 `... agent=ok builder_more=ok archive_async=ok prefill=ok large_archive=ok replace=ok multfind=ok`；`--self-test` 帮助行合并两批说明。
- 合并后重建 `.work/build-main`：`--self-test --ports` rc0（token 含 `replace=ok multfind=ok`）；`--tab 0..15` 冒烟 rc0；全量 Python 默认 **850 tests OK（56 skipped）**、`MHGUXX_RELINK` **850 OK（0 skipped）**。
- **公开仓库 Actions（`743c51b`）**：`RM tools tests` run **`52854219336`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；850 tests）；`RM Workbench build` run **`52854219341`** **ubuntu-latest + windows-latest 均 success**（Windows 构建+自检含替换/正则/多文件搜索与 async/builder/agent 全 token）。
- 限制：正则为 ECMAScript 按字节、无超时；无多文件替换；工作区搜索同步单帧；QA 仅 Linux 离屏；未真实 Windows/macOS 桌面/输入法验证。
