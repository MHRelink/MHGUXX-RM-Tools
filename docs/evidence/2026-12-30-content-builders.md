# 2026-12-30 内容构建器扩展（`custom=true` 风格、元数据/原生行任务/地图/怪物/配方）验证记录

分支：`feat/content-builders`（基线 `main` = `41d2c32`，worktree `.work/content-next`；未修改 Relink、主 worktree 或 `.work/ui-next`；未 push）。  
日期：2026-12-30（Asia/Shanghai）。临时目录仅使用仓库 `.work/tmp`。

## 结论摘要

| 能力 | 状态 | 验证 | 限制 / 前置条件 |
| --- | --- | --- | --- |
| `item` / `armor` / `weapon` | 保持 | 原有 550 tests + 真实 `rmod_check` | 行为未变；`weapon` 构建器本来就生成 `native=true` 武器行 |
| 静态 `style`（非 `custom`） | 保持 | 原有 `test_content_style.py` / `test_batch_style.py` 全绿 | 行为未变；仍不产生原生批次，需同模组非 native 武器绑定 |
| **`custom=true` 原生风格** | **支持**（单条 `--type style --custom`；批量 `{"type":"style","custom":true,...}`） | 真实 `rmod_check` 0/0；真实 `lib/mhgu.lua` + Lua 5.5.1 & LuaJIT 2.1 mock host：`finalize()`、`styles`/`controllers` 原生批次 JSON、`style_id` claim、`content_meta`（`custom:true`）；新增 `tests/test_content_custom.py` 20 tests（17 便携 + 3 可选真实） | `style_id`/`art_slots`/`controller` 显式必填；`kinds` 恰好一个（7–11/13–21）；`base` 与 `custom=true` 互斥；`gauge`/`commands`/Lua 回调不生成；`moves`/`hunter_arts`/`motion_banks`/`sync` 及 `sweep`/`projectile` 按 `mhgu.lua` + 后端 `Binding::valid`/`custom::validate` 校验；LMT/HTS/HDP 资源由作者自备；**真实游戏内逐屏/逐招未验收** |
| 控制器 `controller` | 随 `custom=true` 支持 | 真实 Lua 批处理验证：`registered` 同时提交匹配的 `controllers` 行（`{id,weapon,art_slots,input}`）；`stock`/`swap_x_a` 不产生 `controllers` 行 | 后端拒绝未绑定控制器（`unbound controller`）；不存在独立 controller 构建器 |
| `quest` 元数据 | **支持** | 真实 `rmod_check` 0/0；真实 Lua：`finalize()`、`content_id` claim/alloc、`rm.content_meta`（`rank`/`slot`/`category` 等）；批量 4 类型混合 | **仅元数据**：不注册可玩任务；`content_meta.name` 只存 `text()` 解析后的单字符串 |
| `map` 元数据 | **支持** | 同上 | 仅元数据；不注册地图 |
| `monster` 元数据 | **支持** | 同上；`base_id`/`grade` 等导出；无 `name` 时 `content_meta.name` 回落内容键 | 仅元数据；**原生 `monsters` 行不支持**（见下） |
| `recipe` 元数据 | **支持** | `kind` 必填（`shop`/`forge`/`upgrade`/`derive`）；`target`/`item`/`price`/`materials` 与 `mhgu.lua` `validate_extras`/`check_materials` 对齐；真实 Lua 验证 `recipe_kind`/`target`/`materials` 导出与同模组引用校验 | 仅元数据；同命名空间引用必须指向同模组（批量）条目；无交易行为 |
| **原生 `map` 行** | **支持**（`--native` / `"native":{...}`） | 真实 `rmod_check` 0/0；真实 Lua 原生批次 `{"maps":[{id,areas,name,names?}]}`；`id` 28–99、`areas` 1–13、`names` 9 语言或省略 | 地图/区域资源由作者自备；**真实游戏加载/导航未验收**；Lua 表不能表达 JSON `null` 回退 → `names` 必须全 9 项或整体省略 |
| **原生 `quest` 行** | **支持**（`--native` / `"native":{...}`） | 真实 `rmod_check` 0/0；真实 Lua 原生批次 `{"quests":[{quest_id,category,star,group,unlock?,required_species?,required_map?}]}`；按 `quest/manifest.rs` `prepare` 校验类别/星级/组/解锁/物种/地图 | `intro` 过场与 `icons` 不生成（手写 `mhgu.quest`）；任务/地图/资源由作者自备；**真实游戏接取/进度未验收** |
| **原生 `recipe` 行** | **支持（仅批量）**（`"native":{"kind","target","materials"?,"level"?,"to"?}` + 同批原生 `weapon`） | 真实 `rmod_check` 0/0；真实 Lua：`weapon.forge_recipe`/`shop:true`/`upgrade_recipe`/`derivations` 正确附加；`mhgu.lua` `native_batch` 与 `forge_rows`/`forge-bridge` 对齐 | 同批必须含目标原生武器（`to` 也须同批武器）；`materials` 字符串项须为同批原生 item 或 1–65534 数字、qty 1–255；重复 `shop`/`forge`/同等级 `upgrade` 被拒绝；`content new --type recipe --native` 明确拒绝并提示用 batch；**真实商店/工房/强化/派生 UI 未验收** |
| `controller` 独立构建器 | **不提供** | 后端 `apply_batch`：`if !controllers.is_empty() { return Err("unbound controller") }`；`mhgu.lua` 只从 `custom=true` + `controller="registered"` 生成 `controllers` 行 | 前置条件：必须与同批/同 ID/同武器/同槽数的 `styles` 行绑定；由 `--custom --controller registered --controller-input stock|swap_x_a` 覆盖 |
| `amulet` 原生行 | **不提供**（手写） | 已核对 schema：`mhgu.native_rows({amulets={tiers,skill_pools,slot_pools}})`；`runtime/gu/src/equipment/manifest.rs`：`tier.id` 11–255、`price`/`rarity`、`skill_pool.pool` 0–7、`slot_pool.pool` 0–3 且 4 项概率和 ≤100；`tests/forge_rows.lua` 有夹具 | 阻塞点：`amulets` 是单个原子对象（`native_batch` 对 `batch.amulets` 判重），需先确定 bundle 输入形态（tiers/pools 同文件或分文件）；本轮按“2–4 个可靠类型优先”未加入；不伪造 |
| RM 内容预设 `effect_presets` / `trait_presets` | **不提供**（手写） | `mhgu.native_rows({effect_presets={[name]={template=...,params?}}, trait_presets={...}})`；`EffectPresetJson`：`template`/`preset` 二选一、`params` 必须对象、名称 1–127 字节；`tests/forge_rows.lua` 有夹具 | 阻塞点：预设只注册 `{template, preset, params}` 引用，真正效果/特性需匹配的模板提供者；现有 item/armor/weapon 构建器不生成 `effects`/`traits` 绑定；多条目还要合并进同一 `mhgu.native_rows` 对象。**`rmtool preset list/show` 是 RM-Tools 只读代码片段库，与 RM 内容预设无关**（本记录不混淆二者） |
| 原生 `monster` 行 | **不支持**（明确报错） | 后端 `registry.rs` `Variant` 校验 ~90 行，含 `resources`/`atlas|texture`/`template|resource_template`/`behavior`/`controller`/`ai`/`hooks`、`species::has_room` 等，且依赖资源表/图鉴/奖励/动作图；`tests/forge_rows.lua` 明确为“无资源回放夹具，不是可玩内容包” | 阻塞点：无法在无头环境验证注册成功与资源可用性；`--native`/`"native":{...}` 直接报错并指向 `docs/RUNTIME-MODS-MONSTERS.md`、`tests/forge_rows.lua`、`tests/lua_monster_mod.lua` |
| `gauge` / `commands` / Lua 回调 / `weapon.smithy` / 原生 `weapon_type` 独立类别 | 不支持（沿用现状） | 原有 `mhgu.style` 手写路径/预设 `content-style-weapon`、`content-recipe-forge`；`examples/forge-bridge` | 需要函数/回调或模板资源，属手写内容；`content` 构建器不生成 Lua 函数 |

## 字段/校验来源（只读核对，未修改 Relink）

- `sdk/runtime-mod/lib/mhgu.lua`：`validate_style`、`STYLE_FIELDS`、`native_batch`（`styles`/`controllers`/`maps`/`quests`/`recipes`/`items`/`weapons`）、`validate_extras`、`validate_meta_fields`、`check_materials`、`export_content_meta`、`apply_metadata`。
- `runtime/gu/src/registry.rs`：`Batch`（15 个根字段、`deny_unknown_fields`）、`Map`、`Binding`/`Controller`、`apply_batch`（`registered` 控制器匹配、`unbound controller`、`invalid or duplicate map`、`duplicate quest` 等）。
- `runtime/gu/src/weapon/style/custom.rs`：`validate`（招式/狩技/动作库/可达性/`next` 环/分支/空中/命中窗口）、`sweep.rs`（`Blade`）、`projectile.rs`（`Shot`/`LIMIT=16`）。
- `runtime/gu/src/quest/manifest.rs`：`JsonQuest`、`JsonUnlock`、`JsonRequiredSpecies`、`valid_star`、`prepare`（`quest_id >= 10_000_000`、mirror、required_map 28–99、required_species 去重/非零）。
- `runtime/gu/src/equipment/manifest.rs` / `equipment/scanner.rs`：`AmuletTierJson`/`AmuletSkillJson`/`AmuletSlotJson`/`AmuletsSectionJson`、`EffectPresetJson`、`compile_effect_ref_and_params`、`validate_effect_identifier`、`validate_extras`（amulet tier/preset 重名）。
- `runtime/gu/bindings/src/quest/mod.rs`（`FIRST_CUSTOM_QUEST_ID=10_000_000`）、`stage.rs`（自定义地图 28–99、`LANGUAGE_SLOTS=9`）、`amulet.rs`（`NATIVE_AMULET_TIER_COUNT=11`、`AMULET_SKILL_POOLS=8`、`AMULET_SLOT_POOLS=4`）、`save/styles.rs`（`LAST_ART=190`）。
- 示例/夹具：`sdk/runtime-mod/examples/forge-bridge/main.lua`、`tests/forge_rows.lua`、`sdk/runtime-mod/examples/forge-content-c/content.json`、`docs/RUNTIME-MODS-API.md` §5.1 / §5.3.3 / §5.3.8。

## 实际验证命令与结果

环境：`MHGUXX_RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`；`TMPDIR`/`RMTOOL_TEST_TMP=/home/elite/Projects/MHGUXX-RM-Tools/.work/tmp`。`lua` = Lua 5.5.1；`luajit` = LuaJIT 2.1.1795877850（两个解释器都跑真实 `lib/mhgu.lua` mock host）。

### 1. 真实 `rmod_check`（上游 `sdk/runtime-mod/rmod_check.py`）

`tests/test_content_custom.py::RealCustomCheckTest` 与 `tests/test_content_metadata.py::RealMetadataCheckTest` 均调用 `RelinkRepo.run_tool("check", ...)` 并断言输出含 `0 error(s), 0 warning(s)`，覆盖：最小/完整 custom style（含 moves/arts/motion_banks/sync/registered controller）、quest/map/monster/recipe 元数据、原生 map/quest、recipe kit 批量。实际输出范例：

```text
.../real-custom-min: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
.../real-custom-full: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
```

同理，批量 recipe kit 真实 `rmod_check` 为 `0 error(s), 0 warning(s)`（`test_real_rmod_check_accepts_recipe_kit_batch`）。

### 2. 真实 `lib/mhgu.lua` + mock host（Lua 5.5.1 与 LuaJIT）

新增可选测试在 mock host 中执行 `main.lua`（`rm.asset_read` 读取生成模组自带的真实 `lib/*.lua`），断言 `finalize()` 成功、无 error 日志、`register_content` 批次/`content_meta`/claim 内容。实际输出（摘录）：

- custom style `stock` 最小（`test_real_lua_minimal_stock_style_batch`）：
  - `REGISTERED={"styles":[{"art_slots":1,"arts":[1,190],"controller":"stock","details":"Stock controller","id":60021,"name":"Lua Custom","weapon":7}]}`
  - `META style_id 60021 {"id":"lua-custom-stock:style","name":"Lua Custom","style_id":60021,"base":null,"art_slots":1,"arts":[1,190],"kinds":[14],"custom":true}`
  - `CLAIMS=style_id:60021`
- custom style `registered` 完整（`test_real_lua_registered_full_program_batch`）：
  - `controllers=[{"id":60022,"weapon":0,"art_slots":3,"input":"stock"}]`
  - `styles[0]` 含 `moves`（9 招，含 `x+a`、branch、`next`、air/`from_air`、sweep 的 `direct`/`wide`/`offset` 与 4 条 hit、projectile、`art_cancel`、`hitstop`/`stun`/`rate`/`stamina`/`steer`/`upright`）、`hunter_arts`（3 个，含 `sp={template=1,cost=30}`）、`motion_banks=["player\\mot\\demo_extra"]`、`sync=1`；`custom:true`。
- 元数据三类型批量（`test_real_lua_metadata_only_batch`）：
  - `REGISTERED=NONE`；`CLAIMS=quest:28673,monster:28674`；`ALLOCS=recipe:28672`
  - `META quest 28673 {"id":"kit:quest/1","name":"Ridge Trial","kind":"quest","content_id":28673,"rank":3,"slot":"main","category":"hub"}`
  - `META monster 28674 {"id":"kit:monster/1","name":"kit:monster/1","kind":"monster","content_id":28674,"base_id":2873,"grade":4}`
  - `META recipe 28672 {"id":"kit:recipe/1","name":"Seal Recipe","kind":"recipe","content_id":28672,"recipe_kind":"forge","item":5301,"target":"other:item/x","price":99,"materials":[{"item":5301,"qty":2},{"item":"other:item/y","qty":1}],"kind":"forge"}`
- 原生 map + quest（`test_real_lua_native_map_and_quest`）：
  - `REGISTERED={"maps":[{"id":71,"areas":2,"name":"Ridge","names":["a","b","c","d","e","f","g","h","i"]}],"quests":[{"quest_id":11000021,"category":"hub","star":3,"group":[0,0,0],"unlock":{"kind":"always"},"required_species":2873,"required_map":71}]}`
  - `CLAIMS=map:28674,quest:28675`
- 原生 recipe kit（`test_real_lua_native_recipe_kit`）：
  - `weapons[0].equipments[0]`：`id=31001,name="Workshop Edge",price=200,rarity=2,shop=true,forge_recipe={"materials":[[5301,2],[100,1]]}`；
  - `levels[0]={"attack":82,"sharpness_type":1,"upgrade_recipe":{"materials":[[101,2]]}}`；`levels[1]={"attack":92,"sharpness_type":1}`；
  - `derivations=[{"level":2,"target":31002,"recipe":{"materials":[[102,1]]}}]`；
  - `items=[{"id":5301,"name":"Workshop Seal",...}]`；元数据 recipe 仍导出到 `content_meta`。

### 3. 测试套件

```sh
# 默认（不设 MHGUXX_RELINK；真实 SDK/Lua 可选测试跳过）
env -u MHGUXX_RELINK -u RMTOOL_TEST_REAL_RELINK python3 -m unittest discover -s tests
# Ran 587 tests in 39.031s — OK (skipped=26)

# 设置 MHGUXX_RELINK（真实 SDK + Lua/LuaJIT 可选测试运行）
MHGUXX_RELINK=... python3 -m unittest discover -s tests
# Ran 587 tests in 43.405s — OK (skipped=1)
```

- 原有 550 tests 全部保留通过（无修改原测试文件）；新增 **37 tests**：`tests/test_content_custom.py` 20（17 便携 + 3 可选真实：`RealCustomCheckTest` 1、`RealCustomLuaTest` 2）+ `tests/test_content_metadata.py` 17（12 便携 + 5 可选真实：`RealMetadataCheckTest` 2、`RealMetadataLuaTest` 3）。
- 便携测试覆盖：字段范围/必填/互斥/未知字段、`--meta` 解析、`--moves-file`/`--hunter-arts-file`、自定义 move/art graph 校验（重复 id/按钮/replace、命中窗口/排序、sweep/projectile、branch 重叠/空陆匹配、`next` 环/可达性、`motion_banks` 未使用/重复、`hunter_arts` 各项、`sync`、`arts` 1..190）、CLI exit 2 且不落盘、批量条目键/报告/交叉引用（metadata 与 native recipe）、重复 map/quest ID、重复内容键、`native monster` 拒绝等。
- `git diff --check` 干净（无空白错误）。

### 4. 未运行 / 不能声称的验证

- **未编译/运行 Relink 原生 `make test-gu-content`/`test-runtime-mod`**：本轮未修改 Relink，也未在 Relink worktree 写构建产物；原生行/动作/狩技/交易的真实 GU 后端验收仍以 Relink 自身测试与实机为准。本记录只声称：生成器输出与 Relink 源校验器/示例/夹具一致；真实 `rmod_check` 0/0；真实 `lib/mhgu.lua` + mock host 的 `finalize()`/原生 JSON/元数据导出通过。
- **未在真实游戏（GU 1.4.0 / Android）运行**：无游戏数据/设备。custom 风格菜单/输入/动作/狩技/资源加载、原生 quest/map 的接取/加载/进度、原生交易 UI 均待实机；`docs/RUNTIME-MODS-API.md` 与 `ROADMAP` 对 §5.3.8 的“仅离线/回放验证、待实机”状态未变。
- 真实 `rmod_check` 是静态检查：不执行 Lua、不验证原生注册上限或数据语义；本构建器把 `mhgu.lua`/后端可静态判定的规则前置到 Python，但运行时资源（LMT/HTS/HDP/地图/任务/模型/图标）与跨 mod/存档 ID 冲突仍需作者与实机验证。
- 无头验证用 mock host 简化了 `rm.boot` 的 host 面：`content_claim`/`content_alloc` 以内存集合模拟、`register_content` 只捕获 JSON；未验证 Relink 宿主实际 `register_content` 返回码/回滚（Relink 的 `test_runtime_mod.c` 覆盖）。

## 修改文件

- `rmtool/content.py`：新增 `custom=true` 风格校验/生成（`moves`/`hunter_arts`/`motion_banks`/`sync`、controller、arts 1–190、sweep/projectile 等）；新增 `quest`/`map`/`monster`/`recipe` 元数据与原生行校验/生成；recipe 交叉引用校验；README 生成；`StyleSpec`/`RecipeSpec`/`Declaration` 扩展（旧字段/默认输出兼容）。
- `rmtool/batch.py`：新类型条目解析、`native` 对象、默认键 `<mod>:<type>/<n>`、重复 map/quest/recipe 检查、recipe 交叉引用、`--json` 报告新增 `mode`（新类型）与 `custom`/`style_id`（custom style）；`--help` 文档。
- `rmtool/cli.py`：`content new` 新增 `--custom`、`--controller`、`--controller-input`、`--moves-file`、`--hunter-arts-file`、`--motion-banks`、`--sync`、`--native`、`--content-id`、`--meta`、`--areas`、`--map-names`、`--quest-id`、`--category`、`--star`、`--group`、`--unlock`、`--required-species`、`--required-map`、`--player-start-area`、`--prowler`；`--base` 默认改为仅静态 style 回落 `guild`（custom 省略）；错误 exit 2。
- `tests/test_content_custom.py`（新）、`tests/test_content_metadata.py`（新）。
- `docs/AUTHORING.md`：批量字段表、`custom=true` 原生风格、quest/map/monster/recipe 元数据/原生行、未支持矩阵；更新原“静态 style 限制”段落。
- `docs/TUTORIAL.md`：第 2 步新增 custom 风格与元数据/原生行实测命令/输出/边界；更新第 12 节已知限制。
- 未改 `README.md` / `docs/ROADMAP.md`（建议文字见下，由 Lead/ui-next 合并）。

## 建议 README / ROADMAP 文字（供 Lead 合并）

### README（内容构建器/CLI 概览处）

中文建议：

> `rmtool content new` 现支持 `item`/`armor`/`weapon`、静态 `style`、**`custom=true` 原生风格**（`--type style --custom`：显式 `style_id`/`art_slots`/`controller`，可选 `moves`/`hunter_arts`/`motion_banks`/`sync`，生成 `styles`/`controllers` 原生批次）、以及 `quest`/`map`/`monster`/`recipe`（默认**仅元数据**；`map`/`quest` 支持 `--native` 原生行；`recipe` 原生行仅 `content batch` 且需同批原生武器；原生 `monster` 不支持）。`content batch` 支持全部这些 `type` 与对应字段（`native` 对象/自定义 `style` 字段）。`amulet`、RM 内容预设（`effect_presets`/`trait_presets`）、独立 `controller`、`gauge`/`commands`/Lua 回调仍手写。`custom=true` 与原生 quest/map/recipe 的真实游戏内行为未验收（离线 `rmod_check` 0/0 + 真实 `mhgu.lua` mock host 验证，见 `docs/evidence/2026-12-30-content-builders.md`）。`rmtool preset ...` 是代码片段库，与 RM 内容预设无关。

English suggestion:

> `rmtool content new` now builds `item`/`armor`/`weapon`, static `style`, `custom=true` native styles (`--type style --custom`: explicit `style_id`/`art_slots`/`controller`, optional `moves`/`hunter_arts`/`motion_banks`/`sync`, emitting native `styles`/`controllers` rows), and metadata-only `quest`/`map`/`monster`/`recipe` (`map`/`quest` also accept `--native`; native `recipe` rows are batch-only and need a native weapon in the same batch; native `monster` rows are unsupported). `content batch` accepts all of these types. `amulet`, RM content presets (`effect_presets`/`trait_presets`), standalone `controller` rows, `gauge`/`commands`/Lua callbacks remain hand-written. `custom=true` and native quest/map/recipe behavior is **offline-verified only** (`rmod_check` 0/0 + real `lib/mhgu.lua` mock-host tests; see `docs/evidence/2026-12-30-content-builders.md`); real in-game acceptance is pending. `rmtool preset` is a snippet library, unrelated to RM content presets.

### ROADMAP（M3 内容构建器条目）

中文建议：

> **内容构建器扩展（2026-12-30，已完成，离线验证）**：新增 `custom=true` 风格构建器（`content new --type style --custom` / batch `"custom":true`；显式 `style_id` 10–65535 / `art_slots` / `controller`/`controller_input`、单 `kinds`、`arts` 1–190 过滤、`moves`/`hunter_arts`/`motion_banks`/`sync`；按 `mhgu.lua` + 后端 `Binding::valid`/`custom::validate`/sweep/projectile 校验，支持 `registered` 控制器原子提交 `styles`+`controllers` 批次）；新增 `quest`/`map`/`monster`/`recipe` **元数据**构建器与 `map`/`quest` **原生行**、`recipe` **原生行**（批量，需同批原生武器）；`content batch` 支持全部新类型、默认键 `<mod>:<type>/<n>`、`native` 对象、重复 map/quest/recipe 与 recipe 交叉引用校验；`content new` 新增 `--custom`/`--native`/`--meta` 等参数；`explain` 无新错误码（无新增 rmod_check 错误）；AUTHORING/TUTORIAL 更新 + `docs/evidence/2026-12-30-content-builders.md`；新增 37 tests（`test_content_custom.py` 20、`test_content_metadata.py` 17；含真实 `rmod_check` 与 Lua 5.5.1/LuaJIT mock-host 测试），全量 **587 tests**（默认 26 skipped；设 `MHGUXX_RELINK` 时 1 skipped）。**仍手写/未支持**：`amulet`（`amulets` 原子 bundle）、RM `effect_presets`/`trait_presets`（需模板提供者）、独立 `controller`（后端拒绝未绑定）、原生 `monster`、`gauge`/`commands`/Lua 回调、原生 `quest.intro`/`icons`；真实游戏逐屏/逐招/任务/地图/交易/预设验收待实机。**M3 剩余**：`amulet`/预设构建器（若需要）、原生怪物（如可行）、`content new`/批量新参数进 Builder/Workbench 单条表单、Workbench coexist 页面。

### ROADMAP 测试计数行更新

> `make test`：默认 **587 tests**（原 550 + content-builders 37；默认 26 skipped），设 `MHGUXX_RELINK` 时另跑真实 SDK/Lua 可选测试（**587 tests，1 skipped**）；`test_content_style` 33、`test_content_custom` 20、`test_content_metadata` 17 等。

### 证据索引 / 相关文档

- 新增 [`docs/evidence/2026-12-30-content-builders.md`](evidence/2026-12-30-content-builders.md)（支持/不支持矩阵、真实 `rmod_check`/Lua 输出、限制、推荐 README/ROADMAP 文字）。原 `docs/evidence/2026-12-30-m4-batch-style-coexist-prs.md` 的静态 style 结论仍有效（本轮未改静态 style 行为）。

## 合并后跨平台 CI（提交 `339f585`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并 `feat/content-builders` + `feat/workbench-pages` + `ci-signing` warning 修复后的 `main` 最终状态：`RM tools tests` run **`52729870412`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**588 tests**）；`RM Workbench build` run **`52729870470`** **ubuntu-latest + windows-latest 均 success**（含新 15 标签/共存页/总览/Builder 字段）。
- 本地复核：默认 588 tests OK（25 skipped）；设 `MHGUXX_RELINK` 588 tests OK（0 skipped）；真实 `rmod_check`/`lib/mhgu.lua` mock-host 见上文；临时仓库已删。
