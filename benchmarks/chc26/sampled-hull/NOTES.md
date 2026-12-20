# 分区二次摘要对照

[主测汇总](RESULTS.md) · [成本](cost.csv) · [差异复测](retest.csv) · [模板消融](features.csv) · [消融证书](features.jsonl)

在 201 个多关系开发程序上同批对照冻结的 M11.5，16 个工作进程，每题每方法单核、1 GiB、10 秒。主测的 366 份结果均由冻结核验器重放。42 项相关测试通过。

| 方法 | 证明 / 140 | 检错 / 59 | 未决 | 累计墙钟 s | 共同解决 181 题 s |
| --- | ---: | ---: | ---: | ---: | ---: |
| M11.5 | 122 | 59 | 20 | 502.70 | 302.70 |
| 分区二次摘要 | 126 | 59 | 16 | 489.92 | 300.58 |

同批新增 4 个证明，未丢证明或错误检出。对照和历史归档有不同判定的 8 题追加两轮，复测不替换主测。O3_MultCommutative、012-horn 和 square_twice_safe 均从 0/3 变为 3/3，实际走过新算法。它们也是[原差集](../quadratic/changes.csv)里外部证明数为零的三个多关系样例。HOLA/03 从 2/3 到 3/3，属于原路径的时间波动。比对历史归档时注意当时基线有 125 个证明，不能把两次主测的净差解释为算法增益。

## 定位改进来源

在原 15 个多关系未证明程序中，按原关系最大元数 3 至 5 筛出 5 个，独立进程直接调用新阶段，限时 1.5 秒，检查所有成功证书。全局模式保留自适应乘积选择，后三列均开启符号分区。数字为成功用时 ms。

| 输入 | 不分区 | 仅平方 | 含交叉项 | 自适应 |
| --- | ---: | ---: | ---: | ---: |
| O3_MultCommutative | 335 | 未证 | 314 | 322 |
| array_fill1_even_odd | 未证 | 未证 | 未证 | 未证 |
| 024-horn | 未证 | 520 | 超时 | 527 |
| 012-horn | 未证 | 468 | 429 | 468 |
| square_twice_safe | 未证 | 未证 | 518 | 515 |

平方和交叉项各有适用场景。024-horn 单阶段可解，端到端主测仍超时，不能把直接调用加到主测里。下一步用独立构造、有参考证书的正反例检验这种选择，并在全部开发程序上统计时间波动。未使用最终留出集。

```bash
python -m evaluation.chc_next build/chc26/sampled-hull sampled-hull multi --workers 16 --repeat 2 --run
python -m evaluation.chc_hull_probe build/chc26/sampled-hull --run
python -m evaluation.chc_hull_probe benchmarks/chc26/sampled-hull
```
