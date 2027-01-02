# 动作轨迹复核 / Motion review

从本地 Relink 轨迹 CSV 量出指定动作内的水平位移。用相同任务和操作分别采集两版数据，保持时钟、坐标单位和采样频率一致。工具仅读取文件，不启动游戏。

Measure horizontal displacement within one motion slot from local Relink traces. Record the same route with comparable clocks, units and sampling intervals. The tool only reads files.

```sh
python -m rmtool motion-review current.csv --slot 0x5a3 --window-ms 400 --baseline previous.csv --json
python -m rmtool agent call motion_review --root . --args '{"trace":"current.csv","slot":1443,"window_ms":400,"baseline":"previous.csv"}' --json
```

## 输入 / Input

```csv
trial,time,slot,x,z
1,[10:00:00.000],0x5a3,100,50
1,[10:00:00.100],0x5a3,103,54
1,[10:00:00.200],0x5a3,100,50
1,[10:00:00.400],0x5a3,100,50
```

UTF-8 CSV，列名唯一，可保留其他列。每次尝试的行须相邻，按时间排序。时间方括号可选。slot 接受十进制和 0x 十六进制。每个文件最多 32 MiB 和 1000 个匹配片段。缺行不能证明动作一直持续，应记录所有动作切换。

Use unique column names, contiguous trials, chronological HH:MM:SS.mmm with optional brackets, decimal or hex slots and finite XZ coordinates. Extra columns are ignored. The per-file limits are 32 MiB and 1000 matching segments. Capture all transitions so the analysis can distinguish re-entry from continuous motion.

## 判读 / Interpretation

- 每次进入指定动作都重新取起点。peak 是窗口内相对起点的最大水平直线距离，end 是窗口内最后一次采样的距离。示例中分别为 5 和 0。
- covered 表示同一动作有采样延续到窗口末端或以后，early_exits 表示窗口内观察到动作切换。提前切出不代表一定受击，需结合游戏日志确认。
- median_peak 纳入有两个不同时刻的片段，包括提前结束的片段。没有有效片段时返回 null。差值按当前版减基线计算。比较前先核对有效数与提前切出数。

Each new entry starts a fresh segment. Peak and end measure straight-line XZ displacement from its first sample. The example has peak 5 and end 0. Coverage requires a sample in the same slot at or beyond the window end. Early exits are observed transitions within the window. Use logs to identify their cause. Segments with at least two distinct in-window timestamps contribute to the median, including early exits. No measurable segment yields null. The delta is current minus baseline.
