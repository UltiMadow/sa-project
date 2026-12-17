# CHC-COMP 2026 LIA-Lin 开发集的按需布尔组合与算术析取

冻结 E 本轮证明 318 项。A+B 证明 328 项，新增 12、丢失 2、净变化 +10。错误检出新增 0、丢失 0。累计耗时相对同批 E 变化 -2.04%。

[逐程序对照](comparison.csv) · [E 复跑](location-masks.csv) · [A](boolean-pairs.csv) · [A+B](arithmetic-or.csv) · [回退与禁用扩展复测](checks.csv) · [此前归档](../locations/RESULTS.md)

主对照为 `d7ec3c9` 中的 `location-masks`。三轮使用相同的 805 项去重开发集，按输入摘要排序，14 个并行槽，每项独立进程、10 秒、1 GiB。只传入匿名程序与算法配置。历史结果和程序族标签仅用于事后配对。最终留出集未运行。

A 和 A+B 保留 E 的原始 ICE、早期 BMC 及位置搜索。若仍未判定，A 在含布尔的单关系输入上继续原守卫搜索，必要时加入布尔文字间的析取和两个布尔位共同守卫的整数界。A+B 在此基础上允许两个整数界析取，也处理单关系纯整数输入。多关系仍沿用 E。额外阶段最多 384 轮、剩余时间的 70% 且上限 5.5 秒，与末段 BMC 共享外部预算。[按子句类别删除实验](clauses.csv)单独重放。

## 总体结果

| 方法 | 证明 | 错误检出 | 已判定 | 解决率 | 超时 | 内存不足 | 其他未定 | 累计秒 | 每项均值 ms | PAR-2 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| E 归档 | 315 | 263 | 578 | 71.80% | 225 | 2 | 0 | 2885.10 | 3584.0 | 6412.8 |
| E 复跑 | 318 | 263 | 581 | 72.17% | 222 | 2 | 0 | 2890.61 | 3590.8 | 6378.3 |
| A 布尔扩展 | 324 | 263 | 587 | 72.92% | 216 | 2 | 0 | 2829.89 | 3515.4 | 6230.2 |
| A+B 算术析取 | 328 | 263 | 591 | 73.42% | 214 | 0 | 0 | 2831.72 | 3517.7 | 6176.1 |

累计秒是各程序进程墙钟耗时之和，含启动、导入、搜索和原始规则重放。超时计 10 秒，提前退出按实际耗时。PAR-2 对未判定项统一计 20 秒。

## 逐项收益与回退

| 对照 → 新配置 | 保留证明 | 新增证明 | 丢失证明 | 保留错误检出 | 新增检出 | 丢失检出 | 耗时变化 |
|---|---:|---:|---:|---:|---:|---:|---:|
| E 归档 → E 复跑 | 315 | 3 | 0 | 263 | 0 | 0 | +0.19% |
| E 归档 → A 布尔扩展 | 314 | 10 | 1 | 263 | 0 | 0 | -1.91% |
| E 归档 → A+B 算术析取 | 314 | 14 | 1 | 263 | 0 | 0 | -1.85% |
| E 复跑 → A 布尔扩展 | 316 | 8 | 2 | 263 | 0 | 0 | -2.10% |
| E 复跑 → A+B 算术析取 | 316 | 12 | 2 | 263 | 0 | 0 | -2.04% |
| A 布尔扩展 → A+B 算术析取 | 323 | 5 | 1 | 263 | 0 | 0 | +0.06% |

| 程序集合 | 数量 | E 归档证明 | E 复跑证明 | A 证明 | A+B 证明 | 相对复跑新增 | 丢失 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 多关系 | 201 | 93 | 96 | 94 | 94 | 0 | 2 |
| 单关系纯整数 | 62 | 40 | 40 | 40 | 43 | 3 | 0 |
| 单关系含布尔 | 542 | 182 | 182 | 190 | 191 | 9 | 0 |
| 历史差集中 E 归档仍未证明 | 141 | 0 | 3 | 10 | 14 | 12 | 1 |
| 其中多关系 | 30 | 0 | 3 | 2 | 2 | 0 | 1 |
| 其中单关系纯整数 | 14 | 0 | 0 | 0 | 3 | 3 | 0 |
| 其中单关系含布尔 | 97 | 0 | 0 | 8 | 9 | 9 | 0 |

后四行按 E 归档未覆盖的 Spacer 或 Golem 证明差集统计，不与前三行相加。

## 重新计算相对 Spacer 或 Golem 的漏证

固定外部基线的历史判定，对各版本重新计算差集，包含后来丢失的证明。

| 版本 | 单关系布尔混合 | 多关系 | 单关系纯整数 | 合计 |
|---|---:|---:|---:|---:|
| E 归档 | 97 | 30 | 14 | 141 |
| E 复跑 | 97 | 27 | 14 | 138 |
| A 布尔扩展 | 89 | 29 | 14 | 132 |
| A+B 算术析取 | 88 | 29 | 11 | 128 |

## 相同成功集合的开销

| 方法 | 共同证明数 | 证明累计秒 | 中位 ms | 证明查询数 | 共同检出数 | 检出累计秒 | 中位 ms | 检出查询数 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| E 复跑 | 315 | 455.80 | 933.2 | 22878 | 263 | 186.35 | 652.6 | 1629 |
| A 布尔扩展 | 315 | 432.64 | 857.7 | 23076 | 263 | 186.95 | 655.1 | 2053 |
| A+B 算术析取 | 315 | 445.98 | 879.8 | 22668 | 263 | 190.63 | 652.4 | 2049 |

只对三轮都成功的程序比较查询次数。计数包括求解阶段显式的 SMT 检查，不包含量词消去内部操作、位运算、前端等价检查和最终证书重放。超时输入通常没有完整查询记录。

## A+B 与同批 E 的耗时分解

| 按最终判定分组 | 项数 | E 累计秒 | A+B 累计秒 | 差值秒 |
|---|---:|---:|---:|---:|
| 共同证明 | 316 | 459.16 | 450.27 | -8.89 |
| 共同检出 | 263 | 186.35 | 190.63 | +4.28 |
| 新增判定 | 12 | 120.00 | 50.82 | -69.18 |
| 丢失判定 | 2 | 9.01 | 20.00 | +10.99 |
| 两轮均未判定 | 212 | 2116.09 | 2120.00 | +3.91 |

差值按 A+B 减去 E 计算。计时包含首轮 ICE，负数表示这组程序总耗时减少。各组均使用相同的输入配对，两轮均超时的程序按同样的 10 秒计费。

## 新证明来自哪一步

| 配置与阶段 | 全部证明 | 其中相对复跑新增 | 其中相对归档新增 | 端到端中位 ms |
|---|---:|---:|---:|---:|
| A 布尔扩展 / 继续搜索旧模板 | 6 | 6 | 6 | 2858.4 |
| A 布尔扩展 / 布尔组合 | 2 | 2 | 2 | 3733.3 |
| A 布尔扩展 / 原流程 | 316 | 0 | 2 | 857.9 |
| A+B 算术析取 / 继续搜索旧模板 | 6 | 6 | 6 | 3490.8 |
| A+B 算术析取 / 布尔组合 | 2 | 2 | 2 | 3913.1 |
| A+B 算术析取 / 算术析取 | 4 | 4 | 4 | 4218.1 |
| A+B 算术析取 / 原流程 | 316 | 0 | 2 | 882.0 |

来源按证书中使用的子句分类。同时含布尔组合与算术析取的证书归到算术析取。继续搜索旧模板表示后段搜到的证书没有新增形式的子句。额外时间本身也可能带来收益。

## 删除证书中的新子句

逐类从完整证书移除相应合取项，再对原始 Horn 规则核验。失效说明这份证书依赖该类子句，不能据此断言不存在其他形式的证明。

| 配置 | 含两布尔文字 | 含双守卫 | 删除布尔扩展后失效 / 含该类 | 删除算术析取后失效 / 含该类 |
|---|---:|---:|---:|---:|
| A 布尔扩展 | 1 | 2 | 2 / 2 | 0 / 0 |
| A+B 算术析取 | 1 | 2 | 2 / 2 | 4 / 4 |

## 回退与额外预算的复测

- A 布尔扩展 相对历史 E 及同批前序版本的判定并集有 2 个回退，复测恢复 0 个。
- A+B 算术析取 相对历史 E 及同批前序版本的判定并集有 2 个回退，复测恢复 1 个。
- 对同批 E 未解决、A 或 A+B 在追加阶段证明的 12 项，保留 A+B 的额外搜索时间和原守卫库，禁用新子句，复现 6 项证明。

补充实验每项仍限 10 秒和 1 GiB，最多 4 项并行。仅复测有变化的子集。耗时与判定可能随调度波动，复测不替换主表结果。

| A+B 新增证明来源 | 数量 | 禁用扩展仍可证明 |
|---|---:|---:|
| 沿用原模板 | 6 | 6 |
| 布尔组合 | 2 | 0 |
| 算术析取 | 4 | 0 |

### 在三个配置中配对复测所有回退项

每种配置另跑 3 次，单元格为复现原判定的次数。逐次证书见 checks.csv 中带 # 编号的记录。

| 输入 | 类型 | E | A | A+B |
|---|---|---:|---:|---:|
| `eldarica-misc/LIA/reve/015-horn_000.smt2` | multi | 2 | 1 | 2 |
| `eldarica-misc/LIA/reve/018b-horn_000.smt2` | multi | 1 | 2 | 0 |
| `eldarica-misc/LIA/HOLA/13.c_000.smt2` | multi | 0 | 0 | 0 |

## 逐项判定变化

| 输入 | E 归档 | E 复跑 | A | A+B | A 阶段 | A+B 阶段 | A 复测 | A+B 复测 | 禁用扩展 |
|---|---|---|---|---|---|---|---|---|---|
| `eldarica-misc/LIA/HOLA/13.c_000.smt2` | PROVED | PROVED | TIMEOUT | TIMEOUT | — | — | TIMEOUT | TIMEOUT | — |
| `eldarica-misc/LIA/HOLA/22.c_000.smt2` | TIMEOUT | PROVED | PROVED | PROVED | backward | backward | — | — | — |
| `eldarica-misc/LIA/reve/015-horn_000.smt2` | TIMEOUT | PROVED | TIMEOUT | PROVED | — | backward | TIMEOUT | — | — |
| `eldarica-misc/LIA/reve/018b-horn_000.smt2` | TIMEOUT | PROVED | PROVED | TIMEOUT | masks | — | — | PROVED | — |
| `extra-small-lia/s_disj_ite_05_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | arithmetic | — | — | TIMEOUT |
| `llreve-bench/muz/loop__fib_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | arithmetic | — | — | TIMEOUT |
| `llreve-bench/smt2/clausified/loop__fib_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | arithmetic | — | — | TIMEOUT |
| `vmt-chc-benchmarks/ctigar/nested.c_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | boolean | boolean | — | — | TIMEOUT |
| `vmt-chc-benchmarks/lustre/PRODUCER_CONSUMER_2_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | continued | continued | — | — | PROVED |
| `vmt-chc-benchmarks/lustre/_6counters_e8_371_e1_448_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | PROVED | — | arithmetic | — | — | TIMEOUT |
| `vmt-chc-benchmarks/lustre/durationThm_1_e2_3_e7_336_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | continued | continued | — | — | PROVED |
| `vmt-chc-benchmarks/lustre/durationThm_1_e3_389_e7_358_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | continued | continued | — | — | PROVED |
| `vmt-chc-benchmarks/lustre/durationThm_2_e2_206_e7_33_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | continued | continued | — | — | PROVED |
| `vmt-chc-benchmarks/lustre/durationThm_2_e3_329_e7_410_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | continued | continued | — | — | PROVED |
| `vmt-chc-benchmarks/lustre/durationThm_3_e3_442_e7_394_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | continued | continued | — | — | PROVED |
| `vmt-chc-benchmarks/lustre/two_counters_000.smt2` | TIMEOUT | TIMEOUT | PROVED | PROVED | boolean | boolean | — | — | TIMEOUT |

原始证书和错误路径由冻结 E 的验证器逐条重放。
