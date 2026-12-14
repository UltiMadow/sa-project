# M5 Synthetic-Modular（候选筛选）差异复测

每个输入和方法独立启动进程，最多同时运行 1 个进程。每次 10 秒、128 轮。基线为同轮 M4.4 both-fresh，所有策略使用相同的性质候选、线性模板和时间门限。累计时间包含未定结果，不计输入生成、等价核验、进程启动及离线复核。

只重跑主实验中至少两种策略判定不同的输入。表中的比例仅适用于复测子集。

证明率只统计具有参考证明的安全输入。错误程序计入总耗时和查询数，在误证列单独核对。

| 方法 | 证明 | 证明率 | 新增 | 丢失 | 秒数 | 中位 ms | 查询 | 轮数 | 误证 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| both-fresh | 0/18 | 0.00% | 0 | 0 | 12.092 | 563.8 | 2,301 | 719 | 0 |
| gcd | 18/18 | 100.00% | 18 | 0 | 1.264 | 62.7 | 815 | 251 | 0 |
| gcd-screened | 18/18 | 100.00% | 18 | 0 | 1.257 | 61.2 | 841 | 253 | 0 |

## 分组对照

| 数据集或族 | 方法 | 获证 / 输入 | 含同余项的证明 | 秒数 | 查询 | 生成查询 | 选解查询 | 验证查询 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stride | both-fresh | 0/6 | 0 | 2.575 | 684 | 36 | 238 | 410 |
| stride | gcd | 6/6 | 6 | 0.298 | 202 | 18 | 55 | 129 |
| stride | gcd-screened | 6/6 | 6 | 0.302 | 208 | 24 | 55 | 129 |
| relation | both-fresh | 0/6 | 0 | 3.488 | 730 | 36 | 259 | 435 |
| relation | gcd | 6/6 | 6 | 0.399 | 234 | 18 | 71 | 145 |
| relation | gcd-screened | 6/6 | 6 | 0.387 | 240 | 24 | 71 | 145 |
| cycle | both-fresh | 0/6 | 0 | 6.029 | 887 | 24 | 293 | 570 |
| cycle | gcd | 6/6 | 6 | 0.568 | 379 | 12 | 107 | 260 |
| cycle | gcd-screened | 6/6 | 6 | 0.568 | 393 | 18 | 109 | 266 |

## 候选生成

只有普通合取选解失败后才尝试扩充。模数统计按加入池中的原子计数，发现时间已包含在总耗时中。含同余项不代表该项对证明不可或缺。

| 方法 | 触发输入 | 加入原子 | 步长筛除 | 入口筛除 | 含同余项的证明 | 去除后失效 | 发现查询 | 发现秒数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| gcd | 18 | 30 | 0 | 0 | 18 | 18 | 6 | 0.010 |
| gcd-screened | 18 | 27 | 3 | 0 | 18 | 18 | 24 | 0.026 |

去除后失效指删掉当前证明中的全部全局同余项后，Z3 对其余合取找到了反例。这只检验该份证明的依赖性，不能排除另有纯线性证明。

## 逐输入结果

每格为判定或停机原因及候选轮数。

| 组别 | 程序 | 版本 | both-fresh | gcd | gcd-screened |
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
| cycle | cycle_4 | 原版 | gate-1 / 51 | PROVED / 18 | PROVED / 19 |
| cycle | cycle_5 | 原版 | gate-1 / 52 | PROVED / 19 | PROVED / 19 |
| cycle | cycle_7 | 原版 | gate-1 / 49 | PROVED / 19 | PROVED / 19 |
| cycle | cycle_8 | 原版 | gate-1 / 48 | PROVED / 23 | PROVED / 24 |
