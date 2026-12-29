# M4 第二批：index/install 分发、真实 GitHub Actions 验证、Ports menu/map-port 预检、Workbench 片段插入/表单（2026-12-30）

## 交付

| 工作流 | 文件 | 结果 |
|---|---|---|
| 分发（dist-dev） | `rmtool/distribution.py`, `rmtool/release.py`, `rmtool/cli.py`, `tests/test_distribution.py`（27）, `tests/test_release.py`（33）, `tests/test_rmtool.py`（53） | `rmtool index DIR`（覆盖守卫/互斥 key\|pub/格式校验/坏归档 rc1）；`rmtool install INDEX ID`（安全 id/文件名/路径穿越/sha256、`--dry-run`、拒绝覆盖、安装后 `rmod_check` 复检、JSON 报告）；`release --with-index`（发布后生成 `out/index.json`，摘要进 payload/`RELEASE.md`；`--report-only --with-index` 致命 2；索引失败 exit 1 保留产物）；默认 release 输出不变 |
| 作者 CI 真实验证（ci-validate） | `rmtool/ci.py`, `tests/test_ci.py`（18） | 真实 GitHub Actions 修复 3 个 bug：① job 级 `runner.temp` 使工作流解析失败 → `RELINK_DIR` 移到 step 级 env；② root 归档夹带 `.github/.gitignore` → 暂存后 prune 仓库/CI 杂项；③ 注释签名步骤补 `pip install cryptography` 注释。root + subdir + 空格/Unicode + SHA ref + workflow_dispatch + 强制 `git ls-files` 回退在 ubuntu/windows 全部通过；临时仓库已删 |
| Ports 预检（ports-dev2） | `rmtool/ports.py`, `tests/test_ports_extra.py`（89） | `ports menu --dry-run`：真实 `build_menu.py` 规则（sdk/cc/ndk/out 必填；zip/notes 成对；notes 为存在的非空 UTF-8 `.txt/.md`（BOM）；zip 新且异于 out；cc 未解析仅 warning）；`ports map-port --dry-run`：真实 `map_port.py` 规则（source 为已构建 `runtime_mods/<name>`，`mod.ini`+`content.json` 与唯一 Hub quest/species 匹配；template 为本地存在的 `qNNNNNNN.arc`；quest/species/map 范围；out 新且不在 source 内）；均不执行/不写输出 |
| Workbench（workbench-extra） | `workbench/src/main.cpp`, `workbench/README.md` | API Catalog **Insert snippet**（追加同片段到可编辑 `.lua/.c/.h/.hpp/.rs`，语言注释头+`[已修改]`；当前代码文件→否则首个 `.lua`；未保存非代码/无目标/只读/超限拒绝；修复不可读文件旧缓冲残留）；Ports **Menu (form)** 与 **Map-port (form)**（真实参数、必填/配对/整数校验、引号、预填；`Fill` 只写命令/`Run` 走 `run_ports_custom`；Build/Menu/Map-port 三个可折叠表单同屏）；自检覆盖 helper/fixture；截图 `docs/evidence/2026-12-30-workbench-ports-forms.png` |
| Lead 集成 | `rmtool/cli.py`（接 `ports menu/map-port --dry-run` 并把 `--ports` 挂到各 action 子解析器）, `tests/test_rmtool.py`（+1 ports dry-run CLI）, README/AUTHORING/ROADMAP/ARCHITECTURE/CONTRIBUTING/evidence | 集成、独立验收、文档、CI |

## 验证

- 全量 Python：`make test` → **405 tests OK**（`test_rmtool` 53 + `test_batch` 10 + `test_load_plan` 9 + `test_locale_fill` 9 + `test_release` 33 + `test_distribution` 27 + `test_ci` 18 + `test_fixes` 26 + `test_ports_extra` 89 + `test_content_extra` 26 + `test_deps` 31 + `test_presets` 74）。
- 真实 Relink（`1.0-preview-8-g3fe0704b`）Lead 验收：
  - `release --with-index --key ... --pub ...`（hello-f1）→ rc 0；`dist/` 含 `hello-f1-1.0.0.rmod`（signed+verified）、`index.json`、`release.json`、`RELEASE.md`；`index count=1`。
  - `index` 无 `--force` → rc 2（已有输出）；`--force --pub`（需 `--relink`）→ rc 0，entry `signed=true, signature=ed25519`。
  - `install --dry-run`（未写 dest）与真实安装到 `.work/lead-dist/runtime_mods` → `ok=true installed=true verified=true check.ok=true`；真实 `rmod_check` 0/0；重复安装（无 `--force`）→ rc 1 `already_exists`。
- 真实 `ports` dry-run：`ports menu --dry-run` 对本机 Monster-Ports + Relink runtime + NDK + mingw cc → `validation: OK`、would-run 命令、`--out` 未创建；`ports map-port --dry-run` 对缺失 source/template → rc 2、errors 完整、`--out` 未创建；`ports build --dry-run` 通过；`--ports` 放 action 前后均可。
- 作者 CI 真实运行（临时仓库 `MEKCCK/rm-ci-demo`/`rm-ci-demo-sub`，已删除，URL 仅历史）：
  - 初始 job 级 `runner.temp` → 工作流解析失败（run 52577885944，0 jobs）。
  - 修复后 root：52578392481、52578863419（prune）、52579129758（SHA ref）、52579573088（workflow_dispatch）、52579702382（强制 `git ls-files` 回退）、52580257464（最终生成工作流）——ubuntu+windows 全部 success。
  - subdir：52578892574（`mods/hello-f1`）、52579398574（`mods dir/演示/hello-f1`）——ubuntu+windows 全部 success。
  - 上传归档仅含 `mod.ini/main.lua/locales/*/rmod.pack.json`（无 `.git/.rm-ci/dist/.github/.gitignore`）。
  - 限制：签名步骤仍为注释示例；submodule/超 8MiB/PR 触发/Relink tag 未真实测试；root 布局会打包所有跟踪文件（除 prune 列表），仓库根附带文档/脚本也会进归档。
- Workbench 独立重建（`.work/build-lead3`，系统 SDL3 3.4.22）：
  - `--self-test-install`：`overlap=blocked overwrite=guarded backup=ok rollback=ok`；
  - `--self-test-authoring`：`mods=19 ready=19 templates=14 available=14 edges=2 problems=0`；
  - `--self-test-locale`：`languages=2 preview=6 write=false`；
  - 完整 `--self-test`（无 ports）：`… release=ok`（rc 0）；带 `--ports`：`… release=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok`（rc 0）；
  - 截图 `2026-12-30-workbench-ports-forms.png`（`--tab ports --select hello-f1`：14 标签、Build/Menu/Map-port 三表单+6 行 registry 同屏；`Insert snippet` 逻辑覆盖于自检，交互点击未脚本化）。
- 限制/注意：
  - `index`/`install` 需要 `--relink`/`MHGUXX_RELINK`（调用上游 `rmod_pack.py`）；`index --json` 致命错误（exit 2）会同时输出结构化 JSON 与 stderr；`release` 致命错误仍仅 stderr。
  - `release --with-index` 对 `--out` 全目录建索引：若 `out` 里有其他不匹配公钥/未签名归档，上游会跳过 → rc1 → release 以 `ok=false` exit 1 并保留产物；新 `out` 为常规用法。
  - `ports menu/map-port --dry-run` 仅做参数/文件/范围预检，不解析 ARC 内容、不验证完整资源/工具链；真实构建未跑；`map-port --template` 必须是本地存在的 `qNNNNNNN.arc`（不是 romfs 相对字符串）。Workbench 表单未接入这些 `--dry-run` 预检（CLI 已提供）。
  - 真实游戏/Android 加载未验证。

## 跨平台 CI

- 见 CI 记录追加（提交后补充）：临时个人镜像 `MEKCCK/rm-tools-ci`；预期 tests 405（ubuntu/windows × Python 3.10/3.12/3.13）与 Workbench 双平台构建 + 全部自检。

## 跨平台 CI（提交 `512d1cb`）

- 临时个人镜像 `MEKCCK/rm-tools-ci`（org Actions 仍禁用；与本批作者 CI 验证用的临时仓库无关，作者临时仓库已删）：
  - `RM Workbench build` run **`52584223727`**：**ubuntu-latest + windows-latest 均 success**（FetchContent SDL3；`--self-test-install` / `--self-test-authoring` / `--self-test-locale` / 完整 `--self-test`；Windows 端覆盖 Insert snippet / Ports 表单 helper 断言与全部既有检查）。
  - `RM tools tests` run **`52584223682`**：**6/6 jobs success**（ubuntu/windows × Python 3.10/3.12/3.13；**405 tests**）。
  - 首次运行（`4b54889`）tests 仅 Windows 失败 4 项：① `test_distribution` 三例安装文件对比：fixture 中 locale 强制 LF 而 fake 安装 `write_text` 在 Windows 写 CRLF → fixture 改平台原生换行使 fake 文本安装往返一致；② `test_ports_extra::test_preflight_map_port_template_validation`：Windows 大小写不敏感使 `Q0011210.arc` 解析到已有小写文件而通过 → preflight 先用**原始参数文件名**做大小写敏感校验（同时保留 resolve 后校验防符号链接）；修复后（`512d1cb`）全绿。
  - 临时镜像已删除。
- 本地 Linux：405 tests OK；真实 index/install/release --with-index、ports dry-run、Workbench 独立重建+全自检/截图均通过；`.work/` 清理；`/tmp` 无我方文件。
