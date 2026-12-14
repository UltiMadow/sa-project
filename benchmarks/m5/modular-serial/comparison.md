# M5 Synthetic-Modular差异复测

每个输入和方法独立启动进程，最多同时运行 1 个进程。每次 10 秒、128 轮。基线为同轮 M4.4 both-fresh，所有策略使用相同的性质候选、线性模板和时间门限。累计时间包含未定结果，不计输入生成、等价核验、进程启动及离线复核。

只重跑主实验中至少两种策略判定不同的输入。表中的比例仅适用于复测子集。

证明率只统计具有参考证明的安全输入。错误程序计入总耗时和查询数，在误证列单独核对。

| 方法 | 证明 | 证明率 | 新增 | 丢失 | 秒数 | 中位 ms | 查询 | 轮数 | 误证 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| both-fresh | 0/18 | 0.00% | 0 | 0 | 13.641 | 724.8 | 2,222 | 693 | 0 |
| parity | 3/18 | 16.67% | 3 | 0 | 12.414 | 735.8 | 2,071 | 641 | 0 |
| gcd | 18/18 | 100.00% | 18 | 0 | 1.554 | 72.8 | 815 | 251 | 0 |

## 分组对照

| 数据集或族 | 方法 | 获证 / 输入 | 含同余项的证明 | 秒数 | 查询 | 生成查询 | 选解查询 | 验证查询 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stride | both-fresh | 0/6 | 0 | 3.196 | 684 | 36 | 238 | 410 |
| stride | parity | 1/6 | 1 | 2.791 | 609 | 33 | 210 | 366 |
| stride | gcd | 6/6 | 6 | 0.387 | 202 | 18 | 55 | 129 |
| relation | both-fresh | 0/6 | 0 | 4.433 | 730 | 36 | 259 | 435 |
| relation | parity | 1/6 | 1 | 4.072 | 667 | 33 | 237 | 397 |
| relation | gcd | 6/6 | 6 | 0.479 | 234 | 18 | 71 | 145 |
| cycle | both-fresh | 0/6 | 0 | 6.012 | 808 | 24 | 266 | 518 |
| cycle | parity | 1/6 | 1 | 5.551 | 795 | 27 | 254 | 514 |
| cycle | gcd | 6/6 | 6 | 0.688 | 379 | 12 | 107 | 260 |

## 候选生成

只有普通合取选解失败后才尝试扩充。模数统计按加入池中的原子计数，发现时间已包含在总耗时中。含同余项不代表该项对证明不可或缺。

| 方法 | 触发输入 | 加入原子 | 步长筛除 | 入口筛除 | 含同余项的证明 | 去除后失效 | 发现查询 | 发现秒数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| parity | 18 | 12 | 0 | 0 | 3 | 3 | 6 | 0.014 |
| gcd | 18 | 30 | 0 | 0 | 18 | 18 | 6 | 0.013 |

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
| relation | relation_4 | 原版 | UNKNOWN / 40 | UNKNOWN / 42 | PROVED / 16 |
| relation | relation_5 | 原版 | UNKNOWN / 39 | UNKNOWN / 38 | PROVED / 10 |
| relation | relation_7 | 原版 | UNKNOWN / 35 | UNKNOWN / 37 | PROVED / 10 |
| relation | relation_8 | 原版 | UNKNOWN / 36 | UNKNOWN / 39 | PROVED / 18 |
| cycle | cycle_2 | 原版 | UNKNOWN / 30 | PROVED / 17 | PROVED / 17 |
| cycle | cycle_3 | 原版 | gate-1 / 50 | gate-1 / 48 | PROVED / 17 |
| cycle | cycle_4 | 原版 | gate-1 / 42 | gate-1 / 48 | PROVED / 18 |
| cycle | cycle_5 | 原版 | gate-1 / 45 | gate-1 / 48 | PROVED / 19 |
| cycle | cycle_7 | 原版 | gate-1 / 44 | gate-1 / 44 | PROVED / 19 |
| cycle | cycle_8 | 原版 | gate-1 / 45 | gate-1 / 44 | PROVED / 23 |
