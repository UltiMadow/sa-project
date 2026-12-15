# M6 Synthetic-Modular

每项运行独立进程，每批最多 8 个进程，预算 10 秒与 128 轮。累计时间和查询包含未定结果，排除进程启动、换元核验和离线证明分析。新增与丢失均以同轮 gcd-phase 为直接对照。

证明率只使用已验证安全的 24 个输入或其中的复测子集，误证单列。

| 方法 | 获证 | 证明率 | 新增 | 丢失 | 误证 | 累计秒 | 中位 ms | 查询 | 轮数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| both-fresh | 0/24 | 0.00% | 0 | 24 | 0 | 17.072 | 613.3 | 3,161 | 983 |
| gcd-phase | 24/24 | 100.00% | 0 | 0 | 0 | 2.290 | 68.4 | 1,304 | 403 |
| M6.1 | 24/24 | 100.00% | 0 | 0 | 0 | 2.340 | 72.5 | 1,304 | 403 |
| M6.2 | 24/24 | 100.00% | 0 | 0 | 0 | 2.372 | 76.9 | 1,306 | 404 |
| M6 | 24/24 | 100.00% | 0 | 0 | 0 | 2.353 | 73.3 | 1,306 | 404 |

## 分组结果

| 组别 | 计数 | both-fresh | gcd-phase | M6.1 | M6.2 | M6 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| stride | 获证 | 0/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| stride | 累计秒 | 2.913 | 0.325 | 0.334 | 0.334 | 0.331 |
| stride | 查询 | 684 | 202 | 202 | 202 | 202 |
| relation | 获证 | 0/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| relation | 累计秒 | 4.121 | 0.430 | 0.466 | 0.484 | 0.457 |
| relation | 查询 | 730 | 234 | 234 | 234 | 234 |
| cycle | 获证 | 0/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| cycle | 累计秒 | 6.062 | 0.671 | 0.648 | 0.653 | 0.690 |
| cycle | 查询 | 838 | 379 | 379 | 381 | 381 |
| phase | 获证 | 0/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| phase | 累计秒 | 3.667 | 0.493 | 0.532 | 0.548 | 0.494 |
| phase | 查询 | 750 | 308 | 308 | 308 | 308 |
| bug | 获证 | 0/6 | 0/6 | 0/6 | 0/6 | 0/6 |
| bug | 累计秒 | 0.309 | 0.372 | 0.359 | 0.353 | 0.381 |
| bug | 查询 | 159 | 181 | 181 | 181 | 181 |

## M6 候选与证书

直接证明指由临时合取通过三个验证条件。删项失效只说明本份证明依赖新增项。分支排除要求循环守卫与分支条件可满足，加入已验证不变量后不可满足。

| 方法 | 启动输入 | 新增项 | 尝试轮数 | 直接证明 | 删项失效 | 排除分支的证明 | 构造与选解秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M6.1 | 13 | 0 | 0 | 0 | 0 | 0 | 0.003 |
| M6.2 | 13 | 1 | 1 | 0 | 0 | 0 | 0.003 |
| M6 | 13 | 1 | 1 | 0 | 0 | 0 | 0.003 |

## 判定差异及目标样例

各格为判定或停机原因及轮数。

| 组别 | 样例 | 改写 | both-fresh | gcd-phase | M6.1 | M6.2 | M6 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| stride | stride_2 | 原版 | UNKNOWN / 40 | PROVED / 12 | PROVED / 12 | PROVED / 12 | PROVED / 12 |
| stride | stride_3 | 原版 | UNKNOWN / 36 | PROVED / 10 | PROVED / 10 | PROVED / 10 | PROVED / 10 |
| stride | stride_4 | 原版 | UNKNOWN / 35 | PROVED / 10 | PROVED / 10 | PROVED / 10 | PROVED / 10 |
| stride | stride_5 | 原版 | UNKNOWN / 34 | PROVED / 10 | PROVED / 10 | PROVED / 10 | PROVED / 10 |
| stride | stride_7 | 原版 | UNKNOWN / 32 | PROVED / 10 | PROVED / 10 | PROVED / 10 | PROVED / 10 |
| stride | stride_8 | 原版 | UNKNOWN / 31 | PROVED / 9 | PROVED / 9 | PROVED / 9 | PROVED / 9 |
| relation | relation_2 | 原版 | UNKNOWN / 40 | PROVED / 13 | PROVED / 13 | PROVED / 13 | PROVED / 13 |
| relation | relation_3 | 原版 | UNKNOWN / 39 | PROVED / 10 | PROVED / 10 | PROVED / 10 | PROVED / 10 |
| relation | relation_4 | 原版 | UNKNOWN / 40 | PROVED / 16 | PROVED / 16 | PROVED / 16 | PROVED / 16 |
| relation | relation_5 | 原版 | UNKNOWN / 39 | PROVED / 10 | PROVED / 10 | PROVED / 10 | PROVED / 10 |
| relation | relation_7 | 原版 | UNKNOWN / 35 | PROVED / 10 | PROVED / 10 | PROVED / 10 | PROVED / 10 |
| relation | relation_8 | 原版 | UNKNOWN / 36 | PROVED / 18 | PROVED / 18 | PROVED / 18 | PROVED / 18 |
| cycle | cycle_2 | 原版 | UNKNOWN / 30 | PROVED / 17 | PROVED / 17 | PROVED / 18 | PROVED / 18 |
| cycle | cycle_3 | 原版 | gate-1 / 51 | PROVED / 17 | PROVED / 17 | PROVED / 17 | PROVED / 17 |
| cycle | cycle_4 | 原版 | gate-1 / 47 | PROVED / 18 | PROVED / 18 | PROVED / 18 | PROVED / 18 |
| cycle | cycle_5 | 原版 | gate-1 / 47 | PROVED / 19 | PROVED / 19 | PROVED / 19 | PROVED / 19 |
| cycle | cycle_7 | 原版 | gate-1 / 45 | PROVED / 19 | PROVED / 19 | PROVED / 19 | PROVED / 19 |
| cycle | cycle_8 | 原版 | gate-1 / 46 | PROVED / 23 | PROVED / 23 | PROVED / 23 | PROVED / 23 |
| phase | phase_2 | 原版 | UNKNOWN / 38 | PROVED / 14 | PROVED / 14 | PROVED / 14 | PROVED / 14 |
| phase | phase_3 | 原版 | UNKNOWN / 38 | PROVED / 16 | PROVED / 16 | PROVED / 16 | PROVED / 16 |
| phase | phase_4 | 原版 | UNKNOWN / 39 | PROVED / 16 | PROVED / 16 | PROVED / 16 | PROVED / 16 |
| phase | phase_5 | 原版 | UNKNOWN / 38 | PROVED / 16 | PROVED / 16 | PROVED / 16 | PROVED / 16 |
| phase | phase_7 | 原版 | UNKNOWN / 38 | PROVED / 16 | PROVED / 16 | PROVED / 16 | PROVED / 16 |
| phase | phase_8 | 原版 | UNKNOWN / 38 | PROVED / 17 | PROVED / 17 | PROVED / 17 | PROVED / 17 |
| bug | bug_2 | 原版 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 |
| bug | bug_3 | 原版 | UNKNOWN / 10 | UNKNOWN / 10 | UNKNOWN / 10 | UNKNOWN / 10 | UNKNOWN / 10 |
| bug | bug_4 | 原版 | UNKNOWN / 7 | UNKNOWN / 9 | UNKNOWN / 9 | UNKNOWN / 9 | UNKNOWN / 9 |
| bug | bug_5 | 原版 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 |
| bug | bug_7 | 原版 | UNKNOWN / 11 | UNKNOWN / 12 | UNKNOWN / 12 | UNKNOWN / 12 | UNKNOWN / 12 |
| bug | bug_8 | 原版 | UNKNOWN / 7 | UNKNOWN / 10 | UNKNOWN / 10 | UNKNOWN / 10 | UNKNOWN / 10 |
