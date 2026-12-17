# CHC-COMP 2026 LIA-Lin 开发集的布尔守卫算术析取与方向排序

冻结 B 本轮证明 327 项。D 证明 365 项，新增 41、丢失 3、净变化 +38。错误检出新增 0、丢失 0。累计耗时相对同批 B 变化 -4.89%。

[逐程序对照](comparison.csv) · [B 复跑](arithmetic-or.csv) · [C](guarded-or.csv) · [D](ranked-or.csv) · [回退与排序消融复测](checks.csv) · [此前归档](../disjunctions/RESULTS.md)

主对照为 `de2ebdd` 中的 `arithmetic-or`。三轮使用相同的 805 项去重开发集，按输入摘要排序，14 个并行槽，每项独立进程、10 秒、1 GiB。只传入匿名程序与算法配置。历史结果和程序族标签仅用于事后配对。最终留出集未运行。

C 在单关系布尔混合程序上，优先尝试布尔守卫下的一元整数界和两个整数界的析取，必要时重试无守卫版本。D 按跨步使用、蕴含反例中的变化和正负样本的分离效果排序，并为单次使用的变量单独保留等式名额。新阶段使用 B 原有追加搜索预算的 45%，上限 1.8 秒。若失败，剩余时间仍留给 B 和末段证伪。

## 总体结果

| 方法 | 证明 | 错误检出 | 已判定 | 解决率 | 超时 | 内存不足 | 其他未定 | 累计秒 | 每项均值 ms | PAR-2 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| B 归档 | 328 | 263 | 591 | 73.42% | 214 | 0 | 0 | 2831.72 | 3517.7 | 6176.1 |
| B 复跑 | 327 | 263 | 590 | 73.29% | 215 | 0 | 0 | 2848.11 | 3538.0 | 6208.8 |
| C 守卫析取 | 363 | 263 | 626 | 77.76% | 179 | 0 | 0 | 2602.63 | 3233.1 | 5456.7 |
| D 反例排序 | 365 | 263 | 628 | 78.01% | 177 | 0 | 0 | 2708.80 | 3365.0 | 5563.7 |

累计秒是各程序进程墙钟耗时之和，含启动、导入、搜索和原始规则重放。超时计 10 秒，提前退出按实际耗时。PAR-2 对未判定项统一计 20 秒。

## 逐项收益与回退

| 对照 → 新配置 | 保留证明 | 新增证明 | 丢失证明 | 保留错误检出 | 新增检出 | 丢失检出 | 耗时变化 |
|---|---:|---:|---:|---:|---:|---:|---:|
| B 归档 → B 复跑 | 326 | 1 | 2 | 263 | 0 | 0 | +0.58% |
| B 归档 → C 守卫析取 | 327 | 36 | 1 | 263 | 0 | 0 | -8.09% |
| B 归档 → D 反例排序 | 325 | 40 | 3 | 263 | 0 | 0 | -4.34% |
| B 复跑 → C 守卫析取 | 326 | 37 | 1 | 263 | 0 | 0 | -8.62% |
| B 复跑 → D 反例排序 | 324 | 41 | 3 | 263 | 0 | 0 | -4.89% |
| C 守卫析取 → D 反例排序 | 360 | 5 | 3 | 263 | 0 | 0 | +4.08% |

## 预先确定的 35 个差集程序

按 B 归档仍未证明、历史外部基线已证明的两个程序族确定名单。其余同族输入仅计入开发集总表。

| 程序族 | 项数 | B 证明 | C 证明 | D 证明 | D 相对 C 新增 | D 相对 C 丢失 | 仅结构排序证明 |
|---|---:|---:|---:|---:|---:|---:|---:|
| DRAGON | 18 | 0 | 16 | 18 | 2 | 0 | 18 |
| FIREFLY | 17 | 0 | 17 | 17 | 0 | 0 | 17 |
| 合计 | 35 | 0 | 33 | 35 | 2 | 0 | 35 |

仅结构排序沿用 D 的两个变量池，在方向排序时屏蔽首轮 ICE 的反例。这组补充实验并行度较低，只用于判断覆盖面，无法把 C 到 D 的全部变化归因于历史反例。

| 方法 | 35 项累计秒 | 中位 ms | 获证项查询中位数 | 获证项最大 ms | 其余 770 项累计秒 |
|---|---:|---:|---:|---:|---:|
| B 复跑 | 350.00 | 10000.0 | — | — | 2498.11 |
| C 守卫析取 | 136.84 | 3563.0 | 238 | 4176.6 | 2465.79 |
| D 反例排序 | 130.56 | 3595.6 | 230 | 5337.9 | 2578.24 |

| 程序集合 | 数量 | B 归档证明 | B 复跑证明 | C 证明 | D 证明 | 相对复跑新增 | 丢失 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 多关系 | 201 | 94 | 93 | 95 | 93 | 2 | 2 |
| 单关系纯整数 | 62 | 43 | 43 | 43 | 43 | 0 | 0 |
| 单关系含布尔 | 542 | 191 | 191 | 225 | 229 | 39 | 1 |
| 历史差集中 B 归档仍未证明 | 128 | 0 | 1 | 36 | 38 | 38 | 1 |
| 其中多关系 | 29 | 0 | 1 | 1 | 1 | 1 | 1 |
| 其中单关系纯整数 | 11 | 0 | 0 | 0 | 0 | 0 | 0 |
| 其中单关系含布尔 | 88 | 0 | 0 | 35 | 37 | 37 | 0 |

后四行按 B 归档未覆盖的 Spacer 或 Golem 证明差集统计，不与前三行相加。

## 重新计算相对 Spacer 或 Golem 的漏证

固定外部基线的历史判定，对各版本重新计算差集，包含后来丢失的证明。

| 版本 | 单关系布尔混合 | 多关系 | 单关系纯整数 | 合计 |
|---|---:|---:|---:|---:|
| B 归档 | 88 | 29 | 11 | 128 |
| B 复跑 | 88 | 30 | 11 | 129 |
| C 守卫析取 | 54 | 28 | 11 | 93 |
| D 反例排序 | 52 | 30 | 11 | 93 |

## 相同成功集合的开销

| 方法 | 共同证明数 | 证明累计秒 | 中位 ms | 证明查询数 | 共同检出数 | 检出累计秒 | 中位 ms | 检出查询数 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B 复跑 | 324 | 485.59 | 996.1 | 27683 | 263 | 195.22 | 643.1 | 2053 |
| C 守卫析取 | 324 | 482.21 | 942.1 | 27794 | 263 | 189.90 | 655.6 | 2111 |
| D 反例排序 | 324 | 545.73 | 1105.4 | 27990 | 263 | 236.45 | 665.9 | 2326 |

只对三轮都成功的程序比较查询次数。计数包括求解阶段显式的 SMT 检查，不包含量词消去内部操作、位运算、前端等价检查和最终证书重放。超时输入通常没有完整查询记录。

| 集合 | 版本 | 导入累计秒 | 阶段与查询数均相同的项数 | 这些项端到端累计秒 |
|---|---|---:|---:|---:|
| 共同证明 | B 复跑 | 118.15 | 215 | 169.76 |
| 共同证明 | C 守卫析取 | 116.24 | 215 | 166.43 |
| 共同证明 | D 反例排序 | 144.38 | 215 | 196.16 |
| 共同检出 | B 复跑 | 105.10 | 262 | 186.31 |
| 共同检出 | C 守卫析取 | 103.33 | 262 | 180.89 |
| 共同检出 | D 反例排序 | 132.78 | 262 | 227.33 |

导入耗时发生在运行搜索前，计入端到端耗时。相同的阶段和查询数仍可能对应不同的公式。主测每个配置一轮，耗时差异可能包含调度和机器负载的影响。

## D 与同批 B 的耗时分解

| 按最终判定分组 | 项数 | B 累计秒 | D 累计秒 | 差值秒 |
|---|---:|---:|---:|---:|
| 共同证明 | 324 | 485.59 | 545.73 | +60.15 |
| 共同检出 | 263 | 195.22 | 236.45 | +41.23 |
| 新增判定 | 41 | 410.00 | 156.62 | -253.38 |
| 丢失判定 | 3 | 17.30 | 30.00 | +12.70 |
| 两轮均未判定 | 174 | 1740.00 | 1740.00 | +0.00 |

差值按 D 减去 B 计算。计时包含首轮 ICE，负数表示这组程序总耗时减少。各组均使用相同的输入配对，两轮均超时的程序按同样的 10 秒计费。

## 证明来源与子句删除

| 方法 | 新阶段获证 | 其中相对 B 新增 | 其中目标内新增 | 其他阶段新增 |
|---|---:|---:|---:|---:|
| C 守卫析取 | 36 | 35 | 33 | 2 |
| D 反例排序 | 41 | 39 | 35 | 2 |

[删除重放](clauses.csv)只针对新阶段所产证书。按类别删除全部对应合取项，保留其余子句后，用冻结 B 核验原始 CHC。失败说明当前证书依赖此类子句，其他形态的证明仍可能存在。

| 35 项内 | 子句类型 | 含此类证书 | 删除后仍通过 | 初始失败 | 归纳失败 | 安全失败 | 未定 |
|---|---|---:|---:|---:|---:|---:|---:|
| C 守卫析取 | 守卫下的二元析取 | 32 | 0 | 0 | 32 | 0 | 0 |
| C 守卫析取 | 无守卫二元析取 | 1 | 0 | 0 | 1 | 0 | 0 |
| C 守卫析取 | 变量等式 | 6 | 6 | 0 | 0 | 0 | 0 |
| D 反例排序 | 守卫下的二元析取 | 34 | 0 | 0 | 34 | 0 | 0 |
| D 反例排序 | 无守卫二元析取 | 1 | 0 | 0 | 1 | 0 | 0 |
| D 反例排序 | 变量等式 | 8 | 6 | 0 | 2 | 0 | 0 |

## 回退复测

取 B 归档或复跑已判定而 C 或 D 未判定，以及 C 已判定而 D 未判定的并集。各版本再跑 3 次，最多 4 项并行。表内为复现次数，补充判定不替换主表。

| 程序 | B 归档 | B 复跑 | C | D | B 复现 | C 复现 | D 复现 |
|---|---|---|---|---|---:|---:|---:|
| `vmt-chc-benchmarks/lustre/durationThm_1_e3_389_e7_358_000.smt2` | PROVED | PROVED | TIMEOUT | TIMEOUT | 3 | 0 | 3 |
| `eldarica-misc/LIA/reve/015-horn_000.smt2` | PROVED | TIMEOUT | PROVED | TIMEOUT | 0 | 0 | 0 |
| `eldarica-misc/LIA/HOLA/13.c_000.smt2` | TIMEOUT | PROVED | PROVED | TIMEOUT | 1 | 1 | 0 |
| `eldarica-misc/LIA/HOLA/45.c_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | 3 | 3 | 3 |

## 目标和其他判定变化逐项对照

| 输入 | B 归档 | B 复跑 | C | D | C 阶段 | D 阶段 | 仅结构排序 | D 耗时 ms |
|---|---|---|---|---|---|---|---|---:|
| `vmt-chc-benchmarks/lustre/DRAGON_12_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3938.952 |
| `vmt-chc-benchmarks/lustre/DRAGON_12_e2_1618_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 5130.191 |
| `vmt-chc-benchmarks/lustre/DRAGON_12_e2_1618_e2_138_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 5337.887 |
| `vmt-chc-benchmarks/lustre/DRAGON_12_e2_1618_e3_2012_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 4002.853 |
| `vmt-chc-benchmarks/lustre/DRAGON_13_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3417.715 |
| `vmt-chc-benchmarks/lustre/DRAGON_13_e3_1418_e3_2761_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 4048.067 |
| `vmt-chc-benchmarks/lustre/DRAGON_4_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3377.173 |
| `vmt-chc-benchmarks/lustre/DRAGON_4_e1_4312_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3897.639 |
| `vmt-chc-benchmarks/lustre/DRAGON_4_e2_2799_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3850.331 |
| `vmt-chc-benchmarks/lustre/DRAGON_4_e2_2799_e2_2251_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3401.986 |
| `vmt-chc-benchmarks/lustre/DRAGON_4_e2_2799_e3_1915_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 4337.231 |
| `vmt-chc-benchmarks/lustre/DRAGON_4_e3_1540_e1_5048_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3472.877 |
| `vmt-chc-benchmarks/lustre/DRAGON_4_e3_4133_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 4105.186 |
| `vmt-chc-benchmarks/lustre/DRAGON_5_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3347.65 |
| `vmt-chc-benchmarks/lustre/DRAGON_5_e1_1835_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 4006.029 |
| `vmt-chc-benchmarks/lustre/DRAGON_5_e2_3018_e2_936_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3305.48 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e2_5774_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | focus | PROVED | 4827.933 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e3_1543_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | focus | PROVED | 4357.104 |
| `vmt-chc-benchmarks/lustre/FIREFLY_11_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3637.967 |
| `vmt-chc-benchmarks/lustre/FIREFLY_11_e1_3457_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3800.337 |
| `vmt-chc-benchmarks/lustre/FIREFLY_11_e3_2076_e1_1270_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3487.928 |
| `vmt-chc-benchmarks/lustre/FIREFLY_6_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3108.994 |
| `vmt-chc-benchmarks/lustre/FIREFLY_6_e2_3302_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3293.679 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_1a_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 2822.109 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_1a_e2_284_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3678.065 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_1a_e2_284_e2_2755_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3486.938 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_1a_e2_284_e3_3091_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3046.02 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_1a_e7_3042_e3_1213_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 2854.557 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_2_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3372.223 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_3_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 4264.19 |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_3_e1_2217_e3_1200_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 2947.427 |
| `vmt-chc-benchmarks/lustre/FIREFLY_rt_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 4007.193 |
| `vmt-chc-benchmarks/lustre/FIREFLY_rt_e3_1770_e2_637_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3468.543 |
| `vmt-chc-benchmarks/lustre/FIREFLY_u1_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3525.192 |
| `vmt-chc-benchmarks/lustre/FIREFLY_u1_e2_3403_e2_957_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | PROVED | 3595.575 |
| `eldarica-misc/LIA/HOLA/13.c_000.smt2` | TIMEOUT | PROVED | PROVED | TIMEOUT | backward | — | — | 10000 |
| `eldarica-misc/LIA/HOLA/22.c_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | backward | backward | — | 3918.659 |
| `eldarica-misc/LIA/HOLA/45.c_000.smt2` | PROVED | PROVED | PROVED | TIMEOUT | backward | — | — | 10000 |
| `eldarica-misc/LIA/reve/015-horn_000.smt2` | PROVED | TIMEOUT | PROVED | TIMEOUT | backward | — | — | 10000 |
| `eldarica-misc/LIA/reve/018b-horn_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | masks | — | 6323.137 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | focus | — | 4243.101 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e1_6463_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | focus | — | 4692.541 |
| `vmt-chc-benchmarks/lustre/ILLINOIS_a1_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | — | 3331.32 |
| `vmt-chc-benchmarks/lustre/ILLINOIS_r4a_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | focus | focus | — | 3553.454 |
| `vmt-chc-benchmarks/lustre/durationThm_1_e3_389_e7_358_000.smt2` | PROVED | PROVED | TIMEOUT | TIMEOUT | — | — | — | 10000 |

focus 表示新增的单关系搜索。正式与补充实验的证明和路径均由冻结 B 在原始规则上重放。
