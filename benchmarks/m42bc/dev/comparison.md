# M4.2-B/C 开发集对照

每个输入和方法独立启动进程，最多 8 个进程并行。A 使用补强和按拟合计进展，B 增加稀疏变量选择，C 增加基于转移的方向约束。+offset 另外允许从状态推导分支等式的常数项。每次限时 10 秒，最多 128 轮。

时间按每次求解墙钟时间统计，包含未定输入。累计秒数不含进程启动、输入生成和复核。

| 方法 | 原版获证 | 改写获证 | 合计 | 新增 | 丢失 | 总秒数 | 线性秒数 | 查询数 | 线性轮数 | 中位 ms | P90 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 152/172 | 577/656 | 729/828 | 0 | 0 | 337.65 | 153.16 | 35261 | 1496 | 66.9 | 833.6 |
| AB | 152/172 | 577/656 | 729/828 | 1 | 1 | 356.10 | 172.74 | 36006 | 1752 | 65.5 | 1068.2 |
| AC | 152/172 | 577/656 | 729/828 | 1 | 1 | 337.77 | 154.63 | 35107 | 1419 | 65.6 | 821.6 |
| ABC | 152/172 | 580/656 | 732/828 | 3 | 0 | 330.97 | 146.32 | 35182 | 1435 | 66.6 | 760.5 |
| A+offset | 156/172 | 593/656 | 749/828 | 20 | 0 | 307.18 | 122.72 | 34203 | 1158 | 67.0 | 661.2 |
| ABC+offset | 156/172 | 595/656 | 751/828 | 22 | 0 | 296.78 | 111.76 | 33931 | 1040 | 66.6 | 554.8 |

新增、丢失均与同轮 A 逐输入比较。

## 各组求解结果

| 分组 | 方法 | 成功 | 秒数 | 线性秒数 | 查询数 | 进入线性阶段 | 模板尝试 | 模板拟合成功 | 局部超时 | 有推导原点的输入 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| core | A | 45/60 | 3.50 | 0.01 | 1744 | 5 | 0 | 0 | 0 | 0 |
| core | AB | 45/60 | 3.51 | 0.01 | 1744 | 5 | 0 | 0 | 0 | 0 |
| core | AC | 45/60 | 3.50 | 0.01 | 1744 | 5 | 0 | 0 | 0 | 0 |
| core | ABC | 45/60 | 3.48 | 0.01 | 1744 | 5 | 0 | 0 | 0 | 0 |
| core | A+offset | 45/60 | 3.48 | 0.01 | 1744 | 5 | 0 | 0 | 0 | 0 |
| core | ABC+offset | 45/60 | 3.48 | 0.01 | 1744 | 5 | 0 | 0 | 0 | 0 |
| extended-dev | A | 128/133 | 4.10 | 0.00 | 2110 | 0 | 0 | 0 | 0 | 0 |
| extended-dev | AB | 128/133 | 4.12 | 0.00 | 2110 | 0 | 0 | 0 | 0 | 0 |
| extended-dev | AC | 128/133 | 4.09 | 0.00 | 2110 | 0 | 0 | 0 | 0 | 0 |
| extended-dev | ABC | 128/133 | 4.17 | 0.00 | 2110 | 0 | 0 | 0 | 0 | 0 |
| extended-dev | A+offset | 128/133 | 4.14 | 0.00 | 2110 | 0 | 0 | 0 | 0 | 0 |
| extended-dev | ABC+offset | 128/133 | 4.12 | 0.00 | 2110 | 0 | 0 | 0 | 0 | 0 |
| challenge | A | 95/120 | 31.23 | 8.39 | 5842 | 66 | 0 | 0 | 0 | 0 |
| challenge | AB | 95/120 | 30.06 | 7.11 | 5703 | 66 | 97 | 86 | 0 | 0 |
| challenge | AC | 95/120 | 30.65 | 7.66 | 5792 | 66 | 120 | 115 | 0 | 0 |
| challenge | ABC | 95/120 | 29.00 | 5.96 | 5571 | 66 | 83 | 73 | 0 | 0 |
| challenge | A+offset | 95/120 | 31.43 | 8.30 | 5851 | 66 | 0 | 0 | 0 | 25 |
| challenge | ABC+offset | 95/120 | 28.95 | 5.91 | 5571 | 66 | 91 | 80 | 0 | 25 |
| LaM4Inv（开发子集） | A | 461/515 | 298.82 | 144.77 | 25565 | 91 | 0 | 0 | 0 | 0 |
| LaM4Inv（开发子集） | AB | 461/515 | 318.42 | 165.62 | 26449 | 91 | 236 | 180 | 4 | 0 |
| LaM4Inv（开发子集） | AC | 461/515 | 299.53 | 146.97 | 25461 | 91 | 134 | 87 | 19 | 0 |
| LaM4Inv（开发子集） | ABC | 464/515 | 294.33 | 140.35 | 25757 | 91 | 267 | 180 | 7 | 0 |
| LaM4Inv（开发子集） | A+offset | 481/515 | 268.13 | 114.41 | 24498 | 91 | 0 | 0 | 0 | 47 |
| LaM4Inv（开发子集） | ABC+offset | 483/515 | 260.23 | 105.84 | 24506 | 91 | 255 | 184 | 8 | 47 |

## 逐输入判定差异

| 分组 | 程序或宽度 | 系数或参数 | A | AB | AC | ABC | A+offset | ABC+offset |
| --- | --- | ---: | --- | --- | --- | --- | --- | --- |
| LaM4Inv（开发子集） | lam4inv_159 | 3 | PROVED | gate-2 | PROVED | PROVED | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_186 | -1 | gate-2 | gate-2 | gate-2 | PROVED | gate-2 | gate-2 |
| LaM4Inv（开发子集） | lam4inv_189 | 原版 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_189 | -3 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_189 | -1 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_189 | 1 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_189 | 3 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_244 | -3 | gate-2 | PROVED | PROVED | PROVED | gate-2 | PROVED |
| LaM4Inv（开发子集） | lam4inv_245 | 1 | PROVED | PROVED | gate-2 | PROVED | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_245 | 3 | gate-2 | gate-1 | gate-2 | PROVED | gate-2 | PROVED |
| LaM4Inv（开发子集） | lam4inv_254 | 原版 | gate-2 | gate-2 | gate-2 | gate-2 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_254 | -3 | gate-2 | gate-2 | gate-2 | gate-2 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_254 | -1 | gate-2 | gate-2 | gate-2 | gate-2 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_254 | 1 | gate-2 | gate-2 | gate-2 | gate-2 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_254 | 3 | gate-2 | gate-2 | gate-2 | gate-2 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_296 | 原版 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_296 | -3 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_296 | -1 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_296 | 1 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_296 | 3 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_298 | 原版 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_298 | -3 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_298 | -1 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_298 | 1 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
| LaM4Inv（开发子集） | lam4inv_298 | 3 | gate-1 | gate-1 | gate-1 | gate-1 | PROVED | PROVED |
