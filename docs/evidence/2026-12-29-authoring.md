# M3 创作工作流验收 · Authoring verification

2026-12-29，初次开发基于 RM Tools `597ae88`，下表记录合并前测试。整合 `addb145` 后保留上游 `deps` 和 `preset`，工作区预检改名为 `load-plan` 并复用上游版本范围解析。重新运行 9 项加载计划测试、10 项批量构建测试、26 项上游内容扩展测试和 3 项命令行内容构建测试，均通过。Windows 工作台重新构建，19 个示例的加载计划自检通过。本地 Windows x64，Python 3.13.15，MSYS2 UCRT64 GCC 16.2，CMake 3.31.10，Ninja 和系统 SDL3。使用 [Relink 3fe0704b](https://github.com/MHRelink/MHGUXX-Relink/tree/3fe0704b5b1ef224fa3627c7443a0feaf7bbe6ca) 的 SDK、运行时源码和文档子集。源码对照覆盖 `runtime/runtime_mod.c` 的清单、发现、启停和依赖排序，以及 `sdk/runtime-mod/lib/{mhgu,registry}.lua` 的声明规则。

## 定向测试 · Focused tests

从仓库根目录运行。下列命令是可复现的测试选择，部分子集在开发过程中分开运行。

```sh
python -m unittest discover -s tests -p test_load_plan.py
python -m unittest discover -s tests -p test_batch.py
python -m unittest discover -s tests -p test_locale_fill.py
python -m unittest discover -s tests -p test_rmtool.py -k template -k content_builder -k locale -k check_hints -k check_json -k explain_check
```

| 项目 | 结果 |
| --- | --- |
| 依赖图 | 8 项通过。覆盖启停、可选依赖、冲突、传递失败、环、筛选、重复 ID、JSON 和 DOT。 |
| 内容构建 | 新增 8 项和原有 2 项通过。包括输入类型、重名、重复字段和槽位、SDK 失败、已有输出保护和武器类别。 |
| 本地化 | 新增 8 项通过，1 项文件符号链接测试因本机权限跳过。原有 2 项通过。另用真实 Windows 目录联接验证拒绝路径，返回 2。模拟中途写入失败能恢复原文，同时有其他写入时保留外部改动和恢复文件。 |
| 模板与检查 | 6 项模板和 3 项检查相关测试通过。部分 SDK 能列出缺失输入，拒绝向来源内部递归复制。模拟诊断和真实错误均保留原退出码。 |

## 联调 · Integration

- `templates` 返回 14 个可用名称，含别名。`lua-f1` 生成到带中文、空格和 `&` 的测试目录，通过 `rmod_check`。人为构造的错误模组产生 4 个错误、1 个警告，界面显示 5 条对应建议。
- 工作区预检（整合后为 `load-plan`）对 SDK 的 19 个示例返回 19 个可排序节点、2 条声明、0 个问题。单独选择 `dep-user` 时缺少 `dep-lib`，返回 1。同时选择两者时依赖库先加载。本机已有工作区只读检查得到 19 个启用、2 个停用，没有声明冲突。
- [混合示例](../../examples/workshop-kit.json) 和 14 种武器合成批次均通过上游检查，0 错误、0 警告。验证阶段单独用 Lua 5.4（Lupa，仅本地测试）执行工具生成的合成样本与 SDK helper。模拟 `rm.asset_read`、`rm.log`、`rm.hook` 和 `rm.register_content`，观察到物品、防具、武器的 JSON 注册请求，14 种武器均完成 `mhgu.finalize()`。没有调用游戏注册实现。
- CMake 以 `-DRM_USE_SYSTEM_SDL3=ON` 构建。`--self-test-authoring`、`--self-test-locale`、`--self-test-install` 分别通过。安装夹具覆盖首次安装、同路径、双向嵌套、非模组目录、拒绝未勾选的覆盖、旧版备份、切换失败回退。
- 用隔离 C++ 测试驱动调用工作台面板函数，通过真实 Python 桥接创建模板和三条内容，拒绝第二次写入相同目录。预览后调整参考文件，旧预览被拒绝，新预览写入成功。另以 SDL 实际窗口检查模板、批次预览、依赖、检查、本地化、深浅主题和无 CJK 字体回退。未逐按钮手操。

[模板页截图](2026-12-29-gallery.png) · [依赖页截图](2026-12-29-graph.png)

## 范围 · Limits

未运行完整测试、打包签名及验包。未在 Linux、Python 3.9、Android 或真实游戏里验证，未修改正式安装和存档。GitHub Actions 结果见对应提交。

Windows only. Focused tests, SDK checks, a simulated Lua host and Workbench panel integration passed. A file symlink test was skipped for permissions. A real Windows directory junction was rejected. Linux, Python 3.9, Android, in-game behavior, and archive operations were not tested locally. See the commit checks for hosted CI.
