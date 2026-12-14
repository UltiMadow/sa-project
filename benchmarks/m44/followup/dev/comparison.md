# M4.4 开发集（选择性复用）

每个输入与方法独立启动进程，最多 8 个进程并行。每次限时 10 秒、128 轮。累计时间包含未定输入和性质候选验证，不含进程启动、输入生成、序列化与离线复核。

M4.3 和 both-fresh 在本轮重跑，后者丢弃所有性质候选反例。selective 复用正例、负例和前态满足入口条件的蕴含边。已知样本能排除 P ∨ Q 时省去该次尝试。新增和丢失均相对本轮 M4.3。

| 方法 | 原版 | 改写 | 总证明 | 证明率 | 新增 | 丢失 | 累计秒数 | 查询 | 轮数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M4.3 | 156/172 | 596/656 | 752/828 | 90.82% | 0 | 0 | 229.89 | 30,444 | 9,055 |
| both-fresh | 159/172 | 609/656 | 768/828 | 92.75% | 16 | 0 | 199.68 | 26,769 | 8,467 |
| selective | 159/172 | 606/656 | 765/828 | 92.39% | 15 | 2 | 208.29 | 25,261 | 7,826 |

## 预先选定的三个程序及其全部改写

| 程序 | M4.3 | both-fresh | selective | selective 由 Q / P ∨ Q 直接证明 |
| --- | ---: | ---: | ---: | ---: |
| disj_4 | 0/5 | 5/5 | 5/5 | 0 / 5 |
| lam4inv_192 | 0/5 | 5/5 | 5/5 | 5 / 0 |
| lam4inv_193 | 0/5 | 5/5 | 5/5 | 5 / 0 |

## 分组结果

| 分组 | 方法 | 成功 | 累计秒数 | 中位 ms | 查询 | 轮数 | 线性秒数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| core | M4.3 | 45/60 | 3.312 | 46.5 | 1,683 | 519 | 0.007 |
| core | both-fresh | 45/60 | 2.484 | 22.2 | 1,340 | 421 | 0.008 |
| core | selective | 45/60 | 2.221 | 14.1 | 1,168 | 357 | 0.003 |
| extended-dev | M4.3 | 128/133 | 4.188 | 24.3 | 2,104 | 610 | 0.000 |
| extended-dev | both-fresh | 128/133 | 3.112 | 6.1 | 1,636 | 521 | 0.000 |
| extended-dev | selective | 128/133 | 2.895 | 5.8 | 1,504 | 457 | 0.000 |
| challenge | M4.3 | 95/120 | 22.675 | 126.6 | 5,460 | 1,547 | 5.607 |
| challenge | both-fresh | 100/120 | 19.926 | 122.0 | 5,089 | 1,561 | 4.833 |
| challenge | selective | 100/120 | 17.260 | 81.0 | 4,473 | 1,346 | 4.398 |
| LaM4Inv（开发子集） | M4.3 | 484/515 | 199.719 | 77.2 | 21,197 | 6,379 | 116.450 |
| LaM4Inv（开发子集） | both-fresh | 495/515 | 174.155 | 56.3 | 18,704 | 5,964 | 102.948 |
| LaM4Inv（开发子集） | selective | 492/515 | 185.913 | 56.2 | 18,116 | 5,666 | 116.342 |

## 性质候选与回退

直接命中的两列按输入计，回退表示尝试性质候选后继续普通搜索的输入数。复用数只计实际加入 ICE 的不同样本，同一输入内去重。性质查询包含在总查询内。

| 分组 | 方法 | Q 命中 | P ∨ Q 命中 | 回退 | 复用数 | 性质查询 | 性质秒数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| core | both-fresh | 25 | 0 | 35 | 0 | 215 | 0.383 |
| core | selective | 25 | 0 | 35 | 25 | 165 | 0.317 |
| extended-dev | both-fresh | 73 | 0 | 60 | 0 | 459 | 0.762 |
| extended-dev | selective | 73 | 0 | 60 | 1 | 339 | 0.609 |
| challenge | both-fresh | 5 | 20 | 95 | 0 | 380 | 0.667 |
| challenge | selective | 5 | 20 | 95 | 133 | 380 | 0.684 |
| LaM4Inv（开发子集） | both-fresh | 173 | 0 | 342 | 0 | 1,887 | 3.510 |
| LaM4Inv（开发子集） | selective | 173 | 0 | 342 | 0 | 1,203 | 2.535 |

## 按 selective 命中方式配对

每一行对相同输入求和，便于区分直接证明的节省和回退后的开销。

| 分组 | 输入数 | M4.3 秒 / 查询 | both-fresh 秒 / 查询 | selective 秒 / 查询 |
| --- | ---: | ---: | ---: | ---: |
| Q | 276 | 19.25 / 5,826 | 1.32 / 828 | 1.33 / 828 |
| P_or_Q | 20 | 2.87 / 670 | 0.09 / 80 | 0.09 / 80 |
| 未直接命中 | 532 | 207.77 / 23,948 | 198.26 / 25,861 | 206.86 / 24,353 |

## 判定差异与复测

每格给出判定或停机原因及轮数。串行复测列出所有复测输入。

| 分组 | 程序或宽度 | 系数或参数 | M4.3 | both-fresh | selective |
| --- | --- | ---: | --- | --- | --- |
| challenge | disj_4 | 原版 | UNKNOWN / 14 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | -3 | UNKNOWN / 11 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | -1 | UNKNOWN / 14 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | 1 | UNKNOWN / 11 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | 3 | UNKNOWN / 12 | PROVED / 2 | PROVED / 2 |
| LaM4Inv（开发子集） | lam4inv_186 | -1 | PROVED / 90 | PROVED / 100 | gate-2 / 85 |
| LaM4Inv（开发子集） | lam4inv_192 | 原版 | UNKNOWN / 10 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_192 | -3 | UNKNOWN / 11 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_192 | -1 | UNKNOWN / 10 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_192 | 1 | UNKNOWN / 10 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_192 | 3 | UNKNOWN / 11 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | 原版 | UNKNOWN / 9 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | -3 | UNKNOWN / 11 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | -1 | UNKNOWN / 9 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | 1 | UNKNOWN / 8 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_193 | 3 | UNKNOWN / 10 | PROVED / 1 | PROVED / 1 |
| LaM4Inv（开发子集） | lam4inv_244 | -1 | PROVED / 39 | PROVED / 38 | global-limit / 55 |
| LaM4Inv（开发子集） | lam4inv_245 | -1 | global-limit / 50 | PROVED / 39 | global-limit / 65 |
