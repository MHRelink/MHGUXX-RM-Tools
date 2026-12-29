# RM Workbench（M2 + M3）

`rmworkbench` 是 MHGUXX-Relink **Runtime Mods（RM API）** 作者的桌面工作台，C++17 + Dear ImGui 1.92.8 + SDL3（SDL_Renderer3；跨平台：Linux / Windows）。它不复制 SDK 规则，所有目录/检查/体检/诊断逻辑通过 `python -m rmtool ... --json` 调用本仓库的 Python CLI。

## 功能（M2 + M3）

- **项目/Mod 列表**：扫描 Workspace 下的 `mod.ini`（单个 mod 目录、`runtime_mods/` 或 Relink `examples/` 均可），显示 `id [kind] - name`。
- **Manifest 标签页**：查看/编辑 `mod.ini`，`Save mod.ini` 写回文件（纯文本编辑；保存后建议重新 Check）。
- **Check 标签页**：运行 `rmtool check --json`，按目标显示 errors/warnings 与原始 `rmod_check` 输出。
- **Audit 标签页**：运行 `rmtool audit --json`，显示风险等级（high/medium/low）、errors/warnings、按严重度/类别分组的命中位置（`file:line`）与文件列表；只读、不阻止加载。
- **Inspect 标签页**：运行 `rmtool inspect --json`，显示 Lua 入口、WASM imports/exports（含未知导入）、Native 格式/符号检查、AOT 提示与错误/警告。
- **诊断（Diagnostics）标签页（M3，11 个标签页之一）**：选中 mod 后打开/切换 mod 时自动清空并刷新（`Refresh all diagnostics` 可手动重跑）；三个分区：
  - **Explain check**：`rmtool explain --check <mod> --json`（退出码 1 仍返回有效 JSON）；逐条显示 error/warning 消息、主题 `[id] title`、`cause` / `fix` / `see`；若某主题缺 `cause`/`fix`，回退调用 `rmtool explain <id> --json` 补齐（本会话缓存），仍缺则只显示标题；无匹配主题显示 `(no topic match)`；同时显示 `returncode` 与 0 错误/警告状态。
  - **Locale report**：`rmtool locale report <mod> --json`（有缺键/空值/缺失语言时退出码 1，仍解析 JSON；缺 `locales/` 或 CLI 错误时显示友好错误摘要）；显示参考语言、已存在语言、键数，逐语言 `missing` / `extra` / `empty` / `duplicates` / `parse_errors`（或 `(clean)`）、缺失语言、errors/warnings。按钮：**Fill dry-run**（`locale fill <mod> --json`，只显示将补键，不写文件）；**Fill missing keys (write)**（`locale fill <mod> --write --json`，**显式写入**现有 `locales/*.ini`，显示结果后自动重跑 report）。不传 `--create`（缺失语言文件请用 CLI `locale fill ... --create`）；写入只追加参考语言缺失键并带 TODO 注释，不翻译。
  - **Deps**：`rmtool deps <mod> --json`（依赖/版本范围/冲突/load_order 分析；退出码 1 仍为有效 JSON）；显示分析的模组及版本、加载顺序、顺序约束（after/before）、依赖边（`OK` / `MISSING` / `UNSAT`，可选依赖、已装版本、issue）、冲突（`CONFLICT`）、issues（error/warning）、cycles 及 errors/warnings 摘要。若 `rmtool deps` 尚未接入 CLI，面板显示 `deps command unavailable...` 及 `rmtool: error: ...` 摘要，不崩溃。
- **源码（Files）标签页**：列出 mod 目录内 `.lua/.ini/.json/.md/.c/.h/.rs/.toml/.txt` 等文件（深度≤2；跳过 target/build/data 等）；**内置轻量编辑器**：文本文件（≤96KB）可直接编辑（`InputTextMultiline`），`Save file` 显式保存、`Reload file` 重读、`[已修改]` 标记；二进制/超限只读预览。可选外部编辑器（`--editor` / `RM_WORKBENCH_EDITOR`，留空则系统默认程序打开）；`Refresh files` / `Open folder`。切换文件时未保存修改会丢弃并记日志。
- **构建（Builder）标签页（M3）**：选择 `item`/`armor`/`weapon`，填写 Mod ID、原生 ID、名称、描述、输出目录与内容键，以及按类型字段（item: icon/rarity/sell/max carry；armor: part/model/price/defense；weapon: kind/attack/kire/model/price/rarity）；点击 **Generate content mod** 调 `rmtool content new` 生成完整 Lua 内容模组（`mod.ini`、`main.lua`、`lib/`、`README.md`）并自动 `rmod_check`；显示输出，`Open output folder` 打开输出目录。
- **Pack 标签页**：设置输出 `.rmod` 路径（默认 `rmtool-out/<mod-id>.rmod`）；**Pack** 调 `rmtool pack pack ... -o ... [--ed25519-key KEY]`，**Verify** 调 `pack verify ... [--ed25519-pub PUB]`；可选 **Keygen (ed25519)**（`rmtool pack keygen --out DIR`，自动填入 `ed25519.key`/`ed25519.pub`，并提示备份私钥）；显示输出/退出码。未设私钥时为未签名归档；仅点击 Pack/Keygen 才写文件。**ed25519 keygen/签名依赖上游 `rmod_pack.py` 所需的 Python `cryptography` 包**（`python -m pip install cryptography`；缺失时日志给提示，未签名打包不受影响）。
- **API Catalog 标签页**：搜索/过滤 `rmtool catalog`（hooks/events/exports/wasm_imports/lua_api/manifest/content_fields）；选择条目时记录所属分节。详情区按钮：**Copy** 复制原始条目（Ctrl+点击也可复制）；**Copy snippet** 按所选分节复制可粘贴片段——hooks → `rm.hook("<entry>", rm.BEFORE, 0, function(call)\n  -- TODO\n  rm.call_next(call)\nend)`；events → `rm.event("<entry>", 0, function(kind)\n  -- TODO\nend)`；lua_api → `-- TODO: rm support for <entry>`（条目以 `rm.` 开头时原样复制）；wasm_imports → 声明文本；manifest → `sample` 样例值；exports/content_fields → 原样条目；其他/未记录分节 → 所选文本。按钮带 tooltip，复制写入日志；**Search docs** 仍用 `rmtool api --json` 在 Relink 文档/SDK/示例中定位说明，显示 `file:line text`。
- **Ports 标签页**：填写 `MHGUXX-Monster-Ports` 检出路径并 **Load ports**（`rmtool ports list --json`；命令行已给 `--ports` 时启动自动加载一次），以表格只读显示 registry 模块；支持 **Check registry**（`ports check [--mods DIR]`）、**Render hunts.tsv**（`ports render --out FILE`）。新增 **Build port (form)** 表单：
  - `Module`（可输入；已加载 registry 时旁带下拉从模块列表选择；无 `ports/<module>/recipe.py` 的仅登记模块标注 `(no recipe)`，默认预选第一个带配方的模块；`build_port.py` 只接受带 `recipe.py` 的模块，本机为 `azure-rathalos` / `molten-tigrex` / `pink-rathian`）、`Root`（`--root`: `04_assets` 的父目录）、`SDK`（`--sdk`: 含 `mod_native.h` 的 Relink `runtime/` 目录，加载 ports 时若为空自动填入 `<relink>/runtime`）、`CC`（`--cc`: MinGW-w64 x86_64 GCC 路径或命令）、`NDK`（`--ndk`: Android NDK 根目录，建议 r27c）、`Out`（`--out`: 新的输出目录）。
  - **Fill build command**：仅把非空字段拼成 `build <module> [--root ...] [--sdk ...] [--cc ...] [--ndk ...] [--out ...]` 填入下方自定义命令框，**不执行**；含空格/引号/反斜杠的值自动加引号（Windows 路径可安全通过 `split_command_line`）。随后可手动编辑命令再 `Run command`。
  - **Run build**：生成同样命令并调用既有 `run_ports_custom` 执行（`rmtool ports build ...` → Monster-Ports `tools/build_port.py`）；参数与 `build_port.py` 完全一致（`MODULE --root --sdk --cc --ndk --out`，全部为 `build_port.py` 必填，表单只追加非空字段，缺失项由 `build_port.py`/argparse 报错）；需要本地 `04_assets` 资源、MinGW-w64 与 Android NDK，且 `Out` 必须是不存在的新目录。
  - `menu` / `map-port` 仍通过下方自定义命令（`menu ...`、`map-port ...`、`run <tool> ...`）；自定义命令按 shell 风格引号拆分后原样透传（相对路径相对 Monster-Ports 根目录；首 token 仅允许 `info/list/check/render/reserve/build/menu/map-port/run`）。输出显示在页内。
- **Run 标签页（本地运行回路）**：
  - `Relink executable` / `Game root`（默认自动探测 `<relink>/build/mhguxx-relink[.exe]` 与其目录；可用 `--relink-exe`/`--game-dir` 覆盖，`...` 选文件/目录）。
  - **Install selected mod → runtime_mods**：把当前 mod 目录复制到 `<game>/runtime_mods/<id>`（已存在需勾选 `Overwrite installed mod`；不自动改存档/不写 `enabled.txt`）；重启 Relink 生效。
  - **Launch Relink**：detached 启动 exe（cwd=game root），stdout/stderr 重定向到 `.work/workbench-logs/relink-YYYYMMDD-HHMMSS.log`（不写 `/tmp`）；**Refresh log** 读尾部（最多 16KB）显示在 Run 页；**Auto refresh (0.75s)** 自动轮询（默认开）并高亮错误（红）/警告/hint（黄）行（最多 400 行）；**Open log file** / **Open game folder** 用系统默认程序打开。
  - Manifest/Ports/Run 页提供 **Open folder / Open mod folder**（`SDL_OpenURL file://…`，系统文件管理器/默认程序）。
- **文件夹选择**：Relink / Workspace / Ports / Game root 路径旁 `...` 调 SDL3 原生目录选择；Relink exe 用原生文件选择（取消/不可用不影响已有路径）。
- **中文 UI**：自动探测系统 CJK 字体（Linux Noto CJK/WQY；Windows 微软雅黑/黑体/宋体/等线；macOS PingFang/STHeiti）并切换中文界面；无 CJK 字体时回落英文 UI。可用 `--cjk-font PATH` 指定字体，`--no-cjk-font` 强制英文/默认字体。新增诊断/片段/构建表单文案均使用 `tr("English", "中文")`，两种 UI 均可用；诊断结果颜色随深/浅主题调整。
- **主题**：默认深色；`--theme dark|light` 或顶栏 `主题` 按钮 / `Ctrl+T` 切换深/浅色（浅色截图见 `docs/evidence/2026-12-29-m2-workbench-light.png`）。
- **日志条**：显示命令结果/错误；`Reload` 重新扫描 Workspace 并刷新 catalog。`--ports` 启动自动加载 registry 也会记日志。
- **键盘快捷键**：`F5` 重载 Workspace + Catalog；`Ctrl+S` 保存（清单页保存 `mod.ini`，源码页保存当前文件）；`Ctrl+T` 切换深/浅主题；`Ctrl+Enter` Check；`Ctrl+Shift+Enter` Inspect；`Ctrl+Shift+A` Audit（需选中 mod；输入框聚焦时也能触发）。
- **`--tab NAME|N` / `--select MOD|N`**：启动时直达指定详情页（`manifest`/`check`/`audit`/`inspect`/`files`/`builder`/`pack`/`catalog`/`ports`/`run`/`diagnostics` 或 `0..10`）与模组（目录名或 0 起始序号）；用于截图/回归/演示。诊断页可配合 `--tab diagnostics --select hello-f1` 无交互自动运行并显示三项结果。
- **`--self-test`**：无窗口自检，顺序为 catalog + inspect + check + audit + api 检索 + **诊断**（`explain --check` 干净路径 + `.work/workbench-selftest/explain-bad` 的非零退出/有效 JSON/主题 `cause`+`fix` 路径；`locale report` 干净路径 + 临时副本的缺键 report/干跑/`--write`/复检，绝不改上游 examples；`deps` 已接入 CLI 时要求干净 `deps=ok`，未接入时打印 `deps=pending` 提示但不失败）+ keygen + **signed pack/verify**（需要 `cryptography`）+ install 到假游戏根 + detached launch/日志捕获 + **Builder 生成 item 模组**；另含纯函数断言：catalog snippet 生成（hooks/events/lua_api/wasm_imports/manifest/exports/content_fields）与 Ports build 表单命令/引号/空字段逻辑。传 `--ports` 时另测 ports list + check + render hunts.tsv + 自定义 ports 命令 `list`。输出形如 `... api_matches=12 explain=ok locale=ok deps=ok ports=6 ports_check=ok ports_render=ok ports_cmd=ok`（未接 deps CLI 时为 `deps=pending`）；临时文件全部在 `.work/workbench-selftest/` 后清理，不写 `/tmp`。
- **`--screenshot PATH`**：保存最后渲染帧 BMP（隐含 `--frames 3`；用于文档/回归截图；不写 `/tmp`）。保存后可用图像工具转 PNG。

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
```

- `--relink` 也可用 `MHGUXX_RELINK`，`--workspace` 默认当前目录；`--rmtool-root` 默认编译期源码目录，也可用 `RMTOOL_HOME`；`--python` 默认 `python3`（Linux）/`python`（Windows），也可用 `RMTOOL_PYTHON`。`--ports` 也可用 `MHGUXX_MONSTER_PORTS`；启动时若该路径有效会自动执行一次 `ports list`（仅只读）。
- 截图/回归：`SDL_VIDEODRIVER=offscreen SDL_RENDER_DRIVER=software ./rmworkbench --screenshot shot.bmp --frames 3 --relink ... --workspace ... [--tab diagnostics --select hello-f1]`（Linux；诊断页自动运行，`--frames 3` 取第三帧即可看到结果；建议 `--frames 5` 更稳）。
- **不会写 `imgui.ini`**（`io.IniFilename = nullptr`），不写 `/tmp`；仅在你点击 Save / Pack / Install / Launch / Fill missing keys (write) / Run build 时写对应文件（`mod.ini` / `.rmod` / game `runtime_mods` / `.work/workbench-logs` / `locales/*.ini` / `--out` 目录由 Monster-Ports 写入）；不执行 mod 代码（WASM/Native 仅静态读取）。
- 诊断页的 Explain/Locale report/Deps 默认只读；唯一会修改工作区文件的诊断动作是 **Fill missing keys (write)**（写入 `locales/*.ini`，有明确按钮与 tooltip）；`Fill dry-run` 不写文件。

## 已知限制（M2 + M3）

- **诊断页**一次只针对当前选中 mod；Explain 仅封装 `rmtool explain --check`（主题浏览/单条查询请用 CLI `rmtool explain --list` / `rmtool explain <text>`）；跨 mod 批量诊断未做。
- **Locale fill** 不创建缺失语言文件（未传 `--create`，缺失语言文件由 report 列为错误；需要时用 CLI `locale fill MOD --create --write`）；写入内容为参考语言文本 + TODO 注释，不自动翻译；写入后不会自动备份（git 可追踪）；`Fill missing keys (write)` 无二次确认对话框，点击即写。
- **Deps** 依赖 `rmtool deps` CLI（现已接入；若在缺少该子命令的 CLI 下，面板显示错误摘要、`--self-test` 输出 `deps=pending` 且不失败；接入后自检要求选中 mod 的 deps 报告 `ok=true`，否则失败）。deps 只分析目标 mod 及其同级 siblings 依赖闭包，不做跨目录/已安装 runtime_mods 的图分析。
- **API Copy snippet** 只复制到剪贴板，不直接插入文件/编辑器；lua_api 分节条目是 `rmtool catalog` 中的名称（通常不带 `rm.` 前缀），因此生成 `-- TODO: rm support for <entry>`，仅当条目本身以 `rm.` 开头时原样复制；manifest 复制 `sample` 样例值而非整行 `key = sample`；hooks/events 生成的是最小模板（含 TODO 占位），运行前需自行补全逻辑。
- **Ports build 表单**只覆盖 `build`（`menu`/`map-port` 仍用自定义命令）；不做本地 `04_assets`/工具链/NDK 预校验（由 `build_port.py` 报错并显示输出）；`Out` 必须是新目录；相对路径相对 Monster-Ports 根目录；`--sdk` 需包含 `mod_native.h`（本机 Relink 为 `<relink>/runtime`）；`--root` 需本地 4G/GU 资源布局；仅登记而无 `ports/<module>/recipe.py` 的模块会被 `build_port.py` 以 `invalid choice` 拒绝（表单下拉已标注 `(no recipe)`）；未实际运行构建（自检仅验证命令生成与既有 ports 调用；真实构建需本机资源与工具链）。
- **M3 构建器**目前 Workbench 表单覆盖 item/armor/weapon 的基础单级字段（`rmtool content new` 在 CLI 侧新增的本地化/多级武器/多级防御等参数尚未暴露到表单；用 CLI 或后续版本）。
- 尚未实现：多行撤销/语法高亮（内置编辑器为基础文本编辑）；内容构建器不含风格/控制器/任务/地图/怪物/护石/预设。
- Relink 启动不做存档/配置修改；若游戏或 exe 缺失只报错不自动下载；日志只在 `.work/workbench-logs/` 下生成。
- 中文 UI 依赖系统 CJK 字体；无字体时自动回落英文（不会出现缺字方块）。
- Linux 端已本地构建 + `--self-test`（含 audit/explain/locale/pack/deps）+ 离屏/真实显示 GUI 冒烟 + 中文/英文/深浅主题截图；Windows 端通过 CI（FetchContent SDL3 + MinGW-w64）构建 + `--self-test` 验证，未在真实 Windows 桌面交互测试；Windows 路径引号逻辑在命令拆分器层面做了处理，但未在 Windows 实机验证 `Run build`。
