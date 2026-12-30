# RM Workbench 页面补齐：共存只读页 / Builder 单条字段 / 跨模组总览（2026-12-30 第八批）

> 触发：第七批 UI 重做后遗留的功能缺口——Workbench 无 coexist 页面、Builder 单条表单未暴露 `content new` 的本地化/多级/style 参数、诊断只有单模组视图无跨模组总览。本批在独立 worktree `.work/ui-next`（分支 `feat/workbench-pages`，基 `main = 41d2c32`）完成；**只改 `workbench/` 与文档/截图**，不改 Python `rmtool/`、CLI 参数/JSON 契约、`--tab` 0..13 的名称/顺序/数字映射；未 push。

## 1. 交付内容

### 1.1 共存（Coexist）只读页 —— 第 15 个标签（`--tab 14` / `coexist`）

- 新增 `TabCoexist = 14`（`kTabCount = 15`）；0..13 的 `TabId` 与视觉顺序不变，`--tab 0..13` 行为与之前一致；数字范围更新为 `0..14`，新增 `coexist`/`共存` 名称别名；越界/未知名称退出 2 并提示 `0..14`。
- 调用既有 `rmtool coexist --json <workspace>`：`fetch_coexist_report()` 用 `rmwb::run_rmtool` 捕获合并流（POSIX `2>&1` / Windows 同管道），`parse_cli_json()` 解析纯 JSON 或 `rmtool: error: ...` + JSON 错误报告（致命 exit 2 时两者同时出现），不新增任何 CLI/JSON 字段。只读：不写入、不加载、不执行、不验证 Forge。
- 首次进入该页（`--tab coexist`/`--tab 14`/点击标签）与工作区重载后各自动扫描一次（约 0.1s）；`扫描共存` 按钮手动重跑；`scan_mods()` 清空旧结果；不写任何文件（只有日志，日志内容为 `[coexist] read-only scan root=... rm=... forge=... both_present=... warnings=...`）。
- 页面渲染（`draw_coexist_tab`）：
  - **5 张摘要卡**：`RM 模组`（`mod.ini` 数）、`Forge 产物`（`forge.count`，子行 `布局/插件 N + 启动器 M`）、`同时存在`（是/否）、`旧 mhgu-sdk 插件`（basename 精确匹配 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro` 的产物数）、`警告`（`warnings[]` 数）。
  - **同时存在状态卡**：`both_present=true` 时显示 `RM 与 Forge 产物同时存在` 警告卡——两套加载器独立共存、同一 hook 点/UI/输入/内容 ID 可能被触碰两次 → 人工复核；`rm.hook/rm.REPLACE/rm.AROUND/rm.patch_*` 与 Forge detours 不桥接、优先单一功能归属；只读存在性扫描（不验证/不加载/不修改 Forge、不含 Forge 代码）。非同时存在时按 `仅 RM` / `仅 Forge` / `都未检测到` 显示对应说明。
  - **左列**：`RM 模组` 表（`ID` / `类型` pill / `路径`）与 `旧 mhgu-sdk 内容插件` 建议卡：列出 legacy NRO 路径（相对扫描根显示、tooltip 完整绝对路径）并显示 `共享同一批 GU 表`、`同表后写入的冲突 ID 会被拒绝`、`使用不同内容 ID`、`切换/混用前备份整个存档目录` 与参考 `docs/FORGE-COEXISTENCE.md §2` / `docs/RUNTIME-MODS-API.md §5.3.8`；未检测到时绿色说明。
  - **右列**：`Forge 产物` 表（`类型`：`NRO 插件` / `mods/ 布局` / `plugins/ 目录` / `forge/ 目录` / `启动器元数据`；`标记`：`legacy mhgu-sdk` 警告 pill、`位于 RM 模组`（scoped companion/打包资源）info pill、`元数据` 或 `—`；`路径`，相对扫描根 + tooltip 完整绝对路径）与 `警告` 滚动列表（`errors[]` + `warnings[]`，小字换行；无警告时绿色 `无警告。`）。
  - **错误/空状态**：`ok=false`/缺失根目录/CLI 错误时显示 `扫描失败`、`errors[]`、`coexist_error` 与 `rmtool coexist output` 原始合并输出；CLI 不可用时提示 `coexist 命令不可用...`；`coexist scan failed` 状态、tab 徽标 `!` 红色、顶栏状态胶囊同步。无 RM/Forge 时显示空说明。
  - Tab 徽标：`coexist_ran` 后显示 `warnings` 数（warn 色）或 `OK`（无警告）；失败显示 `!`（err 色）。
- 新增辅助：`is_legacy_sdk_nro`（镜像 `rmtool.coexist.LEGACY_SDK_NRO_NAMES`，仅用于行标记/选卡，不改变 CLI 判定）、`coexist_warning_is_legacy`、`coexist_legacy_paths`、`coexist_forge_type_label`、`path_inside_any`、`rel_path` 相对扫描根显示（`comparison_path` 归一化后按扫描根截断；tooltip 保留完整绝对路径）。

### 1.2 Builder 单条表单字段补齐

- `run_content_builder` 重写为：`parse_locale_list`（客户端拆分/校验 locale 条目）→ 必填校验 → `build_content_builder_args`（纯 argv 构造，`--self-test` 断言）→ 调 `rmtool --relink R content new ...`；输出/错误/退出码逻辑保持（`content builder OK` / `content builder failed`；失败时输出与日志保留 CLI 错误）。
- **本地化**：`名称多语言`/`描述多语言` 输入框（`LANG=TEXT` 条目用 `;` 分隔，如 `en=Iron Sword; zh=铁剑`）；逐条作为可重复 `--name-locale` / `--description-locale` 传递；语言键与非空文本由 CLI 校验（en/es/zh/ko/ja/fr/de/ru）；普通名称/描述缺 `en` 时由 CLI 合并为 `en`（与 CLI 契约一致）；缺 `=` 的条目由客户端先拒绝（`builder fields invalid` + `--name-locale entry must be LANG=TEXT: '...'`，不启动 CLI/不写目录）。仅提供 `--name-locale` 而名称留空也接受（CLI 支持）。
- **多级/多值**：
  - `weapon`：`攻击 (N,N,…)`（`--attack`，决定等级数）、`斩味类型`（`--kire-type`）、可选 `斩味等级`（`--kire-level`）、可选 `孔位`（`--slots`）、可选 `会心`（`--affinity`）、`防御（多级）`（`--defense`；CLI 规则：标量 `12` 视为旧防具默认值而省略，多级列表才写入武器 `levels[].defense`）；保留 `weapon kind`/`model`/`price`/`rarity`。可选列表留空时不传对应 flag。
  - `armor`：`防御（N,N,…）`（`--defense`，如 `12,20,30` 生成多级）；其余 part/model/price 不变。
  - `item`：原 icon/rarity/sell price/max carry 不变。
  - 逗号列表长度/整数/范围错误由 CLI 返回并显示（如 `--attack (level 2) must be an integer: 'abc'`）；失败时状态 `content builder failed`、不创建模组目录。
- **style**：类型下拉新增 `style`；`原生 ID` 置灰且不传 `--id`（CLI 对 style 忽略/无原生 ID）；字段：`基础风格`（`--base`，`guild|striker|alchemy|aerial|adept|valor|0..5`，默认 `guild`，**留空=省略 base → 传 `--base ""`**）、`适用武器`（`--kinds`，逗号别名或 `7..21`，默认 `gs`，**留空=全部 14 种 → 传 `--kinds ""`**）、可选 `狩技槽`（`--art-slots 0..3`）、可选 `狩技 ID`（`--arts 1,2`）、可选 `风格 ID`（`--style-id 10..65535`）；小字提示静态风格需同模组非 native 武器绑定 `style = "<内容键>"` 才生效，以及空 base/kinds 语义。weapon 专用列表不泄漏到 style argv。
- 旧 item/armor/weapon argv 顺序与默认值保持不变（`--relink R content new MOD --type T --id ID --name NAME --dest DEST --icon-type ... --kire-type ...`，随后 `--description`、`--content-key`，新 flag 仅在设置时追加）；`--name` 仅在非空时传（locale-only 时省略，其余情况与旧版相同）。`--relink` 缺失/必填缺失沿用旧状态（`relink path not set`/`builder fields missing`）。
- **`--builder-demo item|armor|weapon|style`**：启动时打开「构建 → 单条内容」并预填演示数据（仅 UI 状态；不写文件、不调用 CLI）；非法值退出 2。用于演示/截图。
- 文档：`workbench/README.md`「构建（Builder）」小节、`docs/AUTHORING.md` content 小节、README Workbench 条目同步字段/错误/`--builder-demo` 说明。

### 1.3 跨模组总览 / 批量诊断（Diagnostics → 工作区总览）

- 诊断页改为两个子页签：`当前模组诊断`（原逻辑，默认；`--tab diagnostics --select hello-f1` 行为不变）与 `工作区总览`（新）；无选中模组时只显示总览。`--overview` 启动直达总览并自动批量运行；用一次性 `diag_overview_force` 强制选中总览子页（**不**每帧 `SetSelected`，避免无法切回当前模组页；首帧跳过当前模组自动诊断，避免 `--overview` 顺带跑 explain/locale/deps）。切换模组/重载工作区不自动重跑总览；`scan_mods` 清空快照。
- `run_workspace_overview()`：**每个命令 1 个子进程**，与模组数无关：
  1. `rmtool list --json <workspace>`：`id`/`kind`/`name`（并补充工作区扫描未覆盖的 list-only 模组）；失败时行来自 `mod.ini` 扫描（`mod_row_info`）并在摘要卡标注 `list 失败（用扫描结果）`。
  2. `rmtool --relink R check --json <mods...>`（单批；上限 `kOverviewMaxMods=250`）：按 `target` 映射每行 errors/warnings 计数。
  3. `rmtool --relink R audit --json <mods...>`（单批）：按 `dir`/`id` 映射风险等级、errors/warnings、hits 总数。
  4. `rmtool deps --json <workspace>`：一次取全工作区 `mods/edges/conflicts/soft_conflicts/advisories/issues`；按 `from`/`to`/`mod`/`peer` 归属到所有相关行（边/冲突/软冲突/advisory/issues 各自计数；issue 按 severity 记 error/warning）；无法归属的 issues 计入 `deps_unattributed`（摘要卡显示 `未归属 N`）。
  5. `rmtool coexist --json <workspace>`：复用 `fetch_coexist_report`，汇总 RM/Forge 数、`both_present`、旧 SDK 数、warnings 数。
- **真实部分/失败状态**（`OverviewState` 逐来源 `ok/error/code`）：
  - 每张摘要卡只反映自己的来源：`检查`/`审计`/`依赖`/`共存` 失败时显示 `失败` + 错误摘要（红色），`模组` 卡显示 `list 失败（用扫描结果）`（`id/kind/name` 来自扫描）或 `list failed`；`check`/`audit` 无模组时显示 `—`（`check_skipped`/`audit_skipped`，不算失败；`deps` 空工作区同样跳过）。
  - 顶部横幅（`partial` 时）：`总览部分完成: list: ... | check: ... | audit: ...`（错误截断显示，完整进 tooltip/日志；`truncated` 追加 `check/audit 上限 250`），并说明“成功来源仍显示计数；失败命令标失败、无结果行标未检查——没有结果不会被当作 OK”。
  - 行级：`检查`/`审计` 失败列显示 `失败`；命令成功但该行缺少结果 → 行标 `failed` 且 `partial=true`；未纳入批次（超上限）→ `— 未检查`；`deps` 失败时行 `失败`；正常结果 `OK` / `N 错误` / `N 警告` / 风险胶囊 + 命中 / `OK`/`提示`/`问题` + `e/c/a/i` 计数（tooltip 给硬/软冲突与 error/warning 明细、`edges=/conflicts=/soft_conflicts=/advisories=/issues=`）。
  - 状态/tab：全部来源成功 → `overview refreshed`（绿）；有失败/截断/缺结果 → `overview partial`（警告色）；工作区不存在（全失败）→ `overview failed`（红）；日志 `[overview] root=... mods=... checked=... list=... check=... audit=... deps=... coexist=...` + 每个失败来源 `[overview] <source> failed: ...`。诊断 tab 徽标计入总览：`partial`/check errors/deps errors/audit high 为红，warning/soft/advisory 为警告色，全部干净为 `OK`。
- **避免 UI 冻结**：无既有后台线程模式（仅 SDL 原生对话框回调），采用**有界批量**：5 个只读命令各 1 次子进程（examples 19 模组实测总览约 1s 量级；`--self-test` 含总览整体约 4.6–5.1s）；`check`/`audit` 单批最多 250 模组，超出截断并 `partial`，未检查行显示 `—`；不引入线程/进度条（在限制中注明）。
- 表格：5 列 `模组`（`id` 粗体 Selectable 点击选中左侧模组 + 名称；`load_manifest` 会重置当前模组诊断缓存，切到当前模组页时自动重跑）/ `类型`（kind pill）/ `检查` / `审计` / `依赖 边/冲突/建议/问题`；`ImGuiTableFlags_ScrollY` 表格自身滚动、表头冻结、可调列宽；行高约 32px，1360×860 下可见约 12 行，其余滚动。空工作区显示空状态。
- 截图：`overview.png`（examples 19 模组：check 2 错误/2 模组、audit H5/M11/L3/252 hits、deps 1 边 OK、coexist 19/0）；`overview-partial.png`（去掉 `--relink`：list/check/audit 失败、deps/coexist 成功、行内检查/审计 `失败`、依赖列真实计数、总览部分完成横幅）。

### 1.4 共享 UI 小部件与状态

- 新增 `stat_card`（标签 + 粗体着色值 + 小字子行，固定高度 68、超长省略 + tooltip）、`table_text_cell`/`table_pill_cell`（单元格省略 + tooltip）、`json_array_field`（安全读数组）、`comparison_path`/`same_path`（相对/绝对路径比较）、`select_mod_by_path`、`path_inside_any`；`status_color`/`status_label` 新增 `coexist scan OK/failed/unavailable`、`overview refreshed/partial/failed`、`builder fields invalid/missing`、`content builder OK/failed` 等映射（顶栏状态胶囊中文显示、raw token 保留在 tooltip/日志）。
- 自检/测试不变项：`--self-test-authoring`、`--self-test-locale`、`--self-test-install` 输出不变；既有 `--self-test` token 顺序/写法不变，仅在末尾追加 `builder_fields=ok coexist=ok overview=ok`（延续第七批追加 `sign=ok` 的做法）。

## 2. 改动文件

- 修改：`workbench/src/main.cpp`（唯一 C++ 改动；`+2189/-96`；未改 `workbench/src/*` 其他文件、未改 `CMakeLists.txt`）。
- 修改文档：`workbench/README.md`、`README.md`（Workbench 条目 + 第八批记录 + 后续计划/目录行）、`docs/ROADMAP.md`（M3/M4 条目 + 第八批 + 仍待做）、`docs/ARCHITECTURE.md`（Builder/content + 共存/总览/构建字段实现说明）、`docs/AUTHORING.md`（Builder 单条表单 + coexist 限制）、`docs/TUTORIAL.md`（15 标签/启动参数）。
- 新增：`docs/evidence/2026-12-30-workbench-pages.md`、`docs/evidence/2026-12-30-workbench-pages-*.png`（7 张）。
- 未改：`rmtool/` 全部 Python、`tests/`、CLI/JSON 契约、`--tab` 0..13 映射、`third_party/`、Relink 检出、`.github/`。未 push。

## 3. 截图（1360×860，Linux `SDL_VIDEODRIVER=offscreen` + software，中文 dark）

| 文件 | 页面 / 夹具 | 内容 |
| --- | --- | --- |
| `2026-12-30-workbench-pages-coexist.png` | 共存页；混合夹具 `.work/coexist-demo`：`runtime_mods/hello-f1`、`runtime_mods/native-demo`、`mods/nativeNX/plugins/mhgu-sdk.nro`、`forge-demo/forgebench.nro`、`recomplauncher.json` | 2 RM / 6 Forge（2 nro + mods-dir + plugins-dir + forge-dir + launcher）/ `同时存在 是` / 旧 SDK 1 / 警告 5；RM 与 Forge 表（相对路径）、`legacy mhgu-sdk` 旧 SDK 标记与建议卡、both-present 建议、首条 legacy 警告（其余滚动）；tab 徽标 `5` |
| `2026-12-30-workbench-pages-coexist-rm-only.png` | 共存页；Relink `examples`（19 RM/0 Forge） | 仅 RM 状态、Forge 空、无警告、未检测到旧 SDK；tab 徽标 `OK` |
| `2026-12-30-workbench-pages-coexist-error.png` | 共存页；`--workspace .work/ui-next/.work/does-not-exist` | 扫描失败：`错误: root not found: ...`、`rmtool coexist output` 原始合并输出（`rmtool: error:` + `ok=false` JSON）；tab 徽标 `!` 红色、顶栏 `共存扫描失败` |
| `2026-12-30-workbench-pages-overview.png` | 诊断 → 工作区总览；`--overview`，examples | 5 张摘要卡（19 模组；check `2 错误 · 0 警告`/`2 个模组有错误`；audit `H 5 · M 11 · L 3`/命中 252；deps `OK`/边 1；coexist `RM 19 · Forge 0`）；表格 12 行可见 + 滚动；选中行 dep-lib；tab 徽标 `1` 红 |
| `2026-12-30-workbench-pages-overview-partial.png` | 诊断 → 工作区总览；`--overview` 且无 `--relink`（Relink 未设置） | 真实部分状态：list/check/audit 失败、deps/coexist 成功；`List 失败（用扫描结果）`、检查/审计卡 `失败`、`总览部分完成` 横幅列出失败来源；行内检查/审计 `失败`、依赖列真实计数；顶栏 `总览部分完成` |
| `2026-12-30-workbench-pages-builder-weapon.png` | 构建 → 单条内容；`--builder-demo weapon` | item→weapon/style 类型下拉；名称/描述多语言（`zh=演示武器`/`zh=带两级强化的演示武器`）；多级字段（攻击 82,100 / 斩味类型 1,2 / 斩味等级 0,1 / 孔位 1,2 / 会心 0,10 / 防御 12,20）；输出空状态 |
| `2026-12-30-workbench-pages-builder-style.png` | 构建 → 单条内容；`--builder-demo style` | style 选择；原生 ID 禁用；基础风格 striker / 适用武器 gs,ls / 狩技槽 2 / 狩技 ID 1,2 / 风格 ID 123；空 base/kinds 语义与绑定提示；多语言字段 |

工作区临时（不提交）：`.work/ui-next/.work/shots/{coexist,coexist-rm-only,coexist-error,overview,overview-partial,builder-weapon,builder-style}.{bmp,png}` 与 `.work/ui-next/.work/coexist-demo/`（混合夹具，可用 `git -C .work/ui-next status` 确认被 `.gitignore` 忽略）。

## 4. 验证

- **构建**（在 RM-Tools 仓库根、worktree 源码）：`TMPDIR=$PWD/.work/tmp cmake -S .work/ui-next/workbench -B .work/build-ui-next -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON && cmake --build .work/build-ui-next -j 12` → 成功（系统 SDL3 3.4.22；`ninja: no work to do` 复检；无 warning/error）。
- **`--self-test`（无 `--ports`）**（`--relink <Relink>`、`--workspace <Relink>/sdk/runtime-mod/examples`、`--rmtool-root <worktree>`）→ rc0（4.6s）：
  `workbench self-test OK: mods=19 selected=hello-f1 hooks=21 events=23 exports=65 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok builder_fields=ok coexist=ok overview=ok`
- **`--self-test --ports <Monster-Ports/src>`** → rc0（5.1s）：
  `workbench self-test OK: mods=19 selected=hello-f1 hooks=21 events=23 exports=65 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok`
- **`--self-test-authoring`** → `authoring self-test OK: mods=19 ready=19 templates=14 available=14 edges=2 problems=0`；**`--self-test-locale`** → `locale self-test OK: languages=2 preview=6 write=false`；**`--self-test-install`** → `install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok`。
- **15 标签冒烟**（带 `--ports`，`--select hello-f1 --frames 3`，离屏）：`--tab 0..14` 全部 rc0；命名别名 `manifest check load-plan audit inspect files locales builder pack catalog ports run diagnostics release coexist 共存` 全部 rc0；无 `imgui-error`/Assertion；`--tab 15`/`--tab bogus`/`--builder-demo bogus` 均 rc2 并输出提示；`--help` rc0 且列出 `--tab 0..14`、`--overview`、`--builder-demo`。`--tab diagnostics --select hello-f1` 仍打开当前模组诊断（Explain/Locale/Deps 自动运行，截图 `diag-mod.png` 工作区临时）；`--overview --select hello-f1` 只运行总览（日志无 explain/locale/deps 行）。
- **真实 CLI 生成/错误路径**（由自检覆盖并额外手工核对）：`content new` item+locale/两级 weapon/`--type style` 生成后 `rmod_check 0/0`；`--attack 82,abc` → `rmtool: error: --attack (level 2) must be an integer: 'abc'`、不建目录；`name_locale="zh"` → 客户端 `LANG=TEXT` 错误、不建目录。
- **共存 CLI/UI**：混合夹具 `rmtool coexist --json` → `rm 2/forge 6/both true/warnings 5`，legacy 1；错误根目录 exit 2、`rmtool: error: root not found...` + JSON（UI 去重显示）；`--tab coexist` 在 examples 下 19 RM/0 Forge/0 warnings、`OK` 徽标。
- **总览**：examples 19 模组（check 2 错误/2 模组、audit H5/M11/L3/252 hits、deps 1 边、coexist 19/0）；无 Relink 部分状态（`overview partial`）；自检夹具逐行归属/总数/失败行断言通过。
- **RM-Tools 全量测试**：`TMPDIR=.work/tmp python3 -B -m unittest discover -s tests` → `Ran 550 tests in 37.325s` / `OK (skipped=18)`（未设 `MHGUXX_RELINK`；**未改 Python/CLI，无新增/删除测试**；与基 `main` 550 tests 一致）。
- `git diff --check` 干净；未写 `/tmp`（`TMPDIR=.work/tmp`，自检夹具 `.work/workbench-selftest/` 用后清理；截图与临时夹具在 worktree `.work/` 内且被忽略）。

## 5. 限制与剩余

- 共存页：固定扫描当前工作区根目录（页面内不能多根/自定义路径）；启发式存在性检测，不验证 Forge `.nro`/版本/加载顺序/运行期 hook 冲突（`both_present` 仅提示）；`forge.count` 含 launcher 元数据、`both_present` 不计 launcher；旧 `mhgu-sdk` 仅 basename 精确匹配；右侧警告区在 1360×860 下仅首条 legacy 警告完整可见、其余滚动（建议已在 legacy/both 卡中完整给出）；表格路径显示相对扫描根（tooltip 绝对路径）。不写/不加载/不执行/不验证 Forge。
- 总览：**同步**执行（无后台线程/进度条；examples 约 1s 量级，大工作区 `check`/`audit` 随模组数增长），`check`/`audit` 单批上限 250 模组（超出截断 `partial`、未检查行 `—`）；不自动定时刷新（重载/切换工作区清空，需再点刷新或 `--overview`）；表格只显示计数/风险/命中摘要与 tooltip，逐条 error/warning 详情仍看各模组页/日志/CLI；`deps` issues 按 `from/to/mod/peer` 归属，无法归属的计入 `未归属`；点击行只选中左侧模组、不自动切换子页；无 Relink 时 list/check/audit 失败为真实部分状态（不是 bug）。未做多选/筛选/导出 CSV。
- Builder：单条表单覆盖 `content new` 的 item/armor/weapon/style 参数，但不暴露 `--mod-name`/`--author`/`--mod-description`/`--shop/--no-shop` 等其余参数（用 CLI 或 JSON 批量页）；多语言文本为单行 `LANG=TEXT`（`;` 分隔、文本不能含 `;`）；`--base`/`--kinds` 非法值由 CLI 报错（输入框可自由输入 CLI 值/数值）；多级列表长度不一致由 CLI 报错；仍无控制器/任务/地图/怪物/护石/预设构建器或 `custom=true` 风格；`--builder-demo` 仅预填 UI。
- 未做可选第 4 项：源码编辑器撤销/重做（`Ctrl+Z`/`Ctrl+Y`）与语法高亮（保持基础文本编辑；避免在无历史栈的 `InputTextMultiline` 上引入高风险状态）。
- 验证范围：仅 Linux x86_64 + 系统 SDL3 3.4.22 + `SDL_VIDEODRIVER=offscreen` 离屏截图/冒烟与 `--self-test`；未在真实 Windows/macOS 桌面交互目视验证（Windows CI 既有构建路径未在本批重跑；新增 C++ 仅用标准 C++17/ImGui/SDL API 与既有 `rmwb` 桥，风险较低但仍需 CI 复验）；未做真实旧 `mhgu-sdk.nro` 样本/Windows `.nro` 验证（CLI 侧既有测试覆盖）；未做真实游戏/Relink 交互验证。
- 后续：见 `docs/ROADMAP.md` 第八批条目与「仍待做」（总览异步化/进度条、更大工作区性能、源码撤销重做/高亮、更多内容构建器、coexist Windows/真实样本验证、Workbench 真实 Windows/macOS 交互验证）。

## 6. 复现截图命令（工作区临时输出，不提交）

```bash
cd /home/elite/Projects/MHGUXX-RM-Tools
export TMPDIR=$PWD/.work/tmp
RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink
OUT=$PWD/.work/ui-next/.work/shots
BIN=.work/build-ui-next/rmworkbench
ROOT=$PWD/.work/ui-next
WS=$RELINK/sdk/runtime-mod/examples
export SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software

# 共存（混合夹具 .work/ui-next/.work/coexist-demo；错误态用不存在目录）
$BIN --relink "$RELINK" --workspace "$ROOT/.work/coexist-demo" --rmtool-root "$ROOT" --tab coexist --frames 7 --screenshot "$OUT/coexist.bmp"
$BIN --relink "$RELINK" --workspace "$ROOT/.work/does-not-exist" --rmtool-root "$ROOT" --tab coexist --frames 6 --screenshot "$OUT/coexist-error.bmp"
$BIN --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --tab coexist --frames 7 --screenshot "$OUT/coexist-rm-only.bmp"

# 总览（正常 + 无 Relink 的真实部分状态）
$BIN --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --overview --frames 7 --screenshot "$OUT/overview.bmp"
env -u MHGUXX_RELINK $BIN --workspace "$WS" --rmtool-root "$ROOT" --overview --frames 7 --screenshot "$OUT/overview-partial.bmp"

# Builder（演示预填）
$BIN --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --builder-demo weapon --select hello-f1 --frames 5 --screenshot "$OUT/builder-weapon.bmp"
$BIN --relink "$RELINK" --workspace "$WS" --rmtool-root "$ROOT" --builder-demo style --select hello-f1 --frames 5 --screenshot "$OUT/builder-style.bmp"

# BMP -> PNG（PIL；随后复制到 docs/evidence/2026-12-30-workbench-pages-*.png）
```

混合夹具 `.work/ui-next/.work/coexist-demo/`（不提交）：`runtime_mods/hello-f1/mod.ini`（lua）、`runtime_mods/native-demo/mod.ini`（native）、`mods/nativeNX/plugins/mhgu-sdk.nro`、`forge-demo/forgebench.nro`、`recomplauncher.json`；`rmtool coexist --json` 输出 `rm 2 / forge 6 / both_present true / warnings 5`（legacy 1）。

## 合并后验证与跨平台 CI（提交 `339f585`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并到 `main`（同时含内容构建器扩展 + `ci init --sign` warning 修复）后重建 `.work/build-final` 并复核：`--self-test`（Relink examples workspace，mods=19/hello-f1）→ `... builder_fields=ok coexist=ok overview=ok`；`--self-test --ports` 通过；`--self-test-authoring` `mods=19 ready=19 ... problems=0`；`--self-test-locale` `languages=2 preview=6 write=false`；`--self-test-install` 通过；`--tab 0..14`/`coexist`/`diagnostics` 离屏冒烟正常（`--overview` 为独立参数而非 tab 名）。
- `RM tools tests` run **`52729870412`**：**6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**588 tests**）。
- `RM Workbench build` run **`52729870470`**：**ubuntu-latest + windows-latest 均 success**（新 C++ 代码在 MSVC/FetchContent SDL3 3.4.18 上构建通过 + 自检通过）。
- 本地合并后全量 `python3 -m unittest discover -s tests`：**588 tests OK（25 skipped）**；未在真实 Windows/macOS 桌面交互目视验证（仅 CI 构建/自检），未做真实 `.nro`/旧 `mhgu-sdk.nro` 样本验证；临时仓库已删。
