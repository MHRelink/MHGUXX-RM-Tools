# 模组创作指南 · Authoring guide

从[根目录示例](../README.md#从示例开始--start-with-an-example)开始。命令行用 `python -m rmtool`，也可以安装项目后用 `rmtool`。所有命令都可以在 Windows 和 Linux 的同一套源码上使用。请只选择可信的 Relink SDK，SDK 工具会运行 Python 代码。

Start with the [README](../README.md). Run `python -m rmtool` from the repository or use the installed `rmtool` entry point. Choose a trusted Relink SDK. The SDK tools execute Python code.

## 模板 · Templates

`templates --json` 读取当前 SDK 的模板文件清单。`available` 说明需要的文件是否齐全，`missing` 给出缺失路径。选择模板后使用 `new ID --template NAME --dest DIR`。生成 Native 或 WASM 脚手架后仍需相应编译环境。常用起点包括 `lua-f1`（设置与翻译）、`lua-ui`（面板）和 `lua-events`（事件）。

当前模板共 **17 个**：14 个上游/示例模板（`lua`、`lua-hello`、`native`、`native-c`、`wasm`、`wasm-c`、`lua-f1`、`lua-f1-page`、`lua-ui`、`lua-events`、`lua-hit-logger`、`lua-content`、`lua-weapon`、`wasm-rust`）加 3 个**本地模板**（`lua-provider`、`lua-consumer`、`lua-controller`）。本地模板由 `rmtool` 自身生成（不复制上游示例文件）：`templates --json` 中 `sources: []`、`missing: []`、`available: true`；`rmtool new --template` 的 choices/help、`templates` 人类输出（`[ready (local)]`）和 `rmtool preset templates` 画廊都列出它们。`templates --kind lua|native|wasm` 仍按后端过滤。

### 依赖 provider / consumer 模板 · Dependency provider & consumer

`lua-provider` 演示 `[mod] provides = rm-example-lib`：最小 Lua 库模组，`main.lua` 用 `rm.shared_set('rm-example-lib.api', ...)` 发布一个 JSON 记录并 `rm.log`；`lua-consumer` 演示 `[dependencies] rm-example-lib = >=1.0.0`：最小消费者，读取该 shared key（`rm.shared_get`），若提供者尚未发布则通过 `host.frame` 最多轮询 60 帧。两个模板都带 `locales/en.ini`、`locales/zh.ini`、README，`rmtool new` 自动运行 `rmod_check`。

**别名语义**：`provides` 是加载顺序/版本契约，不是模块加载器或包管理器；`[dependencies]` 命中别名时解析为所有声明该别名的同级提供者（精确 mod id 优先）。消费方通过 shared key、事件或你们约定的 hook 契约访问提供者 API；别名本身不共享 Lua 代码。`[load_order]` 对 required 别名依赖不是必需（依赖边已保证顺序）。改名时同步修改 provider 的 `provides` 与 consumer 的 `[dependencies]`；改契约时同时提升 provider `version` 与 consumer 范围。`rm-example-lib` 是固定别名，provider/consumer 的 `MOD_ID` 不能等于它（`new` 会在写文件前报错）；其它 mod id 可自由使用。

**校验与预期结果**（真实 Relink 检出）：

- provider 单独：`rmod_check` **0 error / 0 warning**。
- provider + consumer 作为兄弟：两者均 **0 error / 0 warning**（`rmod_check` 与 `rmtool check` 一致）；`rmtool deps <mods-dir> --json`：`ok=true`、`aliases={"rm-example-lib": ["<provider-id>"]}`、`order=["<provider-id>", "<consumer-id>"]`、无 warnings/issues，别名边带 `alias:true` 与 `providers:[{id,version}]`；`rmtool load-plan <mods-dir> --json`：`ok=true`、`problems=[]`、`advisories=[]`、两者 `status=ready`、顺序 provider → consumer。
- consumer 单独（无 provider 兄弟）：`rmtool new` 仍 **rc 0**（`rmod_check` 输出 `0 error(s), 1 warning(s)`）；直接 `rmod_check` 为 **0 error / 1 warning**（`required dependency 'rm-example-lib' is not in a sibling mod folder ...`）；`rmtool deps` **exit 1**（`missing-dependency` error，`order` 仅 consumer）；`rmtool load-plan` **exit 1**（`problems` 为 `"<consumer-id>: required rm-example-lib >=1.0.0: missing"`、`order=[]`）；运行时加载器拒绝加载该消费者。这是预期行为：安装/生成 provider 或把两者放在同一目录即可。

```sh
python3 -B -m rmtool new my-lib --template lua-provider --dest runtime_mods --relink "$RELINK"
python3 -B -m rmtool new my-addon --template lua-consumer --dest runtime_mods --relink "$RELINK"
python3 -B -m rmtool check runtime_mods/my-lib runtime_mods/my-addon --relink "$RELINK"
python3 -B -m rmtool deps runtime_mods --json
python3 -B -m rmtool load-plan runtime_mods --json
```

**范围**：这里的 provider 是**启动/依赖 provider**（`provides` 别名 + shared key 示例）。RM 内容模板实现（`effect_presets` / `trait_presets` 的自定义 template 提供者）仍需在自有 Lua/C/WASM 模组中手写，本地模板不生成内容模板提供者；`provides` 也不注册任何内容、风格或怪物。

### 独立 controller 模板 · Independent controller template

`lua-controller` 生成一个可运行的 **RM 通用控制器 V1** Lua 模组：`rm.register_controller_v1(update, hud, monster_hook)`（每个模组初始化期最多注册一次，任一回调可为 `nil`，至少一个非空；成功返回 `true`，失败返回 `nil, err`）。骨架包含 `update(dt)` 累计时间、`hud(width, height, menu_open)` 在菜单关闭时调用 `rm.hud_text` 显示计数，以及 `monster_hook(event)`（`rm.HOOK_TICK` 本地 tick 计数；默认 `return nil` 委托）。可选订阅（`monster_overrides` 的 `hooks=[5]`）以注释给出，取消注释后仍通过 `rmod_check 0/0`；未订阅时 `monster_hook` 不会收到事件，`update`/`hud` 仍正常运行。

**生命周期**：仅在初始化期注册；无内容批次时初始化成功即激活；有批次时须**全部批次成功**才激活（失败批次/注册失败不激活、不会获得回调）；无热卸载；每个模组最多一个控制器；回调不得阻塞或重入，Lua 错误计入模组错误预算；只有 `monster_hook` 内可调用 `rm.monster_op_v1`（`update`/HUD 不可）。事件返回值：Lua 返回 `nil` 委托，返回 1..4 个 u32 决定；**返回 0 不是委托**。

**独立 controller vs 原生 v17 / WASM**：Lua 模板使用通用控制器 V1；Native 通过 `rm_native_lookup(api, "rm_native_register_controller_v1")` 取独立导出并填写 `RmControllerV1`（`size=sizeof spec, version=1, user, update, hud, monster`，`runtime/mod_native_content.h`；`RmHostApi` v17 布局/992B 不变）；WASM 调用 `rm_register_controller_v1(flags, exchange)` 并导出 `rmod_update_v1`/`rmod_hud_v1`/`rmod_monster_hook_v1`。`rmtool preset show controller-v1-lua` 提供同一份可复制片段与 lifecycle/边界说明。

**验证**：真实 `rmod_check` 0/0；真实 `rmod_check` 对取消注释订阅的副本仍 0/0；真实 Lua 解释器 mock host（本机实测 Lua 5.5.1 与 LuaJIT 2.1）加载生成 `main.lua`，断言三个回调注册、`update` 累计、`hud` 仅在 `menu_open=false` 绘制、`monster_hook` 对 `HOOK_TICK` 返回 `nil` 并计数；`tests/test_provider_controller_templates.py` 覆盖。**未在真实游戏内验证**（无头仅验证注册/派发契约）。

**边界**：`lua-controller` 只生成**控制器侧**——不创建物种、模型/动作图、命中数据、任务出生或 `monsters[]` 批次。**原生 monster 仍不支持/需手写**：可玩自定义怪物需要自备 GU 资源（资源槽 0/4/30/32/33/34 等、动作库/命中/受击数据）与手写 `monsters[]` / `monster_overrides[]` 批次；`rmtool content` 不生成原生 monster 行，也没有原生 monster 内容构建器，且无头环境无法验证可玩怪物（见 `docs/RUNTIME-MODS-MONSTERS.md` 与下文「其它明确不在构建器范围」）。`lua-controller` 不是 `effect_presets`/`trait_presets` 的提供者，也不生成原生风格/武器内容。

```sh
python3 -B -m rmtool new my-ctrl --template lua-controller --dest runtime_mods --relink "$RELINK"
python3 -B -m rmtool check runtime_mods/my-ctrl --relink "$RELINK"
python3 -B -m rmtool preset show controller-v1-lua --var mod_id=my-ctrl
```

### English summary

`templates` shows 17 starters: 14 upstream/example templates plus 3 local ones (`lua-provider`, `lua-consumer`, `lua-controller`) generated from `rmtool` itself (`sources: []`, `missing: []`, `available: true`; `--template` choices/help, `templates` output and `preset templates` all list them). `lua-provider` sets `[mod] provides = rm-example-lib` and publishes a small `rm.shared_set` record; `lua-consumer` requires `[dependencies] rm-example-lib = >=1.0.0` and reads it with `rm.shared_get` (polling `host.frame` for up to 60 frames). Aliases are a load-order/version contract, not a module loader; exact mod ids win; renaming means editing both sides (and `rm-example-lib` cannot be the mod id of either template). Real checks: provider alone 0/0; siblings both 0/0 with `deps`/`load-plan` resolving the alias and ordering provider → consumer; consumer alone is 0 errors / 1 expected warning from `rmod_check`, `deps` exits 1 (`missing-dependency`) and `load-plan` reports `required rm-example-lib >=1.0.0: missing`. `lua-controller` is a runnable independent general controller V1 (`rm.register_controller_v1(update, hud, monster_hook)`) with a commented optional `monster_overrides` subscription; it passes real `rmod_check` 0/0 and loads under a real Lua/LuaJIT mock host (callbacks register, HUD is skipped under `menu_open`, `TICK` counts, `nil` delegates). It is the controller side only: native monsters remain unsupported/hand-written (GU resources + `monsters[]`/`monster_overrides[]`, no headless playable-monster verification, no native monster content builder), and RM content template providers for `effect_presets`/`trait_presets` remain custom/hand-written. Native v17 uses the independent export `rm_native_register_controller_v1(api, &spec)` with `RmControllerV1` (`RmHostApi` v17 layout unchanged); WASM uses `rm_register_controller_v1(flags, exchange)`. Template/controller behavior is not verified in the real game.

`templates --kind lua` filters the inventory. An available template has its source inputs. Native and WASM projects still need a compiler. In Workbench select Builder → Templates, enter an ID and choose the parent folder. Reload after changing SDKs.

## 批量构建 · Batch creation

将 [workshop-kit.json](../examples/workshop-kit.json) 复制一份再改。`content batch FILE --out DIR --json` 生成 `DIR/<mod_id>/`，每条内容注册一次，最后统一调用 `mhgu.finalize()`；`town` 是例外：全部 `town` 条目合并为一个 `towns` 批次，在 `mhgu.finalize()` 之前直接调用 `rm.register_content`（纯 `town` 模组不加载/不捆绑 `lib/`）。顶层必填 `mod_id` 和非空数组 `entries`，可选 `mod_name`、`author`、`mod_description`，以及仅用于 `town` 的 `assets_dir`（也可用 CLI `--assets-dir`）。每条必填 `type`；`item`/`armor`/`weapon` 必填整数 `id`，`style`、`amulet`、`effect_preset`/`trait_preset`、`town` 无原生整数 ID（键规则见下；`amulet` 的 tier ID 在 `native.tiers[].id` 内，预设名就是内容键，`town` 的 `key` 是本地 GU 键、完整键为 `<mod-id>/<key>`）；`name` 可省略但需给出 `name_locales`（style 条目可在只给 `content_key` 时仅作元数据声明；`amulet`/预设条目没有展示名，禁止顶层 `name`/`description`；`town` 必填纯字符串 `name` 且不接受 locale/description），可选 `description` 和 `content_key`（`town` 不接受）。使用 UTF-8 JSON，布尔值写 `true` 或 `false`，数字不加引号。

Copy the [example](../examples/workshop-kit.json). A batch creates a single Lua mod with one finalization call; `town` entries are the exception: they are merged into one `towns` batch submitted directly via `rm.register_content` before `mhgu.finalize()` (a town-only mod does not bundle or load `lib/`). Required top-level fields are `mod_id` and a nonempty `entries` array. Optional metadata includes `mod_name`, `author`, `mod_description` and the town-only `assets_dir` (also `--assets-dir`). Each entry requires `type`; `item`/`armor`/`weapon` also need integer `id`, while `town` has no native ID (its local `key` is host-qualified to `<mod-id>/<key>`, and its `name` is a required plain GU string). Optional common fields are `description` and `content_key` (not accepted for `town`). Use UTF-8, JSON integers and booleans.

| 类型 / Type | ID | 专属可选字段 / Optional fields |
| --- | --- | --- |
| `item` | 2991–65534 | `icon_type`, `rarity` (0–20), `sell_price`, `max_carry`；**不接受** `effects`/`traits`（后端 `JsonItemEntry` 无该字段且物品不是装备目标；构建器明确报错，见下文） |
| `armor` | 1287–65535 | `part` (0–4), `model_id`, `price`, `defense` (0–255), `shop`；可选 `effects`/`traits` 绑定数组（字符串或 `{template\|preset, params?}` 对象；见下文「护石与 RM 内容预设」） |
| `weapon` | 256–65535 | `weapon_kind`, `model_id`, `price`, `rarity` (1–11), `attack`, `kire_type` (0–163), `kire_level` (0–12), `slots`, `affinity`, `defense`；可选 `effects`/`traits` 绑定数组（字符串或 `{template\|preset, params?}` 对象；带绑定时经 `mhgu.native_rows` 生成原始 `weapons` 行 + 内联 `weapon_piece` claim/content_meta；见下文） |
| `style` | 无原生 ID（`style_id` 10–65535 可选，省略自动分配） | `content_key` / `key`（完整键）或字符串 `id` slug（→ `<mod>:style/<slug>`，小写）；不给键时默认 `<mod>:style/<n>`（第 n 个 style 条目，1 起）；`name`, `name_locales`, `description`, `description_locales`, `base`（默认 `guild`；`null`/`""` 省略）, `kinds`（默认 `gs`；`null`/`[]`/`""` 省略=全部）, `art_slots` (0–3), `arts` (0–65535 整数或数组), `style_id` (10–65535) |
| `style`（`custom: true`） | 原生 style 行（`style_id` 10–65535 **必填**） | 同上键规则；`custom: true`, `controller`（`stock`/`swap_x_a`/`registered`，必填）, `controller_input`（仅 `registered`，`stock`/`swap_x_a`）, `style_id`（必填）, `art_slots`（必填 0–3）, `kinds`（恰好一个 7–11/13–21，默认 `gs`）, `arts`（可选 1–190 去重）, `moves`, `hunter_arts`, `motion_banks`, `sync`（1–3）；`base` 禁止 |
| `quest` / `map` / `monster` / `recipe` | 无原生整数 ID（`content_id` 0x100–0xffff 可选，省略自动 0x7000–0xffff） | **默认仅元数据**：`name`/`name_locales`/`description`/`description_locales`、`content_id`、`category`/`slot`/`size`/`kind`、`base_id`/`rarity`/`price`/`slots`/`level`/`defense`/`attack`/`duration`/`count`/`grade`/`rank`/`stack`；`recipe` 元数据必填 `kind`（`shop`/`forge`/`upgrade`/`derive`）及可选 `target`/`item`/`price`/`materials`。`map`/`quest`/`recipe` 可带 `native: {…}` 生成原生行（`monster` 原生行不支持）；`recipe` 原生行仅批量（需同批原生武器） |
| `amulet` | 无原生整数 ID（tier ID 11–255 在 `native.tiers[].id`） | `native`: `{tiers?, skill_pools?, slot_pools?}`（至少一个非空；`tiers`: `id` 11–255 + `name` 必填，可选 `details`/`price`/`rarity`；`skill_pools`: `pool` 0–7 + `skill_type` 0–65535 + `min_value`/`max_value` -128..127 且 min ≤ max；`slot_pools`: `pool` 0–3 + `probs` 恰好 4 个 0–255 整数且和 ≤100）；**不接受**顶层 `name`/`description`/元数据 |
| `effect_preset` / `trait_preset` | 无原生整数 ID；**内容键即预设名**（默认 `<mod>:<type>/<n>`；`content_key`/`key` 须为小写 `namespace:path` ≤96 字节；禁止 `mhgu:` 命名空间） | `template` XOR `preset`（二选一；`mhgu:*` 必须是该 store 的内置模板名，其他模板名由外部模组提供）；可选 `params` 非空 JSON 对象（禁止 `null`/空对象；数值 |v| ≤ 4294967295；表嵌套深度 <16）；**不接受**顶层 `name`/`description`/`native`/元数据 |
| `town` | 无原生整数 ID、无内容键、无 `content_id`/`content_meta`；`key` 是本地 GU 键，完整键为 `<mod-id>/<key>`（主机按模组 ID 限定、会话内分配逻辑槽） | `key` 必填（1–31 字节 `[a-z0-9_-]`）、`name` 必填（非空 UTF-8、≤79 字节、无控制字符）、`carrier` 必填（1–4，原版村庄模板；5=随从广场不是合法 carrier）、`npc` 可选布尔（默认 false，true 需 `npc.arc`）；`id`/`content_key`/`description`/`meta`/`native`/`effects`/`traits` 均报错；同批重复 `key` 拒绝。资源自备：`romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]}` |

- 可用 `"name_locales": {"zh": "工坊双刀"}` 和 `description_locales` 补充多语言（给出 `name_locales` 时可省略 `name`，`name` 会作为 `en` 回退合并）。武器 `attack` 或防具 `defense` 可以写成数组，例如 `[82, 92]` 代表两级。其他武器等级参数可以用同长度数组或单个整数。批量模式按原生范围校验，单条 `content new` 保留较宽的元数据范围。
- Add translated strings via `name_locales` and `description_locales` objects (`name` may be omitted when `name_locales` is given; a plain `name` is merged as `en` fallback). An array for weapon `attack` or armor `defense` sets the level count. Other weapon level fields accept arrays of that length or a single integer for all levels. Batch validation applies native limits. Single-entry creation retains the wider metadata ranges.
- `weapon_kind` 支持 / Supported values include `gs ls sns db hammer hh lance gl sa cb ig lbg hbg bow`. Default / 默认 `gs`.
- Workbench「构建 → 单条内容」表单（2026-12-30 第八批）暴露同一组参数：类型 `item/armor/weapon/style`、`名称多语言`/`描述多语言`（`LANG=TEXT` 用 `;` 分隔，普通名称/描述缺 `en` 时合并为 `en`）、多级 `攻击/防御/斩味类型/斩味等级/孔位/会心` 逗号列表、style `基础风格/适用武器/狩技槽/狩技 ID/风格 ID`（空 `基础风格`=省略 base、空 `适用武器`=全部 14 种；不传 `--id`），点击生成才调用 `rmtool content new`；无效输入显示客户端校验或 CLI 错误且不生成模组；`--builder-demo item|armor|weapon|style` 仅预填演示。 / The Workbench Builder single-entry form exposes the same options (locales separated by `;`, comma-separated multi-level lists, style fields with empty base/kinds semantics, no `--id` for style); nothing is generated until Generate is clicked, and invalid input shows a client/CLI error without writing a mod. `--builder-demo` only prefills the form.
- 默认内容键为 `<小写模组 ID>:<类型>/<ID>`，防具再加 `/<部位>`；`style` 默认 `<mod>:style/<n>`（或显式 `content_key`/`key`/slug `id` → `<mod>:style/<slug>`）；`quest`/`map`/`monster`/`recipe`/`amulet`/`effect_preset`/`trait_preset` 默认 `<mod>:<类型>/<n>`（该类型第 n 个条目，1 起；**不接受**顶层 `id`）或显式 `content_key`/`key`。`amulet` 的内容键只是本地标签（不写入 Lua）；`effect_preset`/`trait_preset` 的内容键**就是预设名**（`content new` 默认 `<mod>:<类型>`，不进 Lua；批量默认带 `/<n>`）。`town` **没有**内容键/目录元数据：`key` 只接受 GU 本地键规则，完整键由宿主拼成 `<mod-id>/<key>`，报告里 `content_key` 仅作构建器本地标签（`<mod>:town` / `<mod>:town/<n>`），不写入 Lua。同类内容键和 ID 不得重复（style 与元数据/新类型按内容键唯一；不占 item/armor/weapon 的原生 ID 槽位；原生 map/quest 仍校验同批 ID 唯一；原生配方校验重复 shop/forge/upgrade；tier ID 在 bundle/合并后唯一；预设名在同一 store 内唯一；town 同批完整键唯一）。`style` 条目可用静态字段或 `custom: true` 原生字段，与 `content new --type style` 同语义；批量 JSON 的数值字段须为整数/数组（不支持逗号字符串），`base` 可为名称/整数/数字串，`kinds` 可为别名/逗号串/整数/数组。防具允许同一系列不同部位，共用 `model_id`、`price`、`defense` 和 `shop`。示例编号只用于演示，安装前自行核对其他模组和存档占用。
- Default keys use `<lowercase-mod-id>:<type>/<id>`, with an extra `/<part>` for armor. Keep keys and IDs unique within a type. Armor parts in the same series must share the four fields above. Example IDs are illustrative. Check for collisions with other mods and existing saves before use.
- 工具拒绝未知字段、重复 JSON 字段和已有的目标模组目录。先在目标所在文件系统暂存，SDK 校验成功后才移入目标。输入或环境错误返回 2，SDK 检查失败沿用其退出码。JSON 报告含 `ok` 和 `output`、`entries`、`check`，输入错误时含 `error`；含 `town` 的批量额外带 `assets`（`checked`、`required` 或 `dir`/`layout`/`towns`），`town` 条目还带 `town_key`/`full_key`/`carrier`/`npc`。
- Unknown or duplicate fields and existing destinations are rejected. The staged folder moves into place only on SDK success. Input and environment errors return 2. SDK failures preserve the SDK exit code. Inspect `check.stdout` and `check.stderr` for details.

## 风格 · Styles

`content new MOD_ID --type style --name "<display>" [--name-locale zh=...] [--base guild|striker|alchemy|aerial|adept|valor|0..5] [--kinds ls,gs|7,14|""] [--art-slots 0..3] [--arts 1,2] [--style-id 10..65535]` 生成基于 `mhgu.style` 的静态风格模组（`main.lua` 仅 `mhgu.style(...)` + `mhgu.finalize()`；`--id` 对 style 可忽略，默认内容键 `<mod-id-lower>:style`）。`--base` 默认 `guild`，`--kinds` 默认 `gs`；传 `--base ""`/`--kinds ""` 省略对应字段（metadata-only / 全部武器种类）。`--art-slots`、`--arts`、`--style-id` 可选；`style_id` 省略时由 `mhgu` 自动分配（从 10 起）。字段范围与 `mhgu.lua` 的 `validate_style` 对齐；错误以 exit 2 返回。

**批量**：`content batch` 支持 `style` 条目（可与 `item`/`armor`/`weapon` 混合或纯 style 批量），示例 [`examples/workshop-kit-style.json`](../examples/workshop-kit-style.json)（`id: "valor-ls"` → `workshop-kit-style:style/valor-ls`；省略键的 metadata-only 条目 → `workshop-kit-style:style/2`）。批量对 style 的 `base`/`kinds` 显式 `null`/`""`/`[]` 表示省略（metadata-only / 全部种类）；`content new` 用 `--base ""`/`--kinds ""`。`style` 批量条目不接受数值 `id`（报错提示无原生整数 ID）与 item/armor/weapon 专属字段。

**静态 style 限制**：不带 `custom: true` 时仍是**静态元数据**切片——不含 `moves`/`hunter_arts`/`motion_banks`/`controller`/`gauge`/`commands`/Lua 回调。**单独静态 style 模组在游戏中无效果**：不会生成 native 批次或 hook，需在同一模组的非 native 武器上写 `style = "<key>"` 绑定（`mhgu.finalize()` 会校验武器 kind 与 `kinds` 匹配）；`art_slots`/`arts` 与基础风格补丁仅在该武器装备时生效。`custom=true` 原生风格见下节（原生行 + controller/动作/狩技）；`rmod_check` 对两者均为 0/0，真实 `mhgu.lua`（Lua/LuaJIT + mock host）验证 `finalize()`、`style_id` claim/alloc、原生 `styles`/`controllers`/`moves`/`hunter_arts` 批处理与 entry 状态（见 `test_content_style.py`、`test_content_custom.py` 可选测试）。

`content new MOD_ID --type style ...` builds a static, non-`custom` style mod via `mhgu.style(...)` + `mhgu.finalize()`. `--base` defaults to `guild`, `--kinds` to `gs`; `--base ""`/`--kinds ""` omit them; `--art-slots`/`--arts`/`--style-id` are optional (auto `style_id` from 10). It is metadata only: no moves/controllers/gauge/callbacks/native rows; a style-only mod has no runtime effect until a non-native weapon in the same mod binds `style = "<key>"` (native weapons cannot bind Lua styles). `content batch` accepts `style` entries (mixed or style-only; explicit `content_key`/`key`, slug `id` → `<mod>:style/<slug>`, or default `<mod>:style/<n>`).

## 自定义原生风格（`custom=true`）· Custom native styles

`content new MOD_ID --type style --custom --name "<display>" --controller stock|swap_x_a|registered --style-id 10..65535 --art-slots 0..3 --kinds gs [--controller-input stock|swap_x_a] [--arts 1,2] [--motion-banks 'player\mot\extra'] [--sync 1..3] [--moves-file moves.json] [--hunter-arts-file arts.json]`，或批量条目 `{"type":"style","custom":true,...}`（`moves`/`hunter_arts` 直接内联 JSON 数组）。`--base` 对 `custom=true` 禁止（`mhgu.lua` 拒绝 `base`/`apply`/`weapons`/`commands`/`gauge`/`rules`/Lua 回调与原生风格混用）。

必填：`style_id`（10–65535，显式必填；`mhgu.lua` 不会为原生风格自动分配；GU 原生风格是 0–5）、`art_slots`（0–3）、`controller`（`stock`/`swap_x_a`/`registered`）；`registered` 还需 `controller_input`（`stock`/`swap_x_a`），并同时生成匹配的 `controllers` 原生行。`kinds` 恰好一个猎人武器种类（7–11 或 13–21；kind 12 / 未使用的 class 5 被后端拒绝）；默认 `gs`。`name`/`description` 可用 locale 表，但原生 `styles` 行与 `content_meta` 只保存 `mhgu.lua` `text()` 解析后的单一字符串（`mhgu.locale`，默认 `zh`；回退 `zh,en,ja,zhT,ko`,任意字符串）。

`moves`（最多 256）/ `hunter_arts`（最多 64）/ `motion_banks`（最多 8，`player\mot\` 下 LMT 资源名，必须被银行 8+i 的招式实际使用）/ `sync`（1–3，必须有 `moves`）按 `mhgu.lua` `validate_style`/`native_batch` 与 GU 后端 `Binding::valid`/`custom::validate`/sweep/projectile 校验器验证：

- 招式字段：`id` 0–255、`motion`（`银行*1000+槽`；银行 0–7 槽 0–255，`motion_banks` 银行 8–15 槽 0–127）、`button`（`x`/`a`/`x+a`/`b`/`r`/`zr`）、`replace` 0–799、`start` 0–…、`end` 1–3600（`start < end`）、`blend` 0–60、`rate` 10–400、`stamina`、`steer`、`upright`、`art_cancel`（在 `start..end-1`）、`hits[]`、`branches[]`、`next`、`air`。同 `id`、同 `button`+`from_air`、同 `replace` 不得重复；`next` 链必须终止；每个招式必须从 `button`/`replace` 入口、狩技入口或可达的 `next`/`branch` 到达；`branch` 目标必须与源招式同为空/地状态，同按键窗口不得重叠。
- `hits[]`：`frame`/`duration`/`template`/`power`（1–32767）/`hitstop`（0–255）/`stun`（0–127）/`secondary`/`sweep?`/`projectile?`。命中窗口须按帧升序、同手不重叠且位于 `start..end` 内；投射物不得带 `sweep`/`secondary`，`duration <= 600`，每招最多 16 发；`sweep` 与 `projectile` 的 `hts` 必须在 `player\hit\` 下并满足坐标/半径/关节/rails/spine/near 范围（见 `docs/RUNTIME-MODS-API.md` §5.3.8）。
- `hunter_arts[]`：`id` 191–65535、`name` 1–63 UTF-8 字节、`details` ≤384 字节、`cost` 1–65535、`move_id`（独占一个非空中且未被 `button`/`replace` 占用的招式入口）、可选 `sp={template=1..190,cost>=cost}`；有 `hunter_arts` 时 `art_slots >= 1`。
- `arts` 在 `custom=true` 下是**原版兼容狩技过滤表**（唯一 1–190；不同于静态 style 的 0–65535）；私人狩技放在 `hunter_arts`。
- **作者自备资源**：`motion_banks` 指向 LMT；`moves[].template` 是当前武器 HDP 行；`sweep`/`projectile` 的 `hts` 是 HTS（首组 9 行/1 行）。缺片段/判定/HDP 时游戏会回退或拒绝该招；`sync` 只做动作回放，不是全状态同步。

`custom=true` 生成的原生批次与 Relink `sdk/runtime-mod/examples/forge-bridge/main.lua`、`tests/forge_rows.lua` 和 GU 后端 validators 对齐；`rmod_check` 只做静态检查，真实 `mhgu.lua` + mock host 测试验证 `finalize()` 与 `styles`/`controllers` JSON（`tests/test_content_custom.py` 可选测试）。**尚未在真实游戏内逐屏/逐招验收**，请在存档副本上测试并查看 `log.txt` 的 `[rm] register_content <id>: registered (rc=0)`；自定义风格 ID 与 `custom_arts` 会写入存档扩展档。`gauge`/`commands`/Lua 回调仍只支持手写 `mhgu.style`。

```sh
# 最小原生风格（单控制器；stock 保留原版输入）
python3 -B -m rmtool content new demo-custom --type style --custom --name "Tutorial Custom" \
  --controller stock --style-id 60001 --art-slots 0 --kinds gs \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"

# 带招式/狩技/私有动作库/registered 控制器（示例片段；moves.json/arts.json 见测试夹具或 §5.3.8）
python3 -B -m rmtool content new demo-custom-full --type style --custom --name "Tutorial Full" \
  --controller registered --controller-input stock --style-id 60002 --art-slots 3 --kinds gs \
  --arts 1,2 --motion-banks 'player\mot\demo_extra' --sync 1 \
  --moves-file moves.json --hunter-arts-file arts.json \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
```

## 任务 / 地图 / 怪物 / 配方：元数据与原生行 · Quests, maps, monsters, recipes

`content new MOD_ID --type quest|map|monster|recipe --name "…" [--content-id 0x100..0xffff] [--meta KEY=VALUE ...]` 与批量条目默认生成**仅元数据**声明：`mhgu.quest/map/monster/recipe(id, {name,description,content_id, catalog fields…})`。`mhgu.finalize()` 占号/分配 `content_id`（`rm.content_claim`/`alloc`，0x7000–0xffff 自动；显式 0x100–0xffff）并写 `rm.content_meta`。**仅元数据不会注册可玩的原生行**：没有任务面板条目、地图、怪物或商店/工房/强化/派生行为；这些只是跨模组目录/UI 可读的元数据（`rm.content_meta_get`/`rm.content_list`）。元数据字段范围来自 `mhgu.lua` `validate_meta_fields`：`base_id` 0–65535、`rarity` 0–10、`price` 0–99999999、`slots` 0–3、`level` 0–32、`defense`/`attack` 0–9999、`duration` 0–999999、`count`/`stack` 1–9999、`grade`/`rank` 0–10；字符串字段 `category`/`slot`/`size`/`kind`（非空）；`content_id` 0x100–0xffff。`name` 对这些类型可省略（`content_meta.name` 回落为内容键）；`content new --meta` 的值可为整数（含 `0x`）、布尔、JSON 数组/对象或裸字符串；批量直接写 JSON 字段。

`recipe` 元数据还要求 `kind`（`shop`/`forge`/`upgrade`/`derive`），可选 `target`（内容键字符串）、`item`（内容键或 1–65534 数字）、`price`、`materials`（`[{item, qty}]`，`qty` 默认 1，1–9999）。与 `mhgu.lua` 的 catalog 交叉引用一致：同命名空间的 `target` 必须是同模组 `weapon`/`armor`/`item` 条目，`item`/`materials[].item` 必须是同模组 `item` 条目，否则在生成前报错；其他命名空间或数字 ID 留给运行时。默认键 `<mod>:<type>/<n>`；也可以显式 `content_key`/`key`。

**原生行**（`--native` 或批量 `"native": {…}`）：

- `map`：`native={"id":28..99,"areas":1..13,"names"?}`（`names` 必须 9 个非空字符串：jpn/eng/fre/spa/ger/ita/kor/chT/chS；Lua 表无法表达 JSON `null` 回退，省略 `names` 即所有语言使用 `name`；`name` 必填非空）。生成 `mhgu.map(..., {native={...}})`，`mhgu.finalize()` 校验范围并提交 `maps` 原生批次（后端 `Map` 结构 + `tests/forge_rows.lua`）。地图资源/ARC 由作者自备，真实游戏加载未在无头环境验证。
- `quest`：`native={"quest_id","category","star","group","unlock"?,"required_species"?,"required_map"?,"prowler"?,"player_start_area"?}`。`quest_id >= 10000000`；`category` 为 `village|hub|arena|training|special_permit`；`star` 按类别（village 1–10、hub 1–7 或 11–14、arena 0、training 1–3、special_permit 1–18）；`group` 3 个 0–255 字节；`unlock` 为 `{kind:"always"}`/`{kind:"locked"}`/`{kind:"mirror",quest_id}`（mirror 不可为 0 或自身）；`required_species` 单个 0–65535 或非零 ID 数组（自动去重）；`required_map` 28–99；`player_start_area` 0–12。生成 `mhgu.quest(..., {native={...}})` 并提交 `quests` 原生批次（后端 `JsonQuest`/`prepare` + `forge_rows`）。`intro` 过场与 `icons` 不支持，需手写 `mhgu.quest`；作者仍需自备任务/地图/资源；真实游戏验收未做。
- `recipe`（**仅批量**）：必须与原生武器同批（`native` 行需要同批 `weapon` 条目）。批量 `"native": {"kind","target","materials"?,"level"?,"to"?}`：`shop` 需 `target` 且不得带 `materials/level/to`；`forge` 需非空 `materials`；`upgrade` 需 `materials` + `level`（源等级 1..目标武器等级数-1）；`derive` 需 `materials` + `level`（1..目标等级数）+ `to`（同批另一把原生武器键）；`materials[].item` 为同批原生 `item` 键或 1–65534 数字，`qty` 1–255。生成 `mhgu.recipe(..., {native=true, kind, target, materials?, level?, to?})`，由 `mhgu.finalize()` 附加 `shop`/`forge_recipe`/`upgrade_recipe`/`derivations` 到目标武器行（与 `mhgu.lua` `native_batch`、`forge-bridge`、`forge_rows` 对齐）。`content new --type recipe --native` 会明确拒绝（单条无法带武器），请用 `content batch`。同批重复的 `shop`/`forge`/同等级 `upgrade` 被构建器拒绝；`target`/`to` 必须是同批原生武器。
- `monster`：**不支持原生行**。`native` 键或 `--native` 会明确报错：原生 `monsters` 行需要物种资源、`template`/`behavior` 或动作图/控制器与资源文件，无法在无头环境可靠验证；只生成元数据。可玩怪物请手写 `mhgu.native_rows`/原生批次（参考 `docs/RUNTIME-MODS-MONSTERS.md`、`tests/forge_rows.lua`、`tests/lua_monster_mod.lua`）。

验证：`rmod_check` 对生成模组 0 error/0 warning；真实 `mhgu.lua`（Lua/LuaJIT + mock host）验证 `finalize()`、`content_meta`/claim 与原生批次 JSON（`tests/test_content_metadata.py` 可选测试）。真实游戏内逐屏验收仍未做；先备份存档并检查 `log.txt` 的 `[rm] register_content <id>: registered (rc=0)`。

## 护石与 RM 内容预设 · Amulets and content presets

### `amulet`（原生 `amulets` bundle）

`content new MOD_ID --type amulet --amulet-file BUNDLE.json`，或批量条目 `{"type":"amulet","native":{"tiers":[...],"skill_pools":[...],"slot_pools":[...]}}`。`BUNDLE.json` 就是 `native` 对象（`tiers`/`skill_pools`/`slot_pools` 至少一个非空）。生成 `mhgu.native_rows({ amulets = {...} })`，`mhgu.finalize()` 把该对象提交给 `rm.register_content`：

```lua
mhgu.native_rows({
    amulets = {
        tiers = {
            { id = 15, name = "Test", details = "Tier", price = 7777, rarity = 10 },
        },
        skill_pools = {
            { pool = 7, skill_type = 42, min_value = 3, max_value = 10 },
        },
        slot_pools = {
            { pool = 3, probs = { 10, 30, 40, 20 } },
        },
    },
})
```

字段/范围（`runtime/gu/src/equipment/manifest.rs` `AmuletsSectionJson`/`AmuletTierJson`/`AmuletSkillJson`/`AmuletSlotJson`，`runtime/gu/bindings/src/amulet.rs` 常量）：

- `tiers[]`：`id` 11–255（必填；0–10 是内置 GU tier 索引，`NATIVE_AMULET_TIER_COUNT=11`，后端拒绝 `< 11` 或 `> 255`）；`name` 非空 plain 字符串（必填）；`details` 可选、省略回退为 `name`（后端必填，构建器总是显式输出）；`price` u32 0–4294967295（默认 0）；`rarity` u8 0–255（默认 1）。定位字段外的未知字段拒绝（后端 `deny_unknown_fields`）。
- `skill_pools[]`：`pool` 0–7（`AMULET_SKILL_POOLS=8`）、`skill_type` 0–65535、`min_value`/`max_value` -128..127（i8）；四项都必填。构建器额外要求 `min_value <= max_value`（后端只检查 i8 范围）。
- `slot_pools[]`：`pool` 0–3（`AMULET_SLOT_POOLS=4`）、`probs` 恰好 4 个 0–255 整数（0/1/2/3 孔权重）且和 ≤100；缺字段/长度不符/越界/和 >100 均拒绝。
- `tiers[].name`/`details` 输出为 plain string：后端 `JsonText` 也接受本地化映射（`default,jpn,eng,fre,spa,ger,ita,kor,chT,chS`），但 `mhgu.native_rows` 原样传 Lua 表，构建器不为 amulet 行生成 locale 表（需要多语言原生映射时手写 `mhgu.native_rows`）。
- 内容键只是本地标签（`content new` 默认 `<mod>:amulet`，批量默认 `<mod>:amulet/<n>`），不写入 Lua；amulet 没有 `content_id`/`content_meta`，`--content-id`/`--meta`/`--name`/`--description`/`--id` 均报错。
- 批量中的多个 `amulet` 条目会合并为一个 `amulets` 对象（`tiers`/`skill_pools`/`slot_pools` 按条目顺序拼接；`mhgu.lua` 每批只接受一个 `amulets` 对象）；tier ID 在同一 bundle 内或合并后重复都会被拒绝（对应后端 `validate_extras` 同批判重；运行时 `register_amulet_tier_parsed` 还会拒绝与内置 tier/先前模组冲突）。
- 限制：无头验证只覆盖 `rmod_check` 0/0 与真实 `mhgu.lua` mock host 的 `finalize()`/原生 JSON；护石掷骰、UI、掉落等真实游戏行为未验收；`skill_pools`/`slot_pools` 的 pool 语义（追加到 `rAmuletSkillData00..07`/`rAmuletSlotData00..03`）由游戏消费。

### `effect_preset` / `trait_preset`（RM 内容预设）

`content new MOD_ID --type effect_preset|trait_preset [--content-key kit:spark] (--template NAME | --preset NAME) [--params '{"restore": 8}']`，或批量 `{"type":"effect_preset","content_key":"kit:spark","template":"mhgu:particle","params":{"count":4}}`、`{"type":"trait_preset","content_key":"kit:boost","preset":"kit:base","params":{"restore":8}}`。

- **预设名 = 内容键**：`content new` 默认 `<mod>:<type>`；批量默认 `<mod>:<type>/<n>`；显式 `content_key`/`key` 须为小写 `namespace:path` ≤96 字节；构建器保留 `mhgu:` 命名空间，禁止以 `mhgu:` 定义预设（后端本身只要求 1–127 UTF-8 字节且无 NUL）。
- `template` 与 `preset` 互斥且必填（对应后端 `compile_effect_ref_and_params`）：`template` 指模板提供者；`mhgu:*` 必须是该 store 的内置模板（效果：`mhgu:draw_group`/`mhgu:material_anim`/`mhgu:bone_gimmick`/`mhgu:sound_bank`/`mhgu:particle`；特性：`mhgu:bladescale`/`mhgu:evade_reload`/`mhgu:chaotic_affinity`/`mhgu:deviant_gauge`/`mhgu:enhanced_close_coating`；`runtime/gu/src/equipment/manager.rs::install` 启动时注册），未知 `mhgu:*`/跨 store 名字直接报错（`bindings.rs` `validate_template_descriptor` 拒绝非内置 `mhgu:*` 模板注册，因此永远无法解析）；其他模板名透传，需由其他模组提供。`preset` 指同一 store 内的基础预设（效果/特性 store 相互独立；同批跨 store 引用被拒绝；外部预设名透传）。
- `params`：可选、必须是非空 JSON 对象；构建器按 `mhgu.lua` `native_json` 限制预检：禁止 `null`（含数组元素；Lua 表无法表示）、禁止空对象（`native_json` 把空表编码为 `[]` 而非 `{}`，后端会拒绝 `params` 为数组）、数值 |v| ≤4294967295、表嵌套深度 <16（从批次根起算）。模板参数 schema/范围由后端在装备绑定实例化时校验（`validate_and_compile_params`）；参数错误只会丢弃该绑定并 warning，不会让内容批次失败，因此作者需对照 `runtime/gu/src/equipment/{effects,traits}/builtin.rs` 或提供者文档。
- **预设链**：绑定的 `{preset:X}` 沿同一 store 追踪，最多 `MAX_PRESET_DEPTH=8` 个预设（`schema.rs`），参数按 base→derived 合并（后者覆盖；绑定自带的 params 最后合并）。构建器静态拒绝环（自环/多节点）与超过 8 个同批预设的链。
- 批量中多个预设条目合并为每个 store 一个 map（`effect_presets`/`trait_presets` 每批各一个；`mhgu.lua` 限制）；同一 store 内预设重名被构建器拒绝（后端 `validate_extras` 也拒绝已注册重名，所以不要复用其他模组的预设名）。预设无 `content_id`/`content_meta`、无展示名/描述；`--id`/`--name`/`--description`/`--meta`/`--native` 均报错。
- 预设只是注册引用，不会自动附加到装备；绑定方式见下节。`rmtool preset list|show` 是 RM-Tools 的只读代码片段库，**与 RM 内容预设无关**。

### 护甲与原生武器 `effects` / `traits` 绑定（`armor` / `weapon`）

`content new MOD_ID --type armor --id 1401 --name "Helm" [--effects kit:spark,other:fx] [--traits kit:boost,mhgu:bladescale]`，或批量 `{"type":"armor",...,"effects":[...],"traits":[...]}`；原生武器同理：`content new MOD_ID --type weapon --id 31001 --name "Bound Edge" [--attack 82,92 --kire-type 1] --effects kit:spark --traits kit:boost,mhgu:bladescale`，或批量 `{"type":"weapon",...,"effects":[...],"traits":[...]}`。

- **护甲**：绑定写入原生 `armor` 行的 `effects`/`traits` 数组（`mhgu.equipment` 的 `native` 表原样透传；后端 `ArmorEquipmentJson` → `EffectBindingJson`，在 GU 护甲表加载时入队，由后端 effect/trait 管理器实例化）。
- **原生武器**：后端 `NativeWeaponJson`（`runtime/gu/src/equipment/manifest.rs`）同样接受 `effects`/`traits` 数组；自定义 ID ≥256 由 `wide::register` 在 `apply_batch` 期间调用 `bind_weapon(effects, traits)` 绑定。但上游 `mhgu.weapon` 的 `WEAPON_FIELDS`/`native_batch` 不接受/不透传这两个字段，因此带绑定的武器由构建器改为经 `mhgu.native_rows({ weapons = { { weapon = <class>, equipments = { <row> } } } })` 生成**原始原生武器行**：行内 `{id, name, details, price, model_id, rarity, levels, effects?, traits?}` 与 `native_batch` 的 `mhgu.weapon` 行完全一致（`kire_type`→`sharpness_type`、`kire_level`→`sharpness_level`、可选 `slots`/`affinity`/`defense`；`name`/`details` 按 `text()` 规则解析：默认 `zh`，再 `en`、`ja`、`ko`、…）；无绑定的武器仍走原 `mhgu.weapon` 路径，静态输出不变。
- **原始武器行的兼容副作用**：构建器在 `mhgu.finalize()` 前内联生成 `do ... end` 块复刻 `mhgu.weapon(..., {native=true})` 的 `weapon_piece` claim（`rm.content_claim("weapon_piece", data_id)`，仅当宿主同时提供 `content_claim`+`content_alloc`）与 `rm.content_meta("weapon_piece", data_id, ...)`（字段与 `mhgu.lua` `export_content_meta` 相同；宿主提供 `content_meta` 时写入）；claim 冲突时 `error("<key>: data_id 0x...: ...")` 与 `mhgu.lua` 同形。差异：该武器不是 `mhgu.weapon` 条目，`mhgu.weapon_entry`/`mhgu.get` 不知道它；`mhgu: finalized: N weapon(s)` 只统计 `mhgu.weapon` 条目（原始绑定武器不计入 N）；**`mhgu.recipe(..., {native=true})` 不能以绑定武器为 `target`/`to`**（原生配方只挂到 `mhgu.weapon` 条目；构建器会明确拒绝，把配方目标留在非绑定武器上或手写原始行/配方）。混合批量中原始绑定武器的 claim/`content_meta` 先于 `mhgu.finalize()` 内的普通武器执行。
- 数组元素可以是字符串或 `{template|preset, params?}` 对象（对象规则同预设：template/preset 互斥必填、`mhgu:` 校验、params 限制；批量 JSON 支持对象，`content new` 的 `--effects`/`--traits` 只接受逗号分隔名字，复杂绑定请用 batch/手写）。
- 字符串语义按后端 `compile_binding_list`：`effects` 的字符串是 **preset 引用**（`BindingRef::Preset`），不会解析成 `mhgu:*` 模板——所以 `--effects mhgu:particle` 会报错，需要 `effect_preset` 或改用对象 `{template = "mhgu:particle"}`；`traits` 的字符串是 **Auto 简写**（先查 trait 预设，再查模板名），所以 `--traits mhgu:bladescale` 可直接绑定内置特性模板。
- 同批交叉校验（armor 与 weapon 相同）：`effects` 引用同批 `trait_preset`、`traits` 引用同批 `effect_preset` 会报错（两个 store 独立，永远无法解析）；外部预设/模板名透传（由其他已加载模组提供）。预设既可在同一批次定义（推荐），也可来自其他模组；缺失提供者时绑定保持 pending 并最终 warning 丢弃，不影响批次注册。
- **`item` 不支持绑定（后端 schema 限制）**：`runtime/gu/src/item/manifest.rs` 的 `JsonItemEntry` 使用 `deny_unknown_fields` 且**没有** `effects`/`traits` 字段；物品也不是装备绑定目标（`EquipmentTarget` 仅覆盖武器/护甲部件）。向原生 item 行写 `effects`/`traits` 会被后端拒绝，因此构建器对 `item` 的 `--effects`/`--traits` 或批量 `effects`/`traits` 直接报错并说明原因；请把绑定放到 `armor` 或原生 `weapon` 行（或使用 `effect`/`trait` 元数据声明，不产生绑定行为）。`style`/`quest`/`map`/`monster`/`recipe`/`amulet`/预设类型也不接受 `--effects`/`--traits`。
- 限制：无头验证覆盖 JSON 形状、`rmod_check` 0/0 与真实 `mhgu.lua` mock host 的原生批次（含 claim/`content_meta`）；护甲与原生武器绑定均由后端 effect/trait 管理器实例化（`resolve_with_templates` + `validate_and_compile_params`）；真实游戏内效果/特性行为（内置模板参数、视觉/战斗效果、跨模组提供者加载）未在无头环境验收，先备份存档并查看 `log.txt` 的 `[gu]` 绑定告警。

```sh
# 护石 bundle（--amulet-file 内容即 native 对象）
python3 -B -m rmtool content new demo-amulet --type amulet --amulet-file amulet.json \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"

# 效果/特性预设（单条）与护甲/原生武器绑定（单条）
python3 -B -m rmtool content new demo-preset --type trait_preset --content-key demo:boost \
  --template mhgu:bladescale --params '{"restore": 8}' \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
python3 -B -m rmtool content new demo-armor --type armor --id 1401 --name "Bound Helm" \
  --effects demo:spark --traits mhgu:bladescale \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
python3 -B -m rmtool content new demo-bw --type weapon --id 31001 --name "Bound Edge" \
  --attack 82,92 --kire-type 1 --effects demo:spark --traits mhgu:bladescale \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"

# 批量：预设 + 护甲绑定同批（合并为一个 mhgu.native_rows）/ 多个 amulet 条目合并
python3 -B -m rmtool content batch preset-kit.json --out .work/tutorial/rmtool-out --relink "$RELINK"
```

验证：`rmod_check` 0 error/0 warning；真实 `mhgu.lua` mock host（Lua 5.5.1 + LuaJIT）验证 `finalize()`、原生 `{"amulets":{...}}` / `{"effect_presets":{...},"trait_presets":{...}}` / 护甲行与原始武器行 `effects`/`traits`、`equipment`/`weapon_piece` content_meta 与 claim（`tests/test_content_amulet.py`、`tests/test_content_presets.py`、`tests/test_content_bindings.py` 可选测试）。真实游戏内护石/效果/特性行为仍未验收；先备份存档并检查 `log.txt` 的 `[rm] register_content <id>: registered (rc=0)`。

## 自定义村庄（`town`）· Custom towns

`content new MOD_ID --type town --key <local-key> --carrier 1..4 --name "<display>" [--npc] [--assets-dir DIR]`（`--key` 也可写作 `--town-key`），或批量条目 `{"type":"town","key":"terrace","name":"Azure Terrace","carrier":1,"npc":true}`；批量顶层可选 `assets_dir`（等价于 `content batch --assets-dir DIR`）。生成模组把**全部** `town` 条目合并为一个 `towns` 批次，在初始化阶段**直接**调用 `rm.register_content(json)`；`town` 没有内容键、`content_id`、`content_meta` 或 `mhgu` 原生行，也**不接受** `id`/`content_key`/`description`/`name_locales`/`meta`/`native`/`effects`/`traits`。纯 `town` 模组不捆绑/不加载 `lib/{mhgu,content,registry}.lua`；与 item/armor/weapon/style/amulet/预设等混合时，`towns` 批次在 `mhgu.finalize()` **之前**单独提交（上游允许一个模组初始化期提交多个批次，按提交顺序处理），其余内容仍走原 `mhgu` 路径。

字段与校验（镜像上游 `runtime/gu/src/town.rs` 的 `Manifest`/`prepare`、`runtime/runtime_mod.c` 的 `rm_host_town_key`；未知字段/缺失字段/类型错误均报错）：

- `key`（必填，字符串）：1–31 字节，仅 `[a-z0-9_-]`；宿主用实际模组 ID 拼成完整键 `<mod-id>/<key>`（<96 字节；构建器也检查），并在会话内分配逻辑槽位。同批重复 `key` 被构建器拒绝；同模组跨批重复由 GU 拒绝；不同模组的相同本地 `key` 完整键不同，允许共存。
- `name`（必填，字符串）：非空白（`trim` 后非空）、UTF-8 `≤79` 字节、不含 Unicode 控制字符（`char::is_control`，含 NUL/换行/C1）；GU 的 `towns` manifest 只有纯字符串名称，没有 locale 表或 `description`。
- `carrier`（必填，整数）：`1..4`（原版村庄模板；`1` = 贝鲁纳；`5` = 随从广场不是合法 carrier；0、负数和布尔/字符串拒绝）。
- `npc`（可选，布尔）：默认 `false`；显式 `null`/数字/字符串拒绝（GU `serde` 不接受）。`true` 时还需 `npc.arc`，只替换对应 NPC 资源包。
- 单批大小：构建器按宿主 `RM_CONTENT_BATCH_MAX` 限制 `towns` JSON `≤1,048,576` 字节（1 MiB）；`rm.register_content` 返回 `true` 只表示已入队，尚未验证。

**作者自备资源**（构建器绝不创建、伪造或复制 ARC 文件；README 会列出每个村庄的完整路径）：

```text
<mod>/romfs/nativeNX/arc/rtown/<mod-id>/<key>/v.arc       # 必填：主村庄包
<mod>/romfs/nativeNX/arc/rtown/<mod-id>/<key>/a00.arc     # 必填：area 0 包
<mod>/romfs/nativeNX/arc/rtown/<mod-id>/<key>/npc.arc     # 仅 npc=true 时必填
```

- 宿主以 `nativeNX/arc/rtown/<mod-id>/<key>/{v,a00[,npc]}.arc` 通过模组 `romfs/` 覆盖层查找，并在注册时只检查**存在性**（`rm_host_romfs_exists`）。注意：`docs/RUNTIME-MODS-API.md` §5.3.8 的简写 `rtown/<mod-id>/<key>/` 省略了 `arc/`；上游 `sdk/runtime-mod/examples/town/README.md`、`make_terrace.py` 与 `rm_host_town_key` 的实际路径均含 `arc/`，构建器按后者执行。
- `--assets-dir DIR`（或批量 `assets_dir`）只做存在性预检：接受模组根目录、`romfs/`、`nativeNX/`、`arc/`、`rtown/`、`rtown/<mod-id>/` 或单村庄目录；缺失时 exit 2 且不写模组；不传时只打印提示并写入 README（默认不检查）。空文件也会通过存在性预检，但游戏内加载会失败；ARC 内容、载体兼容性由作者负责，且不要复制/分发原版游戏数据。
- 路由语义（GU 侧）：只在离线且未接任务、室外可走动时切换；切村提交（move commit）时才切换资源目录，离开后恢复原版；自宅仍属原版；存档/游戏表继续使用原版 carrier 村庄号，不新增存档字段。**进入自定义村庄需要 native 模组调用 `rm_native_town_request_v1`**（`rm_native_town_query_v1` 枚举槽位/键并查询当前位置）；原版世界地图可以把自定义村庄里的玩家带回原版贝鲁纳/随从广场，但不会凭空增加自定义目的地。本 Lua 构建器只注册 `towns` 与资源路由，不生成 F1 旅行菜单或 native 请求代码；请配合上游 `sdk/runtime-mod/examples/town` 或自己的 native 模组（见 `docs/RUNTIME-MODS-API.md` §5.3.8）。
- `rmod_check` 只做静态检查，不解析 `towns` JSON、不检查资源文件；真实校验在 GU 启动时进行。查看 `log.txt` 的 `[rm] register_content <id>: registered (rc=0)`、`[rm] town: missing ...`、`[rm] town: depart/move ...` 与 `[gu]` 拒绝信息；先备份整个存档目录。

```sh
# 单村庄（可选 pre-check 资源目录）
python3 -B -m rmtool content new demo-town --type town --key terrace --carrier 1 \
  --name "Azure Terrace" --assets-dir .work/tutorial/assets \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"

# 批量：多个 town 合并为一个 towns 批次；可与 item 等混合（towns 单独一批）
cat > demo-towns.json <<'JSON'
{"mod_id": "demo-towns", "entries": [
  {"type": "town", "key": "port", "name": "Port Town", "carrier": 3, "npc": true},
  {"type": "town", "key": "terrace", "name": "Azure Terrace", "carrier": 1}
]}
JSON
python3 -B -m rmtool content batch demo-towns.json --out .work/tutorial/rmtool-out --relink "$RELINK"
```

验证：`tests/test_content_town.py` 覆盖字段/重复键/未知字段/资源布局/批次合并/混合批次与 CLI；可选真实测试跑上游 `rmod_check`（0 error/0 warning）并用真实 `lib/mhgu.lua` + mock host（Lua 5.5.1 与 LuaJIT）断言 `rm.register_content` 收到的 JSON 与混合调用顺序（`docs/evidence/2026-12-30-content-town.md`）。真实游戏内进村/离开/资源加载仍需实机验收；上游 GU 的 towns 用例（`tests/test_gu_content.c`）只证明后端 schema/校验，状态仍为“仅离线验证/待实机”。

**其它明确不在构建器范围的能力**：

- `town` 的进入/切换 UI 与 native 查询/请求导出：Lua 构建器只注册 `towns` 与私有资源路由；进入自定义村庄需 native 模组调用 `rm_native_town_request_v1`（参考上游 `sdk/runtime-mod/examples/town`），`content new --type town` 不生成 F1 菜单或 native 代码。原生 C/Android 风格构建器也不在范围内。
- `controller`：`content new` 不存在独立控制器行；后端拒绝未绑定控制器（`unbound controller`）。内容构建器里的控制器只作为 `custom=true` 风格的 `controller`/`controller_input` 生成（`registered` 时同时提交 `controllers` 行）。**独立控制器**（`rm.register_controller_v1(update, hud, monster_hook)`，无内容行）请用 `rmtool new --template lua-controller` 或 `rmtool preset show controller-v1-lua`（见上文「独立 controller 模板」）；它们只覆盖控制器侧，不生成原生 monster。
- 原生 `monster`：见上节与「独立 controller 模板」边界（需要物种资源、`template`/`behavior` 或动作图/控制器与资源文件，无法无头验证；只生成元数据）。可玩怪物请手写 `mhgu.native_rows`/原生批次（`docs/RUNTIME-MODS-MONSTERS.md`、`tests/forge_rows.lua`、`tests/lua_monster_mod.lua`）；`lua-controller` 模板不会创建可玩怪物。
- 模板**实现**（自定义效果/特性提供者）：构建器只生成预设引用；内置 `mhgu:*` 模板始终可用，其他模板需其他模组/原生代码提供。`lua-provider` / `lua-consumer` 模板只演示**依赖 `provides` 别名**与 `rm.shared_*` 记录，不提供 `effect_presets`/`trait_presets` 的模板实现。
- `item` 原生行上的 `effects`/`traits`：后端 `JsonItemEntry` 无该字段且物品不是装备目标，构建器明确拒绝（见上节）；原生武器绑定已支持，但带绑定的武器是原始 `weapons` 行，不能作为 `mhgu.recipe` 原生配方目标（见上节）。
- `gauge`/`commands`/Lua 回调/`weapon.smithy`/原生 `weapon_type` 独立类别/道具原生行细节：继续手写 `mhgu.*` 或参考 `rmtool preset show content-style-weapon` / `content-recipe-forge` / `examples/forge-bridge`。

```sh
# 元数据（不注册原生行）
python3 -B -m rmtool content new demo-quest --type quest --name "Ridge Trial" \
  --content-id 0x7001 --meta category=hub --meta slot=main --meta rank=3 \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"

# 原生地图 / 原生任务（范围按上方规则）
python3 -B -m rmtool content new demo-map --type map --native --id 71 --areas 2 --name "Ridge" \
  --content-id 0x7002 --dest .work/tutorial/rmtool-out --relink "$RELINK"
python3 -B -m rmtool content new demo-nquest --type quest --native --name "Ridge hunt" \
  --quest-id 11000021 --category hub --star 3 --group 0,0,0 \
  --required-species 0x0b39 --required-map 71 --unlock always \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
# 原生配方（批量：item + weapon + recipe 同批；target 指同批武器键）
python3 -B -m rmtool content batch forge-kit.json --out .work/tutorial/rmtool-out --relink "$RELINK"
```

## V18 清单与能力协商 · V18 manifest & capability negotiation

对齐 MHGUXX-Relink **Native ABI V18（B1.1）**：`RmHostApi` 在 v17 的 992 B 前缀之后追加
`capability_query@992`、`lifecycle_register@1000`、`environment_get@1008` 三个指针（`sizeof = 1016 B`）；
v17 视图固定 992 B、v13 固定 944 B，旧模组零重编。未声明 `native_abi_min/max` 的 native 模组候选固定为
`{17,13}`，**永远拿不到 v18**；只有显式声明范围含 18（如 `13..18`、`17..18`、`18..18`）才会收到 v18 表。
`mod.ini` 可选键（`sdk/runtime-mod/mod.ini.example` 已给出示例，`rmtool catalog` 会自动收录）：

```ini
[mod]
# 能力协商：逗号/空格分隔 ID[@min_version]，每个列表最多 16 个；仅精确字符串 "0" 之类的规则不适用于这里
# requires_capabilities = 0x0001, 0x0005@1   # 缺必需能力 => 实例化前失败并列出缺项
# optional_capabilities = 0x0005             # 缺可选能力 => 记日志并继续（允许降级）
# native_abi_min = 17                        # 导出 rmod_abi_min/max 优先于这两项
# native_abi_max = 18
```

| 能力 ID | 名称 | 宿主返回（supported / version） | 说明 |
| --- | --- | --- | --- |
| `0x0001` | `lifecycle` | `1 / 1` | 生命周期阶段钩子 + 阶段/就绪查询（`rm_mod_ready_v1` / `rm_mod_state_v1`，Lua `rm.mod_ready`/`rm.mod_state`） |
| `0x0002` | `environment` | `1 / 1` | 环境查询（`RmEnvironmentV1`；当前只报 client，server/headless 留 U30） |
| `0x0003` | `content32` | `0 / 0` | U28b 占位（>0xffff 的 guest/存档/网络内容 ID），未实现 |
| `0x0004` | `icon16` | `0 / 0` | U29 占位（u16 图标槽），未实现 |
| `0x0005` | `render.effects` | 动态：宿主导出 `rm_native_effects_v1` 时 `1 / 1 / experimental`，否则 `0 / 0` | 区分普通版与启用 Effekseer 的 build；不代表资源库此刻可用 |
| `0x0006` | `content32.catalog` | `1 / 1` | U28a：8 个 catalog-only kind（item/equipment/trait/monster/quest/map/recipe/custom）host 侧 u32 |

- **校验位置**：`rmtool check` 委托 Relink `sdk/runtime-mod/rmod_check.py`；V18 能力键（token 语法、重复 ID、requires/optional
  冲突、未知/保留占位 warning、缺必需能力）与 ABI 范围由它按加载器口径校验。
- **常见报错**：`rmtool explain v18-capability` / `rmtool explain v18-abi`（或 `rmtool explain --check MOD` 自动命中）：
  `bad capability id/token/version`、`missing required capabilities:`、`bad native ABI range vX..vY`、
  `no compatible native ABI: mod needs vX..vY, host supports v13, v17 and v18`、
  `init failed after registering host state; not retrying older ABI`（已注册宿主状态后失败不回退旧 ABI——失败路径要保持无副作用）。
- **旧宿主**：未实现 V18 的宿主忽略 `requires_capabilities`/`optional_capabilities`/`native_abi_*`，仍按 `{17,13}` 加载；
  `rm.capability(id)` 返回 0 表示该宿主不支持此能力（未知/不可用均返回 0，不抛错）。
- **不要**用新头文件编译却只声明接受 v17/v13 的模组做整表拷贝（`RmHostApi copy = *api;` 会按 1016 B 读越过旧视图）；按字段访问或检查 `api->size`。
- 设计/边界以 Relink 的 `docs/RUNTIME-MODS-ABI-V18-RFC.md`、`docs/RUNTIME-MODS-NATIVE-ABI-POLICY.md`「V18 表」与 `docs/RUNTIME-MODS-API.md` §11 为准；本仓库只提供工具侧提示与解释。

## 依赖与检查 · Dependencies and diagnostics

`rmtool deps` 与 `rmtool load-plan` 解析同一套 `mod.ini` 依赖契约（对齐上游 `rmod_check.py` / `rmod_list.py` 与加载器，2026-12-30 起支持六段 + `provides` 别名）：

| 段 / 键 | 语义 / Semantics |
| --- | --- |
| `[dependencies]` | 硬依赖：缺失/无效/版本不满足/加载失败 → 该模组不加载（`deps` error；`load-plan` failed） |
| `[optional_dependencies]` | 可选：缺席 OK（warning/absent）；存在且已加载但版本不满足 → 失败（`deps` 按本工具约定给 warning；`load-plan` failed） |
| `[conflicts]` | 硬冲突：已安装且可加载、版本匹配 → 失败 |
| `[recommends]` | advisory：缺失/无效/版本不满足 → warning，不失败 |
| `[suggests]` | advisory（提示级）：同上，只 warning |
| `[soft_conflicts]` | advisory：匹配的已加载 provider → warning，不失败 |
| `[mod] provides = a, b` | 别名（逗号/空格/制表符；`[A-Za-z0-9._-]{1,48}`，≤16，唯一，不能等于自身 id）；用于六段与 `[load_order] after/before` |
| `[load_order]` | `after`/`before`；支持别名；缺失/禁用/无效目标只 warning/ignored；环为 error |

- **别名解析**：精确 mod id 优先（命中精确 id 时别名 provider 被忽略）；无精确 id 时解析为所有声明该别名的同级模组；只有结构合法（可加载）的 provider 满足依赖。`required`/`optional` 任一匹配 provider 即满足；`conflicts`/`soft_conflicts` 任一匹配即触发；`recommends`/`suggests` 任一匹配即满足；`after`/`before` 等待全部目标。别名参与依赖/冲突/advisory/环；自引用（精确或别名）硬档 error、advisory 档 warning。
- **重复目标**：同一目标名在六段中只能出现一次；跨段重复 → `duplicate-dependency` error（保留第一处声明）。
- **advisory 不失败**：`recommends`/`suggests`/`soft_conflicts` 只产生 warning（`deps` 的 `issues` 中 severity=warning；`load-plan` 的 `advisories` 列表），不影响 `ok`、退出码与顺序；`release --report-only` 仍 `ok=true`（advisory 进 warnings）。
- **环**：使用 loader 等待模型（`after`/`before` 等全部目标；`required`/`optional` 等任一匹配 provider，避免多 provider 假环）。`deps` 输出基本环 `cycles: [[a,b,a]]` 与带参与者+边的 error（`mod.ini: dependency cycle: a -> b -> a (a requires b; b requires a)`；`load-order cycle` 同理），环成员与被阻塞者按发现顺序追加到 `order`；`load-plan` 输出 `dependency/load-order cycle among: <全部 pending 参与者> (<边列表>)`，pending 标 `blocked`、`order` 只含已就绪者。
- **`deps TARGET [--siblings DIR] [--json]`**：单模组或 siblings 根目录（`--siblings` 覆盖兄弟根）。`--json` 顶层键：`tool, command, target, siblings, ok, mods, aliases, edges, conflicts, soft_conflicts, advisories, load_order, order, cycles, issues, errors, warnings`。`mods[]` 含 `provides`；`aliases: {alias: [provider ids]}`；`edges[]` 旧形状 `{from,to,range,optional,installed,installed_version,satisfied,issue}`，别名解析的边加 `alias: true` 与 `providers: [{id, version}]`；`conflicts[]` 同上；`soft_conflicts[]` 同 `conflicts[]`（`conflict: true` 仅 warning）；`advisories[]` 为 `{from,to,range,tier,installed,installed_version,satisfied,issue}`（`tier` = `recommends`/`suggests`；别名加 `alias`/`providers`）。旧字段/旧边形状不变（向后兼容）。
- **issue codes**：manifest（error，模组排除出 `order`）：`bad-manifest`、`bad-id`、`bad-version`、`bad-range`、`bad-provides`、`id-mismatch`、`duplicate-dependency`、`duplicate-id`；`self-dependency`（硬档 error / advisory 档 warning）、`self-conflict`（`[conflicts]` error / `[soft_conflicts]` warning）。硬检查：`missing-dependency`、`version-mismatch`（required error / optional warning）、`peer-invalid`（required error；optional/conflict/advisory warning）、`conflict`、`load-order-missing`/`load-order-invalid`/`load-order-self`（warning）、`dependency-cycle`/`load-order-cycle`（error）。advisory（永不失败）：`recommends-missing`/`recommends-mismatch`/`recommends-invalid`、`suggests-missing`/`suggests-mismatch`/`suggests-invalid`、`soft-conflict`、`peer-invalid`（warning）。
- **`load-plan PATH... [--json | --dot]`**：读取所选目录与各自 `enabled.txt`（`# off: id` 禁用、首次出现定优先级）；根目录只取直接子目录，单独传模组时不自动加入兄弟目录。`--json` 键：`format, ok, mods, aliases, edges, order, advisories, problems`；`edges[]` 含 `recommends`/`suggests`/`soft_conflicts`（advisory 边，状态 `ok`/`missing`/`version-mismatch`/`disabled`/`invalid`/`soft-conflict` 等）、`after`/`before`；别名边附 `alias: true`/`providers: ["id version"]`；`advisories` 为 `"<mod>: <kind> <target> <range>: <status>..."` 字符串列表，不进 `problems`、不影响退出码。退出 0/1/2 = 无硬问题/有 `problems`/参数或 IO 错误。
- 两者只看声明，不执行模组、不加载 SDK、不验证 Hook/资源/实际内容 ID；最终以真实游戏日志/F1 与 `rmod_check`/`rmod_list --check` 为准（`rmtool check`/`list` 委托上游，已原生支持新段/provides/advisory）。
- 示例：`examples/tiers-demo/`（`lib-a` provides `shared-lib`、`lib-b` provides `shared-extra`、`nice` provides `nice-lib`、`rival`、`user` 使用 required/recommends/suggests/soft_conflicts + `after = shared-extra`）。`python3 -m rmtool deps examples/tiers-demo`、`python3 -m rmtool load-plan examples/tiers-demo --json`；真实对照见 [evidence](evidence/2026-12-30-rmtools-manifest-tiers.md)。
- 错误解释：`rmtool explain` 新增 `bad-provides`、`deps-alias`、`deps-advisory` 主题，`deps` 覆盖带边环/重复目标/自引用；`rmtool preset show manifest-tiers-provides` 提供可复制的 `mod.ini` 骨架。

`deps TARGET [--siblings DIR]` analyzes one mod or a sibling root; `load-plan` reads `enabled.txt` and plans the selected set. Neither requires an SDK or executes mods. Both share the six dependency/conflict/advisory sections (`dependencies`, `optional_dependencies`, `conflicts`, `recommends`, `suggests`, `soft_conflicts`), `[mod] provides` aliases (exact id wins; otherwise every provider of the alias; only loadable providers satisfy a dependency), and the loader wait model: `after`/`before` wait for all resolved targets while `required`/`optional` wait until at least one matching provider is ready. Advisory tiers (`recommends`/`suggests`/`soft_conflicts`) only produce warnings (`deps.issues` with warning severity, `load-plan.advisories`) and never fail `ok`/exit codes or `release --report-only`. A target name may appear in only one of the six sections (duplicate => `duplicate-dependency`). Cycles report participants and resolved edges (`dependency cycle: a -> b -> a (a requires b; b requires a)`; `load-plan`: `dependency/load-order cycle among: a, b, tail (...)` with pending mods marked `blocked`).

`deps --json` remains backward compatible for old fields/edges and adds `mods[].provides`, `aliases`, `soft_conflicts`, `advisories`; alias-resolved edges/entries add `alias: true` and `providers: [{id, version}]`; new issue codes are listed above. `load-plan --json` adds `aliases`/`advisories`, advisory edge kinds, and `alias`/`providers` on alias edges (old edge shape otherwise unchanged).

```sh
python -m rmtool load-plan rmtool-out --dot > deps.dot
python -m rmtool load-plan rmtool-out --json
python -m rmtool deps examples/tiers-demo --json
python -m rmtool load-plan examples/tiers-demo --json
```

`edges` 从声明方指向目标，`order` 给出预计加载顺序。退出 0 表示未发现声明问题，1 表示存在问题，2 表示参数、目录或 SDK 错误。依赖检查不会运行模组或验证 Hook、资源、实际内容占号和入口文件。另用 `check --json` 检查单个模组，`results[].hints` 按主题合并修复建议，保留原始诊断和退出码。

Edges point from the declaring mod to its target. Use `order` for the predicted order. Exit codes are 0 for clean, 1 for declared problems and 2 for invalid input or I/O errors. This does not load mods or check hooks, resource collisions, live content IDs or entry files. Use `check --json` for per-mod diagnostics. The additional `hints` array groups matching advice without changing the SDK result.

## 翻译与安装 · Translation and installation

`locale fill` 默认只预览。`--create` 允许创建指定语言文件，`--replace-empty` 使用参考值补空，`--write` 执行写入。非空译文会保留。发现重复键、解析错误、空参考值或链接目标时先修复。写入失败会尝试恢复原文，若其他程序同时修改文件，请查看错误中的备份路径。

Preview first. Enable `--create` for missing target files, `--replace-empty` for blank strings and `--write` to apply. Nonempty translations are preserved. Fix duplicate keys, parse errors, blank reference values and linked targets first. On write failure the tool tries to restore earlier files and reports recovery paths if restoration is unsafe.

工作台覆盖安装会把旧模组保留在游戏根目录的 `.rmworkbench-install-*/previous/<id>`，日志给出具体路径。退出游戏后可先移开新版，再把旧目录恢复到 `runtime_mods`。安装不会修改启停配置。Relink 可能自动启用新放入的模组。

Workbench keeps the previous installation under `.rmworkbench-install-*/previous/<id>` in the game root. See the log for its exact location. Close the game, move the new folder aside and restore the previous one under `runtime_mods` if needed. Installation leaves enablement settings untouched. Relink can auto-enable new folders.

## 发布与 CI · Release and CI

`release MOD_DIR` 把校验与发布串成一条流水线：check、audit、inspect、locale 与 deps 全部记录；`--report-only` 只读输出，适合在发布前审阅（exit 0 就绪 / 1 有阻断问题 / 2 致命错误）。默认模式在 `--out DIR`（默认 `dist/`）生成 `<id>-<version>.rmod`，并写 `release.json` 与 `RELEASE.md`；设置 `--key PRIVATE.pem --pub PUBLIC.pem` 时使用 Ed25519 签名并独立验签，只有 `--key` 时给出未独立验签警告；`--pub` 无 `--key` 视为错误。已存在归档/报告默认拒绝覆盖，需要 `--force`；校验未通过时不会创建输出目录。`audit` 的 medium/high 风险不会阻断，但会写入警告和清单；`release.json` 与 `RELEASE.md` 不含时间戳，相同输入/密钥产物可复现。

`release MOD_DIR` runs check, audit, inspect, locale and deps and records them. `--report-only` writes nothing (exit 0 ready / 1 blocking issue / 2 fatal). By default it packs `<id>-<version>.rmod` into `--out` (default `dist/`), verifies it and writes `release.json` + `RELEASE.md`. Pass `--key PRIVATE.pem --pub PUBLIC.pem` for Ed25519 signing with independent verification; `--key` alone warns that the signature was not independently verified; `--pub` without `--key` is an error. Existing archives/reports are refused unless `--force`; a failed validation does not create the output directory. Audit medium/high risk is non-blocking but recorded. Reports contain no timestamps, so signed archives and reports are reproducible.

`release --archive [--archive-name FILE]` 在打包/验签（及可选 `--with-index`）全部成功后额外生成确定性发布归档 `<out>/<id>-<version>-release.zip`（`--archive-name` 改为 `--out` 内的纯文件名；默认名由归档名派生）：只含本次运行产物 `.rmod`、`release.json`、`RELEASE.md`、可选 `index.json`/`index.json.sig` 以及按文件名排序、`sha256sum -c` 兼容的 `SHA256SUMS`（`<64 位小写 hex>  <文件名>`；也接受 ` *` 二进制标记）。ZIP 条目按字典序写入，固定 1980-01-01 00:00:00 时间戳、Unix `0644` 权限（`create_system=3`，Windows 上也一样）、`ZIP_STORED` 不压缩（不依赖 zlib 版本）。归档在临时目录生成后原子 `os.replace` 发布；已有同名归档（默认名或 `--archive-name`）需 `--force`；不能与 `--report-only` 组合（fatal 2）；校验/验签失败不发布任何文件，`--with-index` 失败时不生成发布归档（`bundle: null`，沿用既有策略保留 `.rmod`/索引/报告并追加 `bundle: not created because the release did not succeed` 错误，exit 1）。归档的 `sha256`/`size`/`entries`/`manifest_sha256` 记录在 `release.json` 的 additive `bundle` 字段、`--json` 与人类输出（`bundle:` 段）；原 `archive` 字段仍描述 `.rmod`，默认（不带 `--archive`）行为与 JSON 键序完全不变。ZIP 内嵌的 `release.json` 是“归档前清单”（与发布版相同但**没有** `bundle` 键——文件不能记录所在 ZIP 自身的 sha256）；`<out>/release.json` 与 `--json` 才带 `bundle`。只打包本次显式产物：私钥/密钥、临时文件、`--out` 中陈旧或无关文件、`--out` 外路径（即使 `--key` 指向 `--out` 内文件）都不会进入归档；条目名仅允许扁平安全字符（无绝对路径/`..` 路径段/反斜杠/重复/目录/符号链接/加密项）。**确定性范围**：相同输入 + 相同 `--out` 路径 + 相同 Python/zipfile 版本时重建逐字节一致（`--force` 重跑可验证；ZIP 元数据已固定，故不随 umask/平台变化）；报告与 `SHA256SUMS` 记录绝对 `--out` 路径，换 `--out` 会改变 `release.json`/`RELEASE.md`/ZIP；`--with-index` 时上游 `index.json` 若不稳（或索引了整个 `--out` 中其他归档）也会影响归档内容，本仓库不改写上游索引。`rmtool release --verify-archive FILE [--json]` 为只读校验模式（`rmtool release MOD_DIR --verify-archive FILE` 额外用 `MOD_DIR/mod.ini` 交叉校验 `release.json` 的 id/version）：不需要 Relink 检出、不调用上游、不写任何文件；校验 ZIP 可读/CRC、条目名安全扁平、恰好一个 `.rmod` + `RELEASE.md`/`release.json`/`SHA256SUMS` 及可选 `index.json`/`index.json.sig`（拒绝未知/重复/目录/符号链接/加密条目）、`SHA256SUMS` 排序/覆盖/哈希、`release.json`（`command=release`、`mode=pack`、`ok=true`、`errors=[]`、无内嵌 `bundle`、`archive` 的 sha256/size/signed/verified 与 `.rmod` 字节一致、`archive.path` 文件名匹配）、以及 `index.json` 与 `release.json.index`/归档条目一致、`index.json.sig` 格式（`ed25519:<base64 64 字节>\n`）。退出码：0 有效、1 校验失败（报告打印）、2 致命（缺文件/参数冲突/不可读；仅 stderr）；`--verify-archive` 不能与 `--archive`/`--archive-name`/`--with-index`/`--report-only`/`--force`/`--key`/`--pub`/`--out`/`--siblings` 组合（fatal 2）。**限制**：`--verify-archive` 不验证 Ed25519 签名（只校验格式并给警告）；发布者身份仍要用 pin 的公钥执行 `rmtool pack verify <rmod> --ed25519-pub` / `rmtool install ... --index-sig ... --pub`；`SHA256SUMS` 是完整性清单而非签名——能整体重写 ZIP 与 `SHA256SUMS` 的攻击者仍可通过 `--verify-archive`。

`release --archive [--archive-name FILE]` additionally builds a deterministic release bundle `<out>/<id>-<version>-release.zip` after a fully successful pack/verify (and optional index): exactly this run's `.rmod`, `release.json`, `RELEASE.md`, optional `index.json`/`index.json.sig`, plus a sorted `sha256sum -c` compatible `SHA256SUMS`. ZIP entries are written in lexicographic order with fixed 1980-01-01 timestamps, Unix `0644` modes (`create_system=3`, also on Windows) and `ZIP_STORED` (no zlib-version dependence). The ZIP is built in the staging directory and moved into `--out` with one atomic `os.replace`; an existing bundle (default or `--archive-name`) needs `--force`; `--archive` cannot be combined with `--report-only` (fatal 2); validation/verify failures publish nothing and an index failure produces no bundle (`bundle: null`, while the existing archive/index/report failure policy is kept and `bundle: not created because the release did not succeed` is appended). The bundle's `sha256`/`size`/`entries`/`manifest_sha256` are recorded under the additive `bundle` field in `release.json`, `--json` and human output; the existing `archive` field still describes the `.rmod`, and default (no `--archive`) behavior and JSON key order are unchanged. The `release.json` embedded in the ZIP is the pre-bundle manifest (same as the published one minus `bundle`, since a file cannot record its own ZIP's sha256); only `<out>/release.json` and `--json` carry `bundle`. Only artifacts produced by the run are bundled — private keys, secrets, temp files, stale/unrelated files in `--out` and paths outside `--out` are never included (even when `--key` points inside `--out`). Determinism scope: identical inputs + same `--out` path + same Python/zipfile version rebuild byte-identically (`--force` verifies it; fixed ZIP metadata removes umask/platform variation); reports and `SHA256SUMS` record absolute `--out` paths, so a different `--out` changes them; with `--with-index`, volatile upstream `index.json` bytes (or indexing other archives in `--out`) also affect the bundle, and the upstream index is not rewritten here. `rmtool release --verify-archive FILE [--json]` is read-only and needs no Relink checkout and writes nothing (`rmtool release MOD_DIR --verify-archive FILE` also cross-checks the recorded mod id/version against `MOD_DIR/mod.ini`): it verifies ZIP readability/CRCs, safe flat entry names, exactly one `.rmod` + `RELEASE.md`/`release.json`/`SHA256SUMS` and optional `index.json`/`index.json.sig` (unknown/duplicate/directory/symlink/encrypted entries are rejected), sorted/complete/matching `SHA256SUMS`, `release.json` consistency (`command=release`, `mode=pack`, `ok=true`, `errors=[]`, no embedded `bundle`, `archive` sha256/size/signed/verified matching the `.rmod` bytes and `archive.path` basename), and `index.json` vs `release.json.index`/archive entry plus `index.json.sig` format. Exit codes: 0 valid, 1 verification failure (report printed), 2 fatal (missing file/bad flags/unreadable; stderr only); `--verify-archive` cannot be combined with `--archive`/`--archive-name`/`--with-index`/`--report-only`/`--force`/`--key`/`--pub`/`--out`/`--siblings` (fatal 2). **Limits:** `--verify-archive` does not verify Ed25519 signatures (format check + warning only) — use a pinned public key with `rmtool pack verify <rmod> --ed25519-pub` / `rmtool install ... --index-sig ... --pub` for publisher authenticity; `SHA256SUMS` is an integrity manifest, not a signature: an attacker who rewrites the whole ZIP and `SHA256SUMS` still passes `--verify-archive`.

`ci init [MOD_DIR]` 为模组仓库写入 `.github/workflows/rm-mod.yml`：Linux + Windows 矩阵克隆公开 `MHGUXX-Relink`（`--relink-ref`，默认 `master`），运行 `rmod_check`/`rmod_audit`/`rmod_pack pack+verify` 并上传 `.rmod`。仓库根目录就是模组时，工作流先用 `git archive HEAD` 暂存到 `.rm-ci/<id>`，并剔除 `.git/.github/.gitignore/.gitattributes/.gitmodules/.rm-ci/dist`（`tar` 不可用时回退 `git ls-files`），再交给 SDK 工具；子目录模组直接使用相对路径。`runner.temp` 等表达式只在 step 级 `env`（job 级会令 GitHub 拒绝工作流）。`--dry-run` 只打印 YAML；已存在需 `--force`。默认工作流不依赖本仓库或密钥，签名步骤仅作为注释示例（包含所需 `pip install cryptography` 的注释步骤）；加 `--sign` 生成可执行 Ed25519 签名/验签工作流（GitHub Secrets `RM_SIGNING_KEY_B64` + `RM_PUBLIC_KEY_B64`，base64 编码 PEM；详见下节「签名、CI 签名与信任锚/密钥轮换」）。**已在真实 GitHub Actions 验证**（默认无 secret 工作流）：root 布局、子目录布局、含空格/Unicode 路径、commit SHA ref、`workflow_dispatch`、`git ls-files` 回退在 ubuntu-latest + windows-latest 全部通过；上传归档仅含 mod 文件（不含 `.git/.rm-ci/dist/.github`）。

`ci init [MOD_DIR]` 为模组仓库写入 `.github/workflows/rm-mod.yml`：Linux + Windows 矩阵克隆公开 `MHGUXX-Relink`（`--relink-ref`，默认 `master`），运行 `rmod_check`/`rmod_audit`/`rmod_pack pack+verify` 并上传 `.rmod`。仓库根目录就是模组时，工作流先用 `git archive HEAD` 暂存到 `.rm-ci/<id>`，并剔除 `.git/.github/.gitignore/.gitattributes/.gitmodules/.rm-ci/dist`（`tar` 不可用时回退 `git ls-files`），再交给 SDK 工具；子目录模组直接使用相对路径。`runner.temp` 等表达式只在 step 级 `env`（job 级会令 GitHub 拒绝工作流）。`--dry-run` 只打印 YAML；已存在需 `--force`。默认工作流不依赖本仓库或密钥，签名步骤仅作为注释示例（包含所需 `pip install cryptography` 的注释步骤）；加 `--sign` 生成可执行 Ed25519 签名/验签工作流（GitHub Secrets `RM_SIGNING_KEY_B64` + `RM_PUBLIC_KEY_B64`，base64 编码 PEM；详见下节「签名、CI 签名与信任锚/密钥轮换」）。`ci keys`/`ci secrets` 自动生成配套密钥并设置/查看/吊销两个仓库 secrets（`gh`；base64 只经 stdin、不落命令行与日志；`--dry-run`/`--json`），见下节。**已在真实 GitHub Actions 验证**（默认无 secret 工作流）：root 布局、子目录布局、含空格/Unicode 路径、commit SHA ref、`workflow_dispatch`、`git ls-files` 回退在 ubuntu-latest + windows-latest 全部通过；上传归档仅含 mod 文件（不含 `.git/.rm-ci/dist/.github`）。

`ci init [MOD_DIR]` writes `.github/workflows/rm-mod.yml` for a mod repository: a Linux + Windows matrix clones public `MHGUXX-Relink` (`--relink-ref`, default `master`), runs check/audit/pack/verify and uploads the `.rmod`. For a repo-root mod it stages tracked files with `git archive HEAD` into `.rm-ci/<id>` first and prunes `.git/.github/.gitignore/.gitattributes/.gitmodules/.rm-ci/dist` (falling back to `git ls-files` if `tar` is unavailable); subdirectory mods use their relative path directly. `runner.temp` expressions live only in step-level `env` (job-level is rejected by GitHub). `--dry-run` prints YAML only; an existing file needs `--force`. The default workflow depends on neither this tool repo nor secrets; the signing step is a commented example (including the commented `pip install cryptography` step). With `--sign` it emits an executable Ed25519 signing/verification workflow reading GitHub Secrets `RM_SIGNING_KEY_B64` + `RM_PUBLIC_KEY_B64` (base64-encoded PEM; see "Signing, CI signing and trust anchors" below). `ci keys`/`ci secrets` automate key generation and setting/status/revoking both repository secrets through `gh` (base64 only via stdin, never argv or reports; `--dry-run`/`--json`); see the signing section. Verified on real GitHub Actions (default secret-free workflow): root and subdirectory layouts, spaces/Unicode paths, commit-SHA refs, `workflow_dispatch` and the `git ls-files` fallback all passed on ubuntu-latest + windows-latest; uploaded archives contain only mod files.

## 签名、CI 签名与信任锚/密钥轮换 · Signing, CI signing and trust anchors

### 密钥与归档/索引签名 · Keys, archives and index signatures

- 生成密钥（需要 Python `cryptography`）：`python -m rmtool pack keygen --out keys`（等价于上游 `rmod_pack.py keygen --out keys`）→ `keys/ed25519.key`（Ed25519 私钥 PEM，**绝不提交/不进仓库/不贴日志**）+ `keys/ed25519.pub`（公钥 PEM，可提交/公开）。
- 归档签名/验签：`rmtool pack pack MOD -o dist/mod.rmod --ed25519-key keys/ed25519.key`；`rmtool pack verify dist/mod.rmod --ed25519-pub keys/ed25519.pub`（或上游 `rmod_pack.py` 同名参数；`release --key keys/ed25519.key --pub keys/ed25519.pub` 自动 pack + 独立验签）。只给 `--key` 会提示未独立验签。
- 索引签名/验签：`rmtool index DIR --sign-key keys/ed25519.key [--sig-out FILE]` 写 `index.json.sig`；`rmtool install index.json ID --index-sig index.json.sig --pub keys/ed25519.pub --dest runtime_mods` 在解析索引/任何写入前按索引原始字节验签；`rmtool release --with-index --key keys/ed25519.key --pub keys/ed25519.pub` 同时签名归档与索引；篡改索引/缺失或错误公钥 → exit 1 且不写目标。
- HMAC（`--key FILE`）是共享密钥，只适合本地/离线校验，不用于公开发布；对外发布用 Ed25519 公钥信任。

### 信任锚 · Trust anchor

- 发布时同时公布 `keys/ed25519.pub` 与其 **SHA-256 指纹**（对公钥 PEM 文件原始字节计算）：
  `python -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('keys/ed25519.pub').read_bytes()).hexdigest())"`（或 `sha256sum keys/ed25519.pub` / `Get-FileHash`）。
- 使用者拿到公钥后先独立核对指纹（来自发布说明、README、仓库 commit 或签名公告；**不要**直接信任与归档一起下载、未经核对的公钥文件），一致后再 `pack verify ... --ed25519-pub` / `install --index-sig ... --pub`。
- 指纹写进发布说明/README；同一密钥可同时签归档与索引，也可按用途分密钥并分别公布指纹。`release.json`/`RELEASE.md` 记录归档 sha256 与签名验证状态，但不替代外部固定的公钥指纹锚点。

### CI 签名 · CI signing (`rmtool ci init --sign`)

- 默认 `ci init` 输出与之前完全一致：无 `secrets.` 引用，签名步骤全是注释；`ci init --sign` 生成可执行的 Ed25519 签名/验签工作流（其余 checkout/clone/check/audit/upload 保持一致）。
- 仓库 Secrets（Settings → Secrets and variables → Actions，或 `gh secret set`）：`RM_SIGNING_KEY_B64` = `keys/ed25519.key` PEM 的 base64；`RM_PUBLIC_KEY_B64` = `keys/ed25519.pub` PEM 的 base64。base64 让多行 PEM 成为单行 secret：
  ```sh
  python -c "import base64,pathlib; print(base64.b64encode(pathlib.Path('keys/ed25519.key').read_bytes()).decode())" | gh secret set RM_SIGNING_KEY_B64
  python -c "import base64,pathlib; print(base64.b64encode(pathlib.Path('keys/ed25519.pub').read_bytes()).decode())" | gh secret set RM_PUBLIC_KEY_B64
  ```
  （Windows/macOS/Linux 的 Python 命令相同；也可在网页粘贴 base64 字符串。不要把私钥提交到仓库或写进 workflow/YAML/日志。）
- 工作流行为：两个 secrets 都存在 → 安装 `cryptography` → 解码到 `$RUNNER_TEMP/rm_signing.key`/`rm_signing.pub` → `rmod_pack pack --ed25519-key` → `rmod_pack verify --ed25519-pub` → 上传签名 `.rmod`；pack 后立即 `rm -f` 临时私钥。两个都缺失 → `::warning::` 并回落未签名 pack+verify（fork PR 不会收到 secrets）。只设 `RM_SIGNING_KEY_B64` 缺公钥、或只设公钥缺私钥 → 失败并给出明确报错（不会静默产出不可验证/未签名结果）。
- 安全边界：工作流用 `pull_request`（**不要**改成 `pull_request_target` 再 checkout PR 代码）；同仓库有写权限者本就能读 secrets，生产仓库建议用 GitHub Environment 保护/审批 secrets；fork PR 自动降级为未签名；临时密钥只写 `$RUNNER_TEMP` 并清理。
- 该工作流只产出单模组 `.rmod`，不在 CI 内生成/签名 `index.json`；索引签名用 `release --with-index --key --pub` 或 `index --sign-key` + `install --index-sig --pub`（本地或单独 release workflow，用同一对密钥解码成临时 PEM 文件后传参）。

### 自动配置密钥与 secrets · Automated key/secret setup (`rmtool ci keys` / `rmtool ci secrets`)

> 手动流程（`pack keygen` + `gh secret set` 一行命令）**仍然有效**；`ci keys`/`ci secrets` 只是把同一格式的密钥生成、base64 编码、`gh secret set/delete/list` 串起来：调用 `gh` 前校验密钥配对，base64 只经 stdin 传递，输出中擦除密钥材料。需要 Python `cryptography`（`ci keys` 与 `ci secrets set` 校验密钥对）与 GitHub CLI `gh`（`ci secrets` 非 dry-run；本机实测 gh 2.108.0）。

- **生成密钥对**：`rmtool ci keys --out keys-ci [--force] [--json]`
  - 与 `pack keygen` 相同 PEM 格式：`keys-ci/ed25519.key`（私钥，0600）、`keys-ci/ed25519.pub`（公钥，0644），另写单行 base64 文件 `keys-ci/ed25519.key.b64`（0600）/ `keys-ci/ed25519.pub.b64`（0644，无尾随换行）——即 `RM_SIGNING_KEY_B64` / `RM_PUBLIC_KEY_B64` 的值。
  - 打印公钥 PEM 原始字节的 **SHA-256 指纹** 与下一步；**绝不**在 stdout/stderr/JSON 中打印私钥 PEM 或私钥 base64（`--json` 只含 `fingerprint` 与可公开的 `public_key_b64`；私钥只落 `ed25519.key`/`ed25519.key.b64` 文件）。四个文件中任意一个已存在时默认拒绝（exit 2），`--force` 才整体覆盖；轮换建议写到新目录。
- **设置两个 secrets**：`rmtool ci secrets --repo OWNER/REPO --key-dir keys-ci [--dry-run] [--no-verify] [--json]`（等价写法 `ci secrets set ...`）
  - 先校验 `ed25519.key`/`ed25519.pub` 是合法 Ed25519 且**互相配套**（不配套直接 exit 2、不调用 `gh`——避免“只换一个 secret”的失配状态）；随后依次 `gh secret set RM_SIGNING_KEY_B64 --repo OWNER/REPO`、`gh secret set RM_PUBLIC_KEY_B64 --repo OWNER/REPO`，base64 值**只经 stdin** 传入，不出现在 argv/命令行/进程列表；默认再用 `gh secret list --repo OWNER/REPO --json name,updatedAt` 确认两个名字都在（`--no-verify` 跳过），报告 `verified`/`state`/`present`/`missing`。不打印任何 secret 值；`gh` 的 stdout/stderr 在展示或写入 JSON 前会擦除已知 base64/PEM 与 PEM 块（`***REDACTED***`）。
  - `--dry-run` 只校验本地参数/密钥对并打印将要执行的 `gh` 命令（不需要 `gh`、不调用 `gh`、不改仓库）；`--json` 的 `planned` 列出这些命令。
  - 退出码：0 成功；1 `gh` 操作/校验失败（含部分成功：报告 `set`/`failed`/`not_attempted`，并明确提示配置已不一致、需重跑或 `--revoke`）；2 致命（参数/仓库名非法、密钥缺失/不合法/不配套、找不到 `gh`）。`gh` 未登录/无权限/仓库不存在时给出对应 hint（`gh auth login`、token 权限、`--repo` 核对）。
- **查看状态**：`rmtool ci secrets --repo OWNER/REPO --status [--json]`（或 `ci secrets status ...`）：只调用 `gh secret list`，列出两个 secret 哪些存在/更新时间与 `state`（`configured`/`incomplete`/`absent`），**从不读取或打印值**；`incomplete` 时警告 workflow 会 fail-fast。旧版 `gh` 不支持 `secret list --json` 时回退解析纯文本表（已用 fake gh 覆盖；真实环境只实测 gh 2.108.0）。
- **吊销**：`rmtool ci secrets --repo OWNER/REPO --revoke [--dry-run] [--json]`（或 `ci secrets revoke ...`）：先 `gh secret list` 判断存在性（不存在的不调用 delete，记为 `already_absent`；delete 返回 404 也按已不存在容忍），再删除存在的 secret，最后再次 `gh secret list` 确认两者都不在。**只删 secrets，不触碰任何密钥文件或已发布归档**；输出 warning：已有签名/已发布归档仍然有效，必须把旧公钥指纹从信任锚移除，并在疑似泄露时轮换；`--dry-run` 不调用 `gh`。
- **限制**：`gh` 没有“一次原子更新多个 secret”的 API，`ci secrets set` 是两次顺序 `gh secret set`（毫秒级窗口）；若恰有 workflow 在两次调用之间启动，会用不配套的一对去签名/验签，在 Verify 步骤以 `ed25519 signature mismatch` fail-fast（不会上传“看似成功”的错配归档）——与手工流程相同，建议在无并发运行时轮换。`ci secrets` 只管理仓库级 secrets（`--repo OWNER/REPO`，不支持 GitHub Environment secrets 或 GHES host 前缀）；fork PR 仍不接收 secrets；`gh` 认证/权限/网络失败只做错误分类与提示，不自动重试；脱敏覆盖已知 base64/PEM 值与 PEM 块，不保证识别任意变形后的密钥文本（不要把 `gh` 输出直接贴到公开日志）。

### 密钥轮换与吊销 · Key rotation and revocation

1. 预生成新密钥对（如 `rmtool ci keys --out keys-20270101`，或 `rmtool pack keygen --out keys-20270101`）；准备好新公钥+指纹与新私钥（仅放入 secret）。
2. **双公布窗口**：发布说明/README 同时列出旧、新公钥及指纹；旧制品继续用旧公钥验证，新制品用新密钥签名。
3. 更新两个 CI secrets：`RM_SIGNING_KEY_B64` 与 `RM_PUBLIC_KEY_B64` 必须同时换成配套的新密钥（只换一个会使验签失败，工作流会明确报错）。推荐一条命令：`rmtool ci secrets --repo OWNER/REPO --key-dir keys-20270101`（可先 `--dry-run` 预览；不配套的密钥对会在调用 `gh` 前被拒绝；成功后自动 `gh secret list` 校验；用 `--status` 复核）。手工 `gh secret set` 两行仍等价；无需因轮换改 workflow（除非同时改 secret 名，不建议）。两次 `gh secret set` 非原子，建议在无并发 workflow 运行时轮换（中间态会 fail-fast，见上节限制）。
4. 用新密钥签名/发布后续版本；索引也签名时用新 `--sign-key` 重签索引并同步 `--pub`/`--index-sig`。
5. 旧版本归档/索引保留原签名与旧公钥/指纹，直到不再支持；不要用新私钥重签旧归档冒充原发布。
6. **疑似泄露**：立即换新密钥（两个 secret 一起；或先 `rmtool ci secrets --repo OWNER/REPO --revoke` 停用签名，确认两个 secret 都删除后，再发布新公钥+指纹并用 `--key-dir` 设置新密钥）、从信任列表移除旧指纹、重签/重发受影响制品并公告；旧指纹不再列为有效。`--revoke` 只删除 secrets，**不会**使已有签名/旧归档失效——必须另行公告旧指纹退役。
7. 轮换后同步更新发布说明/README 中的指纹与示例；`ci init --sign --force` 仅在 workflow 机制需要变化时重生成。

### 验证与边界 · Verification and limits

- 测试：`tests/test_ci.py` 覆盖 `--sign` YAML 结构/steps/条件/密钥名/密钥卫生/YAML 解析/`--sign --dry-run`/`--force` 切换/错误 payload/`--help`/嵌入的 base64 解码命令实跑；默认 `ci init` 输出逐字节不变（既有测试 + JSON 新增 `sign`/`secrets` 字段断言）。`tests/test_ci_keys.py`（32 tests）用 PATH 上的 fake `gh`（记录 argv/stdin、维护 JSON secret 状态）覆盖：`ci keys` 文件/0600 权限/单行 base64/指纹/私钥不落 stdout/JSON/`--force` 轮换/输出错误；`ci secrets` 的 set（base64 只经 stdin、argv 无密钥）、status、revoke（含幂等、只缺一个、404 race 容忍）、`--dry-run` 不调用 `gh` 且无 `gh` 也可用、JSON schema、缺 `gh`、认证/权限/404 错误分类、部分失败（`set`/`failed`/`not_attempted`/`inconsistent` 提示）、设置后校验失败/缺 secret、不配套/损坏密钥拒绝、非法 `--repo`/选项组合、gh 输出脱敏（`***REDACTED***`）、旧版 `gh` 纯文本 list 回退；有 Relink 检出时还用 `ci keys` 产物实跑上游 `rmod_pack.py pack --ed25519-key`/`verify --ed25519-pub`。
- 测试：`tests/test_ci.py` 覆盖 `--sign` YAML 结构/steps/条件/密钥名/密钥卫生/YAML 解析/`--sign --dry-run`/`--force` 切换/错误 payload/`--help`/嵌入的 base64 解码命令实跑；默认 `ci init` 输出逐字节不变（既有测试 + JSON 新增 `sign`/`secrets` 字段断言）。
- 本地端到端：用真实上游 `rmod_pack.py keygen` → `pack --ed25519-key` → `verify --ed25519-pub` 与 base64 解码命令走通（见 `docs/evidence/2026-12-30-ci-signing-trust.md`）；`ci keys` 生成的真实密钥同样跑通 `pack`/`verify`（`.b64` 解码后也可用）。**真实 GitHub Actions 三态已实跑**（无 secret→`::warning`+未签名成功；仅私钥/仅公钥→`::error` 失败；双 secret→签名+验签通过；实跑发现并修复无 secret 缺 warning 缺陷，见 `docs/evidence/2026-12-30-ci-signing-real-actions.md`）；**自动化 secrets 流程已实跑**：真实临时仓库 `OWNER/rm-ci-secrets-test`（已删）上用 `ci keys` → `ci secrets set` → 签名 run 成功 → 轮换到新密钥 → 旧归档仍用旧公钥验证 → `ci secrets --revoke` → 未签名回落成功；`gh` 404/401 错误提示也实测；见 `docs/evidence/2026-12-30-ci-secrets-automation.md`。fork PR/Environment 行为按 GitHub 文档与条件表达式推导，未单独在 fork 实跑。
- 本地端到端：用真实上游 `rmod_pack.py keygen` → `pack --ed25519-key` → `verify --ed25519-pub` 与 base64 解码命令走通（见 `docs/evidence/2026-12-30-ci-signing-trust.md`）；**真实 GitHub Actions 三态已实跑**（无 secret→`::warning`+未签名成功；仅私钥/仅公钥→`::error` 失败；双 secret→签名+验签通过；实跑发现并修复无 secret 缺 warning 缺陷，见 `docs/evidence/2026-12-30-ci-signing-real-actions.md`）；fork PR/Environment 行为按 GitHub 文档与条件表达式推导，未单独在 fork 实跑。

### English summary

Keys: `rmtool pack keygen --out keys` writes `keys/ed25519.key` (private PEM; never commit) and `keys/ed25519.pub` (public PEM); `rmtool ci keys --out DIR [--force] [--json]` writes the same pair plus single-line base64 secret files (`ed25519.key.b64` 0600 / `ed25519.pub.b64` 0644), prints the public-key SHA-256 fingerprint and next steps, and never prints private key material. Sign archives/indexes with `--ed25519-key`/`--sign-key` and verify with `--ed25519-pub`/`--pub`/`--index-sig`; HMAC `--key` is a shared secret for local/offline use only. Trust anchor: publish `ed25519.pub` together with its SHA-256 fingerprint (over the raw PEM bytes) in release notes/README, verify that fingerprint out-of-band, then verify archives/indexes with the pinned key; `release.json`/`RELEASE.md` record hashes and verification status but do not replace an externally pinned fingerprint. `ci init --sign` emits an executable Ed25519 workflow using repository secrets `RM_SIGNING_KEY_B64` + `RM_PUBLIC_KEY_B64` (base64-encoded PEM): both present → sign + verify; neither → warning + unsigned fallback (fork PRs get no secrets); only one → fail fast with an actionable error; keys are decoded under `$RUNNER_TEMP` and removed after use, and `pull_request` (not `pull_request_target`) is kept. The workflow packages only the `.rmod`; index signing stays in `release --with-index --key --pub` / `index --sign-key` + `install --index-sig --pub`. `rmtool ci secrets --repo OWNER/REPO --key-dir DIR [--dry-run] [--no-verify] [--json]` validates that the Ed25519 pair matches, sets both repository secrets through `gh secret set` with the base64 values piped via stdin (never argv, never printed), verifies both names with `gh secret list` and scrubs secret material from captured gh output; `--status` lists which secrets exist (never values) and `--revoke` deletes both (absent tolerated, verified, existing signatures stay valid — retire the old fingerprint). The manual `gh secret set` path remains supported. Rotation: generate a new keypair (`ci keys` or `pack keygen`), publish old+new public keys/fingerprints during an overlap window, replace both CI secrets together (`ci secrets --key-dir NEW_DIR`, or the two manual `gh secret set` commands; mismatched pairs are refused before any gh call), sign new artifacts/indexes with the new key, keep old releases verifiable with the old key; on suspected compromise rotate both secrets immediately (`ci secrets --revoke` then set the new pair, or overwrite both together), remove the old fingerprint from the trusted set, re-sign/re-publish affected artifacts and announce it. `gh` has no atomic multi-secret update: the two `gh secret set` calls are sequential, and a run started in between fails fast at verification rather than uploading a mismatched archive; `ci secrets` only handles repository-level secrets (`OWNER/REPO`, no Environment/GHES support).

## 分发 · Distribution

`release --with-index` 在打包/验签后对 `--out` 目录运行 `pack index` 生成 `index.json`（签名归档用 `--pub` 校验），索引摘要写入 `release.json`/`RELEASE.md`；`--report-only --with-index` 是错误；索引失败使发布 exit 1 并保留产物/错误信息；`--force` 会先删除旧 `index.json` 再重建。`release --archive` 另生成确定性发布归档 `<out>/<id>-<version>-release.zip`（产物 + `SHA256SUMS`；归档哈希记入 `release.json.bundle`；详见「发布与 CI」）；`release --verify-archive FILE` 只读校验该归档（不需要 Relink 检出）。`release` 默认流程不变（不写 `index.json`/发布归档）。

`rmtool index DIR [--relink PATH] [--out FILE] [--sign-key PRIVATE.pem] [--sig-out FILE] [--key HMAC_KEY_FILE | --pub PUBLIC.pem] [--force] [--json]` 包装上游 `pack index`：默认输出 `DIR/index.json`；已有输出需 `--force`；`--key`/`--pub` 互斥；校验 `format=1` + `mods`；坏归档保留上游索引并 exit 1；JSON 报告 `entries/count/skipped/signature`。`--sign-key` 用 Ed25519 私钥对索引**原始字节**签名，默认写 `<out>.sig`（`index.json.sig`，ASCII `ed25519:<base64>\n`；`--sig-out` 仅配合 `--sign-key`；`--force` 覆盖并清理旧签名；仅在上游 rc0 且索引有效时签名，否则 `signature:null` 并警告）；缺 `cryptography` 时报错并提示 `python -m pip install cryptography`。

`rmtool install INDEX ID [--relink PATH] [--dest DIR] [--pub PUBLIC.pem | --key HMAC_KEY_FILE] [--index-sig FILE] [--force] [--dry-run] [--json]`：默认安装到 `runtime_mods/<id>`；严格校验 mod id、索引条目归档文件名（禁止路径穿越/绝对路径/保留名/符号链接逃逸）与 sha256；`--index-sig` + `--pub` 在解析索引/任何上游调用/写入前验证 Ed25519 索引签名（篡改/格式错误/错误公钥 → exit 1 且不触碰目标；缺 `--pub` → fatal 2；`index_signature` 记入报告）；`--dry-run` 只验证并报告计划、不建目录不写文件；目标已存在需 `--force`；实际安装后运行上游 `rmod_check.py` 复检目标（`ok = installed && verified && check_ok`；复检失败仍保留已安装目录但 exit 1）；输出 `enabled.txt` 说明。`index`/`install` 需要 Relink 检出（`--relink`/`MHGUXX_RELINK`）以调用上游 `rmod_pack.py`；`--json` 致命错误（exit 2）同时输出结构化错误并写 stderr。

`release --with-index` runs `pack index` on `--out` after pack/verify and records the index summary in `release.json`/`RELEASE.md`; when `--key` (Ed25519) is given it also signs `index.json` → `index.json.sig` with the same key and records `index.signature` (`--report-only --with-index` is an error; index/index-signing failures make the release exit 1 while preserving artifacts/errors; `--force` clears old `index.json`/`index.json.sig` first). `release --archive` additionally builds the deterministic release bundle `<out>/<id>-<version>-release.zip` (artifacts + `SHA256SUMS`; its hash is recorded in `release.json.bundle`; see "Release and CI"); `release --verify-archive FILE` verifies such a bundle read-only without a Relink checkout. Default `release` is unchanged.

`rmtool index DIR ...` wraps upstream `pack index` (default `DIR/index.json`; overwrite needs `--force`; `--key`/`--pub` mutually exclusive; validates format/mods; bad archives keep upstream index and exit 1). `rmtool install INDEX ID ...` installs to `runtime_mods/<id>` (default), validates id/entry filename against traversal/absolute/reserved/symlink escape and index sha256, supports `--dry-run` (no writes), refuses existing targets without `--force`, and re-checks the installed target with upstream `rmod_check.py` (`ok = installed && verified && check_ok`). Both need a Relink checkout (`--relink`/`MHGUXX_RELINK`); fatal errors with `--json` emit a structured payload and stderr.

## 移植工具体检 · Ports doctor

`ports doctor [--ndk PATH] [--relink PATH] [--json]` 只读检查 Monster-Ports 检出：必备脚本（`tools/registry.py`、`build_port.py`、`build_menu.py`、`map_port.py`）、`ports/`、`ports/*/port.json`，以及可选的 Python/git/cc/make/NDK/Relink `runtime/mod_native.h`。必填缺失 exit 1，致命（无检出）exit 2，有警告但必填齐全 exit 0。`ports check --json` 包装 `registry.py check`（保留原退出码与 passthrough）；`ports build --dry-run` 只校验模块/recipe、`--out` 是否可用及提供的 `--sdk`/`--root`/`--ndk` 目录，不运行 `build_port.py`、不创建输出。

`ports doctor` checks the Monster-Ports checkout read-only (required scripts, `ports/`, per-module `port.json`; optional Python/git/cc/make/NDK/Relink header), exit 1 for missing required items / 2 fatal / 0 with warnings only. `ports check --json` wraps `registry.py check`; `ports build --dry-run` validates the module/recipe, `--out` and any provided `--sdk`/`--root`/`--ndk` without running `build_port.py` or creating output. `ports menu --dry-run` mirrors `build_menu.py`: `--sdk` (needs `mod_native.h`), `--cc`, `--ndk`, `--out` required; `--zip`/`--notes` paired; notes must be an existing non-empty UTF-8 `.txt/.md` (BOM allowed); `.zip` must be new and distinct from `--out`; `--cc` unresolved is only a warning. `ports map-port --dry-run` mirrors `map_port.py`: `--source` must be an existing built `runtime_mods/<name>` with `mod.ini` + `content.json` matching the sole Hub quest/species; `--template` must be an existing local `qNNNNNNN.arc` file; `--quest`/`--species`/`--map` use the script's ranges (10,000,000–99,999,999 / 1–4095 / 1–27 or 101–127); `--out` must be new and not inside `--source`. Dry-runs never execute the scripts or create output.


## 共存检测 · Coexistence scan (optional, read-only)

`rmtool coexist [PATH ...] [--json]` 只读扫描给定目录（默认 `.`；不依赖 `--relink`）：识别 RM mod（直接含 `mod.ini` 的目录；按 `kind`/入口推断 lua/native/wasm）与旧 Forge 产物（任意 `.nro`、`mods/` 布局中的 `.nro`/`romfs`/`nativeNX`/`plugins`、`plugins/` 上下文、`forge`/`forge-*` 证据目录、`recomplauncher.json` 启动器元数据）。输出 `rm{count,mods,dirs}`、`forge{count,artifacts,dirs}`、`both_present`、`warnings`、`errors`；`--json` 为对象报告。**只读**：不写/不删、不执行、不读 `.nro` 内容、不验证/加载 Forge；不跟随符号链接；有界 BFS（深度 10 / 3000 目录 / 30000 条目）；跳过 `.git`/`.work`/`obj*`/`build-*`/`third_party`/`dist`/`data`/`cache` 等。exit 0 = 扫描完成（`both_present` 与警告不失败）；exit 2 = 路径缺失/非目录/不可读。两套加载器独立共存；同时存在时警告提示 `rm.hook`/`rm.REPLACE`/`rm.AROUND`/`rm.patch_*` 与 Forge detours 的潜在冲突、`rm.OVERRIDE` 与人工复核（参考上游 `docs/FORGE-COEXISTENCE.md`）。旧 `mhgu-sdk` 内容插件（basename 精确为 `mhgu-sdk.nro` / `mhgu_sdk_runtime.nro`，`super-wzk/mhgu-mods` 旧 SDK 内容包）仍作为 `type:"nro"` 报告，但额外警告：旧 mhgu-sdk 内容与 RM 注册共享同一批 GU 表、同表后写入的冲突 ID 会被拒绝 → 使用不同内容 ID、切换/混用模式前备份整个存档（`docs/FORGE-COEXISTENCE.md` §2 / `docs/RUNTIME-MODS-API.md` §5.3.8）。**限制**：启发式，不验证 Forge NRO/版本/加载顺序；`.nro` 位于 RM mod 内也会被标记并提示（可能为 scoped companion）；`forge.count` 是产物计数而非 Forge mod 数；Workbench「共存」只读页（`--tab 14`/`coexist`，2026-12-30 第八批）包装同一 JSON 与提示，不改变上述边界/限制（不写、不加载、不执行、不验证 Forge）。

`rmtool coexist [PATH ...] [--json]` scans directories read-only (default `.`; no `--relink`): RM mods (dirs with `mod.ini`) and legacy Forge artifacts (`.nro`, Forge `mods/` layouts, qualified `plugins/`, `forge*` dirs with evidence, `recomplauncher.json` metadata). Legacy `mhgu-sdk` content plugins (`mhgu-sdk.nro` / `mhgu_sdk_runtime.nro`, exact basename, from `super-wzk/mhgu-mods`) are still reported as `type:"nro"` but get an extra warning: legacy mhgu-sdk content and RM registrations share the same GU tables, a later conflicting ID in the same table is rejected — use distinct content IDs and back up the whole save directory before switching/mixing modes (`docs/FORGE-COEXISTENCE.md` §2, `docs/RUNTIME-MODS-API.md` §5.3.8). It reports counts, `both_present` and coexistence warnings; exit 0 for a completed scan (warnings/`both_present` are informational), exit 2 for missing/invalid roots. Heuristic only: no Forge NRO/version/load-order validation, no writes/execution, symlinks not followed; the Workbench Coexist tab (`--tab 14`, 2026-12-30 batch 8) wraps the same JSON read-only and keeps the same limits.

## 更多资源 · More

- 分步教程：[`TUTORIAL.md`](TUTORIAL.md)（从模板/batch 到 release/index/signing/install/CI/Ports/游戏内清单，含故障排查表）。
- 示例清单：[`../examples/README.md`](../examples/README.md)（`workshop-kit.json`、`workshop-kit-localized.json`、`workshop-kit-armor-set.json`、`workshop-kit-style.json`、`enabled.txt.example`）。
- 注意：内容构建器生成的模组捆绑 `lib/{mhgu,content,registry}.lua`，`audit` 风险恒为 `high`（捆绑可执行 Lua 命中）；`release` 仅警告不阻断，发布前人工审阅 `audit.hits`。`audit --json` 输出为**对象数组**（每 mod 一项），与多数 `--json` 命令的对象结构不同。
- `locale report` 比上游 `rmod_check` 更严格（重复键/空值/参考语言空值都会报）；`rmod_check` 的 locale 检查对无 section 文件的重复键/空值不触发。`check --json` 的 `hints` 与 `explain --check` 互补，均不改变上游诊断/退出码。

## 混装与双端发包 / Runtime preflight

### 团队兼容检查 / Registry checks

```bash
python -m rmtool load-plan sandbox/runtime_mods --json
python -m rmtool compat --registry ../MHGUXX-Mod-Compatibility --mods example-a example-b
python -m rmtool compat --registry ../MHGUXX-Mod-Compatibility --enabled sandbox/runtime_mods/enabled.txt --installed sandbox/runtime_mods --json
python -m rmtool compat --registry ../MHGUXX-Mod-Compatibility --diagnose first.json
python -m rmtool compat --registry ../MHGUXX-Mod-Compatibility --compare-orders first.json second.json --mods example-a example-b
```

`load-plan` 只分析清单。`compat` 调用[团队库](https://github.com/MHRelink/MHGUXX-Mod-Compatibility)的 `tools/compat.py`，请只指定可信检出。可用 `MHGUXX_COMPAT` 指定默认路径。团队工具需要 Python 3.10+。登记未知、版本不匹配或缺少采集时请保留错误，核对本地选择和登记。比较加载顺序需要两份独立的 Relink 采集。

Use a trusted checkout only. The optional registry adapter executes its Python tool with the current interpreter, preserves its exit status for valid reports and forwards JSON. Invalid or missing JSON produces an error with exit 2. No registry files are bundled. Review findings require in-game checks.

### 单装与混装日志对照 / Compare isolated and mixed runs

```bash
python -m rmtool log-review solo.log --json
python -m rmtool log-review mixed.log --baseline solo.log --json
python -m rmtool log-review reverse.log --baseline solo.log --json
```

每个文件只放一次运行。对照时，两份日志各需一条加载汇总，且加载失败数均为零。
日志要来自两个不同文件。单独检查日志时，缺少汇总或出现多条汇总会给出提醒。
日志和报告可能含有个人路径、菜单文本或模组调试信息，请保留在本地，分享前脱敏。

退出时也要检查整个文件和进程返回值。Relink 可能先输出 `[exit] code 0`，在清理期间再次报错。
`exits` 按顺序保留行号和状态码。宿主的 `FATAL:` 或异常退出码会让检查返回 1。
退出码 31 表示请求重启，工具会给出提醒。缺少退出记录时仍需确认进程是否正常结束。

即使日志里有 `0 failed` 和 `register_content ... registered`，运行中的回调仍可能失败。
例如以下两行合成数据会让检查返回 1。

```text
[rm] Runtime Mods: 1 loaded, 0 failed
[rm] [rm:example] wasm hook error at 00201234 phase 3: Exception: native stack overflow
```

- `runtime_errors` 记录宿主报告的回调失败、停用 Hook/事件和内容注册被拒。模块、操作（包括站点和阶段）与原因完全相同的记录合并，保留首行号和出现次数。对照时 `baseline_count` 是单装日志中相同错误的次数，`baseline_only` 列出仅在单装日志中观察到的错误。对照只覆盖该字段。混装仍然报错时始终返回 1。
- `writes` 记录 Hook 参数或返回值冲突。退出汇总已经包含首条记录，同站点、同槽位和同一对有序模块取较大次数。对于 `AROUND short-circuit`，需要回到实际菜单检查是否有意接管输入、原处理器和其他 MOD 能否恢复。这个提醒本身不改变退出码。
- 单装也有错误，先排查该 MOD 和宿主版本。只有混装出现时，检查实际加载顺序、共享 Hook、内容编号和路径。出现次数受运行时长和覆盖范围影响，无法据此判断根因，也不能用调换顺序消除验收失败。

#### 可选联动的回归路径 / Optional integrations

| 隔离场景 | 操作及验收 |
| --- | --- |
| 基线 | 固定游戏、Relink、MOD 版本和语言。用离线测试角色，每轮从同一份副本启动，记录实际加载清单。单测主模块、可选提供者和涉及共享入口的模块。 |
| 联动 | 在依赖允许的两种顺序下复测。分别改变装备和战斗风格，检查四种组合。进入、取消、返回原生页，再让另一个 MOD 使用相同入口。 |
| 共享快捷键 | 在另一个 MOD 的子页按同一快捷键，核对画面仍属于该 MOD，返回一次即到原菜单。再选目标行打开自己的页面，关闭后重进对方的子页。两种加载顺序均检查提示、焦点和按键归属。 |
| 任务 | 出发时冻结配置，观察实际命中、受击和非命中帧。任务中不切换，检查结算只发生一次、放弃不结算。回村后才重新选择。 |
| 回退 | 关掉可选提供者，再用同一武器。原模块设置、原生操作和存档应符合预期。核对独立数据与游戏存档的写入范围，记录退出状态。 |

A child page can leave the parent selector running with its usual row count. Press the shared shortcut **inside the other mod’s page**, verify which page receives it and check that Back returns to the expected parent in one step. Open your own page from the intended command, close it and revisit the other mod. Repeat in both orders. A clean log and exit code 0 can accompany an input conflict.

For each run, use a fresh copy of the same offline fixture, runtime and module versions. Compare actual menu, combat and exit behavior in both allowed orders and after removing the optional provider. The CLI does not change load order, start a game, inspect saves or prove compatibility. Keep reports local. Each log needs one successful RM load summary for comparison. The optional baseline annotates exact host runtime errors only. A shared error remains a finding. An error absent from a run may simply indicate that its callback was never exercised. Inspect write conflicts, early returns and module-specific failures separately.

### 双端原生目录 / Universal native ZIP

```bash
python -m rmtool check stage/runtime_mods/example
python -m rmtool audit stage/runtime_mods/example
python -m rmtool universal stage --resource mods/example/data.bin --json
python -m rmtool universal stage --resource mods/example/data.bin --out example.zip
```

使用专用暂存目录。只放一个 `runtime_mods/<id>/mod.ini`，以及该模块的库、资源、可选的 `mods/<name>/...` 和根目录 TXT/Markdown 说明。两端共享同一清单和版本。必须显式声明 `native_windows_x86_64` 与 `native_android_aarch64`。按需重复指定 `--resource`，逐项核对大小写。默认只读。输出文件必须是暂存目录外的新 ZIP，解压到 Relink 数据根目录。

Use a clean, stationary staging tree. Inspect every file before publishing. This opt-in profile checks PE32+ x64 DLL and little-endian AArch64 ELF shared-object headers, rejects links, common build artifacts and config overrides, and warns about other settings files. It cannot infer all assets, verify exports, prove ABI compatibility or check resource ownership. Existing signed SDK packaging and release commands are unchanged.

For `universal` and `log-review`, exit 0 means no blocking finding (review warnings), 1 means findings and 2 means invalid input or I/O failure. Neither command launches the game.
