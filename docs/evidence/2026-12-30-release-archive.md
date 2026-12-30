# 确定性发布归档与只读校验：`release --archive` / `--archive-name` / `--verify-archive`（2026-12-30）

关联：分支 `feat/release-archive`（基于 `main` = `3c521c4`，本地提交，未 push）；任务 `task-74`。交付 `rmtool/release.py`、`rmtool/cli.py`、`tests/test_release_archive.py`、`docs/AUTHORING.md`（发布与 CI/分发/验证边界）、`docs/TUTORIAL.md`（6.3 表格 + 6.3.1 + 6.6）与本文；未改 README/ROADMAP（建议文字见文末）。

## 交付

| 项 | 实现 |
|---|---|
| `rmtool/release.py` | 新增 `--archive`/`--archive-name` 打包路径与 `--verify-archive` 只读校验路径；确定性 ZIP 构建（`_build_bundle`）；`SHA256SUMS` 解析/校验（`_parse_sha256sums`）；`release.json` 交叉校验（`_verify_release_record`）；`index.json`/`index.json.sig` 与 `release.json.index` 交叉校验（`_verify_index_artifacts`，复用 `distribution.parse_index_document`/`normalize_index_entry`/`parse_index_signature`）；`format_verify_text`；`_publish` 原子发布/ZIP 构建失败清理；`_prepare` 输出冲突/组合校验 |
| `rmtool/cli.py` | `release` 子命令新增 `--archive`、`--archive-name FILE`、`--verify-archive FILE`；`MOD_DIR` 改为可选位置参数（`--verify-archive` 不需要）；`--out` 默认值改为 `None`（`_prepare` 仍默认 `dist`）；帮助/描述更新 |
| `tests/test_release_archive.py` | **23 tests**：22 便携（假 Relink）+ 1 可选真实 SDK（`RealReleaseArchiveTest`，本环境无真实检出 → skipped） |
| 文档 | `AUTHORING.md` 发布与 CI（中英）、签名/验证边界、分发；`TUTORIAL.md` 6.3 表格 + 新增 6.3.1 + 6.6 摘要；本文 |

## 行为契约

### 打包：`rmtool release MOD_DIR --archive [--archive-name FILE] [--with-index ...] [--force] [--json]`

- 在既有 pack/verify（及可选 `--with-index`）成功后，生成 `<out>/<id>-<version>-release.zip`（默认名由 `archive_name()` 派生；`--archive-name FILE` 为 `--out` 内纯文件名，需满足 `[A-Za-z0-9_+-][A-Za-z0-9._+-]*`、≤200 字符、无路径分隔符/`..`/控制字符/Windows 保留名/首尾点/`.rmod` 后缀，且不与 `release.json`/`RELEASE.md`/`index.json`/`index.json.sig`/`SHA256SUMS` 冲突）。
- 归档条目（按字典序）：本次产出的 `.rmod`、`release.json`、`RELEASE.md`、可选 `index.json`/`index.json.sig`，以及 `SHA256SUMS`（每条 `<64 位小写 hex>  <文件名>\n`，文件名排序，不含自身；`sha256sum -c --strict` 实测通过）。未知/额外条目不会被打包。
- ZIP 元数据固定：`date_time=(1980,1,1,0,0,0)`、`external_attr=0o100644<<16`、`create_system=3`（Unix，Windows 同）、`compress_type=ZIP_STORED`（无 zlib 依赖）、条目字典序。stage 内生成 → `os.replace` 原子发布。
- `release.json`（发布到 `<out>/` 与 `--json`）：在原键序末尾追加 `bundle: {path, name, format:"zip", sha256, size, entries, manifest:"SHA256SUMS", manifest_sha256}`；**不带 `--archive` 时无 `bundle` 键，既有键序/内容/报告不变**。ZIP 内嵌的 `release.json` 与 `RELEASE.md`：`release.json` 去掉 `bundle` 键（归档前清单），`RELEASE.md` 与 `<out>/RELEASE.md` 一致（不新增段）。`SHA256SUMS` 的 `release.json` 哈希针对**内嵌版**。
- 人类输出在 `archive:`/`index:` 之后追加 `bundle:` 段（`sha256`/`size`/`entries`/`manifest`）。
- 覆盖/组合：默认或自定义归档已存在时未给 `--force` → fatal 2 `output already exists: <path> ... --force`（在 pack/verify 之前拒绝）；输出路径是目录 → fatal 2；`--archive` + `--report-only` → fatal 2（`--archive requires pack mode: it cannot be combined with --report-only`）；`--archive-name` 无 `--archive` → fatal 2。
- 失败策略：校验/验签失败 → `archive:null`、`bundle:null`、不创建 `--out`；pack 失败 → fatal 2、不建 `--out`；ZIP 构建失败 → fatal 2、暂存清理、未写任何输出（`--with-index` 时保留已发布的 `.rmod`/`index.json`，不发布报告/ZIP）；`--with-index` 索引/索引签名失败 → 沿用既有策略（`ok:false`、exit 1、保留 `.rmod`/`index.json`/报告），`bundle:null` 且 `errors` 追加 `bundle: not created because the release did not succeed`，不生成 ZIP。
- 排除：只读取显式产物路径；私钥（含 `--key` 指向 `--out` 内文件）、其他密钥/秘密、临时文件、`--out` 中陈旧/无关文件（旧 `index.json`、别的 `.rmod`、旧 ZIP、`notes.txt`/`secret.env`/`.hidden` 等）与 `--out` 外路径均不进入归档。`--with-index` 仍索引整个 `--out`（既有行为）：若 `index.json` 列出其他归档，ZIP 只含本次 `.rmod`，`warnings` 追加 `bundle: index.json lists N archive(s) ... but the release bundle contains only <archive>`；`--verify-archive` 接受该情况（只要求被发布 `.rmod` 在索引中且 sha256/size 匹配）。

### 校验：`rmtool release [MOD_DIR] --verify-archive FILE [--json]`

- **只读**：不 `mkdir`、不写临时文件、不调上游、不需要 Relink 检出（`resolver` 不被调用；CLI 测试把 `MHGUXX_RELINK` 指向不存在路径仍 exit 0）。`MOD_DIR` 可选；给出时用 `mod.ini` 的 id/version 交叉校验 `release.json.mod`（mismatch → exit 1；`mod.ini` 不可读 → warning 并跳过）。
- 校验项：ZIP 可读/逐条 CRC/头尺寸；安全扁平条目名（拒绝 `/`、`\`、绝对路径、`..`、控制字符、Windows 保留名、首尾点）；拒绝重复条目、目录条目、符号链接/设备、加密条目、未知条目；必需 `release.json`/`RELEASE.md`/`SHA256SUMS` 与恰好一个 `*.rmod`；`SHA256SUMS` 严格解析（LF、无 CR、排序、无重复、不自列、覆盖每个其他条目、哈希匹配；接受 ` *` 二进制标记）；`release.json`（`command=release`、`mode=pack`、`ok=true`、`errors=[]`、**不得**含内嵌 `bundle`、`mod.id/version`、`archive.path` 文件名匹配且 `.rmod` 后缀、`archive.sha256/size/signed/verified` 类型与字节一致、`verified⇒signed`）；`index.json`（`format=1`/`mods`，与 `release.json.index.count/entries/returncode=0/path` 一致，被发布 `.rmod` 条目在索引中且 sha256/size 匹配）；`index.json.sig`（`ed25519:<base64 64 字节>\n` 格式、与 `index.signature` 记录一致）。
- 输出：`mode:"verify-archive"`；`bundle`（与打包记录同形，`path` 为被校验文件）、`mod:{id,version}`、`archive:{file,sha256,size,signed,verified}`、`index:null|{file,count,signed,signature}`、`errors`/`warnings`。签名存在时给出警告：`--verify-archive` 只校验格式，不验证 Ed25519 签名；`index.json.sig` 同理。
- 退出码：0 有效；1 校验失败（坏 ZIP/CRC/篡改/结构/交叉不一致，JSON 或人类报告打印到 stdout）；2 致命（文件缺失/非常规文件/不可读/参数冲突；仅 stderr，`--json` 也不输出 JSON，与既有 `release` fatal 约定一致）。`--verify-archive` 与 `--archive`/`--archive-name`/`--with-index`/`--report-only`/`--force`/`--key`/`--pub`/`--out`/`--siblings` 组合 → fatal 2。

### 确定性范围

- **逐字节可复现**：相同 mod 输入 + 相同 `--out` 路径 + 相同 Python/zipfile 版本 +（可选）相同密钥；`--force` 重跑 ZIP/`release.json`/`RELEASE.md`/`.rmod` 哈希不变（实测见下）。ZIP 的固定元数据消除了 umask/平台 `create_system` 差异；Python 3.10 与 3.12+ 的 zipfile 对 ASCII 名 `flag_bits` 处理可能不同（0x00 vs 0x800），跨 Python 版本不保证逐字节一致。
- 报告/清单含绝对 `--out` 路径（`archive.path`、`bundle.path`、`index.path`、`mod.dir`），换 `--out` 会改变 `release.json`/`RELEASE.md`/`SHA256SUMS`/ZIP；这是既有 release 报告契约，未为归档改写。
- `--with-index` 的 `index.json` 来自上游，本工具不改写；上游若含不稳定字节/时间戳，或 `--out` 中还有其他归档，ZIP 内容随之变化。`release.json` 的 `bundle` 自身不能进入 ZIP（自引用）；归档哈希记录在外部 `release.json`/`--json`/输出。

## 验证

### 测试

- `python3 -m unittest tests.test_release_archive -v` → **23 tests**，`OK (skipped=1)`（真实 SDK 用例跳过）；覆盖：确定性重建（含 signed 重建、`--out` 变化范围）、`SHA256SUMS` 格式/独立 `sha256sum -c`、`--force`/仅归档存在/自定义目标覆盖拒绝、`--report-only`/`--archive-name`/`--verify-archive` 组合拒绝、自定义名错误矩阵、15 类篡改/结构/索引/损坏 ZIP 检测、`--with-index`（无签名/`--key`/`--key --pub` + 独立 Ed25519 验签）、索引失败/签名失败不留 ZIP、校验/验签/pack/ZIP 构建失败不留产物、密钥/秘密/陈旧/外部文件排除、多归档 `--with-index` 警告、MOD_DIR 交叉校验、CLI 端到端（默认 `dist`、无 Relink 校验、`--json`/人类输出、退出码 0/1/2）。
- 全量：`python3 -m unittest discover -s tests` → **671 tests OK (skipped=41)**（基线 648 tests / 40 skipped；新增 23，其中 1 个真实 SDK 用例跳过）。`test_release.py` 36 tests 保持全绿；`test_rmtool.py` 的 release 帮助/CLI 断言保持通过（`MOD_DIR` 仍在 help 中）。
- 未运行 `MHGUXX_RELINK=...` 变体：本机未找到真实 `MHGUXX-Relink` 检出（`find /home/elite -maxdepth 6 -name rmod_pack.py` 无结果；`MHGUXX_RELINK`/`RMTOOL_TEST_REAL_RELINK` 未设置；`~/MHGUXX-Relink` 不存在）。`RealReleaseArchiveTest` 已按仓库惯例写好在有真实检出时运行：真实 `hello-f1` → `release --archive` → ZIP/清单校验 → 解压后用真实 `rmod_pack.py verify` 复核 → 重新构建（上游确定时要求 ZIP 逐字节一致，否则要求仍可校验）→ 真实 `--archive --with-index` 并校验含 `index.json` 的归档。**本环境未实跑真实 SDK**。

### 便携 E2E 实测（假 Relink 夹具，确定性输出；非真实 SDK）

环境：`.work/tmp/evidence-ra`（假 `rmod_check.py`/`rmod_audit.py`/`rmod_pack.py` 来自 `tests/test_release.py`），`hello-f1` 1.0.0，`--out .work/tmp/evidence-ra/dist`，`cryptography 51.0.1`（用于 `--with-index --key` 的真实 Ed25519 索引签名；假 pack 的归档签名是测试 token，不是真实 Ed25519 归档签名）。输出中的仓库绝对路径前缀略去，仅保留相对 `.work/tmp/evidence-ra/...`。

`release ... --archive`（人类输出，节选）：

```text
release: hello-f1 1.0.0 (lua, api 1, game 1.4.0)
  mode: pack
  [OK]   check:   0 error(s), 0 warning(s)
  [OK]   audit:   risk=low (0 error(s), 0 warning(s), 1 hit category(s))
  [OK]   inspect: 0 error(s), 0 warning(s)
  [OK]   locale:  languages=en, zh
  [OK]   deps:    order=hello-f1; 0 issue(s)
archive: …/dist/hello-f1-1.0.0.rmod
  sha256: 43442030d8fe7e19949b20f2ccecaa558521a16b6fc2e7ac0d84def373966bec
  size: 435 bytes
  signature: unsigned
  reports: …/dist/release.json, …/dist/RELEASE.md
bundle: …/dist/hello-f1-1.0.0-release.zip
  sha256: e80eda51fa0199c74112bcbfde567844355ea62b268a45d6ea273ac912bb93ad
  size: 5648 bytes
  entries: 4 (RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, release.json)
  manifest: SHA256SUMS (sha256 62444241466dc85eeadc87f9f83c84b043b45bc82430f898440d34d8dbc5d39c)
release: OK (packed)
```

`--out` 内容：`RELEASE.md`、`hello-f1-1.0.0-release.zip`、`hello-f1-1.0.0.rmod`、`release.json`。ZIP 条目（`zipfile` 读取）：

```text
RELEASE.md:           date_time=(1980, 1, 1, 0, 0, 0) create_system=3 mode=0o100644 compress=0 size=2356
SHA256SUMS:           date_time=(1980, 1, 1, 0, 0, 0) create_system=3 mode=0o100644 compress=0 size=242
hello-f1-1.0.0.rmod:  date_time=(1980, 1, 1, 0, 0, 0) create_system=3 mode=0o100644 compress=0 size=435
release.json:         date_time=(1980, 1, 1, 0, 0, 0) create_system=3 mode=0o100644 compress=0 size=2187
--- SHA256SUMS ---
a9be30e582b3be0a23238cf7a3e06ba6a8ae02e830332e453a789ba919eb5d19  RELEASE.md
43442030d8fe7e19949b20f2ccecaa558521a16b6fc2e7ac0d84def373966bec  hello-f1-1.0.0.rmod
f4eececa11d2c536dbc7cb31f38933396d975eaf62e5c1948dbbc8de5c4db7f6  release.json
```

（`compress=0` 即 `ZIP_STORED`；解压后 `sha256sum -c --strict SHA256SUMS` → `RELEASE.md: 成功 / hello-f1-1.0.0.rmod: 成功 / release.json: 成功`，rc 0。）

`release.json`（`--json` 同）键序与 `bundle`：`['tool','command','tool_version','ok','mode','mod','checks','archive','errors','warnings','manual_checklist','bundle']`；`bundle` = `{path, name:"hello-f1-1.0.0-release.zip", format:"zip", sha256:"e80e…93ad", size:5648, entries:[...], manifest:"SHA256SUMS", manifest_sha256:"6244…d39c"}`。ZIP 内嵌 `release.json` 键：同上去掉 `bundle`，且等于 `out/release.json` 去掉 `bundle`（实测 `True`）；`out/release.json` 字节 == `--json` stdout。

确定性（同输入/同 `--out`/`--force` 重跑，`sha256sum` 前后对比）：

```text
before: e80eda51…93ad release.zip | 100d8d2b…221c release.json | a9be30e5…5d19 RELEASE.md | 43442030…6bec hello-f1-1.0.0.rmod
after:  e80eda51…93ad release.zip | 100d8d2b…221c release.json | a9be30e5…5d19 RELEASE.md | 43442030…6bec hello-f1-1.0.0.rmod
```

覆盖/组合（fatal 2，stdout 为空，仅 stderr）：

```text
# 无 --force
rc=2 stdout_bytes=0
rmtool: error: output already exists: …/dist/hello-f1-1.0.0.rmod (pass --force to overwrite)
# --report-only --archive
rc=2 stdout_bytes=0
rmtool: error: --archive requires pack mode: it cannot be combined with --report-only
```

`--archive --with-index --key --pub`（假 pack 签名 token + 真实 Ed25519 索引签名）：rc 0；`dist-idx/` 含 `RELEASE.md`、`hello-f1-1.0.0-release.zip`（8279 B，`a4c0b517…5bfcb9`）、`hello-f1-1.0.0.rmod`（458 B, signed+verified）、`index.json`、`index.json.sig`、`release.json`；`bundle.entries = ['RELEASE.md','SHA256SUMS','hello-f1-1.0.0.rmod','index.json','index.json.sig','release.json']`；`index={count:1, returncode:0, signature:{path:…/index.json.sig, alg:"ed25519", signed:true}}`；`warnings: []`。`--verify-archive` 人类输出：

```text
verify-archive: …/dist-idx/hello-f1-1.0.0-release.zip
  sha256: a4c0b517921809ded92a7794ca7fbabacc89a0e8e87d814789814b107a5bfcb9
  size: 8279 bytes
  entries: 6 (RELEASE.md, SHA256SUMS, hello-f1-1.0.0.rmod, index.json, index.json.sig, release.json)
  mod: hello-f1 1.0.0
  archive: hello-f1-1.0.0.rmod (sha256 ec57a989…80bb, 458 bytes, signed (ed25519))
  index: index.json (1 mod(s), signed)
warnings:
  - archive is signed (ed25519); --verify-archive checks the manifest only, not the signature (extract the .rmod and run `rmtool pack verify <rmod> --ed25519-pub <PUBLIC.pem>`)
  - index signature (index.json.sig) is checked for format only; verify it with `rmtool install <index.json> <id> --index-sig index.json.sig --pub <PUBLIC.pem>`
verify-archive: OK
```

（测试 `test_archive_with_index_and_signed_index` 另用 `cryptography` 直接对 `index.json`/`index.json.sig` 独立验签。）

`--verify-archive` 只读/无 Relink（`env -u MHGUXX_RELINK`，`--json` 节选）：`ok:true, mode:"verify-archive", bundle.sha256:"e80e…93ad", entries:[4], mod:{id:"hello-f1", version:"1.0.0"}, archive:{file:"hello-f1-1.0.0.rmod", sha256:"4344…6bec", size:435, signed:false, verified:false}, index:null, errors:[], warnings:[]`；`--out` 未创建、目录前后文件快照一致（单测断言）。

篡改检测（改写 ZIP 后跑 `--verify-archive`）：

```text
# 12. 翻转 .rmod 内 1 字节（SHA256SUMS 不变）：rc=1, stderr 为空
verify-archive: FAILED (2 error(s))
errors:
  - SHA256SUMS: sha256 mismatch for 'hello-f1-1.0.0.rmod' (manifest 43442030…6bec, actual f96f5eea…315f)
  - archive: release.json sha256 43442030…6bec does not match 'hello-f1-1.0.0.rmod' (f96f5eea…315f)
# 13. 同时改 release.json 的 archive.sha256 并重算 SHA256SUMS（清单自洽）：rc=1
ok: False errors: ["archive: release.json sha256 0000…0000 does not match 'hello-f1-1.0.0.rmod' (43442030…6bec)"]
# 14. 文件缺失 / 参数冲突：rc=2，stdout 为空
rmtool: error: archive not found: .work/tmp/evidence-ra/no-such.zip
rmtool: error: --verify-archive cannot be combined with --archive
```

单测还覆盖：`../evil.txt`、`/etc/passwd`、`sub/evil.txt`、`sub\evil.txt`、`..`、`.`、目录条目、符号链接条目、重复条目、未排序/自列/缺行/多行/格式错/CRLF/无换行 `SHA256SUMS`、坏 JSON/非对象 `release.json`、`ok=false`、`mode=report`、内嵌 `bundle`、`verified=true & signed=false`、`archive.path` 指向非 `.rmod`/错误文件名、`index.json` 条目 sha 篡改、`index` 记录/文件缺失、`index.json.sig` 坏格式/缺失/无 `index.json`、坏 CRC、截断 ZIP、非 ZIP 输入。

`--with-index` 失败（`--out` 中预置坏 `bad-old.rmod`）：rc 1，`ok:false`、`bundle:null`、`archive` 保留、`index.returncode:1`；`errors` 含 `index: upstream skipped 1 invalid archive(s) ...` 与 `bundle: not created because the release did not succeed`；`out` 文件 `['RELEASE.md','bad-old.rmod','hello-f1-1.0.0.rmod','index.json','release.json']`（无 ZIP）；`release.json` 与 `--json` 一致、`RELEASE.md` 的 `## Errors` 含该说明；`release: FAILED (4 error(s))`。移除坏归档后 `--force --archive --with-index` → rc 0、ZIP 生成并可校验。

### 限制/未验证

- **真实 SDK/真实 `hello-f1` 未运行**：本环境无 `MHGUXX-Relink` 检出（`rmod_pack.py` 不存在）。`RealReleaseArchiveTest` 仅在存在真实检出时执行；真实上游 `rmod_pack.py` 的 `pack`/`index` 输出是否逐字节确定、真实 `index.json` 条目字段与假包是否完全一致，待有检出时用 `MHGUXX_RELINK=... python3 -m unittest tests.test_release_archive -v` 复核（测试对真实包只在“产物字节相同”时要求 ZIP 逐字节一致，否则要求重建后仍通过 `verify_bundle`）。
- **`--verify-archive` 不做密码学验证**：不验证 `.rmod` 的 Ed25519/HMAC 签名，也不验证 `index.json.sig` 的 Ed25519 签名（只校验格式并警告）；不运行 `rmod_check`/`rmod_pack verify`，因此不检查 `.rmod` 内部文件内容/签名是否有效（只校验其字节哈希与 `release.json`/`index.json` 记录一致）。`SHA256SUMS` 是完整性清单而非签名：能整体重写 ZIP + `SHA256SUMS` + 内部记录的攻击者仍会通过；发布者身份必须用 pin 的公钥外部验签（`pack verify --ed25519-pub` / `install --index-sig --pub`）。`release --archive` 也不改变 `.rmod`/索引签名格式。
- **确定性范围**：同输入 + 同 `--out` + 同 Python/zipfile 版本；换 `--out` 或跨 Python 版本（zipfile `flag_bits` 细节）不保证逐字节一致；`--with-index` 依赖上游 `index.json` 稳定性与 `--out` 内容（`--with-index` 索引整个 `--out`）；真实密钥签名：Ed25519 签名本身确定性，但上游 pack 若嵌入时间戳等则 `.rmod` 字节变化。
- **`--with-index` 混合目录**：`index.json` 可能列出未打包的其他归档（既有“索引整个 `--out`”行为）；归档只含本次 `.rmod`，`warnings` 提示；自包含归档请用干净 `--out` 或仅 `--archive`。
- **`--archive-name` 改名**：改成新名字不会清理旧名字的 ZIP（与 `--out` 中其他陈旧文件一致）；`--force` 只覆盖当前目标文件。
- **平台**：本机 Linux 实测；ZIP 元数据显式固定 `create_system=3`/`0644`/`1980`，Windows 由 CI 测试矩阵覆盖（`sha256sum` 断言在无 GNU coreutils 时跳过；`MOD_DIR`/路径断言用 `resolve()`/`_basename_any` 兼容反斜杠）。`--verify-archive` fatal（exit 2）仅 stderr、不输出 JSON（沿用既有 `release` fatal 约定）；Workbench 发布页仍只调用 `--report-only`，未接入 `--archive`/`--verify-archive`（未改 Workbench）。
- 未改 README/ROADMAP；建议文字见下。

## 建议的 README/ROADMAP 文字（未改，供集成时采用）

**README（release 段，可加在现有 `release` 说明之后）：**

> `release --archive [--archive-name FILE]` 在打包/验签（及可选 `--with-index`）成功后额外生成确定性发布归档 `<out>/<id>-<version>-release.zip`：只含本次产物（`.rmod`、`release.json`、`RELEASE.md`、可选 `index.json`/`index.json.sig`）与排序的 `SHA256SUMS`；固定 1980 时间戳/`0644`/字典序/`ZIP_STORED`，相同输入与 `--out` 重跑逐字节一致；已存在需 `--force`；`--report-only` 不能与 `--archive` 组合；归档 `sha256`/`size`/`entries` 记入 `release.json.bundle`、`--json` 与人类输出（`archive` 仍为 `.rmod`，默认流程不变）。`rmtool release [MOD_DIR] --verify-archive FILE [--json]` 只读校验该归档（`SHA256SUMS`、条目安全/完整性、`release.json`/`index.json` 交叉一致；不需要 Relink 检出、不写文件；exit 0/1/2）；它不验证 Ed25519 签名，身份保证仍用 pin 公钥的 `pack verify --ed25519-pub` / `install --index-sig --pub`。详见 `docs/TUTORIAL.md` 6.3.1 与 `docs/evidence/2026-12-30-release-archive.md`。

**ROADMAP（发布/审核策略条目）：**

> 发布归档/审核策略（2026-12-30，`task-74`）：`rmtool release --archive [--archive-name FILE]` 生成确定性 `<out>/<id>-<version>-release.zip`（本次产物 + 排序 `SHA256SUMS`；固定时间戳/权限/条目顺序/`ZIP_STORED`；stage 原子 rename；`--force` 才覆盖；`--report-only` 拒绝；失败/索引失败不留 ZIP；只打包显式产物，排除私钥/密钥/临时/陈旧/外部文件；归档 `sha256`/`size`/`entries`/`manifest_sha256` 记入 `release.json.bundle` + `--json` + 人类输出，默认 `release` 行为/键序不变；ZIP 内嵌 `release.json` 为无 `bundle` 的归档前清单）；`rmtool release [MOD_DIR] --verify-archive FILE [--json]` 只读校验（无 Relink/不写文件；ZIP/CRC/安全扁平条目/恰好一个 `.rmod` + 必需文件 + 可选 index 文件/`SHA256SUMS`/`release.json` 与 `.rmod`、`index.json`/`index.json.sig` 交叉一致；exit 0/1/2；`MOD_DIR` 可选核对 id/version）；明确边界：`--verify-archive` 与 `SHA256SUMS` 只证明内部完整性，不验证 Ed25519 签名/发布者身份（仍需 pin 公钥 `pack verify`/`install --index-sig --pub`），真实 SDK `hello-f1` 实跑待有检出时补（本环境无 Relink 检出）。测试 `tests/test_release_archive.py` 22 便携 + 1 可选真实；默认 **671 tests OK（41 skipped）**；`git diff --check` 干净；证据 `docs/evidence/2026-12-30-release-archive.md`。

## 合并后真实 SDK 复验（2026-12-30 21:35，Lead）

- 合并到 `main` 后设 `MHGUXX_RELINK=<Relink 检出>` 跑 `tests.test_release_archive`：**23 tests OK（0 skipped）**，`RealReleaseArchiveTest`（真实 `hello-f1` → `release --archive` → verify-archive → 真实 `rmod_pack.py verify` → 重建/SDK 变体）通过；全量 **703 tests OK（0 skipped）**。
- 真实 SDK 结论已覆盖此前 agent 环境“无 Relink 检出/未实测”的限制；其余限制（`--verify-archive` 不验证签名、确定性范围、Workbench 未接 `--archive`）不变。

## 合并后最终 CI（提交 `dd76f8e`，临时镜像已删）

- `RM tools tests` run **`52764366761`** **6/6 success**（ubuntu/windows × Python 3.10/3.12/3.13；**703 tests**）；`RM Workbench build` run **`52764366804`** **ubuntu+windows success**。
