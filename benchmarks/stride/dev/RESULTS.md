# 步长与跨界分析 · 开发集

[逐例结果与证据](results.csv) · [配置与输入摘要](config.json) · [复核统计](audit.json)

共 165 个输入，两组都使用固定预算交替调度。每例 10 秒，证明最多 2 秒、128 轮。每次独立求解，轮换派发顺序，并发上限为 4。累计时间包含失败、在线核验和超时清理。所有证明和错误路径均已独立复核。

| 方法 | 安全证明 | 错误检出 | 判定率 | 未定 | 异常 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| periodic | 55/67 | 98/98 | 92.73% | 12 | 0 | 264784 | 141.59 | 60.70 | 10144.07 |
| stride | 61/67 | 98/98 | 96.36% | 6 | 0 | 157303 | 79.62 | 57.84 | 1485.45 |

## 分组结果

判定列依次为安全证明数和错误检出数。

| 数据集 | periodic | stride | periodic 秒 | stride 秒 |
|---|---:|---:|---:|---:|
| Synthetic-Falsification | 7 / 38 | 7 / 38 | 3.25 | 3.24 |
| Synthetic-Deep-Reachability | 24 / 24 | 24 / 24 | 2.54 | 2.49 |
| AE-VAL Multi-Phase / AE-VAL Unsafe | 24 / 36 | 30 / 36 | 135.80 | 73.88 |

## 候选与配对差异

17 个输入生成了步长候选，12 个提交验证，7 个直接证明成功，其中 6 个是新增证明。候选生成共 258 次 SMT 查询，生成与筛选累计 0.301 秒。

- PROVED 新增 6 个，aeval/split_03_a、aeval/split_07_a、aeval/split_09_a、aeval/split_10_a、aeval/split_35_a、aeval/split_46_a。
- PROVED 丢失 0 个。
- VIOLATED 新增 0 个。
- VIOLATED 丢失 0 个。

## AE-VAL 相对速率与步长切换

时间单位为毫秒，最后两列均为 stride 的数据。

| 输入 | 程序族 | periodic | stride | 原耗时 | 新耗时 | 查询 | 步长直接证明 |
|---|---|---|---|---:|---:|---:|---|
| split_03_a | relative-rate | UNKNOWN | PROVED | 10003.879 | 38.588 | 26 | 是 |
| split_03_b | relative-rate | VIOLATED | VIOLATED | 40.459 | 42.913 | 27 | — |
| split_07_a | relative-rate | UNKNOWN | PROVED | 10052.161 | 41.574 | 21 | 是 |
| split_07_b | relative-rate | VIOLATED | VIOLATED | 2015.377 | 1485.454 | 152 | — |
| split_09_a | switch-stride | UNKNOWN | PROVED | 10188.733 | 21.833 | 29 | 是 |
| split_09_b | switch-stride | VIOLATED | VIOLATED | 48.85 | 56.872 | 49 | — |
| split_10_a | switch-stride | UNKNOWN | PROVED | 10198.702 | 24.828 | 19 | 是 |
| split_10_b | switch-stride | VIOLATED | VIOLATED | 59.732 | 71.315 | 44 | — |
| split_17_a | relative-rate | PROVED | PROVED | 6.313 | 6.224 | 4 | — |
| split_17_b | relative-rate | VIOLATED | VIOLATED | 2015.448 | 1208.89 | 137 | — |
| split_35_a | relative-rate | UNKNOWN | PROVED | 10005.656 | 47.205 | 24 | 是 |
| split_35_b | relative-rate | VIOLATED | VIOLATED | 86.503 | 137.622 | 49 | — |
| split_46_a | switch-stride | UNKNOWN | PROVED | 10270.02 | 33.508 | 33 | 是 |
| split_46_b | switch-stride | VIOLATED | VIOLATED | 77.66 | 94.899 | 59 | — |
