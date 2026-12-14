# M4.4 开发集差异复测（选择性复用）

每个输入与方法独立启动进程，最多 1 个进程并行。每次限时 10 秒、128 轮。累计时间包含未定输入和性质候选验证，不含进程启动、输入生成、序列化与离线复核。

M4.3 和 both-fresh 在本轮重跑，后者丢弃所有性质候选反例。selective 复用正例、负例和前态满足入口条件的蕴含边。已知样本能排除 P ∨ Q 时省去该次尝试。新增和丢失均相对本轮 M4.3。

此处只重跑主实验中至少两组判定不一致的输入，不能用于估算整体证明率。

## 分组结果

| 分组 | 方法 | 成功 | 累计秒数 | 中位 ms | 查询 | 轮数 | 线性秒数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| challenge | M4.3 | 0/5 | 1.670 | 319.4 | 249 | 62 | 0.856 |
| challenge | both-fresh | 5/5 | 0.022 | 4.4 | 20 | 10 | 0.000 |
| challenge | selective | 5/5 | 0.023 | 4.4 | 20 | 10 | 0.000 |
| LaM4Inv（开发子集） | M4.3 | 2/13 | 16.006 | 146.0 | 1,026 | 285 | 12.762 |
| LaM4Inv（开发子集） | both-fresh | 12/13 | 9.824 | 5.1 | 601 | 194 | 7.117 |
| LaM4Inv（开发子集） | selective | 10/13 | 24.281 | 4.7 | 640 | 220 | 21.926 |

## 性质候选与回退

直接命中的两列按输入计，回退表示尝试性质候选后继续普通搜索的输入数。复用数只计实际加入 ICE 的不同样本，同一输入内去重。性质查询包含在总查询内。

| 分组 | 方法 | Q 命中 | P ∨ Q 命中 | 回退 | 复用数 | 性质查询 | 性质秒数 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| challenge | both-fresh | 0 | 5 | 0 | 0 | 20 | 0.022 |
| challenge | selective | 0 | 5 | 0 | 0 | 20 | 0.023 |
| LaM4Inv（开发子集） | both-fresh | 10 | 0 | 3 | 0 | 42 | 0.071 |
| LaM4Inv（开发子集） | selective | 10 | 0 | 3 | 0 | 36 | 0.069 |

## 判定差异与复测

每格给出判定或停机原因及轮数。串行复测列出所有复测输入。

| 分组 | 程序或宽度 | 系数或参数 | M4.3 | both-fresh | selective |
| --- | --- | ---: | --- | --- | --- |
| challenge | disj_4 | 原版 | UNKNOWN / 14 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | -3 | UNKNOWN / 11 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | -1 | UNKNOWN / 14 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | 1 | UNKNOWN / 11 | PROVED / 2 | PROVED / 2 |
| challenge | disj_4 | 3 | UNKNOWN / 12 | PROVED / 2 | PROVED / 2 |
| LaM4Inv（开发子集） | lam4inv_186 | -1 | PROVED / 92 | gate-2 / 107 | gate-2 / 87 |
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
| LaM4Inv（开发子集） | lam4inv_244 | -1 | PROVED / 39 | PROVED / 38 | global-limit / 56 |
| LaM4Inv（开发子集） | lam4inv_245 | -1 | global-limit / 55 | PROVED / 39 | global-limit / 67 |
