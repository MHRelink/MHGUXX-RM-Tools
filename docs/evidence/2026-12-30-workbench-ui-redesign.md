# RM Workbench UI 重做（2026-12-30）

> 触发：用户直接反馈现有 Workbench“UI 真是丑爆了”。本批只改 Workbench 表现层/交互壳层与面板排版（C++17 + ImGui 1.92.8 + SDL3）；**不改** `rmtool` CLI/JSON 语义、不改 `--tab` 顺序、不改 `--select`/`--screenshot`/`--self-test*`/`--ports` 契约；基于 RM-Tools `main = cb8d898` 的独立 worktree/分支 `ui/workbench-overhaul` 完成，未 push。

## 1. 改前问题（before）

旧实现 = 默认 ImGui dark/light + 约 20 行 `apply_theme` 覆写几个颜色 + 单一 17px 无衬线字体：

- 顶栏 96px 内挤标题 + 两行路径输入 + 5 个同色按钮；路径输入框短且截断无语义提示。
- 左侧 19 个模组为裸 `Selectable` 列表，无搜索、无类型/名称提示、无选中条、无计数。
- 14 个详情页用默认 ImGui TabBar 挤在一行；无状态提示。
- 输入框与按钮同为蓝色系（发布页 `Signing key`/`Signature output` 等整排看起来像按钮，分不清输入/按钮）。
- 大量区块用带边框 `BeginChild` 套娃；标题是 `— 错误解释（explain --check）———` 这类调试风分隔线 + 中英命令混排。
- 日志固定高度常驻、不可折叠，默认 sans 字体、无行数/上下文；无空状态。
- 无主/次/危险按钮层级、无徽标/胶囊/卡片规范、无 hover 细节。

改前截图：`docs/evidence/2026-12-29-m2-workbench-zh.png`、`2026-12-29-m2-workbench-light.png`、`2026-12-29-m3-diagnostics.png`、`2026-12-30-workbench-release-signing.png`；本批 before 对照另存 `.work/ui-shots/before-{manifest,diagnostics,release}.png`（工作区临时目录，不随仓库提交）。

## 2. 改后（after）

### 2.1 设计系统 `workbench/src/ui_theme.h`（新增，header-only）

- **两套 token**（`set_dark_palette`/`set_light_palette`）：dark `bg #0b0e14`、`panel #141820`、`panel_alt #191e28`、`raised #232a38`、`border #272f3e`、`text #e7ecf4`、`muted #94a0b2`、`accent #407ef4`、`input_bg #0c0f15`、`row_selected #22375c`、`ok #4ade9c`、`warn #fab85c`、`err #ff7676`、`info #7ab4ff`、`violet #b08eff`；light `bg #ebeff5`、`panel #ffffff`、`panel_alt #f4f7fb`、`raised #e9eef5`、`border #cfd7e3`、`accent #2563eb`、`input_bg #ffffff`、`row_selected #dce8fd`、`ok #15803d`、`warn #b45a0a`、`err #be2828`、`info #1d5abe`、`violet #7c3aed`。`apply_theme(light)` 一次性写入 `ImGuiStyle`：root 圆角 12 / card 10 / frame 6、`WindowBorderSize 0`（根窗口无边框、卡片用 1px child 边框）、`FramePadding (10,5)`（27px 控件）、`ItemSpacing (8,7)`、`CellPadding (8,5)`、`WindowPadding (12,10)`、滚动条 10px 等；输入框（`FrameBg = input_bg`，深/白底内凹）、按钮（`Button = raised` 中性底）、主按钮（accent 实心）、危险按钮（error 淡底）视觉分离。
- **字体层级（5 档）**：body 17px（完整 CJK）、bold 19.5px（标题；CJK 常用字范围）、tab 15.5px（标签/紧凑按钮）、small 13.5px（说明/胶囊）、mono 13.5px（日志/路径/输出；Linux DejaVuSansMono 或 LiberationMono，Windows Consolas/Courier，macOS Menlo）；CJK 模式下 mono 以 `MergeMode` 合并常用 2500 汉字；`--no-cjk-font`/缺字体时回落 `DejaVuSans` + `AddFontDefaultVector`，英文 UI 与日志仍可用。字体可用 `RM_WORKBENCH_FONT`（CJK 正文）/`RM_WORKBENCH_FONT_BOLD`/`RM_WORKBENCH_FONT_MONO`/`RM_WORKBENCH_FONT_LATIN` 覆盖。**ImGui 1.92 注意**：`PushFont(font)` 单独调用会保留当前字号，`ui::push_font` 显式传 `font->LegacySize`，使 bold/small/tab/mono 各自切到对应字号。
- **组件**：主按钮（accent 实心）/ 次按钮（中性 raised + strong 边框）/ 幽灵按钮（透明 hover 底）/ 危险按钮（error 淡底红字）；状态胶囊（颜色点 + 文本 + 淡色底 + 描边）；小徽标（tab/表格状态）；`section(title, hint)`（accent 竖条 + 粗体标题 + 灰色命令提示，替代调试风分隔线）；`card_begin/card_end`（`AutoResizeY` 内卡片）；`box_begin/box_end`（内凹等宽输出盒，非 ASCII 内容自动回落正文体避免缺字）；`empty_state`（accent 竖条 + 标题 + 换行说明的空状态卡片）；`pill/hint_after_pill`；`elide_tail/elide_head`（UTF-8 近似宽度截断，完整内容放 tooltip）；`kind_color` 等。

### 2.2 壳层结构（`workbench/src/main.cpp`）

- **顶栏（84px 卡片）**：`RM` accent 方块 + **RM Workbench** 粗体标题 + `RM API 模组工作台` 副标题（英文 UI 为 `Runtime Mods authoring workbench`）；右侧状态胶囊：`state.status` 语义映射（`发布检查通过`/`依赖检查通过`/`检查通过`/`发现错误`…，tooltip 保留原始 status token）+ `模组 N` + `API 目录`（已加载/待加载）+ 发布就绪状态（运行过发布检查时）；最右主题按钮（圆环图标 + `主题`，tooltip 显示切换方向）。第二行：`工作区` / `Relink` 路径为**点击编辑**的尾部省略显示（完整路径 tooltip + 铅笔图标，Enter/失焦确认，Esc 取消；编辑路径期间禁用 F5/Ctrl+S 等快捷键）、`…` 原生目录选择、主按钮 **重新加载**、次按钮 **刷新目录**。编辑器/路径/日志/输出用等宽字体；主题切换在下一帧统一应用。
- **左侧栏（300px 卡片）**：`模组` 粗体 + 数量胶囊（筛选时右侧显示 `匹配 / 总数`）；带放大镜图标与 `×` 清除的搜索框（按 ID/名称/类型/路径过滤）；**双行模组行**：类型色点（lua=info 蓝 / wasm=violet 紫 / native=ok 绿）+ `id` 主行 + `name`（无 name 时目录名）次行 + 右侧 kind 徽标 + hover/选中底（选中 accent 描边 + 左侧 3px accent 条）+ 完整信息 tooltip（路径/ID/kind/name）；选中自动滚动可见；空工作区/无匹配均有空状态。
- **自绘 14 标签条**（`draw_tab_strip`）：胶囊式标签（选中 accent 实心 + 白字，hover 中性，未选灰字）；按逻辑分组留额外间距（清单/检查/加载计划/审计/体检/源码 ｜ 本地化/构建/打包 ｜ API 目录/移植工具/运行 ｜ 诊断/发布）；**状态徽标**：`Check`（错误+警告数，或 `OK`）、`Load plan`（problems 数，或 `OK`）、`Ports`（registry 模块数）、`Diagnostics`（explain/locale/deps 失败分区数，或 `OK`）、`Release`（`OK`，或 errors+warnings 数/`!`）；窄窗口自动换行（14 个始终完整显示，不截断）；`--tab N` 视觉顺序 0..13 不变。
- **日志卡片**：默认 136px，可折叠到 42px（chevron 三角按钮 + tooltip）；标题 + 行数徽标（`1 line`/`N lines`）+ `rmtool`/`relink` 上下文（等宽、尾省略、tooltip 完整）+ 危险样式 `清空`；内容为内凹等宽盒，保留自动滚底；空状态提示“暂无日志输出…”。
- **详情区**：卡片容器；各页统一 `ui::section`/`card`/`empty_state`/主次按钮/等宽输出盒；顶栏与侧栏、日志卡片无嵌套边框套娃；`ui::empty_state` 在未运行/无结果/无模组/目录为空等场景统一显示。
- **各标签页**：
  - **清单**：左侧等宽省略路径（tooltip 完整）+ 右对齐主按钮 `保存 mod.ini` / 次按钮 `重新读取`、`打开目录`；快捷键小字提示；编辑器铺满剩余高度。
  - **检查 / 审计 / 体检**：主按钮运行 + 小字提示；状态胶囊 + `returncode`；结果用内卡片（Check/Audit）或分区（Inspect）；错误/警告/命中按 `err`/`warn` 着色；未运行时为空状态；Check 原始 `rmod_check` 输出进等宽输出盒。
  - **加载计划**：`Check workspace` + `Copy JSON` + 过滤框、无问题/问题胶囊与计数、`aliases` 汇总、advisory 行、`problems` 内卡片、`预计加载顺序`（新增 **提供别名 / Provides** 列，mods 表内滚动）与 `依赖、冲突、advisory 与顺序声明` 表（完整显示；表格局部 `CellPadding (8,2)` 紧凑行；别名边目标 `*` + tooltip `通过别名 -> providers`；advisory/软冲突/环状态 warn 色与 `推荐/建议/软冲突/缺失/满足/顺序环/依赖环` 等标签）。
  - **源码**：工具行（外部编辑器输入 + 浏览 + 打开/刷新/目录）；左侧文件卡（自绘单行、选中条、hover）与右侧预览/编辑卡；可编辑文本用等宽（非 ASCII 内容回落正文体防止缺字）、未保存 `已修改` 胶囊、`保存文件`/`重新读取`；只读预览进等宽盒。
  - **本地化**：`ui::section` 分区（语言报告 / 补齐预览 / 写入结果）、状态胶囊、路径 caption、`检查语言文件`/`预览补齐`/`写入预览内容` 主次层级、未检查空状态；表格沿用主题色。
  - **构建**：小标签 + 输入行（类型/Mod ID/原生 ID/显示名称/描述/内容键/输出目录/按类型参数）；主按钮 `生成内容模组` + 次按钮 `打开输出目录`；输出进等宽盒；模板/批量子页接入同一主题与空状态/按钮层级。
  - **打包**：输出路径 + 主按钮 `打包 (.rmod)` / 次按钮 `校验`；`签名与密钥` 分区（签名私钥/验签公钥 + 浏览、Keygen 目录 + 按钮）；`尚未生成归档` 空状态；输出进等宽盒。
  - **API 目录**：搜索框（放大镜 + 输入）+ 分节下拉 + `刷新目录` 次按钮 + 计数行；目录列表为内凹卡片（滚动）；选中条目用等宽盒展示 + 主按钮 `复制片段`（次按钮复制/插入/检索/清除）；未选中时为空状态；docs 结果在下方滚动区。
  - **移植工具（Ports）**：`加载移植列表` 主按钮；`检查 registry` / `生成 hunts.tsv` 次按钮；三个表单的折叠标题条改为 `panel_alt` 手风琴头（不再用亮蓝 Header 色），右侧 `生成…`/`预检` 次按钮 + `运行…` 主按钮；表单局部紧凑度量（`FramePadding (8,3)`/`CellPadding (7,2)`/`ItemSpacing (8,4)`）使 **Build/Menu/Map-port 三表单 + 自定义命令行 + registry 表格在 1360×860 同屏可见**（小窗口可由 `ports-scroll` 滚动兜底）；自定义命令与结果进等宽输出盒；空/错误状态。
  - **运行**：Relink exe / 游戏根目录两行（输入 + 浏览 + 主按钮 `启动 Relink` / 次按钮 `打开游戏目录`）；`覆盖已安装模组` 勾选时安装按钮自动切危险样式，未勾选为次按钮；日志路径 caption + 刷新/打开日志/打开模组目录 + 自动刷新；空状态或等宽日志盒（错误红/警告黄高亮）。
  - **诊断**：`刷新全部诊断` 主按钮；当前模组路径 caption；Explain check / Locale report / Dependencies 三分区（`ui::section` + 命令提示）；每区运行按钮为次按钮、`补全缺失键（写入）` 为主按钮（未预览/有未保存语言修改时禁用并 tooltip 说明）；状态胶囊 + 计数；`en.ini`/`zh.ini` 行着色；Deps 显示 `provides`、`aliases`、`soft_conflicts`、`advisories`、别名边后缀（`（别名 -> providers）`）与环/顺序约束；示例工作区下三分区同屏。
  - **发布**：`运行发布检查` 主按钮 + `复制摘要` 次按钮 + `仅只读评审` 提示；评审区（独立滚动）为 **摘要卡**（就绪/风险/仅报告/错误/警告胶囊 + `ok/mode/rc` 等宽元信息 + 模组身份/版本/api/game + 归档行（仅实际归档时）+ 顶层 Errors/Warnings）+ **五项检查卡**（Check/Audit/Inspect/Locale/Deps：标签 + 状态胶囊 + 计数 + 错误/警告 + mono 命中行）+ **手动核对清单卡**；下方 `Index` / `Install from index` / `Author CI` 三个手风琴区块（`panel_alt` 标题条 + 命令提示 + 右侧主/次操作按钮 + `--force` 复选框）与签名/索引签名字段、`info` 等宽说明行；局部紧凑度量（`FramePadding (10,4)`、`WindowPadding (0,0)`、`ItemSpacing y=3`）使 **三区块 + 两行签名字段 + CI 行在 1360×860 同屏可见**；评审区在 1360×860 初始显示摘要 + 检查/审计/命中行，其余（Inspect/Locale/Deps 尾部与清单）在评审区内滚动（右侧滚动条可见）；运行结果/原始 JSON/YAML 进等宽输出盒。
  - **新 deps 字段在 GUI 中可见**：`load-plan` 侧 `provides` 列 / `aliases` 行 / `advisories` 行 / advisory 边与 `*` 别名边（截图 `redesign-loadplan.png`，`examples/tiers-demo`）；`deps` 侧 `mods[].provides`、`aliases` 汇总、`soft_conflicts`、`advisories` 与别名后缀（截图 `redesign-deps-tiers.png`，`tiers-demo/nice` 显示 `provides` + `aliases`；`soft_conflicts`/`advisories` 列表在 `deps` 返回时渲染，`tiers-demo/user` 的 Explain 提示较长、该分区在诊断滚动区内，未单独截图）。
- **输入/按钮/徽标规范**：`create_panel.cpp`/`deps_panel.cpp`/`locale_panel.cpp` 同步接入 `ui_theme.h`（新增 `ui_theme.h` 包含与 `ui::section`/`ui::pill`/`ui::box_begin`/`ui::empty_state`/主次按钮/主题色；`deps_panel.h` 仅加只读 `loaded()` 供 Load plan 徽标）。

### 2.3 改动文件

- 新增：`workbench/src/ui_theme.h`、`docs/evidence/2026-12-30-workbench-ui-redesign.md`、`docs/evidence/2026-12-30-workbench-redesign-*.png`（10 张 after）。
- 修改：`workbench/src/main.cpp`（壳层 + 各标签页样式/布局/徽标/空状态/按钮层级 + 5 档字体 + 新 deps 字段）、`workbench/src/deps_panel.cpp`、`workbench/src/deps_panel.h`（`loaded()`）、`workbench/src/create_panel.cpp`、`workbench/src/locale_panel.cpp`、`workbench/README.md`（UI/主题/日志/依赖字段/已知限制更新）、`README.md`（Workbench 条目补 UI 重做摘要与截图链接）。
- 未改：`rmtool/` 全部 Python、CLI 参数/JSON、`--tab` 顺序、`third_party/`、`CMakeLists.txt`（新头文件由 `src` include 路径直接包含）、`docs/ROADMAP.md`。

## 3. after 截图（1360×860，Linux offscreen，中文 dark 为主）

| 文件 | 内容 |
| --- | --- |
| `docs/evidence/2026-12-30-workbench-redesign-manifest.png` | 清单页（examples）：新顶栏/搜索+双行侧栏/分组胶囊标签/等宽日志 |
| `docs/evidence/2026-12-30-workbench-redesign-diagnostics.png` | 诊断页（hello-f1）：Explain/Locale/Deps 三分区同屏 + 状态胶囊 + 按钮层级 |
| `docs/evidence/2026-12-30-workbench-redesign-release.png` | 发布页（hello-f1）：摘要/检查卡 + Index/Install/Author CI 三区块与签名字段同屏；评审区可滚动 |
| `docs/evidence/2026-12-30-workbench-redesign-loadplan.png` | 加载计划（`examples/tiers-demo`）：`提供别名` 列、`别名`/`advisory` 行、别名边 `*`、软冲突/缺失状态 |
| `docs/evidence/2026-12-30-workbench-redesign-deps-tiers.png` | 诊断页（`examples/tiers-demo/nice`）：Deps 的 `provides`/`aliases` 汇总（+ locale 错误提示） |
| `docs/evidence/2026-12-30-workbench-redesign-ports.png` | 移植工具（`--ports`）：三表单 + 自定义命令 + registry 表格同屏 |
| `docs/evidence/2026-12-30-workbench-redesign-check.png` | 检查页（`--check-report`）：状态胶囊、结果卡、`rmod_check` 原始输出盒 |
| `docs/evidence/2026-12-30-workbench-redesign-run.png` | 运行页：两条路径行、安装/覆盖按钮、日志工具行、空状态 |
| `docs/evidence/2026-12-30-workbench-redesign-light.png` | 浅色主题（清单页） |
| `docs/evidence/2026-12-30-workbench-redesign-en.png` | `--no-cjk-font` 英文 UI（清单页，14 标签单行） |

工作区临时对照（不提交）：`.work/ui-shots/before-{manifest,diagnostics,release}.png`、`.work/ui-shots/after-{manifest,diagnostics,release,loadplan,loadplan-tiers,diagnostics-tiers,check,ports,run,audit,catalog,files,locales,pack,builder,light-manifest,light-release,en-manifest}.png`（before/after 同为 1360×860）。

## 4. 验证

- **构建**（在 RM-Tools 仓库根、worktree 源码）：`TMPDIR=$PWD/.work/tmp cmake -S .work/ui-overhaul/workbench -B .work/build-ui -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON && cmake --build .work/build-ui -j 12` → 成功，无 warning/error（系统 SDL3 3.4.22）。
- **截图命令**（离屏）：`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software .work/build-ui/rmworkbench --relink <RELINK> --workspace <WS> [--ports <PORTS>] --tab <name|N> --select hello-f1 --screenshot <bmp> --frames 7`，再 PIL 转 PNG（不写 `/tmp`，`TMPDIR=.work/tmp`）。
- **14 标签冒烟**：`--tab 0..13 --select hello-f1 --frames 3 --screenshot`（带 `--ports`）全部 rc0；14 个命名映射 `manifest|check|load-plan|audit|inspect|files|locales|builder|pack|catalog|ports|run|diagnostics|release` 全部 rc0；`--tab 13 --select 5`（数字索引）rc0；日志无 `imgui-error`/Assert。`--tab` 视觉顺序 0..13 与标签条一致。
- **`--self-test`（无 ports）**（`--relink <实时 Relink>`、`--workspace <RELINK>/sdk/runtime-mod/examples`）→ rc0：
  `workbench self-test OK: mods=19 selected=hello-f1 hooks=21 events=23 exports=65 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok`
- **`--self-test --ports <Monster-Ports/src>`** → rc0：
  `workbench self-test OK: mods=19 selected=hello-f1 hooks=21 events=23 exports=65 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok`
  （说明：`exports/wasm_imports/lua_api` 由 `rmtool catalog` 从当前 Relink 工作树动态提取，采集时 Relink 主工作树含 guestcall-dev 未提交新增导出/导入，故为 65/195/193；`--self-test` 不依赖 UI 外观，全部 token 顺序与写法保持。）
- **`--self-test-authoring`** → `authoring self-test OK: mods=19 ready=19 templates=14 available=14 edges=2 problems=0`
- **`--self-test-locale`**（`--workspace <RELINK>/sdk/runtime-mod/examples/hello-f1`）→ `locale self-test OK: languages=2 preview=6 write=false`
- **`--self-test-install`** → `install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok`
- **RM-Tools 全量测试**：`TMPDIR=.work/tmp python3 -B -m unittest discover -s tests` → `Ran 545 tests ... OK (skipped=18)`（未设 `MHGUXX_RELINK`；本批未改 Python/CLI，无新测试；UI 无像素级单元测试，由 self-test + 14 标签冒烟 + 截图回归覆盖）。
- `git diff --check` 干净；截图与证据文件均在 worktree/`.work/` 内，未写 `/tmp`。

## 5. 限制与剩余项

- 仅 Linux x86_64 + `SDL_VIDEODRIVER=offscreen`/系统 SDL3 3.4.22 验证；**未在真实 Windows/macOS 桌面交互目视验证**（Windows 仅既有 CI 构建/`--self-test`，本批未重跑 Windows CI）。ImGui 字体在不同平台/DPI 下可能有细微差异；高 DPI 下自绘文字（胶囊/标签/路径/日志）使用 `LegacySize`，未按 `io.DisplayFramebufferScale` 单独缩放，极端缩放下可能需微调。
- 主题只在本次运行生效：不写 `imgui.ini`、不持久化主题/窗口布局（沿用“不写 imgui.ini”约束）；不跟随系统深浅色。`--theme light`/`Ctrl+T` 可用（切换在下一帧统一应用）。
- 未内嵌图标字体；图标为几何绘制（主题圆环、搜索放大镜、铅笔、chevron、折叠三角、状态点）与 `×` 字符；`RM` 品牌块为圆角方块 + 文字。
- 等宽日志字体 = ASCII mono + 常用 2500 汉字合并；日志/路径里极少数生僻汉字可能缺字（正文/标题仍用完整 CJK 字体）；编辑器/只读预览在非 ASCII 内容时自动回落正文体（如 `ja.ini` 等），纯 ASCII 代码/输出用等宽；源码编辑器仍为基础文本编辑（无语法高亮/撤销重做）。
- 标签条在宽度不足时自动**换行**（14 个始终完整）而不是横向滚动；`--tab` 高亮仍按 0..13；英文 UI + 全部徽标时可能换到第二行。
- Tab 徽标只反映已加载状态（Check/Load plan/Ports/Diagnostics/Release 运行或加载后），切换模组/刷新后会重置；不改变任何 CLI 结果。侧栏按路径过滤依赖实时读取各 `mod.ini`（与旧实现每帧读取一致）。
- 栏内工具栏提示（`ui::toolbar_hint`）为单行不换行：1360×860 中文/英文均完整；窗口窄于约 1000px 时可能被右侧裁切（按钮本身仍可用，tooltip 保留完整说明）。
- 发布页评审区独立滚动：1360×860 初始可见摘要卡 + Check/Audit/命中行；Inspect/Locale/Deps 尾部与手动核对清单需在评审区滚动（下方三区块、签名字段、CI 行保持同屏；这是 84px 顶栏 + 136px 日志 + 106px 标签条后对垂直空间的取舍）；更小窗口下发布区/端口页/诊断页由局部滚动兜底。
- 新 deps 字段在 Load plan/Diagnostics 有表格/汇总与 tooltip，但**没有依赖图可视化**；`providers` 仅在别名边 tooltip/别名汇总中显示；`tiers-demo/user` 的 `soft_conflicts`/`advisories` 在诊断 Deps 中会渲染，但该夹具的 Explain 提示较长，需在诊断页滚动查看。`release` 的 warnings 仅在顶层 Warnings 区域展示 advisory 文本，不单列 advisory 表。
- 发布页仍只读评审（不生成归档）；Builder 单条表单仍为 item/armor/weapon 基础字段；coexist 仍无 Workbench 页面；跨 mod 工作区总览/批量诊断未做——这些属于功能缺口（见下）。
- 用户问“工具还差什么”的剩余清单（按优先级）：
  1. **功能完整度**：Builder 暴露本地化/多级/style 与控制器/任务/地图/怪物/护石/预设构建器；Workbench coexist 只读页；跨 mod 工作区总览/批量诊断/一键修复；发布页真实打包/归档 + 信任锚/密钥轮换/CI 签名示例；源码编辑器撤销重做/语法高亮/差异。
  2. **真实验证**：真实游戏/Android/Windows 交互验证发布产物与 Workbench；`ports` 真实构建端到端（assets/NDK/MinGW）；HAP 真机 license rawfile；`#75` 文档后续（`RUNTIME-MODS-NATIVE-ABI-POLICY.md` 的 `rm_native_net_ldn_status_v1` 小节；`rm_native_quest_party_v1` 条目已在 `e3a60b07` 待 cherry-pick）。
  3. **体验细节**：系统主题跟随/设置持久化、内嵌图标与品牌资产、依赖图/冲突可视化、命令面板/可配置快捷键、多选/拖拽、面板内搜索与过滤补全。

## 6. 跨平台 CI（提交 `5e02ada`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- `RM tools tests` run **`52711496771`**：**6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**545 tests**）。
- `RM Workbench build` run **`52711496821`**：**ubuntu-latest + windows-latest 均 success**（新 `ui_theme.h` 在 FetchContent SDL3 3.4.18 + Windows MSVC 上编译通过，`--self-test` 通过）。
- 本地 Linux：`build-ui` 构建/自检（无/有 ports、authoring/locale/install）、14 tab 冒烟、545 tests 通过；before/after 截图已入库；临时仓库已删除。
