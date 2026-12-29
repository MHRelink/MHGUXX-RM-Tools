# 教程与示例库验证：`docs/TUTORIAL.md` + `examples/`（2026-12-30）

任务：`task-49`（M4 文档：创作教程 + 可验证示例规格 + 证据）。仓库 `MHGUXX-RM-Tools`，基线 `c35fc1b`；验证工作区包含并行任务的未提交改动（`dist-sign` 的 Ed25519 索引签名、`content-style` 的 `content.py`、`workbench-dist2` 的 Workbench 分发/CI/Validate 区块）；`MHGUXX-Relink` 由 `upstream-sync2` 从 `1.0-preview-15-gea74d0c8` 前身推进到 `1.0-preview-18-gea74d0c8`，最终复跑在 `1.0-preview-18-gea74d0c8` 上完成。

- 新增文件（本任务只新增，未编辑任何既有文件）：`docs/TUTORIAL.md`、`examples/README.md`、`examples/workshop-kit-localized.json`、`examples/workshop-kit-armor-set.json`、`examples/enabled.txt.example`、`docs/evidence/2026-12-30-tutorial-examples.md`。
- 未修改：`README.md`、`docs/AUTHORING.md`、`docs/ROADMAP.md`、`docs/ARCHITECTURE.md`、`examples/workshop-kit.json`、Python/Workbench 源码、`.github/workflows/*`。未执行 `git add/commit/push`（`ci init` 验证只在 `.work/tutorial/` 的临时 git 仓库里 `git init/add/commit`，未 push）。
- 验证临时文件全部在 `.work/tutorial/` 与 `.work/validate-tutorial.sh`；验证后清理（见[清理](#10-清理与复现)）。`TMPDIR` 指向 `.work/tutorial/tmp`，未主动写 `/tmp`。
- 未修改 `MHGUXX-Relink` 的上游示例；`deps`/`load-plan` 验证对 `$RELINK/sdk/runtime-mod/examples` 只读，`dep-user` 复制到 `.work/tutorial/dep-demo/` 后再演示缺依赖。

## 0. 环境

| 项 | 值 |
| --- | --- |
| 平台 | Linux（x86_64） |
| Python | 3.14.10（`rmtool` 要求 ≥3.9；CI 覆盖 3.10/3.12/3.13） |
| `rmtool` | 0.1.0 |
| `cryptography` | 51.0.1（仅 keygen/Ed25519/索引签名使用；已预装，未执行 `pip install`） |
| MHGUXX-Relink（起始） | `1.0-preview-15-g1c104d17-dirty`（`upstream-sync2` 进行中；脏文件仅为 `docs/STATUS.md`、`runtime/hle/latejoin.c`） |
| MHGUXX-Relink（最终复跑） | `1.0-preview-18-gea74d0c8`（`ea74d0c8`，clean；`sdk/runtime-mod/{lib,rmod_*.py}` 与 `1c104d17` 相比无 diff） |
| MHGUXX-Monster-Ports | 本地检出（工作区 `.work/monster-ports/src`，无 git 元数据）；6 模块 / 6 active hunts；NDK `/opt/android-ndk`；MinGW `x86_64-w64-mingw32-gcc`；`cc`/`make`/`git` 可用 |
| 未使用/未验证 | 游戏本体与存档、ARC/04_assets、Android 设备、真实 GitHub Actions（本任务未重跑）、真实 Ports 构建、Workbench GUI（本任务未重建/点击） |

`doctor`（最终环境，节选；工作区路径省略）：

```text
[OK  ] runtime/Python: 3.14.10
[OK  ] toolchain/git: git version 2.56.1
...
[OK  ] toolchain/clang: clang version 23.1.7
[WARN] toolchain/wamrc: 未找到（可选：WASM/Native 构建与 AOT 需要）
[OK  ] toolchain/rust targets: armv7a-none-eabi, wasm32-unknown-unknown, x86_64-unknown-linux-gnu
[OK  ] relink/checkout: …/MHGUXX-Relink
[OK  ] relink/version: 1.0-preview-18-gea74d0c8
[OK  ] relink/SDK tools: rmod_new.py, rmod_list.py, rmod_check.py, rmod_audit.py, rmod_pack.py
[OK  ] relink/API docs: docs/RUNTIME-MODS-API.md
[OK  ] relink/guide: docs/RUNTIME-MODS-GUIDE.md
[OK  ] relink/SDK README: sdk/runtime-mod/README.md
[WARN] ports/Monster-Ports checkout: 找不到 MHGUXX-Monster-Ports 检出…
```

`doctor` 未传 `--ports` 时 Monster-Ports 为 `[WARN]`；`ports` 步骤显式传 `--ports <本地检出>`。

```text
rmtool 0.1.0
relink: …/MHGUXX-Relink  (1.0-preview-18-gea74d0c8)
  tools:  new=yes, list=yes, check=yes, audit=yes, pack=yes
  API:    60 files, 16514 lines (7 docs, 5826 lines)
ports:  (未找到 MHGUXX-Monster-Ports；可选，复用 port/registry 工具时需要)
```

> 说明：`MHGUXX-Relink` 在本任务期间被 `upstream-sync2` 从 `1.0-preview-15-g1c104d17-dirty` 推进到 `1.0-preview-18-gea74d0c8`。最终全部教程命令在**干净 `.work/tutorial`** 上用 `1.0-preview-18-gea74d0c8` 重新跑过（见第 2 节）；`catalog` 计数仍为 21 hooks / 23 events / 59 exports / 181 wasm_imports / 182 lua_api / 20 manifest / 15 content_fields，与 README 一致。

## 1. 示例验证（真实 Relink）

三个 JSON 规格位于 `examples/`；[examples/README.md](../../examples/README.md) 给出索引与命令。`content batch ... --out .work/tutorial/rmtool-out --json --relink "$RELINK"` 实测：

| 规格 / Spec | `ok` | `entries` 数 | 内容键 / keys | `rmod_check` | 退出码 |
| --- | --- | --- | --- | --- | --- |
| `examples/workshop-kit.json`（既有） | true | 3 | `workshop-kit:item/5301`、`workshop-kit:armor/1401/0`、`workshop-kit:weapon/31001` | `0 error(s), 0 warning(s)` | 0 |
| `examples/workshop-kit-localized.json`（新） | true | 5 | `item/5302`、`armor/1411/{0,1,2}`、`weapon/31002` | `0 error(s), 0 warning(s)` | 0 |
| `examples/workshop-kit-armor-set.json`（新） | true | 7 | `item/5303`、`item/5304`、`armor/1420/{0,1,2,3,4}` | `0 error(s), 0 warning(s)` | 0 |

`workshop-kit-localized` 的原始 JSON 报告：

```json
{"ok": true, "mod_id": "workshop-kit-localized", "output": "/…/.work/tutorial/rmtool-out/workshop-kit-localized", "entries": [{"type": "item", "id": 5302, "content_key": "workshop-kit-localized:item/5302"}, {"type": "armor", "id": 1411, "content_key": "workshop-kit-localized:armor/1411/0", "part": 0}, {"type": "armor", "id": 1411, "content_key": "workshop-kit-localized:armor/1411/1", "part": 1}, {"type": "armor", "id": 1411, "content_key": "workshop-kit-localized:armor/1411/2", "part": 2}, {"type": "weapon", "id": 31002, "content_key": "workshop-kit-localized:weapon/31002"}], "check": {"returncode": 0, "stdout": "/…/.work/tutorial/rmtool-out/workshop-kit-localized: 0 error(s), 0 warning(s)\nrmod_check: 0 error(s), 0 warning(s)\n", "stderr": ""}}
```

`workshop-kit-armor-set` 的 `entries` 顺序为 `item 5303`、`item 5304`、`armor 1420 part 0..4`；`check.returncode=0`，stdout 为 `0 error(s), 0 warning(s)`。三份输出目录在 `content batch` 成功后位于 `.work/tutorial/rmtool-out/<mod_id>/`，各含 `mod.ini`、`main.lua`、`lib/{mhgu,content,registry}.lua`、`README.md`。

### 1.1 新示例覆盖点（对照教程/要求）

- `workshop-kit-localized.json`：`name_locales`/`description_locales`（`en`/`zh`/`ja`，每字符合法 UTF-8）；3 部位防具系列共用 `model_id=12`、`price=900`、`defense=[16,24,32]`、`shop=true`；4 级武器数组：
  - `attack: [182,196,210,224]`（0..9999）
  - `kire_type: [133,134,134,135]`（0..163；133/134/135 为常见斩味类型）
  - `kire_level: [4,6,8,10]`（0..12）
  - `slots: [1,2,2,3]`（0..3）
  - `affinity: [0,5,10,15]`（−100..100）
  - `defense: [0,0,2,4]`（0..255）
  - `rarity: 4`（1..11）、`weapon_kind: "db"`、`data_id=31002`、`model_id=7`、`price=1800`
- `workshop-kit-armor-set.json`：同系列 `id=1420` 的 5 个部位（`part 0..4`）共用 `model_id=16`、`price=1600`、`defense=[20,30,40]`、`shop=true`；`item` 5303/5304 与 armor 的 `id`/内容键互不重复。
- `enabled.txt.example`：列出 `demo-settings`、`workshop-kit-localized`、`workshop-kit-armor-set`、`demo-armor`、`demo-item`（首次出现顺序）；`# off: workshop-kit`、`# off: demo-basic` 禁用；`demo-weapon` 故意不列，验证“未列出默认启用、排在其后”。验证见第 4 节。
- 生成后的 `workshop-kit-localized/main.lua` 实测（节选）：

```lua
mhgu.item("workshop-kit-localized:item/5302", {
    name = { en = "Workshop Token", zh = "工坊徽记", ja = "工房の証" },
    description = { en = "A token exchanged at the Workshop.", zh = "在工坊兑换物品用的徽记。", ja = "工房で交換に使う証。" },
    native = { id = 5302, rarity = 3, icon_type = 20, sell_price = 120, max_carry = 20 },
})
...
mhgu.equipment("workshop-kit-localized:armor/1411/0", {
    name = { en = "Workshop Crown", zh = "工坊头冠", ja = "工房クラウン" },
    description = { en = "Part of the Workshop armor series.", zh = "工坊防具系列的头部件。", ja = "工房防具シリーズの頭防具。" },
    native = { id = 1411, part = 0, model_id = 12, …, price = 900, shop = true,
        levels = { { defense = 16 }, { defense = 24 }, { defense = 32 } } },
})
...
mhgu.weapon("workshop-kit-localized:weapon/31002", {
    name = { en = "Workshop Cleavers", zh = "工坊双刃", ja = "工房クリーヴァー" }, …
    kind = 18, data_id = 31002, native = true, price = 1800, model_id = 7, rarity = 4,
    levels = {
        { attack = 182, kire_type = 133, kire_level = 4, slots = 1, affinity = 0, defense = 0 },
        { attack = 196, kire_type = 134, kire_level = 6, slots = 2, affinity = 5, defense = 0 },
        { attack = 210, kire_type = 134, kire_level = 8, slots = 2, affinity = 10, defense = 2 },
        { attack = 224, kire_type = 135, kire_level = 10, slots = 3, affinity = 15, defense = 4 },
    },
})
```

### 1.2 负例与边界（`content batch`，均退出码 2、不产生输出目录）

在 `.work/tutorial/ev-probes/specs/` 生成最小坏规格并运行 `content batch … --out .work/tutorial/ev-probes/out --json`：

| 规格 / Input | 实际输出 `error` |
| --- | --- |
| weapon `rarity: 12` | `entries[0]: --rarity out of range 1..11: 12` |
| weapon `kire_type: 164` | `entries[0]: --kire-type out of range 0..163: 164` |
| weapon `kire_level: 13` | `entries[0]: --kire-level out of range 0..12: 13` |
| armor `defense: [256]` | `entries[0]: --defense out of range 0..255: 256` |
| armor 同 `id` 不同 `price` | `entries[1]: armor series 1500 must share model_id, price, defense and shop with entries[0]` |
| armor `defense: [20, 10]` | `entries[0]: armor defense must be non-decreasing` |
| 两个 item 同 `id` 5400 | `entries[1]: duplicate item ID 5400 with entries[0]` |
| 未知字段 `foo` | `entries[0]: unknown field(s): foo` |
| `attack: [100,110]` + `slots: [1,2,3]` | `entries[0]: --slots length mismatch: got 3 value(s), expected 2 weapon level(s) from --attack (pass one scalar to broadcast or 2 per-level value(s))` |
| `shop: "yes"` | `entries[0]: shop must be a boolean` |
| 重复 JSON 字段 `mod_id` | `duplicate JSON field 'mod_id'` |
| `mod_name: "Bad # Name"` | `metadata mod_name must not contain inline comment sequences ' #' or ' ;': mod.ini parsing would silently truncate the value at the comment: 'Bad # Name'` |
| weapon `kire_type: 200`、`kire_level: 20` | `entries[0]: --kire-type out of range 0..163: 200` |
| `name_locales` 提供 `zh`、不提供 `name` | **成功**：`{"ok": true, …}`，`check.returncode=0`，输出目录生成 |

失败后 `.work/tutorial/ev-probes/out/` 仅含最后那个成功的 `ev-check/`（`main.lua`、`mod.ini`、`README.md`），其余失败均未落盘。

`content new` 宽范围对照（实测）：`content new ev-wide --type weapon --id 31006 --name "Wide Range" --kire-type 200 --kire-level 20 --attack 100 --dest .work/tutorial/ev-probes/wide-out` → `0 error(s), 0 warning(s)`、退出码 0、生成成功（`content.py` 对单条创建使用较宽 `mhgu` 范围）；同样数值在 `content batch` 被拒绝（上表）。生成的 `README.md` 明确写出原生限制（`rarity 1..11`、`kire_level <= 12`、`kire_type < 164` 无精确斩味表时、`defense <= 255`）。

## 2. 教程命令逐条验证（`.work/validate-tutorial.sh`）

为验证 [docs/TUTORIAL.md](../TUTORIAL.md) 中的命令，编写了临时脚本 `.work/validate-tutorial.sh`（**不在仓库内**，验证后删除），在清空的 `.work/tutorial/` 上按教程顺序执行。实际变量：`RELINK=/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink`、`PORTS=/home/elite/Documents/deepseek-harness/default-workspace/.work/monster-ports/src`、`CC=x86_64-w64-mingw32-gcc`、`NDK=/opt/android-ndk`；`TUT=$PWD/.work/tutorial`；`TMPDIR=$PWD/.work/tutorial/tmp`。

教程里以 `RELINK=/path/to/MHGUXX-Relink`、`PORTS=/path/to/MHGUXX-Monster-Ports`、`$TUT/.work/tutorial/...` 形式书写；把变量换成实际路径后即为脚本执行的命令。脚本记录了 67 次 `rmtool` 调用（另有 `find`/`cp`/`sed`/`printf`/`sha256sum`/`git` 辅助与模板/目录/CI 检查）；**所有退出码与教程描述一致**，其中 11 次非零全部是预期的失败/诊断/拒绝用例（下表标明“预期”）：

| 类别 / Case | 退出码 | 说明 |
| --- | --- | --- |
| `doctor`、`info`、`templates`、`new`、`content batch`×3、`content new`×3、`check --json`、`inspect`、`inspect --json`、`audit`×2、`api`、`catalog` | 0 | 全部通过 / `rmod_check 0/0` |
| `locale report`（`--langs en,zh,ja`，`ja.ini` 尚未创建） | 1（预期） | `missing expected language: locales/ja.ini` |
| `locale report`（`--json` 默认；`fill` 预览/写入；写入后 `--langs` 复检） | 0 | 预览 `would-create`/`changed:false`，写入 `created`/`changed:true`，复检 `ok:true` |
| `locale report`/`fill` 空值替换演示（`zh.ini` 空 `choice.brief`） | report=1（预期）；fill=0 | report 报 `empty value`；预览 `would-update`/`replaced:["choice.brief"]`；写入 `updated` |
| `load-plan`（文本/`--json`/`--dot`、`runtime-mods-demo`、`examples`、已安装 `runtime_mods`） | 0 | 顺序与启停见第 4 节 |
| `deps`（`rmtool-out`、`examples`、`dep-user --siblings`） | 0 | 见第 4 节 |
| `deps .work/tutorial/dep-demo/dep-user`、`load-plan .work/tutorial/dep-demo` | 1（预期） | 缺必需依赖 `dep-lib` |
| `check`/`explain --check`（`lua-demo`、`bad-id`） | 1（预期） | 故意构造的 error；`explain` 命中主题 |
| `explain --list`、`explain "<bad id 原文>"`、`explain pack` | 0 | 19 个主题 / 主题详情 |
| `pack keygen`、`pack verify`、`release --report-only`（文本/JSON） | 0 | 见第 6 节 |
| `release --with-index --key --pub`（human；另 `--force --json` 复跑） | 0 | 生成 `.rmod`、`index.json`、`index.json.sig`、`release.json`、`RELEASE.md` |
| `index`（已存在、无 `--force`） | 2（预期） | JSON + stderr：`output already exists … (pass --force to overwrite)` |
| `index --force --pub`（不带 `--sign-key`） | 0 | 警告 `removed stale signature: …/index.json.sig`，`signature:null` |
| `index --force --pub --sign-key` | 0 | `signature:{path,alg:"ed25519",signed:true}` |
| `install --dry-run`（含 `--index-sig`）、`install`（真实）、`check` 安装目标、`load-plan` 已安装 `runtime_mods` | 0 | `ok=true`、`installed=true`、`verified=true`、`check.ok=true` |
| `ci init`（root、subdir、`--force`、SHA ref、`--mod-path`/`--out`） | 0 | 生成/覆盖/预览见第 7 节 |
| `ci init .work/tutorial/ci-nogit --dry-run`（无 `--mod-path`） | 2（预期） | `not inside a git repository …` |
| `ports doctor`/`--json`、`ports check --json`、`ports build/menu/map-port --dry-run` | 0 | 见第 8 节 |
| `ports map-port --dry-run`（缺失 source/template） | 2（预期） | 两条 `source-not-found`/`template-not-found` |
| `ports-out` 是否存在 | — | 全部 `--dry-run` 后 `ports-out` **不存在**（未写文件） |

完整日志在验证时位于 `.work/tutorial/logs/*`（已清理）；本文件引用的关键输出均摘自该次运行。

新鲜运行的关键输出（`1.0-preview-18-gea74d0c8`）：

```text
# content batch（三个示例）
20-batch-workshop-kit   rc=0   entries=3   check.returncode=0  "0 error(s), 0 warning(s)"
21-batch-localized      rc=0   entries=5   check.returncode=0  "0 error(s), 0 warning(s)"
22-batch-armor-set      rc=0   entries=7   check.returncode=0  "0 error(s), 0 warning(s)"

# content new
24-content-new-item     rc=0   created demo-item (key=demo-item:item, native id=5305)
25-content-new-armor    rc=0   created demo-armor (key=demo-armor:armor, native id=1430)
26-content-new-weapon   rc=0   created demo-weapon (key=demo-weapon:weapon, native id=31005)

# check / inspect / audit
28-check-localized      rc=0   ok=true  errors=[] warnings=[] hints=[]
29-inspect-localized    rc=0   target: …/workshop-kit-localized ok=True; id=workshop-kit-localized name=Workshop Kit Localized version=1.0.0 kind=lua; lua: main.lua exists=True
31-audit-localized      rc=0   risk: high（6 hit categories，命中均在 lib/content.lua、lib/mhgu.lua）
32-audit-demo-settings  rc=0   risk: medium
```

`check --json` 原始输出（节选）：

```json
{
  "tool": "rmtool 0.1.0", "command": "check", "ok": true, "returncode": 0,
  "targets": [".work/tutorial/rmtool-out/workshop-kit-localized"],
  "results": [{"target": ".work/tutorial/rmtool-out/workshop-kit-localized",
               "errors": [], "warnings": [], "hints": []}],
  "stdout": ".work/tutorial/rmtool-out/workshop-kit-localized: 0 error(s), 0 warning(s)\nrmod_check: 0 error(s), 0 warning(s)\n",
  "stderr": ""
}
```

`inspect --json`（原始）：`{"tool":"rmtool","target":"…/workshop-kit-localized","ok":true,"manifest":{"mod":{…}},"meta":{"id":"workshop-kit-localized","name":"Workshop Kit Localized","version":"1.0.0","kind":"lua"},"checks":{"lua":{"entry":"main.lua","exists":true}},"errors":[],"warnings":[]}`。

`catalog --json` 计数（最终 Relink）：`hooks 21 / events 23 / exports 59 / wasm_imports 181 / lua_api 182 / manifest 20 / content_fields 15`；`api rm.hook --limit 5` 命中 `docs/RUNTIME-MODS-API.md` 5 行（退出码 0）；`catalog hooks` 列出 21 个 hook（含 `game.hit`、`host.frame` 等）。

### 2.1 风格构建 `content new --type style`（验证后段补验）

`content-style` 的 style 构建先落在 `rmtool/content.py`；`docs-tutorial` 编写/首轮验证期间 `content new --type` 仍是 `{item,armor,weapon}`。**首轮 harness 跑完后（03:01 左右）`rmtool/cli.py` 接入 style 参数**，随即补验并写入教程 §2 与 examples/README：

```sh
python3 -B -m rmtool content new demo-style --type style --name "Tutorial Style" \
  --name-locale zh=教学风格 \
  --description "A static guild-family style built by the tutorial." \
  --description-locale zh=教程构建的静态风格。 \
  --base striker --kinds ls,db --art-slots 3 --arts 1,2 --style-id 101 \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
```

```text
.work/tutorial/rmtool-out/demo-style: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
created .work/tutorial/rmtool-out/demo-style (style content mod; key=demo-style:style, base=striker, kinds=14 (ls), 18 (db), style id=101)
```

生成的 `main.lua`：

```lua
-- Generated by `rmtool content new` (M3 content builder).
-- Declarative content via the upstream mhgu helper library; IDs must not collide with vanilla or other mods.
-- Styles have no native integer ID: `style_id` (10..65535) is the global style identity, auto-allocated when omitted.
local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()

mhgu.style("demo-style:style", {
    name = { en = "Tutorial Style", zh = "教学风格" },
    description = { en = "A static guild-family style built by the tutorial.", zh = "教程构建的静态风格。" },
    base = "striker",
    kinds = { 14, 18 },
    art_slots = 3,
    arts = { 1, 2 },
    style_id = 101,
})

mhgu.finalize()
```

- `check --json`：`ok:true`、`errors:[]`、`warnings:[]`、`hints:[]`；`inspect`：`ok=True`、`kind=lua`、`lua: main.lua exists=True`；`audit`：`risk: high`（与其它构建器内容模组相同，命中来自复制的 `lib/`；非阻断）。生成 `mod.ini`、`main.lua`、`lib/{mhgu,content,registry}.lua`、`README.md`；README 的 `Declared content` 列出 content key `demo-style:style`、base `striker`（index 1）、kinds `14 (ls), 18 (db)`、`art_slots=3`、`arts=1,2`、`style_id=101`，Notes 说明“静态 style 只生成元数据；单独声明不激活，需同模组手写非 native 武器 `style = "<key>"` 绑定；`native = true` 原生武器不能绑定 Lua 风格；无 custom 行/moves/controller/gauge/回调；纯 style 模组不产生原生注册批处理/hook”。
- 默认值：`content new demo-style-default --type style --name "Default Style"` → `base=guild, kinds=7 (gs), style id=auto`；`main.lua` 为 `mhgu.style("demo-style-default:style", { name = "Default Style", base = "guild", kinds = { 7 } })`（无 description/arts/style_id）。
- `--base "" --kinds ""`：输出 `base=none, kinds=all, style id=auto`；`main.lua` 仅 `mhgu.style("<key>", { name = "Omit Style" })`（省略 base/kinds）。`--base 5 --kinds 7,21`：`base=valor, kinds=7 (gs), 21 (cb)`，`kinds = { 7, 21 }`。
- `--id` 对 style 被忽略：`content new demo-style-id --type style --id 999 --name "Ignored ID"` → 成功，`key=demo-style-id:style`，无 native ID。
- 错误（退出码 2，`rmtool: error: …`）：`--base foo` → `--base must be one of guild, striker, alchemy, aerial, adept, valor or an integer 0..5 (omit the base override with base=None / --base ""): 'foo'`；`--kinds nope` → `--kinds: unknown weapon kind alias 'nope' (use one of: gs, ls, sns, db, hammer, hh, lance, gl, sa, cb, ig, lbg, hbg, bow, or a numeric hunter kind 7..21)`；`--style-id 5` → `--style-id out of range 10..65535: 5`；`--art-slots 4` → `--art-slots out of range 0..3: 4`；`--arts 70000` → `--arts out of range 0..65535: 70000`。
- `content batch` 仍拒绝 style 条目：`{"mod_id":"style-batch","entries":[{"type":"style","id":1,"name":"X"}]}` → `{"ok": false, "error": "entries[0]: type must be one of: item, armor, weapon"}`、退出码 2。
- `rmtool preset list` 含 `content-style-weapon`（手写 style + weapon + gauge + F1 的完整示例）；`rmtool content new --help` 现为 `--type {item,armor,weapon,style}`，并列出 `--base/--kinds/--art-slots/--arts/--style-id`；`--id` 帮助注明“ignored for style”。
- 未在本任务验证：style 在真实游戏/mhgu.lua 运行时的注册/激活/狩技槽行为（`content-style` 任务有 Lua harness 与测试；本任务只验证 CLI 生成/canonical 校验/`rmod_check`/`inspect`/`audit`/README/错误路径）；`--style-id` 自动分配的实际值（`main.lua` 中省略 `style_id`，由 `mhgu.finalize()` 处理）。


## 3. 本地化验证

### 3.1 `locale report` / 预览 / 写入 / 复查（`demo-settings`）

- 初始 `locale report --json`：`languages:["en","zh"]`、`expected:["en","zh"]`、`key_count:6`、`ok:true`、`errors:[]`、`warnings:[]`（无 `locales/ja.ini` 时默认不把 `ja` 当期望语言）。
- `locale report --langs en,zh,ja`：退出码 1；`missing expected language: locales/ja.ini`、`error: locales/ja.ini: missing (expected language)`。
- `locale fill --to ja --create --replace-empty --json`（预览）：`write:false`、`create:true`、`changed:false`、`targets:["ja"]`；`changes.ja = {"status":"would-create","added":["name","label.greet","help.greet","label.tone","choice.friendly","choice.brief"],"replaced":[],"created":true}`；`ja.ini` 未创建。
- `locale fill … --write --json`：`write:true`、`changed:true`；`changes.ja.status="created"`；`ja.ini` 6 个键 + 首行 `# TODO translate: filled from en.ini by \`rmtool locale fill\``。
- 写入后 `locale report --langs en,zh,ja --json`：`languages:["en","ja","zh"]`、`ok:true`（键已补齐；TODO 是注释，文本仍是英文，需人工翻译）。

### 3.2 `--replace-empty`

复制 `demo-settings` → `.work/tutorial/locale-replace-empty/demo-settings`，用 `python3 -c` 把 `zh.ini` 的 `choice.brief = 简短` 改为 `choice.brief = `：

- `locale report`：退出码 1；`zh.ini: 6 keys; empty 1: choice.brief`；`error: locales/zh.ini: empty value for 1 key(s): choice.brief`。
- `locale fill --to zh --replace-empty --json`：`write:false`、`changes.zh={"status":"would-update","added":[],"replaced":["choice.brief"],"created":false}`、`values:{"choice.brief":"Brief"}`。
- `locale fill --to zh --replace-empty --write --json`：`write:true`、`changed:true`、`changes.zh.status="updated"`；`zh.ini` 中 `choice.brief = Brief`，其余中文译文（`name`、`label.greet`、`help.greet`、`label.tone`、`choice.friendly`）保持不变。

### 3.3 `rmod_check` 与 `locale report` 的分工（实测差异）

| 构造 / Case | `rmod_check`（经 `check`/`explain --check`） | `locale report` |
| --- | --- | --- |
| `zh.ini` 追加重复 `label.greet`（F1 引用键） | `0 error(s), 0 warning(s)`，退出码 0 | `duplicates: label.greet (line 7, previously line 2)`，`error`，退出码 1 |
| `zh.ini` 把 `choice.friendly` 留空（目录名/ID 匹配） | `0 error(s), 0 warning(s)`，退出码 0 | `empty 1: choice.friendly`，`error`，退出码 1 |
| `en.ini` 删除 `label.greet`（F1 `label_key` 引用） | `warning: locale key 'label.greet' is missing in locales/en.ini`，退出码 0；`explain --check` 命中 `[locale]` 主题 | `missing` 报错，退出码 1 |

结论：空值/重复键/多余键/未知语言/缺失语言文件请以 `locale report` 为准；`explain --check` 的 `locale` 主题只映射 `rmod_check` 报出的问题。`rmod_check` 对无 section 的 `locales/*.ini` 的重复键检测实测不触发（见第 11 节第 4 条）。

## 4. `enabled.txt` 与 `load-plan`

### 4.1 `enabled.txt.example` 语义

`examples/enabled.txt.example` 复制到 `.work/tutorial/rmtool-out/enabled.txt` 后：

```text
[ready] demo-settings 1.0.0
[ready] workshop-kit-localized 1.0.0
[ready] workshop-kit-armor-set 1.0.0
[ready] demo-armor 1.0.0
[ready] demo-item 1.0.0
[disabled] workshop-kit 1.0.0
[disabled] demo-basic 1.0.0
[ready] demo-weapon 1.0.0
Load order: demo-settings -> workshop-kit-localized -> workshop-kit-armor-set -> demo-armor -> demo-item -> demo-weapon
```

`--json`：`ok:true`、`order` 同上、`problems:[]`、`edges:[]`；`mods` 中 `workshop-kit`、`demo-basic` 为 `enabled:false,status:"disabled"`，其余 `ready`。`--dot` 输出 `digraph dependencies { rankdir=LR; … }`，节点含 `(ready)`/`(disabled)` 与 `color=darkgreen/gray`。

在临时 `runtime_mods` 副本（`.work/tutorial/runtime-mods-demo/` = `rmtool-out` 全量复制 + `enabled.txt`）上，`load-plan --json` 结果相同：`order` 一致、`disabled:["workshop-kit","demo-basic"]`、`ok:true`。`demo-weapon` 未在 `enabled.txt` 中列出，仍被启用并排在已列出项之后（验证“未列出默认启用、排在其后”）。

安装后（第 6 节）的 `.work/tutorial/runtime_mods/` 复制同一 `enabled.txt` 再跑 `load-plan`：

```text
[ready] workshop-kit-localized 1.0.0
Load order: workshop-kit-localized
```

未安装的名字被忽略，退出码 0。

### 4.2 `deps` / `load-plan` 与上游示例

- `deps .work/tutorial/rmtool-out --json`：`ok:true`、`mods:8`、`edges:[]`、`conflicts:[]`、`order:["demo-armor","demo-basic","demo-item","demo-settings","demo-weapon","workshop-kit","workshop-kit-armor-set","workshop-kit-localized"]`、`issues:[]`。
- `deps "$RELINK/sdk/runtime-mod/examples" --json`：`ok:true`、`mods:19`、`edges:[{"from":"dep-user","to":"dep-lib","range":">=2.0.0, <3.0.0","optional":false,"installed":true,"installed_version":"2.1.0","satisfied":true,"issue":null}]`、`conflicts:[]`、`load_order:[{"mod":"dep-user","after":["dep-lib"],"before":[]}]`、`order` 以 `["dep-lib","dep-user", …]` 开头、`issues:[]`。
- `deps "$RELINK/sdk/runtime-mod/examples/dep-user" --siblings "$RELINK/sdk/runtime-mod/examples"`：`dependencies: 1 (1 OK, 0 MISSING, 0 UNSAT)`、`[OK     ] dep-user -> dep-lib >=2.0.0, <3.0.0 (installed 2.1.0)`、`order: dep-lib -> dep-user`、`result: ok (0 errors, 0 warnings)`、退出码 0。
- `load-plan "$RELINK/sdk/runtime-mod/examples"`：`[ready]` × 19；`dep-user -> dep-lib (required >=2.0.0, <3.0.0): ok`、`dep-user -> dep-lib (after): ok`；`Load order: dep-lib -> dep-user -> f1-page -> …`；退出码 0。
- 缺必需依赖（仅复制 `dep-user` 到 `.work/tutorial/dep-demo/`）：
  - `deps .work/tutorial/dep-demo/dep-user`：`dependencies: 1 (0 OK, 1 MISSING, 0 UNSAT)`、`[MISSING] dep-user -> dep-lib >=2.0.0, <3.0.0 (not installed, missing-dependency)`、`issues: 1 error(s), 1 warning(s)`（error `required dependency 'dep-lib' is not in a sibling mod folder…`；warning `[load_order] after references 'dep-lib', which is not installed; ignored by the runtime`）、`result: FAIL`、退出码 1。
  - `load-plan .work/tutorial/dep-demo`：`[failed] dep-user 1.0.0`、`dep-user -> dep-lib (required >=2.0.0, <3.0.0): missing`、`dep-user -> dep-lib (after): absent`、`Load order: (none)`、`! dep-user: required dep-lib >=2.0.0, <3.0.0: missing`、退出码 1。

### 4.3 可选依赖 / 冲突 / 环语义（最小夹具，`.work/tutorial/ev-probes/semantics/`）

夹具：`lib 2.0.0`；`opt-ok` `[optional_dependencies] lib = >=2.0.0`；`opt-bad` `[optional_dependencies] lib = >=3.0.0`；`conflict-a` `[conflicts] conflict-b = *`；`conflict-b`。

```text
[failed] conflict-a 1.0.0
[ready] conflict-b 1.0.0
[ready] lib 2.0.0
[failed] opt-bad 1.0.0
[ready] opt-ok 1.0.0
conflict-a -> conflict-b (conflict *): conflict
opt-bad -> lib (optional >=3.0.0): version-mismatch
opt-ok -> lib (optional >=2.0.0): ok
Load order: conflict-b -> lib -> opt-ok
  ! conflict-a: conflict conflict-b *: conflict (found 1.0.0)
  ! opt-bad: optional lib >=3.0.0: version-mismatch (found 2.0.0)
rc=1
```

只对 `opt-ok` 跑 `load-plan .work/tutorial/ev-probes/semantics/opt-ok`：`[ready] opt-ok 1.0.0`、`opt-ok -> lib (optional >=2.0.0): absent`、`Load order: opt-ok`、退出码 0（可选依赖缺失放行）。`deps` 对同一夹具：`ok:false`、`edges:[("opt-bad","lib",">=3.0.0","optional","version-mismatch"),("opt-ok","lib",">=2.0.0","optional",null)]`、`conflicts:[{from:"conflict-a",to:"conflict-b",range:"*",installed:true,installed_version:"1.0.0",conflict:true}]`、`order:["conflict-a","conflict-b","lib","opt-bad","opt-ok"]`、`issues:[("warning","version-mismatch"),("error","conflict")]`。教程对“可选依赖缺失放行、存在但不满足版本报错；冲突；order”描述与实测一致。

## 5. 诊断与 `explain`

- `explain --list`：19 个主题（`bad-game`、`bad-api`、`bad-version`、`bad-id`、`bad-kind`、`bad-section`、`bad-manifest`、`bad-entry`、`bad-wasm`、`bad-native`、`bad-lua`、`lua-unknown-api`、`locale`、`deps`、`content`、`runtime-init`、`pack`、`audit-risk`、`not-found`），退出码 0。
- `lua-demo`（`id` 已同步为 `lua-demo`，追加 `rm.definitely_not_an_api()` 与 `rm.event("not_a_real_event", …)`）：
  - `check --json`：`ok:false`、`returncode:1`；`errors:["main.lua: unknown event 'not_a_real_event' (allowed: …)"]`；`warnings:["main.lua: rm.definitely_not_an_api is not a known rm.* API"]`；`hints:[{"id":"bad-lua", …}]`。
  - `explain --check`：逐条显示 message + `-> [bad-lua]` / `-> [bad-lua]` + `-> [lua-unknown-api]`；`topics:` 展开 `bad-lua`、`lua-unknown-api` 的 cause/fix/see；退出码 1。
  - `explain --check --json`：`mode:"check"`、`ok:false`、`returncode:1`；结果项 `errors[].topics`、`warnings[].topics` 含完整 `{id,title,score,cause,fix,see}`（不只是 id/title）。
- `bad-id`（目录 `bad-id`、`id = demo-basic`）：`check --json` 报 `mod.ini: id 'demo-basic' does not match folder name 'bad-id'`，`hints:[{"id":"bad-id",…}]`；`explain --check` 命中 `[bad-id] mod id 与目录名不一致或含非法字符`，退出码 1。
- `explain "<bad id 原文>"`、`explain pack`：直接输出对应主题的 原因/修复/参考，退出码 0。
- 版本短形式/坏版本：`version = 1.0` 的 `demo-basic` → `rmod_check 0 error(s), 0 warning(s)`（解析器接受 1–3 段）；`version = abc` → `check` 报 `mod.ini: invalid version 'abc' (use MAJOR.MINOR.PATCH[-pre])`、`hints:[bad-version]`、`explain --check` 命中 `[bad-version]`，退出码 1。
- locale 缺键 warning（`en.ini` 删除 `label.greet`）：`rmod_check` 退出码 0、warning `locale key 'label.greet' is missing in locales/en.ini`；`explain --check` 命中 `[locale]` 并退出码 0（仅 warning，沿用 check 退出码）。
- 依赖 warning（`dep-user` 缺 `dep-lib`）：`check --json` `ok:true`、`warnings:["required dependency 'dep-lib' is not in a sibling mod folder…"]`、`hints:[{"id":"deps",…}]`；`explain --check` 命中 `[deps]`，退出码 0（warning 不改变退出码）。

## 6. 发布、索引、安装（Ed25519 签名链）

### 6.1 密钥与公钥指纹

```text
$ python3 -B -m rmtool pack keygen --out .work/tutorial/keys --relink "$RELINK"
wrote .work/tutorial/keys/ed25519.key (private) and .work/tutorial/keys/ed25519.pub (public; share this)
$ ls -l .work/tutorial/keys
-rw-------  ed25519.key   # 119 bytes, 0600
-rw-r--r--  ed25519.pub   # 113 bytes
$ sha256sum .work/tutorial/keys/ed25519.pub
b35ed14a71519f8eaf4542dcb924bc332adb14d19dc241f3221f142d12c9d61d  .work/tutorial/keys/ed25519.pub
```

> 指纹/归档 sha 随密钥变化：`pack keygen` 本次生成的是全新密钥对。验证过程中另一次（被丢弃的）密钥对生成的旧 `.rmod` sha256 为 `15ba8f97…`，本次密钥对为 `d6f60699…`（大小同为 41258 bytes）。用同一密钥重跑/同输入生成（把 `git archive HEAD` 版 `content.py` 生成的同一模组与当前 `content.py` 生成结果 `diff -r` 完全一致，二者用当前密钥打包）得到相同 sha256 `d6f60699…`，确认“归档签名随密钥变化、同输入+同密钥+同环境可复现”。

### 6.2 `release --report-only`

`release …/workshop-kit-localized --report-only`：退出码 0；`mode: report-only (no files written)`；`[OK] check 0/0`、`[WARN] audit risk=high (6 hit category(s))`、`[OK] inspect 0/0`、`[N/A] locale not applicable`、`[OK] deps order=workshop-kit-localized; 0 issue(s)`；`archive: none`；6 项 `manual checklist`；`release: OK (report-only)`。`--json`：`ok:true`、`mode:"report"`、`mod.risk:"high"`、`archive:null`、`warnings:["audit: risk=high (non-blocking; review checks.audit.hits before publishing)"]`。未创建 `dist/`。

错误路径：`release … --report-only --with-index` → 退出码 2，stderr `rmtool: error: --with-index requires pack mode: it cannot be combined with --report-only`；`release … --pub …`（无 `--key`）→ 退出码 2，stderr `rmtool: error: --pub requires --key: provide the private key used to sign the archive`。

### 6.3 签名打包 + 索引 + 报告

`release … --out .work/tutorial/dist --key …/ed25519.key --pub …/ed25519.pub --with-index` → 退出码 0：

```text
release: workshop-kit-localized 1.0.0 (lua, api 1, game 1.4.0)
  mode: pack
  [OK]   check:   0 error(s), 0 warning(s)
  [WARN] audit:   risk=high (0 error(s), 0 warning(s), 6 hit category(s))
  [OK]   inspect: 0 error(s), 0 warning(s)
  [N/A]  locale:  not applicable (no locales/ directory)
  [OK]   deps:    order=workshop-kit-localized; 0 issue(s)
warnings:
  - audit: risk=high (non-blocking; review checks.audit.hits before publishing)
archive: /…/.work/tutorial/dist/workshop-kit-localized-1.0.0.rmod
  sha256: d6f6069975e67213685d88064ffb7e186d521cfb92fbf263b3851b7cf9f23099
  size: 41258 bytes
  signature: signed (ed25519), verified with public key
  reports: …/dist/release.json, …/dist/RELEASE.md
index: /…/.work/tutorial/dist/index.json
  mods: 1
  signature: /…/.work/tutorial/dist/index.json.sig (ed25519, signed)
    - workshop-kit-localized 1.0.0 (workshop-kit-localized-1.0.0.rmod, signed: ed25519)
  upstream returncode: 0
manual checklist:
  [ ] Back up your save files before installing or replacing the mod (rmtool never touches saves).
  …（共 6 项）…
release: OK (packed)
```

`dist/` 文件：`workshop-kit-localized-1.0.0.rmod`（41258 bytes）、`index.json`（412 bytes）、`index.json.sig`（97 bytes）、`release.json`（5442 bytes）、`RELEASE.md`（4691 bytes）。`index.json`：

```json
{
  "format": 1, "generator": "rmod_pack 1.3",
  "mods": [{"api": "1", "file": "workshop-kit-localized-1.0.0.rmod", "game": "1.4.0",
            "id": "workshop-kit-localized", "kind": "lua",
            "sha256": "d6f6069975e67213685d88064ffb7e186d521cfb92fbf263b3851b7cf9f23099",
            "signature": "ed25519", "signed": true, "size": 41258, "version": "1.0.0"}]
}
```

`index.json.sig`（本次密钥）：

```text
ed25519:Yd2WiUeZDuXUAU3XXHEGlNHTtQanvPwOwwNqjSRij2p0xKd85A6GHkRrMzchhX8+RwQMkrZ8d60xBn6yfRlRCA==
```

`RELEASE.md` 关键段落：`## Archive`（sha256、size、signed/verified）、`## Index`（path/count/upstream returncode/status/signature `(alg ed25519, signed)`/entries/install 命令含 `--index-sig` 提示）、`## Validation summary`、`## Audit hits`、`## Warnings`、`## Install steps`、`## Manual in-game checklist`。`release.json` 的 `index` 对象除 `path/count/entries/returncode/stdout/stderr` 外新增 `"signature":{"path":"…/index.json.sig","alg":"ed25519","signed":true}`；`archive` 为 `{"path","sha256","size","signed":true,"verified":true}`。`release --with-index --force --json` 复跑：`ok:true`、sha256 仍为 `d6f60699…`、`index.json` sha256 为 `8f99335e61a8e49333906285886eb7467137daaea21553f289b3e6215585f3db`，`index.signature.signed:true`。

**独立验签**（不经过 `rmtool`，用 `cryptography` 直接对 `index.json` 原始字节验签）：

```text
index.json.sig: independent Ed25519 verify OK (raw 64-byte signature over exact index.json bytes)
```

`rmtool pack verify …/workshop-kit-localized-1.0.0.rmod --ed25519-pub …/ed25519.pub`：`signature: ed25519 signature: ok`、`ok: …/workshop-kit-localized-1.0.0.rmod (workshop-kit-localized 1.0.0, lua, 6 files)`，退出码 0。

变体：`release …/demo-settings --out dist-unsigned`（无 `--key`）→ 退出码 0；`ok:true`、`risk:"medium"`、`archive:{signed:false,verified:false,sha256:"daf98c65…",size:2191}`、仅 audit 警告；`release …/demo-settings --key …`（无 `--pub`）→ 退出码 0，`warnings` 含 `signature not independently verified: the archive is signed with --key but no --pub was given`，archive 行显示 `signed (ed25519), signature not independently verified (no --pub)`。

### 6.4 独立 `index`

在 `dist/` 已有 `index.json` 时：

- `index dist --pub … --json`（无 `--force`）：退出码 2；stderr `rmtool: error: output already exists: …/index.json (pass --force to overwrite)`；stdout JSON：`ok:false`、`returncode:2`、`signature:null`、`errors:["output already exists: …"]`。
- `index dist --pub … --force --json`（未给 `--sign-key`）：退出码 0；`ok:true`、`count:1`、`signature:null`、`warnings:["removed stale signature: …/dist/index.json.sig"]`（删除旧签名，避免旧签名配新索引）。
- `index dist --pub … --sign-key …/ed25519.key --force --json`：退出码 0；`ok:true`、`returncode:0`、`count:1`、`skipped:0`、`signature:{"path":"…/dist/index.json.sig","alg":"ed25519","signed":true}`、`errors:[]`、`warnings:[]`。

### 6.5 `install`

- 预检（fresh dest）：`install dist/index.json workshop-kit-localized --pub … --index-sig …/index.json.sig --dest .work/tutorial/runtime_mods --dry-run --json` → 退出码 0；`ok:true`、`mode:"dry-run"`、`already_exists:false`、`installed:false`、`verified:true`、`index_signature:{"path":"…/index.json.sig","alg":"ed25519","verified":true}`、`archive:{file,sha256,signed:true,verified:true}`；`runtime_mods` 不存在（未写文件）。
- 真实安装（去 `--dry-run`）：退出码 0；`ok:true`、`mode:"install"`、`installed:true`、`verified:true`、`index_signature.verified:true`、`check:{ok:true,returncode:0,errors:[],warnings:[]}`；安装目录 `runtime_mods/workshop-kit-localized/{mod.ini,main.lua,README.md,lib/*.lua}`（6 个文件）；随后 `check runtime_mods/workshop-kit-localized` → `0 error(s), 0 warning(s)`、退出码 0。
- 重复安装（无 `--force`）：退出码 1；`ok:false`、`already_exists:true`、`installed:false`、`errors:["target already exists: …/runtime_mods/workshop-kit-localized (pass --force to overwrite)"]`。
- **篡改索引**：复制 `index.json`+`.sig` 到 `.work/tutorial/tamper/`，把首个 `1.0.0` 改成 `9.9.9`（保持原签名），`install …/tamper/index.json … --index-sig …/tamper/index.json.sig --pub … --dry-run --json` → 退出码 1；`ok:false`、`index_signature:null`、`installed:false`、`verified:false`、`archive:null`、`errors:["index signature mismatch: ed25519 signature mismatch for …/ed25519.pub"]`；在解析索引/调用上游/写任何文件之前失败，目标未被触碰。
- `--index-sig` 无 `--pub`：退出码 2；stderr `rmtool: error: --index-sig requires --pub PUBLIC.pem: provide the Ed25519 public key used to verify the index signature`；stdout JSON `{"ok": false, "errors": ["--index-sig requires --pub PUBLIC.pem: …"]}`。
- 不带 `--pub` 的 `--dry-run`（早期验证，同一代码路径；本次最终 fresh run 带 `--pub`）：退出码 0，但 `warnings` 含 `signature not independently verified: archive is signed (ed25519) but neither --pub nor --key was given (pass --pub PUBLIC.pem to verify the signature)`；stdout 显示 `signature: ed25519 signature: present (give --ed25519-pub to verify)`。

## 7. 作者 CI

### 7.1 root 布局（`.work/tutorial/ci-demo`）

演示仓库：`workshop-kit-localized` 文件复制到仓库根 + `git init/add/commit`（仅 `.work/` 临时仓库，未 push）。`ci init .work/tutorial/ci-demo --relink-ref master --dry-run`：退出码 0，输出完整 YAML，未创建 `.github/`；`ci init … --relink-ref master`：退出码 0，写入 `.github/workflows/rm-mod.yml`，输出：

```text
created .work/tutorial/ci-demo/.github/workflows/rm-mod.yml
  mod path: . (relative to the repository root)
  Relink ref: master (public MHGUXX-Relink SDK)
Next steps:
  1. Review the workflow and commit it: git add ".work/tutorial/ci-demo/.github/workflows/rm-mod.yml"
  2. Push to GitHub: Actions runs check + audit + pack + verify on ubuntu-latest and windows-latest, then uploads rm-mod-<os> artifacts.
  3. Download the archives from the workflow run (dist/*.rmod -> rm-mod-ubuntu-latest / rm-mod-windows-latest).
  4. Optional signing: follow the commented Ed25519 step in the workflow (never commit the private key).
```

在临时仓库执行 `git add .github/workflows/rm-mod.yml && git commit` 成功（`92-ci-commit rc=0`）。重复 `ci init`（无 `--force`）：退出码 2，`workflow already exists: … (pass --force to overwrite)`。`--force` + `--relink-ref 1c104d17`：退出码 0，YAML `RELINK_REF: "1c104d17"`；再 `--force` + `--relink-ref master` 恢复 `RELINK_REF: "master"`。

PyYAML 解析 `ci-demo` 与 `ci-demo-sub` 的 workflow（脚本 `safe_load`）：

```text
[root] name='RM mod checks' on=['push', 'pull_request', 'workflow_dispatch'] runner=${{ matrix.os }} os=['ubuntu-latest', 'windows-latest']
[root] env MOD_PATH='.' RELINK_REF='master' PYTHONUTF8='1'
[root] steps=['Check out the mod repository', 'Set up Python 3.12', 'Clone public MHGUXX-Relink SDK', 'Prepare mod for the SDK tools', 'Check mod (rmod_check)', 'Audit mod (rmod_audit)', 'Pack mod (rmod_pack)', 'Verify archive (rmod_pack)', 'Upload archive']
[root] job-env runner.* keys: []
[subdir] env MOD_PATH='mods/workshop-kit-localized' RELINK_REF='master' PYTHONUTF8='1'
[subdir] steps=[同上 9 步]
[subdir] job-env runner.* keys: []
```

root workflow 关键行：`RELINK_URL: "https://github.com/MHRelink/MHGUXX-Relink.git"`、`RELINK_REF: "master"`、`MOD_PATH: "."`、`python-version: "3.12"`、`git archive HEAD | tar -x -C "$STAGED_MOD"`（`git ls-files -z | while … cp` 回退）、prune `.git/.github/.gitignore/.gitattributes/.gitmodules/.rm-ci/dist`、`rmod_check.py`/`rmod_audit.py`/`rmod_pack.py pack`、注释的 `pip install cryptography` + `RM_SIGNING_KEY` 签名步骤、`rmod_pack.py verify`、`actions/upload-artifact@v4`（`name: rm-mod-${{ matrix.os }}`、`path: dist/*.rmod`）。`runner.temp` 只在 step 级 `env`（`RELINK_DIR`），job 级 `env` 不含 `runner.*`。

### 7.2 subdir 布局（`.work/tutorial/ci-demo-sub`）

仓库根 `ci-demo-sub/`，模组在 `mods/workshop-kit-localized/`；`ci init .work/tutorial/ci-demo-sub/mods/workshop-kit-localized --relink-ref master --json` → 退出码 0；`ok:true`、`mod_path:"mods/workshop-kit-localized"`、`relink_ref:"master"`、`path:"…/ci-demo-sub/.github/workflows/rm-mod.yml"`、`written:true`，`workflow` 字段含完整 YAML；YAML `MOD_PATH: "mods/workshop-kit-localized"`，无需暂存步骤。

### 7.3 仓库外 / 强制

- `ci init .work/tutorial/ci-nogit --dry-run`（无 `--mod-path`）：退出码 2，`rmtool: error: not inside a git repository: …; cannot determine the mod path relative to the repository root…`。
- `ci init .work/tutorial/ci-nogit --mod-path . --out rm-mod.yml --dry-run --json`：退出码 0；`mod_path:"."`、`path:"…/ci-nogit/rm-mod.yml"`、`written:false`（不写文件）。相对 `--out` 相对 `MOD_DIR` 解析（若传 cwd 相对路径 `.work/tutorial/ci-nogit/rm-mod.yml` 会落到 `<MOD_DIR>/.work/tutorial/ci-nogit/rm-mod.yml`；教程建议 `--out rm-mod.yml`/绝对路径）。

### 7.4 真实 Actions 边界

本次**没有**重新运行真实 GitHub Actions（也无可用的个人测试仓库）。生成工作流的真实 Actions 验证记录在 [2026-12-30-m4-distribution-ci.md](2026-12-30-m4-distribution-ci.md)：root、subdir、含空格/Unicode 路径、commit SHA ref、`workflow_dispatch`、强制 `git ls-files` 回退，`ubuntu-latest` + `windows-latest` 全通过；上传归档仅含 mod 文件。未测试：submodule、>8MiB/大仓库、PR 触发、Relink tag。本次只验证了 YAML 生成/解析、`--dry-run` 不写、`--force`、`--relink-ref`（含 SHA）、subdir `MOD_PATH`、仓库外 `--mod-path/--out`。

## 8. Ports 工具链（真实 Monster-Ports 检出 + 占位 source/template）

变量：`PORTS=<本地 MHGUXX-Monster-Ports 检出>`、`RELINK=<MHGUXX-Relink>`、`CC=x86_64-w64-mingw32-gcc`、`NDK=/opt/android-ndk`、`TUT=$PWD/.work/tutorial`。

- `ports doctor`：退出码 0；`tools/{registry,build_port,build_menu,map_port}.py`、`ports/`、`ports/*/port.json`（6 模块：anjanath-lab、azure-rathalos、molten-tigrex、pink-rathian、stygian-zinogre、sunbreak-lunagaron）、7 个可选工具、Python/git/cc/make/NDK/Relink 头文件均 `[OK]`；`ports doctor: OK`。`--json`：`ok:true`、`missing:[]`、`warnings:[]`；含 `checks[]`/`root` 等。
- `ports check --json`：退出码 0；`ok:true`、`returncode:0`、`summary:{"modules":6,"active_hunts":6}`、`errors:null`、`warnings:null`。
- `ports build --dry-run pink-rathian --root "$TUT/ports-assets" --sdk "$RELINK/runtime" --cc "$CC" --ndk "$NDK" --out "$TUT/ports-out/pink-rathian"`：退出码 0；`dry-run: ports build (validation only; nothing written)`、`target: pink-rathian`、`issues: none`、`validation: OK`、`would run (cwd <ports root>): /usr/bin/python3 -B …/tools/build_port.py pink-rathian --root … --sdk … --cc x86_64-w64-mingw32-gcc --ndk /opt/android-ndk --out …`；`ports-out` 未创建。
- `ports menu --dry-run --sdk "$RELINK/runtime" --cc "$CC" --ndk "$NDK" --out "$TUT/ports-out/menu"`：退出码 0；`dry-run: ports menu (validation only; nothing written)`、`target: runtime_mods/hunt-collections`、`issues: none`、`validation: OK`、`would run …/build_menu.py …`；`ports-out` 未创建。
- `ports map-port --dry-run --source "$TUT/ports-fixtures/runtime_mods/demo-hunt" --template "$TUT/ports-fixtures/q0011210.arc" --quest 12000257 --species 257 --map 23 --out "$TUT/ports-out/map"`（占位 source：最小 `mod.ini` + `content.json`；占位 `q0011210.arc` 仅 `ARC\0placeholder-for-dry-run`）：退出码 0；`target: quest=12000257 species=257 map=23`、`issues: none`、`validation: OK`、`would run …/map_port.py --source … --template … --quest 12000257 --species 257 --map 23 --out …`；`ports-out` 未创建。
- `ports map-port --dry-run --source runtime_mods/pink-rathian --template /abs/q0011210.arc --quest 12000257 --species 257 --map 23 --out …`（真实缺失路径）：退出码 2；`errors:` 两条 `[ERROR] source-not-found: --source directory not found: runtime_mods/pink-rathian (…/runtime_mods/pink-rathian); map_port.py expects a built runtime_mods/<module> directory (mod.ini, content.json, romfs/)`、`[ERROR] template-not-found: --template archive not found: /abs/q0011210.arc (…); map_port.py reads the donor ARC from disk (relative paths resolve against the Monster-Ports checkout root; pass an absolute path if unsure)`、`validation: FAILED (2 error(s))`。
- 全部 dry-run 后 `$TUT/ports-out` 不存在（脚本断言 `ports-out absent (dry-run wrote nothing)`）。
- **未运行真实构建**（去掉 `--dry-run` 的 `ports build/menu/map-port`）：需要 04_assets、真实游戏/ARC、MinGW/NDK 与写入输出；本次仅验证预检。
- Workbench 的 Ports 页 `Validate` 按钮/`--dry-run` 预检、Release 页 `Index`/`Install from index`/`Author CI` 区块：本次**未重建/未交互点击 Workbench**；源码与更新后的 [workbench/README.md](../../workbench/README.md) 有对应实现说明（`ci=ok`、Ports Validate 干跑自检等）；其验证以 workbench 并行任务/证据为准。本教程的 CLI 等价命令已逐条实测（第 6–8 节）。

## 9. 游戏内验证

**未执行**：验证环境没有 MHGU 1.4.0 游戏数据/游戏/Android 设备。教程第 8 步是人工清单（备份存档 → 关闭游戏 → 安装到 `<game>/runtime_mods` → F1 冲突页 → 短冒烟 → 检查 `log.txt` 与退出码 25 → 回滚/发布）；`release` 报告的 `manual_checklist` 6 项与此一致，`RELEASE.md` 的安装步骤已列出。真实游戏行为、Android、存档兼容性均未验证。

## 10. 清理与复现

- 验证后清理：`.work/tutorial/`、`.work/validate-tutorial.sh`、`.work/head-src/`、`.work/head-out/`、`.work/head-dist/`、`.work/style-check/`（均为本任务临时目录；style 补验时重新创建过 `.work/tutorial/rmtool-out`，清理时一并删除）；未删除其他并行任务的 `.work/` 目录。验证前 `.work/` 不存在于仓库根（`git status` 干净）；清理后 `.work/` 仅剩其他任务的临时目录/产物（验证结束时为 `.work/build-wb3/`、`.work/tmp/`、`.work/workbench-release-dist.png`、`.work/workbench-ports-validate.png` 等并行任务文件）。
- 复现要点：设置 `TMPDIR=$PWD/.work/tutorial/tmp`、`RELINK=/path/to/MHGUXX-Relink`、`PORTS=/path/to/MHGUXX-Monster-Ports`、`CC`/`NDK`（Ports 步骤）；按 [docs/TUTORIAL.md](../TUTORIAL.md) 顺序执行。`docs/TUTORIAL.md` 中的路径统一为 `.work/tutorial/...`（真实项目替换为 `rmtool-out/`、`runtime_mods/`、`dist/`、`keys/`）；教程中的 `python3 -m pip install cryptography` 是给读者的前置步骤（本机已装 51.0.1，未重装）。
- 关键产物哈希（仅本次验证密钥/环境）：`.rmod` sha256 `d6f60699…`（41258 bytes）；`index.json` sha256 `8f99335e…`；`ed25519.pub` sha256 `b35ed14a…`；`index.json.sig` 为 `ed25519:Yd2WiUe…`。不同密钥/不同 `lib/` 或生成器版本会得到不同归档哈希；归档内的 ZIP 时间戳固定为 1980-01-01，报告无时间戳。

## 11. 文档/CLI 不一致与观察清单（供 Lead 核对；本任务未改 README/AUTHORING）

1. **`name` 必填说法**：`docs/AUTHORING.md` 第 15 行写“每条必填 `type`、整数 `id` 和 `name`”；实测 `content batch` 在提供 `name_locales` 时可省略 `name`（`entries[0]` 仅 `name_locales:{"zh":…}` → `ok:true`、`rmod_check 0/0`）；`content new --help` 写 `--name` “(or use --name-locale)”。教程按实测写“`name` 可省略，但需至少一个 `name_locales`”。
2. **`explain` 主题列举漏 `bad-kind`**：`README.md` 第 85 行括号内列了 18 个主题（没有 `bad-kind`），但 `rmtool explain --list` 与 `explain.py` 实际为 19 个（含 `bad-kind`）；`docs/ROADMAP.md` 写 19 个主题。教程列出完整 19 个。
3. **版本号格式**：`explain bad-version` 的 `cause` 与 `rmod_check` 错误文本要求 `MAJOR.MINOR.PATCH`，但 `rmod_check`/`deps` 的 `parse_version` 实测接受 `1.0`/`1` 短形式（`version = 1.0` 的模组 `check` 为 0/0；`version = abc` 才报错）。建议统一文案或明确“建议三段”；教程按实测说明。
4. **`locale report` vs `rmod_check`**：`README.md` 第 86 行写 `locale report` “按上游 `rmod_check` 规则比较”；实测 `locale report` 覆盖更广（空值、重复键、多余键、未知语言、缺失语言文件），而 `rmod_check` 对无 section 的 `locales/*.ini` 的**重复键**检测不触发（重复 `label.greet`/`name` 仍 0/0；`parse_ini_sections` 返回 dict，`loc_problems` 查重永不命中），**空值**也不报错；只对 F1 `label_key`/`help_key`/`choice_keys` 缺失给 warning。`explain` 的 `locale` 主题描述“同一文件键不能重复”与实测 `rmod_check` 行为不一致。教程明确“空值/重复以 `locale report` 为准”。
5. **Python 版本**：任务简介/要求写 3.10+；`pyproject.toml` 为 `requires-python = ">=3.9"`、README 写 3.9+、CI 矩阵 3.10/3.12/3.13。教程写“推荐 3.10+；`pyproject.toml` 最低 3.9，CI 覆盖 3.10/3.12/3.13”。
6. **`release --help` 的 `--force` 文案**：仍写 “overwrite existing archive/release.json/RELEASE.md in --out”，未提 `index.json`/`index.json.sig`；实测 `--with-index` + `--force` 还会覆盖/清理索引与旧签名（`index.json`/`index.json.sig` 已由 dist-sign 实现；`--with-index`/`--key` 说明已更新）。建议 `--force` 帮助补上 index。
7. **`audit` 对构建器内容模组的 `high` 风险**：`workshop-kit*`/`demo-item` 等内容模组因复制的上游 `lib/content.lua`/`lib/mhgu.lua` 命中 guest/patch/insn，`audit` 报 `risk: high`（6 类命中，全在 `lib/`）；`lua-f1` 模板为 `medium`。`release` 按契约仅 warning、不阻断。README/AUTHORING 只在 release 契约里写 medium/high 非阻断；生成器 README 未提示这点。教程/examples README 已提示；是否在生成 README 或 AUTHORING 补一句由维护者决定。
8. **`audit --json` 形状**：上游返回的是**按目标的数组**（`[{dir,id,version,…,risk,hits,files}]`），不是单对象；`check --json`/`explain --json`/`release --json` 为对象。教程只描述 `audit --json` 含 `risk`/`hits`/`files`，未假设对象形状。
9. **`explain --json` 的 topics**：包含完整 `{id,title,score,cause,fix,see}`（教程已按此写）；`explain --check --json` 的 `results[].errors[].topics`/`warnings[].topics` 同理。
10. **`ci init --out` 相对路径**：帮助写“relative paths resolve against the repo root, or MOD_DIR outside git”；实测仓库外传 cwd 相对 `--out .work/tutorial/ci-nogit/rm-mod.yml` 会落到 `<MOD_DIR>/.work/tutorial/ci-nogit/rm-mod.yml`。教程注明非 git 场景用 `--out rm-mod.yml`/绝对路径，避免误用。
11. **Workbench 并行更新**：编写期间 `workbench/src/main.cpp` 与 `workbench/README.md` 被并行任务更新（Release 页 Index/Install from index/Author CI、Ports 表单 `Validate`、自检 `ci=ok`）；教程按更新后的 README/源码描述，但本次未重建/点击 GUI、未重跑 Workbench `--self-test`；最终以 workbench 任务证据/README 为准。
12. **Relink 版本漂移**：验证期间 `MHGUXX-Relink` 从 `1.0-preview-15-g1c104d17-dirty` 更新到 `1.0-preview-18-gea74d0c8`（`sdk/runtime-mod/{lib,rmod_*.py}` 无 diff）；最终所有教程命令/示例在 `1.0-preview-18-gea74d0c8` 上从干净目录复跑通过。`catalog` 计数仍与 README 一致（21/23/59/181/182/20/15）。
13. **`content new --type style` 已接入、README/AUTHORING 尚未同步**：`content-style` 先完成 `rmtool/content.py` 与 `tests/test_content_style.py`；`docs-tutorial` 首轮验证时 `cli.py` 还是 `{item,armor,weapon}`，首轮 harness 后（03:01 左右）`rmtool/cli.py` 接入 `--type style` 与 `--base`/`--kinds`/`--art-slots`/`--arts`/`--style-id`，本任务随即补验（见 §2.1）并更新教程 §2、examples/README 与本节。`content new --help` 现为 `{item,armor,weapon,style}`；`--id` 对 style 被忽略；`content batch` 仍仅 `item/armor/weapon`（style 条目报 `type must be one of: item, armor, weapon`）；Workbench 单条内容表单未暴露 style。**`README.md`/`docs/AUTHORING.md` 的 content 段落目前仍只描述 item/armor/weapon**（本任务未改），建议 Lead 同步：`--type style` 参数/范围、静态 style 边界（需同模组非 native 武器绑定 `style` 才激活；无 custom 行/moves/controller/gauge/回调）、`--id` 对 style 可忽略、batch 不含 style。

> 以上第 1–4、6、7、10 条适合由 Lead 在同步 README/AUTHORING 时决定是否修订；本任务只新增教程/示例/证据，未改其他文档或代码。

## 12. 已知限制（本次验证未覆盖）

- **真实游戏/Android**：未运行；第 8 步全为人工步骤；内容注册/原生限制/ID 冲突/存档兼容/退出码 25 均由游戏内冒烟确认。
- **真实 GitHub Actions**：未重跑；生成 workflow 仅本地生成/PyYAML 解析/参数与目录布局验证；submodule、>8MiB 归档、PR 触发、Relink tag 未真实测试；root 布局打包所有已跟踪文件（除 prune 列表）。
- **Ports 真实构建**：未运行（无 04_assets/真实 ARC/MinGW+NDK 构建链路验证）；`--dry-run` 不解析 ARC/不验证完整资源/工具链；`map-port` 的 source/template 验证用最小占位文件（只验证参数/路径/范围/内容 JSON 规则）。
- **Workbench**：未重建、未交互点击、未重跑 `--self-test`；`workbench/README.md` 与并行任务证据为准；GUI 行为（Release Index/Install/Author CI、Ports Validate、Insert snippet 等）不在本任务验证范围。
- **Windows**：`rmtool` 命令在 Linux 实测；教程的 `sed`/`printf`/`sha256sum`/`cp -r` 辅助片段未在 Windows 逐条复跑（README/CI 覆盖 `rmtool` 跨平台行为与 Workbench 构建/自检）。
- **签名/密钥**：只验证了单密钥 Ed25519 正常/篡改/公钥不匹配（索引篡改、无 `--pub` 警告）；未测试密钥轮换、HMAC 全流程、`--sig-out` 自定义路径、`index` 对坏归档 rc1 行为、`release --with-index` 混入不匹配归档 rc1（这些在既有 `tests/test_distribution.py`/`test_release.py` 与 M4 evidence 中有覆盖/记录；本次未逐一复跑）。
- **`content new` 原生上限**：`content new` 接受 `kire_type 200`/`kire_level 20` 且 `rmod_check 0/0`；这属于“较宽元数据范围”的预期行为但运行时 GU 可能拒绝；本次未在游戏内验证这些超原生上限值。`content batch` 已按原生上限拦截。
- **style**：只验证了 `content new --type style` 的 CLI 生成、字段/错误校验、`check`/`inspect`/`audit` 与 README；style 在真实游戏/`mhgu.lua` 运行时的激活、`style_id` 自动分配、`art_slots`/`arts` 行为未在本任务验证（`content-style` 任务有 Lua harness/测试）；`content batch` 与 Workbench 表单不支持 style。
- **性能/大文件**：未测试大模组/大量内容条目；`content batch` 的 3–7 条小型示例 + `examples` 19 模组 `deps`/`load-plan` 已覆盖。
- **缓存/环境**：`rmtool` 临时 staging 在目标同盘/`TMPDIR`；本次未写系统 `/tmp`（`TMPDIR=$PWD/.work/tutorial/tmp`）；未验证只读目录/磁盘满/并发修改等 I/O 失败路径（既有 `locale`/`release` 测试覆盖部分回滚）。
