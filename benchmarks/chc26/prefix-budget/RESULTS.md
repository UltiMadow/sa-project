# CHC-COMP 2026 LIA-Lin 开发集 · 按早期 BMC 进度分配预算

[逐项对照](comparison.csv) · [主测与证据](runs.csv) · [稳定性复测](checks.csv) · [环境与指纹](settings.json)

同批 E 取自 `c517570`，A 取自 `c9f41ef`，B 为 `prefix-budget`。每个程序轮换三版提交顺序，共享 8 个并发槽。每次独立进程、墙钟 10 秒、地址空间 1 GiB。从启动到最终核验均计时。历史 E、A 来自两次不同的 12 槽实验，只用于核对原有结论。未运行最终留出集。

## 完整开发集

| 版本 | 证明 | 检错 | 解决 | 解决率 | 超时 | 其他未决 | 外部差集 | 累计秒 | 平均 ms | PAR-2 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 历史 E | 402 | 263 | 665 | 82.61% | 140 | 0 | 60 | 2380.63 | 2957.3 | 4696.4 |
| 历史 A | 379 | 260 | 639 | 79.38% | 166 | 0 | 79 | 3631.91 | 4511.7 | 6573.8 |
| 同批 E | 404 | 263 | 667 | 82.86% | 138 | 0 | 58 | 2195.15 | 2726.9 | 4441.2 |
| 同批 A | 411 | 263 | 674 | 83.73% | 131 | 0 | 52 | 2159.98 | 2683.2 | 4310.5 |
| B 预算调整 | 411 | 263 | 674 | 83.73% | 131 | 0 | 52 | 2168.23 | 2693.5 | 4320.8 |

外部差集为归档 Spacer 或 Golem 证明、本版未证明的输入数。时间为各任务墙钟之和，PAR-2 对未解决程序计 20 秒。

| 对照 → B | 保留证明 | 新增证明 | 丢失证明 | 保留检错 | 新增检错 | 丢失检错 | 累计秒变化 | 变化率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 同批 E | 403 | 8 | 1 | 263 | 0 | 0 | -26.92 | -1.23% |
| 同批 A | 411 | 0 | 0 | 263 | 0 | 0 | +8.24 | +0.38% |
| 历史 E | 402 | 9 | 0 | 263 | 0 | 0 | -212.40 | -8.92% |
| 历史 A | 379 | 32 | 0 | 260 | 3 | 0 | -1463.68 | -40.30% |

## 五个预先选定的目标

目标取自[冻结 E 的候选诊断](../reserve-gap/RESULTS.md)。每次都从开发集原始 CHC 搜索。表中的时间为主测墙钟，成功次数为额外复测。

| 程序 | E | A | B | E 秒 | A 秒 | B 秒 | E 复测 | A 复测 | B 复测 |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `eldarica-misc/LIA/HOLA/42.c_000.smt2` | TIMEOUT | PROVED | PROVED | 10.000 | 3.622 | 3.888 | 0/3 | 3/3 | 3/3 |
| `rust-horn/bmc-1-test-bmc-1-safe_000.smt2` | TIMEOUT | PROVED | PROVED | 10.000 | 3.184 | 3.048 | 0/3 | 3/3 | 3/3 |
| `rust-horn/bmc-2-test-bmc-2-safe_000.smt2` | TIMEOUT | PROVED | PROVED | 10.000 | 4.290 | 4.393 | 0/3 | 3/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-safe_000.smt2` | TIMEOUT | PROVED | PROVED | 10.000 | 3.493 | 3.435 | 0/3 | 3/3 | 3/3 |
| `rust-horn/simple-1-01_unsat_000.smt2` | TIMEOUT | PROVED | PROVED | 10.000 | 4.501 | 4.543 | 0/3 | 3/3 | 3/3 |

## 结构与开销

| 结构 | 项数 | E 证明 | A 证明 | B 证明 | E 检错 | A 检错 | B 检错 | E 秒 | A 秒 | B 秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 多关系 | 201 | 100 | 108 | 108 | 58 | 58 | 58 | 673.52 | 634.01 | 632.35 |
| 单关系布尔混合 | 542 | 259 | 258 | 258 | 201 | 201 | 201 | 1343.14 | 1348.28 | 1357.90 |
| 单关系纯整数 | 62 | 45 | 45 | 45 | 4 | 4 | 4 | 178.48 | 177.69 | 177.98 |

以下固定同批三版均解决的 666 项。导入含 CHC 等价性检查。ICE、查询与轮数取求解器返回计数，查询不含外部重放，分阶段时间不覆盖进程启动等全部费用。

| 版本 | 总秒 | 中位 ms | 导入秒 | 导入中位 ms | 扣除导入后秒 | ICE 秒 | 查询 | 轮数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 同批 E | 809.17 | 616.0 | 191.22 | 242.5 | 617.96 | 422.90 | 61293 | 27899 |
| 同批 A | 807.12 | 619.5 | 190.80 | 248.7 | 616.32 | 421.70 | 62190 | 27839 |
| B 预算调整 | 815.41 | 566.1 | 161.09 | 204.0 | 654.32 | 423.00 | 62133 | 27934 |

按同批 A 的获解阶段拆分三版共同解决项。末列含启动、BMC 探测、结果核验等，仅用总耗时扣除导入和 ICE，不能单独视为 BMC 计时。

| A 阶段 | 项数 | A 秒 | B 秒 | B − A 导入秒 | B − A ICE 秒 | B − A 其他秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| early-bmc | 263 | 137.28 | 125.55 | -12.00 | +0.01 | +0.27 |
| ice | 273 | 204.71 | 212.21 | -11.25 | -0.12 | +18.87 |
| location | 48 | 198.84 | 199.18 | -3.31 | +2.26 | +1.39 |
| pairs | 79 | 257.73 | 270.36 | -3.13 | -0.37 | +16.14 |
| retry | 3 | 8.56 | 8.11 | -0.01 | -0.48 | +0.04 |

## 复测稳定性

固定纳入[上一轮](../relation-cert/RESULTS.md)的 39 项波动样本与五个目标，再并入本轮及历史判定有差异的输入，共 44 项。每种方法额外各跑 3 轮，仍用 8 个并发槽，反转输入顺序并轮换三版。复测不回填主测，样本有选择偏差。

| 范围 | 版本 | 输入数 | 三次成功 | 时成时败 | 全部未决 | 成功次数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 全部复测 | 同批 E | 44 | 34 | 3 | 7 | 107/132 |
| 全部复测 | 同批 A | 44 | 41 | 3 | 0 | 127/132 |
| 全部复测 | B 预算调整 | 44 | 40 | 3 | 1 | 124/132 |
| 上一轮波动 | 同批 E | 39 | 32 | 2 | 5 | 100/117 |
| 上一轮波动 | 同批 A | 39 | 39 | 0 | 0 | 117/117 |
| 上一轮波动 | B 预算调整 | 39 | 38 | 0 | 1 | 114/117 |
| 目标 | 同批 E | 5 | 0 | 0 | 5 | 0/15 |
| 目标 | 同批 A | 5 | 5 | 0 | 0 | 15/15 |
| 目标 | B 预算调整 | 5 | 5 | 0 | 0 | 15/15 |
| 去掉目标 | 同批 E | 39 | 34 | 3 | 2 | 107/117 |
| 去掉目标 | 同批 A | 39 | 36 | 3 | 0 | 112/117 |
| 去掉目标 | B 预算调整 | 39 | 35 | 3 | 1 | 109/117 |

### B 丢失的结论在复测中恢复了多少

| 对照 | 判定 | 主测丢失 | B 三次恢复 | B 部分恢复 | B 仍未恢复 | 对照成功次数 | B 成功次数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 同批 E | PROVED | 1 | 0 | 1 | 0 | 3/3 | 1/3 |

### 复测逐项结果

| 程序 | 历史 E | 历史 A | 同批 E | 同批 A | B 预算调整 | E 复测 | A 复测 | B 复测 |
| --- | --- | --- | --- | --- | --- | ---: | ---: | ---: |
| `eldarica-misc/BV/qarmc/rsolv_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | PROVED | 0/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/07.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/26.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/31.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | PROVED | 0/3 | 1/3 | 1/3 |
| `eldarica-misc/LIA/HOLA/41.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/42.c_000.smt2` | TIMEOUT | PROVED | TIMEOUT | PROVED | PROVED | 0/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/45.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/llreve/digits10_inl_safe.c-1_000.smt2` | VIOLATED | VIOLATED | VIOLATED | VIOLATED | VIOLATED | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/llreve/upcount_merged_safe.c-1_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | PROVED | 1/3 | 1/3 | 2/3 |
| `eldarica-misc/LIA/reve/003-horn_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/reve/003b-horn_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/reve/011-horn_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 2/3 | 3/3 | 0/3 |
| `eldarica-misc/LIA/reve/018b-horn_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `extra-small-lia/s_multipl_08_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `extra-small-lia/s_multipl_24_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `extra-small-lia/s_mutants_16_m_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `hcai-bench/arrays_orig/array_fill1_abstracted_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 2/3 | 3/3 | 3/3 |
| `rust-horn/bmc-1-test-bmc-1-safe_000.smt2` | TIMEOUT | PROVED | TIMEOUT | PROVED | PROVED | 0/3 | 3/3 | 3/3 |
| `rust-horn/bmc-2-test-bmc-2-safe_000.smt2` | TIMEOUT | PROVED | TIMEOUT | PROVED | PROVED | 0/3 | 3/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-safe_000.smt2` | TIMEOUT | PROVED | TIMEOUT | PROVED | PROVED | 0/3 | 3/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-unsafe_000.smt2` | VIOLATED | TIMEOUT | VIOLATED | VIOLATED | VIOLATED | 3/3 | 3/3 | 3/3 |
| `rust-horn/simple-1-01_unsat_000.smt2` | TIMEOUT | PROVED | TIMEOUT | PROVED | PROVED | 0/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/NetBSD_loop.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/NetBSD_loop_int.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | TIMEOUT | TIMEOUT | 3/3 | 2/3 | 1/3 |
| `vmt-chc-benchmarks/ctigar/id_build.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if4.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if5.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if7.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-len.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested4.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested8.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/sendmail-mime7to8_arr_three_chars_no_test_ok.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e1_6463_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e2_5774_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e3_1543_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/MESI_i3_e1_447_e1_1292_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/cd_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/durationThm_1_e2_3_e7_336_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/durationThm_1_e3_389_e7_358_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/durationThm_2_e3_329_e7_410_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/hysteresis_all_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/swimmingpool_1_000.smt2` | VIOLATED | TIMEOUT | VIOLATED | VIOLATED | VIOLATED | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/swimmingpool_9_000.smt2` | VIOLATED | TIMEOUT | VIOLATED | VIOLATED | VIOLATED | 3/3 | 3/3 | 3/3 |

主测与复测的 2373 份确定结论全部经冻结 E 前端核验。逐关系证书用独立检查器代入原始 Horn 规则，普通证明与具体错误路径使用 E 重放。未发现相反判定。

## 分阶段检查

额外在上轮预先固定的 39 项上各执行一次 A、仅前端优化和 B。中间版使用 B 的源码和 A 的求解模式。同样为 8 槽、10 秒、1 GiB。记录阶段时间会引入额外开销。诊断不计入主测与复测。

[诊断记录](stages.csv)中的空值表示未进入该阶段或进程未能返回数据。第一张表只统计三版均有前缀与导入记录的 39 项。新增额度指证明阶段获准延长的时间上限，未用完的部分不计作耗时。

| 版本 | 导入秒 | 早期 BMC 秒 | 完整排除前缀 | 前缀超 500 ms | 延长位置阶段 | 延长析取阶段 | 新增额度合计秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 12.31 | 7.28 | 28 | 7 | 0 | 0 | 0.00 |
| 仅前端优化 | 9.72 | 7.19 | 28 | 7 | 0 | 0 | 0.00 |
| B | 9.75 | 9.47 | 29 | 7 | 12 | 14 | 35.39 |

第二张表仅比较三版共同解决的 38 项，探测时间包含早期 BMC，未重复相加。

| 版本 | 导入秒 | 全部探测秒 | ICE 秒 | 末段搜错秒 | 原规则核验秒 |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 12.00 | 8.75 | 106.83 | 0.00 | 2.10 |
| 仅前端优化 | 9.48 | 8.60 | 107.95 | 0.00 | 2.05 |
| B | 9.52 | 10.67 | 107.14 | 0.00 | 2.07 |
