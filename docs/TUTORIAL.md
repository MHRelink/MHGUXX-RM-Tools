# 从零到发布：RM 模组创作教程 · From zero to release: an authoring tutorial

本教程按顺序走完一个 Runtime Mod（RM API）的完整生命周期：脚手架 → 内容构建 → 本地化 → 依赖与加载顺序 → 诊断 → 发布/索引/安装 → 作者 CI → 游戏内冒烟 → Ports 预检。每一步都给出可直接复制的命令和本次真实验证过的输出摘要；完整原始输出、环境与已知限制见 [验证记录](evidence/2026-12-30-tutorial-examples.md)。

This tutorial walks through a complete Runtime Mod lifecycle: scaffolding → content → localization → dependencies and load order → diagnostics → release/index/install → author CI → in-game smoke test → Ports preflight. Every step has copy-pasteable commands and trimmed outputs from a real validation run; see the [evidence record](evidence/2026-12-30-tutorial-examples.md) for full outputs, environment and limits.

- 字段、范围和退出码的权威说明：[创作指南](AUTHORING.md)；命令索引：[README](../README.md)；后续计划：[路线图](ROADMAP.md)。
- Authoritative fields/ranges/exit codes: the [authoring guide](AUTHORING.md); command index: the [README](../README.md); roadmap: [ROADMAP](ROADMAP.md).
- 示例输入：[examples/README.md](../examples/README.md)。
- 本教程**不包含 Forge**、不修改游戏文件、不触碰存档；检查/打包/发布/索引/安装只读写你指定的目录。

---

## 0. 准备与约定 · Prerequisites and conventions

### 0.1 你需要什么 / What you need

| 依赖 / Requirement | 必需？ / Needed? | 说明 / Notes |
| --- | --- | --- |
| Python 3.10+（推荐；`pyproject.toml` 最低 3.9，CI 覆盖 3.10/3.12/3.13） | 是 / Yes | 本教程用 `python3 -B -m rmtool ...`；`-B` 只是避免写 `__pycache__`。`pip install -e .` 后可用 `rmtool`。 |
| 可信的 `MHGUXX-Relink` 检出 | 是 / Yes | 需要 `sdk/runtime-mod/rmod_*.py`、`lib/` 与 `docs/RUNTIME-MODS-*.md`。用 `--relink` 或 `MHGUXX_RELINK` 指定。 |
| Python `cryptography` 包 | 仅签名 / Signing only | `python3 -m pip install cryptography`。`pack keygen`、`release --key`、`index --sign-key`、`install --index-sig`、`ci keys`、`ci secrets`（设置时校验密钥对）需要；其余命令不需要。 |
| GitHub CLI `gh`（已 `gh auth login`，有仓库 secrets 读写权限） | 仅自动配置 CI secrets / `ci secrets` only | 仅 `rmtool ci secrets`（非 `--dry-run`）需要；`--status` 需要读 secrets 列表权限，设置/吊销需要写权限；`ci keys`、`ci init` 与 `--dry-run` 不需要。 |
| `MHGUXX-Monster-Ports` 检出 | 可选 / Optional | 仅[第 9 步](#9-ports-工具链快速开始--monster-ports-quickstart)需要；用 `--ports` 或 `MHGUXX_MONSTER_PORTS` 指定。 |
| 游戏 1.4.0、存档、MinGW/NDK、04_assets | 仅真实运行/构建 / Runtime & builds only | 静态检查、打包、发布、索引、安装前检查都不需要游戏数据；真实游戏内验证见第 8 步，Ports 真实构建见第 9 步。 |
| git 与 GitHub 仓库 | 作者 CI / Author CI | 仅第 7 步需要网络与 GitHub Actions。 |

本教程在 Linux 上验证。Windows 上 `rmtool` 命令、参数和路径规则相同（见 [README 的 Windows 快速开始](../README.md#windows-快速开始powershell--cmd)）：把 `python3 -B -m rmtool` 换成 `py -3 -B -m rmtool`，`$RELINK`/`$PORTS` 换成带引号的 `C:\...` 路径，`cp -r` 换成 `Copy-Item -Recurse`；`sed`/`printf`/`sha256sum` 等示例辅助命令请用 PowerShell 等价写法。本教程没有在真实 Windows 桌面逐条复跑这些 shell 片段。

Commands in this tutorial were run on Linux and are identical on Windows (`py -3 -B -m rmtool ...`, quoted `C:\...` paths). Shell helpers like `sed`, `printf` and `sha256sum` are illustrative; the `rmtool` commands themselves are cross-platform. The Windows helpers were not re-run line by line for this tutorial.

### 0.2 工作目录与变量 / Working layout and variables

所有命令都在 **`MHGUXX-RM-Tools` 仓库根目录**运行。教程把全部产物放到 `.work/tutorial/`（`.gitignore` 已忽略 `.work/`、`dist/`、`runtime_mods/`、`keys/`、`rmtool-out/`）；真实项目里把它们换成 `rmtool-out/`、`dist/`、`runtime_mods/`、`keys/` 即可。

Run everything from the `MHGUXX-RM-Tools` repository root. The tutorial writes all artifacts under `.work/tutorial/`; in a real project use `rmtool-out/`, `dist/`, `runtime_mods/`, `keys/` instead.

```sh
RELINK=/path/to/MHGUXX-Relink                 # 换成你的 MHGUXX-Relink 检出 / your checkout
PORTS=/path/to/MHGUXX-Monster-Ports           # 可选；第 9 步用 / optional, step 9 only
export TMPDIR="$PWD/.work/tutorial/tmp"       # 不写 /tmp；rmtool 的暂存也落在目标同盘
mkdir -p "$TMPDIR"

python3 -B -m rmtool doctor --relink "$RELINK"
python3 -B -m rmtool info --relink "$RELINK"
```

`doctor` 会逐项报告 Python、工具链、Relink 检出/SDK/文档和可选的 Monster-Ports；`relink/checkout` 为 `[OK]` 即满足本教程要求。`wamrc`、Monster-Ports 等可选项缺失只是 `[WARN]`，不影响本教程的 Lua/内容/发布流程。本次验证的完整 `doctor`/`info` 输出见 [验证记录](evidence/2026-12-30-tutorial-examples.md#0-环境)。

| 路径 / Path | 用途 / Purpose |
| --- | --- |
| `.work/tutorial/rmtool-out/` | 作者工作区与构建输出（真实项目常用 `rmtool-out/`） |
| `.work/tutorial/runtime_mods/` | 模拟游戏 `<game>/runtime_mods/`，`install` 的目标 |
| `.work/tutorial/runtime-mods-demo/` | 验证 `enabled.txt.example` 的临时 `runtime_mods` 副本 |
| `.work/tutorial/dist/` | `release` 输出：`.rmod`、`index.json`、`index.json.sig`、`release.json`、`RELEASE.md` |
| `.work/tutorial/keys/` | 临时 Ed25519 密钥对（真实项目不要提交 `ed25519.key`） |
| `.work/tutorial/ports-fixtures/` | 第 9 步 `map-port --dry-run` 的最小占位文件 |

> 下文输出为便于阅读做了截断（`…`）；完整输出与每次命令的退出码在 [验证记录](evidence/2026-12-30-tutorial-examples.md)。

---

## 1. 模板与脚手架 · Templates and scaffolding

**目标 / Goal：** 先看当前 SDK 有哪些可用模板，再生成一个带 F1 设置与 `locales/` 的模组，以及一个最小 Lua 模组，作为后续本地化/装包素材。

先看模板库存。`--kind lua` 只列 Lua 模板；`--json` 给出每个模板的 `available`、`missing` 与来源文件，适合脚本或 Workbench 使用：

```sh
python3 -B -m rmtool templates --kind lua --relink "$RELINK"
python3 -B -m rmtool templates --json --relink "$RELINK" | head -40
```

```text
lua              lua     Minimal Lua mod [ready]
lua-hello        lua     Minimal Lua mod [ready]
lua-f1           lua     F1 toggle, settings and translations [ready]
lua-f1-page      lua     Custom F1 settings page [ready]
lua-ui           lua     UI panel [ready]
lua-events       lua     Game event callbacks [ready]
lua-hit-logger   lua     Hit event logging [ready]
lua-content      lua     Content registration [ready]
lua-weapon       lua     Custom weapon [ready]
Create: rmtool new MOD_ID --template NAME --dest DIR
```

生成两个示教模组：

```sh
python3 -B -m rmtool new demo-settings --template lua-f1 \
  --dest .work/tutorial/rmtool-out --name "Demo Settings" --author "Tutorial Author" --relink "$RELINK"
python3 -B -m rmtool new demo-basic --kind lua --dest .work/tutorial/rmtool-out --relink "$RELINK"
```

```text
.work/tutorial/rmtool-out/demo-settings: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
created .work/tutorial/rmtool-out/demo-settings (lua-f1 example template; see README.md)
...
created .work/tutorial/rmtool-out/demo-basic (lua)
```

```sh
find .work/tutorial/rmtool-out/demo-settings -type f | sort
find .work/tutorial/rmtool-out/demo-basic -type f | sort
```

- `demo-settings`（`lua-f1`）：`mod.ini`、`main.lua`、`locales/en.ini`、`locales/zh.ini`（第 3 步本地化素材）。
- `demo-basic`（`--kind lua`，委托上游 `rmod_new.py`）：`mod.ini`、`main.lua`、`README.md`。

说明 / Notes：

- `new ID --template NAME --dest DIR` 复制模板并自动运行 `rmod_check`；`new ID --kind lua|native|wasm` 走上游 `rmod_new.py`。`templates --json` 里的 `available: false` 表示 SDK 缺少该模板的输入文件（`missing` 列出路径）。
- 常用 Lua 模板：`lua-f1`（F1 设置+翻译）、`lua-f1-page`（自定义设置页）、`lua-ui`（面板）、`lua-events`（事件）、`lua-hit-logger`、`lua-content`（注册/内容示例）、`lua-weapon`（武器示例）；**本地模板（2026-12-31 新增，共 17）**：`lua-provider`（`[mod] provides = rm-example-lib` + shared key 示例）、`lua-consumer`（`[dependencies] rm-example-lib = >=1.0.0`）、`lua-controller`（`rm.register_controller_v1(update,hud,monster_hook)` 通用控制器 V1 骨架）；`preset templates` 提供模板画廊与注意事项。Native/WASM 模板还需要相应编译器；本教程只用 Lua。
- **provider/consumer 工作流**：`rmtool new my-lib --template lua-provider --dest out --relink "$RELINK"` + `rmtool new my-addon --template lua-consumer --dest out --relink "$RELINK"`（同一目录，兄弟关系）→ `rmtool deps out --json` / `load-plan out --json` 解析别名 `rm-example-lib → my-lib` 并排序 `my-lib → my-addon`；consumer 单独时 `rmod_check` 为 0 error / 1 预期 warning（缺少 required 依赖），`deps`/`load-plan` 报 missing-dependency。
- **独立 controller**：`rmtool new my-ctrl --template lua-controller --dest out --relink "$RELINK"`（`rmod_check 0/0`；预设 `controller-v1-lua`）；对照 Native v17 `rm_native_register_controller_v1` / WASM `rm_register_controller_v1`。**原生 monster 仍手写/不支持**（需 GU 资源/行为/动作图与 `monsters[]`，无头不可验证）；`effect_presets`/`trait_presets` 自定义 provider 仍手写。详见 [`AUTHORING.md`](AUTHORING.md) 与 [`evidence/2026-12-31-provider-controller-templates.md`](evidence/2026-12-31-provider-controller-templates.md)。
- 模板生成的是**手写代码**起点；下一步的内容构建器会生成声明式 `mhgu.*` 内容模组（不走模板）。

**English:** Inspect templates with `templates [--kind lua] [--json]`. Scaffold with `new ID --template NAME --dest DIR` (or `--kind lua|native|wasm` for upstream `rmod_new.py`). `lua-f1` gives you F1 settings plus `locales/en.ini`/`zh.ini`; the build step below creates declarative content mods instead of using a template.

---

## 2. 内容模组：批量 JSON 与单条构建 · Content: batch JSON and single-entry builder

**目标 / Goal：** 用一个 JSON 清单或一次 `content new` 生成带 `lib/mhgu.lua` 的 Lua 内容模组，并用 `check`/`inspect`/`audit` 做静态检查。

### 2.1 批量构建 `content batch`

[examples/](../examples/README.md) 里有三个可直接运行的清单：

| 示例 / Example | 涉及内容 / Content |
| --- | --- |
| `examples/workshop-kit.json` | item + armor + 单级 weapon（最小混合） |
| `examples/workshop-kit-localized.json` | 多语言 item + 3 部位防具系列 + 4 级武器（`attack`/`kire_type`/`kire_level`/`slots`/`affinity`/`defense` 数组） |
| `examples/workshop-kit-armor-set.json` | 5 部位防具系列 + 2 个配套 item |

```sh
python3 -B -m rmtool content batch examples/workshop-kit.json \
  --out .work/tutorial/rmtool-out --json --relink "$RELINK"

python3 -B -m rmtool content batch examples/workshop-kit-localized.json \
  --out .work/tutorial/rmtool-out --json --relink "$RELINK"

python3 -B -m rmtool content batch examples/workshop-kit-armor-set.json \
  --out .work/tutorial/rmtool-out --json --relink "$RELINK"
```

`--json` 每次输出一行报告（节选）：

```json
{"ok": true, "mod_id": "workshop-kit-localized", "output": "…/.work/tutorial/rmtool-out/workshop-kit-localized",
 "entries": [{"type": "item", "id": 5302, "content_key": "workshop-kit-localized:item/5302"},
             {"type": "armor", "id": 1411, "content_key": "workshop-kit-localized:armor/1411/0", "part": 0},
             {"type": "weapon", "id": 31002, "content_key": "workshop-kit-localized:weapon/31002"}],
 "check": {"returncode": 0, "stdout": "… 0 error(s), 0 warning(s)\nrmod_check: 0 error(s), 0 warning(s)\n", "stderr": ""}}
```

三个批次都是 `ok: true`、`rmod_check 0 error(s), 0 warning(s)`、退出码 0；`workshop-kit-localized` 有 5 条注册（1 item + 3 armor + 1 weapon），`workshop-kit-armor-set` 有 7 条（2 item + 5 armor）。

**清单结构 / Specification**

顶层字段：`mod_id`（必填，目录名/模组 ID，`[A-Za-z0-9._-]{1,48}`）、`entries`（必填、非空数组），可选 `mod_name`、`author`、`mod_description`。条目副字段：`type`、`id`（整数）；`name`、`description`、`name_locales`、`description_locales`、`content_key` 可选。未知字段、重复 JSON 字段、重复 ID/内容键都会被拒绝。

Top level: `mod_id` and nonempty `entries`, optional `mod_name`/`author`/`mod_description`. Entry: `type`, integer `id`; optional `name`, `description`, `name_locales`, `description_locales`, `content_key`. Unknown/duplicate fields and duplicate IDs/keys are rejected.

| `type` | `id` 范围 / range | 专属可选字段 / Type-specific optional fields |
| --- | --- | --- |
| `item` | 2991–65534 | `icon_type` 0–255、`rarity` 0–20、`sell_price` 0–999999、`max_carry` 1–99 |
| `armor` | 1287–65535 | `part` 0–4、`model_id` 0–65535、`price` 0–999999、`defense` 0–255（每级）、`shop` bool |
| `weapon` | 256–65535 | `weapon_kind`、`model_id` 0–65535、`price` 0–999999、`rarity` 1–11、`attack` 0–9999、`kire_type` 0–163、`kire_level` 0–12、`slots` 0–3、`affinity` −100–100、`defense` 0–255 |

- **原生上限（批量模式强制）**：`weapon` 的 `rarity` 1..11、`kire_type` 0..163、`kire_level` 0..12；`armor` 每级 `defense` 0..255、最多 21 级且非递减。武器 `attack`/防具 `defense` 的数组长度决定等级数；`kire_type`/`kire_level`/`slots`/`affinity`/`defense` 可写同长度数组，或写单个整数广播到所有等级。`armor` 的 `defense` 也可以写单个整数（单级）或数组（多级）。
- **防具系列 / Armor series**：同一 `id` 的不同 `part` 属于同一系列，必须共用 `model_id`、`price`、`defense`（整组）、`shop`；否则报错。默认内容键为 `<mod_id小写>:<type>/<id>`，防具再加 `/<part>`；同类型 ID 与内容键不得重复（不同 `type` 的注册表相互独立）。
- **多语言 / Localization**：`name_locales` / `description_locales` 是 `{语言: 文本}` 对象，语言仅限 `en es zh ko ja fr de ru`，值必须非空。`name` 可省略，但此时至少要有一个 `name_locales` 条目；当 plain 文本与 `*_locales` 同时提供且 locales 缺 `en` 时，plain 文本会自动并入 `en`。列表里的 `workshop-kit-localized.json` 同时给出 `name` 与含 `en` 的 `name_locales`（显式写法）。
- **默认内容键与校验**：内容键必须匹配小写命名空间格式（`[a-z0-9_][a-z0-9_.-]*:[a-z0-9_][a-z0-9_./-]*`，最长 96 字节）；`mod_id` 以 `.`/`-` 开头时默认键非法，需要显式 `content_key`。
- **失败与发布策略**：输入/环境错误退出 2，`--json` 时输出 `{"ok": false, "error": "..."}`；SDK 检查失败保留 SDK 退出码且**不写出**目标目录；目标已存在（`DIR/<mod_id>`）直接拒绝；成功时先在目标同盘暂存，`rmod_check` 通过后才移入 `DIR/<mod_id>`；`--out` 目录按需创建。

批量校验的典型错误（均实测，退出码 2、不产生输出目录）：

| 输入 / Input | 输出 `error`（节选） |
| --- | --- |
| weapon `rarity: 12` | `entries[0]: --rarity out of range 1..11: 12` |
| weapon `kire_type: 164` | `entries[0]: --kire-type out of range 0..163: 164` |
| weapon `kire_level: 13` | `entries[0]: --kire-level out of range 0..12: 13` |
| armor `defense: [256]` | `entries[0]: --defense out of range 0..255: 256` |
| armor 系列 `price` 不同 | `entries[1]: armor series 1500 must share model_id, price, defense and shop with entries[0]` |
| armor `defense: [20, 10]` | `entries[0]: armor defense must be non-decreasing` |
| 两个 item 同 `id` | `entries[1]: duplicate item ID 5400 with entries[0]` |
| 未知字段 `foo` | `entries[0]: unknown field(s): foo` |
| `attack` 2 级、`slots` 3 个值 | `entries[0]: --slots length mismatch: got 3 value(s), expected 2 weapon level(s) from --attack (…pass one scalar to broadcast or 2 per-level value(s))` |
| 重复 JSON 字段 `mod_id` | `duplicate JSON field 'mod_id'` |
| `mod_name: "Bad # Name"` | `metadata mod_name must not contain inline comment sequences ' #' or ' ;': …` |

> 小提示：只写 `name_locales` 而不写 `name` 是合法的（实测通过），尽管 [AUTHORING](AUTHORING.md) 的文字把 `name` 写成必填；以 CLI 行为为准（见[已知差异](#12-已知限制与文档差异--known-limits-and-doc-differences)）。

### 2.2 单条构建 `content new`

不想写 JSON 时，用 `content new` 一次生成一个内容模组。下面三条命令覆盖 item、多级 armor 和多级 weapon（含本地化），随后是 `--type style`：

```sh
python3 -B -m rmtool content new demo-item --type item --id 5305 \
  --name "Tutorial Seal" --name-locale zh=教程徽记 --name-locale ja=チュートリアルの証 \
  --description "A seal made for the tutorial." --description-locale zh=教程用徽记。 \
  --icon-type 20 --rarity 2 --sell-price 50 --max-carry 10 \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"

python3 -B -m rmtool content new demo-armor --type armor --id 1430 --part 0 \
  --name "Tutorial Helm" --name-locale zh=教学头盔 \
  --model-id 5 --price 500 --defense 18,26,34 \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"

python3 -B -m rmtool content new demo-weapon --type weapon --id 31005 --name "Tutorial Edge" \
  --name-locale zh=教学太刀 --weapon-kind ls --model-id 3 --price 900 --rarity 3 \
  --attack 82,92 --kire-type 133,134 --kire-level 4,6 --slots 1,2 --affinity 0,10 --defense 0,2 \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
```

```text
.work/tutorial/rmtool-out/demo-item: 0 error(s), 0 warning(s)
rmod_check: 0 error(s), 0 warning(s)
created .work/tutorial/rmtool-out/demo-item (item content mod; key=demo-item:item, native id=5305)
...
created .work/tutorial/rmtool-out/demo-armor (armor content mod; key=demo-armor:armor, native id=1430)
...
created .work/tutorial/rmtool-out/demo-weapon (weapon content mod; key=demo-weapon:weapon, native id=31005)
```

- 参数：`--name-locale LANG=TEXT` / `--description-locale LANG=TEXT` 可重复；多级参数 `--attack 82,92`、`--kire-type`、`--kire-level`、`--slots`、`--affinity`、`--defense` 都是逗号列表（单值即单级）；`--weapon-kind` 支持 `gs ls sns db hammer hh lance gl sa cb ig lbg hbg bow`；`--content-key` 可覆盖默认键（`content new` 默认是 `<mod-id>:<type>`，不含原生 ID）；`--mod-name`/`--author`/`--mod-description` 写入 `mod.ini`；`--shop`/`--no-shop` 控制防具商店标记。
- **范围差异（重要）**：对 item/armor/weapon，`content new` 保留较宽的 `mhgu` 元数据范围（例如 `kire_level` 0..20、`kire_type` 0..255、武器 `rarity` 0..20），不会按 GU 原生注册上限拒绝。实测 `content new demo-wide --type weapon --id 31006 --name "Wide Range" --kire-type 200 --kire-level 20 --attack 100` 可生成且 `rmod_check 0/0`，但同样的值在 `content batch` 会被拒绝；原生 GU 注册还会检查 `kire_level <= 12`、`kire_type < 164`（无精确斩味表时）、`rarity` 1..11、`defense <= 255`。**想提前按原生上限拦截，用 `content batch`；用 `content new` 时请自行把值控制在原生上限内。**


**风格 / `--type style`（静态 `mhgu.style`）**：`content new` 也支持 `--type style`。风格没有原生整数行 ID（`--id` 对 style 被忽略），默认内容键为 `<mod-id>:style`。实测：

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

生成的 `main.lua`（`check`/`inspect` 通过；`audit` 因捆绑的 `lib/` 报 high，与其它内容模组相同）：

```lua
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

- 参数：`--base` 接受 `guild|striker|alchemy|aerial|adept|valor` 或 `0..5`（默认 `guild`；`--base ""` 省略 base 覆盖）；`--kinds` 接受 14 个武器别名或 `7..21`（默认 `gs`；`--kinds ""` 省略 `kinds`、允许全部武器种类）；`--art-slots` 0..3；`--arts` 逗号分隔的狩技 ID（0..65535）；`--style-id` 10..65535（省略时由 `mhgu.finalize()` 从 10 起自动分配）。
- **静态 style 的边界**：只生成 `mhgu.style` 的 `name`/`description`/`base`/`kinds`/`art_slots`/`arts`/`style_id`，不生成 `custom=true` 原生风格行、动作/狩技槽/控制器/gauge HUD/回调；**单独的 style 声明不会激活任何东西**——需要同一模组里手写的**非 native** 武器用 `style = "<key>"` 绑定（`native = true` 的原生武器不能绑定 Lua 风格；`mhgu.finalize()` 会按 `kinds` 校验武器种类）。装备该武器时才会应用 base 风格并挂 `art_slots`/`arts` 相关 hook；纯 style 模组不产生原生注册批处理/hook。生成 README 的 Notes 有完整边界说明，也可参考 `rmtool preset show content-style-weapon`（手写风格+武器+gauge 的完整示例）。
- **批量 style（2026-12-30 起支持）**：`content batch` 现在接受 `type: "style"` 条目（可混合或纯 style），示例 `examples/workshop-kit-style.json`：`{"type":"style","id":"valor-ls",...}` → 键 `workshop-kit-style:style/valor-ls`；省略键的条目默认 `<mod>:style/<n>`（第 n 个 style 条目，1 起，示例第二个为 `workshop-kit-style:style/2`）；也可用 `content_key`/`key` 显式完整键。批量风格字段与 `content new --type style` 相同（`base` 默认 `guild`、`kinds` 默认 `gs`；显式 `null`/`""`/`[]` 省略）；数值 `id` 被拒绝（style 无原生整数 ID）；item/armor/weapon 字段不可混用。**静态 style 的限制不变**（单独声明不激活，需同模组非 native 武器绑定 `style = "<key>"`）。Workbench 的单条内容表单仍只覆盖 item/armor/weapon（style 用 JSON 批量或 CLI）。
- 错误（均退出码 2，`rmtool: error: …`）：`--base foo` → `--base must be one of guild, striker, alchemy, aerial, adept, valor or an integer 0..5 …`；`--kinds nope` → `--kinds: unknown weapon kind alias 'nope' …`；`--style-id 5` → `--style-id out of range 10..65535: 5`；`--art-slots 4` → `--art-slots out of range 0..3: 4`；`--arts 70000` → `--arts out of range 0..65535: 70000`。

**自定义原生风格 / `--type style --custom`**：带 `--custom` 时生成 `custom=true` 原生 `mhgu.style`（`mhgu.finalize()` 提交 `styles` 原生批次；`controller=registered` 时同时提交匹配的 `controllers` 行）。`--style-id`（10..65535，**显式必填**；`mhgu.lua` 不会为原生风格自动分配）、`--art-slots`（0..3，**必填**）、`--controller`（`stock|swap_x_a|registered`，**必填**）缺一即 exit 2；`--base` 与 `custom=true` 互斥。`--kinds` 必须恰好一个武器种类（`gs` 等或 7–11/13–21；kind 12 被拒绝）；`--arts` 在 custom 下是原版兼容狩技过滤表（1..190 去重），不是静态 style 的 0..65535。动作/狩技通过 `--moves-file`/`--hunter-arts-file`（JSON 数组，字段与 §5.3.8 `moves[]`/`hunter_arts[]` 相同）或批量 `moves`/`hunter_arts` 提供；`--motion-banks 'player\mot\extra'`、`--sync 1..3`（必须有 `moves`）。实测最小命令：

```sh
python3 -B -m rmtool content new demo-custom --type style --custom --name "Tutorial Custom" \
  --controller stock --style-id 60001 --art-slots 0 --kinds gs \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
```

```text
created .work/tutorial/rmtool-out/demo-custom (custom style content mod; key=demo-custom:style, controller=stock, kinds=7 (gs), style id=60001, art_slots=0, moves=0, hunter arts=0)
```

生成片段：

```lua
mhgu.style("demo-custom:style", {
    name = "Tutorial Custom",
    custom = true,
    controller = "stock",
    style_id = 60001,
    kinds = { 7 },
    art_slots = 0,
})
```

- 校验规则按 `mhgu.lua` `validate_style`/`native_batch` 与 GU 后端 `Binding::valid`/`custom::validate`/sweep/projectile 校验器镜像实现：`moves`（≤256）的 `id/motion/button/replace/start/end/blend/rate/stamina/steer/upright/art_cancel/hits/branches/next/air`、命中窗口/排序/不重叠、`sweep`/`projectile` 的 `hts` 路径与坐标/半径/关节/rails/spine/near、`branch` 窗口与同键重叠、`next` 链终止与可达性（不允许不可达招式）、`hunter_arts`（≤64；id 191–65535；1–63 字节名；`cost`；可选 `sp`；独占非空中入口且需 `art_slots>=1`）、`motion_banks`（≤8、去重、必须被 bank 8+i 使用）、`sync`（1–3 且需 `moves`）。完整字段与范围见 [AUTHORING 自定义原生风格](AUTHORING.md#自定义原生风格customtrue--custom-native-styles)。
- **重要边界**：`custom=true` 不生成 `gauge`/`commands`/Lua 回调（仍手写）；`name`/`description` 的 locale 表只用于 Lua 侧解析，原生 `styles` 行与 `content_meta` 保存 `mhgu.lua` `text()` 解析后的单一字符串（默认 `zh`，回退 `zh,en,ja,zhT,ko`）；`moves`/`motion_banks`/`sweep`/`projectile` 的 LMT/HTS/HDP 资源由作者自备（缺资源时游戏回退/拒绝该招）；`custom` 风格 ID 与 `custom_arts` 会写入存档扩展档，先备份存档。真实 `rmod_check` 0/0 + 真实 `mhgu.lua` mock host 验证原生批次 JSON（`tests/test_content_custom.py`）；**真实游戏内逐屏/逐招未验收**。
- 错误示例：`--custom` 缺 `--style-id` → `--style-id is required for custom=true style (10..65535) …`；缺 `--art-slots`/`--controller` 同理；`--base guild --custom` → `custom=true style cannot use --base …`；`--kinds gs,ls --custom` → `custom=true style requires exactly one hunter kind …`；`--controller registered` 缺 `--controller-input` → `--controller-input is required when --controller registered …`；`--arts 191 --custom` → 提示 custom 的 `arts` 只接受 1..190；`moves` 错误如重复按钮/不可达招式/命中窗口越界/超范围等均 exit 2，且不写出目标目录。

**任务 / 地图 / 怪物 / 配方（元数据或原生行）**：`content new --type quest|map|monster|recipe` 与 `content batch` 的对应 `type` 默认生成**仅元数据**声明（`mhgu.quest/map/monster/recipe` 元数据；`content_id` 0x100–0xffff 可显式，省略自动 0x7000–0xffff；`--meta KEY=VALUE` 传 `category`/`slot`/`size`/`kind`/`base_id`/`rarity`/`price`/`slots`/`level`/`defense`/`attack`/`duration`/`count`/`grade`/`rank`/`stack`；`recipe` 元数据必填 `kind=shop|forge|upgrade|derive`，可选 `target`/`item`/`price`/`materials`）。**元数据不会注册可玩内容**：没有原生行就没有任务、地图、怪物或交易行为；仅 `content_meta` 可读。`name` 可省略（`content_meta.name` 回落为内容键）；locale 表同样只保留解析后的单字符串。

```sh
# 仅元数据（不注册原生行）
python3 -B -m rmtool content new demo-quest --type quest --name "Ridge Trial" \
  --content-id 0x7001 --meta category=hub --meta slot=main --meta rank=3 \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
# 原生 map / 原生 quest（--native）
python3 -B -m rmtool content new demo-map --type map --native --id 71 --areas 2 --name "Ridge" \
  --content-id 0x7002 --dest .work/tutorial/rmtool-out --relink "$RELINK"
python3 -B -m rmtool content new demo-nquest --type quest --native --name "Ridge hunt" \
  --quest-id 11000021 --category hub --star 3 --group 0,0,0 \
  --required-species 0x0b39 --required-map 71 --unlock always \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
```

```text
created .work/tutorial/rmtool-out/demo-quest (quest metadata-only content mod; key=demo-quest:quest)
created .work/tutorial/rmtool-out/demo-map (map native-row content mod; key=demo-map:map, native id=71)
created .work/tutorial/rmtool-out/demo-nquest (quest native-row content mod; key=demo-nquest:quest, native id=11000021)
```

原生 `map` 字段：`--id` 28–99、`--areas` 1–13、可选 `--map-names`（9 个语言的 JSON 数组，全部非空；Lua 表无法表达 JSON `null`，省略即全部用 `name`）；`name` 必填。原生 `quest` 字段：`--quest-id` ≥10000000、`--category`、`--star`（按类别：village 1–10、hub 1–7 或 11–14、arena 0、training 1–3、special_permit 1–18）、`--group` 三个 0–255 字节、`--unlock always|locked|mirror:ID`、`--required-species` 单个 0–65535 或逗号列表（去重、非零）、`--required-map` 28–99、`--player-start-area` 0–12、`--prowler`。`intro`/`icons` 未生成，需手写 `mhgu.quest`。**原生 `monster` 行不支持**（`--native`/`native` 明确报错：需要物种资源/模板/动作图与资源文件，无法在无头环境验证；仅生成元数据）；**原生 `recipe` 行只在 `content batch` 中支持**：`native: {"kind":"forge","target":"<同批武器键>","materials":[{"item":"<同批 item 键或 1–65534 数字>","qty":1..255}]}`；`shop` 无 `materials`；`upgrade` 需 `level`（1..目标等级数-1）；`derive` 需 `level`（1..目标等级数）与 `to`（同批另一原生武器键）；`content new --type recipe --native` 会提示改用 batch。批量原生配方需要同批 `weapon`（构建器的 weapon 行就是 `native=true`）与可选 `item`；示例见 `tests/test_content_metadata.py` 的 `_recipe_kit_entries()`。同模板的 `shop`/`forge`/同等级 `upgrade` 重复、目标缺失或类型不符会在生成前报错。

**护石（`--type amulet`）与 RM 内容预设（`--type effect_preset|trait_preset`，以及 `armor`/`weapon` 的 `--effects`/`--traits`）**：`amulet` 用 `--amulet-file FILE`（JSON 对象即原生 `amulets` bundle：`tiers`/`skill_pools`/`slot_pools`，至少一个非空）生成 `mhgu.native_rows({ amulets = {...} })`；批量可写多个 `amulet` 条目，构建器合并成一个 `amulets` 对象。预设的**内容键就是预设名**（`content new` 默认 `<mod>:<type>`，批量默认 `<mod>:<type>/<n>`，或显式 `--content-key`/`content_key`/`key`；`mhgu:` 命名空间保留给内置模板）；`--template` 与 `--preset` 二选一（`mhgu:*` 必须是该 store 的内置模板，其他模板名由外部模组提供），可选 `--params '{"...":...}'`（非空 JSON 对象；禁止 null/空对象；数值 |v| ≤4294967295；嵌套深度 <16）。护甲用 `--effects`/`--traits`（逗号分隔名字）或批量 `effects`/`traits` 数组（字符串或 `{template|preset, params?}` 对象）把绑定写入原生 `armor` 行；`effects` 字符串是 preset 引用（不能直接写 `mhgu:*` 模板），`traits` 字符串是 Auto 简写（先 trait 预设、再模板名，所以 `--traits mhgu:bladescale` 可直接绑定内置特性模板）。**原生武器也支持 `--effects`/`--traits`**：因上游 `mhgu.weapon` 不接受 `effects`/`traits`，带绑定的武器改为经 `mhgu.native_rows({ weapons = { ... } })` 生成原始原生武器行（字段与 `mhgu.weapon` 行一致，`kire_type`→`sharpness_type`、`kire_level`→`sharpness_level`、`name`/`details` 按 `text()` 解析），并内联复刻 `weapon_piece` claim/`content_meta`；带绑定的武器不能作为原生 `recipe` 的 `target`/`to`（构建器报错，配方目标请留在非绑定武器上）。**`item` 不支持 `effects`/`traits`**：后端 `JsonItemEntry` 无该字段且物品不是装备绑定目标，构建器直接报错并说明原因（绑定请放到 `armor` 或原生 `weapon` 行）。完整字段/范围/限制见 [AUTHORING 护石与 RM 内容预设](AUTHORING.md#护石与-rm-内容预设--amulets-and-content-presets) 与[证据](evidence/2026-12-30-content-amulet-presets.md)、[武器绑定证据](evidence/2026-12-30-content-item-weapon-bindings.md)。

```sh
# 护石 bundle（--amulet-file 内容即 native 对象）
cat > amulet.json <<'JSON'
{"tiers":[{"id":15,"name":"Test","details":"Tier","price":7777,"rarity":10}],
 "skill_pools":[{"pool":7,"skill_type":42,"min_value":3,"max_value":10}],
 "slot_pools":[{"pool":3,"probs":[10,30,40,20]}]}
JSON
python3 -B -m rmtool content new demo-amulet --type amulet --amulet-file amulet.json \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
# 单个预设与护甲绑定
python3 -B -m rmtool content new demo-preset --type trait_preset --content-key demo:boost \
  --template mhgu:bladescale --params '{"restore": 8}' \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
python3 -B -m rmtool content new demo-armor --type armor --id 1401 --name "Bound Helm" \
  --effects demo:spark --traits mhgu:bladescale \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
# 原生武器绑定（带 effects/traits → 原始 weapons 行 + 内联 weapon_piece claim/content_meta）
python3 -B -m rmtool content new demo-bw --type weapon --id 31001 --name "Bound Edge" \
  --attack 82,92 --kire-type 1 --effects demo:spark --traits mhgu:bladescale \
  --dest .work/tutorial/rmtool-out --relink "$RELINK"
```

```text
created .work/tutorial/rmtool-out/demo-amulet (amulet native bundle content mod; key=demo-amulet:amulet, tiers=1, skill pools=1, slot pools=1)
created .work/tutorial/rmtool-out/demo-preset (trait_preset preset content mod; name=demo:boost, template=mhgu:bladescale)
created .work/tutorial/rmtool-out/demo-armor (armor content mod; key=demo-armor:armor, native id=1401)
created .work/tutorial/rmtool-out/demo-bw (weapon content mod with bindings; key=demo-bw:weapon, native id=31001, 1 effect binding(s), 1 trait binding(s), raw native row via mhgu.native_rows)
```

批量（推荐同批定义预设 + 护甲绑定；`preset-kit.json` 的条目与 `tests/test_content_presets.py` 的 `_preset_kit_entries()` 相同，外层加 `"mod_id": "preset-kit"`）：

```json
{"mod_id": "preset-kit", "entries": [
  {"type": "effect_preset", "content_key": "preset-kit:spark", "template": "mhgu:particle", "params": {"count": 4}},
  {"type": "trait_preset", "content_key": "preset-kit:base", "template": "mhgu:bladescale"},
  {"type": "trait_preset", "content_key": "preset-kit:boost", "preset": "preset-kit:base", "params": {"restore": 8}},
  {"type": "armor", "id": 1401, "name": "Bound Helm", "part": 0, "defense": 12,
   "effects": ["preset-kit:spark"], "traits": ["preset-kit:boost", "mhgu:evade_reload"]}
]}
```

```sh
python3 -B -m rmtool content batch preset-kit.json --out .work/tutorial/rmtool-out --json --relink "$RELINK"
```

`--json` 的 `entries` 会给出 `{"type":"effect_preset","id":null,"content_key":"preset-kit:spark","mode":"native"}` 等；生成模组的 `main.lua` 里护甲行、普通武器 `mhgu.weapon` 行与 `mhgu.native_rows({ weapons = ..., effect_presets = ..., trait_presets = ... })` 合并为一次 `native_rows` 调用（原始武器行的 claim/`content_meta` 内联块紧随其后），`README.md` 的 `Registrations` 列出每个预设及其 `template`/`preset` 引用、护甲/武器绑定数量与 `weapon_piece` 说明。**边界**：预设只保存模板引用；内置 `mhgu:*` 模板始终可用，其他模板需外部提供者；模板参数 schema/范围由后端在绑定实例化时校验（错误只丢绑定并 warning）；绑定仅支持 `armor` 与原生 `weapon` 行（`item` 后端无字段且非装备目标，构建器明确拒绝）；带绑定的武器是原始 `weapons` 行，不能作为原生配方 `target`/`to`，`mhgu.weapon_entry`/`mhgu.get` 不认识它，`mhgu: finalized: N weapon(s)` 不计入它；预设/护石/绑定武器的真实游戏内行为（护石掷骰/UI、效果/特性视觉与战斗效果、跨模组提供者）**未在无头环境验收**，无头验证仅覆盖 `rmod_check` 0/0 与真实 `mhgu.lua` mock host 的原生 JSON/claim/`content_meta`（`tests/test_content_amulet.py`、`tests/test_content_presets.py`、`tests/test_content_bindings.py`）。

**仍手写/未支持的构建器**：独立 `controller`（后端拒绝未绑定控制器；只随 `custom=true` + `registered` 生成）、原生怪物（仅元数据）、模板实现（自定义 `effects`/`traits` 提供者）、`item` 上的 `effects`/`traits` 绑定（后端 `JsonItemEntry` 不支持，构建器报错）、`gauge`/`commands`/Lua 回调。详见 [AUTHORING](AUTHORING.md#护石与-rm-内容预设--amulets-and-content-presets) 与[证据](evidence/2026-12-30-content-amulet-presets.md)、[武器绑定证据](evidence/2026-12-30-content-item-weapon-bindings.md)。

### 2.3 生成了什么 / Generated layout

```sh
find .work/tutorial/rmtool-out/workshop-kit-localized -type f | sort
find .work/tutorial/rmtool-out/demo-weapon -type f | sort
```

`content batch`/`content new` 的产物结构一致：`mod.ini`、`main.lua`（声明式 `mhgu.*`，末尾 `mhgu.finalize()`）、`lib/{mhgu,content,registry}.lua`（从 Relink SDK 复制的运行时辅助库）、`README.md`（声明清单与原生限制说明）。`demo-style`（`--type style`）产出同样的文件，`main.lua` 为上面的 `mhgu.style(...)`，`mod.ini` 的 `name` 默认用 `mod_id`（可传 `--mod-name`）；纯 style 模组不改原生注册表。`workshop-kit-localized/main.lua` 的关键片段：

```lua
local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()

mhgu.item("workshop-kit-localized:item/5302", {
    name = { en = "Workshop Token", zh = "工坊徽记", ja = "工房の証" },
    description = { en = "A token exchanged at the Workshop.", zh = "…", ja = "…" },
    native = { id = 5302, rarity = 3, icon_type = 20, sell_price = 120, max_carry = 20 },
})

mhgu.equipment("workshop-kit-localized:armor/1411/0", {
    name = { en = "Workshop Crown", zh = "工坊头冠", ja = "工房クラウン" },
    description = { en = "Part of the Workshop armor series.", zh = "…", ja = "…" },
    native = {
        id = 1411, part = 0, model_id = 12,
        male_wearable = true, female_wearable = true, blade_wearable = true, gunner_wearable = true,
        price = 900, shop = true,
        levels = {
            { defense = 16 },
            { defense = 24 },
            { defense = 32 },
        },
    },
})

mhgu.weapon("workshop-kit-localized:weapon/31002", {
    name = { en = "Workshop Cleavers", zh = "工坊双刃", ja = "工房クリーヴァー" },
    description = { en = "Four-level Dual Blades with per-level stats.", zh = "…", ja = "…" },
    kind = 18, data_id = 31002, native = true,
    price = 1800, model_id = 7, rarity = 4,
    levels = {
        { attack = 182, kire_type = 133, kire_level = 4, slots = 1, affinity = 0, defense = 0 },
        { attack = 196, kire_type = 134, kire_level = 6, slots = 2, affinity = 5, defense = 0 },
        { attack = 210, kire_type = 134, kire_level = 8, slots = 2, affinity = 10, defense = 2 },
        { attack = 224, kire_type = 135, kire_level = 10, slots = 3, affinity = 15, defense = 4 },
    },
})

mhgu.finalize()
```

改动内容时，改 JSON 后重新用新 `--out`（或不同 `mod_id`）生成，或直接编辑 `main.lua` 后再跑 `check`。已有目标目录会被 `content batch`/`content new` 拒绝（不会覆盖）。

### 2.4 静态校验：`check` / `inspect` / `audit`

```sh
python3 -B -m rmtool check .work/tutorial/rmtool-out/workshop-kit-localized --json --relink "$RELINK"
python3 -B -m rmtool inspect .work/tutorial/rmtool-out/workshop-kit-localized --relink "$RELINK"
python3 -B -m rmtool inspect .work/tutorial/rmtool-out/workshop-kit-localized --json --relink "$RELINK"
python3 -B -m rmtool audit .work/tutorial/rmtool-out/workshop-kit-localized --relink "$RELINK"
```

```text
# check --json（节选）
{
  "tool": "rmtool 0.1.0", "command": "check", "ok": true, "returncode": 0,
  "targets": [".work/tutorial/rmtool-out/workshop-kit-localized"],
  "results": [{"target": ".work/tutorial/rmtool-out/workshop-kit-localized",
               "errors": [], "warnings": [], "hints": []}],
  "stdout": ".work/tutorial/rmtool-out/workshop-kit-localized: 0 error(s), 0 warning(s)\nrmod_check: 0 error(s), 0 warning(s)\n",
  "stderr": ""
}

# inspect
target: …/.work/tutorial/rmtool-out/workshop-kit-localized  ok=True
  id=workshop-kit-localized name=Workshop Kit Localized version=1.0.0 kind=lua
  lua: main.lua exists=True
```

- `check` 委托上游 `rmod_check.py`；`--json` 额外把输出解析为 `results[].errors/warnings/hints`，保留原始退出码。`hints` 是按主题合并的修复建议（见第 5 步）；`check` 的退出码：0 通过（可带 warning）、1 `rmod_check` 报 error（含路径不存在/不是 mod）、2 参数或 Relink 定位错误。注意：只有 warning 时 `ok` 仍可为 `true`、退出码 0。
- `inspect` 只读检查 manifest 与入口/Lua/WASM/Native 产物，不执行模组代码；`--json` 含 `manifest`、`meta`、`checks`、`errors`、`warnings`。
- `audit` 是**审阅提示**，不是阻断器：`rmod_audit.py` 按静态命中给出 `risk`（high/medium/low）与分类命中（`file:line`）。

**注意 audit 的 high/medium 风险**：内容构建器生成的模组包含复制的 `lib/content.lua`、`lib/mhgu.lua`，其中含 guest/patch/insn 与 hooks/UI 命中，因此 `audit` 报 `risk: high`（`workshop-kit-localized` 实测 high，6 个命中类别，全部位于 `lib/`）；`demo-settings`（`lua-f1` 模板）实测 `risk: medium`。`release` 会把 medium/high 记为**非阻断警告**，继续打包；发布前请人工复核命中（`audit --json`（上游按目标返回列表，含 `risk`/`hits`/`files`）或 Workbench 审计页），不要把它当作“内容有问题”的自动判定。`rmod_check` 和 `audit` 都不验证原生注册时才会检查的 ID 冲突/斩味表/等级上限，也不验证真实游戏内行为——第 8 步的冒烟测试仍需要。

想查 API/事件名称或内容字段：

```sh
python3 -B -m rmtool api rm.hook --limit 5 --relink "$RELINK"
python3 -B -m rmtool catalog hooks --relink "$RELINK"
python3 -B -m rmtool catalog --json --relink "$RELINK" | head -20
```

**English:** Build content from a JSON batch (`content batch SPEC --out DIR [--json]`, strict native limits, one mod per spec) or one entry (`content new ...`, wider metadata ranges, item/armor/weapon). Batch enforces weapon rarity 1–11, `kire_type` 0–163, `kire_level` 0–12, armor defense 0–255/non-decreasing/≤21 levels, armor-series sharing and unique IDs/keys; `content new` does not. Generated mods bundle upstream `lib/` copies plus `mod.ini`, `main.lua` and `README.md`. Verify with `check --json`, `inspect`, and `audit`; note that builder content mods audit as `high` risk because of the bundled `lib/content.lua`/`lib/mhgu.lua` (non-blocking; review hits). Batch mode supports `item`/`armor`/`weapon`, static `style` and `custom=true` native style entries (`base`/`kinds`/`art_slots`/`arts`/`style_id`; slug `id` → `<mod>:style/<slug>` or default `<mod>:style/<n>`; a style-only batch is metadata only and needs a non-native weapon binding `style = "<key>"`), `quest`/`map`/`monster`/`recipe` metadata and native `map`/`quest`/`recipe` rows, native `amulet` bundles (`native: {tiers?, skill_pools?, slot_pools?}`; tier id 11–255, skill pool 0–7, slot pool 0–3 with four `probs` summing to ≤100), RM content presets `effect_preset`/`trait_preset` (content key = preset name; `template` xor `preset`; `mhgu:*` builtin template checks; non-empty `params` within `mhgu.lua` `native_json` limits; same-store chain/cycle checks), and armor **and native weapon** `effects`/`traits` bindings (bare strings: `effects` = preset refs, `traits` = Auto shorthand; detailed `{template|preset, params?}` objects accepted in batch JSON). Bound native weapons are emitted as raw `weapons` rows via `mhgu.native_rows` (upstream `mhgu.weapon` rejects `effects`/`traits`) with inline `weapon_piece` claim/`content_meta` replication, so they cannot be `mhgu.recipe` native targets and are not counted in `mhgu: finalized: N weapon(s)`; item bindings are rejected (GU `JsonItemEntry` has no `effects`/`traits` fields and items are not equipment targets). Multiple `amulet`/preset/raw-weapon entries in one batch are merged into one `mhgu.native_rows` call. Standalone `controller`, native `monster` rows, template implementations, `gauge`/`commands`/Lua callbacks remain hand-written. Offline verification only (`rmod_check` 0/0 + real `lib/mhgu.lua` mock host); see `docs/evidence/2026-12-30-content-builders.md`, `docs/evidence/2026-12-30-content-amulet-presets.md` and `docs/evidence/2026-12-30-content-item-weapon-bindings.md`.

---

## 3. 本地化 · Localization

**目标 / Goal：** 检查 `locales/*.ini`，预览补齐缺失键/空值，再显式写入，最后翻译。

`demo-settings` 自带 `en.ini` 与 `zh.ini`（各 6 个键）。先看报告，再预览给 `ja` 新增文件：

```sh
python3 -B -m rmtool locale report .work/tutorial/rmtool-out/demo-settings --json
python3 -B -m rmtool locale report .work/tutorial/rmtool-out/demo-settings --langs en,zh,ja
python3 -B -m rmtool locale fill .work/tutorial/rmtool-out/demo-settings --to ja --create --replace-empty --json
```

- `locale report` 默认把“参考语言（默认 `en`）+ 现有语言文件”作为期望集合；`--langs en,zh,ja` 可声明期望语言，缺少 `ja.ini` 时报告 `missing expected language: locales/ja.ini` 并以退出码 1 结束。`--json` 给出 `languages`、`expected`、`key_count`、`files[lang].{missing,extra,empty,duplicates,parse_errors}`、`ok`、`errors`、`warnings`。
- `locale fill` **默认只预览**（`write: false`、`changed: false`，不改任何文件）。上一条预览命令显示 `changes.ja.status = "would-create"`、`added = [name, label.greet, help.greet, label.tone, choice.friendly, choice.brief]`，并确认 `ja.ini` 尚未创建。

确认后加 `--write` 写入，再用报告复查：

```sh
python3 -B -m rmtool locale fill .work/tutorial/rmtool-out/demo-settings --to ja --create --replace-empty --write --json
python3 -B -m rmtool locale report .work/tutorial/rmtool-out/demo-settings --langs en,zh,ja --json
cat .work/tutorial/rmtool-out/demo-settings/locales/ja.ini
```

新文件内容（`# TODO translate` 是注释，提醒你翻译；键已补齐所以报告通过）：

```ini
# TODO translate: filled from en.ini by `rmtool locale fill`
name = Hello F1
label.greet = Show a greeting when settings are saved
help.greet = The example F1 toggle; Save in F1 fires host.settings_save.
label.tone = Greeting style
choice.friendly = Friendly
choice.brief = Brief
```

**`--replace-empty` 与预览/回滚语义**

- `--create`：允许创建缺失的目标语言文件；没有它时缺失语言标记为 `skipped-missing`。
- `--replace-empty`：只把目标语言中**已有空值**的键替换为参考文本；非空译文原样保留。默认不加此开关时，空值不会被改动。
- 预览与写入之间如果目标文件被其他程序修改，或写入中途失败，`locale fill` 会重新校验预览并在失败时尝试恢复原文；无法安全恢复时错误里会给出备份路径。遇到重复键、解析错误、参考语言空值、链接目标时先修复，工具会拒绝继续。
- `locale fill` 向缺失键追加参考文本（带 TODO 注释）；`--replace-empty` 替换空值时是就地写入参考文本（不额外加 TODO 行）。别把“报告通过”当成翻译完成——键齐全只代表结构检查通过。

用一份副本演示空值替换（把 `zh.ini` 的 `choice.brief` 留空）：

```sh
mkdir -p .work/tutorial/locale-replace-empty
cp -r .work/tutorial/rmtool-out/demo-settings .work/tutorial/locale-replace-empty/
python3 -c "from pathlib import Path; p = Path('.work/tutorial/locale-replace-empty/demo-settings/locales/zh.ini'); p.write_text(p.read_text(encoding='utf-8').replace('choice.brief = 简短', 'choice.brief = '), encoding='utf-8')"

python3 -B -m rmtool locale report .work/tutorial/locale-replace-empty/demo-settings
python3 -B -m rmtool locale fill .work/tutorial/locale-replace-empty/demo-settings --to zh --replace-empty --json
python3 -B -m rmtool locale fill .work/tutorial/locale-replace-empty/demo-settings --to zh --replace-empty --write --json
```

```text
# report：zh.ini: 6 keys; empty 1: choice.brief；error: locales/zh.ini: empty value for 1 key(s): choice.brief（退出码 1）
# 预览：changes.zh = {"status": "would-update", "added": [], "replaced": ["choice.brief"], "created": false}
# 写入：changes.zh.status = "updated"；zh.ini 的 choice.brief 变为 Brief，其余中文译文保持不变
```

**与 `rmod_check`/`explain` 的分工**：`check`/`explain --check` 只对 `rmod_check` 报出的 locale 问题（如 F1 引用的键在某个语言缺失）给出主题映射；`rmod_check` **实测不会**报告无 section 的 `locales/*.ini` 里的空值或重复键（重复 `name`/`label.greet` 仍 `0 error(s), 0 warning(s)`），而 `locale report` 会报告。因此：结构/空值/重复/未知语言/缺失语言文件以 `locale report` 为准；`locale fill` 只补齐，不翻译；真实游戏内显示再按第 8 步冒烟。

**English:** `locale report` compares `locales/*.ini` (missing, extra, empty, duplicate keys, parse errors, unknown/missing languages; exit 1 on issues). `locale fill` is a dry-run unless `--write` is given: `--create` adds missing language files, `--replace-empty` fills blank values only, nonempty translations are preserved. Added keys get a `# TODO translate` comment; translate afterwards. `locale report` is broader than `rmod_check` (which in testing did not flag empty/duplicate keys in headerless locale files), so use the report for structure and `explain --check` for `rmod_check`'s own locale warnings.

---

## 4. 依赖、加载顺序与 `enabled.txt` · Dependencies, load order and enabled.txt

**目标 / Goal：** 在 `mod.ini` 里声明依赖/冲突/顺序，用 `deps` 与 `load-plan` 在启动游戏前预检；理解 `enabled.txt` 的优先级与 `# off:`。

### 4.1 声明语法 / Manifest sections

`mod.ini` 允许的 section 为 `[mod]`、`[dependencies]`、`[optional_dependencies]`、`[conflicts]`、`[recommends]`、`[suggests]`、`[soft_conflicts]`、`[load_order]`（`before`/`after`）；`[mod]` 可写 `provides = alias1, alias2`。上游示例 `$RELINK/sdk/runtime-mod/examples/dep-user/mod.ini` 是一个真实可用的声明：

```ini
[dependencies]
dep-lib = >=2.0.0, <3.0.0

[load_order]
after = dep-lib
```

- 版本范围写法：`>=2.0.0, <3.0.0`、`[1.0.0,2.0.0)`、`[1.2.3]`、`*` 等（见 [AUTHORING](AUTHORING.md) 与 `rmtool explain deps`）。版本号用 `MAJOR.MINOR.PATCH`（解析器也接受 `1.0`/`1` 这类短形式，但建议统一三段）。
- **必需依赖**（`[dependencies]`）：缺失、被 `# off:` 禁用、版本不满足、自身依赖自身、或依赖链上游失败 → 该模组 `failed`，退出码 1。
- **可选依赖**（`[optional_dependencies]`）：缺失时放行（`absent`）；存在但不满足版本时报告 `version-mismatch` 并使该模组失败（实测：`opt-bad -> lib (optional >=3.0.0): version-mismatch`；只放 `opt-ok` 时 `opt-ok -> lib (optional >=2.0.0): absent`，通过）。
- **冲突**（`[conflicts]`）：同级安装且版本范围匹配 → `conflict`；`[load_order]` 的 `before`/`after` 只影响排序，引用缺失的兄弟只给 warning（`deps` 实测）或 `absent` 边（`load-plan`）。
- **advisory 三档**（2026-12-30）：`[recommends]`（缺失/无效/版本不满足 → warning）、`[suggests]`（提示级 warning）、`[soft_conflicts]`（匹配的已加载兄弟 → warning）；**只警告、不失败**，`deps` 进 `advisories`/`soft_conflicts`，`load-plan` 进 `advisories`，`release --report-only` 仍 `ok=true`。
- **`provides` 别名**（2026-12-30）：`[mod] provides = shared-lib, shared-ui`（逗号/空格分隔；`[A-Za-z0-9._-]{1,48}`、≤16、唯一、不能等于自身 id）。精确 mod ID 优先；无精确 id 时才解析为所有提供该别名的兄弟（仅可加载 provider 满足依赖；required/optional 任一匹配即可、conflicts/soft_conflicts 任一匹配触发、after/before 等待全部目标；别名参与环检测）。同一目标跨六段只能出现一次（重复 → `duplicate-dependency`）。
- 依赖目标必须是同一 `runtime_mods` 根目录下的**兄弟目录**（目录名 = 模组 ID）或 `provides` 别名；单个模组最多 32 个依赖/冲突/建议声明，`before`/`after` 各最多 16 个；环报错明确列出参与者与边（如 `dependency cycle: a -> b -> a (a requires b; b requires a)`）：`deps` 把环成员/被阻塞者按发现顺序追加到 `order`，`load-plan` 把未就绪者标 `blocked`（`dependency/load-order cycle among: a, b, tail (...)`）。
- 只看声明，不执行模组，也不检查 Hook、资源、真实内容 ID 或入口文件；最终仍以游戏运行时为准。

### 4.2 `deps`：单个模组或同级目录分析

```sh
# 本教程生成的 8 个模组都没有声明依赖：全部 OK、无边
python3 -B -m rmtool deps .work/tutorial/rmtool-out --json | head -40

# 真实上游示例：dep-user 依赖 dep-lib（>=2.0.0, <3.0.0，且 after dep-lib）
python3 -B -m rmtool deps "$RELINK/sdk/runtime-mod/examples" --json > .work/tutorial/deps-examples.json
python3 -B -m rmtool deps "$RELINK/sdk/runtime-mod/examples/dep-user" \
  --siblings "$RELINK/sdk/runtime-mod/examples"
```

单模组输出（节选）：

```text
target: …/examples/dep-user
siblings: …/examples
mods: 2
  dep-lib 2.1.0 (lua)  …/examples/dep-lib
  dep-user 1.0.0 (lua)  …/examples/dep-user [target]
dependencies: 1 (1 OK, 0 MISSING, 0 UNSAT)
  [OK     ] dep-user -> dep-lib >=2.0.0, <3.0.0 (installed 2.1.0)
conflicts: none
load_order: 1
  dep-user: after dep-lib
order: dep-lib -> dep-user
cycles: none
issues: none
result: ok (0 errors, 0 warnings)
```

`deps MOD_DIR` 默认把 `MOD_DIR` 的父目录当作 `siblings` 一起分析（`--siblings DIR` 可改）；传一个根目录则分析其直接子目录。`--json` 输出 `mods`（含 `provides`）、`aliases`、`edges`（`from`/`to`/`range`/`optional`/`installed`/`satisfied`/`issue`；别名边附 `alias`/`providers`）、`conflicts`、`soft_conflicts`、`advisories`、`load_order`、`order`、`cycles`、`issues`、`errors`、`warnings`、`ok`。退出码 0/1/2 = 无问题/有问题/参数或 IO 错误。advisory 只进 `issues`(warning)/`advisories`/`warnings`，不会让退出码非零；新 issue codes 见 [AUTHORING](AUTHORING.md)。

**缺依赖长什么样**（拿 `dep-user` 单独复制一份，不带 `dep-lib`）：

```sh
mkdir -p .work/tutorial/dep-demo
cp -r "$RELINK/sdk/runtime-mod/examples/dep-user" .work/tutorial/dep-demo/
python3 -B -m rmtool deps .work/tutorial/dep-demo/dep-user
```

```text
dependencies: 1 (0 OK, 1 MISSING, 0 UNSAT)
  [MISSING] dep-user -> dep-lib >=2.0.0, <3.0.0 (not installed, missing-dependency)
issues: 1 error(s), 1 warning(s)
  error   [dep-user] mod.ini: required dependency 'dep-lib' is not in a sibling mod folder (it must be installed; runtime refuses to load without it)
  warning [dep-user] mod.ini: [load_order] after references 'dep-lib', which is not installed; ignored by the runtime
result: FAIL (1 error, 1 warning)        # 退出码 1
```

### 4.3 `load-plan`：启停与预计加载顺序

`load-plan` 只读 `mod.ini` 与 `enabled.txt`，不需要 Relink 检出。它比 `deps` 更进一步：把选中的模组按 `enabled.txt` 启停后按 loader 等待模型排序（`after`/`before` 等全部目标，required/optional 等任一匹配 provider），给出 `order`、`edges`、`problems` 与 `advisories`（advisory 不进 `problems`、不影响退出码）；`--json` 机器可读（含 `aliases`/`advisories`；别名边附 `alias`/`providers`），`--dot` 输出 Graphviz DOT。

```sh
# 先放一份启停配置（见下）
cp examples/enabled.txt.example .work/tutorial/rmtool-out/enabled.txt

python3 -B -m rmtool load-plan .work/tutorial/rmtool-out
python3 -B -m rmtool load-plan .work/tutorial/rmtool-out --json
python3 -B -m rmtool load-plan .work/tutorial/rmtool-out --dot
```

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

`--json` 中 `ok: true`、`order` 即上面的加载顺序、`mods[].enabled/status` 标出 `ready`/`disabled`、`edges` 为空、`problems` 为空。`--dot` 输出 `digraph dependencies { rankdir=LR; … }`，节点按状态着色（ready 深绿、disabled 灰、失败类深红），边标签带关系与状态。上游示例的 `load-plan "$RELINK/sdk/runtime-mod/examples"` 会给出 `dep-lib -> dep-user -> …`，并显示 `dep-user -> dep-lib (required >=2.0.0, <3.0.0): ok` 与 `(after): ok` 两条边。

**`enabled.txt` 语义**（`examples/enabled.txt.example` 可直接复制）：

- 每行一个模组目录名；首次出现的顺序即优先加载顺序；依赖和 `[load_order]` 仍会先满足（拓扑排序按 `enabled.txt` 优先级消费就绪节点）。
- 以 `# off: ` 开头的行**禁用**该模组；它不出现在启用加载顺序中，状态为 `disabled`。
- **未列出的模组默认启用**（Relink 会自动启用新放入的模组），排在所有已列出项之后（按目录名排序）。`enabled.txt.example` 故意不列 `demo-weapon`，所以它被追加到顺序末尾。
- 注释以 `#`/`;` 开头；`# off:` 行与普通行的行尾也可带 `#`/`;` 注释（需前置空白）。名字不存在时被忽略（复制到只装了部分模组的 `runtime_mods` 也安全）。
- 根目录里的隐藏目录（`.` 开头）和名为 `shared` 的目录默认跳过，除非它们被写进 `enabled.txt` 或显式作为参数传入。
- `load-plan` 退出码 0/1/2 = 无问题/有问题/参数或目录错误；文本输出末尾的 `! …` 是问题列表。缺 `dep-lib` 的 `dep-demo` 实测输出 `[failed] dep-user 1.0.0`、`Load order: (none)`、`! dep-user: required dep-lib >=2.0.0, <3.0.0: missing`，退出码 1。

**在临时 `runtime_mods` 上验证 `enabled.txt.example`**：

```sh
mkdir -p .work/tutorial/runtime-mods-demo
cp -r .work/tutorial/rmtool-out/. .work/tutorial/runtime-mods-demo/
cp examples/enabled.txt.example .work/tutorial/runtime-mods-demo/enabled.txt
python3 -B -m rmtool load-plan .work/tutorial/runtime-mods-demo --json
```

`order` 与上面一致（`demo-settings → workshop-kit-localized → workshop-kit-armor-set → demo-armor → demo-item → demo-weapon`），`workshop-kit` 与 `demo-basic` 为 `disabled`。第 6 步真正把模组安装到 `.work/tutorial/runtime_mods/` 后，同样可复制 `examples/enabled.txt.example` 为该目录的 `enabled.txt` 再跑 `load-plan`；只安装了 `workshop-kit-localized` 时输出 `[ready] workshop-kit-localized 1.0.0` / `Load order: workshop-kit-localized`，未安装的名字被忽略。

> `install`、Workbench 的 Run 页安装以及 `release` 都**不会**修改 `enabled.txt`；是否启用/顺序由你（或玩家）决定。`load-plan` 只做预演，不写入任何文件。

**English:** Declare `[dependencies]`, `[optional_dependencies]`, `[conflicts]` and `[load_order]` (`after`/`before`) in `mod.ini` (siblings in the same `runtime_mods` root). `deps MOD_DIR [--siblings DIR]` reports edges/conflicts/order/issues. `load-plan PATH… [--json|--dot]` reads `mod.ini` + `enabled.txt` only and predicts the enabled load order. In `enabled.txt`: first mention sets priority, `# off: id` disables, unlisted mods stay enabled after the listed ones; absent optional dependencies are allowed, present-but-mismatched ones are reported, and cycles mark unresolved nodes `blocked`. Exit codes: 0 clean, 1 problems, 2 invalid input/IO. None of these commands execute mods or modify `enabled.txt`.

### 4.4 分级依赖、`provides` 别名与 advisory（2026-12-30 新增）

`examples/tiers-demo/` 是可直接校验的 5 模组示例：`lib-a`（`provides = shared-lib`）、`lib-b`（`provides = shared-extra`）、`nice`（`provides = nice-lib`）、`rival`，以及 `user`：

```ini
[mod]
id = user
version = 1.0.0
kind = lua
api = 1
game = 1.4.0
lua = main.lua

[dependencies]
shared-lib = >=1.0.0        # 别名 → lib-a（精确 id 优先）

[recommends]
nice-lib = >=1.0.0          # 别名 → nice；满足

[suggests]
hint-lib = *                # 无 provider → advisory 警告

[soft_conflicts]
rival = >=1.0.0             # rival 2.0.0 命中 → advisory 警告，仍加载

[load_order]
after = shared-extra        # 别名 → lib-b
```

```sh
# 工具（不需要 Relink）：deps/load-plan 都不再把合法新 manifest 误判为 unknown section/missing
python3 -B -m rmtool deps examples/tiers-demo
python3 -B -m rmtool load-plan examples/tiers-demo --json

# 上游对照（需要 Relink 检出）：advisory 只 warning；list --check 仅在硬 problem 时退出 1
(cd examples/tiers-demo && python3 "$RELINK/sdk/runtime-mod/rmod_check.py" user)
(cd examples/tiers-demo && python3 "$RELINK/sdk/runtime-mod/rmod_list.py" --check .)
python3 -B -m rmtool check examples/tiers-demo/user --relink "$RELINK"
python3 -B -m rmtool list --check examples/tiers-demo --relink "$RELINK"
python3 -B -m rmtool release examples/tiers-demo/user --report-only --relink "$RELINK" --json

# 错误解释：provides 校验 / 别名依赖 / advisory 提示
python3 -B -m rmtool explain bad-provides
python3 -B -m rmtool explain deps-alias
python3 -B -m rmtool explain deps-advisory
python3 -B -m rmtool preset show manifest-tiers-provides --var mod_id=demo-mod
```

实测结果（`docs/evidence/2026-12-30-rmtools-manifest-tiers.md`）：`rmod_check user` 为 **0 error / 2 warning**（`suggests` 缺失、`soft_conflicts` 命中），`rmod_list --check` **exit 0**，上游 `Load order: lib-a -> lib-b -> nice -> rival -> user`；`rmtool deps`/`load-plan` 同为 `ok=true`、同顺序、`advisories` 仅 2 条警告；`release --report-only` `ok=true`（advisory 只进 warnings）。硬依赖缺失/版本不满足、硬冲突、重复目标或环仍会失败（`deps` exit 1；`load-plan` exit 1 且 `problems` 带参与者+边；`rmod_check`/`rmod_list --check` 退出 1）。限制：`deps`/`load-plan` 是静态预检，不验证运行期 hook/UI 冲突；运行期仍看 `log.txt` 与 F1 冲突页。

---

## 5. 诊断与错误解释 · Diagnostics and explanations

**目标 / Goal：** 当 `rmod_check` 报错或警告时，用 `check --json` 的 `hints` 与 `explain` 找到原因和修复；了解 Workbench 里对应的页面。

### 5.1 `check --json` 的 hints 与 `explain`

先造两个故意坏掉的副本（不影响前面的正常模组）：

```sh
mkdir -p .work/tutorial/broken
# 1) Lua 错误 + 未知 API 警告：目录名改成 lua-demo，mod.ini 的 id 同步改，避免混入 bad-id
cp -r .work/tutorial/rmtool-out/demo-basic .work/tutorial/broken/lua-demo
sed -i 's/^id = demo-basic/id = lua-demo/' .work/tutorial/broken/lua-demo/mod.ini
printf '\n-- intentional tutorial error: unknown API / event\nrm.definitely_not_an_api()\nrm.event("not_a_real_event", function() end)\n' >> .work/tutorial/broken/lua-demo/main.lua

# 2) 目录名与 mod.ini 的 id 不一致
cp -r .work/tutorial/rmtool-out/demo-basic .work/tutorial/broken/bad-id
```

```sh
python3 -B -m rmtool check .work/tutorial/broken/lua-demo --json --relink "$RELINK"
python3 -B -m rmtool explain --check .work/tutorial/broken/lua-demo --relink "$RELINK"
python3 -B -m rmtool explain --check .work/tutorial/broken/bad-id --relink "$RELINK"
python3 -B -m rmtool explain --list --relink "$RELINK"
```

`check --json`（节选）：

```json
{
  "ok": false, "returncode": 1,
  "results": [{
    "errors": ["main.lua: unknown event 'not_a_real_event' (allowed: game.equip.icon_rect, …)"],
    "warnings": ["main.lua: rm.definitely_not_an_api is not a known rm.* API"],
    "hints": [
      {"id": "bad-lua", "message": "…unknown event…", "fix": "用 rmtool catalog --json 或 rmtool api <name> 查合法事件/页面/API；…", "fix_en": "Check event names, setting IDs and allowed values against the SDK catalog."}
    ]
  }]
}
```

`explain --check` 逐条打印 error/warning、命中的主题与 `[id] title`，最后附主题的 `原因 / 修复 / 参考`；退出码沿用 `check`（此例 1）。`bad-id` 得到 `[bad-id] mod id 与目录名不一致或含非法字符`，`lua-demo` 的 error 命中 `bad-lua`、warning 同时命中 `bad-lua` 与 `lua-unknown-api`。

```text
explain check: .work/tutorial/broken/lua-demo
target: .work/tutorial/broken/lua-demo
  error: main.lua: unknown event 'not_a_real_event' …
    -> [bad-lua] Lua 入口/API 名称/设置声明错误
  warning: main.lua: rm.definitely_not_an_api is not a known rm.* API
    -> [bad-lua] Lua 入口/API 名称/设置声明错误
    -> [lua-unknown-api] 未知 rm.* API（warning）
topics:
[bad-lua] …
  原因: Lua 源码里的 rm.event 名称、F1 page、setting_choice choices/default、setting id 或 rm.* API 与宿主目录不一致…
  修复: 用 rmtool catalog --json 或 rmtool api <name> 查合法事件/页面/API；…
  参考: docs/RUNTIME-MODS-API.md（Hooks/Events/F1 设置）; rmtool catalog --json
…
```

也可以直接贴原始错误文本，或按主题 ID 查询；`--json` 给机器可读结果：

```sh
python3 -B -m rmtool explain "mod.ini: id 'demo-basic' does not match folder name 'bad-id'"
python3 -B -m rmtool explain pack
python3 -B -m rmtool explain --check .work/tutorial/broken/lua-demo --json --relink "$RELINK"
```

`explain --list` 列出全部 22 个主题（`bad-game`、`bad-api`、`bad-version`、`bad-id`、`bad-kind`、`bad-section`、`bad-provides`、`bad-manifest`、`bad-entry`、`bad-wasm`、`bad-native`、`bad-lua`、`lua-unknown-api`、`locale`、`deps`、`deps-alias`、`deps-advisory`、`content`、`runtime-init`、`pack`、`audit-risk`、`not-found`）。`check --json` 的 `hints[].id` 就是这些主题 ID；`explain --check` 在文本模式下会展开 `cause/fix/see`；`--json` 的 `topics` 也包含 `id/title/score/cause/fix/see`。完整排查映射见[第 10 步](#10-故障排查--troubleshooting)。

> `explain --check` 的退出码来自 `rmod_check`：有 error → 1；只有 warning（例如缺 locale 键、缺依赖的 warning）→ 0，但主题仍会列出。`explain` 本身不执行模组、不修改文件。

### 5.2 Workbench：图形界面里的同一套流程

`workbench/` 提供 C++17 + Dear ImGui + SDL3 的 **RM Workbench**（16 个标签页，视觉顺序：清单、检查、加载计划、审计、体检、源码、本地化、构建、打包、API 目录、移植工具、运行、诊断、发布、共存、AI 接入；`--tab 14`/`coexist` 为 2026-12-30 新增只读共存页，诊断新增工作区总览子页，构建单条表单支持本地化/多级/style；源码编辑器 2026-12-30 增强：Files/Manifest 撤销/重做（`Ctrl+Z`/`Ctrl+Y`/`Ctrl+Shift+Z` + 工具栏按钮）、`已修改` 按已保存基线、只读 >96KB 默认行号 + Lua/JSON/INI 语法高亮预览、可编辑文件 `高亮预览` 切换当前缓冲区、`Insert snippet` 可撤销；**查找/跳行/复制（2026-12-30 第十二批）**：`Ctrl+F`/`查找` 内联查找栏（`n/m` 计数、`Enter`/`Shift+Enter` 上下一个、`区分大小写`、`Esc` 关闭；高亮预览/`源码文本` 全匹配+当前匹配高亮并滚动；编辑模式选区/光标+滚动定位）、`行号` 跳转（`:123`/数字，越界钳制/非法报错）、`复制全部`/`复制路径` + 已复制反馈与日志；加载计划 2026-12-30 新增 `表格`/`依赖图` 切换与 `--graph`：`rmtool deps --json <workspace>` 分层依赖图，别名→提供者、可选/缺失/冲突/建议/顺序边、红环高亮+环标签、未解析节点、平移/缩放/适应、点击节点选中模组、tooltip；见 [`evidence/2026-12-30-workbench-graph.md`](evidence/2026-12-30-workbench-graph.md)）。它通过 `python -m rmtool ... --json` 调本仓库 CLI，不复制 SDK 规则；构建与运行方式见 [workbench/README.md](../workbench/README.md)：

```sh
cmake -S workbench -B build-workbench -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
cmake --build build-workbench -j 8
./build-workbench/rmworkbench --relink "$RELINK" --workspace .work/tutorial/rmtool-out
```

与教程各步对应的入口：

| 教程步骤 | Workbench 位置 / Where |
| --- | --- |
| 第 1 步 模板 | **构建 → 模板**子页（`rmtool templates --json` + 从模板新建，输出目录默认 `rmtool-out`） |
| 第 2 步 内容/校验 | **构建 → 单条内容 / JSON 批量构建**（调用 `content new` / `content batch`；单条内容表单覆盖 `content new` 全 12 类型：item/armor/weapon/style/quest/map/monster/recipe/amulet/effect_preset/trait_preset/town，`--builder-demo TYPE [--builder-demo-run]` 可预填/运行演示；原生 monster/原生 recipe 仍手写/`content batch`）；**检查 / 审计 / 体检**页；**源码**页（内置编辑器：编辑/保存、`撤销`/`重做`、`已修改` 基线脏状态、`高亮预览`/`返回编辑`；只读 >96KB 默认行号 + 语法高亮预览并可切 `源码文本`；`Insert snippet` 可撤销；`查找 Ctrl+F`（`n/m`、`Enter`/`Shift+Enter`、`区分大小写`、`Esc`）、`行号` 跳转、`复制全部`/`复制路径`）；**API 目录**页（搜索、Copy、**Copy snippet / Insert snippet**：把片段追加到可编辑的 `.lua/.c/.h/.hpp/.rs` 文件，需在**源码**页显式保存，不自动写盘） |
| 第 3 步 本地化 | **本地化**页（报告、预览、确认写入、创建缺失文件、替换空值）与**诊断 → Locale report / Fill dry-run**；写入前有预览/确认 |
| 第 4 步 依赖/顺序 | **加载计划**页（`load-plan --json`；2026-12-30 起可切 `依赖图` / `--graph` 查看 `deps --json` 分层图、环与别名/冲突/未解析目标）与**诊断 → Deps**（`deps --json`，当前选中模组） |
| 第 5 步 诊断 | **诊断**页：Explain check（`explain --check` + 主题 cause/fix）、Locale report、Deps；**检查**页显示 SDK errors/warnings 与 hints |
| 第 6 步 发布/索引/安装 | **发布**页：默认只读评审（`release --report-only --json`，显示就绪、五段检查、审计命中、人工清单、Copy summary）；勾选 **打包发布归档（--archive）** 后主按钮运行 `release <mod> --archive [--archive-name FILE] [--out DIR] [--force] [--with-index] [--key PRIVATE.pem --pub PUBLIC.pem] --json`（显式点击才写 `.rmod`/`release.json`/`RELEASE.md`/确定性发布 ZIP + `SHA256SUMS`；归档模式第三行可勾选 `生成索引并签名（--with-index）` 并填/选 `--key`/`--pub` 路径——`--pub` 无 `--key` 前置拒绝，`--key` 无 `--pub` 显示未验签警告；摘要/日志/Copy summary 显示 `bundle` 路径/sha256/大小/条目与 `index` 的 `signed/ed25519/verified`；已有产物需 `--force`）；下方 **校验发布归档**（`--verify-archive`）输入/选择 ZIP → `校验归档` → 只读 `release --verify-archive FILE --json`（无需 Relink/选中模组、不写文件；OK/失败卡片列出错误；不认证签名）；其下的 **Index**（`rmtool index`，可选 `--sign-key`/`--sig-out`，`Use Pack key` 复制打包页私钥；`--pub`/`--force`）、**Install from index**（`rmtool install --dry-run` / `install`，可选 `--index-sig` 自动派生/显式覆盖与 `--pub` 校验，需要先在**运行**页设置 Game root）、**Author CI**（`ci init --dry-run` / 写入 / Copy YAML）是显式点击才执行的操作；**打包**页做 `pack`/`verify`/keygen；**运行**页做安装与启动/日志 |
| 第 9 步 Ports | **移植工具**页：registry 表格、Check/Render、Build/Menu/Map-port 三个表单与 `Fill`/`Validate`（`--dry-run` 预检）/`Run`；**Validate** 只预检、不执行构建 |

- Workbench 的发布页默认/自动**只读评审**不写 `dist/`、`.rmod`、`release.json`、`RELEASE.md` 或 `index.json`；只有勾选 `打包发布归档（--archive）` 并点击 `Run release archive`（或显式 `--release-archive-demo`）才写入 `--out`（留空 = 相对 Workbench 工作目录的 `dist`）中的 `.rmod`/`release.json`/`RELEASE.md`/发布 ZIP；勾选 `--with-index`/`--key` 时同时写入 `index.json`/`index.json.sig`（密钥只传路径，不读取/显示/记录内容）。**校验发布归档**（`--verify-archive`）只读、不写文件，对归档与索引签名均只做格式检查、不认证 Ed25519 签名。真正的索引/安装/CI 写入由对应页的显式按钮或 CLI 完成。源码页编辑、本地化写入、构建生成等也都有显式操作/确认。
- 启动参数：`--relink`/`--workspace`/`--ports`/`--rmtool-root`/`--tab NAME|N`（数字视觉顺序 0..15）/`--graph`（加载计划依赖图视图；单独使用等价 `--graph --tab load-plan`，不改变 `--tab` 映射）/`--select MOD`/`--overview`（诊断总览自动批量运行）/`--builder-demo item|armor|weapon|style`（构建表单演示预填，不写文件）；`--file PATH`/`--file-preview`/`--editor-demo`（源码编辑器预选文件/高亮预览/不落盘演示编辑）；`--find QUERY`/`--replace TEXT`/`--regex`/`--match-case`/`--jump-line N|:N`/`--copy-demo`/`--multifind QUERY`（查找/替换/正则/跳行/复制/工作区搜索演示，不写文件）；`--verify-archive FILE`（发布页校验面板直跑，只读、无需 Relink/模组）、`--release-archive-demo`（勾选归档并真实运行一次 `release --archive`，写入 `--out`/默认 cwd `dist`，用于截图/QA）、`--archive-name NAME`/`--archive-with-index`/`--archive-key FILE`/`--archive-pub FILE`（预填并勾选归档，不运行）；`--self-test` 无窗口自检覆盖 catalog/inspect/check/audit/explain/locale/deps/release/archive+verify/keygen+signed pack/verify/install/launch/builder（含本地化/多级/style 与错误路径）/coexist/overview/editor+highlight（撤销/重做与 tokenizer）/graph/find（匹配/跳行/复制守卫与状态夹具）以及（有 `--ports` 时）ports 检查；`--self-test-authoring`、`--self-test-locale`、`--self-test-install` 分别覆盖模板/依赖、本地化、安装回滚。Workbench 的构建、启动参数、自检（当前源码/README 含 `ci=ok`、Ports 表单 `Validate` 干跑、`editor=ok highlight=ok graph=ok find=ok archive=ok` 等）与截图见 [workbench/README.md](../workbench/README.md)、[`evidence/2026-12-30-workbench-editor.md`](evidence/2026-12-30-workbench-editor.md)、查找/跳行/复制 evidence（[2026-12-30-workbench-find.md](evidence/2026-12-30-workbench-find.md)）、发布归档/校验 evidence（[2026-12-30-workbench-release-archive.md](evidence/2026-12-30-workbench-release-archive.md)）与 M4 evidence（[2026-12-30-m4-distribution-ci.md](evidence/2026-12-30-m4-distribution-ci.md)）、依赖图 evidence（[2026-12-30-workbench-graph.md](evidence/2026-12-30-workbench-graph.md)）；**本次教程验证没有重新构建/交互运行 Workbench**，界面细节以更新后的 `workbench/README.md` 为准。
- **验证边界**：本教程的命令行步骤都在终端实测；Workbench 的界面/自检/截图由仓库既有证据与 `workbench/README.md` 记录，本次教程验证没有重新构建或交互点击 Workbench（详见[已知限制](#12-已知限制与文档差异--known-limits-and-doc-differences)）。以 `workbench/README.md` 的当前说明为准。

**English:** `check --json` groups matching advice into `hints` (topic IDs); `explain --check MOD` prints each message with matched topics and `cause/fix/see`, `explain --list` lists all 19 topics, `explain <raw text>` and `explain --json` work standalone; exit code follows `rmod_check`. Workbench exposes the same flow in 14 tabs: Builder (single entry / templates / JSON batch), Check/Audit/Inspect, Load plan, Locales, Diagnostics (Explain/Locale/Deps), Release (read-only review by default; the `Pack release archive (--archive)` option switches the primary action to a real `release --archive [--archive-name] [--out] [--force]` run whose summary/log show the `bundle` ZIP path/sha256/size/entries; the `Verify release archive` panel runs the read-only `--verify-archive` with OK/failure cards and works without a Relink checkout or mod selection; plus explicit Index / Install-from-index / Author-CI sections), Pack, API Catalog (Copy/Insert snippet), Ports (forms + Validate dry-runs), Files (plain editor + snapshot undo/redo + highlighted read-only preview with line numbers for Lua/JSON/INI, `Highlight preview`/`Back to editor` toggle) and Run (install/launch/log). See `workbench/README.md` for flags, self-tests and limits; this tutorial's CLI steps were tested, the GUI was not rebuilt/re-clicked here.

---

## 6. 发布、索引与安装 · Release, index and install

**目标 / Goal：** 把第 2 步的内容模组打成可验证的 `.rmod`，生成带签名的 `index.json`，并从一个干净的临时 `runtime_mods` 走完“预检 → 安装 → 复检”。

> 签名/keygen 需要 Python `cryptography`：`python3 -m pip install cryptography`（本机已装 51.0.1）。不签名也能 `release`/`index`/`install`，只是没有发布者身份保证；见 6.6。

### 6.1 生成 Ed25519 密钥并 pin 公钥

```sh
python3 -m pip install cryptography          # 仅签名/keygen 需要 / signing only
python3 -B -m rmtool pack keygen --out .work/tutorial/keys --relink "$RELINK"
sha256sum .work/tutorial/keys/ed25519.pub    # 发布并 pin 这个指纹 / publish & pin this fingerprint
```

```text
wrote .work/tutorial/keys/ed25519.key (private) and .work/tutorial/keys/ed25519.pub (public; share this)
-rw-------  ed25519.key   # 私钥，绝不提交/绝不发给玩家
-rw-r--r--  ed25519.pub   # 公钥，随发布公开
```

`rmtool pack` 把参数原样透传给上游 `rmod_pack.py`；`keygen` 生成一对 Ed25519 密钥（私钥 PEM + 公钥 PEM）。`sha256sum` 的指纹没有固定“正确值”，它只是你和用户之间固定公钥的锚点：**把 `.pub` 和它的 sha256 一起发布在可信渠道（仓库/发布页），让用户核对后再用 `--pub` 验签**。只信任随归档一起下载的公钥，签名只能证明“归档与签名同时被改过”，不能证明发布者身份。

### 6.2 先只读评审 `release --report-only`

```sh
python3 -B -m rmtool release .work/tutorial/rmtool-out/workshop-kit-localized --relink "$RELINK" --report-only
python3 -B -m rmtool release .work/tutorial/rmtool-out/workshop-kit-localized --relink "$RELINK" --report-only --json
```

```text
release: workshop-kit-localized 1.0.0 (lua, api 1, game 1.4.0)
  dir: …/.work/tutorial/rmtool-out/workshop-kit-localized
  mode: report-only (no files written)
  [OK]   check:   0 error(s), 0 warning(s)
  [WARN] audit:   risk=high (0 error(s), 0 warning(s), 6 hit category(s))
  [OK]   inspect: 0 error(s), 0 warning(s)
  [N/A]  locale:  not applicable (no locales/ directory)
  [OK]   deps:    order=workshop-kit-localized; 0 issue(s)
warnings:
  - audit: risk=high (non-blocking; review checks.audit.hits before publishing)
…
release: OK (report-only)
```

`--report-only` 运行 check / audit / inspect / locale / deps 并打印清单（含 6 项人工游戏内清单），**不写任何文件**；退出码 0 = 就绪、1 = 有阻断问题、2 = 致命错误。它适合在提交/打 tag 前当“发布前检查表”；`--report-only --with-index` 是致命错误（退出码 2，`--with-index` 只用于打包模式）。内容模组没有 `locales/` 时 locale 段显示 `not applicable`；`demo-settings` 有 `locales/`，locale 段会列出语言与缺失/空值。

### 6.3 签名打包 + 索引 + 报告

```sh
python3 -B -m rmtool release .work/tutorial/rmtool-out/workshop-kit-localized --relink "$RELINK" \
  --out .work/tutorial/dist \
  --key .work/tutorial/keys/ed25519.key --pub .work/tutorial/keys/ed25519.pub \
  --with-index
```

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
archive: …/.work/tutorial/dist/workshop-kit-localized-1.0.0.rmod
  sha256: d6f6069975e67213685d88064ffb7e186d521cfb92fbf263b3851b7cf9f23099
  size: 41258 bytes
  signature: signed (ed25519), verified with public key
  reports: …/dist/release.json, …/dist/RELEASE.md
index: …/.work/tutorial/dist/index.json
  mods: 1
  signature: …/.work/tutorial/dist/index.json.sig (ed25519, signed)
    - workshop-kit-localized 1.0.0 (workshop-kit-localized-1.0.0.rmod, signed: ed25519)
  upstream returncode: 0
manual checklist:
  [ ] Back up your save files before installing or replacing the mod (rmtool never touches saves).
  … 其余 5 项见 RELEASE.md / release.json …
release: OK (packed)
```

输出目录（`--out`，默认 `dist/`）内容：

| 文件 / File | 内容 / Content |
| --- | --- |
| `workshop-kit-localized-1.0.0.rmod` | 归档；`rmod.pack.json` 记录文件 sha256，签名归档另含 `rmod.pack.sig`（Ed25519） |
| `index.json` | 上游 `pack index` 生成的索引：`format: 1`、`mods[]`（id/version/kind/api/game/file/sha256/size/signed/signature） |
| `index.json.sig` | **索引的分离签名**：`ed25519:<base64(对 index.json 原始字节的 64 字节签名)>\n`；`--with-index` + `--key` 时自动生成 |
| `release.json` | 机器可读报告：`ok`/`mode`、`mod`（含 `risk`）、`checks.{check,audit,inspect,locale,deps}`、`archive.{path,sha256,size,signed,verified}`、`index.{path,count,entries,returncode,signature}`、`errors`/`warnings`、`manual_checklist`；`--archive` 时另有 `bundle.{path,name,format,sha256,size,entries,manifest,manifest_sha256}`（additive，默认流程无此键） |
| `RELEASE.md` | 人类可读发布说明：身份、归档 sha256/签名、Index 段（含签名路径/alg/entries 与安装命令）、验证摘要、审计命中、警告、安装步骤、6 项人工清单 |
| `<id>-<version>-release.zip` | `--archive` 生成的确定性发布归档：`.rmod`、`release.json`（归档前清单，无 `bundle` 键）、`RELEASE.md`、可选 `index.json`/`index.json.sig`、排序的 `SHA256SUMS`；固定 1980 时间戳/`0644`/字典序/`ZIP_STORED`；已存在需 `--force` |

- 报告**不含时间戳**：相同输入与密钥可复现相同 sha256/报告（同一环境下两次 `--with-index` 生成的 `.rmod` sha256 一致；`--force` 重跑后一致）。
- `--with-index` 在打包/验签后对最终 `--out` 目录运行 `pack index`（签名归档用 `--pub` 校验），然后把索引摘要写进 `release.json`/`RELEASE.md`；如果目录里混入其他不匹配公钥/未签名归档，上游会跳过并以非零退出 → `release` 以 `ok: false` 退出 1，但保留归档与报告（`errors`/`index` 记录原因）。**常规用法是让 `--out` 只放本次发布产物**。
- 已存在的归档/`release.json`/`RELEASE.md`/`index.json`/`index.json.sig` 默认拒绝覆盖；加 `--force` 才覆盖（并清理旧索引签名）。校验失败时不会创建输出目录。
- 变体（均实测）：不带 `--key` 的 `release` 生成未签名归档（`signed: false, verified: false`）；`--key` 不带 `--pub` 会签名但警告 `signature not independently verified: … no --pub was given`；`--pub` 不带 `--key` 是致命错误（`--pub requires --key: …`，退出码 2）。
- 报告的 `manual_checklist` 就是第 8 步的 6 项清单；发布前请真的逐项做。

### 6.3.1 确定性发布归档与只读校验（`--archive` / `--verify-archive`）

`--archive` 在打包/验签（及可选 `--with-index`）成功后额外生成 `<out>/<id>-<version>-release.zip`（`--archive-name FILE` 可改为 `--out` 内纯文件名，默认名 `<id>-<version>-release.zip`）。归档**只含本次运行的产物**：`.rmod`、`release.json`（归档前清单：与发布版相同但没有 `bundle` 键，因为文件不能记录所在 ZIP 自身的 sha256）、`RELEASE.md`、可选 `index.json`/`index.json.sig`，以及按文件名排序、`sha256sum -c` 兼容的 `SHA256SUMS`（每行 `<64 位小写 hex>  <文件名>`）。ZIP 条目按字典序、固定 `1980-01-01 00:00:00`、Unix `0644`（`create_system=3`）与 `ZIP_STORED` 写入，因此相同输入/相同 `--out`/相同 Python 版本重跑逐字节一致；归档在临时目录生成后原子 `os.replace` 发布，已存在需 `--force`。归档的 `sha256`/`size`/`entries`/`manifest_sha256` 记在 `<out>/release.json` 的 `bundle` 字段、`--json` 与人类输出里；`.rmod` 仍由原 `archive` 字段描述（向后兼容）。

```sh
python3 -B -m rmtool release .work/tutorial/rmtool-out/workshop-kit-localized --relink "$RELINK" \
  --out .work/tutorial/dist --key .work/tutorial/keys/ed25519.key --pub .work/tutorial/keys/ed25519.pub \
  --with-index --archive
# 只读校验（不需要 --relink / MOD_DIR；给 MOD_DIR 时额外核对 mod id/version）：
python3 -B -m rmtool release --verify-archive .work/tutorial/dist/workshop-kit-localized-1.0.0-release.zip
python3 -B -m rmtool release .work/tutorial/rmtool-out/workshop-kit-localized \
  --verify-archive .work/tutorial/dist/workshop-kit-localized-1.0.0-release.zip --json
# 解压后也可用系统 sha256sum 核对（Linux/coreutils）：
python3 -c "import zipfile; zipfile.ZipFile('.work/tutorial/dist/workshop-kit-localized-1.0.0-release.zip').extractall('.work/tutorial/unpacked')"
(cd .work/tutorial/unpacked && sha256sum -c --strict SHA256SUMS)
```

`--out` 新增 `...-release.zip`；人类输出新增：

```text
bundle: …/dist/hello-f1-1.0.0-release.zip
  sha256: e80eda51fa0199c74112bcbfde567844355ea62b268a45d6ea273ac912bb93ad
  size: 5648 bytes
  entries: 4 (RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, release.json)
  manifest: SHA256SUMS (sha256 62444241466dc85eeadc87f9f83c84b043b45bc82430f898440d34d8dbc5d39c)
```

**Workbench 映射（2026-12-31 第十五批）**：发布页归档模式第三行 = `生成索引并签名（--with-index）` + `--key`/`--pub` 路径/文件选择 + 状态（`签名 + 验签`/`仅 --key（未验签）`/`缺少 --key`/`未签名`）；结果卡/日志/`Copy summary` 显示 `index.json (... signed, verified, signature=index.json.sig)` 与 6 条目 bundle；`--key` 无 `--pub` 时显示未验签警告（`signed=true, verified=false`），`--pub` 无 `--key` 在启动 CLI 前拒绝；`--verify-archive` 对签名索引归档显示 `索引已签名（仅格式检查）`/`format-only` 并保留两条格式检查警告——**不认证归档/索引签名**；`verified` 仅表示密钥对经归档验签（release 不单独验证 `index.json.sig`；独立验签用 `install --index-sig --pub`）；无 keygen UI（用 Pack 页或 `rmtool pack keygen`/`ci keys`）；同步执行、未真实 Windows/macOS 桌面点击；见 `docs/evidence/2026-12-31-workbench-release-sign.md`。

**Workbench 映射（2026-12-31 第二十一批：替换/正则/多文件查找）**：Files/Manifest 查找栏新增 `替换为` + `替换`/`全部替换` + `正则`（无效正则红字且不改缓冲；`$1`–`$9`/`$&`/`$$` 模板；`全部替换` 单快照可 `Ctrl+Z` 一步撤销；只读/二进制禁用；5000 匹配上限）；Files 工具栏 `工作区搜索`（只读扫描白名单文本文件，结果点开跳转只读高亮；无多文件替换）；启动参数 `--replace TEXT`/`--regex`/`--match-case`/`--multifind QUERY`；自检末尾 `replace=ok multfind=ok`；证据 [`evidence/2026-12-31-workbench-replace.md`](evidence/2026-12-31-workbench-replace.md)。

**Workbench 映射（2026-12-31 第二十批：异步/取消/自动预填）**：发布页四个长动作（归档、只打包、校验发布归档、校验索引签名）在后台 worker 执行，运行条显示不确定动画进度条 + 动作名 + `已用 N.N 秒` + `取消`（终止子进程树、不记录部分结果、清理本次 staging）；`--archive --with-index` 成功与 `verify-archive` 成功（同目录存在索引）会自动把 `index.json`/`index.json.sig`/公钥填入「校验索引签名」（手填不覆盖；显式 `从归档结果填入索引校验` 强制覆盖）；36 MiB 夹具归档 1.74–3.18 s、verify 0.37–0.46 s（热缓存）；启动参数 `--archive-async-demo`/`--pack-async-demo`/`--verify-async-demo FILE`/`--index-verify-async-demo FILE`/`--async-cancel-after MS`/`--shot-after-ms MS`；证据 [`evidence/2026-12-31-workbench-archive-async.md`](evidence/2026-12-31-workbench-archive-async.md)。

**Workbench 映射（2026-12-31 第十六批）**：发布页第二行 `兄弟模组目录（--siblings）`（输入+目录选择；只读评审/归档/只打包均传）；归档互斥 `仅打包发布（不归档）`（主按钮 `运行发布（不归档）`，只写 `.rmod`/`release.json`/`RELEASE.md`，无 ZIP/index）；归档第四行 `使用打包页密钥（Use Pack key）` 与 `生成密钥（pack keygen）`（默认 `<workspace>/.work/keys/release`；已有密钥默认拒绝，勾选覆盖才重生成；拒绝 Relink 检出；仅路径+勿提交，不读取/记录密钥内容）；独立 `校验索引签名` 面板（`index.json`/默认 `<index>.sig`/公钥 + `验证索引签名` → `rmtool index-verify`，只读/无 Relink/不写文件；`索引签名有效/失败` 卡含 sha256/size/count/ed25519 verified/errors/warnings；**只验索引签名+结构，不验归档/内容**）；`--self-test` 追加 `release_pack=ok index_verify=ok`；启动参数 `--pack-key`/`--pack-pub`、`--release-siblings`、`--release-pack-only`/`--release-pack-demo`、`--release-keygen-dir`/`--release-keygen-demo`/`--release-keygen-overwrite`、`--release-use-pack-key-demo`、`--verify-index`/`--index-verify-sig`/`--index-verify-pub`；见 `docs/evidence/2026-12-31-workbench-release-complete.md`。

`--verify-archive FILE` 是**只读**校验模式：不调用上游工具、不需要 Relink 检出、不写任何文件；校验 ZIP 可读/CRC、条目名安全扁平（拒绝绝对路径/`..`/反斜杠/重复/目录/符号链接/加密项/未知条目）、恰好一个 `.rmod` + `RELEASE.md`/`release.json`/`SHA256SUMS` 及可选 `index.json`/`index.json.sig`、`SHA256SUMS` 排序/覆盖/哈希、`release.json` 的 `archive` sha256/size/`signed`/`verified` 与 `.rmod` 字节一致、`archive.path` 文件名匹配，以及 `index.json` 与 `release.json.index`/归档条目一致、`index.json.sig` 格式（`ed25519:<base64 64 字节>\n`）。退出码：0 有效、1 校验失败（打印报告）、2 致命（缺文件/参数冲突/不可读，仅 stderr）；不能与 `--archive`/`--archive-name`/`--with-index`/`--report-only`/`--force`/`--key`/`--pub`/`--out`/`--siblings` 组合。

```text
verify-archive: …/dist/hello-f1-1.0.0-release.zip
  sha256: e80eda51fa0199c74112bcbfde567844355ea62b268a45d6ea273ac912bb93ad
  size: 5648 bytes
  entries: 4 (RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, release.json)
  mod: hello-f1 1.0.0
  archive: hello-f1-1.0.0.rmod (sha256 43442030d8fe7e19949b20f2ccecaa558521a16b6fc2e7ac0d84def373966bec, 435 bytes, unsigned)
  index: none
verify-archive: OK
```

- **失败策略**：校验失败/验签失败/打包失败不创建 `--out`、不产生发布归档；`--with-index` 失败沿用既有策略保留 `.rmod`/`index.json`/报告但**不生成** `...-release.zip`，`release.json` 的 `bundle` 为 `null` 且 `errors` 追加 `bundle: not created because the release did not succeed`（exit 1）。归档构建失败（如磁盘满）是 fatal 2 并清理暂存，不留下半成品/报告。
- **排除项**：只打包显式产物；私钥（即使 `--key` 指向 `--out` 内文件）、其他密钥/秘密、临时文件、`--out` 中陈旧文件/别的 `.rmod`、`--out` 外路径都不会进入 ZIP。`--with-index` 仍按既有行为索引整个 `--out`（可能列出其他归档），此时 `index.json` 会进归档（可能引用未打包归档），`release.json.warnings` 会提示 `index.json lists N archive(s) ...`；要自包含归档请用干净的 `--out`，或只带 `--archive` 不带 `--with-index`。
- **确定性范围**：相同输入 + 相同 `--out` 路径 + 相同 Python/zipfile 版本，`--force` 重跑逐字节一致；报告/清单含绝对 `--out` 路径，换 `--out` 会改变内容；`--with-index` 时上游 `index.json` 的不稳定字节也会改变归档（本仓库不改写上游索引）。ZIP 内 `release.json` 无 `bundle` 键；`--json`/`<out>/release.json` 才有。
- **限制**：`--verify-archive` 不验证 Ed25519 签名（只检查格式并警告）；`SHA256SUMS` 是完整性清单而非发布者身份证明——能整体重写 ZIP 与 `SHA256SUMS` 的攻击者仍可通过。需要身份保证时仍用 pin 的公钥执行 `pack verify <rmod> --ed25519-pub` / `install ... --index-sig ... --pub`。归档不改变 `.rmod`/索引签名格式，也不替代 mock/真实游戏内冒烟。
- **Workbench 发布页对应 UI（2026-12-30 第十四批，见 [`evidence/2026-12-30-workbench-release-archive.md`](evidence/2026-12-30-workbench-release-archive.md)）**：`--archive`/`--archive-name` 由发布页工具栏 `打包发布归档（--archive）` 复选框 + 勾选后第二行 `归档名（--archive-name）` 暴露；`--out`（留空 = CLI 默认 `dist`，相对 Workbench 工作目录）与 `--force`（覆盖已有产物）也在该行；主按钮在未勾选时为只读 `Run release review`（`--report-only`，进入页面/切换模组的自动检查始终只读），勾选后为 `Run release archive`（显式点击才写文件）。`--verify-archive FILE` 由下方可折叠 `校验发布归档` 面板暴露（路径输入/`…` 文件选择/`校验归档`；运行 `release --verify-archive FILE --json`，不传 MOD_DIR；无需 Relink 或选中模组，不写文件；OK/失败卡片显示 bundle/`mod`/`.rmod`/索引与 errors/warnings）。`--archive` 与 `--report-only` 不可组合（UI 不会同时传；CLI 仍会以退出码 2 拒绝，自检用真实 CLI 验证两种致命组合均不写文件）。**边界**：工作台不暴露 `--key`/`--pub`/`--with-index`/`--siblings`（签名发布/索引写入仍用 CLI 或下方 Index/Install 区块；密钥/签名 UI 未改）；`--verify-archive` 只读校验不认证签名；归档/校验同步执行，无进度条/取消，大归档未做性能测试；改 `--archive-name` 不清理旧名 ZIP；工作区重扫/切换模组/保存会清除归档与校验结果（可编辑选项保留）。

**独立校验索引签名（只读，无需 Relink/模组）**：

```sh
python3 -B -m rmtool index-verify .work/tutorial/dist/index.json --pub .work/tutorial/keys/ed25519.pub
# index-verify: …/dist/index.json
#   sha256: … (N bytes, 1 mod(s))
#   signature: …/dist/index.json.sig (ed25519)
#   public key: …/keys/ed25519.pub
# index-verify: OK (ed25519 signature verified over the exact index bytes)
```

- `--sig FILE` 可指定非默认签名文件（默认 `<INDEX>.sig`）；`--json` 输出 `ok/index/signature/errors/warnings` 等。exit 0 有效 / 1 校验失败（缺签名、格式/公钥/不匹配、索引结构非法）/ 2 致命（缺 INDEX/`--pub`/`cryptography`）。它**只**校验索引签名与结构，不验证归档签名/SHA-256/内容（归档用 `pack verify`/`index --pub`/`install`）；`release --verify-archive` 对归档/索引签名仍只做格式检查。

独立验证归档签名（可选；不需要 `rmtool`）：

```sh
python3 -B -m rmtool pack verify .work/tutorial/dist/workshop-kit-localized-1.0.0.rmod \
  --ed25519-pub .work/tutorial/keys/ed25519.pub --relink "$RELINK"
# signature: ed25519 signature: ok
# ok: …/workshop-kit-localized-1.0.0.rmod (workshop-kit-localized 1.0.0, lua, 6 files)
```

### 6.4 `index`：对归档目录生成/签名索引

`release --with-index` 已经生成索引；单独维护一个发布目录时也可以直接调用：

```sh
# 已有 index.json 时默认拒绝（退出码 2，提示 --force）
python3 -B -m rmtool index .work/tutorial/dist --relink "$RELINK" --pub .work/tutorial/keys/ed25519.pub --json
# 覆盖重建，并用公钥校验归档签名
python3 -B -m rmtool index .work/tutorial/dist --relink "$RELINK" --pub .work/tutorial/keys/ed25519.pub --force --json
# 同时给索引用私钥签分离签名（默认写 dist/index.json.sig；--sig-out 可改路径）
python3 -B -m rmtool index .work/tutorial/dist --relink "$RELINK" --pub .work/tutorial/keys/ed25519.pub \
  --sign-key .work/tutorial/keys/ed25519.key --force --json
```

- 默认输出 `DIR/index.json`；`--out FILE` 可改路径。`--key HMAC_KEY_FILE` 与 `--pub PUBLIC.pem` 互斥（用于校验归档签名，`--key` 是旧式 HMAC 共享密钥，`--pub` 是 Ed25519 公钥）；`--sign-key` 独立于它们，只负责签**索引**。
- 签名仅在 upstream 索引成功（退出码 0 且索引有效）时进行；`--force` 且未给 `--sign-key` 时会删除旧的同级 `.sig`（`warnings` 里提示 `removed stale signature: …`），避免旧签名配新索引。已有索引/签名在未 `--force` 时拒绝覆盖。
- `--json` 报告字段：`ok`、`returncode`、`dir`、`out`、`entries[]`、`count`、`skipped`、`signature`（`null` 或 `{path, alg:"ed25519", signed:true}`）、`stdout`、`stderr`、`errors`、`warnings`。实测 `--sign-key` 后 `signature: {"path": "…/index.json.sig", "alg": "ed25519", "signed": true}`，退出码 0；`--force` 不带 `--sign-key` 时 `signature: null` 并给出 stale-signature 警告。
- 索引签名覆盖 `index.json` 的**精确字节**；任何字节改动都会验签失败。签名文件格式：`ed25519:<base64(raw 64-byte Ed25519 signature)>\n`。

### 6.5 `install`：从索引安全安装（预检 → 安装 → 复检）

```sh
# 1) 预检：验证索引/索引签名/归档 sha256/归档签名，报告计划，不建目录不写文件
python3 -B -m rmtool install .work/tutorial/dist/index.json workshop-kit-localized \
  --relink "$RELINK" --pub .work/tutorial/keys/ed25519.pub \
  --index-sig .work/tutorial/dist/index.json.sig \
  --dest .work/tutorial/runtime_mods --dry-run --json

# 2) 真正安装（同一命令去掉 --dry-run；--json 可看完整报告）
python3 -B -m rmtool install .work/tutorial/dist/index.json workshop-kit-localized \
  --relink "$RELINK" --pub .work/tutorial/keys/ed25519.pub \
  --index-sig .work/tutorial/dist/index.json.sig \
  --dest .work/tutorial/runtime_mods --json

# 3) 复检安装后的目标
python3 -B -m rmtool check .work/tutorial/runtime_mods/workshop-kit-localized --relink "$RELINK"
```

预检/安装成功时的关键字段（`--json` 节选）：

```json
{"ok": true, "mode": "install", "mod_id": "workshop-kit-localized",
 "target": "…/.work/tutorial/runtime_mods/workshop-kit-localized",
 "already_exists": false,
 "archive": {"file": "workshop-kit-localized-1.0.0.rmod", "sha256": "d6f60699…", "size": 41258,
             "signed": true, "signature": "ed25519", "verified": true},
 "installed": true, "verified": true,
 "index_signature": {"path": "…/dist/index.json.sig", "alg": "ed25519", "verified": true},
 "check": {"ok": true, "returncode": 0, "errors": [], "warnings": []},
 "errors": [], "warnings": []}
```

- 预检（`--dry-run`）只验证并报告，不创建 `--dest` 或目标目录；实测 `runtime_mods` 不存在时也没有被创建。真实安装会把归档解到 `runtime_mods/<id>`（默认 `--dest runtime_mods`，相对当前目录；真实使用时指向 `<game>/runtime_mods` 或从游戏根目录运行），然后用 `rmod_check.py` 复检目标；`ok = installed && verified && check_ok`。复检失败会保留安装目录但退出 1。
- 目标已存在时默认拒绝（退出码 1，`already_exists: true`，提示 `pass --force to overwrite`）；`--force` 才覆盖。`--dry-run` 遇到已存在目标同样以退出码 1 报告（不会安装）。安装不会修改 `enabled.txt` 或存档。
- **不提供 `--pub` 时**：归档 sha256 仍会校验，但签名只显示 `present (give --ed25519-pub to verify)`，JSON 里 `warnings` 含 `signature not independently verified: archive is signed (ed25519) but neither --pub nor --key was given`；`archive.verified` 仍为 `true`（上游 `verify` 返回 ok：sha256 校验通过、签名存在但未用公钥独立验证）。**要验证发布者身份必须传 `--pub`。**
- **索引签名**：`--index-sig FILE` 需要同时给 `--pub`（否则退出码 2：`--index-sig requires --pub PUBLIC.pem: …`）。给定时先对 `index.json` 原始字节验签，再解析索引/调用上游/写任何文件；签名不匹配/文件被改 → 退出码 1、`index_signature: null`、`installed: false`。实测把 `1.0.0` 改成 `9.9.9` 的副本 + 原签名：`errors: ["index signature mismatch: ed25519 signature mismatch for …/ed25519.pub"]`，退出码 1，未触碰目标目录。
- `install` 与 `index` 都需要 Relink 检出（`--relink`/`MHGUXX_RELINK`）来调用上游 `rmod_pack.py`；`--json` 的致命错误（退出码 2）会同时把结构化错误写到 stdout 和 stderr。
- 不走索引的替代方式：`rmod_pack.py install` 或手动解压归档把 `<mod-id>/` 放进 `<game>/runtime_mods/`（`RELEASE.md` 的安装步骤也给出两种方式）。无论哪种方式，第 8 步的复检/冒烟都要做。

### 6.6 签名、密钥与 pin 说明 / Signing, keys and pinning

- **私钥**：`ed25519.key` 只留在本机/CI secret（`RM_SIGNING_KEY`），加 `chmod 600`（keygen 在 POSIX 上已设）；绝不提交、绝不随归档/索引/报告分发。泄露后立即轮换密钥并重新发布。
- **公钥 pin**：把 `ed25519.pub` 与它的 sha256 指纹发布在可信渠道；用户用固定下来的公钥 `--pub` 验签（`install --pub`、`index --pub`、`release --pub`、`pack verify --ed25519-pub`）。`release`/`RELEASE.md` 里记录归档 sha256；把 `.rmod` 的 sha256 + 公钥指纹一起公布，能同时防篡改与防换钥。`index.json.sig` 把“索引条目指向哪个归档 sha256”也纳入同一把密钥的保护；它和归档签名配合，覆盖“索引 → 归档 → 文件”整条链。
- **两种签名不要混用**：Ed25519（`--pub`/`--ed25519-pub`，keygen 生成的非对称密钥）与旧式 HMAC（`--key HMAC_KEY_FILE`，共享密钥）是不同的验证方式；给 Ed25519 归档传 `--key` 文件、或反过来，会验签失败。`--key`（HMAC）与 `--pub`（Ed25519）在 `index`/`install` 上互斥。
- **`--pub` 不可省（要身份保证时）**：只给 `--key` 打包会有 `verified: false`/未独立验签警告；`install` 不传 `--pub` 只做 sha256 校验并警告。签名/验签是“发布者身份 + 完整性”，**不是**安全审计或游戏兼容性保证；仍要做 `audit` 审阅与第 8 步冒烟。
- **HMAC 适用场景**：离线/内部小圈子共享密钥时仍可用 `pack --key …` / `verify --key …` / `index --key …` / `install --key …`；但任何拿到 HMAC 密钥的人都能伪造，不适合公开分发。优先 Ed25519。
- **`cryptography` 缺失**：`pack keygen`、`release --key`、`index --sign-key`、`install --index-sig` 会失败并提示 `python -m pip install cryptography`；未签名 `pack`/`release`/`index` 仍可用。
- **`--force` 与旧签名**：`release --force`/`index --force` 会重建索引并清理旧 `index.json.sig`；如果只覆盖归档而保留旧索引/签名，用户会验签失败——发布目录请整体重建或保持一致。`release --force --archive` 会重新打包并原子替换同名发布归档（确定性内容不变）；`--archive-name` 改成新名字时旧 ZIP 不会被自动删除，需手动清理。
- **密钥轮换**：生成新 key 对（新 `keys/`），重新 `release --with-index` 并发布新公钥指纹；旧归档需要旧公钥验证，保留旧公钥或重新签名。

**English:** Generate an Ed25519 key pair with `rmtool pack keygen --out DIR` (needs `cryptography`), publish `ed25519.pub` and its sha256 fingerprint for pinning, and never commit `ed25519.key`. `release --report-only` reviews check/audit/inspect/locale/deps without writing. `release --with-index --key … --pub … --out dist` packs and verifies the archive, writes `release.json`/`RELEASE.md`, builds `index.json`, and signs the exact index bytes into `index.json.sig`. `release --archive` additionally builds the deterministic `<out>/<id>-<version>-release.zip` (this run's artifacts + sorted `SHA256SUMS`; fixed timestamps/modes/order/`ZIP_STORED`; bundle sha256/size in `release.json.bundle`; `--force` to overwrite; rejected with `--report-only`; never includes keys/secrets/stale or outside files); `release --verify-archive FILE [--json]` verifies such a bundle read-only without a Relink checkout (SHA256SUMS + safe flat entries + cross-file consistency; exit 0/1/2; optional `MOD_DIR` cross-checks id/version) but does not verify Ed25519 signatures — `SHA256SUMS` is an integrity manifest, so use a pinned public key with `pack verify --ed25519-pub` / `install --index-sig --pub` for authenticity. `index DIR` rebuilds/signs an existing archive directory (`--force` to overwrite; `--pub` verifies archive signatures; `--sign-key` signs the index). `install INDEX ID` validates index/id/filename/sha256/signatures, supports `--dry-run` (no writes), `--index-sig` + `--pub` (verify index signature before parsing), refuses existing targets without `--force`, checks the installed target with `rmod_check`, and reports `ok = installed && verified && check_ok`. Without `--pub` the archive signature is not independently verified (sha256 is still checked). Ed25519 (`--pub`/`--ed25519-pub`) and legacy HMAC (`--key`) are not interchangeable.

---

## 7. 作者 CI：给模组仓库生成 GitHub Actions · Author CI

**目标 / Goal：** 让模组仓库在 Linux + Windows 上自动跑 `rmod_check` / `rmod_audit` / `rmod_pack pack+verify` 并上传 `.rmod`，**不依赖本工具仓库或任何 secret**。

### 7.1 仓库根目录就是模组（root 布局）

> 下面的 `git init/add/commit` 只在临时目录 `.work/tutorial/ci-demo` 里创建演示仓库，用于验证生成的 workflow；你的真实模组仓库照做后 `push` 到 GitHub 即可。**不要**在本工具仓库里执行这些命令。

```sh
mkdir -p .work/tutorial/ci-demo
cp -r .work/tutorial/rmtool-out/workshop-kit-localized/. .work/tutorial/ci-demo/
(cd .work/tutorial/ci-demo && git init -q && git config user.email tutorial@example.invalid \
  && git config user.name "Tutorial Author" && git add -A && git commit -qm "Initial mod: workshop-kit-localized")

# 先看生成内容，不写文件
python3 -B -m rmtool ci init .work/tutorial/ci-demo --relink-ref master --dry-run | head -35
# 写入 .github/workflows/rm-mod.yml
python3 -B -m rmtool ci init .work/tutorial/ci-demo --relink-ref master
```

```text
created .work/tutorial/ci-demo/.github/workflows/rm-mod.yml
  mod path: . (relative to the repository root)
  Relink ref: master (public MHGUXX-Relink SDK)
Next steps:
  1. Review the workflow and commit it: git add ".work/tutorial/ci-demo/.github/workflows/rm-mod.yml"
  2. Push to GitHub: Actions runs check + audit + pack + verify on ubuntu-latest and windows-latest, then uploads rm-mod-<os> artifacts.
  3. Download the archives from the workflow run (dist/*.rmod -> rm-mod-ubuntu-latest / rm-mod-windows-latest).
  4. Optional signing: rerun with --sign and add GitHub Secrets RM_SIGNING_KEY_B64 / RM_PUBLIC_KEY_B64 (see AUTHORING §签名、CI 签名与信任锚/密钥轮换; never commit the private key).
```

`ci init` 会自己找到 git 仓库根并判断模组相对路径。之后按提示提交并推送（演示仓库不推送）：

```sh
git -C .work/tutorial/ci-demo add .github/workflows/rm-mod.yml
git -C .work/tutorial/ci-demo commit -qm "Add RM mod CI"
# 在你的真实仓库：git push，然后打开 GitHub Actions → RM mod checks
```

生成的 `.github/workflows/rm-mod.yml`（`--dry-run` 会完整打印）包含：

- 触发：`push`、`pull_request`、`workflow_dispatch`；`permissions: contents: read`。
- 矩阵：`ubuntu-latest` + `windows-latest`，`fail-fast: false`，`timeout-minutes: 15`，`PYTHONUTF8: "1"`。
- 步骤：checkout → setup-python 3.12 → 克隆公开 `https://github.com/MHRelink/MHGUXX-Relink.git`（`--relink-ref`，默认 `master`；分支/tag 用 `git clone --branch`，commit SHA 自动回退到 `git init` + `fetch` + `checkout FETCH_HEAD`）→ 准备模组 → `rmod_check.py` → `rmod_audit.py` → `rmod_pack.py pack` → 注释的可选签名步骤 → `rmod_pack.py verify` → `upload-artifact`（`rm-mod-ubuntu-latest` / `rm-mod-windows-latest`，来自 `dist/*.rmod`）。
- **root 布局暂存**：当 `MOD_PATH` 是 `.`（模组在仓库根）时，工作流先用 `git archive HEAD` 把已跟踪文件解到 `.rm-ci/<mod-id>`，并剔除 `.git/.github/.gitignore/.gitattributes/.gitmodules/.rm-ci/dist`（`tar` 不可用时回退 `git ls-files` + `cp`），再交给 SDK 工具。这样 `rmod_check` 看到的目录名等于模组 ID，归档也不会夹带仓库/CI 杂项。**root 布局会打包仓库里所有已跟踪文件（除上述剔除项）**——文档/脚本/测试等若不需要随模组发布，请放到子目录布局或另建发布分支。
- **`runner.temp` 只在 step 级 `env`**（`RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"`）；job 级会令 GitHub 拒绝整个工作流。
- 工作流不依赖本工具仓库；默认不需要 secret。`--sign` 追加 **可执行 Ed25519 签名/验签**：在仓库 Settings → Secrets and variables → Actions 配置 `RM_SIGNING_KEY_B64`（base64 的 Ed25519 私钥 PEM，单行）与 `RM_PUBLIC_KEY_B64`（base64 公钥 PEM）；两 secret 都在 → 安装 `cryptography`、在 `$RUNNER_TEMP` 临时解码并 `rmod_pack pack --ed25519-key` / `verify --ed25519-pub`、用后删除临时密钥并上传签名 `.rmod`；都缺失 → `::warning::` 回落未签名；只设一个 → `::error::` 失败（fork PR 拿不到 secrets，故走 warning 回落）。`pull_request_target` 不使用。密钥生成/归档、公钥 SHA-256 指纹信任锚与双公布窗口轮换/泄露吊销流程见 `AUTHORING.md`「签名、CI 签名与信任锚/密钥轮换」及 `evidence/2026-12-30-ci-signing-trust.md`；JSON payload 含 `sign`/`secrets`。`--force` 覆盖已有 workflow，否则已存在时退出码 2。
- **真实 GitHub Actions 带 secrets 的三态已实跑**（临时作者仓库，已删）：无 secret→`::warning`+未签名成功、单 secret（仅私钥/仅公钥）→`::error` 失败、双 secret→签名+`verify --ed25519-pub` 通过（`evidence/2026-12-30-ci-signing-real-actions.md`）；密钥轮换/吊销演练与自动化 `ci keys`/`ci secrets` 流程也已实跑（`evidence/2026-12-30-ci-signing-key-rotation.md`、`evidence/2026-12-30-ci-secrets-automation.md`）。fork PR 无 secrets 的降级与 Environment 保护仍按文档/条件表达式推导，未单独实跑。

### 7.2 模组在仓库子目录（subdir 布局）

模组放在 `mods/<id>/` 之类子目录时，在仓库内运行 `ci init` 指向模组目录即可，工作流直接使用相对路径，无需暂存：

```sh
mkdir -p .work/tutorial/ci-demo-sub/mods
cp -r .work/tutorial/rmtool-out/workshop-kit-localized .work/tutorial/ci-demo-sub/mods/
(cd .work/tutorial/ci-demo-sub && git init -q && git config user.email tutorial@example.invalid \
  && git config user.name "Tutorial Author" && git add -A && git commit -qm "Add mod under mods/")
python3 -B -m rmtool ci init .work/tutorial/ci-demo-sub/mods/workshop-kit-localized --relink-ref master --json
```

生成的 workflow 里 `MOD_PATH: "mods/workshop-kit-localized"`，`Prepare mod` 直接把相对路径写入 `.rm-ci/mod-path`；`--json` 的 `mod_path` 为 `mods/workshop-kit-localized`、`path` 为仓库根的 `.github/workflows/rm-mod.yml`（workflow 全文在 `workflow` 字段）。

### 7.3 不在 git 仓库里 / 自定义路径

`MOD_DIR` 不在 git 仓库内时需要显式 `--mod-path REL` 与 `--out PATH`；此时相对 `--out` 相对 `MOD_DIR` 解析（repo 内则相对仓库根解析），建议用绝对路径或 `rm-mod.yml` 这类简单相对名：

```sh
cp -r .work/tutorial/rmtool-out/workshop-kit-localized .work/tutorial/ci-nogit
python3 -B -m rmtool ci init .work/tutorial/ci-nogit --dry-run          # 报错：not inside a git repository…
python3 -B -m rmtool ci init .work/tutorial/ci-nogit --mod-path . --out rm-mod.yml --dry-run --json
```

`--relink-ref` 接受分支、tag 或 commit SHA（实测 `--relink-ref 1c104d17` 生成 `RELINK_REF: "1c104d17"`，`--force` 可改回 `master`）。`--dry-run` 只打印/返回 YAML，不写文件；重复运行需 `--force`（实测无 `--force` 退出码 2）。`--json` 返回 `{ok, mod_path, relink_ref, path, written, workflow}` 等字段。

### 7.4 可选签名步骤（默认注释）与验证边界

- 工作流默认**不签名**：签名步骤全部是注释，不引用任何 secret。需要签名的作者按注释操作：本地 `keygen` → 把 `keys/ed25519.pub` 提交到仓库（**不要提交 `ed25519.key`**）→ 把私钥 PEM 存进仓库 secret `RM_SIGNING_KEY` → 取消注释 "Install signing dependency (optional, Ed25519)" 与 "Sign archive (optional, Ed25519)" 两个步骤，并在 "Verify archive" 命令加上 `--ed25519-pub keys/ed25519.pub`。这属于**可选、需自行验证**的改动；不启用时归档未签名。
- **真实 GitHub Actions 验证**：本仓库的 [evidence/2026-12-30-m4-distribution-ci.md](evidence/2026-12-30-m4-distribution-ci.md) 记录了生成的工作流在真实 GitHub Actions（临时仓库，已删）上通过：root 布局、子目录布局、含空格/Unicode 路径、commit SHA ref、`workflow_dispatch`、强制 `git ls-files` 回退，`ubuntu-latest` + `windows-latest` 全部成功，上传归档仅含 mod 文件（不含 `.git/.rm-ci/dist/.github`）。**本次教程验证只重新生成了 YAML 并做了本地检查（root/subdir/dry-run/--force/`--mod-path`），没有重新运行真实 GitHub Actions。** 未真实测试：git submodule、超过 8MiB/大仓库、PR 触发、Relink tag；第一次运行前请在 `Actions` 页确认 YAML 可解析。
- 工作流很轻量：只依赖公开的 `MHGUXX-Relink` 与 PyPI 的 `cryptography`（仅取消注释签名步骤时才安装）。它不运行 Workbench、Ports 构建或游戏内测试；这些仍需本地/人工验证。

### 7.5 自动配置 CI 签名密钥与 secrets（`ci keys` / `ci secrets`）

> 需要 Python `cryptography`（`ci keys` 与 `ci secrets set` 校验密钥对）和已登录、对目标仓库有 secrets 读写权限的 `gh`；`--dry-run` 不需要 `gh`。**不要把 `ed25519.key` 或 `*.key.b64` 提交到仓库**；临时测试仓库与密钥用完即删。下面命令在真实临时仓库 `OWNER/rm-ci-secrets-test`（已删除）上实测，`OWNER/REPO` 换成你的仓库即可。

```sh
# 1) 生成 Ed25519 密钥对：ed25519.key/.pub + 单行 base64 的 ed25519.key.b64/.pub.b64
#    输出含公钥 SHA-256 指纹与下一步；私钥 PEM/base64 不会打印；已存在需 --force
python3 -B -m rmtool ci keys --out .work/tutorial/ci-keys
# 2) 干跑：只校验本地参数/密钥对并打印将执行的 gh 命令，不调用 gh、不改仓库
python3 -B -m rmtool ci secrets --repo OWNER/REPO --key-dir .work/tutorial/ci-keys --dry-run
# 3) 设置：先校验密钥对配套，再把两个 base64 值经 stdin 传给 gh secret set，
#    最后用 gh secret list 校验两个名字都存在（值从不打印、不进 argv）
python3 -B -m rmtool ci secrets --repo OWNER/REPO --key-dir .work/tutorial/ci-keys
# 4) 查看状态：只列哪些 secret 存在/更新时间（不读取值）
python3 -B -m rmtool ci secrets --repo OWNER/REPO --status
# 5) 轮换：新目录生成新密钥，再运行同一条 set 命令同时更新两个 secret
python3 -B -m rmtool ci keys --out .work/tutorial/ci-keys2
python3 -B -m rmtool ci secrets --repo OWNER/REPO --key-dir .work/tutorial/ci-keys2
# 6) 吊销：删除两个 secrets（旧签名/旧归档仍有效；需另行公告旧指纹退役）
python3 -B -m rmtool ci secrets --repo OWNER/REPO --revoke
```

本次真实运行的关键输出（临时密钥 K1/K2 与仓库已删除，指纹仅作记录）：

```text
$ python3 -B -m rmtool ci keys --out .work/tmp/real-secrets/keys --json
{"ok": true, "mode": "keys", "fingerprint": "e3ec23c9dbbbbab1a6fb100e8ea029edd85c7a6cab1e7c962d4dba7eb31aaec8", ...}

$ python3 -B -m rmtool ci secrets --repo OWNER/rm-ci-secrets-test --key-dir .work/tmp/real-secrets/keys --json
{"ok": true, "action": "set", "set": ["RM_SIGNING_KEY_B64", "RM_PUBLIC_KEY_B64"], "verified": true,
 "state": "configured", "present": ["RM_SIGNING_KEY_B64", "RM_PUBLIC_KEY_B64"], "missing": [], ...}

$ python3 -B -m rmtool ci secrets --repo OWNER/rm-ci-secrets-test --status
repository: OWNER/rm-ci-secrets-test
  RM_SIGNING_KEY_B64: present (updated 2026-12-30T13:23:47Z)
  RM_PUBLIC_KEY_B64: present (updated 2026-12-30T13:23:48Z)
  signing state: configured (both secrets are set; signed workflow runs sign and verify archives)

$ python3 -B -m rmtool ci secrets --repo OWNER/rm-ci-secrets-test --key-dir .work/tmp/real-secrets/keys2 --json
{"ok": true, "action": "set", "fingerprint": "ab7fc53a653f4d5b55ea045d6267a34c21690316404e888861bbb7f4cd0e1865",
 "set": ["RM_SIGNING_KEY_B64", "RM_PUBLIC_KEY_B64"], "verified": true, "state": "configured", ...}

$ python3 -B -m rmtool ci secrets --repo OWNER/rm-ci-secrets-test --revoke --json
{"ok": true, "action": "revoke", "deleted": ["RM_SIGNING_KEY_B64", "RM_PUBLIC_KEY_B64"], "failed": [],
 "already_absent": [], "verified": true, "state": "absent", "present": [], "warnings": ["existing signatures ... remain valid ..."], ...}
```

- 真实 Actions 结果：设置 K1 后 push 的 run `52759141324` 两 OS success，下载的 `.rmod` 用 `ci keys` 生成的 `ed25519.pub` 本地 `verify --ed25519-pub` 通过（zip 内含 `rmod.pack.sig`）；轮换到 K2 后 run `52759387298` 用 K2 公钥验签通过、用 K1 公钥验签 `ed25519 signature mismatch`，而 K1 签的旧归档仍用 K1 公钥验证通过；`--revoke` 后 run `52759601300` 两 OS success、日志 `##[warning]Neither RM_SIGNING_KEY_B64 nor RM_PUBLIC_KEY_B64 is set...`、产物无 `rmod.pack.sig`。设 secret 之前触发的 run `52759043481` 走未签名回落（warning+success）。完整记录见 [`evidence/2026-12-30-ci-secrets-automation.md`](evidence/2026-12-30-ci-secrets-automation.md)。
- 行为与边界：`set`/`revoke`/`status` 也可写成位置参数（`ci secrets set|status|revoke`）；`--no-verify` 跳过设置后的 `gh secret list` 校验；`--json` 字段与退出码（0 成功 / 1 `gh` 操作或校验失败含部分成功 / 2 致命）见 `AUTHORING.md` 与 `ci secrets --help`。不配套的密钥对在调用 `gh` 前被拒绝；`gh` 无原子多 secret 更新，两次 `set` 之间的窗口内启动的 run 会在验签步骤 fail-fast；`ci secrets` 只管理仓库级 secrets（不支持 Environment/GHES host）；手动 `pack keygen` + `gh secret set` 流程仍有效。

**English:** Run `rmtool ci init [MOD_DIR] [--relink-ref REF] [--dry-run] [--force] [--json]` inside the mod's git repository (or pass `--mod-path`/`--out` outside git). It writes `.github/workflows/rm-mod.yml`: Linux + Windows matrix, public `MHGUXX-Relink` clone (branch/tag/commit SHA), root-layout staging via `git archive` (fallback `git ls-files`, pruning repo/CI junk), `rmod_check`, `rmod_audit`, `rmod_pack pack+verify`, and `.rmod` artifact upload. No dependency on this tool repo or secrets; signing steps are commented examples using `RM_SIGNING_KEY` and `cryptography`. The generated workflow was verified on real GitHub Actions for root/subdir/Unicode/SHA/`workflow_dispatch`/`git ls-files` fallback (see evidence); this tutorial run only regenerated the YAML and did not rerun Actions. For signed workflows, `rmtool ci keys --out DIR` generates the Ed25519 pair + single-line base64 secret files (prints the public-key SHA-256 fingerprint, never private material), and `rmtool ci secrets --repo OWNER/REPO --key-dir DIR [--dry-run] [--no-verify] [--json]` validates the matching pair, sets both secrets through `gh` with base64 piped via stdin, and verifies them with `gh secret list`; `--status` lists configured secret names (never values) and `--revoke` deletes both (existing signatures stay valid; retire the old fingerprint). The manual `gh secret set` commands remain supported. Real-Actions validation with `ci keys`/`ci secrets` (set, rotate, revoke) is recorded in `docs/evidence/2026-12-30-ci-secrets-automation.md`; fork PR / Environment behavior remains documentation-derived.

---

## 8. 游戏内冒烟清单 · In-game smoke checklist

**目标 / Goal：** 在真实 MHGU 1.4.0 里确认模组能加载、内容出现、没有冲突/崩溃；静态检查不能替代这一步。

> 本教程的验证环境**没有运行游戏**（也没有游戏数据）；以下是 `release` 报告与 `RELEASE.md` 内置的 6 项人工清单，加上安装/回滚操作步骤。真实游戏行为、Android、存档兼容性仍需你亲自验证。

1. **备份存档**：复制你的 MHGU 存档（3DS/模拟器/Android 各自位置）到安全位置；`rmtool` 不会触碰存档，但内容注册/原生补丁可能影响存档兼容。
2. **关闭游戏**，把归档安装到 `<game>/runtime_mods/`：用第 6 步的 `rmtool install .work/tutorial/dist/index.json workshop-kit-localized --dest <game>/runtime_mods --pub … --index-sig …`（真实游戏目录），或解压 `.rmod` 后把 `workshop-kit-localized/` 目录放进去；离线/手动安装同理。确认目录名 = 模组 ID。
3. （可选）`enabled.txt`：不写也能加载（Relink 自动启用新放入的模组）；需要固定顺序或临时禁用时，复制 `examples/enabled.txt.example` 为 `<game>/runtime_mods/enabled.txt` 并按实际模组名修改；例如 `# off: workshop-kit` 禁用、`demo-settings` 先行。改完可用 `rmtool load-plan <game>/runtime_mods` 预演（不会改游戏目录以外的文件）。
4. **启动游戏**，打开 **F1 模组菜单/冲突页**：确认模组已加载、没有冲突/加载顺序问题；如显示依赖/版本/冲突错误，对照 `log.txt` 与第 10 步排查。
5. **短冒烟**：进入一次任务/狩猎，确认内容符合预期（例如工坊物品/防具/武器在对应列表出现、数值/等级正确、可装备或购买）；不要只看“能进游戏”。对内容模组还要检查内容批次没有被宿主拒绝（`mhgu.finalize()` 失败会整批拒绝）。
6. **退出并检查 `log.txt`**（游戏根目录）：查看 `[rm]` 行的加载/注册/错误信息；`rmod_check`/`audit` 没报的问题可能在这里暴露。**Native 模组崩溃时进程以退出码 25 结束**；WASM/Lua 顶层错误通常也会在日志/F1 中显示。把日志尾部与复现步骤留给作者/用户。
7. **回滚**：关闭游戏，移除/重命名 `runtime_mods/<id>`（或在 `enabled.txt` 加 `# off: <id>`）；如改了 `enabled.txt` 记得恢复；存档有问题时用第 1 步的备份恢复。Workbench 的 Run 页覆盖安装会把旧版保留在 `<game>/.rmworkbench-install-*/previous/<id>/`，日志给出具体路径。
8. **发布**：把归档、sha256、公钥（与指纹）、`RELEASE.md` 一起发布；用户安装前可先 `rmtool install --dry-run --pub … --index-sig …` 预检，再实际安装并用 `check` 复检。

**English:** Back up saves; close the game; install the archive into `<game>/runtime_mods/<id>` (via `install`, or extract manually); optionally use `enabled.txt`; launch and check the F1 mod/conflict page; run a short in-game smoke test; exit and inspect `log.txt` (native crashes exit with code 25); roll back by removing/disabling the folder and restoring saves; publish archive + sha256 + pinned public key + `RELEASE.md`. These steps require the real game and were not executed by this tutorial's validation.

---

## 9. Ports 工具链快速开始 · Monster-Ports quickstart

**目标 / Goal：** 用统一入口 `rmtool ports` 体检 Monster-Ports 检出、校验 registry，并在**不执行构建、不写输出**的前提下预检 `build`/`menu`/`map-port` 参数。

> 需要本地 `MHGUXX-Monster-Ports` 检出（`--ports "$PORTS"` 或 `MHGUXX_MONSTER_PORTS`）；本步骤的 `--dry-run` 只读取 Monster-Ports 检出与路径，不运行 `build_port.py`/`build_menu.py`/`map_port.py`，也不创建 `--out`。**真实构建**还需要 `04_assets` 资源、MinGW-w64 GCC、Android NDK（以及游戏数据/ARC）；本次验证**没有运行真实构建**。Monster-Ports 仓库：`https://github.com/MHRelink/MHGUXX-Monster-Ports`（以 README 链接为准）。

```sh
PORTS=/path/to/MHGUXX-Monster-Ports
CC=x86_64-w64-mingw32-gcc           # MinGW-w64 x86_64 GCC 路径或命令 / path or command
NDK=/path/to/android-ndk            # Android NDK 根目录（如 r27c）/ NDK root
TUT="$PWD/.work/tutorial"           # 本教程的临时目录 / scratch area
mkdir -p "$TUT/ports-assets"        # 占位 assets 父目录（真实用 04_assets 的父目录）

# 1) 只读体检：必备脚本、ports/*/port.json、可选工具链/NDK/Relink 头文件
python3 -B -m rmtool --ports "$PORTS" --relink "$RELINK" ports doctor
python3 -B -m rmtool --ports "$PORTS" --relink "$RELINK" ports doctor --json

# 2) registry 校验（包装 tools/registry.py check；--json 保留原退出码并汇总）
python3 -B -m rmtool --ports "$PORTS" --relink "$RELINK" ports check --json
```

`ports doctor`（本次验证输出；你的机器上可选工具链/NDK 缺失时对应行会是 `[WARN]`/`[MISS]`）：

```text
Monster-Ports: …/MHGUXX-Monster-Ports
[OK  ] tools/registry.py: found: tools/registry.py
[OK  ] tools/build_port.py: found: tools/build_port.py
[OK  ] tools/build_menu.py: found: tools/build_menu.py
[OK  ] tools/map_port.py: found: tools/map_port.py
[OK  ] ports/: found directory: ports/
[OK  ] ports/*/port.json: 6 module(s): anjanath-lab, azure-rathalos, molten-tigrex, pink-rathian, stygian-zinogre, sunbreak-lunagaron
[OK  ] optional tools: all 7 optional tool(s) present: quest, fourth-gen, pub-quests, arc-tool, texwrite, tower-icons, source-check
[OK  ] python: Python 3.14.10
[OK  ] git: git version 2.56.1 (/usr/bin/git)
[OK  ] cc: x86_64 MinGW-w64 GCC: /usr/bin/x86_64-w64-mingw32-gcc (target x86_64-w64-mingw32)
[OK  ] make: GNU Make 4.4.1 (/usr/bin/make)
[OK  ] ndk: /opt/android-ndk (host clang: /opt/android-ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/clang)
[OK  ] relink: found: …/MHGUXX-Relink
[OK  ] relink header: found: …/MHGUXX-Relink/runtime/mod_native.h
ports doctor: OK
```

`ports check --json` 实测 `ok: true`、`returncode: 0`、`summary: {modules: 6, active_hunts: 6}`、`errors: null`、`warnings: null`。`ports doctor` 退出码：0 通过（可有 warning）、1 必备项缺失、2 致命（无检出/参数错误）；`ports check` 保留 `registry.py` 的退出码与输出（`--json` 包装为 `stdout`/`stderr`/`summary`/`returncode`）。

**预检（`--dry-run`）**：只校验参数、路径、范围、输出是否可用，成功时打印 `would run …`（**不会**创建 `--out`，也不会执行脚本）。注意 `build`/`menu`/`map-port` 的相对路径是相对 **Monster-Ports 检出根目录**解析的（因为真实脚本以该目录为 cwd），预检也按同一规则；本教程统一用绝对路径。

```sh
# 3) build 预检：模块 recipe、--root/--sdk/--cc/--ndk 目录、--out 可用性
python3 -B -m rmtool --ports "$PORTS" --relink "$RELINK" ports build --dry-run pink-rathian \
  --root "$TUT/ports-assets" --sdk "$RELINK/runtime" --cc "$CC" --ndk "$NDK" \
  --out "$TUT/ports-out/pink-rathian"

# 4) menu 预检：--sdk/--cc/--ndk/--out 必填；--zip/--notes 成对；notes 为存在的非空 UTF-8 .txt/.md
python3 -B -m rmtool --ports "$PORTS" --relink "$RELINK" ports menu --dry-run \
  --sdk "$RELINK/runtime" --cc "$CC" --ndk "$NDK" --out "$TUT/ports-out/menu"
```

```text
dry-run: ports build (validation only; nothing written)
Monster-Ports: …/MHGUXX-Monster-Ports
cwd: …/MHGUXX-Monster-Ports
target: pink-rathian
issues: none
validation: OK
would run (cwd …): /usr/bin/python3 -B …/tools/build_port.py pink-rathian --root …/.work/tutorial/ports-assets --sdk …/MHGUXX-Relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /opt/android-ndk --out …/.work/tutorial/ports-out/pink-rathian
```

`menu` 同样输出 `dry-run: ports menu (validation only; nothing written)`、`target: runtime_mods/hunt-collections`、`validation: OK` 与 `would run …/build_menu.py --sdk … --cc … --ndk … --out …`。两次预检后 `$TUT/ports-out` 均**不存在**（未写任何文件）。

**`map-port` 预检**：要求 `--source` 是一个**已构建的** `runtime_mods/<name>` 目录（含 `mod.ini` + `content.json`，与唯一 Hub quest/species 匹配），`--template` 是本地存在的 `qNNNNNNN.arc` 文件；`--quest` 10,000,000–99,999,999、`--species` 1–4095、`--map` 1–27 或 101–127；`--out` 必须是新路径且不在 `--source` 内。预检只检查存在性/名称/范围/内容 JSON，不解析 ARC 内容、不验证真实资源。

```sh
# 5) map-port 预检（用最小占位文件验证参数/路径/范围；真实使用时换成你的已构建模组与原版 ARC）
python3 -B -m rmtool --ports "$PORTS" --relink "$RELINK" ports map-port --dry-run \
  --source "$TUT/ports-fixtures/runtime_mods/demo-hunt" \
  --template "$TUT/ports-fixtures/q0011210.arc" \
  --quest 12000257 --species 257 --map 23 --out "$TUT/ports-out/map"
```

占位环境的准备（真实使用时**不需要**这一步，改为指向你的 `runtime_mods/<port>` 与 `qNNNNNNN.arc`）：

```sh
mkdir -p "$TUT/ports-fixtures/runtime_mods/demo-hunt"
printf '[mod]\nid = demo-hunt\ngame = 1.4.0\n' > "$TUT/ports-fixtures/runtime_mods/demo-hunt/mod.ini"
printf '{"quests":[{"quest_id":12000257,"required_species":257,"category":"hub"}],"monsters":[{"id":257}]}\n' \
  > "$TUT/ports-fixtures/runtime_mods/demo-hunt/content.json"
printf 'ARC\0placeholder-for-dry-run' > "$TUT/ports-fixtures/q0011210.arc"
```

`map-port` 成功时输出 `target: quest=12000257 species=257 map=23`、`issues: none`、`validation: OK`、`would run …/map_port.py --source … --template … --quest 12000257 --species 257 --map 23 --out …`，`$TUT/ports-out` 仍不存在。若 `--source`/`--template` 不存在（例如直接照抄占位路径），会列出两条 `[ERROR] source-not-found`/`template-not-found` 并以退出码 2 结束：

```text
errors:
  [ERROR] source-not-found: --source directory not found: runtime_mods/pink-rathian (…); map_port.py expects a built runtime_mods/<module> directory (mod.ini, content.json, romfs/)
  [ERROR] template-not-found: --template archive not found: /abs/q0011210.arc (…); map_port.py reads the donor ARC from disk (relative paths resolve against the Monster-Ports checkout root; pass an absolute path if unsure)
validation: FAILED (2 error(s))
```

其他入口：`ports list [--json]`、`ports render --out FILE`、`ports info`、`ports run TOOL …`（透传其他 Monster-Ports 工具）；真实构建时去掉 `--dry-run` 并补齐 `--root`/`--cc`/`--ndk`/`--out`（以及 `menu` 的 `--zip`/`--notes` 成对参数）——真实构建会写输出并需要本机资源/工具链，本次验证**未运行**。Workbench 的**移植工具**页提供同样的 registry 列表、Check/Render 与 Build/Menu/Map-port 表单（`Fill` 填命令、`Validate` 调 `--dry-run` 预检、`Run` 真正执行；`Run` 需本机资源与工具链）。

**English:** With a `MHGUXX-Monster-Ports` checkout, run `ports doctor` (read-only health check; 0 with warnings / 1 missing required / 2 fatal) and `ports check --json` (wraps `registry.py check`, keeps its exit code). `ports build|menu|map-port --dry-run` preflight arguments, files and ranges and print `would run …` without executing the scripts or creating `--out`. `map-port` requires a built `runtime_mods/<name>` source and a local `qNNNNNNN.arc` template; relative paths resolve against the Monster-Ports root (use absolute paths). Real builds (without `--dry-run`) need 04_assets, MinGW-w64, NDK and game assets and were not run in this validation.

---

## 10. 故障排查 · Troubleshooting

| 症状 / Symptom | 可能原因 / Likely cause | 处理 / Fix |
| --- | --- | --- |
| `找不到 MHGUXX-Relink 检出` / `doctor` 的 `relink/checkout` 报错 | 未传 `--relink`、`MHGUXX_RELINK` 未设、cwd 不在检出内且无同级 `MHGUXX-Relink` | `--relink /path/to/MHGUXX-Relink`；确认存在 `sdk/runtime-mod/rmod_check.py`；`rmtool doctor` 复查 |
| `--ports`/`ports doctor` 报找不到检出 | 同上，针对 Monster-Ports | `--ports /path/to/MHGUXX-Monster-Ports` 或 `MHGUXX_MONSTER_PORTS`；`ports doctor --json` 看 `missing` |
| `content batch` 返回 `{"ok": false, "error": "entries[0]: unknown field(s): …"}` | JSON 字段拼写/多余字段/重复 JSON 字段 | 对照第 2 步字段表；`error` 指向 `entries[i]`；输入错误退出码 2 |
| `--rarity out of range 1..11` / `--kire-type out of range 0..163` / `--kire-level out of range 0..12` / `--defense out of range 0..255` | 批量模式原生上限 | 改值到范围内（`kire_type` 常见 133/134/135，`kire_level` 4..12）；或改用 `content new` 后自行承担原生注册风险 |
| `armor series <id> must share model_id, price, defense and shop` | 同 `id` 不同 `part` 的防具字段不一致 | 同系列各部位共用这四项（`defense` 整组相同、`shop` 相同）；或拆成不同 `id` |
| `armor defense must be non-decreasing` / 超过 21 级 | 防具等级防御递减/过多 | 防御数组非递减且 ≤21 级、每级 ≤255 |
| `duplicate item ID …` / `duplicate content_key …` | 同类型 ID 或内容键重复 | 改 `id`/`content_key`；默认键含 `mod_id`，不同 `type` 可复用 ID |
| `destination already exists: …` | 目标 `DIR/<mod_id>` 已存在 | 删除旧目录，或换 `mod_id`/`--out`；`content batch` 不覆盖 |
| `rmod_check` 报 `unknown event` / `unknown F1 page` / `duplicate setting id` 等 | Lua 事件/页面/设置/API 与 SDK 不一致 | `rmtool explain --check MOD`（`bad-lua`）；`rmtool catalog --json` / `rmtool api <name>` 查合法名称 |
| `rm.* is not a known rm.* API`（warning） | API 拼写错误/新 API/动态调用 | `explain --check`（`lua-unknown-api`/`bad-lua`）；`rmtool api` 核对；真实日志验证 |
| `mod.ini: id 'x' does not match folder name 'y'` | 目录名与 `[mod] id` 不一致 | 改成一致（均 `[A-Za-z0-9._-]{1,48}`）；`explain bad-id` |
| `mod.ini: invalid version 'abc'` | 版本号非法 | 用 `1.0.0` 这类 `MAJOR.MINOR.PATCH`（解析器也接受 `1.0`/`1` 短形式，但建议三段）；`explain bad-version` |
| `mod.ini: … game/api/kind/…` 或 `mod.ini: line N` | manifest 缺字段/非法值/未知 section/写法错误 | `explain --check`（`bad-manifest`/`bad-game`/`bad-api`/`bad-kind`/`bad-section`/`bad-entry`）；按行号修 `mod.ini` |
| `locales/…: missing expected language` / `empty value` / `duplicate key` / `unknown language` | 本地化结构问题 | `rmtool locale report MOD`；`locale fill MOD --to … --write [--create] [--replace-empty]`；`explain --check` 的 `locale` 主题只覆盖 `rmod_check` 报出的问题（空值/重复请以 `locale report` 为准） |
| `locale fill` 没有创建 `ja.ini` / 没写文件 | 缺 `--to ja --create` 或缺 `--write` | 预览默认不写；`--to ja --create` 才建缺失语言；`--write` 才落盘 |
| `load-plan` 输出 `[failed]` / `! …: required … missing` / `version-mismatch` / `conflict` | 依赖缺失/被禁用/版本不满足/冲突/环 | 看 `deps MOD`、`load-plan --json`；把依赖放到同级 `runtime_mods` 目录；修版本范围/冲突/环；`explain deps` |
| `check --json` 的 `hints` 为空但 `explain` 有主题 | 仅 warning 或无匹配 | `explain --check MOD`；无匹配时 `explain --list` 或贴原文给 `explain "<text>"` |
| `audit` 报 `risk: high` / release 的 `[WARN] audit: risk=high` | 内容模组捆绑的 `lib/content.lua`/`lib/mhgu.lua` 命中了 guest/patch/insn；或你的代码确实用了 hooks/events/UI | 非阻断：`explain audit-risk`；`audit --json` 看 `hits` 的 `file:line` 自己复核；发布前做第 8 步冒烟 |
| `release` 报 `--with-index requires pack mode…` | 同时给了 `--report-only --with-index` | 去掉 `--report-only`，或先只读评审再单独打包 |
| `release` 报 `--pub requires --key: …` | 只给 `--pub` 没给私钥 | 同时给 `--key PRIVATE.pem --pub PUBLIC.pem`；只验签用 `pack verify`/`install --pub` |
| `release` 报 `--report-only` 仍想生成归档/索引 | `--report-only` 不写任何文件 | 去掉 `--report-only`；或单独 `index` |
| `release`/`index` 报 `output already exists` 或 `archive/reports exist` | 已有归档/报告/索引/签名 | 确认后加 `--force`（会覆盖并清理旧 `index.json.sig`） |
| `release` 的 `index` 失败（`ok: false`、exit 1）但归档仍在 | `--out` 目录混入不匹配公钥/未签名的其他归档，上游跳过 | 让 `--out` 只放本次发布产物；或 `rmtool index DIR --pub …` 逐项检查；看 `errors`/`index` |
| `index`/`install` 报 `could not run` / 需要 Relink | 未定位 Relink 检出（两者都要调上游 `rmod_pack.py`） | 传 `--relink` 或设 `MHGUXX_RELINK`；`rmtool doctor` 复查 |
| `pack keygen`/签名失败，提示缺少 `cryptography` | 未安装或环境不对 | `python3 -m pip install cryptography`；`explain pack`；未签名 `pack`/`release` 不需要它 |
| `signature mismatch` / `index signature mismatch` | 公钥不配套、归档被改、索引被改、签名与验证方式混用（Ed25519 vs HMAC） | 用同一对 `key`/`pub`；`--pub` 验 Ed25519（HMAC 用 `--key`）；重新生成签名；核对公钥指纹（pin） |
| `install` 报 `target already exists`（exit 1） | 目标目录已有同名模组 | 换 `--dest`、先移除/备份旧目录，或确认后 `--force` |
| `install --index-sig` 报 `--index-sig requires --pub`（exit 2） | 只给签名文件没给公钥 | 同时给 `--pub PUBLIC.pem`（与签索引的私钥配套） |
| `install` 警告 `signature not independently verified` | 归档有签名但未给 `--pub` | 加 `--pub PUBLIC.pem` 做独立验签 |
| `ci init` 报 `not inside a git repository` | 模组目录不在 git 仓库内 | 在仓库内运行；或给 `--mod-path REL --out PATH`（相对 `--out` 相对 `MOD_DIR`） |
| `ci init` 报 `workflow already exists` | 已有 `.github/workflows/rm-mod.yml` | 确认后 `--force`；或 `--out` 换路径 |
| Workflow 在 GitHub 上不运行/解析失败 | 手动改过 YAML、job 级 `runner.temp`、ref 不存在等 | 重新 `ci init --force` 生成；`--relink-ref` 用存在的分支/tag/SHA；检查 Actions 页 YAML 报错；先跑 `--dry-run` 看完整 YAML |
| Alt：`git archive` 暂存后发现归档夹带文档/脚本 | root 布局会打包所有已跟踪文件（除 prune 列表） | 把模组放子目录布局，或只让仓库跟踪模组文件；见证据中的限制 |
| `ports doctor` 退出 1/2 或 `[MISS]` | Monster-Ports 缺必备脚本/`ports/*/port.json`，或未找到检出 | `ports doctor --json` 看 `missing`；补全检出/路径；`--ports` 放 action 前后均可 |
| `ports build/menu/map-port --dry-run` 报错 | 缺 `--root`/`--sdk`/`--cc`/`--ndk`/`--out`、`--out` 已存在、`--zip`/`--notes` 未成对、source/template 不存在、范围越界、相对路径相对 Monster-Ports 根解析 | 按输出 `errors:` 修；`--out` 用新绝对路径；`map-port` 的 `--source` 必须是已构建 `runtime_mods/<name>`、`--template` 是本地 `qNNNNNNN.arc`；用绝对路径最稳 |
| 游戏内没出现内容/崩溃/退出码 25 | 原生注册限制、ID 冲突、脚本错误、平台/ABI、未安装或未启用 | 看 `log.txt` 的 `[rm]` 行、F1 冲突页；`explain runtime-init`/`content`；核对 ID 与原生上限；备份存档并回滚；Native 崩溃记退出码 25 |
| 真实 Actions 与本地不一致 | 真实 GitHub 环境/网络/大文件/submodule 等未覆盖场景 | 看 Actions 日志；先 `workflow_dispatch` 手动跑；参考 [evidence](evidence/2026-12-30-m4-distribution-ci.md) 的已验证/未验证清单 |
| 想找“为什么这个错误会这样” | — | `rmtool explain --list` 看 22 个主题；`rmtool explain "<原文>"` 或 `<主题 id>`；`rmtool explain --check MOD`；仍无匹配再查 `docs/RUNTIME-MODS-*.md`（在 Relink 检出里） |

**退出码速查 / Exit codes**

| 命令 / Command | 0 | 1 | 2 |
| --- | --- | --- | --- |
| `check` / `explain --check` | 通过（可带 warning） | `rmod_check` 报 error（含路径不存在/不是 mod；实测 1） | 参数/Relink 定位错误 |
| `inspect` | 完成且无 error | 目标无效/检查 error（实测不存在路径 1） | 参数/Relink 定位错误 |
| `audit` | 完成（high/medium 非阻断） | 上游 audit 失败 | 参数/目录/Relink 错误（实测不存在路径 2） |
| `content new` / `content batch` | 生成且 `rmod_check` 通过 | `rmod_check` 失败（不写出） | 输入/环境错误（不写出） |
| `locale report` / `locale fill` | 无问题 / 预览或写入成功 | 报告发现问题 | 参数/解析/IO 错误 |
| `deps` / `load-plan` | 无问题 | 有声明/依赖/冲突问题 | 参数/目录/IO 错误 |
| `release` | 就绪/已发布 | 校验/验签/索引失败（打包模式可能保留产物） | 致命错误（不产生输出） |
| `index` / `install` | 成功 | 跳过/无效归档、安全/校验/安装/复检失败 | 致命/参数/IO 错误 |
| `ci init` | 生成/打印成功 | — | 参数/路径/已存在（需 `--force`）/非 git |
| `ports doctor` | 通过（可带 warning） | 必备项缺失 | 致命（无检出等） |
| `ports check` | 继承 `registry.py` 退出码 | 继承 | 致命/参数错误 |
| `ports build/menu/map-port --dry-run` | 预检通过（打印 `would run`） | — | 预检失败/参数错误（不执行、不写） |

> 具体命令的退出码以 `--help` 与实测为准；`rmod_check`/`rmod_audit` 的原始退出码/输出会在 `check --json`/`audit`/`release` 中保留或引用。

---

## 11. 链接与延伸 · Links and further reading

- [README](../README.md)：命令索引、平台支持、当前进度、真实仓库联调记录。
- [创作指南 AUTHORING](AUTHORING.md)：字段表、原生范围、内容键、locale、release/CI/index/install 与 Ports 的契约细节。
- [路线图 ROADMAP](ROADMAP.md)：M0–M4 已完成范围与后续计划（更多内容构建器、Workbench 表单、Forge 共存检测等）。
- [架构 ARCHITECTURE](ARCHITECTURE.md)：模块分工（CLI 薄封装、SDK 规则归属、Workbench 桥接）。
- [示例清单 examples/README.md](../examples/README.md)：`workshop-kit*.json` 与 `enabled.txt.example`。
- [RM Workbench 文档](../workbench/README.md)：14 个标签、自检、截图、安装回滚与已知限制。
- 验证与证据：
  - [本次教程与示例验证](evidence/2026-12-30-tutorial-examples.md)（环境、命令、原始输出摘要、已知差异/限制）
  - [M4 分发/CI 真实验证](evidence/2026-12-30-m4-distribution-ci.md)（真实 GitHub Actions、index/install、Ports dry-run、Workbench 表单）
  - [M4 首版 release/ci/ports](evidence/2026-12-30-m4-release-ci.md)
  - [M3 批量/本地化/诊断/内容构建](evidence/2026-12-29-m3-batch.md)、[M3 内容构建器](evidence/2026-12-29-m3-content-builder.md)、[M3 诊断/解释](evidence/2026-12-29-m3-explain.md)、[M3 本地化](evidence/2026-12-29-m3-locale.md)
  - [M2 Workbench](evidence/2026-12-29-m2-workbench.md)、[M1 模板/检查/inspect](evidence/2026-12-29-m1.md)、[M0 真仓库联调](evidence/2026-12-29-m0.md)、[示例/创作验证](evidence/2026-12-29-authoring.md)
- 上游：`MHGUXX-Relink` 的 `sdk/runtime-mod/README.md`、`docs/RUNTIME-MODS-API.md`、`docs/RUNTIME-MODS-GUIDE.md`、`docs/RUNTIME-MODS-REGISTRY.md`（在 Relink 检出内）；Monster-Ports 的 `README.md`/`BUILD.md`（在 Monster-Ports 检出内）。

---

## 12. 已知限制与文档差异 · Known limits and doc differences

**本次验证确认的限制 / Limits confirmed in this validation**

- **内容构建器范围（2026-12-30 content-item/weapon-bindings 批次更新）**：`content batch`/`content new` 支持 `item`/`armor`/`weapon`（沿用原范围与限制）、静态 `style`（`--type style`；`base`/`kinds`/`art_slots`/`arts`/`style_id`；单独声明不激活，需同模组非 native 武器绑定）、**`custom=true` 原生风格**（`--type style --custom`/批量 `"custom": true`；生成 `styles`/`controllers` 原生批次；不含 `gauge`/`commands`/Lua 回调）、`quest`/`map`/`monster`/`recipe`（默认**仅元数据**；`map`/`quest` 支持 `--native`/`native:{...}` 原生行；`recipe` 原生行仅批量且需同批原生武器；`monster` 原生行不支持）、**原生 `amulet` bundle**（`--type amulet --amulet-file FILE` / 批量 `native:{tiers?,skill_pools?,slot_pools?}`；`tier id` 11–255、`skill pool` 0–7、`slot pool` 0–3 + 4 个 `probs` 和 ≤100；多个条目合并成一个 `amulets` 对象），**RM 内容预设** `effect_preset`/`trait_preset`（内容键即预设名；`template` XOR `preset`；`mhgu:*` 内置模板校验；`params` 非空对象并按 `native_json` 限制预检；同批链/环/跨 store 校验；多个条目合并成 `effect_presets`/`trait_presets` map），以及 **护甲与原生武器 `effects`/`traits` 绑定**（`--effects`/`--traits` 或批量数组；`effects` 字符串=preset 引用，`traits` 字符串=Auto 简写）。护甲绑定写入原生 `armor` 行；**原生武器绑定**因 `mhgu.weapon` 不接受 `effects`/`traits`，改为经 `mhgu.native_rows({ weapons = { ... } })` 生成原始 `weapons` 行（字段与 `mhgu.weapon` 行一致，`kire_type`→`sharpness_type`、`kire_level`→`sharpness_level`，`name`/`details` 按 `text()` 解析），并内联复刻 `weapon_piece` claim/`content_meta`；带绑定的武器不能作为原生 `recipe` 的 `target`/`to`，不属于 `mhgu.weapon` 条目（`mhgu.weapon_entry`/`mhgu.get` 不认识、`mhgu: finalized: N weapon(s)` 不计入），多个原始武器/预设/amulet 片段合并为一次 `mhgu.native_rows` 调用。**`item` 不支持 `effects`/`traits`**（后端 `JsonItemEntry` 无字段且物品不是装备绑定目标，构建器明确报错）。独立 `controller`、原生怪物、模板实现、`gauge`/`commands`/Lua 回调仍手写。Workbench 单条内容表单目前仍只覆盖 item/armor/weapon（新类型用 JSON 批量或 CLI；旧版 README/ROADMAP 尚未同步）。护石/预设/绑定/武器原始行及 `custom=true`、`quest`/`map`/`monster`/`recipe` 的**真实游戏内**行为未验收；无头验证仅覆盖 `rmod_check` 0/0、真实 `mhgu.lua` mock host `finalize()` 与原生批次 JSON、`content_meta`/claim（见 `docs/evidence/2026-12-30-content-builders.md`、`docs/evidence/2026-12-30-content-amulet-presets.md`、`docs/evidence/2026-12-30-content-item-weapon-bindings.md`）。最终参数以 `rmtool content new --help` / `content batch --help` 为准。
- **`rmod_check` 是静态检查**：不执行模组、不验证原生注册上限（武器 `kire_level <= 12`、`kire_type < 164` 无精确斩味表时、`rarity` 1..11、防具 `defense <= 255`、`kire_type` 对应斩味表等）、不验证真实 ID 冲突与游戏内行为。批量模式提前拦截原生上限；`content new` 不拦截；最终以游戏内为准。
- **audit 风险**：构建器生成的内容模组因捆绑上游 `lib/` 命中而报 `risk: high`；`lua-f1` 模板报 `risk: medium`。release 的 medium/high 只警告不阻断；请人工复核 `hits`（`file:line`）并做游戏内冒烟。
- **本地化**：`locale report` 比 `rmod_check` 覆盖更广（空值、重复键、多余键、未知语言、缺失语言文件）；`rmod_check` 对无 section 的 `locales/*.ini` 的空值/重复键实测不报错（重复 `name`/`label.greet` 仍 0/0），只对 F1 引用键缺失等给 warning。`explain --check` 的 `locale` 主题只映射后者。
- **签名**：Ed25519 需要 `cryptography`；`release --key` 不带 `--pub` / `install` 不带 `--pub` 不会独立验签（有警告）；HMAC（`--key`）与 Ed25519（`--pub`）不可混用；索引签名（`index.json.sig`）保护 `index.json` 精确字节，归档签名的验证仍需 `--pub`。`--force` 会清理旧索引签名；发布目录应整体重建。
- **index/install 需要 Relink 检出**（调用上游 `rmod_pack.py`）；`release --with-index` 对 `--out` 全目录建索引，混入不匹配归档会失败并保留产物。
- **作者 CI**：生成的工作流不默认签名；真实 Actions 已由 [M4 分发/CI 证据](evidence/2026-12-30-m4-distribution-ci.md) 验证 root/subdir/Unicode/SHA/`workflow_dispatch`/`git ls-files` 回退，但**本次教程验证没有重新跑真实 Actions**；submodule、超大仓库/归档（>8MiB）、PR 触发、Relink tag 未真实测试；root 布局会打包所有已跟踪文件（除 prune 列表）。
- **Ports**：`--dry-run` 只做参数/文件/范围/内容 JSON 预检，不执行脚本、不解析 ARC、不验证资源/工具链/NDK 可用性或真实构建；真实构建需要 04_assets、MinGW-w64、NDK 与游戏数据，本次未运行。`map-port` 的 `--source` 必须是已构建的 `runtime_mods/<name>`，`--template` 必须是本地 `qNNNNNNN.arc`（不是 romfs 相对字符串）。
- **Workbench**：本次教程验证没有重新构建/交互运行 Workbench GUI；界面细节、自检输出与截图以 [workbench/README.md](../workbench/README.md) 和既有证据为准。Workbench 发布页只读评审不写文件；真正写入由显式按钮或 CLI 完成。
- **游戏内/Android**：本次验证环境没有游戏数据/游戏/Android 设备；第 8 步全部为人工步骤，未执行。真实游戏加载、内容注册、存档兼容、Native/Android 行为仍需验证。
- **平台**：命令与示例在 Linux 实测；Windows 路径/子进程逻辑由仓库 CI 与既有证据覆盖，本教程的 shell 辅助命令与 `ports` 真实工具链未在 Windows 上逐条复跑。

**与现有文档/CLI 的差异（供维护者核对；本教程未改 README/AUTHORING）**

1. [AUTHORING](AUTHORING.md) 写“每条必填 `type`、整数 `id` 和 `name`”；实际 `name` 在提供 `name_locales` 时可省略（`content batch` 实测 `name-locale-only` 成功；`content new --name` 帮助也写 “or use --name-locale”）。
2. [AUTHORING](AUTHORING.md) 的 `explain` 主题列表/README 的 19 主题列举漏了 `bad-kind`（`explain --list` 实际 19 个，含 `bad-kind`；README 第 85 行括号内只有 18 个）。
3. `explain bad-version` 的 `cause` 与 `rmod_check` 错误文本要求 `MAJOR.MINOR.PATCH`，但 `rmod_check`/`deps` 的版本解析器实测接受 `1.0`/`1` 短形式（`version = 1.0` 的模组 `check` 为 0/0；`version = abc` 才报错）。建议统一文案或明确“建议三段”。
4. README 说 `locale report` “按上游 `rmod_check` 规则比较”；实测 `locale report` 比 `rmod_check` 严格（见上：空值/重复键），且 `rmod_check` 的重复键检测对无 section 的 locale 文件不起作用；文档/explain 的 `locale` 描述“同一文件键不能重复”与实测行为不一致。
5. 任务/简介中的 Python 版本写 3.10+，而 `pyproject.toml` 为 `>=3.9`、README 写 3.9+、CI 矩阵为 3.10/3.12/3.13；本教程按“3.10+ 推荐，最低 3.9”表述。
6. `release --help` 的 `--force` 文案仍只列 `archive/release.json/RELEASE.md`，实测 `--force` 还覆盖/清理 `index.json` 与 `index.json.sig`（`--with-index` 时）；`--with-index`/`--key` 的说明已更新，`--force` 可补上 index。
7. `content batch` 的 `name_locales`/`description_locales` 与 `name` 合并规则（plain 作为 `en` 仅在 locales 缺 `en` 时合并）在 AUTHORING 有简要说明；本教程补充了“带 `en` 的 locales 会覆盖/忽略 plain 的 en 语义”，实现细节以 `content.py` 为准。
8. `ci init --out` 的相对路径语义：仓库内相对仓库根、仓库外相对 `MOD_DIR`（帮助已说明）；实测传 cwd 相对路径给非 git `MOD_DIR` 会落到 `<MOD_DIR>/<原相对路径>`，教程已注明用 `--out rm-mod.yml`/绝对路径。
9. `audit` 对构建器内容模组的 `high` 风险来源于复制的上游 `lib/`，README/AUTHORING 只在 release 契约里说 medium/high 非阻断；生成器 README 未提示这一点（本教程与 examples/README 已提示）。是否在生成 README/文档中补充由维护者决定。
10. **Workbench 并行更新**：编写本教程期间 `workbench/src/main.cpp` 与 `workbench/README.md` 正由并行任务更新（Release 页 Index / Install from index / Author CI 区块、Ports 表单 `Validate`/`--dry-run` 预检、自检 `ci=ok` 等）；教程第 5 步按更新后的 `workbench/README.md` 与源码可见区块描述，但本次验证没有重建/点击 GUI，也没有重跑 Workbench `--self-test`；最终行为以更新后的 `workbench/README.md` + 对应 evidence 为准。
11. `README` “从示例开始” 使用 `locale fill ... --to ja --create --replace-empty --json`；实测默认 `--to` 只含现有语言，创建缺失语言必须显式 `--to ja`（README 已写 `--to ja`，正确）；教程补充该注意点，避免只写 `--create` 不生效。
12. 本次验证期间 Relink 上游被并行更新（`1.0-preview-15` → `1.0-preview-18`）；教程命令在最终 `1.0-preview-18-gea74d0c8` 上复跑/复验，证据记录了两个版本及受影响项。
13. **（历史记录；2026-12-30 第四批已同步）`content new --type style` 与批量 style 已接入并写入 README/AUTHORING**：教程编写后段 `rmtool/cli.py` 接入了 `--type style` 与 `--base`/`--kinds`/`--art-slots`/`--arts`/`--style-id`（`content new --help` 现为 `{item,armor,weapon,style}`；`--id` 对 style 可选/被忽略）；本教程已补验并写入第 2 步（静态 `mhgu.style`、生成 `main.lua`/README、错误信息、`--base ""`/`--kinds ""`、数字 `--kinds` 等）。但 `README.md`/`docs/AUTHORING.md` 的 `content` 章节目前仍只描述 `item`/`armor`/`weapon`（（当时 `content batch` 也仅支持三类；现已支持 `type: "style"`）；`content-style-weapon` preset 与 `tests/test_content_style.py` 已有。建议 Lead 同步 README/AUTHORING 的 content 段落并说明“batch 不含 style、style 为静态元数据、需非 native 武器绑定”。

> 以上差异本教程只记录、不修改 README/AUTHORING；请维护者按需同步。完整证据与原始输出见 [evidence/2026-12-30-tutorial-examples.md](evidence/2026-12-30-tutorial-examples.md)。


## 13. 从 AI Agent 调用 rmtool（MCP / agent manifest / call）

`rmtool` 可作为 **MCP（Model Context Protocol）stdio 服务器** 被外部 AI Agent（Claude Desktop、Cursor、DeepSeek Harness、任意 MCP 客户端）直接调用；也可由 shell Agent 通过 `rmtool agent call` 走同一分发器。快速文档见 [`AGENT.md`](../AGENT.md)，完整协议/工具参考/安全模型见 [`docs/AGENT-INTEGRATION.md`](AGENT-INTEGRATION.md)。

```sh
# 1) 查看工具清单与安全策略（25 工具 = 17 只读 + 8 写入；默认只读）
python3 -B -m rmtool agent manifest --json
# 2) 生成可直接粘贴到 MCP 客户端的 mcpServers 配置（只读；--allow-write 才启用写工具）
python3 -B -m rmtool agent config --root . --relink "$RELINK"
python3 -B -m rmtool agent config --root . --relink "$RELINK" --allow-write
# 3) 不经 MCP 的单次调用（示例；返回 JSON 信封 {tool, ok, exit_code, result, ...}）
python3 -B -m rmtool agent call presets --args '{}' --json
python3 -B -m rmtool agent call index_verify --args '{"index":"./dist/index.json","pub":"./keys/ed25519.pub"}' --json
# 4) 示例 MCP 客户端自检（24/24；也可 --call 任意工具）
python3 examples/agent/mcp_client.py --self-check --root . --relink "$RELINK"
```

- **MCP 服务**：`rmtool mcp --root <dir> [--relink "$RELINK"] [--allow-write] [--timeout 120]`（JSON-RPC 2.0 over stdio，MCP 2025-06-18；行分隔，兼容 Content-Length 帧；`initialize`/`ping`/`tools/list`/`tools/call`；stdout 仅协议，诊断走 stderr 或 `--log-file`）。客户端配置由 `agent config` 生成（`mcpServers.mhgu-rm-tools.command/args`）；DSH 客户端注意 `toolCallTimeoutMs` 默认 60s 小于服务端 120s，建议设 180000 或调低 `--timeout`。
- **工具**：只读 `doctor, info, catalog, api, check, inspect, audit, explain, deps, load_plan, locale_report, templates, presets, release_review, index_verify, coexist, list`；写入 `new, content_new, content_batch, release, index, ci_init, pack, install`（**必须 `--allow-write`**，且所有路径参数解析符号链接后必须位于 `--root` 内；越界/`..`/符号链接逃逸返回策略拒绝）。`release_review`/`check` 等 exit 1 的结构化发现返回 `isError=false`（`ok=false`/`result.errors`），策略拒绝/越界/致命 exit 2 返回 `isError=true`；`agent call` exit 0/1/2 对应 ok/工具失败/致命或策略拒绝。
- **安全**：默认只读；无 shell、无任意文件读写（仅工具定义的输入/输出路径且限 root）、无网络工具；密钥仅传路径、不读取/记录内容；`--relink` 上游脚本视为受信任代码；本地 stdio 无认证，审批由 MCP 客户端/人工负责；`--root` 限制操作位置而非恶意内容沙箱。
- **Workbench「AI 接入」页（`--tab 15`/`agent`）**：展示并复制 `mcpServers` 配置/启动命令、`--allow-write` 开关、授权根目录、25 工具清单与只读探针；Workbench 只生成配置，不自行启动 MCP 服务。示例截图见 [`docs/evidence/2026-12-31-workbench-agent.png`](evidence/2026-12-31-workbench-agent.png)。
- **限制**：仅 stdio/`tools` capability；同步无 progress/cancel/streaming/sampling/elicitation/resources/prompts；未实跑 Claude/Cursor/DSH GUI 会话；`--timeout` 只杀直接子进程；输出有上限（raw stdout/stderr 8000、text 200000 字符）。
