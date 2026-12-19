# CHC-COMP 2026 LIA-Lin 开发集 · 增量反例查询

[逐项判定](comparison.csv) · [稳定性](stability.csv) · [专项复测](targeted.csv) · [配置](settings.json) · [主测](runs.csv) · [重点复测](checks.csv) · [其他变化项](extra.csv)

对照 E4 取自 `b574796` 的 `incremental-local`。E5 为 `incremental-queries`。主测使用 8 个槽。同一程序两版各启动独立进程，限 10 秒墙钟、1 GiB 地址空间，固定在相同逻辑 CPU 上。按输入摘要排序，交替先后顺序，复测按轮次反转。只跑开发集。

## 主测

| 版本 | 证明 | 检错 | 解决 | 解决率 | 超时 | 其他未决 | 累计墙钟 s | 累计 CPU s | 平均 ms | PAR-2 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 冻结 E4 | 419 | 263 | 682 | 84.72% | 123 | 0 | 2197.11 | 2133.42 | 2729.3 | 4257.3 |
| 增量反例查询 E5 | 423 | 263 | 686 | 85.22% | 119 | 0 | 2179.80 | 2115.41 | 2707.8 | 4186.1 |

主测每个输入每版一次，复测单列。墙钟包含进程启动、导入、搜索及原始规则核验，超时计 10 s。CPU 时间为子进程用户态与内核态之和。PAR-2 对未解决项计 20 s。独立重放另计。

| 比较 | 保留证明 | 新增证明 | 丢失证明 | 保留检错 | 新增检错 | 丢失检错 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 冻结 E4 → 增量反例查询 E5 | 418 | 5 | 1 | 263 | 0 | 0 |
| 上轮 E4 → 增量反例查询 E5 | 418 | 5 | 2 | 263 | 0 | 0 |
| 上轮 E4 → 冻结 E4 | 418 | 1 | 2 | 263 | 0 | 0 |

主对照为同批冻结 E4，另列[上轮 E4](../local/RESULTS.md)以检查重复运行的波动。

## 求解开销

| 范围 | 程序数 | 指标 | E4 | E5 | E5 − E4 | 变化 |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| 全部 | 805 | 墙钟 s | 2197.11 | 2179.80 | -17.31 | -0.79% |
| 全部 | 805 | CPU s | 2133.42 | 2115.41 | -18.00 | -0.84% |
| 共同解决 | 681 | 墙钟 s | 960.74 | 956.00 | -4.74 | -0.49% |
| 共同解决 | 681 | CPU s | 931.11 | 927.51 | -3.60 | -0.39% |
| 共同解决 | 681 | 查询次数 | 69740 | 68518 | -1222 | -1.75% |
| 共同解决 | 681 | 搜索轮数 | 31677 | 31936 | +259 | +0.82% |
| 共同证明 | 418 | 墙钟 s | 806.42 | 801.60 | -4.82 | -0.60% |
| 共同证明 | 418 | CPU s | 781.72 | 778.00 | -3.72 | -0.48% |
| 共同证明 | 418 | 查询次数 | 68111 | 66889 | -1222 | -1.79% |
| 共同证明 | 418 | 搜索轮数 | 31362 | 31621 | +259 | +0.83% |
| 共同检错 | 263 | 墙钟 s | 154.32 | 154.40 | +0.08 | +0.05% |
| 共同检错 | 263 | CPU s | 149.39 | 149.51 | +0.12 | +0.08% |
| 共同检错 | 263 | 查询次数 | 1629 | 1629 | +0 | +0.00% |
| 共同检错 | 263 | 搜索轮数 | 315 | 315 | +0 | +0.00% |
| 共同经掩码或局部析取获证 | 37 | 墙钟 s | 189.86 | 178.07 | -11.79 | -6.21% |
| 共同经掩码或局部析取获证 | 37 | CPU s | 184.36 | 173.70 | -10.66 | -5.78% |
| 共同经掩码或局部析取获证 | 37 | 查询次数 | 18888 | 17713 | -1175 | -6.22% |
| 共同经掩码或局部析取获证 | 37 | 搜索轮数 | 6150 | 6342 | +192 | +3.12% |
| 共同经掩码或局部析取获证 | 37 | 仅位置阶段 s | 68.75 | 56.74 | -12.01 | -17.47% |

两版均经掩码或局部析取获证的 37 项中，E5 的位置阶段在 30 项上更快。

只有共同解决项可比较实际查询和轮数。查询不含导入与独立重放。

### 主测中有 E5 边查询记录的程序

| 程序 | E4 结果 | E5 结果 | E5 查询 | 复用求解器 | 免查 | 产生反例 | E4 s | E5 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| eldarica-misc/LIA/HOLA/03.c_000.smt2 | PROVED | PROVED | 697 | 691 | 113 | 311 | 6.082 | 4.233 |
| eldarica-misc/LIA/HOLA/07.c_000.smt2 | PROVED | PROVED | 28 | 25 | 0 | 20 | 4.619 | 4.449 |
| eldarica-misc/LIA/HOLA/14.c_000.smt2 | PROVED | PROVED | 103 | 100 | 0 | 51 | 5.139 | 4.935 |
| eldarica-misc/LIA/HOLA/15.c_000.smt2 | PROVED | PROVED | 102 | 99 | 0 | 43 | 3.292 | 3.017 |
| eldarica-misc/LIA/HOLA/17.c_000.smt2 | PROVED | PROVED | 47 | 43 | 7 | 34 | 4.496 | 4.292 |
| eldarica-misc/LIA/HOLA/21.c_000.smt2 | PROVED | PROVED | 212 | 209 | 0 | 108 | 5.852 | 6.026 |
| eldarica-misc/LIA/HOLA/23.c_000.smt2 | PROVED | PROVED | 10 | 7 | 0 | 5 | 2.803 | 2.855 |
| eldarica-misc/LIA/HOLA/24.c_000.smt2 | PROVED | PROVED | 121 | 115 | 7 | 69 | 3.415 | 3.432 |
| eldarica-misc/LIA/HOLA/28.c_000.smt2 | PROVED | PROVED | 10 | 5 | 2 | 5 | 4.275 | 4.271 |
| eldarica-misc/LIA/HOLA/34.c_000.smt2 | PROVED | PROVED | 764 | 761 | 0 | 285 | 8.655 | 7.933 |
| eldarica-misc/LIA/HOLA/39.c_000.smt2 | PROVED | PROVED | 42 | 39 | 0 | 28 | 3.411 | 3.360 |
| eldarica-misc/LIA/HOLA/41.c_000.smt2 | PROVED | PROVED | 77 | 74 | 0 | 36 | 4.259 | 4.445 |
| eldarica-misc/LIA/llreve/barthe2-big2_merged_safe.c-1_000.smt2 | PROVED | PROVED | 124 | 119 | 70 | 65 | 4.990 | 6.817 |
| eldarica-misc/LIA/llreve/break_merged_safe.c-1_000.smt2 | TIMEOUT | PROVED | 1173 | 1168 | 149 | 459 | 10.000 | 7.532 |
| eldarica-misc/LIA/llreve/break_safe.c-1_000.smt2 | TIMEOUT | PROVED | 573 | 568 | 187 | 479 | 10.000 | 7.835 |
| eldarica-misc/LIA/llreve/break_single_merged_safe.c-1_000.smt2 | PROVED | PROVED | 557 | 552 | 250 | 334 | 7.228 | 5.912 |
| eldarica-misc/LIA/llreve/nested-while_merged_safe.c-1_000.smt2 | PROVED | PROVED | 585 | 577 | 304 | 465 | 7.339 | 6.203 |
| eldarica-misc/LIA/llreve/nested-while_safe.c-1_000.smt2 | PROVED | PROVED | 116 | 109 | 27 | 56 | 6.737 | 6.383 |
| eldarica-misc/LIA/llreve/square_twice_merged_safe.c-1_000.smt2 | PROVED | PROVED | 21 | 16 | 0 | 11 | 6.407 | 6.263 |
| eldarica-misc/LIA/llreve/upcount_merged_safe.c-1_000.smt2 | PROVED | PROVED | 286 | 281 | 35 | 142 | 6.743 | 6.212 |
| eldarica-misc/LIA/reve/003-horn_000.smt2 | PROVED | PROVED | 185 | 182 | 0 | 175 | 4.255 | 3.339 |
| eldarica-misc/LIA/reve/003b-horn_000.smt2 | PROVED | PROVED | 214 | 211 | 0 | 204 | 3.137 | 2.969 |
| eldarica-misc/LIA/reve/011-horn_000.smt2 | PROVED | PROVED | 236 | 224 | 204 | 98 | 5.837 | 4.980 |
| eldarica-misc/LIA/reve/016b-horn_000.smt2 | PROVED | PROVED | 45 | 42 | 0 | 18 | 2.588 | 4.411 |
| eldarica-misc/LIA/reve/018-horn_000.smt2 | PROVED | PROVED | 133 | 125 | 127 | 66 | 5.147 | 4.684 |
| eldarica-misc/LIA/reve/018b-horn_000.smt2 | PROVED | PROVED | 196 | 188 | 171 | 110 | 5.373 | 4.549 |
| extra-small-lia/half_true_modif_m_000.smt2 | TIMEOUT | PROVED | 1222 | 1217 | 606 | 497 | 10.000 | 6.724 |
| extra-small-lia/s_disj_ite_05_000.smt2 | PROVED | PROVED | 112 | 109 | 0 | 55 | 3.272 | 3.179 |
| extra-small-lia/s_multipl_07_000.smt2 | PROVED | PROVED | 110 | 105 | 16 | 56 | 4.292 | 4.515 |
| extra-small-lia/s_multipl_12_000.smt2 | PROVED | PROVED | 107 | 100 | 20 | 49 | 5.401 | 4.920 |
| extra-small-lia/s_multipl_13_000.smt2 | PROVED | PROVED | 143 | 136 | 33 | 68 | 4.390 | 4.499 |
| extra-small-lia/s_multipl_14_000.smt2 | TIMEOUT | PROVED | 853 | 844 | 299 | 390 | 10.000 | 6.470 |
| extra-small-lia/s_multipl_15_000.smt2 | PROVED | PROVED | 106 | 101 | 20 | 54 | 4.525 | 4.465 |
| extra-small-lia/s_multipl_16_000.smt2 | PROVED | PROVED | 134 | 129 | 33 | 67 | 4.654 | 4.976 |
| extra-small-lia/s_multipl_24_000.smt2 | PROVED | PROVED | 214 | 209 | 34 | 102 | 4.996 | 4.912 |
| extra-small-lia/s_mutants_16_m_000.smt2 | PROVED | PROVED | 752 | 747 | 188 | 334 | 4.009 | 3.435 |
| hcai-bench/arrays_orig/array_fill1_abstracted_000.smt2 | PROVED | PROVED | 62 | 59 | 0 | 42 | 6.526 | 6.045 |
| hcai-bench/svcomp/O3/O3_Addition01_true-unreach-call_true-no-overflow_true-termination_000.smt2 | PROVED | PROVED | 6 | 2 | 0 | 2 | 2.160 | 6.346 |
| hcai-bench/svcomp/O3/O3_Addition03_true-unreach-call_true-no-overflow_true-termination_000.smt2 | PROVED | PROVED | 6 | 2 | 0 | 2 | 6.178 | 6.126 |
| hcai-bench/svcomp/O3/O3_sum01_true-unreach-call_true-termination_000.smt2 | PROVED | PROVED | 41 | 37 | 0 | 23 | 4.956 | 4.876 |
| llreve-bench/muz/loop__barthe_000.smt2 | PROVED | PROVED | 25 | 22 | 0 | 11 | 4.107 | 4.405 |
| llreve-bench/muz/loop__fib_000.smt2 | PROVED | PROVED | 61 | 58 | 0 | 32 | 4.007 | 4.208 |
| llreve-bench/smt2/clausified/loop__barthe_000.smt2 | PROVED | PROVED | 36 | 33 | 0 | 21 | 4.697 | 3.956 |
| llreve-bench/smt2/clausified/loop__fib_000.smt2 | PROVED | PROVED | 168 | 165 | 0 | 84 | 5.233 | 4.922 |
| rust-horn/bmc-2-test-bmc-2-safe_000.smt2 | PROVED | PROVED | 19 | 16 | 0 | 9 | 6.553 | 4.487 |
| rust-horn/simple-1-01_unsat_000.smt2 | PROVED | PROVED | 59 | 56 | 0 | 33 | 5.082 | 4.897 |

复用求解器仍执行 Z3 检查。免查表示条件与已证无解的边相同。进程超时后可能没有内部统计，缺失记录不能当作没有查询。

### 相同结论但获证或检错阶段不同

| 程序 | E4 阶段 | E5 阶段 | E4 墙钟 ms | E5 墙钟 ms |
| --- | --- | --- | ---: | ---: |
| eldarica-misc/LIA/reve/016b-horn_000.smt2 | retry | masks | 2587.965 | 4411.469 |
| hcai-bench/svcomp/O3/O3_Addition01_true-unreach-call_true-no-overflow_true-termination_000.smt2 | ice | masks | 2160.296 | 6345.801 |
| eldarica-misc/LIA/reve/015-horn_000.smt2 | local-or | backward | 6241.336 | 4940.936 |

## 七个预选波动程序

| 程序 | E4 主测 | E5 主测 | E4 复测解决 | E5 复测解决 | 仅 E4 | 仅 E5 | E4 中位 s | E5 中位 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| hola/03 | PROVED | PROVED | 10/10 | 10/10 | 0 | 0 | 6.555 | 4.482 |
| hola/21 | PROVED | PROVED | 10/10 | 8/10 | 2 | 0 | 5.694 | 6.346 |
| hola/31 | PROVED | TIMEOUT | 8/10 | 3/10 | 5 | 0 | 7.536 | 10.000 |
| llreve/upcount | PROVED | PROVED | 10/10 | 10/10 | 0 | 0 | 6.856 | 6.303 |
| reve/011 | PROVED | PROVED | 10/10 | 10/10 | 0 | 0 | 5.783 | 5.191 |
| vmt-chc-benchmarks/netbsd_loop_int | TIMEOUT | PROVED | 10/10 | 10/10 | 0 | 0 | 5.532 | 5.375 |
| vmt-chc-benchmarks/nest-len | PROVED | PROVED | 10/10 | 10/10 | 0 | 0 | 5.724 | 5.673 |

## 主测或历史判定发生变化的程序

重点程序额外跑 10 对。其他任一版判定与上轮 E4 不同的程序额外跑 3 对。复测不覆盖主测的丢失。

| 程序 | 上轮 E4 | E4 | E5 | E4 复测解决 | E5 复测解决 | E4 主测阶段 | E5 主测阶段 |
| --- | --- | --- | --- | ---: | ---: | --- | --- |
| eldarica-misc/LIA/HOLA/31.c_000.smt2 | PROVED | PROVED | TIMEOUT | 8/10 | 3/10 | masks | — |
| vmt-chc-benchmarks/ctigar/NetBSD_loop_int.c_000.smt2 | PROVED | TIMEOUT | PROVED | 10/10 | 10/10 | — | contexts |
| eldarica-misc/BV/qarmc/rsolv_000.smt2 | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 | — | — |
| eldarica-misc/LIA/HOLA/34.c_000.smt2 | TIMEOUT | PROVED | PROVED | 0/3 | 3/3 | local-or | local-or |
| eldarica-misc/LIA/llreve/break_merged_safe.c-1_000.smt2 | TIMEOUT | TIMEOUT | PROVED | 0/3 | 2/3 | — | local-or |
| eldarica-misc/LIA/llreve/break_safe.c-1_000.smt2 | TIMEOUT | TIMEOUT | PROVED | 0/3 | 1/3 | — | local-or |
| extra-small-lia/half_true_modif_m_000.smt2 | TIMEOUT | TIMEOUT | PROVED | 1/3 | 2/3 | — | local-or |
| extra-small-lia/s_multipl_14_000.smt2 | TIMEOUT | TIMEOUT | PROVED | 0/3 | 1/3 | — | local-or |

## HOLA/31 配对复测

[普通](hola-slots.csv) · [高负载](hola-loaded.csv) · [低负载](hola-light.csv) · [统计](targeted.csv)

混合复测中同时运行其他重点程序。专项在各槽位同时跑同一程序，第二批对调版本。分段计时单列。超时按 10 s 计入均值和中位数。

| 组 | E4 获证 | E5 获证 | 双方获证 | 仅 E4 | 仅 E5 | 双方未决 | E4 平均 s | E5 平均 s | E4 中位 s | E5 中位 s | E4 成功中位 s | E5 成功中位 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 槽混合 | 8/10 | 3/10 | 3 | 5 | 0 | 2 | 7.910 | 8.782 | 7.536 | 10.000 | 7.447 | 6.124 |
| 8 槽专项 | 24/32 | 16/32 | 13 | 11 | 3 | 5 | 8.283 | 8.341 | 7.862 | 9.285 | 7.611 | 6.585 |
| 16 槽专项 | 21/64 | 34/64 | 13 | 8 | 21 | 22 | 9.405 | 8.602 | 10.000 | 8.808 | 8.161 | 7.556 |
| 4 槽低负载 | 9/16 | 5/16 | 2 | 7 | 3 | 4 | 8.301 | 8.656 | 7.462 | 10.000 | 7.129 | 5.567 |
| 8 槽分段计时 | 27/32 | 11/32 | 8 | 19 | 3 | 2 | 7.601 | 8.653 | 7.267 | 10.000 | 7.100 | 6.049 |

同槽配对控制 CPU 的差异。不同进程的约束查询可能给出不同反例，成功样本的中位数受成功集合变化影响。

| 组 | E4 平均 CPU s | E5 平均 CPU s | E5 平均墙钟变化 |
| --- | ---: | ---: | ---: |
| 8 槽混合 | 7.702 | 8.543 | +11.03% |
| 8 槽专项 | 7.968 | 8.023 | +0.70% |
| 16 槽专项 | 9.017 | 8.238 | -8.53% |
| 4 槽低负载 | 8.009 | 8.357 | +4.28% |
| 8 槽分段计时 | 7.327 | 8.353 | +13.85% |

### 各批次获证次数

每个单元格为该批 E4 / E5 的获证次数。每版每批运行次数等于槽数，同批内有两种先后顺序。批次间的负载和搜索路径都可能变化。

| 组 | 第 1 批 | 第 2 批 | 第 3 批 | 第 4 批 |
| --- | ---: | ---: | ---: | ---: |
| 8 槽专项 | 6 / 2 | 5 / 7 | 5 / 4 | 8 / 3 |
| 16 槽专项 | 4 / 10 | 3 / 6 | 6 / 8 | 8 / 10 |
| 4 槽低负载 | 2 / 2 | 2 / 2 | 2 / 1 | 3 / 0 |
| 8 槽分段计时 | 8 / 1 | 7 / 3 | 6 / 5 | 6 / 2 |

## HOLA/31 位置学习的分段计时

[阶段明细](hola.csv) · [逐轮日志](hola.jsonl) · [配置](probe.json)

另起一批进程，两版使用相同的分段计时探针。维持各自原始搜索、预算和验证流程。阶段按单次运行累加后取中位数，单位为 ms。未进入的阶段不计入对应中位数。

| 阶段 | E4 | E5 |
| --- | ---: | ---: |
| 反向推理 | 1430.59 | 1431.61 |
| 掩码初始化 | 178.22 | 177.59 |
| 学习合计 | 2369.34 | 3941.91 |
| 其中掩码选择与解码 | 567.99 | 641.88 |
| 其中局部析取选择 | 0.00 | 2298.26 |
| 其中反例查询 | 1608.71 | 541.59 |
| 其中样本更新 | 166.23 | 229.55 |
| 证书还原与核验 | 219.70 | 232.93 |
| 后续原始规则核验 | 98.84 | 100.96 |
| 位置阶段合计 | 4354.82 | 5643.81 |

掩码选择与解码包含选择位集、解码和构造候选。局部析取选择列对未切换的运行按 0 计。首个切换轮次可能调用两个选择器。

| 版本 | 路径 | 获证 | 学习轮数中位 | 掩码选择中位 ms | 局部选择中位 ms | 反例查询中位 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 冻结 E4 | 仅掩码 | 27/27 | 272.00 | 558.64 | 0.00 | 1593.44 |
| 冻结 E4 | 转入局部析取 | 0/5 | 357.00 | 621.64 | 1037.26 | 2064.28 |
| 冻结 E4 | 未决原因 | insufficient time × 5 | — | — | — | — |
| 增量反例查询 E5 | 仅掩码 | 11/11 | 269.00 | 576.10 | 0.00 | 414.91 |
| 增量反例查询 E5 | 转入局部析取 | 0/21 | 428.00 | 645.16 | 2481.61 | 577.27 |
| 增量反例查询 E5 | 未决原因 | insufficient time × 17、round cap × 4 | — | — | — | — |

### 反例查询开销

| 版本 | 调用轮数中位 | 每轮耗时中位 ms | 每次运行累计中位 ms | 获证路径中位 ms | 未决路径中位 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| 冻结 E4 | 281.50 | 5.95 | 1608.71 | 1593.44 | 2064.28 |
| 增量反例查询 E5 | 411.50 | 1.32 | 541.59 | 414.91 | 577.27 |

每轮耗时先计算每次运行中所有反例查询轮的平均时间，再取中位数。一次调用可依次检查多条边。

E5 共向 Z3 提交 23248 次学习阶段的边查询，其中 23056 次复用已有求解器，另有 1964 次命中已验证的约束而免于查询。最终证书核验始终从原始规则重新开始。

## 固定候选序列上的查询对照

[逐轮结果](obligations.csv) · [归档公式和模型](history.json.gz)

另取两条 HOLA/31 学习历史，每条分别运行 E4 的逐次新建、持久化 QF_LIA 求解器与完整 E5。中间组保留后继公式的替换缓存，每轮清空已证无解的记录。各轮轮换顺序，只计反例查询和模型提取。逐轮核对首条不满足的边，并重新代入全部见证取值。同一条边可能有多个合法模型。

| 历史 | 匹配轮数 | E4 检查 | 持久化检查 | E5 检查 | E4 ms | 持久化 ms | E5 ms | 加速比 | 两版反例取值不同 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 冻结 E4 | 376/376 | 889 | 889 | 711 | 1863.17 | 519.44 | 438.25 | 4.25× | 282 |
| 增量反例查询 E5 | 512/512 | 1006 | 1006 | 938 | 2295.78 | 644.47 | 592.32 | 3.88× | 390 |

两条历史是主测外的独立采集。离线重放固定了候选序列，只衡量查询环节，不能预测将不同的反例反馈给 ICE 后的总轮数。
