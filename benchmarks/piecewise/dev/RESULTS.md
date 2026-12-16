# 分段仿射不变量 · 开发集

[逐例结果与证据](results.csv) · [配置和输入摘要](config.json) · [核验统计](audit.json)

共 165 个输入，单例 10 秒，证明最多 2 秒、128 轮。两组均采用固定预算交替调度。每次独立运行，轮换派发顺序，最多 8 个并发进程。所有肯定判定均已独立检查。累计时间包括失败、超时清理和在线核验。异常计入分母和累计时间，异常进程缺失的查询数不计入合计。

| 方法 | 安全证明 | 错误检出 | 判定率 | 未定 | 异常 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| schedule-fixed | 41/67 | 98/98 | 84.24% | 26 | 0 | 188264 | 311.94 | 195.38 | 10125.87 |
| piecewise | 48/67 | 98/98 | 88.48% | 19 | 0 | 143515 | 235.64 | 157.99 | 10116.37 |

## 分组结果

判定列依次为安全证明数和错误检出数。耗时按所有输入累计。

| 数据集 | 原调度 | 加入分段候选 | 原调度秒 | 加入分段候选秒 |
|---|---:|---:|---:|---:|
| Synthetic-Falsification | 7 / 38 | 7 / 38 | 8.14 | 8.15 |
| Synthetic-Deep-Reachability | 24 / 24 | 24 / 24 | 7.95 | 6.14 |
| AE-VAL Multi-Phase / AE-VAL Unsafe | 10 / 36 | 17 / 36 | 295.86 | 221.35 |

## 候选生成和配对差异

36 个输入生成了分段候选，24 个实际提交验证，0 个经过反馈后再次尝试，17 个由分段候选直接证明。生成阶段共 366 次 SMT 查询，生成及筛选累计 0.420 秒。

- PROVED 新增 7 个，aeval/split_43_a、aeval/split_44_a、aeval/split_45_a、aeval/split_47_a、aeval/split_48_a、aeval/split_49_a、aeval/split_51_a。
- PROVED 丢失 0 个。
- VIOLATED 新增 0 个。
- VIOLATED 丢失 0 个。

## AE-VAL 的窗口与嵌套阈值程序

| 安全输入 | 程序族 | 原调度 | 加入分段候选 | 分段直接证明 | 轮数 | 查询数 | 毫秒 |
|---|---|---|---|---|---:|---:|---:|
| split_01_a | threshold | PROVED | PROVED | 是 | 5 | 17 | 49.345 |
| split_02_a | threshold | PROVED | PROVED | 是 | 5 | 18 | 76.423 |
| split_42_a | threshold | PROVED | PROVED | 否 | 19 | 64 | 561.08 |
| split_43_a | window | UNKNOWN | PROVED | 是 | 5 | 21 | 77.553 |
| split_44_a | threshold | UNKNOWN | PROVED | 是 | 5 | 37 | 88.215 |
| split_45_a | window | UNKNOWN | PROVED | 是 | 5 | 37 | 126.101 |
| split_47_a | window | UNKNOWN | PROVED | 是 | 5 | 27 | 119.581 |
| split_48_a | window | UNKNOWN | PROVED | 是 | 5 | 30 | 76.498 |
| split_49_a | window | UNKNOWN | PROVED | 是 | 5 | 30 | 84.759 |
| split_51_a | threshold | UNKNOWN | PROVED | 是 | 5 | 37 | 103.315 |
| split_52_a | threshold | PROVED | PROVED | 是 | 5 | 21 | 87.258 |
| split_54_a | threshold | PROVED | PROVED | 是 | 5 | 19 | 95.882 |
