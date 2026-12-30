# Workbench「构建 › 单条内容」类型扩展（2026-12-31 第十八批）

> 分支 `feat/builder-types`（工作树 `.work/ui-builder-types`，基线 `main` = `a0567b8`）。本批只改 Workbench 单条内容构建器（`workbench/src/main.cpp`），**未改 Python/CLI、未改内容语义、未改旧 item/armor/weapon/style 的 argv/行为/自检 token**；同时新增本证据文档与 6 张 1360×860 中文深色截图。`rmtool content new` 本身已支持全部类型，本批只把已有的 CLI 参数映射到工作台表单、演示与自检中。

## 1. 变更摘要（页面）

- **类型下拉**扩展为 `rmtool content new --type` / `rmtool.content.BUILDER_TYPES` 的全部 12 种，顺序一致：
  `item`、`armor`、`weapon`、`style`、`quest`、`map`、`monster`、`recipe`、`amulet`、`effect_preset`、`trait_preset`、`town`。
- **共享行按类型隐藏/禁用**（不再把 CLI 会拒绝的字段传给 `town`/`amulet`/`preset`）：

  | 字段 | 适用类型 | 不适用时的处理 |
  | --- | --- | --- |
  | Native ID（`--id`） | item/armor/weapon/style（style 保持禁用+tooltip） | 新类型整行隐藏；map 的 `--id` 在“按类型参数”中单独显示 |
  | Display name（`--name`） | 除 amulet/preset 外的 10 种；town 必填，item/armor/weapon/style 必填，map 原生必填，quest/monster/recipe 及 metadata 可选 | amulet/preset 隐藏，改为在第一行直接显示内容键/预设名 |
  | Description（`--description`） | item/armor/weapon/style/quest/map/monster/recipe | town/amulet/preset 隐藏且不传 |
  | Content key（`--content-key`） | 除 town 外的 11 种；amulet 为本地标签，preset 为预设名（第一行），其余在第二行 | town 隐藏且不传 |
  | Locales（`--name-locale`/`--description-locale`） | item/armor/weapon/style/quest/map/monster/recipe | town/amulet/preset 隐藏且不传；这些类型下隐藏的旧值不会参与解析/校验 |
  | Destination（`--dest`） | 全部 12 种 | — |

- **按类型参数**（位于「按类型参数」分区；`quest`/`map` 的原生专属字段在取消 `Native row` 时整体禁用且不传给 CLI）：

  | 类型 | 表单字段（→ CLI） | 说明 / 安全默认 | `--builder-demo` 预填 |
  | --- | --- | --- | --- |
  | `town` | Town key（`--town-key`）、Carrier 1..4（`--carrier`）、NPC（`--npc`）、Town assets dir + `…` 目录选择（`--assets-dir`） | 默认 `my_town` / `1` / 关；name 必填。资源目录仅存在性预检，不创建/复制 ARC；留空=不预检（rc0 + 警告 + README 说明） | `demo-town` / `demo_terrace` / carrier 1 / NPC 关 / assets 空 |
  | `quest` | Native row（`--native`）、Content ID（`--content-id`）、Category（`--category`）、Quest ID（`--quest-id`）、Star（`--star`）、Group A,B,C（`--group`）、Unlock（`--unlock`）、Required species（`--required-species`）、Required map（`--required-map`）、Player start area（`--player-start-area`）、Prowler（`--prowler`） | 默认原生开启：`11000021` / `hub` / `3` / `0,0,0` / `always`；未勾选 Native row 时只传 `--content-id`/`--category`/name/description/content-key/locales，其余原生专属字段禁用并省略 | `demo-quest`：原生 village / star 5 / group 0,0,0 / unlock mirror:11000001 / species `0x0b39,0x0b3a` / map 71 / start 2 / content-id `0x7004` + 中英名称/描述 |
  | `map` | Native row（`--native`）、Content ID（`--content-id`）、Map ID 28..99（`--id`）、Areas 1..13（`--areas`）、Map names JSON 9 项（`--map-names`） | 默认原生开启：`71` / `2`；原生行 name 必填（或 name-locale）；未勾选 Native row 时省略 `--native`/`--id`/`--areas`/`--map-names`（`--id` 仅原生行有效） | `demo-map`：`0x7003` / id 71 / areas 2 / 9 语言名称 JSON |
  | `monster` | Content ID（`--content-id`）、Base ID（`--meta base_id=…`）、Grade（`--meta grade=…`） | **仅元数据**；`--id`/`--native` 不提供（CLI 对 metadata-only monster 拒绝 `--id`；原生怪物仍需手写/`content batch`） | `demo-monster`：`0x7005` / base_id 2873 / grade 4 |
  | `recipe` | Content ID（`--content-id`）、Kind（`--meta kind=…`，shop/forge/upgrade/derive）、Target（`--meta target=…`）、Item（`--meta item=…`）、Materials JSON（`--meta materials=…`） | **仅元数据**；`--id`/`--native` 不提供（原生配方必须与原生武器同在 `content batch` 中，CLI 的 `content new` 明确拒绝） | `demo-recipe`：`0x7010` / forge / `other:item/x` / item 5301 / materials `[{"item": 5301, "qty": 2}]` |
  | `amulet` | Amulet bundle JSON + `…` 文件选择（`--amulet-file`）；第一行 Content key（本地标签） | 无 `--id`/`--name`/`--description`/`--meta`；文件必填（JSON `{tiers?, skill_pools?, slot_pools?}`） | `demo-amulet`：`demo-amulet:my_amulet`，文件留空由用户选择 |
  | `effect_preset` / `trait_preset` | 第一行 Preset name（即 `--content-key`）；Template（`--template`）或 base preset（`--preset`）二选一；Params JSON（`--params`） | 无 `--id`/`--name`/`--description`/`--meta`；template 与 preset 同时设置/都为空均由客户端拒绝（与 CLI 一致）；提示列出内置 `mhgu:*` 模板 | `demo-effect-preset`：`demo-effect:spark` + `mhgu:particle` + `{"count": 4}`；`demo-trait-preset`：`demo-trait:bladescale` + `mhgu:bladescale` |

- **布局**：整个单条表单放在 `builder-scroll` 可滚动子窗内（内容不超出时无滚动条，输出盒仍填满剩余高度）；`quest` 最多 3 行专属字段 + 2 行提示、`town` 为 2 行 + 2 行提示、`recipe` 为 2 行 + 1 行提示，在 1360×860 下完整可见（见截图）。> 旧 `item/armor/weapon/style` 的字段、标签、输入 ID 与排列保持不变（唯一可见变化：类型下拉宽度 110→150 以容纳 `effect_preset`，顶部说明列出全部类型）。
- **帮助文本**：`town` 的 assets-dir 下方有自动换行的中英提示（说明 `<assets-dir>/romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]}`、可接受的根目录、留空行为、不创建/复制 ARC）；`amulet`/`preset`/`monster`/`recipe`/`quest`/`map` 各有对应字段说明与内置模板/限制提示。
- **输出区**：继续复用 `builder-output` 等宽输出盒与日志；`run_content_builder` 成功/失败逻辑不变，新增类型同样显示 `rmod_check` 输出、`[builder] rc=…` 日志与顶栏 `内容构建成功/失败`。

## 2. 参数构造与旧行为保持

- 纯函数 `build_content_builder_args`（`workbench/src/main.cpp:4486`）：
  - `item/armor/weapon/style` 仍走原有分支与完全相同的 flag 顺序/默认值（`--id`/`--name`/`--dest` → 原有字段 → `--description`/`--content-key` → weapon/style 可选 → locales）；旧 `--self-test` 中 `builder_fields=ok` 对应的 item/weapon/style/argv/locale 断言原样保留并通过。
  - 新类型统一顺序：`--relink R content new MOD --type T [--name NAME] --dest DEST [--content-id ID] [类型参数] [--description DESC] [--content-key KEY] [--name-locale …] [--description-locale …]`；可选值仅在非空时追加，`--town-key` 始终使用 `--town-key`（不使用 `--key` 别名），路径类值（`--dest`/`--assets-dir`/`--amulet-file`）经 `abs_from_cwd` 转为绝对路径（与旧构建器 `--dest` 一致）。
  - `town` 永不传 `--id`/`--content-key`/`--description`/`--*-locale`（CLI 会对这些组合报错）；`amulet`/`preset` 永不传 `--name`/`--description`/`--*-locale`/`--id`；`monster`/`recipe` 永不传 `--id`/`--native`；`quest`/`map` 在 metadata-only 模式永不传原生专属参数。
- 客户端校验（`run_content_builder`，`workbench/src/main.cpp:4802`）：旧 item/armor/weapon/style 的原校验与日志措辞不变；新类型缺少必填项时 `status=builder fields missing`（如 `town key is required`、`quest id is required for a native quest`、`template or preset is required`、`amulet file is required`），组合/格式类错误为 `builder fields invalid`（如 `set either template or preset, not both`）；数值范围/枚举/JSON 语法/环境错误仍交给真实 CLI，`status=content builder failed`，输出盒与日志保留 CLI 错误且不生成模组目录。
- 隐藏字段的旧值不会泄漏到新类型：`town`/`amulet`/`preset` 跳过 locale 解析且构造器忽略 name/desc/key；`map`/`quest` metadata 模式忽略已填写的原生专属字段（真实运行中显式设置 `map_id=27`、`areas=99`、`map_names=[bad`、`prowler=true`、`star=9` 等验证未生成/未报错）。
- 类型切换（`apply_builder_type_defaults`，`workbench/src/main.cpp:5047`）：旧四种保持原有默认值（item 5301/My Item 等）；新类型填入 CLI 合法的安全默认（quest 原生 `11000021/hub/3/0,0,0/always`；map 原生 `71/2`；recipe `shop`；preset 内置模板；town `my_town/1` 等），并清空该类型专属的 `content-id`/`base-id`/`grade`/recipe 扩展字段；`content-key`/`description`/locales 不因切换清空（不适用时隐藏且被忽略）。
- 新增 `--builder-demo-run`（与 `--builder-demo TYPE` 配合）：启动首帧前对预填演示真实执行一次 `run_content_builder`（真实 `content new` + `rmod_check`，写入 `--dest`/默认 `rmtool-out`），用于截图/QA 展示结果；单独使用报 `--builder-demo-run requires --builder-demo TYPE`（退出码 2）。`--builder-demo` 本身仍只预填、不写任何文件。

## 3. 启动参数与 `--help`

- `--builder-demo TYPE`：`item|armor|weapon|style|quest|map|monster|recipe|amulet|effect_preset|trait_preset|town`；同时接受 `effect-preset`/`trait-preset` 连字符写法；非法值退出码 2 并列出全部类型；旧 `item|armor|weapon|style` 预填值不变。
- `--builder-demo-run`：见上；用于结果截图。
- `--help` 已更新：`--builder-demo TYPE` 列出全部 12 种类型；新增 `--builder-demo-run` 说明；`--self-test` 说明提及全部内容类型。
- 未改动 `--tab 0..15` 映射与其余参数。

## 4. 自检（`--self-test`）

末尾追加 `builder_more=ok`（在 `agent=ok` 之后；旧 token/顺序不变）：

```text
... builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok builder_more=ok
```

新增纯断言 `self_test_builder_more_pure()`（`main.cpp:9257`）与真实流程 `self_test_builder_more()`（`main.cpp:9761`），在旧 builder 自检块之后调用；真实夹具位于 `.work/workbench-selftest/builder-types`，函数末尾 `remove_all` 清理（外层 `self_test` 亦会清理整个 `selftest_dir`）。

**纯断言**（无子进程/无文件）：
- 12 种类型逐一调用 `build_content_builder_args`：均接受，argv 前缀为 `--relink R content new MOD --type T`；未知类型报 `--type must be one of: …`。
- `town`：含 `--npc`/`--assets-dir`（绝对路径）的完整 argv 精确匹配；最小 argv 精确匹配；缺失 key/name/carrier 分别报错；旧 `native_id`/`description`/`content-key`/locales 不泄漏。
- `quest`：原生全字段（含 `--prowler`、`--unlock mirror:…`、`--required-species`、`--required-map`、`--player-start-area`、description/locales）与最小原生 argv 精确匹配；metadata 模式忽略原生专属字段且 `--category` 作为 metadata 字段；缺失 quest id/category/star/group 分别报错。
- `map`：原生（`--native --id 71 --areas 2 --map-names …`）与 metadata 模式（省略 `--native/--id/--areas/--map-names`）精确匹配；缺 map id/areas/name 报错。
- `monster`：`--content-id 0x7005 --meta base_id=2873 --meta grade=4` 精确匹配；最小 `--dest` 精确匹配；断言无 `--id`/`--native`。
- `recipe`：`--content-id 0x7010 --meta kind=forge --meta target=other:item/x --meta item=5301 --meta materials=…` 精确匹配；最小 `shop` 精确匹配；缺 kind 报错；断言无 `--id`/`--native`。
- `amulet`：`--amulet-file <abs> --content-key …` 精确匹配；缺文件报错；无 `--name`/`--id`。
- `effect_preset`/`trait_preset`：template 与 preset 两种写法、可选 `--params`、content-key 精确匹配；template+preset 同时设置 / 都为空分别报错；无 `--name`/`--id`/`--description`。
- 类型默认值：旧 item/armor/weapon/style 默认不变；quest/map/monster/recipe/amulet/effect_preset/trait_preset/town 默认值逐项断言。
- `--builder-demo`：12 种 kind 逐个预填（type/mod/name/`pending_tab=TabBuilder`）；重点字段（town key/carrier/npc/assets；quest 原生字段；map map-names；monster base/grade；recipe forge/materials；amulet content-key；effect/trait template+params）断言；`effect-preset`/`trait-preset` 连字符别名；未知 kind 返回 false 且不改变状态；演示结果再经 `build_content_builder_args` 校验可构造（amulet 预填后缺文件按预期报错，补路径后成功）。

**真实 `content new` 流程**（真实 Relink；每个成功用例断言 `status=content builder OK`、输出含 `rmod_check: 0 error(s), 0 warning(s)`、`mod.ini`/`main.lua` 存在，非 town 还断言 `lib/mhgu.lua`，并核对 `main.lua` 关键片段；失败用例断言状态/错误文本且模组目录不存在）：

1. `town`（`builder-town`，无 `--assets-dir`）：rc0；输出 `assets unchecked` + `warning: private town archives were not checked`；`README.md` 存在；`main.lua` 含 `rm.register_content`、转义后的 `"key":"demo_terrace"`/`"name":"Builder Town"`/`"carrier":1`；同时验证旧的无效 `name_locales="zh"`、`description`、`content-key` 被忽略。
2. `town`（`builder-town-assets`，`--npc`，assets 目录含 `v.arc`/`a00.arc`/`npc.arc`）：输出 `assets ok: 3 file(s) under mod root layout`；`main.lua` 含 `"npc":true`、`"carrier":2`。
3. `town`（`builder-town-missing`，assets 目录为空）：`content builder failed`，输出含 `missing required private town archive`，未创建模组目录。
4. `quest` 原生（`builder-quest`）：`--content-id 0x7004` + 全字段 + 名称/描述/中英 locales；输出 `quest native-row content mod; key=builder-quest:quest, native id=11000021`；`main.lua` 含 `native = { quest_id = 11000021, category = "village", star = 5, group = { 1, 2, 3 }, prowler = true`、`unlock = { kind = "mirror", quest_id = 11000001 }`、`required_species = { 2873, 2874 }, required_map = 72, player_start_area = 2`、`zh = "构建任务"`/`en = "Builder Quest"`/`zh = "构建器原生任务"`。
5. `quest` metadata（`builder-quest-meta`）：`--content-id 0x7006` + category `hub`；`main.lua` 含 `mhgu.quest("builder-quest-meta:quest", {`、`content_id = 28678`、`category = "hub"`、`zh = "构建元任务"`，且不含 `native =`/`prowler`（原生专属字段被忽略）。
6. `map` 原生（`builder-map`）：`--content-id 0x7003 --id 71 --areas 2 --map-names` 9 项；输出 `map native-row content mod; key=builder-map:map, native id=71`；`main.lua` 含 `content_id = 28675`、`native = { id = 71, areas = 2, names = { "デモマップ", "Demo Map", "Carte démo"` 与 `"演示地图"`。
7. `map` metadata（`builder-map-meta`）：显式设置无效 `map_id=27`/`areas=99`/`map_names=[bad` 但未勾选原生；输出 `map metadata-only content mod`；`main.lua` 仅 `mhgu.map(...)` + name，不含 `native =`/`content_id =`（自动分配）。
8. `monster`（`builder-monster`）：`--content-id 0x7005 --meta base_id=2873 --meta grade=4`；`main.lua` 含 `mhgu.monster("builder-monster:monster", {`、`content_id = 28677`、`base_id = 2873`、`grade = 4`，不含 `native =`。
9. `recipe`（`builder-recipe`）：`--content-id 0x7010 --meta kind=forge --meta target=other:item/x --meta item=5301 --meta materials=…`；`main.lua` 含 `mhgu.recipe("builder-recipe:recipe", {`、`content_id = 28688`、`kind = "forge"`、`target = "other:item/x"`、`item = 5301`、`materials = { { item = 5301, qty = 2 } }`，不含 `native =`。
10. `amulet`（`builder-amulet`，`--amulet-file` 夹具 JSON + `content-key builder-amulet:my_amulet`）：输出 `tiers=1, skill pools=1, slot pools=1`；`main.lua` 含 tier/skill/slot 三个结构；旧的 `name`/`description`/无效 `name_locales="zh"` 被忽略。
11. `effect_preset`（`builder-effect`，`builder-effect:spark` + `mhgu:particle` + `{"count": 4}`）：输出 `name=builder-effect:spark, template=mhgu:particle`；`main.lua` 含 `["builder-effect:spark"] = { template = "mhgu:particle", params = { count = 4 } },`。
12. `trait_preset`（`builder-trait`，`builder-trait:bladescale` + `mhgu:bladescale`）：输出 `name=builder-trait:bladescale, template=mhgu:bladescale`；`main.lua` 含 `["builder-trait:bladescale"] = { template = "mhgu:bladescale" },`。
13. 客户端/CLI 错误：`quest` 原生清空 star → `builder fields missing` + 输出含 `star is required` + 无目录；`town` `carrier=5` → `content builder failed` + 输出含 `invalid town carrier 5` + 无目录。

## 5. 实测输出

环境：Linux（`cmake 4.5.2`、`ninja`、`g++`），Relink 检出 `/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`（实测时 HEAD `8c3d7a7d`，`sdk/runtime-mod/examples` 扫描 23 个模组），Monster-Ports 快照 `/home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src`；`TMPDIR` 始终为工作树 `.work/tmp`，未使用 `/tmp`。

```text
$ cmake -S workbench -B .work/build-ui-builder -G Ninja -DCMAKE_BUILD_TYPE=Release
$ cmake --build .work/build-ui-builder -j 12
# 最终构建（无警告/无错误）：[2/2] Linking CXX executable rmworkbench，产物 .work/build-ui-builder/rmworkbench

$ ./.work/build-ui-builder/rmworkbench --self-test \
    --relink /home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink \
    --workspace /home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink/sdk/runtime-mod/examples \
    --ports /home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src
rc=0
locale self-test OK: languages=2 preview=6 write=false
workbench self-test OK: mods=23 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok builder_more=ok
```

- 旧 token/顺序保持：`builder_fields=ok` 位置不变；`builder_more=ok` 仅追加在 `agent=ok` 之后。
- `--self-test` 全量真实运行耗时约 32s：新增 builder 部分共 14 次 `run_content_builder`（11 次真实 `content new` + `rmod_check` 成功、2 次真实 CLI 拒绝、1 次客户端缺字段拒绝；未单独测旧基线耗时）。

其它自检（同一构建/环境）：

```text
$ rmworkbench --self-test-authoring --relink <Relink> --workspace <Relink>/sdk/runtime-mod/examples
authoring self-test OK: mods=23 ready=21 templates=14 available=14 edges=2 problems=2   (rc=0)

$ rmworkbench --self-test-locale --relink <Relink> --workspace <Relink>/sdk/runtime-mod/examples
locale self-test OK: languages=2 preview=6 write=false   (rc=0)

$ rmworkbench --self-test-install --relink <Relink> --workspace <Relink>/sdk/runtime-mod/examples
install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok   (rc=0)

$ for i in 0..15: rmworkbench --relink <Relink> --workspace <Relink>/sdk/runtime-mod/examples --tab $i --frames 3
tab=0 rc=0 ... tab=15 rc=0（16/16 全部 rc=0，SDL offscreen/software）
```

真实演示输出（`--builder-demo TYPE --builder-demo-run` 会调用与下列完全相同的 argv；下列为在 `.work/ui-builder-evidence/out` 下的等价 CLI 实测，均 `rc=0`）：

```text
$ rmtool --relink <Relink> content new demo-town --type town --name "Demo Town" --dest <out> --town-key demo_terrace --carrier 1
rmod_check: 0 error(s), 0 warning(s)
created <out>/demo-town (town content mod; full key=demo-town/demo_terrace, carrier=1, npc=false; assets unchecked)
warning: private town archives were not checked; place v.arc and a00.arc under <out>/demo-town/romfs/nativeNX/arc/rtown/demo-town/demo_terrace/ (or pass --assets-dir DIR)
rc=0

$ rmtool --relink <Relink> content new demo-quest --type quest --name "Demo Quest" --dest <out> --content-id 0x7004 --native --quest-id 11000021 --category village --star 5 --group 0,0,0 --unlock mirror:11000001 --required-species 0x0b39,0x0b3a --required-map 71 --player-start-area 2 --description "Demo native quest generated from the Workbench builder" --name-locale "zh=演示任务" --description-locale "zh=由工作台构建器生成的演示任务"
rmod_check: 0 error(s), 0 warning(s)
created <out>/demo-quest (quest native-row content mod; key=demo-quest:quest, native id=11000021)
rc=0

$ rmtool --relink <Relink> content new demo-map --type map --name "Demo Map" --dest <out> --content-id 0x7003 --native --id 71 --areas 2 --map-names '["デモマップ", "Demo Map", "Carte démo", "Mapa demo", "Demo-Karte", "Mappa demo", "데모 맵", "演示地圖", "演示地图"]' --description "Demo native map row generated from the Workbench builder" --name-locale "zh=演示地图" --description-locale "zh=由工作台构建器生成的演示地图"
rmod_check: 0 error(s), 0 warning(s)
created <out>/demo-map (map native-row content mod; key=demo-map:map, native id=71)
rc=0

$ rmtool --relink <Relink> content new demo-monster --type monster --name "Demo Monster" --dest <out> --content-id 0x7005 --meta base_id=2873 --meta grade=4 --description "Demo metadata-only monster declaration" --name-locale "zh=演示怪物" --description-locale "zh=仅元数据的演示怪物声明"
rmod_check: 0 error(s), 0 warning(s)
created <out>/demo-monster (monster metadata-only content mod; key=demo-monster:monster)
rc=0

$ rmtool --relink <Relink> content new demo-recipe --type recipe --name "Demo Recipe" --dest <out> --content-id 0x7010 --meta kind=forge --meta target=other:item/x --meta item=5301 --meta 'materials=[{"item": 5301, "qty": 2}]' --description "Demo metadata-only forge recipe" --name-locale "zh=演示配方" --description-locale "zh=仅元数据的演示锻造配方"
rmod_check: 0 error(s), 0 warning(s)
created <out>/demo-recipe (recipe metadata-only content mod; key=demo-recipe:recipe)
rc=0

$ rmtool --relink <Relink> content new demo-amulet --type amulet --dest <out> --amulet-file <bundle.json> --content-key demo-amulet:my_amulet
rmod_check: 0 error(s), 0 warning(s)
created <out>/demo-amulet (amulet native bundle content mod; key=demo-amulet:my_amulet, tiers=1, skill pools=1, slot pools=1)
rc=0

$ rmtool --relink <Relink> content new demo-effect-preset --type effect_preset --dest <out> --template mhgu:particle --params '{"count": 4}' --content-key demo-effect:spark
rmod_check: 0 error(s), 0 warning(s)
created <out>/demo-effect-preset (effect_preset preset content mod; name=demo-effect:spark, template=mhgu:particle)
rc=0

$ rmtool --relink <Relink> content new demo-trait-preset --type trait_preset --dest <out> --template mhgu:bladescale --content-key demo-trait:bladescale
rmod_check: 0 error(s), 0 warning(s)
created <out>/demo-trait-preset (trait_preset preset content mod; name=demo-trait:bladescale, template=mhgu:bladescale)
rc=0
```

`demo-town` 的 `main.lua`（注册体）：

```lua
local towns_ok, towns_err = rm.register_content("{\"towns\":[{\"key\":\"demo_terrace\",\"name\":\"Demo Town\",\"carrier\":1}]}")
```

`demo-quest` / `demo-map` / `demo-monster` / `demo-recipe` / presets / amulet 的 `main.lua` 对应测试断言片段（实测生成）：

```lua
mhgu.quest("demo-quest:quest", {
    name = { en = "Demo Quest", zh = "演示任务" },
    description = { en = "Demo native quest generated from the Workbench builder", zh = "由工作台构建器生成的演示任务" },
    content_id = 28676,
    native = { quest_id = 11000021, category = "village", star = 5, group = { 0, 0, 0 }, unlock = { kind = "mirror", quest_id = 11000001 }, required_species = { 2873, 2874 }, required_map = 71, player_start_area = 2 },
})
mhgu.map("demo-map:map", {
    name = { en = "Demo Map", zh = "演示地图" },
    content_id = 28675,
    native = { id = 71, areas = 2, names = { "デモマップ", "Demo Map", "Carte démo", "Mapa demo", "Demo-Karte", "Mappa demo", "데모 맵", "演示地圖", "演示地图" } },
})
mhgu.monster("demo-monster:monster", {
    content_id = 28677,
    base_id = 2873,
    grade = 4,
})
mhgu.recipe("demo-recipe:recipe", {
    content_id = 28688,
    kind = "forge",
    target = "other:item/x",
    item = 5301,
    materials = { { item = 5301, qty = 2 } },
})
mhgu.native_rows({
    effect_presets = {
        ["demo-effect:spark"] = { template = "mhgu:particle", params = { count = 4 } },
    },
})
mhgu.native_rows({
    trait_presets = {
        ["demo-trait:bladescale"] = { template = "mhgu:bladescale" },
    },
})
mhgu.native_rows({
    amulets = {
        tiers = { { id = 15, name = "Demo Tier", details = "Tier details", price = 7777, rarity = 10 } },
        skill_pools = { { pool = 7, skill_type = 42, min_value = 3, max_value = 10 } },
        slot_pools = { { pool = 3, probs = { 10, 30, 40, 20 } } },
    },
})
```

Python 测试（未改任何 Python 文件）：

```text
$ TMPDIR=<worktree>/.work/tmp python3 -B -m unittest discover -s tests
Ran 832 tests in 141.913s
OK (skipped=49)      # 默认（无 MHGUXX_RELINK）

$ MHGUXX_RELINK=<Relink> TMPDIR=<worktree>/.work/tmp python3 -B -m unittest discover -s tests
Ran 832 tests in 111.313s
OK                   # 含真实 Relink 用例（0 skipped）
```

`git diff --check`：干净（rc=0）。

## 6. 截图（6 张，1360×860，中文深色）

采集方式：`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software`，cwd = `<worktree>/.work/ui-builder-shots`（默认 `--dest rmtool-out` 落在该临时目录），`--workspace <Relink>/sdk/runtime-mod/examples`；BMP 经 ImageMagick 转 PNG 后复制到 `docs/evidence/`。所有结果截图均为真实 `rmtool content new` 执行（`--builder-demo-run`），输出框/日志为真实返回；截图后生成物与 scratch 已清理（`.work/` 本就不入库）。

| 文件 | 启动参数（cwd 下） | 画面内容 |
| --- | --- | --- |
| [`2026-12-31-workbench-builder-town-form.png`](2026-12-31-workbench-builder-town-form.png) | `--relink R --workspace W --builder-demo town --frames 5 --screenshot town-form.bmp` | 类型 `town`、Mod ID `demo-town`、名称 `Demo Town`；仅输出目录 + Town key `demo_terrace` / Carrier `1 (Bherna)` / NPC 复选 / 城镇资源目录输入 + `…` 选择 + 两行资源预检提示；未生成空状态 |
| [`2026-12-31-workbench-builder-town-result.png`](2026-12-31-workbench-builder-town-result.png) | 同上 + `--builder-demo-run --frames 8` | 顶栏「内容构建成功」；输出盒含 `rmod_check: 0 error(s), 0 warning(s)`、`created …/rmtool-out/demo-town (town content mod; full key=demo-town/demo_terrace, carrier=1, npc=false; assets unchecked)` 与未预检私有归档警告；日志 `[builder] rc=0`；真实写入 `rmtool-out/demo-town/`（mod.ini/main.lua/README.md） |
| [`2026-12-31-workbench-builder-quest.png`](2026-12-31-workbench-builder-quest.png) | `--builder-demo quest --builder-demo-run --frames 8` | 类型 `quest`；描述/内容键/输出目录 + 中英名称/描述 locales；原生勾选、Content ID `0x7004`、分类 `village`；Quest ID `11000021`、Star `5`、Group `0,0,0`、Unlock `mirror:11000001`；需求怪物 `0x0b39,0x0b3a`、需求地图 `71`、玩家起始区域 `2`、随从复选；输出 `quest native-row content mod; key=demo-quest:quest, native id=11000021` |
| [`2026-12-31-workbench-builder-map.png`](2026-12-31-workbench-builder-map.png) | `--builder-demo map --builder-demo-run --frames 8` | 类型 `map`；描述/中英 locales；原生勾选、Content ID `0x7003`、Map ID `71`、Areas `2`、9 语言 Map names JSON；输出 `map native-row content mod; key=demo-map:map, native id=71` |
| [`2026-12-31-workbench-builder-monster.png`](2026-12-31-workbench-builder-monster.png) | `--builder-demo monster --builder-demo-run --frames 8` | 类型 `monster`；无 Native ID 行；Content ID `0x7005`、Base ID `2873`、Grade `4`；提示“仅元数据、不支持原生怪物行”；输出 `monster metadata-only content mod; key=demo-monster:monster` |
| [`2026-12-31-workbench-builder-recipe.png`](2026-12-31-workbench-builder-recipe.png) | `--builder-demo recipe --builder-demo-run --frames 8` | 类型 `recipe`；无 Native ID 行；Content ID `0x7010`、Kind `forge`、Target `other:item/x`、Item `5301`、Materials JSON；提示仅元数据/原生配方需 `content batch`；输出 `recipe metadata-only content mod; key=demo-recipe:recipe` |

补充验证（未纳入 6 张正式截图）：`--builder-demo effect_preset --builder-demo-run` 与 `--builder-demo amulet` 的临时截图确认表单/提示/输出正常（effect 真实生成 `demo-effect-preset`，amulet 表单等待选择 JSON）；旧 `--builder-demo weapon` 截图与旧版布局一致。`--builder-demo town` 表单未预填 assets 目录，以展示空状态与提示；assets 存在/缺失两条路径由自检真实流程覆盖。

## 7. 限制与未覆盖

- **不新增内容语义**：表单只是 `rmtool content new` 参数的映射，生成/校验/README 均由现有 CLI；未改 CLI/JSON/`.rmod`/rmod_check。
- **原生怪物仍不支持**：`content new --type monster` 仅元数据；表单按 CLI 暴露 Content ID + `--meta base_id`/`grade`，不提供 `--id`/`--native`；可玩原生怪物仍需手写 `mhgu.native_rows` / `content batch`（`docs/RUNTIME-MODS-MONSTERS.md`）。
- **原生配方仍不支持单条生成**：`recipe` 表单仅元数据（`kind` 必填 + `target`/`item`/`materials`）；原生配方必须在同模组 `content batch` 搭配原生武器，或手写 `mhgu.recipe(..., { native = true, ... })`。
- **仅暴露关键元数据字段**：`monster` 只暴露 `base_id`/`grade`；`recipe` 只暴露 `kind`/`target`/`item`/`materials`；`map` metadata 未暴露 `category`/`size`/`count` 等；其余 `--meta KEY=VALUE`/元数据字段仍请用 CLI 或 `content batch`（表单覆盖任务要求的必填与关键可选字段）。
- **`town` 资源只做存在性预检**：`--assets-dir` 只检查 `v.arc`/`a00.arc`/`npc.arc`（按 `--npc`）是否存在；不创建/复制/校验 ARC 内容，也不验证游戏内加载；留空仍成功（rc0）但只有 README/警告，不含资源。
- **`--id` 语义按类型不同**：`map` 的 `--id` 是原生地图行 ID 28..99（仅在 `--native` 时有效）；`monster`/`recipe` 的 `--id` 被 CLI 明确拒绝（metadata-only 不是原生行 ID），因此 UI 用 Content ID（`--content-id`）+ `--meta`，不把 `--id` 映射给它们；`quest` 原生用 `--quest-id`，`--id` 亦被 CLI 拒绝。
- **交互式点击未自动化**：6 张截图与自检使用启动参数/真实 CLI；未在无头环境模拟点击类型下拉、`…` 文件/目录选择器或 `Native row` 复选框（选择器回调目标 `BuilderAssetsDir`/`BuilderAmuletFile` 已接入 `apply_selection`/`pick_folder`/`pick_file_target`；自检覆盖纯 argv + 真实 CLI 两态，临时截图检查了各表单静态布局）。真实桌面（Windows/macOS）未在本机点击验证；依赖 Windows CI 构建+自检。
- **`--builder-demo amulet` 不预填 JSON 路径**：避免指向不存在的夹具；amulet 真实生成由自检（生成夹具 JSON）与等价 CLI 实测覆盖，未单独截图。
- **类型切换保留/清空规则**：切换类型会重置该类型主 ID/名称与专属字段并清空 `content-id`/`base-id`/`grade`/recipe 扩展字段；`content-key`/`description`/locales 保留（不适用时隐藏且被忽略）。旧 item/armor/weapon/style 切换时仅设置 native_id/name（与旧行为一致）。
- **`--builder-demo-run` 是新增的截图/QA 辅助参数**：仅在与 `--builder-demo TYPE` 同时传入时执行生成；普通 `--builder-demo`、`--tab`、`--help` 等不会写文件。独立使用时退出码 2。
- **Relink 检出在测试期间前进**：首次通过自检时 HEAD 为 `83c80ae3`，最终验证时 HEAD 为 `8c3d7a7d`（`examples` 扫描 23 个模组）；两次均通过 `builder_more=ok`。未对 `--ports` 缺失场景重跑（`--ports` 为本机 Monster-Ports 快照）。
- **未 push / 未合并**：提交仅在本地分支 `feat/builder-types`；top-level README/ROADMAP/TUTORIAL/CHANGELOG 与 `workbench/README.md` 按约束未改，建议文本见下节。

## 8. 建议文档文本（未改仓库文档，交 lead 合并）

**`workbench/README.md`（构建页条目，可插在「构建」说明的旧 item/armor/weapon/style 段落之后）**：

> **2026-12-31 单条构建器类型扩展（quest/map/monster/recipe/amulet/effect_preset/trait_preset/town）**：单条内容页类型下拉现覆盖 `rmtool content new --type` 全部 12 种（`item/armor/weapon/style/quest/map/monster/recipe/amulet/effect_preset/trait_preset/town`）。按类型显示/隐藏字段：`quest` 提供 Native row 复选框 + `--content-id/--quest-id/--category/--star/--group/--unlock/--required-species/--required-map/--player-start-area/--prowler`（未勾选=仅元数据，只传 `--category` 等）；`map` 提供 Native row + `--content-id` + 原生 `--id/--areas/--map-names`（原生行要求非空名称）；`monster` 仅元数据（`--content-id` + `--meta base_id`/`grade`；**不支持原生怪物行**）；`recipe` 仅元数据（`--content-id` + `--meta kind/target/item/materials`；**原生配方需 `content batch` 配原生武器**；`--id` 对 monster/recipe/quest 均被 CLI 拒绝，因此不映射）；`amulet` 为 `--amulet-file` JSON 选择 + 本地内容键；`effect_preset`/`trait_preset` 为 Preset name（`--content-key`）+ `--template` XOR `--preset` + 可选 `--params`；`town` 为 `--town-key`/`--carrier 1..4`/`--npc`/`--name` + `--assets-dir` 目录选择（仅存在性预检，不创建/复制 ARC；留空=rc0+警告+README 提示）。服务端字段按类型隐藏；`town`/`amulet`/preset 忽略隐藏的旧 name/desc/locales/content-key，metadata 模式忽略原生专属字段；客户端缺必填项显示 `builder fields missing`，CLI 数值/JSON/组合错误显示 `content builder failed` 并保留输出/日志。启动参数 `--builder-demo TYPE` 扩展为上述 12 种（旧 item/armor/weapon/style 不变；支持 `effect-preset`/`trait-preset` 别名）；新增 `--builder-demo-run`（与 `--builder-demo` 配合，启动时真实执行一次 `content new` + `rmod_check`，用于结果截图/QA）。`--self-test` 末尾追加 `builder_more=ok`（在 `agent=ok` 之后；旧 token/顺序不变）；新增纯 argv/默认值/demo 断言与 `.work/workbench-selftest/builder-types` 真实 `content new` 流程（town 无 assets 警告 rc0 / assets 通过 / 缺失致命、quest 原生+metadata、map 原生+metadata、monster、recipe、amulet、effect_preset、trait_preset、rmod_check 0/0、失败不写目录、清理）。详见 [`docs/evidence/2026-12-31-workbench-builder-types.md`](2026-12-31-workbench-builder-types.md)（6 张 1360×860 截图）。

**`workbench/README.md`（已知限制，追加一条）**：

> - **单条构建器类型（2026-12-31）**：只映射 `rmtool content new` 参数，不新增内容语义；原生怪物行、原生配方（需同模组原生武器）仍手写/`content batch`；`monster`/`recipe`/`quest` 不接受 `--id`（表单用 Content ID/`--meta`/`--quest-id`）；`town --assets-dir` 仅检查私有归档是否存在（不创建/复制/校验 ARC），留空仍 rc0 但有警告；表单元数据字段为关键子集（其余 `--meta` 用 CLI）；`--builder-demo-run` 是截图/QA 辅助，会真实写入目标目录；无头验证未模拟点击选择器/下拉（由启动参数、真实 CLI 自检与静态截图覆盖）。

**`CHANGELOG.md`（Unreleased 条目）**：

> - Workbench：单条内容构建器扩展至 `quest/map/monster/recipe/amulet/effect_preset/trait_preset/town`（按类型字段/隐藏/默认值、town assets 目录选择与预检提示、`--builder-demo` 全类型与 `--builder-demo-run`）；`--self-test` 末尾追加 `builder_more=ok`（真实 `content new` 覆盖全部新类型与 `rmod_check 0/0`）；未改 Python/旧 builder 行为。见 `docs/evidence/2026-12-31-workbench-builder-types.md`（6 张截图）。

**`README.md` / `ROADMAP.md`**：在「Workbench 16 标签」/构建能力处把「单条内容（item/armor/weapon/style）」更新为「单条内容（item/armor/weapon/style/quest/map/monster/recipe/amulet/effect_preset/trait_preset/town）」；自检 token 串末尾补 ` builder_more=ok`。ROADMAP 可将「单条构建器其余类型 + 验证」标记为完成（原生怪物/原生配方仍按 CLI 限制保留在后续/`content batch`）。

## 9. 文件与提交

- 修改：`workbench/src/main.cpp`（+1849 / −187，约 20,949 行；类型常量/隐藏规则、`build_content_builder_args`、`run_content_builder`、`apply_builder_demo`、`apply_builder_type_defaults`、`draw_builder_tab`、自检块、`print_usage`、启动参数 `--builder-demo-run`/`BuilderAssetsDir`/`BuilderAmuletFile`）。
- 新增：`docs/evidence/2026-12-31-workbench-builder-types.md` 与本页 6 张 PNG。
- 未改：`rmtool/`、`tests/`、top-level README/ROADMAP/TUTORIAL/CHANGELOG、`workbench/README.md`、其它工作树。
- 分支：`feat/builder-types`（基线 `main` `a0567b8`）；提交信息：`feat(workbench): extend single-entry Builder to quest/map/monster/recipe/amulet/presets/town`；未 push。

## 10. 一句话结论

Workbench 单条内容构建器现在覆盖 `rmtool content new` 全部 12 种类型：表单按类型干净显示/隐藏并映射真实 CLI 参数，旧 item/armor/weapon/style 行为与旧自检 token 完全保持；`--builder-demo`/`--builder-demo-run` 支持全类型预填与真实生成；`--self-test` 追加 `builder_more=ok` 并以真实 Relink 跑通新类型 `content new`（`rmod_check 0/0`、town 资源三态、失败不写目录、夹具清理）；6 张 1360×860 中文深色截图与全部验证记录见上。原生怪物、原生配方与 town 资源仍按 CLI 现有边界（手写/`content batch`/仅存在性预检），未新增任何内容语义。

## 合并与最终 CI（2026-12-31）

- 合并 `feat/builder-types`（`fc64525`）到 `main`（含 provider/controller 模板）→ `7de3387`；无冲突；合并后 `--self-test` rc0（token `... agent=ok builder_more=ok`）、`--self-test-authoring` `mods=23 ready=21 templates=17 available=17 edges=2 problems=2`、16-tab rc0；全量 850 tests 通过。
- 再次合并 `feat/archive-async` 时因 Builder 纯测试复制 `AppState` 与 `AsyncJob` 非拷贝成员冲突：为 `AsyncJob` 加仅复制结果/元数据的拷贝构造/赋值（不复制线程/取消标志），Builder 自测逻辑/断言未改；最终 `--self-test --ports` → `... agent=ok builder_more=ok archive_async=ok prefill=ok large_archive=ok replace=ok multfind=ok`；`--self-test-authoring` 仍 `... templates=17 available=17 ...`。
- **公开仓库 Actions（`743c51b`）**：`RM tools tests` `52854219336` **6/6 success**（850 tests）；`RM Workbench build` `52854219341` **ubuntu+windows 均 success**（含 Builder 12 类型自检/截图状态）。
