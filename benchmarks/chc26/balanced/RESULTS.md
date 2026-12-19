# CHC-COMP 2026 LIA-Lin 开发集对照

[逐题表](comparison.csv) · [配置](config.json) · [原始记录与证书](runs.jsonl)

每项 10 秒，1 GiB，单个逻辑 CPU。进程启动、前端和原规则核验均计入时间。同批同题固定 CPU，轮换方法顺序。

| 方法 | 证明 | 检错 | 解决 | 比例 | 组均值 | 1 秒内 | 超时 | 墙钟 s | CPU s | 中位 ms | PAR-2 s | 峰值 MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| incremental-queries | 414 | 262 | 676 | 83.98% | 67.90% | 310 | 129 | 2551.50 | 2463.01 | 1467.70 | 4.772 | 297.8 |
| balanced-chc | 420 | 263 | 683 | 84.84% | 70.04% | 306 | 122 | 2470.85 | 2385.38 | 1470.25 | 4.585 | 207.8 |

组均值按划分组等权。1 秒内只统计确定判定。PAR-2 对未决项计两倍上限，墙钟和 CPU 为逐题之和。

## balanced-chc 相对首行

共同解决 671 项，累计墙钟由 1231.79 秒变为 1180.45 秒。

- 新增证明 11 项，s_multipl_10、s_multipl_08、nested8.c、svd2.c、pldi08.c、rsolv、break_safe.c-1、s_multipl_09、id_build.c、phases_m、count_by_2_m_nest。
- 丢失证明 5 项，cd、31.c、DRAGON_all2、sendmail-close-angle.c、MESI_i3_e1_447_e1_1292。
- 新增检错 1 项，swimmingpool_9。
- 丢失检错 0 项。
