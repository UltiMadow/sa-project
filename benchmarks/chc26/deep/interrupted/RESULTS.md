# CHC-COMP 2026 LIA-Lin 开发集对照

[逐题表](comparison.csv) · [配置](config.json) · [原始记录与证书](runs.jsonl)

每项 10 秒，1 GiB，单个逻辑 CPU。进程启动、前端和原规则核验均计入时间。同批同题固定 CPU，轮换方法顺序。

| 方法 | 证明 | 检错 | 解决 | 比例 | 组均值 | 1 秒内 | 超时 | 墙钟 s | CPU s | 中位 ms | PAR-2 s | 峰值 MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| incremental-queries | 411 | 258 | 669 | 83.11% | 67.60% | 356 | 136 | 2484.51 | 2379.18 | 1210.89 | 4.776 | 342.0 |
| deep-chc | 419 | 258 | 677 | 84.10% | 70.47% | 356 | 128 | 2396.77 | 2532.14 | 1266.47 | 4.567 | 341.1 |

组均值按划分组等权。1 秒内只统计确定判定。PAR-2 对未决项计两倍上限，墙钟和 CPU 为逐题之和。

## deep-chc 相对首行

共同解决 660 项，累计墙钟由 1087.93 秒变为 1041.75 秒。

- 新增证明 13 项，nested-while_merged_safe.c-1、s_multipl_10、pldi08.c、rsolv、s_multipl_09、phases_m、count_by_2_m_nest、ticket3i_all_e1_2706_e7_1776、ticket3i_7_e1_2192_e7_3516、DRAGON_7、016-horn、007b-horn、FIREFLY_all。
- 丢失证明 5 项，31.c、durationThm_2_e3_329_e7_410、svd3.c、DRAGON_12_e2_1618_e2_138、s_mutants_23。
- 新增检错 4 项，025-horn、swimmingpool_9、swimmingpool_5、O0_fibo_2calls_6_false-unreach-call_true-termination。
- 丢失检错 4 项，DRAGON_all_e7_4065、barthe2-big2_safe.c-1、FIREFLY_2_e7_1776_e2_3202、FIREFLY_luke_1b_e1_1139_e3_1839。
