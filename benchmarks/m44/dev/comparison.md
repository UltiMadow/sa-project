# M4.4 开发集

每个输入与方法独立启动进程，最多 8 个进程并行。每次限时 10 秒、128 轮。累计时间包含未定输入和性质候选验证，不含进程启动、输入生成、序列化与离线复核。

M4.3 为本轮重跑的 adaptive。Q 仅尝试后置条件并复用失败样本。both-fresh 和 M4.4 都依次尝试 Q、P ∨ Q，前者丢弃反例，后者将去重的失败样本交给 ICE。新增和丢失均相对同轮 M4.3。

| 方法 | 原版 | 改写 | 总证明 | 证明率 | 新增 | 丢失 | 累计秒数 | 查询 | 轮数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M4.3 | 156/172 | 596/656 | 752/828 | 90.82% | 0 | 0 | 254.82 | 30,377 | 9,033 |
| Q | 157/172 | 605/656 | 762/828 | 92.03% | 12 | 2 | 231.31 | 25,316 | 7,764 |
| both-fresh | 159/172 | 608/656 | 767/828 | 92.63% | 16 | 1 | 221.56 | 26,704 | 8,446 |
| M4.4 | 158/172 | 606/656 | 764/828 | 92.27% | 15 | 3 | 255.13 | 25,655 | 8,040 |

## 预先选定的三个程序及其全部改写

| 程序 | M4.3 | Q | both-fresh | M4.4 | M4.4 由 Q / P ∨ Q 直接证明 |
| --- | ---: | ---: | ---: | ---: | ---: |
| disj_4 | 0/5 | 0/5 | 5/5 | 5/5 | 0 / 5 |
| lam4inv_192 | 0/5 | 5/5 | 5/5 | 5/5 | 5 / 0 |
| lam4inv_193 | 0/5 | 5/5 | 5/5 | 5/5 | 5 / 0 |

## 分组结果

| 分组 | 方法 | 成功 | 累计秒数 | 中位 ms | 查询 | 轮数 | 线性秒数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| core | M4.3 | 45/60 | 3.240 | 47.8 | 1,683 | 519 | 0.009 |
| core | Q | 45/60 | 2.179 | 13.0 | 1,189 | 357 | 0.003 |
| core | both-fresh | 45/60 | 2.378 | 19.6 | 1,340 | 421 | 0.007 |
| core | M4.4 | 45/60 | 2.143 | 14.0 | 1,176 | 362 | 0.003 |
| extended-dev | M4.3 | 128/133 | 4.150 | 24.5 | 2,104 | 610 | 0.000 |
| extended-dev | Q | 128/133 | 3.259 | 6.5 | 1,569 | 487 | 0.000 |
| extended-dev | both-fresh | 128/133 | 3.124 | 6.0 | 1,636 | 521 | 0.000 |
| extended-dev | M4.4 | 128/133 | 3.454 | 6.3 | 1,650 | 532 | 0.000 |
| challenge | M4.3 | 95/120 | 22.753 | 125.1 | 5,460 | 1,547 | 5.598 |
| challenge | Q | 95/120 | 22.086 | 126.6 | 5,173 | 1,500 | 5.675 |
| challenge | both-fresh | 100/120 | 19.870 | 124.5 | 5,089 | 1,561 | 4.749 |
| challenge | M4.4 | 100/120 | 18.698 | 84.1 | 4,579 | 1,364 | 4.691 |
| LaM4Inv（开发子集） | M4.3 | 484/515 | 224.673 | 98.4 | 21,130 | 6,357 | 126.074 |
| LaM4Inv（开发子集） | Q | 494/515 | 203.790 | 54.8 | 17,385 | 5,420 | 123.257 |
| LaM4Inv（开发子集） | both-fresh | 494/515 | 196.193 | 62.7 | 18,639 | 5,943 | 111.710 |
| LaM4Inv（开发子集） | M4.4 | 491/515 | 230.837 | 64.2 | 18,250 | 5,782 | 146.001 |

## 性质候选与回退

直接命中的两列按输入计，回退表示尝试性质候选后继续普通搜索的输入数。复用数只计实际加入 ICE 的不同样本，同一输入内去重。性质查询包含在总查询内。

| 分组 | 方法 | Q 命中 | P ∨ Q 命中 | 回退 | 复用数 | 性质查询 | 性质秒数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| core | Q | 25 | 0 | 35 | 35 | 135 | 0.270 |
| core | both-fresh | 25 | 0 | 35 | 0 | 215 | 0.381 |
| core | M4.4 | 25 | 0 | 35 | 62 | 215 | 0.377 |
| extended-dev | Q | 73 | 0 | 60 | 60 | 339 | 0.594 |
| extended-dev | both-fresh | 73 | 0 | 60 | 0 | 459 | 0.787 |
| extended-dev | M4.4 | 73 | 0 | 60 | 88 | 459 | 0.779 |
| challenge | Q | 5 | 0 | 115 | 115 | 130 | 0.318 |
| challenge | both-fresh | 5 | 20 | 95 | 0 | 380 | 0.664 |
| challenge | M4.4 | 5 | 20 | 95 | 190 | 380 | 0.673 |
| LaM4Inv（开发子集） | Q | 173 | 0 | 342 | 342 | 1,203 | 2.939 |
| LaM4Inv（开发子集） | both-fresh | 173 | 0 | 342 | 0 | 1,887 | 4.197 |
| LaM4Inv（开发子集） | M4.4 | 173 | 0 | 342 | 621 | 1,887 | 4.257 |

## 按 M4.4 命中方式配对

每一行对相同输入求和，便于区分直接证明的节省和回退后的开销。

| 分组 | 输入数 | M4.3 秒 / 查询 | Q 秒 / 查询 | both-fresh 秒 / 查询 | M4.4 秒 / 查询 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Q | 276 | 22.98 / 5,826 | 1.61 / 828 | 1.62 / 828 | 1.64 / 828 |
| P_or_Q | 20 | 2.85 / 670 | 3.04 / 657 | 0.10 / 80 | 0.09 / 80 |
| 未直接命中 | 532 | 228.98 / 23,881 | 226.66 / 23,831 | 219.85 / 25,796 | 253.40 / 24,747 |

## 判定差异与复测

每格给出判定或停机原因及轮数。串行复测列出所有复测输入。

| 分组 | 程序或宽度 | 系数或参数 | M4.3 | Q | both-fresh | M4.4 |
| --- | --- | ---: | --- | --- | --- | --- |
| challenge | disj_4 | 原版 | UNKNOWN / 14 | UNKNOWN / 17 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | -3 | UNKNOWN / 11 | UNKNOWN / 11 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | -1 | UNKNOWN / 14 | UNKNOWN / 13 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | 1 | UNKNOWN / 11 | UNKNOWN / 13 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | 3 | UNKNOWN / 12 | UNKNOWN / 12 | PROVED / 2 | PROVED / 2 |
| LaM4Inv（开发子集） | lam4inv_157 | 原版 | PROVED / 14 | PROVED / 11 | PROVED / 15 | global-limit / 92 |
| LaM4Inv（开发子集） | lam4inv_186 | -1 | PROVED / 88 | PROVED / 86 | gate-2 / 103 | PROVED / 102 |
| LaM4Inv（开发子集） | lam4inv_186 | 1 | gate-2 / 99 | PROVED / 109 | gate-2 / 114 | gate-2 / 96 |
| LaM4Inv（开发子集） | lam4inv_192 | 原版 | UNKNOWN / 10 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_192 | -3 | UNKNOWN / 11 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_192 | -1 | UNKNOWN / 10 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_192 | 1 | UNKNOWN / 10 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_192 | 3 | UNKNOWN / 11 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | 原版 | UNKNOWN / 9 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | -3 | UNKNOWN / 11 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | -1 | UNKNOWN / 9 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | 1 | UNKNOWN / 8 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | 3 | UNKNOWN / 10 | PROVED / 1 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_245 | 原版 | PROVED / 38 | global-limit / 63 | PROVED / 35 | PROVED / 44 |
| LaM4Inv（开发子集） | lam4inv_245 | -3 | PROVED / 35 | global-limit / 48 | PROVED / 45 | global-limit / 52 |
| LaM4Inv（开发子集） | lam4inv_245 | -1 | global-limit / 39 | PROVED / 37 | PROVED / 39 | global-limit / 45 |
| LaM4Inv（开发子集） | lam4inv_245 | 1 | PROVED / 43 | PROVED / 40 | PROVED / 58 | global-limit / 48 |
