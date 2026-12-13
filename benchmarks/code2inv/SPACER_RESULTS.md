# Code2Inv 五方法对照

Python 3.13.12，Z3 4.15.4。每种方法对每个输入的求解预算为 10000 ms，四种 ICE 模式另有 128 轮上限。
每种方法评测 12 个原版和 48 个等价改写。原版的预先参考标签为 7 个安全、3 个错误、2 个未定。四种 ICE 模式在每个原版及其全部改写中共享候选常数的并集。

## 证明率与换元保留率

保留率的分母是该方法已证明原版的全部改写。新增数统计原版未获证明、改写后获证明的输入。
安全子集依据选样时的参考标签统计。证明率计入全部输入，只有 `PROVED` 计入分子。

| 方法 | 原版证明率 | 改写证明率 | 换元后保留 | 换元后新增 | 安全子集原版 | 安全子集改写 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `fixed` | 3/12 (25.0%) | 4/48 (8.3%) | 4/12 (33.3%) | 0 | 1/7 | 4/28 |
| `updates` | 5/12 (41.7%) | 12/48 (25.0%) | 12/20 (60.0%) | 0 | 3/7 | 12/28 |
| `guard` | 5/12 (41.7%) | 12/48 (25.0%) | 12/20 (60.0%) | 0 | 3/7 | 12/28 |
| `guard-branch` | 5/12 (41.7%) | 12/48 (25.0%) | 12/20 (60.0%) | 0 | 3/7 | 12/28 |
| `spacer` | 7/12 (58.3%) | 28/48 (58.3%) | 28/28 (100.0%) | 0 | 7/7 | 28/28 |

## 求解耗时

耗时包括 ICE 的谓词生成、搜索和验证，或 Spacer 的 Horn 规则构造和可达性查询。统计覆盖全部求解状态，求解计时在输入准备和等价核验完成后开始。

| 方法 | 原版中位数（ms） | 改写中位数（ms） | 60 项总耗时（s） | 超时数（原版 / 改写） |
| --- | ---: | ---: | ---: | ---: |
| `fixed` | 63.1 | 40.3 | 5.12 | 0 / 0 |
| `updates` | 65.6 | 47.4 | 5.47 | 0 / 0 |
| `guard` | 59.4 | 45.6 | 5.50 | 0 / 0 |
| `guard-branch` | 63.4 | 51.3 | 5.70 | 0 / 0 |
| `spacer` | 57.8 | 54.9 | 104.22 | 2 / 8 |

## 逐例结果

单元格显示原版状态和改写的 PROVED / VIOLATED / UNKNOWN 计数。

| 样例 | 参考标签 | `fixed` | `updates` | `guard` | `guard-branch` | `spacer` |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `code2inv_1` | 未定 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | UNKNOWN · 0/0/4 |
| `code2inv_2` | 未定 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | PROVED · 0/0/4 | UNKNOWN · 0/0/4 |
| `code2inv_3` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 |
| `code2inv_4` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 |
| `code2inv_5` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 |
| `code2inv_23` | 安全 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_24` | 安全 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |
| `code2inv_26` | 错误对照 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | VIOLATED · 0/4/0 |
| `code2inv_27` | 错误对照 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | VIOLATED · 0/4/0 |
| `code2inv_106` | 错误对照 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | VIOLATED · 0/4/0 |
| `code2inv_107` | 安全 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | UNKNOWN · 0/0/4 | PROVED · 4/0/0 |
| `code2inv_108` | 安全 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 | PROVED · 4/0/0 |

## 结果解读

- Spacer 证明了参考标签为安全的 7 个原版和 28 个改写，并在 3 个已知错误原版及其 12 个改写中都找到了可达的断言失败。
- Spacer 的 10 次超时集中在 `code2inv_1` 和 `code2inv_2` 的原版与全部改写。两者原版均可用 ICE 证明，`fixed` 找到的归纳不变量均为 `x >= 1 and y >= 0 and x >= y`。对这两个不变量分别重查了初始化、归纳保持和退出验证条件，六次查询均为 `unsat`。四种 ICE 模式在这两个原版的改写上均耗尽候选空间。
- `guard` 和 `guard-branch` 证明了相同的 5 个原版和 12 个改写。改写中位耗时从 45.6 ms 增至 51.3 ms。四种 ICE 模式的 `UNKNOWN` 均来自候选空间穷尽。
- 重新生成的 48 个改写与上一轮文件逐个一致。每个改写的入口、守卫、转移和后置条件各有一项等价查询，共 192 项，均为 `unsat`。超时运行的实测耗时包括 Z3 取消查询和返回结果的开销。

[选样记录](selection.json) · [等价核验记录](equivalence.json) · [300 次运行的原始数据](spacer_results.csv)
