# 二次轨迹与反馈边界 · 开发集

[逐例结果与证据](results.csv) · [配置与输入摘要](config.json) · [复核统计](audit.json)

共 165 个输入，两组都使用固定预算交替调度。每例 10 秒，证明最多 2 秒、128 轮。每次独立求解，轮换派发顺序，并发上限为 4。累计时间包含失败、在线核验和超时清理。所有证明和错误路径均已独立复核。

| 方法 | 安全证明 | 错误检出 | 判定率 | 未定 | 异常 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| stride | 61/67 | 98/98 | 96.36% | 6 | 0 | 155827 | 79.92 | 59.83 | 1585.08 |
| quadratic | 67/67 | 98/98 | 100.00% | 0 | 0 | 7540 | 19.06 | 57.77 | 327.38 |

## 分组结果

判定列依次为安全证明数和错误检出数。

| 数据集 | stride | quadratic | stride 秒 | quadratic 秒 |
|---|---:|---:|---:|---:|
| Synthetic-Falsification | 7 / 38 | 7 / 38 | 3.28 | 3.25 |
| Synthetic-Deep-Reachability | 24 / 24 | 24 / 24 | 2.57 | 2.59 |
| AE-VAL Multi-Phase / AE-VAL Unsafe | 30 / 36 | 36 / 36 | 74.07 | 13.21 |

## 候选与配对差异

15 个输入生成了耦合更新候选，15 个提交验证，6 个直接证明成功，其中 6 个是新增证明。候选生成共 30 次 SMT 查询，生成与筛选累计 0.037 秒。

| 证明来源 | 直接证明 | 其中新增 |
|---|---:|---:|
| 二次轨迹 | 2 | 2 |
| 分段线性轨迹 | 2 | 2 |
| 反馈边界 | 2 | 2 |

- PROVED 新增 6 个，aeval/split_04_a、aeval/split_29_a、aeval/split_34_a、aeval/split_36_a、aeval/split_37_a、aeval/split_39_a。
- PROVED 丢失 0 个。
- VIOLATED 新增 0 个。
- VIOLATED 丢失 0 个。

## AE-VAL 累加器与反馈更新

时间单位为毫秒，最后两列均为 quadratic 的数据。

| 输入 | 程序族 | stride | quadratic | 原耗时 | 新耗时 | 查询 | 耦合更新直接证明 |
|---|---|---|---|---:|---:|---:|---|
| split_04_a | accumulator | UNKNOWN | PROVED | 10171.176 | 25.295 | 14 | 二次轨迹 |
| split_04_b | accumulator | VIOLATED | VIOLATED | 81.002 | 78.857 | 37 | — |
| split_29_a | accumulator | UNKNOWN | PROVED | 10210.32 | 40.659 | 14 | 二次轨迹 |
| split_29_b | accumulator | VIOLATED | VIOLATED | 2084.348 | 2284.765 | 316 | — |
| split_34_a | feedback | UNKNOWN | PROVED | 10171.168 | 25.175 | 15 | 分段线性轨迹 |
| split_34_b | feedback | VIOLATED | VIOLATED | 67.05 | 70.91 | 35 | — |
| split_36_a | feedback | UNKNOWN | PROVED | 10237.415 | 33.142 | 19 | 反馈边界 |
| split_36_b | feedback | VIOLATED | VIOLATED | 65.092 | 66.248 | 33 | — |
| split_37_a | accumulator | UNKNOWN | PROVED | 10319.374 | 37.244 | 21 | 分段线性轨迹 |
| split_37_b | accumulator | VIOLATED | VIOLATED | 151.579 | 178.463 | 72 | — |
| split_38_a | feedback | PROVED | PROVED | 81.167 | 81.132 | 64 | — |
| split_38_b | feedback | VIOLATED | VIOLATED | 119.088 | 123.409 | 78 | — |
| split_39_a | feedback | UNKNOWN | PROVED | 10222.561 | 36.449 | 18 | 反馈边界 |
| split_39_b | feedback | VIOLATED | VIOLATED | 1241.546 | 1246.908 | 556 | — |
