# ICE 模式与 Spacer 对照

Python 3.13.12，Z3 4.15.4。每种方法对每个输入的求解预算为 10000 ms，ICE 模式另有 128 轮上限。
自适应模式最多使用 3 个符号析取子句。
adaptive-linear 最多合成 2 个新原子，系数与常数项绝对值上限 32。
每种方法评测 24 个原版和 96 个等价改写。原版的预先参考标签为 20 个安全、4 个错误、0 个未定。每次合成仅使用当前输入的候选常数。

## 证明率与换元保留率

保留率的分母是该方法已证明原版的全部改写。新增数统计原版未获证明、改写后获证明的输入。
安全子集依据评测前的参考标签统计。破折号表示无相应样本。证明率计入全部输入，只有 `PROVED` 计入分子。

| 方法 | 原版证明率 | 改写证明率 | 换元后保留 | 换元后新增 | 安全子集原版 | 安全子集改写 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `fixed` | 2/24 (8.3%) | 5/96 (5.2%) | 5/8 (62.5%) | 0 | 2/20 (10.0%) | 5/80 (6.2%) |
| `updates` | 7/24 (29.2%) | 5/96 (5.2%) | 5/28 (17.9%) | 0 | 7/20 (35.0%) | 5/80 (6.2%) |
| `guard` | 7/24 (29.2%) | 25/96 (26.0%) | 25/28 (89.3%) | 0 | 7/20 (35.0%) | 25/80 (31.2%) |
| `guard-branch` | 7/24 (29.2%) | 25/96 (26.0%) | 25/28 (89.3%) | 0 | 7/20 (35.0%) | 25/80 (31.2%) |
| `syntax` | 7/24 (29.2%) | 25/96 (26.0%) | 25/28 (89.3%) | 0 | 7/20 (35.0%) | 25/80 (31.2%) |
| `disjunctive` | 11/24 (45.8%) | 41/96 (42.7%) | 41/44 (93.2%) | 0 | 11/20 (55.0%) | 41/80 (51.2%) |
| `adaptive` | 10/24 (41.7%) | 37/96 (38.5%) | 37/40 (92.5%) | 0 | 10/20 (50.0%) | 37/80 (46.2%) |
| `adaptive-linear` | 19/24 (79.2%) | 76/96 (79.2%) | 76/76 (100.0%) | 0 | 19/20 (95.0%) | 76/80 (95.0%) |
| `spacer` | 20/24 (83.3%) | 80/96 (83.3%) | 80/80 (100.0%) | 0 | 20/20 (100.0%) | 80/80 (100.0%) |

## 求解耗时

耗时包括 ICE 的谓词生成、搜索和验证，或 Spacer 的 Horn 规则构造和可达性查询。统计覆盖全部求解状态，求解计时在输入准备和等价核验完成后开始。

| 方法 | 原版中位数（ms） | 改写中位数（ms） | 120 项总耗时（s） | 超时数（原版 / 改写） |
| --- | ---: | ---: | ---: | ---: |
| `fixed` | 51.0 | 43.0 | 9.06 | 0 / 0 |
| `updates` | 47.9 | 55.0 | 14.94 | 0 / 0 |
| `guard` | 45.8 | 45.4 | 9.05 | 0 / 0 |
| `guard-branch` | 50.3 | 47.9 | 9.15 | 0 / 0 |
| `syntax` | 43.1 | 57.4 | 10.31 | 0 / 0 |
| `disjunctive` | 64.0 | 83.1 | 15.92 | 0 / 0 |
| `adaptive` | 80.5 | 119.0 | 19.57 | 0 / 0 |
| `adaptive-linear` | 111.2 | 140.4 | 27.13 | 0 / 0 |
| `spacer` | 7.9 | 7.8 | 1.44 | 0 / 0 |

## 改写版的 ICE 搜索开销

各列为全部改写的中位数。新增列只计入与此前各阶段去重后保留的候选。查询数包含生成、选择和验证。

静态候选数包含显式生成的子句。自适应模式的左右选择变量单独统计。选择耗时含按需扩展和反例重放。

| 模式 | 静态候选数 | 新增原子 | 显式析取 | 搜索轮数 | Z3 查询数 | 选择耗时（ms） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `fixed` | 157 | 0 | 0 | 6 | 19 | 14.3 |
| `updates` | 157 | 0 | 0 | 7 | 24.5 | 17.4 |
| `guard` | 158 | 0 | 0 | 7 | 24.5 | 15.4 |
| `guard-branch` | 158 | 0 | 0 | 6 | 25 | 14.6 |
| `syntax` | 164 | 6.5 | 0 | 8 | 28.5 | 19.1 |
| `disjunctive` | 200 | 6.5 | 21 | 11 | 34.5 | 29.2 |
| `adaptive` | 164 | 6.5 | 0 | 10 | 36 | 67.1 |
| `adaptive-linear` | 164 | 6.5 | 0 | 11 | 41 | 80.7 |

## adaptive-linear 相对 adaptive 的逐输入变化

线性阶段计时包含重新编码反例、求解系数和后续验证，已计入总时间。

| 输入 | 进入线性阶段 | 新增证明 | 丢失证明 | 总耗时差 s | 总查询差 | 线性阶段 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 原版 | 12 | 9 | 0 | +1.288 | +204 | 1.452 |
| 改写 | 51 | 39 | 0 | +6.280 | +844 | 6.116 |

## adaptive 扩展分布（原版与改写合计）

| 扩展次数 | 输入数 | 证明数 | 累计重放反例数 | 析取选择变量数中位数 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 41 | 32 | 0 | 0 |
| 1 | 5 | 5 | 28 | 4 |
| 2 | 5 | 5 | 70 | 10 |
| 3 | 69 | 5 | 2354 | 24 |

## 逐例结果

单元格显示原版状态和改写的 PROVED / VIOLATED / UNKNOWN 计数。

| 样例 | 参考标签 | `fixed` | `updates` | `guard` | `guard-branch` | `syntax` | `disjunctive` | `adaptive` | `adaptive-linear` | `spacer` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `linear_1` | 安全 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `linear_2` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `linear_3` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `linear_4` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `linear_7` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `linear_bug` | 错误对照 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | VIOLATED · 0/4/0 |
| `multi_1` | 安全 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `multi_2` | 安全 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `multi_3` | 安全 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `multi_4` | 安全 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `multi_5` | 安全 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `multi_bug` | 错误对照 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | VIOLATED · 0/4/0 |
| `disj_0` | 安全 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `disj_1` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `disj_2` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `disj_3` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `disj_4` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 |
| `disj_bug` | 错误对照 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | VIOLATED · 0/4/0 |
| `mixed_1_2` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `mixed_2_3` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `mixed_2_5` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `mixed_3_4` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `mixed_4_7` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `mixed_bug` | 错误对照 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | VIOLATED · 0/4/0 |
