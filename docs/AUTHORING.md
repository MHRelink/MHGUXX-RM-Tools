# 模组创作指南 · Authoring guide

从[根目录示例](../README.md#从示例开始--start-with-an-example)开始。命令行用 `python -m rmtool`，也可以安装项目后用 `rmtool`。所有命令都可以在 Windows 和 Linux 的同一套源码上使用。请只选择可信的 Relink SDK，SDK 工具会运行 Python 代码。

Start with the [README](../README.md). Run `python -m rmtool` from the repository or use the installed `rmtool` entry point. Choose a trusted Relink SDK. The SDK tools execute Python code.

## 模板 · Templates

`templates --json` 读取当前 SDK 的模板文件清单。`available` 说明需要的文件是否齐全，`missing` 给出缺失路径。选择模板后使用 `new ID --template NAME --dest DIR`。生成 Native 或 WASM 脚手架后仍需相应编译环境。常用起点包括 `lua-f1`（设置与翻译）、`lua-ui`（面板）和 `lua-events`（事件）。

`templates --kind lua` filters the inventory. An available template has its source inputs. Native and WASM projects still need a compiler. In Workbench select Builder → Templates, enter an ID and choose the parent folder. Reload after changing SDKs.

## 批量构建 · Batch creation

将 [workshop-kit.json](../examples/workshop-kit.json) 复制一份再改。`content batch FILE --out DIR --json` 生成 `DIR/<mod_id>/`，每条内容注册一次，最后统一调用 `mhgu.finalize()`。顶层必填 `mod_id` 和非空数组 `entries`，可选 `mod_name`、`author`、`mod_description`。每条必填 `type`；`item`/`armor`/`weapon` 必填整数 `id`，`style` 无原生 ID（键规则见下）；`name` 可省略但需给出 `name_locales`（style 条目可在只给 `content_key` 时仅作元数据声明），可选 `description` 和 `content_key`。使用 UTF-8 JSON，布尔值写 `true` 或 `false`，数字不加引号。

Copy the [example](../examples/workshop-kit.json). A batch creates a single Lua mod with one finalization call. Required top-level fields are `mod_id` and a nonempty `entries` array. Optional metadata includes `mod_name`, `author` and `mod_description`. Each entry requires `type`, integer `id` and `name`. Optional common fields are `description` and `content_key`. Use UTF-8, JSON integers and booleans.

| 类型 / Type | ID | 专属可选字段 / Optional fields |
| --- | --- | --- |
| `item` | 2991–65534 | `icon_type`, `rarity` (0–20), `sell_price`, `max_carry` |
| `armor` | 1287–65535 | `part` (0–4), `model_id`, `price`, `defense` (0–255), `shop` |
| `weapon` | 256–65535 | `weapon_kind`, `model_id`, `price`, `rarity` (1–11), `attack`, `kire_type` (0–163), `kire_level` (0–12), `slots`, `affinity`, `defense` |
| `style` | 无原生 ID（`style_id` 10–65535 可选，省略自动分配） | `content_key` / `key`（完整键）或字符串 `id` slug（→ `<mod>:style/<slug>`，小写）；不给键时默认 `<mod>:style/<n>`（第 n 个 style 条目，1 起）；`name`, `name_locales`, `description`, `description_locales`, `base`（默认 `guild`；`null`/`""` 省略）, `kinds`（默认 `gs`；`null`/`[]`/`""` 省略=全部）, `art_slots` (0–3), `arts` (0–65535 整数或数组), `style_id` (10–65535) |

- 可用 `"name_locales": {"zh": "工坊双刀"}` 和 `description_locales` 补充多语言（给出 `name_locales` 时可省略 `name`，`name` 会作为 `en` 回退合并）。武器 `attack` 或防具 `defense` 可以写成数组，例如 `[82, 92]` 代表两级。其他武器等级参数可以用同长度数组或单个整数。批量模式按原生范围校验，单条 `content new` 保留较宽的元数据范围。
- Add translated strings via `name_locales` and `description_locales` objects (`name` may be omitted when `name_locales` is given; a plain `name` is merged as `en` fallback). An array for weapon `attack` or armor `defense` sets the level count. Other weapon level fields accept arrays of that length or a single integer for all levels. Batch validation applies native limits. Single-entry creation retains the wider metadata ranges.
- `weapon_kind` 支持 / Supported values include `gs ls sns db hammer hh lance gl sa cb ig lbg hbg bow`. Default / 默认 `gs`.
- Workbench「构建 → 单条内容」表单（2026-12-30 第八批）暴露同一组参数：类型 `item/armor/weapon/style`、`名称多语言`/`描述多语言`（`LANG=TEXT` 用 `;` 分隔，普通名称/描述缺 `en` 时合并为 `en`）、多级 `攻击/防御/斩味类型/斩味等级/孔位/会心` 逗号列表、style `基础风格/适用武器/狩技槽/狩技 ID/风格 ID`（空 `基础风格`=省略 base、空 `适用武器`=全部 14 种；不传 `--id`），点击生成才调用 `rmtool content new`；无效输入显示客户端校验或 CLI 错误且不生成模组；`--builder-demo item|armor|weapon|style` 仅预填演示。 / The Workbench Builder single-entry form exposes the same options (locales separated by `;`, comma-separated multi-level lists, style fields with empty base/kinds semantics, no `--id` for style); nothing is generated until Generate is clicked, and invalid input shows a client/CLI error without writing a mod. `--builder-demo` only prefills the form.
- 默认内容键为 `<小写模组 ID>:<类型>/<ID>`，防具再加 `/<部位>`；`style` 默认 `<mod>:style/<n>`（或显式 `content_key`/`key`/slug `id` → `<mod>:style/<slug>`）。同类内容键和 ID 不得重复（style 按内容键唯一；不占原生 ID 槽位）。`style` 条目可用 `base`/`kinds`/`art_slots`/`arts`/`style_id`，与 `content new --type style` 同语义；批量 JSON 的数值字段须为整数/数组（不支持逗号字符串），`base` 可为名称/整数/数字串，`kinds` 可为别名/逗号串/整数/数组。防具允许同一系列不同部位，共用 `model_id`、`price`、`defense` 和 `shop`。示例编号只用于演示，安装前自行核对其他模组和存档占用。
- Default keys use `<lowercase-mod-id>:<type>/<id>`, with an extra `/<part>` for armor. Keep keys and IDs unique within a type. Armor parts in the same series must share the four fields above. Example IDs are illustrative. Check for collisions with other mods and existing saves before use.
- 工具拒绝未知字段、重复 JSON 字段和已有的目标模组目录。先在目标所在文件系统暂存，SDK 校验成功后才移入目标。输入或环境错误返回 2，SDK 检查失败沿用其退出码。JSON 报告含 `ok` 和 `output`、`entries`、`check`，输入错误时含 `error`。
- Unknown or duplicate fields and existing destinations are rejected. The staged folder moves into place only on SDK success. Input and environment errors return 2. SDK failures preserve the SDK exit code. Inspect `check.stdout` and `check.stderr` for details.

## 风格 · Styles

`content new MOD_ID --type style --name "<display>" [--name-locale zh=...] [--base guild|striker|alchemy|aerial|adept|valor|0..5] [--kinds ls,gs|7,14|""] [--art-slots 0..3] [--arts 1,2] [--style-id 10..65535]` 生成基于 `mhgu.style` 的静态风格模组（`main.lua` 仅 `mhgu.style(...)` + `mhgu.finalize()`；`--id` 对 style 可忽略，默认内容键 `<mod-id-lower>:style`）。`--base` 默认 `guild`，`--kinds` 默认 `gs`；传 `--base ""`/`--kinds ""` 省略对应字段（metadata-only / 全部武器种类）。`--art-slots`、`--arts`、`--style-id` 可选；`style_id` 省略时由 `mhgu` 自动分配（从 10 起）。字段范围与 `mhgu.lua` 的 `validate_style` 对齐；错误以 exit 2 返回。

**批量**：`content batch` 支持 `style` 条目（可与 `item`/`armor`/`weapon` 混合或纯 style 批量），示例 [`examples/workshop-kit-style.json`](../examples/workshop-kit-style.json)（`id: "valor-ls"` → `workshop-kit-style:style/valor-ls`；省略键的 metadata-only 条目 → `workshop-kit-style:style/2`）。批量对 style 的 `base`/`kinds` 显式 `null`/`""`/`[]` 表示省略（metadata-only / 全部种类）；`content new` 用 `--base ""`/`--kinds ""`。`style` 批量条目不接受数值 `id`（报错提示无原生整数 ID）与 item/armor/weapon 专属字段。

**限制**：这是**静态、非 `custom=true`** 风格切片——不含 `moves`/`hunter_arts`/`motion_banks`/`controller`/`gauge`/`commands`/Lua 回调（这些需手写 `mhgu.style` 或参考 `content-style-weapon` 预设 / `examples/regdemo`）。**单独 style 模组在游戏中无效果**：非 custom 风格不会生成 native 批次或 hook，需在同一模组的非 native 武器上写 `style = "<key>"` 绑定（`mhgu.finalize()` 会校验武器 kind 与 `kinds` 匹配）；`art_slots`/`arts` 与基础风格补丁仅在该武器装备时生效。`content batch` 自 2026-12-30 起支持 style 条目（见上）；`style` 仍为静态元数据。真实 `rmod_check` 对生成风格模组为 0/0；真实 `mhgu.lua`（Lua/LuaJIT + mock host）验证 `finalize()`、`style_id` claim/alloc 与 entry 状态（见 `test_content_style.py` 可选测试）。

`content new MOD_ID --type style ...` builds a static, non-`custom` style mod via `mhgu.style(...)` + `mhgu.finalize()`. `--base` defaults to `guild`, `--kinds` to `gs`; `--base ""`/`--kinds ""` omit them; `--art-slots`/`--arts`/`--style-id` are optional (auto `style_id` from 10). It is metadata only: no moves/controllers/gauge/callbacks/native rows; a style-only mod has no runtime effect until a non-native weapon in the same mod binds `style = "<key>"` (native weapons cannot bind Lua styles). `content batch` accepts `style` entries (mixed or style-only; explicit `content_key`/`key`, slug `id` → `<mod>:style/<slug>`, or default `<mod>:style/<n>`).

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

`ci init [MOD_DIR]` 为模组仓库写入 `.github/workflows/rm-mod.yml`：Linux + Windows 矩阵克隆公开 `MHGUXX-Relink`（`--relink-ref`，默认 `master`），运行 `rmod_check`/`rmod_audit`/`rmod_pack pack+verify` 并上传 `.rmod`。仓库根目录就是模组时，工作流先用 `git archive HEAD` 暂存到 `.rm-ci/<id>`，并剔除 `.git/.github/.gitignore/.gitattributes/.gitmodules/.rm-ci/dist`（`tar` 不可用时回退 `git ls-files`），再交给 SDK 工具；子目录模组直接使用相对路径。`runner.temp` 等表达式只在 step 级 `env`（job 级会令 GitHub 拒绝工作流）。`--dry-run` 只打印 YAML；已存在需 `--force`。默认工作流不依赖本仓库或密钥，签名步骤仅作为注释示例（包含所需 `pip install cryptography` 的注释步骤）；加 `--sign` 生成可执行 Ed25519 签名/验签工作流（GitHub Secrets `RM_SIGNING_KEY_B64` + `RM_PUBLIC_KEY_B64`，base64 编码 PEM；详见下节「签名、CI 签名与信任锚/密钥轮换」）。**已在真实 GitHub Actions 验证**（默认无 secret 工作流）：root 布局、子目录布局、含空格/Unicode 路径、commit SHA ref、`workflow_dispatch`、`git ls-files` 回退在 ubuntu-latest + windows-latest 全部通过；上传归档仅含 mod 文件（不含 `.git/.rm-ci/dist/.github`）。

`ci init [MOD_DIR]` writes `.github/workflows/rm-mod.yml` for a mod repository: a Linux + Windows matrix clones public `MHGUXX-Relink` (`--relink-ref`, default `master`), runs check/audit/pack/verify and uploads the `.rmod`. For a repo-root mod it stages tracked files with `git archive HEAD` into `.rm-ci/<id>` first and prunes `.git/.github/.gitignore/.gitattributes/.gitmodules/.rm-ci/dist` (falling back to `git ls-files` if `tar` is unavailable); subdirectory mods use their relative path directly. `runner.temp` expressions live only in step-level `env` (job-level is rejected by GitHub). `--dry-run` prints YAML only; an existing file needs `--force`. The default workflow depends on neither this tool repo nor secrets; the signing step is a commented example (including the commented `pip install cryptography` step). With `--sign` it emits an executable Ed25519 signing/verification workflow reading GitHub Secrets `RM_SIGNING_KEY_B64` + `RM_PUBLIC_KEY_B64` (base64-encoded PEM; see "Signing, CI signing and trust anchors" below). Verified on real GitHub Actions (default secret-free workflow): root and subdirectory layouts, spaces/Unicode paths, commit-SHA refs, `workflow_dispatch` and the `git ls-files` fallback all passed on ubuntu-latest + windows-latest; uploaded archives contain only mod files.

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

### 密钥轮换与吊销 · Key rotation and revocation

1. 预生成新密钥对（如 `rmtool pack keygen --out keys-20270101`）；准备好新公钥+指纹与新私钥（仅放入 secret）。
2. **双公布窗口**：发布说明/README 同时列出旧、新公钥及指纹；旧制品继续用旧公钥验证，新制品用新密钥签名。
3. 原子更新两个 CI secrets：`RM_SIGNING_KEY_B64` 与 `RM_PUBLIC_KEY_B64` 必须同时换成配套的新密钥（只换一个会使验签失败，工作流会明确报错）；无需因轮换改 workflow（除非同时改 secret 名，不建议）。
4. 用新密钥签名/发布后续版本；索引也签名时用新 `--sign-key` 重签索引并同步 `--pub`/`--index-sig`。
5. 旧版本归档/索引保留原签名与旧公钥/指纹，直到不再支持；不要用新私钥重签旧归档冒充原发布。
6. **疑似泄露**：立即换新密钥（两个 secret 一起）、从信任列表移除旧指纹、重签/重发受影响制品并公告；旧指纹不再列为有效。
7. 轮换后同步更新发布说明/README 中的指纹与示例；`ci init --sign --force` 仅在 workflow 机制需要变化时重生成。

### 验证与边界 · Verification and limits

- 测试：`tests/test_ci.py` 覆盖 `--sign` YAML 结构/steps/条件/密钥名/密钥卫生/YAML 解析/`--sign --dry-run`/`--force` 切换/错误 payload/`--help`/嵌入的 base64 解码命令实跑；默认 `ci init` 输出逐字节不变（既有测试 + JSON 新增 `sign`/`secrets` 字段断言）。
- 本地端到端：用真实上游 `rmod_pack.py keygen` → `pack --ed25519-key` → `verify --ed25519-pub` 与 base64 解码命令走通（见 `docs/evidence/2026-12-30-ci-signing-trust.md`）；**未在真实 GitHub Actions 上带 secrets 实跑**（本批仅生成/解析 YAML 与本地命令校验；fork PR/Environment 行为按 GitHub 文档与条件表达式推导，未实跑）。
- 信任锚指纹核对、双公布与轮换是流程/文档约定；CLI 不强制校验外部指纹或自动轮换。轮换期间请保留旧公钥直到旧版本停止支持。

### English summary

Keys: `rmtool pack keygen --out keys` writes `keys/ed25519.key` (private PEM; never commit) and `keys/ed25519.pub` (public PEM). Sign archives/indexes with `--ed25519-key`/`--sign-key` and verify with `--ed25519-pub`/`--pub`/`--index-sig`; HMAC `--key` is a shared secret for local/offline use only. Trust anchor: publish `ed25519.pub` together with its SHA-256 fingerprint (over the raw PEM bytes) in release notes/README, verify that fingerprint out-of-band, then verify archives/indexes with the pinned key; `release.json`/`RELEASE.md` record hashes and verification status but do not replace an externally pinned fingerprint. `ci init --sign` emits an executable Ed25519 workflow using repository secrets `RM_SIGNING_KEY_B64` + `RM_PUBLIC_KEY_B64` (base64-encoded PEM): both present → sign + verify; neither → warning + unsigned fallback (fork PRs get no secrets); only one → fail fast with an actionable error; keys are decoded under `$RUNNER_TEMP` and removed after use, and `pull_request` (not `pull_request_target`) is kept. The workflow packages only the `.rmod`; index signing stays in `release --with-index --key --pub` / `index --sign-key` + `install --index-sig --pub`. Rotation: generate a new keypair, publish old+new public keys/fingerprints during an overlap window, replace both CI secrets atomically, sign new artifacts/indexes with the new key, keep old releases verifiable with the old key; on suspected compromise rotate both secrets immediately, remove the old fingerprint from the trusted set, re-sign/re-publish affected artifacts and announce it.

## 分发 · Distribution

`release --with-index` 在打包/验签后对 `--out` 目录运行 `pack index` 生成 `index.json`（签名归档用 `--pub` 校验），索引摘要写入 `release.json`/`RELEASE.md`；`--report-only --with-index` 是错误；索引失败使发布 exit 1 并保留产物/错误信息；`--force` 会先删除旧 `index.json` 再重建。`release` 默认流程不变（不写 `index.json`）。

`rmtool index DIR [--relink PATH] [--out FILE] [--sign-key PRIVATE.pem] [--sig-out FILE] [--key HMAC_KEY_FILE | --pub PUBLIC.pem] [--force] [--json]` 包装上游 `pack index`：默认输出 `DIR/index.json`；已有输出需 `--force`；`--key`/`--pub` 互斥；校验 `format=1` + `mods`；坏归档保留上游索引并 exit 1；JSON 报告 `entries/count/skipped/signature`。`--sign-key` 用 Ed25519 私钥对索引**原始字节**签名，默认写 `<out>.sig`（`index.json.sig`，ASCII `ed25519:<base64>\n`；`--sig-out` 仅配合 `--sign-key`；`--force` 覆盖并清理旧签名；仅在上游 rc0 且索引有效时签名，否则 `signature:null` 并警告）；缺 `cryptography` 时报错并提示 `python -m pip install cryptography`。

`rmtool install INDEX ID [--relink PATH] [--dest DIR] [--pub PUBLIC.pem | --key HMAC_KEY_FILE] [--index-sig FILE] [--force] [--dry-run] [--json]`：默认安装到 `runtime_mods/<id>`；严格校验 mod id、索引条目归档文件名（禁止路径穿越/绝对路径/保留名/符号链接逃逸）与 sha256；`--index-sig` + `--pub` 在解析索引/任何上游调用/写入前验证 Ed25519 索引签名（篡改/格式错误/错误公钥 → exit 1 且不触碰目标；缺 `--pub` → fatal 2；`index_signature` 记入报告）；`--dry-run` 只验证并报告计划、不建目录不写文件；目标已存在需 `--force`；实际安装后运行上游 `rmod_check.py` 复检目标（`ok = installed && verified && check_ok`；复检失败仍保留已安装目录但 exit 1）；输出 `enabled.txt` 说明。`index`/`install` 需要 Relink 检出（`--relink`/`MHGUXX_RELINK`）以调用上游 `rmod_pack.py`；`--json` 致命错误（exit 2）同时输出结构化错误并写 stderr。

`release --with-index` runs `pack index` on `--out` after pack/verify and records the index summary in `release.json`/`RELEASE.md`; when `--key` (Ed25519) is given it also signs `index.json` → `index.json.sig` with the same key and records `index.signature` (`--report-only --with-index` is an error; index/index-signing failures make the release exit 1 while preserving artifacts/errors; `--force` clears old `index.json`/`index.json.sig` first). Default `release` is unchanged.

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
