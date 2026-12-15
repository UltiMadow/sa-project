# LoopInv 开发集消融对照

每节使用同一轮 828 个输入的配对结果。新增和丢失均相对该节指定的对照。不同节的运行时间和个别超时可能变化，请在同一节内比较。下表复用历史记录，两个泛化评测子集均未用于消融。

纳入 Code2Inv-Core（60）、Code2Inv-Extended-Dev（133）、Synthetic-Challenge（120）、LaM4Inv-Linear-Dev（515）。

## 性质引导与反馈复用

以 LoopInv (Adaptive Search) 为对照。[对应原始记录](../m44/dev/results.csv)

| 配置 | 获证 | 新增 | 丢失 | 累计秒 | 查询 |
| --- | ---: | ---: | ---: | ---: | ---: |
| LoopInv (Adaptive Search) | 752/828 | 0 | 0 | 254.816 | 30,377 |
| LoopInv (Postcondition) | 762/828 | 12 | 2 | 231.315 | 25,316 |
| LoopInv (Property Guidance) | 767/828 | 16 | 1 | 221.564 | 26,704 |
| LoopInv (Feedback Reuse) | 764/828 | 15 | 3 | 255.131 | 25,655 |

## 固定模数与自动发现

以 LoopInv (Property Guidance) 为对照。[对应原始记录](../m5/dev/results.csv)

| 配置 | 获证 | 新增 | 丢失 | 累计秒 | 查询 |
| --- | ---: | ---: | ---: | ---: | ---: |
| LoopInv (Property Guidance) | 767/828 | 0 | 0 | 221.006 | 26,520 |
| LoopInv (Parity) | 769/828 | 6 | 4 | 257.011 | 28,711 |
| LoopInv (Global Congruences) | 772/828 | 6 | 1 | 235.009 | 30,792 |

## 全局与条件同余

以 LoopInv (Global Congruences) 为对照。[对应原始记录](../m5/phase/dev/results.csv)

| 配置 | 获证 | 新增 | 丢失 | 累计秒 | 查询 |
| --- | ---: | ---: | ---: | ---: | ---: |
| LoopInv (Property Guidance) | 767/828 | 1 | 6 | 221.705 | 26,619 |
| LoopInv (Global Congruences) | 772/828 | 0 | 0 | 224.189 | 30,770 |
| LoopInv (Conditional Congruences) | 775/828 | 4 | 1 | 216.327 | 30,650 |

## 守恒方向与分支辅助界

以 LoopInv (Conditional Congruences) 为对照。[对应原始记录](../m6/dev/results.csv)

| 配置 | 获证 | 新增 | 丢失 | 累计秒 | 查询 |
| --- | ---: | ---: | ---: | ---: | ---: |
| LoopInv (Property Guidance) | 768/828 | 3 | 9 | 212.554 | 26,649 |
| LoopInv (Conditional Congruences) | 774/828 | 0 | 0 | 205.464 | 30,624 |
| LoopInv (Conserved Equalities) | 778/828 | 4 | 0 | 185.732 | 29,237 |
| LoopInv (Branch Bounds) | 782/828 | 8 | 0 | 156.184 | 27,170 |
| LoopInv (Affine Relations) | 784/828 | 11 | 1 | 147.557 | 26,174 |

## 分支条件等式

以 LoopInv (Affine Relations) 为对照。[对应原始记录](../m63/dev/results.csv)

| 配置 | 获证 | 新增 | 丢失 | 累计秒 | 查询 |
| --- | ---: | ---: | ---: | ---: | ---: |
| LoopInv (Property Guidance) | 768/828 | 0 | 17 | 199.037 | 26,790 |
| LoopInv (Affine Relations) | 785/828 | 0 | 0 | 125.278 | 26,224 |
| LoopInv | 788/828 | 3 | 0 | 95.091 | 24,513 |
