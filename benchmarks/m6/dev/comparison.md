# M6 开发集

每项运行独立进程，每批最多 8 个进程，预算 10 秒与 128 轮。累计时间和查询包含未定结果，排除进程启动、换元核验和离线证明分析。新增与丢失均以同轮 gcd-phase 为直接对照。

| 方法 | 获证 | 证明率 | 新增 | 丢失 | 误证 | 累计秒 | 中位 ms | 查询 | 轮数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| both-fresh | 768/828 | 92.75% | 3 | 9 | 0 | 212.554 | 48.8 | 26,649 | 8,429 |
| gcd-phase | 774/828 | 93.48% | 0 | 0 | 0 | 205.464 | 50.6 | 30,624 | 9,672 |
| M6.1 | 778/828 | 93.96% | 4 | 0 | 0 | 185.732 | 50.1 | 29,237 | 9,243 |
| M6.2 | 782/828 | 94.44% | 8 | 0 | 0 | 156.184 | 51.2 | 27,170 | 8,737 |
| M6 | 784/828 | 94.69% | 11 | 1 | 0 | 147.557 | 51.0 | 26,174 | 8,411 |

| 方法 | 原版获证 | 改写获证 | 原版获证后的改写保留 | 保留率 |
| --- | ---: | ---: | ---: | ---: |
| both-fresh | 159/172 | 609/656 | 609/612 | 99.51% |
| gcd-phase | 163/172 | 611/656 | 611/620 | 98.55% |
| M6.1 | 163/172 | 615/656 | 615/620 | 99.19% |
| M6.2 | 164/172 | 618/656 | 618/624 | 99.04% |
| M6 | 163/172 | 621/656 | 617/620 | 99.52% |

## 分组结果

| 组别 | 计数 | both-fresh | gcd-phase | M6.1 | M6.2 | M6 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| core | 获证 | 45/60 | 45/60 | 45/60 | 45/60 | 45/60 |
| core | 累计秒 | 2.527 | 2.542 | 2.580 | 2.620 | 2.542 |
| core | 查询 | 1,340 | 1,351 | 1,351 | 1,351 | 1,351 |
| extended-dev | 获证 | 128/133 | 128/133 | 128/133 | 128/133 | 128/133 |
| extended-dev | 累计秒 | 3.122 | 3.226 | 3.224 | 3.201 | 3.173 |
| extended-dev | 查询 | 1,636 | 1,644 | 1,644 | 1,644 | 1,644 |
| challenge | 获证 | 100/120 | 100/120 | 100/120 | 100/120 | 100/120 |
| challenge | 累计秒 | 21.398 | 31.851 | 32.205 | 28.205 | 28.342 |
| challenge | 查询 | 5,089 | 6,449 | 6,449 | 6,016 | 6,016 |
| LaM4Inv（开发子集） | 获证 | 495/515 | 501/515 | 505/515 | 509/515 | 511/515 |
| LaM4Inv（开发子集） | 累计秒 | 185.507 | 167.846 | 147.723 | 122.158 | 113.500 |
| LaM4Inv（开发子集） | 查询 | 18,584 | 21,180 | 19,793 | 18,159 | 17,163 |
| lam4inv_186 | 获证 | 2/5 | 1/5 | 5/5 | 2/5 | 5/5 |
| lam4inv_186 | 累计秒 | 22.092 | 24.581 | 1.971 | 19.746 | 2.637 |
| lam4inv_186 | 查询 | 1,221 | 1,548 | 237 | 1,201 | 241 |
| lam4inv_187 | 获证 | 0/5 | 0/5 | 0/5 | 5/5 | 5/5 |
| lam4inv_187 | 累计秒 | 50.008 | 26.854 | 26.481 | 2.220 | 2.331 |
| lam4inv_187 | 查询 | 1,211 | 1,928 | 1,866 | 268 | 268 |
| M6 目标子集 | 获证 | 1/9 | 0/9 | 4/9 | 6/9 | 9/9 |
| M6 目标子集 | 累计秒 | 71.855 | 51.195 | 28.209 | 21.766 | 4.725 |
| M6 目标子集 | 查询 | 2,393 | 3,437 | 2,064 | 1,430 | 470 |

## M6 候选与证书

直接证明指由临时合取通过三个验证条件。删项失效只说明本份证明依赖新增项。分支排除要求循环守卫与分支条件可满足，加入已验证不变量后不可满足。

| 方法 | 启动输入 | 新增项 | 尝试轮数 | 直接证明 | 删项失效 | 排除分支的证明 | 构造与选解秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M6.1 | 190 | 19 | 77 | 10 | 4 | 4 | 0.146 |
| M6.2 | 190 | 664 | 474 | 42 | 39 | 10 | 0.319 |
| M6 | 190 | 683 | 498 | 51 | 42 | 13 | 0.401 |

## 判定差异及目标样例

各格为判定或停机原因及轮数。

| 组别 | 样例 | 改写 | both-fresh | gcd-phase | M6.1 | M6.2 | M6 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| LaM4Inv（开发子集） | lam4inv_176 | 原版 | gate-2 / 80 | PROVED / 38 | PROVED / 38 | PROVED / 38 | PROVED / 38 |
| LaM4Inv（开发子集） | lam4inv_176 | -3 | gate-2 / 45 | PROVED / 43 | PROVED / 43 | PROVED / 43 | PROVED / 43 |
| LaM4Inv（开发子集） | lam4inv_176 | -1 | gate-2 / 53 | PROVED / 37 | PROVED / 37 | PROVED / 37 | PROVED / 37 |
| LaM4Inv（开发子集） | lam4inv_176 | 1 | UNKNOWN / 39 | PROVED / 46 | PROVED / 46 | PROVED / 46 | PROVED / 46 |
| LaM4Inv（开发子集） | lam4inv_181 | 原版 | UNKNOWN / 27 | PROVED / 36 | PROVED / 36 | PROVED / 36 | PROVED / 36 |
| LaM4Inv（开发子集） | lam4inv_181 | 1 | UNKNOWN / 26 | PROVED / 39 | PROVED / 39 | PROVED / 39 | PROVED / 39 |
| LaM4Inv（开发子集） | lam4inv_181 | 3 | UNKNOWN / 23 | PROVED / 33 | PROVED / 33 | PROVED / 33 | PROVED / 33 |
| LaM4Inv（开发子集） | lam4inv_186 | 原版 | PROVED / 14 | PROVED / 14 | PROVED / 14 | PROVED / 14 | PROVED / 14 |
| LaM4Inv（开发子集） | lam4inv_186 | -3 | gate-2 / 92 | UNKNOWN / 128 | PROVED / 21 | UNKNOWN / 128 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_186 | -1 | PROVED / 99 | UNKNOWN / 128 | PROVED / 20 | PROVED / 20 | PROVED / 20 |
| LaM4Inv（开发子集） | lam4inv_186 | 1 | gate-2 / 110 | UNKNOWN / 128 | PROVED / 19 | UNKNOWN / 128 | PROVED / 20 |
| LaM4Inv（开发子集） | lam4inv_186 | 3 | gate-2 / 107 | UNKNOWN / 128 | PROVED / 19 | UNKNOWN / 128 | PROVED / 20 |
| LaM4Inv（开发子集） | lam4inv_187 | 原版 | global-limit / 81 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 21 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_187 | -3 | global-limit / 62 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 21 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_187 | -1 | global-limit / 75 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 21 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_187 | 1 | global-limit / 84 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 21 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_187 | 3 | global-limit / 89 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 22 | PROVED / 22 |
| LaM4Inv（开发子集） | lam4inv_244 | 原版 | PROVED / 28 | PROVED / 49 | PROVED / 49 | PROVED / 60 | global-limit / 59 |
| LaM4Inv（开发子集） | lam4inv_244 | -3 | PROVED / 44 | gate-2 / 53 | gate-2 / 52 | PROVED / 51 | PROVED / 51 |
| LaM4Inv（开发子集） | lam4inv_245 | 3 | PROVED / 62 | global-limit / 54 | global-limit / 51 | PROVED / 50 | PROVED / 50 |
| LaM4Inv（开发子集） | lam4inv_295 | 原版 | UNKNOWN / 41 | PROVED / 13 | PROVED / 13 | PROVED / 13 | PROVED / 13 |
| LaM4Inv（开发子集） | lam4inv_305 | 原版 | UNKNOWN / 41 | PROVED / 13 | PROVED / 13 | PROVED / 13 | PROVED / 13 |
