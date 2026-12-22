# LoopInv

**[打开课程报告（PDF，11 页）](LoopInv.pdf)** · [下载 LaTeX 源码包](output/pdf/LoopInv-LaTeX.zip) · [查看实验总表](report/overall.csv) · [复现实验与编译论文](report/README.md)

**[打开答辩幻灯片（PDF，28 页）](LoopInv-Defense.pdf)** · [逐页讲稿](output/pdf/LoopInv-Script.pdf) · [下载答辩 LaTeX 源码包](output/pdf/LoopInv-Defense-TeX.zip)

LoopInv 接受整数循环 JSON 和线性 Horn 子句 SMT-LIB 文件，输出安全证明、错误路径或未决结果。只想试用时，按下面的步骤运行两个小样例即可，无需下载竞赛数据或安装外部求解器。

## 快速运行

请在 Linux 或 WSL 的 Bash 中克隆仓库，使用 Python 3.11 或更高版本，需有 `venv` 和 `pip`。在线安装需要访问 PyPI 或镜像，也可以使用下方的离线步骤。已克隆仓库时，从项目根目录执行第三行起的命令。

```bash
git clone https://github.com/UltiMadow/sa-project.git
cd sa-project
python3 -m venv build/venv
source build/venv/bin/activate
python -m pip install -r requirements.txt
```

[依赖文件](requirements.txt) 固定了 Z3 4.15.4.0 和 pycparser 2.23。重新打开终端后，在仓库根目录运行 `source build/venv/bin/activate`。

<details>
<summary>创建虚拟环境失败或无法访问 PyPI 时如何安装</summary>

- 如果出现 `ensurepip is not available`，在 Ubuntu 或 Debian 上先安装与解释器匹配的 `python3-venv`，或切换到带有 `venv` 和 `ensurepip` 的 Python，再重新创建环境。正式实验使用 Python 3.13.12。
- 如果评测机无法联网，先在系统、架构和 Python 版本相同的联网机器上执行第一条命令，把生成的 `wheels/` 复制到评测机的仓库根目录，再在已激活的虚拟环境里执行第二条命令。

```sh
python -m pip download --only-binary=:all: -r requirements.txt -d wheels
python -m pip install --no-index --find-links wheels -r requirements.txt
```

</details>

### 证明一个安全循环

```bash
python -m loopinv.verify examples/linear_counter.json --method context-steady
```

输出是 JSON。检查 `status` 是否为 `PROVED`，并在 `invariant` 中查找 `2*i - y <= 0`。可以打开 [linear_counter.json](examples/linear_counter.json) 查看初值、分支更新和断言。

### 找到并重放一条错误路径

```bash
python -m loopinv.verify examples/mixed_flag_unsafe.smt2 \
  --method context-steady --trace-out build/demo-trace.json
python -m loopinv.verify examples/mixed_flag_unsafe.smt2 \
  --check-trace build/demo-trace.json
```

两次都应输出 `VIOLATED`，路径深度为 3。第二条命令使用相同的[输入文件](examples/mixed_flag_unsafe.smt2)核验已保存的轨迹。若输出 `UNKNOWN`，表示当前配置和预算没有得到确定结论，可查看 `reason`。

## 选择版本和命令

**运行论文主配置时请显式传入 `--method context-steady`。** `--method` 在当前代码内选择配置，Git 标签固定整份代码。`main` 包含冻结后的实验选项，严格复现请使用冻结快照。

| 需要运行的版本 | Git 版本或命令参数 | 适用场景 |
| --- | --- | --- |
| 论文主版 M14.5 | [`m14.5-frozen`](https://github.com/UltiMadow/sa-project/tree/m14.5-frozen) · `a3b65f1` | 配合 `--method context-steady` 复现论文 |
| 开发版 | `main` | 运行全部示例及调度对照 `context-probe`、`context-paced`、`context-handoff` |
| 早期冻结版 | [`m6.3-frozen`](https://github.com/UltiMadow/sa-project/tree/m6.3-frozen)、[`m8.4-frozen`](https://github.com/UltiMadow/sa-project/tree/m8.4-frozen) | 查阅早期循环证明、证明与证伪联合评测 |
| 正式五方法评测驱动 | [`f2.1-driver-frozen`](https://github.com/UltiMadow/sa-project/tree/f2.1-driver-frozen) · `70c3b86` | 固定原评测驱动。后续三种外部基线使用[单独入口](report/extra_baselines.py) |

在完整 Git 克隆中，运行 `python -m evaluation.chc_freeze --smoke` 可检查主版摘要并运行一对安全和错误样例。缺少标签时先执行 `git fetch origin --tags`。[按冻结代码运行论文示例](report/README.md#复核第四五章的例子)给出了无需切换工作分支的命令。

### 更换输入或策略

```bash
python -m loopinv.verify examples/relational_safe.smt2 --method context-steady --timeout-ms 10000
python -m loopinv.verify examples/mixed_flag_unsafe.smt2 --method bmc --max-depth 100
python -m loopinv examples/linear_counter.json --mode adaptive-linear --proof-dir build/proof/linear
```

- **通用入口** `python -m loopinv.verify 文件 --method 配置名` 接受 JSON 和支持的 `.smt2`。省略 `--method` 时默认使用 `recover`。`proof` 只尝试证明，`bmc` 只在给定深度内找错。默认超时为 10,000 毫秒，独立 BMC 默认深度为 100。
- **论文消融** 将 `--method` 换为 `quadratic-chc`、`sampled-hull`、`early-hull`、`context-flow`、`context-split`、`context-axis` 或 `context-affine`。参见[配置与差异](report/variants.csv)。
- **教学入口** `python -m loopinv 文件.json --mode 模式名` 支持 `fixed`、`updates`、`guard`（默认）、`guard-branch`、`syntax`、`disjunctive`、`adaptive` 和 `adaptive-linear`。证明成功后，`--proof-dir` 指定的目录会保存三个 SMT-LIB 验证查询。
- **自定义输入** 可以复制[多分支 JSON](examples/branching_counter.json) 或 [SMT-LIB 样例](examples/relational_safe.smt2)。参阅 [JSON 字段说明](docs/experiment-history.md#添加输入)，或在相应命令后加 `--help` 查看选项。

## 测试与复核

| 目的 | 从仓库根目录运行 |
| --- | --- |
| 一键安装、测试并演示 | `bash evaluate.sh` |
| 只跑项目单元测试 | `python -m unittest discover -s tests -v` |
| 只跑论文统计和基线归档测试 | `python -m unittest report.test_pooled report.test_external` |

`evaluate.sh` 自动创建或复用 `build/venv`，将示例查询写入 `build/proof/sheared_counter/`。可用 `SA_PYTHON` 和 `SA_VENV_DIR` 指定解释器和环境目录。该脚本不会启动完整竞赛评测。

### 离线复算论文表格

在仓库根目录运行下面的命令即可核对已封存的记录，重建 `report/` 中的 CSV 和 `data.tex`。只需要 Python 3.11+ 标准库，无需重新求解。

```bash
python3 report/external_records.py
python3 report/make_data.py
```

- [八配置总表](report/overall.csv)和[逐题结果](report/coverage.csv)覆盖 1,151 个输入。主对照包括 LoopInv、Z3 Spacer、Golem Spacer、Eldarica、ICE-DT、LoAT、Golem Portfolio 和 MuCyc。
- [全部 16 项配置](report/scores.csv)另含七项内部消融与独立 BMC。查看[实验分析](report/analysis.md)、[消融补测归档](report/supplement/)和[三种新增基线归档](report/external/)。

### 重新运行外部基线

完整实验使用固定环境、8 个执行槽和独立工具缓存。重跑前请检查 [Python 与工具版本](docs/chc26-review/freeze.json)和[驱动环境要求](docs/chc26-review/driver.md)。普通示例和离线复算可跳过本节。

1. 在已安装依赖的仓库中执行 `make chc26-fetch WORKERS=4` 获取[固定输入](docs/experiment-history.md#chc-comp-2026-的-lia-lin-静态分析)，再执行 `make chc26-strong-setup` 准备 Golem 和 Eldarica。
2. 原五种配置参见[正式评测与时钟核验](docs/experiment-history.md#正式评测驱动与时钟核验)。追加消融参见[补测与证据重放](report/README.md#补测与证据重放)。
3. LoAT、Golem Portfolio 和 MuCyc 需要 WSL2、systemd 用户会话、cgroup v2 和主机时钟接口。按[安装、预检、运行及复核命令](report/README.md#loatgolem-portfolio-与-mucyc)操作。仓库保留脚本、工具校验值和结果，外部二进制文件需另行获取。

## 仓库导航

| 路径 | 内容 |
| --- | --- |
| [loopinv/](loopinv/) · [examples/](examples/) · [tests/](tests/) | 求解器、输入样例和测试 |
| [evaluation/](evaluation/) · [benchmarks/](benchmarks/) | 评测驱动、基准清单和历史结果 |
| [report/](report/) · [output/pdf/](output/pdf/) | 论文源码、复算脚本、归档数据和编译产物 |
| [历史实验指南](docs/experiment-history.md) · [竞赛成绩核对](output/chc-comp-review/) | 历次版本的命令和独立的竞赛结果对照 |

<details>
<summary>按旧版章节名查找复现命令</summary>

- <a name="证明与证伪调度"></a>[证明与证伪调度](docs/experiment-history.md#证明与证伪调度)
- <a name="分段仿射不变量"></a>[分段仿射不变量](docs/experiment-history.md#分段仿射不变量)
- <a name="周期仿射不变量"></a>[周期仿射不变量](docs/experiment-history.md#周期仿射不变量)
- <a name="步长与跨界分析"></a>[步长与跨界分析](docs/experiment-history.md#步长与跨界分析)
- <a name="二次轨迹与反馈边界"></a>[二次轨迹与反馈边界](docs/experiment-history.md#二次轨迹与反馈边界)
- <a name="多阶段循环与深层错误评测"></a>[多阶段循环与深层错误评测](docs/experiment-history.md#多阶段循环与深层错误评测)
- <a name="chc-comp-2026-的-lia-lin-静态分析"></a>[CHC-COMP 2026 的 LIA-Lin 静态分析](docs/experiment-history.md#chc-comp-2026-的-lia-lin-静态分析)
- <a name="chc-comp-开发集基线"></a>[CHC-COMP 开发集基线](docs/experiment-history.md#chc-comp-开发集基线)
- <a name="ice-dt-证明差集诊断"></a>[ICE-DT 证明差集诊断](docs/experiment-history.md#ice-dt-证明差集诊断)
- <a name="独立性质验证与分层候选生成"></a>[独立性质验证与分层候选生成](docs/experiment-history.md#独立性质验证与分层候选生成)
- <a name="按规模选择候选池与前置-bmc"></a>[按规模选择候选池与前置 BMC](docs/experiment-history.md#按规模选择候选池与前置-bmc)
- <a name="强基线与固定失败集诊断"></a>[强基线与固定失败集诊断](docs/experiment-history.md#强基线与固定失败集诊断)
- <a name="抽象反例来源和路径可行性"></a>[抽象反例来源和路径可行性](docs/experiment-history.md#抽象反例来源和路径可行性)
- <a name="深层反例搜索与前缀复用deep-chc"></a>[深层反例搜索与前缀复用（deep-chc）](docs/experiment-history.md#深层反例搜索与前缀复用deep-chc)
- <a name="正式评测驱动与时钟核验"></a>[正式评测驱动与时钟核验](docs/experiment-history.md#正式评测驱动与时钟核验)
- <a name="正式开发集消融与基线比较"></a>[正式开发集消融与基线比较](docs/experiment-history.md#正式开发集消融与基线比较)
- <a name="完整方法与泛化评测"></a>[完整方法与泛化评测](docs/experiment-history.md#完整方法与泛化评测)
- <a name="m1m2-与-spacer-对照"></a>[原子谓词、受限析取与 Z3 Spacer](docs/experiment-history.md#原子谓词受限析取与-z3-spacer)
- <a name="m3-开发集对照"></a>[自适应 ICE 开发集对照](docs/experiment-history.md#自适应-ice-开发集对照)
- <a name="b1-基准与评测"></a>[Code2Inv 与合成基准评测](docs/experiment-history.md#code2inv-与合成基准评测)
- <a name="m33-开发集复现"></a>[线性谓词合成开发集复现](docs/experiment-history.md#线性谓词合成开发集复现)
- <a name="m43-根据反例切换搜索阶段"></a>[LoopInv (Adaptive Search) 自适应搜索](docs/experiment-history.md#loopinv-adaptive-search-自适应搜索)
- <a name="m44-性质引导的候选生成"></a>[LoopInv (Property Guidance) 性质引导](docs/experiment-history.md#loopinv-property-guidance-性质引导)
- <a name="m51-和-m52-a-同余不变量"></a>[LoopInv (Global Congruences) 全局同余](docs/experiment-history.md#loopinv-global-congruences-全局同余)
- <a name="m53-条件同余不变量"></a>[LoopInv (Conditional Congruences) 条件同余](docs/experiment-history.md#loopinv-conditional-congruences-条件同余)
- <a name="m61-多变量线性方向与-m62-分支辅助不变量"></a>[LoopInv (Affine Relations) 仿射关系](docs/experiment-history.md#loopinv-affine-relations-仿射关系)
- <a name="m63-分支条件等式"></a>[LoopInv 完整方法与分支条件等式](docs/experiment-history.md#loopinv-完整方法与分支条件等式)

</details>
