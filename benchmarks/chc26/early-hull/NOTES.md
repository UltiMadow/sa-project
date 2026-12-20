# 提前调度分区摘要

在反向阶段完成图压缩后，对具有非常量位移或缺少常量末段的多关系小图，按剩余位置预算提前尝试精简二次摘要。预留 1 秒后取余量的三分之一，低于 500 ms 时保留原调度，上限 1500 ms。提前尝试失败不会重复占用晚期时隙。

同批使用冻结 sampled-hull（2a93d98）为主对照，M11.5（5c61373）为长期对照。每题每方法单核、10 秒、1 GiB，轮换先后顺序。确定判定在原规则上检查，计时后再用冻结 E5 重放。未运行最终留出集。

[多关系主表](RESULTS.md) · [合成专项](poly/cost.csv) · [判定差异与关键耗时](scheduling.csv)

| 方法 | 多关系证明 / 140 | 检错 / 59 | 墙钟秒 | 合成证明 / 24 | 检错 / 24 | 墙钟秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| sampled-hull | 128 | 59 | 483.03 | 13 | 24 | 215.42 |
| M11.5 | 125 | 59 | 484.27 | 0 | 24 | 251.03 |
| lean-hull | 128 | 59 | 479.04 | 20 | 24 | 206.74 |
| early-hull | 129 | 59 | 467.16 | 24 | 24 | 119.95 |

34 项测试通过，另复核调度触发条件。两组分别重放 746 和 153 份证据。相对主对照，多关系共同解决的 187 题少用 13.50 秒，新增 HOLA/21 走既有路径。没有丢失原有判定。对照 lean-hull，恢复 024-horn，共同解决的 187 题少用 7.26 秒。O3_MultCommutative 从 6.92 降到 5.10 秒，square_twice_safe 从 9.11 降到 4.58 秒。

专项中提前调度的 12 对换元均保留，和 lean-hull 共同解决的 44 题节省 69.91 秒。此前 lean-hull 也曾证明全部安全题，超时变化不代表表达能力提高。推荐保留此调度作为候选，后续单独试验布尔上下文优化，最后统一复测。

## 复跑

使用本次提交的源码和空输出目录。仅审计已有记录时把 build 换为 benchmarks 并去掉 --run 和 --write。

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull tests.test_lean_hull tests.test_early_hull
python -m evaluation.hull_trials build/chc26/early-hull multi lean-hull early-hull --workers 16 --offset 0 --run
python -m evaluation.hull_trials build/chc26/early-hull/poly poly lean-hull early-hull --workers 16 --run
python -m evaluation.hull_schedule build/chc26/early-hull --write
```
