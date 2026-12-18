# 保留后续预算的动态调度 · 独立完整复跑

复跑沿用主测 E 的求解器指纹、环境和 12 个并发槽，每项 10 秒、1 GiB。单独按输入摘要升序提交 E 的全部 805 个任务，不与其他版本交错。两轮耗时受并发负载影响。
第一轮仍作为与同批 C 和 D 对照的主测。按程序核对两轮判定，未择优合并。

| 版本 | 证明 | 检错 | 求解 | 超时 | D 新增证明 | D 曾丢失结果 | 累计秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| E 保留后续预算 | 402 | 263 | 665 | 140 | 4/4 | 4/4 | 2380.63 |
| E 完整复跑 | 403 | 263 | 666 | 139 | 4/4 | 4/4 | 2386.66 |

| 相对基准 | 证明保留 | 新增 | 丢失 | 检错保留 | 新增 | 丢失 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C 归档 → E 完整复跑 | 397 | 6 | 1 | 263 | 0 | 0 |
| C 固定预算 → E 完整复跑 | 394 | 9 | 1 | 263 | 0 | 0 |
| D 动态预算 → E 完整复跑 | 400 | 3 | 1 | 263 | 0 | 0 |
| E 保留后续预算 → E 完整复跑 | 401 | 2 | 1 | 263 | 0 | 0 |

两轮 E 在 802/805 项上判定一致，其中 664 项两轮均解出。复跑的 666 份确定结论都通过了独立重放。

## 固定关注项及两轮判定变化项

| 程序 | 归档 C | 同批 C | D | 主测 E | 复跑 E | 主测 ms | 复跑 ms |
| --- | --- | --- | --- | --- | --- | ---: | ---: |
| `upcount_merged_safe.c-1_000.smt2` | PROVED | TIMEOUT | PROVED | TIMEOUT | PROVED | 10000 | 8323 |
| `003-horn_000.smt2` | PROVED | TIMEOUT | TIMEOUT | PROVED | PROVED | 4268 | 3679 |
| `003b-horn_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | PROVED | 4411 | 3879 |
| `015-horn_000.smt2` | PROVED | PROVED | PROVED | PROVED | TIMEOUT | 4389 | 10000 |
| `s_multipl_08_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 4466 | 2115 |
| `s_mutants_16_m_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | PROVED | 5466 | 5478 |
| `array_fill1_abstracted_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 6528 | 7842 |
| `bmc-5-test-bmc-diamond-2-unsafe_000.smt2` | VIOLATED | VIOLATED | VIOLATED | VIOLATED | VIOLATED | 888 | 735 |
| `id_build.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | PROVED | 5119 | 4805 |
| `nest-if4.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3649 | 3853 |
| `nest-len.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | PROVED | 6616 | 6414 |
| `nested8.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | PROVED | 3133 | 3443 |
| `svd3.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | 10000 | 4928 |

[主测和五轮复测](../RESULTS.md) · [逐程序核对](comparison.csv) · [复跑记录](runs.csv)
