# CHC-COMP 2026 LIA-Lin 开发集对照

[逐题表](comparison.csv) · [配置](config.json) · [原始记录与证书](runs.jsonl)

每项 10 秒，1 GiB，单个逻辑 CPU。进程启动、前端和原规则核验均计入时间。同批同题固定 CPU，轮换方法顺序。

| 方法 | 证明 | 检错 | 解决 | 比例 | 组均值 | 1 秒内 | 超时 | 墙钟 s | CPU s | 中位 ms | PAR-2 s | 峰值 MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| early-hull | 436 | 265 | 701 | 87.08% | 75.37% | 369 | 104 | 2130.58 | 2057.65 | 1132.58 | 3.939 | 341.2 |
| context-flow | 437 | 265 | 702 | 87.20% | 74.84% | 367 | 103 | 2124.81 | 2054.55 | 1165.18 | 3.919 | 341.1 |
| context-split | 436 | 265 | 701 | 87.08% | 75.51% | 365 | 104 | 2132.36 | 2061.07 | 1139.31 | 3.941 | 341.2 |
| context-axis | 437 | 264 | 701 | 87.08% | 75.50% | 364 | 104 | 2123.76 | 2053.90 | 1151.68 | 3.930 | 341.1 |
| context-affine | 444 | 264 | 708 | 87.95% | 77.29% | 371 | 97 | 2115.92 | 2043.52 | 1113.60 | 3.833 | 341.1 |

组均值按划分组等权。1 秒内只统计确定判定。PAR-2 对未决项计两倍上限，墙钟和 CPU 为逐题之和。

## context-flow 相对首行

共同解决 699 项，累计墙钟由 1079.68 秒变为 1076.70 秒。

- 新增证明 3 项，szymanski_safe、MESI_i3_e1_447_e1_1292、nest-if8.c。
- 丢失证明 2 项，024-horn、sendmail-mime7to8_arr_three_chars_no_test_ok.c。
- 新增检错 0 项。
- 丢失检错 0 项。

## context-split 相对首行

共同解决 698 项，累计墙钟由 1074.87 秒变为 1073.02 秒。

- 新增证明 3 项，gulwani_cegar2.c、szymanski_safe、nest-if8.c。
- 丢失证明 3 项，cd、s_multipl_22、array_fill1_abstracted。
- 新增检错 0 项。
- 丢失检错 0 项。

## context-axis 相对首行

共同解决 697 项，累计墙钟由 1061.71 秒变为 1057.49 秒。

- 新增证明 4 项，gulwani_cegar2.c、szymanski_safe、string_concat-noarr.c、nest-if8.c。
- 丢失证明 3 项，cd、31.c、024-horn。
- 新增检错 0 项。
- 丢失检错 1 项，swimmingpool_9。

## context-affine 相对首行

共同解决 697 项，累计墙钟由 1060.71 秒变为 1069.27 秒。

- 新增证明 11 项，nested9.c、up2.c、fragtest_simple.c、szymanski_safe、NetBSD_g_Ctoc.c、string_concat-noarr.c、nest-if8.c、up3.c、up.c、up4.c、xyz2.c。
- 丢失证明 3 项，cd、31.c、sendmail-mime7to8_arr_three_chars_no_test_ok.c。
- 新增检错 0 项。
- 丢失检错 1 项，swimmingpool_9。
