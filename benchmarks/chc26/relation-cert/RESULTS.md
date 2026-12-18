# CHC-COMP 2026 LIA-Lin 开发集 · 逐关系 SMT 证书

[逐项结果](comparison.csv) · [主测与证书](runs.csv) · [稳定性复测](checks.csv) · [环境与指纹](settings.json)

对同一批 805 个开发输入轮换提交 E（`c517570`）和 A（`relation-cert`），共享 12 个并发槽。单项时限 10 秒，地址空间 1 GiB。累计时间为各次端到端墙钟之和。历史 E 是上轮正式结果，时间差以同批 E 为主。外部差集取归档 Spacer 或 Golem 证明、本版未证明的输入。未运行最终留出集。

## 完整开发集

| 版本 | 证明 | 检错 | 解决 | 解决率 | 超时 | 其他未决 | 外部差集 | 累计秒 | 平均 ms | PAR-2 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 历史 E | 402 | 263 | 665 | 82.61% | 140 | 0 | 60 | 2380.63 | 2957.3 | 4696.4 |
| 同批 E | 381 | 259 | 640 | 79.50% | 165 | 0 | 78 | 3618.81 | 4495.4 | 6545.1 |
| A 关系证书 | 379 | 260 | 639 | 79.38% | 166 | 0 | 79 | 3631.91 | 4511.7 | 6573.8 |

按输入摘要和判定类型逐项配对。PAR-2 对未解输入计 20 秒。

| 比较 | 保留证明 | 新证明 | 丢证明 | 保留检错 | 新检错 | 丢检错 | 累计秒变化 | 变化率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 同批 E → A 关系证书 | 372 | 7 | 9 | 259 | 1 | 0 | +13.10 | +0.36% |
| 历史 E → 同批 E | 381 | 0 | 21 | 259 | 0 | 4 | +1238.19 | +52.01% |
| 历史 E → A 关系证书 | 374 | 5 | 28 | 260 | 0 | 3 | +1251.28 | +52.56% |

## 五个预先选定的目标

从[前次诊断](../reserve-gap/RESULTS.md)取原始 Z3 解释离线核验通过的 5 个输入。主测只传递程序，历史公式不参与搜索。表中时间为 A 主测墙钟，复测列是成功次数。

| 程序 | 同批 E | A | 阶段 | A 秒 | 使用新证书 | E 复测 | A 复测 |
| --- | --- | --- | --- | ---: | --- | ---: | ---: |
| `eldarica-misc/LIA/HOLA/42.c_000.smt2` | TIMEOUT | PROVED | backward | 6.512 | 是 | 0/3 | 3/3 |
| `rust-horn/bmc-1-test-bmc-1-safe_000.smt2` | TIMEOUT | PROVED | backward | 6.119 | 是 | 0/3 | 3/3 |
| `rust-horn/bmc-2-test-bmc-2-safe_000.smt2` | TIMEOUT | PROVED | local-or | 7.322 | 是 | 0/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-safe_000.smt2` | TIMEOUT | PROVED | backward | 6.386 | 是 | 0/3 | 3/3 |
| `rust-horn/simple-1-01_unsat_000.smt2` | TIMEOUT | PROVED | local-or | 8.153 | 是 | 0/3 | 3/3 |

## 按程序结构对照

| 结构 | 数量 | E 证明 | A 证明 | 新增证明 | 丢失证明 | E 检错 | A 检错 | 新证书 | E 秒 | A 秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 多关系 | 201 | 92 | 96 | 6 | 2 | 56 | 57 | 51 | 982.84 | 965.49 |
| 布尔混合 | 542 | 246 | 240 | 1 | 7 | 199 | 199 | 0 | 2384.21 | 2417.65 |
| 纯整数 | 62 | 43 | 43 | 0 | 0 | 4 | 4 | 0 | 251.77 | 248.77 |

## 成本分解

| 共同解决的程序 | 项数 | E 秒 | A 秒 | E 中位 ms | A 中位 ms | E 查询 | A 查询 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 全部 | 631 | 1901.54 | 1917.94 | 2389.1 | 2396.3 | 39266 | 39538 |
| 新证书 | 45 | 284.68 | 281.88 | 6212.6 | 6366.3 | 9253 | 9844 |
| 其他 | 586 | 1616.86 | 1636.06 | 2190.5 | 2230.3 | 30013 | 29694 |
| 检错 | 259 | 521.81 | 521.54 | 1910.1 | 1936.3 | 1580 | 1580 |

查询数使用求解器上报计数，不含外部重放。新证书分组依据 A 输出确定，检错是其他组的子集。新证书只用于多关系位置搜索。单关系和早期 BMC 的波动不能直接归因于证书转换。

## 稳定性复测

固定目标与历史 E、同批 E、A 判定有差异的输入取并集，共 39 项，每版额外独立运行 3 轮。复测共享 6 个槽，轮换程序和方法顺序，保持单项限额。只报告选中样本，不回填主测。

| 版本 | 全部成功 | 出现波动 | 全部未决 | 目标成功次数 | 全部成功次数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 同批 E | 22 | 11 | 6 | 0/15 | 85/117 |
| A 关系证书 | 28 | 9 | 2 | 15/15 | 100/117 |

### 其余有变化的输入

| 程序 | 历史 E | 同批 E | A | E 复测 | A 复测 |
| --- | --- | --- | --- | ---: | ---: |
| `eldarica-misc/LIA/HOLA/07.c_000.smt2` | PROVED | PROVED | TIMEOUT | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/26.c_000.smt2` | PROVED | TIMEOUT | PROVED | 3/3 | 3/3 |
| `eldarica-misc/LIA/HOLA/41.c_000.smt2` | PROVED | PROVED | TIMEOUT | 3/3 | 2/3 |
| `eldarica-misc/LIA/HOLA/45.c_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `eldarica-misc/LIA/llreve/digits10_inl_safe.c-1_000.smt2` | VIOLATED | TIMEOUT | VIOLATED | 3/3 | 3/3 |
| `eldarica-misc/LIA/reve/003-horn_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `eldarica-misc/LIA/reve/003b-horn_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 2/3 | 3/3 |
| `eldarica-misc/LIA/reve/011-horn_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 2/3 |
| `eldarica-misc/LIA/reve/018b-horn_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `extra-small-lia/s_multipl_08_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 1/3 | 1/3 |
| `extra-small-lia/s_multipl_24_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `extra-small-lia/s_mutants_16_m_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `hcai-bench/arrays_orig/array_fill1_abstracted_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `rust-horn/bmc-5-test-bmc-diamond-2-unsafe_000.smt2` | VIOLATED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/NetBSD_loop.c_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/id_build.c_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 2/3 | 2/3 |
| `vmt-chc-benchmarks/ctigar/nest-if4.c_000.smt2` | PROVED | PROVED | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-if5.c_000.smt2` | PROVED | PROVED | TIMEOUT | 2/3 | 2/3 |
| `vmt-chc-benchmarks/ctigar/nest-if7.c_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/nest-len.c_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 1/3 | 1/3 |
| `vmt-chc-benchmarks/ctigar/nested4.c_000.smt2` | PROVED | PROVED | TIMEOUT | 2/3 | 2/3 |
| `vmt-chc-benchmarks/ctigar/nested8.c_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/ctigar/sendmail-mime7to8_arr_three_chars_no_test_ok.c_000.smt2` | PROVED | PROVED | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_000.smt2` | PROVED | PROVED | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e1_6463_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e2_5774_000.smt2` | PROVED | PROVED | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/DRAGON_all2_e3_4612_e3_1543_000.smt2` | PROVED | TIMEOUT | PROVED | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/cd_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 1/3 | 0/3 |
| `vmt-chc-benchmarks/lustre/durationThm_1_e2_3_e7_336_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 2/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/durationThm_1_e3_389_e7_358_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 0/3 | 0/3 |
| `vmt-chc-benchmarks/lustre/durationThm_2_e3_329_e7_410_000.smt2` | PROVED | TIMEOUT | TIMEOUT | 2/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/hysteresis_all_000.smt2` | PROVED | PROVED | TIMEOUT | 3/3 | 3/3 |
| `vmt-chc-benchmarks/lustre/swimmingpool_1_000.smt2` | VIOLATED | TIMEOUT | TIMEOUT | 2/3 | 2/3 |
| `vmt-chc-benchmarks/lustre/swimmingpool_9_000.smt2` | VIOLATED | TIMEOUT | TIMEOUT | 2/3 | 2/3 |

主测与复测共 1464 份确定结论经独立核验，其中 91 份为逐关系 SMT 证书。用冻结 E 的 CHC 前端重放旧格式和错误路径。新格式沿用此前诊断的逐规则检查器，直接在原始关系参数上代入 SMT 项，不调用 A 的证书读取器。
