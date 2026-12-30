# 2026-12-30 内容构建器扩展 3：`item` / 原生武器 `effects`/`traits` 绑定研究与验证记录

分支：`feat/content-bindings`（基线 `main` = `fc91006`，worktree `.work/content-bindings`；未修改 Relink、主 worktree 或其他 agent 的 worktree；未 push）。
日期：2026-12-30（Asia/Shanghai）。临时目录仅使用仓库 `.work/tmp`（`TMPDIR`/`RMTOOL_TEST_TMP`）。

## 结论摘要（schema 核实后只实现可验证部分）

| 目标 | 结论 | 验证 | 说明 / 限制 |
| --- | --- | --- | --- |
| **原生武器 `effects` / `traits` 绑定** | **支持**（`content new --type weapon --effects/--traits`；批量 weapon 条目 `effects`/`traits`） | 真实 `rmod_check` 0/0；真实 `lib/mhgu.lua` + Lua 5.5.1 & LuaJIT mock host：`REGISTERED.weapons` 原始行含 `effects`/`traits`、`CLAIMS=weapon_piece:<id>`、`META weapon_piece` 与普通 `mhgu.weapon` 一致；`tests/test_content_bindings.py` 24 tests（16 便携 + 8 可选真实） | **后端 schema 支持**（`NativeWeaponJson.effects/traits`，高 ID 由 `wide::register` 在 `apply_batch` 内 `bind_weapon`）；但上游 `mhgu.weapon` 的 `WEAPON_FIELDS`/`native_batch` 不接受/不透传这两个字段 → 带绑定的武器改由构建器经 `mhgu.native_rows({ weapons = { { weapon = <class>, equipments = { <row> } } } })` 生成**原始 `weapons` 行**（字段与 `mhgu.weapon` 行一致），并在 `mhgu.finalize()` 前内联复刻 `weapon_piece` claim/`content_meta`。限制：不是 `mhgu.weapon` 条目（`mhgu.weapon_entry`/`mhgu.get` 不认识；`mhgu: finalized: N weapon(s)` 不计入）；**不能作为原生 `recipe` 的 `target`/`to`**（构建器拒绝；配方目标留在非绑定武器）；混合批次中原始绑定武器 claim/meta 先于 finalize 内普通武器；**真实游戏内效果/特性行为未验收** |
| **`item` `effects` / `traits` 绑定** | **不支持（后端 schema 阻塞；构建器明确报错）** | 源码核实：`runtime/gu/src/item/manifest.rs` `JsonItemEntry`（`deny_unknown_fields`，字段列表无 `effects`/`traits`）；`item/` 模块无任何 `bind_weapon`/`manager::queue`/`EquipmentTarget` 绑定代码；`docs/RUNTIME-MODS-API.md:328` 也只写“武器/防具效果、词条”；CLI/批量/`declaration()` 均报 `--effects/--traits are not supported for item ...` 并退出 2、不落盘 | 物品不是装备绑定目标（`EquipmentTarget` 覆盖武器/护甲部件）；向原生 item 行加 `effects`/`traits` 会被后端 `deny_unknown_fields` 整批拒绝，因此**不硬造**；绑定请放到 `armor` 或原生 `weapon` 行；`mhgu.item` 元数据/native 行行为不变 |
| 护甲 `effects` / `traits` 绑定 | 保持（回归通过） | `tests/test_content_presets.py` 原有测试 + 新测试混合 armor+weapon 绑定；真实 `rmod_check`/Lua 通过 | 行为/消息不变（仅“仅 armor”错误文案扩展为 “armor or weapon”；item 有专门错误） |
| 预设/`amulet`/原生 `map`/`quest`/`recipe`/`custom=true` 等 | 保持 | 既有 624 tests 全绿（其中 4 处旧断言按新行为更新，见下） | 无静态输出变化（无绑定的 item/armor/weapon 输出与之前逐字一致，由新测试与既有测试断言） |
| 其它类型 `effects`/`traits`（`style`/`quest`/`map`/`monster`/`recipe`/`amulet`/预设/`item`） | 明确报错 | 便携测试 | `item` 报 schema 原因；其它类型报 `--effects/--traits are only valid with --type armor or --type weapon (got --type ...)` |

## Schema 核实（只读检查 Relink，未修改）

- **item（阻塞）**：
  - `runtime/gu/src/item/manifest.rs:105-152`：`#[derive(Deserialize)] #[serde(deny_unknown_fields)] pub(crate) struct JsonItemEntry`，字段为 `id, name, description, rarity, max_carry, sort_id, sell_price, buy_price, icon_type, icon_color, item_type, se_type, category_value, category_types, account, supply, eatable, show_window, appraise, chougou, infinity`；**没有 `effects`/`traits`**。
  - `grep -rn "effects\|traits\|bind_weapon\|manager::queue\|EquipmentTarget" runtime/gu/src/item/` 无命中 → item 注册路径不绑定 effect/trait。
  - `runtime/gu/src/registry.rs::apply_batch`：`item::manifest::prepare(b.items)` → 注册/占号；`bind_weapon`/`queue` 只用于武器（`wide.rs:398`、`equipment/mod.rs` 原生武器/护甲 hook）与护甲（`equipment/mod.rs` `pending_effects/pending_traits`）。
  - `docs/RUNTIME-MODS-API.md:328`：“附魔/效果/属性 | 武器/防具效果、词条、技能、风格规则 | `effect`/`trait` 元数据 + §5.3.8 `effect_presets`/`trait_presets` …” → 效果/特性是武器/防具概念。
  - `mhgu.lua` `mhgu.item` 的 `native` 行由 `native_batch` 原样复制并补 `name`/`description`；`json` 中若带 `effects`/`traits` 会因 `deny_unknown_fields` 被后端拒绝；`mhgu` 的 `export_content_meta` 对 item 只写 catalog 元数据，不做绑定。
- **原生武器（可行）**：
  - `runtime/gu/src/equipment/manifest.rs:609-688`：`NativeWeaponJson`（`deny_unknown_fields`）含 `#[serde(default)] pub effects: Vec<EffectBindingJson>`、`traits: Vec<EffectBindingJson>`（与 `ArmorEquipmentJson:878-881` 相同的 `EffectBindingJson`：字符串/`{template|preset, params?}` 对象，语义见 `compile_binding_list`/`compile_effect_ref_and_params`）；`parse_native_weapon_entry`（`manifest.rs:1520` 起）在 1738-1739 调用 `compile_effect_bindings`/`compile_trait_bindings` 并写入 `ParsedNativeWeapon.effects/traits`（1002-1003）。
  - `runtime/gu/src/registry.rs:942-943`：`for w in equipment.native_weapons { register_native_weapon_parsed(w) }`；`equipment/mod.rs:286-300`：`parsed.base.index > MAX_NATIVE_WEAPON_INDEX`（即自定义高 ID，构建器 `data_id` 256..65535 全部走此路径）→ `wide::register(parsed)`。
  - `runtime/gu/src/equipment/wide.rs:172` `register`：注册 inventory 后，398 行 `super::manager::bind_weapon(registered.equipment.id, w.effects, w.traits)`；`registry.rs:965` 在 `apply_batch` 末尾 `equipment::manager::flush_pending()`；`manager.rs:26-31` `bind_weapon` → `weapons::target(id)`（`inventory::definition`）→ `EFFECTS/TRAITS.queue`；`bindings.rs` `flush_pending` → `instantiate`（`resolve_with_templates` + `validate_and_compile_params`）→ 失败只 warning 丢弃绑定。高 ID 武器行因此可在 `apply_batch` 内完成绑定（早于护甲表加载 hook）。
  - `runtime/gu/src/equipment/manifest.rs:552-607` `NativeWeaponLevelJson`：`attack` 必填，`sharpness_type`/`sharpness_level`/`slots`/`affinity`/`defense` 等可选；`parse_native_weapon_entry` 校验 `attack >= 0`、`sharpness_type < 164`（无精确表时）、`sharpness_level <= 12`、`slots <= 3`、`affinity -100..100`、`rarity 1..11`、`levels 1..255`、高 ID 不得带 `derive_id/derive_level`（原始行不带）。`wide::register` 用 `name`/`details`（`JsonText`→`LocalizedText`，`pick_active_cstr`）、`price`、`model_id`、`rarity` 等。
  - 上游 helper 限制（为何必须原始行）：`sdk/runtime-mod/lib/mhgu.lua` `WEAPON_FIELDS`（无 `effects`/`traits`）+ `validate_weapon` `check_fields("weapon", ...)` 会拒绝未知字段；`native_batch` 的原生武器行只构造固定 keys（`id,name,details,price,model_id,rarity,sort_id,element,element2,icon,icon_slot,levels,smithy`），不复制 `d.effects/traits`；`mhgu.recipe` 原生分支用 `native_batch` 内 `weapons[e.id]` 映射（只含 `pending.weapons` 的原生条目），因此原始行武器不在其中。
  - `mhgu.native_rows` 允许原始 `weapons` 行：`native_batch` 末尾 `extra_rows` 对非 `amulets/effect_presets/trait_presets` 键 `for _, row in ipairs(array(list,key)) do push(key,row) end`，因此 `mhgu.native_rows({ weapons = { { weapon = 0, equipments = { <row> } } } })` 会追加到 `batch.weapons` 数组。
  - `mhgu.lua` 原生武器副作用（构建器内联复刻）：`apply_weapons` 对 `want_id` 执行 `claim_id("weapon_piece", want_id)`（仅当 `host_ids = type(rm.content_claim)=="function" and type(rm.content_alloc)=="function"`；失败 `error(string.format("%s: data_id 0x%x: %s", ...), 0)`）；`export_content_meta` 对 `v.piece_id and v.kind` 写 `rm.content_meta("weapon_piece", piece_id, '{"id":...,"name":...,"piece_id":...,"kind":...,"base_id":...,"icon_slot":...,"style":...,"obtain_box":...,"box_level":...,"obtain":...,"instance":...}')`（仅当 `type(rm.content_meta)=="function"`）。构建器原始行始终显式 `data_id`，故 `piece_id = data_id`；`kind = WEAPON_KIND_IDS[weapon_kind]`（class+7）；`base_id=1`；`icon_slot/style/obtain/instance=null`；`obtain_box=false`；`box_level=1`。
- **护甲/预设/`native_json` 限制（沿用上批）**：`ArmorEquipmentJson`、`EffectBindingJson`、`BindingRef`、`PresetStore::resolve_with_templates`（`MAX_PRESET_DEPTH=8`）、`validate_and_compile_params`、`mughu.lua` `native_json`（`abs <= 4294967295`、表 `depth < 16`、空表编码 `[]`）。原生武器绑定 `params` 的批次深度为 `batch(0) -> weapons(1) -> group(2) -> equipments(3) -> row(4) -> effects(5) -> binding(6) -> params(7)`，因此 `params` 根表深度为 7（护甲为 5、预设为 3）；构建器按各自基准深度校验表嵌套 `<16`。

## 实现摘要

- **原生武器绑定路径**（`rmtool/content.py`）：
  - `declaration(..., ctype="weapon", effects=..., traits=...)`：`_normalize_bindings(..., base_depth=7)`；有绑定（非空）时 `_weapon_raw_group(...)` 生成 `{"weapon": class, "equipments": [row]}`，`native_rows=(("weapons", (group,)),)`，`body = _native_rows_lua(rows)`；无绑定时仍调用原 `_weapon_lua`（静态输出不变）。
  - 原始行 keys/顺序：`id, name, details, price, model_id, rarity, levels, [effects], [traits]`；`levels` 通过 `_weapon_native_level` 映射 `kire_type`→`sharpness_type`、`kire_level`→`sharpness_level`，保留 `slots`/`affinity`/`defense`；`name`/`details` 通过 `_resolved_text` 按 `text()` 规则解析（`zh` → `en` → `ja` → `ko` → 其余 builder locale 顺序；`details` 空则回退 `name`）。
  - `_native_rows_lua` 新增 `weapons` 分支；`validate_native_bundle` 收集/合并 `weapons` 组（重复武器 ID 拒绝），并把跨 store 校验从 armor 扩展到 `armor`/`weapon`（错误前缀 `armor`/`weapon <key>`）；`_preset_chain_errors` 不变。
  - `_weapon_binding_claim_lua(entry)`：在 `write_mod` 中为每个带绑定的武器在合并 `native_rows` 块之后、`mhgu.finalize()` 之前生成内联 claim/`content_meta` 块（含 `host_ids`/`content_meta` 存在性判断、claim 冲突 error、meta 成功/失败日志与 `mhgu.lua` 相同文案）。
  - `validate_recipe_refs`：原生 recipe 的 `target` 或 `to` 指向带 `effects`/`traits` 的武器时明确报错（原因：原始行不是 `mhgu.weapon` 条目，`native_batch` 的 recipe 映射找不到它）；非绑定武器目标不受影响。
  - `_build_readme`：武器绑定声明行 + 详细 notes（原始行原因/映射/内联 claim/meta/recipe 限制/`finalized` 计数/离线验证）；batch 库存行 `weapon ... (native raw weapon row; N effect binding(s), M trait binding(s); emitted via mhgu.native_rows with inline weapon_piece claim/content_meta)`；header 注释。
  - `create_content_mod` 输出：`created ... (weapon content mod with bindings; key=..., native id=..., N effect binding(s), M trait binding(s), raw native row via mhgu.native_rows)`。
  - `item` 明确错误：`_check_binding_target_type` + CLI 分支，错误消息引用 `runtime/gu/src/item/manifest.rs` `JsonItemEntry`/`deny_unknown_fields`/`EquipmentTarget`。
- **`rmtool/batch.py`**：`_FIELDS["weapon"]` 增加 `effects`/`traits`；`_FIELDS["item"]` 也接受这两个字段以便 `declaration` 给出 item 专属错误（而不是笼统 unknown field）；help 更新。
- **`rmtool/cli.py`**：`--effects`/`--traits` 对 `armor`/`weapon` 解析并转发；`item` 给出 schema 专属错误；其它类型给出 “armor or --type weapon” 错误；`--effects`/`--traits` 帮助更新。
- **测试**：新增 `tests/test_content_bindings.py`（24 tests = 16 便携 + 8 可选真实）；既有 `tests/test_content_presets.py`、`tests/test_content_amulet.py` 中 4 处旧断言更新（见下）。

## 既有测试断言更新（4 处，行为变化所需）

- `tests/test_content_presets.py`：
  1. `effect_preset` + `effects` 错误文案：`--effects/--traits are only valid with --type armor` → `... --type armor or --type weapon`。
  2. `weapon` + `effects` 原先预期报错（当时不支持）→ 改为 `item` + `effects` 报 `--effects/--traits are not supported for item`（新行为由 `test_content_bindings.py` 正向覆盖）。
  3. CLI `--type item --effects` 错误文案 → `--effects/--traits are not supported for item`。
- `tests/test_content_amulet.py`：`amulet` + `effects` 错误文案 → `... --type armor or --type weapon`。
- 其余 620 个既有测试断言未改动；无绑定的 item/armor/weapon 静态输出不变（新测试显式断言）。

## 实际验证命令与结果

环境：`MHGUXX_RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`；`TMPDIR`/`RMTOOL_TEST_TMP=/home/elite/Projects/MHGUXX-RM-Tools/.work/tmp`；`lua` = Lua 5.5.1；`luajit` = LuaJIT 2.1.1795877850。

### 1. 新增测试

```sh
# 默认（不设 MHGUXX_RELINK）
env -u MHGUXX_RELINK -u RMTOOL_TEST_REAL_RELINK python3 -m unittest tests.test_content_bindings
# Ran 24 tests in 0.850s — OK (skipped=8)

# 设 MHGUXX_RELINK
MHGUXX_RELINK=... python3 -m unittest tests.test_content_bindings
# Ran 24 tests in 1.159s — OK
```

- 便携（16）：武器绑定 `declaration`→原始 `weapons` 组/行（`levels` 映射、`db`→class 11、`bow`→class 10、`effects`/`traits` 顺序与内容）；无绑定武器输出不变；`name`/`details` 解析（`zh`/`en`/`ja`/`ko`/plain 合并 `en`）；`content new --type weapon --effects/--traits` 成功输出/`main.lua`/内联 claim/meta/README；`item` 非法绑定在 `declaration`/CLI/批量均报 schema 专属错；武器绑定参数/`mhgu:*`/跨 store/`params` 空对象/null/数组/嵌套深度（params 根深度 7：9 层表接受、10 层拒绝）；批量 presets+绑定武器+护甲+普通武器合并为一次 `mhgu.native_rows` 与 README/`--json` 报告；跨 store 错误（`weapon 'kit:weapon/31001': ...`）；原生 recipe `target`/`to` 指向绑定武器被拒；绑定武器 + 普通武器 + 原生 recipe 同批成功；无绑定 item/armor/weapon 静态输出断言；批量 item/weapon 绑定字段类型错误；`--help`。
- 真实（8）：`RealBindingCheckTest` 2（真实 `rmod_check` 0/0：单条武器绑定完整/多级/对象绑定、混合批量 presets+绑定武器+护甲+item+recipe、item 元数据仍 0/0 且 item 绑定被构建器拒绝）；`RealBindingLuaTest` 6（单绑定武器 `REGISTERED`/`CLAIMS`/`META`；混合普通+绑定武器+原生配方；绑定武器与护甲共享预设；本地化名称解析；claim 冲突错误；无 claim/meta 极简宿主下内联块跳过）。均对 Lua 5.5.1 与 LuaJIT 双跑（claim 冲突/极简宿主按 `_LUA_BINS[0]` 或双跑）。

### 2. 真实 `rmod_check`（上游 `sdk/runtime-mod/rmod_check.py`）

```text
# content new --type weapon --effects kit:spark --traits kit:boost,mhgu:evade_reload
.../ev-bw: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)

# 批量 ev-kit（presets + 绑定武器 + 普通武器 + 护甲 + item + 原生配方）
.../ev-kit: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
```

`RealBindingCheckTest` 对 `real-bw-min`、`real-bw-full`（3 级、全部等级字段、详细绑定对象）、混合批量与 `real-item` 均断言 `0 error(s), 0 warning(s)`。

### 3. 真实 `lib/mhgu.lua` + mock host（Lua 5.5.1 与 LuaJIT 输出一致）

- **单条绑定武器**（`content new --type weapon --id 31001 ... --effects kit:spark --traits kit:boost,mhgu:evade_reload`，预设为外部引用透传）：

```text
HARNESS_OK
REGISTERED={"weapons":[{"equipments":[{"details":"Bound Edge","effects":["kit:spark"],"id":31001,"levels":[{"affinity":0,"attack":82,"sharpness_level":3,"sharpness_type":1,"slots":1},{"affinity":5,"attack":92,"sharpness_level":3,"sharpness_type":1,"slots":2}],"model_id":1,"name":"Bound Edge","price":200,"rarity":2,"traits":["kit:boost","mhgu:evade_reload"]}],"weapon":0}]}
HOOKS=0
CLAIMS=weapon_piece:31001
ALLOCS=
META1=weapon_piece|31001|{"id":"ev-bw:weapon","name":"Bound Edge","piece_id":31001,"kind":7,"base_id":1,"icon_slot":null,"style":null,"obtain_box":false,"box_level":1,"obtain":null,"instance":null}
```

- **混合批量 `ev-kit`**（`effect_preset ev:spark`、`trait_preset ev:base/ev:boost`、绑定武器 `31001`、普通武器 `31002`、护甲 `1401` 绑定、`item 5301`、普通武器上的原生 `shop`/`forge` 配方）：

```text
REGISTERED.weapons[0] = {"weapon":0,"equipments":[{"id":31002,"name":"Plain Edge",...,"forge_recipe":{"materials":[[5301,2]]},"shop":true}]}   # mhgu.weapon 路径 + 原生配方
REGISTERED.weapons[1] = {"weapon":0,"equipments":[{"id":31001,"name":"Bound Edge","details":"Bound Edge","price":200,"model_id":1,"rarity":2,"levels":[{"attack":82,"sharpness_type":1,"sharpness_level":3,"slots":1,"affinity":5},{"attack":92,"sharpness_type":1,"sharpness_level":3,"slots":1,"affinity":5}],"effects":["ev:spark"],"traits":["ev:boost","mhgu:evade_reload"]}]}   # 原始行
REGISTERED.armor[0] = {...,"id":1401,"effects":["ev:spark"],"traits":["ev:boost"],...}
REGISTERED.effect_presets = {"ev:spark":{"params":{"count":4},"template":"mhgu:particle"}}
REGISTERED.trait_presets = {"ev:base":{"template":"mhgu:bladescale"},"ev:boost":{"params":{"restore":8},"preset":"ev:base"}}
CLAIMS=weapon_piece:31001,weapon_piece:31002                     # 原始绑定武器先 claim（内联），普通武器在 finalize 内 claim
ALLOCS=equipment:28672,item:28672,recipe:28672,recipe:28673
META1=weapon_piece|31001|{...}
META2=weapon_piece|31002|{...}
META3=equipment|28672|{"id":"ev-kit:armor/1401/0","name":"Bound Helm","kind":"equipment","content_id":28672}
META4=item|28672|{"id":"ev-kit:item/5301","name":"Workshop Seal","kind":"item","content_id":28672}
META5=recipe|28672|{..."recipe_kind":"shop","target":"ev-kit:weapon/31002"...}
META6=recipe|28673|{..."recipe_kind":"forge","target":"ev-kit:weapon/31002","materials":[{"item":"ev-kit:item/5301","qty":2}]...}
```

- **行等价性**：`tests/test_content_bindings.py::RealBindingLuaTest::test_real_lua_mixed_plain_and_binding_weapon_and_recipe` 断言绑定行去掉 `effects`/`traits` 后的 `{id,name,details,price,model_id,rarity,levels}` 与 `mhgu.weapon` 路径生成的行形状一致（`native_batch` 映射）；普通武器行无 `effects`/`traits` 且原生配方附加其上。
- **claim 冲突**（mock host 预占 `weapon_piece:31001`）：`main.lua` 失败并输出与 `mhgu.weapon` 同形错误 `ev-bw:weapon: data_id 0x7919: already claimed: weapon_piece:31001`（Lua 5.5.1 与 LuaJIT 均 rc=1）。
- **极简宿主**（无 `content_claim`/`content_alloc`/`content_meta`）：内联块跳过，`REGISTERED` 仍含绑定原始行，`CLAIMS=`/`ALLOCS=`/`META` 为空，无错误。
- **本地化名称**：`name_locales={zh,ja}` + plain `en` → 原始行/`weapon_piece` meta 的 `name` 均为 `zh`；`details_locales` → `details` 为 `zh`；无描述时 `details` 回退 `name`。

### 4. 错误输出（真实 CLI / 批量）

```text
# item 绑定（CLI，exit 2，不落盘）
rmtool: error: --effects/--traits are not supported for item: the GU item manifest (`runtime/gu/src/item/manifest.rs` `JsonItemEntry`) has `deny_unknown_fields` and no `effects`/`traits` fields, and items are not equipment binding targets (`EquipmentTarget` covers weapon/armor); bind presets/templates on a native `armor` or `weapon` row instead

# 原生 recipe 指向绑定武器（批量，exit 2）
rmtool: error: entries[1]: ev-bad:recipe/1: recipe target 'ev-bad:weapon/31001' has effects/traits bindings and is emitted as a raw native weapon row through mhgu.native_rows; mhgu.lua native recipes can only attach to mhgu.weapon(...) entries — keep native recipe targets/to on a non-binding weapon entry or hand-write the raw weapon row/recipe
```

### 5. 全量测试与卫生检查

```sh
# 默认（不设 MHGUXX_RELINK；真实 SDK/Lua 可选测试跳过）
env -u MHGUXX_RELINK -u RMTOOL_TEST_REAL_RELINK python3 -m unittest discover -s tests
# Ran 648 tests in 52.128s — OK (skipped=40)

# 设置 MHGUXX_RELINK（真实 SDK + Lua/LuaJIT 可选测试运行）
MHGUXX_RELINK=... python3 -m unittest discover -s tests
# Ran 648 tests in 55.472s — OK (skipped=0)

git diff --check   # 干净（无输出）
```

- 648 tests = 既有 624 + 新增 `test_content_bindings.py` 24。默认 skipped 由 32 增至 40（新增真实类 8 个）；真实环境 skipped=0。注：若把 `TMPDIR` 指到 worktree 之外（例如主仓库 `.work/tmp`），`test_ci.CiInitTest.test_scratch_under_tool_work_is_not_an_author_repo` 会按设计 skip（该次运行会是 skipped=41 / 1）；上表最终计数使用 worktree 内 `.work/tmp`（Makefile 默认 `$(CURDIR)/.work/tmp`）。
- 既有 624 tests 全部保留并通过（4 处旧断言按新行为更新，见上）；无绑定 item/armor/weapon、style、custom、quest/map/monster/recipe、amulet、预设的静态输出未变。

## 未运行 / 不能声称的验证

- **未编译/运行 Relink GU 后端 Rust 校验器**：与上批相同，`runtime/gu` 为 ARM guest 二进制，无宿主测试 target；本轮未修改 Relink。因此本记录只声称：生成器输出与 Relink 源校验器/结构体/夹具一致；真实 `rmod_check` 0/0；真实 `lib/mhgu.lua` + mock host 的 `finalize()`/原生 JSON/claim/`content_meta` 通过。后端 `NativeWeaponJson` 的 `effects`/`traits` 解析、`wide::register` 的 `bind_weapon`、`flush_pending` 实例化与模板参数 schema 校验均为**源码核对**，未实际执行。
- **未在真实游戏（GU 1.4.0 / Android）运行**：绑定在武器/护甲上的实际效果（内置 `mhgu:*` 模板的视觉/战斗行为、跨模组 provider、参数取值的游戏语义）未验收；先备份存档并查看 `log.txt` 的 `[rm] register_content <id>: registered (rc=0)` 与 `[gu]` 绑定告警。
- **绑定武器的 `mhgu` 侧差异**：原始行武器不属于 `mhgu.weapon` 条目——`mhgu.weapon_entry`/`mhgu.get` 返回 nil、`mhgu: finalized: N weapon(s)` 不计数、原生 `recipe`/`derive` 不能以其为 `target`/`to`、`mhgu.recipe` 的材料解析仍正常但配方只挂普通武器；带 `obtain`/`smithy`/icon 的武器绑定不在构建器范围（构建器本就不生成这些字段）。混合批次中原始绑定武器 claim/`content_meta` 先于 `mhgu.finalize()` 内普通武器执行（`CLAIMS` 顺序不同；各自 ID 命名空间冲突仍由宿主按 claim 结果报错）。
- **`item` 绑定完全未实现**：后端 `JsonItemEntry` 无字段且物品不是绑定目标；构建器只给出明确错误与文档，未伪造任何 item 绑定字段/路径。
- **模板参数 schema/范围**仍未在构建器内校验（沿用上批：由后端 `validate_and_compile_params` 在绑定实例化时校验，错误只丢绑定并 warning）。
- **预设链跨模组静态不可判定**、`rmod_check` 仅静态检查等上批限制仍适用。

## 修改文件

- `rmtool/content.py`：
  - 新增 `_resolved_text`、`_weapon_native_level`、`_weapon_raw_group`、`_weapon_binding_claim_lua`；`_normalize_bindings` 增加 `base_depth` 参数（armor 5 / weapon 7）；`_check_binding_target_type`（item 专属错误 / 其它类型错误）；`_reject_stray_bundle_args` 文案更新。
  - `Declaration.weapon_kind`；`declaration()` 武器分支支持 `effects`/`traits`→原始 `weapons` 行/`native_rows`，无绑定保持原 `_weapon_lua`；`_native_rows_lua` 支持 `weapons`；`validate_native_bundle` 合并原始武器组/判重、跨 store 校验覆盖 weapon；`validate_recipe_refs` 拒绝配方指向绑定武器；`write_mod` header/合并/内联 claim 块/README/库存；`_build_readme` 武器绑定声明与 notes；`create_content_mod` 参数/输出/docstring；模块 docstring 更新。
- `rmtool/batch.py`：`_FIELDS["weapon"]`/`["item"]` 增加 `effects`/`traits`（item 为给出 schema 专属错误）；`--help` 更新。
- `rmtool/cli.py`：`--effects`/`--traits` 对 weapon 生效；item 专属错误；其它类型错误文案；帮助更新。
- `tests/test_content_bindings.py`（新，24 tests）。
- `tests/test_content_presets.py`、`tests/test_content_amulet.py`：4 处旧断言更新（新支持/新错误文案）。
- `docs/AUTHORING.md`：批量字段表 item/weapon 行；绑定章节扩展为「护甲与原生武器」；新增原始行/claim/meta/recipe/`finalized` 计数/item 阻塞说明；CLI 示例与验证行；“其它不在构建器范围”更新。
- `docs/TUTORIAL.md`：第 2 步护石/预设/绑定段落、命令/输出、批量边界与未支持项更新；英文摘要；第 12 节范围与证据引用。
- 未改 `README.md` / `docs/ROADMAP.md`（建议文字见下，由 Lead 合并）。

## 建议 README / ROADMAP 文字（供 Lead 合并）

### README（内容构建器/CLI 概览处，接在上批护石/预设说明之后）

中文建议：

> 护甲与**原生武器**（`weapon`）支持 `--effects`/`--traits`（或批量 `effects`/`traits` 数组）绑定 RM 内容预设/模板：`effects` 字符串=preset 引用、`traits` 字符串=Auto（先 trait 预设再模板名），对象 `{template|preset, params?}` 亦可；同批跨 store 引用校验、外部 provider 透传。**原生武器绑定**因上游 `mhgu.weapon` 不接受 `effects`/`traits`（`WEAPON_FIELDS`/`native_batch`），由构建器经 `mhgu.native_rows({ weapons = { { weapon = <class>, equipments = { <row> } } } })` 生成原始 `weapons` 行（字段与 `mhgu.weapon` 行一致：`kire_type`→`sharpness_type`、`kire_level`→`sharpness_level`，`name`/`details` 按 `text()` 解析），并在 `mhgu.finalize()` 前内联复刻 `weapon_piece` claim/`content_meta`。带绑定的武器不是 `mhgu.weapon` 条目：`mhgu.weapon_entry`/`mhgu.get` 不认识、`mhgu: finalized: N weapon(s)` 不计入、**不能作为原生 `recipe` 的 `target`/`to`**（构建器报错；配方目标留在普通武器上）；混合批次中其 claim/meta 先于 finalize 内普通武器。**`item` 不支持 `effects`/`traits`**：后端 `runtime/gu/src/item/manifest.rs` `JsonItemEntry` 有 `deny_unknown_fields` 且无该字段、物品不是装备绑定目标，构建器给出明确错误（不硬造）。无绑定的 item/armor/weapon 静态输出不变。真实游戏内绑定效果未验收（离线 `rmod_check` 0/0 + 真实 `mhgu.lua` mock host；见 `docs/evidence/2026-12-30-content-item-weapon-bindings.md`）。

English suggestion:

> Armor and **native weapon** (`weapon`) rows accept `--effects`/`--traits` (or batch `effects`/`traits` arrays) binding RM content presets/templates: bare `effects` strings are preset references, bare `traits` strings use the Auto shorthand (trait preset first, then template), and `{template|preset, params?}` objects are also accepted; same-batch cross-store references are rejected and external providers pass through. Because upstream `mhgu.weapon` rejects/omits `effects`/`traits` (`WEAPON_FIELDS`/`native_batch`), bound native weapons are emitted as raw `weapons` rows via `mhgu.native_rows({ weapons = { { weapon = <class>, equipments = { <row> } } } })` (same fields as the `mhgu.weapon` row: `kire_type`→`sharpness_type`, `kire_level`→`sharpness_level`, `name`/`details` resolved like `text()`), with inline `weapon_piece` claim/`content_meta` replication before `mhgu.finalize()`. A bound weapon is not an `mhgu.weapon` entry: `mhgu.weapon_entry`/`mhgu.get` do not know it, `mhgu: finalized: N weapon(s)` does not count it, and it **cannot be a native `recipe` `target`/`to`** (the builder rejects that; keep recipe targets on plain weapon entries); its claim/meta run before plain weapons' finalize claims in mixed batches. **`item` bindings are not supported**: the GU `JsonItemEntry` manifest has `deny_unknown_fields` and no `effects`/`traits` fields, and items are not equipment targets, so the builder reports a schema-specific error instead of emitting invalid rows. Plain item/armor/weapon static output is unchanged. Real in-game binding behavior is not verified headlessly (`rmod_check` 0/0 + real `lib/mhgu.lua` mock host; see `docs/evidence/2026-12-30-content-item-weapon-bindings.md`).

### ROADMAP（M3 内容构建器条目）

中文建议：

> **内容构建器扩展 3（2026-12-30，已完成，离线验证）**：核实 GU 后端 schema 后，将 `effects`/`traits` 预设/模板绑定扩展到**原生武器**（`content new --type weapon --effects/--traits` 与批量 weapon 条目字段；因上游 `mhgu.weapon` 不接受 `effects`/`traits`，带绑定武器改为经 `mhgu.native_rows` 生成原始 `weapons` 行，字段与 `mhgu.weapon` 行一致，并内联复刻 `weapon_piece` claim/`content_meta`；跨 store/参数/嵌套深度校验与 armor 一致；被绑定的原始武器不可作为原生 `recipe` 的 `target`/`to`，构建器明确拒绝；`mhgu.weapon_entry`/`mhgu.get` 不认识、`finalized` 计数不含它；混合批次 claim/meta 顺序记录在文档/证据）；**`item` 绑定经核实不受后端支持**（`JsonItemEntry` `deny_unknown_fields` 且无 `effects`/`traits`、物品非 `EquipmentTarget`），构建器对 `item` 的 `--effects`/`--traits`/批量字段给出 schema 专属错误并写入 AUTHORING/TUTORIAL/证据，不硬造；无绑定的 item/armor/weapon 静态输出不变；既有 4 处旧断言按新行为更新（weapon 现支持、错误文案扩展）；新增 `tests/test_content_bindings.py` 24 tests（16 便携 + 8 真实 `rmod_check`/Lua 5.5.1 & LuaJIT mock host，含 claim 冲突、极简宿主、本地化、行等价性、混合 presets+weapon+armor+recipe），全量 **648 tests**（默认 40 skipped；设 `MHGUXX_RELINK` 时 0 skipped）；AUTHORING/TUTORIAL 更新 + `docs/evidence/2026-12-30-content-item-weapon-bindings.md`。**仍手写/未支持**：`item` 绑定（后端阻塞）、模板实现（自定义 effect/trait provider）、独立 `controller`、原生 `monster`、`gauge`/`commands`/Lua 回调、带 `obtain`/`smithy`/icon 的武器绑定；真实游戏内绑定/武器/护甲/预设行为待实机验收。**M3 剩余**：Workbench 单条内容表单纳入新类型与绑定字段；原生怪物（若未来可无头验证）；模板 provider 生态；实机验收清单。

### ROADMAP 测试计数行更新

> `make test`：默认 **648 tests**（原 624 + content-item/weapon-bindings 24；默认 40 skipped），设 `MHGUXX_RELINK` 时另跑真实 SDK/Lua 可选测试（**648 tests，0 skipped**）；`test_content_style` 33、`test_content_custom` 20、`test_content_metadata` 17、`test_content_amulet` 15、`test_content_presets` 21、`test_content_bindings` 24 等。

### 证据索引 / 相关文档

- 新增 [`docs/evidence/2026-12-30-content-item-weapon-bindings.md`](2026-12-30-content-item-weapon-bindings.md)（schema 核实、支持/不支持矩阵、行等价性/claim/meta 输出、错误输出、限制、中文 README/ROADMAP 建议）。
- 前序证据 [`docs/evidence/2026-12-30-content-amulet-presets.md`](2026-12-30-content-amulet-presets.md) 中“`item`/原生武器上的 `effects`/`traits` 不支持”的条目由本轮更新：原生武器已支持；`item` 仍不支持且确认是后端 schema 阻塞。

## 合并后跨平台 CI（提交 `1b204fd`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并 `feat/content-bindings` + `feat/dependency-graph` 后：`RM tools tests` run **`52753564572`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**648 tests**）；`RM Workbench build` run **`52753564594`** **ubuntu-latest + windows-latest 均 success**。
- 本地默认 648 tests OK（40 skipped）；设 `MHGUXX_RELINK` 时 648 OK（0 skipped）；真实 `rmod_check`/mock-host 见上文；临时仓库已删。
