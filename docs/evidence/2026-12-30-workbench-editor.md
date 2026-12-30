# RM Workbench 源码编辑器：撤销/重做 + 行号 + 语法高亮预览（2026-12-30）

> 触发：前几批 Workbench 审计遗留的源码编辑器缺口——Files 页仅 `ImGui::InputTextMultiline` 纯文本（无撤销/重做、无语法高亮、无行号），Manifest 页 `mod.ini` 同样只能基础编辑。本批在独立 worktree `.work/ui-editor`（分支 `feat/source-editor`，基 `main = 6fb4799`）完成；**只改 `workbench/` 与文档/截图**，不改 Python `rmtool/`、CLI 参数/JSON 契约、`--tab` 0..14 的名称/顺序/数字映射、既有 `--self-test`/`--self-test-*` token 与顺序（仅在末尾追加 `editor=ok highlight=ok`）；未 push。

## 1. 交付内容

### 1.1 源码编辑撤销/重做（Files `##file-edit` + Manifest `##manifest`，可选第 3 项一并完成）

- **纯 `UndoStack`**：`workbench/src/undo_stack.h`（header-only，无 ImGui/SDL/文件系统依赖，`--self-test` 直接断言）：
  - 模型：线性快照序列 + 游标；`reset(text)` 开始新历史（`text` = 当前快照 + 已保存基线）；`commit(text)` 记录编辑（与当前相同则去重、不产生新快照；丢弃游标后的重做分支；超限淘汰最旧快照，**始终保留当前快照**）；`undo(out)`/`redo(out)` 移动游标并输出快照；`mark_saved()` 仅把已保存基线移到当前快照、**保留历史**；`dirty()` = 当前快照 != 已保存基线。
  - 上限：默认 `100` 步 / `8 MiB` 快照文本（可编辑缓冲区 ≤96KB，100 步远低于字节上限；字节/步数超限时从最旧开始淘汰）；`max_steps=0`/`max_bytes=0` 退化为只保留当前快照；单个超大快照仍保留为当前。
  - 用法：Files 与 Manifest 各持有一个实例（`state.file_history` / `state.manifest_history`）。
- **Files 编辑接线**（`workbench/src/main.cpp`）：
  - `InputTextMultiline("##file-edit", ..., ImGuiInputTextFlags_NoUndoRedo)`：**关闭 ImGui 内置 InputText 撤销**，由 `UndoStack` 独占；每次控件写回缓冲区（`changed`）后 `file_commit_edit()` 追加快照、同步 `file_preview`、按已保存基线刷新 `file_modified`。
  - 快捷键（`draw_ui()` 顶部、控件绘制前处理，与既有 `Ctrl+S` 同一层）：
    - `Ctrl+Z` = 撤销；`Ctrl+Y` 或 `Ctrl+Shift+Z` = 重做（按住可重复；`Alt` 组合不拦截）。
    - 仅在 Files 页选中**可编辑**文件、且外部编辑器路径输入框 `##editor-exe` 未聚焦时生效（`files_path_active`）；路径输入框保留 ImGui 单行输入自己的撤销，不被劫持。
    - 编辑器聚焦时：先恢复 `state.file_edit` 快照，再通过 vendored ImGui 1.92.8 的 `ImGui::GetInputTextState(id)->ReloadUserBufAndMoveToEnd()` 通知活动的 InputText 重新载入用户缓冲区（否则活动 InputText 会在下一帧用内部文本覆盖快照）；光标落到缓冲区末尾。预览模式/工具栏点击等非聚焦路径不调用 reload，缓冲区直接生效。
    - `Ctrl+S` 保持既有全局行为：Files 页保存当前可编辑文件；Manifest 页保存 `mod.ini`；编辑器聚焦/高亮预览/焦点在按钮上均可保存。
  - 工具栏：`撤销` / `重做` 次按钮（`BeginDisabled` 禁用态 + `IsItemHovered(AllowWhenDisabled)` 工具提示；可用时提示快捷键与 100 快照上限，禁用时提示“没有可撤销/重做的修改”）；`已修改` 胶囊改按已保存基线判断；`重新读取` 提示“丢弃未保存修改并重置撤销/重做历史”。
  - 历史重置：切换文件（列表点击）、`重新读取`、工作区/模组切换（`load_manifest` / `scan_mods` / `load_file_preview`）、无选中模组、二进制/不可读文件；`save_file()` 成功写盘后 `mark_saved()`（历史保留、`dirty=false`，继续撤销到已保存文本之前会重新变脏）；`insert_catalog_snippet()` 的追加也走 `file_commit_edit()`，因此插入片段可撤销/重做且不写盘。
  - 状态：撤销/重做成功时状态 `undo <file>` / `redo <file>`（中文 UI 显示 `已撤销 <file>` / `已重做 <file>`；Manifest 为 `undo mod.ini` / `redo mod.ini`）。
- **Manifest 编辑接线**（可选第 3 项）：同一 `UndoStack` 机制 + `高亮预览`/`返回编辑` + `已修改` 胶囊 + 工具栏 `撤销`/`重做`；`Ctrl+Z`/`Ctrl+Y`/`Ctrl+Shift+Z` 在 Manifest 页生效（该页除 `##manifest` 外无其他文本输入）；`load_manifest()` 重置历史/清视图模式，`save_manifest()` 保留历史并移动基线。ASCII `mod.ini` 编辑器改用等宽字体（与 Files 编辑器一致）。
- **已知行为/限制**：快照只存文本，不保存光标/选区（撤销/重做后光标移到末尾）；每帧一次缓冲区变更记一个快照（不按词/停顿合并，连续输入 100 步后最旧被淘汰）；历史不持久化、切文件/重读/重开即失效；只读/二进制文件无历史；`Ctrl+Z` 只接管 Files（可编辑文件且路径框未聚焦）与 Manifest 两个上下文，其他页/输入框保持 ImGui 原行为；不拦截 `AltGr`（`Ctrl+Alt`）；顶层路径编辑（`path_edit`）期间不触发。

### 1.2 行号 + 语法高亮预览

- **纯 tokenizer**：`workbench/src/syntax_highlight.h`（header-only，无 ImGui 依赖）：
  - `detect_language(path)`：按扩展名（大小写不敏感，`/` 与 `\` 均可）→ Lua（`.lua`）、JSON（`.json`/`.jsonc`）、INI（`.ini`/`.toml`，含 `mod.ini`、`locales/*.ini`）、Plain（其他全部回退）。
  - `tokenize_line(lang, line)`：逐行返回**连续、不重叠、覆盖整行**的 `TokenSpan{start,length,kind}`，拼接严格等于输入、且不切分 UTF-8 序列（`--self-test` 断言）。`TokenKind`：`Text/Keyword/String/Comment/Number/Literal/Section/Key/Value`。
    - Lua：关键字（`and break do else elseif end for function goto if in local not or repeat return then until while`）、`true/false/nil` 字面量、`'...'`/`"..."`（含转义）、同行 `[[...]]`/`[[=[...]=]]` 长括号字符串、`--` 与 `--[[...]]`/`--[=[...]=]` 长注释、十进制/十六进制/指数数字、`a.b` 不误判数字、字符串里的 `--` 不误判注释。
    - JSON：`"key":` 键（闭合字符串 + 可选空白后 `:`）、字符串、数字（负数/小数/指数）、`true/false/null` 字面量；`//` 与同行 `/* */` 注释（jsonc 友好）；未闭合字符串按字符串处理且不当作键。
    - INI：`[section]`（含 `[mod] # 注释`、畸形 `[mod` 兜底）、`key = value`（首个 `=` 分割、key/value 去首尾空白）、`#`/`;` 整行注释（含缩进）、**行内注释** `\s[#;]`（与 `rmtool` 的 `_INLINE_COMMENT = re.compile(r"\s[#;]")` 对齐；`value;not-comment` 不算注释）、CJK 值。
    - Plain：整行单个 `Text` span（`--self-test` 断言无关键字/注释着色），仍显示行号。
  - 辅助：`split_lines`（LF/CRLF；空文本 → 1 个空行；末尾换行 → 末尾空行；空行保留）、`expand_tabs`（4 列制表位，按 UTF-8 码点计列）、`clip_utf8_prefix`（按字节上限截断但不切 UTF-8 序列）、`has_non_ascii`。
- **自绘只读视图** `draw_highlighted_preview(id, text, path, height)`（`main.cpp`）：
  - 可滚动子窗（`ImGuiWindowFlags_HorizontalScrollbar`，纵向/横向滚动）；**固定行号 gutter**（行号右对齐、`panel_alt` 底 + 右边框；横向滚动时代码在 gutter 右缘裁剪、从 gutter 下方滑过，行号不随横向滚动消失）；行号随纵向滚动；可见行虚拟化（只绘制视口内行）；空文件/空行/仅 1 行均安全。
  - 语法配色沿用主题 token：关键字/字面量/INI 节 = `violet`，字符串/INI 值 = `ok`，JSON/INI 键 = `info`，数字 = `warn`，注释 = `muted`，其余 = `text`；深/浅主题均取当前调色板。
  - CJK/非 ASCII 回退：**含非 ASCII 字节的行整行用正文体**（完整 CJK；行高统一为 `max(mono, body)+7 ≈ 24px`，基线居中），纯 ASCII 行用等宽体；每个 token 仍按类型着色；混合行（如 `local 名称 = "太刀"`）用正文体渲染，无缺字。
  - 制表符展开为 4 列空格；长行**不换行**、横向滚动；单行渲染前缀上限 `2048` 字节，超出追加 `…`（避免超长单行拖慢/卡死绘制；编辑模式/纯文本视图仍显示完整文本；96KB 单行实测正常）。
  - 只读视图不提供选区/复制/搜索/换行（纯文本 `源码文本` 视图与编辑器可复制；自定义视图为 draw-only；见限制）。
- **切换与默认值**：
  - 只读文本（>96KB，截断预览）：**默认高亮预览 + 行号**；工具栏 `源码文本` ↔ `高亮预览` 切换（纯文本走既有 `ascii_code_box`）。二进制/不可读文件：仅既有纯文本占位，无切换按钮/无高亮。
  - 可编辑文本（≤96KB）：**默认仍是 `InputTextMultiline` 纯文本编辑**；工具栏 `高亮预览` → 显示**当前缓冲区**（含未保存内容）的只读高亮预览（`返回编辑` 返回编辑器，缓冲区/撤销历史保留）；预览期间 `撤销`/`重做`/`保存文件`/`重新读取` 仍可用（撤销/重做改的是缓冲区，预览即时更新）。
  - Manifest：`高亮预览` ↔ `返回编辑` 显示 `mod.ini` 的 INI 高亮 + 行号（只读，不保存不改缓冲区）。
  - 高亮只读预览与编辑模式互斥（**不做编辑区内的语法着色 overlay**；编辑区仍为纯文本等宽/正文体），需要着色时切换预览；这是有意的低风险取舍并在限制中注明。
  - 预览内容有界：只读文本沿用既有 96KB 读取上限；可编辑缓冲区本来 ≤96KB；预览每帧重新计算行/宽度/可见行 token（不缓存），96KB/约 1600–2800 行实测离屏渲染正常（未做性能基准）。

### 1.3 菜单/CLI 增补（只增不改）

- 新增启动参数（`--help` 已列出）：
  - `--file PATH`：在 Files 页预选模组内相对路径文件（与 `--select` 配合；未显式给 `--tab` 时自动打开 Files 页；不匹配时 stderr 警告并继续）。
  - `--file-preview`：以高亮只读预览作为初始视图（Files 选中文件 / Manifest 的 `mod.ini`；只读大文件本来默认即高亮）。
  - `--editor-demo`：在活动编辑器上下文（Manifest 页 → `mod.ini`；否则 Files 缓冲）模拟“追加两次演示编辑再撤销一次”——不落盘、不触发保存；用于截图/QA（类似 `--builder-demo`）。Lua/INI 追加 `--`/`;` 演示注释行；JSON/Plain 追加空行（合法尾随空白）；只读文件上无操作。
- 既有 `--tab`/`--select`/`--overview`/`--builder-demo`/`--self-test*`/`--screenshot`/`--frames` 等行为与输出顺序不变；`--self-test` 仅末尾追加 `editor=ok highlight=ok`。

### 1.4 QA 键盘/工具栏注入（仅 `-DRM_WB_QA` 构建）

- `main.cpp` 中 `#ifdef RM_WB_QA` 的 `qa::inject_editor_script()`：仅在定义 `RM_WB_QA` 的构建中存在（默认构建不含），且仅当环境变量 `RM_WB_QA=editor` 时在指定帧向 SDL 事件队列注入真实鼠标/键盘/文本事件（点击编辑区 → `Ctrl+End` → 输入 `Q` → `Ctrl+Z` → 输入 `R` → `Ctrl+S` → `Ctrl+Z`/`Ctrl+Y`/`Ctrl+Z`/`Ctrl+Shift+Z`/`Ctrl+Z` → 点击工具栏 `撤销` → 点击工具栏 `重做`），走完整 `SDL3 后端 → ImGui → InputTextMultiline` 路径；用于验证“编辑器聚焦时 `Ctrl+Z`/`Ctrl+Y`/`Ctrl+Shift+Z`/`Ctrl+S` 与 InputText 内置撤销不冲突、撤销后继续输入/保存正确、工具栏按钮与已保存基线脏状态正确”。
- 实测（见 §4）：脚本结束后磁盘 `main.lua` 精确等于 `原文件 + 演示注释行 + "R"`（1477 字节 vs 原 1414 字节；若聚焦 `Ctrl+Z` 未生效/未 reload，`R` 会接在 `Q` 后成为 `QR` 或保存结果不同）；末帧截图显示缓冲区为“原文件 + 演示注释行”（无 `R`，相对已保存基线为脏）、`撤销`/`重做` 均启用、顶栏 `已重做 main.lua`、悬停 `重做` 的 tooltip `重做被撤销的修改（Ctrl+Y 或 Ctrl+Shift+Z）`。

## 2. 改动文件

- 新增：`workbench/src/undo_stack.h`、`workbench/src/syntax_highlight.h`。
- 修改：`workbench/src/main.cpp`（AppState 编辑器状态、Files/Manifest 工具栏与编辑/预览切换、`draw_highlighted_preview`、快捷键、自检 `self_test_editor_pure`/`self_test_highlight_pure`/`self_test_editor`、`--file`/`--file-preview`/`--editor-demo`、`-DRM_WB_QA` 注入钩子）。
- 文档：`workbench/README.md`、`README.md`、`docs/ROADMAP.md`、`docs/TUTORIAL.md`（编辑器相关行）、本 evidence。
- 新增截图：`docs/evidence/2026-12-30-workbench-editor-*.png`（7 张，见 §3）。
- 未改：`rmtool/` 全部 Python、`tests/`、`workbench/src/*` 其他文件、`workbench/CMakeLists.txt`、`--tab` 0..14 映射、Relink 检出、`third_party/`、`.github/`。未 push。

## 3. 截图（1360×860，Linux `SDL_VIDEODRIVER=offscreen` + software，中文 dark 为主）

| 文件 | 场景 / 命令要点 | 内容 |
| --- | --- | --- |
| `2026-12-30-workbench-editor-lua-preview.png` | `--select hello-f1 --file main.lua --editor-demo --file-preview`（examples） | Files 页 Lua 高亮预览：行号 gutter、注释灰/字符串绿/`local`·`function`·`true` 紫/数字琥珀；`已修改` 胶囊；`撤销`/`重做` 均启用（`--editor-demo`：原文件→编辑→再编辑→撤销一次）；`返回编辑`；`保存文件`/`重新读取`；长行横向滚动条 |
| `2026-12-30-workbench-editor-lua-edit.png` | `--select hello-f1 --file main.lua --editor-demo`（examples） | 可编辑默认视图：`InputTextMultiline` 纯文本等宽；同一 `撤销`/`重做`/`已修改` 工具栏 + `高亮预览` 按钮；Ctrl+S/Ctrl+Z/Ctrl+Y 提示 |
| `2026-12-30-workbench-editor-json-preview.png` | `--workspace .work/editor-demo/json-mod --file content.json --editor-demo --file-preview`（临时夹具：`forge-content-c/content.json` + `mod.ini`） | JSON 高亮预览：键蓝/字符串绿/数字琥珀/`true` 紫；行号；`撤销`/`重做` 启用 + `已修改` |
| `2026-12-30-workbench-editor-ini-preview.png` | `--select hello-f1 --tab manifest --editor-demo --file-preview`（examples） | Manifest 页 `mod.ini` 的 INI 高亮预览：`[mod]` 紫、键蓝、值绿、`; workbench editor demo…` 注释灰；行号；`撤销`/`重做`/`已修改`/`返回编辑`/`保存 mod.ini`/`重新读取`/`打开目录` |
| `2026-12-30-workbench-editor-readonly-preview.png` | `--workspace .work/editor-demo/big-mod --file lib/big.lua`（临时夹具：~146KB Lua，含中文注释/字符串） | 只读 >96KB 默认高亮预览：行号、Lua 着色、CJK 行回落正文体（无缺字）、混合行 `local 武器名称 = "太刀 · 试作型"`；无 `撤销`/`重做`/`已修改`；`源码文本` 切换；长行横向滚动 |
| `2026-12-30-workbench-editor-en-lua-preview.png` | 同上 + `--no-cjk-font`（英文 UI） | 英文标签：`Undo`/`Redo`/`Back to editor`/`Save file`/`Reload file`、`modified`、提示行不截断（英文 UI 15 标签换行） |
| `2026-12-30-workbench-editor-qa-toolbar-undo-redo.png` | `-DRM_WB_QA` QA 构建 + `RM_WB_QA=editor`（临时夹具 `qa-mod` = hello-f1 副本） | 键盘注入脚本末尾：缓冲区=原文件+演示注释（无 `R`）、`已修改`、`撤销`/`重做` 启用、顶栏 `已重做 main.lua`、`重做` tooltip；磁盘仍为 Ctrl+S 写出的 `原文件+注释+R` |

工作区临时夹具（不提交，均在 worktree `.work/` 且被 `.gitignore` 忽略）：`.work/editor-demo/{big-mod,json-mod,edge-mod,qa-mod}`、`.work/shots/`（BMP 原图与边缘用例：二进制/空文件/单行 168KB/Markdown 纯文本回退/英文/Manifest 编辑态；`.work/build-ui-editor-qa` 为 QA 构建目录）。`edge-*` 未入库，结论见 §4。

## 4. 验证

- **构建**（仓库根、worktree 源码）：`TMPDIR=.work/tmp cmake -S .work/ui-editor/workbench -B .work/build-ui-editor -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON && TMPDIR=.work/tmp cmake --build .work/build-ui-editor -j 12` → 成功（系统 SDL3 3.4.22；`main.cpp` 重新编译无 warning/error）。
- **`--self-test`**（`--relink <Relink>`、`--workspace <Relink>/sdk/runtime-mod/examples`、`--rmtool-root <worktree>`）→ rc0：
  `workbench self-test OK: mods=19 selected=hello-f1 hooks=21 events=23 exports=65 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok`
  - 新增纯断言：`editor`（UndoStack 空栈/默认上限 100/8MiB/reset/commit 去重/undo/redo/脏状态 vs 已保存基线/`mark_saved` 保留历史/撤销越界/重做越界/撤销后新编辑清空 redo/步数上限 3 淘汰最旧/字节上限 12 淘汰最旧/超大当前快照保留/`max_steps=0`/`max_bytes=0`/`reset`/`clear`/空历史 commit 建立基线）；`highlight`（语言识别 15 例含大小写/Windows 路径/点号在斜杠前；split_lines 空/尾换行/CRLF/空行；expand_tabs 4 列/CJK/自定义宽度；clip_utf8_prefix ASCII/3 字节 CJK/4 字节 emoji 边界；Lua 关键字/字面量/字符串/转义/长括号/长注释/数字/`a.b`/CJK；JSON 键/字符串/转义/数字/字面量/`//`/`/* */`/未闭合/CJK/`trueish`；INI 节/键值/缩进/`;`/`#`/行内 `\s[#;]`/`value;not-comment`/首个 `=`/空值/CJK；Plain 回退；全部样例 span 连续覆盖/UTF-8 边界/拼接还原）。
  - 状态级集成（`.work/workbench-selftest/editor-mod` 夹具，用后清理）：初始加载历史重置；编辑→脏；undo/redo 迁移与边界 no-op；撤销后新编辑清空 redo；Save 写盘+保留历史+移动基线；保存后 undo 变脏、redo 回基线变干净；Reload 重置历史/脏状态；切文件重置历史且不改磁盘；`insert_catalog_snippet` 写入历史→undo 还原→redo 重放且不落盘；只读 >96KB 默认高亮/无历史/预览行可 tokenize；二进制/不可读清空缓存/历史/高亮；`editor_demo_file`/`editor_demo_manifest` 为脏+undo/redo 均可用+不落盘；Manifest 编辑/撤销/重做/保存/新编辑清空 redo/重载重置。
- **`--self-test-authoring`** → `authoring self-test OK: mods=19 ready=19 templates=14 available=14 edges=2 problems=0`；**`--self-test-locale`** → `locale self-test OK: languages=2 preview=6 write=false`；**`--self-test-install`** → `install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok`（输出与顺序不变）。
- **15 标签冒烟**（无 `--ports`，本机无 Monster-Ports 检出；`--relink` examples、`--select hello-f1`、`--frames 3`、离屏截图）：`--tab 0..14` 全部 rc0；命名别名 `manifest check load-plan loadplan dependencies audit inspect files locales locale builder build pack catalog api api-catalog ports run diagnostics diag release coexist 共存 源码 清单` 全部 rc0；无 `imgui-error`/Assert/Aborted；`--tab 15`、`--tab bogus` 均 rc2 并提示 `0..14`。新增参数：`--file main.lua --editor-demo --file-preview`、`--tab manifest --editor-demo --file-preview`、`--tab manifest --file main.lua`、`--file mod.ini --editor-demo` 均 rc0；`--file does-not-exist.lua` rc0 并 stderr 警告 `did not match a file in mod 'dep-lib'`；`--help` 列出 `--file`/`--file-preview`/`--editor-demo` 与更新后的 `--self-test` 说明。
- **边缘用例**（离屏截图人工核对）：二进制 `.lua`（含 NUL）→ 纯占位 `(binary file; …)`、无按钮/无高亮；空文件 `empty.lua` 编辑态可打开，`--file-preview` 显示行号 1 空行、`撤销`/`重做` 禁用；168KB 单行 Lua → 只读默认高亮、行 1 前缀截断 + 横向滚动、行 2 截断提示、无崩溃；`notes.md` 含中文 → 可编辑纯文本回退预览（行号 + 正文体，无着色）；英文 UI 工具栏/提示不截断；Manifest 编辑态默认等宽、禁用态按钮、无 `已修改`。
- **QA 键盘/工具栏交互**（`-DRM_WB_QA` 构建，`RM_WB_QA=editor`，`qa-mod` = hello-f1 副本，`--file main.lua --editor-demo --frames 47`）：
  - 磁盘结果：`qa-mod/main.lua` = 原文件 + `\n-- workbench editor demo: unsaved edit (not written to disk)\n` + `R`（1477 字节；原始 1414 字节）→ 证明：点击聚焦编辑器后 `Ctrl+End` + 文本输入 `Q` 生效并被记录；聚焦态 `Ctrl+Z` 撤销 `Q` 且活动 InputText 被正确 reload（随后输入 `R` 追加在演示注释之后而非 `Q` 之后）；`Ctrl+S` 保存了当时缓冲区（`…+R`）。
  - 末帧截图：缓冲区为“原文件 + 演示注释”（无 `R`），相对已保存基线显示 `已修改`；`撤销`/`重做` 均启用；顶栏 `已重做 main.lua`；悬停 `重做` 显示 tooltip `重做被撤销的修改（Ctrl+Y 或 Ctrl+Shift+Z）` → 证明：保存后 `Ctrl+Z` 变脏、`Ctrl+Y` 回基线、`Ctrl+Z` 后 `Ctrl+Shift+Z` 重做生效、工具栏 `撤销` 回到初始加载快照、工具栏 `重做` 回到演示态，且保存后的撤销/重做不改写磁盘（磁盘仍为 `…+R`）。
  - QA 构建命令：`TMPDIR=.work/tmp cmake -S .work/ui-editor/workbench -B .work/build-ui-editor-qa -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON -DCMAKE_CXX_FLAGS=-DRM_WB_QA`；默认构建不含该钩子（`#ifdef RM_WB_QA`）。
- **RM-Tools 全量测试**：`TMPDIR=.work/tmp python3 -B -m unittest discover -s tests` → `Ran 588 tests in 46.772s` / `OK (skipped=26)`（未设 `MHGUXX_RELINK`；**未改 Python/CLI，无新增/删除测试**；588 与基 `main` 一致）。
- `git diff --check` 干净；截图/夹具/构建均在 worktree 或 `.work/` 内，未写 `/tmp`（`TMPDIR=.work/tmp`）。

## 5. 限制与剩余

- **编辑区不做语法着色 overlay**：可编辑模式仍是纯文本 `InputTextMultiline`；`高亮预览` 是当前缓冲区的只读视图（切回编辑保留缓冲区与历史）。因此编辑时需切换预览查看着色/行号；无“边编辑边高亮”。
- **tokenizer 为逐行**：不跨行跟踪状态——Lua 长括号字符串/注释、JSON `/* */` 跨行时仅首行按字符串/注释着色，后续行按普通文本；INI 值与引号无语义（按首个 `=` 分割、行内注释按 `\s[#;]`）。
- **预览视图**：不换行（长行横向滚动）；不提供选区/复制/搜索/跳转行/光标；单行显示前缀上限 2048 字节 + `…`（编辑/纯文本视图仍完整）；只读文本仍受既有 96KB 读取上限（超出部分不显示）；`源码文本` 走既有 `ascii_code_box`（本身也是只读绘制、不可选中复制）。
- **CJK 渲染**：含非 ASCII 的行整行用正文体（17px），纯 ASCII 行用等宽体（13.5px）；混合行比纯 ASCII 行略大但行高统一 24px；非 ASCII 行内 `local`/字符串等 token 颜色正常；不是逐字符字体回退，极少数生僻字由正文体完整 CJK 覆盖。预览不缓存，96KB 级每帧重算（离屏无卡顿；未做大文件/低端机基准）。
- **撤销/重做**：快照粒度=每次缓冲区变更（连续键入不合并），默认 100 步 / 8MiB；只存文本不存光标/选区（撤销/重做后光标到末尾）；不持久化；切文件/重读/切模组清空；只覆盖 Files 可编辑文件与 Manifest（不覆盖本地化/构建/Ports 等其他输入框；这些输入保持 ImGui 原有撤销）；Manifest 页 `Ctrl+Z` 在 `##manifest` 聚焦或预览态生效（该页无其他文本输入）；`Ctrl+Z` 不接管外部编辑器路径输入框；`path_edit`/`Alt` 组合不触发。保存后撤销到保存前文本会正确显示 `已修改`，但预览/切换文件丢弃未保存修改仍是既有行为（无确认对话框）。
- **只读预览默认可切换**：只读文本（>96KB）默认高亮；二进制/不可读文件无切换按钮；只读文件仍不支持保存（沿用既有）。
- **Manifest 编辑器外观变化**：ASCII `mod.ini` 编辑态改为等宽字体（此前为正文体）；`高亮预览` 为新增按钮；`已修改` 胶囊按已保存基线显示。
- **QA 注入仅覆盖编辑器键位/工具栏路径**：`-DRM_WB_QA` 仅用于本批离屏回归，不随默认构建发布；未做真实桌面窗口/Windows/macOS 交互验证（仅 Linux offscreen + 系统 SDL3 3.4.22）；`--ports` 因本机无 Monster-Ports 检出未运行（Ports 代码未改）；未改 Relink，也未做真实 Windows CI 复跑（新增 C++ 仅标准 C++17/ImGui/SDL 与 vendored 头文件；`ImGui::GetInputTextState` 为 vendored 1.92.8 内部 API，升级 ImGui 时需复验 `ReloadUserBufAndMoveToEnd` 行为）。
- 未做：编辑区高亮 overlay/实时着色、多光标/查找替换、自动缩进/括号匹配、差异视图、撤销历史持久化、预览内复制、行号点击跳转、LSP/补全；这些均在本批范围之外。

## 合并后验证与跨平台 CI（提交 `8938211`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并到 `main`（同时含内容构建器 amulet/预设批 + 密钥轮换证据）后重建 `.work/build-final` 并复核：`--self-test --relink <abs Relink> --workspace <abs Relink>/sdk/runtime-mod/examples` → `... builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok`；`--self-test --ports <abs Monster-Ports src>` 同 token 且 `ports=6 ports_check=ok ports_render=ok ports_cmd=ok`；`--self-test-authoring` `mods=19 ready=19 ... problems=0`；`--self-test-locale` `languages=2 preview=6 write=false`；`--self-test-install` 通过；`--tab files --select hello-f1 --file main.lua --file-preview` 离屏 rc0。
- 注意：`--ports` 自检的 live `build --dry-run` 会以 Monster-Ports 检出为 cwd 并传 `--sdk <relink>/runtime`；若 `--relink`/`--workspace` 传相对路径会解析到 ports cwd 下而报 `--sdk directory not found`——使用绝对路径（CI/正常启动默认绝对路径）即通过；这不是本批引入的问题（既有一致行为），已在限制中记录。
- `RM tools tests` run **`52742769824`**：**6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**624 tests**）。
- `RM Workbench build` run **`52742769900`**：**ubuntu-latest + windows-latest 均 success**（新 `undo_stack.h`/`syntax_highlight.h` + 编辑器/Manifest 改动在 MSVC/FetchContent SDL3 3.4.18 上构建 + `--self-test` 通过，含 `editor=ok highlight=ok`）。
- 本地 `python3 -m unittest discover -s tests`：**624 tests OK（32 skipped）**；未在真实 Windows/macOS 桌面交互目视验证（仅 CI 构建/自检）；编辑区实时高亮 overlay/复制/查找/持久化历史未做；临时仓库已删。
