# RM Workbench 依赖图：加载计划「表格 / 依赖图」视图、环路高亮、别名→提供者与自检（2026-12-30 第十一批）

> 触发：加载计划页只有表格（`load-plan --json`），缺少依赖/冲突/环路的图形化视图。本批在独立 worktree `.work/ui-graph`（分支 `feat/dependency-graph`，基 `main = fc91006`）完成；**只改 Workbench C++、文档/截图**，不改 Python `rmtool/`、CLI 参数/JSON 契约、`--tab` 0..14 的名称/顺序/数字映射；未 push。图数据直接来自既有只读命令 `rmtool deps --json <workspace>`，不新增 Python 字段。

## 1. 交付内容

### 1.1 加载计划页：`表格` / `依赖图` 切换 + `--graph`

- 加载计划（`--tab 2` / `load-plan`）顶部新增分段切换 `表格` / `依赖图`（`ui::tab_button`，与既有 `检查工作区` 主按钮同一行，**表格视图的原有行数/顺序不变**，截图对照 `docs/evidence/2026-12-30-workbench-redesign-loadplan.png`）。
  - `表格`：原 `DepsPanel`（`rmtool load-plan --json -- <mods...>`）逻辑、按钮、筛选、表格、日志完全不变（本批未改 `deps_panel.cpp/h`）。
  - `依赖图`：只读调用 `rmtool deps --json <workspace>`（`run_rmtool` 合并流 + `parse_cli_json`，与 coexist/总览相同的错误兼容方式；`ok=false`/退出码 1 仍是有效报告，只有退出码 2 且无 JSON 或非对象/缺 `mods` 才进入错误态）。
- **`--graph` 启动参数**：打开加载计划并进入依赖图视图；单独使用时等价于 `--graph --tab load-plan`；与显式 `--tab X` 同用时只切视图、不抢标签页（`--tab manifest --graph` 仍停在清单）；可与 `--load-plan` 同时使用（表格与图各缓存一份）。`--tab` 映射/报错文本（`0..14`）未变；`--help` 增加 `--graph` 行。
- **缓存与刷新**：图快照按工作区缓存（`graph.workspace`）；`scan_mods()`（重新加载/F5/`--load-plan` 启动扫描）清空缓存；工作区字符串在未重载时变化也会在下次进入图视图时作废重跑；`--graph` 启动即运行一次（`run_deps_graph`），界面内首次切到图视图/点 `刷新依赖图` 时先画一帧 `正在加载依赖图…`（下一帧同步运行并出图，`loading` 状态）；切换选中模组不重跑图；切回表格不丢图缓存。只读：不写任何文件、不运行 mod 代码。
- **状态**（`AppState.status` + 顶栏胶囊 + 日志 `[graph] ...`）：`graph running`（加载/刷新中）、`graph loaded`（`ok=true`，绿）、`graph issues`（依赖/冲突/环问题，`ok=false`，警告色）、`graph failed`（CLI 有输出但无有效报告/缺失工作区/工作区无 mod，红）、`graph unavailable`（CLI 无 `deps`，红）、`graph selected <id>`（点击节点选中，绿）。`--graph`/仅图视图时加载计划标签徽标回退显示图的问题数（errors 红 / warnings 警告 / `OK` 绿）；表格快照存在时仍优先表格徽标（原有行为不变）。

### 1.2 数据模型（`workbench/src/dep_graph.h`，纯 C++17，无 ImGui/SDL 依赖）

- `depgraph::build_model(const json& report)`：防御式读取 `rmtool deps --json`（缺键/旧 CLI/非对象不崩溃、不抛异常）：
  - `mods[]` → 节点（`id`/`version`/`kind`/`dir`/`provides`）；`order[]` → 节点 `in_order` + 0 起始加载序号，不在 `order` 的已安装模组标 `invalid`（如 Relink examples 的 `relink-town-demo`）；
  - `edges[]` → 必需/可选依赖边（`satisfied`/`issue`/`range`/`optional`）；`alias: true` + `providers[]` 解析到首个 provider 节点并保留全部 `providers` 文案（别名→提供者）；
  - `conflicts[]` / `soft_conflicts[]` → **仅 `conflict: true` 的生效关系**画红/橙色边（未安装/版本不匹配的声明不污染图；仍可在表格与 CLI 查看）；
  - `advisories[]`（`recommends`/`suggests`）→ 紫色/灰色点线（含别名→提供者解析与缺失目标）；
  - `load_order[]`（`after`/`before`）→ 顺序边（解析别名；同一对节点若已有依赖/advisory/conflict 关系则跳过，避免 `dep-user after dep-lib` 画两条重复边；`tiers-demo` 的 `user after shared-extra` 经别名解析到 `lib-b` 后仍会画出）；缺失目标 → 未解析节点 + `load-order-missing`；
  - 缺失/未解析目标（`missing-dependency`、`suggests-missing`、别名无提供者、顺序目标缺失等）→ 合成**未解析目标节点**（`id` 为目标名、`unresolved=true`，与真实模组节点区分；不与真实模组同名合并）；
  - `issues[]` → 按 `mod`/`peer` 挂到节点（tooltip 展示、`has_error`/`has_warning`、error/warning 计数）；`id-mismatch`/`bad-manifest` 等 error 也标 `invalid`；
  - `cycles[]` 为权威环标签（如 `cyc-a -> cyc-b -> cyc-a`；自环 `selfy -> selfy`；去重）；同时在**依赖 + 顺序边**上跑 Tarjan SCC：`cycles[]` 缺失/不完整时由 SCC 回退生成确定性环（合成夹具断言 `cycles=[]` 时仍能检测 a⇄b 与自环）；环内所有等待边（含弦）标 `cycle=true`；SCC 只用于等待图，不把冲突/advisory 误判成依赖环；
  - 统计：`cycle_count`、`invalid_nodes`、`unresolved_nodes`、`error_count`、`warning_count`、`conflict_count`、`soft_conflict_count`、`advisory_count`、`optional_count`、`alias_count`、`order_edge_count`、`unsatisfied_count`、`dependency_edge_count`。
- `depgraph::edge_label(edge, zh)`：中英双语边标签（`别名: shared-lib -> lib-a`、`缺失: missing-lib`、`可选: opt-lib · 缺失`、`冲突`、`软冲突`、`推荐: nice-lib -> nice`、`建议: hint-lib · 缺失`、`晚于: shared-extra -> lib-b`；画布箭头统一用 ASCII `->`，因为画布用的 CJK common-range 字体不含 U+2192）。
- `depgraph::compute_layout(model, options)`：确定性分层布局（同输入 → 同坐标，自检断言两次布局逐值相等）：
  - 对所有边做 SCC 凝聚 → 最长路径分层（`rank = 1 + max(前驱 rank)`；无前驱为 layer 0），保证每条边从左到右或同层；依赖环/自环节点自然同层；
  - 层内排序：SCC 成员连续；按前驱平均行号（barycenter）+ 初始顺序（`order` 序号，其次 report 顺序）排序；`max_rows=7` 时层内按列均衡换行（`cols=ceil(n/7)`、`rows=ceil(n/cols)`）；
  - **边界列放置**：发生换行（多列）的层，把有来自前层入边的节点放首列、把有去往后层出边的节点放末列（其余按 barycenter），跨层边因此只走层间空隙、不横穿中间列节点（Relink examples 19 个根节点 + `dep-user`→`dep-lib` 即靠此把 `dep-user` 放到末列；自检与截图均验证）；单列层保持纯 barycenter 顺序；
  - 层间空隙按跨层标签估算宽度加宽（ASCII 0.58em/CJK 1.02em 估算，取中英最大值 + 18px），保证标签落在层间空白内；同层弧：同列向下/向上**都向右鼓**（向上弧更宽），a⇄b 形成内外嵌套双弧，不撞左列；自环在右侧成环；同层跨列走 S 曲线；不同层用水平切线三次贝塞尔，平行边控制点偏移 28（中点偏移 21，避免标签重叠）；
  - 输出：`boxes[]`（x/y/w/h/layer/col/row）、`routes[]`（p0..p3 三次贝塞尔 + label_pos + same_layer/self_loop/bulge）、`layer_left/right/top/bottom`（画层带用）、`width/height`。
- `depgraph::fit_view` / `to_screen` / `to_graph`：适配视图（padding 16，zoom 0.35..1.3，居中）、屏幕↔图坐标变换；`cubic_point` / `cubic_tangent` / `distance_to_route`（采样 24 段的点到折线距离，用于边 hover 命中）。

### 1.3 图视图渲染与交互（`workbench/src/main.cpp`，ImDrawList）

- **画布**：内凹 `input_bg` 圆角画布（约 970×476 @1360×860），顶部叠加条：统计胶囊（模组/关系/别名/冲突/环/未解析/错误/警告，有才显示）、右侧操作提示（`拖拽平移 · 滚轮缩放 · 点击节点选中模组`；无边时改为 `未声明依赖边 · ...`）；有环时第二行红色 `成环 N` 胶囊 + 完整环标签（多环 ` | ` 连接，超宽省略）。画布下方为图区（层带→边→边标签→节点，按此顺序绘制；全部裁剪到画布内）。
- **层带**：每层一块淡 `panel_alt` 圆角带，稀疏图也能看出分层；层带不遮挡节点/标签（标签带 `input_bg` 底色小圆角背板）。
- **节点卡片**（170×44 @1.0）：左侧状态/类型色条（`kind_color(lua/native/wasm)`，异常时红/橙/紫/灰）；第一行 `id`（`tab` 字体 15.5px，超宽省略），第二行 `版本 · kind`（未解析：`未解析目标`；无效：`无效 · 版本 · kind`）+ 右侧 `#加载序号`（未解析/无效无序号）；右上角小徽标：`环`（红）/`!`（无效，红）/`?`（未解析，红/橙）；未解析节点用**虚线圆角边框** + 深色底；成环节点红色描边 + 红色外发光；当前侧栏选中模组对应节点 accent 描边/底色（按 `dir` 与 `state.mods[selected]` 的 `same_path` 匹配）；hover 提升底色/边框并切换手型光标。
- **边**（图例与绘制共用一套 `graph_edge_style`，保证图例不撒谎）：
  | 关系 | 线型 | 颜色 | 标签 |
  | --- | --- | --- | --- |
  | 必需依赖（满足） | 实线 | 灰白 | 无（别名时见下） |
  | 可选依赖（满足） | 点线 | 蓝 | 无（别名时见下） |
  | 别名边（依赖/建议/顺序） | 虚线 | 蓝/紫/灰 | `别名: <alias> -> <provider>` 等 |
  | 缺失/未满足的必需依赖 | 实线加粗 | 红 | `缺失: <target>` / `未满足: ...` |
  | 可选缺失 | 点线 | 橙 | `可选: <target> · 缺失` |
  | 硬冲突（`conflict=true`） | 实线加粗 | 红 | `冲突`（两端实心箭头） |
  | 软冲突（`conflict=true`） | 虚线 | 橙 | `软冲突` |
  | 推荐/建议 | 点线（别名虚线） | 紫 / 灰 | `推荐: ...` / `建议: ...` |
  | 顺序约束（`after`/`before`） | 长虚线 | 灰（缺失橙） | `晚于: ...` / `早于: ...` |
  | 环边 | 实线加粗（覆盖线型） | 红 | 无（环标签在顶部 + 节点 `环` 徽标） |
  所有边带实心三角箭头（红线 9.5px、普通 8px），沿末端切线指向目标节点边界；非环边先画、环边最后画（红色高亮在最上层）；与当前选中节点相连的边加粗 0.7px 并提亮；hover 边同样加粗。平行边（同 from/to，如 `tiers` 的依赖+推荐别名、`cycle` 的必需+推荐别名）控制点错开 28（曲线中点差 21px），标签不重叠。
- **边标签**：画在曲线中点/弧外侧，带 `input_bg` 0.9 透明背板；跨层边按层间实际宽度 `elide_tail`（正常情况下已按标签宽度加宽层距，不省略）；被选中/悬停的边标签更亮；环标签在顶部独立显示。
- **图例**：画布上方一行，含 9 项：必需（实线箭头）、可选（蓝点线）、别名（蓝虚线）、冲突/缺失（红实线）、软冲突/可选缺失（橙虚线）、推荐/建议（紫点线）、顺序（灰长虚线）、成环（红粗线）、未解析（橙虚线框）；英文/中文两套，过窄自动换行。
- **点击节点选中侧栏**：`InvisibleButton` 画布内按下/释放位移 < 4px 判定点击（拖拽 > 4px 变平移，不触发选中）；命中节点 → `graph_select_node()`：按 `dir` 与扫描到的模组路径 `same_path` 匹配 → 设置 `state.selected` + `load_manifest`（侧栏自动滚动），并回退按 `mod.ini` 的 `id` 匹配（覆盖路径拼写差异）；未解析目标不可选、只记日志/状态，不改变当前选中；workspace 仅指向单个模组目录而 `deps` 分析了父级兄弟时，图外兄弟节点点击只提示 `graph node is not in the scanned workspace`。
- **平移/缩放/适配**：左键拖拽平移（起始于节点也可拖）；中键/右键拖拽平移；滚轮以光标为锚点缩放（0.35..2.4，每格 12%）；工具栏右侧 `−` / `+` / `适应` + 当前百分比；`auto_fit` 时每帧按画布尺寸重新适配（窗口缩放自动适配），一旦手动平移/缩放即关闭，点 `适应` 恢复；`--graph` 启动自动适配。
- **Tooltip**（ImGui tooltip，不裁剪；hover 节点优先于边）：
  - 节点：`id v版本 [kind]`、加载顺序号或 `不在加载顺序（无效）`、完整路径、`provides` 别名、所属环标签、节点 issues（最多 6 条 + `... (+N)`）、关系列表（出/入方向、关系类型、紧凑标签、范围、`providers`、`issue`，最多 8 条 + `...`）、`点击在左侧选中该模组`；未解析节点显示 `未解析目标：不在当前工作区模组中...`。
  - 边：`from -> alias (别名) -> target`、关系+状态（`冲突 · 生效` / `未满足` / `缺失` / `环边`）、版本范围、别名与全部候选 providers、顺序语义、`issue`。
- **状态**：
  - loading：`正在加载依赖图…` 空状态 + 说明（`rmtool deps --json`，下一帧出图）；
  - error：`依赖图加载失败` 卡片（红胶囊 + `exit=N` + CLI 错误摘要，如 `rmtool: error: target not found: ...`；工作区路径；只读命令说明；CLI 不可用时 `依赖图不可用` 文案）+ 原始合并输出盒（若与错误摘要不同）+ `重试依赖图` 按钮；顶栏状态/日志同步；
  - empty：0 模组 → `没有可绘制的模组` 空状态（CLI 对空工作区实际返回 `no mods found`，走错误态）；有模组但 0 边 → 正常绘制孤立节点 + `0 关系` 胶囊 + 顶部提示 `未声明依赖边 · 拖拽平移 · 滚轮缩放`（截图 `...-no-edges.png`）。

### 1.4 自检（`--self-test` 末尾追加 `graph=ok`，旧 token/顺序不变）

- `depgraph::self_test()`（纯函数，在 `dep_graph.h`）：
  - 合成报告：9 个真实 mod + 3 个未解析目标（`opt-lib`/`missing-lib`/`ghost`）= 12 节点；a⇄b 环 + 自环 `selfy`；别名 `shared`→`lib`（保留 `providers: lib 1.2.3`）、别名推荐 `net`→`lib`、可选缺失 `opt-lib`、可选满足 `lib`、必需缺失 `missing-lib`、生效冲突 `app`→`rival`、未生效冲突 `absent-rival` 不建节点/边、软冲突 `app`→`b`、建议缺失 `ghost`、`load_order app after order-alias`→`extra`（别名解析 + 保留别名标签）、`id-mismatch` 令 `bad` 无效、5 条 issue 计数（4 error/1 warning）；
  - 断言节点/未解析/无效/环节点/环边（含自环）、别名/冲突/软冲突/建议/顺序边、`edge_label` 中英文、计数；
  - SCC 回退：删除 `cycles[]` 后仍检测 `a -> b -> a` 与 `selfy -> selfy`，且不把别名边误标环；
  - 布局：12 框不重叠、每条边端点落在节点边界、跨层边全为左→右、同层边走弧、a/b 同层、自环/孤立在第 0 层、app 在 a/b 环左侧、a⇄b 双弧同侧且上行弧更宽、两次布局逐值确定；
  - 路由：`cubic_point(0/1)` 端点、中点到曲线距离≈0、远点距离>100、`fit_view` 全图入视口且水平居中、坐标往返、非法/空/部分报告不崩溃；
  - 中英标签（别名 `alias: shared -> lib` / `别名: shared -> lib`、`missing`、`optional`、`after` 等）。
- **状态级夹具**（`self_test()` 内，`.work/workbench-selftest/graph-ws`，用真实 `rmtool deps --json`）：
  `cyc-a`⇄`cyc-b`、`prov`（`provides = shared-net, net-alias`）、`consumer`（必需别名 `shared-net`、可选 `opt-lib` 缺失 + `prov` 满足、冲突 `rival`、推荐别名 `net-alias`）、`rival`、`isolated`、`needy`（必需 `missing-lib` 缺失）、`opt-user`（可选 `prov` + `absent-opt` 缺失）→ 8 模组；
  断言：`nodes=11`（+`opt-lib`/`missing-lib`/`absent-opt` 未解析）、`edges=10`、`cycles=1`（`cyc-a -> cyc-b -> cyc-a`，环边 2 条、节点红）、`unresolved=3`、`invalid=0`、`conflict=1`、`optional=4`、`alias=2`、`unsatisfied=3`、`ok=false`、状态 `graph issues`、布局 boxes/routes=11/10；逐边断言别名→`prov`（`providers=["prov 2.1.0"]`）、推荐别名、未解析必需/可选、生效冲突；孤立节点无边；点击 `consumer` → 侧栏选中 `consumer`、`manifest_text` 含 `id = consumer`、状态 `graph selected consumer`；点击未解析 `opt-lib` 返回 false 且选中不变；`scan_mods()` 清空图缓存；缺失工作区 → `attempted=true`、`model.valid=false`、`error` 含 `not found`、`available=true`、状态 `graph failed`；空目录（无 `mod.ini`）→ `error` 含 `no mods`、状态 `graph failed`；夹具清理并恢复原工作区/选中。
- 输出：`... builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok`（旧 token 及顺序不变；`--self-test-authoring`/`--self-test-locale`/`--self-test-install` 输出与行为不变）。

### 1.5 RM_WB_QA 离屏点击回归（`-DRM_WB_QA` 构建，默认构建不含）

- `RM_WB_QA=graph` 在 1360×860 下对 `--workspace examples/tiers-demo --graph --select lib-a` 注入鼠标移动到 `user` 节点中心（565,470）→ 按下 → 释放；末帧验证：侧栏选中 `user`（高亮行 + 滚动）、图中 `user` 节点 accent 描边、`lib-a` 取消选中、顶栏状态 `已选中 user`、并显示 `user` 节点 tooltip（加载顺序 #5、路径、issues 2 条、关系 5 条含 `别名: shared-lib -> lib-a`/`providers: lib-a 1.0.0`/`范围`/`问题: suggests-missing`）。证据截图 `...-graph-click.png`（由 QA 构建生成；普通构建无此钩子）。

## 2. 改动文件

- 新增：`workbench/src/dep_graph.h`（约 1400 行：模型/环/SCC/布局/路由/标签/纯自检，无 ImGui 依赖）。
- 修改：`workbench/src/main.cpp`（`+1254/-3`：`DepGraphState`/`AppState.graph`/`load_plan_graph`、`--graph`、`fetch_deps_graph_report`/`run_deps_graph`/`graph_select_node`、图视图渲染/交互/tooltip/图例/错误/空/加载态、`draw_load_plan_tab`、标签徽标回退、`status_label`、`RM_WB_QA=graph`、状态级自检、`graph=ok` token；未改 `deps_panel.cpp/h`）。
- 修改文档：`workbench/README.md`、`README.md`、`docs/ROADMAP.md`、`docs/TUTORIAL.md`（依赖图/`--graph`/`graph=ok`/截图链接/限制）。
- 新增：`docs/evidence/2026-12-30-workbench-graph.md`、`docs/evidence/2026-12-30-workbench-graph-*.png`（6 张）。
- 未改：`rmtool/` 全部 Python、`tests/`、CLI/JSON 契约、`--tab` 0..14 映射、`third_party/`、Relink 检出、`.github/`。未 push。

## 3. 截图（1360×860，Linux `SDL_VIDEODRIVER=offscreen` + software，中文 dark）

| 文件 | 页面 / 夹具 | 内容 |
| --- | --- | --- |
| `2026-12-30-workbench-graph-examples.png` | 依赖图；Relink `examples`（`--select hello-f1`） | 20 模组 / 1 关系 / 1 错误；`dep-user`→`dep-lib` 单边（跨层，白灰实线箭头）；`relink-town-demo` 标红 `!`（`无效 · 1.0.0-Relink · native`，因 id 与目录名不符未进加载顺序）；3 列×7 行分层网格 + layer1 的 `dep-lib`；侧栏/图中 `hello-f1` 选中；标签徽标 `1` 红、顶栏 `依赖图发现问题` |
| `2026-12-30-workbench-graph-tiers.png` | 依赖图；`examples/tiers-demo`（`--select lib-a`） | 6 模组 / 5 关系 / 3 别名 / 1 冲突 / 1 未解析 / 2 警告；`别名: shared-lib -> lib-a`（蓝虚线→`lib-a`）、`晚于: shared-extra -> lib-b`（灰长虚线→`lib-b`，load_order 别名解析）、`推荐: nice-lib -> nice`（紫点线）、`软冲突`（橙虚线→`rival`）、`建议: hint-lib · 缺失`（灰点线→虚线橙框 `hint-lib` 未解析节点）；`user` 在层 0 向层 1 扇形展开；选中 `lib-a`；130% 适配 |
| `2026-12-30-workbench-graph-cycle.png` | 依赖图；夹具 `.work/graph-cycle`（`--select consumer`） | 12 模组 / 10 关系 / 2 别名 / 1 冲突 / 1 环 / 4 未解析 / 3 错误 / 3 警告；`cyc-a`⇄`cyc-b` 红框+红发光+`环` 徽标，右侧内外嵌套红色弧线箭头（上行弧更宽），顶部 `成环 1` + `cyc-a -> cyc-b -> cyc-a` 红字；`consumer`→`rival` 红实线 `冲突`（生效硬冲突）、`needy`→`missing-lib` 红实线 `缺失: missing-lib`、`consumer`→`opt-lib` 橙点线 `可选: opt-lib · 缺失`、`optional absent-opt` 橙点线、`alias shared-net -> prov` 蓝虚线、`recommends net-alias -> prov` 紫点线（平行错开、标签不重叠）、`suggests ghost-lib · 缺失` 灰点线；`isolated` 无连线；`rival`/`prov` 实心节点 + `#` 加载序号；113% 适配 |
| `2026-12-30-workbench-graph-error.png` | 依赖图；`--workspace .work/does-not-exist` | 错误态：红胶囊 `依赖图加载失败` + `exit=2`、`rmtool: error: target not found: /.../does-not-exist`、工作区路径、只读说明、`重试依赖图` 按钮；侧栏空工作区提示；顶栏 `依赖图加载失败`、日志 `[graph] rmtool: error: ...` |
| `2026-12-30-workbench-graph-no-edges.png` | 依赖图；夹具 `.work/graph-no-edges`（`solo-a`、`solo-b`，无任何声明） | 0 边空态：2 节点 + `0 关系` 胶囊 + 顶部 `未声明依赖边 · 拖拽平移 · 滚轮缩放`；无层带/边；选中 `solo-a`；130% 适配；标签徽标 `OK` 绿、顶栏 `依赖图已加载` |
| `2026-12-30-workbench-graph-click.png` | 依赖图 + `RM_WB_QA=graph` 点击回归；`examples/tiers-demo` | 离屏注入点击 `user` 节点后：侧栏 `user` 选中并滚动、图中 `user` accent、`lib-a` 取消选中、顶栏 `已选中 user`；`user` 节点 tooltip（`v1.0.0 [lua]`、加载顺序 #5、路径、issues 2 条、关系 5 条含范围/providers/issue、点击提示） |

工作区临时（不提交，`.work/` 已被 `.gitignore` 忽略）：`.work/ui-graph/.work/shots/{examples,tiers,cycle,error,no-edges,qa-click}.{bmp,png}`、`.work/ui-graph/.work/graph-cycle/`（`cyc-a`⇄`cyc-b`、`prov` provides `shared-net, net-alias`、`consumer` 必需别名+可选 `opt-lib`/`prov`+冲突 `rival`+推荐别名、`rival`、`isolated`、`needy`→`missing-lib`、`opt-user` 可选 `prov`/`absent-opt`）、`.work/ui-graph/.work/graph-no-edges/`（`solo-a`、`solo-b`）；自检夹具在 `.work/ui-graph/.work/workbench-selftest/` 创建后清理；构建目录 `.work/build-ui-graph`、QA 构建 `.work/build-ui-graph-qa`；`TMPDIR=.work/tmp`。

## 4. 验证

- **构建**：`cmake -S .work/ui-graph/workbench -B .work/build-ui-graph -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON && cmake --build .work/build-ui-graph -j 12` → 成功（系统 SDL3；无 warning/error）。QA 构建：`.work/build-ui-graph-qa`（`-DRM_WB_QA`，仅离屏点击回归用）。
- **`--self-test`**（Relink `examples` 工作区，`--relink <Relink>`、`--workspace <Relink>/sdk/runtime-mod/examples`、`--rmtool-root <worktree>`）→ rc0，约 **4.3s**：
  `workbench self-test OK: mods=20 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok`
  （Relink 检出当前 HEAD `58e6476d`，`examples` 现有 20 个 `mod.ini`、`exports=67`；早先 12-30 证据记为 19/65，系上游检出变化，本批未改扫描/catalog。）
- **`--self-test --ports <Monster-Ports/src>`** → rc0，约 **4.9s**：
  `... graph=ok` 同前，含 `ports=6 ports_check=ok ports_render=ok ports_cmd=ok`。
- **`--self-test-authoring`** → `authoring self-test OK: mods=20 ready=19 templates=14 available=14 edges=2 problems=1`（`problems=1` 为当前 Relink examples 的 `town` id 不匹配，上游检出变化；`--self-test-authoring` 逻辑未改）。
- **`--self-test-locale`** → `locale self-test OK: languages=2 preview=6 write=false`；**`--self-test-install`** → `install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok`。
- **15 标签冒烟**（带 `--relink`/`--workspace examples`/`--ports`/`--select hello-f1 --frames 3 --screenshot`，离屏）：`--tab 0..14` 全部 rc0；命名别名 `manifest check load-plan audit inspect files locales builder pack catalog ports run diagnostics release coexist 共存` 全部 rc0；stderr 无 `imgui-error`/Assertion；`--tab 15`、`--tab bogus` 均 rc2 并输出原 `0..14` 提示；`--help` rc0 且列出 `--graph`。
- **`--graph` 组合**：`--graph` 单独（自动进加载计划图视图）rc0；`--load-plan --graph` rc0（表格+图均运行）；`--tab manifest --graph` rc0（仍停在清单，不抢标签页）；`--tab load-plan --load-plan`（表格视图）rc0；对照截图 `.work/shots/table.png` 确认 `表格/依赖图` 与 `检查工作区` 同行、原两张表/筛选/徽标不变。
- **点击回归**（QA 构建）：`RM_WB_QA=graph .work/build-ui-graph-qa/rmworkbench --relink ... --workspace .../tiers-demo --graph --select lib-a --frames 14 --screenshot ...` → rc0；截图 `2026-12-30-workbench-graph-click.png` 验证点击 `user` 节点后侧栏选中/图中高亮/`已选中 user`/节点 tooltip；普通构建（无 `RM_WB_QA`）不含注入钩子。
- **RM-Tools 全量测试**：`TMPDIR=.work/tmp python3 -B -m unittest discover -s tests` → `Ran 624 tests in 44.622s` / `OK (skipped=33)`（基 `main` 同命令 624 tests / skipped=33；**未改 Python/CLI，无新增/删除测试**）。
- **`git diff --check`** → 干净；`git status` 仅上述 C++/文档/截图改动；无 `/tmp` 写入（所有构建/测试/截图/夹具用 `.work/tmp` 与 worktree `.work/`；调试早期卡死时曾短暂用 `/tmp/rmwb_pid_*` 存 PID，已立即删除，未留文件）。**开发中修掉的一个死循环**：首版虚线绘制用 `fmod` 相位 + `pos += seg`，在相位逼近 `dash_on` 时浮点停滞导致 `--graph` 截图进程 99% CPU 不退出；已改为整数区间求交（`[k*period, k*period+dash_on]` 与折线距离区间相交），`--graph` 截图约 2s 退出，自检 ~4.3s；`--frames` 正常退出。

## 5. 限制与剩余

- **同步运行**：`rmtool deps --json <workspace>` 与加载计划表格一致，是同步子进程（examples 约 0.1s 量级，大工作区随模组/声明数增长）；没有后台线程/进度条，仅用“先画一帧 loading、下一帧同步运行”的轻量过渡；`--graph` 启动时在进入事件循环前同步运行一次。大工作区可能需要更久，期间界面不刷新。
- **布局是确定性启发式**（非 Sugiyama 全交叉最小化）：SCC 凝聚 + 最长路径 + barycenter + 列均衡换行 + 多列层的首/末列边界放置。真实夹具（examples/tiers/cycle/no-edges）跨层边均走层间空隙、不穿节点；但若某层**入边节点数超过 `max_rows=7`**（目标层换行成多列且后列也有入边）或存在**跨越多层**的边（本批数据未出现），曲线可能穿过中间列/中间层节点（节点后画会遮住线）；同层非环的少数互指关系（如互相冲突）会走右侧弧，标签可能靠得较近。后续可换正交路由或增加跨层通道。
- **别名→提供者**：`deps` 的 `providers[]` 是全部候选（发现顺序），图把别名边指向 `providers[0]` 并在标签/tooltip 列出全部候选与版本；多提供者按范围选择实际 provider 的细节仍以表格/CLI 为准；`load_order` 别名用 `aliases` 映射的首个 provider（`aliases` 不区分范围）。别名带多 provider 时其他候选不单独画边。
- **关系覆盖**：`conflicts[]`/`soft_conflicts[]` 只画 `conflict=true` 的生效关系（未安装/范围不匹配的声明不画，表格/CLI 仍可查）；`advisories[]` 的 recommends/suggests 全部画（满足/缺失）；`load_order` 只画未被同对依赖/advisory/conflict 边覆盖的 `after`/`before`；`load_order` 目标缺失未在 `load_order[]` 出现时只通过 issues 体现在节点 tooltip/计数，不单独造边。
- **交互**：仅验证了 `RM_WB_QA=graph` 的真实 SDL→ImGui 点击；拖拽平移、滚轮/按钮缩放、`适应`、hover 边 tooltip、切换 `表格/依赖图` 按钮、`刷新依赖图` 按钮的鼠标路径未做离屏点击注入回归（代码路径为 ImGui 标准 `InvisibleButton`/`IsMouseClicked`/`IsMouseDragging`/`IsMouseWheel` + 纯函数 `fit_view`/`to_graph`；缩放/平移数学由自检的 `fit_view`/roundtrip 覆盖，节点点击由状态级自检 + QA 点击覆盖）；未在真实桌面交互目视验证。
- **环**：环标签取 `cycles[]`（SCC 回退按节点序号生成确定性顺序），自环/多环/共享节点的多环标签完整显示在顶部（超宽省略，tooltip 中节点会列所属环）；极多环时顶部标签会省略，节点徽标与红边仍保留。
- **字体/高 DPI**：画布文字用 `small/tab` 字体缩放；`->` 代替 Unicode 箭头以避免 CJK common-range 缺字；高 DPI 下未按 `FramebufferScale` 单独缩放（沿用现有 UI 限制）。
- **验证范围**：仅 Linux x86_64 + 系统 SDL3 + 离屏截图/QA 点击/自检；未在真实 Windows/macOS 桌面目视验证，未重跑 Windows CI（新增代码为标准 C++17 + ImGui/SDL 既有 API + 既有 `rmwb` 桥，风险较低但仍需 CI 复验）；未做真实游戏/Relink 运行验证。
- 后续：跨层边通道/正交路由、超过 7 行层的多列目标避让、多 provider 别名按范围高亮实际命中者、平移/缩放/切换按钮的 QA 注入回归、大工作区异步化/进度条。

## 6. 复现命令（工作区临时输出，不提交）

```bash
cd /home/elite/Projects/MHGUXX-RM-Tools
export TMPDIR=$PWD/.work/tmp
RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink
WS=$RELINK/sdk/runtime-mod/examples
PORTS=/home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src
ROOT=$PWD/.work/ui-graph
BIN=$PWD/.work/build-ui-graph/rmworkbench
OUT=$ROOT/.work/shots
export SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software

# 构建
cmake -S "$ROOT/workbench" -B .work/build-ui-graph -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
cmake --build .work/build-ui-graph -j 12

# 自检 / 其他自检 / 15 标签冒烟
"$BIN" --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --self-test
"$BIN" --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --ports "$PORTS" --self-test
"$BIN" --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --self-test-authoring
"$BIN" --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --self-test-locale
"$BIN" --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --self-test-install
for n in $(seq 0 14); do "$BIN" --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --ports "$PORTS" --tab $n --select hello-f1 --frames 3 --screenshot "$OUT/smoke.bmp" || echo "tab $n FAILED"; done

# 截图（fixture .work/graph-cycle 与 .work/graph-no-edges 见 §3；均为 worktree 内 .work/，不提交）
"$BIN" --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --graph --select hello-f1 --frames 8 --screenshot "$OUT/examples.bmp"
"$BIN" --relink "$RELINK" --workspace "$ROOT/examples/tiers-demo" --rmtool-root "$ROOT" --graph --select lib-a --frames 8 --screenshot "$OUT/tiers.bmp"
"$BIN" --relink "$RELINK" --workspace "$ROOT/.work/graph-cycle" --rmtool-root "$ROOT" --graph --select consumer --frames 8 --screenshot "$OUT/cycle.bmp"
"$BIN" --relink "$RELINK" --workspace "$ROOT/.work/does-not-exist" --rmtool-root "$ROOT" --graph --frames 8 --screenshot "$OUT/error.bmp"
"$BIN" --relink "$RELINK" --workspace "$ROOT/.work/graph-no-edges" --rmtool-root "$ROOT" --graph --select solo-a --frames 8 --screenshot "$OUT/no-edges.bmp"
# BMP -> PNG（PIL；再复制到 docs/evidence/2026-12-30-workbench-graph-*.png）

# QA 点击回归（仅 -DRM_WB_QA 构建；默认构建无注入钩子）
cmake -S "$ROOT/workbench" -B .work/build-ui-graph-qa -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON -DCMAKE_CXX_FLAGS=-DRM_WB_QA
cmake --build .work/build-ui-graph-qa -j 12
RM_WB_QA=graph .work/build-ui-graph-qa/rmworkbench --relink "$RELINK" --workspace "$ROOT/examples/tiers-demo" --rmtool-root "$ROOT" --graph --select lib-a --frames 14 --screenshot "$OUT/qa-click.bmp"
```

夹具 `.work/ui-graph/.work/graph-cycle/`（8 个 mod：`cyc-a`/`cyc-b` 互依赖、`prov` provides `shared-net, net-alias`、`consumer` 必需别名 `shared-net` + 可选 `opt-lib`/`prov` + 冲突 `rival` + 推荐别名 `net-alias`、`rival`、`isolated`、`needy`→`missing-lib`、`opt-user` 可选 `prov`/`absent-opt`；均为 `kind=lua`/`api=1`/`game=1.4.0`）与 `.work/ui-graph/.work/graph-no-edges/`（`solo-a`、`solo-b` 无声明）在 worktree 内临时创建，被 `.gitignore` 忽略；`rmtool deps --json` 对 cycle 夹具输出 `ok=false`（3 errors/3 warnings），对 no-edges 输出 `ok=true`（0 errors/0 warnings）。

## 合并后验证与跨平台 CI（提交 `1b204fd`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并 `feat/dependency-graph` + `feat/content-bindings` 后重建 `.work/build-final`：`--self-test`（本地 Relink 检出含 PR #79 本地合并：mods=20/exports=67）→ `... editor=ok highlight=ok graph=ok`；`--self-test --ports <abs>` 同 token + `ports=6 ...`；`--self-test-install`/`authoring`/`locale` 正常（authoring `problems=1` 系本地 Relink `examples/town` 的 mod.ini id 与目录名不匹配，属并行 PR 本地状态，非本批；CI 使用公开 master 19 示例时按既有通过）；`--graph --frames 4` 离屏 rc0；`python3 -m unittest discover -s tests` → **648 tests OK（40 skipped）**；`git diff --check` 干净。
- `RM tools tests` run **`52753564572`**：**6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**648 tests**）。
- `RM Workbench build` run **`52753564594`**：**ubuntu-latest + windows-latest 均 success**（`dep_graph.h`/图视图改动在 MSVC/FetchContent SDL3 上构建 + 自检含 `graph=ok`）。
- 本地未在真实 Windows/macOS 桌面目视依赖图；临时仓库已删。
