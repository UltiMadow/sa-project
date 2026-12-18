# CHC-COMP 2026 LIA-Lin 开发集 · 共享额外预算

[逐程序对照](comparison.csv) · [原始证据](runs.csv) · [稳定性复测](checks.csv) · [阶段计时](stages.csv) · [环境与指纹](settings.json)

主对照为冻结 A（`c9f41ef`）。F 在冻结 B（`1e9e8fe`）上采用 A 的 `relation-cert` 策略，B 使用同一份代码的 `prefix-budget`，C 为 `shared-budget`。805 个开发输入按摘要排序并轮换四版顺序，共享 8 个并发槽。每次独立进程，10 秒、1 GiB，启动、导入、搜索和最终核验均计时。未运行最终留出集。

## 开发集主测

| 版本 | 证明 | 检错 | 解决 | 解决率 | 超时 | 其他未决 | 外部差集 | 累计秒 | 平均 ms | PAR-2 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 上轮 A | 411 | 263 | 674 | 83.73% | 131 | 0 | 52 | 2159.98 | 2683.2 | 4310.5 |
| A 主对照 | 411 | 263 | 674 | 83.73% | 131 | 0 | 51 | 2154.17 | 2676.0 | 4303.3 |
| F 仅前端 | 410 | 263 | 673 | 83.60% | 132 | 0 | 52 | 2127.58 | 2643.0 | 4282.7 |
| B 前缀预算 | 413 | 263 | 676 | 83.98% | 129 | 0 | 50 | 2155.66 | 2677.8 | 4280.3 |
| C 共享预算 | 413 | 263 | 676 | 83.98% | 129 | 0 | 50 | 2117.16 | 2630.0 | 4232.5 |

外部差集指归档 Spacer 或 Golem 能证明、本版未证明的程序。累计秒为各任务端到端墙钟之和。PAR-2 对每个未解决程序计 20 秒。

以程序摘要逐个核对。上轮 A 只用于检查历史结论，耗时优先看同批比较。

| 比较 | 保留证明 | 新增证明 | 丢失证明 | 保留检错 | 新增检错 | 丢失检错 | 累计秒变化 | 变化率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A 主对照 → C 共享预算 | 410 | 3 | 1 | 263 | 0 | 0 | -37.00 | -1.72% |
| F 仅前端 → C 共享预算 | 409 | 4 | 1 | 263 | 0 | 0 | -10.42 | -0.49% |
| B 前缀预算 → C 共享预算 | 412 | 1 | 1 | 263 | 0 | 0 | -38.50 | -1.79% |
| A 主对照 → F 仅前端 | 410 | 0 | 1 | 263 | 0 | 0 | -26.59 | -1.23% |
| A 主对照 → B 前缀预算 | 411 | 2 | 0 | 263 | 0 | 0 | +1.49 | +0.07% |
| 上轮 A → A 主对照 | 410 | 1 | 1 | 263 | 0 | 0 | -5.82 | -0.27% |
| 上轮 A → C 共享预算 | 411 | 2 | 0 | 263 | 0 | 0 | -42.82 | -1.98% |

## 五个固定目标

由[早先的证书诊断](../reserve-gap/RESULTS.md)确定，执行时只提供原程序。显示主测获证秒数或未获证的状态，复测栏为三次额外运行的获证次数。

| 程序 | A 主测 | F 主测 | B 主测 | C 主测 | A 复测 | F 复测 | B 复测 | C 复测 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `eldarica-misc/LIA/HOLA/42.c_000.smt2` | 3.750 | 3.616 | 3.852 | 3.471 | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/bmc-1-test-bmc-1-safe_000.smt2` | 3.143 | 3.087 | 3.134 | 3.068 | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/bmc-2-test-bmc-2-safe_000.smt2` | 4.283 | 4.272 | 4.245 | 4.291 | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-safe_000.smt2` | 3.473 | 3.429 | 3.421 | 3.423 | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/simple-1-01_unsat_000.smt2` | 4.461 | 4.480 | 4.456 | 4.467 | 3/3 | 3/3 | 3/3 | 3/3 |

## 按程序结构比较

| 结构 | 项数 | A 证明 | F 证明 | B 证明 | C 证明 | A 检错 | F 检错 | B 检错 | C 检错 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 多关系 | 201 | 107 | 106 | 109 | 110 | 58 | 58 | 58 | 58 |
| 单关系布尔混合 | 542 | 259 | 259 | 259 | 258 | 201 | 201 | 201 | 201 |
| 单关系纯整数 | 62 | 45 | 45 | 45 | 45 | 4 | 4 | 4 | 4 |

## 四版共同解决的程序

固定同批四版均有结论的 672 项。导入含 CHC 等价性检查，ICE 统计不含交错探测。P90 取向上取整的第 90 百分位。查询计数来自求解器，不含离线重放。

| 版本 | 总秒 | 中位 ms | P90 ms | 导入秒 | 扣除导入后秒 | ICE 秒 | 查询数 | 轮数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A 主对照 | 832.30 | 623.8 | 3417.4 | 193.24 | 639.07 | 441.75 | 63770 | 28476 |
| F 仅前端 | 801.81 | 559.0 | 3329.1 | 161.66 | 640.15 | 443.07 | 63883 | 28653 |
| B 前缀预算 | 837.42 | 565.3 | 3603.9 | 162.23 | 675.19 | 442.08 | 63783 | 28424 |
| C 共享预算 | 799.53 | 561.7 | 3328.5 | 161.55 | 637.97 | 439.23 | 63477 | 28422 |

固定按 A 得出结论的阶段分组，表中为四版在对应组的累计墙钟秒数。

| A 阶段 | 程序数 | A 秒 | F 秒 | B 秒 | C 秒 | C − A 秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| early-bmc | 263 | 137.01 | 124.10 | 124.37 | 124.76 | -12.25 |
| ice | 273 | 202.83 | 191.51 | 209.88 | 192.02 | -10.81 |
| location | 54 | 227.58 | 223.68 | 224.73 | 220.66 | -6.93 |
| pairs | 79 | 256.76 | 254.41 | 270.22 | 253.90 | -2.86 |
| retry | 3 | 8.13 | 8.11 | 8.22 | 8.20 | +0.06 |

## 稳定性

预先纳入[上一轮](../prefix-budget/RESULTS.md)全部 44 个复测程序，再加入四版和历史 A 判定有差异的输入，共 46 项。每种方法每个输入另跑 3 次，共用 8 个槽，保持单项限额，轮换提交次序。复测不回填主测。选中的输入更容易波动，成功率不能外推为整个开发集的解决率。

| 范围 | 版本 | 项数 | 三次成功 | 时成时败 | 全部未决 | 成功次数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 全部复测 | A 主对照 | 46 | 42 | 3 | 1 | 131/138 |
| 全部复测 | F 仅前端 | 46 | 40 | 5 | 1 | 128/138 |
| 全部复测 | B 前缀预算 | 46 | 42 | 4 | 0 | 132/138 |
| 全部复测 | C 共享预算 | 46 | 41 | 3 | 2 | 127/138 |
| 原固定子集 | A 主对照 | 44 | 41 | 3 | 0 | 128/132 |
| 原固定子集 | F 仅前端 | 44 | 40 | 4 | 0 | 127/132 |
| 原固定子集 | B 前缀预算 | 44 | 42 | 2 | 0 | 129/132 |
| 原固定子集 | C 共享预算 | 44 | 41 | 3 | 0 | 127/132 |
| 目标 | A 主对照 | 5 | 5 | 0 | 0 | 15/15 |
| 目标 | F 仅前端 | 5 | 5 | 0 | 0 | 15/15 |
| 目标 | B 前缀预算 | 5 | 5 | 0 | 0 | 15/15 |
| 目标 | C 共享预算 | 5 | 5 | 0 | 0 | 15/15 |
| 除目标外 | A 主对照 | 41 | 37 | 3 | 1 | 116/123 |
| 除目标外 | F 仅前端 | 41 | 35 | 5 | 1 | 113/123 |
| 除目标外 | B 前缀预算 | 41 | 37 | 4 | 0 | 117/123 |
| 除目标外 | C 共享预算 | 41 | 36 | 3 | 2 | 112/123 |

四版三轮均解决的 39 项用于比较耗时波动。先对每个程序计算三轮最大耗时减最小耗时，再对这些极差求中位数和 P90。相对极差以各程序的三轮耗时中位数为分母。

| 版本 | 各项中位耗时之和（秒） | 极差中位 ms | 极差 P90 ms | 相对极差中位数 |
| --- | ---: | ---: | ---: | ---: |
| A 主对照 | 144.32 | 77.6 | 306.6 | 2.19% |
| F 仅前端 | 141.28 | 95.0 | 242.9 | 2.61% |
| B 前缀预算 | 144.53 | 100.8 | 520.4 | 3.35% |
| C 共享预算 | 140.77 | 72.8 | 396.4 | 2.62% |

### 复测明细

状态按上轮 A、本轮 A、F、B、C 的顺序排列。复测栏为额外运行的成功次数。

| 程序 | 上轮 A | A 主对照 | F 仅前端 | B 前缀预算 | C 共享预算 | A 复测 | F 复测 | B 复测 | C 复测 |
| --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| `eldarica-misc/BV/qarmc/rsolv_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/03.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | 0/3 | 0/3 | 1/3 | 0/3 |
| `eldarica-misc/LIA/HOLA/07.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/21.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | PROVED | 3/3 | 1/3 | 2/3 | 0/3 |
| `eldarica-misc/LIA/HOLA/26.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/31.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 1/3 | 1/3 | 1/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/41.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/42.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/45.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/llreve/digits10_inl_safe.c-1_000.smt2` | VIOLATED | VIOLATED | VIOLATED | VIOLATED | VIOLATED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/llreve/upcount_merged_safe.c-1_000.smt2` | PROVED | TIMEOUT | TIMEOUT | PROVED | PROVED | 3/3 | 2/3 | 3/3 | 1/3 |
| `eldarica-misc/LIA/reve/003-horn_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/reve/003b-horn_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `eldarica-misc/LIA/reve/011-horn_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | 3/3 | 2/3 | 3/3 | 2/3 |
| `eldarica-misc/LIA/reve/018b-horn_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `extra-small-lia/s_multipl_08_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `extra-small-lia/s_multipl_24_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `extra-small-lia/s_mutants_16_m_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `hcai-bench/arrays_orig/array_fill1_abstracted_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/bmc-1-test-bmc-1-safe_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/bmc-2-test-bmc-2-safe_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-safe_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-unsafe_000.smt2` | VIOLATED | VIOLATED | VIOLATED | VIOLATED | VIOLATED | 3/3 | 3/3 | 3/3 | 3/3 |
| `rust-horn/simple-1-01_unsat_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/NetBSD_loop.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/NetBSD_loop_int.c_000.smt2` | TIMEOUT | PROVED | PROVED | PROVED | TIMEOUT | 2/3 | 2/3 | 2/3 | 1/3 |
| `vmt-chc-benchmarks/ctigar/id_build.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if4.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if5.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if7.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-len.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 2/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested4.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nested8.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/sendmail-mime7to8_arr_three_chars_no_test_ok.c_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e1_6463_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e2_5774_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e3_1543_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/MESI_i3_e1_447_e1_1292_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/cd_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/durationThm_1_e2_3_e7_336_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/durationThm_1_e3_389_e7_358_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/durationThm_2_e3_329_e7_410_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/hysteresis_all_000.smt2` | PROVED | PROVED | PROVED | PROVED | PROVED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/swimmingpool_1_000.smt2` | VIOLATED | VIOLATED | VIOLATED | VIOLATED | VIOLATED | 3/3 | 3/3 | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/swimmingpool_9_000.smt2` | VIOLATED | VIOLATED | VIOLATED | VIOLATED | VIOLATED | 3/3 | 3/3 | 3/3 | 3/3 |

主测与复测共 3217 份确定结论经冻结 E 前端独立核验。逐关系模型直接在原始 Horn 规则上代入，普通证书和具体错误路径使用 E 重放。未发现相反判定。

## 分阶段诊断

对复测的 46 个程序各额外运行四版一次，下表只汇总预先固定的 44 项，仍用 8 个并发槽、10 秒、1 GiB。诊断采样本身有开销，仅用于解释，不并入主测和稳定性复测。第一张表仅取均有导入和前缀记录的 44 项。前缀耗时包含具体反例核验。

| 版本 | 导入秒 | 早期 BMC 秒 | 完整排除前缀 | 前缀超 500 ms | 早期查询总数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| A 主对照 | 15.68 | 8.45 | 31 | 8 | 656 |
| F 仅前端 | 12.36 | 8.40 | 31 | 9 | 656 |
| B 前缀预算 | 12.44 | 11.09 | 32 | 9 | 665 |
| C 共享预算 | 12.47 | 8.47 | 31 | 9 | 656 |

仅比较四版都完成的 43 项，全部探测包括早期 BMC。

| 版本 | 导入秒 | 全部探测秒 | ICE 秒 | 末段搜错秒 | 原规则核验秒 |
| --- | ---: | ---: | ---: | ---: | ---: |
| A 主对照 | 14.96 | 10.71 | 135.17 | 0.00 | 2.71 |
| F 仅前端 | 11.83 | 10.61 | 136.66 | 0.00 | 2.73 |
| B 前缀预算 | 11.91 | 13.30 | 136.98 | 0.00 | 2.71 |
| C 共享预算 | 11.94 | 10.68 | 134.78 | 0.00 | 2.65 |

### C 的额外预算结算

按诊断中 C 输出的最后一次完整结算记录统计。仅累计超过原切片的已结算时间，未用完的额度可再次分配。进程硬超时时正在执行的未结算阶段可能缺失。BMC 行包含候选错误路径重放。

| 阶段 | 获额程序 | 实际使用程序 | 获批秒 | 已使用秒 | 退回秒 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 早期 BMC | 1 | 0 | 0.085 | 0.000 | 0.085 |
| ICE 重试 | 11 | 11 | 18.903 | 11.913 | 6.990 |
| 多关系位置搜索 | 2 | 1 | 1.917 | 1.318 | 0.599 |
| 布尔上下文 | 5 | 4 | 4.947 | 4.004 | 0.943 |
