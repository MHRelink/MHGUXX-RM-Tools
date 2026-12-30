# 2026-12-31 剩余清单交付与评估（第二十/二十一批 + U28–U33）

> 本批在 provider/controller 模板（第十八批）与 Builder 12 类型（第十九批）之后，补齐 Workbench 发布异步/自动预填/大归档基准（第二十批）与编辑器替换/正则/多文件查找（第二十一批），并评估 Relink U28–U33。以下为汇总与如实边界。

## 1. 本批完成

| 项 | 交付 | 测试/证据 |
| --- | --- | --- |
| 模板 provider 生态 | `lua-provider`（`provides = rm-example-lib`）、`lua-consumer`（`[dependencies] rm-example-lib = >=1.0.0`）；真实 `deps`/`load-plan` 别名解析/排序；模板 14→17、预设 28→29（`controller-v1-lua`） | `test_provider_controller_templates.py` 18 tests；`2026-12-31-provider-controller-templates.md` |
| 独立 controller / 原生 monster | `lua-controller`（`rm.register_controller_v1(update,hud,monster_hook)`，`rmod_check 0/0`，Lua mock host 验证）；Native v17/WASM 对照文档；**原生 monster 仍不支持/手写**（需 GU 资源/行为/动作图，无头不可验证） | 同上 |
| Workbench town 等新类型表单 | Builder 单条表单覆盖 `content new` 全 12 类：item/armor/weapon/style/quest/map/monster/recipe/amulet/effect_preset/trait_preset/town；`--builder-demo` 全 12 类 + `--builder-demo-run`；6 张截图 | `builder_more=ok`；`2026-12-31-workbench-builder-types.md` |
| 归档/校验进度条/取消/超大归档性能 | 4 个长动作后台 worker + 不确定动画进度条 + 已用时间 + `取消`（POSIX 进程组/Windows Job Object 终止子进程树；无部分结果、清理 staging、并发拒绝、reset/退出 join）；36 MiB 基准（归档 1.74–3.18 s、verify 0.37–0.46 s 热缓存、只打包 1.54–2.78 s）；结论无需优化（流式/去重复读留待后续） | `archive_async=ok prefill=ok large_archive=ok`；`2026-12-31-workbench-archive-async.md` |
| 归档索引自动预填校验 | `--archive --with-index` 成功 / `verify-archive` 成功（同目录有 index）→ 自动填 `校验索引签名` 索引/签名/公钥；手填不覆盖 + 显式 `从归档结果填入索引校验`；`reset_release` 清结果/来源保留输入 | 同上 |
| 编辑器替换/正则/多文件查找 | 查找栏 `替换为`/`替换`/`全部替换`/`正则`（`$1–$9`/`$&`/`$$`、单步撤销/重做、无效正则保护、只读禁用、5000 上限）；Files `工作区搜索`（只读扫描 + 点击跳转只读高亮；无多文件替换）；`--replace/--regex/--match-case/--multifind`；6 张截图 | `replace=ok multfind=ok`；`2026-12-31-workbench-replace.md` |

## 2. 合并与最终验证

- 提交链：`47f645b`（provider/controller）→ `0944677`；`fc64525`（Builder）→ `7de3387`；`b6b3206`（异步/预填/基准）→ `cb5bf77`；`4f31d47`（替换/正则/多文件）→ `27b9e62`；文档 `743c51b`。
- 主树重建 `.work/build-main`：`--self-test --ports` rc0 → `... archive=ok archive_sign=ok release_pack=ok index_verify=ok agent=ok builder_more=ok archive_async=ok prefill=ok large_archive=ok replace=ok multfind=ok`；`--self-test-authoring` `mods=23 ready=21 templates=17 available=17 edges=2 problems=2`；`--tab 0..15` 冒烟 rc0。
- 全量 Python：默认 **850 tests OK（56 skipped）**；`MHGUXX_RELINK=<Relink>` **850 OK（0 skipped）**。
- 公开仓库 Actions（`743c51b`）：`RM tools tests` **`52854219336` 6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；850 tests）；`RM Workbench build` **`52854219341` ubuntu-latest + windows-latest 均 success**（Windows 覆盖 async Job Object、Builder、replace/multfind、Agent 页）。
- 文档：README/ROADMAP/TUTORIAL/CHANGELOG/ARCHITECTURE/workbench README/例子与各证据同步；链接 0 断链。

## 3. Relink U28–U33 评估（未实现，需运行时/宿主/实机；本批仅工具侧）

| 编号 | 状态 | 为什么本轮未做（阻塞/前置） | 已有/可复用 |
| --- | --- | --- | --- |
| U28 32-bit 内容/实例 ID | 未实现 | `RmClaim.id`/`RmInstance.content_id` u16；guest 武器/防具/道具/风格/怪物/地图/图标 + 存档 + WID2/TAG 网络均 u16/u8；按 ABI policy 不改 v17，需独立导出或 v18 协商 + guest 表/存档/协议改动；无实机无法验收 | `RmCatalogV1` 字段已 u32（catalog-only 可先扩 host 侧）；RD 见 `2026-12-30-registry-limits.md` |
| U29 >255 私有图标槽 | 未实现 | guest `register_icon(u8)`/`Weapon.icon u8`/draw u8/WPN9 旧服务全链路 u8；需全链 u16 + WPN9 v2/新服务 + 实机；当前 128..255 为硬上限（0..127 原生图集） | `2026-12-30-registry-limits.md`、API §5.3.1/§8 |
| U30 环境/入口分离 | 未实现 | Relink 无 dedicated/headless 服务端运行时；`runtime_mods_init` 在客户端主进程（渲染/HUD/触控已初始化）；需服务端模式 + 独立入口/筛选 + 按环境禁用 API + 无头/服务端验证 | 加载器依赖/诊断证据 §4 |
| U31 联机协议核对 | 未实现 | 无会话级 mod 握手（LDN 包/转发由模组自带）；需协议字段、拒绝/降级策略、双实例网络验证；涉及联机协议/存档兼容 | 同上 |
| U32 生命周期阶段 | 未实现 | 现只有 `mhgu.define→finalize` 冻结、native/WASM `rmod_init` 与内部 ready；需三端统一阶段 API/宿主队列/回滚/能力矩阵/新导出 ABI + 实机；热重载前置 | 同上 |
| U33 离线数据/配置/热重载/审计 | 部分落地 | 已有 RM-Tools 批量/发布/索引/安装/模板、`rmod_check/list/pack`、F1 分组设置/重置、固定布局；缺统一离线清单/图标槽位/派生树入口、配置导入导出、可选热重载（依赖 U32）、特效/音效/怪物行为/UI provider 全量审计 | 本仓库 `content`/`release`/`index`/`install`/`agent` 工具可继续承载离线入口 |

> U28–U33 均为 Relink 运行时/宿主架构或实机验收项，需要改 `runtime/`、guest 表/ABI、存档/网络协议并在真实游戏（Windows/Linux 实机）验证；在工具仓库单方面实现会产生不可验收的半成品，故本批只做评估并保持 RD 文档现状。工具侧可直接承接的 U33 子项（统一离线清单/导出入口、配置导入导出命令、provider 审计清单）可作为后续独立任务。

## 4. 仍未做（工具侧后续候选）

- Workbench：只打包+索引/签名组合；真实进度百分比/阶段（可选）；`verify` 流式/去重复读（当前基准可接受）；编辑区实时语法着色 overlay/撤销历史持久化/跨文件替换（非当前目标）；Workbench 真实 Windows/macOS 桌面点击（取消/替换/输入法）。
- 外部 Agent：真实 Claude Desktop/Cursor/DSH GUI 会话；MCP progress/cancel/resources/prompts 扩展（非当前目标）。
- 内容：原生 monster 内容构建器（仍手写/无头不可验证）；RM 内容模板实现（`effect_presets`/`trait_presets` 自定义 provider）；`item` 绑定（后端不支持）；town native 旅行配对/F1 菜单、资源内容/载体校验；本地模板/独立 controller 真实游戏内验收。
