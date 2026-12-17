# CHC-COMP 2026 LIA-Lin 开发集的部分谓词提取与守卫线性 ICE

同批 E 复跑证明 260 项。B+C 证明 276 项，新增 16、丢失 0、净变化 +16。错误检出新增 0、丢失 0。累计耗时相对 E 变化 -4.27%。

[逐项对照](comparison.csv) · [E 复跑](probe-first.csv) · [B](partial-atoms.csv) · [B+C](guarded-linear.csv) · [守卫删除实验](guards.csv) · [回退复测](recheck.csv) · [上一轮主版本](../portfolio/RESULTS.md) · [差集诊断](../native-gap/RESULTS.md)

## 口径

以 `2aaa7e5` 的 `probe-first` 为主对照。另列上次归档，用于观察波动。三轮均按摘要升序运行同一批 805 项去重开发集，每项独立进程、匿名输入、10 秒和 1024 MiB，14 个并行槽。求解器只接收程序和配置。历史结果和参考标签只用于事后配对。最终留出集未运行。

- E 采用按规模选池、前置 BMC 与有限重试。
- B 在 E 上恢复未能完整转换的入口、出口和守卫中的可打印原子，仅用于搜索。若入口不完整，系数拟合不从占位 True 推断平移自由度。
- B+C 在 B 上对单关系混合程序先用位集学习全局界、稀疏线性界和带布尔守卫的线性界。有限语言无法拟合时重放 ICE 历史，交回原有学习器。共享原来的时限和轮数。

## 总体结果

| 方法 | 证明 | 证明占 805 | 检出错误 | 已判定 | 未定 | 超时 | 异常 | 累计秒 | 每项均值 ms | PAR-2 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| E 归档 | 260 | 32.30% | 263 | 523 | 0 | 278 | 4 | 3263.11 | 4053.6 | 7571.0 |
| E 复跑 | 260 | 32.30% | 263 | 523 | 0 | 277 | 5 | 3262.11 | 4052.3 | 7575.6 |
| B 部分提取 | 253 | 31.43% | 263 | 516 | 0 | 284 | 5 | 3337.10 | 4145.5 | 7752.1 |
| B+C 守卫线性 | 276 | 34.29% | 263 | 539 | 0 | 262 | 4 | 3122.77 | 3879.2 | 7199.8 |

累计耗时为各独立进程的墙钟时间之和，包含启动、导入、证明或证伪和证书核验。超时按 10 秒计，提前退出按实际耗时计。PAR-2 对所有未判定项计 20 秒。证明占比的分母包含不安全程序。

进程异常按日志分类。
- E 归档，内存不足 4 项
- E 复跑，内存不足 5 项
- B 部分提取，内存不足 5 项
- B+C 守卫线性，内存不足 4 项

## 按摘要配对

| 对照 → 新配置 | 保留证明 | 新增证明 | 丢失证明 | 保留错误检出 | 新增检出 | 丢失检出 | 累计耗时变化 |
|---|---:|---:|---:|---:|---:|---:|---:|
| E 归档 → E 复跑 | 258 | 2 | 2 | 263 | 0 | 0 | -0.03% |
| E 归档 → B 部分提取 | 251 | 2 | 9 | 263 | 0 | 0 | +2.27% |
| E 归档 → B+C 守卫线性 | 260 | 16 | 0 | 263 | 0 | 0 | -4.30% |
| E 复跑 → B 部分提取 | 250 | 3 | 10 | 263 | 0 | 0 | +2.30% |
| E 复跑 → B+C 守卫线性 | 260 | 16 | 0 | 263 | 0 | 0 | -4.27% |
| B 部分提取 → B+C 守卫线性 | 253 | 23 | 0 | 263 | 0 | 0 | -6.42% |

## 相同成功集合上的开销

| 方法 | 共同证明数 | 证明累计秒 | 证明中位 ms | 证明查询总数 | 证明轮数中位 | 共同检出数 | 检出累计秒 | 检出中位 ms | 检出查询总数 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| E 复跑 | 250 | 239.68 | 771.5 | 10522 | 5.0 | 263 | 190.90 | 679.0 | 1629 |
| B 部分提取 | 250 | 254.17 | 813.8 | 10571 | 5.0 | 263 | 197.11 | 702.8 | 1712 |
| B+C 守卫线性 | 250 | 229.16 | 801.7 | 9826 | 5.0 | 263 | 191.98 | 706.0 | 1629 |

只在三轮均证明或均检出的相同输入上比较。查询计数取求解器的 queries 字段，覆盖 ICE、BMC 及运行中调度的求解查询，未计入前端等价性与最终原始规则重放。位集运算消耗 CPU 时间，不增加 SMT 查询计数。超时进程一般没有完整的查询计数。

## 变化来自哪些程序

| 程序集合 | 规模 | E 归档 | E 复跑 | B | B+C | 相对复跑新增 | 丢失 | 新增中含守卫 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 单关系含布尔 | 542 | 166 | 166 | 160 | 182 | 16 | 0 | 2 |
| 多关系 | 201 | 57 | 57 | 56 | 57 | 0 | 0 | 0 |
| 单关系纯整数 | 62 | 37 | 37 | 37 | 37 | 0 | 0 | 0 |
| 历史 Spacer 或 Golem 差集 | 190 | 0 | 2 | 2 | 16 | 14 | 0 | 2 |
| 历史两者共同差集 | 144 | 0 | 2 | 2 | 16 | 14 | 0 | 2 |
| 差集中入口及条件提示丢失 | 75 | 0 | 2 | 2 | 16 | 14 | 0 | 2 |

后三行是按上一轮 E 归档定义的嵌套或交叉子集，不与前三行相加。B+C 同时改变了选择过程和候选表达能力，故增加的证明不能全部归因于布尔守卫。

### 入口和分支条件是否重新提供候选

对上轮丢失入口和条件提示的 75 项，在计时外重建 [B 的增补原子](fragments.csv)。75 项恢复入口原子，75 项恢复条件原子。两类原子数的中位数分别为 247 和 212。这是按来源去重、与其他候选池合并前的数量。同一等式还可产生两个半空间，因此原子数可以超过比较式上限。

### 证书究竟用了哪些守卫

位集选择器直接证明 72 项，其中 2 项证书含守卫。删除这些证书中的所有守卫子句后，2 项不再通过原始规则检查。相对本次 E 新增的 16 项中，16 项由位集选择器证明，2 项使用了守卫，2 项删除守卫后验证失败。删除实验只能说明对应证书使用了这些条件，不能排除其他形式的证明。

| 相对 E 新增的程序族 | 新增 | 位集直接证明 | 证书含守卫 | 删除后失效 |
|---|---:|---:|---:|---:|
| lustre/ticket3i | 10 | 10 | 0 | 0 |
| lustre/hysteresis | 2 | 2 | 2 | 2 |
| lustre/firefly | 1 | 1 | 0 | 0 |
| lustre/durationthm | 1 | 1 | 0 | 0 |
| lustre/peterson | 1 | 1 | 0 | 0 |
| lustre/dragon | 1 | 1 | 0 | 0 |

## 逐项变化与稳定性

对 B 和 B+C 相对前序配置或旧归档丢失的每项判定各做一次额外复测，最多并行 4 项，不改写主表。复测成功只说明有运行波动。表中路径均为开发集相对路径。

| 输入 | E 归档 | E 复跑 | B | B+C | B 复测 | B+C 复测 |
|---|---|---|---|---|---|---|
| `hcai-bench/svcomp/O3/O3_Addition01_true-unreach-call_true-no-overflow_true-termination_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/DRAGON_1_e1_14612_e7_1026_000.smt2` | PROVED | TIMEOUT | PROVED | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/DRAGON_1_e2_1997_e7_3613_e2_3409_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/DRAGON_7_e2_2872_e7_1264_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/DRAGON_8_e3_786_e7_4541_000.smt2` | TIMEOUT | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/DRAGON_8_e7_3752_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/FIREFLY_9_e7_170_e3_3647_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/FIREFLY_luke_5_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/MESI_all_e4_1147_e7_497_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/durationThm_2_e1_118_000.smt2` | PROVED | TIMEOUT | TIMEOUT | PROVED | TIMEOUT | — |
| `vmt-chc-benchmarks/lustre/hysteresis_2_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/hysteresis_3_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/peterson_1_e7_4234_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_4_e7_1775_e7_3320_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/ticket3i_5_e7_3307_000.smt2` | TIMEOUT | PROVED | TIMEOUT | PROVED | TIMEOUT | — |
| `vmt-chc-benchmarks/lustre/ticket3i_6_e7_1096_e7_2688_000.smt2` | PROVED | PROVED | TIMEOUT | PROVED | PROVED | — |
| `vmt-chc-benchmarks/lustre/ticket3i_7_e1_2192_e7_3516_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_7_e2_2724_e7_524_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_7_e3_59_e7_2122_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_7_e7_3176_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_7_e8_2126_e7_78_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_all_e1_2706_e7_1776_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_all_e2_1117_e7_553_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_all_e3_557_e7_3464_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_all_e7_1837_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |
| `vmt-chc-benchmarks/lustre/ticket3i_all_e8_505_e7_2450_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | — |

所有正式运行及复测的成功证书均用 E 的冻结验证器独立重放。
