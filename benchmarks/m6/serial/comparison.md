# M6 开发集差异复测

每项运行独立进程，每批最多 1 个进程，预算 10 秒与 128 轮。累计时间和查询包含未定结果，排除进程启动、换元核验和离线证明分析。新增与丢失均以同轮 gcd-phase 为直接对照。

只复测主实验中至少两种配置判定不同的输入。

相对主实验，105 次判定中有 5 次变化。

- lam4inv_244（原版）的 M6 从 UNKNOWN 变为 PROVED。
- lam4inv_244（-3）的 gcd-phase 从 UNKNOWN 变为 PROVED。
- lam4inv_244（-3）的 M6.1 从 UNKNOWN 变为 PROVED。
- lam4inv_245（3）的 gcd-phase 从 UNKNOWN 变为 PROVED。
- lam4inv_245（3）的 M6.1 从 UNKNOWN 变为 PROVED。

| 方法 | 获证 | 证明率 | 新增 | 丢失 | 误证 | 累计秒 | 中位 ms | 查询 | 轮数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| both-fresh | 4/21 | 19.05% | 1 | 9 | 0 | 91.374 | 3462.6 | 4,199 | 1,372 |
| gcd-phase | 12/21 | 57.14% | 0 | 0 | 0 | 53.682 | 3245.4 | 4,884 | 1,615 |
| M6.1 | 16/21 | 76.19% | 4 | 0 | 0 | 40.993 | 646.7 | 3,511 | 1,182 |
| M6.2 | 18/21 | 85.71% | 6 | 0 | 0 | 27.635 | 564.2 | 2,884 | 981 |
| M6 | 21/21 | 100.00% | 9 | 0 | 0 | 17.732 | 319.1 | 1,924 | 658 |

## 分组结果

| 组别 | 计数 | both-fresh | gcd-phase | M6.1 | M6.2 | M6 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| LaM4Inv（开发子集） | 获证 | 4/21 | 12/21 | 16/21 | 18/21 | 21/21 |
| LaM4Inv（开发子集） | 累计秒 | 91.374 | 53.682 | 40.993 | 27.635 | 17.732 |
| LaM4Inv（开发子集） | 查询 | 4,199 | 4,884 | 3,511 | 2,884 | 1,924 |
| lam4inv_186 | 获证 | 1/4 | 0/4 | 4/4 | 1/4 | 4/4 |
| lam4inv_186 | 累计秒 | 17.897 | 14.302 | 1.079 | 11.034 | 1.187 |
| lam4inv_186 | 查询 | 1,217 | 1,509 | 198 | 1,162 | 202 |
| lam4inv_187 | 获证 | 0/5 | 0/5 | 0/5 | 5/5 | 5/5 |
| lam4inv_187 | 累计秒 | 50.008 | 17.064 | 17.455 | 1.382 | 1.394 |
| lam4inv_187 | 查询 | 1,330 | 1,928 | 1,866 | 268 | 268 |
| M6 目标子集 | 获证 | 1/9 | 0/9 | 4/9 | 6/9 | 9/9 |
| M6 目标子集 | 累计秒 | 67.905 | 31.366 | 18.534 | 12.417 | 2.582 |
| M6 目标子集 | 查询 | 2,547 | 3,437 | 2,064 | 1,430 | 470 |

## M6 候选与证书

直接证明指由临时合取通过三个验证条件。删项失效只说明本份证明依赖新增项。分支排除要求循环守卫与分支条件可满足，加入已验证不变量后不可满足。

| 方法 | 启动输入 | 新增项 | 尝试轮数 | 直接证明 | 删项失效 | 排除分支的证明 | 构造与选解秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M6.1 | 19 | 9 | 54 | 4 | 4 | 4 | 0.037 |
| M6.2 | 19 | 185 | 79 | 6 | 6 | 6 | 0.060 |
| M6 | 19 | 194 | 80 | 9 | 9 | 9 | 0.070 |

## 判定差异及目标样例

各格为判定或停机原因及轮数。

| 组别 | 样例 | 改写 | both-fresh | gcd-phase | M6.1 | M6.2 | M6 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| LaM4Inv（开发子集） | lam4inv_176 | 原版 | gate-2 / 89 | PROVED / 38 | PROVED / 38 | PROVED / 38 | PROVED / 38 |
| LaM4Inv（开发子集） | lam4inv_176 | -3 | gate-2 / 47 | PROVED / 43 | PROVED / 43 | PROVED / 43 | PROVED / 43 |
| LaM4Inv（开发子集） | lam4inv_176 | -1 | gate-2 / 55 | PROVED / 37 | PROVED / 37 | PROVED / 37 | PROVED / 37 |
| LaM4Inv（开发子集） | lam4inv_176 | 1 | UNKNOWN / 39 | PROVED / 46 | PROVED / 46 | PROVED / 46 | PROVED / 46 |
| LaM4Inv（开发子集） | lam4inv_181 | 原版 | UNKNOWN / 27 | PROVED / 36 | PROVED / 36 | PROVED / 36 | PROVED / 36 |
| LaM4Inv（开发子集） | lam4inv_181 | 1 | UNKNOWN / 26 | PROVED / 39 | PROVED / 39 | PROVED / 39 | PROVED / 39 |
| LaM4Inv（开发子集） | lam4inv_181 | 3 | UNKNOWN / 23 | PROVED / 33 | PROVED / 33 | PROVED / 33 | PROVED / 33 |
| LaM4Inv（开发子集） | lam4inv_186 | -3 | gate-2 / 96 | UNKNOWN / 128 | PROVED / 21 | UNKNOWN / 128 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_186 | -1 | PROVED / 99 | UNKNOWN / 128 | PROVED / 20 | PROVED / 20 | PROVED / 20 |
| LaM4Inv（开发子集） | lam4inv_186 | 1 | gate-2 / 114 | UNKNOWN / 128 | PROVED / 19 | UNKNOWN / 128 | PROVED / 20 |
| LaM4Inv（开发子集） | lam4inv_186 | 3 | gate-2 / 110 | UNKNOWN / 128 | PROVED / 19 | UNKNOWN / 128 | PROVED / 20 |
| LaM4Inv（开发子集） | lam4inv_187 | 原版 | global-limit / 89 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 21 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_187 | -3 | global-limit / 74 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 21 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_187 | -1 | global-limit / 85 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 21 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_187 | 1 | global-limit / 91 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 21 | PROVED / 21 |
| LaM4Inv（开发子集） | lam4inv_187 | 3 | global-limit / 92 | UNKNOWN / 128 | UNKNOWN / 128 | PROVED / 22 | PROVED / 22 |
| LaM4Inv（开发子集） | lam4inv_295 | 原版 | UNKNOWN / 41 | PROVED / 13 | PROVED / 13 | PROVED / 13 | PROVED / 13 |
| LaM4Inv（开发子集） | lam4inv_305 | 原版 | UNKNOWN / 41 | PROVED / 13 | PROVED / 13 | PROVED / 13 | PROVED / 13 |
