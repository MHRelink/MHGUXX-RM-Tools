# RM Workbench

`rmworkbench` 是 MHGUXX-Relink **Runtime Mods（RM API）** 作者的桌面工作台，C++17 + Dear ImGui 1.92.8 + SDL3（SDL_Renderer3；跨平台：Linux / Windows）。它不复制 SDK 规则，所有目录/检查/体检/诊断逻辑通过 `python -m rmtool ... --json` 调用本仓库的 Python CLI。

## 创作流程 · Authoring

1. 指定可信的 Relink 源码目录和自己的工作区，点击「重新加载」。在「构建」里选择「模板」「单条内容」或「JSON 批量构建」。输出目录默认是当前目录下的 `rmtool-out`。生成后切到输出目录再重新加载。
2. 「加载计划」用 `rmtool load-plan` 检查整个工作区的模组，按编号显示预计顺序（支持六段依赖/`provides` 别名/advisory；`aliases`、`advisories` 与环边明细以 CLI/`--json` 为准，面板沿用既有 edges/conflicts/issues/cycles/order 展示）。「诊断」中的 `rmtool deps` 从选中的单个模组出发，检查它及同级目录中的依赖（含 `[recommends]`/`[suggests]`/`[soft_conflicts]` 的 advisory 警告与 `[mod] provides` 别名解析）。切换到「检查」查看单个模组的 SDK 诊断和修复建议。「发布」用 `rmtool release <mod> --report-only --json` 汇总就绪状态、审计命中、本地化/依赖问题与手动核对清单（只读，不生成归档）。同一页下方「分发与 CI」三个可折叠区块**仅在点击按钮时**运行：为打包输出目录生成 `index.json`（`rmtool index`，可选 `--sign-key`/`--sig-out` Ed25519 签名）、从索引预检/安装当前模组到 `<游戏根>/runtime_mods`（`rmtool install`，可选 `--index-sig` 校验分离式索引签名，需 Pack 公钥 `--pub`），以及预览/写入/复制作者 GitHub Actions 工作流（`rmtool ci init`）。预检只读磁盘上的文件，编辑后先保存。
3. 「本地化」可预览将补齐或替换的键。用「运行」页安装前请检查来源和目录，并仅加载可信模组。

Select a trusted Relink checkout. Open Builder to choose a template, a single entry or a JSON batch. Reload the output folder to see new mods. Load plan (`rmtool load-plan`) checks the scanned workspace. Diagnostics (`rmtool deps`) traces the selected mod and its sibling dependencies. Check shows per-mod SDK diagnostics and matching fixes. Release (`rmtool release --report-only`) summarizes readiness, audit hits, locale/deps status and the manual in-game checklist without writing files; the collapsible Distribution & CI sections below it build an index (`rmtool index`, optionally Ed25519-signed with `--sign-key`/`--sig-out`), dry-run/install from that index into `<game>/runtime_mods` (`rmtool install`, optionally verifying a detached index signature with `--index-sig` + `--pub`), and preview/write/copy the author GitHub Actions workflow (`rmtool ci init`) only when their buttons are clicked. Review the Locales preview before writing.

| 启动参数 / Flag | 用途 / Action |
| --- | --- |
| `--templates` | 打开模板列表 / Browse SDK templates |
| `--batch examples/workshop-kit.json` | 预览清单 / Preview the specification without building |
| `--load-plan` / `--deps-report` | 检查工作区依赖 / Check workspace dependencies |
| `--check-report` | 检查选中模组 / Validate the selected mod |
| `--tab release --select hello-f1` | 打开发布页并只读评审选中模组（下方 Index/Install/Author CI 区块与签名字段不会自动运行）/ Open Release and review the selected mod (read-only; the distribution/CI sections and signing fields below do not auto-run) |
| `--self-test-authoring` | 只读测试模板和依赖；成功时输出 `authoring self-test OK: mods=... ready=... templates=... available=... edges=... problems=...` / Headless template and dependency checks |

详见[创作指南 / Authoring guide](../docs/AUTHORING.md)。

## 功能

共 **14 个标签页**（标签栏视觉顺序，也是 `--tab N` 的数字 0..13）：清单、检查、加载计划、审计、体检、源码、本地化、构建、打包、API 目录、移植工具、运行、诊断、发布。

- **项目/Mod 列表**：扫描 Workspace 下的 `mod.ini`（单个 mod 目录、`runtime_mods/` 或 Relink `examples/` 均可），显示 `id [kind] - name`。
- **Manifest 标签页**：查看/编辑 `mod.ini`，`Save mod.ini` 写回文件（纯文本编辑；保存后建议重新 Check）。
- **Check 标签页**：运行 `rmtool check --json`，按目标显示 errors/warnings 与原始 `rmod_check` 输出。
- **本地化（Locales）标签页**：选定参考语言和目标语言，检查 `locales/*.ini`，预览缺失键，确认后写入。详见[补齐语言文件](#补齐语言文件)。
- **Audit 标签页**：运行 `rmtool audit --json`，显示风险等级（high/medium/low）、errors/warnings、按严重度/类别分组的命中位置（`file:line`）与文件列表；只读、不阻止加载。
- **Inspect 标签页**：运行 `rmtool inspect --json`，显示 Lua 入口、WASM imports/exports（含未知导入）、Native 格式/符号检查、AOT 提示与错误/警告。
- **诊断（Diagnostics）标签页（M3）**：选中 mod 后打开/切换 mod 时自动清空并刷新（`Refresh all diagnostics` 可手动重跑）；三个分区：
  - **Explain check**：`rmtool explain --check <mod> --json`（退出码 1 仍返回有效 JSON）；逐条显示 error/warning 消息、主题 `[id] title`、`cause` / `fix` / `see`；若某主题缺 `cause`/`fix`，回退调用 `rmtool explain <id> --json` 补齐（本会话缓存），仍缺则只显示标题；无匹配主题显示 `(no topic match)`；同时显示 `returncode` 与 0 错误/警告状态。
  - **Locale report** 使用 `rmtool locale report <mod> --json`。显示参考语言、缺失或多余的键、空值、重复、解析错误与警告。点击 **Fill dry-run** 预览从 `en.ini` 补齐到现有语言的键。确认 **Fill missing keys (write)** 的写入弹窗后，工作台会再次比对预览。计划发生变化、源码页有未保存的语言文件或没有新增键时均不会写入。成功后自动刷新报告。
  - **Deps**：`rmtool deps <mod> --json`（依赖/版本范围/冲突/advisory/load_order 分析；退出码 1 仍为有效 JSON）；显示分析的模组及版本、加载顺序、顺序约束（after/before）、依赖边（`OK` / `MISSING` / `UNSAT`，可选依赖、已装版本、issue）、冲突（`CONFLICT`）、issues（error/warning；含 `soft-conflict`/`recommends-*`/`suggests-*`/`bad-provides` 等新 codes）、cycles 及 errors/warnings 摘要。**新 tiers 字段**：`mods[].provides`、`aliases`、`soft_conflicts`、`advisories`、别名边的 `alias`/`providers` 与环边明细目前只在 CLI/`--json` 中完整输出；面板按既有字段展示（依赖边/冲突/issues/cycles 会把 advisory 警告与别名目标作为普通行显示，`soft_conflicts`/`advisories`/`aliases` 不单独分区）。若 `rmtool deps` 尚未接入 CLI，面板显示 `deps command unavailable...` 及 `rmtool: error: ...` 摘要，不崩溃。
- **发布（Release）标签页（M4）**：只读调用 `rmtool release <mod> --report-only --json`（不打包、不写 `dist/` 或任何文件；打包仍在「打包」页/CLI）。与诊断页相同的懒加载模式：切换模组、重新加载工作区、保存 `mod.ini`/源码/语言文件后清空缓存，下次打开此页时自动运行；也可随时点 **Run release review** 重跑。显示：
  - **总体就绪**：`Release ready` / `Release not ready`、`ok`、`mode=report`、退出码与顶层 errors/warnings 计数；模组身份（`id [kind] - name`、版本、api、game）、风险等级（low/medium/high 着色）及归档状态（report-only 下 `archive` 为 `none`）。
  - **Check / Audit / Inspect / Locale / Deps 五个分区**（单行标题：分区 | 状态 | 计数）：逐条错误/警告；Audit 显示风险等级、命中总数及按 high→medium→low 的 `[风险] 分类: file:line`（最多 8 行/每类最多 6 处，超出提示 CLI 报告）；Locale 显示是否适用、语言列表、缺失键/空值键（最多 10 项）及错误/警告；Deps 显示加载顺序、issues 对象（`[severity] code: message`）与 errors/warnings。
  - **顶层 Errors / Warnings**：汇总阻塞原因与非阻塞提示（如 audit medium/high 风险、inspect 错误）。
  - **Manual in-game checklist**：`[ ]` 手动核对列表（备份存档、安装/启动/冒烟测试、检查 `log.txt`、发布 sha256/公钥等）。
  - **Copy summary**：把结果复制为英文纯文本摘要（总体、各分区计数、errors/warnings、手动清单）到剪贴板；只读，不写文件。
  - 若 CLI 尚未接入 `release`（argparse 报 `invalid choice`），面板显示“release 命令不可用（本 CLI 尚未接入 rmtool release）；见日志。”及 CLI 错误摘要，不崩溃；此时 `--self-test` 报 `release=pending`。
  - 版面：上半区为上述只读评审（独立滚动），下半区为 **Index / Install from index / Author CI** 三个可折叠区块（默认展开、标题栏右侧直接带操作按钮；结果/YAML 出现时下半区独立滚动）。Index 区块新增一行 `Signing key (--sign-key)` / `Signature output (--sig-out)` 选项，Install 区块新增一行 `Index signature (--index-sig)` 选项与实时提示；1360×860 下三个区块、两个签名选项行与操作按钮同屏可见（下半区高度约为可用高度的 50%，内容/结果超出时独立滚动）。
  - **Index（`rmtool index`）**：目标目录 = 当前 Pack 输出 `pack_out` 的父目录（相对路径按当前目录解析；默认 `rmtool-out/<模组目录>.rmod` → `rmtool-out`；`load_manifest` 已预填）。标题栏按钮 **Build index** / **Open output folder**，以及复选框 **Overwrite existing index.json (--force)**。签名选项（均为独立可编辑字段，**留空 = 不签名**）：
    - `Signing key (--sign-key)`：可选 Ed25519 私钥 PEM（`...` 文件选择）。`Use Pack key` 按钮把「打包」页的 `pack_key` 复制到本字段（仅当 Pack 页已设置私钥时可点；**不会隐式复用** Pack 私钥——不点也不填则始终不传 `--sign-key`）。相对路径按当前目录解析为绝对路径。
    - `Signature output (--sig-out)`：可选分离签名输出路径（`...` 保存对话框；占位提示为派生的 `<out dir>/index.json.sig`）。**仅非空时**传 `--sig-out`（解析为绝对路径）；留空时由 CLI 使用默认 `<out>/index.json.sig`。`--sig-out` 非空而 `Signing key` 为空时，工作台在启动 CLI 前拒绝（状态 `index options invalid`，日志 `index failed: --sig-out requires --sign-key…`）。
    - `Build index` 运行 `rmtool index <out dir> --relink <bridge.relink> [--sign-key <私钥>] [--sig-out <签名>] [--pub <Pack 公钥>] [--force] --json`：`--sign-key`/`--sig-out`/`--pub` 仅在对应字段非空时传入（均解析为绝对路径）；`--force` 仅勾选时传入。`--pub` 仍只来自 Pack 页公钥（用于归档验签，与 `--sign-key` 相互独立）；签名本身只要求私钥文件存在且 Python `cryptography` 可用。已有签名而未勾选 `--force` 时 CLI 同样拒绝（`signature already exists: … (pass --force to overwrite)`，退出码 2）；勾选 `--force` 且未设 `--sign-key` 时 CLI 会删除旧的同目录 `<out>.sig`，避免旧签名被误认为对应新索引。
    - 结果行：`index OK: count=…, skipped=…, out=…, signature: <path> (ed25519, signed)` 或 `signature: none`（取自 JSON `signature`；缺失/null 显示 `none`）；失败显示 CLI 错误（如 `signing key not found: …`、`--sig-out requires --sign-key`、`output already exists…`、`signature already exists…`、缺 `cryptography` 时 CLI 的 `python -m pip install cryptography` 提示；若错误文本只提到 cryptography 而未含 pip 安装命令，日志会追加 `[hint]`）。下方滚动子窗显示原始 JSON 输出，日志记录命令与输出。**签名成功**（JSON `signature.path` 非空）后，工作台把该路径自动填入下方 `Index signature` 字段（仅当该字段为空或仍是上次自动填入的值；不覆盖用户手输路径）；**未签名成功**（`signature: null`）时清除上次自动填入的值，用户手输值保留。
    - `Open output folder` 打开（不存在则创建）Pack 输出目录。**只在点击时运行**，不会在进入发布页时自动生成索引或签名。
  - **Install from index（`rmtool install`）**：当前模组 ID 取自发布报告 `mod.id`（若属于当前模组），否则解析 `mod.ini` 的 `[mod] id`，再回退到目录名。索引路径输入框默认显示 `<out dir>/index.json`（留空即派生；可编辑，相对路径按当前目录解析）；目标 = `<Run 页 Game root>/runtime_mods`，界面显示 `index`、`mod` 与 `target = <game>/runtime_mods/<mod id>`。**Game root 未设置时拒绝**（状态/日志提示到「运行」页设置，不执行 CLI）。`Index signature (--index-sig)` 输入框（`...` 文件选择；占位提示 `<index>.sig`）行为：
    - **字段非空**：按当前目录解析为绝对路径并传 `--index-sig <path>`（此时 `--pub` 来自 Pack 页公钥）。若 Pack 公钥为空，工作台在启动 CLI 前拒绝（状态 `index signature requires --pub`，日志 `install failed: --index-sig requires --pub: …`），与 CLI 的 `--index-sig requires --pub` 致命规则（退出码 2）一致；不产生任何目录/文件。
    - **字段为空**：若 Pack 公钥非空且索引同目录存在 `<index>.sig`（默认 `index.json.sig`），自动派生该路径作为 `--index-sig`（同时传 `--pub`；CLI 会在解析索引、运行上游工具或写入前按 INDEX 原始字节验证签名）；否则不传 `--index-sig`（`index_signature: none`，不验证索引签名）。若存在同目录 `.sig` 但 Pack 公钥为空，提示行以警告色显示“不验证；设置 Pack 公钥 `--pub` 可验证”，**不会**隐式传 `--index-sig`（避免 `--index-sig requires --pub` 意外失败或静默降级）；如需跳过自动验证，可删除/重命名同目录 `.sig` 或清空 Pack 公钥。
    - 提示行实时显示当前将采用的模式：显式 `--index-sig`、显式但缺 `--pub`（警告：“需设置 Pack 公钥 --pub”）、`empty = auto: <index>.sig`、`empty = none; no <index>.sig`、`empty = none; no --index-sig`；tooltip 说明 `--index-sig`/`--pub` 与自动派生规则。签名生成索引成功后自动填入的路径可在字段中看到并自由修改/清空。
    - 标题栏按钮 **Install dry-run** / **Install** 与复选框 **Overwrite installed target (--force)**：`Install dry-run` 运行 `rmtool install <index> <id> --relink <bridge.relink> --dest <game>/runtime_mods [--index-sig <签名>] [--pub <Pack 公钥>] [--force] --dry-run --json`（校验索引签名（若传入）/索引/归档/sha256/归档签名并报告计划目标，**不写任何文件**）；`Install` 去掉 `--dry-run`（校验 → 安装到 `runtime_mods/<id>` → 用 `rmod_check` 复检目标）。成功显示 `install dry-run OK: <id> -> <target> [mode=…, verified=…, index_signature: <path> (ed25519, verified) 或 none]` / `install OK: … [mode=…, verified=…, index_signature: …, installed=…, check=OK|failed, (already_exists=true)]`（`index_signature` 来自 JSON：缺失/null 显示 `none`）与原始 JSON 输出；已有目标且未勾选 `--force` 时由 CLI 报 `target already exists: … (pass --force to overwrite)`（退出码 1）并显示；索引缺失/非法、索引签名缺失/格式错误/不匹配、公钥错误、缺 `cryptography` 等错误（退出码 1 或 2 的合并 JSON 与 stderr；缺 crypto 时含 pip 提示或追加 `[hint]`）也会显示。**只在点击时运行**，不自动安装。
  - **Author CI（`rmtool ci init`）**：`Repo`（模组仓库目录，`...` 目录选择；git 仓库根或仓库内的模组目录，相对路径按当前目录解析）、`Relink ref`（默认 `master`；留空则不传 `--relink-ref`，由 CLI 使用默认 `master`）、复选框 **Force overwrite (--force)**。`Repo` 为空时在运行前拒绝并显示错误（`repo path required`），不执行 CLI。标题栏按钮 **Preview workflow** / **Write workflow** / **Copy YAML**：`Preview workflow` 运行 `rmtool ci init <repo> --relink-ref <ref> --dry-run --json`，把返回的 `workflow` YAML 显示在下方滚动子窗（`written=false`，**不写文件**）；`Write workflow` 运行 `rmtool ci init <repo> --relink-ref <ref> [--force] --json`，写入 `<repo>/.github/workflows/rm-mod.yml`（`written=true`）；已有工作流且未勾选 `--force` 时由 CLI 报 `workflow already exists: … (pass --force to overwrite)`（退出码 2 的合并 JSON 与 stderr）并显示；非法 ref（如含空格）、目录不存在、非 git 仓库（未传 `--mod-path`）等错误同样显示。`Copy YAML` 把已预览/写入的 YAML 复制到剪贴板（未预览时仅记日志/状态，不报错）。**只在点击时运行**。
- **源码（Files）标签页**：列出 mod 目录内 `.lua/.ini/.json/.md/.c/.h/.hpp/.rs/.toml/.txt` 等文件（深度≤2；跳过 target/build/data 等）；**内置轻量编辑器**：文本文件（≤96KB）可直接编辑（`InputTextMultiline`），`Save file` 显式保存、`Reload file` 重读、`[已修改]` 标记；二进制/超限只读预览。可选外部编辑器（`--editor` / `RM_WORKBENCH_EDITOR`，留空则系统默认程序打开）；`Refresh files` / `Open folder`。切换文件时未保存修改会丢弃并记日志。
- **构建（Builder）标签页（M3）**：选择 `item`/`armor`/`weapon`，填写 Mod ID、原生 ID、名称、描述、输出目录与内容键，以及按类型字段（item: icon/rarity/sell/max carry；armor: part/model/price/defense；weapon: kind/attack/kire/model/price/rarity）；点击 **Generate content mod** 调 `rmtool content new` 生成完整 Lua 内容模组（`mod.ini`、`main.lua`、`lib/`、`README.md`）并自动 `rmod_check`；显示输出，`Open output folder` 打开输出目录。
- **Pack 标签页**：设置输出 `.rmod` 路径（默认 `rmtool-out/<mod-id>.rmod`）；**Pack** 调 `rmtool pack pack ... -o ... [--ed25519-key KEY]`，**Verify** 调 `pack verify ... [--ed25519-pub PUB]`；可选 **Keygen (ed25519)**（`rmtool pack keygen --out DIR`，自动填入 `ed25519.key`/`ed25519.pub`，并提示备份私钥）；显示输出/退出码。未设私钥时为未签名归档；仅点击 Pack/Keygen 才写文件。**ed25519 keygen/签名依赖上游 `rmod_pack.py` 所需的 Python `cryptography` 包**（`python -m pip install cryptography`；缺失时日志给提示，未签名打包不受影响）。
- **API Catalog 标签页**：搜索/过滤 `rmtool catalog`（hooks/events/exports/wasm_imports/lua_api/manifest/content_fields）；选择条目时记录所属分节。详情区按钮：**Copy** 复制原始条目（Ctrl+点击也可复制）；**Copy snippet** 按所选分节复制可粘贴片段——hooks → `rm.hook("<entry>", rm.BEFORE, 0, function(call)\n  -- TODO\n  rm.call_next(call)\nend)`；events → `rm.event("<entry>", 0, function(kind)\n  -- TODO\nend)`；lua_api → `-- TODO: rm support for <entry>`（条目以 `rm.` 开头时原样复制）；wasm_imports → 声明文本；manifest → `sample` 样例值；exports/content_fields → 原样条目；其他/未记录分节 → 所选文本。**Insert snippet** 把**同一片段**（与 Copy snippet 完全相同）追加到可编辑代码文件（`.lua/.c/.h/.hpp/.rs`），并在前面加一行注释头：`.lua` 用 `-- rmtool catalog snippet: <section>/<entry>`，`.c/.h/.hpp/.rs` 用 `// rmtool catalog snippet: <section>/<entry>`（未记录分节写作 `raw`；条目中的换行/制表符在注释头中折叠为空格）。目标规则：
  - ① 当前 `selected_file` 可编辑（≤96KB 文本）且是上述代码扩展名 → 直接追加到当前文件（即使它已有未保存修改，也继续就地追加）；
  - ② 否则，若当前文件**没有**未保存修改 → 取 `state.mod_files`（排序后）中第一个 `.lua`，先加载它再追加；
  - ③ 当前文件有未保存修改但不是代码文件 → 拒绝并写状态/日志 `save or open a .lua file in Files tab first`，**绝不丢弃**未保存修改（日志另记 `unsaved edits to <file> would be discarded`）；
  - ④ 没有 `.lua` 可追加（`no .lua file in this mod; open a .lua file in Files tab first`），或回退/当前目标为只读、二进制、>96KB（`<file> is not editable ...`）→ 拒绝并写状态/日志，不崩溃；
  - ⑤ 未选中模组/条目时同样明确拒绝（`select a mod first` / `select a catalog entry first`）。
  - 追加布局：与已有内容之间留一个空行（空文件不加前导空行），注释头独占一行，片段后保证以换行结尾；写入后置 `file_modified=true`、同步 `file_preview`（磁盘不变），状态 `inserted into <file> (unsaved)`，日志记录目标文件与 `unsaved; Save in Files tab`（回退加载时注明 `loaded first .lua`）；页面停留在 Catalog，由用户在「源码」页 `Save file`/`Ctrl+S` 显式保存。`Copy`/`Copy snippet`/`Search docs`/`Clear` 保持原行为，按钮均带 tooltip；复制/插入写入日志。
- **Ports 标签页**：填写 `MHGUXX-Monster-Ports` 检出路径并 **Load ports**（`rmtool ports list --json`；命令行已给 `--ports` 时启动自动加载一次），以表格只读显示 registry 模块；支持 **Check registry**（`ports check [--mods DIR]`）、**Render hunts.tsv**（`ports render --out FILE`）。下方为三个可折叠表单区块：标题栏左侧为折叠箭头+名称，右侧为对应 `Fill …` / `Validate` / `Run …` 按钮；默认全部展开，可点击标题折叠以腾出空间，按钮在折叠状态下仍可点击（tooltip 说明参数与依赖）。三个表单均为紧凑两/三行表格布局，在 1360×860 下与 registry 表格同时可见。
  - **Build port (form)**：`Module`（可输入；已加载 registry 时旁带下拉从模块列表选择；无 `ports/<module>/recipe.py` 的仅登记模块标注 `(no recipe)`，默认预选第一个带配方的模块；`build_port.py` 只接受带 `recipe.py` 的模块，本机为 `azure-rathalos` / `molten-tigrex` / `pink-rathian`）、`Root`（`--root`: `04_assets` 的父目录）、`SDK`（`--sdk`: 含 `mod_native.h` 的 Relink `runtime/` 目录，加载 ports 时若为空自动填入 `<relink>/runtime`）、`CC`（`--cc`: MinGW-w64 x86_64 GCC 路径或命令）、`NDK`（`--ndk`: Android NDK 根目录，建议 r27c）、`Out`（`--out`: 新的输出目录）。
    - **Fill build command**：仅把非空字段拼成 `build <module> [--root ...] [--sdk ...] [--cc ...] [--ndk ...] [--out ...]` 填入下方自定义命令框，**不执行**；含空格/引号/反斜杠的值自动加引号（Windows 路径可安全通过 `split_command_line`）。随后可手动编辑命令再 `Run command`。
    - **Validate build**：生成同样命令并在 `build` 后插入 `--dry-run`（`build --dry-run <module> ...`），经 `run_ports_custom` 调 `rmtool ports build --dry-run ...` 做预检（只校验模块/recipe、`--out` 是否为可用新目录及已填写的 `--sdk`/`--root`/`--ndk`，**不运行 `build_port.py`、不创建输出**）；命令框更新为该 `--dry-run` 命令，预检输出显示在页内输出区与日志。
    - **Run build**：生成同样命令并调用既有 `run_ports_custom` 执行（`rmtool ports build ...` → Monster-Ports `tools/build_port.py`）；参数与 `build_port.py` 完全一致（`MODULE --root --sdk --cc --ndk --out`，全部为 `build_port.py` 必填，表单只追加非空字段，缺失项由 `build_port.py`/argparse 报错）；需要本地 `04_assets` 资源、MinGW-w64 与 Android NDK，且 `Out` 必须是不存在的新目录。
  - **Menu (form)**（参数对照真实 `tools/build_menu.py`）：`SDK *`（`--sdk`，含 `mod_native.h` 的 Relink ABI 17 目录）、`CC *`（`--cc`，MinGW-w64 x86_64 GCC 路径/命令）、`NDK *`（`--ndk`，Android NDK 根，r27c）、`Out *`（`--out`，新的输出 runtime_mods 目录）**必填**（标签带 `*`）；`Zip`（`--zip`，新的 Recomp `.zip`）与 `Notes`（`--notes`，`.txt`/`.md` 安装说明）**可选但必须成对**（`build_menu.py`：`Use --zip and --notes together`）。加载 ports 时若为空则预填：SDK 复制 Build 表单已解析的 SDK（或 `<relink>/runtime`），CC/NDK 复制 Build 表单的 CC/NDK；之后两表单各自独立可编辑。
    - **Fill menu command**：生成 `menu --sdk ... --cc ... --ndk ... --out ... [--zip ... --notes ...]` 填入下方命令框，**不执行**；必填缺失或 `--zip`/`--notes` 只填一项时拒绝并**保留原命令**，状态/日志给出原因（如 `menu requires SDK/CC/NDK/Out`、`menu --zip and --notes must be used together`）。
    - **Validate menu**：生成同样命令并在 `menu` 后插入 `--dry-run`（`menu --dry-run ...`），经 `run_ports_custom` 调 `rmtool ports menu --dry-run ...` 预检（必填项、`--zip`/`--notes` 成对与 notes 文件、`--out`/`--zip` 新路径等；**不运行 `build_menu.py`、不创建输出**）；预检输出显示在页内与日志；表单校验失败时不运行、不覆盖原命令。
    - **Run menu**：重新校验/生成并调用 `run_ports_custom`（`rmtool ports menu ...` → `tools/build_menu.py`）；需要本地 4G/GU 资源、MinGW-w64、Android NDK；`Out`、`Zip` 必须为新路径（`build_menu.py` 拒绝覆盖），`.zip`/`.txt`/`.md` 后缀、zip 与 out 路径相异等仍由脚本校验。
  - **Map-port (form)**（参数对照真实 `tools/map_port.py`）：`Source *`、`Template *`、`Quest *`、`Species *`、`Map *`、`Out *` **全部必填**（全部带 `*`；脚本六个参数均 `required=True`；`--quest/--species/--map` 为 `type=int`，表单额外校验整数写法，范围/语义仍由脚本检查）。`Template` 占位提示 `nativeNX/loc/arc/quest/q0011210.arc`；`Quest`/`Species`/`Map` 占位示例 `12000257`/`257`/`23`；`Source` 在加载 ports 时若为空预填 `runtime_mods/<Build 模块>`（相对 Monster-Ports 根，即 `<ports checkout>/runtime_mods/<module>`；`map_port.py` 以检出根为 cwd），在下拉切换 Build 模块且 Source 仍是旧默认值时会同步更新；可直接改成任意已有构建目录。
    - **Fill map-port command**：生成 `map-port --source ... --template ... --quest ... --species ... --map ... --out ...` 填入下方命令框，**不执行**；必填缺失或非整数时拒绝并保留原命令，状态形如 `map-port requires Source/Template/Quest/Species/Map/Out`、`map-port Quest must be an integer`、`map-port Quest/Map must be integers`。
    - **Validate map-port**：生成同样命令并在 `map-port` 后插入 `--dry-run`（`map-port --dry-run ...`），经 `run_ports_custom` 调 `rmtool ports map-port --dry-run ...` 预检（源模块结构/任务/物种、本地 `qNNNNNNN.arc` 模板、数值范围、`--out` 为新目录且不与源重叠等；**不运行 `map_port.py`、不创建输出**）；预检输出显示在页内与日志；表单校验失败时不运行、不覆盖原命令。
    - **Run map-port**：重新校验/生成并调用 `run_ports_custom`（`rmtool ports map-port ...` → `tools/map_port.py`）；要求源模块是已构建的 GU 1.4.0 单目标 Hub 模组、模板为原版 `qNNNNNNN.arc`、`Out` 为新目录、本机有对应游戏数据；`map_port.py` 校验任务/物种/地图范围（quest 10,000,000–99,999,999、species 1–4095、map 1–27 或 101–127）与源模块内容，并提醒不要同时启用新旧模块。
  - 三个表单的 `Fill …` 只更新下方命令框（`state.ports_command`），`Validate` = 重新生成 + 在 action 后插入 `--dry-run` + `run_ports_custom`（预检，不执行脚本、不写输出），`Run …` = 重新生成 + `run_ports_custom`（真实执行）；表单校验失败时不运行、不覆盖原命令。参数经既有 `quote_port_arg` 加引号并由 `split_command_line` 还原（空格、单/双引号、Windows 反斜杠均往返一致）；首 token `menu`/`map-port` 与 `build` 一样在 `run_ports_custom` 允许列表内；相对路径相对 Monster-Ports 根。输出仍显示在页内。
  - 下方自定义命令框与 `Run command` 保留（可运行 `build ...`、`menu ...`、`map-port ...`、`run <tool> ...` 等；未知首 token 会被拒绝）；自定义命令按输入原样执行，不自动加 `--dry-run`（需要预检请用表单 `Validate` 或自己写入 `--dry-run`）；registry 的 `check`/`render` 仍为只读。
- **Run 标签页（本地运行回路）**：
  - `Relink executable` / `Game root`（默认自动探测 `<relink>/build/mhguxx-relink[.exe]` 与其目录；可用 `--relink-exe`/`--game-dir` 覆盖，`...` 选文件/目录）。
  - **Install selected mod → runtime_mods**：把当前模组复制到 `<game>/runtime_mods/<源目录名>`。同路径、父子嵌套、链接或目录联接、缺少常规 `mod.ini` 的已有目标会被拒绝。覆盖前需勾选 `Overwrite installed mod`。先在游戏根目录暂存完整副本，再切换目录。切换失败时尝试回退，日志会提示无法恢复的备份路径。覆盖成功后，旧版保留在 `<game>/.rmworkbench-install-*/previous/<源目录名>/`，可按运行页和日志显示的路径找回。安装不改存档或 `enabled.txt`，重启 Relink 生效。
  - **Launch Relink**：detached 启动 exe（cwd=game root），stdout/stderr 重定向到 `.work/workbench-logs/relink-YYYYMMDD-HHMMSS.log`（不写 `/tmp`）；**Refresh log** 读尾部（最多 16KB）显示在 Run 页；**Auto refresh (0.75s)** 自动轮询（默认开）并高亮错误（红）/警告/hint（黄）行（最多 400 行）；**Open log file** / **Open game folder** 用系统默认程序打开。
  - Manifest/Ports/Run 页提供 **Open folder / Open mod folder**（`SDL_OpenURL file://…`，系统文件管理器/默认程序）。
- **文件夹选择**：Relink / Workspace / Ports / Game root 路径旁 `...` 调 SDL3 原生目录选择；Relink exe 用原生文件选择（取消/不可用不影响已有路径）。
- **中文 UI**：自动探测系统 CJK 字体（Linux Noto CJK/WQY；Windows 微软雅黑/黑体/宋体/等线；macOS PingFang/STHeiti）并切换中文界面；无 CJK 字体时回落英文 UI。可用 `--cjk-font PATH` 指定字体，`--no-cjk-font` 强制英文/默认字体。新增诊断/片段/构建表单文案均使用 `tr("English", "中文")`，两种 UI 均可用；诊断结果颜色随深/浅主题调整。
- **主题**：默认深色；`--theme dark|light` 或顶栏 `主题` 按钮 / `Ctrl+T` 切换深/浅色（浅色截图见 `docs/evidence/2026-12-29-m2-workbench-light.png`）。
- **日志条**：显示命令结果/错误；`Reload` 重新扫描 Workspace 并刷新 catalog。`--ports` 启动自动加载 registry 也会记日志。
- **键盘快捷键**：`F5` 重载 Workspace + Catalog；`Ctrl+S` 保存（清单页保存 `mod.ini`，源码页保存当前文件）；`Ctrl+T` 切换深/浅主题；`Ctrl+Enter` Check；`Ctrl+Shift+Enter` Inspect；`Ctrl+Shift+A` Audit（需选中 mod；输入框聚焦时也能触发）。
- **`--tab NAME|N` / `--select MOD|N`**：启动时直达指定详情页与模组（目录名或 0 起始序号）；用于截图/回归/演示。**数字 `N` 为标签栏视觉顺序 0..13**：0 `manifest`（清单）/ 1 `check`（检查）/ 2 `load-plan`（加载计划）/ 3 `audit`（审计）/ 4 `inspect`（体检）/ 5 `files`（源码）/ 6 `locales`（本地化）/ 7 `builder`（构建）/ 8 `pack`（打包）/ 9 `catalog`（API 目录）/ 10 `ports`（移植工具）/ 11 `run`（运行）/ 12 `diagnostics`（诊断）/ 13 `release`（发布）。`--tab NAME` 别名保持兼容：`load-plan`/`loadplan`/`dependencies`、`locales`/`locale`、`builder`/`build`、`catalog`/`api`/`api-catalog`、`diagnostics`/`diag`，以及各页中文名（`清单`/`检查`/`加载计划`/`审计`/`体检`/`源码`/`本地化`/`构建`/`打包`/`API 目录`/`移植工具`/`运行`/`诊断`/`发布`）。旧版数字索引与视觉顺序不一致（Load plan 曾为 11、Locales 曾为 12）已修正；`--tab diagnostics --select hello-f1` 与 `--tab release --select hello-f1` 均无交互自动运行评审（发布页的 Index/Install/Author CI 三个区块不会自动运行；`--tab ports` 在启动时若 `--ports` 有效会自动只读加载 registry）。
- **`--self-test`**：无窗口自检，顺序为 catalog + inspect + check + audit + api 检索 + **诊断**（`explain --check` 干净路径 + `.work/workbench-selftest/explain-bad` 的非零退出/有效 JSON/主题 `cause`+`fix` 路径；`locale report` 干净路径 + 临时副本的缺键 report/干跑/`--write`/复检，绝不改上游 examples；`deps` 已接入 CLI 时要求干净 `deps=ok`，未接入时打印 `deps=pending` 提示但不失败）+ **发布评审**（在选中的 `hello-f1` 上运行 `rmtool release --report-only --json`，要求 `ok=true`、`check/audit/inspect/locale/deps` 五个分区齐全且退出码 0；若 CLI 尚未接入 `release`，stderr 提示并输出 `release=pending`，不失败；若命令可用但 `ok=false`/缺分区/崩溃则失败）+ **分发 / 作者 CI / 索引签名**（`index`/`install`/`ci init` 命令构造（含 `--sign-key`/`--sig-out`/`--index-sig`/`--pub`/`--force`）、目标与签名路径派生、引号往返、合并流 JSON 解析、`signature`/`index_signature` 显示格式化、`--sig-out`/`--index-sig` 客户端前置校验；`ci init --dry-run --json` 在 `.work/workbench-selftest/ci-mod` 夹具上真实运行并校验 YAML，不写工作流；`index`/`install`/`ci` 的致命 JSON 错误路径（含缺失签名私钥）；成功时输出 `ci=ok`；签名相关断言全部通过后追加 `sign=ok`）+ keygen + **signed pack/verify**（需要 `cryptography`）+ install 到假游戏根 + detached launch/日志捕获 + **Builder 生成 item 模组**；另含纯函数/内存断言：
  - catalog snippet 生成（hooks/events/lua_api/wasm_imports/manifest/exports/content_fields）；
  - **Insert snippet**：注释前缀（`.lua`→`--`，`.c/.h/.hpp/.rs`→`//`，数据文件无）、注释头格式（`<section>/<entry>`、空分节 `raw`、换行/制表符折叠）、追加空行/结尾换行、目标选择（当前可编辑代码文件/已修改代码文件仍就地追加/非代码或只读当前文件回退 `mod_files` 中第一个 `.lua`/未保存非代码拒绝且不丢修改/无 `.lua` 拒绝/无条目或无模组拒绝）与完整插入路径（在 `.work/workbench-selftest/snippet-mod` 临时夹具中：回退加载 `lib/helper.lua`、`file_modified`、`file_preview`、状态/日志、二次追加、`.rs` 用 `//` 头、未保存 `mod.ini` 拒绝、无 `.lua` 拒绝、不可读回退目标拒绝且不保留旧缓冲，并断言磁盘内容未变；夹具清理）；
  - **Ports Menu / Map-port 表单**：命令构建（必填/可选/配对）、必填缺失不覆盖原命令与状态文案、`--zip`/`--notes` 成对校验、`Quest/Species/Map` 整数校验、空格/引号/反斜杠加引号与 `split_command_line` 往返、`run_ports_custom` 首 token 允许列表（含 `menu`/`map-port`）；以及既有 Ports build 表单命令/引号/空字段逻辑。
  - **Ports Validate**：`ports_validate_command` 在 `build`/`menu`/`map-port` 后插入 `--dry-run`（保留原引号文本；已含 `--dry-run` 幂等；空命令/不支持 action/未闭合引号返回空），Build/Menu/Map-port 表单的验证命令字符串与 token 往返（含空格、Windows 反斜杠、单/双引号）；`build`/`menu`/`map-port` 校验失败不覆盖原命令的既有断言同样覆盖 Validate 前置条件。
  - **分发 / 作者 CI / 索引签名**：目标派生：`pack_out` 父目录（空 → `<cwd>/rmtool-out`，相对路径按 cwd，父目录为空 → cwd）、`<out>/index.json`、可编辑索引路径（空/相对/绝对）、`<game>/runtime_mods` 与 `<dest>/<mod id>`、`Game root` 为空拒绝；签名路径派生：`<index>.sig`（`derived_signature_path`）与 `<out dir>/index.json.sig`（`derived_index_sig_path`，空路径 → 空）；`resolve_install_sig` 规则：显式字段优先（相对路径按 cwd）、空字段仅在 `Pack 公钥非空 + 同目录 <index>.sig 存在` 时自动派生、其余返回空；`index_sign_options_error`（`--sig-out` 无 `--sign-key` → 错误含 `--sig-out requires --sign-key`；空/空白 `--sig-out` 不算）与 `install_sig_validation_error`（`--index-sig` 无 `--pub` → 错误含 `--index-sig requires --pub`；空 `--pub`/空白视为空）；`signature_display`/`index_signature_display`/`install_index_signature_display`（对象 → `<path> (<alg>, signed|verified)`；缺 `alg` 回退 `ed25519`、缺 `path` → `?`；`null`/缺字段/非对象 → `none`）；`index_ok_log_line` 与 `install_result_log_line` 的 `signature: <display>` / `index_signature: <display>`、`mode`、`verified`、`installed`、`check`（含失败）、`already_exists` 格式；`ed25519_crypto_hint`（文本提到 `cryptography` 且不含 `pip install` 时给 pip 提示，已有 pip 命令时不重复）；CLI 缺失签名私钥/缺 `cryptography` 的合并 JSON 错误可通过 `parse_cli_json` + `cli_json_error` 提取并在日志/输出中显示。`mod.ini` `[mod] id` 解析（注释、分节、裸 `id`、回退目录名）与发布报告优先的 `current_mod_id`；`index`/`install`/`ci init` argv（含 `--relink`、`--sign-key`、`--sig-out`、`--index-sig`、`--pub`、`--force`、`--dry-run`、`--json`、`--relink-ref`、`--mod-path`/`--out` 仅自检用；`--sign-key`/`--sig-out`/`--index-sig` 为空时不出现）与命令显示引号往返；合并流 JSON 解析（纯 JSON、stderr 错误行在 JSON 前/后、字符串里含 `}`/`{`、无 JSON → 失败）与 `cli_json_error` 回退；`run_author_ci` 空 Repo 拒绝、缺失仓库错误且不写文件；真实 `ci init <ci-mod> --mod-path . --out .work/workbench-selftest/ci.yml --relink-ref master --dry-run --json` → `ok=true`、`written=false`、`workflow` 含 `MHGUXX-Relink`/`rmod_check`/`rmod_audit`/`rmod_pack`/`ubuntu-latest`/`windows-latest`/`upload-artifact`/`RELINK_REF: "master"` 且 `ci.yml` 未创建；坏 ref（`bad ref`）→ 退出码 2、合并输出仍解析出 `ok=false` + `invalid --relink-ref`、未写文件；`index` 对不存在目录 → 退出码 2 的合并 JSON（`ok=false`、`command=index`、`directory not found`）且不创建输出目录；`index --sign-key <不存在私钥>` 对真实存在的输出目录 → 退出码 2 合并 JSON（`ok=false`、`command=index`、`signing key not found`），不创建 `index.json`/`.sig`；`install --dry-run` 对缺失索引 → 退出码 2 合并 JSON（`ok=false`、`command=install`、`index not found`）、目标派生正确且不创建 `<game>/runtime_mods`；`--sig-out` 无 `--sign-key` 与 `--index-sig` 无 `--pub` 两个客户端前置校验在启动子进程前拒绝（状态 `index options invalid` / `index signature requires --pub`，日志给出原因，不创建任何文件）；`apply_index_signature_prefill` 规则（签名成功自动填入 Install 的 `Index signature`、跟随新的签名路径、未签名重建清除自动填入、不覆盖用户手输路径，含用户清空/手输后重建分支）。**不执行真实的 index/签名写入、install 安装或 workflow 写入**；自检夹具在 `.work/workbench-selftest/` 内创建后清理。
  - 传 `--ports` 时另测 ports list + check + render hunts.tsv + 自定义 ports 命令 `list`，并断言表单预填（Menu SDK 与 Build SDK 一致；Map-port Source 为 `runtime_mods/<Build 模块>`）；此外在本地 Monster-Ports 有带 `recipe.py` 的构建模块时，实时走 Build 表单 `Validate` 路径：`build --dry-run <module> --sdk ... --out <selftest>/ports-validate-out` → `ports command OK`、输出含 `dry-run: ports build` 与 `validation: OK`、`--out` 未被创建。输出形如 `... api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok sign=ok`（未接 deps CLI 时为 `deps=pending`；未接 release 时为 `release=pending`）；既有输出 token（`release=ok ci=ok`、带 ports 时的 `ports=...`）顺序与写法保持不变，仅在末尾追加 `sign=ok`，失败时返回非零并在 stderr 指明断言；临时文件全部在 `.work/workbench-selftest/` 后清理，不写 `/tmp`。
- **`--screenshot PATH`**：保存最后渲染帧 BMP（隐含 `--frames 3`；用于文档/回归截图；不写 `/tmp`）。保存后可用图像工具转 PNG。
- **`--self-test-authoring`**：只读测试模板画廊（`rmtool templates --json`、`new`/`content batch` 参数构造）与工作区依赖报告（`rmtool load-plan --json`），不生成模组、不写文件。成功时输出单行汇总 `authoring self-test OK: mods=19 ready=19 templates=14 available=14 edges=2 problems=0`（模板检查不再静默；`available` 为当前 Relink 检出中可用的模板数）；任一项失败返回非零并打印对应错误。
- **`--self-test-install`**：在 `.work/` 独立夹具中验证同目录、双向嵌套、覆盖保护、备份与交换失败回退。无需游戏目录或 Relink 源码。

### Installation and rollback

The **Run** tab stages the selected mod before installing it into `<game>/runtime_mods/<source-folder>`. Source and destination must be separate directories. Linked files, redirected install targets and existing targets without a regular `mod.ini` are rejected. **Overwrite installed mod** applies to one attempt. The previous folder is retained at `<game>/.rmworkbench-install-*/previous/<source-folder>/`. If switching fails, Workbench attempts to restore it and logs the backup path if recovery fails. Restart Relink to load the change. The installer leaves save files and `enabled.txt` untouched.

Run `rmworkbench --self-test-install` for isolated path and rollback checks in `.work/`. No game installation or Relink checkout is needed.

## 补齐语言文件

1. 选择模组，在「本地化」页选参考语言，默认 `en`。点击「检查语言文件」查看各语言的键数、缺失、多余、空值、重复与解析错误。悬停在非零问题数上可查看对应键名或错误行。报告覆盖已有文件，勾选目标语言后也会列出缺失的目标文件。
2. 默认仅向已有的其他语言补齐缺失键。勾选目标语言可缩小范围。需要新增语言时同时勾选「新建缺失的语言文件」。需要用参考值替换已有空值时开启「替换已有空值」。已翻译的非空值保留。
3. 点击「预览补齐」，逐语言核对文件和键名。请先保存或重读源码页中尚未保存的语言文件。点击「写入预览内容」后再点「确认写入」，工作台会重新预览。改动清单有变化时需重新确认。刷新模组或修改选项后，旧预览失效。
4. 写入后会刷新报告。在源码页逐项翻译补齐的参考文本。键完整只代表结构检查通过，无法判断翻译质量。

### Locales

Select a reference language (default `en`) and run **Run report** to inspect all language files. Hover over issue counts for details. **Preview fill** lists the proposed keys without writing. By default it targets existing languages other than the reference. Select specific languages to narrow the scope, enable **Create missing files** to add languages, or opt into **Replace empty values**. Nonempty translations are preserved.

In **Diagnostics**, use **Fill dry-run** and confirm **Fill missing keys (write)** to copy missing English keys to existing languages. In **Locales**, save or reload pending locale edits in **Files** before choosing **Apply preview…** and confirming **Write files**. A changed plan requires another review. Translate the copied text in **Files** after the report refreshes.

The following two commands require a mod with `mod.ini` and `locales/en.ini`. Neither command writes translations or requires a Relink checkout. With multiple mods, the localized `hello-f1` example is preferred.

```bash
# 仅检查本地化桥接，预览向 ja 添加缺失键及替换空值
# Headless report and dry-run for ja, including creation and empty-value replacement
./build-workbench/rmworkbench --self-test-locale --workspace /path/to/mod

# 打开本地化页并运行只读报告 / Open the Locales tab with a report
./build-workbench/rmworkbench --locale-report --workspace /path/to/mod
```

## 构建

依赖：CMake 3.20+、C++17 编译器（Linux: clang/GCC；Windows: MSVC 2022 或 MinGW-w64）、Ninja 或 Make。SDL3 3.4.18 由 CMake FetchContent 获取（SHA-256 固定）；本机已装 SDL3 时也可用系统版本：

```bash
# Linux，使用系统 SDL3（开发机）
cmake -S workbench -B build-workbench -G Ninja -DCMAKE_BUILD_TYPE=Release -DRM_USE_SYSTEM_SDL3=ON
cmake --build build-workbench -j 8

# 通用（Linux/Windows，FetchContent 静态 SDL3；CI 使用）
cmake -S workbench -B build-workbench -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-workbench -j 8
```

ImGui 1.92.8（核心 + SDL3 + SDLRenderer3 后端 + `imgui_stdlib`）与 nlohmann/json 3.11.3 头文件已 vendor 在 `third_party/`（许可证见各自目录）。

## 运行

```bash
# 无窗口自检（CI；需要 Relink 检出；可选 Monster-Ports）
./build-workbench/rmworkbench --self-test \
  --relink /path/to/MHGUXX-Relink \
  --workspace /path/to/MHGUXX-Relink/sdk/runtime-mod/examples \
  --rmtool-root /path/to/MHGUXX-RM-Tools
# 传 --ports /path/to/MHGUXX-Monster-Ports 时额外跑 ports 检查

# 桌面窗口
./build-workbench/rmworkbench \
  --relink /path/to/MHGUXX-Relink \
  --workspace /path/to/runtime_mods

# 直接打开诊断页（选中 hello-f1；截图/回归）
./build-workbench/rmworkbench \
  --relink /path/to/MHGUXX-Relink \
  --workspace /path/to/MHGUXX-Relink/sdk/runtime-mod/examples \
  --tab diagnostics --select hello-f1

# 直接打开发布页（只读评审 hello-f1 + 下方分发/CI 区块；不点击按钮不会写文件）
./build-workbench/rmworkbench \
  --relink /path/to/MHGUXX-Relink \
  --workspace /path/to/MHGUXX-Relink/sdk/runtime-mod/examples \
  --tab release --select hello-f1

# 直接打开移植工具页（传入本地 Monster-Ports；表单带 Fill/Validate/Run）
./build-workbench/rmworkbench \
  --relink /path/to/MHGUXX-Relink \
  --workspace /path/to/MHGUXX-Relink/sdk/runtime-mod/examples \
  --ports /path/to/MHGUXX-Monster-Ports \
  --tab ports --select hello-f1
```

- `--relink` 也可用 `MHGUXX_RELINK`，`--workspace` 默认当前目录；`--rmtool-root` 默认编译期源码目录，也可用 `RMTOOL_HOME`；`--python` 默认 `python3`（Linux）/`python`（Windows），也可用 `RMTOOL_PYTHON`。`--ports` 也可用 `MHGUXX_MONSTER_PORTS`；启动时若该路径有效会自动执行一次 `ports list`（仅只读）。
- 截图/回归：`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software ./rmworkbench --screenshot shot.bmp --frames 3 --relink ... --workspace ... [--ports ...] [--tab diagnostics|release|ports --select hello-f1]`（Linux；诊断页/发布页自动运行评审，`--frames 3` 取第三帧即可看到结果；建议 `--frames 5`–`6` 更稳）。发布页上方评审区与下方分发/CI 区各自滚动；Index 的 `Signing key (--sign-key)`/`Signature output (--sig-out)` 行、Install 的 `Index signature (--index-sig)` 行与三个区块在 1360×860 下同屏可见（`--tab release --select hello-f1`，中文界面）。Ports 页三表单标题栏含 `Validate` 按钮。`--tab N` 的数字为视觉顺序（0 清单 … 13 发布）。
- **不会写 `imgui.ini`**（`io.IniFilename = nullptr`）。本地化报告和预览只读，确认后才会修改语言文件；发布页的评审仍只读（`--report-only`，不写归档或 `release.json`/`RELEASE.md`），下方 Index/Install/Author CI 仅在点击对应按钮时写入 `index.json`、签名文件（`Build index` 带 `Signing key` 时的 `<out>/index.json.sig` 或 `--sig-out` 指定文件）、`<game>/runtime_mods/<id>` 或 `.github/workflows/rm-mod.yml`；`Signature output`/`Index signature` 的浏览对话框只选路径，取消不写入。保存、生成、打包、安装、启动和自检等操作会按相应功能写入文件。工作台对 WASM 和 Native 仅做静态读取。

## 已知限制

- **诊断页**一次只针对当前选中 mod；Explain 仅封装 `rmtool explain --check`（主题浏览/单条查询请用 CLI `rmtool explain --list` / `rmtool explain <text>`）；跨 mod 批量诊断未做。
- **发布页**：评审部分仍只做 `rmtool release <mod> --report-only` 只读评审——不生成 `dist/`、`.rmod` 归档或 `release.json`/`RELEASE.md`（打包请用「打包」页或 `rmtool release` 非 `--report-only` 模式）；`audit` 的 medium/high 风险按契约非阻塞（仍会出现在 `warnings` 与审计分区中）；不替代游戏内手动核对；`Copy summary` 复制的是英文纯文本摘要；若 CLI 未接入 `release`，面板提示命令不可用，自检输出 `release=pending`。
  - **Index**：只索引当前 `pack_out` 的父目录（`load_manifest` 默认 `rmtool-out/<模组目录>.rmod`；改 `pack_out` 即改索引目录），不会自动发现 `dist/` 或任意其他目录；目标目录不存在时由 CLI 报 `directory not found` 并显示（不创建目录）；空目录会生成 `count=0` 的 `index.json`（CLI 行为，不报错）；坏归档/未签名/`--pub` 不匹配等由 CLI 决定 `ok`/`skipped`/退出码（1 或 2）并在面板显示；`--pub` 只取 Pack 页公钥字段（非空才传，路径解析为绝对路径），`--force` 只由复选框控制；索引写入 `<out dir>/index.json`，不生成归档；工作台不自动重跑索引，也不在 `pack`/`release` 后自动重建索引（需点击 `Build index` 或 CLI `release --with-index`）；`Open output folder` 会创建不存在的输出目录。
    - **Index 签名**：工作台**不生成密钥**（请用「打包」页 **Keygen (ed25519)** 或 CLI `rmtool pack keygen`）；`Signing key (--sign-key)` 是独立字段，**不会隐式复用** Pack 私钥——点 `Use Pack key` 才把 Pack 页路径复制过来，空 = 未签名（不传 `--sign-key`）；`Signature output (--sig-out)` 仅在非空时传（默认 CLI 写 `<out>/index.json.sig`，占位提示显示派生路径）；`--sig-out` 非空而 `Signing key` 为空时工作台在启动 CLI 前拒绝（不创建任何文件）；`--pub` 与 `--sign-key` 相互独立（`--sign-key` 不要求 `--pub`；`--pub` 仍只用于归档验签）；签名只在 CLI `index` 成功（`ok=true` 且退出码 0）时写入，被跳过/无效归档或无效索引时 `signature` 为 `null` 并在 CLI warnings 记录；签名/验签需要 Python `cryptography`（缺失时 CLI 退出码 2 + `python -m pip install cryptography` 提示；若错误文本只提 cryptography 未含 pip 安装命令，日志追加 `[hint]`）；已有索引或签名而未勾选 `--force` 时由 CLI 拒绝（退出码 2）；`--force` 且未设 `--sign-key` 时 CLI 删除旧同目录 `<out>.sig`（避免旧签名看似对应新索引，warnings 中有记录，原始 JSON 输出可见）；`--sig-out` 相对路径按当前目录解析；工作台不解析/不校验私钥内容（交给 CLI，缺失/非法/缺 `cryptography` 的错误显示在结果行/日志/原始输出）；签名成功后仅自动填入 `Index signature` 字段（不覆盖用户已手输路径），失败不改变该字段；自定义 `--sig-out` 的签名路径会通过该自动填入传递到 Install，无需手工复制。工作台只暴露 Ed25519 签名/验签选项（`--sign-key`/`--sig-out`/`--pub`/`--index-sig`）；归档 HMAC `--key` 仍未暴露（请用 CLI）。
  - **Install from index**：依赖 Run 页 `Game root`（未设置时拒绝；不支持在本区块单独填 game root/`--dest` 其他目录，`--dest` 固定为 `<game root>/runtime_mods`）；模组 ID 取发布报告/`mod.ini`（无法解析时回退模组目录名），不支持任意 ID 或版本；索引路径默认 `<pack out dir>/index.json`，可手动覆盖（不自动跟踪 `release --out dist`，需自行填 `dist/index.json`）；`Install` 是真实写入（`runtime_mods/<id>`，CLI 会复检目标；已存在目标必须勾选 `--force`；上游 `rmod_pack.py install --force` 的覆盖语义以 CLI 报告为准）；`Install dry-run` 只校验并在已有目标且未勾选 `--force` 时按 CLI 规则报错，不创建目录；工作台不运行游戏/不验证存档或 `enabled.txt`；失败时输出/日志保留 CLI 的合并 JSON 与 stderr 摘要。
    - **索引签名**：工作台不生成/不解析密钥，只把路径传给 CLI；`--index-sig` 与 `--pub` 必须同时提供（CLI 规则；Pack 公钥为空且显式填写 `Index signature` 时工作台在启动 CLI 前拒绝，状态 `index signature requires --pub`，不创建目标/目录）；`Index signature` 为空时仅在「Pack 公钥非空 **且** 同目录 `<index>.sig` 存在」时自动派生并传 `--index-sig`（CLI 在解析索引、运行上游工具或写入前按 INDEX 原始字节验证）；空字段且存在 `.sig` 但 Pack 公钥为空时，仅警告提示（不传 `--index-sig`、不验证，`index_signature: none`），不会静默触发 `--index-sig requires --pub`；自动派生只识别默认 `<index>.sig` 文件名，自定义签名路径需填写在字段中（用 Workbench 签名生成索引后会按签名路径自动填入；之后改索引路径不会自动跟随，需自行修改/清空）；显式 `--index-sig` 的验证错误（签名缺失/格式错误/算法不支持/公钥非法/签名不匹配）由 CLI 退出码 1 报告并显示、不写目标，缺 `cryptography` 为退出码 2 + pip 提示（或追加 `[hint]`）；未传 `--index-sig` 时 `index_signature` 为 `none`（JSON 与结果行）；`--index-sig` 不改变 `--force`/`--dry-run` 语义；`--pub` 同时用于归档验签（`index_signature` 与 `archive.verified` 分别来自 JSON）。
  - **Author CI**：`Repo` 需为 git 仓库根或其中的模组目录（含 `mod.ini`）；非 git 目录且未提供 `--mod-path` 时由 CLI 报 `not inside a git repository` 并显示（工作台未暴露 `--mod-path`/`--out` 字段；root 布局/子目录布局自动判定，需自定义路径或模组不在仓库内时请用 CLI）；`Relink ref` 默认 `master`，留空交由 CLI 默认；`Preview workflow` 永不传 `--force`，`Write workflow` 仅在勾选 `Force overwrite (--force)` 时覆盖已有 `.github/workflows/rm-mod.yml`（否则 CLI 报 `workflow already exists...` 并显示）；不执行 `git add/commit`，不运行 GitHub Actions，不验证工作流在 Actions 上的实际运行（模板本身已由 CLI/真实 Actions 验证）；`Copy YAML` 仅在已有预览/写入结果时复制（未预览时只记日志，不写剪贴板）。
  - **自检范围**：`--self-test` 对 `index`/`install` 做纯命令/目标/签名路径/显示格式/客户端前置校验断言与致命错误路径（缺失输出目录、缺失签名私钥、缺失索引；不写索引/签名、不安装、不写工作流），对 `ci init` 做真实 `--dry-run`（不写文件）；**不执行**签名成功、真实 index 写入、install 安装或 workflow 写入（成功路径由本地真实 CLI 命令契约验证，不在自检内执行）；签名断言全部通过后输出末尾追加 `sign=ok`，既有 token 顺序与写法不变。
- **Locale fill** 在诊断页只补齐已有语言文件中的缺失键。新建语言文件、更改参考语言或替换空值请使用「本地化」页。两处写入都需要预览和确认。填入的是参考文本，需要后续翻译。
- **Deps** 在诊断页只分析选中模组及同级依赖。需要检查整个工作区时，请使用「加载计划」。旧版 CLI 缺少 `deps` 时，诊断页提示命令不可用，自检显示 `deps=pending`。**六段依赖/`provides` 别名/advisory（2026-12-30）**：`deps`/`load-plan` 的 JSON 新增 `provides`/`aliases`/`advisories`/`soft_conflicts` 与别名边 `alias`/`providers`、环参与者+边文案；Workbench 未改 C++（沿用既有 `edges`/`conflicts`/`issues`/`cycles`/`order` 解析与显示，故 `aliases`/`advisories`/`soft_conflicts`/`provides` 与环边明细不单独渲染，advisory 只影响警告行/`warnings` 摘要，不影响 `ok`）；完整新字段请用 CLI `--json`。
- **API Catalog 片段**：`Copy`/`Copy snippet` 仍只写剪贴板；`Insert snippet` 只追加到 `.lua/.c/.h/.hpp/.rs` 代码文件（不改 `.ini/.json/.txt` 等数据文件），不自动保存、不切换标签页（需在「源码」页 `Save file`/`Ctrl+S`），也不提供撤销/重做或语法高亮；`selected_file` 必须已在 Files 页列出且可编辑（≤96KB 文本；`.hpp` 已加入扫描；二进制/超大/不存在文件不会被选作目标）；无未保存非代码修改时回退到 `state.mod_files` 排序后的第一个 `.lua`（可能是 `lib/...` 等子目录文件，不保证是 `main.lua`）；当前文件有未保存修改且不是代码文件时拒绝而不是丢弃；`lua_api` 分节条目是 `rmtool catalog` 中的名称（通常不带 `rm.` 前缀），因此生成 `-- TODO: rm support for <entry>`，仅当条目本身以 `rm.` 开头时原样复制；manifest 插入的是 `sample` 样例值（注释头记录条目），hooks/events 生成的是最小模板（含 TODO 占位），运行前需自行补全逻辑。
- **Ports 表单**：`Build`/`Menu`/`Map-port` 三个表单生成 `Fill`/`Validate`/`Run` 三类动作，`Validate` 只做 `rmtool ports <action> --dry-run` 参数/文件预检（不运行 `build_port.py`/`build_menu.py`/`map_port.py`、不写输出）；预检不解析 ARC 内容、不验证完整游戏资源/工具链（`build` 的 `--sdk`/`--root`/`--ndk` 缺失只警告、`--out` 新路径等由预检校验；`menu` 的 notes 文件/zip 与 out 相异/新路径；`map-port` 的源模块结构/任务与物种匹配、本地模板文件、数值范围/out 不与源重叠等）；真正执行 `Run …` 时仍由对应 Monster-Ports 脚本校验并报错显示在页内输出。`Out`（以及 `menu` 的 `Zip`）必须是新路径，相对路径相对 Monster-Ports 根目录；`--sdk` 需包含 `mod_native.h`（本机 Relink 为 `<relink>/runtime`）；`--root` 需本地 4G/GU 资源布局；仅登记而无 `ports/<module>/recipe.py` 的模块会被 `build_port.py` 以 `invalid choice` 拒绝（Build 下拉已标注 `(no recipe)`）。`Menu` 的 `--zip`/`--notes` 表单仅校验成对，`.zip`/`.txt`/`.md` 后缀、zip 与 out 相异、路径不存在由 `build_menu.py` 校验；`Map-port` 表单校验六项必填与 `Quest/Species/Map` 的整数写法，范围（quest 10,000,000–99,999,999、species 1–4095、map 1–27/101–127）、`Source` 存在性与内容、`Template` 原版 ARC、`Out` 新目录等由 `map_port.py` 校验（例如缺失 `Source` 会显示脚本 traceback）；`Source` 预填 `runtime_mods/<Build 模块>` 只是默认值，不保证目录已存在。`Fill …` 只填命令不执行；`Validate` 重新生成并在 action 后插入 `--dry-run` 后经 `run_ports_custom` 预检（命令框更新为 `--dry-run` 命令，输出显示在页内与日志）；`Run …` 重新生成并真实执行；表单校验失败时三者都不会覆盖原命令/不会运行。自定义命令框/`Run command` 仍可用于 `menu`/`map-port`/`run <tool>` 等，但按输入原样执行、不自动预检。自检覆盖命令生成、校验、Validate 命令字符串/引号往返、表单预填与既有 ports 调用（list/check/render/custom list）；带 `--ports` 且本地存在带 `recipe.py` 的模块时额外实时跑 Build `Validate`（`--dry-run`，断言 `--out` 未创建）；**不运行真实构建**。本地已验证 `menu`/`map-port` 参数可转发到真实脚本并在校验阶段失败且不产生输出（真实构建需本机资源与工具链，会写入输出目录）。
- **M3 构建器**目前 Workbench 表单覆盖 item/armor/weapon 的基础单级字段（`rmtool content new` 在 CLI 侧新增的本地化/多级武器/多级防御等参数尚未暴露到表单；用 CLI 或后续版本）。
- 尚未实现：多行撤销/语法高亮（内置编辑器为基础文本编辑）；内容构建器不含风格/控制器/任务/地图/怪物/护石/预设。
- Relink 启动不做存档/配置修改；若游戏或 exe 缺失只报错不自动下载；日志只在 `.work/workbench-logs/` 下生成。
- 中文 UI 依赖系统 CJK 字体；无字体时自动回落英文（不会出现缺字方块）。
- Linux 端已本地构建 + `--self-test`（含 audit/explain/locale/pack/deps/release/`ci=ok`/`sign=ok`，带 `--ports` 时含 ports 检查与 Build Validate 干跑）+ `--self-test-install/authoring/locale` + 离屏 GUI 冒烟/截图（`--tab release --select hello-f1` 显示 Index/Install 签名字段与三个区块）+ 真实 `index`/`install`/`ci init` 命令契约验证（签名 `--pub` 索引、`--sign-key`/`--sig-out` 默认与自定义签名路径、`--index-sig` + `--pub` 的 dry-run/真实安装与 `index_signature` 校验、篡改索引退出码 1 且不写入、`--force` 覆盖、dry-run 不写、安装后复检、`--sig-out requires --sign-key` / `--index-sig requires --pub` / `signing key not found` 致命 JSON）；Windows 端通过 CI（FetchContent SDL3 + MinGW-w64）构建 + `--self-test` 验证，未在真实 Windows 桌面交互测试；Windows 路径引号逻辑在命令拆分器层面做了处理，但未在 Windows 实机验证 `Run build`/`Validate`/`install`。Windows 下 `capture_python` / `launch_detached` 为子进程 stdin 使用独立可继承的 `NUL` 读句柄（`CreateFileW(L"NUL", GENERIC_READ, ...)`，`CreateProcessW` 后立即关闭，避免父进程无控制台或 stdin 无效/不可继承时 `STARTF_USESTDHANDLES` 导致创建失败；无句柄泄漏），该分支仅代码审阅，未在 Windows 实机验证。
