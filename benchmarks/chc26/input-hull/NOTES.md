# 独立输入采样

对每个入口用 Z3 枚举仿射包外的模型，在精确行消元的主元列上施加小范围采样界。派生变量与跨关系转移由原始约束决定。保留路径深度、点数、整数位数与求解时间上限。采样只参与提出候选。

同批使用冻结 sampled-hull（2a93d98）为主对照，M11.5（5c61373）为长期对照。每题每方法单核、10 秒、1 GiB，轮换先后顺序。确定判定在原规则上检查，计时后再用冻结 E5 重放。未运行最终留出集。

[逐题表](comparison.csv) · [分组成本](cost.csv) · [原始记录](runs.jsonl)

| Synthetic-Polynomial | 原题证明 | 换元证明 | 检错 | 累计秒 |
| --- | ---: | ---: | ---: | ---: |
| sampled-hull | 10/12 | 5/12 | 24/24 | 192.29 |
| M11.5 | 0/12 | 0/12 | 24/24 | 248.02 |
| input-hull | 12/12 | 12/12 | 24/24 | 155.99 |

26 项测试通过，重放 111 份证据。相对同批主对照新增 9 个证明，未丢判定，12 对换元均保留。总耗时降低 18.9%，共同解决的 39 题慢 1.44 秒。上一批 sampled-hull 有 16 个证明，单批差值受超时影响。本次同时去掉了跨位置的小坐标上界，因此不能把全部增益归因于入口处理。下一步以样本数量和核验开销为指标，避免在已饱和的专项上单看证明数。

## 复跑

使用本次提交的源码和空输出目录。仅审计已有记录时把 build 换为 benchmarks 并去掉 --run。

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves
python -m evaluation.hull_trials build/chc26/input-hull poly input-hull --workers 16 --offset 0 --run
```
