# 按秩选择分区训练样本

在每个符号分区中对二次特征做整数消元。只有提升矩阵秩增加时才把新状态用于等式拟合。路径探索、符号界和原始规则验证仍覆盖全部相应状态或公式。

同批使用冻结 sampled-hull（2a93d98）为主对照，M11.5（5c61373）为长期对照。每题每方法单核、10 秒、1 GiB，轮换先后顺序。确定判定在原规则上检查，计时后再用冻结 E5 重放。未运行最终留出集。

[逐题表](comparison.csv) · [开销](cost.csv) · [单阶段消融](fit.csv) · [单阶段证据](fit.jsonl)

| Synthetic-Polynomial | 证明 / 24 | 换元保留 | 检错 / 24 | 累计秒 |
| --- | ---: | ---: | ---: | ---: |
| sampled-hull | 15 | 5/10 | 24 | 200.11 |
| M11.5 | 0 | 无分母 | 24 | 249.91 |
| input-hull | 23 | 11/12 | 24 | 163.84 |
| rank-hull | 24 | 12/12 | 24 | 163.10 |

29 项测试通过，冻结重放 158 份证据。主测比上一策略多 1 个证明，上一策略在前一批已有 24 个，不能归为表达能力提升。对 24 个安全题单独调用采样阶段，每题 1.5 秒。两种配置均证明全部，均有 3656 次查询和 12 次修正。计入每次重新拟合，训练行从 2077 减到 762（−63.3%），拟合总时间 274.91→155.56 ms（−43.4%），采样阶段合计 6017.93→5948.84 ms。后续重点转向避免重复核验及简化冗余原子。

## 复跑

使用本次提交的源码和空输出目录。仅审计已有记录时把 build 换为 benchmarks 并去掉 --run。

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull
python -m evaluation.hull_trials build/chc26/rank-hull poly input-hull rank-hull --workers 16 --offset 0 --run
python -m evaluation.hull_fit build/chc26/rank-hull --run
```
