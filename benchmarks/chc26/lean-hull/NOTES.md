# 精简二次候选与核验

当分区中某列为常量或与已有列相同时，等式基已经蕴含这些关系，省去重复列的符号界。对通过入口和转移检查且未改变的候选，仅继续检查错误出口。序列化和恢复后仍在原程序上做完整核验。

同批使用冻结 sampled-hull（2a93d98）为主对照，M11.5（5c61373）为长期对照。每题每方法单核、10 秒、1 GiB，轮换先后顺序。确定判定在原规则上检查，计时后再用冻结 E5 重放。未运行最终留出集。

[逐题结果](comparison.csv) · [分组成本](cost.csv) · [阶段消融](fit.csv)

| Synthetic-Polynomial | 证明 / 24 | 换元保留 | 检错 / 24 | 累计秒 |
| --- | ---: | ---: | ---: | ---: |
| sampled-hull | 16 | 6/10 | 24 | 187.54 |
| M11.5 | 0 | 无分母 | 24 | 247.44 |
| rank-hull | 23 | 11/12 | 24 | 159.01 |
| lean-hull | 24 | 12/12 | 24 | 155.13 |

32 项测试通过，159 份证据已重放。主测比同批主对照多 8 个证明，共同解决的 40 题节省 5.09 秒。两种新方法直接调用阶段均证 24 题。训练行数和修正次数均相同，简化去掉 166 个符号界，少做 96 次查询（每题 4 次），合计耗时从 5992.96 到 4657.29 ms，减少 22.3%。两个优化同时开启，没有拆分各自的时间收益。端到端仍需约 155 秒，下一步提前调度合适的小图，观察公开开发集是否回退。

## 复跑

使用本次提交的源码和空输出目录。仅审计已有记录时把 build 换为 benchmarks 并去掉 --run。

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull tests.test_lean_hull
python -m evaluation.hull_trials build/chc26/lean-hull poly rank-hull lean-hull --workers 16 --offset 0 --run
python -m evaluation.hull_fit build/chc26/lean-hull --run
```
