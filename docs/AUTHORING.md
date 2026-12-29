# 模组创作指南 · Authoring guide

从[根目录示例](../README.md#从示例开始--start-with-an-example)开始。命令行用 `python -m rmtool`，也可以安装项目后用 `rmtool`。所有命令都可以在 Windows 和 Linux 的同一套源码上使用。请只选择可信的 Relink SDK，SDK 工具会运行 Python 代码。

Start with the [README](../README.md). Run `python -m rmtool` from the repository or use the installed `rmtool` entry point. Choose a trusted Relink SDK. The SDK tools execute Python code.

## 模板 · Templates

`templates --json` 读取当前 SDK 的模板文件清单。`available` 说明需要的文件是否齐全，`missing` 给出缺失路径。选择模板后使用 `new ID --template NAME --dest DIR`。生成 Native 或 WASM 脚手架后仍需相应编译环境。常用起点包括 `lua-f1`（设置与翻译）、`lua-ui`（面板）和 `lua-events`（事件）。

`templates --kind lua` filters the inventory. An available template has its source inputs. Native and WASM projects still need a compiler. In Workbench select Builder → Templates, enter an ID and choose the parent folder. Reload after changing SDKs.

## 批量构建 · Batch creation

将 [workshop-kit.json](../examples/workshop-kit.json) 复制一份再改。`content batch FILE --out DIR --json` 生成 `DIR/<mod_id>/`，每条内容注册一次，最后统一调用 `mhgu.finalize()`。顶层必填 `mod_id` 和非空数组 `entries`，可选 `mod_name`、`author`、`mod_description`。每条必填 `type`、整数 `id` 和 `name`，可选 `description` 和 `content_key`。使用 UTF-8 JSON，布尔值写 `true` 或 `false`，数字不加引号。

Copy the [example](../examples/workshop-kit.json). A batch creates a single Lua mod with one finalization call. Required top-level fields are `mod_id` and a nonempty `entries` array. Optional metadata includes `mod_name`, `author` and `mod_description`. Each entry requires `type`, integer `id` and `name`. Optional common fields are `description` and `content_key`. Use UTF-8, JSON integers and booleans.

| 类型 / Type | ID | 专属可选字段 / Optional fields |
| --- | --- | --- |
| `item` | 2991–65534 | `icon_type`, `rarity` (0–20), `sell_price`, `max_carry` |
| `armor` | 1287–65535 | `part` (0–4), `model_id`, `price`, `defense` (0–255), `shop` |
| `weapon` | 256–65535 | `weapon_kind`, `model_id`, `price`, `rarity` (1–11), `attack`, `kire_type` (0–163), `kire_level` (0–12), `slots`, `affinity`, `defense` |

- 可用 `"name_locales": {"zh": "工坊双刀"}` 和 `description_locales` 补充多语言。武器 `attack` 或防具 `defense` 可以写成数组，例如 `[82, 92]` 代表两级。其他武器等级参数可以用同长度数组或单个整数。批量模式按原生范围校验，单条 `content new` 保留较宽的元数据范围。
- Add translated strings via `name_locales` and `description_locales` objects. An array for weapon `attack` or armor `defense` sets the level count. Other weapon level fields accept arrays of that length or a single integer for all levels. Batch validation applies native limits. Single-entry creation retains the wider metadata ranges.
- `weapon_kind` 支持 / Supported values include `gs ls sns db hammer hh lance gl sa cb ig lbg hbg bow`. Default / 默认 `gs`.
- 默认内容键为 `<小写模组 ID>:<类型>/<ID>`，防具再加 `/<部位>`。同类内容键和 ID 不得重复。防具允许同一系列不同部位，共用 `model_id`、`price`、`defense` 和 `shop`。示例编号只用于演示，安装前自行核对其他模组和存档占用。
- Default keys use `<lowercase-mod-id>:<type>/<id>`, with an extra `/<part>` for armor. Keep keys and IDs unique within a type. Armor parts in the same series must share the four fields above. Example IDs are illustrative. Check for collisions with other mods and existing saves before use.
- 工具拒绝未知字段、重复 JSON 字段和已有的目标模组目录。先在目标所在文件系统暂存，SDK 校验成功后才移入目标。输入或环境错误返回 2，SDK 检查失败沿用其退出码。JSON 报告含 `ok` 和 `output`、`entries`、`check`，输入错误时含 `error`。
- Unknown or duplicate fields and existing destinations are rejected. The staged folder moves into place only on SDK success. Input and environment errors return 2. SDK failures preserve the SDK exit code. Inspect `check.stdout` and `check.stderr` for details.

## 依赖与检查 · Dependencies and diagnostics

`deps TARGET [--siblings DIR]` 用于单个模组或同级目录分析。`load-plan` 读取启停配置并预估整组加载顺序，两者都无需 SDK。可传根目录或多个模组目录。根目录只取直接子目录，单独传模组时不自动加入兄弟目录。工作台传入本次扫描出的列表。检查按各自目录的 `enabled.txt` 处理优先顺序和 `# off: id`。可选依赖缺失时放行，启用但不满足版本时报告问题。循环会显示一条代表路径，剩余无法排序的节点标为 `blocked`。

Use `deps TARGET [--siblings DIR]` for a single mod and its siblings. Use `load-plan` to model enabled mods and predict the load order. Neither command requires an SDK. Pass a root to include its direct children, or pass individual mod directories to model a selection. Workbench checks all scanned mods. The graph honors `enabled.txt` priority and disabled entries. Absent optional dependencies are allowed. Enabled optional dependencies must match. A cycle report shows one representative path and marks all unresolved nodes as blocked.

```sh
python -m rmtool load-plan rmtool-out --dot > deps.dot
python -m rmtool load-plan rmtool-out --json
```

`edges` 从声明方指向目标，`order` 给出预计加载顺序。退出 0 表示未发现声明问题，1 表示存在问题，2 表示参数、目录或 SDK 错误。依赖检查不会运行模组或验证 Hook、资源、实际内容占号和入口文件。另用 `check --json` 检查单个模组，`results[].hints` 按主题合并修复建议，保留原始诊断和退出码。

Edges point from the declaring mod to its target. Use `order` for the predicted order. Exit codes are 0 for clean, 1 for declared problems and 2 for invalid input or I/O errors. This does not load mods or check hooks, resource collisions, live content IDs or entry files. Use `check --json` for per-mod diagnostics. The additional `hints` array groups matching advice without changing the SDK result.

## 翻译与安装 · Translation and installation

`locale fill` 默认只预览。`--create` 允许创建指定语言文件，`--replace-empty` 使用参考值补空，`--write` 执行写入。非空译文会保留。发现重复键、解析错误、空参考值或链接目标时先修复。写入失败会尝试恢复原文，若其他程序同时修改文件，请查看错误中的备份路径。

Preview first. Enable `--create` for missing target files, `--replace-empty` for blank strings and `--write` to apply. Nonempty translations are preserved. Fix duplicate keys, parse errors, blank reference values and linked targets first. On write failure the tool tries to restore earlier files and reports recovery paths if restoration is unsafe.

工作台覆盖安装会把旧模组保留在游戏根目录的 `.rmworkbench-install-*/previous/<id>`，日志给出具体路径。退出游戏后可先移开新版，再把旧目录恢复到 `runtime_mods`。安装不会修改启停配置。Relink 可能自动启用新放入的模组。

Workbench keeps the previous installation under `.rmworkbench-install-*/previous/<id>` in the game root. See the log for its exact location. Close the game, move the new folder aside and restore the previous one under `runtime_mods` if needed. Installation leaves enablement settings untouched. Relink can auto-enable new folders.
