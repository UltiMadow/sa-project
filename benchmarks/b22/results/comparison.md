# B2.2 LaM4Inv（开发子集） 同预算对照

107 个原版、408 个等价改写。每项每方法限时 10000 ms，ICE 至多 128 轮，最多并行 8 个原版组。每次运行独立计时。
所有输入均计入分母。保留率只统计本方法已证明原版的可用改写。超时包含在未定内，工具错误单列。P90 取上取整秩，计时覆盖全部状态。

| 方法 | 原版 | 改写 | 换元保留 | 获证 | 违反 | 未定 | 超时 | 工具错误 | 中位 ms | P90 ms | 累计秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fixed | 53/107 (49.5%) | 116/408 (28.4%) | 104/204 (51.0%) | 169 | 0 | 346 | 1 | 0 | 65.0 | 529.5 | 242.82 |
| updates | 65/107 (60.7%) | 179/408 (43.9%) | 172/252 (68.3%) | 244 | 0 | 271 | 0 | 0 | 64.2 | 521.1 | 245.75 |
| guard | 68/107 (63.6%) | 204/408 (50.0%) | 196/260 (75.4%) | 272 | 0 | 243 | 1 | 0 | 65.5 | 491.4 | 245.85 |
| guard-branch | 68/107 (63.6%) | 207/408 (50.7%) | 199/260 (76.5%) | 275 | 0 | 240 | 0 | 0 | 65.8 | 528.5 | 222.26 |
| syntax | 80/107 (74.8%) | 303/408 (74.3%) | 298/308 (96.8%) | 383 | 0 | 132 | 0 | 0 | 64.6 | 605.2 | 111.21 |
| disjunctive | 88/107 (82.2%) | 336/408 (82.4%) | 333/340 (97.9%) | 424 | 0 | 91 | 0 | 0 | 74.1 | 677.8 | 122.02 |
| adaptive | 88/107 (82.2%) | 336/408 (82.4%) | 333/340 (97.9%) | 424 | 0 | 91 | 0 | 0 | 74.3 | 813.9 | 147.04 |
| adaptive-linear | 95/107 (88.8%) | 366/408 (89.7%) | 363/368 (98.6%) | 461 | 0 | 54 | 40 | 0 | 77.7 | 3273.1 | 586.51 |
| Z3 Spacer | 86/107 (80.4%) | 340/408 (83.3%) | 327/332 (98.5%) | 426 | 0 | 89 | 89 | 0 | 7.1 | 10001.2 | 916.47 |
| Golem | 92/107 (86.0%) | 366/408 (89.7%) | 356/356 (100.0%) | 458 | 0 | 57 | 57 | 0 | 5.7 | 10010.7 | 629.58 |
| ICE-DT-penalty（复现） | 59/107 (55.1%) | 128/408 (31.4%) | 118/224 (52.7%) | 187 | 0 | 328 | 0 | 0 | 865.0 | 2780.7 | 588.48 |

## 按原版编号和换元系数配对

| A | B | 输入 | 均获证 | 仅 A | 仅 B | 均未获证 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| adaptive-linear | Golem | 全部 | 434 | 27 | 24 | 30 |
| adaptive-linear | Golem | 原版 | 88 | 7 | 4 | 8 |
| adaptive-linear | Golem | 改写 | 346 | 20 | 20 | 22 |
| adaptive-linear | ICE-DT-penalty（复现） | 全部 | 181 | 280 | 6 | 48 |
| adaptive-linear | ICE-DT-penalty（复现） | 原版 | 57 | 38 | 2 | 10 |
| adaptive-linear | ICE-DT-penalty（复现） | 改写 | 124 | 242 | 4 | 38 |
| adaptive-linear | Z3 Spacer | 全部 | 404 | 57 | 22 | 32 |
| adaptive-linear | Z3 Spacer | 原版 | 81 | 14 | 5 | 7 |
| adaptive-linear | Z3 Spacer | 改写 | 323 | 43 | 17 | 25 |
| Golem | Z3 Spacer | 全部 | 422 | 36 | 4 | 53 |
| Golem | Z3 Spacer | 原版 | 85 | 7 | 1 | 14 |
| Golem | Z3 Spacer | 改写 | 337 | 29 | 3 | 39 |
| Golem | ICE-DT-penalty（复现） | 全部 | 185 | 273 | 2 | 55 |
| Golem | ICE-DT-penalty（复现） | 原版 | 57 | 35 | 2 | 13 |
| Golem | ICE-DT-penalty（复现） | 改写 | 128 | 238 | 0 | 42 |

## ICE-DT 轮数限制的影响

补充实验单独重跑，保留每项 10 秒预算，取消 128 轮上限。新增和丢失均相对主实验。

| 输入 | 主实验获证 | 仅限时获证 | 新增 | 丢失 | 超过 128 轮 | 仅限时累计秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 全部 | 187 | 204 | 18 | 1 | 328 | 3180.56 |
| 原版 | 59 | 62 | 3 | 0 | 48 | 469.11 |
| 改写 | 128 | 142 | 15 | 1 | 280 | 2711.45 |

## 原版与改写逐项结果

每格为原版判定和改写获证数。单变量原版没有改写。

| 编号 | fixed | updates | guard | guard-branch | syntax | disjunctive | adaptive | adaptive-linear | Z3 Spacer | Golem | ICE-DT-penalty（复现） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| lam4inv_134 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_136 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_137 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_138 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_140 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_141 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 0/4 |
| lam4inv_142 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_143 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_144 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_145 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_146 | UNKNOWN · 2/4 | UNKNOWN · 2/4 | UNKNOWN · 2/4 | UNKNOWN · 2/4 | UNKNOWN · 2/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_147 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_148 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_149 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | UNKNOWN · 4/4 | PROVED · 1/4 |
| lam4inv_150 | PROVED · 0/4 | PROVED · 0/4 | PROVED · 0/4 | PROVED · 0/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_152 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_154 | UNKNOWN · 0/4 | PROVED · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_155 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 2/4 |
| lam4inv_157 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 0/4 |
| lam4inv_158 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_159 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 |
| lam4inv_163 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_165 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 3/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_171 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_172 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_173 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_174 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_176 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_178 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_179 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_180 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_181 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_182 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_183 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_184 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 |
| lam4inv_186 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 0/4 | PROVED · 0/4 | PROVED · 0/4 | PROVED · 0/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_187 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 3/4 | UNKNOWN · 2/4 | UNKNOWN · 0/4 |
| lam4inv_189 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 0/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_190 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_191 | UNKNOWN · 0/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_192 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 0/4 |
| lam4inv_193 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_194 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 |
| lam4inv_196 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_197 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_198 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_201 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_202 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_203 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_204 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_205 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_208 | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED |
| lam4inv_209 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_210 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_211 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_219 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_220 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_221 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_222 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_229 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_237 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_238 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_239 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_244 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_245 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 3/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_249 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 0/4 |
| lam4inv_250 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 0/4 |
| lam4inv_251 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_254 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_255 | UNKNOWN | UNKNOWN | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED |
| lam4inv_258 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_259 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_260 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_261 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_264 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 2/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_265 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_266 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | UNKNOWN · 4/4 | PROVED · 0/4 |
| lam4inv_267 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 |
| lam4inv_268 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_269 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_270 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_271 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_272 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_273 | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED | PROVED |
| lam4inv_274 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_275 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_276 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_277 | UNKNOWN · 0/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_278 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 |
| lam4inv_281 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_282 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 |
| lam4inv_284 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 |
| lam4inv_285 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 3/4 |
| lam4inv_286 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 |
| lam4inv_287 | PROVED · 1/4 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 2/4 |
| lam4inv_289 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_292 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
| lam4inv_293 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 1/4 |
| lam4inv_294 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | UNKNOWN · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_295 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| lam4inv_296 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_297 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_298 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_299 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 | UNKNOWN · 0/4 |
| lam4inv_305 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| lam4inv_314 | PROVED · 1/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 1/4 |
| lam4inv_315 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 | PROVED · 4/4 |
