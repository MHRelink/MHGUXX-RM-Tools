# Relink `090755ba` 后 RM-Tools catalog 计数与自检同步（2026-12-30 21:15）

> 背景：Relink `origin/master` 由并行会话推进到 `090755ba`（PR #79 自定义村庄/`examples/town`、PR #80 兼容性报告、内容注册扩容 `2a16e4c8`、联邦 v3.5），导出/导入/Lua API 计数与 examples 数量变化。本批只读核对并更新 RM-Tools 文档中的当前计数；不改 Python/C++ 行为。

## 1. 当前真实计数（`rmtool catalog --json` / Workbench 自检，`--relink` = Relink `090755ba`）

| 项 | 旧文档值 | 当前值 |
| --- | ---: | ---: |
| hooks | 21 | **21** |
| events | 23 | **23** |
| exports | 60 / 65 | **67**（#79 增 `rm_native_town_query_v1`/`rm_native_town_request_v1`） |
| WASM imports | 184 | **195** |
| `rm.*` Lua API | 183 | **193** |
| manifest keys | 21 | **21** |
| content fields | 15 | **15** |
| Relink examples（`mod.ini`） | 19 | **20**（新增 `examples/town`） |

`rmtool catalog --json`：`{'sections': 7, 'hooks': 21, 'events': 23, 'exports': 67, 'wasm_imports': 195, 'lua_api': 193, 'manifest': 21, 'content_fields': 15}`。

## 2. Workbench 自检（Linux，`main=3c521c4`，`.work/build-sync` Release/系统 SDL3；构建/运行无 warning）

- `--self-test --relink <Relink> --workspace <Relink>/sdk/runtime-mod/examples` → rc0：
  `workbench self-test OK: mods=20 selected=hello-f1 hooks=21 events=23 exports=67 wasm_imports=195 lua_api=193 manifest=21 content_fields=15 audit=medium pack=signed install=ok launch=ok builder=ok api_matches=12 explain=ok locale=ok deps=ok release=ok ci=ok sign=ok builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok`
- `--self-test-authoring` → rc0：`authoring self-test OK: mods=20 ready=19 templates=14 available=14 edges=2 problems=1`。`problems=1` 来自 Relink 新增 `examples/town`（目录名 `town` 与 `mod.ini` `id=relink-town-demo` 不一致，且 native `terrace.dll`/`libterrace.so` 未构建；`rmod_check` 报 4 error）；这是作者示例按需构建资源的预期只读报告，`--self-test-authoring` 仍 rc0（CI workflow 亦不因 problems 失败）；其余 19 示例/模板正常。
- `--self-test-locale --select hello-f1` → rc0（languages=2 preview=6）；`--self-test-install` → OK。
- `python3 -m unittest discover -s tests` 仍 **648 tests OK**（Python 未改）；本轮只改文档。

## 3. 同步的文档

- `README.md`：`catalog` 当前计数 67/195/193；`inspect` 已知导入 195；文本/自检示例说明。
- `docs/ROADMAP.md`：catalog/inspect 计数；Workbench `--self-test-authoring` 示例更新为 `mods=20 ready=19 problems=1`（Relink #79 后）。
- `workbench/README.md`：`--self-test-authoring` 示例说明（20 mods；`examples/town` 需构建资源，problems=1 为只读报告）。
- 未改历史批次计数（第八批等保留当时数值）；未改 Relink 仓库（其独立复核见 Relink `docs/evidence/2026-12-30-post-merge-verify.md`）。

## 4. 限制

- 计数随 Relink 演进会继续变化；`catalog`/Workbench 自检为动态读取，文档中的“当前计数”为 2026-12-30 21:15 快照；CI 的 Workbench 自检以公开 Relink `master` 为准（当前同一提交 `090755ba`）。
- 未修改 `examples/town` 或 Relink 示例目录；RM-Tools 不对其做改名/补资源。
