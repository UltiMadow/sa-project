# CHC-COMP 2026 LIA-Lin 开发集的位置归纳与位集搜索

冻结 C 本轮证明 275 项。D+E 证明 315 项，新增 40、丢失 0、净变化 +40。错误检出新增 0、丢失 0。累计耗时相对同批 C 变化 -7.09%。

[逐程序对照](comparison.csv) · [C 复跑](guarded-linear.csv) · [D](location-ice.csv) · [D+E](location-masks.csv) · [回退与时限复测](checks.csv) · [此前归档](../guarded/RESULTS.md)

主对照为 `1f4e7ba` 中的 `guarded-linear`。三轮使用相同的 805 项去重开发集，按输入摘要排序，14 个并行槽，每项独立进程、10 秒、1 GiB。只传入匿名程序与算法配置。历史结果和程序族标签仅用于事后配对。最终留出集未运行。

D 和 D+E 都先执行 C 的性质检查、前置 BMC 和普通 ICE。仍未判定时，从剩余时间中最多分配三分之二、上限 4 秒给新阶段。D 对多关系程序做关系合成和反向安全条件传播，最多 1.5 秒。D+E 在 D 未成功时对保留位置做按位集选择的 ICE，也处理纯整数单关系。单关系混合程序继续使用 C。最后的错误路径搜索共享同一墙钟时限。

## 总体结果

| 方法 | 证明 | 错误检出 | 已判定 | 解决率 | 超时 | 内存不足 | 其他未定 | 累计秒 | 每项均值 ms | PAR-2 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| C 归档 | 276 | 263 | 539 | 66.96% | 262 | 4 | 0 | 3122.77 | 3879.2 | 7199.8 |
| C 复跑 | 275 | 263 | 538 | 66.83% | 262 | 5 | 0 | 3105.41 | 3857.7 | 7189.9 |
| D 位置归纳 | 293 | 263 | 556 | 69.07% | 247 | 2 | 0 | 2991.40 | 3716.0 | 6818.0 |
| D+E 位置位集 | 315 | 263 | 578 | 71.80% | 225 | 2 | 0 | 2885.10 | 3584.0 | 6412.8 |

累计秒是各程序进程墙钟耗时之和，含启动、导入、搜索和原始规则重放。超时计 10 秒，提前退出按实际耗时。PAR-2 对未判定项统一计 20 秒。

## 逐项收益与回退

| 对照 → 新配置 | 保留证明 | 新增证明 | 丢失证明 | 保留错误检出 | 新增检出 | 丢失检出 | 耗时变化 |
|---|---:|---:|---:|---:|---:|---:|---:|
| C 归档 → C 复跑 | 275 | 0 | 1 | 263 | 0 | 0 | -0.56% |
| C 归档 → D 位置归纳 | 276 | 17 | 0 | 263 | 0 | 0 | -4.21% |
| C 归档 → D+E 位置位集 | 276 | 39 | 0 | 263 | 0 | 0 | -7.61% |
| C 复跑 → D 位置归纳 | 275 | 18 | 0 | 263 | 0 | 0 | -3.67% |
| C 复跑 → D+E 位置位集 | 275 | 40 | 0 | 263 | 0 | 0 | -7.09% |
| D 位置归纳 → D+E 位置位集 | 293 | 22 | 0 | 263 | 0 | 0 | -3.55% |

| 程序集合 | 数量 | C 归档证明 | C 复跑证明 | D 证明 | D+E 证明 | 相对复跑新增 | 丢失 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 多关系 | 201 | 57 | 56 | 73 | 93 | 37 | 0 |
| 单关系纯整数 | 62 | 37 | 37 | 38 | 40 | 3 | 0 |
| 单关系含布尔 | 542 | 182 | 182 | 182 | 182 | 0 | 0 |
| 历史差集中 C 归档仍未证明 | 174 | 0 | 0 | 17 | 33 | 33 | 0 |
| 其中多关系 | 60 | 0 | 0 | 16 | 30 | 30 | 0 |
| 其中单关系纯整数 | 17 | 0 | 0 | 1 | 3 | 3 | 0 |

后三行是上一轮 C 未覆盖的历史 Spacer 或 Golem 证明差集的子集，不与前三行相加。

## 相同成功集合的开销

| 方法 | 共同证明数 | 证明累计秒 | 中位 ms | 证明查询数 | 共同检出数 | 检出累计秒 | 中位 ms | 检出查询数 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C 复跑 | 275 | 264.99 | 815.6 | 12361 | 263 | 182.90 | 615.9 | 1787 |
| D 位置归纳 | 275 | 263.28 | 780.2 | 11992 | 263 | 180.57 | 648.5 | 1629 |
| D+E 位置位集 | 275 | 268.69 | 808.3 | 12153 | 263 | 182.65 | 639.4 | 1817 |

只对三轮都成功的程序比较查询次数。计数包括求解阶段显式的 SMT 检查，不包含量词消去内部操作、位运算、前端等价检查和最终证书重放。超时输入通常没有完整查询记录。

## D+E 与同批 C 的耗时分解

| 按最终判定分组 | 项数 | C 累计秒 | D+E 累计秒 | 差值秒 |
|---|---:|---:|---:|---:|
| 共同证明 | 275 | 264.99 | 268.69 | +3.70 |
| 共同检出 | 263 | 182.90 | 182.65 | -0.25 |
| 新增判定 | 40 | 395.42 | 170.94 | -224.47 |
| 两轮均未判定 | 227 | 2262.10 | 2262.81 | +0.71 |

差值按 D+E 减去 C 计算。计时包含首轮 ICE，负数表示这组程序总耗时减少。各组均使用相同的输入配对，两轮均超时的程序按同样的 10 秒计费。

## 新证明来自哪一步

| 配置与阶段 | 全部证明 | 其中相对复跑新增 | 其中相对归档新增 | 端到端中位 ms |
|---|---:|---:|---:|---:|
| D 位置归纳 / 位置归纳 | 16 | 16 | 16 | 3542.1 |
| D 位置归纳 / 原有流程 | 277 | 2 | 1 | 782.4 |
| D+E 位置位集 / 位置归纳 | 17 | 17 | 17 | 3755.3 |
| D+E 位置位集 / 位置位集 | 21 | 21 | 21 | 4695.0 |
| D+E 位置位集 / 原有流程 | 277 | 2 | 1 | 808.4 |

位置位集还使用从状态样本的仿射包得到的等式候选。阶段计数按最终证书来源划分。单次运行中的差异也受调度和计时波动影响。

| D+E 相对同批 C 新增的程序族 | 新增 | 位置归纳 | 位集 | 原有流程 |
|---|---:|---:|---:|---:|
| extra-small-lia/s_multipl | 5 | 0 | 5 | 0 |
| llreve/barthe | 4 | 1 | 3 | 0 |
| reve/016 | 1 | 0 | 0 | 1 |
| hola/05 | 1 | 1 | 0 | 0 |
| llreve/nested-while | 1 | 0 | 1 | 0 |
| hcai-bench/sum | 1 | 0 | 1 | 0 |
| hola/40 | 1 | 1 | 0 | 0 |
| llreve/fib | 1 | 1 | 0 | 0 |
| hola/29 | 1 | 1 | 0 | 0 |
| hola/06 | 1 | 1 | 0 | 0 |
| hola/14 | 1 | 0 | 1 | 0 |
| hola/43 | 1 | 1 | 0 | 0 |
| hola/28 | 1 | 0 | 1 | 0 |
| hcai-bench/addition | 1 | 0 | 0 | 1 |
| hola/25 | 1 | 1 | 0 | 0 |
| hola/41 | 1 | 0 | 1 | 0 |
| hola/26 | 1 | 1 | 0 | 0 |
| hola/07 | 1 | 0 | 1 | 0 |
| hopv/inductive | 1 | 1 | 0 | 0 |
| hola/17 | 1 | 0 | 1 | 0 |
| reve/018 | 1 | 0 | 1 | 0 |
| llreve/square_twice | 1 | 0 | 1 | 0 |
| hola/23 | 1 | 0 | 1 | 0 |
| hola/01 | 1 | 1 | 0 | 0 |
| hola/39 | 1 | 0 | 1 | 0 |
| hola/33 | 1 | 1 | 0 | 0 |
| hola/04 | 1 | 1 | 0 | 0 |
| hola/24 | 1 | 0 | 1 | 0 |
| hola/13 | 1 | 1 | 0 | 0 |
| hola/45 | 1 | 1 | 0 | 0 |
| hola/35 | 1 | 1 | 0 | 0 |
| llreve/bug | 1 | 1 | 0 | 0 |
| hola/15 | 1 | 0 | 1 | 0 |

## 补充复测

- D 位置归纳 保留了前序配置及 C 归档的全部判定，无需复测回退项。
- D+E 位置位集 保留了前序配置及 C 归档的全部判定，无需复测回退项。
- 历史和同批 C 均未解出、由 D 或 D+E 新阶段证明的 38 项中，0 项在放宽 C 的 ICE 上限后也得到证明，超时 36 项，进程错误 2 项。

放宽实验只将冻结 C 的首轮 ICE 上限从 2 秒改为 6 秒，重试额度仍由原调度逻辑计算。每项外部时限仍为 10 秒、1 GiB，最多 8 项并行。该子集按结果选取，只用于解释收益，不能外推完整开发集成绩。复测不改写正式结果。

## 判定发生变化的输入

表中 backward 代表位置归纳，masks 代表位置位集。复测的逐项结果见 comparison.csv。

| 输入 | C 归档 | C 复跑 | D | D+E | D+E 阶段 | 放宽 C |
|---|---|---|---|---|---|---|
| `eldarica-misc/LIA/HOLA/01.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/04.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/05.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/06.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/07.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/13.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/14.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/15.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/17.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/23.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/24.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/25.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/26.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/28.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/29.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/33.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/35.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/39.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/40.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/41.c_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/HOLA/43.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/HOLA/45.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/llreve/barthe2-big2_merged_safe.c-1_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/llreve/barthe_merged_safe.c-1_000.smt2` | ERROR | ERROR | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/llreve/bug15_safe.c-1_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | backward | TIMEOUT |
| `eldarica-misc/LIA/llreve/fib_merged_safe.c-1_000.smt2` | ERROR | ERROR | PROVED | PROVED | backward | ERROR |
| `eldarica-misc/LIA/llreve/nested-while_safe.c-1_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/llreve/square_twice_merged_safe.c-1_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `eldarica-misc/LIA/reve/016b-horn_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | retry | — |
| `eldarica-misc/LIA/reve/018-horn_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `extra-small-lia/s_multipl_07_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `extra-small-lia/s_multipl_12_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `extra-small-lia/s_multipl_13_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `extra-small-lia/s_multipl_15_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `extra-small-lia/s_multipl_16_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `hcai-bench/svcomp/O3/O3_Addition01_true-unreach-call_true-no-overflow_true-termination_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | ice | — |
| `hcai-bench/svcomp/O3/O3_sum01_true-unreach-call_true-termination_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `hopv/lia/fpice/inductive6-3_000.smt2` | TIMEOUT | ERROR | PROVED | PROVED | backward | ERROR |
| `llreve-bench/muz/loop__barthe_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |
| `llreve-bench/smt2/clausified/loop__barthe_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | masks | TIMEOUT |

正式评测与复测返回的证明和错误路径均由冻结的 C 验证器在原始程序上独立重放。
