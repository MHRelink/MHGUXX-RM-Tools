# tiers-demo · 分级依赖与 provides 别名示例

5 个可校验的 sibling 模组，演示 Relink RM 的依赖分级、`[mod] provides` 别名与 advisory：

- `lib-a`（1.0.0，`provides = shared-lib`）
- `lib-b`（1.0.0，`provides = shared-extra`）
- `nice`（1.5.0，`provides = nice-lib`）
- `rival`（2.0.0）
- `user`：硬依赖 `shared-lib`（由别名解析到 `lib-a`）、`recommends nice-lib`（满足）、`suggests hint-lib`（缺失 → advisory 警告）、`soft_conflicts rival`（命中 → advisory 警告）、`load_order after = shared-extra`（别名解析到 `lib-b`）。

```sh
RELINK=/path/to/MHGUXX-Relink
python3 -B -m rmtool check examples/tiers-demo/user --relink "$RELINK"     # 0 error, 2 warning
python3 -B -m rmtool list --check examples/tiers-demo --relink "$RELINK"   # exit 0 (advisory 不失败)
python3 -B -m rmtool deps examples/tiers-demo --json                        # ok=true; aliases/advisories
python3 -B -m rmtool load-plan examples/tiers-demo --json                   # ok=true; order=lib-a -> lib-b -> nice -> rival -> user
python3 -B -m rmtool release examples/tiers-demo/user --report-only --relink "$RELINK" --json
```

Advisory（`recommends` / `suggests` / `soft_conflicts`）只产生 warning，不会让 `check` / `list --check` / `deps` / `load-plan` / `release` 失败；硬依赖缺失/版本不匹配、硬冲突和环才会失败。真实校验记录见 [`docs/evidence/2026-12-30-rmtools-manifest-tiers.md`](../../docs/evidence/2026-12-30-rmtools-manifest-tiers.md)。
