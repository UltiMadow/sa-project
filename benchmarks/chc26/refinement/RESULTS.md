# CHC-COMP 2026 LIA-Lin 开发集的多布尔位守卫与动态预算

相对同批 A+B，C+D 新增 24 个证明，丢失 21 个证明，保留 249/263 个错误检出。全量累计时间变化 +9.67%。

[上轮 A+B](../separators/RESULTS.md) · [同批 A+B](compact-or.csv) · [C](multiguard-or.csv) · [C+D](progress-or.csv) · [逐项对照](comparison.csv) · [配对复测](checks.csv)

冻结提交 `6a79772`。按输入摘要排序，依次运行 A+B、C、C+D，每组 805 项。每项独立进程，10 秒、1 GiB、14 个并行槽。用匿名输入，计入进程启动、导入和原始规则核验。未运行最终留出集。

- C 保留 A+B。在单关系守卫方向搜索失败后，根据 ICE 样本激活布尔组合，用有限阈值上的区间和差分约束表示每组状态。试探上限 192 轮、1.35 秒且不超过当前阶段余量的 36%。若不收敛，沿用原始反例历史继续搜索。
- C+D 检查最近八轮的不同样本和单轮耗时。至少六个首次出现的样本时，允许在原总预算内追加轮数和时间。位置与单关系追加阶段最多各借用 1.8 秒，借用时给后续阶段留下至少 1.25 秒。内部布尔分组只使用单关系阶段的时间。到期、冲突、无法生成候选时不追加。

## 全量成绩

| 方法 | 证明 | 错误检出 | 合计 | 解决率 | 超时 | 其他未定 | 累计秒 | 均值 ms | PAR-2 ms | 剩余外部证明差集 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A+B 归档 | 375 | 263 | 638 | 79.25% | 167 | 0 | 2585.47 | 3211.8 | 5286.3 | 83 |
| A+B 同批 | 375 | 263 | 638 | 79.25% | 167 | 0 | 2509.39 | 3117.2 | 5191.8 | 83 |
| C 多布尔位守卫 | 398 | 263 | 661 | 82.11% | 144 | 0 | 2346.72 | 2915.2 | 4704.0 | 64 |
| C+D 动态预算 | 378 | 249 | 627 | 77.89% | 178 | 0 | 2752.06 | 3418.7 | 5629.9 | 84 |

累计时间为各独立进程耗时之和。PAR-2 对每个未决输入计 20 秒。外部差集为 Spacer 或 Golem 已证明而该方法未证明的程序数。

| 从 | 到 | 保留证明 | 新增证明 | 丢证明 | 保留检出 | 新增检出 | 丢检出 | 总耗时变化 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| A+B 同批 | C 多布尔位守卫 | 374 | 24 | 1 | 263 | 0 | 0 | -6.48% |
| A+B 同批 | C+D 动态预算 | 354 | 24 | 21 | 249 | 0 | 14 | +9.67% |
| C 多布尔位守卫 | C+D 动态预算 | 374 | 4 | 24 | 249 | 0 | 14 | +17.27% |
| A+B 归档 | A+B 同批 | 374 | 1 | 1 | 263 | 0 | 0 | -2.94% |
| A+B 归档 | C 多布尔位守卫 | 374 | 24 | 1 | 263 | 0 | 0 | -9.23% |
| A+B 归档 | C+D 动态预算 | 354 | 24 | 21 | 249 | 0 | 14 | +6.44% |

## 同批三种方法共同判定的程序

| 集合 | 数量 | 方法 | 累计秒 | 中位 ms | 查询数 | 轮数 |
|---|---:|---|---:|---:|---:|---:|
| 全部 | 602 | A+B 同批 | 795.49 | 764.0 | 43476 | 16703 |
| 全部 | 602 | C 多布尔位守卫 | 774.64 | 756.3 | 41628 | 16273 |
| 全部 | 602 | C+D 动态预算 | 878.62 | 790.9 | 42682 | 17208 |
| 证明 | 353 | A+B 同批 | 629.34 | 992.6 | 41090 | 15932 |
| 证明 | 353 | C 多布尔位守卫 | 616.97 | 1053.4 | 40081 | 15974 |
| 证明 | 353 | C+D 动态预算 | 684.44 | 1140.1 | 39850 | 16022 |
| 错误检出 | 249 | A+B 同批 | 166.15 | 584.9 | 2386 | 771 |
| 错误检出 | 249 | C 多布尔位守卫 | 157.68 | 602.0 | 1547 | 299 |
| 错误检出 | 249 | C+D 动态预算 | 194.18 | 598.0 | 2832 | 1186 |

查询数与迭代轮数使用求解器内部计数，不含独立重放。超时记录无法提供完整计数，只在三个方法都判定的相同输入上比较。单次计时受并发负载影响。

## 预先固定的证明差集

| 子集 | 数量 | A+B 同批证明 | C 证明 | C+D 证明 |
|---|---:|---:|---:|---:|
| 全部 | 83 | 1 | 20 | 20 |
| 单关系布尔混合 | 49 | 0 | 19 | 19 |
| 多关系 | 25 | 1 | 1 | 1 |
| 单关系纯整数 | 9 | 0 | 0 | 0 |

固定上轮 A+B 与外部基线的 83 个差集程序。各版本全量差集另行计算，包含新出现的漏证。

## 累计时间变化分解

| 对比 A+B 同批 | 集合 | 程序数 | A+B 秒 | 新版秒 | 变化秒 |
|---|---|---:|---:|---:|---:|
| C 多布尔位守卫 | 共同判定 | 637 | 836.09 | 817.03 | -19.06 |
| C 多布尔位守卫 | 新增判定 | 24 | 240.00 | 89.69 | -150.31 |
| C 多布尔位守卫 | 丢失判定 | 1 | 3.30 | 10.00 | +6.70 |
| C 多布尔位守卫 | 均未决 | 143 | 1430.00 | 1430.00 | +0.00 |
| C+D 动态预算 | 共同判定 | 603 | 798.79 | 882.45 | +83.66 |
| C+D 动态预算 | 新增判定 | 24 | 240.00 | 89.61 | -150.39 |
| C+D 动态预算 | 丢失判定 | 35 | 40.59 | 350.00 | +309.41 |
| C+D 动态预算 | 均未决 | 143 | 1430.00 | 1430.00 | +0.00 |

## 稳定性与归因

上轮六项及本轮相对归档或同批发生状态变化的程序合并为 68 项。每项另跑 3 轮，每轮轮换三种配置的启动顺序，最多 10 个并行槽。复测保留主测的时间、内存与独立验证约束。主测不被复测覆盖。该子集偏向困难和易波动的程序，不能外推为全体程序的稳定率。

| 方法 | 每次均判定 | 判定波动 | 每次均未决 | 成功次数 | 总次数 | 复测进程错误 |
|---|---:|---:|---:|---:|---:|---:|
| A+B 同批 | 40 | 2 | 26 | 123 | 204 | 0 |
| C 多布尔位守卫 | 60 | 2 | 6 | 184 | 204 | 0 |
| C+D 动态预算 | 64 | 4 | 0 | 198 | 204 | 0 |

| 对照 | 主测新增证明 | 其中直接通过布尔分组 | 新增中从 0/3 到 3/3 | 主测丢证明 | 丢失中从 3/3 到 0/3 |
|---|---:|---:|---:|---:|---:|
| A+B 同批 → C 多布尔位守卫 | 24 | 21 | 20 | 1 | 0 |
| A+B 同批 → C+D 动态预算 | 24 | 22 | 23 | 21 | 0 |
| C 多布尔位守卫 → C+D 动态预算 | 4 | 3 | 3 | 24 | 0 |

在 C+D 的补充复测中，15 次返回记录报告了额外时间或轮数，其中 15 次得到判定。超时被终止的进程可能没有返回阶段记录。获得额外预算不代表结论依赖它，判断增益还需结合与 C 配对的复测。

## 逐项判定和复测

| 程序 | 上轮 | A+B | C | C+D | C 阶段 | C+D 阶段 | A+B 复测 | C 复测 | C+D 复测 | 调度追加次数 |
|---|---|---|---|---|---|---|---:|---:|---:|---:|
| `eldarica-misc/LIA/HOLA/15.c_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | masks | — | 3/3 | 3/3 | 3/3 | 0 |
| `eldarica-misc/LIA/llreve/barthe2-big2_safe.c-1_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `eldarica-misc/LIA/llreve/upcount_merged_safe.c-1_000.smt2` | TIMEOUT | TIMEOUT | PROVED | TIMEOUT | local-or | — | 0/3 | 0/3 | 2/3 | 2 |
| `eldarica-misc/LIA/reve/003-horn_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | masks | masks | 3/3 | 0/3 | 1/3 | 0 |
| `eldarica-misc/LIA/reve/003b-horn_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | — | masks | 1/3 | 0/3 | 1/3 | 0 |
| `eldarica-misc/LIA/reve/007b-horn_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `eldarica-misc/LIA/reve/011-horn_000.smt2` | TIMEOUT | PROVED | PROVED | PROVED | local-or | local-or | 3/3 | 3/3 | 2/3 | 0 |
| `eldarica-misc/LIA/reve/015-horn_000.smt2` | PROVED | PROVED | PROVED | PROVED | backward | backward | 2/3 | 3/3 | 3/3 | 0 |
| `eldarica-misc/LIA/reve/027-horn_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `extra-small-lia/s_multipl_24_000.smt2` | PROVED | PROVED | PROVED | PROVED | local-or | local-or | 3/3 | 3/3 | 3/3 | 0 |
| `extra-small-lia/s_mutants_23_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | retry | — | 3/3 | 3/3 | 3/3 | 0 |
| `hcai-bench/arrays_orig/array_fill1_abstracted_000.smt2` | PROVED | PROVED | PROVED | PROVED | local-or | local-or | 3/3 | 3/3 | 3/3 | 0 |
| `llreve-bench/muz/loop__break_single_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `llreve-bench/smt2/clausified/loop__loop_unswitching_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `rust-horn/bmc-2-test-bmc-2-unsafe_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/NetBSD_loop.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | TIMEOUT | contexts | — | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/down.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/fig1a.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/gulwani_cegar1.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/id_build.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | contexts | 0/3 | 0/3 | 3/3 | 3 |
| `vmt-chc-benchmarks/ctigar/nest-if.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | contexts | contexts | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/nest-if1.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 1 |
| `vmt-chc-benchmarks/ctigar/nest-if2.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 1 |
| `vmt-chc-benchmarks/ctigar/nest-if3.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/nest-if4.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 2/3 | 3/3 | 1 |
| `vmt-chc-benchmarks/ctigar/nest-if5.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 1 |
| `vmt-chc-benchmarks/ctigar/nest-if7.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/nest-len.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | contexts | 0/3 | 0/3 | 3/3 | 3 |
| `vmt-chc-benchmarks/ctigar/nested1.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/nested3.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/nested4.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/nested5.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/nested8.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | contexts | 0/3 | 0/3 | 3/3 | 3 |
| `vmt-chc-benchmarks/ctigar/sendmail-mime-fromqp.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | TIMEOUT | contexts | — | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/sendmail-mime7to8_arr_three_chars_no_test_ok.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/simple.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/simple_nest.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/up-nested.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/xy0.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/ctigar/xy10.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | contexts | contexts | 0/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_10_e1_3587_e7_872_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_12_e2_1618_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | focus | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_14_e2_3606_e7_4891_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_14_e7_3162_e7_3528_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_2_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_2_e1_2316_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_3_e1_4783_e3_511_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_3_e3_5422_e1_2288_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_all_e2_6104_e3_2607_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_all_e3_4821_e2_1089_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/DRAGON_all_e7_4065_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/FIREFLY_3_e2_2236_e3_2657_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/FIREFLY_a3_e1_3233_e7_906_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/FIREFLY_all_e3_1600_e3_2055_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/FIREFLY_all_e3_1600_e7_1607_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_1b_e1_1139_e3_1839_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_3_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | focus | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/ILLINOIS_2_e2_2367_e2_1561_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/ILLINOIS_3_e3_2581_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/ILLINOIS_5_e7_692_e7_2865_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/MESI_4_e7_1140_e7_433_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/MESI_i3_e1_447_e3_1180_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/car_4_e7_592_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/cd_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | continued | continued | 0/3 | 2/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/durationThm_2_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/durationThm_2_e2_206_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/swimmingpool_6_e7_10_e7_341_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | early-bmc | — | 3/3 | 3/3 | 3/3 | 0 |
| `vmt-chc-benchmarks/lustre/ticket3i_5_e7_3307_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | ice | — | 3/3 | 3/3 | 3/3 | 0 |

contexts 为多布尔位守卫，masks 和 local-or 为多关系位置搜索，compact 为子句重选。复测次数统计得到有效证明或经验证的错误轨迹的次数。所有主测与复测判定均使用冻结 A+B 再次重放。
