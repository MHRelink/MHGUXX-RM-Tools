# 2026-12-30 内容构建器扩展 4：自定义村庄（`town` / `towns` 批次）验证记录

分支：`feat/content-town`（worktree `.work/content-town`，基线 `main` = `f2b1fbf`；未修改 Relink、主 worktree 或其他 agent 的 worktree；未 push；未改 `README.md`/`docs/ROADMAP.md`/`docs/TUTORIAL.md`，建议文字见文末）。
日期：2026-12-30（Asia/Shanghai）。临时目录仅使用仓库 `.work/tmp`（`TMPDIR`/`RMTOOL_TEST_TMP`），未使用 `/tmp`。

## 结论摘要

| 能力 | 状态 | 验证 | 限制 / 前置条件 |
| --- | --- | --- | --- |
| **`town` 单条构建**（`content new --type town`） | **支持** | 真实 `rmod_check` 0 error/0 warning；真实 Lua 5.5.1 & LuaJIT 2.1 mock host：直接 `rm.register_content` 一次且 payload 精确；`tests/test_content_town.py` 便携 + 可选真实测试 | 必填 `--key`/`--town-key`（1–31 字节 `[a-z0-9_-]`）、`--name`（非空 UTF-8、≤79 字节、无控制字符）、`--carrier`（1–4）；可选 `--npc`；`--assets-dir` 仅做存在性预检；无 `content key`/`content_id`/`content_meta`；不生成/复制 ARC；**真实游戏内行为未验收** |
| **`content batch` 的 `town` 条目** | **支持** | 多个 `town` 条目合并为一个 `towns` 批次（单次 `rm.register_content`）；`--json` 报告含 `entries` 与 `assets`；重复 `key`、未知/缺失字段、非法 carrier/name/key、超 1 MiB 批次均在生成前拒绝（exit 2、不落盘） | 批量条目只接受 `type`/`key`/`name`/`carrier`/`npc`；顶层可选 `assets_dir` 或 CLI `--assets-dir`（CLI 覆盖 spec）；同批重复 `key` 拒绝；不合并进 `mhgu` 原生批次 |
| **混合批次**（town + item/armor/weapon/style/amulet/预设等） | **支持**（独立批次） | 真实 Lua mock host 验证 `town + item` 产生**两次** `rm.register_content`：`CALL1={"towns":[...]}`、`CALL2={"items":[...]}`；`towns` 批次在 `mhgu.finalize()` 前直接提交；非 town 条目仍走既有 `mhgu` 路径 | 上游允许初始化期提交任意数量批次、按提交顺序处理；town 批不并入 `mhgu` 批；`towns` 不触发 `mhgu` hooks/claim/meta |
| **私有资源说明与预检** | **支持**（不生成资源） | 生成 README 列出每个村庄的 `v.arc`/`a00.arc`/（`npc=true` 时）`npc.arc` 精确路径、`romfs/nativeNX/arc/rtown/<mod-id>/<key>/` 位置与作者责任；`--assets-dir` / `assets_dir` 校验 7 种目录布局，缺失 exit 2 且不写模组；默认仅输出 warning + README（不检查） | 宿主注册时只检查文件存在性（`rm_host_romfs_exists`）；空文件/内容/载体兼容性不校验；作者需自备合法 ARC，勿复制/分发原版数据；真实进村与资源加载未无头验证 |
| **进入/切换自定义村庄** | **不支持（不在本 Lua 构建器范围）** | 上游 `town`/native 示例与 `docs/RUNTIME-MODS-API.md` §5.3.8 明确：进入自定义村庄需 native 导出 `rm_native_town_request_v1`；`rm_native_town_query_v1` 可查询当前位置并枚举槽位/完整键 | 本构建器只注册 `towns` 批次与私有资源路由；原版世界地图可把玩家从自定义村庄带回原版贝鲁纳/随从广场，但不会增加自定义目的地；不生成 F1 菜单、native 查询/请求代码或 C/Android 构建器 |
| **既有非 town 构建器/静态输出** | **不变** | 9 个非 town 单条/混合批量生成结果（item/armor/weapon/style/quest/map/effect_preset/amulet/混合批量）与基线 `f2b1fbf` 逐字节 `diff -r` 一致；既有 703 tests 全绿 | 新增 `BUILDER_TYPES` 末项 `town`，旧错误文案前缀保持兼容；town-only 模组不捆绑 `lib/`（非 town 模组不变） |
| **真实游戏验收** | **未进行（仅离线验证）** | 上游 `test-gu-content` 已覆盖 towns 注册/校验与 guard（本轮只读核对，未编译/运行 GU）；真实 `rmod_check` 与真实 `mhgu.lua` mock host 已通过 | 状态仍为“仅离线验证 / 待实机”；先备份整个存档目录，查看 `log.txt` 的 `[rm] register_content <id>: registered (rc=0)`、`[rm] town: ...` 与 `[gu]` 拒绝行 |

## 字段/校验来源（只读核对，未修改 Relink）

上游快照：`/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`，`HEAD = 2c8cef198b5619406ffb2fe847fa6e8be17dd8bb`（`1.0-preview-93-g2c8cef19-dirty`；当时工作区仅 `server/original/server.go`、`server/original/server_v5_test.go` 有无关本地修改，town 相关文件未改）。核对时文件 SHA256：

```text
46124e487c8eb265a1daa58bab0823534ff922f3b6460828c00661581b4bc7c1  runtime/gu/src/town.rs
29f4b6b1da1757e8666105c2ed29483298f3f64a5054d54d352213c71e331353  runtime/runtime_mod.c
54834cba745bbb5b5ff54f31a6b5a6ea22eb580ef7e106b182dd597ece31d24f  tests/test_gu_content.c
```

- `runtime/gu/src/town.rs`：
  - `Manifest`（`#[serde(deny_unknown_fields)]`）：`key: String`、`name: String`、`carrier: u8`、`#[serde(default)] npc: bool`；无 `content_key`/`content_id`/描述字段。
  - `prepare`：`!(1..=4).contains(&town.carrier) || name.trim().is_empty() || name.len() >= 80 || name.chars().any(char::is_control)` → `"invalid town name or carrier (expected village 1..4)"`；随后 `host::town_key` 校验 key 与资源，`len` 不在 `1..96` → `"invalid town key or missing private town archives"`；同批或已注册重复完整键 → `"duplicate town key"`；entries 存 `key`/`name`/`carrier` 及归档 `v`/`a00`/可选 `npc`。
  - `archive()`：`kind=62`（`v`）用 `carrier`，`kind=63`（`a00`）用 `carrier` 且子区 0，`kind=64`（`npc`）用 `a=1,b=carrier`；路径 `rtown\\<mod_id>\\<key>\\...`，在 GU ARC 路径钩子中解析。
  - 路由/guard：`walk` 只在离线、未接任务（`lobby+920 == 0`）、场景 selector 允许时消费请求；`change` 只在 `kind==1 && req.retail==town && sub==0` 提交后设置 active；`enter`/离开重置；`destinations` 仅恢复原版世界地图的 carrier 行；`gu_town` 查询/请求还检查在线、室内、已接任务、忙碌、同地点等。
- `runtime/runtime_mod.c`：
  - `rm_host_town_key`：`len` 1..31；逐字节仅 `a-z`/`0-9`/`-`/`_`；`snprintf(key, 96, "%s/%.*s", registering->id, ...)` 且 `n < 96`；按 `npc` 检查 `nativeNX/arc/rtown/<full key>/v.arc`、`a00.arc`、`npc.arc` 存在（`rm_host_romfs_exists`），缺失打日志 `[rm] town: missing ...` 并返回 0。
  - `rm_host_register_content`：初始化阶段才接收；非空、无 NUL、`len <= RM_CONTENT_BATCH_MAX`（`runtime/runtime_mod.h`：`1u << 20` = 1,048,576 字节）；初始化期可多次提交，批次数动态扩容。
  - `rm_host_romfs_exists` 经 `romfs_host_path` 查游戏 RomFS/mod `romfs` 覆盖层；上游示例生成器把资源放在 `<mod>/romfs/nativeNX/arc/rtown/<mod_id>/<key>/`。
- `runtime/gu/src/registry.rs`：`Batch` 有 16 个根字段（含 `towns: Vec<crate::town::Manifest>`，`#[serde(default, deny_unknown_fields)]`）；`towns` 为空且无其它内容时 `"empty content batch"`；`apply_batch` 调用 `crate::town::prepare(b.towns)?` 并在成功路径 `crate::town::commit(towns)`。
- `docs/RUNTIME-MODS-API.md` §5.3.8：`{"towns":[{"key":"terrace","name":"Azure Terrace","carrier":1}]}`；宿主按真实模组 ID + 本地键分配本次启动逻辑槽，原版村庄编号保留；Native 可选导出查询/切换；`examples/town/README.md` 给出完整规则。
- `sdk/runtime-mod/examples/town/README.md` / `make_terrace.py`：`key` `[a-z0-9_-]` 1–31 字节；`name` 非空 UTF-8 ≤79 字节无控制字符；`carrier` 1–4；完整键 `mod_id/key`；重复键拒绝；`romfs/nativeNX/arc/rtown/<mod_id>/<key>/` 下 `v.arc` + `a00.arc`，`npc=true` 还要 `npc.arc`；注册检查存在性；作者负责载体兼容；切村提交才切资源目录、离开恢复、自宅仍原版；`rm_native_town_request_v1` 进入自定义地点，`rm_native_town_query_v1(0)` 查当前位置、`1..N` 枚举。
- `tests/test_gu_content.c`：town 用例覆盖 `{"towns":[{"key":"port","name":"Port","carrier":1}]}` 正常注册、同批重复 `key` 返回 2、`carrier=5` 返回 2、`npc=true` 缺 `npc.arc` 返回 2 且不装钩子、成功批次不部分提交、不同 owner 可用相同本地 `port`；guard 测试覆盖 `walk`/`change`/`enter` 与 `rtown\\one\\port\\a00` 路径解析、原版 Bherna/随从广场往返、在线/接任务/忙碌/同地点拒绝、`rm_native_town_query_v1` 返回 slot/retail/key/name。
- `tests/test_runtime_mod.c`：`rm_host_town_key` 拒绝 `../port`、缺失资源、`npc=true` 缺 `npc.arc`；`forge-content-c/port` 正常返回完整键。

### 与任务描述/上游文档的两处差异（已核对，不按错写实现）

1. **资源路径含 `arc/`**：任务/API 文档 §5.3.8 简写为 `rtown/<mod_id>/<key>/`，但宿主实际检查 `nativeNX/arc/rtown/<mod_id>/<key>/{v,a00[,npc]}.arc`（`rm_host_town_key`），上游示例 README 与 `make_terrace.py` 也使用 `romfs/nativeNX/arc/rtown/...`。本构建器 README/预检按含 `arc/` 的真实路径执行。
2. **API 文档根字段列表滞后**：`docs/RUNTIME-MODS-API.md` §5.3.8 仍写“根对象只接受 15 个字段”且列表未含 `towns`；实际 `registry.rs::Batch` 有 16 个字段（含 `towns`）。本构建器按代码/示例实现并只提交 `{"towns":[...]}`。建议上游同步该文档（本轮未改 Relink）。

## 实现概要

- `rmtool/content.py`：
  - 新常量/数据类：`TOWN_TYPE`、`TOWN_TYPES`、`TOWN_ENTRY_FIELDS`、`TOWN_REQUIRED_FIELDS`、`TOWN_KEY_RE`、`TOWN_KEY_MAX_BYTES`、`TOWN_NAME_MAX_BYTES`、`TOWN_CARRIER_RANGE`、`TOWN_ASSET_ROOT`、`TOWN_BATCH_MAX_BYTES`、`TownSpec`；`Declaration.town`；`BUILDER_TYPES` 追加 `town`（`CONTENT_TYPES` 保持旧 4 项）。
  - 校验：`_normalize_town` 镜像 `Manifest`/`prepare`/`rm_host_town_key`（未知/缺失字段、类型、carrier 1–4、name 非空白/UTF-8 字节 ≤79/控制字符、key 1–31 `[a-z0-9_-]`、完整键 <96、`npc` 严格布尔）；`town_declaration` 生成声明；`town_batch_payload`/`town_batch_json` 合并并检查同批重复键与 1 MiB 上限。
  - 资源：`town_asset_relpaths` 给出 `romfs/nativeNX/arc/rtown/<mod>/<key>/{v,a00[,npc]}.arc`；`check_town_assets` 预检 7 种目录布局（mod root / `romfs` / `nativeNX` / `arc` / `rtown` / `rtown/<mod>` / 单村庄目录），返回 `{"checked":true,"dir","layout","towns":[...]}`；`town_assets_unchecked` 返回 `{"checked":false,"required":[...]}`。
  - 生成：`_town_register_lua` 输出直接 `rm.register_content("<compact JSON>")` 与失败 `error(...)` 检查；`write_mod` 对纯 town 模组不检查/不复制 `lib/`、不加载 `mhgu`、不调用 `mhgu.finalize()`；混合模组照旧复制 `lib/`，把 town 批次放在 `mhgu.finalize()` 之前；`town_assets_markdown`/`town_notes_markdown` 生成 README 的资源与限制说明；`_build_readme` 新增 town 分支；`create_content_mod` 新增 `town_key`/`carrier`/`npc`/`assets_dir`，成功后输出 `assets ok` 或 `warning: private town archives were not checked...`。
- `rmtool/batch.py`：顶层可选 `assets_dir` 与 CLI `--assets-dir`（CLI 覆盖 spec）；`_town_entry`；`read_spec` 计数与同批重复 town key 检查；`_build` 在写盘前检查 `town_batch_json` 与资源预检；报告 `entries` 为 town 追加 `town_key`/`full_key`/`carrier`/`npc`，含 town 的批量追加 `assets`（非 town 报告结构/字段不变）；`--json` 错误仍为 `{"ok":false,"error":...}`；human 输出 `created ...` + `assets ok` 或 `warning: ... required paths`。
- `rmtool/cli.py`：`content new` 新增 `--town-key`/`--key`（别名）、`--carrier`、`--npc`、`--assets-dir`；`--type town` 分支校验并转发；非 town 类型显式传入 town 参数报错；`--id`/`--content-key`/`--description`/`--name-locale`/`--meta`/`--content-id`/`--native`/`--amulet-file`/`--template`/`--preset`/`--params`/`--effects`/`--traits`/style 参数/quest-map 参数对 town 分别明确报错；help 文档更新。
- `tests/test_content_town.py`（新，24 tests = 20 便携 + 4 可选真实）；`docs/AUTHORING.md` 新增「自定义村庄（`town`）」章节、批量字段表/键规则/报告说明，并更新“其它明确不在构建器范围的能力”。

## 实际验证命令与结果

环境：`MHGUXX_RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`；`TMPDIR`/`RMTOOL_TEST_TMP=/home/elite/Projects/MHGUXX-RM-Tools/.work/tmp`；Python 3.14.10；`lua` = Lua 5.5.1；`luajit` = LuaJIT 2.1.1795877850。

### 1. 新增测试（便携 + 可选真实）

```sh
# 默认（不设 MHGUXX_RELINK；真实 SDK/Lua 可选测试跳过）
env -u MHGUXX_RELINK -u RMTOOL_TEST_REAL_RELINK python3 -m unittest tests.test_content_town
# Ran 24 tests in 3.745s — OK (skipped=4)

# 设置 MHGUXX_RELINK（真实 rmod_check + Lua 5.5.1 & LuaJIT mock host 全部运行）
MHGUXX_RELINK=... python3 -m unittest tests.test_content_town
# Ran 24 tests in 4.037s — OK
```

- 便携 20 tests 覆盖：`TOWN_TYPE`/`BUILDER_TYPES`/help；声明与 payload 形状（`npc` 仅 true 时输出、`npc:false` 等同省略）、单条生成（仅 `main.lua`/`mod.ini`/`README.md`，无 `lib/`、无 `romfs/`/ARC、无 `content_meta`/claim/content_id）；carrier 1/3 与 `--npc`、名称含引号/反斜杠/中文的 JSON+Lua 转义；name 79 字节边界（ASCII 与多字节）、空白/控制字符（NUL、换行、DEL、C1）、空白名；key 1/31 字节边界、`[a-z0-9_-]` 合法集、32 字节/大写/空格/`/`/`.`/`:`/非 ASCII 拒绝、完整键 95 接受/96 拒绝；缺字段、carrier 0/5/-1/布尔/字符串、`npc` 非布尔、`id`/`content_key`/`metadata`/`native`/`description`/`name_locales`/`effects`/`template`/`custom`/`controller` 拒绝；批量未知字段；多个 town 合并为单批与 `--json` 报告/`assets`；重复 `key`（`read_spec` 与 `town_batch_json`）；town+item 混合（`lib/` 存在、item 在 town 批前声明、town 批直接调用在 `mhgu.finalize()` 前、README 混合说明）；非 town 输出与 town 参数拒绝；7 种 `--assets-dir` 布局、缺失 `v.arc`/`a00.arc`/`npc.arc`、`npc=false` 忽略 `npc.arc`、空文件按存在性通过、非目录/不存在/空路径；内容生成时 `--assets-dir` 成功（`assets ok: 3 file(s)`）/缺 `npc.arc` 报错且不落盘/缺 v.arc 报错且不落盘；批量 spec `assets_dir`、CLI 覆盖坏 spec、非 town 带 `assets_dir` 报错；1 MiB 批次上限（8500 条超限拒绝）；CLI `content new` 成功/`--key` 别名/`--town-key`/`--npc`/`--assets-dir` 与 20 项错误 exit 2 不落盘；CLI `content batch` 人类/`--json`/资源成功与缺失/重复键/非 town `--assets-dir`。
- 可选真实 4 tests：`RealTownCheckTest`（1：真实 `rmod_check` 对单 town、双 town 合并、town+item 混合均 0/0，并断言 town-only 无 `lib/`）；`RealTownLuaTest`（3：真实 `mhgu.lua`/Lua 5.5.1 & LuaJIT mock host 验证单批 town-only 精确 JSON、双 town 含 `npc`/引号/反斜杠/中文、`town+item` 两批顺序与内容、`rm.register_content` 返回失败时 `main.lua` 抛 `towns content batch rejected: ...` 且无调用）。

### 2. 真实 `rmod_check` 与生成文件

```text
$ python3 -B -m rmtool content new demo-town --type town --key terrace --name "Azure Terrace" --carrier 1 --dest .work/tmp/evidence-town2/out --relink "$REAL"
.work/tmp/evidence-town2/out/demo-town: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
created .work/tmp/evidence-town2/out/demo-town (town content mod; full key=demo-town/terrace, carrier=1, npc=false; assets unchecked)
warning: private town archives were not checked; place v.arc and a00.arc under .work/tmp/evidence-town2/out/demo-town/romfs/nativeNX/arc/rtown/demo-town/terrace/ (or pass --assets-dir DIR)

$ find .work/tmp/evidence-town2/out/demo-town -type f | sort
demo-town/main.lua
demo-town/mod.ini
demo-town/README.md
```

`demo-town/main.lua`（完整）：

```lua
-- Generated by `rmtool content new` (M3 content builder).
-- Custom towns: GU manifests merged into one `towns` batch; see README.md for the required private archives.
-- Custom towns: one merged `towns` batch submitted directly through `rm.register_content` during init.
-- The host validates key/name/carrier/npc, checks the private archives under `romfs/nativeNX/arc/rtown/<mod-id>/<key>/`
-- and assigns per-session slots from the mod id + local key (no content key/content_id/content_meta is emitted).
local towns_ok, towns_err = rm.register_content("{\"towns\":[{\"key\":\"terrace\",\"name\":\"Azure Terrace\",\"carrier\":1}]}")
if not towns_ok then
    error("towns content batch rejected: " .. tostring(towns_err), 0)
end
```

`demo-town/README.md` 的声明与资源说明（摘录）：

```text
- Full town key: `demo-town/terrace` (local key `terrace`, host-qualified with `<mod-id>/`; type: `town`; native row ID: none — GU assigns a per-session logical slot at startup).
- Display name: `Azure Terrace` (plain UTF-8 string, nonblank, at most 79 bytes, no control characters; GU's `towns` manifest has no locale table).
- Carrier: `1` (retail village template 1..4; 1 = Bherna; 5 = Palico Ranch is not accepted; the retail village ID remains in game tables/saves).
- NPC archive: not set (`npc` omitted -> GU default false); `npc.arc` is not required.

## Custom town archives

The builder never creates or copies ARC files. Provide your own private, carrier-compatible archives inside the generated mod folder (`<mod_id>/`):

- Town `demo-town/terrace` (name `Azure Terrace`, carrier `1`):
  - `romfs/nativeNX/arc/rtown/demo-town/terrace/v.arc`
  - `romfs/nativeNX/arc/rtown/demo-town/terrace/a00.arc`
  - (`npc.arc` is not required: `npc` is false/omitted)
...
- The host resolves these files as `nativeNX/arc/rtown/<mod_id>/<key>/{v.arc,a00.arc[,npc.arc]}` through the mod's `romfs/` overlay and checks existence at registration; a missing file rejects the town batch (`[rm] town: missing ...`).
...
- Offline only: ... entering a custom town requires a native mod calling `rm_native_town_request_v1` ... does not add an F1 travel menu or native request code.
```

### 3. `--assets-dir` 预检（成功/缺失；不写资源、失败不落盘）

```text
$ python3 -B -m rmtool content new demo-town-assets --type town --key terrace --name "Azure Terrace" --carrier 3 --assets-dir .work/tmp/evidence-town2/assets --dest .work/tmp/evidence-town2/out --relink "$REAL"
... 0 error(s), 0 warning(s)
created .../out/demo-town-assets (town content mod; full key=demo-town-assets/terrace, carrier=3, npc=false; assets ok: 2 file(s) under mod root layout)

$ python3 -B -m rmtool content new demo-town-bad --type town --key terrace --name "Azure Terrace" --carrier 1 --assets-dir .work/tmp/evidence-town2/assets --dest .work/tmp/evidence-town2/out --relink "$REAL"
rc=2
rmtool: error: --assets-dir/assets_dir .../assets is missing required private town archive(s) (closest layout: mod root):
  - .../assets/romfs/nativeNX/arc/rtown/demo-town-bad/terrace/v.arc
  - .../assets/romfs/nativeNX/arc/rtown/demo-town-bad/terrace/a00.arc
Place v.arc and a00.arc (plus npc.arc when npc is true) under romfs/nativeNX/arc/rtown/<mod_id>/<key>/ inside the mod folder; ...
Affected town(s): `demo-town-bad/terrace`

$ python3 -B -m rmtool content batch .work/tmp/evidence-town2/towns.json --out .../out-checked --assets-dir .../assets --relink "$REAL"
created .../out-checked/town-kit (2 registrations)
assets ok: 5 required town archive(s) found under .../assets (mod root layout)

$ rm .../assets/romfs/nativeNX/arc/rtown/town-kit/port/npc.arc  # npc=true 必填
$ python3 -B -m rmtool content batch .work/tmp/evidence-town2/towns.json --out .../out-missing --assets-dir .../assets --relink "$REAL"
rc=2
rmtool: error: ... missing required private town archive(s) (closest layout: mod root):
  - .../assets/romfs/nativeNX/arc/rtown/town-kit/port/npc.arc
...
Affected town(s): `town-kit/port`
```

### 4. 批量合并、报告、与 item 混合

输入 `towns.json`：

```json
{"mod_id":"town-kit","entries":[
  {"type":"town","key":"port","name":"Port Town","carrier":3,"npc":true},
  {"type":"town","key":"terrace","name":"Azure Terrace","carrier":1}
]}
```

`content batch --json` 报告（摘录；完整 `check.stdout` 为 `0 error(s), 0 warning(s)`）：

```json
{
  "ok": true,
  "mod_id": "town-kit",
  "entries": [
    {"type": "town", "id": null, "content_key": "town-kit:town/1", "mode": "native",
     "town_key": "port", "full_key": "town-kit/port", "carrier": 3, "npc": true},
    {"type": "town", "id": null, "content_key": "town-kit:town/2", "mode": "native",
     "town_key": "terrace", "full_key": "town-kit/terrace", "carrier": 1, "npc": false}
  ],
  "assets": {
    "checked": false,
    "required": [
      {"full_key": "town-kit/port", "town_key": "port", "carrier": 3, "npc": true,
       "files": ["romfs/nativeNX/arc/rtown/town-kit/port/v.arc",
                 "romfs/nativeNX/arc/rtown/town-kit/port/a00.arc",
                 "romfs/nativeNX/arc/rtown/town-kit/port/npc.arc"]},
      {"full_key": "town-kit/terrace", "town_key": "terrace", "carrier": 1, "npc": false,
       "files": ["romfs/nativeNX/arc/rtown/town-kit/terrace/v.arc",
                 "romfs/nativeNX/arc/rtown/town-kit/terrace/a00.arc"]}
    ]
  }
}
```

说明：`entries[].content_key` 是既有报告 schema 的构建器本地标签（`<mod>:town/<n>`），不是 GU 内容键；town 的权威标识是 `full_key`（`<mod-id>/<key>`）/`town_key`，Lua 中不输出 `content_key`。

生成的 `town-kit/main.lua`（单次直接调用，2 个 town 合并）：

```lua
local towns_ok, towns_err = rm.register_content("{\"towns\":[{\"key\":\"port\",\"name\":\"Port Town\",\"carrier\":3,\"npc\":true},{\"key\":\"terrace\",\"name\":\"Azure Terrace\",\"carrier\":1}]}")
if not towns_ok then
    error("towns content batch rejected: " .. tostring(towns_err), 0)
end
```

混合批次 `town-mixed`（town + item）生成 `main.lua` 的关键顺序（完整文件见测试/临时输出）：`local mhgu = ...` → `mhgu.item("town-mixed:item/5301", ...)` → 直接 `rm.register_content("{\"towns\":...}")` → `mhgu.finalize()`。

### 5. 真实 `lib/mhgu.lua` + mock host（Lua 5.5.1 与 LuaJIT）

`tests/test_content_town.py::RealTownLuaTest` 使用真实 `lib/{mhgu,content,registry}.lua`（混合批次）或纯 town 直接执行，捕获每次 `rm.register_content` 调用并解析 JSON。独立复核输出（Lua 5.5.1 与 LuaJIT 一致）：

```text
-- pure town-kit: CALLS=1
CALL1={"towns":[{"key":"port","name":"Port Town","carrier":3,"npc":true},{"key":"terrace","name":"Azure Terrace","carrier":1}]}

-- mixed town-mixed: CALLS=2（towns 批次在前，mhgu item 批次在后）
CALL1={"towns":[{"key":"terrace","name":"Azure Terrace","carrier":1}]}
CALL2={"items":[{"description":"Workshop Seal","icon_type":20,"id":5301,"max_carry":10,"name":"Workshop Seal","rarity":1,"sell_price":1}]}
```

`RealTownLuaTest` 还验证：双 town 名称 `Azure "Terrace" \ 蓝` 经 JSON/Lua 转义后原样到达 host；`TOWN_FAIL_REGISTER=1` 时 `rm.register_content` 返回 `nil, "rejected for test"`，`main.lua` 以 `towns content batch rejected: rejected for test` 失败且未产生任何调用。

### 6. 非法输入样例（生成前拒绝，exit 2，不落盘）

```text
rmtool: error: invalid town carrier 5 for town bad-carrier/'x': expected village 1..4 (GU rejects with 'invalid town name or carrier (expected village 1..4)'; 5 is Palico Ranch and is not a valid carrier)
rmtool: error: entries[1]: duplicate town key 'port' (full key dup/port) with entries[0]
rmtool: error: entries[0]: town entry: unknown field(s): extra (allowed: carrier, key, name, npc, type)
```

### 7. 全量测试与静态输出对比

```sh
# 默认（不设 MHGUXX_RELINK；真实 SDK/Lua 可选测试跳过）
env -u MHGUXX_RELINK -u RMTOOL_TEST_REAL_RELINK python3 -m unittest discover -s tests
# Ran 727 tests in 65.911s — OK (skipped=47)

# 设置 MHGUXX_RELINK（真实 SDK + Lua/LuaJIT 可选测试运行）
MHGUXX_RELINK=... python3 -m unittest discover -s tests
# Ran 727 tests in 70.771s — OK (skipped=1)
```

- 默认 703 → **727 tests**（+24：`tests/test_content_town.py`）；默认 skipped 47 = 既有 43 + 新增 4 个可选真实测试；设 `MHGUXX_RELINK` 后 727 tests、1 skipped（新增 4 个真实测试均运行通过，town 测试无 skip；其余既有 skip 未逐一归因）。
- 静态输出对比：用 `git archive f2b1fbf rmtool` 解出基线包，与当前 worktree 分别对同一组 9 个非 town 用例生成模组：`item`、`armor`、`weapon`（多级）、`style`、`quest`（元数据）、`map`（原生）、`effect_preset`、`amulet`、以及混合批量（item + armor + style + effect_preset + trait_preset）；`rmod_check` 均 0/0，`diff -r out-base out-new` 无差异（逐字节一致）。
- `git diff --check` 干净（提交前复核）。

## 未运行 / 不能声称的验证

- **未编译/运行 Relink GU 后端**：`runtime/gu` 是 ARM guest 二进制；本轮按约束未修改 Relink、未在 Relink 写构建产物。未执行 `test-gu-content`/`cargo test`；town 字段规则来自只读核对 `town.rs`/`runtime_mod.c`/`registry.rs`/`tests/test_gu_content.c`/`tests/test_runtime_mod.c`，并镜像到 Python 校验。真实 GU `prepare`/资源检查/路由状态机由上游测试覆盖，本记录不声称已运行它们。
- **未在真实游戏（GU 1.4.0 / Android / Windows）运行**：注册批次是否被真实 GU 接受、`rm_host_romfs_exists` 在真实 mod 布局下的行为、进入/离开自定义村庄、NPC 包替换、场景/碰撞/材质加载、联机/存档往返均未实机验收；状态仍为“仅离线验证 / 待实机”。
- **`rmod_check` 只做静态检查**：不解析 `towns` JSON、不验证 `rm.register_content` 入参、不检查资源；其 0/0 仅证明 manifest/Lua 静态可接受。真实校验在 GU 启动时，`rm.register_content` 返回 `true` 也只是入队成功。
- **无进入/切换 UI**：本 Lua 构建器不生成 F1 菜单、不调用 `rm_native_town_request_v1`；进入自定义村庄需另行提供 native 模组（参考 `sdk/runtime-mod/examples/town`）或手写 native 代码；原版世界地图只能离开自定义村庄回到原版村落。
- **资源仅存在性预检**：`--assets-dir`/`assets_dir` 不打开/校验 ARC 内容、不检查载体兼容、不检查空文件/损坏文件；不生成或复制任何 `.arc`。作者需自备合法且与 carrier 兼容的资源，并遵守上游示例的本地使用/不复制分发原版数据要求。
- **未支持**：native(C/Android) 风格 town 构建器、Workbench 单条内容表单中的 town、自动进入/切换菜单、资源内容校验、`content_key`/`content_id`/`content_meta`（town 设计上无这些字段）。
- **上游文档滞后**：API §5.3.8 根字段列表仍为 15 项（缺 `towns`）、资源路径简写缺 `arc/`；见上文差异，本轮未改 Relink。

## 修改文件

- `rmtool/content.py`：town 常量/`TownSpec`/校验/批次 JSON/资源预检/README/直接 `rm.register_content` 生成/混合批次；`declaration`/`write_mod`/`create_content_mod`/`_build_readme` 适配。
- `rmtool/batch.py`：`town` 条目、合并/重复键、`assets_dir`/`--assets-dir`、报告 `entries`/`assets`、human/JSON 输出与 help。
- `rmtool/cli.py`：`content new` 的 `--town-key`/`--key`/`--carrier`/`--npc`/`--assets-dir`、校验/错误与 help。
- `tests/test_content_town.py`（新，24 tests：20 便携 + 4 可选真实）。
- `docs/AUTHORING.md`：town 字段表/键规则/报告说明 + 「自定义村庄（`town`）」章节 + 不支持项。
- `docs/evidence/2026-12-30-content-town.md`（本文件）。
- 未改 `README.md`/`docs/ROADMAP.md`/`docs/TUTORIAL.md`（建议见下）。

## 建议 README / ROADMAP / TUTORIAL 文字（供 Lead 合并，本轮未改）

### README（内容构建器/CLI 概览与测试计数）

中文建议：

> `rmtool content new` 现支持 `item`/`armor`/`weapon`、静态与 `custom=true` 原生 `style`、`quest`/`map`/`monster`/`recipe`（默认仅元数据；`map`/`quest` 支持 `--native`；`recipe` 原生行仅批量且需同批原生武器；原生 `monster` 不支持）、`amulet` 原生 bundle、`effect_preset`/`trait_preset` 内容预设，以及 **`town` 自定义离线村庄**：`content new --type town --key <local-key> --carrier 1..4 --name "<display>" [--npc] [--assets-dir DIR]` 或批量 `{"type":"town","key":...,"name":...,"carrier":...}`。全部 `town` 条目合并为一个 `towns` 批次，在 `mhgu.finalize()` 前直接调用 `rm.register_content`（纯 town 模组不捆绑/不加载 `lib/`；可与 item 等混合，产生独立的 `towns` 批次）。校验镜像 GU `runtime/gu/src/town.rs` 与 `rm_host_town_key`：`key` 1–31 字节 `[a-z0-9_-]`（宿主拼成 `<mod-id>/<key>`）、`name` 非空 UTF-8 ≤79 字节无控制字符、`carrier` 1–4、`npc` 可选布尔、未知字段/重复键拒绝、单批 ≤1 MiB；无 `content_key`/`content_id`/`content_meta`。构建器**不创建或伪造**私有资源；README 列出每村所需的 `romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]}`，可选 `--assets-dir`/`assets_dir` 只做存在性预检（缺失 exit 2 且不写模组；默认仅 warning + README）。**限制**：离线/室外/未接任务；进入自定义村庄需 native 模组调用 `rm_native_town_request_v1`（本 Lua 构建器不含旅行 UI/native 代码）；真实游戏内行为待实机验收；资源内容与载体兼容由作者负责。详见 `docs/AUTHORING.md`「自定义村庄（`town`）」与 `docs/evidence/2026-12-30-content-town.md`。`make test` 现为 **727 tests**（默认 47 skipped；设 `MHGUXX_RELINK` 时 1 skipped）；`test_content_town.py` 24 tests（20 便携 + 4 可选真实 `rmod_check`/Lua 5.5.1 & LuaJIT mock host）。

English suggestion:

> `rmtool content new` now also builds **custom offline towns** (`--type town --key <local-key> --carrier 1..4 --name "<display>" [--npc] [--assets-dir DIR]`, or batch `{"type":"town",...}`). All `town` entries merge into one `towns` batch submitted directly via `rm.register_content` before `mhgu.finalize()`; a town-only mod bundles/loads no `mhgu` libs, while mixed batches keep one separate `towns` call plus the usual `mhgu` batch. Validation mirrors GU `runtime/gu/src/town.rs` / `rm_host_town_key`: `key` 1–31 bytes of `[a-z0-9_-]` (host-qualified to `<mod-id>/<key>`), nonblank UTF-8 `name` ≤79 bytes without control characters, `carrier` 1–4, optional boolean `npc`, unknown fields/duplicate keys rejected, ≤1 MiB per batch; no content key/`content_id`/`content_meta`. The builder **never creates or fakes assets**: generated READMEs list `romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]}`, and optional `--assets-dir`/`assets_dir` only pre-checks existence (missing files exit 2 without writing; default is warning + README only). Limits: offline/outdoor/no posted quest; entering a custom town requires a native mod calling `rm_native_town_request_v1` (this Lua builder includes no travel UI/native code); real in-game acceptance is pending; authors own archive contents/carrier compatibility. See `docs/AUTHORING.md` (“Custom towns”) and `docs/evidence/2026-12-30-content-town.md`. `make test` is now **727 tests** (47 skipped by default; 1 skipped with `MHGUXX_RELINK`); `test_content_town.py` has 24 tests (20 portable + 4 optional real `rmod_check`/Lua 5.5.1 & LuaJIT mock host).

### ROADMAP（M3 内容构建器条目与测试计数）

中文建议：

> **内容构建器扩展 4（2026-12-30，已完成，离线验证）**：新增自定义离线村庄 `town` 构建器（`content new --type town --key/--town-key --name --carrier 1..4 [--npc] [--assets-dir]`；批量 `{"type":"town",...}` 与顶层 `assets_dir`/`--assets-dir`）。多个 town 合并为一个 `towns` 批次，在 `mhgu.finalize()` 前直接 `rm.register_content`（纯 town 模组不捆绑/不加载 `lib/`）；town+item 等混合时保留独立 `towns` 批次（真实 Lua mock host 验证两批顺序）；校验镜像 GU `Manifest`/`prepare`/`rm_host_town_key`（key 1–31 `[a-z0-9_-]`、完整键 <96、name 非空 UTF-8 ≤79 无控制字符、carrier 1–4、npc 布尔、未知/缺失/重复 key 拒绝、单批 ≤1 MiB），无 `content_key`/`content_id`/`content_meta`。README 逐村列出 `romfs/nativeNX/arc/rtown/<mod-id>/<key>/{v.arc,a00.arc[,npc.arc]}` 自备资源与无旅行 UI/离线限制；`--assets-dir` 仅存在性预检（缺失 exit 2 不落盘；默认 warning + README）。`rmod_check` 真实 0/0，真实 Lua 5.5.1 & LuaJIT mock host 验证直接 `towns` JSON 与失败传播；新增 **24 tests**（`test_content_town.py` 20 便携 + 4 可选真实），全量 **727 tests**（默认 47 skipped；设 `MHGUXX_RELINK` 时 1 skipped）；AUTHORING + `docs/evidence/2026-12-30-content-town.md`。**仍手写/未支持**：进入/切换自定义村庄的 native 查询/请求调用与 F1 菜单（需 native 模组；本 Lua 构建器不含）、native C/Android 构建器、Workbench 单条表单的 town、资源内容/载体兼容校验、自动实机验收；town 真实游戏内进村/资源加载待实机。**M3 剩余**：Workbench 单条内容表单纳入 town/amulet/预设等新类型；native 旅行配对示例/菜单；资源内容校验（可选）；实机验收清单。

### TUTORIAL（新增自定义村庄步骤）

中文建议：

> **自定义村庄（`town`）**：准备自己的私有村庄包（`v.arc` 主场景、`a00.arc` area 0，`--npc` 时再加 `npc.arc`），放在暂存目录的 `romfs/nativeNX/arc/rtown/<mod-id>/<key>/` 下。运行 `python3 -B -m rmtool content new demo-town --type town --key terrace --carrier 1 --name "Azure Terrace" --assets-dir assets --dest out --relink "$RELINK"`；输出 `created out/demo-town (town content mod; full key=demo-town/terrace, carrier=1, npc=false; assets ok: 2 file(s) under mod root layout)`，生成 `main.lua` 直接 `rm.register_content("{\"towns\":[...]}")`（无 `mhgu` 库依赖），`rmod_check` 0/0。不传 `--assets-dir` 时仅提示未检查资源，README 列出精确路径。把模组目录复制到 `runtime_mods/` 并重启，`log.txt` 查 `[rm] register_content <id>: registered (rc=0)`、`[rm] town: ...`；进入自定义村庄需 native 模组调用 `rm_native_town_request_v1`（参考上游 `sdk/runtime-mod/examples/town`；本 Lua 模组不含 F1 旅行菜单）。批量可用 `{"mod_id":"kit","entries":[{"type":"town","key":"port","name":"Port Town","carrier":3,"npc":true},{"type":"town","key":"terrace","name":"Azure Terrace","carrier":1}]}` 与 `content batch ... --assets-dir assets --json`；多个 town 合并为一个 `towns` 批次，与 item 等混合时另加一个 `mhgu` 批次。限制：离线/室外/未接任务；资源只做存在性预检，内容与载体兼容由作者负责；勿复制/分发原版游戏数据；真实游戏进村/资源加载仍待实机验收。

### 证据索引 / 相关文档

- 新增 [`docs/evidence/2026-12-30-content-town.md`](2026-12-30-content-town.md)（支持矩阵、字段/校验来源、真实 `rmod_check`/Lua 输出、静态输出对比、限制、建议文字）。
- 前序证据 [`docs/evidence/2026-12-30-content-amulet-presets.md`](2026-12-30-content-amulet-presets.md)、[`docs/evidence/2026-12-30-content-item-weapon-bindings.md`](2026-12-30-content-item-weapon-bindings.md) 中“town 不支持/未实现”的状态由本轮更新；其余 `custom=true`、原生 quest/map/recipe、amulet/预设/绑定、monster/controller 结论仍有效。

## 合并后 Windows CI 修复与跨平台 CI（提交 `42c05c5`，临时镜像 `MEKCCK/rm-tools-ci`，已删）

- 合并后首次 CI（`f2088f9`）Windows 3 个 Python job 失败：`check_town_assets` 缺失资源错误把 `Path` 直接格式化为 Windows 反斜杠（`kit\port\npc.arc`），测试/文档期望 POSIX 路径。修复：缺失列表改为 `path.relative_to(base).as_posix()`（错误消息跨平台稳定；Linux/macOS 行为不变）。
- 修复后 CI（`42c05c5`）：`RM tools tests` run **`52788054489`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**727 tests**）；`RM Workbench build` run **`52788054620`** **ubuntu+windows success**。
- 本地：`python3 -m unittest tests.test_content_town` 24 OK（默认，4 skipped）；全量 727 tests OK（默认 46 skipped）；真实 `MHGUXX_RELINK` 下 727 OK（0 skipped）；`--self-test` 含 `archive=ok`、`find=ok` 等全部通过；`git diff --check` 干净；临时仓库已删。
