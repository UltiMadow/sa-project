# CHC-COMP 2026 LIA-Lin 开发集的整轮复跑

[首次评测与三轮稳定性复测](../RESULTS.md) · [805 项对照](comparison.csv) · [复跑原始证据](progress-or.csv)

在首轮出现集中超时后，另行完整复跑 C+D，保留首次结果。两次配置、源码摘要、805 个匿名开发输入、顺序、并发数、10 秒与 1 GiB 限制均相同。A+B 与 C 沿用首轮结果。没有按输入择优，也未运行最终留出集。

首轮 C+D 相对同批 A+B 的 35 项回退全部落在按摘要排序的第 749 至 805 项，其中 22 项缺少导入完成记录。在独立的三轮配对复测中，有 35 项三次均恢复。本次完整复跑恢复 35/35。记录显示时间异常集中，无法仅凭这些数据确定外部原因。

## 全量结果

| 方法 | 证明 | 检出 | 解决 | 解决率 | 超时 | 其他未决 | 累计秒 | 平均 ms | PAR-2 ms | 外部证明差集 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A+B 归档 | 375 | 263 | 638 | 79.25% | 167 | 0 | 2585.47 | 3211.8 | 5286.3 | 83 |
| A+B 同批 | 375 | 263 | 638 | 79.25% | 167 | 0 | 2509.39 | 3117.2 | 5191.8 | 83 |
| C 多布尔位守卫 | 398 | 263 | 661 | 82.11% | 144 | 0 | 2346.72 | 2915.2 | 4704.0 | 64 |
| C+D 首轮 | 378 | 249 | 627 | 77.89% | 178 | 0 | 2752.06 | 3418.7 | 5629.9 | 84 |
| C+D 整轮复跑 | 399 | 262 | 661 | 82.11% | 144 | 0 | 2545.07 | 3161.6 | 4950.4 | 63 |

| 对照 | 保留证明 | 新证明 | 丢证明 | 保留检出 | 新检出 | 丢检出 | 总耗时变化 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A+B 同批 → C 多布尔位守卫 | 374 | 24 | 1 | 263 | 0 | 0 | -6.48% |
| A+B 同批 → C+D 首轮 | 354 | 24 | 21 | 249 | 0 | 14 | +9.67% |
| A+B 同批 → C+D 整轮复跑 | 372 | 27 | 3 | 262 | 0 | 1 | +1.42% |
| A+B 归档 → C+D 整轮复跑 | 371 | 28 | 4 | 262 | 0 | 1 | -1.56% |
| C 多布尔位守卫 → C+D 整轮复跑 | 395 | 4 | 3 | 262 | 0 | 1 | +8.45% |
| C+D 首轮 → C+D 整轮复跑 | 374 | 25 | 4 | 248 | 14 | 1 | -7.52% |

## 同批 A+B、C 与 C+D 整轮复跑共同解决的输入

| 方法 | 数量 | 累计秒 | 中位 ms | 查询数 | 轮数 |
|---|---:|---:|---:|---:|---:|
| A+B 同批 | 634 | 824.87 | 770.7 | 44503 | 17176 |
| C 多布尔位守卫 | 634 | 807.37 | 767.2 | 42746 | 16763 |
| C+D 整轮复跑 | 634 | 983.78 | 982.6 | 41740 | 16707 |

内部查询数不含独立重放。超时缺少完整查询记录，因此仅统计共同解决项。

## 稳定性和增益来源

| 方法 | 对同批 A+B 新证明 | 其中通过布尔分组 | 新证明中 A+B 复测 0/3 且新版 3/3 | 恢复历史 83 项差集 |
|---|---:|---:|---:|---:|
| C 多布尔位守卫 | 24 | 21 | 20 | 20 |
| C+D 首轮 | 24 | 22 | 23 | 20 |
| C+D 整轮复跑 | 27 | 24 | 26 | 23 |

首次观察项沿用首次配对复测。整轮复跑出现的其他变化项也单独执行三轮配对复测，详见 [补充记录](checks.csv)。

| 相对 A+B 或 C 发生变化的输入 | 同批 A+B | C | C+D 复跑 | 复跑阶段 | A+B 复测 | C 复测 | C+D 复测 |
|---|---|---|---|---|---:|---:|---:|
| `eldarica-misc/LIA/llreve/upcount_merged_safe.c-1_000.smt2` | TIMEOUT | PROVED | PROVED | local-or | 0/3 | 0/3 | 2/3 |
| `eldarica-misc/LIA/reve/003-horn_000.smt2` | TIMEOUT | PROVED | TIMEOUT | — | 3/3 | 0/3 | 1/3 |
| `eldarica-misc/LIA/reve/003b-horn_000.smt2` | PROVED | TIMEOUT | TIMEOUT | — | 1/3 | 0/3 | 1/3 |
| `extra-small-lia/s_multipl_08_000.smt2` | PROVED | PROVED | TIMEOUT | — | 3/3 | 3/3 | 3/3 |
| `extra-small-lia/s_mutants_16_m_000.smt2` | TIMEOUT | TIMEOUT | PROVED | masks | 0/3 | 0/3 | 3/3 |
| `hcai-bench/arrays_orig/array_fill1_abstracted_000.smt2` | PROVED | PROVED | TIMEOUT | — | 3/3 | 3/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-unsafe_000.smt2` | VIOLATED | VIOLATED | TIMEOUT | — | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/NetBSD_loop.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/down.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/fig1a.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/gulwani_cegar1.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/id_build.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | contexts | 0/3 | 0/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if1.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if2.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if3.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if4.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 2/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if5.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if7.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-len.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | contexts | 0/3 | 0/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested1.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested3.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested4.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested5.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested8.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | contexts | 0/3 | 0/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/sendmail-mime-fromqp.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/sendmail-mime7to8_arr_three_chars_no_test_ok.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/simple.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/simple_nest.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/up-nested.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/xy0.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/xy10.c_000.smt2` | TIMEOUT | PROVED | PROVED | contexts | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/cd_000.smt2` | TIMEOUT | PROVED | PROVED | continued | 0/3 | 2/3 | 3/3 |
