# RM-Tools 依赖分级 / provides 别名 / advisory 工具对齐（2026-12-30 第六批）

> 范围：`MHGUXX-RM-Tools`（基线 `b134805`，第五批之后）。对应上游：`MHGUXX-Relink` `393755fb`（`55635296` 加载器依赖分级/provides/环/启动诊断；`393755fb` `rmod_check.py`/`rmod_list.py` 静态校验同步；参考 `docs/evidence/2026-12-30-loader-deps-diagnostics.md`）。本批只改 RM-Tools 工具（`deps`/`load-plan`/`explain`/`presets`/示例/文档/测试），**不新增或修改 RM API**，也不引入/参考 `super-wzk/mhgu-mods` SDK；目标是把 Relink 已落地的依赖/冲突/建议契约反映到配套开发工具，让作者在发布前离线发现硬冲突与 advisory，减少运行期“逆天冲突”。

## 1. 问题（改前实测，临时 fixture：`lib-a` provides `shared-lib`；`user` 依赖 `shared-lib` + `recommends nice-lib` + `suggests hint-lib` + `soft_conflicts rival`）

旧工具（`b134805`）的 `deps`/`load-plan` 只认识 `[dependencies]`/`[optional_dependencies]`/`[conflicts]`/`[load_order]`：

- `rmtool deps user`：`unknown section [recommends]` / `[suggests]` / `[soft_conflicts]` → 3 个 `bad-manifest` error；`required dependency 'shared-lib' is not in a sibling mod folder`（明明由 `lib-a` 的 `provides` 提供）→ 4 errors，exit 1；`release --report-only` 继承 deps false error → 合法新模组被判 FAIL。
- `rmtool load-plan runtime_mods`：`[invalid] user`、`user -> shared-lib: invalid-source`、`unknown section`/`unexpected [x] key` ×4；合法新模组被标 invalid。
- `rmtool explain`：无 provides/别名/advisory/带边环主题；`unknown section [recommends]` 落到通用 `bad-manifest`。
- `rmtool catalog` 真实计数已变为 21 hooks / 23 events / **60** exports / **184** WASM imports / **183** `rm.*` / **21** manifest（含 `provides`）/ 15 content fields，而 README/ROADMAP 仍写 59/181/182/20。

## 2. 实现

### 2.1 `rmtool/deps.py`（六段 + provides + advisory + loader 等待模型）

- **Manifest**：`KNOWN_SECTIONS`/`DEP_SECTIONS` 扩为六段（`dependencies`/`optional_dependencies`/`conflicts`/`recommends`/`suggests`/`soft_conflicts`）+ `load_order`；`[mod] provides` 按 loader 规则校验（逗号/空格/制表符分隔；`[A-Za-z0-9._-]{1,48}`；≤16；唯一；不能等于自身 id；错误码 `bad-provides`，消息与 `rmod_check` 对齐：`[mod] provides is empty` / `too many [mod] provides aliases (N; max 16)` / `[mod] provides has bad alias 'x' ...` / `duplicate alias` / `alias 'x' duplicates mod id`）。同一目标跨六段重复 → `duplicate-dependency`（保留首处声明；先于 range 校验占用目标名，与上游一致）。
- **别名解析**：`_resolve_targets()` —— 精确 mod id 优先（即使精确目标无效，别名 provider 也被忽略）；无精确 id 时取全部声明该别名的 canonical 模组（`all_providers`）；`valid_providers` 只含结构合法（可加载）provider；仅当存在 provider 时才标记 `alias`/`providers`（无精确 id 且无 provider 时保持旧 missing 消息/旧边形状，向后兼容）。
- **多 provider**：required/optional 任一可加载且匹配 range 的 provider 即满足；conflicts 任一匹配即失败；recommends/suggests 任一匹配即满足；soft_conflicts 任一匹配即警告；`after`/`before` 等待全部解析目标。
- **自引用**：精确自引用硬档 error（`self-dependency`；`[conflicts]` 为 `self-conflict`），advisory 档 warning（`(advisory only)`）；别名自引用（`dep_id in mod.provides` 且无精确兄弟 id）同语义并带 `(alias)`；精确兄弟 id 存在时不算自引用（精确优先）。
- **Advisory**：`recommends`/`suggests` 进 `advisories`；`soft_conflicts` 进 `soft_conflicts`（`conflict: true` 仅 warning）；永不产生 error、不影响 `ok`/`order`。issue codes：`recommends-missing|mismatch|invalid`、`suggests-missing|mismatch|invalid`、`soft-conflict`、`peer-invalid`（advisory 目标无效）——对上游“把无效/缺失目标都视为缺失 advisory”的细分增强。
- **顺序与环（loader 等待模型）**：`and_wait`（after/before 全部目标）+ `or_groups`（required/optional 每组任一匹配 provider）；贪心发现顺序就绪（旧纯依赖图与旧 Kahn 顺序一致）；不匹配的 required/optional 仍保留旧排序（依赖方排在目标之后）；pending 按发现顺序追加到 `order`；`cycles` 为基本环；每个环 error 带参与者路径+边：`mod.ini: dependency cycle: a -> b -> a (a requires b; b requires a)`、`load-order cycle: x -> y -> x (y before x; x before y)`、别名环 `(a requires alias 'b-alias' -> b; b requires alias 'a-alias' -> a)`、before/after/optional/alias 同理；多 provider 且另一 provider 可先就绪时不产生假环（实测 `p1` 解锁 `app` 后 `p2` 加载）。
- **JSON（向后兼容）**：顶层新增（顺序）`mods[].provides`、`aliases`、`soft_conflicts`、`advisories`；`edges`/`conflicts` 旧形状不变，仅别名解析条目加 `alias: true`、`providers: [{id, version}]`；`order`/`cycles`/`issues`/`errors`/`warnings` 不变；`format_text` 仅在有新内容时追加 `provides=`、`aliases:`、`soft_conflicts:`、`advisories:` 段落（旧输出不变）。

### 2.2 `rmtool/load_plan.py`（同套契约 + 等待模型/失败传播/环）

- `_read_mod` 改用 `deps._parse_ini` 统一解析：六段 + `provides` 校验（错误文案与 `deps`/`rmod_check` 对齐）、未知 section/`[load_order]` key、`bad [section] mod id`、`bad version range`、跨六段 `duplicate dependency entry`、`[load_order]` 重复 `after/before` 行保留（逐行解析）、32 依赖/16 每方向上限（`RM_MAX_DEPS`/`RM_MAX_ORDER`）。
- 别名解析：**仅启用/可加载 provider 满足依赖**；未启用（`# off:`）或 invalid provider 不满足但出现在 `providers` 诊断中；精确 id 优先；无 provider 时保持旧 `missing`/`absent` 边形状。
- 失败传播：required 在“所有匹配 provider 都失败”时才失败（多 provider OR 语义）；exact/单 provider 保持旧 `required dependency X failed` 文案；可选依赖的“存在但版本不匹配”仍失败（与上游运行时一致），“缺席/仅 provider 失败”不阻塞（保留旧行为）；conflicts/self 仍失败。
- 顺序：`after`/`before` 等全部解析目标；required/optional 等任一匹配且未失败的 provider；pending 标 `blocked`、`order` 只含已就绪者；环输出 `dependency/load-order cycle among: <全部 pending 参与者> (<边列表>)`（含被环阻塞的依赖者，如 `alias-a, alias-b, tail (alias-a after alias 'cyc-a' -> alias-b; ...; tail after alias-a)`）。
- Advisory 边：`edges` 新增 kind `recommends`/`suggests`/`soft_conflicts`（状态 `ok`/`missing`/`version-mismatch`/`disabled`/`invalid`/`blocked`/`self`/`soft-conflict` 等），但 findings 只进新顶层 `advisories: [str]`；`problems`/`ok`/退出码不受影响。`load-plan` 人类输出新增 `Advisories:` 段；DOT 仍输出全部边（advisory 亦显示）。
- JSON：新增 `aliases`/`advisories`；别名边附 `alias: true`/`providers: ["id version"]`（非别名边保持旧键/旧形状）；`mods[]` 加 `provides`。

### 2.3 `rmtool/explain.py`（22 主题）

- 新增：`bad-provides`（空/超 16/坏别名/重复/与 id 相同）、`deps-alias`（别名缺失/无效 provider/多 provider/冲突别名/load_order 别名/别名自引用）、`deps-advisory`（`recommends`/`suggests`/`soft_conflicts` 提示与 `recommends-*`/`suggests-*`/`soft-conflict` codes）。
- 更新：`bad-section`（六段 + provides；`unknown section [recommends]` 正确映射）、`deps`（带参与者+边的 dependency/load-order cycle、`dependency/load-order cycle among:`、`duplicate dependency entry`、`required dependency alias`、自引用排除别名）；`_FIX_EN` 同步新主题/英文修复建议。未知/旧消息（`missing Lua entry`、`mod.ini: line N` 等）映射回归保持。

### 2.4 `rmtool/presets.py`（28 预设）

- 新增 `manifest-tiers-provides`（category `workflow`；`{{mod_id}}`；可复制 `mod.ini` 骨架：`provides`、六段、`after = base-lib`；notes 说明别名解析/多 provider/跨段唯一/环/advisory 不失败/校验命令与限制）。
- 更新 `workflow-deps`（六段/provides/别名/advisory/`load-plan`/新 JSON 字段/新 codes/退出码；notes 修正为无占位符）与 `workflow-explain`（新主题列表）。

### 2.5 示例 / 文档

- 新增 `examples/tiers-demo/`：`lib-a`（`provides = shared-lib`）、`lib-b`（`provides = shared-extra`）、`nice`（`provides = nice-lib`）、`rival`、`user`（`[dependencies] shared-lib`、`[recommends] nice-lib`、`[suggests] hint-lib`、`[soft_conflicts] rival`、`[load_order] after = shared-extra`）+ `README.md`；旧示例结构未改。`examples/README.md` 增行/说明。
- 文档：`README.md`（命令说明/示例/文件树/测试计数/catalog 真实计数 21/23/60/184/183/21/15/第六批记录/英文摘要）、`docs/ROADMAP.md`（计数、deps/explain/presets 说明、第六批、仍待做）、`docs/AUTHORING.md`（依赖与检查整节重写：六段表、别名、重复目标、advisory、环、JSON 键、issue codes、`load-plan`、示例、解释器）、`docs/TUTORIAL.md`（4.1 语法、4.2/4.3 JSON 与环、4.4 分级依赖/provides 示例实测、22 主题）、`docs/ARCHITECTURE.md`（模块/契约/测试计数）、`workbench/README.md`（Deps/Load plan 新字段与展示限制）。

## 3. 真实对照（`examples/tiers-demo/`，真实 `MHGUXX-Relink` 检出）

`rmod_check.py user`（cwd `examples/tiers-demo`）：

```text
user: 0 error(s), 2 warning(s)
  warning: mod.ini: [suggests] 'hint-lib' * is not in a sibling mod folder or provided as an alias (hint; advisory only)
  warning: mod.ini: [soft_conflicts] conflicts with sibling 'rival' version 2.0.0 (range >=1.0.0); advisory only, runtime warns and continues
rmod_check: 0 error(s), 2 warning(s)      # RC=0
```

`rmod_list.py --check .`（cwd `examples/tiers-demo`）：

```text
Runtime Mods: 5 installed, 5 in load order (.)
  [ready   ] lib-a 1.0.0 (lua)          provides: shared-lib
  [ready   ] lib-b 1.0.0 (lua)          provides: shared-extra
  [ready   ] nice 1.5.0 (lua)           provides: nice-lib
  [ready   ] rival 2.0.0 (lua)
  [ready   ] user 1.0.0 (lua)
             requires shared-lib (alias) >=1.0.0: ok (lib-a 1.0.0)
             recommends nice-lib (alias) >=1.0.0: ok (nice 1.5.0)
             suggests hint-lib *: missing
             soft-conflicts rival >=1.0.0: soft-conflict (2.0.0)
             load_order after: shared-extra
Load order: lib-a -> lib-b -> nice -> rival -> user
Problems: none
Warnings:
  - user: suggests 'hint-lib' * is not installed (hint; advisory only; load continues)
  - user: soft conflict with rival 2.0.0 (range >=1.0.0; advisory only; load continues)
# RC=0
```

本工具（无 false error；advisory 只 warning；顺序与上游一致）：

```text
$ python3 -B -m rmtool deps examples/tiers-demo
mods: 5
  lib-a 1.0.0 (lua)  provides=shared-lib ...
  lib-b 1.0.0 (lua)  provides=shared-extra ...
  nice 1.5.0 (lua)  provides=nice-lib ...
  rival 2.0.0 (lua) ...
  user 1.0.0 (lua) ...
aliases: 3
  nice-lib -> nice
  shared-extra -> lib-b
  shared-lib -> lib-a
dependencies: 1 (1 OK, 0 MISSING, 0 UNSAT)
  [OK     ] user -> shared-lib >=1.0.0 (alias, installed 1.0.0, providers: lib-a 1.0.0)
conflicts: none
soft_conflicts: 1 (1 active)
  [SOFT-CONFLICT] user -> rival >=1.0.0 (installed 2.0.0)
advisories: 2 (1 advisory)
  [OK  ] recommends user -> nice-lib >=1.0.0 (alias, installed 1.5.0, providers: nice 1.5.0)
  [WARN] suggests user -> hint-lib * (not installed, suggests-missing)
load_order: 1
  user: after shared-extra
order: lib-a -> lib-b -> nice -> rival -> user
cycles: none
issues: 0 error(s), 2 warning(s)      # 2 warnings: soft-conflict + suggests-missing
result: ok (0 errors, 2 warnings)     # RC=0
```

```text
$ python3 -B -m rmtool load-plan examples/tiers-demo
[ready] lib-a 1.0.0 / lib-b 1.0.0 / nice 1.5.0 / rival 2.0.0 / user 1.0.0
user -> shared-lib (required >=1.0.0): ok
user -> nice-lib (recommends >=1.0.0): ok
user -> hint-lib (suggests *): missing
user -> rival (soft_conflicts >=1.0.0): soft-conflict
user -> shared-extra (after): ok
Load order: lib-a -> lib-b -> nice -> rival -> user
Advisories:
  ~ user: suggests hint-lib *: missing
  ~ user: soft_conflicts rival >=1.0.0: soft-conflict (found 2.0.0)
# RC=0; problems=[]
```

`rmtool release examples/tiers-demo/user --report-only --relink "$RELINK" --json`：`ok=true`、`errors=[]`、`checks.deps.ok=true`、`checks.check.ok=true`；warnings 只有 `check:`/`deps:`/`audit:` 的 suggests 缺失与 soft_conflicts advisory（无 `unknown section`、无 `shared-lib` 假缺失）；RC=0。`rmtool check --json`/`list --check` 仍委托上游，原生支持六段/provides/advisory（`check` 0 error/2 warning；`list --check` exit 0）。

临时 fixture 对照（`tests/test_load_plan.py::RealRelinkTierTests`，`MHGUXX_RELINK` 时自动运行）：`lib-a` provides `shared-lib`、`lib-b` provides `shared-extra`、`nice` provides `nice-lib`、`rival`、`user`（required `shared-lib`、recommends `nice-lib`、suggests `hint-lib`、soft_conflicts `rival`、`after = shared-extra`）；断言 `rmod_check user` 0 error/2 warning、`rmod_list --check .` 退出 0 且 `Load order: lib-a -> lib-b -> nice -> rival -> user`、`deps`/`load-plan` `ok=true`/同顺序/无 false error、`release --report-only` `ok=true` 且 advisory 只进 warnings。

> 说明：真实对照时 Relink 检出在 `1.0-preview-64-g14c42212`（`upstream-sync6` 之后）；catalog 动态计数仍为 21/23/60/184/183/21/15，上述对照通过。

## 4. 测试

| 文件 | 数量 | 变化 |
| --- | --- | --- |
| `tests/test_deps.py` | 47 | +16（tiers/provides/别名/多 provider/精确优先/无效 provider/冲突别名/advisory/自引用/跨段重复/provides 校验/别名环/假环/`examples/tiers-demo`/format_text） |
| `tests/test_load_plan.py` | 17 | +8（tiers/advisory/硬失败/provides 校验/别名环/多 provider OR/精确优先+禁用 provider/`examples/tiers-demo`；其中 2 个可选真实 Relink 对照） |
| `tests/test_rmtool.py` | 62 | +1（`test_deps_cli_tiers_provides_and_advisories`；`test_explain_topics` 补 11 条新映射） |
| `tests/test_presets.py` | 75 | +1（`test_manifest_tiers_provides_preset`；`workflow-deps`/`workflow-explain` 断言扩展；`KNOWN_RMTOOL_COMMANDS` 加 `load-plan`） |
| `tests/test_fixes.py` | 27 | +1（`test_tier_provides_and_alias_topics`：新主题/映射；不误落 `bad-manifest`） |
| 全量 | **545** | 默认 **545 OK（17 skipped）**；设 `MHGUXX_RELINK` **545 OK（0 skipped）**（此前 518） |

验证命令（本机，`TMPDIR=$PWD/.work/tmp`）：

- `python3 -B -m unittest tests.test_deps tests.test_load_plan tests.test_rmtool tests.test_presets tests.test_fixes` → 全 OK。
- `make test`（`python3 -m unittest discover -s tests -v`）→ `Ran 545 tests ... OK (skipped=17)`。
- `MHGUXX_RELINK=<real Relink> python3 -B -m unittest discover -s tests` → `Ran 545 tests ... OK`（0 skipped；含 2 个真实对照）。
- `python3 -B -m rmtool catalog --relink <real Relink> --json` → hooks 21 / events 23 / exports 60 / wasm_imports 184 / lua_api 183 / manifest 21 / content_fields 15（已回写 README/ROADMAP）。
- `git diff --check` → 干净；文档/示例新增链接自检通过。
- Workbench：`.work/build-wb4` 重建（`cmake -S workbench -B .work/build-wb4 -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON`，无 C++ 改动）→ `CMake`/build rc0；`./.work/build-wb4/rmworkbench --self-test --relink <real> --workspace <real>/sdk/runtime-mod/examples --rmtool-root $PWD` → `workbench self-test OK: mods=19 selected=hello-f1 hooks=21 events=23 exports=60 wasm_imports=184 lua_api=183 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok`；`--self-test-authoring ...` → `authoring self-test OK: mods=19 ready=19 templates=14 available=14 edges=2 problems=0`。

## 5. 限制与后续

- `deps`/`load-plan` 仍是**静态预检**：不加载模组、不执行 SDK、不验证运行期 hook/UI/输入/内容 ID 冲突；运行期以 `log.txt` + F1 冲突页 + 上游 `rmod_check`/`rmod_list --check` 为准。advisory 只提示，不是运行期保证。
- `deps` 与上游 `rmod_check` 的严重度差异保留（本工具把缺失/不匹配的可选依赖记为 warning；`rmod_check` 对缺失 required sibling 只 warning 而运行时拒绝加载）；`rmod_check` 仍是可加载性权威。advisory 目标“已安装但 invalid”在本工具细分为 `recommends-invalid`/`suggests-invalid`/`peer-invalid`（上游视为缺失 advisory）。
- 环：`deps` 输出基本环（`cycles`）+ 带参与者+边的 error；被环阻塞但不在任何基本环中的依赖者只在 `order` 末尾/无单独 issue；`load-plan` 按上游把全部 pending 参与者+边列入单条 `dependency/load-order cycle among:`。
- `load-plan` 的循环判定基于等待图（pending 集合），不逐环枚举；`--dot` 仍输出全部边（含 advisory 与 pending 节点）。
- Workbench 未改 C++：面板沿用既有 `edges`/`conflicts`/`issues`/`cycles`/`order` 展示，`aliases`/`advisories`/`soft_conflicts`/`provides` 与环边明细仅 CLI/`--json` 完整可见（重建 + 两个 `--self-test` 已通过，无回归）；后续可在 Deps/Load-plan 面板增加分区。
- `explain` 是正则+关键词映射，不替代上游错误文本；新错误若改写措辞可能需补 pattern。
- 本批未改 `rmtool/cli.py`（`coexist` 旧 SDK 帮助句已在第五批；`deps`/`load-plan` 参数未变）；未改 Relink 仓库；`#75` 文档后续（`RUNTIME-MODS-NATIVE-ABI-POLICY.md` 的 `rm_native_net_ldn_status_v1` 小节）仍待做。
- 真实游戏/Android 运行期未验证；`examples/tiers-demo` 的 `main.lua` 为占位，运行时行为不在本批范围。

## 跨平台 CI（提交 `c8a8506`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- `RM tools tests` run **`52690860414`**：**6/6 jobs success**（ubuntu/windows × Python 3.10/3.12/3.13；**545 tests**；Windows 跳过真实 Relink 可选测试）。
- `RM Workbench build` run **`52690860466`**：**ubuntu + windows 均 success**（构建 + `--self-test`：hooks=21/events=23/exports=60/wasm_imports=184/lua_api=183/manifest=21/content_fields=15，`deps=ok release=ok ci=ok sign=ok`）。
- 临时仓库已删除；本地 `make test`/真实 Relink 对照/文档链接检查通过；`.work/` 清理。
