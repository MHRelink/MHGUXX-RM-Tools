# `rmtool index-verify`：独立校验索引签名（2026-12-31）

> 背景：此前独立校验签名索引只能借 `install <index> <id> --dry-run --index-sig ... --pub ...`（必须先知道一个 mod id）；`release --verify-archive` 明确只做归档/索引签名格式检查、不认证签名。新增只读命令 `rmtool index-verify`，用于发布/安装前独立验证 `index.json.sig`。

## 1. 用法

```sh
python3 -B -m rmtool index-verify INDEX [--sig FILE] [--pub PUBLIC.pem] [--json]
```

- `INDEX`：`index.json`（`rmtool index` / `release --with-index` 产物）；读取**精确字节**验签，不重新序列化。
- `--sig FILE`：分离签名文件（`ed25519:<base64(raw 64-byte sig)>\n`）；默认 `<INDEX>.sig`（即 `index.json.sig`）。
- `--pub PUBLIC.pem`：Ed25519 公钥 PEM（**必需**；与 `rmtool pack keygen` / `ci keys` 生成格式一致）。
- `--json`：机器可读报告。
- **不需要 Relink 检出、不需要 MOD_DIR、只读不写任何文件**。

退出码：**0** 签名有效且索引结构合法；**1** 校验失败（缺签名/签名格式坏/公钥坏/不匹配/索引结构非法）；**2** 致命（缺 `INDEX`、INDEX 不是文件、缺 `--pub`、缺 `cryptography`、用法错误；仅 stderr，无 JSON）。

## 2. 校验顺序与语义

1. 解析/读取 `INDEX` → `sha256`/`size`；用 `parse_index_document` 校验结构（`format: 1`、`mods` 为对象列表）；结构非法 → exit 1（`invalid index ...`）。
2. 延迟加载 `cryptography`（缺失 → exit 2 + `python -m pip install cryptography` 提示）。
3. 读取签名文件（缺失 → exit 1 `index signature not found`；不可读 → exit 1）。
4. 用 `--pub` 验证签名（复用 `distribution._verify_index_signature_loaded` / `parse_index_signature`）：公钥文件不可读/非法、签名格式/长度/算法错误、签名不匹配 → exit 1；成功 → `verified=true`。
5. 始终带一条 warning 说明边界：**只校验索引签名与索引结构；不验证归档签名、条目的 SHA-256、归档内容或模组本身**（归档仍用 `pack verify --ed25519-pub` / `index --pub` / `install`；`--verify-archive` 只保归档内部完整性）。

**JSON schema**（键序稳定）：`tool`, `command`（`index-verify`）, `tool_version`, `ok`, `mode`（`index-verify`）, `index`（`path`,`sha256`,`size`,`count`）, `signature`（`path`,`algorithm`=`ed25519`,`verified`）, `public_key`, `errors`, `warnings`。人类输出含 `index-verify: OK (ed25519 signature verified over the exact index bytes)` / `index-verify: FAILED (N error(s))`。

## 3. 实测输出（真实 Ed25519 密钥 + 最小合法索引）

```text
$ python3 -B -m rmtool index-verify .work/tmp/iv-demo/index.json --pub .work/tmp/iv-demo/ed25519.pub
index-verify: …/iv-demo/index.json
  sha256: bccbed4e9a91676771ef8462193248c7133220844ef8a8d300ca9a31e4f3d8d0 (173 bytes, 1 mod(s))
  signature: …/iv-demo/index.json.sig (ed25519)
  public key: …/iv-demo/ed25519.pub
warnings:
  - index-verify only checks the detached Ed25519 signature over the exact index bytes and the index structure; it does not verify archive signatures, SHA-256 entries or mod contents
index-verify: OK (ed25519 signature verified over the exact index bytes)
rc=0
```

`--json`：`{"ok":true,"index":{"sha256":"bccb…","size":173,"count":1,...},"signature":{"path":"…/index.json.sig","algorithm":"ed25519","verified":true},"errors":[],"warnings":["index-verify only checks …"]}`。

## 4. 测试（`tests/test_index_verify.py`，16 tests，无需 Relink/归档/游戏数据）

- 成功：人类/JSON、默认 `INDEX.sig` 与显式 `--sig`、schema 键序/字段、只读不写文件。
- 失败：索引内容被改（追加换行）→ mismatch；签名 payload 翻转 → mismatch；错误公钥 → mismatch；签名格式（空文件、空 payload、错算法、坏 base64、多行、长度非 64）→ 各自错误；缺默认/显式签名；索引结构（坏 JSON、非对象、format 2、mods 非列表、元素非对象）；缺公钥文件/非法 PEM；`--help` 无 `--relink`。
- 致命：缺 INDEX、INDEX 是目录、缺 `--pub` → exit 2、stdout 为空、stderr 提示。
- 全量：**743 tests**（727 + 16）；默认 `Ran 743 tests ... OK (skipped=46)`；`MHGUXX_RELINK` 下 743 OK（0 skipped）。

## 5. 文档与限制

- README 命令/测试/文件树、ROADMAP（M4/仍待做）、TUTORIAL（6.3.1/6.4）、CHANGELOG 已加 `index-verify`；本证据入库。
- 限制：只验证索引签名与结构，不验证归档/内容（见 warning）；需要 `cryptography`（无则 exit 2）；不解析/不校验 index 条目字段的完整性（交给 `install`/`index`/上游）；不检查证书链/密钥信任（信任来自你 pin 的 `--pub`）；不自动读取 `--sig-out` 之外的命名约定（默认 `INDEX.sig`）；不写任何文件（无 `--force`/输出选项）。
- 后续：Workbench 发布校验面板可接入 `index-verify` 做独立签名验证（当前 `--verify-archive` 对归档/索引签名仍只做格式检查）；`--siblings`/只打包不归档、keygen UI/`Use Pack key` 仍为 Workbench 侧剩余项。

## Workbench 集成与最终验证（2026-12-31）

- Workbench 发布页新增独立 `校验索引签名` 面板（`1084e43` → merge `92c2632`；见 `docs/evidence/2026-12-31-workbench-release-complete.md`）：`index-verify` 集成在 `--self-test` 末尾追加 `index_verify=ok`；真实流程覆盖 OK/篡改（rc1）/缺签名/invalid index/缺 `--pub`（rc2）/只读不写/清状态保留选项。CLI 契约未变（743 tests：727 + `test_index_verify` 16）。
- 最终 CI：`RM tools tests` `52831991615` **6/6 success**；`RM Workbench build` `52831991652` **ubuntu+windows success**（`a9e94c5`）。
