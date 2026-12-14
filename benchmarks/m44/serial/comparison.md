# M4.4 开发集差异复测

每个输入与方法独立启动进程，最多 1 个进程并行。每次限时 10 秒、128 轮。累计时间包含未定输入和性质候选验证，不含进程启动、输入生成、序列化与离线复核。

M4.3 为本轮重跑的 adaptive。Q 仅尝试后置条件并复用失败样本。both-fresh 和 M4.4 都依次尝试 Q、P ∨ Q，前者丢弃反例，后者将去重的失败样本交给 ICE。新增和丢失均相对同轮 M4.3。

此处只重跑主实验中至少两组判定不一致的输入，不能用于估算整体证明率。

## 分组结果

| 分组 | 方法 | 成功 | 累计秒数 | 中位 ms | 查询 | 轮数 | 线性秒数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| challenge | M4.3 | 0/5 | 1.669 | 335.3 | 249 | 62 | 0.840 |
| challenge | Q | 0/5 | 1.706 | 357.8 | 249 | 66 | 0.875 |
| challenge | both-fresh | 5/5 | 0.022 | 4.4 | 20 | 10 | 0.000 |
| challenge | M4.4 | 5/5 | 0.024 | 4.6 | 20 | 10 | 0.000 |
| LaM4Inv（开发子集） | M4.3 | 5/17 | 27.872 | 157.1 | 1,618 | 466 | 20.669 |
| LaM4Inv（开发子集） | Q | 16/17 | 26.029 | 5.2 | 1,207 | 398 | 19.422 |
| LaM4Inv（开发子集） | both-fresh | 15/17 | 22.593 | 5.8 | 1,309 | 424 | 15.411 |
| LaM4Inv（开发子集） | M4.4 | 13/17 | 47.221 | 5.7 | 1,542 | 503 | 40.246 |

## 性质候选与回退

直接命中的两列按输入计，回退表示尝试性质候选后继续普通搜索的输入数。复用数只计实际加入 ICE 的不同样本，同一输入内去重。性质查询包含在总查询内。

| 分组 | 方法 | Q 命中 | P ∨ Q 命中 | 回退 | 复用数 | 性质查询 | 性质秒数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| challenge | Q | 0 | 0 | 5 | 5 | 5 | 0.013 |
| challenge | both-fresh | 0 | 5 | 0 | 0 | 20 | 0.022 |
| challenge | M4.4 | 0 | 5 | 0 | 0 | 20 | 0.024 |
| LaM4Inv（开发子集） | Q | 10 | 0 | 7 | 7 | 44 | 0.081 |
| LaM4Inv（开发子集） | both-fresh | 10 | 0 | 7 | 0 | 58 | 0.110 |
| LaM4Inv（开发子集） | M4.4 | 10 | 0 | 7 | 14 | 58 | 0.101 |

## 判定差异与复测

每格给出判定或停机原因及轮数。串行复测列出所有复测输入。

| 分组 | 程序或宽度 | 系数或参数 | M4.3 | Q | both-fresh | M4.4 |
| --- | --- | ---: | --- | --- | --- | --- |
| challenge | disj_4 | 原版 | UNKNOWN / 14 | UNKNOWN / 17 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | -3 | UNKNOWN / 11 | UNKNOWN / 11 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | -1 | UNKNOWN / 14 | UNKNOWN / 13 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | 1 | UNKNOWN / 11 | UNKNOWN / 13 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | 3 | UNKNOWN / 12 | UNKNOWN / 12 | PROVED / 2 | PROVED / 2 |
| LaM4Inv（开发子集） | lam4inv_157 | 原版 | PROVED / 14 | PROVED / 11 | PROVED / 15 | global-limit / 95 |
| LaM4Inv（开发子集） | lam4inv_186 | -1 | PROVED / 83 | PROVED / 85 | gate-2 / 107 | PROVED / 103 |
| LaM4Inv（开发子集） | lam4inv_186 | 1 | gate-2 / 100 | PROVED / 93 | gate-2 / 113 | gate-2 / 97 |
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
| LaM4Inv（开发子集） | lam4inv_245 | 原版 | PROVED / 38 | PROVED / 70 | PROVED / 35 | PROVED / 44 |
| LaM4Inv（开发子集） | lam4inv_245 | -3 | PROVED / 35 | global-limit / 52 | PROVED / 47 | global-limit / 57 |
| LaM4Inv（开发子集） | lam4inv_245 | -1 | global-limit / 54 | PROVED / 37 | PROVED / 39 | PROVED / 47 |
| LaM4Inv（开发子集） | lam4inv_245 | 1 | PROVED / 43 | PROVED / 40 | PROVED / 58 | global-limit / 50 |
