## 变更内容 / Summary

- 做了什么、为什么（关联 issue/ROADMAP 条目）：

## 验证 / Verification

- [ ] `make test`（或 `python -m unittest discover -s tests`；当前应为 727 tests）通过
- [ ] 涉及 Workbench C++：构建 + `--self-test`（无/有 `--ports`）/ `--self-test-authoring`/`--self-test-locale`/`--self-test-install`
- [ ] 涉及文档：`python3 tools/check_docs_links.py`（或 `make test-docs-links`）通过
- [ ] 涉及真实 Relink/Monster-Ports 行为：注明所测上游 commit 与命令/输出（可放 `docs/evidence/`）
- [ ] 无密钥/`ed25519.key`/`*.b64`/存档/游戏数据/个人绝对路径进入新文件

## 说明 / Notes

- 兼容性/限制/未验证项：
- 是否更新 README/ROADMAP/AUTHORING/CHANGELOG：
