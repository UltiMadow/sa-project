# ICE 模式与 Spacer 对照

Python 3.13.12，Z3 4.15.4。每种方法对每个输入的求解预算为 10000 ms，ICE 模式另有 128 轮上限。
自适应模式最多使用 3 个符号析取子句。
adaptive-linear 最多合成 2 个新原子，系数与常数项绝对值上限 32。
每种方法评测 107 个原版和 408 个等价改写。原版的预先参考标签为 0 个安全、0 个错误、107 个未定。每次合成仅使用当前输入的候选常数。

原版及其改写在同一进程中串行求解，最多同时评测 8 个原版组。

## 证明率与换元保留率

保留率的分母是该方法已证明原版的全部改写。新增数统计原版未获证明、改写后获证明的输入。
安全子集依据评测前的参考标签统计。破折号表示无相应样本。证明率计入全部输入，只有 `PROVED` 计入分子。

| 方法 | 原版证明率 | 改写证明率 | 换元后保留 | 换元后新增 | 安全子集原版 | 安全子集改写 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `fixed` | 53/107 (49.5%) | 116/408 (28.4%) | 104/204 (51.0%) | 12 | — | — |
| `updates` | 65/107 (60.7%) | 179/408 (43.9%) | 172/252 (68.3%) | 7 | — | — |
| `guard` | 68/107 (63.6%) | 204/408 (50.0%) | 196/260 (75.4%) | 8 | — | — |
| `guard-branch` | 68/107 (63.6%) | 207/408 (50.7%) | 199/260 (76.5%) | 8 | — | — |
| `syntax` | 80/107 (74.8%) | 303/408 (74.3%) | 298/308 (96.8%) | 5 | — | — |
| `disjunctive` | 88/107 (82.2%) | 336/408 (82.4%) | 333/340 (97.9%) | 3 | — | — |
| `adaptive` | 88/107 (82.2%) | 336/408 (82.4%) | 333/340 (97.9%) | 3 | — | — |
| `adaptive-linear` | 95/107 (88.8%) | 366/408 (89.7%) | 363/368 (98.6%) | 3 | — | — |
| `spacer` | 86/107 (80.4%) | 340/408 (83.3%) | 327/332 (98.5%) | 13 | — | — |

## 求解耗时

耗时包括 ICE 的谓词生成、搜索和验证，或 Spacer 的 Horn 规则构造和可达性查询。统计覆盖全部求解状态，求解计时在输入准备和等价核验完成后开始。

| 方法 | 原版中位数（ms） | 改写中位数（ms） | 515 项总耗时（s） | 超时数（原版 / 改写） |
| --- | ---: | ---: | ---: | ---: |
| `fixed` | 44.4 | 72.2 | 242.82 | 0 / 1 |
| `updates` | 44.9 | 71.2 | 245.75 | 0 / 0 |
| `guard` | 45.8 | 73.4 | 245.85 | 0 / 1 |
| `guard-branch` | 46.5 | 72.1 | 222.26 | 0 / 0 |
| `syntax` | 47.1 | 73.0 | 111.21 | 0 / 0 |
| `disjunctive` | 54.6 | 84.2 | 122.02 | 0 / 0 |
| `adaptive` | 58.6 | 79.3 | 147.04 | 0 / 0 |
| `adaptive-linear` | 54.7 | 83.7 | 586.51 | 8 / 32 |
| `spacer` | 7.6 | 6.8 | 916.47 | 21 / 68 |

## 改写版的 ICE 搜索开销

各列为全部改写的中位数。新增列只计入与此前各阶段去重后保留的候选。查询数包含生成、选择和验证。

静态候选数包含显式生成的子句。自适应模式的左右选择变量单独统计。选择耗时含按需扩展和反例重放。

| 模式 | 静态候选数 | 新增原子 | 显式析取 | 搜索轮数 | Z3 查询数 | 选择耗时（ms） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `fixed` | 101 | 0 | 0 | 8 | 24 | 23.1 |
| `updates` | 101 | 0 | 0 | 8 | 27 | 22.4 |
| `guard` | 101.5 | 0 | 0 | 8 | 28 | 22.8 |
| `guard-branch` | 102 | 0 | 0 | 8 | 28 | 21.0 |
| `syntax` | 104.5 | 4 | 0 | 8 | 29.5 | 22.9 |
| `disjunctive` | 114 | 4 | 12 | 8 | 30 | 26.0 |
| `adaptive` | 104.5 | 4 | 0 | 8 | 30 | 27.3 |
| `adaptive-linear` | 104.5 | 4 | 0 | 9 | 31 | 27.3 |

## adaptive-linear 相对 adaptive 的逐输入变化

线性阶段计时包含重新编码反例、求解系数和后续验证，已计入总时间。

| 输入 | 进入线性阶段 | 新增证明 | 丢失证明 | 总耗时差 s | 总查询差 | 线性阶段 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 原版 | 19 | 7 | 0 | +93.133 | +1931 | 94.505 |
| 改写 | 72 | 30 | 0 | +346.344 | +7461 | 340.927 |

## adaptive 扩展分布（原版与改写合计）

| 扩展次数 | 输入数 | 证明数 | 累计重放反例数 | 析取选择变量数中位数 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 383 | 383 | 0 | 0 |
| 1 | 41 | 41 | 493 | 7 |
| 3 | 91 | 0 | 5486 | 27 |

## 逐例结果

单元格显示原版状态和改写的 PROVED / VIOLATED / UNKNOWN 计数。

| 样例 | 参考标签 | `fixed` | `updates` | `guard` | `guard-branch` | `syntax` | `disjunctive` | `adaptive` | `adaptive-linear` | `spacer` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `lam4inv_134` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_136` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_137` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_138` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_140` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_141` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_142` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_143` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_144` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_145` | 未定 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_146` | 未定 | UNKNOWN · 2/0/2 | UNKNOWN · 2/0/2 | UNKNOWN · 2/0/2 | UNKNOWN · 2/0/2 | UNKNOWN · 2/0/2 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_147` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_148` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_149` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_150` | 未定 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_152` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_154` | 未定 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_155` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_157` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_158` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_159` | 未定 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_163` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_165` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 3/0/1 | PROVED · 4/0/0 |
| `lam4inv_171` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_172` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_173` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_174` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 4/0/0 |
| `lam4inv_176` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 |
| `lam4inv_178` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_179` | 未定 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_180` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_181` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 |
| `lam4inv_182` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_183` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_184` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_186` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 4/0/0 |
| `lam4inv_187` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 3/0/1 |
| `lam4inv_189` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 0/0/4 |
| `lam4inv_190` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_191` | 未定 | UNKNOWN · 0/0/4 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_192` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 |
| `lam4inv_193` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 |
| `lam4inv_194` | 未定 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 4/0/0 |
| `lam4inv_196` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_197` | 未定 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_198` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_201` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_202` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_203` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_204` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_205` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_208` | 未定 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 |
| `lam4inv_209` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_210` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_211` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_219` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_220` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_221` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_222` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_229` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_237` | 未定 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_238` | 未定 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 1/0/3 |
| `lam4inv_239` | 未定 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_244` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_245` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 3/0/1 | PROVED · 4/0/0 |
| `lam4inv_249` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_250` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_251` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_254` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 |
| `lam4inv_255` | 未定 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 |
| `lam4inv_258` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_259` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_260` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_261` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_264` | 未定 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 2/0/2 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_265` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_266` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_267` | 未定 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_268` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_269` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_270` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 4/0/0 |
| `lam4inv_271` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_272` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_273` | 未定 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 | PROVED · 0/0/0 |
| `lam4inv_274` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_275` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_276` | 未定 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_277` | 未定 | UNKNOWN · 0/0/4 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_278` | 未定 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_281` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_282` | 未定 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_284` | 未定 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_285` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_286` | 未定 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_287` | 未定 | PROVED · 1/0/3 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_289` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_292` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_293` | 未定 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_294` | 未定 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | UNKNOWN · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_295` | 未定 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 |
| `lam4inv_296` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 |
| `lam4inv_297` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_298` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 |
| `lam4inv_299` | 未定 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | UNKNOWN · 0/0/4 |
| `lam4inv_305` | 未定 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 | UNKNOWN · 0/0/0 |
| `lam4inv_314` | 未定 | PROVED · 1/0/3 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `lam4inv_315` | 未定 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
