# M5 Synthetic-Modular

每个输入和方法独立启动进程，最多同时运行 8 个进程。每次 10 秒、128 轮。基线为同轮 M4.4 both-fresh，所有策略使用相同的性质候选、线性模板和时间门限。累计时间包含未定结果，不计输入生成、等价核验、进程启动及离线复核。

证明率只统计具有参考证明的安全输入。错误程序计入总耗时和查询数，在误证列单独核对。

| 方法 | 证明 | 证明率 | 新增 | 丢失 | 秒数 | 中位 ms | 查询 | 轮数 | 误证 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| both-fresh | 0/24 | 0.00% | 0 | 0 | 28.317 | 1020.9 | 2,859 | 889 | 0 |
| parity | 3/24 | 12.50% | 3 | 0 | 28.137 | 1031.9 | 2,707 | 832 | 0 |
| gcd | 18/24 | 75.00% | 18 | 0 | 10.743 | 205.1 | 1,746 | 537 | 0 |

## 分组对照

| 数据集或族 | 方法 | 获证 / 输入 | 含同余项的证明 | 秒数 | 查询 | 生成查询 | 选解查询 | 验证查询 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stride | both-fresh | 0/6 | 0 | 6.845 | 684 | 36 | 238 | 410 |
| stride | parity | 1/6 | 1 | 6.146 | 609 | 33 | 210 | 366 |
| stride | gcd | 6/6 | 6 | 0.759 | 202 | 18 | 55 | 129 |
| relation | both-fresh | 0/6 | 0 | 8.715 | 664 | 36 | 227 | 401 |
| relation | parity | 1/6 | 1 | 8.947 | 612 | 33 | 212 | 367 |
| relation | gcd | 6/6 | 6 | 1.482 | 234 | 18 | 71 | 145 |
| cycle | both-fresh | 0/6 | 0 | 6.955 | 602 | 24 | 194 | 384 |
| cycle | parity | 1/6 | 1 | 6.467 | 570 | 27 | 179 | 364 |
| cycle | gcd | 6/6 | 6 | 2.307 | 379 | 12 | 107 | 260 |
| phase | both-fresh | 0/6 | 0 | 5.298 | 750 | 36 | 262 | 452 |
| phase | parity | 0/6 | 0 | 6.080 | 750 | 36 | 262 | 452 |
| phase | gcd | 0/6 | 0 | 5.597 | 750 | 36 | 262 | 452 |
| bug | both-fresh | 0/6 | 0 | 0.504 | 159 | 20 | 47 | 92 |
| bug | parity | 0/6 | 0 | 0.497 | 166 | 22 | 50 | 94 |
| bug | gcd | 0/6 | 0 | 0.597 | 181 | 22 | 55 | 104 |

## 候选生成

只有普通合取选解失败后才尝试扩充。模数统计按加入池中的原子计数，发现时间已包含在总耗时中。含同余项不代表该项对证明不可或缺。

| 方法 | 触发输入 | 加入原子 | 步长筛除 | 入口筛除 | 含同余项的证明 | 去除后失效 | 发现查询 | 发现秒数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| parity | 28 | 16 | 0 | 0 | 3 | 3 | 8 | 0.048 |
| gcd | 28 | 37 | 0 | 0 | 18 | 18 | 8 | 0.042 |

去除后失效指删掉当前证明中的全部全局同余项后，Z3 对其余合取找到了反例。这只检验该份证明的依赖性，不能排除另有纯线性证明。

## 逐输入结果

每格为判定或停机原因及候选轮数。

| 组别 | 程序 | 版本 | both-fresh | parity | gcd |
| --- | --- | --- | --- | --- | --- |
| stride | stride_2 | 原版 | UNKNOWN / 40 | PROVED / 12 | PROVED / 12 |
| stride | stride_3 | 原版 | UNKNOWN / 36 | UNKNOWN / 36 | PROVED / 10 |
| stride | stride_4 | 原版 | UNKNOWN / 35 | UNKNOWN / 37 | PROVED / 10 |
| stride | stride_5 | 原版 | UNKNOWN / 34 | UNKNOWN / 34 | PROVED / 10 |
| stride | stride_7 | 原版 | UNKNOWN / 32 | UNKNOWN / 32 | PROVED / 10 |
| stride | stride_8 | 原版 | UNKNOWN / 31 | UNKNOWN / 33 | PROVED / 9 |
| relation | relation_2 | 原版 | UNKNOWN / 40 | PROVED / 13 | PROVED / 13 |
| relation | relation_3 | 原版 | UNKNOWN / 39 | UNKNOWN / 39 | PROVED / 10 |
| relation | relation_4 | 原版 | gate-1 / 34 | gate-1 / 32 | PROVED / 16 |
| relation | relation_5 | 原版 | gate-1 / 33 | gate-1 / 33 | PROVED / 10 |
| relation | relation_7 | 原版 | UNKNOWN / 35 | UNKNOWN / 37 | PROVED / 10 |
| relation | relation_8 | 原版 | gate-1 / 31 | UNKNOWN / 39 | PROVED / 18 |
| cycle | cycle_2 | 原版 | gate-1 / 28 | PROVED / 17 | PROVED / 17 |
| cycle | cycle_3 | 原版 | gate-1 / 30 | gate-1 / 24 | PROVED / 17 |
| cycle | cycle_4 | 原版 | gate-1 / 29 | gate-1 / 32 | PROVED / 18 |
| cycle | cycle_5 | 原版 | gate-1 / 26 | gate-1 / 29 | PROVED / 19 |
| cycle | cycle_7 | 原版 | gate-1 / 37 | gate-1 / 32 | PROVED / 19 |
| cycle | cycle_8 | 原版 | gate-1 / 39 | gate-1 / 40 | PROVED / 23 |
| phase | phase_2 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | UNKNOWN / 38 |
| phase | phase_3 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | UNKNOWN / 38 |
| phase | phase_4 | 原版 | UNKNOWN / 39 | UNKNOWN / 39 | UNKNOWN / 39 |
| phase | phase_5 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | UNKNOWN / 38 |
| phase | phase_7 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | UNKNOWN / 38 |
| phase | phase_8 | 原版 | UNKNOWN / 38 | UNKNOWN / 38 | UNKNOWN / 38 |
| bug | bug_2 | 原版 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 |
| bug | bug_3 | 原版 | UNKNOWN / 10 | UNKNOWN / 10 | UNKNOWN / 10 |
| bug | bug_4 | 原版 | UNKNOWN / 7 | UNKNOWN / 7 | UNKNOWN / 9 |
| bug | bug_5 | 原版 | UNKNOWN / 8 | UNKNOWN / 8 | UNKNOWN / 8 |
| bug | bug_7 | 原版 | UNKNOWN / 11 | UNKNOWN / 12 | UNKNOWN / 12 |
| bug | bug_8 | 原版 | UNKNOWN / 7 | UNKNOWN / 7 | UNKNOWN / 10 |
