# 冻结前开发集消融与稳定性

保留 sampled-hull 为主版本，quadratic-chc 为长期对照，early-hull 为多关系性能候选，conflict-cuts 为布尔分区实验。hull-release 是评测目录名。主测、复测和独立合成专项分别统计。审计既有结果时需要同时去掉 --run 和 --write。

同批使用冻结 sampled-hull（2a93d98）为主对照，M11.5（5c61373）为长期对照。每题每方法单核、10 秒、1 GiB，轮换先后顺序。确定判定在原规则上检查，计时后再用冻结 E5 重放。未运行最终留出集。

[805 题结果](RESULTS.md) · [逐题](comparison.csv) · [分结构](cost.csv) · [配对差异](ablation.csv) · [多阶段消融](stages.csv) · [复测原始判定](retest.csv) · [稳定性](stability.csv) · [外部参照](reference.csv) · [外部差集](external.csv) · [变化和残余](changes.csv)

## 固定协议

本轮候选来自 4d38890。基准和方法都在运行前固定。805 个开发程序中有 528 个参考安全、265 个参考错误、12 个弱参考。后者全部未决，仍计入总解决率的分母。16 槽主测，每题每版独立启动，包含前端、搜索与原始规则核验。同题同核，按散列轮换顺序。复测 12 槽，另换两次先后次序。墙钟为逐题求和，不代表批次实际耗时。冻结 E5 在计时后重放了主测的 2791 份和两轮复测的 131 份有效证据。报告保留所有超时，复测不覆盖主测。

| 方法 | 证明 / 528 | 检错 / 265 | 解决 / 805 | 组等权 | 墙钟秒 | CPU 秒 | PAR-2 秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sampled-hull | 434 | 265 | 699 | 73.84% | 2179.23 | 2102.58 | 4.024 |
| quadratic-chc（M11.5） | 431 | 265 | 696 | 72.91% | 2171.66 | 2098.34 | 4.052 |
| early-hull | 434 | 265 | 699 | 74.14% | 2163.08 | 2087.15 | 4.004 |
| conflict-cuts | 432 | 265 | 697 | 73.80% | 2174.67 | 2100.22 | 4.043 |

相对同批 sampled-hull，early-hull 同为 82.20% 证明率、86.83% 总解决率。新增 HOLA/21 和 024-horn，丢失 gulwani_cegar2 和 HOLA/22。只有 024-horn 的新增证明直接用了二次摘要。共同解决的 697 题累计节省 14.78 秒，逐题中位节省 4.47 ms。全体省 16.15 秒（0.74%）。相对 M11.5 多证 4 个、丢失 1 个，净增 3 个。上一批 sampled-hull 归档的 437 个证明来自另一批运行，不能作为本批起点。

| 结构 | 数量 | sampled-hull 证明 | early-hull 证明 | conflict-cuts 证明 | 三者各自检错 | early-hull 剩余参考安全 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 纯整数 | 62 | 45 | 45 | 45 | 4 | 11 |
| 布尔混合 | 542 | 262 | 261 | 261 | 202 | 71 |
| 多关系 | 201 | 127 | 128 | 126 | 59 | 12 |

early-hull 在多关系上累计省 18.28 秒。conflict-cuts 和 early-hull 在 542 个布尔混合程序上逐题判定相同，前者累计多花 6.52 秒。两者主测所有判定差异都在多关系路径，那里使用同一套摘要逻辑。不能把多关系上的得失解释为布尔谓词选择带来的改进。

## 稳定性与复测

12 个既有压力题、4 个历史二次阶段直接证明、2 个布尔边界程序构成固定的 18 题。再加入发生主测差异的其余两题 HOLA/22 和 s_multipl_22。以下成功次数均含主测和两轮补测。固定集具有选择偏差，20 题扩展集还依赖本次主测结果，均不能外推为整体成功概率。

| 方法 | 固定 18 题成功 / 54 | 固定集中三次均成功 | 20 题成功 / 60 | 有波动的题 / 20 | 二次四题成功 / 12 | 二次四题秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| sampled-hull | 41 | 10 | 47 | 6 | 11 | 86.70 |
| M11.5 | 32 | 8 | 37 | 5 | 0 | 120.00 |
| early-hull | 42 | 11 | 47 | 6 | 12 | 54.86 |
| conflict-cuts | 46 | 10 | 51 | 9 | 10 | 64.65 |

early-hull 在 O3_MultCommutative、012-horn、024-horn 和 square_twice_safe 三轮均成功，合计用时降低 36.7%。HOLA/21 从主对照 0/3 到 3/3，HOLA/22 从 3/3 到 2/3，gulwani_cegar2 从 1/3 到 0/3。conflict-cuts 在 gulwani_cegar2 和 string_concat-noarr 均为 2/3，另两版较弱，但波动题数更多。保留 sampled-hull 为主版本，优先考虑 early-hull 作为性能候选。布尔方案仍需进一步稳定性验证。

## 外部参照

外部方法来自同一开发集的历史归档，未在本轮重新计时。单核 Spacer 为 418 证和 262 检错。Golem 四个单核引擎中最多为 402 证和 263 检错，四核组合为 433 证和 263 检错。Eldarica 为 249 证和 76 检错。单核外部方法的证明并集有 473 项，与 early-hull 共有 421 项，外部独有 52 项、early-hull 独有 13 项。并集不具备单方法的预算。开发集被用于迭代，以上数据不代表未见程序上的排名。

## 同批合成消融

[原始证据](poly/runs.jsonl) · [分族成本](poly/cost.csv) · [逐题](poly/comparison.csv)

| 方法 | 原版证明 / 12 | 换元证明 / 12 | 检错 / 24 | 累计秒 |
| --- | ---: | ---: | ---: | ---: |
| quadratic-chc | 0 | 0 | 24 | 248.54 |
| sampled-hull | 10 | 5 | 24 | 195.84 |
| input-hull | 12 | 12 | 24 | 166.91 |
| rank-hull | 12 | 12 | 24 | 168.98 |
| lean-hull | 12 | 12 | 24 | 166.52 |
| early-hull | 12 | 12 | 24 | 105.93 |

六种策略同批重放 255 份证据。相对 sampled-hull，独立输入采样新增 9 个证明，换元后保留率由 5/10 到 12/12。按秩筛选的拟合时间在[单阶段消融](../rank-hull/NOTES.md)下降，但本批端到端反而多用 2.07 秒。精简检查相对按秩版本省 2.47 秒。提前调度相对精简检查省 60.59 秒，相对 sampled-hull 省 45.9%。此专项只有 12 组基础参数及其变体，单独报告，不与公开程序集相加。

## 复现注意事项

全套 944 项测试通过。开发集的最终留出部分未用于筛选、调度或验证。六版本和四版本对照的候选均使用同一份求解器源码。需保留 Git 历史以提取冻结对照。审计既有归档时将下列命令的 build/chc26 替换为 benchmarks/chc26 并去掉 --run 和 --write。保留 --workers 可重放各轮证据，去掉后仅重算表格。stages.csv 中最后三行复算早期同批实验，未跨批相减。


## 复跑

使用本次提交的源码和空输出目录。仅审计已有记录时把 build 换为 benchmarks 并去掉 --run。

```bash
python -m unittest discover -s tests
python -m evaluation.hull_trials build/chc26/hull-release dev early-hull conflict-cuts --workers 16 --offset 0 --run
python -m evaluation.hull_release build/chc26/hull-release --workers 12 --run
python -m evaluation.hull_trials build/chc26/hull-release/poly poly input-hull rank-hull lean-hull early-hull --workers 16 --run
python -m evaluation.hull_ablation build/chc26/hull-release --write
```
