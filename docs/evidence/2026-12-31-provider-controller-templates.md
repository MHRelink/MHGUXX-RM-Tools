# 本地模板：provider/consumer 依赖别名 + 独立 Lua controller（2026-12-31）

> 任务：`task-86`（Python/CLI 侧“模板 provider 生态、原生 monster/独立 controller”）。工作树 `/home/elite/Projects/MHGUXX-RM-Tools/.work/provider-controller`，分支 `feat/provider-controller`，基线 `main` = `a0567b8`。本批交付 3 个**本地模板**（`lua-provider` / `lua-consumer` / `lua-controller`）、1 个预设（`controller-v1-lua`）、18 个新测试、AUTHORING 章节与本证据；**未改**顶层 README/ROADMAP/TUTORIAL/CHANGELOG/workbench（建议文本见 §8），未改上游 Relink 检出、未 push。

## 1. 交付摘要

| 项 | 结果 |
|---|---|
| 模板总数 | **17** = 14 既有（`lua`/`lua-hello`/`native`/`native-c`/`wasm`/`wasm-c`/`lua-f1`/`lua-f1-page`/`lua-ui`/`lua-events`/`lua-hit-logger`/`lua-content`/`lua-weapon`/`wasm-rust`）+ **3 本地**（`lua-provider`/`lua-consumer`/`lua-controller`） |
| 本地模板来源 | 由 `rmtool/templates.py` 内嵌生成；`templates --json` 中 `sources: []`、`missing: []`、`available: true`；不复制上游示例文件；`new` 仍调用上游 `rmod_check` 校验 |
| 预设 | 28 → **29**（新增 `controller-v1-lua`，`events` 类：events 3→4）；`preset templates` 画廊 17 条 |
| CLI 接线 | `new --template` choices/help、`templates`（JSON + 人类输出 `[ready (local)]` + 本地模板说明）、`preset templates` 均自动包含 3 个本地模板（`cli.py` 更新人类输出与 help 文案） |
| 新测试 | `tests/test_provider_controller_templates.py`：**18 tests**（11 portable + 7 真实 Relink/Lua 可选，默认 skipped=7） |
| 全量测试（默认） | **850 tests OK（skipped=56）**，基线 832（skipped=49；+18 tests、+7 skipped） |
| 全量测试（`MHGUXX_RELINK`） | **850 tests OK（0 skipped，108.574s）**（真实 Relink + Lua 5.5.1 + LuaJIT 2.1） |
| 真实校验 | 真实 Relink `/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`（`rmod_check.py`、`deps`/`load-plan`）与真实 `lua` 5.5.1 / `luajit` 2.1 mock host |
| 临时目录 | 全部在 `.work/tmp/...`（`TMPDIR`/`RMTOOL_TEST_TMP`），未写 `/tmp`；`.work/` 不入库 |
| 既有测试改动（lead 批准） | 仅最小化更新硬编码计数/集合/allowlist：`tests/test_rmtool.py`（14→17 + 3 名称）、`tests/test_presets.py`（gallery 14→17、kind/language map、描述关键词、`ALLOWED_RM_NAMES` +4）；未削弱其它断言 |

## 2. 模板清单与计数（14 → 17，非 16）

任务描述一处写“14→16”，但列出了 3 个模板；经 lead 确认按 **3 个全部交付、总数 17** 执行（14 + 3）。

- 既有 14 个模板的**顺序、来源、kind/language 不变**（`TEMPLATES[:14] == OLD_TEMPLATES` 由测试断言；`SIMPLE_TEMPLATES` / `EXAMPLE_TEMPLATES` 未改）。
- 本地 3 个追加在末尾：`lua-provider`、`lua-consumer`、`lua-controller`（`LOCAL_TEMPLATES`；`PROVIDER_ALIAS = "rm-example-lib"`；`ALIAS_TEMPLATES = ("lua-provider", "lua-consumer")`）。
- `gallery()`：本地模板 `kind="lua"`、`sources=[]`、`missing=[]`、`available=True`；`--kind native|wasm` 不包含本地模板；旧模板 `sources` 仍为上游路径（如 `lua-f1` → `examples/hello-f1/{mod.ini,main.lua}`，`wasm-rust` → 3 个文件）。

实测（`templates --json --relink "$RELINK"`）：

```json
count = 17
{"name": "lua-provider", "kind": "lua", "description": "Dependency provider (provides rm-example-lib)", "description_zh": "依赖提供者（provides = rm-example-lib）", "available": true, "missing": [], "sources": []}
{"name": "lua-consumer", "kind": "lua", "description": "Dependency consumer ([dependencies] rm-example-lib)", "description_zh": "依赖消费者（[dependencies] rm-example-lib）", "available": true, "missing": [], "sources": []}
{"name": "lua-controller", "kind": "lua", "description": "Independent Lua controller (register_controller_v1)", "description_zh": "独立 Lua 控制器（register_controller_v1）", "available": true, "missing": [], "sources": []}
```

`templates --kind lua` 人类输出末尾：

```text
lua-provider     lua     Dependency provider (provides rm-example-lib) [ready (local)]
lua-consumer     lua     Dependency consumer ([dependencies] rm-example-lib) [ready (local)]
lua-controller   lua     Independent Lua controller (register_controller_v1) [ready (local)]
Create: rmtool new MOD_ID --template NAME --dest DIR
Local templates (lua-provider, lua-consumer, lua-controller) need no upstream example inputs; they still run rmod_check.
```

`rmtool new --help` 的 `--template` choices 与 `--template` 帮助文本均含 `lua-provider, lua-consumer, lua-controller`；`preset templates --json` 返回 17 条，本地 3 条 `kind=lua, language=lua, command="rmtool new --template <name> <mod-id> --dest runtime_mods"`。

## 3. provider / consumer 模板

### 3.1 生成文件与语义

`lua-provider`（`mod.ini` + `main.lua` + `README.md` + `locales/en.ini` + `locales/zh.ini`）：

```ini
[mod]
id = my-lib
name = My Library
version = 1.0.0
author = Alice
description = Shared dependency provider
kind = lua
api = 1
game = 1.4.0
lua = main.lua
provides = rm-example-lib
```

- `main.lua`：`rm.shared_set('rm-example-lib.api', '{"provider":"<mod-id>","version":"1.0.0"}')` + `rm.log`；`shared_set` 失败用 `assert` 报错。
- README 说明 alias 契约、改名方式、版本范围、与 `lua-consumer` 的配对命令以及**范围**（启动/依赖 provider，不是 `effect_presets`/`trait_presets` 模板实现；不创建原生 monster）。

`lua-consumer`：

```ini
[mod]
id = my-addon
name = My Addon
version = 1.0.0
kind = lua
api = 1
game = 1.4.0
lua = main.lua

[dependencies]
rm-example-lib = >=1.0.0

# Advisory-only sections are optional; see `rmtool preset show manifest-tiers-provides`.
```

- `main.lua`：初始化 `rm.shared_get('rm-example-lib.api')` 读取 provider 记录；未发布时 `rm.log('warn', ...)` 并通过 `rm.event('host.frame', watch)` 每帧重试，最多 60 帧，成功后/放弃时 `rm.event_remove`；不强制 `[load_order]`（required 别名边已保证顺序）。
- README 写明单独/兄弟两种预期结果、`[recommends]`/`[suggests]`/`[soft_conflicts]` 可选、范围（不提供内容模板、不注册原生 monster）。

**别名语义**（与 Relink loader / `rmod_check.py` / `rmtool deps` 一致）：`[mod] provides` 是加载顺序与版本契约，不是模块加载器；`[dependencies]` 解析时精确 mod id 优先，否则匹配所有声明该别名的同级提供者；required 依赖等待任一匹配 provider 就绪。`rm-example-lib` 是固定别名，`lua-provider`/`lua-consumer` 的 `MOD_ID` 不能等于它（`new` 在写文件前 exit 2 报错）；改名需同时改 provider `provides` 与 consumer `[dependencies]`。

### 3.2 实测输出（真实 Relink）

`new` 生成（`TMPDIR=.work/tmp`，`--relink "$RELINK"`）：

```text
$ python3 -B -m rmtool new my-lib --template lua-provider --dest .work/tmp/evidence-pc/mods --name 'My Library' --author 'Alice' --description 'Shared dependency provider' --relink "$RELINK"
.work/tmp/evidence-pc/mods/my-lib: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
created .work/tmp/evidence-pc/mods/my-lib (lua-provider local template; see README.md)
rc=0

$ python3 -B -m rmtool new my-addon --template lua-consumer --dest .work/tmp/evidence-pc/mods --name 'My Addon' --relink "$RELINK"
.work/tmp/evidence-pc/mods/my-addon: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
created .work/tmp/evidence-pc/mods/my-addon (lua-consumer local template; see README.md)
rc=0
```

兄弟目录 `rmod_check` / `deps` / `load-plan`：

```text
$ python3 "$RELINK/sdk/runtime-mod/rmod_check.py" .work/tmp/evidence-pc/mods/my-lib .work/tmp/evidence-pc/mods/my-addon
.work/tmp/evidence-pc/mods/my-lib: 0 error(s), 0 warning(s)
.work/tmp/evidence-pc/mods/my-addon: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
rc=0

$ python3 -B -m rmtool deps .work/tmp/evidence-pc/mods --json    # rc=0
{"ok": true,
 "aliases": {"rm-example-lib": ["my-lib"]},
 "order": ["my-lib", "my-addon"],
 "warnings": [], "errors": [], "issues": [], "cycles": []}
alias edge: {"from": "my-addon", "to": "rm-example-lib", "range": ">=1.0.0", "optional": false,
 "installed": true, "installed_version": "1.0.0", "satisfied": true, "issue": null,
 "alias": true, "providers": [{"id": "my-lib", "version": "1.0.0"}]}

$ python3 -B -m rmtool load-plan .work/tmp/evidence-pc/mods --json   # rc=0
{"ok": true, "aliases": {"rm-example-lib": ["my-lib"]}, "order": ["my-lib", "my-addon"],
 "problems": [], "advisories": []}
mods = [["my-addon", "ready", []], ["my-lib", "ready", ["rm-example-lib"]]]
```

前置声明：`new my-addon` 在 provider 已存在时直接 0/0；若 `new` 单独创建 consumer，则 `new` rc=0 但输出 `0 error(s), 1 warning(s)`（见下）。

### 3.3 单独（缺 provider）预期行为

provider 单独 0/0；consumer 单独：`rmod_check` **0 error / 1 warning**（rc 0），`deps`/`load-plan` 报硬问题（rc 1）：

```text
$ python3 -B -m rmtool new my-addon --template lua-consumer --dest .work/tmp/evidence-pc/solo --relink "$RELINK"
.work/tmp/evidence-pc/solo/my-addon: 0 error(s), 1 warning(s)
  warning: required dependency 'rm-example-lib' is not in a sibling mod folder or provided as an alias (it must be installed; runtime refuses to load without it)
rmod_check: 0 error(s), 1 warning(s)
created .work/tmp/evidence-pc/solo/my-addon (lua-consumer local template; see README.md)
rc=0

$ python3 "$RELINK/sdk/runtime-mod/rmod_check.py" .work/tmp/evidence-pc/solo/my-addon
.work/tmp/evidence-pc/solo/my-addon: 0 error(s), 1 warning(s)
  warning: required dependency 'rm-example-lib' is not in a sibling mod folder or provided as an alias (it must be installed; runtime refuses to load without it)
rmod_check: 0 error(s), 1 warning(s)
rc=0

$ python3 -B -m rmtool deps .work/tmp/evidence-pc/solo --json   # rc=1
{"ok": false, "aliases": {}, "order": ["my-addon"],
 "errors": ["my-addon: mod.ini: required dependency 'rm-example-lib' is not in a sibling mod folder (it must be installed; runtime refuses to load without it)"],
 "issues": [{"severity": "error", "code": "missing-dependency", "mod": "my-addon", "peer": "rm-example-lib", "range": ">=1.0.0", "message": "mod.ini: required dependency 'rm-example-lib' is not in a sibling mod folder (it must be installed; runtime refuses to load without it)"}]}

$ python3 -B -m rmtool load-plan .work/tmp/evidence-pc/solo --json  # rc=1
{"ok": false, "order": [], "problems": ["my-addon: required rm-example-lib >=1.0.0: missing"], "advisories": []}
```

> 说明：任务描述写“consumer 单独 `rmod_check 0/0`”；实测上游 `rmod_check.py` 对 required 依赖缺失是 **warning**（`warnings.append("required dependency ... not in a sibling mod folder ...")`），因此单独为 **0 error / 1 warning**，不是 0/0；runtime 仍拒绝加载。这与任务同时要求的“`[dependencies] rm-example-lib = >=1.0.0`”和“missing-provider warning/failure behavior”一致。lead 已确认按此如实记录。若需 consumer 单独严格 0/0，只能把依赖降为 `[optional_dependencies]`/`[recommends]`，但那不再是硬依赖。

### 3.4 Lua mock host（真实 `lua` 5.5.1 / `luajit` 2.1）

`tests/test_provider_controller_templates.py` 内的 mock host harness 加载生成的 `main.lua`：

- **PAIR**：同一进程先 provider 后 consumer，共享 mock `rm.shared_*`；断言 payload `{"provider":"my-lib","version":"1.0.0"}`、2 条日志（provider ready → consumer ready）且 consumer 不注册 `host.frame`（`rm.event` 被调用即报错）。
- **FALLBACK**：shared key 初始缺失 → `host.frame` watcher 注册；第二次 frame 前 provider 发布 → 断言 `event_remove` 1 次、ready 日志；再次调用旧快照不重复 remove。
- **LIMIT**：60 帧仍缺失 → 第 60 帧后 remove 1 次、日志共 62 条（1 init warn + 60 probe warns + 1 give-up）。

```text
-- lua (Lua 5.5.1)      PAIR_OK / FALLBACK_OK / LIMIT_OK (rc=0)
-- luajit (LuaJIT 2.1)   PAIR_OK / FALLBACK_OK / LIMIT_OK (rc=0)
```

## 4. 独立 controller 模板（`lua-controller`）

### 4.1 API 与生成骨架

采用上游文档/源码确认的 **RM 通用控制器 V1**：`rm.register_controller_v1(update, hud, monster_hook)`（`runtime/runtime_mod_lua.c` `l_register_controller`：最多 3 个参数，均须为 function 或 nil；返回 `true` 或 `nil, err`；成功时保存 update/hud/monster hook 引用）。生成 `main.lua` 51 行：

- `update(dt)`：累计 `elapsed`（秒）；`dt` 单位秒，在 `host.frame` 前每帧执行。
- `hud(width, height, menu_open)`：`menu_open` 为真时直接返回；否则 `rm.hud_text(16, height - 36, 18, 0xffffffff, text)` 显示 `"<mod-id>  <秒>  ticks=<n>"`。
- `monster_hook(event)`：`event.event == rm.HOOK_TICK and event.args[1] == 1` 时 `ticks = ticks + 1`；`return nil`（委托；注释说明返回 0 不是委托）。
- 注册：`local ok, err = rm.register_controller_v1(update, hud, monster_hook); assert(ok, ...)`；随后 `rm.log('info', ... controller registered ...)`。
- 可选订阅注释：`-- assert(rm.register_content([[{"monster_overrides":[{"id":43,"slots":[],"hooks":[5]}]}]]))`；取消注释后仍 `rmod_check 0/0`（测试覆盖副本），未订阅时 `monster_hook` 不被调用、`update`/`hud` 正常。
- 不产生任何 `rm.register_content` 批次（未注释时）；不是 `effect_presets`/`trait_presets` provider；不创建物种/模型/动作图/命中/任务出生。

### 4.2 独立 controller vs 原生 v17 / WASM（文档/预设/README 均记录）

- **Lua**：`rm.register_controller_v1(update, hud, monster_hook)`（本模板；通用控制器 V1）。
- **Native v17**：`rm_native_lookup(api, "rm_native_register_controller_v1")` 取独立导出，填 `RmControllerV1`（`size=sizeof spec, version=1, user, update, hud, monster`，未用填 `NULL`；`runtime/mod_native_content.h`）；`RmHostApi` v17/992B 布局不变；可选独立导出，不改 ABI。
- **WASM**：`rm_register_controller_v1(flags, exchange)`（`flags` 位 1/2/4 → `rmod_update_v1`/`rmod_hud_v1`/`rmod_monster_hook_v1`）。
- **生命周期**：仅 init 注册一次/模组；无内容批次则 init 成功即激活；有批次须全部成功才激活（失败不激活/回滚）；无热卸载；回调不得阻塞/重入；Lua 错误计入模组错误预算；仅 `monster_hook` 可调用 `monster_op_v1`。
- **边界**：**原生 monster 仍不支持/需手写**（GU 资源槽 0/4/30/32/33/34 等、动作库/命中/受击数据、`monsters[]`/`monster_overrides[]` 手写批次；`rmtool content` 不生成原生 monster、无内容构建器、无头无法验证可玩怪物）。术语上：任务里的“V2 controller”对应上游“通用控制器 V1 + 可选怪物事件/V2 回调”；`register_monsters_v2` 与 `controller.observations/actions` 属怪物 V2 批次，本模板不生成，也未包含 `controller.observations`/`actions`（rmod_check 无需、且不属于独立 controller V1）。`lua-controller` 仅控制器侧。

### 4.3 实测输出

```text
$ python3 -B -m rmtool new my-ctrl --template lua-controller --dest .work/tmp/evidence-pc/ctrl --name 'My Controller' --relink "$RELINK"
.work/tmp/evidence-pc/ctrl/my-ctrl: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
created .work/tmp/evidence-pc/ctrl/my-ctrl (lua-controller local template; see README.md)
rc=0

$ python3 -B -m rmtool check --json .work/tmp/evidence-pc/ctrl/my-ctrl --relink "$RELINK"
rc=0
{"ok": true, "returncode": 0, "errors": [], "warnings": [], "hints": []}
```

取消注释订阅的副本 `my-ctrl-sub`：`rmod_check` → `0 error(s), 0 warning(s)`（真实测试断言）。

Mock host（真实 Lua/LuaJIT）断言：三个回调均为 function；`register_controller_v1` 只收到 1 次调用；`update(0.25)+update(0.75)` 后 `hud(1280,720,false)` 产生 1 次 `hud_text`，文本含 `1.0s`、`ticks=0`，坐标 `x=16, y=720-36, px=18, color=0xffffffff`；`hud(..., true)` 不绘制；`monster_hook({event=5,args={1,...}})` 返回 `nil`，`args={0}` 不计数；再次 `hud(false)` 文本含 `ticks=1`。

```text
-- lua (Lua 5.5.1)      CONTROLLER_OK (rc=0)
-- luajit (LuaJIT 2.1)   CONTROLLER_OK (rc=0)
```

> 未在真实游戏内验证；`test-runtime-mod`/`test-gu-content` 未重跑（本批不改 C/Lua 运行时；模板只调用已存在 API）。上游 `tests/test_runtime_mod.c`/`tests/controller_mod.c` 已覆盖注册/回滚/事件（见预设 notes/see）。

## 5. 预设与画廊

- 新增 `controller-v1-lua`（`events` 类）：可复制 Lua 片段（`rm.register_controller_v1` + HUD + `HOOK_TICK` + 可选 `monster_overrides` 注释）、6 条 notes（API/生命周期/订阅方式/独立 controller vs 原生 monster/Native v17 & WASM/脚手架与无头验证）、5 条 see（API、MONSTERS、`mod_native_content.h`、`tests/controller_mod.c` + `test_runtime_mod.c`、workflow/template）。
- `workflow-new-template` notes 追加本地模板说明（provider/consumer/controller、别名、不创建 native monster）；preset body/其余 notes 未变。
- `preset list --json`：`count = 29`（28 + 1）；`preset templates --json`：17；`preset show controller-v1-lua --var mod_id=my-ctrl` 实测正常渲染。

```text
$ python3 -B -m rmtool preset list --json | ...
count = 29
controller-v1-lua | events | Independent Lua controller V1 (update / HUD / monster hook)
```

## 6. 测试

`tests/test_provider_controller_templates.py`（**18 tests**）：

| 类 | 数量 | 覆盖 |
|---|---|---|
| `LocalTemplateInventoryTests` | 4 | 本地模板注册/旧 14 顺序/旧 map 不变；gallery 本地行 `sources=[]`/available/kind 过滤；`templates --json`/`--kind lua`/`new --help`/`preset templates --json`；别名 mod id 拒绝、`--kind` 不匹配、非法 mod id、已存在目标、rc2 不写文件 |
| `LocalTemplateGenerationTests` | 5 | provider/consumer/controller 文件集合、`mod.ini`（`provides`/`[dependencies]`/元数据）、`main.lua` 标记、README、locales、`new` 输出；`new --json` 成功/检查失败；单遍 token 替换（`--name "A @MOD_ID@ B"` 不二次展开）与缺省 `--name` |
| `ControllerPresetTests` | 2 | `controller-v1-lua` 类别/占位符/片段/生命周期与边界 notes/see；`workflow-new-template` 本地模板说明 + 预设 id 唯一性 |
| `RealLocalTemplatesTests`（可选） | 7 | 真实 `templates` 全部 17 ready；旧 `lua` 模板与 `lua-ui` 示例（`main.lua` 与上游字节一致）未变；provider+consumer 兄弟 `rmod_check`/`deps`/`load-plan` 0/0 与别名边；provider/consumer 单独预期结果；controller `rmod_check` 0/0 + 取消注释订阅仍 0/0 + `check --json`；provider/consumer mock host（pair/fallback/limit）；controller mock host |

运行方式（真实 Relink 可选测试通过 `MHGUXX_RELINK` 启用；`lua`/`luajit` 存在时运行 mock host）：

```sh
# 默认（无真实 Relink）：11 passed, 7 skipped
TMPDIR="$PWD/.work/tmp" RMTOOL_TEST_TMP="$PWD/.work/tmp" unset MHGUXX_RELINK
python3 -B -m unittest discover -s tests -p 'test_provider_controller_templates.py'
# Ran 18 tests ... OK (skipped=7)

# 真实 Relink + Lua：18 passed
TMPDIR="$PWD/.work/tmp" RMTOOL_TEST_TMP="$PWD/.work/tmp" \
  MHGUXX_RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink \
  python3 -B -m unittest discover -s tests -p 'test_provider_controller_templates.py'
# Ran 18 tests ... OK
```

全量（`TMPDIR=$PWD/.work/tmp RMTOOL_TEST_TMP=$PWD/.work/tmp`）：

```text
# 默认
Ran 850 tests in 92.053s
OK (skipped=56)

# MHGUXX_RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink
Ran 850 tests in 108.574s
OK
```

基线（改动前，同一工作树）：`Ran 832 tests in 161.094s / OK (skipped=49)`。新增 `test_provider_controller_templates` 18 tests；既有 `test_rmtool` 62、`test_presets` 75 通过。

## 7. 改动文件

- `rmtool/templates.py`：`LOCAL_TEMPLATES`/`PROVIDER_ALIAS`/`ALIAS_TEMPLATES`；内嵌 3 个 `main.lua`、3 个 README、`_render_local`/`_local_ini`/`_create_local`；`_sources`/`gallery`/`create` 接入；`_DESCRIPTIONS`/`_DESCRIPTIONS_ZH`。
- `rmtool/presets.py`：`controller-v1-lua` 预设；`workflow-new-template` notes；`_TEMPLATE_GALLERY` 3 条本地模板描述。
- `rmtool/cli.py`：`templates` 人类输出 `[ready (local)]` + 本地模板说明；`templates`/`new`/`--kind` help 文案。
- `tests/test_provider_controller_templates.py`（新，18 tests）。
- `tests/test_presets.py`、`tests/test_rmtool.py`：仅模板计数/集合/关键词/allowlist 最小更新（lead 批准）。
- `docs/AUTHORING.md`：模板章节（17 模板、provider/consumer 工作流与预期、独立 controller、生命周期、Native v17/WASM 对照、原生 monster 边界、English summary）；「其它明确不在构建器范围」三处同步。
- `docs/evidence/2026-12-31-provider-controller-templates.md`（本文件）。

`git diff --check` 干净；未改 README/ROADMAP/TUTORIAL/CHANGELOG/workbench/agent.py；未 push。

## 8. 待同步文档建议（本批未改，供 lead 合并）

- `README.md`：L94 `28 个...预设` → `29 个`（补 `controller-v1-lua`）、`14 个模板画廊` → `17 个`（14 上游/示例 + 3 本地 `lua-provider`/`lua-consumer`/`lua-controller`）；L108 测试 `832` → `850`，按模块加 `test_provider_controller_templates 18`，可选真实测试 `17` → `24`，`默认 49 skipped` → `56 skipped`，`832 OK/0 skipped` → `850 OK/0 skipped`；L247 `templates.py` 说明补本地模板；L257 `28 个精选预设 + 14 模板画廊` → `29 个精选预设 + 17 模板画廊`。可加完成条目：本地 provider/consumer/controller 模板 + `controller-v1-lua` 预设 + 17 模板画廊。
- `docs/ROADMAP.md`：L17/L30 测试数 832→850、可选 17→24、skipped 49→56；L86/L92 模板 14→17、预设 28→29（events 3→4）；L212「仍待做」中“模板 provider 生态、独立 controller”改为“本地启动/依赖 provider 模板（`lua-provider`/`lua-consumer`）与独立 Lua controller 模板（`lua-controller`）/预设已交付；RM 内容模板实现（`effect_presets`/`trait_presets` 提供者）、原生 monster 行/内容构建器、真实游戏内验证仍待做/手写”。
- `docs/TUTORIAL.md`：§1 模板说明补 17 模板与本地 3 模板（provider/consumer 配对、`deps/load-plan`、consumer 单独 1 warning；`lua-controller` + 取消注释订阅、`controller-v1-lua`）；L373“仍手写/未支持的构建器”更新：独立 controller 现有本地模板/预设（`content` 构建器仍不生成）；原生 monster 仍手写。
- `CHANGELOG.md`：L15 `14 模板 + 28 预设` → `17 模板 + 29 预设`；L21 测试 832→850、skipped 49→56、`MHGUXX_RELINK` 850 OK；L13/L40 把“独立 controller”从仍手写移出（保留原生 monster/RM 内容模板实现手写）；新增本批条目。
- `workbench/README.md`：`--self-test-authoring` 输出示例 `templates=14 available=14` → `templates=17 available=17`（代码动态读取 `rmtool templates --json`，无需改 C++；`mods/ready/edges/problems` 取决于当前 Relink 检出）；Builder 模板页将动态显示本地 3 模板（`sources` 为空 → ready），建议重建后复核 `--self-test-authoring` 与截图；`workbench/src/main.cpp` 无需改（本批未改）。
- `rmtool/agent.py`：`templates`/`new` 工具描述可补“local lua-provider/lua-consumer/lua-controller”；`new` 的 `template` enum 已动态取自 `TEMPLATES`（无需改 schema）；`AGENT.md`/`docs/AGENT-INTEGRATION.md` 如列模板名/数量需同步。
- `pyproject.toml`/`Makefile`：无改动（测试自动发现）。

## 9. 限制与未验证

- **真实游戏内未验证**：provider/consumer 的 shared key 读取与加载顺序只由真实 `rmod_check`、`deps`/`load-plan` 与 Lua mock host 验证；`runtime_mods/shared` 在真实进程内的行为、F1/游戏内加载顺序、consumer 在真实加载器失败时的提示未实机验证。
- **原生 monster 不支持/手写**：无 `monsters[]` 资源/动作图生成器、无可玩怪物无头验证；`lua-controller` 只做控制器侧；`controller-v1-lua` 不含怪物 V2（`register_monsters_v2`/`controller.observations`/`actions`）批次。
- **RM 内容模板实现**：`effect_presets`/`trait_presets` 的自定义模板提供者仍需手写；`lua-provider` 只是启动/依赖 provider（`provides` + shared key），不提供 content template。
- **controller 无真实 C 运行时执行**：未运行 `test-runtime-mod`/`test-gu-content`；Lua mock host 只验证注册调用与回调派发契约，不验证真实 `RmHostApi` 内存布局/线程环境；`RmHostApi` v17/`rm_native_register_controller_v1` 对照来自上游文档/头文件（`runtime/mod_native_content.h`、`docs/RUNTIME-MODS-API.md`）。
- **consumer 单独不是 0/0**：按上游 `rmod_check` 语义为 0 error / 1 warning（`deps`/`load-plan` exit 1）；已写入模板 README、AUTHORING、测试与证据。
- **别名固定 `rm-example-lib`**：未加 `--alias` 参数；改名需手工同步 mod.ini 与 consumer；provider/consumer 的 `MOD_ID` 不得等于该别名。
- **本地模板只支持 Lua**：`--kind native|wasm` 配本地模板 exit 2；`new` 仍需 Relink 检出（`rmod_check` 委托上游），不是无 SDK 离线脚手架。
- **不写 `/tmp`**：测试/命令使用 `TMPDIR`/`RMTOOL_TEST_TMP` = 工作树 `.work/tmp`；`new --json` 的内部 `TemporaryFile` 也受 `TMPDIR` 约束。

## 合并与最终 CI（2026-12-31）

- 合并 `feat/provider-controller`（`47f645b`）→ `0944677`；无冲突。全量测试：默认 **850 tests OK（56 skipped）**；`MHGUXX_RELINK` **850 OK（0 skipped）**；Workbench 动态读取 `templates --json` → `--self-test-authoring` 更新为 `mods=23 ready=21 templates=17 available=17 edges=2 problems=2`（`--self-test` token 不变）。
- **公开仓库 Actions（`743c51b`，含后续 Builder/异步/编辑器批次）**：`RM tools tests` run **`52854219336`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；850 tests）；`RM Workbench build` run **`52854219341`** **ubuntu-latest + windows-latest 均 success**。
- 限制不变：真实游戏内未验证；原生 monster 仍手写；RM 内容模板实现（`effect_presets`/`trait_presets` 自定义 provider）仍手写；别名固定 `rm-example-lib`；仅 Lua 本地模板。
