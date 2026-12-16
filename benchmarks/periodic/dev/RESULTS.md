# 周期仿射不变量 · 开发集

[逐例结果与证据](results.csv) · [配置与输入摘要](config.json) · [复核统计](audit.json)

共 165 个输入。两组均采用固定预算交替调度，每例 10 秒，证明最多 2 秒、128 轮。每次从头求解，轮换派发顺序，最多 4 个并发进程。累计时间为逐例求和，包含失败、超时清理和在线核验。异常计入分母和时间，缺失查询不计入合计。表中所有证明和错误路径均已独立复核。

| 方法 | 安全证明 | 错误检出 | 判定率 | 未定 | 异常 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| piecewise | 48/67 | 98/98 | 88.48% | 18 | 1 | 355381 | 205.07 | 62.65 | 10171.61 |
| periodic | 55/67 | 98/98 | 92.73% | 12 | 0 | 272058 | 141.81 | 59.53 | 10160.26 |

## 分组结果

判定列依次为安全证明数和错误检出数。

| 数据集 | piecewise | periodic | piecewise 秒 | periodic 秒 |
|---|---:|---:|---:|---:|
| Synthetic-Falsification | 7 / 38 | 7 / 38 | 3.20 | 3.22 |
| Synthetic-Deep-Reachability | 24 / 24 | 24 / 24 | 2.48 | 2.49 |
| AE-VAL Multi-Phase / AE-VAL Unsafe | 17 / 36 | 24 / 36 | 199.39 | 136.09 |

## 周期候选和配对差异

18 个输入生成了周期候选，16 个提交验证，0 个经反馈后重试，10 个由周期候选直接证明。生成共 524 次 SMT 查询，生成及筛选累计 0.369 秒。

新增证明中，周期平移贡献 6 个，有限前缀与归纳尾段贡献 1 个，其他路径贡献 0 个。枚举前缀时直接发现并完成回放的错误路径有 2 条。

- PROVED 新增 7 个，aeval/split_08_a、aeval/split_11_a、aeval/split_22_a、aeval/split_24_a、aeval/split_32_a、aeval/split_40_a、aeval/split_41_a。
- PROVED 丢失 0 个。
- VIOLATED 新增 0 个。
- VIOLATED 丢失 0 个。

## AE-VAL 周期守卫程序

时间单位为毫秒。最后两列均为 periodic 的数据。

| 输入 | piecewise | periodic | 原耗时 | 新耗时 | 查询 | 周期模块的贡献 |
|---|---|---|---:|---:|---:|---|
| split_08_a | UNKNOWN | PROVED | 10130.848 | 21.666 | 21 | translation |
| split_08_b | VIOLATED | VIOLATED | 57.861 | 67.843 | 41 | — |
| split_11_a | UNKNOWN | PROVED | 10040.812 | 31.921 | 27 | translation |
| split_11_b | VIOLATED | VIOLATED | 111.139 | 122.792 | 60 | — |
| split_12_a | PROVED | PROVED | 173.671 | 27.685 | 27 | translation |
| split_12_b | VIOLATED | VIOLATED | 67.657 | 74.467 | 45 | — |
| split_21_a | PROVED | PROVED | 733.718 | 43.37 | 37 | prefix-tail |
| split_21_b | VIOLATED | VIOLATED | 221.025 | 35.964 | 31 | 前缀回放 10 步 |
| split_22_a | UNKNOWN | PROVED | 10172.566 | 34.118 | 29 | translation |
| split_22_b | VIOLATED | VIOLATED | 121.808 | 127.55 | 62 | — |
| split_24_a | UNKNOWN | PROVED | 10024.089 | 49.234 | 32 | translation |
| split_24_b | VIOLATED | VIOLATED | 97.997 | 164.541 | 68 | — |
| split_31_a | PROVED | PROVED | 262.567 | 49.15 | 41 | translation |
| split_31_b | VIOLATED | VIOLATED | 76.698 | 138.591 | 71 | — |
| split_32_a | ERROR | PROVED | 1593.912 | 61.782 | 58 | prefix-tail |
| split_32_b | VIOLATED | VIOLATED | 307.115 | 56.188 | 54 | 前缀回放 11 步 |
| split_40_a | UNKNOWN | PROVED | 10215.369 | 117.925 | 90 | translation |
| split_40_b | VIOLATED | VIOLATED | 1902.047 | 1940.426 | 326 | — |
| split_41_a | UNKNOWN | PROVED | 10252.585 | 33.956 | 39 | translation |
| split_41_b | VIOLATED | VIOLATED | 87.896 | 106.807 | 60 | — |

aeval/split_32_a 的 piecewise 运行异常，Z3_optimize_check exited with -11。
