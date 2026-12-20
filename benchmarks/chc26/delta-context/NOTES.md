# 布尔分区的增量重算

沿用批量切分，跨重启复用投影向量和由状态帧、布尔位、守卫、分区键和边界共同确定的公式。分区改变时重新构造蕴涵闭包，不沿用旧可达结论。在同一轮内，仅当对应区域扩大时才重新检查之前无法启用的源点。多关系路径继承 early-hull。

同批使用冻结 sampled-hull（2a93d98）为主对照，M11.5（5c61373）为长期对照。每题每方法单核、10 秒、1 GiB，轮换先后顺序。确定判定在原规则上检查，计时后再用冻结 E5 重放。未运行最终留出集。

[53 题结果](RESULTS.md) · [47 题内部消融](probe.csv) · [缓存统计](effects.csv)

| 方法 | 证明 | 检错 | 墙钟秒 |
| --- | ---: | ---: | ---: |
| sampled-hull | 5 | 1 | 509.57 |
| M11.5 | 5 | 1 | 509.59 |
| batch-context | 7 | 1 | 508.30 |
| delta-context | 6 | 1 | 507.08 |

69 项测试通过，重放 27 份证据。在 47 个历史冲突加 6 个控制程序上，增量版相对主对照仅恢复 NetBSD，相对 batch-context 少证 string_concat-noarr。后者单独诊断时两者都在分区阶段耗尽预算，不能视为可复现的能力变化。

47 题诊断中命中 67860 次投影向量、3731 次区域公式，跳过 7830 次已知阻塞的源点检查。两版分别在 38 和 35 题进入重算。两者都重算的 34 题累计从 37.35 到 36.47 秒，内部循环 7055→6990，改善有限。切分数和搜索路径受时间影响，不能把全部时间差归给缓存。下一步减少无效分裂，利用历史需求点预测切分后是否还会覆盖目标。

## 复跑

使用本次提交的源码和空输出目录。仅审计已有记录时把 build 换为 benchmarks 并去掉 --run 和 --write。对 evaluation.chc_filter_cost 还需去掉 --workers 16。

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull tests.test_lean_hull tests.test_early_hull tests.test_delta_partition tests.test_batch_partition tests.test_chc_paths tests.test_chc_separators tests.test_context_reuse tests.test_prefix_filter
python -m evaluation.hull_trials build/chc26/delta-context filters batch-context delta-context --workers 16 --offset 0 --run
python -m evaluation.chc_filter_cost build/chc26/delta-context batch-context delta-context --workers 16
python -m evaluation.partition_effects build/chc26/delta-context --write
```
