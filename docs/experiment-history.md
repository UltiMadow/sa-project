# LoopInv 历史实验与复现命令

[返回运行指南](../README.md) · [课程报告](../LoopInv.pdf) · [论文数据与复现说明](../report/README.md)

这里保留各阶段的开发记录和复现命令。请从仓库根目录执行命令。早期章节中的默认配置、数据范围和运行限制对应当时的实验。查看课程报告使用的版本、统一结果和新增基线，请从上面的运行指南进入。

---

# LoopInv 循环不变量合成器

LoopInv 读取整数循环 JSON 或线性 Horn 子句 SMT-LIB，用 ICE 学习归纳不变量，以 Z3 核验安全证明。也可以从 ICE 反例恢复错误路径，或单独运行增量有界模型检测。参见 [CHC-COMP 开发集基线](../benchmarks/chc26/baseline/RESULTS.md)。

[冻结版泛化评测](../benchmarks/heldout/RESULTS.md) · [逐例对照](../benchmarks/heldout/decisions.csv) · [旧版方法与数据集名称](../benchmarks/generalization/NAMES.md) · [旧版泛化报告](../benchmarks/generalization/RESULTS.md) · [开发集消融](../benchmarks/generalization/ABLATION.md)

**CHC 正式评测已冻结主版本** [LoopInv context-steady](https://github.com/UltiMadow/sa-project/tree/m14.5-frozen)（M14.5，`a3b65f1`）。[正式消融与泛化方案](../docs/chc26-review/final-plan.md)和[冻结清单](../docs/chc26-review/freeze.json)记录了实验分工与配置。安装依赖并取得 Git 标签后，运行 `build/venv/bin/python -m evaluation.chc_freeze --smoke` 即可用两个合成样例核对历史快照。[805 题正式开发集实验](../benchmarks/chc26/formal-dev/NOTES.md)单列消融和外部对照。[五方法评测驱动及异常规则](../docs/chc26-review/driver.md)已另行冻结。[346 题最终留出评测](../benchmarks/chc26/formal-holdout/NOTES.md)已完成，原始结果与证据均已封存。

工作区另保留 `context-handoff`（M14.7）用于调度消融。参见[完整开发集实验](../benchmarks/chc26/handoff-context/NOTES.md)、[复现说明](#m147--八槽调度消融)、[上轮比较](../benchmarks/chc26/paced-context/NOTES.md)与[项目收尾建议](../docs/chc26-review/closeout.md)。

```bash
build/venv/bin/python -m loopinv.verify benchmarks/synthetic-polynomial/inputs/odd-2-shear-safe.smt2 --method context-steady
build/venv/bin/python -m loopinv.verify benchmarks/synthetic-polynomial/inputs/odd-2-shear-bug.smt2 --method context-handoff
```

## 环境配置

- Linux 或 WSL，使用 Bash 运行评测脚本。
- Python 3.10 或更高版本，带 `venv` 和 `pip`。Ubuntu 或 Debian 缺少虚拟环境模块时，可运行 `sudo apt install python3-venv`。
- [requirements.txt](../requirements.txt) 锁定 `z3-solver==4.15.4.0` 和用于 Code2Inv 导入的 `pycparser==2.23`。首次运行需要能访问 PyPI 或 pip 配置的镜像。

## 一键评测

在仓库根目录运行：

```bash
bash evaluate.sh
```

脚本会创建 `build/venv/`，安装依赖，运行单元测试和样例对照，并将 `sheared_counter` 的三个 SMT-LIB 验证查询写入 `build/proof/sheared_counter/`。

可以用 `SA_PYTHON` 选择 Python 解释器，用 `SA_VENV_DIR` 指定虚拟环境目录。例如：

```bash
SA_PYTHON=python3.12 SA_VENV_DIR=build/venv312 bash evaluate.sh
```

## 证明、证伪与证书回放

在仓库根目录完成环境配置后，运行以下命令。前三次调用分别使用路径恢复、离线检查器和增量 BMC。

```bash
build/venv/bin/python -m loopinv.verify examples/wrong_assertion.json --trace-out build/trace.json
build/venv/bin/python -m loopinv.verify examples/wrong_assertion.json --check-trace build/trace.json
build/venv/bin/python -m loopinv.verify examples/wrong_assertion.json --method bmc --max-depth 100
build/venv/bin/python -m loopinv.verify examples/sheared_counter.json
```

| 选项 | 行为 |
| --- | --- |
| `--method recover`（默认） | LoopInv (Trace Recovery) 保留完整证明搜索，复用 ICE 图与已有的 0 至 2 步查询 |
| `--method proof` | 仅搜索证明，保持原有的两态输出。原命令 `python -m loopinv` 也继续使用两态输出 |
| `--method bmc` | Incremental BMC 从 0 步逐层展开，包含 `--max-depth` 指定的最后一层，默认 100 |
| `--method schedule` | LoopInv (Verification) 在 ICE 轮次之间插入短证伪查询，按结果调度余下预算，见[调度与复现](#证明与证伪调度) |
| `--method piecewise` | 在固定预算交替调度上加入[分段仿射不变量](#分段仿射不变量)的生成和 ICE 筛选 |
| `--method periodic` | 在 `piecewise` 上加入[周期仿射不变量](#周期仿射不变量)，按余数推导线性关系，并回放有限前缀中的错误路径 |
| `--method stride` | 在 `periodic` 上加入[步长与跨界分析](#步长与跨界分析)，处理非单位步长、移动阈值和常数重置 |
| `--method quadratic` | 在 `stride` 上加入[二次轨迹与反馈边界](#二次轨迹与反馈边界)，处理累加器、分段耦合更新和反馈守卫 |
| `--timeout-ms 10000` | 单输入预算，包含在线路径检查。ICE 最多搜索 128 轮 |
| `--trace-out PATH` | 仅在得到 `VIOLATED` 时写入证书。文件包含输入摘要、变量顺序、整数状态、从 1 开始的分支编号、来源与深度 |
| `--check-trace PATH` | 根据原程序和证书独立核验。无效输入、证书不符或检查超时均以非零退出码结束 |

`PROVED` 表示不变量通过初始化、保持性与退出安全性三项检查。`VIOLATED` 表示存在一条已核验的执行路径。以 `wrong_assertion` 为例，按 `(x,y,n)` 排列的状态可以从 `(0,0,1)` 经分支 1 到达 `(1,2,1)`，此时退出且 `2 != 3*1`。`UNKNOWN` 表示预算内未获得证据。BMC 达到深度上限也只返回 `UNKNOWN`。`recover` 和 `bmc` 可以分别运行，下面的补全模式把 ICE 和 BMC 串联起来。

### 证伪评测

[完整表格与逐例证书](../benchmarks/falsification/RESULTS.md) · [Synthetic-Falsification 清单](../benchmarks/synthetic-falsification/manifest.json) · [算法与后续实验](../docs/M7.md)

| 命令 | 用途 |
| --- | --- |
| `make falsification-manifest` | 在 `build/` 中重建 70 个原版及参考答案，核验最短错误深度和安全不变量，逐文件比较 |
| `make bench-falsification-audit` | 重新验证已保存的证明及路径，重建表格并与归档逐字节比较，无需重新搜索 |
| `make bench-falsification WORKERS=8` | 对 858 个回归输入重跑冻结版与路径恢复，对 45 个专项开发输入额外运行 BMC，并单进程复测专项集，输出到 `build/falsification/` |

完整对照从本地 Git 提交 `154acbc` 导出冻结包到临时目录并核验 SHA-256，需保留该提交的历史。清单复核、归档复核与单程序分析只使用仓库文件。专项集中另有 25 个按生成模板留出的原版，开发评测不会调用求解方法评测它们。

## ICE 反例引导的路径补全

[路径引导对照](../benchmarks/guidance/RESULTS.md) · [定深搜索对照](../benchmarks/depth/RESULTS.md) · [关系剪枝对照](../benchmarks/relation/RESULTS.md) · [加速对照](../benchmarks/acceleration/RESULTS.md) · [算法](../docs/M7.md)

下面的程序从 `x = 0` 开始，每步加一，到 `x = 100` 时违反断言。先导出 ICE 历史和双向补全的证书，独立回放，再让普通 BMC 读取同一份历史。

```bash
build/venv/bin/python -m loopinv.verify examples/guided_counter.json --method bidirectional --snapshot-out build/guided-counter-ice.json --trace-out build/guided-counter-trace.json
build/venv/bin/python -m loopinv.verify examples/guided_counter.json --check-trace build/guided-counter-trace.json
build/venv/bin/python -m loopinv.verify examples/guided_counter.json --method plain --snapshot-in build/guided-counter-ice.json
build/venv/bin/python -m loopinv.verify examples/guided_counter.json --method depth --snapshot-in build/guided-counter-ice.json --no-fallback
```

| `--method` | ICE 结束时仍未判定的程序如何搜索 |
| --- | --- |
| `plain` | 从任意合法入口展开到任意错误出口，作为同预算对照 |
| `prefix` | 从已知可达状态出发，向前搜索错误出口 |
| `suffix` | 从任意合法入口出发，搜索能接上已知错误后缀的状态 |
| `bidirectional` | 从已知前缀末端出发，搜索通向已知后缀起点的连接段 |
| `depth-symbolic` | 从双向端点和每步固定变化的线性表达式推导候选深度，每个候选做一次完整的符号展开与查询 |
| `depth` | 在上述定深查询中，代入已知初值且增量固定的变量，保留所有守卫和转移 |
| `relation-prune` | 为每个深度保留具体的起点与终点配对，用区间和同余条件排除不可连接的组合 |
| `relation` | 进一步利用端点强制要求的增量。若所有原始配对都被排除，尝试缩短已知前缀或后缀重新配对 |

以上模式默认总预算 10 秒，ICE 最多用 2 秒且不超过总预算的四分之一，最多 128 轮。引导模式默认给受限查询分配剩余时间的三分之一。若没有适用的进度等式、未找到连接段或引导超时，普通 BMC 从零步重新搜索。即使已得到模型，完整路径未能在总预算内通过检查时仍返回 `UNKNOWN`。

- `--snapshot-in` 跳过 ICE，核对程序摘要、变量顺序和样本语义。此时 `--timeout-ms` 用于快照核验和补全，可加 `--history-limit 10` 只使用前 10 条记录。正式对照会另外扣除生成快照的实测成本。
- `--no-fallback` 让受限搜索使用全部剩余时间。`--max-depth` 限制拼接后的完整路径长度，所有补全模式默认只限时。
- 定深模式的 `progress` 按变量顺序列出每个线性表达式的系数和单步增量，`predicted_gaps` 给出候选连接步数。例如本次归档的 `linear_100_b` 得到 `[[[1],1]]` 和 `[66]`，已知前缀 33 步、后缀 1 步，完整路径 100 步。
- 输出的 `via` 区分 ICE 直接判定、图恢复、引导命中、普通搜索、回退和未判定。对引导命中，`prefix + gap + suffix = depth`。`guided_queries`、`plain_queries` 和 `ice_queries` 分开计数。

### 复现关系剪枝

以下样例取自 `deep/reset_1000_b`。`relation_reset.ice` 摘录了归档中形成两个前缀和一个错误后缀的 7 条样本，方便单独观察剪枝。正式对照使用完整归档。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_reset.json --method relation --snapshot-in examples/relation_reset.ice --no-fallback --trace-out build/relation-trace.json
build/venv/bin/python -m loopinv.verify examples/relation_reset.json --check-trace build/relation-trace.json
```

`relations.rejected` 中应看到从 (3, 1) 到 (999, 999) 的 996 步候选被排除。`relations.pairs` 中，从 (2, 2) 开始的 997 步连接要求 y 每步加一。输出的 `slopes` 按变量下标从 0 计数，`retreat` 表示比原先两个片段合计少复用多少步。一次引导查询即可拼接并核验 2 + 997 + 1 = 1,000 步。

### 补全评测与复核

| 命令 | 用途 |
| --- | --- |
| `make bench-guidance-audit` | 离线重验归档快照、不变量、错误路径和复用的前后缀，逐字节比较主表与统计 |
| `make bench-guidance WORKERS=8 GUIDANCE_WORKERS=12` | 在三个开发集上重新收集 ICE 历史、运行四组对照并核验证据，输出至 `build/guidance/` |
| `make bench-depth GUIDANCE_WORKERS=12` | 使用 `benchmarks/guidance/` 归档的相同历史和 ICE 耗时，重跑普通、双向、仅定深和定深代入，输出至 `build/depth/` |
| `make bench-depth-audit` | 重算候选深度，用 Z3 检查进度等式，复核所有主表证据并比较表格 |
| `make bench-depth-serial` | 对主表中相较普通补全新增的两个 AE-VAL 输入进行串行复测 |
| `make bench-relation GUIDANCE_WORKERS=12` | 沿用相同归档，重跑普通、定深、仅关系剪枝和完整版四组，输出至 `build/relation/` |
| `make bench-relation-audit` | 重算配对，用 Z3 核验投影转移、排除条件、极值增量以及所有主表证据，逐字节比较归档统计 |
| `make bench-relation-serial` | 串行复测三个重置样例与 `split_24_b`、`split_49_b`，结果单独保存 |

## 循环加速与压缩证书

[四组开发集对照](../benchmarks/acceleration/RESULTS.md) · [复测与样例分析](../benchmarks/acceleration/NOTES.md) · [算法与正确性](../docs/M7.md)

以下程序先执行 50,000 步 `y += 1`，再执行 50,000 步 `y -= 1`。退出时 `y == 0` 违反断言。第一条命令运行多段加速，第二条独立核验 100,000 步的压缩证书。

```bash
build/venv/bin/python -m loopinv.verify examples/accelerated_phases.json --method accelerate --trace-out build/accelerated-trace.json
build/venv/bin/python -m loopinv.verify examples/accelerated_phases.json --check-trace build/accelerated-trace.json
```

- `--method accelerate-single` 尝试用单个重复分支连接路径。已知 ICE 前后缀不占用这一段。
- `--method accelerate` 最多合成 6 段，允许多个阶段以及带模运算守卫的短周期。输出 `via=accelerated` 表示压缩证书已通过原程序检查，`acceleration.phases` 是合成段数，`acceleration.anchored` 表示是否使用已知 ICE 端点。
- 两种模式沿用 10 秒总预算和 ICE 阶段。默认给加速器至多 1 秒且不超过剩余时间的四分之一，失败后在同一截止时间内运行 `relation` 及其普通 BMC 回退。`--no-fallback` 将全部剩余时间用于加速搜索并关闭后续回退。`--max-depth` 限制包含前后缀的总步数。
- `--check-trace` 自动识别原逐步证书和 `loopinv-segments-v1` 压缩证书。压缩证书记录初态与每段的重复次数、分支编号和增量。检查器直接在原始转移上查找任意中间步的违规情况，并检查入口、总步数和错误出口。所有阶段均通过才能返回 `VIOLATED`。证书不保证最短。

| 命令 | 用途 |
| --- | --- |
| `make bench-acceleration GUIDANCE_WORKERS=12` | 复用归档历史，重跑普通补全、关系剪枝、单段和多段加速，结果写入 `build/acceleration/` |
| `make bench-acceleration-audit` | 无需重新搜索，离线核验主表全部证据，检查所用 ICE 路径并比较重建的表格 |
| `make bench-acceleration-serial` | 对 11 个长路径或计时敏感的开发输入串行复测关系剪枝和多段加速 |

## 证明与证伪调度

[开发集对照](../benchmarks/scheduling/dev/RESULTS.md) · [回归集对照](../benchmarks/scheduling/regression/RESULTS.md) · [分析与串行复测](../benchmarks/scheduling/NOTES.md) · [算法](../docs/M7.md)

在同一总时限内搜索安全不变量和错误路径。默认执行方式仍为 `recover`。以下命令可在同一程序上比较三种调度，并独立核验证书。

```bash
build/venv/bin/python -m loopinv.verify examples/accelerated_phases.json --method accelerate
build/venv/bin/python -m loopinv.verify examples/accelerated_phases.json --method schedule-fixed
build/venv/bin/python -m loopinv.verify examples/accelerated_phases.json --method schedule --timeout-ms 10000 --trace-out build/scheduled-trace.json --snapshot-out build/scheduled.ice
build/venv/bin/python -m loopinv.verify examples/accelerated_phases.json --check-trace build/scheduled-trace.json
```

| 方法 | 默认 10 秒下的行为 |
| --- | --- |
| `accelerate` | 先做最多 2 秒证明，未解决再尝试多段加速、关系引导和普通 BMC |
| `schedule-fixed` | 保留 2 秒有效证明预算。存在可复用的前缀或后缀时，在 ICE 轮次间插入至多两次短查询，每次最多 100 毫秒 |
| `schedule` | 沿用上述交替调度。两次短查询都未命中时，证明预算可再增加 2 秒。无论是否延期，最终补全都沿用原总截止时间 |

`phase` 表示判定来自 ICE、短查询或最终补全，依次记为 `ice`、`probe`、`completion`。结合 `via` 查看具体证据来源。`events` 记录插入短查询时的样本数、可用前后缀长度、查询次数、耗时和追加时间。`ice_ms`、`probe_ms`、`search_ms` 分别统计有效证明时间、短查询时间与最终补全时间。`replay_ms` 已计入相应阶段。

两种交替调度都需要现场运行 ICE，可用 `--snapshot-out` 导出停止时的实际历史。要用已有快照或关闭回退做单独实验，请使用 `accelerate` 等补全模式。`--max-depth` 约束整条错误路径。未能找到指定深度以内的证书时仍需通过三项验证才能输出 `PROVED`。

| 命令 | 用途 |
| --- | --- |
| `make bench-scheduling WORKERS=8` | 在 165 个开发输入上重跑路径恢复、普通补全、固定加速和两种交替调度，输出到 `build/scheduling/dev/` |
| `make bench-scheduling-regression WORKERS=8` | 在 858 个回归输入上比较路径恢复、固定加速和两种交替调度，输出到 `build/scheduling/regression/` |
| `make bench-scheduling-serial` | 对 5 个诊断样例按正序、反序各运行一次，输出到 `build/scheduling/serial.json` |
| `make bench-scheduling-audit` | 离线复核主表与串行记录中的证据，逐字节比较两套主表及统计 |

## 分段仿射不变量

[算法与示例](../docs/M8.md) · [开发集](../benchmarks/piecewise/dev/RESULTS.md) · [回归集](../benchmarks/piecewise/regression/RESULTS.md) · [结果分析](../benchmarks/piecewise/NOTES.md)

`piecewise` 沿共同计数器划分阶段，通过每段的更新和起点值推导等式。它保留 `schedule-fixed` 的 2 秒有效证明预算和完整证伪回退。默认命令仍使用 `recover`，环境依赖不变。

```bash
build/venv/bin/python -m loopinv.verify examples/piecewise_window.json --method piecewise
build/venv/bin/python -m evaluation.reachability_case aeval split_47_a --method piecewise
build/venv/bin/python -m evaluation.reachability_case aeval split_47_a --method schedule-fixed
```

第一条命令证明一亿步窗口的安全性。第二条使用只读参数决定阶段边界，第三条提供同预算对照。查看输出中的 `invariant` 和 `piecewise`。其中 `partitions` 记录计数器和切点，`clauses` 是生成的候选，`sizes` 是每次提交验证的合取项数，`selected` 给出最后一次尝试的候选下标（从 0 开始）。`piecewise.proved` 标识分段候选是否直接通过三项检查。最终程序判定以顶层 `status` 为准。

| 命令 | 用途 |
| --- | --- |
| `make bench-piecewise WORKERS=8` | 对 165 个开发输入重跑两组对照，输出到 `build/piecewise/dev/` |
| `make bench-piecewise-regression WORKERS=8` | 对 858 个回归输入重跑对照，输出到 `build/piecewise/regression/` |
| `make bench-piecewise-serial` | 选择任一组未定或异常的回归输入，串行重复主对照，再用全部 10 秒做纯证明诊断，另存 `serial.json` 和 `proof-only.json` |
| `make bench-piecewise-audit` | 重验归档中的不变量、错误路径与串行记录，逐字节比较主表和统计 |

## 周期仿射不变量

[算法与推导](../docs/M8.md#周期仿射不变量) · [开发集](../benchmarks/periodic/dev/RESULTS.md) · [回归集](../benchmarks/periodic/regression/RESULTS.md) · [结果分析](../benchmarks/periodic/NOTES.md)

`periodic` 适合含取模分支的循环。它沿用 `piecewise` 的分段分析、ICE 验证和证伪回退。两种模式在 10 秒总时限下都最多使用 2 秒进行证明。默认模式仍为 `recover`，无需安装新依赖。

```bash
build/venv/bin/python -m loopinv.verify examples/periodic_counter.json --method periodic
build/venv/bin/python -m evaluation.reachability_case aeval split_08_a --method periodic
build/venv/bin/python -m evaluation.reachability_case aeval split_32_b --method periodic --trace-out build/prefix.json
build/venv/bin/python -m evaluation.reachability_case aeval split_32_b --check-trace build/prefix.json
```

第一例每两步让 `x` 加 2、`y` 加 1。查看 `invariant` 可见偶数步满足 `x - 2*y == 0`，奇数步满足 `x - 2*y == -1`。第二例使用公开基准。最后两条命令导出并独立回放一条错误路径。

`periodic.partitions` 记录余数图的入口、边数、周期净增量或有限前缀规模。`periodic.proved` 只记录周期候选是否直接证明成功，最终判定看顶层 `status`。路径来源 `periodic-prefix` 表示在构造前缀时发现了错误并已逐步核验。

| 命令 | 用途 |
| --- | --- |
| `make bench-periodic` | 配对运行 165 个开发输入并复核证据 |
| `make bench-periodic-regression` | 配对运行 858 个回归输入并复核证据 |
| `make bench-periodic-audit` | 从归档的逐例结果复核不变量和路径，逐字节比对报告与统计 |

默认使用 4 个并发进程，输出位于 `build/periodic`。可用 `PERIODIC_WORKERS=1` 串行运行，或用 `PERIODIC_OUT` 指定输出目录。

## 步长与跨界分析

[算法与样例](../docs/M8.md#步长与跨界分析) · [开发集](../benchmarks/stride/dev/RESULTS.md) · [回归集](../benchmarks/stride/regression/RESULTS.md) · [实验分析](../benchmarks/stride/NOTES.md)

`stride` 保留 `periodic` 的证明与证伪策略。当分支条件涉及相对速率或非单位步长时，它会尝试概括同一分支的连续多步更新，计算跨过阈值后可能落在哪些位置。默认模式仍为 `recover`，无需新依赖。

```bash
build/venv/bin/python -m loopinv.verify examples/stride_reset.json --method stride
build/venv/bin/python -m evaluation.reachability_case aeval split_35_a --method stride
build/venv/bin/python -m evaluation.reachability_case aeval split_09_a --method stride
build/venv/bin/python -m unittest discover -s tests -p test_stride.py -v
```

第一例从 0 开始每次加 3，首次越过 100 时恰好到达 102，下一步把 `y` 重置为 0。后两例分别演示移动阈值、重置前后的奇偶性变化。输出中的 `stride.partitions` 记录各阶段的来源、分支编号、步长或重置常量以及保留的余数关系。`stride.proved` 表示新候选直接通过了三项验证，最终判定看顶层 `status`。

| 命令 | 用途 |
| --- | --- |
| `make bench-stride` | 在 165 个开发输入上比较 `periodic` 和 `stride`，重验所有证明及错误路径 |
| `make bench-stride-regression` | 在 858 个回归输入上进行同预算对照及复核 |
| `make bench-stride-audit` | 离线复核归档，重新生成并逐字节比对两套报告与统计 |

默认使用 4 个并发进程，结果保存在 `build/stride`。可用 `STRIDE_WORKERS=1` 串行运行，或用 `STRIDE_OUT` 指定输出目录。

## 二次轨迹与反馈边界

[算法与样例](../docs/M8.md#二次轨迹与反馈边界) · [开发集](../benchmarks/quadratic/dev/RESULTS.md) · [回归集](../benchmarks/quadratic/regression/RESULTS.md) · [实验分析](../benchmarks/quadratic/NOTES.md)

`quadratic` 先运行 `stride` 的候选生成器，再尝试推导具有常数一阶或二阶差分的轨迹。复杂反馈更新还可以使用出口条件和分支边界生成线性候选。验证时仍要检查原循环的三个条件。环境依赖和默认模式 `recover` 保持不变。

```bash
build/venv/bin/python -m loopinv.verify examples/quadratic_counter.json --method quadratic
build/venv/bin/python -m evaluation.reachability_case aeval split_29_a --method quadratic
build/venv/bin/python -m evaluation.reachability_case aeval split_39_a --method quadratic
build/venv/bin/python -m unittest discover -s tests -p test_quadratic.py -v
```

第一例从 0 开始，每轮把旧的 `x` 累加到 `sum`。输出的 `invariant` 包含 `x + 2*sum == (x)**2`。当 `x` 首次达到 22 时，`sum > 10*x` 成立，下一次更新开始增加 `hits`。输入 JSON 的更新与断言仍使用原有语法，平方项仅用于导出的证明。

`quadratic.partitions` 中的 `kind` 区分 `quadratic`（二次轨迹）、`affine`（分段线性轨迹）和 `feedback`（反馈边界）。`phases` 中的 `length` 为该段包含的循环头状态数，`null` 表示无上界。`quadratic.sizes` 记录 ICE 每次提交的子句数。`quadratic.proved` 只表示该模块直接证明成功，程序判定见顶层 `status`。

| 命令 | 用途 |
| --- | --- |
| `make bench-quadratic` | 配对运行 165 个开发输入，比较 `stride` 与 `quadratic`，核验各项证据并区分证明来源 |
| `make bench-quadratic-regression` | 重跑 858 个回归输入的同预算对照并核验证据 |
| `make bench-quadratic-audit` | 仅从归档重放证明与路径，重新生成并逐字节核对报告和统计 |

默认使用 4 个并发进程。可指定 `QUADRATIC_WORKERS=1` 串行运行，或用 `QUADRATIC_OUT` 修改默认输出目录 `build/quadratic`。

## 多阶段循环与深层错误评测

[六组对照表](../benchmarks/reachability/RESULTS.md) · [实验分析与异常复测](../benchmarks/reachability/NOTES.md) · [AE-VAL 逐例结果](../benchmarks/reachability/aeval/decisions.csv) · [合成集逐例结果](../benchmarks/reachability/deep/decisions.csv)

| 数据集 | 开发输入 | 留出输入 | 用途 |
| --- | ---: | ---: | --- |
| [AE-VAL Multi-Phase](https://github.com/chc-comp/aeval-benchmarks) | 36 | 18 | 多阶段整数循环安全证明 |
| [AE-VAL Unsafe](https://github.com/chc-comp/aeval-unsafe) | 36 | 18 | 与安全版共享入口和转移的错误程序 |
| [Synthetic-Deep-Reachability](../benchmarks/deep-reachability/manifest.json) | 48 | 0 | 四个程序族，最短错误深度从 100 到 100,000，每组有安全对照 |

单例入口只读取开发集。下面的命令可以查看第一对 AE-VAL 程序中的错误版、比较两种 BMC 预算，最后离线重放导出的路径。常规预算为 10 秒，`bmc` 还限制深度为 100，`bmc-time` 只限时。

```bash
build/venv/bin/python -m evaluation.reachability_case aeval split_01_b --show
build/venv/bin/python -m evaluation.reachability_case aeval split_01_b --method bmc
build/venv/bin/python -m evaluation.reachability_case aeval split_01_b --method bmc-time --trace-out build/aeval-trace.json
build/venv/bin/python -m evaluation.reachability_case aeval split_01_b --check-trace build/aeval-trace.json
build/venv/bin/python -m evaluation.reachability_case deep phases_1000_a --method recover
```

如果本机未在限时内找到路径，程序返回 `UNKNOWN`，不会写入新证书。还可使用 `proof`、`spacer` 和 `golem`。前者需本地 Git 历史含冻结提交，Golem 需先运行 `make golem-setup`。AE-VAL 清单中带 `aeval-smt` 标记的案例包含取模或整数除法，应使用上述专用入口。

| 命令 | 用途 |
| --- | --- |
| `make bench-reachability-audit` | 离线复验已存证据、重建报告并逐文件对比。无需上游源码或 Golem 程序 |
| `make reachability-manifests` | 按固定版本重建两组输入并比较。首次下载的两个上游 ZIP 缓存在 `build/aeval/` |
| `make bench-reachability WORKERS=8` | 从现有清单运行 432 次公开集和 288 次合成集评测，写入 `build/reachability/`，不评测留出程序 |
| `build/venv/bin/python -m evaluation.optimizer_check` | 对发生进程异常的公开样例单独复测默认与 wmax 后端，写入 `build/reachability/optimizer-check.json` |

## CHC-COMP 2026 的 LIA-Lin 静态分析

[结构统计与分区结果](../benchmarks/chc26/RESULTS.md) · [逐项清单及重复映射](../benchmarks/chc26/inventory.csv) · [固定版本和摘要](../benchmarks/chc26/manifest.json) · [实验协议](../benchmarks/chc26/PROTOCOL.md)

本阶段只读取并分析 [官方清单](https://github.com/chc-comp/chc-comp26-benchmarks/blob/b4fa7a708e5863bbcdb5de50d692ead3a67cbedc/LIA-Lin.set) 的 1,406 项。去重后 1,268 项，其中历史隔离 117 项，开发 805 项，最终留出 346 项。当前分级估计导入难度，未测证明率。以下命令均不执行 CHC 求解。

| 命令 | 用途 |
| --- | --- |
| `make chc26-audit` | 离线核对归档、分组、划分哈希及表格，不需要上游文件 |
| `make chc26-fetch WORKERS=4` | 使用 Git 获取固定版本的清单和必要文件，缓存于 `build/chc26/sparse`，再次运行只补缺失的对象 |
| `make chc26-rebuild` | 从缓存重新做静态分析，与归档的六份文件逐字节比较 |
| `build/venv/bin/python -m unittest discover -s tests -p test_chc26.py -v` | 仅执行结构分析和分区测试 |

首次获取需要支持部分克隆的 Git 及 GitHub 网络连接。使用 Git 对象缓存，无需检出整个上游仓库。后续开发代码使用 `evaluation.chc26.load_dev()` 读取开发集的匿名标识及原始 SMT-LIB 字节。完整清单只用于静态审计和最终冻结后的评测。

## 线性 CHC 前端与关系式转移

`loopinv.verify` 可以直接读取 `.smt2`、`.chc` 和原有的 JSON。以下样例在仓库中自带，无需下载比赛数据。

```bash
build/venv/bin/python -m loopinv.verify examples/relational_safe.smt2 --method quadratic
build/venv/bin/python -m loopinv.verify examples/relational_unsafe.smt2 --method bmc --max-depth 2 --trace-out build/chc-trace.json
build/venv/bin/python -m loopinv.verify examples/relational_unsafe.smt2 --check-trace build/chc-trace.json
build/venv/bin/python -m loopinv.verify examples/mixed_flag_safe.smt2 --method quadratic
build/venv/bin/python -m loopinv.verify examples/mixed_flag_unsafe.smt2 --method bmc --max-depth 3 --trace-out build/mixed-trace.json
build/venv/bin/python -m loopinv.verify examples/mixed_flag_unsafe.smt2 --check-trace build/mixed-trace.json
build/venv/bin/python -m unittest discover -s tests -p test_chc.py -v
```

- [安全例](../examples/relational_safe.smt2) 从 0 出发，当前值小于 10 时，允许后继取当前值到当前值加 5 之间的任意整数。最大可达值为 14，ICE 可以证明 `x0 <= 14`。
- [错误例](../examples/relational_unsafe.smt2) 每步增量为 1 或 2，到达 3 时出错。最短轨迹有两步，两次增量必须不同。BMC 可以输出 `0 → 2 → 3` 或 `0 → 1 → 3`，回放逐步验证局部变量是否存在。
- [布尔与整数安全例](../examples/mixed_flag_safe.smt2) 同时更新 `flag' = not flag` 与 `n' = 1 - n`，ICE 可以学到 `x0 == x1`，即标志位的数值等于计数器。
- [布尔与整数错误例](../examples/mixed_flag_unsafe.smt2) 每步翻转标志位并递增计数器，BMC 最短反例为 `(0,0) → (1,1) → (0,2) → (1,3)`。
- CHC 可满足意味着存在满足全部子句的关系解释。输出中的 `PROVED` 对应 `chc_status=sat`，`VIOLATED` 对应 `unsat`。`UNKNOWN` 和 `UNSUPPORTED` 均没有安全结论。三项 `chc.equivalence` 的 `unsat` 仅表示找不到转换前后的差异。命令行的 `--timeout-ms` 覆盖导入、求解和证书复核，完整用时见 `total_ms`，导入用时见 `chc.import_ms`。

[前端](../loopinv/chc.py) 解析 SMT-LIB HORN 的声明、全称量化断言、事实和蕴含式。支持多个关系、多个入口、多个转移和多个安全查询，每条规则的前提至多出现一个关系原子。关系可为零元，或带整数、布尔及混合参数。支持 `let`、整数和布尔局部变量、`ite` 和常数非零除数的 `div`、`mod`。暂不支持非线性 Horn 子句、非线性乘法、无关系前提的独立 `false` 查询和 Z3 的 `rule/query` 扩展语法。

[关系式循环模型](../loopinv/relational.py) 按参数位置建立 `x0, x1, ...`，将每条规则的局部变量限制在该规则内部。入口取并集，转移保留分支顺序，任意状态都要检查错误条件。未赋值的后继分量只受原有公式约束。仅当每个分支都能还原出完整仿射赋值时，才会提供依赖赋值的候选生成和加速信息。

转换时另用参数等式与存在量词构造每条原始规则的关系，Z3 分别检查入口、逐分支转移、错误条件的异或是否不可满足。导出证明前按原始子句复核打印的不变量。普通错误轨迹还会在原始子句上逐步查找见证，压缩轨迹在已核验的转移关系上做符号回放。CHC 证书绑定到输入文本，修改输入后需重新生成。

### 布尔状态的整数编码

输出的 `chc.arguments` 和 `chc.sorts` 逐位对应。例如 `Reach(Bool, Int)` 产生 `x0, x1`。证书中的 `x0` 以 0 表示假、1 表示真，`x1` 是普通整数。编码给每个布尔位置添加 `0 <= x <= 1`，再用 `x == 1` 代替原布尔值。入口和错误条件约束当前状态，每条转移同时约束当前与后继状态。未指定更新的布尔后继可以在 0 和 1 之间自由选择。

等价性检查的参考公式保留原始布尔参数，先在原类型上消去量词，再用 `x == 0 or x == 1` 限定取值并用 `x != 0` 解释为布尔值。这样可以检查遗漏的取值范围和错误翻译。复核证明和具体轨迹时直接在原始子句中使用 `ite(flag, 1, 0)`。高维程序有较多候选，ICE 构造选择变量和优化目标时每 256 项检查一次剩余时间。

### 多关系与程序计数器

```bash
build/venv/bin/python -m loopinv.verify examples/multi_phase_safe.smt2 --method quadratic
build/venv/bin/python -m loopinv.verify examples/multi_phase_unsafe.smt2 --method bmc --max-depth 2 --trace-out build/multi-trace.json
build/venv/bin/python -m loopinv.verify examples/multi_phase_unsafe.smt2 --check-trace build/multi-trace.json
```

多关系程序或单个零元关系使用 `(pc, x0, ..., xN)`。按规则中的首次出现顺序给每个关系分配编号，同一规则中先看前提再看结论。参数按位置共用寄存器，宽度取最大参数个数。每个关系使用自己的参数类型，未使用的位置固定为 0。单个非零元关系保留原有变量布局。

| [安全例](../examples/multi_phase_safe.smt2)中的关系原子 | pc | x0 | x1 |
| --- | ---: | ---: | ---: |
| `Ready(n)` | 0 | n | 0 |
| `Active(n, flag)` | 1 | n | `ite(flag, 1, 0)` |

安全例先加 1，返回时减 1。ICE 可以学到 `pc == x0`，对应 `Ready` 处计数为 0 和 `Active` 处计数为 1。[错误例](../examples/multi_phase_unsafe.smt2) 返回时漏掉减法，最短错误路径为 `Ready(0) → Active(1, true) → Ready(1)`。命令行的 `chc.locations` 给出原生关系签名，`chc.step_rules` 把从 1 开始的分支号映射到原始断言序号。证明复核把不变量中的 `pc` 和参数代回各自的原始关系。轨迹回放也检查编号、参数和补零位置。

只用于推出 `false` 的零元错误关系通常可以折叠为错误查询。若有入口可直接产生该关系，则保留其控制位置，以便识别零步反例。

默认通过量词消去得到转移公式。对于超过 64 个未直接出现在关系参数位置的局部变量，保留转移内部的存在量词，避免提前消去大块量词的开销。核验时打开同一组绑定，检查任意见证取值下的公式等价性。每次展开都有独立见证，具体路径回放时在两端状态固定后检查见证是否存在。该策略只用于转移，数量见 `chc.existential_steps`。

### 开发集导入与短时集成测试

准备好上游缓存后运行下列命令。两个入口均只调用 `load_dev()`，没有留出集选项。并行运行使用相互独立的进程，`WORKERS=1` 可切换到串行。

| 命令 | 检查范围 | 逐项记录 |
| --- | --- | --- |
| `make chc26-import-dev WORKERS=8` | 805 项的语法支持与等价性，导入预算每项 10 秒 | `build/chc26/import-dev.csv` |
| `make chc26-smoke-dev WORKERS=8` | 重复导入、两步增量 BMC 和 `quadratic` 组合方法，每种方法每项 1 秒，另做证书复核 | `build/chc26/smoke-dev.csv` |

[纯整数前端记录](../benchmarks/chc26/frontend/integer-dev.csv) · [混合类型前端记录](../benchmarks/chc26/frontend/mixed-dev.csv) · [多关系前端记录](../benchmarks/chc26/frontend/multi-dev.csv)

| 前端 | 成功导入 / 开发集 | 导入覆盖率 | 通过的等价性检查 | 未支持 | 导入未定 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 单关系纯整数 | 62 / 805 | 7.70% | 186 | 743 | 0 |
| 单关系整数与布尔 | 604 / 805 | 75.03% | 1,812 | 201 | 0 |
| 多关系整数与布尔 | 805 / 805 | 100% | 2,415 | 0 | 0 |

本轮两个命令的导入结果逐项一致。新增 201 项中，190 项有多个关系，11 项在折叠后只需要一个零元关系。有 2 项各保留了 2 条含存在量词的转移。CSV 的 `pc` 标识是否使用程序计数器，`relations` 是折叠后的关系数，`int_slots`、`bool_slots` 分别是各关系整数、布尔参数个数的最大值。最终留出集 346 项仍封存。

| 本轮输入 | 方法 | PROVED | VIOLATED | UNKNOWN |
| --- | --- | ---: | ---: | ---: |
| 已支持的 604 项 | 两步 BMC | 0 | 157 | 447 |
| 已支持的 604 项 | `quadratic` | 27 | 157 | 420 |
| 新增 201 项 | 两步 BMC | 0 | 30 | 171 |
| 新增 201 项 | `quadratic` | 29 | 30 | 142 |
| 全部 805 项 | 两步 BMC | 0 | 187 | 618 |
| 全部 805 项 | `quadratic` | 56 | 187 | 562 |

组合方法包含 BMC 回退。两种方法检出的 187 项错误完全重合，所有确定结论均通过重新导入后的独立证书复核。该测试用于检查前端、求解与证书回放，展开两步未找到反例无法说明程序安全。尚未与外部基线做正式性能对照。

上轮组合方法在原有 604 项上证明 29 项、检出 157 项错误。本轮保留 27 项证明和全部错误检出。对两项短时未定的程序串行复测，每项 1 秒时恢复 1 项，每项 10 秒时恢复 2 项。表中只列原始并行结果。

## CHC-COMP 开发集基线

[四方法对照表](../benchmarks/chc26/baseline/RESULTS.md) · [逐项记录与证书](../benchmarks/chc26/baseline/results.csv) · [软件版本与资源上限](../benchmarks/chc26/baseline/config.json) · [参考标签](../benchmarks/chc26/baseline/references.csv)

评测范围固定为 CHC-COMP 2026 LIA-Lin 去重开发集的 805 项。每个程序分别运行 LoopInv、Spacer、Golem 和 ICE-DT，只向求解进程提供匿名 SMT-LIB。脚本没有切换到最终留出集的选项。运行器从 Git 归档读取提交 `3ccf168` 中的 `loopinv` 包并校验摘要，无需切换分支。请使用包含该提交的完整 Git 历史。

### 10 秒预算下的开发集结果

| 方法 | 安全证明 | 错误检出 | 判定率 | 全集平均用时 | 超时 | 异常 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| LoopInv | 106 | 263 | 45.84% | 6.343 秒 | 432 | 4 |
| Spacer | 419 | 262 | 84.60% | 1.793 秒 | 123 | 1 |
| Golem | 405 | 263 | 82.98% | 1.975 秒 | 137 | 0 |
| ICE-DT | 164 | 0 | 20.37% | 6.541 秒 | 382 | 0 |

ICE-DT 另有 259 项主动返回未定。LoopInv 对 265 项参考错误输入检出 263 项，另有 6 项安全证明仅由 LoopInv 在本轮给出。安全证明的主要差距集中在 542 项单关系混合状态输入上，LoopInv 证明了 14 项，Spacer 证明了 275 项。ICE-DT 单独补足的 109 项安全证明中，104 项来自这一组。并集只能描述两种方法的互补性，尚未测量在一个预算内调度两者的效果。

[异常串行复测记录](../benchmarks/chc26/baseline/diagnostics.csv) 单独保留。LoopInv 的 4 项内存不足在 1 GiB 下复现，改为 4 GiB 后全部达到 10 秒时限。Spacer 的 1 项异常退出在两个上限下均复现。主表采用原始运行结果。测试机器为 Intel Core Ultra 9 285H，WSL 可见 16 个逻辑处理器，软件配置见归档。

### 复现命令

先按文首说明准备虚拟环境。重新求解需要 Linux x86-64、Git、`prlimit`（Ubuntu 的 `util-linux`）、虚拟环境中的 `z3` 可执行文件和 Golem 0.10.0。首次准备缓存和安装 Golem 需要访问 GitHub。

| 命令 | 用途 |
| --- | --- |
| `make chc26-baseline-audit` | 离线核对已归档的 3,220 条记录、参考表、摘要和统计，不启动求解器 |
| `make chc26-fetch WORKERS=4` | 如本机缺少缓存，获取固定版本的数据文件 |
| `make chc26-baseline-replay WORKERS=4` | 从缓存复核开发集参考信息，并重新导入程序核验 LoopInv 与 ICE-DT 的所有已保存证书 |
| `make chc26-baseline-dev CHC_DEV_OUT=build/chc26/rerun` | 运行完整对照并在输出目录下生成 `report/RESULTS.md`，自动检查或安装 Golem |
| `make chc26-baseline-resume CHC_DEV_OUT=build/chc26/rerun` | 按相同配置续跑中断的对照，只追加缺少的记录 |
| `make chc26-diagnose CHC_DEV_OUT=build/chc26/rerun` | 只对该次运行出现进程异常的输入串行复测，分别使用 1 GiB 和 4 GiB 地址空间，另写 `diagnostics.csv` |

默认并行数 `CHC_DEV_WORKERS=14`。资源有限时可调低，并在续跑时保持一致。每项在独立进程中运行，墙钟时限为 10 秒，虚拟地址空间上限为 1 GiB。进程启动、读取、导入、求解与内置核验全部计时。外层超时记为 `TIMEOUT`，内部求解返回未定记为 `UNKNOWN`，进程异常保留为 `ERROR`。输出目录按次创建，已有记录不会被新实验覆盖。

LoopInv 使用 `quadratic` 组合方法。ICE-DT 为本项目复现的 ICE-DT-penalty，最多 128 轮。两者使用同一个 CHC 前端，输出的证明或错误轨迹在预算内复核。Spacer 和 Golem 直接读取原始 CHC，Golem 启用见证验证。参考标签只在事后读取，明确标注占位的 9 项不计入方向一致率。该表用于项目内开发比较，未测最终留出集。

## ICE-DT 证明差集诊断

[实验结果与瓶颈分析](../benchmarks/chc26/ice-gap/RESULTS.md) · [109 项逐例诊断](../benchmarks/chc26/ice-gap/cases.csv) · [436 次计时及证书](../benchmarks/chc26/ice-gap/probes.csv)

从上述开发集基线按输入 SHA-256 筛出 ICE-DT 证明、LoopInv 超时的 109 项。计时进程仅读取匿名 SMT-LIB。全部实验使用 `3ccf168` 的冻结求解器，诊断开关只在独立进程内生效。项目最终留出分区和历史隔离分区均未参与。

| 限时诊断 | 证明 | 主要变化 |
| --- | ---: | --- |
| 原策略复跑 | 1/109 | 记录各阶段耗时，保留末尾 BMC |
| 增加证明时间 | 12/109 | 证明初始预算上限由 2 秒增至 8 秒 |
| 缩小固定池 | 96/109 | 在固定池中仅保留假谓词和一元边界，保留其他候选来源 |
| 直接检查 Q | 97/109 | 把错误条件的否定作为不变量，用完整验证条件和原始规则核验 |

增加证明时间和缩小固定池两组在末尾 BMC 前停止。直接检查 Q 不进入 ICE 搜索。每项外层限时 10 秒、地址空间 1 GiB。不同停止条件下的进程耗时只用于诊断。原始基线仍保留 109 项超时。

97 份证书只需一个布尔位。这些程序的入口公式无法完整转成候选语法，[关系式前端](../loopinv/relational.py) 把入口和安全性质的转换标记合并，导致 [候选生成](../loopinv/synthesis.py) 连可直接证明的 Q 也跳过了。

[ICE-DT](../loopinv/ice_dt.py) 在样本上计算变量、和与差的取值，从实际出现的取值中选择分裂阈值。[LoopInv 的 ICE 搜索](../loopinv/ice.py) 预先为每个候选建立选择变量和优化目标。原策略复跑中 76 项没有发起选择查询，状态宽度至少为 97 的 36 项全部未完成搜索器初始化。

离线逐条回放并用 Houdini 消去不满足入口或归纳条件的原子，确认 102 项仅用固定池中的一元边界就能合取证明。直接检查 Q 和缩小固定池的成功集合并集也有 102 项，两组集合相差各 1 项。组合方法的实际收益需要在完整开发集另测。

| 命令 | 用途 |
| --- | --- |
| `make chc26-gap-audit` | 离线核对开发集来源、各组覆盖、配置、摘要及报告，不启动求解器 |
| `make chc26-gap-replay WORKERS=4` | 从开发集缓存重新导入程序，复核 ICE-DT 与诊断证书、有限合取结论及非凸见证 |
| `make chc26-gap-dev CHC_GAP_OUT=build/chc26/ice-gap-new CHC_DEV_WORKERS=14 WORKERS=4` | 在新目录按模式分批计时，随后离线分析，并写出 `report/RESULTS.md` |
| `build/venv/bin/python -m unittest discover -s tests -p test_chc_gap.py -v` | 运行专项测试，无需上游缓存 |

重新运行与回放需要本地 Git 历史含冻结提交，并已运行 `make chc26-fetch`。计时并发数由 `CHC_DEV_WORKERS` 控制，离线并发数由 `WORKERS` 控制。Z3 选取的消去反例可能不同，回放检查各池结论，允许消去轮数变化。

## 独立性质验证与分层候选生成

[完整对照表](../benchmarks/chc26/layers/RESULTS.md) · [逐项对照](../benchmarks/chc26/layers/comparison.csv) · [串行复测](../benchmarks/chc26/layers/serial.csv)

| `loopinv.verify --method` | 策略 |
| --- | --- |
| `quadratic` | 保留原有性质开关与完整固定池。对照实验的原版复跑直接使用冻结提交 `3ccf168` |
| `independent-q` | 若安全性质 Q 可精确打印就优先尝试 Q。只有初始条件 P 和 Q 均可精确打印时才尝试 P ∨ Q |
| `layered` | 继承独立 Q，先用一元边界与程序谓词，按 ICE 反例扩充两变量边界 |

```bash
build/venv/bin/python -m loopinv.verify examples/relational_safe.smt2 --method independent-q --timeout-ms 10000
build/venv/bin/python -m loopinv.verify examples/relational_safe.smt2 --method layered --timeout-ms 10000
```

[独立 Q](../loopinv/synthesis.py) 只改变能尝试哪些候选。入口、归纳保持和出口检查始终使用原生公式。语法提取失败时的占位表达式不能作为完整证书输出。原有 `both-fresh` 语义保留，直接猜测失败后重新开始普通 ICE 搜索。

[分层生成](../loopinv/layers.py) 保留固定池的假谓词和一元边界，继续加入更新、守卫、语法等候选。当前合取无法满足已记录的正例、负例和蕴含样本时，先检查样本图是否已形成反例路径。仍需证明时，按样本取值的多样性排序变量，每组相同列最多取两个代表，每次最多考察 1,024 对变量，尝试两个方向的和与差。阈值来自程序常数。用位集表示每个边界排斥的样本，相同位集只保留一个代表，选出可共同满足当前样本的补充谓词。下一次冲突重新计算位集。

[学习器](../loopinv/linear.py) 只给选中的新谓词创建 Z3 选择变量，扩充后重新编码全部历史。找不到可行补充时继续已有的同余、析取、线性拟合与证伪流程。选择上限和启发式可能漏掉证明。所有安全结论仍须验证，错误路径须回放。新配置输出 `property_hit`、`initial_fixed`、`added_pairs`，分别记录直接命中的性质、初始固定池大小和按需加入的二元谓词个数。

### 开发集结果

| 版本 | 证明 | 新增 / 丢失证明 | 检出错误 | 判定率 | 全集平均秒 | PAR-2 秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 原始归档 | 106 | — | 263 | 45.84% | 6.343 | 11.773 |
| 原版复跑 | 106 | 2 / 2 | 263 | 45.84% | 6.319 | 11.756 |
| 独立 Q | 208 | 103 / 1 | 263 | 58.51% | 5.148 | 9.320 |
| 独立 Q + 分层 | 256 | 154 / 4 | 263 | 64.47% | 4.569 | 8.142 |

新增和丢失逐项对照原始归档，所有版本保留同一批 263 个错误检出。分层版比独立 Q 新增 52 个证明，丢失 4 个。其中 49 个新增证明在扩充二元边界前就已成功。另 3 个发生过扩充，例如 `0e086aa7` 使用两个相反方向的和约束得到 `x0 + x1 = 0`。独立 Q 和分层版分别解决前述 109 项中的 97 项和 104 项。

分层版相对原始归档的总进程时间下降 27.96%，主要来自减少超时。共同检错项的内部查询中位数从原版复跑的 8 次升至 87 次，ICE 轮数中位数从 1 轮升至 31 轮。四项证明回退在主表均为超时，单独串行复测恢复其中两项。分层版另有四项内存不足。154 个新增证明有 151 个来自 VMT-CHC，结论仅适用于本次开发集。

### 完整开发集复现

先按前文准备 Python 虚拟环境。离线审计只需要仓库内归档。重跑和证书复核需要本地 Git 历史含冻结版本，且开发集已用 `make chc26-fetch` 缓存。无需额外安装 Golem。

| 命令 | 用途 |
| --- | --- |
| `make chc26-layers-audit` | 核对开发集来源、3 × 805 条记录、逐例配对、串行复测与报告摘要 |
| `make chc26-layers-replay WORKERS=6` | 另用冻结版本重新导入并核验三次复测与串行复测的成功证书 |
| `make chc26-layers-dev CHC_LAYERS_OUT=build/chc26/new CHC_DEV_WORKERS=14` | 独立运行原版、独立 Q、分层版，串行复测回退项，生成 `report/RESULTS.md` |
| `make chc26-layers-resume CHC_LAYERS_OUT=build/chc26/new CHC_DEV_WORKERS=14` | 仅续跑未完成的计时任务，需保持相同配置和源码 |
| `build/venv/bin/python -m unittest discover -s tests -p 'test*layers.py' -v` | 算法、配对统计及归档测试 |

按 SHA-256 排序分批运行，每个进程接收匿名 SMT-LIB。外层时限 10 秒、地址空间上限 1 GiB，含启动、导入、求解和证书核验。串行复测沿用资源上限，主表保留第一次结果。两个新配置运行时分别复制当前求解器并记录源码指纹，归档要求两份指纹一致。只通过开发集接口读取程序。

## 按规模选择候选池与前置 BMC

[完整报告](../benchmarks/chc26/portfolio/RESULTS.md) · [逐项配对](../benchmarks/chc26/portfolio/comparison.csv) · [分层复跑](../benchmarks/chc26/portfolio/layered.csv) · [按规模选池](../benchmarks/chc26/portfolio/hybrid-pool.csv) · [前置 BMC](../benchmarks/chc26/portfolio/probe-first.csv) · [回退项串行复测](../benchmarks/chc26/portfolio/serial.csv)

| `loopinv.verify --method` | 控制流程 |
| --- | --- |
| `layered` | 上节的分层策略，完整对照从 `153fe57` 导出 |
| `hybrid-pool` | 保留独立 Q，按固定池大小决定是否立刻加入变量差值 |
| `probe-first` | 继承选池策略，直接性质验证未成功时先检查短错误路径，再进入 ICE |

```bash
build/venv/bin/python -m loopinv.verify examples/relational_safe.smt2 --method hybrid-pool --timeout-ms 10000
build/venv/bin/python -m loopinv.verify examples/relational_safe.smt2 --method probe-first --timeout-ms 10000
```

**候选选择。** [选池逻辑](../loopinv/verify.py) 根据状态宽度 d 与常数个数 k 估算完整固定池大小 `1 + k·d·(d+1)`。不超过 512 条时优先使用完整差值池，避免多次扩充和重放。若未定且仍有轮次与至少 100 毫秒的证明预算，再用分层方式从头搜索一次，允许生成和方向。重试跳过已试过的性质候选，两次合计最多 128 轮，历史合并后可供末尾证伪使用。大池直接采用原有分层策略。

**调度。** [前置检查](../loopinv/scheduling.py) 在独立 Z3 上下文中增量展开，逐层检查深度 0～16，遵守用户设置的更小深度上限。分配的时间为传入组合求解器的预算的 1/16，最多 500 毫秒，同时保留至少一半剩余墙钟时间。发现路径后须在真实程序上回放。未命中、超时或回放失败都不能推导安全。只有完整排除到 16 步时才允许给小池重试补充时间，该次重试最多可用一个初始证明时间片，额外借用时间受到剩余墙钟预算限制。两种策略都保留已有的 ICE 中途探测和末尾证伪。

检查单项输出中的 `phase` 可区分前置检错（`early-bmc`）、第一轮搜索（`ice`）、重试（`retry`）、中途探测（`probe`）与末尾证伪（`completion`）。`pool_policy` 表示预计采用的初始策略，`initial_fixed` 是实际初次生成的固定候选数，`layered_retry` 记录是否重试。前置检查计入总墙钟和查询次数，在 ICE 活跃耗时中扣除。

### 805 项开发集对照

| 策略 | 目标恢复 | 证明 | 检错 | 判定率 | 共同证明中位秒 | 共同检错中位秒 | 累计秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 分层归档 | 0/4 | 256 | 263 | 64.47% | 0.695 | 2.659 | 3,678.31 |
| 分层复跑 | 0/4 | 259 | 263 | 64.84% | 0.674 | 2.664 | 3,650.21 |
| 按规模选池 | 4/4 | 261 | 263 | 65.09% | 0.806 | 2.672 | 3,660.25 |
| 选池 + 前置 BMC | 4/4 | 260 | 263 | 64.97% | 0.756 | 0.664 | 3,263.11 |

两种新策略均恢复了 `s_multipl_08`、两个 `Addition03` 和 `016-horn` 的证明，完整固定池分别只有 101、271、271、127 项。相对分层归档，按规模选池新增 8 个证明、丢失 3 个，加入前置 BMC 后新增 6 个、丢失 2 个。分层复跑自身多出 3 个证明，说明单次结果会波动。各策略均保留同一批 263 个检错。

四列共同证明 252 项。相对分层复跑，最终策略累计进程时间减少 10.60%，共同检错的内部查询中位数从 89 降至 5，代价是共同证明查询中位数从 16 增至 32.5。这批已检出的错误均在前置检查的 16 步以内被发现，不能直接外推到深层错误。最终策略仍有 278 项超时、4 项内存不足。分组耗时、证书与回退项见完整报告。

### 选池与调度实验复现

| 命令 | 用途 |
| --- | --- |
| `make chc26-portfolio-audit` | 仅核对归档、逐项配对、回退清单与统计，不启动求解器 |
| `make chc26-portfolio-replay WORKERS=6` | 使用冻结分层版核验三轮实验与串行复测的成功证书 |
| `make chc26-portfolio-dev CHC_PORTFOLIO_OUT=build/chc26/portfolio-new CHC_DEV_WORKERS=14` | 运行三个配置各 805 项，串行复测回退项并写入 `report/RESULTS.md` |
| `make chc26-portfolio-resume CHC_PORTFOLIO_OUT=build/chc26/portfolio-new CHC_DEV_WORKERS=14` | 从相同源码与参数续跑未完成任务 |
| `build/venv/bin/python -m unittest discover -s tests -p 'test*portfolio.py' -v` | 运行算法和配对统计的专项测试 |

重跑和证书复核需要 Git 历史含上述冻结版本，且已按前文运行 `make chc26-fetch`。外部时限为每项 10 秒、地址空间上限 1 GiB，按程序摘要排序，三轮依次运行。输入仅来自 `chc26.load_dev()`。四个恢复目标由两份历史归档筛出，只用于评测统计。

## Spacer、Golem 与 LoopInv 的开发集证明差距

[分析报告](../benchmarks/chc26/native-gap/RESULTS.md) · [逐程序明细](../benchmarks/chc26/native-gap/comparison.csv) · [外部模型复核](../benchmarks/chc26/native-gap/checks.json)

主版本冻结为提交 `2aaa7e5` 的 `probe-first`。按输入摘要配对 805 项，取 Spacer 或 Golem 证明而主版本未证明的 190 项。两者共同证明 144 项，另有 32 项仅 Spacer 证明、14 项仅 Golem 证明。脚本仅通过 `chc26.load_dev()` 读取开发集程序。最终留出集不参与筛选或求解。

| 命令 | 用途 |
| --- | --- |
| `make chc26-native-gap-audit` | 离线核对来源、程序配对、摘要和表格，无需运行求解器 |
| `make chc26-native-gap-replay WORKERS=8` | 重放所有成功探针的证明、原生模型和删除合取项的实验 |
| `make chc26-native-gap-dev CHC_NATIVE_OUT=build/chc26/gap-new CHC_DEV_WORKERS=14` | 在新目录运行五组诊断，导出外部模型，核验并写入 `report/` |
| `build/venv/bin/python -m unittest discover -s tests -p test_chc_native_gap.py -v` | 检查差集、候选淘汰、短归纳和原生模型重放 |

重放需包含冻结提交的 Git 历史、已准备好的开发集缓存和项目虚拟环境。重新导出模型还需与基线归档摘要相同的 Z3、Golem。每个计时任务独立使用 10 秒和 1 GiB。五组诊断分别为主版本计时复跑、放宽证明阶段上限、一元候选淘汰、按结构扩展候选和最多 8 步的性质归纳。诊断输出与原始成绩分开保存。

本轮导出的 334 份模型中，331 份通过双重复核。3 份 Spacer 模型未通过，报告列出了原始断言编号。删除实验仅对通过复核的模型统计。模型失效只说明该证书依赖被删项。有限语言的 `NO` 只排除该集合内的归纳合取，遇到超时则保留未定。

## 部分谓词提取与守卫线性 ICE

[开发集结果](../benchmarks/chc26/guarded/RESULTS.md) · [逐程序对照](../benchmarks/chc26/guarded/comparison.csv) · [守卫删除实验](../benchmarks/chc26/guarded/guards.csv) · [回退项复测](../benchmarks/chc26/guarded/recheck.csv)

| 方法 | 候选和搜索策略 |
| --- | --- |
| `probe-first` | 冻结主对照 E。先尝试性质和短路径，按规模选择初始谓词池 |
| `partial-atoms` | B。在完整入口、出口或守卫转换失败时，分别最多拾取 128 个可解析的比较式，保留嵌套布尔结构中的比较和相反极性 |
| `guarded-linear` | B+C。在 B 的基础上对同时含布尔与整数参数的单关系 CHC 启用位集选择器 |

```bash
build/venv/bin/python -m loopinv.verify examples/guarded_switch.smt2 --method partial-atoms
build/venv/bin/python -m loopinv.verify examples/guarded_switch.smt2 --method guarded-linear
```

`atom_stats` 列出恢复的原子、位集搜索轮数和最终守卫数量等信息。示例中的布尔位和整数交替变化，必须排除布尔位与整数值不匹配的组合。部分提取只补充候选。验证始终使用原始公式，成功后还需重放各条 Horn 规则。

C 在有限模板内用 ICE 样本选择全局界和形如 `b = v ⇒ a·x ≤ c` 的子句。方向来自一元界、程序比较式和带小整数系数的二元线性组合。阈值取自程序常数及部分相邻整数。每个点记录其排斥的候选，正例删除冲突列，蕴含样本迭代传播，负例要求至少一个所选子句排斥它。搜索优先使用一元界，再尝试多变量界和守卫子句。它仅将选中的列转成 Z3 公式。有限模板找不到一致组合时，将样本重放到原有学习器。程序位置共用寄存器时，C 不假定寄存器在所有位置都是布尔位。

| 命令 | 用途 |
| --- | --- |
| `make chc26-guarded-audit` | 从已保存的逐项记录核对配置、配对、摘要和报告 |
| `make chc26-guarded-replay WORKERS=8` | 用冻结 E 的验证器重放成功证书、错误路径和删除守卫的实验 |
| `make chc26-guarded-dev CHC_GUARDED_OUT=build/chc26/new-guarded CHC_DEV_WORKERS=14` | 按 E、B、B+C 顺序各运行完整 805 项开发集，复测回退项并在 `report/` 生成报告 |
| `make chc26-guarded-resume CHC_GUARDED_OUT=build/chc26/new-guarded CHC_DEV_WORKERS=14` | 相同代码和设置下续跑中断的计时任务 |
| `build/venv/bin/python -m unittest discover -s tests -p 'test*guarded*.py' -v` | 运行算法、配对统计和归档测试 |

复跑与重放需要项目虚拟环境、开发集缓存和含提交 `2aaa7e5` 的 Git 历史。每项 10 秒、1 GiB，三轮共享外部计时器。历史差集仅用于事后分析。运行脚本没有切换至最终留出集的参数。

## 按关系位置归纳与 ICE 位集搜索

[805 项开发集结果](../benchmarks/chc26/locations/RESULTS.md) · [逐项配对与证书来源](../benchmarks/chc26/locations/comparison.csv) · [放宽时间的复测](../benchmarks/chc26/locations/checks.csv)

| 方法 | 在原有求解流程中增加的步骤 |
| --- | --- |
| `guarded-linear` | 主对照 C，冻结于 `1f4e7ba` |
| `location-ice` | D。在多关系图上合成路径，从错误条件反向传播各关系的安全要求 |
| `location-masks` | D+E。进一步为每个保留的关系分配独立的谓词位集，也支持单关系纯整数程序 |

```bash
build/venv/bin/python -m loopinv.verify examples/location_switch.smt2 --method location-masks
build/venv/bin/python -m unittest discover -s tests -p 'test*locations*.py' -v
```

样例先在 A 将整数减 5 传给 B，再在 B 加 6 返回 A。A 的值始终非负，B 的值最低为 −5。在两个位置分别维护下界就能证明 A 不可能取 −1。组合模式允许前面的阶段先结束，`phase` 和 `reason` 记录实际判定来源。专项测试也会单独调用位置搜索。

D 只消去没有自环且入度乘出度不超过 4 的位置，合成时存在量化中间状态。若归纳检查失败，就要求相应的前驱状态的所有后继都满足目标位置的条件。重建证书时按消去顺序的逆序还原各位置。E 的每个 ICE 样本携带关系编号，正例和负例只约束本位置的候选，蕴含反例把起点和终点的位集联系起来。仿射等式也只作为候选。求解器会重新解析完整的不变量，检查三个验证条件，再逐条核验原始 Horn 规则。

两个模式保留 C 的性质检查、前置 BMC 和普通 ICE。尚未判定时，位置搜索最多占剩余时间的三分之二且最多 4 秒，其中 D 最多 1.5 秒。无结论时继续搜索错误路径。单关系且含布尔参数的程序沿用 C。

| 命令 | 用途 |
| --- | --- |
| `make chc26-locations-audit` | 从原始记录核对配置、配对、补充复测、报告和摘要 |
| `make chc26-locations-replay WORKERS=8` | 另用冻结 C 的验证器重放三个配置的全部判定 |
| `make chc26-locations-dev CHC_LOCATIONS_OUT=build/chc26/new-locations CHC_DEV_WORKERS=14` | 依次跑 C、D、D+E 各 805 项，再复测、重放并生成 `report/` |
| `make chc26-locations-resume CHC_LOCATIONS_OUT=build/chc26/new-locations CHC_DEV_WORKERS=14` | 版本与参数保持不变时，继续中断的计时任务 |

复跑和重放需要项目虚拟环境、开发集缓存及含提交 `1f4e7ba` 的 Git 历史。每项独立限时 10 秒、内存 1 GiB。补充实验单独将冻结 C 的首轮 ICE 上限从 2 秒放宽至 6 秒，结果不并入主表。评测入口仅读取开发集。

## 分析位置搜索后的剩余安全证明

[141 项诊断报告](../benchmarks/chc26/residual/RESULTS.md) · [逐程序表](../benchmarks/chc26/residual/comparison.csv) · [证书子句删除实验](../benchmarks/chc26/residual/ablations.json)

主版本 `location-masks` 冻结于 `d7ec3c9`。从开发集的 805 项原始记录按输入摘要重新筛选 Spacer 或 Golem 已证明而主版本未证明的程序。仅读取开发集。分析脚本从 Git 提取求解器副本，实验参数只在独立子进程里生效。

| 命令 | 用途 |
| --- | --- |
| `make chc26-residual-audit` | 使用归档记录还原差集，复算样本可分性、配对表和报告 |
| `make chc26-residual-replay WORKERS=8` | 另用冻结 E 重放诊断证书、原生模型和按子句类别删除实验 |
| `make chc26-residual-dev CHC_RESIDUAL_OUT=build/chc26/new-residual CHC_DEV_WORKERS=14` | 在新目录依次复跑时间、轮数与双布尔守卫探针，在 `report/` 下生成报告 |
| `build/venv/bin/python -m unittest discover -s tests -p 'test_chc_residual.py' -v` | 检查位集、凸包、双守卫、证书分类与归档一致性 |

复跑与重放需要项目虚拟环境、开发集缓存及含上述提交的 Git 历史。每次运行独立限时 10 秒、1 GiB。默认与只增加证明时间的实验覆盖 141 项，放宽轮数的两组覆盖 97 项，双守卫实验仅覆盖本次默认复跑产生守卫库冲突的程序。时间和样本会随运行环境波动。各次诊断的证明数分别报告，主评测成绩沿用原归档。

## 按需生成布尔组合与算术析取

[开发集报告](../benchmarks/chc26/disjunctions/RESULTS.md) · [805 项逐程序对照](../benchmarks/chc26/disjunctions/comparison.csv) · [删除子句实验](../benchmarks/chc26/disjunctions/clauses.csv) · [复测与禁用扩展对照](../benchmarks/chc26/disjunctions/checks.csv)

| 方法 | 功能 |
| --- | --- |
| `location-masks` | 主对照 E，冻结于 `d7ec3c9` |
| `boolean-pairs` | A。允许两个布尔文字的析取，或两个布尔位共同守卫一个整数界 |
| `arithmetic-or` | A+B。还能选择两个整数线性界的析取，也用于纯整数单关系程序 |

```bash
build/venv/bin/python -m loopinv.verify examples/pair_flags.smt2 --method boolean-pairs
build/venv/bin/python -m loopinv.verify examples/pair_regions.smt2 --method arithmetic-or
build/venv/bin/python -m unittest discover -s tests -p 'test*disjunctions*.py' -v
```

第一个样例只有两个开关都打开时才要求计数器至少为 1。第二个样例从任一坐标轴出发，每步将两个坐标各减 1。`x0 <= 0 or x1 <= 0` 是归纳不变量，能排除错误状态 (1, 1)。

两个模式沿用 E 的原有搜索，未判定时复用原状态空间的 ICE 样本。含布尔的单关系程序优先继续原守卫搜索，需要时引入布尔组合。A+B 可进一步引入算术析取。多关系继续使用 E。额外阶段最多 384 轮，使用剩余时间的 70% 且最多 5.5 秒，最后仍可进入错误路径搜索。

析取在一个点上为假当且仅当两侧都为假。遇到尚未排除的负例或蕴含前件时，按需查询能排除该点的左侧原子及右侧候选。剔除会拒绝已知必收点的组合，再沿蕴含传播。选择器贪心取至多 24 个子句，Z3 核验全部验证条件和原始 Horn 规则。CLI 的 `phase`、`reason` 与 `pair_stats` 记录证明来源、搜索轮数和所选子句。原流程已判定时不启动追加阶段。位置搜索使用的压缩图样本单独计数。

| 命令 | 用途 |
| --- | --- |
| `make chc26-disjunctions-audit` | 从原始记录核对配对、证明来源、报告与摘要 |
| `make chc26-disjunctions-replay WORKERS=8` | 用冻结 E 的验证器重放判定和子句删除实验 |
| `make chc26-disjunctions-dev CHC_DISJUNCTIONS_OUT=build/chc26/new-disjunctions CHC_DEV_WORKERS=14` | 仅使用开发集，依次跑 E、A、A+B 各 805 项，复测回退，禁用新子句对照并生成 `report/` |
| `make chc26-disjunctions-resume CHC_DISJUNCTIONS_OUT=build/chc26/new-disjunctions CHC_DEV_WORKERS=14` | 在版本与参数相同时继续计时任务 |

复跑和重放需要项目虚拟环境、开发集缓存及含提交 `d7ec3c9` 的历史记录。每项 10 秒、1 GiB，补充复测不替换正式结果。

## 布尔守卫下的算术析取与反例排序

[开发集报告](../benchmarks/chc26/ranked/RESULTS.md) · [805 项逐程序对照](../benchmarks/chc26/ranked/comparison.csv) · [子句删除重放](../benchmarks/chc26/ranked/clauses.csv) · [结构排序对照与回退复测](../benchmarks/chc26/ranked/checks.csv)

| 方法 | 搜索策略 |
| --- | --- |
| `arithmetic-or` | 主对照 B，评测从提交 `de2ebdd` 提取冻结代码 |
| `guarded-or` | C。在同一转移合取项中寻找与后态共同出现的变量，按编号选一个布尔位和最多八个整数变量 |
| `ranked-or` | D。优先选跨步使用多次、反例中经常改变或能分开初始和出口样本的变量。为单次使用的变量另留最多八个位置，尝试两两相等 |

```bash
build/venv/bin/python -m loopinv.verify examples/guarded_regions.smt2 --method guarded-or
build/venv/bin/python -m loopinv.verify examples/guarded_regions.smt2 --method ranked-or
build/venv/bin/python -m unittest discover -s tests -p 'test*ranked*.py' -v
```

样例的开关为真时，两个整数至少有一个非正。开关为假时，两个整数可以同时为正。新阶段能学到 `x3 == 1 and (not x0 == 1 or x1 <= 0 or x2 <= 0)`。其中 `x3` 记录安全检查的结果，`x0` 是开关。

两个模式在单关系布尔混合输入上复用 B 的前置搜索。若仍未判定，尝试用 `x <= c` 和 `1 - x <= c` 构造单界或双界析取，`c` 取 −1、0、1。固定守卫后，从最强候选开始。初始反例和已接纳前件的后继都必须接纳。对每个左界，只在违反它的样本上计算满足所有这些点的最紧右界。随着新点加入，整组候选逐步放宽。若需去掉守卫，则清空这些点重新学习。历史反例只参与 D 的方向排序。

每次尝试最多 128 轮。新阶段共用 B 原有的追加预算，最多占其中 45%，且不超过 1.8 秒。若失败，剩余时间可供原析取搜索和错误检出使用。CLI 的 `pair_stats.focus` 记录所选变量、轮数、守卫和耗时。打印的候选重新解析后须通过初始化、归纳保持和安全检查，最终在输入的原始 Horn 规则上重放。

| 命令 | 用途 |
| --- | --- |
| `make chc26-ranked-audit` | 离线核对归档、逐项配对、归因与结果摘要 |
| `make chc26-ranked-replay WORKERS=8` | 用冻结 B 重放证明、错误路径与子句删除实验 |
| `make chc26-ranked-dev CHC_RANKED_OUT=build/chc26/new-ranked CHC_DEV_WORKERS=14` | 仅对开发集各跑 805 项，随后进行结构排序对照和配对复测，生成 `report/` |
| `make chc26-ranked-resume CHC_RANKED_OUT=build/chc26/new-ranked CHC_DEV_WORKERS=14` | 版本与参数一致时续跑 |

复跑及证书重放需要虚拟环境、开发集缓存和含 `de2ebdd` 的 Git 历史。主评测每个程序 10 秒、1 GiB。35 个重点程序按 B 归档和既有外部基线结果预先确定。复测与消融均单列，最终留出集保持封存。

## 证明稳定性与预算分配

[开发集报告](../benchmarks/chc26/stability/RESULTS.md) · [805 项逐程序对照](../benchmarks/chc26/stability/comparison.csv) · [五轮复测和阶段计时](../benchmarks/chc26/stability/checks.csv)

主对照 D 为冻结提交 `d69e05b` 中的 `ranked-or`。E 使用 `stable-or`，保留 D 的方向选择和判定流程，改动集中在以下三处。

- **位置证书导出**。量词消去可能生成 `0 == (1 + x) % 2`。导出时把模表达式置于等式左侧，仅允许固定正模数和合法余数。打印后的证书由已有解析器重新读取，并用原始 Horn 规则核验。
- **位置预算**。逆向搜索仍最多使用 1.5 秒。已有归纳候选时，位置恢复和验证可继续使用本阶段剩余时间。整个位置阶段最多用剩余时间的三分之二且不超过 4 秒。若候选失败，后续搜索只能使用剩下的时间。
- **增量守卫搜索**。单关系布尔混合程序在继续拟合既有守卫时，分层维护仍可使用的候选。剪掉候选后重新检查旧蕴含边，防止漏掉新激活的前件。初始化、归纳和安全检查分别复用独立的求解器，每个候选单独压栈和出栈。该阶段仍与末段错误检出共享原有墙钟上限。

```bash
build/venv/bin/python -m loopinv.verify examples/guarded_regions.smt2 --method stable-or
build/venv/bin/python -m unittest discover -s tests -p 'test*stability*.py' -v
make chc26-stability-audit
make chc26-stability-replay WORKERS=8
```

用 `make chc26-stability-dev CHC_STABILITY_OUT=build/chc26/new-stability CHC_DEV_WORKERS=14` 依次运行 D 和 E。中断后使用相同参数和目标 `chc26-stability-resume` 续跑。运行与重放需要项目虚拟环境、开发集缓存和含冻结提交的 Git 历史。

主测只使用 805 个开发集输入，每项 10 秒、1 GiB。固定上轮 B 获证而 D 超时的三个程序，再加同批判定发生变化的程序和相对 D 归档的回退，分别复测五轮。诊断数据在 `checks.csv`，包括证书剩余预算、实际用时与失败原因。补充结果不覆盖主测。最终留出集不参与本实验。

位置掩码搜索在 128 轮后会估算每轮平均耗时。如果仍有候选且本阶段剩余时间超过一次迭代的估算耗时加 100 毫秒，则最多再尝试 64 轮，总时限保持不变。[固定 128 轮的对照](../benchmarks/chc26/stability-128/RESULTS.md)保留了追加轮数优化前的全部记录。复现该版本时，可在本版本的独立副本中应用 [fixed-rounds.patch](../benchmarks/chc26/stability-128/fixed-rounds.patch)，再用不同的输出目录运行同一评测命令。

## 稳定调度版本与 Spacer、Golem 的证明差集

[诊断报告](../benchmarks/chc26/stable-gap/RESULTS.md) · [87 项逐程序证据](../benchmarks/chc26/stable-gap/comparison.csv) · [配对复测](../benchmarks/chc26/stable-gap/rechecks.jsonl) · [样本与证书检查](../benchmarks/chc26/stable-gap/evidence.json)

以提交 `b3b9d36` 的 `stable-or` 为主版本。按 SHA-256 配对既有 805 项开发集正式判定，取 Spacer 或 Golem 已证明且 E 未证明的输入。单独记录两者共同获证与独自获证的程序。部分输入属于同一划分组，报告也列出组数。

```bash
make chc26-stable-gap-audit
make chc26-stable-gap-replay WORKERS=8
make chc26-stable-gap-dev CHC_STABLE_GAP_OUT=build/chc26/new-stable-gap CHC_DEV_WORKERS=14 WORKERS=8
```

第一条命令从本地归档重新生成结果表并核对摘要。第二条命令还会重建有限 ICE 样本检验、复查原生模型和重放诊断证明。第三条命令需使用新的输出目录，依次执行时间与轮数对照、子句上限与冗余删除、位置内析取和提前切换选择器等专项试验，再配对复测首轮成功项。诊断使用独立进程和临时源码副本，单例仍限 10 秒及 1 GiB。请使用项目虚拟环境、含冻结提交的 Git 历史和开发集缓存。

这些试验针对开发集漏证。样本可分性、诊断获证、正式评测分别统计。正式求解器保持冻结，最终留出集未参与。

## CHC 开发集上的位置内析取与子句重选

[三种配置的结果](../benchmarks/chc26/separators/RESULTS.md) · [逐项对照](../benchmarks/chc26/separators/comparison.csv) · [变化项配对复测](../benchmarks/chc26/separators/checks.csv)

| 配置 | 行为 |
|---|---|
| `stable-or` | 以 `b3b9d36` 为冻结主对照，复跑 805 项。 |
| `local-or` | 多关系 ICE 无法选出位置合取时，按需尝试同一位置、不同线性方向的双界析取，保留已有样本、跨位置蕴含和剩余预算。 |
| `compact-or` | 在 `local-or` 基础上，当单关系最终析取层超过 24 条时允许暂选至多 96 条。反向删去冗余项，仍超出 24 条时从空集重选，保留较短的一组。 |

子句重选检查正例、负例与全部蕴含边。最终候选仍可超过 24 条。位置搜索还原压缩前的关系并验证原始程序。每个主测输入限 10 秒、1 GiB，包含证书或轨迹检查。三个模式只使用 CHC-COMP 2026 LIA-Lin 开发集，最终留出集不参与。报告单列 E 历史归档，按同批复跑计算增减，补充复测不替换主测。

```bash
build/venv/bin/python -m loopinv.verify examples/location_switch.smt2 --method compact-or
build/venv/bin/python -m unittest tests.test_separators tests.test_chc_separators
make chc26-separators-audit
make chc26-separators-replay WORKERS=8
make chc26-separators-dev CHC_DEV_WORKERS=14 WORKERS=8
```

审计使用已归档的 CSV 和摘要。重放还需本地开发集缓存及包含冻结提交的 Git 历史。全量复跑默认写入 `build/chc26/separators-rerun`，可用 `CHC_SEPARATORS_OUT` 指定新目录。主测中断后以相同参数执行 `make chc26-separators-resume`，它会检查配置与已完成的输入顺序。

## CHC 开发集上的多布尔位守卫与动态预算

[两轮实验结论与回退分析](../benchmarks/chc26/refinement/NOTES.md)

[评测报告](../benchmarks/chc26/refinement/RESULTS.md) · [逐程序对照表](../benchmarks/chc26/refinement/comparison.csv) · [稳定性复测与预算使用记录](../benchmarks/chc26/refinement/checks.csv)

以 `6a79772` 的 `compact-or` 为主对照。三个配置使用相同的 805 个 LIA-Lin 开发输入、10 秒与 1 GiB 的单项上限。历史归档单列。所有证明和错误轨迹都需在时限内核验，评测结束后再用冻结的对照独立重放。

- **多布尔位守卫** `multiguard-or` 在单关系的定向搜索未获证时尝试按布尔组合分组。选取至多 8 个布尔位，较宽输入优先考虑能分开正负样本、且在转移中变化的位。每组在至多 10 个整数维度上学习有限阈值的区间和差分界。缺失的组初始为空，按需激活，最多保留 48 组。
- 初始正例激活所在分组。蕴含样本仅在前件被接纳时传播后件。Z3 给出的初始化或保持性反例会加入相应分组，边界向外取整。无法继续时退回原有 ICE 搜索，分组内部的抽象后继不作为全局正例。最终打印的公式仍须通过三个验证条件和原始规则核验。
- **动态预算** `progress-or` 保留上述算法。最近 8 轮中至少 6 轮给出本阶段未见过的样本时，可按平均轮耗时增加局部时间，最多追加 1.8 秒。位置和单关系阶段的借用上限受全局剩余时间约束，给末段留出 1.25 秒。布尔分组的内部借用受单关系阶段的预算约束。达到原轮数限制后只在仍有进展和余量时延长，轮数最多翻倍。总时限不变。

```bash
build/venv/bin/python -m loopinv.verify examples/guarded_regions.smt2 --method progress-or
build/venv/bin/python -m unittest tests.test_refinement tests.test_chc_refinement
make chc26-refinement-audit
make chc26-refinement-replay WORKERS=8
make chc26-refinement-dev CHC_DEV_WORKERS=14 WORKERS=8
```

全量复跑需要本地开发集缓存和包含冻结提交的 Git 历史。新结果写入 `build/chc26/refinement-rerun`，可用 `CHC_REFINEMENT_OUT` 指定目录。主测被中断时可用相同设置执行 `make chc26-refinement-resume`。复测对象为上次六个观察项和本次判定变化项的并集，各跑三轮。阶段数据只在复测中额外采集，空值表示未进入相应阶段或未能返回数据。没有运行最终留出集。

### C+D 独立整轮复跑

[整轮复跑结果](../benchmarks/chc26/refinement/repeat/RESULTS.md) · [两轮原始判定的逐项对照](../benchmarks/chc26/refinement/repeat/comparison.csv) · [额外配对复测](../benchmarks/chc26/refinement/repeat/checks.csv)

C+D 首轮相对 A+B 的 35 项回退集中在最后 57 项，22 项没有返回导入时间。三轮较低并发的配对复测中这 35 项均全部恢复。为检查运行波动，另在相同源码、预算与并发数下复跑 C+D 的完整 805 项，另存全部结果。A+B、C 沿用同批测量，跨轮耗时也受机器负载影响。两轮不按输入择优合并。

```bash
make chc26-refinement-repeat-audit
make chc26-refinement-repeat-replay WORKERS=8
# 在上述 chc26-refinement-dev 完成后，从相同版本复现实验
make chc26-refinement-repeat CHC_DEV_WORKERS=14 WORKERS=8
```

默认使用主测生成的 `$(CHC_REFINEMENT_OUT)/report` 目录，原始复跑记录写入 `build/chc26/refinement-repeat`，可通过 `CHC_REPEAT_PARENT`、`CHC_REPEAT_OUT` 指定目录。复跑归档单独写入主测报告的 `repeat` 子目录，记录新出现的变化项及三轮复测。

## CHC 开发集 · 保留后续预算的动态调度

[目标证明、回退和时间开销分析](../benchmarks/chc26/reserve/NOTES.md)

[三版对照与稳定性](../benchmarks/chc26/reserve/RESULTS.md) · [805 项逐程序对照](../benchmarks/chc26/reserve/comparison.csv) · [五轮复测](../benchmarks/chc26/reserve/checks.csv) · [环境](../benchmarks/chc26/reserve/settings.json)

`reserved-or`（E）以 `multiguard-or`（C）为基础，保留 `progress-or`（D）作对照。三者使用相同的证明条件和具体路径核验。新模式通过 `--method` 显式选择。

- 布尔分组和位置掩码搜索记录最近 8 个反例。至少 6 个在当前搜索中首次出现时，用最近 8 轮耗时的中位数估计下一段搜索的成本。若剩余时间足够，原有 192 轮上限可逐轮放宽至 384 轮。轮数增加和时间延长分别判断。
- 单关系位置搜索只复用原有时限。多关系位置搜索最多延长 1.5 秒，申请延期时为后续阶段留出 1.5 秒。布尔分组最多延长 2.1 秒，在父阶段内给常规析取搜索留出 1 秒。分组失败时按实际超出原时限的用时补偿父阶段，并为尾部保留 1.5 秒。常规析取搜索不再自行申请延期。
- 候选已满足学习阶段的检查时，可在相应上限内为证书生成争取至多 500 毫秒的剩余时间。早期 BMC 找到具体路径后才可为重放争取至多 200 毫秒，并受阶段开始时剩余总时间一半的约束。搜索深度、全局时限和原始 CHC 核验均保持不变。

```bash
build/venv/bin/python -m loopinv.verify examples/guarded_regions.smt2 --method reserved-or
build/venv/bin/python -m unittest tests.test_reserve tests.test_chc_reserve
make chc26-reserve-audit
make chc26-reserve-replay WORKERS=8
make chc26-reserve-dev CHC_RESERVE_WORKERS=12 WORKERS=8
```

`audit` 检查归档、表格和数据一致性。重放及全量重跑需要开发集缓存与含 `5b0b4b6` 的 Git 历史。主测只读取开发集，按输入轮换 C、D、E 的提交顺序，每项独立进程、10 秒和 1 GiB，三版合用 12 个并发槽。上轮 C 与 D 完整复跑之间的新增证明和丢失结果，加上本轮有变化的输入，各版各复测 5 次，最多合用 8 个槽。证据在冻结版本上重放。复测仅供稳定性分析，主测保留原始结果。

默认将重跑写入 `build/chc26/reserve-rerun`，报告位于其 `report/` 子目录。可用 `CHC_RESERVE_OUT` 另选目录。主测中断时用原参数执行 `make chc26-reserve-resume`，脚本会检查配置、版本和已完成的记录顺序。

### E 的独立完整复跑

[两轮判定与耗时](../benchmarks/chc26/reserve/repeat/RESULTS.md) · [逐输入稳定性](../benchmarks/chc26/reserve/repeat/comparison.csv)

```bash
make chc26-reserve-repeat-audit
make chc26-reserve-repeat-replay WORKERS=8
# 先完成 chc26-reserve-dev，再用相同版本单独运行 E
make chc26-reserve-repeat WORKERS=8
```

复跑沿用主测 E 的源码、运行环境、并发数及单项限额，按输入摘要升序运行 805 个开发程序。报告位于主测报告的 `repeat/` 子目录。中断后可用 `make chc26-reserve-repeat-resume` 继续。两轮结果单独记录，不逐题取较好结果。

## CHC 开发集 · 动态预算调度后的 60 项证明差集

[瓶颈与改进建议](../benchmarks/chc26/reserve-gap/NOTES.md) · [实验表与统计口径](../benchmarks/chc26/reserve-gap/RESULTS.md) · [逐程序诊断](../benchmarks/chc26/reserve-gap/comparison.csv) · [证书异常与原始表达式](../benchmarks/chc26/reserve-gap/certificates.json)

固定 `reserved-or`（`c517570`）在 805 项开发集上的主测结果。逐项取 Spacer 或 Golem 获证而本工具未获证的输入，并按 SHA-256 去重。原始主测、独立整轮复跑和诊断各自统计。实验只读取开发集，诊断开关在临时进程内生效。独立验证候选公式时使用原始 Horn 规则，离线通过不计入限时求解成绩。

```bash
make chc26-reserve-gap-audit
make chc26-reserve-gap-replay WORKERS=8
build/venv/bin/python -m unittest tests.test_chc_reserve_gap
make chc26-reserve-gap-dev CHC_RESERVE_WORKERS=12 WORKERS=8
```

`audit` 检查归档、差集成员、实验配置、复测覆盖与表格。重放和重新诊断需要开发集缓存、项目中的外部导出模型及含冻结提交的 Git 历史。重放包括模型删除实验、反例闭包及未能序列化的候选原式。重新诊断默认在 `build/chc26/reserve-gap-rerun` 写入记录和 `report/` 报告，重复实验时用 `CHC_RESERVE_GAP_OUT` 指定空目录。

逐程序表里的 `cause` 是默认诊断最后一个证明阶段的停止类型。`ctx_*` 记录布尔分组，`loc_*` 记录位置搜索，`pair_*` 记录析取搜索。`fit_*` 是固定反例的离线拟合，`aux_*` 是独立多关系复测的记录，空白表示没有相应数据。

## CHC 开发集 · 错误检出对照

[检出率与计时](../benchmarks/chc26/violations/RESULTS.md) · [逐程序对照](../benchmarks/chc26/violations/comparison.csv) · [独立深度日志](../benchmarks/chc26/violations/depth.json)

按开发集原有参考标签选择 265 个 `unsat` 输入，对比提交 `c517570` 的 `reserved-or` 与 Spacer、Golem。主测与同批复测单独统计。复测按输入轮换提交顺序，共享 8 个并发槽，每项 10 秒和 1 GiB。标签只用于选样和汇总。新采集的深度日志与两轮判定分开保存。

```bash
make chc26-violations-audit
make chc26-violations-replay
make chc26-violations-dev
```

审计可离线核对 795 行配对记录和报告。重放 E 的路径需要开发集缓存和冻结版 Git 历史。完整重跑还需要基线版本的 Z3 与 Golem 二进制，默认写入 `build/chc26/violations-rerun`，可用 `CHC_VIOLATIONS_OUT` 指定空目录。

## CHC 开发集 · 逐关系 SMT 证书

[结果与回退分析](../benchmarks/chc26/relation-cert/NOTES.md) · [双版主测与稳定性](../benchmarks/chc26/relation-cert/RESULTS.md) · [逐程序对照](../benchmarks/chc26/relation-cert/comparison.csv) · [原始证明和路径](../benchmarks/chc26/relation-cert/runs.csv)

`relation-cert`（A）继承 `reserved-or`（E）的 ICE、早期 BMC 和时间调度。多关系位置搜索在还原被压缩的关系后，用 `loopinv-relations-v1:` 加 JSON 字符串数组保存每个位置的 SMT-LIB 布尔项。数组按 CHC 前端布局排列，整数寄存器使用 `x0`、`x1` 等，布尔参数用 0 和 1 编码，短参数列表在右侧补零。保留 `let` 共享、布尔等价式和使用正整数常量模数的余数比较。单关系求解和传统不变量仍使用原格式。

读取时检查项数、长度、符号和允许的运算，拒绝 SMT 命令。位置求解器读回模型后检查未压缩的边，命令行和评测入口再逐条检查原始 Horn 规则。使用 Python API 时可用 `program.check_invariant(answer["invariant"])` 核验两种格式。独立重放用冻结 E 的 CHC 前端和先前的关系公式检查器直接代入每条规则。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_flag.smt2 --method relation-cert
build/venv/bin/python -m unittest tests.test_relation_model tests.test_chc_relation_cert
make chc26-relation-cert-audit
make chc26-relation-cert-export
make chc26-relation-cert-replay WORKERS=8
make chc26-relation-cert-dev CHC_RESERVE_WORKERS=12 WORKERS=8
```

对照版本为 `c517570`。主测按程序摘要轮换两版的提交顺序，共享 12 个并发槽，每项 10 秒和 1 GiB。5 个目标在实验前由[已核验的历史候选](../benchmarks/chc26/reserve-gap/certificates.json)确定。评测只将开发集原程序交给求解器，目标与判定发生变化的输入额外各复测三次，合用至多 6 个并发槽。复测不覆盖主测。

A 在 5 个目标上主测全部获证，三轮复测共 15/15，同批 E 为 0/15。[固定模型的导出实验](../benchmarks/chc26/relation-cert/export.csv)将 A 的 51 份模型交给冻结 E 的旧导出器，恰好这 5 份无法转换。805 项主测中 A 相对同批 E 新增 7 个证明、丢失 9 个证明，保留全部 259 个检错并新增 1 个，累计耗时增加 0.36%。[回退分析](../benchmarks/chc26/relation-cert/NOTES.md)另列历史成绩及复测限制。

审计只读现有归档。`chc26-relation-cert-export` 对归档模型重新执行旧导出器并逐字节比对。导出实验、重放和重跑需要开发集缓存及包含冻结提交的 Git 历史。重新评测默认写入 `build/chc26/relation-cert-rerun`，报告在其 `report/` 下，可用 `CHC_RELATION_CERT_OUT` 指定空目录。中断后保持配置与代码不变，执行 `make chc26-relation-cert-resume` 可从完整记录处续跑。

## CHC 开发集 · 基于早期 BMC 进度的预算分配

[实验解读](../benchmarks/chc26/prefix-budget/NOTES.md) · [主测与复测](../benchmarks/chc26/prefix-budget/RESULTS.md) · [逐程序对照](../benchmarks/chc26/prefix-budget/comparison.csv) · [分阶段诊断](../benchmarks/chc26/prefix-budget/stages.csv)

`prefix-budget`（B）沿用 A 的逐关系证书。前端在一次遍历中完成转移子项的作用域检查、常数收集和守卫分类。子句的全部局部变量均已绑定时，跳过多余的自由变量扫描。仍然做 CHC 到状态转移的等价性检查，并在原规则上核验最终不变量或错误路径。

早期 BMC 从深度 0 开始，最多检查到 16。连续排除至少三个深度后，依据每层平均耗时估算剩余工作，在原有切片尚未过期时最多延长到 900 ms，续借上限也受开始时总剩余时间的八分之一约束。获得具体错误路径后最多争取 400 ms 完成重放。若已完整排除前 17 个深度，多关系位置搜索或单关系析取搜索可额外使用至多 1.5 秒。延长时给后续搜错与核验预留时间，不提高进程总时限。深度有界的无解结果不能推出安全。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_flag.smt2 --method prefix-budget
build/venv/bin/python -m unittest tests.test_prefix_budget tests.test_chc_prefix_budget
make chc26-prefix-budget-audit
make chc26-prefix-budget-replay WORKERS=8
make chc26-prefix-budget-dev CHC_PREFIX_WORKERS=8 WORKERS=8
```

三版分别为冻结 E（`c517570`）、冻结 A（`c9f41ef`）和当前 B。开发集 805 项按摘要排序，每项轮换三版提交顺序，共享 8 个并发槽，每进程限时 10 秒、地址空间 1 GiB。与历史成绩分开报告。上轮有波动的 39 项以及本轮判定变化项的并集各复测三轮，仍使用相同并发度。另在固定的 39 项上比较 A、只改前端和完整 B 的阶段耗时。复测和诊断均不回填主测。

本轮 A 和 B 在 805 项上逐项一致，均证明 411 项、检错 263 项。B 保留 5 个目标证明，相对同批 E 新增 8 个证明、丢失 1 个，未丢失检错。B 累计用时相对 E 减少 1.23%，相对 A 增加 0.38%。44 项复测中 A 成功 127/132，B 成功 124/132。详见[时间分解与稳定性分析](../benchmarks/chc26/prefix-budget/NOTES.md)。

离线审计仅使用已有归档。重跑和重放需要开发集缓存及包含两个冻结提交的 Git 历史。重跑默认输出到 `build/chc26/prefix-budget-rerun`，可通过 `CHC_PREFIX_OUT` 指定空目录。配置与代码不变时可用 `make chc26-prefix-budget-resume` 续跑已完整写出的主测记录。报告位于输出目录下的 `report/`。

## CHC 开发集 · 共享额外预算

[评测分析](../benchmarks/chc26/shared-budget/NOTES.md) · [汇总表](../benchmarks/chc26/shared-budget/RESULTS.md) · [逐项对照](../benchmarks/chc26/shared-budget/comparison.csv) · [复测](../benchmarks/chc26/shared-budget/checks.csv) · [阶段与预算记录](../benchmarks/chc26/shared-budget/stages.csv)

| 名称 | 求解模式 | 评测时使用的代码 |
| --- | --- | --- |
| A 主对照 | `relation-cert` | `c9f41ef` |
| F 仅前端优化 | `relation-cert` | `1e9e8fe` |
| B 前缀预算 | `prefix-budget` | `1e9e8fe` |
| C 共享预算 | `shared-budget` | 当前代码，指纹见 [settings.json](../benchmarks/chc26/shared-budget/settings.json) |

F 是评测脚本中的对照组名。A 和 F 用相同的调度策略，F 和 B 使用同一份冻结代码。复现实验时由脚本从 Git 读取两个冻结版本。无需切换当前分支。

C 沿用 A 的搜索顺序、证书和反例核验，并采用优化后的前端。进入求解器后，按剩余时限的四分之一、最多 2.5 秒设置额外预算。早期 BMC、ICE 重试、位置掩码和布尔上下文扩展共享这笔额度，只扣除超过原切片的实际使用量。各阶段结束后释放未用额度，外层时限不变。候选路径的重放也计入预算，子阶段用时补偿不重复扣款。

- 早期 BMC 仅在检查到深度 13～15、已用至少 350 ms 且原切片仍有效时考虑一次续跑。按最近三层中最慢的一层估计剩余耗时，留 15% 余量。预计只差最多 80 ms 就能完成深度 16 时才续跑。
- 只有不足 350 ms 就完整排除深度 0～16 的前缀，才可为 ICE 重试申请额外时间。仍预留后续证明和搜错时间。超过阈值时，重试仍可使用原切片余额。
- 位置掩码和布尔上下文按已有的反例进度与候选检查需要申请时间。早期有界搜索无解不能作为安全证明。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_flag.smt2 --method shared-budget
build/venv/bin/python -m unittest tests.test_shared_budget tests.test_chc_shared_budget
make chc26-shared-budget-audit
make chc26-shared-budget-replay WORKERS=8
make chc26-shared-budget-dev CHC_SHARED_WORKERS=8 WORKERS=8
```

四版只运行 805 个开发集程序，轮换提交顺序，共用 8 个并发槽，独立进程限时 10 秒、地址空间 1 GiB。将上轮的 44 项及本轮与历史 A 判定有差异的输入取并集，每项额外复测三次。另对复测程序运行一轮阶段诊断，汇总时只取固定的 44 项。复测和诊断均不回填主测。

本轮 C 证明 413 项，检错 263 项，保留全部 5 个目标证明。与同批 A 相比新增 3 个证明、丢失 1 个，未丢失检错，累计墙钟下降 1.72%。46 项三轮复测中 A 成功 131/138，C 成功 127/138，主测新增的三个证明中只有一个在复测中再次出现。详见[稳定性与额外预算分析](../benchmarks/chc26/shared-budget/NOTES.md)。

离线审计只读取已有归档。重跑与重放需要开发集缓存、Git 历史和项目依赖。重跑默认输出至 `build/chc26/shared-budget-rerun`，可通过 `CHC_SHARED_OUT` 指定空目录。代码与配置不变时使用 `make chc26-shared-budget-resume` 续跑主测。报告写入输出目录下的 `report/`。

## CHC 开发集 · 搜索轨迹与稳定性

[三个案例与扩展方向](../benchmarks/chc26/search-traces/NOTES.md) · [实验表](../benchmarks/chc26/search-traces/RESULTS.md) · [逐次轨迹摘要](../benchmarks/chc26/search-traces/trials.csv) · [首处分歧](../benchmarks/chc26/search-traces/divergence.csv) · [131 个未决项](../benchmarks/chc26/search-traces/unresolved.csv)

主版本使用冻结 A（`c9f41ef`，`relation-cert`）。在上轮出现判定差异或复测波动的 7 个开发程序上对照无探针运行、逐轮记录和定向干预。另按 A 主测结果选择全部 131 个超时输入，单次记录阶段退出原因。每次独立进程，墙钟 10 秒，地址空间 1 GiB。仅使用开发集，不合并不同轮次的最好结果。干预不会修改日常求解器。

```bash
make chc26-search-traces-audit
make chc26-search-traces-replay
make chc26-search-traces-dev
```

审计从压缩日志重建表格。独立核验和复跑需要 Git 历史、开发集缓存与项目虚拟环境。复跑默认写入新的 `build/chc26/search-traces-rerun`，也可用 `CHC_TRACE_OUT` 指定空目录。CPU 对照需要 Linux 的进程亲和性接口和至少 6 个可用逻辑 CPU。手写案例分析针对本次归档，复跑时的路径与计时可能变化。

## CHC 开发集 · 弹性精化

[实验分析](../benchmarks/chc26/elastic/NOTES.md) · [完整结果表](../benchmarks/chc26/elastic/RESULTS.md) · [805 项逐程序对照](../benchmarks/chc26/elastic/comparison.csv) · [稳定性统计](../benchmarks/chc26/elastic/stability.csv)

新策略 `elastic-refinement` 继承 `relation-cert` 的证明与证伪顺序，使用现有快速前端。它按候选变化、新反例和剩余时间分批开放更多精化轮次，为复杂的关系证书动态预留时间，并利用排好序的阈值加速局部析取。所有证明仍检查原始规则，检错仍须重放轨迹。旧策略继续可用。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_flag.smt2 --method elastic-refinement --timeout-ms 10000

make chc26-elastic-audit
make chc26-elastic-replay WORKERS=8
make chc26-elastic-dev CHC_ELASTIC_WORKERS=8 WORKERS=8
```

首条命令验证单个示例。三个 Make 目标依次用于从本地归档重建统计、使用冻结 A 独立检查确定结论、从开发集缓存重跑主测及复测并生成报告和重放证据。重跑与重放依赖 Git 历史和项目虚拟环境。评测需要 Linux CPU 亲和性接口，默认 8 个槽，按可用逻辑 CPU 数调整 `CHC_ELASTIC_WORKERS`。每对在同一槽上轮换版本顺序，进程限时 10 秒、地址空间 1 GiB，记录端到端墙钟和 CPU 时间。每个波动程序另跑 10 对，其他主测变化项另跑 3 对，分别统计。

默认写入 `build/chc26/elastic-rerun`，也可用 `CHC_ELASTIC_OUT` 指定空目录。代码、环境和资源配置不变且保存了完整的成对记录时可用 `make chc26-elastic-resume` 续跑。脚本只通过开发集接口加载输入。

### NetBSD 上下文搜索的耗时与稳定性

[诊断报告](../benchmarks/chc26/netbsd/NOTES.md) · [8 槽逐阶段统计](../benchmarks/chc26/netbsd/standard/RESULTS.md) · [16 槽逐阶段统计](../benchmarks/chc26/netbsd/loaded/RESULTS.md)

从 Git 提取冻结的弹性精化 D（`9cba718`），只在开发集的 `NetBSD_loop_int.c_000.smt2` 上比较原版、分段计时、单独提高证书预留和单独缓存语法树。每次限 10 秒、1 GiB。两种干预仅在诊断进程生效。8 槽计时组的 13 次超时都发生在候选闭合之后。16 槽下另有 30 次在精化期间因时间不足停止。173 份成功证书通过了冻结 D 对原始规则的再次核验。

```bash
make chc26-netbsd-audit
make chc26-netbsd-replay
make chc26-netbsd-dev CHC_NETBSD_SLOTS=8 CHC_NETBSD_LOAD=16
```

第一条从日志校验哈希、运行顺序及统计表。第二条额外重放所有获证样本。第三条从开发集缓存重跑并重放，需要 Linux CPU 亲和性接口和冻结提交的 Git 历史。两组槽数均须为正的 4 的倍数，且不能超过可用逻辑 CPU 数。重跑默认写入 `build/chc26/netbsd-rerun`，另一次测量可用 `CHC_NETBSD_OUT` 指定新的空目录。

## CHC 开发集 · 上下文证书缓存

[实验分析](../benchmarks/chc26/cached/NOTES.md) · [主测与复测结果](../benchmarks/chc26/cached/RESULTS.md) · [805 项逐程序对照](../benchmarks/chc26/cached/comparison.csv) · [NetBSD 配对统计](../benchmarks/chc26/cached/netbsd.csv)

`cached-certificate` 在 `elastic-refinement` 的布尔上下文候选通过归纳检查后，按 Z3 子表达式 ID 和同余开关缓存一次转换的结果。命中时复制 Python 子树，使同一子式在不同运算位置能独立决定括号。缓存随本次转换结束释放。初始、归纳、退出三项检查和原始 Horn 规则核验全部保留，调度和时间预算不变。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_flag.smt2 --method cached-certificate --timeout-ms 10000
make chc26-cached-audit
make chc26-cached-replay WORKERS=8
make chc26-cached-dev CHC_CACHED_WORKERS=8 CHC_CACHED_PRESSURE=16 WORKERS=8
```

第一条验证单个输入。三个 Make 目标分别从归档重算表格、额外使用冻结 D（`9cba718`）重放确定结论、从开发集缓存重跑对照并重放。重放需要 Git 历史，重跑还依赖 Linux CPU 亲和性接口。主测和两档 NetBSD 专项均使用 10 秒墙钟、1 GiB 地址空间。两档槽数分别由 `CHC_CACHED_WORKERS` 和 `CHC_CACHED_PRESSURE` 指定，不能超过可用逻辑 CPU 数。混合复测、变化项和专项结果均与主测分开统计。

默认重跑写入 `build/chc26/cached-rerun`。可用 `CHC_CACHED_OUT` 指定空目录。保留完整配对及完整专项批次、代码和资源配置相同时，可用相同参数运行 `make chc26-cached-resume` 续跑。

## CHC 开发集 · 区域原子缓存

[实验分析](../benchmarks/chc26/regions/NOTES.md) · [完整结果](../benchmarks/chc26/regions/RESULTS.md) · [805 个输入的对照](../benchmarks/chc26/regions/comparison.csv) · [NetBSD 配对结果](../benchmarks/chc26/regions/netbsd.csv) · [HOLA/31 逐次诊断](../benchmarks/chc26/regions/hola.csv)

`cached-regions` 保留 `cached-certificate` 的证书缓存。区域更新时，按布尔位与取值复用等式，按带方向的数值轴与截点复用差分约束。每次搜索独立建表，当前态和后继态分开存放，放宽后的区域重新组合有效约束。原始规则核验和调度策略不变。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_flag.smt2 --method cached-regions --timeout-ms 10000
make chc26-regions-audit
make chc26-regions-replay WORKERS=8
make chc26-regions-dev CHC_REGIONS_WORKERS=8 CHC_REGIONS_PRESSURE=16 WORKERS=8
```

第一条命令验证单个输入。三个 Make 目标依次用于从归档重建统计、额外用冻结 E1（`dcef9ff`）独立重放确定结论、从开发集缓存重跑并生成归档。主测每版每项限 10 秒、1 GiB。混合复测、两档 NetBSD 专项、相同输入序列的公式构造重放和 HOLA/31 诊断单独报告。HOLA/31 的续时实验仅影响诊断子进程。

重放依赖冻结提交的 Git 历史，重跑还需要 Linux CPU 亲和性接口，两个并发槽数均不能超过可用逻辑 CPU 数。默认写入 `build/chc26/regions-rerun`，可用 `CHC_REGIONS_OUT` 指定空目录。代码、运行环境和配置不变且已写入完整配对及完整诊断批次时，可使用相同参数运行 `make chc26-regions-resume`。

### 位置掩码的增量候选选择

[实验分析](../benchmarks/chc26/incremental/NOTES.md) · [完整结果](../benchmarks/chc26/incremental/RESULTS.md) · [805 个输入逐项对照](../benchmarks/chc26/incremental/comparison.csv) · [HOLA/31 配对统计](../benchmarks/chc26/incremental/hola.csv) · [固定反例历史逐轮核对](../benchmarks/chc26/incremental/prefixes.csv)

`incremental-masks` 在 `cached-regions` 的基础上为每次位置学习维护一个选择器。新增正例会删除不兼容的候选列。每条蕴含边记录一个仍能排除源状态的列，只有新边和记录列失效的旧边需要重新传播。选择合取子句时，按已选位集缓存负例、蕴含和冲突过滤的中间结果。可行集合变化会清除选择缓存，各层输入变化也会触发重新扫描。局部析取回退、调度预算和对原始规则的核验均沿用 E2。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_flag.smt2 --method incremental-masks --timeout-ms 10000
make chc26-incremental-audit
make chc26-incremental-replay WORKERS=8
make chc26-incremental-dev CHC_INCREMENTAL_WORKERS=8 CHC_INCREMENTAL_PRESSURE=16 WORKERS=8
```

第一条命令验证单个输入。三个 Make 目标依次用于离线重建表格并逐轮核对选择、再用冻结的 E2（`5c21733`）重放所有确定判定、从开发集缓存重跑评测并生成报告。主测每个程序每版限 10 秒墙钟、1 GiB 地址空间。七个预选程序的混合复测、其他变动项复测、HOLA/31 的两档并发专项、补充的低负载专项和带探针的分段计时均单列。另用一条相同的反例历史比较全量与增量算法的候选位集及耗时。

重放需要冻结提交的 Git 历史和开发集缓存。重跑还需要 Linux CPU 亲和性接口，两档槽数均须在可用逻辑 CPU 数内。默认写入 `build/chc26/incremental-rerun`，可用 `CHC_INCREMENTAL_OUT` 指定空目录。代码、环境和配置不变且已写入完整配对及完整批次时，可用相同参数运行 `make chc26-incremental-resume`。

### 增量局部析取选择

[实验分析](../benchmarks/chc26/local/NOTES.md) · [完整对照表](../benchmarks/chc26/local/RESULTS.md) · [805 项逐程序判定](../benchmarks/chc26/local/comparison.csv) · [配对稳定性](../benchmarks/chc26/local/targeted.csv) · [HOLA/31 分段计时](../benchmarks/chc26/local/hola.csv) · [NetBSD 上下文计时](../benchmarks/chc26/local/netbsd.csv)

`incremental-local` 继承 `incremental-masks` 的位置掩码与预算设置。当单谓词合取无法选出候选时，局部析取允许同一位置内的两个数值谓词组成子句。新模式复用已确定的正例闭包和可行的右操作数。新正例或强制后继会收缩可行表并触发旧边复查。子句对负例、蕴含源和后继的排除结果按位存储，新样本只计算追加部分。保留原有选择顺序、子句精简和最终的原始规则核验。

```bash
build/venv/bin/python -m loopinv.verify examples/relation_flag.smt2 --method incremental-local --timeout-ms 10000
make chc26-local-audit
make chc26-local-replay WORKERS=8
make chc26-local-dev CHC_LOCAL_WORKERS=8 CHC_LOCAL_PRESSURE=16 WORKERS=8
```

第一条命令验证单个输入。三个 Make 目标依次用于离线复核归档和固定历史上的候选选择、额外用冻结 E3（`dbe938f`）独立重放所有证明与错误轨迹、从开发集缓存重跑实验。每个程序每版限时 10 秒、地址空间 1 GiB。主测与重点复测单列。HOLA/31 和 NetBSD 各自做普通负载、高负载、低负载专项与独立分段计时。NetBSD 另外以高负载配置做两批计时诊断，以及两次同一批 CPU 上轮换 E3、E4 和探针开关的[交叉实验](../benchmarks/chc26/local/cross/summary.csv)。候选重放另取两条开发集样本历史，标明实际切换或离线切换，不计入求解成绩。

重放需要冻结提交的 Git 历史和开发集缓存。重跑还需要 Linux CPU 亲和性接口，两个并发配置均须在可用逻辑 CPU 数内，低负载组隔一个主测槽位取一个。默认写入 `build/chc26/local-rerun`，可用 `CHC_LOCAL_OUT` 指定空目录。代码、环境和配置不变且已写入完整配对与完整批次时，可用相同参数执行 `make chc26-local-resume`。

### 增量反例查询

[实验分析](../benchmarks/chc26/queries/NOTES.md) · [完整结果](../benchmarks/chc26/queries/RESULTS.md) · [805 项逐程序对照](../benchmarks/chc26/queries/comparison.csv) · [HOLA/31 配对复测](../benchmarks/chc26/queries/targeted.csv) · [固定候选逐轮对照](../benchmarks/chc26/queries/obligations.csv)

`incremental-queries` 在 `incremental-local` 的位置掩码和局部析取学习阶段，为同一压缩图中的边保留最多 16 个 Z3 `QF_LIA` 求解器。每次检查临时加入源不变量与目标不变量的否定，再弹出该轮约束。边关系和两个端点的条件都与已证无解的查询结构相同时，可以跳过该次检查。超出缓存上限的边仍然检查。反向推理、仿射候选生成、证书还原及原始规则核验均沿用 E4。

```bash
build/venv/bin/python -m loopinv.verify examples/location_switch.smt2 --method incremental-queries --timeout-ms 10000
make chc26-queries-audit
make chc26-queries-replay WORKERS=8
make chc26-queries-dev CHC_QUERIES_WORKERS=8 CHC_QUERIES_PRESSURE=16 WORKERS=8
```

单程序命令执行完整求解流程，可能在前序阶段获证。三个 Make 目标依次用于从归档重建表格并核对反例查询、再用冻结的 E4（`b574796`）独立重放全部证明和错误轨迹、从开发集缓存重新运行实验。主测每个输入每版限时 10 秒、地址空间 1 GiB。HOLA/31 的混合复测、三档负载专项和分段计时独立统计。另从两版各采集一条未计分的候选历史，按相同顺序比较逐次新建求解器、复用求解器及完整增量查询的开销。

重放需要冻结提交的 Git 历史和开发集缓存。重测需要 Linux CPU 亲和性接口，普通和高负载并发数均不能超过可用逻辑 CPU 数。低负载组选取普通组中每隔一个槽位的 CPU。默认写入 `build/chc26/queries-rerun`，可用 `CHC_QUERIES_OUT` 指定空目录。代码、环境和配置不变，且已写入完整配对和计时批次时，可用相同参数执行 `make chc26-queries-resume`。

### 强基线与固定失败集诊断

[研究动机](../docs/chc26-review/README.md) · [实验分析](../benchmarks/chc26/strong/NOTES.md) · [主表与分项](../benchmarks/chc26/strong/RESULTS.md) · [805 项逐题对照](../benchmarks/chc26/strong/comparison.csv) · [105 项未证](../benchmarks/chc26/strong/failures.csv) · [两例漏检](../benchmarks/chc26/strong/errors.csv)

单核对照包括冻结 E4（`b574796`）、E5（`e6b5e89`）、ICE-DT、Z3 Spacer、[Eldarica 2.3](https://github.com/uuverifiers/eldarica/releases/tag/v2.3) 及 Golem 0.10 的 Spacer、IMC、PD-Kind、split-TPA。另按[竞赛模板](https://github.com/chc-comp/chc-comp-2026/blob/main/benchmark-defs/golem.xml.template)在四个逻辑 CPU 上同时启动四个 Golem 引擎，单列结果。该配置使用本地版本、10 秒墙钟和每个进程 1 GiB 地址空间。组合的内存上限按进程生效，CPU 秒包含子进程，RSS 是单进程最大峰值。

在配置好项目环境的 Linux x86-64 主机运行。离线审计只读取归档，重放和完整实验需要相应 Git 历史与开发集缓存。若缓存缺失，先执行 `make chc26-fetch WORKERS=4`。运行器使用 Linux CPU 亲和性、进程组、子进程回收和 pidfd，需支持这些接口的内核与 glibc。

```bash
make chc26-strong-audit
make chc26-strong-replay WORKERS=8
make chc26-strong-smoke
make chc26-strong-dev CHC_STRONG_WORKERS=16 WORKERS=8
```

- `smoke` 和 `dev` 自动准备带 SHA-256 校验的 Golem 和 Eldarica。若 WSL 无法直连，可把官方的 `eldarica-x86-linux-static.gz` 放到 `build/chc26/strong-tools/`，再执行 `make chc26-strong-setup`。Eldarica 指定 800 MiB 预留、704 MiB 堆上限，并开启 `-verifySolutions`。Golem 启用 `--validate`。Z3 Spacer 记录原生判定。
- `CHC_STRONG_WORKERS` 在 4 和本机可用逻辑 CPU 数之间选择，建议为 4 的倍数。`WORKERS` 仅控制独立证书重放。输出默认放在 `build/chc26/strong-rerun`。可用 `CHC_STRONG_OUT` 指定空目录，环境、代码、配置和完整配对不变时用相同参数执行 `make chc26-strong-resume` 续跑。
- 固定诊断对象来自上轮 E5 归档。105 个安全参考各做两次默认跟踪和一次同总预算的阶段扩时。两例错误各做 10 秒跟踪和 120 秒专项。各时点的无解前缀从同一条长运行轨迹读取。全部诊断独立于 805 项主测。所有输入来自 `chc26.load_dev()`。
- `audit` 按清单验证配对、时间、资源、参考方向、诊断覆盖及表格。`replay` 额外用冻结 E4 检查本项目保存的证明和错误轨迹。外部工具的原生结论不在该独立重放范围内。

单核原生工具发生异常时，脚本还会对同一输入做 1 GiB 和 2 GiB 地址空间复测。Eldarica 的预留空间、堆大小同步调整，复测继续启用验证。两种结果只记录到 [异常明细](../benchmarks/chc26/strong/exceptions.csv)，不替换主测。

### 抽象反例来源和路径可行性

[算法与四个具体案例](../benchmarks/chc26/paths/NOTES.md) · [43 项程序表](../benchmarks/chc26/paths/RESULTS.md) · [两组逐项记录](../benchmarks/chc26/paths/paths.csv)

固定上轮 43 个抽象覆盖坏点的开发输入，分别自然采样和按归档 ICE 轮数受控采样。两组共 86 条路径均不可行。自然组 24 个支持点重合案例中，14 个最早冲突的前驱可从另一条执行到达。在继续回溯并做有界可达性检查后，22 个有多点合并导致的精度损失，2 个单点舍入已经过宽。诊断不改变默认判定，也不增加证明计数。

```bash
make chc26-paths-audit
make chc26-paths-replay CHC_PATH_WORKERS=6
make chc26-paths-dev CHC_PATH_WORKERS=6
build/venv/bin/python -m unittest tests.test_chc_paths
```

- `audit` 离线核对固定集合、事件依赖、表格和摘要。后两条 Make 命令需要开发输入缓存，可先用 `make chc26-fetch WORKERS=4` 准备。
- `replay` 按归档加入顺序重建区域，在原开发 CHC 上重做局部见证、路径、可达性和候选检查，比较除用时外的记录。它不启动新的 ICE 搜索。
- `dev` 在新进程重新采两组轨迹，默认写到 `build/chc26/paths-rerun`，可通过 `CHC_PATH_OUT` 改目录。采样受初始 ICE 超时与 Z3 模型影响，具体路径可能不同。两组只对固定 43 项调用求解器。

也可以在自己的 CHC 上启用追踪。以下代码在项目虚拟环境中执行，将输入路径换成本地 SMT-LIB 文件。搜索结束后才独立核验路径，结果不会自动改变主求解器的返回值。

```python
from loopinv import chc, verify
from loopinv.context_path import check_path
from loopinv.provenance import History, Recorder

program = chc.load_chc("input.smt2")
recorder = Recorder()
answer, _ = verify.run_guided(program.loop, verify.INCREMENTAL_QUERIES, provenance=recorder)
if recorder.log and recorder.log["collision"]:
    path = History(program.loop, recorder.log).path()
    result = check_path(program, recorder.log)
    print(len(path) - 1, result)
```

`feasible` 附带经原始规则重放的错误轨迹，`spurious` 仅排除本次路径，`unknown` 保留未决。若搜索未进入布尔上下文或没有覆盖坏点，则没有待核验路径。


### 冲突引导的局部区域细化

[分离实验与重学消融](../benchmarks/chc26/fit/README.md) · [805 项主表](../benchmarks/chc26/zone/RESULTS.md) · [配对复测](../benchmarks/chc26/zone/retest.csv)

`--method zone-deep` 继承 E5，在布尔区域覆盖坏点且来源路径不可行时尝试细化。从靠近出口的需求点开始搜索局部条件，优先用短界，最多 24 次重学，合计最多占用原析取阶段的 2 秒。每次用真实前缀筛选，再按条件的真假划分区域。旧后继仅按蕴含传播。两侧都可以继续扩张。最终仍须完成归纳检查和原始 CHC 核验。原 `incremental-queries` 保留。另有 `zone-pairs`、`zone-raw`、`zone-refine` 消融配置。

Linux 项目环境中执行。完整主测使用 16 个逻辑 CPU 并行，每个进程独占一个槽。需要开发输入缓存和 Git 中的 E5 提交。可通过 `CHC_STAGE_WORKERS` 减少并发，计时结果会变化。

```bash
make chc26-zone-audit
make chc26-zone-dev
make chc26-zone-replay
```

审计只读归档。主测默认输出到 `build/chc26/zone-rerun`。重放由冻结 E5 核对所有归档判定，关系模型走独立的逐规则检查。新一轮实验在当前代码上运行，原始求解器摘要见每组 config.json。


### 多关系分量摘要

[201 项对照](../benchmarks/chc26/component/RESULTS.md) · [分析](../benchmarks/chc26/component/NOTES.md)

`component-summary` 在 E5 多关系反向推理和掩码搜索之间，对压缩后至多 12 个节点且每个至多 8 个参数的图，沿强连通分量拓扑序计算归纳摘要。按上游已经稳定的关系约束后继。域包含仿射等式、八边形方向的有限上界和一元同余。每个分量内持续加入未覆盖的初始化或一步后继，直到入边、内边都稳定。重建被压缩的关系并核验原规则。摘要最多使用原位置阶段中的 850 ms，失败时继续原搜索。该模式保留 E5 的单关系路径。

```bash
build/venv/bin/python -m evaluation.chc_subset build/chc26/components-rerun multi incremental-queries component-summary
build/venv/bin/python -m evaluation.chc_stage_report build/chc26/components-rerun --write --workers 8
build/venv/bin/python -m evaluation.chc_stage_report benchmarks/chc26/component
```



### 按关系结构分配搜索时间（balanced-chc）

沿用 `incremental-queries` 的查询方式。多关系程序先给普通 ICE 至多 1450 ms，重试最多再增加 400 ms，把剩余时间的 79%（上限 6 秒）留给位置搜索，包含分量摘要。单关系程序保留普通局部析取的优先级。仅当上下文出现冲突、普通搜索未解且还剩 950 ms 以上时才试局部划分，划分至多 1350 ms，并为证伪留出 650 ms。所有阶段受同一总时限约束。

[完整开发集和重复实验](../benchmarks/chc26/balanced/NOTES.md) · [按程序结构分解成本](../benchmarks/chc26/balanced/cost.csv)

```bash
python -m unittest tests.test_balanced_chc
python -m evaluation.chc_stage build/chc26/balanced incremental-queries balanced-chc --workers 16
python -m evaluation.chc_stage_report build/chc26/balanced --write --workers 12
python -m evaluation.chc_phase_cost build/chc26/balanced --write
python -m evaluation.chc_stage_repeat build/chc26/balanced incremental-queries balanced-chc --run --workers 12
```

只复算已归档结果时将目录换成 `benchmarks/chc26/balanced`，省略首条生成原始记录的 `evaluation.chc_stage` 命令，去掉 `--write` 和 `--run`。


### 深层反例搜索与前缀复用（deep-chc）

在 `balanced-chc` 上沿用分量摘要。单关系的常规上下文搜索不再要求记录每个前驱模型。只有发生抽象冲突、旧搜索失败且剩余超过 1.2 秒时，才用入口样本重建来源（最多 450 ms），再尝试局部划分。

早期 BMC 未检错时保存无约束展开。多关系程序可尝试在既有初始规则又有错误出口的同一关系上重复递归，单关系程序可尝试周期性布尔输入。深度由公式中的常量推测。每次受限查询至多 2 秒，合计至多 3 秒且不超过剩余时间的 36%。只有完整路径经核验才报错。受限查询的 UNSAT 不会推进普通 BMC 的深度。恢复普通搜索时从最后一个无约束 UNSAT 的下一层开始，取消的查询会在原层重试。保留默认方法及旧版本入口，显式选择新方法。

```bash
python -m loopinv.verify examples/multi_phase_unsafe.smt2 --method deep-chc --timeout-ms 10000
python -m unittest tests.test_deep_probe
python -m evaluation.chc_stage build/chc26/deep incremental-queries deep-chc --workers 16
python -m evaluation.chc_stage_report build/chc26/deep --write --workers 12
python -m evaluation.chc_phase_cost build/chc26/deep --write
python -m evaluation.chc_deep_repeat build/chc26/deep --run --workers 12
python -m evaluation.chc_deep_audit build/chc26/deep --write
python -m evaluation.chc_deep_curve build/chc26/deep --run --workers 4
python -m evaluation.chc_deep_controls build/chc26/deep --run --workers 8
python -m evaluation.chc_deep_examples build/chc26/deep --write
```

[开发集结果与适用范围](../benchmarks/chc26/deep/NOTES.md) · [配对主表](../benchmarks/chc26/deep/RESULTS.md) · [独立预算曲线](../benchmarks/chc26/deep/curve.csv) · [合成回归](../benchmarks/chc26/deep/controls.csv)

复核时跳过生成原始记录的 `evaluation.chc_stage` 命令，将其余评测路径改为 `benchmarks/chc26/deep`，删除 `--write` 和 `--run`。独立预算曲线重新运行时需要 8 个可用逻辑核。所有 CHC 命令仅使用开发集。


### 冻结版 deep-chc 的证明差集

[逐例与消融分析](../benchmarks/chc26/deep-gap/NOTES.md) · [101 个未证程序](../benchmarks/chc26/deep-gap/misses.csv) · [外部求解器覆盖](../benchmarks/chc26/deep-gap/baselines.csv)

复算使用冻结的 805 项主表、外部方法归档和单独采集的证明阶段事件。带 `--workers` 时独立重放诊断证明，并用原始规则检查手写的 break 不变量。需要 Git 中的冻结提交。

```bash
python -m unittest tests.test_deep_gap
python -m evaluation.chc_deep_gap_report benchmarks/chc26/deep-gap --workers 6
```

重新采样使用下面三条命令。采样仅运行开发集的证明阶段，达到证伪回退时结束。延时组只用于分析。

```bash
python -m evaluation.chc_deep_gap build/chc26/deep-gap/all --workers 10
python -m evaluation.chc_deep_gap build/chc26/deep-gap/break --focus --workers 6
python -m evaluation.chc_deep_gap_report build/chc26/deep-gap --write --workers 6
```

### 常量位移的关系闭包（translation-chc）

在 `deep-chc` 的多关系位置搜索前，尝试计算自循环的可达状态。仅处理压缩后至多八个位置、八个整数槽，且去掉自环后无环的图。每次先由模型猜测位移 d，再用 Z3 证明在该自循环的所有转移上 x'=x+d。对终点 x 和步数 n，要求 x−nd 可从入口到达，并排除任意一个守卫不满足的中间步。量词消去后检查归纳性、恢复已消去位置、复核原始规则。试算上限 650 ms，失败则继续原有流程。单关系沿用旧路径。

[201 项多关系开发对照与复测](../benchmarks/chc26/translation/NOTES.md)

```bash
python -m unittest tests.test_translation_closure
python -m evaluation.chc_evolve build/chc26/translation translation-chc multi --workers 16 --run
python -m evaluation.chc_evolve benchmarks/chc26/translation translation-chc multi --workers 8
```

第二条重跑实验，依赖冻结提交 6ef6362。第三条复算归档及重放证书。默认额外复测两轮，覆盖判定变化、历史差集恢复项和原始回退程序。

### 增量选择单关系析取候选（incremental-pairs）

继承 `translation-chc`。对单关系，分别维护布尔阶段和算术阶段的可选谓词及强制正例。新正例可能使旧转移生效，必要时重新闭包。数值方向内部对阈值做二分查找，保留原有方向、布尔位及候选顺序。缓存只在一次学习和固定的谓词库内共享。候选仍需通过验证条件与证书核验。

[604 个开发程序](../benchmarks/chc26/pair-cache/NOTES.md) · [固定轨迹的差分检查](../benchmarks/chc26/pair-cache/prefixes.csv)

```bash
python -m unittest tests.test_incremental_pairs tests.test_incremental_local tests.test_disjunctions
python -m evaluation.chc_evolve build/chc26/pair-cache incremental-pairs single --workers 16 --run
python -m evaluation.chc_evolve benchmarks/chc26/pair-cache incremental-pairs single --workers 8
python -m evaluation.chc_pair_replay benchmarks/chc26/pair-cache/prefixes.csv
```

### 复用首次上下文冲突（context-reuse）

继承 `incremental-pairs`。布尔变量全部进入上下文时保存首次轨迹，候选收敛时补查尚未检查的退出冲突。普通析取没有找到证明才会用剩余预算做局部分区，投影上下文保留延迟重建。抽象点只用于指导搜索。程序安全仍需要在原始规则上验证。

[完整对照及诊断](../benchmarks/chc26/context-reuse/NOTES.md) · [各外部基线差集](../benchmarks/chc26/context-reuse/external.csv) · [47 题分区分析](../benchmarks/chc26/context-reuse/probe.csv)

```bash
python -m unittest tests.test_context_reuse tests.test_chc_paths tests.test_chc_refinement
python -m evaluation.chc_evolve build/chc26/context-reuse context-reuse dev --workers 16 --run
python -m evaluation.chc_context_probe build/chc26/context-reuse --workers 16
python -m evaluation.chc_updated_gap build/chc26/context-reuse --write
python -m evaluation.chc_drift build/chc26/context-reuse --run --workers 4
python -m evaluation.chc_evolve benchmarks/chc26/context-reuse context-reuse dev --workers 8
python -m evaluation.chc_context_probe benchmarks/chc26/context-reuse
python -m evaluation.chc_updated_gap benchmarks/chc26/context-reuse
python -m evaluation.chc_drift benchmarks/chc26/context-reuse --workers 4
```

第二至五条在本版源代码与空输出目录下重新实验。后面四条核验归档。除同批变化外，另复测双方都未能复现的历史成功程序。分区诊断两种策略共用本版包，在析取阶段结束就停止，仅用来统计阶段行为。

### 分支位移与末端常量（finite-moves）

继承 `context-reuse`，只改变多关系路径。多于 8 个整数槽时提前跳过闭包。对小图每个自循环最多取三种位移，每次从转移中排除已有位移，用不可满足确认枚举完毕。按字典序组合各自的任意步闭包，逐步核验内部守卫。分支可能交错，组合只作候选。所有转移都必须保持它。若末端循环的位移无法枚举，还可尝试把入口和一步之后的恒定坐标分开。失败则退回原来的位置搜索。

[多关系 201 题](../benchmarks/chc26/finite-moves/NOTES.md) · [逐题](../benchmarks/chc26/finite-moves/comparison.csv)

```bash
python -m unittest tests.test_finite_moves tests.test_translation_closure
python -m evaluation.chc_evolve build/chc26/finite-moves finite-moves multi --run --workers 16
python -m evaluation.chc_drift build/chc26/finite-moves --run --workers 4
python -m evaluation.chc_evolve benchmarks/chc26/finite-moves finite-moves multi --workers 8
python -m evaluation.chc_drift benchmarks/chc26/finite-moves --workers 4
```

### 二次等式与守恒表达式（quadratic-chc）

继承 `finite-moves`，增加一个可选的多关系证明阶段。仅在图压缩完成、位移无法枚举、原有证明路径没成功且还剩足够时间时启动。最多 6 个位置和 6 个整数槽，局部预算 1.2 秒，另为证书或后续证伪保留至少 0.8 秒的目标余量。非线性查询超时会放弃该次尝试。当前默认 CLI 方法保持不变。

1. 对每个关系从空集开始，求解入口和蕴涵反例。把后继点提升到含常数、原变量和平方项的向量，以有理数消元计算消失在所有已接纳样本上的二次等式。另记录每个变量仍成立的符号约束。
2. 若上述摘要排不掉坏点，从每个自循环的前后状态特征差中学习守恒表达式。用 Z3 反复反驳变化量为零的猜测，在新一轮分量传播中跟踪守恒表达式在不同入口上的正负范围。仍未成功时尝试加入两两乘积的等式。
3. 每个候选必须在压缩图上归纳成立，恢复并重新解析后再验证全部边。正式计时包含原始 Horn 规则核验，另外用冻结检查器重放。输入仍是线性整数 CHC，输出证书可以用整数乘法，因此要区分输入和证明语言。

[805 个开发程序的结果和消融](../benchmarks/chc26/quadratic/NOTES.md) · [证明差集](../benchmarks/chc26/quadratic/changes.csv) · [外部基线](../benchmarks/chc26/quadratic/external.csv) · [参考分组](../benchmarks/chc26/quadratic/reference.csv) · [互补判定](../benchmarks/chc26/quadratic/exclusive.csv) · [22 题配对消融](../benchmarks/chc26/quadratic/ablation/RESULTS.md) · [删除非线性合取项](../benchmarks/chc26/quadratic/ablation/products.csv)

```bash
python -m unittest tests.test_quadratic_summary tests.test_finite_moves tests.test_component_summary
python -m evaluation.chc_evolve build/chc26/quadratic quadratic-chc dev --run --workers 16
python -m evaluation.chc_updated_gap build/chc26/quadratic --write
python -m evaluation.chc_drift build/chc26/quadratic --run --workers 4
python -m evaluation.chc_quadratic build/chc26/quadratic --run --workers 16
```

使用本版本源码和新的输出目录重跑。复算归档时执行以下命令，不重新求解基准。

```bash
python -m evaluation.chc_evolve benchmarks/chc26/quadratic quadratic-chc dev --workers 8
python -m evaluation.chc_updated_gap benchmarks/chc26/quadratic
python -m evaluation.chc_drift benchmarks/chc26/quadratic --workers 4
python -m evaluation.chc_quadratic benchmarks/chc26/quadratic --workers 8
```

从冻结 M10.6 复盘开始的实验记录依次是[未证明分组和 break 轨迹](../benchmarks/chc26/deep-gap/NOTES.md)、[位移闭包](../benchmarks/chc26/translation/NOTES.md)、[单关系增量析取](../benchmarks/chc26/pair-cache/NOTES.md)、[首次冲突](../benchmarks/chc26/context-reuse/NOTES.md)、[分支位移](../benchmarks/chc26/finite-moves/NOTES.md)和[二次摘要](../benchmarks/chc26/quadratic/NOTES.md)。各批次存在负载波动，报告按同批配对分析，不叠加各轮最高值。

### 增量可达性筛选（prefix-filter）

后续开发对照均固定 M11.5 的提交 `5c61373`。用激活变量复用 BMC 前缀，按完整分区条件缓存可达点、按条件和子句缓存排除深度。较深的点不会反驳较浅的查询，后缀也不会阻止在死端停下。这里的受限查询不推进常规 BMC 的前沿。

[开发集配对和阶段计时](../benchmarks/chc26/prefix-filter/NOTES.md)。以下命令在本版代码和新的输出目录中运行。从归档复算时改用 `benchmarks/chc26` 下的同名目录，去掉 `--run`，阶段计时命令还需去掉 `--workers`。

```bash
python -m unittest tests.test_prefix_filter tests.test_next_eval
python -m evaluation.chc_filter_cost build/chc26/prefix-filter quadratic-chc prefix-filter --workers 16
python -m evaluation.chc_next build/chc26/prefix-filter prefix-filter filters --workers 16 --repeat 0 --run
```

### 路径上的批量分区（batch-context）

保留原始 ICE、可行路径检查与最终规则核验。对不可行路径，按坏点到入口的顺序选择最多四个不同的布尔上下文。先尝试分离目标的单个边界或遗漏的控制位，否则从能覆盖全部支持点的两原子析取里选择能拆开样本的原子。每个原子只用于构造两侧子区，故可略去逐个挑战候选的 BMC 筛选。仍需从种子蕴涵重新传播。

[对照、消融与结论](../benchmarks/chc26/batch-context/NOTES.md)。诊断比较三种策略，主测配对冻结 M11.5。

```bash
python -m unittest tests.test_batch_partition tests.test_prefix_filter tests.test_context_reuse
python -m evaluation.chc_filter_cost build/chc26/batch-context quadratic-chc prefix-filter batch-context --workers 16
python -m evaluation.chc_next build/chc26/batch-context batch-context filters --repeat 0 --workers 16 --run
```

### 按搜索进展调整预算（progress-budget）

以冻结 M11.5 为基准，保留原有上下文分区。压缩前存在超过八个参数的关系时，多关系初始 ICE 的上限从 1,450 降到 850 ms。位置和上下文搜索达到首个轮数门槛后，近期反例及候选足够多样才可继续申请余量。延长上限仍受总时限约束。预算调整只影响调度。长周期错误的结构化猜测可在原有探针总时限内使用更长的单次检查。

[两种并发度、配对复测和阶段记录](../benchmarks/chc26/budget-stable/NOTES.md)。主测前采集的诊断不回填成绩。

```bash
python -m unittest tests.test_progress_budget tests.test_elastic tests.test_deep_probe
python -m evaluation.chc_schedule_trace build/chc26/budget-stable/before --workers 12
python -m evaluation.chc_schedule_trace build/chc26/budget-stable/paired --workers 12 --candidate progress-budget
python -m evaluation.chc_next build/chc26/budget-stable progress-budget stress --workers 12 --repeat 4 --run
python -m evaluation.chc_next build/chc26/budget-stable/light progress-budget stress --workers 4 --repeat 1 --run
python -m evaluation.chc_stability_table build/chc26/budget-stable progress-budget --write
python -m evaluation.chc_stability_table benchmarks/chc26/budget-stable progress-budget --workers 4
```

### 分区二次摘要（sampled-hull）

以 M11.5 的原预算与分区为基础。图压缩和已有位置证明均未完成证明、且位移无法枚举时，在小图上用短路径采样启动二次等式学习。按计数器正负分区，对每个分区先剔除仿射相关的乘积因子，再求提升矩阵的零空间。发现多个同时移动的计数器时优先用平方，其他情况也允许交叉项。每次违反入口或归纳条件都只修正目标位置。最多 16 次检查，预算上限 1.5 秒，超时或未证则尝试既有二次摘要。采样范围不限制最终 Z3 验证的输入。

[201 个多关系开发程序](../benchmarks/chc26/sampled-hull/NOTES.md)

```bash
python -m unittest tests.test_sample_hull tests.test_quadratic_summary tests.test_finite_moves
python -m evaluation.chc_next build/chc26/sampled-hull sampled-hull multi --workers 16 --repeat 2 --run
python -m evaluation.chc_next benchmarks/chc26/sampled-hull sampled-hull multi --workers 8 --repeat 2
```

### 分区二次摘要的完整回归与 Synthetic-Polynomial

[805 个开发程序](../benchmarks/chc26/sampled-dev/NOTES.md) · [48 个合成程序](../benchmarks/synthetic-polynomial/NOTES.md)

这两组实验都对照冻结的 `quadratic-chc`（5c61373）和 `sampled-hull`（2a93d98）。记录正误证据，10 秒包含进程启动、前端、搜索及原规则核验。额外的证书重放在计时后进行。需要保留 Git 历史、项目虚拟环境和 CHC 开发输入包。合成题独立生成，不需要 CHC 数据包。用空输出目录重新实验，或省略写入标志审计归档。

```bash
python -m unittest tests.test_polynomial_suite
python -m evaluation.chc_next build/chc26/sampled-dev sampled-hull dev --workers 16 --repeat 2 --run
python -m evaluation.chc_hull_release build/chc26/sampled-dev --light --write
python -m evaluation.polynomial_eval build/synthetic-polynomial --workers 8 --run
python -m evaluation.polynomial_probe build/synthetic-polynomial --run
python -m evaluation.polynomial_transport build/synthetic-polynomial --run
python -m evaluation.chc_next benchmarks/chc26/sampled-dev sampled-hull dev --workers 8 --repeat 2
python -m evaluation.chc_hull_release benchmarks/chc26/sampled-dev --light
python -m evaluation.polynomial_eval benchmarks/synthetic-polynomial
python -m evaluation.polynomial_probe benchmarks/synthetic-polynomial
python -m evaluation.polynomial_transport benchmarks/synthetic-polynomial
```

开发集复跑的候选来自当前工作树，复现这里的数值请使用 2a93d98 对应的 `loopinv` 源码。专项计时直接从 Git 提取两份冻结源码。每组原题和换元题都包含安全版与注入错误版。参考证书存放在独立文件中，计时工作进程只接收单题 SMT-LIB。两组分开统计，均未使用最终留出集。

### 独立输入采样（input-hull）

对每个入口用 Z3 枚举仿射包外的模型，在精确行消元的主元列上施加小范围采样界。派生变量与跨关系转移由原始约束决定。保留路径深度、点数、整数位数与求解时间上限。采样只参与提出候选。

[对照结果与复跑说明](../benchmarks/chc26/input-hull/NOTES.md)

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves
python -m evaluation.hull_trials build/chc26/input-hull poly input-hull --workers 16 --offset 0 --run
```

### 按秩选择分区训练样本（rank-hull）

在每个符号分区中对二次特征做整数消元。只有提升矩阵秩增加时才把新状态用于等式拟合。路径探索、符号界和原始规则验证仍覆盖全部相应状态或公式。

[对照结果与复跑说明](../benchmarks/chc26/rank-hull/NOTES.md)

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull
python -m evaluation.hull_trials build/chc26/rank-hull poly input-hull rank-hull --workers 16 --offset 0 --run
python -m evaluation.hull_fit build/chc26/rank-hull --run
```

### 精简二次候选与核验（lean-hull）

当分区中某列为常量或与已有列相同时，等式基已经蕴含这些关系，省去重复列的符号界。对通过入口和转移检查且未改变的候选，仅继续检查错误出口。序列化和恢复后仍在原程序上做完整核验。

[对照结果与复跑说明](../benchmarks/chc26/lean-hull/NOTES.md)

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull tests.test_lean_hull
python -m evaluation.hull_trials build/chc26/lean-hull poly rank-hull lean-hull --workers 16 --offset 0 --run
python -m evaluation.hull_fit build/chc26/lean-hull --run
```

### 提前调度分区摘要（early-hull）

在反向阶段完成图压缩后，对具有非常量位移或缺少常量末段的多关系小图，按剩余位置预算提前尝试精简二次摘要。预留 1 秒后取余量的三分之一，低于 500 ms 时保留原调度，上限 1500 ms。提前尝试失败不会重复占用晚期时隙。

[对照结果与复跑说明](../benchmarks/chc26/early-hull/NOTES.md)

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull tests.test_lean_hull tests.test_early_hull
python -m evaluation.hull_trials build/chc26/early-hull multi lean-hull early-hull --workers 16 --offset 0 --run
python -m evaluation.hull_trials build/chc26/early-hull/poly poly lean-hull early-hull --workers 16 --run
python -m evaluation.hull_schedule build/chc26/early-hull --write
```

### 布尔分区的增量重算（delta-context）

沿用批量切分，跨重启复用投影向量和由状态帧、布尔位、守卫、分区键和边界共同确定的公式。分区改变时重新构造蕴涵闭包，不沿用旧可达结论。在同一轮内，仅当对应区域扩大时才重新检查之前无法启用的源点。多关系路径继承 early-hull。

[对照结果与复跑说明](../benchmarks/chc26/delta-context/NOTES.md)

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull tests.test_lean_hull tests.test_early_hull tests.test_delta_partition tests.test_batch_partition tests.test_chc_paths tests.test_chc_separators tests.test_context_reuse tests.test_prefix_filter
python -m evaluation.hull_trials build/chc26/delta-context filters batch-context delta-context --workers 16 --offset 0 --run
python -m evaluation.chc_filter_cost build/chc26/delta-context batch-context delta-context --workers 16
python -m evaluation.partition_effects build/chc26/delta-context --write
```

### 利用冲突轨迹选择局部谓词（conflict-cuts）

按时间顺序只使用需求点出现前的支持点。对省略的布尔位、差分界和双原子析取做一次局部切分模拟，检查和需求点同侧的支持点重新合并后是否还覆盖它。优先排除多个冲突并减少非空分区数量，每轮至多选择两个位置。两个分支都保留，模拟结果仅作为选择依据。

[对照结果与复跑说明](../benchmarks/chc26/conflict-cuts/NOTES.md)

```bash
python -m unittest tests.test_input_hull tests.test_sample_hull tests.test_polynomial_suite tests.test_quadratic_summary tests.test_finite_moves tests.test_rank_hull tests.test_lean_hull tests.test_early_hull tests.test_delta_partition tests.test_batch_partition tests.test_chc_paths tests.test_chc_separators tests.test_context_reuse tests.test_prefix_filter tests.test_conflict_cuts
python -m evaluation.hull_trials build/chc26/conflict-cuts filters delta-context conflict-cuts --workers 16 --offset 0 --run
python -m evaluation.chc_filter_cost build/chc26/conflict-cuts delta-context conflict-cuts --workers 16
python -m evaluation.partition_effects build/chc26/conflict-cuts --write
```

### 冻结前开发集消融与稳定性（hull-release）

保留 sampled-hull 为主版本，quadratic-chc 为长期对照，early-hull 为多关系性能候选，conflict-cuts 为布尔分区实验。hull-release 是评测目录名。主测、复测和独立合成专项分别统计。审计既有结果时需要同时去掉 --run 和 --write。

[对照结果与复跑说明](../benchmarks/chc26/hull-release/NOTES.md)

```bash
python -m unittest discover -s tests
python -m evaluation.hull_trials build/chc26/hull-release dev early-hull conflict-cuts --workers 16 --offset 0 --run
python -m evaluation.hull_release build/chc26/hull-release --workers 12 --run
python -m evaluation.hull_trials build/chc26/hull-release/poly poly input-hull rank-hull lean-hull early-hull --workers 16 --run
python -m evaluation.hull_ablation build/chc26/hull-release --write
```

### early-hull 布尔混合证明差集诊断（mixed-profile）

以 early-hull 的冻结主测为基准，诊断 71 道开发集未证明题，单列其中 30 道外部单核引擎已证明题。独立探针只用于检查表达能力、分区与预算限制，结果不回填主测。未运行最终留出集。

[结论、复核和重新采样](../benchmarks/chc26/mixed-profile/NOTES.md) · [71 题逐题表](../benchmarks/chc26/mixed-profile/CASES.md) · [30 题 CSV](../benchmarks/chc26/mixed-profile/focus.csv)

```bash
python -m unittest tests.test_mixed_diagnosis
python -m evaluation.mixed_report benchmarks/chc26/mixed-profile
```

### 按反例精化布尔上下文（context-flow 至 context-affine）

以冻结 early-hull 为对照。context-flow 按进展扩充轮次和区域并合并重复条件。context-split 在局部加入控制位或现有差分界。context-axis 从冲突支持点寻找遗漏整数参数和舍入阈值。context-affine 进一步选择二至四项的稀疏线性方向。所有模式都用原 Horn 规则核验证书。

[实验报告](../benchmarks/chc26/context-trials/NOTES.md) · [主测](../benchmarks/chc26/context-trials/RESULTS.md) · [逐题交互表](../benchmarks/chc26/context-trials/comparison.html) · [复测](../benchmarks/chc26/context-trials/retest.csv) · [证书删项实验](../benchmarks/chc26/context-trials/directions.csv)

在项目虚拟环境中核验归档。完整复核需要本地开发集和历史 Git 提交。交互表可下载后在浏览器离线打开。

```bash
python -m unittest tests.test_context_flow tests.test_context_axes tests.test_context_trials
D=benchmarks/chc26/context-trials
python -m evaluation.context_report "$D" --workers 12
python -m evaluation.context_evidence "$D"
python -m evaluation.context_view "$D"
```

从头运行五版主测和两轮补测时使用独立输出目录。同配置重复执行第一条命令可续跑已完成的整题。

```bash
D=build/chc26/context-trials
python -m evaluation.context_trials "$D" --workers 16
python -m evaluation.context_report "$D" --workers 12 --write
python -m evaluation.context_evidence "$D" --write
python -m evaluation.context_view "$D" --write
```

### M14.5 · CHC-COMP 2026 LIA-Lin 开发集的证明保留和稳定性

主对照为冻结的 `context-affine`（M14.4，`bc88bc0`），另一对照为 `early-hull`（`4d38890`）。`context-steady`（M14.5）在布尔投影丢失信息时延迟记录来源，为宽状态的 BMC 留出时间，按转移步长补充反例拟合的线性方向，并在压缩后的宽多关系程序上先尝试错误条件相关的差分界。

[实验说明及结论](../benchmarks/chc26/steady-context/NOTES.md) · [开发集主表](../benchmarks/chc26/steady-context/RESULTS.md) · [离线交互表](../benchmarks/chc26/steady-context/comparison.html) · [前一批 15 项跟踪](../benchmarks/chc26/steady-context/retention.csv) · [复测明细](../benchmarks/chc26/steady-context/retest.csv)

在项目虚拟环境中运行下列命令检查归档。去掉 `--workers 12 --directions` 可以只复算表格和核对记录。重放需要本地开发集和冻结版本的 Git 对象。方向删项实验会尝试从已核验的区域证书中移除仿射比较，再用原规则检查。

```bash
python -m unittest tests.test_steady tests.test_steady_trials tests.test_context_flow tests.test_context_axes tests.test_context_trials tests.test_context_fit
D=benchmarks/chc26/steady-context
python -m evaluation.steady_report "$D" --workers 12 --directions
python -m evaluation.steady_load "$D" --workers 8
```

在 M14.5 求解器快照上重跑时选择一个新目录。只加载 805 个开发程序，每题每版 10 秒、1 GiB。上一批的 36 题和本轮三版主测判定不同的程序各追加两轮，补测不覆盖主测。版本、顺序、开发分区、执行器摘要均经过核对。最后一条命令另取 20 个开发样本，在 8 个执行槽上运行三轮，用来检查对并发度的敏感性。建议两场顺序执行，避免其他任务竞争 CPU。

```bash
D=build/chc26/steady-context-rerun
python -m evaluation.steady_trials "$D" --workers 16
python -m evaluation.steady_report "$D" --workers 12 --directions --write
python -m evaluation.steady_load "$D" --measure --workers 8 --write
```

### M14.6 · 固定 8 个执行槽的开发集调度实验

以已提交的 `context-steady`（M14.5，`a3b65f1`）为主对照，同时保留 `context-affine`（M14.4，`bc88bc0`）与 `early-hull`（`4d38890`）。`context-paced`（M14.6）根据增量 BMC 已完成的搜索深度分配时间。在已有布尔上下文覆盖冲突时，若守卫学习经过多轮扩展仍未获证，就把剩余时间用于冲突精化。

[完整报告](../benchmarks/chc26/paced-context/NOTES.md) · [主测表](../benchmarks/chc26/paced-context/RESULTS.md) · [离线逐题对照](../benchmarks/chc26/paced-context/comparison.html) · [历史保留与复测](../benchmarks/chc26/paced-context/retention.csv) · [阶段诊断](../benchmarks/chc26/paced-context/probe.csv) · [收尾建议](../docs/chc26-review/closeout.md)

使用项目虚拟环境复核已有归档。复算表格时可省略 `--workers 8`。指定它时，冻结检查器还会在开发集原始输入上独立重放确定判定。

```bash
python -m unittest tests.test_paced tests.test_paced_report tests.test_steady tests.test_context_flow tests.test_scheduling
D=benchmarks/chc26/paced-context
python -m evaluation.paced_report "$D" --workers 8
python -m evaluation.paced_probe "$D"
```

完整重跑需要历史 Git 对象、M14.6 的求解器快照、开发集输入和至少 8 个可用逻辑 CPU。尽量停止其他重负载工作。在新目录中依次执行下列命令。

```bash
D=build/chc26/paced-context-rerun
python -m evaluation.paced_trials "$D"
python -m evaluation.paced_report "$D" --workers 8 --write
python -m evaluation.paced_probe "$D" --measure
```

执行槽固定为 8，同题四版绑定同一个逻辑 CPU，逐题轮换顺序。每题每版限时 10 秒，内存 1 GiB，仅加载 805 个开发输入。对上一轮固定的 40 题、四版判定有差异的题和相对上一批 M14.5 出现变化的题另跑两轮。主测记录保持不变。最后一条命令对预选的 28 个开发输入和 M14.5、M14.6 主测有差异的题单独记录各阶段时间、剩余预算和轮次，不计入正式成绩。

### M14.7 · 八槽调度消融

以 `context-steady`（M14.5，`a3b65f1`）为主版本，分别开关宽状态 BMC 的动态续跑和守卫提前切换。M14.7 只启用守卫提前切换，保持 M14.5 的 BMC 时间分配。

| 方法 | 按进度给 BMC 续时 | 守卫提前切换到精化 |
| --- | --- | --- |
| `context-steady`（M14.5） | 否 | 否 |
| `context-probe` | 是 | 否 |
| `context-paced`（M14.6，`dbda500`） | 是 | 是 |
| `context-handoff`（M14.7） | 否 | 是 |

[消融报告](../benchmarks/chc26/handoff-context/NOTES.md) · [完整主表](../benchmarks/chc26/handoff-context/RESULTS.md) · [离线交互表](../benchmarks/chc26/handoff-context/comparison.html) · [分组开销](../benchmarks/chc26/handoff-context/cost.csv) · [稳定性](../benchmarks/chc26/handoff-context/rounds.csv) · [阶段诊断](../benchmarks/chc26/handoff-context/probe.csv)

在已配置的项目虚拟环境核对归档。去掉 `--workers 8` 后只复算统计表，无需独立重放原规则上的证明和错误路径。

```bash
python -m unittest tests.test_handoff tests.test_handoff_report tests.test_paced tests.test_steady tests.test_context_flow tests.test_scheduling
D=benchmarks/chc26/handoff-context
python -m evaluation.handoff_report "$D" --workers 8
python -m evaluation.handoff_probe "$D"
```

重新生成全部结果时使用 M14.7 求解器代码、原始开发集、历史 Git 对象和至少 8 个可用的逻辑 CPU。选择新目录，在无其他重负载时依次运行。

```bash
D=build/chc26/handoff-context-rerun
python -m evaluation.handoff_trials "$D"
python -m evaluation.handoff_report "$D" --workers 8 --write
python -m evaluation.handoff_probe "$D" --measure
```

主测只读取 805 个开发输入。每题每个方法为单核、10 秒、1 GiB，固定 8 槽。主测与两轮复测分开保存。最后一条命令对预选的 8 个开发样本单独执行四轮平衡顺序的插桩实验，保留各阶段耗时、轮数与剩余预算。插桩结果不参与主表计分。

### 最终留出集泛化与效率对照

[详细报告](../benchmarks/chc26/formal-holdout/NOTES.md) · [交互筛选页](../benchmarks/chc26/formal-holdout/analysis/explore.html) · [五方法主表](../benchmarks/chc26/formal-holdout/RESULTS.md) · [逐题明细](../benchmarks/chc26/formal-holdout/analysis/cases.csv) · [程序族区间](../benchmarks/chc26/formal-holdout/intervals.csv) · [时钟核验](../benchmarks/chc26/formal-holdout/clocks.csv)

346 题、69 个留出程序组，每题五种方法各执行一次。LoopInv 证明 161/215 个安全程序，检出 112/131 个错误，解决率 78.90%。Golem Spacer 和 Z3 Spacer 分别解决 292 和 287 题。独立重放 344 份可复核证据，未发现相反判定。程序族重抽样下主版与这两种原生方法的解决率差区间均跨零。耗时需结合报告中的 WSL 时钟告警解释。

使用仓库内的封存归档即可离线校验并复算补充分析，需 Python 3.11+，不重新启动求解器。交互页请下载后在浏览器中打开。正式批次已完成，不能把这 346 题继续用作未见测试集。

```bash
(cd benchmarks/chc26/formal-holdout && sha256sum -c SHA256SUMS)
python3 docs/chc26-review/generalization.py
```

### 正式评测驱动与时钟核验

[冻结规则与异常处理](../docs/chc26-review/driver.md) · [开发样本验收](../benchmarks/chc26/driver-pilot/RESULTS.md) · [计时核对](../benchmarks/chc26/driver-pilot/clocks.csv) · [告警明细](../benchmarks/chc26/driver-pilot/warnings.csv)

`f2.1-driver-frozen` 固定五方法驱动、计时与评分代码。`m14.5-frozen` 继续固定求解器。下列命令仅检查驱动和开发样本。在项目根目录运行，保留两个标签、[固定环境](../docs/chc26-review/freeze.json)及 CHC 开发集缓存。实时计时需要 WSL 与可调用的 Windows PowerShell。只检查归档文件摘要可单独执行第二行。

```bash
source build/venv/bin/activate
(cd benchmarks/chc26/driver-pilot && sha256sum -c SHA256SUMS)
taskset -c 0-7 python -m unittest tests.test_guarded_clock tests.test_guarded_batch
taskset -c 0-7 python -m evaluation.guarded_batch check
taskset -c 0-7 python -m evaluation.guarded_batch review-pilot benchmarks/chc26/driver-pilot
```

`check` 核对冻结文件、工具和时钟，不加载评测输入。`review-pilot` 重新审计封存日志、重放证书并逐字节比对已有报表。若要重新验收，使用尚不存在的目录。以下操作固定 8 道开发题，五种方法每题各运行一次。

```bash
D=build/chc26/driver-demo
taskset -c 0-7 python -m evaluation.guarded_batch pilot "$D"
taskset -c 0-7 python -m evaluation.guarded_batch review-pilot "$D"
```

收到主动停止信号后等待在途进程回收。只有状态为 `PAUSED` 才可用 `pilot "$D" --resume` 补齐剩余项。`QUARANTINED` 或非正常退出后遗留的 `RUNNING` 一律拒绝续测和计分。下节保留原开发集实验的复算方式。

### 正式开发集消融与基线比较

[实验解读](../benchmarks/chc26/formal-dev/NOTES.md) · [主表](../benchmarks/chc26/formal-dev/RESULTS.md) · [离线对照页](../benchmarks/chc26/formal-dev/comparison.html) · [逐题数据](../benchmarks/chc26/formal-dev/comparison.csv) · [稳定性](../benchmarks/chc26/formal-dev/stability.csv) · [程序族配对区间](../benchmarks/chc26/formal-dev/intervals.csv)

从项目根目录使用已配置的 Linux 虚拟环境。读取归档、复算统计和核对摘要不需要启动求解器。冻结代码与环境的检查方法见[正式实验方案](../docs/chc26-review/final-plan.md)。

```bash
source build/venv/bin/activate
D=benchmarks/chc26/formal-dev
python -m evaluation.formal_report "$D"
(cd "$D" && sha256sum -c SHA256SUMS)
taskset -c 0-7 python -m unittest tests.test_chc_freeze tests.test_formal_dev tests.test_formal_report
```

独立证据检查需要本地 CHC 开发数据包、Git 历史和 8 个逻辑 CPU。第一条命令用冻结 E5 检查器重放主测与复测的全部可重放证据，第二条单独检查删除稀疏线性方向后的原始规则。不会重新搜索答案。

```bash
taskset -c 0-7 python -m evaluation.formal_report "$D" --replay
taskset -c 0-7 python -m evaluation.formal_witness "$D"
```

重新测量时使用冻结清单所列的本机环境，保留 `m14.5-frozen` 标签，备齐 Z3、Golem、Eldarica 与项目复现的 ICE-DT。按原协议在 CPU 0 至 7 中每个槽分配一个逻辑 CPU。若换机器复现，应单独记录新的环境，不能与这批断点续跑。使用新的空目录，先干运行，再在无其他重负载时测量。

```bash
taskset -c 0-7 python -m evaluation.chc_freeze --tools --smoke
D=build/chc26/formal-dev-rerun
taskset -c 0-7 python -m evaluation.formal_dev "${D}-smoke" --smoke
taskset -c 0-7 python -m evaluation.formal_dev "$D"
taskset -c 0-7 python -m evaluation.formal_report "$D" --replay --write
taskset -c 0-7 python -m evaluation.formal_witness "$D" --write
```

驱动只有开发集入口。干运行包含六个开发程序和两个合成小例。主测每题运行 13 种方法，主版只运行一次，固定 10 秒、1 GiB 地址空间。同一题在同一个槽按轮换顺序运行，记录匿名输入摘要、顺序、状态、进程退出码、诊断和证据。主测后对历史 43 题与本轮内部判定差异题的并集追加两轮八方法复测。复测单列，首轮分数不变。

如因机器中断，保持源码和环境不变，在同一个测量命令末尾添加 `--resume`。程序核对配置和各槽日志，只继续尚未测量的记录，保留原先的超时和异常。解释结果时注意区分原生回答和独立重放的证据。增量 BMC 不证明安全，ICE-DT 不提供独立检错。

## 冻结版证明与证伪泛化评测

[完整结果](../benchmarks/heldout/RESULTS.md) · [逐例分析](../benchmarks/heldout/NOTES.md) · [原始数据和证据](../benchmarks/heldout/results.csv) · [预算与版本](../benchmarks/heldout/config.json)

本轮冻结在 [m8.4-frozen](https://github.com/UltiMadow/sa-project/tree/m8.4-frozen)（`c27b3f2`）。首次对照评测使用 AE-VAL 的 18 对程序和 Synthetic-Falsification 的 25 个留出程序。LoopInv 在其中证明 11/21 个安全程序，检出 36/40 个错误程序。另对旧版用过的 Code2Inv-Extended-Test 和 Code2Inv-Holdout 共 210 个输入单列复测。

每方法每输入共 10 秒。LoopInv 采用 `quadratic`，其中 ICE 最多 2 秒、128 轮。基线为 Z3 Spacer、Golem 和项目复现的 ICE-DT。ICE-DT 只证明安全，主实验限制 128 轮，另做只限时的补充实验。

| 命令 | 用途 |
| --- | --- |
| `make bench-heldout-audit` | 从归档复核结果、等价换元、证明和路径，重建并比较报告。无需安装 Golem 或下载上游程序 |
| `make bench-heldout WORKERS=8` | 从本地 Git 历史导出冻结包并校验指纹，运行 1,084 次主实验和 271 次补充实验，写入 `build/heldout/` |

完整重跑需要 Linux x86-64 或 WSL、包含冻结提交的 Git 历史和固定版本 Golem。可用 `HELDOUT_OUT` 指定输出目录。开发集命令仍只评测开发输入。本轮使用后，上述留出程序在后续研究中应标作已测数据。

## 完整方法与泛化评测

在仓库根目录完成上述环境配置后，可以按正式名称运行完整方法或指定消融配置。省略 `--method` 时使用完整的 LoopInv。支持的名称见 [配置表](../benchmarks/generalization/variants.json)。

```bash
build/venv/bin/python -m evaluation.variant examples/phase_alternating.json
build/venv/bin/python -m evaluation.variant examples/phase_alternating.json --method 'LoopInv (Affine Relations)'
```

泛化实验使用 [冻结提交 154acbc](https://github.com/UltiMadow/sa-project/commit/154acbc1c3f061f353bbf397bea3af8a0bde287b) 的 `loopinv/` 和 Code2Inv 的两个预留清单。评测脚本位于独立的 `evaluation/` 目录，重新评测时从本地 Git 历史导出原始包并核对 SHA-256，不会切换工作区版本。基线为 Z3 Spacer、Golem 和 ICE-DT。每个输入限 10 秒，两个 ICE 方法另限 128 轮，补充实验单独取消 ICE-DT 的轮数上限。

| 命令 | 用途 |
| --- | --- |
| `make bench-generalization-audit` | 读取归档并复验等价性、证明、错误路径及命名配置，重建并对比表格。无需下载 Golem |
| `make bench-generalization WORKERS=8` | 运行 840 次主实验和 210 次 ICE-DT 补充实验，结果写到 `build/generalization/` |

完整重跑使用 Linux x86-64 或 WSL，首次运行自动安装固定版本的 Golem。也可以先用 `build/venv/bin/python -m loopinv.golem --archive /path/to/golem-x64-linux.tar.bz2` 安装离线包。归档中的计时来自一次实测，重跑时间会受机器和负载影响。

## 单独运行一个样例

完成环境配置后，在默认虚拟环境中运行：

```bash
build/venv/bin/python -m loopinv examples/sheared_counter.json \
  --mode guard --search ice --proof-dir build/proof/sheared_counter
```

| 参数 | 可选值与含义 |
| --- | --- |
| `--mode` | `fixed` 使用固定模板。`updates` 加入更新等式。`guard` 加入按最大增量推导的守卫边界，也是默认模式。`guard-branch` 再结合分支条件求更紧的边界。`syntax` 加入程序中的原子比较，`disjunctive` 进一步加入受限的二元析取。`adaptive` 按反例需要逐次学习二元析取，`adaptive-linear` 还可合成新的线性谓词。 |
| `--search` | 默认 `ice` 用反例反馈选择候选。`enumerate` 按子句数量枚举候选组合。两种自适应模式仅支持 `ice`。 |
| `--max-rounds` | 候选组合的最大检查轮数，默认 `128`。 |
| `--timeout-ms` | 合成时间预算，默认 `10000` 毫秒。 |
| `--max-disjunctions` | 两种自适应模式的析取子句上限，默认 `3`。带分支条件的线性谓词也占用一个子句。设为 `0` 仍可合成无条件线性谓词。 |
| `--max-linear` | `adaptive-linear` 同时拟合的新线性原子数上限，默认 `2`。设为 `0` 关闭线性扩展，行为与 `adaptive` 相同。 |
| `--coefficient-bound` | 新原子所有整数系数与常数项的绝对值上限，默认 `32`。 |
| `--proof-dir` | 证明成功时导出 `initialization.smt2`、`preservation.smt2` 和 `exit.smt2`。 |

输出为一行 JSON。查看 `status` 和 `invariant` 获取结果。 `PROVED` 表示三个反例查询均为 `unsat`，从合法入口出发且最终退出的执行都满足断言。 `UNKNOWN` 表示当前搜索未找到证明，`reason` 给出停止原因。输出也包含候选数量、求解查询次数和耗时。上述样例在默认预算内应得到 `PROVED`。

`guard-branch` 对守卫中的线性表达式求上界，取值范围包括入口状态及满足守卫的一步后继状态。一步转移包含分支条件和更新关系。每个不同的守卫方向最多增加一次 Z3 优化查询。细化阶段最多使用当时剩余预算的五分之一，同时上限为 1 秒。求界超时或上界无穷时，工具继续用已有候选搜索。

### 原子谓词与受限析取

`syntax` 递归提取入口、循环守卫、各分支的 `when` 和退出断言中的整数线性比较。它会处理嵌套否定、链式比较及严格不等式，把等式和它的两个单侧界都作为候选。只有运行在当前输入上的验证查询能决定哪些候选可用于最终证明。

`disjunctive` 在 `syntax` 上增加形如 `(p or q)` 的子句。每个子句从入口和退出断言各取一个原子，跳过相同两项并合并顺序相反的重复子句。ICE 将单个原子和二元析取都作为可选项，最终不变量是选中各项的合取。`candidate_counts` 按生成阶段统计去重后新增的候选。

<a id="自适应-icem31-和-m32"></a>

### 自适应 ICE

`adaptive` 先使用 `syntax` 的候选池。学习器按顺序记录入口正例、退出负例和一步转移的蕴含反例。只有当 Z3 判定当前候选无法同时满足这些样本时，才增加一个二元析取子句。每次扩展重新编码全部历史反例，时间和轮数预算由各阶段共享。如果沿已知蕴含边能从正例走到负例，任何状态分类都无法满足这批反例，工具会以 `conflicting ICE examples` 返回 `UNKNOWN`。

每个子句从入口、退出断言各选一个原子。假设两边各有 m、n 个原子，Z3 用 m + n 个布尔变量表示选择，与原有合取联合求解。学习器把解还原为具体子句后，再验证初始化、归纳保持和安全退出。达到子句上限仍无法满足反例时返回 `UNKNOWN`，原因是 `adaptive disjunction limit reached`。

输出的 `adaptive` 字段包含扩展次数 `expansions`、当前析取选择变量数 `selectors`、累计重放数 `replayed_examples`，以及原始反例数 `positive`、`negative`、`implications`。重放不重复计入原始反例。静态候选计入 `candidate_counts`，`selection_ms` 统计 ICE 选择候选的耗时，包含扩展和重放。

<a id="反例驱动的线性谓词合成m33"></a>

### 反例驱动的线性谓词合成

用 [linear_counter.json](../examples/linear_counter.json) 比较两种自适应模式，每轮 `i` 加 1，`y` 非确定地加 2 或 3。

```bash
build/venv/bin/python -m loopinv examples/linear_counter.json --mode adaptive
build/venv/bin/python -m loopinv examples/linear_counter.json --mode adaptive-linear \
  --max-linear 2 --coefficient-bound 32 --proof-dir build/proof/linear_counter
```

`adaptive` 用尽现有候选后返回 `UNKNOWN`。`adaptive-linear` 从反例中求出 `2*i - y <= 0`。退出时 `i >= n`，由此得到 `y >= 2*n`。

线性扩展只在原搜索的选择查询为 `unsat` 且没有更多可用析取子句时启动，之前的样本、计时和轮数都保留。先检查零至两步的可达错误路径。若发现冲突样本，返回 `UNKNOWN`。随后将整数系数和常数项作为未知数，联合选择已有原子与新关系。对每个具体样本代入状态的数值，要求正例成立、负例不成立、蕴含例满足前件推出后件。全局证明仍只由具体不变量的三个验证条件决定。

存在分支比较且数量在预算内时，先为各比较尝试带条件的等式。若样本约束不可满足，再逐个加入一般的线性等式或不等式，并按需重引入入口与后置原子的析取。所有扩展都重放反例。搜索受模板、系数、时间与轮数限制，`UNKNOWN` 不表示断言错误。

JSON 输出的 `linear.learned` 只展示成功证明采用的新关系。`linear_slots` 表示最后一轮的拟合原子数，`prior_expansions` 表示原阶段扩展次数。`linear_ms` 和 `linear_queries` 覆盖从短路径检查开始的新增阶段，已计入总开销。`linear_rounds` 统计该阶段交给验证器的候选数。单次证明中的 `selection_ms` 与线性阶段时间有重叠。

## 等价换元与批量评测

先运行 `bash evaluate.sh` 准备默认虚拟环境。用下面的命令把 `x` 换成 `z = x + y`：

```bash
build/venv/bin/python -m loopinv.shear examples/scaled_counter.json build/sheared.json \
  --target x --source y --coefficient 1 --new-name z
```

`--coefficient` 指定非零整数 `k`，换元为 `z = x + k*y`，逆变换为 `x = z - k*y`。生成器重写入口、守卫、分支条件、同时赋值和退出断言。Z3 分别检查换元前后的入口、守卫、转移和退出断言是否存在差异。四项查询均为 `unsat` 时，命令才写出变体并打印核验结果。

运行七个 ICE 模式的批量对照：

```bash
build/venv/bin/python -m loopinv.benchmark
```

脚本读取 [配对清单](../benchmarks/pairs.json)，生成四种系数的改写并验证等价性，然后用相同的 ICE 预算比较八种模式。每对程序共享改写前后的候选常数并集。可以用 `--manifest` 替换清单，清单里的输入路径相对于清单文件所在目录。可用 `--output-dir`、`--max-rounds` 和 `--timeout-ms` 调整输出位置和合成预算。

默认产物位于 `build/benchmark/`：

| 文件 | 内容 |
| --- | --- |
| `variants/` | 通过 Z3 等价核验的 JSON 变体 |
| `equivalence.json` | 每个程序对的四项等价核验结果 |
| `results.csv` | 每个程序对、每种模式的原版和改写版结果、查询数及耗时 |
| `summary.md` | 配对和分样例汇总表 |

历史报告记录了最初四种模式的证明结果和求解开销。[评测结果](../benchmarks/RESULTS.md)

## Code2Inv 公开基准

先运行 `bash evaluate.sh` 准备虚拟环境。公开实验固定使用 Code2Inv 提交 `336a7063ae0d6313a6993dfb897766d01d5ba41a` 的线性 C 用例及其验证条件。[Code2Inv 数据目录](https://github.com/PL-ML/code2inv/tree/336a7063ae0d6313a6993dfb897766d01d5ba41a/benchmarks/C_instances)

```bash
git clone --filter=blob:none --no-checkout https://github.com/PL-ML/code2inv.git build/code2inv-upstream
git -C build/code2inv-upstream sparse-checkout set benchmarks/C_instances/c benchmarks/C_instances/c_smt2
git -C build/code2inv-upstream checkout --detach 336a7063ae0d6313a6993dfb897766d01d5ba41a
build/venv/bin/python -m loopinv.code2inv --source build/code2inv-upstream --count 12
build/venv/bin/python -m loopinv.benchmark --manifest build/code2inv/pairs.json \
  --output-dir build/code2inv/benchmark
```

导入器使用锁定的 `pycparser` 读取 C 循环体和分支条件，用官方 SMT-LIB 验证条件恢复入口和错误退出。Z3 检查入口、一轮非自环转移和错误退出的等价性。编译器产生的恒等转移可以从比较中去掉，因为它对不变量归纳保持没有约束。证明语义沿用官方验证条件中的数学整数。

抽样按数字编号升序，在单路径和多路径两类中各取一半。选样依据是当前 JSON 语法、适合换元的守卫变量和导入核验结果。独立的 Spacer 判定在选样之后运行，用于标注断言的参考状态。随后生成四个换元系数的改写、逐个验证等价，并用相同预算运行各个 ICE 模式。

选样记录和生成的模型位于 `build/code2inv/`，逐例实验数据位于 `build/code2inv/benchmark/`。本轮的选样、核验和实验数据已归档。[Code2Inv 实验报告](../benchmarks/code2inv/RESULTS.md)

<a id="m1m2-与-spacer-对照"></a>

### 原子谓词、受限析取与 Z3 Spacer

准备好上面的 12 个开发集输入后，可以单独运行一个改写和一个需要析取的原版：

```bash
build/venv/bin/python -m loopinv.shear build/code2inv/inputs/code2inv_1.json build/m1.json \
  --target y --source x --coefficient 3 --new-name shear
build/venv/bin/python -m loopinv build/m1.json --mode syntax
build/venv/bin/python -m loopinv build/code2inv/inputs/code2inv_3.json \
  --mode disjunctive --proof-dir build/proof/m2-code2inv-3
```

<a id="m3-开发集对照"></a>

### 自适应 ICE 开发集对照

以下命令在编号 3 上运行自适应搜索并导出证明，然后对照八种 ICE 模式与 Spacer。

```bash
build/venv/bin/python -m loopinv build/code2inv/inputs/code2inv_3.json \
  --mode adaptive --max-disjunctions 3 --proof-dir build/proof/m3-3
build/venv/bin/python -m loopinv.spacer_benchmark --manifest build/code2inv/pairs.json \
  --output-dir build/code2inv/m3 --timeout-ms 10000 --max-rounds 128 \
  --max-disjunctions 3 --independent-constants
```

脚本只评测清单内的程序。12 个原版和 48 个改写每种方法各运行一次，当前共 540 次求解。加入线性拟合前的归档有 480 次。每次求解预算为 10 秒，ICE 另有 128 轮上限。`--independent-constants` 让每次合成只使用当前输入的候选常数。省略该参数则在同一原版及其改写之间共享常数并集。

Spacer 以 Horn 规则表示初始状态、守卫成立时的循环转移，以及断言失败的退出。错误退出不可达时返回 `PROVED`，可达时返回 `VIOLATED`，查询超时或未定时返回 `UNKNOWN`。计时包括 ICE 的生成、搜索和验证，或 Spacer 的规则构造和可达性查询。求解计时在输入准备和等价核验完成后开始。

输出目录包含 `summary.md`、逐次求解的 `results.csv`、换元核验记录 `equivalence.json` 和改写文件 `variants/`。CSV 中的 `coefficient` 留空表示原版，ICE 行还记录不变量、候选数量、轮数和查询数。[自适应 ICE 开发集报告](../benchmarks/code2inv/M3_RESULTS.md) · [自适应 ICE 运行明细](../benchmarks/code2inv/m3_results.csv) · [原子谓词与受限析取评测报告](../benchmarks/code2inv/M1_M2_RESULTS.md) · [先前五方法报告](../benchmarks/code2inv/SPACER_RESULTS.md)

<a id="b1-基准与评测"></a>

## Code2Inv 与合成基准评测

仓库内的 [Code2Inv 与合成程序清单](../benchmarks/b1/) 已包含转换后的整数循环。用 `bash evaluate.sh` 准备环境后，可以离线运行下列目标。没有 GNU Make 的环境可以直接运行表中的 Python 模块，解释器选用 `build/venv/bin/python`。

| 目标 | 等价的模块参数 | 用途 |
| --- | --- | --- |
| `make test` | `-m unittest discover -s tests -v` | 单元与回归测试 |
| `make bench-core` | `-m loopinv.b1 core` | 原 12 个 Code2Inv 程序 |
| `make bench-extended` | `-m loopinv.b1 extended-dev` | 29 个新增开发程序 |
| `make bench-challenge` | `-m loopinv.b1 challenge` | 24 个带参考证明或错误轨迹的人工程序 |
| `make bench-dev` | `-m loopinv.b1 dev` | 依次运行上述三组，八种 ICE 模式和 Spacer |
| `make bench-audit` | `-m loopinv.b1_audit` | 对开发集 CSV 重做换元与不变量核验，另测四子句上限 |
| `make bench-scale REPEAT=5` | `-m loopinv.scale --repeat 5` | 受限析取与自适应 ICE 的 30 组固定反例与端到端实验 |
| `make bench-final` | `-m loopinv.b1 final` | 旧版 ICE 模式评测入口。完整方法与三种基线的正式对照使用 `make bench-generalization` |

默认输出在 `build/b1/<组名>/`。主评测输出逐次结果、等价查询、改写 JSON 和汇总表，计时从导入和换元核验后开始。单次预算 10 秒，最多 128 轮，默认 3 个符号子句，候选常数只取自当前输入。规模实验为覆盖四子句样例把上限设成 4。其 `replay` 阶段只判断样本一致性，`full` 阶段验证循环。命令行增加 `--resume` 可在同一配置下续跑规模实验。

可用 `make bench-dev REPEAT=3` 把多轮结果写入 `build/b1/trial-1/` 等目录，使用 `make bench-audit B1_OUT=build/b1/trial-1` 逐轮复核。自定义虚拟环境时给 Make 传入 `PYTHON=路径/bin/python`。

### 复核归档或重新生成输入

使用归档 CSV 复核主实验不需要下载源文件。重新生成公开集才需要前文固定版本的 Code2Inv 源码。下面的生成命令写入 `build/b1/suites/`，不会覆盖仓库内的冻结划分。

```bash
build/venv/bin/python -m loopinv.b1_audit --results benchmarks/b1/results
build/venv/bin/python -m loopinv.suites --source build/code2inv-upstream
build/venv/bin/python -m loopinv.challenge
```

导入器支持独立出现的 `if (unknown())` 和 `while (unknown())`。前者在每次执行时允许两条路径，后者允许在任意循环头继续或退出，包括执行零轮。旧版 `loopinv.code2inv --count 12` 继续按原筛选条件复现 Core。扩展导入器对没有合适守卫变量的循环优先选择首个变化变量，单变量程序只测原版。每个改写核验入口、继续条件、转移和后置条件，有显式退出条件时再核验该条件。

[Code2Inv 与合成基准评测结果与局限](../benchmarks/b1/RESULTS.md) · [上游导入核验与分组](../benchmarks/b1/selection.json) · [人工程序参考答案](../benchmarks/b1/certificates.json)

<a id="m33-开发集复现"></a>

### 线性谓词合成开发集复现

```bash
make bench-dev B1_OUT=build/m33-dev
make bench-audit B1_OUT=build/m33-dev
build/venv/bin/python -m loopinv.m33_report --results build/m33-dev
build/venv/bin/python -m loopinv.b1_audit --results benchmarks/m33/results --output build/m33-recheck.json
```

前两条命令运行开发集并复核结果，第三条生成跨组对照表，最后一条直接复核归档。每组的 `summary.md` 按同一原版编号和换元系数配对，给出相对 自适应 ICE 的新增证明、丢失证明、耗时差和查询差。[线性拟合对照报告](../benchmarks/m33/RESULTS.md) · [自动生成的逐例对照](../benchmarks/m33/results/comparison.md)

### LaM4Inv 线性基准开发子集

[LaM4Inv 论文](https://chentaolue.github.io/pub-papers/ASE24.pdf#page=10)收录 316 个程序。项目从[上游线性基准](https://github.com/SoftWiser-group/LaM4Inv/tree/a8898c609aed06da139d1a0797cc52c2d2f00d6d/Benchmarks/Linear)的 SyGuS 和 SV-COMP 两组中分别选取 55 和 52 个原版，再生成 408 个等价改写，共 515 个评测输入。正式名称为 **LaM4Inv-Linear-Dev**。为兼容历史归档，清单和 CSV 沿用内部标识 `b2-dev`。

可直接从仓库中的[冻结输入](../benchmarks/b2/b2-dev.json)运行。评测和复核均无需下载上游仓库或配置模型 API。

```bash
make bench-b2
make bench-b2-audit B2_OUT=benchmarks/b2/results
```

第一条命令运行八种 ICE 模式和 Spacer，生成表格、检查等价改写、重新解析并验证所有 ICE 证明。
第二条命令可单独复核归档 CSV。默认评测目录为 `build/b2/results/`，复核统计写入 `build/b2/audit.json`。
每个原版及其改写在同一进程中依次评测，默认最多并行 8 组。资源有限时可用 `make bench-b2 WORKERS=1` 串行运行。
计时预算为每种方法每输入 10 秒，ICE 最多 128 轮，常数仅取自当前输入。

只有重新生成[筛选清单](../benchmarks/b2/selection.json)时才需要 LaM4Inv 源文件。以下命令在新目录中检出固定版本，只读取 C 和 SMT 文件。

```bash
git clone --filter=blob:none --no-checkout https://github.com/SoftWiser-group/LaM4Inv.git build/lam4inv-source
git -C build/lam4inv-source sparse-checkout set --cone Benchmarks/Linear/c Benchmarks/Linear/c_smt2
git -C build/lam4inv-source checkout --detach a8898c609aed06da139d1a0797cc52c2d2f00d6d
build/venv/bin/python -m loopinv.lam4inv --source build/lam4inv-source
diff benchmarks/b2/selection.json build/b2/suites/selection.json
diff benchmarks/b2/b2-dev.json build/b2/suites/b2-dev.json
```

[LaM4Inv 开发子集的筛选规则与对照结果](../benchmarks/b2/RESULTS.md) · [按方法对照](../benchmarks/b2/results/comparison.md) · [逐程序结果](../benchmarks/b2/results/summary.md)

<a id="b22-与-golemice-dt-对照"></a>

### Golem 与 ICE-DT 对照

在 Linux x86-64 或 WSL 中使用上面的 Python 环境。首次运行主实验时，脚本会下载 [Golem 0.10.0](https://github.com/usi-verification-and-security/golem/releases/tag/v0.10.0)，校验压缩包和可执行文件的 SHA-256，安装到 `build/b22/tools/golem`。使用离线发行包时，先运行 `build/venv/bin/python -m loopinv.golem --archive /path/to/golem-x64-linux.tar.bz2`。ICE-DT 使用项目内的论文算法复现版，无额外依赖。

```bash
make bench-b22
make bench-b22-time
```

第一条命令在 LaM4Inv 开发子集上运行原有九种方法、Golem 和 ICE-DT，使用同一批 515 个输入和每项 10 秒预算。第二条命令可选，单独取消 ICE-DT 的 128 轮限制，并将结果追加到对照报告的补充表。两个命令使用相同的 `WORKERS` 设置，默认 8。结果写入 `build/b22/`，也可指定 `B22_OUT`。每个方法的累计秒数是各输入耗时之和。

只复核归档时无需安装 Golem、下载上游基准或重新求解。以下命令检查输入覆盖、预算记录、改写等价性、判定冲突及全部已导出的证明，并在 `build/b22/audit/` 重新生成表格。

```bash
make bench-b22-audit B22_OUT=benchmarks/b22/results
diff benchmarks/b22/results/audit.json build/b22/audit/audit.json
diff benchmarks/b22/results/comparison.md build/b22/audit/comparison.md
```

[Golem、ICE-DT 实验分析和方法说明](../benchmarks/b22/RESULTS.md) · [十一种方法及补充实验](../benchmarks/b22/results/comparison.md) · [证明复核](../benchmarks/b22/results/audit.json)

<a id="m41-分阶段线性合成预算"></a>

### 分阶段线性合成预算

`adaptive-linear` 默认仍使用 完整预算。通过 `--linear-budget` 选择策略，或用 `--linear-limits-ms` 指定一个硬上限或三个递增的毫秒数。线性阶段的时间从短路径检查前开始计算，所有策略共用 `--timeout-ms` 设定的全局时限。

```bash
build/venv/bin/python -m loopinv examples/linear_counter.json --mode adaptive-linear --linear-budget staged
build/venv/bin/python -m loopinv examples/linear_counter.json --mode adaptive-linear --linear-limits-ms 1000 3000 8000
make bench-m41
```

| 策略 | 线性阶段 |
| --- | --- |
| `full` | 沿用全局剩余时间。 |
| `fixed` | 额外限制为 3 秒。 |
| `staged` | 第 1、3 秒后分别在下一轮选择前检查进展，线性阶段最多 8 秒。 |

分阶段策略只统计本次线性合成中已完成的失败验证。若候选通过初始化和归纳保持，随后在退出条件上失败，记为一次归纳候选。第一次检查至少需要一次，第二次至少需要两次。反馈不足 8 次时所需次数各减一。阶段切换保留求解器与反例。提前停止只返回 `UNKNOWN`，不会输出证明。单次运行的 `schedule` 字段记录实际检查时刻、反馈和停机原因。

评测覆盖 Code2Inv-Core、Code2Inv-Extended-Dev、Synthetic-Challenge 和 LaM4Inv-Linear-Dev，每个输入和策略都在新进程内运行。默认最多 8 个进程，可用 `WORKERS=4` 调整。结果默认写入 `build/m41/`。补充实验仍在 1 秒和 3 秒检查进展，之后只受 10 秒总预算约束，可用以下命令重跑。

```bash
build/venv/bin/python -m loopinv examples/linear_counter.json --mode adaptive-linear --linear-limits-ms 1000 3000 10000
make bench-m41 M41_FINAL_MS=10000 M41_OUT=build/m41-open
```

只复核归档可以运行以下命令。将下面的 `benchmarks/m41/results` 换为 `benchmarks/m41/extended` 即可复核补充实验。

```bash
make bench-m41-audit M41_OUT=benchmarks/m41/results
diff benchmarks/m41/results/audit.json build/m41/recheck/audit.json
diff benchmarks/m41/results/comparison.md build/m41/recheck/comparison.md
```

[分阶段预算实验分析](../benchmarks/m41/RESULTS.md) · [配对对照及证明变化](../benchmarks/m41/results/comparison.md) · [逐输入结果](../benchmarks/m41/results/results.csv) · [放宽上限的补充实验](../benchmarks/m41/extended/comparison.md)

<a id="m42-a-复用归纳不变量"></a>

### 复用归纳不变量

在 `adaptive-linear` 下加 `--strengthen` 开启。可单独使用，也可配合分阶段时间检查点。默认关闭，原有模式和预算不变。

```bash
build/venv/bin/python -m loopinv examples/inductive_strengthening.json --mode adaptive-linear --strengthen --linear-limits-ms 1000 3000 10000
```

示例来自 LaM4Inv 的 157 号原版。当线性候选通过入口和保持性检查但在出口失败时，保留整个合取。用 ICE 历史筛选已有谓词，优先补上能排除出口反例的条件。每次最多验证 8 个补强候选，每个输入总计最多 16 个，均计入原来的轮数和时间预算。无法补强或达到局部上限后，原线性求解器带着全部新反例继续搜索。只有完整通过三项验证才能输出 `PROVED`。

JSON 中 `linear.attempts` 是进入补强的次数，`extra_rounds` 是送去验证的补强候选数，`exhausted` 和 `capped` 分别记录池内无解与轮数达限的回退次数。只有最终证明由补强产生时，`strengthened_from` 才会给出最后一次补强前的归纳不变量。`invariant` 保存完整证明。

以下命令在 828 个开发输入上交叉比较完整预算、放宽上限策略与补强开关。每次求解限时 10 秒、最多 128 轮，默认使用 8 个进程。第二条命令只串行复测本轮四组判定存在差异的输入。

```bash
make bench-m42
make bench-m42-repeat
```

在分阶段预算下，可加 `--progress-per-fit`，使每次线性拟合和由它产生的一系列补强最多贡献一次归纳进展。所有失败验证仍计入 `feedback`，反例也全部交回 ICE。以下命令分别运行单例和三组同预算对照。

```bash
build/venv/bin/python -m loopinv examples/inductive_strengthening.json --mode adaptive-linear --strengthen --progress-per-fit --linear-limits-ms 1000 3000 10000
make bench-m42-progress
```

复核已归档的结果可运行以下命令。复核过程会重新生成并验证等价改写，检查每份证明的三个验证条件，并核验补强前的合取确实已满足归纳性且仍有出口反例。

```bash
make bench-m42-audit M42_OUT=benchmarks/m42/results
make bench-m42-repeat-audit M42_OUT=benchmarks/m42/results M42_REPEAT=benchmarks/m42/serial
make bench-m42-audit M42_OUT=benchmarks/m42/progress
```

[归纳不变量加强实验分析](../benchmarks/m42/RESULTS.md) · [四组对照](../benchmarks/m42/results/comparison.md) · [逐输入记录](../benchmarks/m42/results/results.csv) · [串行复测](../benchmarks/m42/serial/comparison.md) · [进展计数对照](../benchmarks/m42/progress/comparison.md)

<a id="m42-b-和-m42-c-线性模板选择"></a>

### 线性模板选择

`--mode adaptive-linear` 下可通过 `--linear-templates` 选择策略。默认 `plain` 保留原搜索，以下示例都启用 归纳不变量加强和按拟合计进展的分阶段预算。

| 参数值 | 优先尝试的模板 |
| --- | --- |
| `sparse`（B） | 用 ICE 蕴含边传播正负样本，根据样本区分能力和变量变化选择至多 2 个变量，再尝试至多 3 个变量。 |
| `directions`（C） | 在全局或分支内提取转移差分。等式优先保持表达式不变，不等式优先保持表达式不增。 |
| `both`（B+C） | 在同一次系数求解中同时施加上述两类偏好。 |

每个输入最多尝试 6 次带偏好的拟合，每次最多 100 毫秒，计入原有总预算。局部约束在查询结束时撤销。所有新反例进入同一份历史，正式证明始终需要通过三个验证条件。

可另外开启 `--derived-offsets`。在每个分支各有一个等式的阶段，允许把分支内正样本或预测的分支交界点代入线性表达式，得到超出原常数界的截距。系数界不变，预测点仅用于生成候选。该选项会扩大模板范围，实验将它与 B、C 分开对照。

```bash
build/venv/bin/python -m loopinv examples/linear_counter.json --mode adaptive-linear --strengthen --progress-per-fit --linear-limits-ms 1000 3000 10000 --linear-templates both
build/venv/bin/python -m loopinv examples/phase_counter.json --mode adaptive-linear --strengthen --progress-per-fit --linear-limits-ms 1000 3000 10000 --linear-templates both --derived-offsets
```

JSON 的 `linear` 字段给出模板尝试、成功拟合、局部超时次数以及最近一次分析的变量和方向。拟合成功只表示符合现有反例，证明以顶层 `status` 和 `invariant` 为准。

```bash
make test
make bench-m42bc
make bench-m42bc-scale
make bench-m42bc-repeat
```

前两项评测默认各用 8 个进程，可用 `WORKERS` 调整。开发集覆盖 828 个输入。Scalability 包含原 30 组固定样本重放和完整求解，以及 30 个变量数扩展样例。最后一条命令从本轮开发结果选出在同一常数策略内判定不一致的输入，串行复测。结果写入 `build/m42bc/{dev,scale,serial}`。

仅复核已归档的数据和证明，使用以下命令。

```bash
make bench-m42bc-audit M42BC_OUT=benchmarks/m42bc
```

[实验分析](../benchmarks/m42bc/RESULTS.md) · [开发集对照](../benchmarks/m42bc/dev/comparison.md) · [Scalability](../benchmarks/m42bc/scale/comparison.md) · [差异输入复测](../benchmarks/m42bc/serial/comparison.md)

<a id="m43-根据反例切换搜索阶段"></a>

### LoopInv (Adaptive Search) 自适应搜索

用下面的命令在 线性模板联合配置 `ABC+offset` 上同时开启两项策略。

```bash
build/venv/bin/python -m loopinv examples/linear_counter.json \
  --mode adaptive-linear --strengthen --progress-per-fit \
  --linear-limits-ms 1000 3000 10000 --linear-templates both \
  --derived-offsets --stage-policy adaptive
```

`--stage-policy` 控制进入线性合成前的搜索。默认的 `sequential` 保持原有行为。其余选项需要 `--mode adaptive-linear`。

| 策略 | 行为 |
| --- | --- |
| `sequential` | 依次尝试合取、逐个增加析取槽、线性合成。 |
| `compact` | 最近 8 轮有至少 6 次同类反例时，短暂尝试由紧边界构成的小候选池。失败后带着全部反例返回原搜索。 |
| `skip` | 当前选解无解后，检查允许任意多个入口与出口析取时能否满足历史样本。仍无解才提前进入线性合成。 |
| `adaptive` | 同时开启上述两项策略。 |

开启策略后，JSON 的 `linear.routing` 记录触发原因、试探候选数、回退原因、跳过的析取层数及事件序列。所有候选共享总时限和轮数，只有三个验证条件全部通过才输出 `PROVED`。

```bash
make bench-m43
make bench-m43-scale
make bench-m43-repeat
make bench-m43-scale-repeat
```

前两条命令分别跑开发集与 Scalability，默认 `WORKERS=8`。后两条命令分别选取前两组实验中四个策略判定不一致的输入，用单进程复测。结果写入 `build/m43/`。要独立核验归档的换元、不变量及统计并重新生成表格，运行以下命令。

```bash
make bench-m43-audit M43_OUT=benchmarks/m43
```

[自适应搜索实验分析](../benchmarks/m43/RESULTS.md) · [开发集](../benchmarks/m43/dev/comparison.md) · [Scalability](../benchmarks/m43/scale/comparison.md) · [开发集复测](../benchmarks/m43/serial/comparison.md) · [Scalability 复测](../benchmarks/m43/scale-serial/comparison.md)

<a id="m44-性质引导的候选生成"></a>

### LoopInv (Property Guidance) 性质引导

设 `P` 是 JSON 的 `pre`，`Q` 是 `post`。`exit` 只控制何时退出。性质引导方法在构造普通谓词池前直接验证完整的布尔公式，保留原式中的合取、析取与否定。每个公式占一轮，和后续 ICE 共用总时限。只有初始化、归纳保持、退出安全性全部通过才返回 `PROVED`。常规析取槽上限只约束后续 ICE 的符号搜索。

**主要内部对照为 LoopInv (Property Guidance)，对应 `both-fresh`。** 先验证 Q 和 P ∨ Q。若两者都失败，ICE 从空样本开始，随后正常学习验证器返回的反例。对照和新方法共享每个输入的 10 秒、128 轮预算，各自在同轮重跑。基础配置沿用 `adaptive` 与 `ABC+offset`。以下命令可在仓库根目录复现该配置。

```bash
build/venv/bin/python -m loopinv examples/linear_counter.json \
  --mode adaptive-linear --strengthen --progress-per-fit \
  --linear-limits-ms 1000 3000 10000 --linear-templates both \
  --derived-offsets --stage-policy adaptive --property-candidates both-fresh \
  --timeout-ms 10000 --max-rounds 128
```

| `--property-candidates` | 启动时验证 | 回退到 ICE 时的行为 |
| --- | --- | --- |
| `off` | 跳过 | 默认选项，保留原来的搜索 |
| `post` | Q | 加入失败样本 |
| `both-fresh` | Q，随后 P ∨ Q | 从空样本开始，隔离候选公式本身的收益 |
| `both` | Q，随后 P ∨ Q | 去重后加入全部失败样本 |
| `selective` | Q，随后仅在已有反例无法排除时尝试 P ∨ Q | 加入正例、负例和前态满足 P 的蕴含边 |

启用后，输出的 `properties` 包含尝试顺序、失败状态、直接命中的公式、加入 ICE 的样本数、耗时与查询数。直接命中时不创建线性学习器，仍可通过 `--proof-dir` 导出三个 SMT-LIB 查询。

```bash
make bench-m44 bench-m44-scale
make bench-m44-repeat bench-m44-scale-repeat
make bench-m44 bench-m44-scale M44_FLAGS=--followup
make bench-m44-repeat bench-m44-scale-repeat M44_FLAGS=--followup
```

性质引导实验以 LoopInv (Adaptive Search) 为基线，对比 `post`、`both-fresh` 和 `both`。归档表格中标为“M4.4”的一列对应全量复用 `both`，后续主要对照请取 `both-fresh` 列。补充实验重新运行 LoopInv (Adaptive Search)、`both-fresh` 和 `selective`。默认使用 8 个进程，差异复测逐项串行执行。没有判定分歧时自动跳过复测。结果分别位于 `build/m44/` 和 `build/m44/followup/`。

仅核验归档数据并重建表格，可运行以下命令。

```bash
make bench-m44-audit M44_OUT=benchmarks/m44
make bench-m44-audit M44_OUT=benchmarks/m44 M44_FLAGS=--followup
```

[性质引导实验分析](../benchmarks/m44/RESULTS.md) · [开发集](../benchmarks/m44/dev/comparison.md) · [Scalability](../benchmarks/m44/scale/comparison.md) · [差异复测](../benchmarks/m44/serial/comparison.md) · [选择性复用](../benchmarks/m44/followup/dev/comparison.md)

<a id="m51-和-m52-a-同余不变量"></a>

### LoopInv (Global Congruences) 全局同余

在 LoopInv (Property Guidance) 的 `both-fresh` 配置上增加 `--modular gcd`，复现 [周期计数器](../examples/modular_counter.json) 的证明。

```bash
build/venv/bin/python -m loopinv examples/modular_counter.json \
  --mode adaptive-linear --strengthen --progress-per-fit \
  --linear-limits-ms 1000 3000 10000 --linear-templates both \
  --derived-offsets --stage-policy adaptive --property-candidates both-fresh \
  --timeout-ms 10000 --max-rounds 128 --modular gcd \
  --proof-dir build/m5/proof
```

本例得到 `b <= 4 and i - b <= 35 and (i - b) % 5 == 1`。其中模数 5 和余数 1 由算法推断。与线性证明一样，导出的三个 SMT-LIB 查询均须为 `unsat`。这一模式无需输入取模条件。带取模分支的输入另见[周期仿射不变量](#周期仿射不变量)。

| `--modular` | 行为 |
| --- | --- |
| `off` | 默认关闭，保留原有搜索 |
| `parity` | 固定模数对照，只尝试模 2 |
| `gcd` | 从正例差分和更新量的最大公约数中发现模数，保留合数 |
| `gcd-screened` | 补充实验，进一步检查常量步长和入口条件以减少候选 |

后三项适用于 `adaptive-linear`。普通合取无法满足已有 ICE 样本时，至多扩充一次，最多检查 128 个方向，模数为 2 到 32，最多加入 32 个全局同余谓词。扩充后重放已有样本。输出中的 `linear.modular` 记录正例数、方向、两个 GCD、模数、余数及发现开销，`candidate_counts.modular` 记录加入的数量。若前置性质验证已成功则跳过学习器。

以下命令核验 Synthetic-Modular 的 30 个原版，运行开发集和专项集，并对判定有差异的输入做单进程复测。主实验比较 `both-fresh`、`parity` 和 `gcd`。补充实验用 `gcd-screened` 替换 `parity`，重新运行另外两组。

```bash
make modular-manifest
make bench-m5 bench-m5-modular
make bench-m5-repeat bench-m5-modular-repeat
make bench-m5 bench-m5-modular M5_FLAGS=--followup
make bench-m5-repeat bench-m5-modular-repeat M5_FLAGS=--followup
```

每个输入和方法限 10 秒、128 轮。结果写入 `build/m5/` 和 `build/m5/followup/`。只复核仓库中的归档并重建表格时运行下面两条命令，输出位于 `build/m5/recheck/`。

```bash
make bench-m5-audit M5_OUT=benchmarks/m5
make bench-m5-audit M5_OUT=benchmarks/m5 M5_FLAGS=--followup
```

[全局同余实验分析](../benchmarks/m5/RESULTS.md) · [开发集](../benchmarks/m5/dev/comparison.md) · [Synthetic-Modular](../benchmarks/m5/modular/comparison.md) · [开发集复测](../benchmarks/m5/serial/comparison.md) · [专项复测](../benchmarks/m5/modular-serial/comparison.md) · [候选筛选实验](../benchmarks/m5/followup/dev/comparison.md)

<a id="m53-条件同余不变量"></a>

### LoopInv (Conditional Congruences) 条件同余

在 LoopInv (Property Guidance) 的 `both-fresh` 配置下，使用 `--modular gcd-phase`。仅当全局 GCD 谓词仍不能拟合 ICE 样本时，才尝试一次条件同余扩充。

```bash
build/venv/bin/python -m loopinv examples/phase_modular_counter.json \
  --mode adaptive-linear --strengthen --progress-per-fit \
  --linear-limits-ms 1000 3000 10000 --linear-templates both \
  --derived-offsets --stage-policy adaptive --property-candidates both-fresh \
  --timeout-ms 10000 --max-rounds 128 --modular gcd-phase \
  --proof-dir build/m5/phase/proof
```

[样例](../examples/phase_modular_counter.json)在 x 小于 17 时每轮加 1，之后每轮加 5。证明为 `x <= 132 and (x <= 16 or (x) % 5 == 2)`。第二阶段内部的转移给出模数 5，跨界转移的目标值 17 给出余数 2。跨界猜测不作为已知正例。每个条件谓词先通过初始化与全分支保持性检查，最终合取仍须通过三个验证条件。

实现从分支比较及其否定中最多取 8 个区域，提议至多 16 个条件谓词。固定不变的模式标志和无法覆盖已有 ICE 样本的候选集合会被跳过。选中的条件同余与线性析取共用 `--max-disjunctions` 限额。输出的 `linear.modular.phase` 记录区域数、样本筛选、推断依据和生成开销。

```bash
make bench-m5-modular bench-m5 M5_FLAGS=--phase
make bench-m5-modular-repeat bench-m5-repeat M5_FLAGS=--phase
make bench-m5-audit M5_OUT=benchmarks/m5 M5_FLAGS=--phase
```

前两条命令同轮比较 `both-fresh`、`gcd` 和 `gcd-phase`，并对判定差异串行复测，结果写入 `build/m5/phase/`。最后一条独立复查仓库归档，重建表格至 `build/m5/recheck/phase/`。

[条件同余实验分析](../benchmarks/m5/phase/RESULTS.md) · [开发集](../benchmarks/m5/phase/dev/comparison.md) · [Synthetic-Modular](../benchmarks/m5/phase/modular/comparison.md) · [开发集复测](../benchmarks/m5/phase/serial/comparison.md) · [专项复测](../benchmarks/m5/phase/modular-serial/comparison.md)

<a id="m61-多变量线性方向与-m62-分支辅助不变量"></a>

### LoopInv (Affine Relations) 仿射关系

在 LoopInv (Conditional Congruences) 上增加 `--affine both` 即可启用联合搜索。下例会生成三份 SMT-LIB 查询，并在 JSON 输出中给出精简证明和被排除的分支。

```bash
build/venv/bin/python -m loopinv examples/affine_hidden_branch.json \
  --mode adaptive-linear --strengthen --progress-per-fit \
  --linear-limits-ms 1000 3000 10000 --linear-templates both \
  --derived-offsets --stage-policy adaptive --property-candidates both-fresh \
  --timeout-ms 10000 --max-rounds 128 --modular gcd-phase \
  --affine both --proof-dir build/m6/hidden_branch-proof
```

| `--affine` | 在 `adaptive-linear` 中的行为 |
| --- | --- |
| `off` | 默认值，保留原有搜索 |
| `directions` | LoopInv (Conserved Equalities)，从所有分支的仿射赋值提取同时守恒的二元、三元线性形式 |
| `branches` | LoopInv (Branch Bounds)，在各分支内提取二元方向，用 ICE 正例确定上下界，再联合筛选 |
| `both` | LoopInv (Affine Relations)，同时尝试上面两组候选 |

[换元示例](../examples/affine_shear.json)和[分支示例](../examples/affine_hidden_branch.json)分别改编自 LaM4Inv 开发子集的 186、187。把上面命令的文件名改为 `examples/affine_shear.json` 并设 `--affine directions`，即可单独验证三变量等式 `s - 3*x - z == 0` 的生成。

在进入符号系数搜索前，若最近 12 条 ICE 样本中有至少 3 条保持性反例，且已有正负例，求解器可尝试一次临时合取搜索。最多试 16 轮，使用原有总时限和轮数上限。每次仍验证所有分支，失败的反例也会交给原学习器。这里的方向由更新表达式精确计算，`--coefficient-bound` 只约束原有的符号系数拟合。

输出的 `linear.affine` 记录候选来源、反例与每轮合取大小。若新搜索直接获证，指定 `--proof-dir` 后还会进行离线复核。`affine_explanation.blocked` 的分支编号从 1 开始，`matching_edges` 是历史中匹配该分支的转移条数。`compact` 是经删项和复验的精简证明。三份 SMT-LIB 文件对应原始证明。离线检查与精简均在合成计时结束后进行。

```bash
make bench-m6 bench-m6-modular bench-m6-scale
make bench-m6-repeat bench-m6-modular-repeat bench-m6-scale-repeat
make bench-m6-audit M6_OUT=benchmarks/m6
```

前两行将五组方法的主实验和差异复测写入 `build/m6/`。第三行可单独运行，读取仓库归档，复核原始证明、反例和精简证明，重建表格至 `build/m6/recheck/`。若主实验没有判定差异，则跳过对应的复测。

[仿射关系实验分析](../benchmarks/m6/RESULTS.md) · [开发集](../benchmarks/m6/dev/comparison.md) · [Synthetic-Modular](../benchmarks/m6/modular/comparison.md) · [Scalability](../benchmarks/m6/scale/comparison.md) · [开发集复测](../benchmarks/m6/serial/comparison.md) · [专项复测](../benchmarks/m6/modular-serial/comparison.md)

<a id="m63-分支条件等式"></a>

### LoopInv 完整方法与分支条件等式

在 LoopInv (Affine Relations) 的配置上加 `--phase-equalities`，即可运行完整的 LoopInv。下例使用交替递增的两个计数器，计步变量已经改写成 `s = n + 3*b`。

```bash
build/venv/bin/python -m loopinv examples/phase_alternating.json \
  --mode adaptive-linear --strengthen --progress-per-fit \
  --linear-limits-ms 1000 3000 10000 --linear-templates both \
  --derived-offsets --stage-policy adaptive --property-candidates both-fresh \
  --timeout-ms 10000 --max-rounds 128 --modular gcd-phase \
  --affine both --phase-equalities --proof-dir build/m63/proof
```

预期结果为 `PROVED`。下列等式由样本提出，最终与计步界、标志位范围和奇偶关系一起通过 Z3 核验。

| 分支条件 | 提议的等式 |
| --- | --- |
| `b == 1` | `i - j == 0` |
| `b != 1` | `i - j == 1` |

在普通合取首次无法拟合当前反例时，学习器按分支比较划分正例，复用已有的短执行前缀。对性质和分支中的线性表达式，若某个区域的投影为常数且全局不恒定，就尝试对应的条件等式。守卫方向使用已有界。最多考察 12 个分支比较、16 个方向，使用原有的 `--max-disjunctions` 名额。临时搜索最多 12 轮，计入合成总预算。失败后保留反例，继续原搜索。

`linear.phase_equalities` 记录候选、正例前缀、ICE 反例和合取大小。用 `--proof-dir` 导出原始证明的三个 SMT-LIB 查询。新搜索直接获证时，输出的 `affine_explanation.compact` 给出经过独立复验的精简证明。

```bash
make bench-m63 bench-m63-modular bench-m63-scale
make bench-m63-parallel bench-m63-serial
make bench-m63-audit M63_OUT=benchmarks/m63
```

前两行分别运行三组对照和两组稳定性复测，写入 `build/m63/`。并行复测默认 8 个进程，覆盖 20 个版本。串行复测覆盖 6 个重点输入。每组对 LoopInv (Affine Relations) 与 LoopInv 各重复 5 次。最后一行可单独运行，读取归档，在 `build/m63/recheck/` 重建核验记录、短错误路径和表格。开发集的短路径检查在合成结束后进行，保留原始 `UNKNOWN` 与数据集标签。

[分支条件等式实验分析](../benchmarks/m63/RESULTS.md) · [开发集](../benchmarks/m63/dev/comparison.md) · [串行复测](../benchmarks/m63/serial/comparison.md) · [并行复测](../benchmarks/m63/parallel/comparison.md) · [专项集](../benchmarks/m63/modular/comparison.md) · [规模实验](../benchmarks/m63/scale/comparison.md)

## 添加输入

可以从 [sheared_counter.json](../examples/sheared_counter.json) 或 [多分支样例](../examples/branching_counter.json) 复制一份 JSON 并修改。

| 字段 | 含义 |
| --- | --- |
| `variables` | 数学整数状态变量的列表。 |
| `pre` | 第一次到达循环头时的条件，包含初始化结果。 |
| `guard` | 继续执行循环的条件。 |
| `exit` | 可选的退出条件。省略时取 `not guard`。与 `guard` 同时成立时允许继续或退出。 |
| `branches` | 循环体分支。每一项包含 `updates` 和可选的 `when`。省略 `when` 时使用 `True`。 |
| `post` | 退出时要检查的断言。 |

更新表达式读取同一轮的旧状态，省略的变量保持原值。多个分支同时启用时，验证覆盖所有这些转移。表达式支持整数加减、常数乘法、比较以及 `and`、`or`、`not`。更新等式和守卫边界生成适用于各分支具有固定增量的循环。

仅分支的 `when` 额外允许在比较的一侧或两侧使用 `仿射式 % m`，其中 `m` 是至少为 2 的整数字面量，例如 `(x - y) % 3 == 1`。求解器保留完整分支语义，普通线性提示跳过含取模的分支条件。周期候选生成支持的模数上限为 16。

只运行单元测试可以使用：

```bash
build/venv/bin/python -m unittest discover -s tests -v
```
