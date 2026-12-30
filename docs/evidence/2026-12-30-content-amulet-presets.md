# 2026-12-30 内容构建器扩展 2：护石 bundle、RM 内容预设与护甲 `effects`/`traits` 绑定验证记录

分支：`feat/content-amulet`（基线 `main` = `6fb4799`，worktree `.work/content-amulet`；未修改 Relink、主 worktree 或其他 agent 的 worktree；未 push）。
日期：2026-12-30（Asia/Shanghai）。临时目录仅使用仓库 `.work/tmp`（`TMPDIR`/`RMTOOL_TEST_TMP`）。

## 结论摘要

| 能力 | 状态 | 验证 | 限制 / 前置条件 |
| --- | --- | --- | --- |
| **`amulet` 原生 `amulets` bundle** | **支持**（`content new --type amulet --amulet-file FILE`；批量 `{"type":"amulet","native":{...}}`） | 真实 `rmod_check` 0/0；真实 `lib/mhgu.lua` + Lua 5.5.1 & LuaJIT 2.1 mock host：`finalize()`、`REGISTERED={"amulets":{tiers,skill_pools,slot_pools}}`、`HOOKS=0`、无 claim/alloc/meta；`tests/test_content_amulet.py` 15 tests（12 便携 + 3 可选真实） | `tiers[].id` 11–255（0–10 内置保留；后端 `manifest.rs` `AmuletTierJson` 校验）、`name` 必填 plain 字符串、`details` 缺省回退 `name`、`price` u32、`rarity` u8；`skill_pools[]` 全 4 字段（`pool` 0–7、`skill_type` u16、`min/max_value` i8，构建器额外要求 `min<=max`）；`slot_pools[]` `pool` 0–3 + 恰好 4 个 `probs` 0–255 且和 ≤100；未知字段拒绝；多个批量 `amulet` 条目合并为一个 `amulets` 对象（`mhgu.lua` 每批仅一个），tier ID 同 bundle/合并后重复拒绝；无 `content_id`/元数据；**真实游戏内护石掷骰/UI/掉落未验收** |
| **RM 内容预设 `effect_preset` / `trait_preset`** | **支持**（`content new --type effect_preset|trait_preset`；批量同名字段） | 真实 `rmod_check` 0/0；真实 `lib/mhgu.lua` + Lua 5.5.1 & LuaJIT mock host：`REGISTERED={"effect_presets":{...},"trait_presets":{...}}`（含 `template`/`preset`/`params` 精确值）；`tests/test_content_presets.py` 21 tests（17 便携 + 4 可选真实） | 内容键即预设名（须小写 `namespace:path` ≤96 字节；`mhgu:` 保留）；`template` XOR `preset` 必填；`mhgu:*` 必须是该 store 的内置模板（effects 5 个 / traits 5 个，见下），未知 `mhgu:*` 与跨 store 名字拒绝；外部模板/预设名透传；`params` 必须非空对象（无 `null`/空对象；|v|≤4294967295；表嵌套 <16，按 `native_json`）；同批链最多 8 个预设、环/跨 store 引用拒绝；每 store 每批合并为一个 map；**预设只注册引用，不自动附加到装备，真实游戏内效果/特性行为未验收** |
| **护甲 `effects` / `traits` 绑定** | **支持**（`armor` 的 `--effects`/`--traits` 或批量 `effects`/`traits` 数组） | 真实 `rmod_check` 0/0；真实 Lua mock host：原生 `armor` 行含 `effects`/`traits`（字符串与 `{template,preset,params}` 对象），与 `effect_presets`/`trait_presets` 同批合并为一个 `mhgu.native_rows`；`ALLOCS=equipment:28672`、`META equipment`（既有 `mhgu.equipment` 元数据行为） | `effects` 字符串 = preset 引用（`BindingRef::Preset`；`mhgu:*` 需对象 `{template=...}` 或定义 `effect_preset`）；`traits` 字符串 = Auto 简写（先 trait 预设、再模板，可直接 `mhgu:bladescale`）；同批跨 store 引用拒绝；外部预设/模板透传；`--effects`/`--traits` 仅 `armor`（`item` 无绑定字段、`mhgu.weapon` 原生行不透传）；**真实游戏内绑定实例化/效果行为未验收**（后端在护甲表加载时 `resolve_with_templates` + `validate_and_compile_params`，失败仅 warning 丢弃该绑定） |
| 模板**实现**（自定义 effect/trait provider） | 不提供（仅引用） | 后端内置 `mhgu:*` 模板由 `manager.rs::install` 启动时注册；其他模板名需其他模组/原生代码 | 预设/绑定只存 `{template, preset, params}`；自定义 provider 需实现后端 `EffectTemplate`/`TraitTemplate` ABI，不在内容构建器范围 |
| `item` / 原生武器上的 `effects`/`traits` | 不支持（明确报错/手写） | 后端 `ArmorEquipmentJson` 有 `effects`/`traits`，`item/manifest.rs` 无该字段；`mhgu.weapon` 的 `WEAPON_FIELDS` 与 `native_batch` 不透传 | 需手写 `mhgu.native_rows({weapons=[...]})` 原始行或扩展武器 JSON；`--effects`/`--traits` 用于非 `armor` 类型直接报错 |
| 原生 `monster` 行 | 不支持（沿用明确报错） | 见下「原生 monster / 独立 controller 的精确阻塞点」 | 阻塞点未变：`Variant` 校验 + 资源/模板或动作图/控制器 + 资源文件；`tests/forge_rows.lua` 是“仅回放夹具，不含资源，不可安装为内容包”；无头环境无法运行 GU 后端 `apply_batch` |
| 独立 `controller` | 不提供（沿用） | `registry.rs::apply_batch`：`if !controllers.is_empty() { return Err("unbound controller".into()) }`；`mhgu.lua` 只从 `custom=true` + `controller="registered"` 生成绑定行 | 必须与同批、同 ID、同武器、同槽数的 `styles` 行绑定；由 `--custom --controller registered` 覆盖 |
| `gauge`/`commands`/Lua 回调/`weapon.smithy`/原生 `weapon_type` | 不支持（沿用） | 既有手写路径/预设 | 需要函数/回调/资源 |

## 字段/校验来源（只读核对，未修改 Relink）

- `sdk/runtime-mod/lib/mhgu.lua`：`native_rows`/`extra_rows`/`native_batch`（`amulets`/`effect_presets`/`trait_presets` 每批各只允许一个对象；其余数组追加）、`native_json`（数值 `math.abs <= 4294967295`、整数值输出 `%.0f`、表嵌套 `depth < 16`、空表编码为 `[]`、对象键排序）、`M.finalize`（先 `native_batch`，`register_content(batch)`）。
- `runtime/gu/src/equipment/manifest.rs`：`AmuletsSectionJson`/`AmuletTierJson`/`AmuletSkillJson`/`AmuletSlotJson`（`deny_unknown_fields`；tier `id` 11..=255、`price: u32`、`rarity: u8`、`name`/`details: JsonText`；skill `pool < 8`、`skill_type: u16`、`min_value`/`max_value: i8`；slot `pool < 4`、`probs: [u8; 4]` 且和 ≤100）；`EffectPresetJson`/`EffectBindingJson`、`validate_effect_identifier`（1..127 字节、无 NUL）、`compile_effect_ref_and_params`（`template` XOR `preset`、`params` 必须对象）、`compile_binding_list`（effects 字符串→`BindingRef::Preset`；traits 字符串→`BindingRef::Auto`）、`prepare`（批级预设合并/重名）、`parse_armor_equipment_entry`（`ArmorEquipmentJson.effects/traits` → `compile_effect_bindings`/`compile_trait_bindings`）。
- `runtime/gu/src/equipment/scanner.rs`：`validate_extras`（重复 amulet tier / 预设名拒绝）、`commit_extras`（`register_preset`、`register_amulet_tier_parsed`/`skill`/`slot`）。
- `runtime/gu/src/equipment/schema.rs`：`BindingRef::{Template,Preset,Auto}`、`PresetStore::resolve_with_templates`（`MAX_PRESET_DEPTH = 8`、环检测、params 合并 base→derived，`null` 删除键）、`validate_and_compile_params`（参数 schema/范围，实例化时校验）。
- `runtime/gu/bindings/src/amulet.rs`：`NATIVE_AMULET_TIER_COUNT = 11`、`AMULET_SKILL_POOLS = 8`、`AMULET_SLOT_POOLS = 4`；`AmuletTierRegistration` 写入 `index/price/rarity` + 文本。
- `runtime/gu/src/equipment/{effects,traits}/builtin.rs` + `manager.rs::install`：内置模板名单（effects：`mhgu:draw_group`、`mhgu:material_anim`、`mhgu:bone_gimmick`、`mhgu:sound_bank`、`mhgu:particle`；traits：`mhgu:bladescale`、`mhgu:evade_reload`、`mhgu:chaotic_affinity`、`mhgu:deviant_gauge`、`mhgu:enhanced_close_coating`）；`bindings.rs::validate_template_descriptor` 拒绝非内置 `mhgu:*` 模板名；`flush_pending` 对缺失 provider/参数错误的绑定只 warning 丢弃。
- `runtime/gu/src/registry.rs`：`Batch` 15 个根字段（`deny_unknown_fields`）、`apply_batch` 的 `has_extras`/`validate_extras`/`commit_extras`、`controllers` 绑定/`unbound controller`、`Variant`/`Note` 校验。
- 示例/夹具：`tests/forge_rows.lua`（`amulets`/`effect_presets`/`trait_presets` 夹具；`armor` 行未示例绑定，`ArmorEquipmentJson` 为后端来源）、`docs/RUNTIME-MODS-API.md` §5.3.8（15 根字段、`amulets`、预设、`weapons`/`armor` 行说明）。

## 实际验证命令与结果

环境：`MHGUXX_RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`；`TMPDIR`/`RMTOOL_TEST_TMP=/home/elite/Projects/MHGUXX-RM-Tools/.work/tmp`；`lua` = Lua 5.5.1；`luajit` = LuaJIT 2.1.1795877850。

### 1. 新增测试（便携 + 可选真实）

```sh
# 默认（不设 MHGUXX_RELINK；真实 SDK/Lua 可选测试跳过）
env -u MHGUXX_RELINK -u RMTOOL_TEST_REAL_RELINK python3 -m unittest tests.test_content_amulet tests.test_content_presets
# Ran 36 tests in 3.075s — OK (skipped=7)

# 设置 MHGUXX_RELINK（真实 rmod_check + Lua 5.5.1 & LuaJIT mock host 全部运行）
MHGUXX_RELINK=... python3 -m unittest tests.test_content_amulet tests.test_content_presets
# Ran 36 tests in 3.643s — OK
```

- `tests/test_content_amulet.py`：15 tests = 12 便携 + 3 可选真实（`RealAmuletCheckTest` 1：真实 `rmod_check` 单条/合并批量；`RealAmuletLuaTest` 2：单 bundle 与多条目合并的 `REGISTERED` 精确 JSON、`HOOKS=0`、无 claim/alloc/meta）。便携覆盖：`declaration`/`main.lua` 精确形状、默认值与部分 section、tier/skill/slot 各层范围/必填/未知字段/重复 ID/`min<=max`/`probs` 长度与和、`--id`/`--name`/`--description`/`--meta` 拒绝、CLI `--amulet-file` 成功/错误 exit 2 不落盘、批量合并与 `--json` 报告、重复 tier ID/`content_key`、`README.md` 内容、`--help`。
- `tests/test_content_presets.py`：21 tests = 17 便携 + 4 可选真实（`RealPresetCheckTest` 1：真实 `rmod_check` 覆盖单预设/链/护甲绑定/批量/详细对象绑定；`RealPresetLuaTest` 3：预设-only 批量、护甲+预设、详细绑定对象的 `REGISTERED`/`ALLOCS`/`META` 精确断言）。便携覆盖：`template` XOR `preset`、标识符 1–127 字节/UTF-8、内置 `mhgu:*` 名单/跨 store、`mhgu:` 预设名保留、`params` 非对象/空对象/`null`/空嵌套对象/数值范围/表嵌套深度 13 接受 14 拒绝（对齐 `native_json` `<16`）、链 8 接受/9 拒绝、自环/多节点环、同批跨 store 引用（预设链与护甲绑定）、外部预设/模板透传、同 store 重名/`content_key` 重复、护甲绑定字符串/对象/错误、批量条目字段错误、CLI 成功/错误、`--json` 报告、`README.md`、`--help`。
- 原有 588 tests 全部保留通过（未修改任何既有测试文件）；全量 **624 tests**（588 + 36）。

### 2. 真实 `rmod_check`（上游 `sdk/runtime-mod/rmod_check.py`）

`tests/test_content_amulet.py::RealAmuletCheckTest`、`tests/test_content_presets.py::RealPresetCheckTest` 以及 CLI 教程命令均调用真实 `rmod_check.py` 并断言 `0 error(s), 0 warning(s)`。实际输出（摘录）：

```text
.work/tmp/evidence-out/ev-amulet: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
.work/tmp/evidence-out/batch/ev-amulet-merged: 0 error(s), 0 warning(s)
.work/tmp/evidence-out/batch2/ev-preset-kit: 0 error(s), 0 warning(s)
.work/tmp/evidence-out/batch3/ev-detailed: 0 error(s), 0 warning(s)
```

### 3. 真实 `lib/mhgu.lua` + mock host（Lua 5.5.1 与 LuaJIT）

生成模组由 `test_content_amulet.py`/`test_content_presets.py` 的 mock host 执行：加载模组自带真实 `lib/{mhgu,content,registry}.lua`，`rm.register_content` 捕获原生批次 JSON 并解析为 Python dict 精确断言。实际输出（摘录；两个解释器一致）：

- 单 `amulet` bundle（`ev-amulet`）：

```text
-- lua rc=0 / luajit rc=0
HARNESS_OK
REGISTERED={"amulets":{"skill_pools":[{"max_value":10,"min_value":3,"pool":7,"skill_type":42}],"slot_pools":[{"pool":3,"probs":[10,30,40,20]}],"tiers":[{"details":"Tier","id":15,"name":"Test","price":7777,"rarity":10}]}}
HOOKS=0
CLAIMS=
ALLOCS=
HARNESS_LOG info: mhgu: finalized: 0 weapon(s), 0 weapon_type(s), 0 style(s), 0 setting(s), 0 hud(s), 0 metadata entries
```

- 批量两条 `amulet` 合并（`ev-amulet-merged`，一条默认键 `kit:amulet/1`、一条显式 `ev:second`）：`REGISTERED` 为单个 `amulets` 对象，`tiers=[id 15, id 16]`、`skill_pools=[pool 7, pool 0]`、`slot_pools=[pool 3]`；`HOOKS=0`、无 claim/alloc。生成 `main.lua` 只有一个 `mhgu.native_rows({` 调用。

- 预设 + 护甲绑定批量（`ev-preset-kit`；`effect_preset ev:spark`、`trait_preset ev:base`/`ev:boost`、`armor 1401 effects=["ev:spark"] traits=["ev:boost","mhgu:evade_reload"]`）：

```text
REGISTERED={"armor":[{"blade_wearable":true,"details":"Bound Helm","effects":["ev:spark"],"female_wearable":true,"gunner_wearable":true,"id":1401,"levels":[{"defense":12}],"male_wearable":true,"model_id":1,"name":"Bound Helm","part":0,"price":180,"shop":true,"traits":["ev:boost","mhgu:evade_reload"]}],"effect_presets":{"ev:spark":{"params":{"color":[1,0.5],"count":4,"enabled":true},"template":"mhgu:particle"}},"trait_presets":{"ev:base":{"template":"mhgu:bladescale"},"ev:boost":{"params":{"restore":8},"preset":"ev:base"}}}
HOOKS=0
CLAIMS=
ALLOCS=equipment:28672
META1=equipment|28672|{"id":"ev-preset-kit:armor/1401/0","name":"Bound Helm","kind":"equipment","content_id":28672}
```

- 详细对象绑定（`ev-detailed`；`effects=[{template:"mhgu:particle",params:{count:2}},{preset:"ev:fx"}]`、`traits=[{template:"mhgu:bladescale",params:{restore:9}},{preset:"ev:boost"}]`）：`REGISTERED.armor[0].effects/traits` 保留对象形状（`{"params":{"count":2},"template":"mhgu:particle"}` 等）；`ALLOCS=equipment:28672`。`content new` 的 `--effects`/`--traits` 只接受逗号分隔名字（复杂对象用批量/手写）。

- 预设-only 批量：`REGISTERED` 仅含 `effect_presets`/`trait_presets`，`HOOKS=0`、无 claim/alloc/meta（`tests/test_content_presets.py::RealPresetLuaTest::test_real_lua_preset_only_batch`）。

### 4. 全量测试与卫生检查

```sh
# 默认（不设 MHGUXX_RELINK；真实 SDK/Lua 可选测试跳过）
env -u MHGUXX_RELINK -u RMTOOL_TEST_REAL_RELINK python3 -m unittest discover -s tests
# Ran 624 tests in 53.121s — OK (skipped=32)

# 设置 MHGUXX_RELINK（真实 SDK + Lua/LuaJIT 可选测试运行）
MHGUXX_RELINK=... python3 -m unittest discover -s tests
# Ran 624 tests in 56.509s — OK

git diff --check   # 干净（无输出）
```

- 默认 skipped=32 = 既有 25 + 新增 7（`test_content_amulet.py` 3 个真实测试 + `test_content_presets.py` 4 个真实测试）；设 `MHGUXX_RELINK` 后全量 624 tests、0 skipped。
- 构建器新增/修改后既有 588 tests 全绿（含 `test_content_custom.py`、`test_content_metadata.py`、`test_content_style.py`、`test_content_extra.py`、`test_batch_style.py`、`test_batch.py`、`test_rmtool.py` 等）。

### 5. 教程命令实际输出

```text
created .work/tutorial/rmtool-out/demo-amulet (amulet native bundle content mod; key=demo-amulet:amulet, tiers=1, skill pools=1, slot pools=1)
created .work/tutorial/rmtool-out/demo-preset (trait_preset preset content mod; name=demo:boost, template=mhgu:bladescale)
created .work/tutorial/rmtool-out/demo-armor (armor content mod; key=demo-armor:armor, native id=1401)
```

批量 `preset-kit.json` 的 `--json` 报告 `entries`：`[{"type":"effect_preset","id":null,"content_key":"preset-kit:spark","mode":"native"}, {"type":"trait_preset","id":null,"content_key":"preset-kit:base","mode":"native"}, {"type":"trait_preset","id":null,"content_key":"preset-kit:boost","mode":"native"}, {"type":"armor","id":1401,"content_key":"preset-kit:armor/1401/0","part":0}]`，`ok=true`，`rmod_check` 0/0；`README.md` 的 `Registrations` 列出 3 个预设及护甲绑定数量。

## 未运行 / 不能声称的验证

- **未编译/运行 Relink GU 后端 Rust 校验器**：`runtime/gu` 是面向 ARM 的 guest 二进制（`runtime/gu/Cargo.toml`、`build.rs` 链接 `layout.ld` 并 `--oformat=binary`、`src/main.rs`；`equipment/manifest.rs`/`schema.rs`/`registry.rs` 无 `#[cfg(test)]` 单元测试、无宿主可执行 target），本轮未修改 Relink，也未在 Relink worktree 写构建产物。因此本记录**不声称**已执行 `manifest::prepare`/`apply_batch`；只声称：生成器输出与 Relink 源校验器/结构体/夹具一致；真实 `rmod_check` 0/0；真实 `lib/mhgu.lua` + mock host 的 `finalize()`/原生 JSON 通过。若后续要补后端级验证，需要在 Relink 侧增加宿主可运行的 JSON 校验测试（本轮按约束未改 Relink）。
- **未在真实游戏（GU 1.4.0 / Android）运行**：护石 tier/池追加后的掷骰与 UI、护甲 `effects`/`traits` 的实例化与视觉/战斗效果、跨模组提供者加载顺序、`effect_presets`/`trait_presets` 在存档/联机中的行为均待实机；README/证据把状态标为“离线回放验证、待实机”。先备份存档并查看 `log.txt` 的 `[rm] register_content <id>: registered (rc=0)` 与 `[gu]` 绑定/注册告警。
- **模板参数 schema/范围未在构建器内校验**：`params` 只按 JSON 形状与 `native_json` 限制预检；具体字段类型/范围由后端 `validate_and_compile_params` 在装备绑定实例化时检查（错误只丢弃该绑定并 warning，不失败批次）。内置 `mhgu:*` 的 schema 以 `runtime/gu/src/equipment/{effects,traits}/builtin.rs` 为准。
- **预设链跨模组静态不可判定**：同批链/环/深度 8/跨 store 已静态校验；指向其他模组的预设或模板名透传，运行时缺失 provider 表现为绑定 pending/最终 warning 丢弃；构建器无法验证其他模组是否存在。
- **`rmod_check` 是静态检查**：不执行 Lua、不验证原生注册上限/运行时冲突；构建器把 `mhgu.lua`/后端可静态判定的规则前置到 Python，运行时资源与跨 mod/存档 ID 冲突仍需作者与实机验证。
- **护石 `name`/`details` 无多语言**：构建器输出 plain string（后端 `JsonText` 支持本地化映射，但 `mhgu.native_rows` 原样传 Lua 表；需要原生多语言映射时手写 `mhgu.native_rows`）。
- **未新增 `rmtool explain` 主题**：本轮没有新增 `rmod_check` 错误类型（构建器错误均为 exit 2 的 `ContentError`）；既有 explain 主题未改。

## 原生 `monster` / 独立 `controller` 的精确阻塞点（未实现，不伪造）

- **原生 `monster`**：
  - `runtime/gu/src/registry.rs` `Batch.monsters: Vec<Variant>`；`Variant` 字段含 `id`、可选 `template`/`resource_template`/`actor`、`resources`（`slot + path`，槽 0 主模型）、`atlas` 0..195 或 `texture {code>=197,path}`、`behavior`、`controller` 动作图、`ai`、`hooks`/`hook_options`、`note`（danger ≤8、family <14、description 非空等）、`ailments`、`bgm`、`inherit_row` 等；`apply_batch` 逐项校验：`controller` 与 `template`/`behavior` 互斥、独立物种必需 `resources` 槽 0（或 `resource_template`/`controller`）、`controller.validate(present, ...)`/`validate_field`/`add_rewards`、`species::registered`/`has_room`、`Note::valid`、奖励表容量等（`runtime/gu/src/registry.rs` 约 690–790、840–885 行）。
  - 资源/行为依赖：主模型、图标、BGM、动作图/EMC/行为脚本或 `resources` 路径必须由作者提供且存在；`tests/forge_rows.lua` 顶部明确为 “Replay-only rows. No map, quest or TEX assets are included; do not install as a content pack.”；`docs/RUNTIME-MODS-MONSTERS.md` 的最小动作图/资源槽/回调说明表明这不是单行 JSON 即可验证的内容。
  - 无头验证缺口：上述校验只在 ARM guest 的 `apply_batch` 中执行（host mock `register_content` 只捕获 JSON）；构建器无法在无游戏数据环境下验证资源存在性、物种注册/房间/奖励表容量或动作图有效性。因此 `--type monster --native` / 批量 `native` 继续明确拒绝并指向 `docs/RUNTIME-MODS-MONSTERS.md`、`tests/forge_rows.lua`、`tests/lua_monster_mod.lua`；只生成 `mhgu.monster` 元数据。
- **独立 `controller`**：
  - `runtime/gu/src/registry.rs::apply_batch`：`controllers` 先按 `c.id` 判重；`styles` 中 `controller == "registered"` 的行按同 ID 取走对应 controller，并校验 `(weapon, art_slots)` 一致；随后 `if !controllers.is_empty() { return Err("unbound controller".into()) }`（约 617–649 行）。即顶层 `controllers` 行**只能**作为同批 `styles` 行的本地控制器绑定存在。
  - `mhgu.lua` 只在 `custom=true` + `controller="registered"` 时同时生成 `controllers` 行；`--controller registered` 已覆盖该场景。不存在可独立提交且有意义的 controller 构建器；`--type controller` 不在 `BUILDER_TYPES` 中。

## 修改文件

- `rmtool/content.py`：
  - 新类型常量：`AMULET_TYPE`、`PRESET_TYPES`、`NATIVE_BUNDLE_TYPES`、`BUILDER_TYPES` 扩展；amulet/preset/builtin 模板/`native_json` 限制常量。
  - 校验/生成：`_binding_identifier`、`_check_template_reference`、`_check_preset_reference`、`_native_json_value`、`_normalize_params`、`_normalize_bindings`、`_normalize_preset_binding`、`_normalize_amulet_bundle`、`_native_rows_lua`、`_preset_chain_errors`、`validate_native_bundle`；`declaration()` 新类型分支与 armor `effects`/`traits`；`write_mod` 合并 `native_rows`（单次 `mhgu.native_rows`）、README/header/库存；`_build_readme` 新分支与限制说明；`create_content_mod` 新参数/输出。
  - 固化规则：amulet tier 11–255 / price u32 / rarity u8 / `details` 回退 `name` / skill 全字段 + `min<=max` / slot 4 probs 和 ≤100 / 未知字段/重复 tier；preset 名=内容键（`mhgu:` 保留）、`template` XOR `preset`、内置 `mhgu:*` 名单与 store 匹配、`params` 非空对象/无 null/空对象/±4294967295/深度 <16、链 8/环/跨 store；armor 绑定字符串/对象、`effects` preset-only、`traits` Auto、同批跨 store 拒绝、外部提供者透传。
- `rmtool/batch.py`：`armor` 增加 `effects`/`traits` 字段校验；新类型 `_amulet_entry`/`_preset_entry`/`_bundle_key`；默认键 `<mod>:<type>/<n>`；`read_spec` 计数与 `validate_native_bundle` 跨条目/跨 store 校验；`--help` 文档更新。
- `rmtool/cli.py`：`content new` 新增 `--amulet-file`、`--template`、`--preset`、`--params`、`--effects`、`--traits`；`--type` 帮助/校验、`--id`/`--name`/`--meta`/`--native` 对 amulet/preset 的明确错误；`--effects`/`--traits` 仅 armor；`_parse_name_list`；`create_content_mod` 参数转发。
- `tests/test_content_amulet.py`（新，15 tests）、`tests/test_content_presets.py`（新，21 tests）。
- `docs/AUTHORING.md`：批量字段表新增 `amulet`/`effect_preset`/`trait_preset` 与 armor 绑定；默认键说明；新增「护石与 RM 内容预设」章节（字段/范围/限制/CLI/批量/验证/未支持矩阵）；更新“其它明确不在构建器范围的能力”。
- `docs/TUTORIAL.md`：第 2 步新增护石/预设/护甲绑定实测命令、输出与边界；更新第 12 节内容构建器范围与证据引用；英文摘要补充新类型与离线验证状态。
- 未改 `README.md` / `docs/ROADMAP.md`（建议文字见下，由 Lead 合并）。

## 建议 README / ROADMAP 文字（供 Lead 合并）

### README（内容构建器/CLI 概览处）

中文建议：

> `rmtool content new` 现支持 `item`/`armor`/`weapon`、静态 `style` 与 **`custom=true` 原生风格**、`quest`/`map`/`monster`/`recipe`（默认仅元数据；`map`/`quest` 支持 `--native`；`recipe` 原生行仅批量且需同批原生武器；原生 `monster` 不支持），以及 **`amulet` 原生 bundle**（`--type amulet --amulet-file FILE`；`tiers`/`skill_pools`/`slot_pools`，tier ID 11–255、skill pool 0–7、slot pool 0–3 且 4 个 `probs` 和 ≤100）与 **RM 内容预设** `effect_preset`/`trait_preset`（内容键即预设名；`template` XOR `preset`；`mhgu:*` 内置模板校验；`params` 按 `mhgu.lua` `native_json` 限制；同批链≤8/无环/不跨 store）。护甲 `armor` 支持 `--effects`/`--traits`（或批量 `effects`/`traits` 数组）绑定预设/模板（`effects` 字符串=preset 引用，`traits` 字符串=Auto：先 trait 预设再模板）；多个 `amulet`/预设条目在批量中合并为一次 `mhgu.native_rows` 调用。`content batch` 支持全部这些 `type` 与字段。模板实现（自定义 effect/trait provider）、`item`/原生武器上的 `effects`/`traits`、独立 `controller`、原生 `monster` 行、`gauge`/`commands`/Lua 回调仍手写。`amulet`/预设/护甲绑定、`custom=true` 与原生 quest/map/recipe 的真实游戏内行为未验收（离线 `rmod_check` 0/0 + 真实 `mhgu.lua` mock host 验证；见 `docs/evidence/2026-12-30-content-amulet-presets.md` 与 `docs/evidence/2026-12-30-content-builders.md`）。`rmtool preset ...` 是代码片段库，与 RM 内容预设无关。

English suggestion:

> `rmtool content new` now builds `item`/`armor`/`weapon`, static and `custom=true` native `style`, metadata-only `quest`/`map`/`monster`/`recipe` (native `map`/`quest` rows; batch-only native `recipe` rows needing a native weapon; native `monster` rows unsupported), **native `amulet` bundles** (`--type amulet --amulet-file FILE`: `tiers`/`skill_pools`/`slot_pools`; tier ID 11–255, skill pool 0–7, slot pool 0–3 with four `probs` summing to ≤100), and **RM content presets** `effect_preset`/`trait_preset` (content key = preset name; `template` xor `preset`; `mhgu:*` builtin template checks; `params` within `mhgu.lua` `native_json` limits; same-store chains up to 8, no cycles/cross-store refs). Armor accepts `--effects`/`--traits` (or batch `effects`/`traits` arrays) binding presets/templates (`effects` strings are preset refs; `traits` strings use the Auto shorthand: trait preset first, then template). Multiple `amulet`/preset entries in one batch are merged into one `mhgu.native_rows` call. Template implementations, `item`/native-weapon `effects`/`traits`, standalone `controller`, native `monster` rows, `gauge`/`commands`/Lua callbacks remain hand-written. `amulet`/preset/armor-binding behavior is **offline-verified only** (`rmod_check` 0/0 + real `lib/mhgu.lua` mock host; see `docs/evidence/2026-12-30-content-amulet-presets.md` and `docs/evidence/2026-12-30-content-builders.md`); real in-game acceptance is pending. `rmtool preset` is a snippet library, unrelated to RM content presets.

### ROADMAP（M3 内容构建器条目）

中文建议：

> **内容构建器扩展 2（2026-12-30，已完成，离线验证）**：新增 `amulet` 原生 `amulets` bundle 构建器（`content new --type amulet --amulet-file FILE` / 批量 `native:{tiers?,skill_pools?,slot_pools?}`；tier ID 11–255、price u32、rarity u8、name/details、skill pool 0–7 全字段 + `min<=max`、slot pool 0–3 + 4 个 `probs` 和 ≤100；多条目合并为一个 `amulets` 对象；tier 重复/未知字段/元数据/名称拒绝）；新增 RM 内容预设 `effect_preset`/`trait_preset`（内容键即预设名；`template` XOR `preset`；内置 `mhgu:*` 模板名单与 store 匹配；`params` 按 `native_json` 限制；同批链≤8/无环/不跨 store；自定义 provider 透传）；`armor` 新增 `effects`/`traits` 绑定（字符串 preset/Auto 语义 + 批量 `{template,preset,params}` 对象；同批跨 store 校验）；`content new` 新增 `--amulet-file`/`--template`/`--preset`/`--params`/`--effects`/`--traits`；`content batch` 支持全部新类型/字段与 `--json` 报告；AUTHORING/TUTORIAL 更新 + `docs/evidence/2026-12-30-content-amulet-presets.md`；新增 **36 tests**（`test_content_amulet.py` 15、`test_content_presets.py` 21；含真实 `rmod_check` 与 Lua 5.5.1/LuaJIT mock-host 测试），全量 **624 tests**（默认 32 skipped；设 `MHGUXX_RELINK` 时 0 skipped）。**仍手写/未支持**：模板实现（自定义 effect/trait provider）、`item`/原生武器上的 `effects`/`traits`、独立 `controller`（后端拒绝未绑定）、原生 `monster`（阻塞点见证据）、`gauge`/`commands`/Lua 回调、原生 `quest.intro`/`icons`；护石/预设/护甲绑定与既有的 `custom=true`/原生 quest/map/recipe 真实游戏内行为仍待实机验收。**M3 剩余**：Workbench 单条内容表单纳入 amulet/预设等新类型（当前仍只覆盖 item/armor/weapon）；原生怪物（若未来有可无头验证的最小 schema）；模板 provider 生态；实机验收清单。

### ROADMAP 测试计数行更新

> `make test`：默认 **624 tests**（原 588 + content-amulet/presets 36；默认 32 skipped），设 `MHGUXX_RELINK` 时另跑真实 SDK/Lua 可选测试（**624 tests，0 skipped**）；`test_content_style` 33、`test_content_custom` 20、`test_content_metadata` 17、`test_content_amulet` 15、`test_content_presets` 21 等。

### 证据索引 / 相关文档

- 新增 [`docs/evidence/2026-12-30-content-amulet-presets.md`](2026-12-30-content-amulet-presets.md)（支持/不支持矩阵、精确字段来源、真实 `rmod_check`/Lua 输出、限制、`monster`/`controller` 阻塞点、推荐 README/ROADMAP 文字）。
- 前序证据 [`docs/evidence/2026-12-30-content-builders.md`](2026-12-30-content-builders.md) 中 `amulet`/预设“不提供”的条目由本轮更新；其余（`custom=true`、原生 quest/map/recipe、原生 monster 拒绝、controller）结论仍有效。

## 合并后跨平台 CI（提交 `8938211`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并 `feat/content-amulet` + `feat/source-editor` 后：`RM tools tests` run **`52742769824`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**624 tests**）；`RM Workbench build` run **`52742769900`** **ubuntu-latest + windows-latest 均 success**。
- 本地默认 624 tests OK（32 skipped）；设 `MHGUXX_RELINK` 624 OK（0 skipped）；真实 `rmod_check`/`mhgu.lua` mock-host 结果见上文；临时仓库已删。
