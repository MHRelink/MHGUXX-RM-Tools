# mhgu-mods MIT 署名核对、HAP 许可打包、SDK 更新评估、上游再同步与旧 SDK 共存提示（2026-12-30）

## 1. MIT 署名核对（`super-wzk/mhgu-mods`）

- **许可证文本**：`MHGUXX-Relink/runtime/gu/LICENSE-MIT` 与 `super-wzk/mhgu-mods` 当前 `LICENSE` **逐字节相同**（sha256 `0f9c49daf39b…`；MIT 正文 + `Copyright (c) 2026 super-wzk and mhgu-mods contributors`）。
- **已有署名**：`THIRD_PARTY_NOTICES` 含完整 MIT 正文、mhgu-mods 条目、accel-axe（knivesphere）署名、移植基准 `2a3a72b1…` 与更新至 `0f76432b…`；`Makefile` 的 `build/licenses/` 打包 `LICENSE.txt` + `THIRD_PARTY_NOTICES.txt`（PC 二进制旁）；Android `android/apk.mk` 从 `$(B)/licenses` 复制到 APK `assets/licenses/`（现有 APK 已核对含这两份）。
- **修正（`a4184f54`，已 push `MHGUXX-Relink`）**：
  - `THIRD_PARTY_NOTICES`：mhgu-mods 主链接由 fork `a3905579045-alt/mhgu-mods` 改为规范上游 `github.com/super-wzk/mhgu-mods`，注明 PR #41/#42 后续工作与 accel-axe 署名经该 fork；明确适配基准 `2a3a72b1`、更新至 `0f76432b`，**之后的 Newtype/装备系统等提交未在此适配**（以后移植时更新）；章节标题改为现存的 GU 适配/怪物/装备/菜单/战斗/存档/DSL 子集，并保留已移除内容端口/转换器的归因。
  - `runtime/gu/README.md` §Source：链接改为 `super-wzk/mhgu-mods/tree/<rev>`，注明 fork 来源与 `0f76432` 之后未适配。
  - `README.md` §许可证：补 mhgu-mods 段落（MIT、Copyright、accel-axe knivesphere、基准/更新提交、`runtime/gu/LICENSE-MIT` 与 `THIRD_PARTY_NOTICES`）。
- **HAP 许可缺口（本轮修复，`a9330ee5`，已 push）**：原 `ohos/ohos.mk`/`ohos-x86_64.mk` 的 `licenses: ;` 使鸿蒙 HAP 不带许可文本。修复：
  - 新增跟踪文件 `ohos/mhgu-hap/entry/src/main/resources/rawfile/licenses/LICENSE` 与 `THIRD_PARTY_NOTICES`（HAP 组装时随 rawfile 打入；内容与根目录逐字节一致）。
  - `Makefile` 新增 `test-license-bundle`（`cmp` 校验副本）并加入 `make ci`。
  - `README.md` §许可证、`docs/PORT-OHOS-MIGRATION.md` 新增分发与许可说明；OHOS mk 注释更新。
  - 验证：`make test-license-bundle` OK；`make test-docs-links` 97/0；`make ci` exit 0（`test-runtime-mod` 2244/0）。
  - 限制：本机无 OHOS 工具链，未实际 `hvigor` 重打 HAP；rawfile 复制由构建系统自动打包（路径在现有 `rawfile/` 下，已有 `touch-icons/LICENSE` 等资源），仍建议真机/工具链验证一次；旧 HAP 需重打才含许可文本。
- **RM-Tools 自身**：不含 mhgu-mods 代码（`third_party/` 仅 ImGui/nlohmann，各自 LICENSE 已在）；无需改。

## 2. SDK 更新评估（`mhgu-mods` `11c32cc2`）

- `super-wzk/mhgu-mods` main = `11c32cc2`（2026-12-29 15:35Z），相对参考提交 `0f76432`：**+52 commits / 300 files**。主要：`plugins/equipment-newtype`(134)、`crates/equipment-newtype-core`(47)、`docs/design`(41)、`crates/mhgu-sdk`(32)、`crates/mhgu-ui`(12)、`equipment-newtype-api`(6)、`accel-axe`(6)、`dual-blades-extreme`(5)、`mhgu-resource`(3)、`mhfz-sdk`(2)。
- 性质：Newtype 装备系统/技能/UI 内容插件 + SDK 内部扩展（装备会话、自定义物种资源行、猎人笔记容量等）；**RM API / `mod.ini` / `mhgu.*` / `rmod_check` 契约未变**（Relink 无 newtype 适配）。
- 结论（按用户指示“不补 API，API 由其他开发者补齐”）：**工具不需要继续参考它补 API**；本仓库只保持署名与参考提交准确（已注明适配至 `0f76432`，后续未适配）；`coexist` 已把旧 `mhgu-sdk.nro`/`mhgu_sdk_runtime.nro` 作为旧 SDK 内容插件单独提示（见 §4）。

## 3. 上游再同步（第四批）：`827ed104`

- 合并 `upstream/master` 提交 `2b59a10b`（Menu mouse: the equipment box keeps the pointer on every slot, item box grids shipped，#610；`runtime/hle/menuptr.c` +15/-1、`runtime/hle/menuptr_table.h` +8/-6、`tools/menus_table.py` +6/-2）→ merge `827ed104`，**无冲突**；备份 `backup/pre-upstream-2026-12-30d` @ `5e455a82`。
- 验证：`make -j12` rc0（`1.0-preview-39-g827ed104`）；`make ci` rc0（`test-runtime-mod` 2244/0、docs 97/0 等）；已 push；`origin/master == 827ed104`。
- 说明：GitHub 上 MHGUXX-Relink 的 push 触发 run 仍停在 12-28（Actions 额度/触发策略原因，fork 的 Actions 不可用），本地 `make ci` 已覆盖；`MHGUXX-Relink` fork 的 Actions 在组织外/不可依赖。

## 4. `coexist` 识别旧 `mhgu-sdk` 内容插件（D）

- `rmtool/coexist.py`：`LEGACY_SDK_NRO_NAMES = {"mhgu-sdk.nro", "mhgu_sdk_runtime.nro"}`，按 basename 大小写不敏感精确匹配；命中时在 `warnings` 中（扫描/manifest 警告之后、launcher/both 之前）插入：
  `legacy mhgu-sdk content plugin(s) detected: <paths> (mhgu-sdk.nro / mhgu_sdk_runtime.nro, shipped by super-wzk/mhgu-mods and older content packs): legacy mhgu-sdk content and RM registrations share the same GU tables, and a later conflicting ID in the same table is rejected — use distinct content IDs and back up the entire save directory before switching or mixing modes; see upstream docs/FORGE-COEXISTENCE.md §2 and docs/RUNTIME-MODS-API.md §5.3.8`（`<paths>` 最多 5 个 + `(+N more)`）。
- JSON 向后兼容：`artifacts` 仍 `{path,type}`，legacy 文件仍 `type:"nro"`；`forge.count`/`both_present` 语义不变；exit 0、`errors=[]`。仅精确匹配触发（`mhgu-sdk-extra.nro`、`mhgu-sdk.nro.bak` 不触发；大写 `MHGU_SDK_RUNTIME.NRO` 触发）。
- `cli.py`：`coexist --help` 增补说明（行为不变）。
- 测试：`tests/test_coexist.py` 30 → **34**（+3 scanner +1 CLI；含普通 NRO 不误触、大小写、legacy-only 无 `neither`/无 both、legacy 在 RM mod 内的警告顺序、混合演示）；`tests.test_coexist` 34 OK（默认 skipped=4；真实 `MHGUXX_RELINK` 时 34/0 skipped）；`tests.test_rmtool` 61 OK；全量 **518 tests OK**（默认 skipped=15；真实 Relink 时 0 skipped）。
- 演示：`runtime_mods/hello-f1` + `mods/Legacy/romfs/nativeNX/plugins/mhgu-sdk.nro` + `recomplauncher.json` → `rm.count=1`、`forge.count=4`、`both_present=true`、`errors=[]`、exit 0；warnings 5 条（legacy → launcher → both ×3），human 保持只读/人工复核提示；legacy-only 仅 1 条 legacy 警告；无 `.nro` 读取/写入。
- 限制：启发式，不验证 Forge/NRO/旧 SDK 版本与真实冲突；无真实旧 `mhgu-sdk.nro` 样本（合成文件名 + 真实 RM examples）；Windows 仅 CI 测试（符号链接/权限跳过）。

## 5. 状态

- `MHGUXX-Relink`：`master = origin = a9330ee5`；`upstream ahead 0`；工作区 clean；最近提交：`a9330ee5`（HAP 许可）← `a4184f54`（MIT 署名）← `827ed104`（上游同步 `2b59a10b`）← `5e455a82`（第三批）。
- `MHGUXX-RM-Tools`：D 改动 + 文档 + 证据提交后 CI 验证（见下）。
- 版本引用：mhgu-mods 适配基准 `2a3a72b1`、更新至 `0f76432b`；上游当前 `11c32cc2`（未适配 Newtype，工具不追 API）。
- 启动器 PR（RecompLauncher #1986/#1987）：不属本组织、本账号只读，未合并；MHGUXX-Relink open PR = 0（#71–#75 已全部合并）。

## 6. 跨平台 CI（提交 `e0213b7`，临时镜像 `MEKCCK/rm-tools-ci`）

- `RM tools tests` run **`52610290952`**：**6/6 jobs success**（ubuntu/windows × Python 3.10/3.12/3.13；**518 tests**；Windows skipped 为符号链接/权限/真实检出可选测试）。
- `RM Workbench build` run **`52610290968`**：**ubuntu-latest + windows-latest 均 success**（完整自检 `… release=ok ci=ok sign=ok`；`--self-test-install/authoring/locale`；Windows 编译含签名字段与 `create_panel` hint）。
- 本地：默认 518 tests OK（skipped=15）；设置 `MHGUXX_RELINK` 后 518 tests OK（0 skipped）。
- 临时仓库已删除；`.work/` 清理；`/tmp` 无我方文件。
- `MHGUXX-Relink`：`master = origin = a9330ee5`、`upstream ahead 0`、clean；`make ci`（含 `test-license-bundle`）通过。
