# M5.3 Synthetic-Modular

每个输入和方法独立启动进程，最多同时运行 8 个进程。每次 10 秒、128 轮。基线为同轮 M4.4 both-fresh，所有策略使用相同的性质候选、线性模板和时间门限。累计时间包含未定结果，不计输入生成、等价核验、进程启动及离线复核。

证明率只统计具有参考证明的安全输入。错误程序计入总耗时和查询数，在误证列单独核对。

| 方法 | 证明 | 证明率 | 新增 | 丢失 | 秒数 | 中位 ms | 查询 | 轮数 | 误证 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| both-fresh | 0/24 | 0.00% | 0 | 0 | 15.712 | 544.6 | 3,204 | 997 | 0 |
| gcd | 18/24 | 75.00% | 18 | 0 | 4.854 | 63.9 | 1,746 | 537 | 0 |
| gcd-phase | 24/24 | 100.00% | 24 | 0 | 2.065 | 59.2 | 1,304 | 403 | 0 |

相对同轮全局 gcd，gcd-phase 新增 6 个证明，丢失 0 个证明。

## 分组对照

| 数据集或族 | 方法 | 获证 / 输入 | 含同余项的证明 | 秒数 | 查询 | 生成查询 | 选解查询 | 验证查询 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stride | both-fresh | 0/6 | 0 | 2.591 | 684 | 36 | 238 | 410 |
| stride | gcd | 6/6 | 6 | 0.311 | 202 | 18 | 55 | 129 |
| stride | gcd-phase | 6/6 | 6 | 0.311 | 202 | 18 | 55 | 129 |
| relation | both-fresh | 0/6 | 0 | 3.632 | 730 | 36 | 259 | 435 |
| relation | gcd | 6/6 | 6 | 0.385 | 234 | 18 | 71 | 145 |
| relation | gcd-phase | 6/6 | 6 | 0.384 | 234 | 18 | 71 | 145 |
| cycle | both-fresh | 0/6 | 0 | 6.052 | 881 | 24 | 291 | 566 |
| cycle | gcd | 6/6 | 6 | 0.588 | 379 | 12 | 107 | 260 |
| cycle | gcd-phase | 6/6 | 6 | 0.604 | 379 | 12 | 107 | 260 |
| phase | both-fresh | 0/6 | 0 | 3.198 | 750 | 36 | 262 | 452 |
| phase | gcd | 0/6 | 0 | 3.271 | 750 | 36 | 262 | 452 |
| phase | gcd-phase | 6/6 | 6 | 0.450 | 308 | 24 | 86 | 198 |
| bug | both-fresh | 0/6 | 0 | 0.239 | 159 | 20 | 47 | 92 |
| bug | gcd | 0/6 | 0 | 0.298 | 181 | 22 | 55 | 104 |
| bug | gcd-phase | 0/6 | 0 | 0.315 | 181 | 22 | 55 | 104 |

## 候选生成

只有普通合取选解失败后才尝试扩充。模数统计按加入池中的原子计数，发现时间已包含在总耗时中。含同余项不代表该项对证明不可或缺。

| 方法 | 触发输入 | 全局原子 | 步长筛除 | 入口筛除 | 含同余项的证明 | 去除后失效 | 全局发现查询 | 全局发现秒数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| gcd | 28 | 37 | 0 | 0 | 18 | 18 | 8 | 0.016 |
| gcd-phase | 28 | 37 | 0 | 0 | 24 | 24 | 8 | 0.017 |

下表单独统计条件同余。只有全部全局候选无法拟合当前 ICE 样本时才触发。样本不相容指加入建议项后仍找不到符合已有反例的合取。

| 触发输入 | 提议原子 | 样本不相容输入 | 加入原子 | 含条件同余的证明 | 只去除条件项后失效 | 发现查询 | 发现秒数 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 9 | 0 | 9 | 6 | 6 | 6 | 0.017 |

去除后失效指删掉当前证明中的全部同余项后，Z3 对其余合取找到了反例。这只检验该份证明的依赖性，不能排除另有纯线性证明。

## 逐输入结果

每格为判定或停机原因及候选轮数。

| 组别 | 程序 | 版本 | both-fresh | gcd | gcd-phase |
| --- | --- | --- | --- | --- | --- |
| stride | stride_2 | 原版 | UNKNOWN / 40 | PROVED / 12 | PROVED / 12 |
| stride | stride_3 | 原版 | UNKNOWN / 36 | PROVED / 10 | PROVED / 10 |
| stride | stride_4 | 原版 | UNKNOWN / 35 | PROVED / 10 | PROVED / 10 |
| stride | stride_5 | 原版 | UNKNOWN / 34 | PROVED / 10 | PROVED / 10 |
| stride | stride_7 | 原版 | UNKNOWN / 32 | PROVED / 10 | PROVED / 10 |
| stride | stride_8 | 原版 | UNKNOWN / 31 | PROVED / 9 | PROVED / 9 |
| relation | relation_2 | 原版 | UNKNOWN / 40 | PROVED / 13 | PROVED / 13 |
| relation | relation_3 | 原版 | UNKNOWN / 39 | PROVED / 10 | PROVED / 10 |
| relation | relation_4 | 原版 | UNKNOWN / 40 | PROVED / 16 | PROVED / 16 |
| relation | relation_5 | 原版 | UNKNOWN / 39 | PROVED / 10 | PROVED / 10 |
| relation | relation_7 | 原版 | UNKNOWN / 35 | PROVED / 10 | PROVED / 10 |
| relation | relation_8 | 原版 | UNKNOWN / 36 | PROVED / 18 | PROVED / 18 |
| cycle | cycle_2 | 原版 | UNKNOWN / 30 | PROVED / 17 | PROVED / 17 |
| cycle | cycle_3 | 原版 | gate-1 / 52 | PROVED / 17 | PROVED / 17 |
| cycle | cycle_4 | 原版 | gate-1 / 49 | PROVED / 18 | PROVED / 18 |
| cycle | cycle_5 | 原版 | gate-1 / 51 | PROVED / 19 | PROVED / 19 |
| cycle | cycle_7 | 原版 | gate-1 / 49 | PROVED / 19 | PROVED / 19 |
| cycle | cycle_8 | 原版 | gate-1 / 49 | PROVED / 23 | PROVED / 23 |
| phase | phase_2 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | PROVED / 14 |
| phase | phase_3 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | PROVED / 16 |
| phase | phase_4 | 原版 | UNKNOWN / 39 | UNKNOWN / 39 | PROVED / 16 |
| phase | phase_5 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | PROVED / 16 |
| phase | phase_7 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | PROVED / 16 |
| phase | phase_8 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | PROVED / 17 |
| bug | bug_2 | 原版 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 |
| bug | bug_3 | 原版 | UNKNOWN / 10 | UNKNOWN / 10 | UNKNOWN / 10 |
| bug | bug_4 | 原版 | UNKNOWN / 7 | UNKNOWN / 9 | UNKNOWN / 9 |
| bug | bug_5 | 原版 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 |
| bug | bug_7 | 原版 | UNKNOWN / 11 | UNKNOWN / 12 | UNKNOWN / 12 |
| bug | bug_8 | 原版 | UNKNOWN / 7 | UNKNOWN / 10 | UNKNOWN / 10 |
