# Examples · 示例清单

本目录是可复制、可校验的 RM 模组输入示例。所有命令在仓库根目录运行；`RELINK` 指向可信的 `MHGUXX-Relink` 检出。示例里的原生 ID 与内容键只用于演示，安装前请核对原版表、其他模组与存档占用。

Copy these inputs and validate them from the repository root. `RELINK` must point at a trusted `MHGUXX-Relink` checkout. Example native IDs and content keys are illustrative; check vanilla rows, other mods and existing saves before installing.

| 文件 / File | 演示内容 / What it shows | 运行 / Run |
| --- | --- | --- |
| [`workshop-kit.json`](workshop-kit.json) | 最小混合批次：1 个 item、1 件 armor、1 把单级 weapon。<br>Smallest mixed batch: one item, one armor piece and one single-level weapon. | `python3 -B -m rmtool content batch examples/workshop-kit.json --out .work/tutorial/rmtool-out --relink "$RELINK"` |
| [`workshop-kit-localized.json`](workshop-kit-localized.json) | 多语言（en/zh/ja）+ 3 个部位的防具系列 + 4 级武器（`attack` / `kire_type` / `kire_level` / `slots` / `affinity` / `defense` 数组）。<br>Localized item, three-part armor series and a four-level weapon with per-level stat arrays. | `python3 -B -m rmtool content batch examples/workshop-kit-localized.json --out .work/tutorial/rmtool-out --relink "$RELINK"` |
| [`workshop-kit-armor-set.json`](workshop-kit-armor-set.json) | 同一防具系列覆盖 5 个部位（共用 `model_id` / `price` / `defense` / `shop`），外加 2 个配套 item。<br>One armor series across all five parts sharing `model_id` / `price` / `defense` / `shop`, plus two related quest items. | `python3 -B -m rmtool content batch examples/workshop-kit-armor-set.json --out .work/tutorial/rmtool-out --relink "$RELINK"` |
| [`workshop-kit-style.json`](workshop-kit-style.json) | 批量 `style` 条目：1 个带 `id` slug + base/kinds/arts/style_id 的 valor 太刀风格，1 个 metadata-only 风格（`base: null`、`kinds: []`）。<br>Batch `style` entries: a Valor long-sword style with slug key and stats plus a metadata-only style. | `python3 -B -m rmtool content batch examples/workshop-kit-style.json --out .work/tutorial/rmtool-out --relink "$RELINK"` |
| [`enabled.txt.example`](enabled.txt.example) | `runtime_mods/enabled.txt` 的启停与顺序：首次出现优先、`# off: id` 禁用、未列出项默认启用并排在后面。<br>Enablement and load-order template: first mention sets priority, `# off: id` disables, unlisted mods stay enabled after listed ones. | `python3 -B -m rmtool load-plan .work/tutorial/rmtool-out`（先 `cp examples/enabled.txt.example .work/tutorial/rmtool-out/enabled.txt`；详见 [教程](../docs/TUTORIAL.md) 第 4 步） |
| [`tiers-demo/`](tiers-demo/README.md) | 分级依赖与 `provides` 别名：`lib-a`/`lib-b`/`nice` 提供 `shared-lib`/`shared-extra`/`nice-lib` 别名；`user` 用硬依赖 `shared-lib`、`recommends`、`suggests`（缺失 → advisory）、`soft_conflicts`（命中 → advisory）与 `after = shared-extra` 别名。5 个可校验 sibling 模组。<br>Tiered dependencies and `provides` aliases: three provider mods plus a `user` using required/recommends/suggests/soft_conflicts and an aliased `after`; five runnable sibling mods. | `python3 -B -m rmtool deps examples/tiers-demo` · `python3 -B -m rmtool load-plan examples/tiers-demo --json` · `python3 -B -m rmtool check examples/tiers-demo/user --relink "$RELINK"`（advisory 仅 warning；见 [evidence](../docs/evidence/2026-12-30-rmtools-manifest-tiers.md)） |

## 上游 Relink 示例 · Upstream examples

`MHGUXX-Relink` 的 `sdk/runtime-mod/examples/` 除上述可复制输入外，还包含原生/多文件示例项目；本仓库示例不重复拷贝它们：

- 2026-12-31 合并的 **`examples/xianjue-fx/`**（PR #82）是原生 v17 怪物贴身特效示例（烟焰/光、斩龙示例、可选 Windows Vulkan 深度描边、程序化图集与 C 测试；源码 Mulan PSL-2.0，无游戏数据）。这是**构建项目**：`build.py` 用 Zig/Python 构建，产物落到 `examples/xianjue-fx/build/runtime_mods/{xianjue-fx-demo,xianjue-fx-glavenus}`；模板 `examples/xianjue-fx/examples/relink/mod.ini` 的 id 为 `xianjue-fx-demo`、目录名为 `relink` 且不带 DLL，**不能直接作为模组放入 `runtime_mods/`**（源目录 `rmod_check` 报 id mismatch + 缺 `xjfx.dll` 属预期）。
- 2026-12-31 合并的 **`examples/monster-attack-trace/`**（PR #83）与 **`examples/precise-roll/`**（PR #84）是原生 C11 helper 示例（`lib/monster_attack.h` / `lib/precise_roll.h` + `test.c` + 运行示例），同样源码 Mulan PSL-2.0；源目录缺构建产物 DLL（`rmod_check` 报 `missing native library 'trace.dll'/'roll.dll'`，id 与目录名一致），构建产物放入 `runtime_mods/<id>/` 才可加载（作者 Windows 构建/实机与 `rmod_check 0/0` 为 PR 自述）。
- 因此在该 upstream 示例根目录上：`rmtool list`（包装上游 `rmod_list`）统计 **22** 个顶层 mod；`rmtool coexist`/Workbench 递归扫描统计 **23**（含 `xianjue-fx/examples/relink` 模板）；`--self-test` 报告 `mods=23`、`--self-test-authoring` `mods=23 ready=21 problems=2`（`load-plan`：town + xianjue 模板；两个新原生示例 id 匹配、缺源 DLL 不计入 load-plan 问题，但源目录 `rmod_check` 各报 1 个预期缺库），均属预期且 rc0。详见 [`docs/evidence/2026-12-31-relink-pr82-sync.md`](../docs/evidence/2026-12-31-relink-pr82-sync.md)、[`docs/evidence/2026-12-31-relink-pr83-84-sync.md`](../docs/evidence/2026-12-31-relink-pr83-84-sync.md)。

## 说明 · Notes

- 四个 JSON 都可直接交给 `content batch SPEC --out DIR [--json]`；成功时生成 `DIR/<mod_id>/`，内含 `mod.ini`、`main.lua`、`lib/{mhgu,content,registry}.lua`、`README.md`，并已运行 `rmod_check`。
  All four JSON files work with `content batch SPEC --out DIR [--json]`. On success a single `DIR/<mod_id>/` folder is created and checked with `rmod_check`.
- `style`（`mhgu.style`）可通过 JSON 批量（`type: "style"`，见 `workshop-kit-style.json`）或 `rmtool content new --type style ...` 生成；静态元数据无原生 ID（键：`content_key`/`key`/字符串 `id` slug → `<mod>:style/<slug>`，默认 `<mod>:style/<n>`；`base` 默认 `guild`、`kinds` 默认 `gs`，显式 `null`/`""`/`[]` 省略）。**单独 style 不激活**：需同模组手写非 native 武器绑定 `style = "<key>"`（详见 [教程](../docs/TUTORIAL.md) 第 2 步）。
  Static `style` entries work in JSON batches (`workshop-kit-style.json`) or via `content new --type style`; they are metadata only and need a non-native weapon binding `style = "<key>"` to take effect.
- `item` / `armor` / `weapon` 仍按原生上限校验：weapon `rarity` 1..11、`kire_type` 0..163、`kire_level` 0..12、`defense` 0..255；armor `defense` 0..255、非递减、最多 21 级；同系列防具必须共用 `model_id` / `price` / `defense` / `shop`；同类型 ID 与内容键不得重复（style 按内容键唯一、不占原生 ID）。
  Native entries still enforce native limits: weapon `rarity` 1..11, `kire_type` 0..163, `kire_level` 0..12, `defense` 0..255; armor `defense` 0..255, non-decreasing and at most 21 levels; armor parts in one series must share `model_id` / `price` / `defense` / `shop`; IDs and content keys must be unique per type (styles are keyed by content key and use no native ID).
- 每条内容必须有 `type`；`item`/`armor`/`weapon` 必须有整数 `id`（`style` 无原生 ID，用字符串 `id` slug 或 `content_key`/`key`）；`name` 可省略，但此时必须提供至少一种 `name_locales`（`en/es/zh/ko/ja/fr/de/ru`）。`name`/`description` 与 `*_locales` 同时提供且 locales 未含 `en` 时，plain 文本会作为 `en` 合并。
  Each entry needs `type`; `item`/`armor`/`weapon` need an integer `id` (a `style` entry uses a string slug `id` or `content_key`/`key` instead). `name` is optional when `name_locales` supplies at least one language. When both plain and localized text are present and `en` is missing from the locales, the plain value is merged as `en`.
- `enabled.txt.example` 里的模组名对应 [教程](../docs/TUTORIAL.md) 生成的 `.work/tutorial/rmtool-out/` 模组集合（`demo-settings`、`demo-basic`、`demo-item`、`demo-armor`、`demo-weapon`、`workshop-kit*`）。只装其中一部分时，未出现的名字会被忽略；把文件复制到自己的 `runtime_mods/enabled.txt` 后按实际目录名修改。
  The names in `enabled.txt.example` match the tutorial's `.work/tutorial/rmtool-out/` mod set. Names that are not installed are simply ignored; adjust them to your actual directory names when copying to `runtime_mods/enabled.txt`.
- `tiers-demo/` 是目录型示例（5 个 sibling 模组，直接含 `mod.ini`），演示 `[mod] provides` 别名、六段依赖/冲突/建议与 `load_order` 别名；`rmtool check` / `list --check` / `deps` / `load-plan` / `release --report-only` 与上游 `rmod_check.py` / `rmod_list.py` 对照均无硬错误，advisory（`suggests` 缺失、`soft_conflicts` 命中）仅产生 warning；详见 [tiers-demo/README.md](tiers-demo/README.md) 与 [evidence](../docs/evidence/2026-12-30-rmtools-manifest-tiers.md)。
  `tiers-demo/` is a directory example (five sibling mods) for `[mod] provides` aliases, the six dependency/conflict/advisory sections and aliased `load_order`; `check`/`list --check`/`deps`/`load-plan`/`release --report-only` agree with upstream `rmod_check.py`/`rmod_list.py` (advisories are warnings only).
- **`agent/mcp_client.py`**：stdlib 示例 MCP 客户端（连接 `rmtool mcp`，`--self-check` 24/24；`--call TOOL --args JSON`；`--framing line|content-length`）；Agent 接入见 [`AGENT.md`](../AGENT.md) 与 [`docs/AGENT-INTEGRATION.md`](../docs/AGENT-INTEGRATION.md)。
- 这些示例不包含 Forge 内容，也不需要游戏数据即可校验；真实游戏内效果、ID 冲突与存档兼容性仍需手动验证。
  No Forge content and no game data are required for validation. In-game behaviour, ID collisions and save compatibility still need manual testing.

更多字段、退出码与限制见 [创作指南](../docs/AUTHORING.md)；完整流程见 [教程](../docs/TUTORIAL.md)；本次验证记录见 [evidence](../docs/evidence/2026-12-30-tutorial-examples.md)。

See the [authoring guide](../docs/AUTHORING.md) for fields, exit codes and limits, the [tutorial](../docs/TUTORIAL.md) for the full walkthrough, and the [evidence record](../docs/evidence/2026-12-30-tutorial-examples.md) for this validation run.
