# LoopInv 方法与数据集命名

在报告、图表与命令行中，**LoopInv** 表示冻结的完整方法。中文说明可写作「基于 ICE 的循环不变量合成器 LoopInv」。消融版本以括号标出实验特征。历史编号与存储键仅用于追溯具体配置和归档。

[完整方法与基线对照](comparison.md) · [开发集消融对照](ABLATION.md) · [可运行的配置](variants.json) · [命名代码](../../evaluation/catalog.py)

## 完整评测

| 正式名称 | 实验实现 | 复现标识 |
| --- | --- | --- |
| **LoopInv** | 性质引导、条件同余、仿射关系及分支条件等式，组合后通过 Z3 验证 | 原 M6.3，冻结提交 [154acbc](https://github.com/UltiMadow/sa-project/commit/154acbc1c3f061f353bbf397bea3af8a0bde287b) |
| Z3 Spacer | Z3 4.15.4 的 Fixedpoint 接口，查询错误出口可达性 | `spacer` |
| Golem | Golem 0.10.0，使用其 Spacer 引擎并启用见证验证 | `golem` |
| ICE-DT | 项目内复现的 ICE-DT-penalty 决策树学习器 | `ice-dt` |

ICE-DT 的主实验与仅限时复测使用相同的学习器。

## 消融配置

所有配置共用自适应 ICE、分阶段线性拟合、归纳不变量加强和稀疏方向选择。各行说明与父配置相比改变的机制。性质候选中 `P` 表示入口条件，`Q` 表示退出时要求满足的断言。

| 正式名称 | 父配置或变化 | 归档键 |
| --- | --- | --- |
| LoopInv (Adaptive Search) | 共享的自适应搜索配置 | `M4.3` |
| LoopInv (Postcondition) | 在自适应搜索前尝试 Q，失败样本交给 ICE | `Q` |
| LoopInv (Property Guidance) | 先后尝试 Q 与 P ∨ Q，失败后用空样本启动 ICE。主要内部对照 | `both-fresh` |
| LoopInv (Feedback Reuse) | 在性质引导上复用失败样本 | `M4.4` |
| LoopInv (Parity) | 在性质引导上加入模 2 候选 | `parity` |
| LoopInv (Global Congruences) | 在性质引导上用最大公约数发现全局同余 | `gcd` |
| LoopInv (Conditional Congruences) | 在全局同余上加入分支条件同余 | `gcd-phase` |
| LoopInv (Conserved Equalities) | 在条件同余上加入跨分支守恒等式 | `M6.1` |
| LoopInv (Branch Bounds) | 在条件同余上加入分支局部方向与辅助界 | `M6.2` |
| LoopInv (Affine Relations) | 同时使用守恒等式与分支辅助界 | `M6` |
| **LoopInv** | 在仿射关系联合配置上加入分支条件等式 | `M6.3` |

在项目根目录运行 `build/venv/bin/python -m evaluation.variant --help` 列出可用名称。例如下面两条命令分别运行完整方法和性质引导对照。

```bash
build/venv/bin/python -m evaluation.variant examples/phase_alternating.json
build/venv/bin/python -m evaluation.variant examples/phase_alternating.json --method 'LoopInv (Property Guidance)'
```

## 数据集

以下为本项目的子集名称。公开基准保留原有 Code2Inv 和 LaM4Inv 来源名。划分、去重和改写由本项目完成，引用结果时应写明使用了相应子集。

| 正式名称 | 用途 | 原版 | 改写 | 输入或清单 |
| --- | --- | ---: | ---: | --- |
| Code2Inv-Core | 早期回归 | 12 | 48 | [core](../b1/core.json) |
| Code2Inv-Extended-Dev | 新增开发程序 | 29 | 104 | [extended-dev](../b1/extended-dev.json) |
| Synthetic-Challenge | 线性关系、析取和错误对照 | 24 | 96 | [challenge](../b1/challenge.json) |
| LaM4Inv-Linear-Dev | 线性整数循环开发子集 | 107 | 408 | [b2-dev](../b2/b2-dev.json) |
| **Code2Inv-Extended-Test** | 按程序族留出，含末索引、偏移和锁三类 | 9 | 36 | [extended-test](../b1/extended-test.json) |
| **Code2Inv-Holdout** | 早期按程序留出的独立子集 | 33 | 132 | [holdout](../b1/holdout.json) |
| Synthetic-Modular | 同余专项，24 个安全程序和 6 个错误对照 | 30 | — | [modular](../m5/synthetic-modular.json) |
| Scalability | 60 次完整合成及 30 组固定样本重放 | — | — | [scale](../../loopinv/m42bc.py) |

前四组组成 **LoopInv 开发集**，含 172 个原版和 656 个改写。两个留出子集组成 **Code2Inv 泛化评测集**，含 42 个原版和 168 个改写。每个有改写的原版使用 −3、−1、+1、+3 四个系数。专项和规模实验单独统计。
