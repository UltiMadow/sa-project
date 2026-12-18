# CHC 开发集错误检出对照

按输入摘要匹配 805 项中的 265 个 unsat 参考标签。正式结果来自原有主测。独立复测在 8 个槽上轮换提交三版，每项 10 秒、1 GiB。时间包含进程启动和导入。Golem 启用 Spacer 引擎与内部核验，Spacer 记录原生判定，E 重放具体路径。

[逐程序对照](comparison.csv) · [复测原始记录](raw.jsonl) · [独立深度探针](depth.json)

| 批次 | 方法 | 检出 | 超时 | 共同检出 | 共同累计秒 | 中位 ms | 1 秒内 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 正式 | reserved-or | 263 | 2 | 262 | 185.606 | 696.68 | 209 |
| 正式 | spacer | 262 | 3 | 262 | 46.005 | 62.37 | 254 |
| 正式 | golem | 263 | 2 | 262 | 27.185 | 51.97 | 259 |
| 配对复测 | reserved-or | 262 | 3 | 261 | 359.374 | 1152.33 | 101 |
| 配对复测 | spacer | 262 | 3 | 261 | 90.559 | 110.24 | 243 |
| 配对复测 | golem | 263 | 2 | 261 | 54.389 | 85.86 | 252 |

后三个时间指标只计算该批三者共同检出的输入。正式计时来自不同运行轮次，复测单列。

| 出现超时的程序 | 正式 E | Spacer | Golem | 复测 E | Spacer | Golem |
| --- | --- | --- | --- | --- | --- | --- |
| `eldarica-misc/LIA/reve/025-horn_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | TIMEOUT | TIMEOUT | TIMEOUT |
| `vmt-chc-benchmarks/lustre/FIREFLY_4_e3_3511_e1_2375_000.smt2` | VIOLATED | TIMEOUT | VIOLATED | VIOLATED | TIMEOUT | VIOLATED |
| `vmt-chc-benchmarks/lustre/Gas_000.smt2` | TIMEOUT | TIMEOUT | TIMEOUT | TIMEOUT | TIMEOUT | TIMEOUT |
| `vmt-chc-benchmarks/lustre/swimmingpool_9_000.smt2` | VIOLATED | VIOLATED | VIOLATED | TIMEOUT | VIOLATED | VIOLATED |

深度探针只观察三个开发输入，时间与主测分开。有限前缀均不可达不足以得出安全结论。配对复测使用已有的 795 条原始记录，深度日志在归档时另行采集。
