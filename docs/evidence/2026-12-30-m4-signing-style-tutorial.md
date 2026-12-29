# M4 第三批：Ed25519 索引签名、style 构建器、Workbench 分发/CI/预检、教程+示例、上游再同步（2026-12-30）

## 交付

| 工作流 | 文件 | 结果 |
|---|---|---|
| 索引签名（dist-sign） | `rmtool/distribution.py`, `rmtool/release.py`, `rmtool/cli.py`, `tests/test_distribution.py`（37）, `tests/test_release.py`（36）, `tests/test_rmtool.py`（56） | 分离签名文件 `index.json.sig`（`ed25519:<base64>` 对索引原始字节）；`index --sign-key [--sig-out]`（仅 rc0 有效索引签名；`--force` 覆盖/清旧签名；缺 `cryptography` 提示）；`release --with-index --key` 自动签 `index.json.sig` 并写入 `index.json`/`RELEASE.md`；`install --index-sig + --pub` 在解析/上游调用/写入前验签（篡改/错公钥/格式错 → exit 1 不触碰目标；缺 pub → fatal 2；`index_signature` 报告）；缺 crypto 时测试 skip；tests CI 新增 `pip install cryptography` |
| style 构建器（content-style） | `rmtool/content.py`, `tests/test_content_style.py`（33：26 便携 + 7 可选真实） | `content new --type style`：`mhgu.style` 静态非 custom；`--base guild..valor\|0..5`（默认 guild，`""` 省略）、`--kinds` 14 别名/7..21（默认 gs，`""` 省略，emitted numeric）、`--art-slots 0..3`、`--arts 0..65535`、`--style-id 10..65535`（省略自动分配）；`--id` 可忽略；默认 key `<mod>:style`；`TYPES` 保持 3 元（batch 仍 item/armor/weapon）；真实 `rmod_check 0/0` + 真实 `mhgu.lua` Lua/LuaJIT harness（finalize、style_id claim/alloc、6 base、minimal host、无 hooks/native 批次）；限制：单独 style 不激活、需同模组非 native 武器绑定 `style="<key>"` |
| Workbench（workbench-dist2） | `workbench/src/main.cpp`, `workbench/README.md` | Release 页新增可折叠 **Index / Install from index / Author CI**（`rmtool index`/`install`/`ci init`；`--pub`/`--force`/`--dry-run`/`--relink-ref`；按 cwd 解析输出目录、dest=`<game>/runtime_mods`；合并流 JSON 解析；仅显式点击；自检用真实 `ci init --dry-run` 夹具 + 错误路径 + 纯 helper 断言，**不写 index/不安装/不写 workflow**）；Ports 表单 `Fill / Validate / Run`（`Validate` 插入 `--dry-run` 走真实 CLI 预检，不写输出）；`--self-test` 追加 `ci=ok`；14 标签保持 |
| 教程/示例（docs-tutorial） | `docs/TUTORIAL.md`, `examples/{workshop-kit-localized.json,workshop-kit-armor-set.json,enabled.txt.example,README.md}`, `docs/evidence/2026-12-30-tutorial-examples.md` | 12 节教程（中文+英文摘要；67 次 CLI 调用实测、11 次预期非零）；localized batch 5 entries、armor-set 7 entries 均 `rmod_check 0/0`；`enabled.txt.example` 经 `load-plan` 验证（顺序/`# off:`/未列出默认启用）；负例（rarity/kire/defense 越界、重复、未知字段等）rc2 无落盘；style 补验；索引签名/验签流程实测 |
| 上游再同步（upstream-sync2） | `MHGUXX-Relink` | 合并 upstream 2 新提交（`c3411779`、`5ac30f67`：Late join 交付/补给箱）→ merge **`ea74d0c8`**；仅 `docs/STATUS.md` 冲突（保留 fork + 追加同步记录）；`latejoin.c` 与 upstream 一致；`make -j` + `test-midjoin`/`test-layering`/`test-docs-links`/`test-settings`/`test-settings-locale` + **`make ci` exit 0**；已 push `origin master`；backup `backup/pre-upstream-2026-12-30` |
| Lead 集成 | `rmtool/cli.py`（style flags）、`tests/test_rmtool.py`（style CLI tests）、`.github/workflows/tests.yml`（cryptography）、README/AUTHORING/ROADMAP/ARCHITECTURE/evidence | 接线、独立验收、文档、CI |

## 验证（Lead 独立验收）

- 全量 Python：`make test` → **454 tests OK（skipped=7 为可选真实 style 测试；设置 `MHGUXX_RELINK` 后 `test_content_style` 33/33 通过）**。
- 真实 Relink（`1.0-preview-18-gea74d0c8`）：
  - style：`content new style-real --type style --name "Valor LS" --name-locale zh=勇气太刀 --base valor --kinds ls,db --art-slots 3 --arts 100,200 --style-id 60001` → `rmod_check 0/0`；生成 `mhgu.style` 字段正确。
  - 示例：`content batch examples/workshop-kit-localized.json`（5 entries）/`workshop-kit-armor-set.json`（7 entries）→ `ok=true`、`check.returncode=0`。
  - 索引签名：`release --with-index --key --pub` → `dist/` 含 `.rmod/index.json/index.json.sig/release.json/RELEASE.md`；独立 `cryptography` 验签 OK（64 字节签名）；`install --index-sig --pub --dest ...` → `ok/installed/verified/index_signature.verified/check.ok` 全 true；篡改索引一字节 → rc 1、`index_signature=null`、目标目录未创建。
  - Workbench 独立重建（`.work/build-lead4`，系统 SDL3 3.4.22）：`--self-test-install/authoring/locale` 通过；完整 `--self-test`（无/带 `--ports`）：`… release=ok ci=ok`（带 ports：`ports=6 ports_check=ok ports_render=ok ports_cmd=ok`）；截图 `2026-12-30-workbench-release-dist.png`（发布页三区+14 标签）、`2026-12-30-workbench-ports-validate.png`（Ports 表单 Fill/Validate/Run）。
- 上游 `MHGUXX-Relink`：`master = origin = ea74d0c8`；`make ci` exit 0；upstream ahead 0（同步时点）。

## 已知限制 / 文档差异（已同步或记录）

- style：静态非 custom；单独 style 不激活；无 moves/controller/gauge/custom；`content batch`/Workbench Builder 表单仍不含 style；生成模组捆绑 `lib/` 使 `audit` 风险恒为 `high`（非阻断，发布前审阅 hits）。
- 索引签名：签名只证明 `index.json` 完整性/来源，不替代归档内签名；`install` 仍独立校验归档 sha256/签名；未提供密钥轮换/多签/信任锚管理；Workbench 未暴露 `--sign-key`/`--index-sig` 参数（CLI 可用）。
- Workbench：自检不执行真实 index 写入/install/workflow 写入；真实写入路径由临时 harness/手工 CLI 验证；Install dest 固定 `<game>/runtime_mods`；CI Repo 需为 git 仓库根或其中模组目录；`Open output folder` 会创建不存在的目录。
- 教程：Windows 下部分 shell 辅助片段（`sed`/`printf`/`sha256sum`/`cp -r`）未逐条复跑；真实 GitHub Actions 引用既有证据（未重跑）；Ports 真实构建未跑；真实游戏/Android 未验证。
- 文档修正：README explain 主题补 `bad-kind`；AUTHORING 补 `name_locales` 可省 `name`、locale report 比 rmod_check 更严格、audit JSON 为列表；`--type style`/索引签名/教程/示例已写入 README/AUTHORING。

## 跨平台 CI（提交后追加）

- 待追加：临时镜像 `MEKCCK/rm-tools-ci` tests（454 tests，含 cryptography 安装）与 Workbench 构建/自检（`ci=ok`）结果。

## 跨平台 CI（提交 `1ab690b`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`（org Actions 仍禁用）：
  - `RM tools tests` run **`52593390141`**：**6/6 jobs success**（ubuntu/windows × Python 3.10/3.12/3.13；**454 tests**，CI 新增 `pip install cryptography`，Ed25519 索引签名/验签测试真实运行；7 个真实 SDK/Lua 可选 style 测试在无 checkout 时跳过）。
  - `RM Workbench build` run **`52593390096`**：**ubuntu-latest + windows-latest 均 success**（FetchContent SDL3；`--self-test-install` / `--self-test-authoring` / `--self-test-locale` / 完整 `--self-test`，输出含 `release=ok ci=ok`；Windows 端覆盖新 Release 分发/CI 区与 Ports Validate helper 断言）。
  - 临时仓库已删除。
- 本地 Linux：454 tests OK（`MHGUXX_RELINK` 存在时真实 style 可选测试 33/33）；真实 style/示例/索引签名/验签/篡改/安装验证；Workbench 独立重建 + 全自检 + 截图；`.work/` 清理；`/tmp` 无我方文件。
- 上游 `MHGUXX-Relink`：`master = origin = ea74d0c8`；`make ci` exit 0；`upstream` ahead 0（同步时点）；backup 分支 `backup/pre-upstream-2026-12-30`。
