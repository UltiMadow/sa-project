# CHC-COMP 2026 LIA-Lin 开发集 · 60 项未获证明的原因

[逐程序诊断](comparison.csv) · [默认轨迹](profile.jsonl) · [配对复测](rechecks.jsonl) · [离线证据](evidence.json) · [正式主测](../reserve/RESULTS.md)

冻结 `reserved-or`（`c517570`）。从 805 个开发集程序按 SHA-256 取 Spacer 或 Golem 获证、E 主测未获证的 60 项，分属 41 个划分组。外部基线沿用归档数据。Golem 使用 Spacer 引擎，两者有算法重叠。未运行最终留出集。

## 1. 正式差集

| 对照 | 对照获证 | 共同获证 | 仅对照获证 | 仅 E 获证 |
| --- | ---: | ---: | ---: | ---: |
| Spacer | 419 | 367 | 52 | 35 |
| Golem | 405 | 357 | 48 | 45 |
| 并集 | 443 | 383 | 60 | 19 |

| 结构 | 两者都证明 | 仅 Spacer | 仅 Golem | 合计 | E 超时 | ICE-DT 证明 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 单关系布尔混合 | 21 | 5 | 2 | 28 | 28 | 0 |
| 多关系 | 11 | 6 | 6 | 23 | 23 | 1 |
| 单关系纯整数 | 8 | 1 | 0 | 9 | 9 | 0 |
| 合计 | 40 | 12 | 8 | 60 | 60 | 1 |

E 独立整轮复跑从差集移出的程序有 `vmt-chc-benchmarks/ctigar/svd3.c_000.smt2`。

E 独立整轮复跑新进入差集的程序有 `eldarica-misc/LIA/reve/015-horn_000.smt2`。

复跑的独立差集为 60 项。以下全部分析固定使用主测的 60 项，不按复跑结果重新筛选。

## 2. 默认诊断的最后一个证明阶段

独立进程、每项墙钟 10 秒、1 GiB、12 个并发槽。采集探针会增加少量开销。单关系取最后的析取阶段，多关系取位置阶段。每例只计最后一次停止，早先的失败单独记录。

| 结构 | 阶段超时 | 掩码提前停止 | 候选冲突 | 选择失败 | 证书失败 | 缓存上限 | 轮数上限 | 诊断获证 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 单关系布尔混合 | 25 | 0 | 2 | 0 | 0 | 0 | 0 | 1 |
| 多关系 | 3 | 10 | 2 | 2 | 5 | 1 | 0 | 0 |
| 单关系纯整数 | 8 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| 合计 | 36 | 10 | 5 | 2 | 5 | 1 | 0 | 1 |

掩码提前停止表示在 384 轮之前结束且最后一次析取选择没有拒绝样本。它包含剩余时间保护和进度判断，日志不能进一步区分。选择失败表示闭包可分但贪心构造未完成。候选冲突只涉及固定样本和最后使用的有限候选库。证书失败按最后一次证书异常统计，包括核验时限。

| 结构 | 导入 ms | 首轮 ICE ms | 位置阶段 ms | 析取阶段 ms | 进入末段 BMC | 末段 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 单关系布尔混合 | 180.0 | 2125.6 | — | 5421.7 | 27 | 2050.1 |
| 多关系 | 119.5 | 2262.5 | 4101.6 | — | 23 | 1737.7 |
| 单关系纯整数 | 64.3 | 2268.7 | 443.9 | 3718.4 | 9 | 1467.0 |
| 合计 | 162.7 | 2183.7 | 3630.4 | 5214.2 | 59 | 1929.0 |

时间是各自非空记录的中位数。末段从进入 BMC 计到进程结束。在这批外部已获证输入上，末段错误路径搜索无法提供安全证明。未知输入上的检错收益需要另行评测。

| 第一次 ICE 退出原因 | 项数 |
| --- | ---: |
| time budget exhausted | 36 |
| candidate round budget exhausted | 16 |
| linear checkpoint 1: insufficient inductive candidates | 6 |
| bounded linear candidate space exhausted | 2 |

## 3. 单关系的布尔分组与析取搜索

| 布尔分组退出原因 | 项数 | 轮数中位数 | 时间中位数 ms | 后续未完成一次扩展选择 |
| --- | ---: | ---: | ---: | ---: |
| Boolean region limit | 1 | 41.0 | 219.3 | 0 |
| proved | 1 | 304.0 | 3372.7 | 0 |
| round limit | 7 | 384.0 | 1779.5 | 1 |
| time budget exhausted | 1 | 246.0 | 2138.8 | 0 |
| unsafe abstraction | 18 | 89.0 | 948.0 | 9 |

unsafe abstraction 表示当前分组抽象包含违反性质的点，该点可能不可达。round limit 也可能来自进度保护提前停止。达到 384 轮的分组有 6 项。

| 结构 | 析取阶段超时 | 超时且扩展选择零轮 | 超时且做过扩展选择 | 有限库冲突 |
| --- | ---: | ---: | ---: | ---: |
| 单关系布尔混合 | 25 | 10 | 15 | 2 |
| 单关系纯整数 | 8 | 0 | 8 | 1 |

## 4. 多关系的证书与位置搜索

下表包含反向搜索和位置搜索出现过的全部证书异常。反向搜索失败后仍可进入位置掩码学习，故此处的程序数可大于最终停止在证书阶段的程序数。

| 输入 | 异常记录 | 最后停止类型 |
| --- | ---: | ---: |
| `eldarica-misc/BV/qarmc/rsolv_000.smt2` | verification: Z3 returned unknown (timeout) | 证书失败 |
| `eldarica-misc/LIA/HOLA/21.c_000.smt2` | incomplete elimination of quantified locals | 证书失败 |
| `eldarica-misc/LIA/HOLA/42.c_000.smt2` | no affine syntax for this SMT term | 阶段超时 |
| `rust-horn/bmc-1-test-bmc-1-safe_000.smt2` | large location formula，large location formula | 证书失败 |
| `rust-horn/bmc-2-test-bmc-2-safe_000.smt2` | no affine syntax for this SMT term | 证书失败 |
| `rust-horn/bmc-5-test-bmc-diamond-2-safe_000.smt2` | no affine syntax for this SMT term | 选择失败 |
| `rust-horn/simple-1-01_unsat_000.smt2` | no affine syntax for this SMT term | 证书失败 |

### 补充检查 · 序列化失败的候选能否直接满足原规则

独立重跑 23 个多关系输入，保留异常时已恢复全部位置的 Z3 表达式。按原布局代入每条 Horn 规则，重新检查初始化、归纳保持和错误排除。离线验证单份候选最多 30 秒，未恢复全部位置的候选记作 partial。valid 只表示离线通过，不计为限时获证。两次运行到达的阶段可能不同。见[候选原文与检查记录](certificates.json)。

| 程序 | 异常 | 失败运算符 | 原规则核验 |
| --- | ---: | ---: | ---: |
| `eldarica-misc/LIA/HOLA/21.c_000.smt2` | incomplete elimination of quantified locals | — | partial |
| `eldarica-misc/LIA/HOLA/42.c_000.smt2` | no affine syntax for this SMT term | mod | valid |
| `rust-horn/bmc-1-test-bmc-1-safe_000.smt2` | no affine syntax for this SMT term / time budget exhausted | = / — | valid / valid |
| `rust-horn/bmc-2-test-bmc-2-safe_000.smt2` | no affine syntax for this SMT term | = | valid |
| `rust-horn/bmc-5-test-bmc-diamond-2-safe_000.smt2` | no affine syntax for this SMT term | = | valid |
| `rust-horn/simple-1-01_unsat_000.smt2` | no affine syntax for this SMT term | = | valid |

共有 5 个程序至少得到一份有效的完整候选。运算符取转换器抛错时最内层的 SMT 子项，— 表示异常发生在其他步骤。

## 5. 隔离对照

所有诊断仍受 10 秒外部时限约束。时间对照将位置阶段初始预算上限从 4 秒调至 7.5 秒，反向搜索从 1.5 秒调至 2.75 秒，析取阶段初始预算上限从 5.5 秒调至 7.5 秒，两者初始切片最多使用剩余时间的 90%。分组初始上限从 1.35 秒调至 2.7 秒，比例从 36% 调至 60%。轮数对照将位置传播、掩码、分组、析取的局部轮数参数乘三，保留原进度判断。

直接进入析取只跳过原守卫续搜。八边形对照给分组增加整数和及其相反数，沿用原变量与阈值。跳过反向搜索仍做图压缩。跳过压缩仍做反向搜索。未进入改动位置的成功单独列出。

| 配置 | 程序数 | 获证 | 超时 | 其他 | 获证但未进入改动位置 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 默认诊断 | 60 | 1 | 59 | 0 | — |
| 放宽阶段时间 | 60 | 2 | 58 | 0 | — |
| 放宽轮数 | 60 | 2 | 58 | 0 | — |
| 同时放宽 | 60 | 4 | 56 | 0 | — |
| 直接进入析取 | 37 | 1 | 36 | 0 | 1 |
| 增加八边形方向 | 28 | 0 | 28 | 0 | 0 |
| 跳过反向搜索 | 23 | 0 | 23 | 0 | 0 |
| 跳过图压缩 | 23 | 0 | 23 | 0 | 0 |

首轮共 351 次运行，获证去重后 6 项。对首轮获证设置和同一输入的默认设置做 3 轮配对复测，最多 8 项并发，共 45 次。下表列出复测成功次数，空白表示没有安排复测。结果不计入 E 的正式成绩。

| 输入 | 默认诊断 | 放宽阶段时间 | 放宽轮数 | 同时放宽 | 直接进入析取 | 增加八边形方向 | 跳过反向搜索 | 跳过图压缩 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `NetBSD_loop_int.c_000.smt2` | 0 |  |  |  | 0 |  |  |  |
| `bound.c_000.smt2` | 0 |  |  | 0 |  |  |  |  |
| `svd2.c_000.smt2` | 0 |  | 0 | 1 |  |  |  |  |
| `svd3.c_000.smt2` | 0 |  | 0 | 3 |  |  |  |  |
| `MESI_i3_e1_447_e1_1292_000.smt2` | 0 | 0 |  | 0 |  |  |  |  |
| `MESI_i3_e1_447_e6_2281_000.smt2` | 0 | 0 |  |  |  |  |  |  |

## 6. 用反例重建候选冲突

从正例开始，若现有列均无法排除某条蕴含的前件，就强制接纳后件，反复闭包并检查负例。多关系按位置独立建列，保留跨位置蕴含和位置内双界析取。1 表示能拟合当前样本，0 表示不能，空白表示未试。扩展分别加入原库，拟合成功仍须通过原程序的归纳检查。

| 输入 | 状态数 | 原库 | 阈值 | 小模数 | 三元线性 | 三布尔位 | 布尔守卫算术析取 | 三算术界析取 | 位置内凸包 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `extra-small-lia/const_mod_2_000.smt2` | 10 | 0 | 0 | 1 | 0 | 0 | 0 |  |  |
| `vmt-chc-benchmarks/ctigar/pldi08.c_000.smt2` | 403 | 0 | 1 | 0 | 0 | 0 | 1 |  |  |
| `vmt-chc-benchmarks/ctigar/seesaw.c_000.smt2` | 65 | 0 | 0 | 0 | 0 | 1 | 0 |  |  |
| `extra-small-lia/count_by_2_m_nest_000.smt2` | 122 | 0 | 1 | 1 | 0 |  |  | 1 | 1 |
| `hcai-bench/arrays_orig/array_fill1_even_odd_abstracted_000.smt2` | 194 | 0 | 0 | 0 | 0 |  |  | 1 | 0 |
| `llreve-bench/smt2/clausified/loop__barthe2-big_000.smt2` | 421 | 1 |  |  |  |  |  |  |  |
| `rust-horn/bmc-5-test-bmc-diamond-2-safe_000.smt2` | 161 | 1 |  |  |  |  |  |  |  |

## 7. 外部模型核验与删除实验

在冻结 E 上重放 14 份诊断证明和 98 份外部模型。对已核验的外部模型按类别删除顶层合取项。每列按至少一个模型删除后失败的程序数统计，可重叠。依赖只对给定证书成立。

| 结构 | 有模型 | 多位纯布尔 | 多布尔位与整数 | 多算术比较析取 | 单比较至少三个整数变量 | 整数不相等（≠） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 单关系布尔混合 | 28 | 15 | 26 | 22 | 12 | 2 |
| 多关系 | 22 | 4 | 4 | 20 | 8 | 7 |
| 单关系纯整数 | 9 | 0 | 0 | 8 | 6 | 0 |
| 合计 | 59 | 19 | 30 | 50 | 26 | 9 |

没有可复核导出模型的程序仍保留在判定差集中，分别为 eldarica-misc/BV/qarmc/rsolv_000.smt2。

## 8. 程序族分布

| 结构及程序族 | 数量 | 阶段超时 | 掩码提前停止 | 候选冲突 | 选择失败 | 证书失败 | 缓存上限 | 轮数上限 | 诊断获证 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 单关系布尔混合 · lustre/car | 6 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · lustre/mesi | 4 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| 单关系布尔混合 · vmt-chc-benchmarks/nested | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/svd | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · lustre/durationthm | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/szymanski_safe | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/madwifi-encode_ie_ok | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/netbsd_loop_int | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/bk-nat | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/bkley | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/bound | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/gulwani_cegar | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/hsort | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/ken-imp | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/nest-if | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/pldi | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| 单关系布尔混合 · vmt-chc-benchmarks/seesaw | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · llreve/barthe | 3 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | 0 |
| 多关系 · llreve/break | 2 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · eldarica-misc/rsolv | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 多关系 · hola/03 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · hola/09 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| 多关系 · hola/21 | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 多关系 · hola/31 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · hola/34 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · hola/42 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · llreve/break_single | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · llreve/nested-while | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · reve/024 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · extra-small-lia/count_by_2_m_nest | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · extra-small-lia/half_true_modif | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · hcai-bench/array_fill1_even_odd_abstracted | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · hcai-bench/array_fill2_abstracted | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 多关系 · rust-horn/bmc-1-test-bmc | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 多关系 · rust-horn/bmc-2-test-bmc | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 多关系 · rust-horn/bmc-5-test-bmc-diamond | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| 多关系 · rust-horn/simple-1-01_unsat | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 单关系纯整数 · reve/004 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系纯整数 · reve/010 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系纯整数 · llreve/barthe | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系纯整数 · llreve/digits | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 单关系纯整数 · extra-small-lia/const_mod | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
