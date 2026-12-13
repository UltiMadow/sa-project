# ICE 模式与 Spacer 对照

Python 3.13.12，Z3 4.15.4。每种方法对每个输入的求解预算为 10000 ms，ICE 模式另有 128 轮上限。
自适应模式最多使用 3 个符号析取子句。
adaptive-linear 最多合成 2 个新原子，系数与常数项绝对值上限 32。
每种方法评测 29 个原版和 104 个等价改写。原版的预先参考标签为 0 个安全、0 个错误、29 个未定。每次合成仅使用当前输入的候选常数。

## 证明率与换元保留率

保留率的分母是该方法已证明原版的全部改写。新增数统计原版未获证明、改写后获证明的输入。
安全子集依据评测前的参考标签统计。破折号表示无相应样本。证明率计入全部输入，只有 `PROVED` 计入分子。

| 方法 | 原版证明率 | 改写证明率 | 换元后保留 | 换元后新增 | 安全子集原版 | 安全子集改写 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `fixed` | 26/29 (89.7%) | 54/104 (51.9%) | 54/92 (58.7%) | 0 | — | — |
| `updates` | 28/29 (96.6%) | 61/104 (58.7%) | 61/100 (61.0%) | 0 | — | — |
| `guard` | 28/29 (96.6%) | 65/104 (62.5%) | 65/100 (65.0%) | 0 | — | — |
| `guard-branch` | 28/29 (96.6%) | 65/104 (62.5%) | 65/100 (65.0%) | 0 | — | — |
| `syntax` | 28/29 (96.6%) | 96/104 (92.3%) | 96/100 (96.0%) | 0 | — | — |
| `disjunctive` | 28/29 (96.6%) | 100/104 (96.2%) | 100/100 (100.0%) | 0 | — | — |
| `adaptive` | 28/29 (96.6%) | 100/104 (96.2%) | 100/100 (100.0%) | 0 | — | — |
| `adaptive-linear` | 28/29 (96.6%) | 100/104 (96.2%) | 100/100 (100.0%) | 0 | — | — |
| `spacer` | 26/29 (89.7%) | 96/104 (92.3%) | 96/96 (100.0%) | 0 | — | — |

## 求解耗时

耗时包括 ICE 的谓词生成、搜索和验证，或 Spacer 的 Horn 规则构造和可达性查询。统计覆盖全部求解状态，求解计时在输入准备和等价核验完成后开始。

| 方法 | 原版中位数（ms） | 改写中位数（ms） | 133 项总耗时（s） | 超时数（原版 / 改写） |
| --- | ---: | ---: | ---: | ---: |
| `fixed` | 25.5 | 32.7 | 6.19 | 0 / 0 |
| `updates` | 23.3 | 31.6 | 6.60 | 0 / 0 |
| `guard` | 25.8 | 34.2 | 5.63 | 0 / 0 |
| `guard-branch` | 24.7 | 34.6 | 5.75 | 0 / 0 |
| `syntax` | 27.9 | 37.6 | 5.98 | 0 / 0 |
| `disjunctive` | 24.2 | 35.9 | 5.88 | 0 / 0 |
| `adaptive` | 25.8 | 40.7 | 6.31 | 0 / 0 |
| `adaptive-linear` | 25.4 | 39.3 | 6.12 | 0 / 0 |
| `spacer` | 51.1 | 51.1 | 66.58 | 2 / 4 |

## 改写版的 ICE 搜索开销

各列为全部改写的中位数。新增列只计入与此前各阶段去重后保留的候选。查询数包含生成、选择和验证。

静态候选数包含显式生成的子句。自适应模式的左右选择变量单独统计。选择耗时含按需扩展和反例重放。

| 模式 | 静态候选数 | 新增原子 | 显式析取 | 搜索轮数 | Z3 查询数 | 选择耗时（ms） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `fixed` | 61 | 0 | 0 | 4 | 12 | 10.9 |
| `updates` | 61 | 0 | 0 | 4 | 13 | 10.7 |
| `guard` | 61 | 0 | 0 | 4 | 13 | 11.0 |
| `guard-branch` | 61 | 0 | 0 | 4 | 13 | 10.5 |
| `syntax` | 65 | 5 | 0 | 4 | 15 | 12.3 |
| `disjunctive` | 73 | 5 | 8 | 4 | 14 | 11.6 |
| `adaptive` | 65 | 5 | 0 | 4 | 15 | 12.6 |
| `adaptive-linear` | 65 | 5 | 0 | 4 | 15 | 12.1 |

## adaptive-linear 相对 adaptive 的逐输入变化

线性阶段计时包含重新编码反例、求解系数和后续验证，已计入总时间。

| 输入 | 进入线性阶段 | 新增证明 | 丢失证明 | 总耗时差 s | 总查询差 | 线性阶段 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 原版 | 0 | 0 | 0 | -0.029 | -18 | 0.000 |
| 改写 | 1 | 0 | 0 | -0.155 | -17 | 0.002 |

## adaptive 扩展分布（原版与改写合计）

| 扩展次数 | 输入数 | 证明数 | 累计重放反例数 | 析取选择变量数中位数 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 128 | 124 | 0 | 0 |
| 1 | 4 | 4 | 22 | 6 |
| 3 | 1 | 0 | 24 | 15 |

## 逐例结果

单元格显示原版状态和改写的 PROVED / VIOLATED / UNKNOWN 计数。

| 样例 | 参考标签 | `fixed` | `updates` | `guard` | `guard-branch` | `syntax` | `disjunctive` | `adaptive` | `adaptive-linear` | `spacer` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `code2inv_7` | 未定 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_9` | 未定 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_25` | 未定 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | UNKNOWN · 0/0/0 |
| `code2inv_30` | 未定 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 |
| `code2inv_35` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_36` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_37` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_38` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_40` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_41` | 未定 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_42` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_43` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_45` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_46` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_47` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_48` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_50` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_51` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_52` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_56` | 未定 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_61` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | VIOLATED · 0/4/0 |
| `code2inv_77` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_78` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_79` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_93` | 未定 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_103` | 未定 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 |
| `code2inv_114` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_124` | 未定 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `code2inv_132` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
