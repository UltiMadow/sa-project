# 利用冲突轨迹选择局部谓词

按时间顺序只使用需求点出现前的支持点。对省略的布尔位、差分界和双原子析取做一次局部切分模拟，检查和需求点同侧的支持点重新合并后是否还覆盖它。优先排除多个冲突并减少非空分区数量，每轮至多选择两个位置。两个分支都保留，模拟结果仅作为选择依据。

同批使用冻结 sampled-hull（2a93d98）为主对照，M11.5（5c61373）为长期对照。每题每方法单核、10 秒、1 GiB，轮换先后顺序。确定判定在原规则上检查，计时后再用冻结 E5 重放。未运行最终留出集。

[主测](RESULTS.md) · [分区计时](probe.csv) · [选择统计](effects.csv)

| 53 个开发程序 | 证明 | 检错 | 累计秒 |
| --- | ---: | ---: | ---: |
| sampled-hull | 4 | 0 | 517.47 |
| M11.5 | 3 | 0 | 521.71 |
| delta-context | 5 | 0 | 516.95 |
| conflict-cuts | 4 | 1 | 515.19 |

73 项测试通过，重放 17 份证据。相对主对照，增加 MESI 证明和 Gas 检错，丢失 string_concat-noarr。相对 delta-context 还少证 gulwani_cegar2。两者在单独插桩时都被 conflict-cuts 证明，诊断不替换正式结果。

47 题诊断共评价 11000 个选项，采用 272 次切分，其中 12 个直接布尔位、108 个双原子析取。delta-context 用了 387 次切分。完成重算从 81 次到 111 次，双方均进入重算的 38 题合计从 40.50 到 39.62 秒。总分区用时却从 46.72 到 47.01 秒，单次主测没有稳定优势。保留为实验分支，在完整回归中与仅改变多关系调度的 early-hull 分开比较。

## 复跑

使用本次提交的源码和空输出目录。仅审计已有记录时把 build 换为 benchmarks 并去掉 --run 和 --write。对 evaluation.chc_filter_cost 还需去掉 --workers 16。

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull tests.test_lean_hull tests.test_early_hull tests.test_delta_partition tests.test_batch_partition tests.test_chc_paths tests.test_chc_separators tests.test_context_reuse tests.test_prefix_filter tests.test_conflict_cuts
python -m evaluation.hull_trials build/chc26/conflict-cuts filters delta-context conflict-cuts --workers 16 --offset 0 --run
python -m evaluation.chc_filter_cost build/chc26/conflict-cuts delta-context conflict-cuts --workers 16
python -m evaluation.partition_effects build/chc26/conflict-cuts --write
```
