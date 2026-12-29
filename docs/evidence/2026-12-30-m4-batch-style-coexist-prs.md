# PR #71–#75 评审合并、上游再同步（第三批）、批量 style、coexist、Workbench 签名 UI（2026-12-30）

## 1. `MHGUXX-Relink`：PR #71–#75 评审 + 合并

| PR | 内容 | PR head | 合并提交 |
|---|---|---|---|
| #71 | WASM LDN endpoints：`rm_net_ldn_open_bound` / `rm_net_ldn_recvfrom`（真实绑定端口/收包来源） | `82f407e2` | `e12d89e2` |
| #72 | GU：零狩技槽风格在任务柜台不误报“未装备狩技”（只改 zero-count 提醒路径） | `1e79bfe9` | `b6b05890` |
| #73 | Runtime Mods：`MHGU_RM_HOOK_STATS=1` 选项式每 hook 流量/跳过统计（F1 诊断 + 关闭时日志摘要） | `82a75fe2` | `64da44d1` |
| #74 | Runtime Mods：LDN UDP 端口重叠诊断（同端口模组/句柄，只读） | `93f556da` | `5929e463` |
| #75 | Runtime Mods：LDN 连接状态/虚拟地址/延迟补偿开关（`rm_native_net_ldn_status_v1` / Lua `rm.net_ldn_status` / WASM） | `cec8ede3` → `06184ee9` | `d59841c0` |

- **真实交互缺陷（评审发现）**：#74 与 #75 都扩展 `tests/test_runtime_mod.c::test_net_ldn_api`；GitHub 自动合并文本无冲突，但 #75 的 status 测试在末尾 `rm_net_ldn_bind(NULL)` 解绑后，#74 的共享端口测试以空 ops 调用 `rm_host_net_ldn_open` → `test-runtime-mod` 13 项失败（2244 checks）。修复为测试内 2 行重绑 `rm_net_ldn_bind(&ops)`（`tests/test_runtime_mod.c:3374`），产品代码未改；#75 分支用 maintainer 编辑把 `master` 合入 fork 分支（fast-forward `cec8ede3..06184ee9`，无 force），测试树与最终 master 树一致（`1609b651`）。
- 验证（最终 `d59841c0`）：`make -j12` exit 0；`make ci` exit 0——`test-native-abi`、`test-layering`、`docs-links 97/0`、`test-audio-pack` 57/0、`test-rmod-sdk`（25 check + 15 examples 0/0）、`test-runtime-mod` 2244/0（LuaJIT 与 Lua 5.4）、`test-mod-shaders`、`test-touch-buttons`、`test-settings-locale`；`make test-gu-content` exit 0（含 MHGU_JIT=0/1 与 mixed 3-arg）；`make RM_WASM=0 test-runtime-mod` 1816/0；`make test-settings-panel` OK。
- 评审结论：5 个 PR 均无阻塞问题；#71 保持旧 WASM imports 兼容；#72 仅零容量提醒路径且旧 StyleRegistryV4 回退保留；#73 仅 opt-in 统计、`RmHostApi`/ABI 不变；#74 只读诊断；#75 新 optional export + 结构尺寸静态断言（`RmNetLdnStatusV1` 28B；`RmNativeNetLdnV1` 48B/`RmHostApi` 不变）。
- 已知后续（非阻塞）：`docs/RUNTIME-MODS-NATIVE-ABI-POLICY.md` 未补 `rm_native_net_ldn_status_v1` 小节；英文 native interface 块只列 `rm_native_net_ldn_v1`；`make ci` 不含 `test-gu-content`（既有）。
- 合并后 `MHRelink/MHGUXX-Relink` open PR = 0。RecompLauncher（启动器）#1986/#1987 不属本组织且当前账号只有只读权限，未处理。

## 2. 上游再同步（第三批）：`5e455a82`

- 合并 `upstream/master` 3 提交：`834b001e`（Mods: old merged archives are removed, and the game's own files' stamps don't count——`arcmerge`/`platform`/`romfs`/`test_settings_panel`）、`1839fbc6`（Item bar: the wheel plays the game's sound and opens the bar for a moment，#621）、`f60c7d69`（Item bar: after a wheel notch it stays open for half a second，#621）。
- 冲突与解决：
  - `runtime/hle/itembar.c`：本 fork 的触控/0.6 s 等待与上游 HUD peek/音效（`PEEK_NS` 500 ms、`TURN_NS`、`MHGU_ITEMBAR_LOG`、`bar_open`/`ui_sound`/`hud_hunter`/`hud_prowler`）合并；`turn()` 提交后写 `g_peek_bar`/`g_peek_ns`/`g_turn_ns` 再解锁；保留 touch/steps 与上游全部 HUD 行为。
  - `tests/test_settings_panel.cpp`：保留 fork 触控/运行模组测试改动 + 上游 `arcmerge` 平台桩（`plat_list_dir`/`plat_use_begin`/`plat_use_share`）。
  - `docs/STATUS.md`：保留 fork 全文 + 追加 `## 上游同步 2026-12-30（第三批：旧合并归档清理 / 道具栏滚轮）`。
- 验证：`make -j12` exit 0；`make ci` exit 0（`test-runtime-mod` 2244/0、all sub-targets）；`make test-settings-panel` OK；`make test-gu-content` OK；`git diff --check` clean；已 push `origin master`；`origin/master == master == 5e455a82`；`upstream ahead 0`；备份分支 `backup/pre-upstream-2026-12-30c`。
- 限制：无真实游戏/双实例 LDN/道具栏验收（上游行为）；合并后未重跑 `make test-gu-content` 之外未覆盖的 GU 真机。

## 3. RM-Tools 第四批

### 3.1 `content batch` 支持 `style`（batch-style）

- `rmtool/batch.py`：`type` 接受 `content.CONTENT_TYPES`（item/armor/weapon/style），可混合或纯 style。Style 键：`content_key`（完整键）/`key`（别名）/字符串 `id` slug（小写 → `<mod>:style/<slug>`）；省略 → `<mod>:style/<n>`（第 n 个 style 条目，1 起）；数值 `id` 拒绝（“styles have no native integer ID”）。字段：`name`/`name_locales`、`description`/`description_locales`、`base`（默认 guild；`null`/`""` 省略）、`kinds`（默认 gs；`null`/`[]`/`""` 省略=全部）、`art_slots`、`arts`、`style_id`；未知/跨类型字段、重复键、重复 JSON 字段拒绝；item/armor/weapon 输出与校验字节不变；单一 `mhgu.finalize()`；暂存/检查/发布逻辑不变；`content batch --help` 更新。
- 示例 `examples/workshop-kit-style.json`（2 条 style：`id:"valor-ls"` + metadata-only；真实 Relink `rmod_check 0/0`）：keys `workshop-kit-style:style/valor-ls` 与 `workshop-kit-style:style/2`。
- 测试：`tests/test_batch_style.py` 25（21 便携假 Relink/stub check + 4 可选真实 SDK/Lua）；真实 `rmod_check 0/0`（混合示例+style、纯 style）；真实 `mhgu.lua` harness（lua + luajit）：混合 → 1 weapon、2 styles、hooks 0、register_content 调用、style ready；纯 style → 0 weapons、2 styles、无 register_content。更新 `tests/test_content_style.py` 的 batch 断言块（style 现被接受）。

### 3.2 可选只读 `rmtool coexist`（coexist-dev）

- `rmtool/coexist.py` + CLI `coexist [PATH ...] [--json]`：只读扫描 RM mod（`mod.ini`，kind lua/native/wasm）与 Forge 产物（`.nro`、`mods/` 布局中的 `.nro`/`romfs`/`nativeNX`/`plugins`、qualified `plugins/`、`forge*` 证据目录、`recomplauncher.json` 启动器元数据）；输出 `rm{count,mods,dirs}`、`forge{count,artifacts,dirs}`、`both_present`、`warnings`、`errors`；exit 0 扫描完成（`both_present`/警告不失败），exit 2 路径缺失/非目录/不可读；无 `--relink`；不写/不删/不执行/不读 `.nro`；不跟随符号链接；有界 BFS（深度 10/3000 目录/30000 条目）。
- 真实只读验证：`examples` 19 RM（16 lua/1 native/2 wasm）/0 Forge；Relink 根 107 RM/0 Forge（`forge-bridge`/`forge-content-c`/`poc/forge-bench` 无误报）；`build/`（13G data/cache 跳过）0/0；混合临时目录 2 RM/6 Forge（2 `.nro`、`mods/`、2 `plugins/`、`recomplauncher.json`）/`both_present=true`/exit 0/无写入。
- 测试：`tests/test_coexist.py` 30（26 便携 + 4 可选真实检出）+ `tests/test_rmtool.py` 5 CLI（`test_rmtool` 61）。
- 边界：启发式，不验证 Forge NRO/版本/签名/加载顺序；`.nro` 在 RM mod 内也标记并提示（可能 scoped companion）；`forge.count` 为产物数非 mod 数；`recomplauncher.json` 仅为元数据、不使 `both_present` 为真；Windows reparse/权限分支仅代码与 Linux 测过；无 Workbench 页面。

### 3.3 Workbench 签名字段（workbench-sign）

- Release 页：
  - Index：`Signing key (--sign-key)` + 文件选择 + `Use Pack key`（显式复制打包页私钥，不隐式复用；空=不签名）；`Signature output (--sig-out)`（空=默认 `<out>/index.json.sig`）；`--sig-out` 无 `--sign-key` 客户端拒绝；结果 `signature: <path> (ed25519, signed)|none`；缺 crypto/缺 key/已存在等错误显示。
  - Install from index：`Index signature (--index-sig)`（显式优先；为空且 Pack pub 非空时自动识别已有 `<index>.sig`；空且无 sibling=不验证；`--index-sig` 无 pub 客户端报错）；签名成功自动预填 Install（不覆盖用户输入；切换路径/无签名重建时清理自身预填）；结果 `index_signature: <path> (ed25519, verified)|none`。
- 自检：`--self-test` 追加 `sign=ok`（纯 helper/argv/派生/守卫/格式化/预填/错误解析 + 缺 key 致命路径；**不写 index/不安装/不写 workflow**）；`--self-test-install/authoring/locale` 全过。
- 真实 CLI 契约（harness）：signed index `--sign-key --sig-out --pub --force`、默认/自定义 sig 验证、install `--index-sig` dry-run/真实/篡改 rc1、无 `--index-sig` 则 `index_signature=null`、`--sig-out requires --sign-key`、`--index-sig requires --pub`、缺 key rc2。
- 截图：`docs/evidence/2026-12-30-workbench-release-signing.png`（Lead 重建 `.work/build-wb4`，`--tab release --select hello-f1`；14 标签、Index 签名字段、Install 索引签名字段、Author CI 同屏；中文）。
- 限制：Workbench 不生成密钥（用 Pack Keygen/CLI）；`release --with-index --key` 仍 CLI-only；HMAC `--key` 未暴露；自检不跑真实 index/install 写入（另由 harness/CLI 验证）；Windows 仅编译+自检（CI）。

### 3.4 Lead 集成与验证

- 全量：默认 `python -m unittest discover -s tests` → **514 tests OK（skipped=15）**；设 `MHGUXX_RELINK` 时 15 个可选真实测试全跑（内容/共存）；`test_rmtool` 61、`test_batch_style` 25、`test_coexist` 30、`test_content_style` 33。
- 真实：`content batch examples/workshop-kit-style.json` → `ok=true`、2 entries、`check.rc=0`；`coexist .work/ex-style` → 1 RM/0 Forge；Workbench `.work/build-wb4` 重建（含 `create_panel` hint 文案“items, armor, weapons and styles”）→ `--self-test` 无/带 ports：`… release=ok ci=ok sign=ok`（带 ports 另 `ports=6 ports_check=ok ports_render=ok ports_cmd=ok`）；`--self-test-install/authoring/locale` 通过；截图（Lead）`.work/lead-release3.png` → `docs/evidence/2026-12-30-workbench-release-signing.png`。
- 文档：README（coexist/批量 style/Workbench 签名字段/514 tests/第四批/剩余/截图）、AUTHORING（batch style 表/键/字段/示例、coexist 节、示例链接）、TUTORIAL（批量 style、Workbench 签名字段/JSON 批量 style）、examples/README（新增 `workshop-kit-style.json`）、ROADMAP/ARCHITECTURE/CONTRIBUTING（计数与交付/限制）；`rmtool/content.py` 注释更新；`workbench/src/create_panel.cpp` hint 更新。

## 4. 跨平台 CI（临时镜像 `MEKCCK/rm-tools-ci`）

- 首次（`3d4cc40`）：`RM Workbench build` run **`52607609119`** ubuntu+windows 均 success（自检 `sign=ok`）；`RM tools tests` run **`52607609113`** 仅 Windows 失败 1 项：`test_batch_style::test_style_only_batch_minimal_output` 用 `str(relative_to)` 在 Windows 得到反斜杠路径 → 改为 `.as_posix()`（仅测试）。
- 修复后（`b6a10fc`）：`RM tools tests` run **`52608322020`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**514 tests**；Windows skipped=24 为符号链接/权限/真实检出可选测试）；`RM Workbench build` run **`52608321798`** **ubuntu + windows 均 success**（完整自检含 `ci=ok sign=ok`；Windows 编译含新增签名字段）。
- 本地：默认 514 tests OK（skipped=15）；设置 `MHGUXX_RELINK` 后 514 tests OK（0 skipped）；真实 `examples/workshop-kit-style.json` batch `rmod_check 0/0`；Workbench `.work/build-wb4` 重建 + 自检/截图。
