# Relink PR #82（xianjue-fx）同步核对（2026-12-31）

> Relink `origin/master = 34caff4e`（`Merge pull request #82 from xixiyii/sdk/monster-body-fx`；随后维护者修复 `90125369` + 文档 `16729a9e`）。本文件记录 RM-Tools 在 PR #82 合并后的动态计数、示例扫描、Workbench 自检与文档同步；不改 Python/C++ 行为。

## 1. PR #82 对 RM-Tools 的影响

- PR #82 只新增 `sdk/runtime-mod/examples/xianjue-fx/`（+2967/−0，25 files）与 `examples/README.md` 条目；**不改** `runtime/`、`sdk/runtime-mod/*.h/.lua/rmod_*.py`、`docs/RUNTIME-MODS-*.md`。因此：
  - `rmtool catalog --json`（Relink `34caff4e`）：`{'sections': 7, 'hooks': 21, 'events': 23, 'exports': 67, 'wasm_imports': 195, 'lua_api': 193, 'manifest': 21, 'content_fields': 15}` —— 与 `090755ba`/`03aa086a` 一致。
  - `rmod_check` 默认 15 个显式示例列表不变（`xianjue-fx` 为带 `.gitignore`/`build.py` 的构建项目，不在默认列表；作者在构建产物上报告 0/0）。
- 示例数量变化：顶层 `mod.ini` 仍 20；新增的 `xianjue-fx/examples/relink/mod.ini` 位于第 4 层 → 递归 **21**。`xianjue-fx` 是**构建项目**（Zig 0.15.2 + Python 3.12/NumPy；可选 Vulkan）；源模板 `mod.ini` id=`xianjue-fx-demo`、目录名 `relink`、无 `xjfx.dll`，直接 `rmod_check` 报 2 个预期错误；构建产物在 `examples/xianjue-fx/build/runtime_mods/<id>`。

## 2. 实测输出（RM-Tools 公开 `3a69278` + Relink `34caff4e`）

| 命令 | 输出/结果 |
| --- | --- |
| `rmtool catalog --json` | 21/23/**67**/**195**/**193**/21/15（不变） |
| `rmtool list <Relink>/sdk/runtime-mod/examples --json` | `mods 20`（包装上游 `rmod_list`，只扫顶层） |
| `rmtool coexist <Relink>/sdk/runtime-mod/examples --json` | `rm 21 forge 0 warnings 0`（递归扫描） |
| `rmtool load-plan <Relink>/sdk/runtime-mod/examples --json` | `ok false mods 20 problems 1`（`town: missing or mismatched mod id 'relink-town-demo'`；`xianjue-fx` 模板未被 `rmod_list` 列出） |
| `rmod_check sdk/runtime-mod/examples/xianjue-fx/examples/relink` | `2 error(s)`: `mod.ini: id 'xianjue-fx-demo' does not match folder name 'relink'`、`missing native library 'xjfx.dll'`（源模板预期；构建产物 0/0 为作者验证） |
| `rmworkbench --self-test --relink <abs> --workspace <abs>/examples`（`.work/build-public`，公开 `3a69278`） | rc0：`mods=21 ... find=ok archive=ok`；`state.mods`（递归）与 `coexist` 21 一致 |
| `rmworkbench --self-test-authoring ...` | rc0：`mods=21 ready=19 templates=14 available=14 edges=2 problems=2`（town 未构建 + xianjue 模板） |
| `python3 -m unittest discover -s tests`（默认） | `Ran 727 tests ... OK (skipped=46)` |

## 3. 文档/工具调整

- 无需改 `rmtool`/Workbench 代码：`catalog`/`check`/`audit`/`inspect`/`release` 动态读取 Relink 权威源；`coexist`/Workbench 递归扫描为既有设计，`--self-test` 内部一致（21=21）；`list`/`load-plan` 沿用上游 `rmod_list` 顶层语义（20）。
- README/ROADMAP/workbench README/CHANGELOG/`examples/README.md` 更新：递归 21 / 顶层 20、`--self-test` `mods=21`、`--self-test-authoring` `mods=21 ready=19 problems=2`、xianjue-fx 构建项目/源模板非 drop-in 说明；新增本证据。
- 限制/未验证：xianjue-fx 的 Zig 构建、Vulkan 深度层、Windows 实机与构建产物 `rmod_check 0/0` 采信 PR 作者记录（本机无 Zig/Windows/Vulkan；PR 自述已验）；Linux 仅运行了 Relink 侧 clang C 测试（core/relink PASS，见 Relink `docs/evidence/2026-12-31-pr82-xianjue-fx.md`）。工具未自动跳过 `xianjue-fx/examples/relink` 模板（保留“递归扫描如实反映工作区”的语义；如用户仅需上游顶层示例，可用 `rmtool list` 或只把构建产物放入 `runtime_mods/`）。

## 4. 相关提交

- RM-Tools：本证据与文档同步（commit 见 `git log -- docs/evidence/2026-12-31-relink-pr82-sync.md`）；公开仓库 `main`，Actions 随 push 运行。
- Relink：`34caff4e`（PR #82 merge）、`90125369`（HAP 许可同步修复，`make ci` 恢复 rc0）、`16729a9e`（PR #82 证据/文档，docs 109/0）。
