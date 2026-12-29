# M3 首版记录：内容构建器（item / armor / weapon）+ Workbench Builder 页（2026-12-29）

## 实现

- `rmtool/content.py` + `rmtool content new`：
  - `--type item|armor|weapon`；校验参数：mod id `[A-Za-z0-9._-]{1,48}`、item `id` 2991..65534、armor `id` 1287..65535/`part` 0..4、weapon `data_id` 256..65535/`kind` ∈ 14 种、价格/攻防等范围；`--content-key` 默认 `<mod-id>:<type>`。
  - 生成 `<dest>/<mod-id>/`：`mod.ini`（kind=lua、lua=main.lua、name/author/description 元数据）、`lib/{mhgu,content,registry}.lua`（从 Relink SDK 复制）、`main.lua`（`rm.asset_read('lib/mhgu.lua')` → `mhgu.item` / `mhgu.equipment` / `mhgu.weapon` → `mhgu.finalize()`）、`README.md`（安装/ID 冲突/备份提示）；随后自动跑 `rmod_check`（失败保留生成目录并返回其退出码）。
  - 参数错误/目标已存在/缺 `lib/` 返回 2。
- Workbench **构建（Builder）** 标签页：类型选择（item/armor/weapon）、Mod ID、原生 ID、名称、描述、输出目录、内容键；按类型显示字段（item: icon/rarity/sell/max carry；armor: part/model/price/defense；weapon: kind 下拉/attack/kire/model/price/rarity）；`Generate content mod` 调 `rmtool content new`，显示输出；`Open output folder`。
- `--self-test`：生成一个 item 模组到 `.work/workbench-selftest/builder/builder-item`，校验 `main.lua` 与 `lib/mhgu.lua` 存在后清理；输出 `builder=ok`。
- 本地化：`README`/`ROADMAP`/`ARCHITECTURE`/`workbench/README` 更新；截图 `docs/evidence/2026-12-29-m3-workbench.png`（10 标签：…/源码/构建/打包/…）。

## 验证

- 单元测试：`make test` → **33 tests OK**（新增 content builder item/armor/weapon 生成、参数校验、重复目录、缺 lib）。
- 真实 Relink（`1.0-preview-8-g3fe0704b`）：
  - `content new m3-item --type item --id 5301 --name "Workshop Seal" --description ... --rarity 2 --sell-price 3 --max-carry 10 --icon-type 20` → `rmod_check 0 error(s), 0 warning(s)`；`inspect ok=true`。
  - `content new m3-armor --type armor --id 1401 ... --part 0 --model-id 1 --price 180 --defense 12` → `rmod_check 0/0`。
  - `content new m3-weapon --type weapon --id 31001 ... --weapon-kind gs --attack 82 --kire-type 1 --price 200 --rarity 2 --model-id 1` → `rmod_check 0/0`；生成 `main.lua` 含 `kind = "gs", data_id = 31001, native = true`、`levels = { { attack = 82, kire_type = 1 } }`、`mhgu.finalize()`。
- Workbench `--self-test --ports <Monster-Ports>`：`… pack=signed install=ok launch=ok builder=ok api_matches=12 ports=6 ports_check=ok ports_render=ok ports_cmd=ok`；离屏截图（10 标签）通过。
- 未验证：生成模组在游戏内的实际注册/数值/图标/工房行为（需要游戏与合法存档；只做静态 `rmod_check`/`inspect`）；构建器仅覆盖 item/armor/weapon 基础字段（不含风格/控制器/任务/地图/怪物/护石/预设）。

## 跨平台 CI（M3 首版提交 `92343f9`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`：`RM Workbench build` run **`52541900241`**：**ubuntu-latest + windows-latest 均 success**（构建 + `--self-test` 含 `builder=ok`：生成 item 内容模组到 `.work/` 校验后清理）；`RM tools tests` run **`52541900365`**：6/6 jobs success（33 tests）。临时仓库已删除。
- 本地 Linux：33 tests OK；真实 Relink item/armor/weapon 生成 + `rmod_check 0/0`；`.work/` 清理；`/tmp` 无我方文件。
