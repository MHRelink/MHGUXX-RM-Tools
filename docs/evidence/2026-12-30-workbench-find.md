# RM Workbench 编辑器：查找/跳行/复制（2026-12-30）

> 触发：Workbench 源码编辑器（Files / Manifest）在上一批补齐撤销/重做与高亮预览后，仍缺查找、跳转到行与复制按钮——只能靠外部编辑器或肉眼在长文件里翻找，长预览无法一键复制全文。本批在独立 worktree `.work/ui-find`（分支 `feat/editor-find`，基 `main = 3c521c4`）完成；**只改 `workbench/`、文档与截图**，不改 Python `rmtool/`、不改 CLI/JSON 契约、不改 `--tab` 0..14 名称/顺序/映射、不改既有 `--self-test`/`--self-test-*` token 与顺序（仅在 `graph=ok` 后追加 `find=ok`）；未 push。

## 1. 交付内容

### 1.1 纯辅助头 `workbench/src/editor_find.h`（header-only，无 ImGui/SDL/文件系统依赖）

- **行偏移 / 匹配**：
  - `line_offsets(text)` / `line_count(text)`：与 `split_lines()` 语义一致（空文本 1 行；`\n` 起新行；末尾换行产生末尾空行；偏移为字节偏移，CRLF 计入 `\r`）。
  - `line_of_offset(offsets, offset)`：二分查找 0-based 行号（越界钳制到最后一行）。
  - `find_matches(text, query, case_sensitive)`：非重叠、从左到右（`"aaaa"` 查 `"aa"` → `0, 2`）；空查询/查询长于文本 → 空；`Match{start,length,line}`，`line` 为匹配起点所在行；查询含 `\n` 时按整段文本跨行匹配（UI 单行输入不会产生）。
  - 大小写：**ASCII 折叠**（`A-Z`，与既有 `lower()` 一致）；`>=0x80` 字节永不改写 → UTF-8 安全；非 ASCII 字母（如 `Ä/ä`）按字节精确比较（不引入 locale/ICU 依赖，已在限制中注明）。
  - `expand_tabs_mapped(line, tab_width, map)`：与 `editor::expand_tabs` 完全相同的 4 列制表位展开，同时记录每个原始字节偏移 → 展开后字节偏移的单调映射（多字节序列内部偏移映射到该序列起点），供预览把原始匹配区间投影到制表符展开/截断后的显示行。
- **跳行解析** `resolve_jump_line(text, input)`：`LineJump{status, line, requested, total}`；`status ∈ {Empty, Invalid, Ok, Clamped}`：
  - 支持 `123`、` :123 `（前后空白、`:` 后空白、`1..N` 十进制）；空/纯空白 → `Empty`；
  - `0`、负数、纯 `:`、无数字、`12x`、`1 2`、`+3`、`3.5` → `Invalid`（不移动）；
  - 大于总行数 → `Clamped` 到最后一行（`requested` 保留原值；size_t 溢出时饱和为 `total+1` 并钳制）。
- **复制守卫** `plan_copy(content)`：`Empty`（空内容不复制）/ `RefusedBinary`（含嵌入 NUL，永不复制二进制/隐藏 NUL）/ `Ok`（UTF-8 文本，含 CJK、多行均可）；`bytes` 为将写入剪贴板的字节数。
- **共享状态与转移** `FindState`（Files/Manifest 各持一个）：
  - 字段：`open/focus_query/query/case_sensitive/current/matches/applied_*`；预览覆盖层 `highlight_line/scroll_line/scroll_to_match`；编辑区选区请求 `select_start/select_end`；跳行反馈 `jump_input/jump_message/jump_level(0 ok/1 clamp/2 error)`；复制反馈 `copy_notice/copy_notice_error`。
  - `reset_find`（切文件/重读/切模组/清空选择全部清零）；`open_find`（保留查询/当前匹配并请求滚动，清跳行高亮/反馈）；`close_find`（清高亮/跳行/选区请求，保留查询/当前匹配/复制反馈）；`refresh_find`（查询或大小写变化 → 当前重置为 0、清跳行高亮/反馈、请求预览滚动到新当前匹配；仅文本变化 → 保持当前索引并钳制，跳行清掉的 `-1` 不被强制改回 0）；`step_find`（下一个/上一个，环绕；从 `-1` 时下一个取首个、上一个取末尾；置 `scroll_to_match`、清跳行高亮、写入编辑区选区）；`jump_find`（成功/钳制：置 `highlight_line`+`scroll_line`、清当前匹配（保留 matches/query）、编辑区选区置为行首光标；无效/空：不移动、清待处理选区）；`count_label`（`n/m`；空/无匹配 `0/0`；跳行清掉当前匹配但仍有匹配时 `0/m`）。

### 1.2 查找（Files / Manifest 共用控件，`main.cpp`）

- **入口**：`Ctrl+F`（仅 Files/Manifest 页、`selected>=0`、Files 已选文件、且非顶层路径编辑/外部编辑器路径框/弹出窗口时；其他标签页不劫持）；工具栏 `查找` 按钮（打开并聚焦查询；二进制/不可读文件禁用并提示）。
- **查找栏**（内联在工具行下方，打开时占一行）：查询输入（`查找关键词…`，`AutoSelectAll` + 手动 `SelectAll`：Ctrl+F/按钮重新打开时选中旧查询，直接键入即替换；点击输入框也全选）→ 计数胶囊 `n/m`（`0/0` 空/无匹配，无匹配时琥珀色；跳行清当前匹配但仍有匹配时 `0/m`）→ `上一个` / `下一个`（无匹配禁用 + tooltip）→ `区分大小写` 复选（`Match case`）→ 提示 `Enter 下一个 · Shift+Enter 上一个 · Esc 关闭`（无匹配时显示 `无匹配 · Esc 关闭`；英文窄屏自动省略提示）。
- **按键**：查询框内 `Enter` = 下一个、`Shift+Enter` = 上一个；`Esc` 关闭查找栏（清匹配/跳行高亮与跳行反馈、保留查询与当前匹配/复制反馈）；`Ctrl+F` 再次按下聚焦并选中查询（保留当前匹配，预览滚动到它）。`Ctrl+Z`/`Ctrl+Y` 在查询/行号输入框聚焦时不再被编辑器撤销劫持（`file_controls_active` / `manifest_controls_active`，沿用外部编辑器路径框的同类保护）。
- **高亮**（`draw_highlighted_preview` 扩展 `PreviewOverlay{find, plain}`）：
  - 所有匹配：琥珀色半透明底；当前匹配：更强琥珀底 + 1.5px 描边；跳行目标行：整行 accent 色带 + 行号 gutter accent 底 + 3px accent 左条 + 行号文字高亮；匹配底色绘制在 token 文字之下，Lua/JSON/INI 语法配色仍保留。
  - 匹配区间按原始字节 → 制表符展开 → 单行 2048 字节截断投影（`expand_tabs_mapped` + `clip_utf8_prefix` 对齐），跨行/含 `\t`/CJK 行均正确；只画可见行。
  - **只读纯文本视图（`源码文本`）也支持同一覆盖层**：`plain` 模式无行号/无语法色、逐行用正文/等宽字体（CJK 行回退正文体）并走同一高亮/滚动逻辑；替换原 `file-preview-box` 的 `ascii_code_box` 路径（二进制/不可读占位仍走 `ascii_code_box`）。
  - 一次性滚动：`scroll_to_match` 纵向把当前匹配滚入视野，并在匹配列超出可见代码区时横向滚动（`SetScrollX`）；`scroll_line`（跳行）纵向滚到目标行；两者只触发一次，之后用户可自由滚动；预览绘制后消费清除。
- **可编辑模式光标/滚动**（`InputTextMultiline`）：
  - 预览模式（`高亮预览`/`返回编辑` 的只读视图）：上述全匹配/当前高亮 + 滚动，焦点留在查找框，`Enter`/`Shift+Enter` 可连续切换。
  - 编辑模式（Files 可编辑文件 / Manifest `mod.ini` 编辑器）：`Enter`/`Shift+Enter`/`上一个`/`下一个`/`跳转` 把**编辑器光标/选区**移到匹配或行首——`ImGui::GetInputTextState(id)->SetSelection(start,end)` + `CursorFollow=true`（选中匹配文本/行首光标），并在需要时先 `ImGui::SetKeyboardFocusHere()` 把焦点交给编辑器（`apply_pending_editor_selection` 在 InputText 绘制后应用，`TextLen` 钳制）；编辑区原生 `Ctrl+C/X/V/A` 不受影响。编辑模式下无自定义匹配底色（`InputTextMultiline` 不做 overlay）；按 `高亮预览` 即可看到全部匹配/当前高亮（当前匹配/跳行状态保留并滚动）。
  - 焦点行为：编辑模式下 `Enter` 把焦点移到编辑器；再按 `Ctrl+F` 回到查询框（旧查询全选），可继续 `Enter`/`Shift+Enter`；查找栏的 `上一个`/`下一个` 按钮在编辑器聚焦时也可用（重新聚焦编辑器并移动选区）。预览模式下焦点始终留在查询框。
  - `Esc` 在编辑器聚焦且查找栏打开时关闭查找栏，并用 `ImGui::SetKeyOwner(ImGuiKey_Escape, Any, LockThisFrame)` 吞掉该帧 Esc，**不会**触发 ImGui 编辑器自身的 Esc 取消/回退（编辑内容与选区保留；QA `editesc` 验证 `editor_active=1`、选区不变）。
- **不劫持**：`Ctrl+F` 仅在 Files/Manifest 页生效；顶层路径编辑（`path_edit`）、Files 外部编辑器路径输入框、弹出窗口打开时不处理；`Ctrl+F`/`Esc` 不影响其他标签页与输入框。

### 1.3 跳转到行

- 工具行 `行号` 输入（hint `:123 / 123`）+ `跳转` 按钮或输入框内 `Enter`；`parse` 见 §1.1。
- 预览（高亮/纯文本只读）模式：滚动到目标行并整行高亮（保留查找查询/全部匹配高亮，清除“当前匹配”强调）；编辑模式：编辑器焦点移到行首、滚动到光标并保留跳行行高亮状态（切到高亮预览时仍显示该行色带/滚动）。
- 反馈：工具行内联消息（`已定位到第 N 行` 绿 / `超出范围，已定位到最后一行（第 N 行）` 琥珀 / `行号无效（1–N）`、`请输入行号` 红），顶栏状态 `jump line N` / `jump clamped N` / `jump invalid`（中文化 `已定位到第 N 行`/`行号超出范围，已定位到最后一行（第 N 行）`/`行号无效`），日志 `[jump] line N in <file>` / `[jump] line X out of range (N lines), clamped to Y` / `[jump] invalid line input '...'`。
- 与查找共存：跳行成功清除当前匹配选择但保留查询与全部匹配高亮（计数显示 `0/m`）；再次 `Enter`/`下一个` 从首个/末个重新开始并清跳行色带；`Esc` 关闭查找栏同时清跳行高亮；查询被编辑时清跳行高亮；切文件/重载/切模组全部重置。

### 1.4 复制

- `复制全部`：把完整内容写入剪贴板——可编辑文件为**当前缓冲区（含未保存修改）**；只读 >96KB 文本为**已读取的字节（≤96KB，不含合成的 `... (truncated...)` 提示行）**；Manifest 为 `mod.ini` 缓冲区；二进制/不可读文件禁用（不复制占位文本）。空缓冲区禁用；`plan_copy` 对含 NUL 内容拒绝并提示（`含二进制/NUL，未复制`），不触碰剪贴板。成功反馈：工具行 `已复制全部 · N 字节`（绿）、顶栏 `file content copied`（中文化 `文件内容已复制`）、日志 `[copy] copied <file> (N bytes)`。
- `复制路径`：复制所选文件绝对路径（Files：`<mod>/<file>`；Manifest：`<mod>/mod.ini`）；反馈 `已复制路径`、顶栏 `file path copied`（`文件路径已复制`）、日志 `[copy] copied path <path>`。
- 复制动作清空跳行/错误反馈；跳行/查找动作清空复制反馈；切换文件/重载/切模组清空状态与反馈（`reset_find`）。
- 未提供 `复制选区` 按钮：可编辑 `InputTextMultiline` 原生 `Ctrl+C` 即可复制选区；只读高亮预览为自绘 draw-only 视图（无文本选区），需要复制用 `复制全部` 或切回编辑模式；见限制。

### 1.5 新增启动参数（只增不改；`--help` 已列出）

- `--find QUERY`：在活动编辑器上下文（Manifest 页 → `mod.ini`；否则 Files 选中文件）打开查找栏、填入 `QUERY` 并选中首个匹配；预览滚动到该匹配、编辑模式聚焦查询框；空查询/无匹配 → `0/0`；不写文件。
- `--jump-line N|:N`：在活动编辑器上下文跳行（预览滚动+高亮；编辑模式聚焦编辑器并置光标于行首）；越界钳制/非法报错与 UI 相同；不写文件。
- `--copy-demo`：把活动内容复制到剪贴板并显示“已复制”反馈（同 `复制全部`；不写文件）——用于截图/QA。
- 既有参数/行为不变；`--find` 等仅影响启动后的 UI 状态。

### 1.6 QA 注入（仅 `-DRM_WB_QA` 构建；默认构建不含）

`RM_WB_QA=find|editfind|editjump|editesc|manifestfind|jumpcopy` 六段脚本，向 SDL 事件队列注入真实鼠标/键盘/文本事件并在关键帧打印状态（`qa[...]`：查找状态/计数/覆盖层/编辑器激活/光标与选区/状态/反馈/日志标记/剪贴板比对）。坐标按 1360×860 离屏布局标定：Files 工具行 y=282、查找栏 y=318（查询 585..827、上一个 880..932、下一个 944..996、区分大小写 1008..1031、行号 667..771、复制全部 835..898、复制路径 910..973）；Manifest 工具行 y=221 / 查找栏 y=259（行号 415..519、下一个 746..798）。脚本不含任何磁盘写操作；`find` 仅读 examples。

## 2. 改动文件

- 新增：`workbench/src/editor_find.h`。
- 修改：`workbench/src/main.cpp`（`AppState` 两套 `editor::FindState` + 控件焦点标志；`find/jump/copy` 状态动作 `open_editor_find`/`close_editor_find`/`apply_find_step`/`apply_jump_line`/`copy_content_action`/`copy_path_action`；`draw_highlighted_preview` 覆盖层与 plain 模式；`draw_editor_find_controls`；Files/Manifest 接入；`draw_ui` 的 Ctrl+F/Esc/Ctrl+Z 保护；新启动参数；自检 `self_test_find_pure`/`self_test_find_state` + 末尾 `find=ok`；`-DRM_WB_QA` 的 `inject_find_script`/`qa_dump_find`/`qa_dump_clipboard`）。
- 文档：`workbench/README.md`、`README.md`、`docs/ROADMAP.md`、`docs/TUTORIAL.md`、本 evidence。
- 新增截图：`docs/evidence/2026-12-30-workbench-find-*.png`（11 张，见 §3）。
- 未改：`rmtool/` 全部 Python、`tests/`、`workbench/src/` 其他文件、`workbench/CMakeLists.txt`、`third_party/`、`.github/`、Relink 检出；未 push。

## 3. 截图（1360×860，Linux `SDL_VIDEODRIVER=offscreen` + `SDL_RENDER_DRIVER=software`，中文 dark；Relink examples 现为 20 个模组，`--select hello-f1`）

| 文件 | 场景 / 命令要点 | 内容 |
| --- | --- | --- |
| `2026-12-30-workbench-find-lua-preview.png` | `--select hello-f1 --file main.lua --file-preview --find greet`（默认构建；`.work/shots/find2`） | Files Lua 高亮预览：查询 `greet` 全选、计数 `1/7`；当前匹配（行 4 `id = 'greet'`）强琥珀底+描边，其余 6 处浅琥珀；顶栏 `查找 1/7: greet`；查找栏 `上一个/下一个/区分大小写` + `Enter 下一个 · Shift+Enter 上一个 · Esc 关闭`；日志 `[find] opened in main.lua (query 'greet')` |
| `2026-12-30-workbench-find-qa-preview.png` | `RM_WB_QA=find`（QA 构建，`--file-preview --frames 60`；`.work/shots/qa-find`） | 真实键鼠注入：`Ctrl+F`→键入 `greet`→`Enter`(2/7)→`Shift+Enter`(1/7)→`Enter`→`Enter`(3/7)→`Esc`（关闭，查询保留）→`Ctrl+F`（恢复 3/7）→点 `区分大小写`（1/6）→再点（1/7）→`下一个`×2（3/7）。截图：当前匹配 3/7 在行 7 `greeting`；日志含 `2/7`、`1/7`、`3/7`、`closed`、`opened`、`3/7` 等；顶栏 `查找 3/7: greet` |
| `2026-12-30-workbench-find-manifest.png` | `--select hello-f1 --tab manifest --file-preview --find 1`（`.work/shots/manfind2`） | Manifest `mod.ini` INI 高亮预览：查询 `1`、`1/5`；当前匹配行 2 `hello-f1` 强高亮，行 3 `Hello F1`/行 4 `1.0.0`/行 6 `api = 1`/行 7 `1.4.0` 浅高亮；`恢复`/`重做` 等工具栏不变 |
| `2026-12-30-workbench-find-manifest-edit.png` | `RM_WB_QA=manifestfind`（`--tab manifest --frames 24`；`.work/shots/qa-manifestfind`） | Manifest 编辑模式：`Ctrl+F`→键入 `1`→`Enter`（匹配 2/5，行 4 `1.0.0` 的 `1` 被选中，编辑器聚焦）→点 `下一个`（3/5，行 6 `api = 1` 的 `1` 选中）；截图：查询 `1`、计数 `3/5`、编辑区蓝框焦点 + 选中 `1`、顶栏 `查找 3/5: 1`、日志 `[find] 2/5`、`3/5` |
| `2026-12-30-workbench-find-jump-line.png` | `--select hello-f1 --file main.lua --file-preview --jump-line 34`（`.work/shots/jump2`） | 预览跳行：第 34 行整行 accent 色带 + gutter 高亮 + 左条，视图滚动使 34 行居中；工具行 `已定位到第 34 行`；顶栏 `已定位到第 34 行`；日志 `[jump] line 34 in main.lua` |
| `2026-12-30-workbench-find-jump-clamp.png` | `--select hello-f1 --file main.lua --file-preview --jump-line 999`（`.work/shots/clamp2`） | 越界钳制：第 43 行（末尾空行）高亮并滚到底部；行号框保留 `999`；工具行/顶栏琥珀色 `超出范围，已定位到最后一行（第 43 行）`；日志 `[jump] line 999 out of range (43 lines), clamped to 43` |
| `2026-12-30-workbench-find-qa-jumpcopy.png` | `RM_WB_QA=jumpcopy`（`--file-preview --frames 72`；`.work/shots/qa-jumpcopy`） | 真实点击/键入：行号 `34`+Enter（跳 34）→`:999`（钳制 43）→`abc`（无效，保留原高亮 42 并报 `行号无效（1–43）`）→`34`（跳 34）→点 `复制全部`（剪贴板=1414 字节缓冲区，`match=1`）→点 `复制路径`（剪贴板=绝对路径 113 字节，`match=1`）。截图：第 34 行高亮、工具行 `已复制路径`、顶栏 `文件路径已复制`；日志 6 行：`[jump] line 34`、`line 999 out of range (43 lines), clamped to 43`、`invalid line input 'abc'`、`line 34`、`[copy] copied main.lua (1414 bytes)`、`[copy] copied path /home/.../hello-f1/main.lua` |
| `2026-12-30-workbench-find-copy.png` | `--select hello-f1 --file main.lua --file-preview --copy-demo`（`.work/shots/copy2`） | `复制全部` 反馈：工具行 `已复制全部 · 1414 字节`、顶栏 `文件内容已复制`、日志 `[copy] copied main.lua (1414 bytes)` |
| `2026-12-30-workbench-find-zero.png` | `--select hello-f1 --file main.lua --file-preview --find zzzz`（`.work/shots/zero2`） | 零匹配态：查询 `zzzz`、计数 `0/0` 琥珀、`上一个`/`下一个` 禁用、提示 `无匹配 · Esc 关闭`、顶栏 `查找 0/0: zzzz`；预览不再绘制匹配底色 |
| `2026-12-30-workbench-find-edit.png` | `RM_WB_QA=editfind`（`--file main.lua --frames 24`；`.work/shots/qa-editfind`） | 编辑模式查找（可编辑 `InputTextMultiline`）：`Ctrl+F`→`greet`→`Enter`（2/7，编辑器聚焦并选中行 6 `key = 'greet'` 的 `greet`，`sel=257..262`）→点 `下一个`（3/7，行 7 `greeting` 的 `greet` 选中，`sel=285..290`）；截图：查询 `greet`、`3/7`、编辑器蓝框 + 选中 `greet`、日志 `[find] 2/7`/`3/7` |
| `2026-12-30-workbench-find-edit-jump.png` | `RM_WB_QA=editjump`（`--file main.lua --frames 24`；`.work/shots/qa-editjump`） | 编辑模式跳行：行号 `34`+Enter → 编辑器聚焦、滚动到第 34 行（`local sv, err2 = ...`）并把光标置于行首（`cursor=1037, sel=1037..1037`，即行 34 起始字节）；工具行/顶栏 `已定位到第 34 行`；日志 `[jump] line 34` |

QA 运行与断言摘要（`RM_WB_QA=<mode>`，全部 rc0）：
- `find`：`after-enter` current=2/7 3/7；`after-esc` open=0 current=2/7（查询保留）、`log_closed=1`；`resumed` open=1 3/7；`case-on` case=1 matches=6 1/6；`case-off` 1/7；`next-1` 2/7；`final` 3/7。
- `jumpcopy`：`jump-ok` highlight=33 `已定位到第 34 行`；`jump-clamped` highlight=42 status `jump clamped 43` level=1；`jump-invalid` highlight 仍 42、`行号无效（1–43）` level=2；`jump-ok-2` highlight=33；`copy-all` `clipboard_bytes=1414 expected_bytes=1414 match=1`、`copy='已复制全部 · 1414 字节'`、`log_copy_all=1`；`copy-path` `clipboard_bytes=113 expected_bytes=113 match=1`、`copy='已复制路径'`、`log_copy_path=1`。
- `editfind`：`after-enter` editor_active=1 current=1 2/7 `cursor=262 sel=257..262`（`main.lua[257..262]=="greet"`）；`after-next` current=2 3/7 `cursor=290 sel=285..290`（`[285..290]=="greet"`）。
- `editjump`：editor_active=1 `cursor=1037 sel=1037..1037`（行 34 起始偏移，Python 核对 `main.lua[1037:]` 以 `local sv, err2 = rm.eve` 开头）、highlight=33、status `jump line 34`。
- `editesc`：before editor_active=1 `sel=257..262`；after Esc find open=0、`editor_active=1`、`sel=257..262` 不变、`status='find closed'`、`log_closed=1` → 证明 Esc 只关查找栏，不会让编辑器取消/失焦。
- `manifestfind`：`manifest-enter` editor_active=1 current=1 2/5 `cursor=35 sel=34..35`（`mod.ini[34..35]=="1"`）；`manifest-next` current=2 3/5 `cursor=47 sel=46..47`。

工作区临时物（均在工作树 `.work/` 或被 `.gitignore` 忽略）：`.work/shots/`（BMP/PNG 原图与 `qa-*.log`）、`.work/workbench-selftest/`（自检夹具，运行后清理）、仓库级 `.work/build-ui-find`（默认构建）与 `.work/build-ui-find-qa`（`-DRM_WB_QA` 构建）。未写 `/tmp`（`TMPDIR=<repo>/.work/tmp`）。

## 4. 验证

- **构建**（仓库根）：`TMPDIR=.work/tmp cmake -S .work/ui-find/workbench -B .work/build-ui-find -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON && TMPDIR=.work/tmp cmake --build .work/build-ui-find -j 12` → 成功（系统 SDL3 3.4.22；`main.cpp` 重新编译无 warning/error）。QA 构建：`-B .work/build-ui-find-qa ... -DCMAKE_CXX_FLAGS=-DRM_WB_QA` → 成功；默认构建不含 QA 脚本（`#ifdef RM_WB_QA`）。
- **`--self-test`**（绝对 Relink + 绝对 examples workspace + 绝对 `--ports`；`--rmtool-root <worktree>`）→ rc0：
  `workbench self-test OK: mods=20 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok`
  - 新增 `find=ok`（仅末尾追加；旧 token 与顺序不变）：`self_test_find_pure`（行偏移/`line_of_offset`/匹配：空/重叠/ASCII 大小写/UTF-8 CJK 字节偏移/非 ASCII 字节精确/跨行/CRLF、`expand_tabs_mapped` 与 `expand_tabs` 一致性/映射单调、`resolve_jump_line` 全部合法/越界/非法/空/溢出分支、`FindState` 全套转移含 `count_label`、`plan_copy` 空/NUL/文本/UTF-8/多行）+ `self_test_find_state`（`.work/workbench-selftest/find-mod` 夹具：Manifest `mod.ini` 2 匹配/预览步进清选区/编辑步进选区/跳行保留匹配+行首光标/越界钳制/无效保留高亮/重载重置；可编辑 `main.lua` 3 匹配/预览与编辑步进/`:4` 跳行/越界/空输入/重载重置；只读 >96KB：搜索文本含截断提示、复制文本=未含提示的已读字节、匹配>100、越界跳到最后预览行、`plan_copy Ok`；二进制：搜索/复制文本为空、占位不复制；空文件：可编辑、`0/0`、无匹配步进报错、跳行 1 落到唯一空行；NUL `mod.ini`：`plan_copy RefusedBinary`）；夹具清理并恢复 examples 选择。
  - 说明：Relink examples 当前为 **20 个模组**（上游新增 `model-shift`/`town` 等；`exports=67`），与旧证据的 19 模组/65 exports 不同属环境数据变化，本批未改 Relink。
- **`--self-test-authoring`**：`authoring self-test OK: mods=20 ready=19 templates=14 available=14 edges=2 problems=1`（rc0）。`problems=1` 来自共享 Relink examples 新增模组的既有数据问题（与依赖图证据中 “examples 20 模组/1 无效” 一致），非本批引入；本批未改模板/依赖逻辑。
- **`--self-test-locale`**：`locale self-test OK: languages=2 preview=6 write=false`。
- **`--self-test-install`**：`install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok`。
- **15 标签冒烟**（离屏、`--relink`/`--workspace` examples、`--select hello-f1`、`--frames 3`）：`--tab 0..14` 全部 rc0 且 stderr 无 `imgui/assert/abort/error`；15 个命名别名（`manifest check load-plan audit inspect files locales builder pack catalog ports run diagnostics release coexist`）全部 rc0；`--tab 15`、`--tab bogus` 均 rc2 并提示 `0..14`。新参数组合 `--file main.lua --file-preview --find greet`、`--jump-line 34`、`--copy-demo`、`--tab manifest --file-preview --find 1`、`--file main.lua --find greet`、`--tab manifest --find 1` 均 rc0；`--file big.lua`（不存在）rc0 + stderr 警告。
- **QA 交互（`-DRM_WB_QA`，6 脚本，见 §1.6/§3）**：全部 rc0，断言见上；真实 SDL 事件覆盖 `Ctrl+F`、文本键入、`Enter`/`Shift+Enter`、`Esc`、鼠标点击复选框/上一个/下一个/行号框/跳转/复制全部/复制路径、`Ctrl+A`；剪贴板经 `SDL_GetClipboardText()` 与缓冲区/路径逐字节比对（1414/113 字节 `match=1`）。
- **RM-Tools 全量测试**：`TMPDIR=<repo>/.work/tmp python3 -B -m unittest discover -s tests` → `Ran 648 tests in 53.254s` / `OK (skipped=41)`（worktree 基于 `main=3c521c4`，648 与基一致；未改 Python/测试，未设 `MHGUXX_RELINK`）。注：主 worktree `main` 已推进到 `2386a6e`（其他批次，703 tests），与本分支无关。
- `git diff --check` 干净；所有构建/夹具/截图均在 worktree 或仓库 `.work/` 内，未写 `/tmp`。

## 5. 限制与剩余

- **编辑区无匹配底色**：可编辑 `InputTextMultiline` 仍是纯文本，查找在编辑模式下通过移动光标/选区 + 滚动定位（`SetSelection`/`CursorFollow`）；全部匹配/当前匹配的着色高亮只在 `高亮预览`（可编辑缓冲区的只读视图）与只读预览中显示；编辑时切到 `高亮预览` 即见全部高亮/当前匹配/跳行色带。不做编辑区 overlay。
- **编辑模式的焦点切换**：`Enter`/`Shift+Enter`/`下一个`/`上一个`/`跳转` 在编辑模式下会把焦点交给编辑器以显示真实选区/光标；此时 `Enter` 恢复编辑器换行语义；要继续逐匹配切换可按 `Ctrl+F`（回到查询框并全选旧查询），或直接点 `上一个`/`下一个` 按钮。预览模式下焦点始终在查询框，`Enter`/`Shift+Enter` 可连续切换。
- **计算大小写**：仅 ASCII 字母折叠（`A-Z`）；非 ASCII 字母按 UTF-8 字节精确比较（如 `Ä` 与 `ä` 不互相匹配），不引入 locale/ICU；与既有 `lower()` 行为一致。
- **查询为单行**：查找框是单行输入，不能输入换行；纯辅助 `find_matches` 支持含 `\n` 的跨行查询（自检覆盖），但 UI 不会产生；单行内高亮天然覆盖。
- **预览单行 2048 字节上限**：匹配在超长行第 2048 字节之后的，计数/跳转仍正确（按原始文本），但预览只渲染前缀，高亮只投影到可见前缀（`expand_tabs_mapped` 截断对齐）；匹配列超出行时横向滚动到匹配起点。
- **只读 >96KB 复制**：`复制全部` 复制已读取的 ≤96KB 字节（不含合成截断提示行）；不做全文件读取/复制；`--file-preview` 只读文本搜索/匹配基于含截断提示的预览文本（提示行本身不参与匹配除非查询命中提示词）。
- **自定义预览仍无文本选区**：`高亮预览`/`源码文本` 为自绘 draw-only 视图（无鼠标划选/复制选区）；用 `复制全部` 或编辑模式原生 `Ctrl+C`；不提供 `复制选区` 按钮。
- **跳行高亮生命周期**：跳行高亮在预览中保持到下一次查找导航/查询编辑/再次跳行/`Esc`/切文件/重载/切模组；`Esc` 关闭查找栏时一并清除；跳行成功清“当前匹配”强调但保留全部匹配高亮与查询（计数 `0/m`）。
- **复制反馈**：工具行反馈常驻到下一次复制/跳行/查找步进/切文件；无自动消失计时；`复制全部` 的剪贴板写入是同步 `ImGui::SetClipboardText`（QA 在离屏 SDL 下验证读取一致；未在真实桌面剪贴板管理器/Windows 上验证）。
- **`Esc` 吞键**：查找栏打开且编辑器聚焦时，Esc 被 `SetKeyOwner(..., LockThisFrame)` 锁定，阻止 InputText 的默认 Esc 取消/回退；这意味着查找栏打开时在编辑器按 Esc 只会关闭查找栏（不会取消未保存编辑）；查找栏关闭后 Esc 行为恢复既有 ImGui 行为（会回退当前聚焦后的编辑到聚焦时文本；既有编辑器行为，非本批引入）。
- **Ctrl+F 范围**：仅在 Files（已选文件、非外部编辑器路径框）与 Manifest 页生效；其他页/顶层路径编辑/弹窗打开时忽略；不拦截系统/其他控件快捷键；`Ctrl+Z/Y` 在查询/行号输入框聚焦时不再撤销编辑器（保留 ImGui 单行输入自己的撤销），外部编辑器路径框行为不变。
- **`--find`/`--jump-line`/`--copy-demo` 仅启动时应用一次**：不写文件、不自动保存；`--find` 在编辑模式仅打开查找栏/计数/聚焦查询（不移动编辑器选区），`--jump-line` 在编辑模式会聚焦编辑器定位光标；`--copy-demo` 写剪贴板（离屏/无桌面环境为 SDL 内存剪贴板）。
- **QA 仅 Linux 离屏 + `-DRM_WB_QA` 构建**：不随默认构建发布；未在真实 Windows/macOS 桌面交互/剪贴板/输入法下验证（`SetKeyboardFocusHere`/`GetInputTextState`/`SetKeyOwner` 为 vendored ImGui 1.92.8 API/内部 API，升级 ImGui 时需复验）；未跑 Windows CI。`--self-test` 的 `ports=6 ...` 已在本机绝对 Monster-Ports 路径验证；`--self-test-authoring` 的 `problems=1` 为 Relink examples 上游新增模组的既有数据问题（见 §4）。
- 未做：替换（Replace/全部替换）、正则/整词/多文件搜索、查找历史、预览内鼠标选区/复制选区、编辑区实时高亮 overlay、匹配结果列表、跨标签页查找、自动消失 toast 动画、持久化查找状态；均在本批范围外。

## 合并后验证与跨平台 CI（提交 `dd76f8e`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并 `feat/editor-find` + `feat/ci-secrets` + `feat/release-archive` 后重建 `.work/build-final`：`--self-test`（本地 Relink `090755ba`：20 模组/67 导出）→ `... editor=ok highlight=ok graph=ok find=ok`；`--self-test --ports <abs>` 同 token + `ports=6 ...`；`--self-test-authoring` `mods=20 ready=19 ... problems=1`（`examples/town` 未构建，非本批）；`--self-test-locale/install` 通过；`--tab files --select hello-f1 --file main.lua --find "rm."` 离屏 rc0；`python3 -m unittest discover -s tests` → **703 tests OK（42 skipped）**；`git diff --check` 干净。
- `RM tools tests` run **`52764366761`**：**6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**703 tests**）。
- `RM Workbench build` run **`52764366804`**：**ubuntu-latest + windows-latest 均 success**（`editor_find.h` + 查找/跳行/复制改动在 MSVC/FetchContent SDL3 上构建 + 自检含 `find=ok`）。
- 限制：未在真实 Windows/macOS 桌面/剪贴板/输入法下验证查找与复制（仅 CI 构建/自检 + Linux 离屏 QA）；临时仓库已删。
