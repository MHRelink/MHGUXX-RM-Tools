"""Error explanation / diagnosis helpers for RM API mods (M3).

A small, curated knowledge base mapping upstream ``rmod_check.py`` messages
(and common runtime/pack failures) to likely causes, fixes and docs.  Used by
``rmtool explain [QUERY...]`` and ``rmtool explain --check MOD_DIR``.
"""

from __future__ import annotations

import re

TOPICS: list[dict] = [
    {
        "id": "bad-game",
        "title": "game 字段不是 1.4.0",
        "patterns": [r"game '.*' is not 1\.4\.0", r"game.*1\.4\.0"],
        "cause": "mod.ini 的 game 声明与宿主支持的游戏版本不一致；当前 RM API 只支持 MHGU 1.4.0（含更新数据的 exefs/romfs）。",
        "fix": "把 mod.ini 的 [mod] game 改成 game = 1.4.0；确认使用的游戏 exefs 来自 1.4.0 更新并已合入 romfs。",
        "see": ["docs/RUNTIME-MODS-GUIDE.md（安装/游戏文件）", "rmtool check --json MOD"],
    },
    {
        "id": "bad-api",
        "title": "api 版本不受支持",
        "patterns": [r"api '.*' is not supported", r"host supports api = 1"],
        "cause": "mod.ini 的 api 不是宿主支持的 1；RM API 版本目前固定为 1。",
        "fix": "设置 api = 1；不要把它写成运行时 ABI 版本（Native ABI 见 RUNTIME-MODS-API.md）。",
        "see": ["docs/RUNTIME-MODS-API.md"],
    },
    {
        "id": "bad-version",
        "title": "版本号不是合法 SemVer",
        "patterns": [r"invalid version '", r"use MAJOR\.MINOR\.PATCH"],
        "cause": "version 必须是 MAJOR.MINOR.PATCH，可带 -pre（如 1.0.0、1.2.3-beta.1）；依赖范围也基于它比较。",
        "fix": "改成三段的数字版本，如 version = 1.0.0；发布后不要随意改版本语义。",
        "see": ["docs/RUNTIME-MODS-GUIDE.md（依赖/版本范围）"],
    },
    {
        "id": "bad-id",
        "title": "mod id 与目录名不一致或含非法字符",
        "patterns": [r"id '.*' does not match folder name", r"id may only use \[A-Za-z0-9\._-\]"],
        "cause": "mod.ini 的 [mod] id 必须与所在文件夹名完全一致，且仅允许字母/数字/._-、最长 48 字符。",
        "fix": "把目录名和 id 改成同一个合法名字（如 my-mod / id = my-mod）；不要用空格或中文做 id。",
        "see": ["rmtool new", "docs/RUNTIME-MODS-GUIDE.md"],
    },
    {
        "id": "bad-kind",
        "title": "kind 不是 lua/native/wasm",
        "patterns": [r"unknown kind '.*' \(lua\|native\|wasm\)"],
        "cause": "kind 只支持 lua、native、wasm 三种后端；大小写/拼写错误都会失败。",
        "fix": "改用 kind = lua、kind = native 或 kind = wasm，并配套提供 lua= / native= / wasm= 字段。",
        "see": ["docs/RUNTIME-MODS-API.md（三种后端）"],
    },
    {
        "id": "bad-section",
        "title": "mod.ini 未知 section / 字段",
        "patterns": [
            r"mod\.ini: unknown section \[",
            r"unknown section \[",
            r"unknown \[load_order\] key",
            r"unexpected \[.*\] key",
            r"mod\.ini: unknown field",
        ],
        "cause": "mod.ini 只接受已知 section：mod、dependencies、optional_dependencies、conflicts、recommends、suggests、soft_conflicts、load_order；未知 section（例如 [mods]）或未知 [load_order] 键会被拒绝。",
        "fix": "检查拼写：硬依赖 [dependencies]，可选依赖 [optional_dependencies]，硬冲突 [conflicts]，建议 [recommends]/[suggests]，软冲突 [soft_conflicts]，顺序约束 [load_order]（只允许 after/before）；别名写在 [mod] provides = a, b；不要写自定义 section。",
        "see": ["docs/RUNTIME-MODS-GUIDE.md（manifest/依赖）", "MHGUXX-Relink sdk/runtime-mod/mod.ini.example"],
    },
    {
        "id": "bad-manifest",
        "title": "mod.ini 缺字段/字段值非法",
        "patterns": [
            r"mod\.ini: missing required field",
            r"must be a number",
            r"is \d+ chars \(limit",
            r"contains control characters",
            r"mod\.ini: line \d+: expected key = value",
            r"lua entry '.*' must be a plain file name",
            r"entry '.*' must be a plain file name",
            r"entry '.*' must be a plain file name of 1-127 bytes",
            r"permissions' is ignored",
        ],
        "cause": "mod.ini 缺少必填字段（id/name/version/kind/api/game 及对应入口）、数值/长度/控制字符不合法、某行不是合法的 key = value（例如缺少 = 或空 key），或入口路径不是模组根目录下的纯文件名。",
        "fix": "补齐必填字段；按行号检查 mod.ini: line N 指出的那一行是否写成 key = value（注释以 #/; 开头，不能写自由文本）；入口文件放到 mod 根目录并只写文件名（如 lua = main.lua、native = libmod.dll、wasm = mod.wasm）；长文本/控制字符按限制修正；permissions 可删除（信任模型下忽略）。",
        "see": ["rmtool new --template ...", "docs/RUNTIME-MODS-GUIDE.md（manifest 字段）"],
    },
    {
        "id": "bad-entry",
        "title": "入口文件缺失/不在模组目录",
        "patterns": [
            r"missing Lua entry",
            r"missing wasm module",
            r"missing aot module",
            r"missing native library",
            r"bad magic \(expected",
            r"cannot read",
        ],
        "cause": "manifest 声明的 lua/wasm/AOT/native 入口在模组目录中不存在、不是纯文件名、或文件内容/魔数不对。",
        "fix": "确认文件实际位于 mod 根目录、文件名大小写一致；wasm 需为 \\0asm、AOT 需为 \\0aot；native 需为对应平台/架构的有效库；改完再跑 rmtool check。",
        "see": ["docs/RUNTIME-MODS-GUIDE.md（WASM/Native 构建）", "workbench Run 页（安装+日志）"],
    },
    {
        "id": "bad-wasm",
        "title": "WASM/AOT 模组配置或魔数错误",
        "patterns": [r"kind=wasm needs wasm", r"expected '\\\\0asm for wasm'", r"aot_x86_64", r"aot_aarch64", r"WAMR"],
        "cause": "kind=wasm 需要 wasm = <module>.wasm 和/或 aot[_<arch>] = <module>.aot；AOT 与架构/ABI 不匹配时回退失败。",
        "fix": "至少提供一个 wasm 入口；AOT 按目标平台填 aot/aot_x86_64/aot_aarch64；确认 WAMR 版本/ABI 与宿主一致；不匹配时保留 .wasm 回退；用 rmtool inspect 检查 imports/exports。",
        "see": ["docs/RUNTIME-MODS-API.md（WASM）", "rmtool inspect --json MOD"],
    },
    {
        "id": "bad-native",
        "title": "Native 模组入口/命名错误",
        "patterns": [r"kind=native needs native", r"native_<os>_<arch>", r"missing native library", r"native_windows|native_linux|native_android"],
        "cause": "kind=native 需要 native = <library> 或按平台/架构的 native_<os>_<arch>（windows/linux/android，x86_64/aarch64），文件名需为 1..127 字节纯文件名。",
        "fix": "按目标平台提供 native_windows_x86_64 = lib.dll 等；命名与 ABI 必须匹配；Android 需对应 ABI；用 rmtool inspect 查看符号/格式；仅启用可信原生库。",
        "see": ["docs/RUNTIME-MODS-API.md（Native）", "docs/RUNTIME-MODS-GUIDE.md（原生模组）"],
    },
    {
        "id": "bad-lua",
        "title": "Lua 入口/API 名称/设置声明错误",
        "patterns": [
            r"unknown event '",
            r"unknown F1 page '",
            r"setting_choice without choices",
            r"choice setting must have 1\.\.8 choices",
            r"default choice '.*' is not in choices",
            r"duplicate setting id '",
            r"unknown API|not a known rm\.\* API",
            r"rm\.[A-Za-z_]\w* is not a known",
        ],
        "cause": "Lua 源码里的 rm.event 名称、F1 page、setting_choice choices/default、setting id 或 rm.* API 与宿主目录不一致（API 未知通常只是 warning，但运行时可能失败/无效）。",
        "fix": "用 rmtool catalog --json 或 rmtool api <name> 查合法事件/页面/API；setting_choice 的 default 必须在 choices 内且 1..8 项；setting id 唯一；未知 rm.* API 检查拼写或 API 版本。",
        "see": ["docs/RUNTIME-MODS-API.md（Hooks/Events/F1 设置）", "rmtool catalog --json"],
    },
    {
        "id": "lua-unknown-api",
        "title": "未知 rm.* API（warning）",
        "patterns": [r"rm\.[A-Za-z_]\w* is not a known rm\.\* API"],
        "cause": "rmod_check 的静态 API 表里没有这个 rm.* 名称（可能是拼写错误、较新宿主 API、或动态字符串调用无法静态识别）。",
        "fix": "对照 rmtool api <name> / RUNTIME-MODS-API.md 确认拼写与宿主版本；在真实游戏日志确认是否返回 nil/报错；若是新 API 而 SDK 清单未更新，可先运行验证。",
        "see": ["rmtool api <name>", "docs/RUNTIME-MODS-API.md"],
    },
    {
        "id": "locale",
        "title": "locales/*.ini 缺键/重复/未知语言/编码问题",
        "patterns": [
            r"locales/.*: unknown language",
            r"locales/.*: not valid UTF-8",
            r"locales/.*: duplicate key",
            r"locale key '.*' is not defined in any locales",
            r"locale key '.*' is missing in locales/",
            r"locales/.*: line \d+",
        ],
        "cause": "语言文件只允许 en/es/zh/ko/ja/fr/de/ru 且必须 UTF-8；同一文件键不能重复；源码 label_key/help_key/choice_keys 在任一 locale 都没有定义，或某些已存在语言缺少该键。",
        "fix": "运行 rmtool locale report MOD 查看缺失/空值/重复/未知语言；rmtool locale fill MOD --to <langs> --write [--create] 批量补缺失键（生成 TODO 英文占位）；再翻译并复查。",
        "see": ["rmtool locale report MOD", "rmtool locale fill MOD --write", "docs/RUNTIME-MODS-GUIDE.md（F1 本地化）"],
    },
    {
        "id": "bad-provides",
        "title": "mod.ini 的 provides 别名非法",
        "patterns": [
            r"\[mod\] provides is empty",
            r"too many \[mod\] provides aliases",
            r"\[mod\] provides has bad alias",
            r"\[mod\] provides has duplicate alias",
            r"\[mod\] provides alias '.*' duplicates mod id",
        ],
        "cause": "mod.ini 的 [mod] provides 别名列表不合法：别名用逗号/空格/制表符分隔，每个须为 [A-Za-z0-9._-]{1,48}，最多 16 个，不能重复，不能等于本模组自己的 id。别名供依赖/冲突/建议/load_order 解析使用（精确 id 优先）。",
        "fix": "删掉空/非法/重复别名和与 id 相同的别名；把别名控制在 16 个以内（如 provides = shared-ui, combat-core）。别把 provides 当包列表或版本声明——版本范围写在依赖方。",
        "see": ["docs/RUNTIME-MODS-GUIDE.md（依赖/加载顺序）", "MHGUXX-Relink sdk/runtime-mod/mod.ini.example", "rmtool deps MOD_DIR"],
    },
    {
        "id": "deps-alias",
        "title": "provides 别名解析/多 provider 依赖问题",
        "patterns": [
            r"dependency alias '",
            r"alias '.*' is not provided",
            r"alias '.*' needs ",
            r"alias '.*' has no loadable provider",
            r"alias '.*' target cannot load",
            r"conflicts with alias '",
            r"\[soft_conflicts\] target alias",
            r"\[load_order\].*alias",
            r"refers to this mod itself \(alias",
            r"all providers failed",
        ],
        "cause": "依赖/冲突/建议/load_order 引用了 provides 别名，但解析失败或只命中无效/未启用 provider。精确 mod id 永远优先于别名；仅当没有精确 id 时，别名才解析为所有声明该别名的同级模组：required/optional 任一匹配 provider 即可，conflicts/soft_conflicts 任一匹配即触发，after/before 等待全部目标。别名只由结构合法（可加载）的 provider 提供，且模组不能依赖自己提供的别名。",
        "fix": "确认提供别名的模组在同一 runtime_mods 根目录、manifest 合法且已启用；版本范围与 provider 版本匹配；多个 provider 时统一版本或只保留一个；自引用别名改用精确 id 或移除。用 `rmtool deps` / `rmtool load-plan` 查看 providers 列表与 `aliases`。",
        "see": ["docs/RUNTIME-MODS-GUIDE.md（依赖/加载顺序）", "docs/RUNTIME-MODS-API.md §1（manifest 依赖分级）", "rmtool deps MOD_DIR --json"],
    },
    {
        "id": "deps-advisory",
        "title": "advisory 层级（recommends/suggests/soft_conflicts）提示",
        "patterns": [
            r"\[recommends\]",
            r"\[suggests\]",
            r"\[soft_conflicts\]",
            r"\bsoft-conflict\b",
            r"recommends-(?:missing|mismatch|invalid)",
            r"suggests-(?:missing|mismatch|invalid)",
            r"advisory only",
            r"\(hint; advisory only\)",
        ],
        "cause": "这些是 advisory 层级，不会让模组加载失败，也不会使 `rmtool deps` / `load-plan` / `release` 失败：recommends 缺失/不匹配/无效 → 警告；suggests 仅提示；soft_conflicts 命中的 provider 已加载且版本匹配 → 警告（加载继续）。",
        "fix": "按需处理：recommends 可安装/启用 provider 或放宽 range；suggests 可忽略或安装；soft_conflicts 若功能重复/冲突，改成硬冲突、调整 load_order 或只保留一方。查看 `rmtool deps` 的 advisories/soft_conflicts、`rmtool load-plan` 的 advisories 及 `rmod_list.py --check` 的 warnings（均不影响退出码）。",
        "see": ["docs/RUNTIME-MODS-GUIDE.md（依赖/加载顺序）", "docs/RUNTIME-MODS-API.md §1（依赖分级）", "rmtool deps MOD_DIR --json"],
    },
    {
        "id": "deps",
        "title": "依赖/版本范围/冲突/加载顺序与环问题",
        "patterns": [
            r"bad mod id '",
            r"bad version range for",
            r"duplicate dependency entry",
            r"too many dependency entries|too many declarations",
            r"refers to this mod itself(?! \(alias)",
            r"required dependency '.*' is not in a sibling mod folder",
            r"required dependency alias '.*'",
            r"dependency '.*' needs .*, sibling is",
            r"dependency alias '.*' needs",
            r"conflicts with sibling",
            r"dependency cycle:",
            r"load-order cycle:",
            r"dependency/load-order cycle among:",
            r"\[load_order\]",
            r"\[dependencies\]|\[optional_dependencies\]|\[conflicts\] bad",
        ],
        "cause": "硬依赖/冲突声明失败：required 缺失/无效/版本不满足、optional 存在但版本不满足、conflicts 命中、模组依赖自身、同一目标跨六段重复、或依赖/加载顺序/别名环；运行时同样会拒绝加载这些模组。环报错会列出参与者与边（如 `a requires b; b requires a`）。",
        "fix": "把 provider 放到同一 runtime_mods 根目录的 sibling 文件夹（或用 [mod] provides 别名并确保 provider 可加载）；版本范围用 [1.0.0,2.0.0)、[1.2.3] 或 *；移除自依赖、重复目标和环；可选依赖放 [optional_dependencies]；建议/软冲突放 [recommends]/[suggests]/[soft_conflicts]（advisory 不会失败）；[load_order] 只允许 after/before 且引用存在的 sibling/别名。",
        "see": ["docs/RUNTIME-MODS-GUIDE.md（依赖/加载顺序）", "rmtool deps MOD_DIR", "rmtool list MODS_DIR --check"],
    },
    {
        "id": "v18-capability",
        "title": "V18 能力协商（requires_capabilities / optional_capabilities）",
        "patterns": [
            r"requires_capabilities|optional_capabilities",
            r"bad capability (?:id|token|version)",
            r"missing required capabilities:",
            r"capability 0x[0-9a-fA-F]{4}",
        ],
        "cause": "V18 清单能力键有问题：token 不是 `ID[@min_version]`（ID 为 0x.... 十六进制或十进制；版本 1..0xffffffff）、同一列表重复能力 ID、同一 ID 同时写在 requires 与 optional、或 required 能力宿主不支持/版本过低（在实例化前失败，错误列出缺项）。未知能力 ID 与保留占位（0x0003 content32、0x0004 icon16 未实现时）是 warning；已实现能力见 Relink `runtime/mod_capabilities.h`：0x0001 lifecycle、0x0002 environment、0x0005 render.effects（动态，experimental）、0x0006 content32.catalog。",
        "fix": "把 `[mod]` 的 requires_capabilities / optional_capabilities 写成逗号或空格分隔的 `ID[@N]`（每个列表最多 16 个，例如 `requires_capabilities = 0x0001, 0x0005@1`）；能缺失时用 optional（记日志并继续），必需能力才放 requires；从 optional 去掉已写在 requires 的 ID；确认 ID 与最低版本（`rm.capability(id)` / `rmtool api` 可查能力名）；旧宿主会忽略这些键。",
        "see": ["MHGUXX-Relink docs/RUNTIME-MODS-ABI-V18-RFC.md §4.2/§4.6", "MHGUXX-Relink docs/RUNTIME-MODS-API.md §11.2/§11.6", "rmtool explain v18-abi"],
    },
    {
        "id": "v18-abi",
        "title": "V18 Native ABI 选择/范围（native_abi_min/max、v13/v17/v18）",
        "patterns": [
            r"native_abi_(?:min|max)",
            r"rmod_abi_(?:min|max)",
            r"bad native ABI range",
            r"no compatible native ABI",
            r"not retrying older ABI",
            r"native ABI v\d+",
        ],
        "cause": "Native 模组的 ABI 范围无效或与宿主无交集：范围 min>max、无导出/清单声明时只走 `{17,13}`（永远拿不到 v18）、显式声明不含 18 的 `17..17` 不会自动升级、`18..18` 在旧宿主无交集；或 v18 初始化在已注册宿主状态后失败——此时不会回退重试旧 ABI（避免带副作用的半初始化）。导出 `rmod_abi_min/max` 优先于清单 `native_abi_min/max`；`RmHostApi` v18 = v17 992 B 前缀 + 3 个指针（capability_query@992、lifecycle_register@1000、environment_get@1008），共 1016 B，v17/v13 视图与旧模组不受影响。",
        "fix": "在 `[mod]` 声明 `native_abi_min = 17` / `native_abi_max = 18`（需要 v18 字段时范围要含 18，例如 17..18 或 13..18；只用 v17 前缀就写 17..17），或导出 `rmod_abi_min`/`rmod_abi_max`；确认 min<=max 且在宿主支持范围 v13/v17/v18 内；v18 模组不要整表拷贝 v18 结构到旧视图缓冲，按 `api->size` 访问；若报 `not retrying older ABI`，检查 rmod_init 失败前是否已注册宿主状态（hook/内容/生命周期）并让失败路径保持无副作用。",
        "see": ["MHGUXX-Relink docs/RUNTIME-MODS-ABI-V18-RFC.md §4.1/§4.7", "MHGUXX-Relink docs/RUNTIME-MODS-NATIVE-ABI-POLICY.md「V18 表」", "rmtool inspect MOD"],
    },
    {
        "id": "content",
        "title": "内容批次被宿主拒绝 / finalize 失败",
        "patterns": [
            r"unknown field",
            r"duplicate (?:id|ID)",
            r"unknown style",
            r"custom=true",
            r"finalize",
            r"content.*reject",
            r"content.*invalid",
        ],
        "cause": "内容批次（content JSON 或 Lua mhgu.* 声明）在 finalize/注册时 fail-fast：未知根字段、重复 ID、非法命名空间/数值、引用未知风格/控制器、custom=true 缺控制器等都会拒绝整批；原生 ID 还必须避开原版/其他 mod/已发布存档。",
        "fix": "根对象只允许 15 个字段（items/armor/weapons/amulets/effect_presets/trait_presets/quests/maps/monsters/monster_overrides/rewards/icons/resources/styles/controllers）；检查生成器（rmtool content new）与 ID 段规范；看 log.txt/F1 模组页的最后错误；先备份存档。",
        "see": ["docs/RUNTIME-MODS-API.md §5.3.8", "rmtool content new", "rmtool audit MOD"],
    },
    {
        "id": "runtime-init",
        "title": "模组初始化/加载失败（运行时）",
        "patterns": [
            r"\brmod_init\b",
            r"rmod_last_error",
            r"exit 25",
            r"load failed|failed to load|Failed:",
            r"missing export",
            r"not accessible for the namespace",
        ],
        "cause": "运行时加载阶段失败：rmod_init 返回非 0、缺少导出（rmod_init 等）、WASM/native 文件或 ABI 不匹配、Android 链接器命名空间拒绝、Lua 顶层抛错（error()）。",
        "fix": "看 log.txt 的 [rm] 行与 F1→模组→运行时模组 的最近错误；Lua 用 if not x then error(e) end 暴露错误；确认 rmod_init 导出且返回 0；检查平台/架构 ABI；Android native 不要直接从共享存储 dlopen。",
        "see": ["workbench Run 页（日志高亮）", "docs/RUNTIME-MODS-GUIDE.md（调试/日志）", "docs/RUNTIME-MODS-API.md"],
    },
    {
        "id": "pack",
        "title": "打包/验签失败（.rmod / ed25519 / HMAC）",
        "patterns": [
            r"cryptography",
            r"ed25519",
            r"signature mismatch",
            r"archive is signed with",
            r"verify with --ed25519-pub",
            r"verify with --key",
            r"bad archive|invalid archive",
        ],
        "cause": "ed25519 keygen/签名需要 Python cryptography 包；验签方式必须与签名方式匹配（ed25519 用 --ed25519-pub，HMAC 用 --key）；公钥/私钥不配套或归档被改动会 signature mismatch。",
        "fix": "缺失 cryptography 时 python -m pip install cryptography；用同一对 key/pub 验证；确认归档未被修改；Workbench Pack 页可 Keygen 并自动填入 key/pub；HMAC 与 ed25519 不能混用。",
        "see": ["workbench Pack 页", "rmtool pack keygen --out DIR", "rmtool pack verify ARCHIVE --ed25519-pub PUB"],
    },
    {
        "id": "audit-risk",
        "title": "审计风险等级（high/medium/low）怎么读",
        "patterns": [r"risk.*(high|medium|low)", r"\baudit\b", r"风险"],
        "cause": "rmod_audit 按静态命中分类：high=guest/patch/insn/native（可执行代码/原生补丁），medium=hooks/events/UI，low=settings/log/locale；只是审阅提示，不阻止加载。",
        "fix": "用 rmtool audit --json MOD（或 Workbench 审计页）看 hits 的 file:line；重点人工审阅 high/medium；发布前做 rmtool pack + verify、备份存档、游戏内冒烟并检查 F1 冲突页。",
        "see": ["rmtool audit --json MOD", "docs/RUNTIME-MODS-API.md（审计/安全）"],
    },
    {
        "id": "not-found",
        "title": "路径/目录不存在或不是 mod",
        "patterns": [
            r"not a directory|not found|no such file|没有那个文件",
            r"no mod\.ini found|未找到 mod\.ini",
        ],
        "cause": "传入的路径不是 mod 目录（没有 mod.ini），或 Relink/Monster-Ports 检出/输出目录不存在。",
        "fix": "确认 MOD_DIR 含 mod.ini；检查 --relink 指向含 sdk/runtime-mod/ 的 MHGUXX-Relink 检出；Workbench 里可用目录选择按钮重设 Relink/Workspace。",
        "see": ["rmtool doctor", "rmtool list MODS_DIR"],
    },
]

_BY_ID = {topic["id"]: topic for topic in TOPICS}


def list_topics() -> list[dict]:
    return [{"id": t["id"], "title": t["title"]} for t in TOPICS]


def _matches(topic: dict, query: str) -> int:
    q = query.strip().lower()
    if not q:
        return 0
    score = 0
    if q == topic["id"].lower():
        score += 100
    elif topic["id"].lower() in q:
        score += 40
    title = topic["title"].lower()
    if q in title:
        score += 30
    for pattern in topic["patterns"]:
        try:
            if re.search(pattern, query, re.IGNORECASE):
                score += 60
        except re.error:
            continue
    for token in re.findall(r"[a-z0-9_.*:-]{3,}", q):
        if token in title or token in topic["id"].lower():
            score += 6
        haystack = (topic["cause"] + " " + topic["fix"] + " " + " ".join(topic["see"])).lower()
        if token in haystack:
            score += 2
    return score


def explain(query: str) -> list[dict]:
    """Return topics matching a query (error text or topic id), best first."""
    scored = []
    for index, topic in enumerate(TOPICS):
        score = _matches(topic, query)
        # Pure incidental keyword hits ("unknown", "file", ...) are too noisy to count as a match;
        # require a pattern/id/title hit or several meaningful keywords.
        if score >= 8:
            scored.append((score, -index, topic))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    out = []
    for score, _neg, topic in scored:
        item = dict(topic)
        item["score"] = score
        out.append(item)
    return out


def explain_messages(messages: list[str], *, limit: int = 3) -> list[dict]:
    """Map a list of raw check messages to up to ``limit`` topics each."""
    out = []
    for message in messages:
        all_matches = explain(message)
        strong = [t for t in all_matches if t["score"] >= 30]
        matches = (strong or all_matches)[:limit]
        out.append({
            "message": message,
            "topics": [
                {"id": t["id"], "title": t["title"], "score": t["score"], "cause": t["cause"], "fix": t["fix"], "see": t["see"]}
                for t in matches
            ],
        })
    return out


# Short English copy for builds without CJK fonts. Keep the detailed Chinese
# explanation in TOPICS, which also drives the standalone explain command.
_FIX_EN = {
    "bad-game": "Set game = 1.4.0 in [mod] and use the matching game update.",
    "bad-api": "Set api = 1. The native ABI has a separate version.",
    "bad-version": "Use a three-part version such as 1.0.0, optionally with a prerelease suffix.",
    "bad-id": "Use the same valid ID for the directory name and [mod] id, e.g. my-mod.",
    "bad-kind": "Choose lua, native or wasm and supply the matching entry field.",
    "bad-section": "Use only mod/dependencies/optional_dependencies/conflicts/recommends/suggests/soft_conflicts/load_order (after|before) and [mod] provides.",
    "bad-manifest": "Check required fields, entry filenames and every key = value line against mod.ini.example.",
    "bad-entry": "Check the entry filename (including AOT modules), case and file format in the mod root.",
    "bad-wasm": "Check imports, exports and AOT compatibility with rmtool inspect. Keep a WASM fallback.",
    "bad-native": "Check native platform keys, library names, architecture and ABI with rmtool inspect.",
    "bad-lua": "Check event names, setting IDs and allowed values against the SDK catalog.",
    "lua-unknown-api": "Look up the symbol with rmtool api and check your host version.",
    "locale": "Run locale report to find missing, duplicate and empty translation keys.",
    "bad-provides": "Fix [mod] provides: valid comma/space aliases, at most 16, unique and not the mod's own id.",
    "deps-alias": "Aliases resolve to providers only when no exact mod id exists; install/enable a valid provider or depend on the exact id.",
    "deps-advisory": "recommends/suggests/soft_conflicts are advisory only; review them in rmtool deps/load-plan and rmod_list without blocking release.",
    "deps": "Check enabled siblings/providers, aliases, version ranges, tiers and cycle participants/edges in rmtool deps or load-plan.",
    "v18-capability": "Write [mod] requires_capabilities / optional_capabilities as comma/space separated ID[@min_version] (at most 16 each); keep optional for soft needs and check the capability id/version.",
    "v18-abi": "Declare native_abi_min/max (or export rmod_abi_min/max) within v13/v17/v18; include 18 only when the binary needs the v18 appended fields, and keep failed init side-effect-free.",
    "content": "Check registration keys, native IDs and field limits against the SDK.",
    "runtime-init": "Review the first [rm] error in log.txt and the F1 Runtime Mods page.",
    "pack": "Check signing dependencies and key selection in the Pack tab.",
    "audit-risk": "Review the reported files and lines in the Audit tab before trusting the mod.",
    "not-found": "Choose the directory containing mod.ini and a Relink checkout with sdk/runtime-mod.",
}


def check_hints(messages: list[str]) -> list[dict[str, str]]:
    """One strong match per diagnostic, with repeated advice collapsed per target."""
    hints: dict[str, dict[str, str]] = {}
    for message in messages:
        matches = explain(message)
        if matches and matches[0]["score"] >= 60:
            topic = matches[0]
            key = topic["id"]
            hints.setdefault(key, {"id": key, "message": message, "fix": topic["fix"], "fix_en": _FIX_EN[key]})
    return list(hints.values())
