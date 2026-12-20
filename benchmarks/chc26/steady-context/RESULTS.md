# CHC-COMP 2026 LIA-Lin 开发集对照

[逐题表](comparison.csv) · [配置](config.json) · [原始记录与证书](runs.jsonl)

每项 10 秒，1 GiB，单个逻辑 CPU。进程启动、前端和原规则核验均计入时间。同批同题固定 CPU，轮换方法顺序。

| 方法 | 证明 | 检错 | 解决 | 比例 | 组均值 | 1 秒内 | 超时 | 墙钟 s | CPU s | 中位 ms | PAR-2 s | 峰值 MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| context-affine | 444 | 264 | 708 | 87.95% | 77.03% | 363 | 97 | 2157.46 | 2081.60 | 1129.59 | 3.885 | 341.1 |
| early-hull | 433 | 264 | 697 | 86.58% | 72.72% | 368 | 108 | 2181.87 | 2108.45 | 1122.93 | 4.052 | 341.1 |
| context-steady | 450 | 264 | 714 | 88.70% | 78.79% | 362 | 91 | 2192.38 | 2114.57 | 1177.56 | 3.854 | 341.3 |

组均值按划分组等权。1 秒内只统计确定判定。PAR-2 对未决项计两倍上限，墙钟和 CPU 为逐题之和。

## early-hull 相对首行

共同解决 693 项，累计墙钟由 1082.92 秒变为 1078.10 秒。

- 新增证明 4 项，cd、31.c、sendmail-close-angle.c、024-horn。
- 丢失证明 15 项，21.c、up2.c、nested3.c、fragtest_simple.c、szymanski_safe、ken-imp.c、NetBSD_g_Ctoc.c、string_concat-noarr.c、bound.c、nest-if8.c、up.c、nest-len.c、up4.c、34.c、xyz2.c。
- 新增检错 0 项。
- 丢失检错 0 项。

## context-steady 相对首行

共同解决 706 项，累计墙钟由 1173.08 秒变为 1230.20 秒。

- 新增证明 8 项，nested9.c、cd、31.c、NetBSD_loop_int.c、sendmail-close-angle.c、up5.c、024-horn、up3.c。
- 丢失证明 2 项，bound.c、sendmail-mime7to8_arr_three_chars_no_test_ok.c。
- 新增检错 0 项。
- 丢失检错 0 项。
