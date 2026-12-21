# LoopInv 软件分析课程报告

主文件为 `LoopInv.tex`，采用 UTF-8、A4、XeLaTeX 和 BibTeX。排版采用通用的中文双栏会议论文格式，使用黑白线图与三线表，未套用特定会议的投稿模板。学校、姓名和学号尚未填写，若需署名，请在主文件中将 `\newcommand{\StudentInfo}{}` 的第二对花括号改为个人信息。

[八配置结果与详细分析](analysis.md) 解释覆盖变化、独有解、资源开销与敏感性。

## 从源码编译

解压后进入包含 `LoopInv.tex` 的目录。使用 TeX Live 2025 完整安装，所需的 ctex、Fandol 中文字体、TeX Gyre Termes、TikZ 等均随发行版提供。也可以把压缩包上传至 Overleaf，设主文件为 `LoopInv.tex`，编译器选 XeLaTeX。压缩包已经包含 `data.tex`，排版不需要 Python、项目仓库、图片下载或外部求解器。

```shell
xelatex -no-pdf -no-shell-escape -halt-on-error LoopInv.tex
bibtex LoopInv
xelatex -no-pdf -no-shell-escape -halt-on-error LoopInv.tex
xelatex -no-pdf -no-shell-escape -halt-on-error LoopInv.tex
xdvipdfmx -o LoopInv.pdf LoopInv.xdv
```

- `method.tex` 包含引言、问题定义和求解框架，并载入两章算法。
- `proof.tex` 为第四章，说明 ICE、分支上界、线性合成、位置解释、分区学习及冲突精化。
- `refutation.tex` 为第五章，说明增量 BMC、反例图、端点配对、路径补全、加速证书及调度。
- `results.tex` 包含第 6 和第 7 节的实验与讨论。`ablation.tex` 包含消融结果表、逐项机制说明、实例与证书分析。
- `appendix.tex` 在附录 A 说明消融策略的触发条件，附录 B 说明新增基线与异常处理，附录 C 列出 16 项配置和复现命令。
- `figures.tex` 定义 TikZ 矢量图，`references.bib` 存放原始文献和基准链接。

## 复核第四、五章的例子

在项目仓库根目录运行。以下 Bash 命令读取已冻结的 `m14.5-frozen`，使用现有虚拟环境，在单独目录展开代码和示例。无需切换工作树或运行正式评测。不同 CPU 和 SMT 版本可能影响候选顺序、模型、分段方式与预算内到达的阶段。

```bash
set -e
py="$PWD/build/venv/bin/python"
mkdir -p build
demo=$(mktemp -d "$PWD/build/paper-examples.XXXXXX")
git archive m14.5-frozen loopinv examples | tar -x -C "$demo"
(
  cd "$demo"
  "$py" -m loopinv examples/linear_counter.json --mode adaptive
  "$py" -m loopinv examples/linear_counter.json --mode adaptive-linear
  "$py" -m loopinv.verify examples/linear_counter.json --method context-steady
  "$py" -m loopinv.verify examples/mixed_flag_unsafe.smt2 \
    --method context-steady --trace-out short.json
  "$py" -m loopinv.verify examples/mixed_flag_unsafe.smt2 --check-trace short.json
  "$py" -m loopinv.verify examples/relation_reset.json --method relation \
    --snapshot-in examples/relation_reset.ice --no-fallback --trace-out gap.json
  "$py" -m loopinv.verify examples/relation_reset.json --check-trace gap.json
  "$py" -m loopinv.verify examples/accelerated_phases.json \
    --method context-steady --trace-out long.json
  "$py" -m loopinv.verify examples/accelerated_phases.json --check-trace long.json
)
```

教学配置用于逐轮说明线性谓词合成，冻结主配置可以保留更强的合取。三个证伪例子分别展示早期展开、用指定样本单独验证端点补全、由主版生成分段证书。本次记录的路径深度分别为 3、1,000 和 100,000。补全例的 `prefix`、`gap` 和 `suffix` 分别为 2、997 和 1。样本文件只用于示例，正式评测没向求解器提供预制的反例。

## 统计口径

论文按统一的 1,151 个输入统计。官方清单共 1,406 项，规范化去重后为 1,268 项，另有 117 项因过去接触风险被隔离。本次统计包含用于设计和调参的程序，衡量固定方法在这组输入上的覆盖，不用于宣称对未见程序的泛化性能。

- 主对照含 LoopInv 与七种基线配置，共 9,208 条观测。Golem Spacer 和 Golem Portfolio 是同一可执行文件的两个配置。另有 7 种内部消融和独立增量 BMC。16 种配置按程序摘要各计一次，共 18,416 条观测。复用已有 14,963 条，新增 3,453 条。未将试跑、异常批次或多次运行最优值计入主表。
- 独有解按八种主配置逐题计算。旧五配置的并集与原 LoopInv 单独解决的程序仅作为解释覆盖变化的参照。消融与独立 BMC 不参与主表独有解计算。
- 证明率分母为 743，检出率分母为 396。总解决率分母为 1,151，包含 12 个弱参考任务。ICE-DT 只证明，增量 BMC 只检错。总时间包含全部输入的计分墙钟。PAR-2 对未解决题计 20 秒。共同解时间差为后一个配置减去前一个配置，按秒求和。
- 8 槽、单核、10 秒、1 GiB 的标称上限不变。原记录与补测发生在不同时间，临近限额的答案可能受机器状态影响。主表保留全部结果。敏感性分析对所有方法统一排除历史与补测时钟审计标记的 101 个输入，结果不用于覆盖主表。

## 如何读消融实验

消融结果表的每一行与上一行比较，第一行是起点。紧随结果表的八段正文按相同顺序逐项说明各配置与最终版的差异。附录 A 给出采样、冲突精化和时间分配的触发条件。具体实现可查阅 [冻结版本](https://github.com/UltiMadow/sa-project/tree/m14.5-frozen/loopinv) 的 `verify.py`、`locations.py`、`context_repair.py` 与 `steady.py`。

对任一配置，若它和最终版的解决集合分别为 S 和 F，则 `variants.csv` 中 `final_only` 为 |F ∖ S|，`variant_only` 为 |S ∖ F|，`net_final` 是两数之差。这个差值包含从该行到最终版的全部改动。独立增量 BMC 只检错，最多展开至深度 100，单独与联合调度比较。

`ablation_cases.csv` 收录在八个配置之间至少发生过一次解决状态变化的全部 48 个输入。每题按消融表顺序列出 8 条记录，共 384 条。按输入摘要筛选即可查看同一程序的全部配置、计时、求解阶段与结果说明。“从逐题记录解释消融结果”小节的两个实例可以按路径中的 `dillig37.c` 和 `square_twice` 查找。日志中的 `phase` 和 `reason` 标识最终给出答案的阶段或未决原因，无法还原程序在该次运行中尝试过的每个候选。总解决数的变化不能直接归因于某一个机制。

## 数据文件

| 文件 | 内容 |
| --- | --- |
| `overall.csv` | 八配置主对照、独有解、不同参考标签来源、早期与后期解决数 |
| `coverage.csv` | 1,151 题逐题状态、墙钟毫秒、八方独有解、相对旧五配置的新覆盖标志 |
| `contributors.csv` | 新增三种配置命中了多少原独有题，以及相对原五配置的新增题 |
| `structure.csv`、`families.csv` | 各结构与来源的安全证明、错误检出和合计 |
| `costs.csv`、`cutoffs.csv` | 共同解时间比、已解决题中位数、敏感性分析、同次运行在 1/2/5/10 秒的累计解决数 |
| `sensitivity.csv`、`slots.csv` | 计时标记排除前后的计数与补测各 CPU 槽的负载 |
| `health.csv` | 三种新增配置的进程树 CPU 时间、峰值内存、休眠间隔诊断及异常分项 |
| `external/` | 新增基线的协议、压缩日志、封存状态、逐题结果和 SHA-256 清单 |
| `scores.csv` | 全部 16 项配置的覆盖率、组等权率、时间与未决统计 |
| `variants.csv` | 消融表的配置标识、策略说明，以及最终版与每一版单独解出的题数和净差 |
| `ablation_cases.csv` | 逐题回看消融中解决状态发生变化的全部输入，包含未决记录与计时标记 |
| `pairs.csv` | 相邻消融和其他方法相对主方法的逐题得失、共同解时间差、全部题时间差 |
| `changes.csv` | 发生判定覆盖变化的题目与两次计时 |
| `errors.csv` | 全部 396 道错误题上的路径深度、阶段及未决原因，逐题比较增量 BMC 与联合调度 |
| `intervals.csv` | 以 231 个程序组为单位、同一抽样配对比较的区间与胜平负数 |
| `supplement/` | 补测配置、压缩的原始日志、逐题结果、时钟审计和证据核验摘要 |
| `data.tex` | 由脚本生成的 LaTeX 表格行与曲线数据 |

## 离线复核

将本目录放在 [sa-project](https://github.com/UltiMadow/sa-project/tree/03d364331f7a33105598ac9c3749d022dfb337eb) 的 `report/` 下，从仓库根目录运行。需要 Python 3.11 或以上版本及标准库。

```shell
python3 report/make_data.py
python3 report/external_records.py
python3 -m unittest report.test_pooled report.test_external
```

统计脚本核对 `benchmarks/chc26/inventory.csv`、`benchmarks/chc26/formal-dev/`、`benchmarks/chc26/formal-holdout/`、`report/supplement/` 和 `report/external/`。它按输入摘要、方法和判定方向交叉检查原有主表及证据计数，并将补测日志的每条原始记录与导出的行匹配，重建统计 CSV 和 `data.tex`。离线复算不启动求解器。证书与轨迹的语义检查在各批封存后进行。

## 补测与证据重放

`run_ablation.py` 是单独的补测入口。它核对 `m14.5-frozen` 和 `f2.1-driver-frozen`，复用既有 8 槽进程管理器及计时与证据检查逻辑，仅在此进程中将方法列表换成原先缺测的 8 项配置。它读取已揭示样本的冻结清单，按 SHA-256 排序分槽并轮换执行顺序，独立封存，随后对全部确定结论重放。原五方法的正式结果不变。复核这些证据需要原冻结环境、WSL 与 Windows 主机时钟接口、完整 Git 标签和缓存。

在原机对已封存的补测批次执行下列命令，重放只检查证据，不进行新搜索。若从源码包恢复批次，可先将 `supplement/` 中的 `config.json`、`state.json` 复制到下列路径，并将 `journal.jsonl.gz` 解压为其中的 `journal.jsonl`。

```shell
taskset -c 0-7 build/venv/bin/python -m report.run_ablation review \
  --folder build/chc26/ablation-addendum/batch01
```

只有确需独立复现实验时才用 `run` 代替 `review`，指定新的子目录。`resume` 仅接受已排空的暂停检查点。完整批次可用 `python3 report/archive_ablation.py 批次目录 --destination 新目录` 无损打包。现有归档按原始运行的文件摘要核验。不同批次不能拼接，也不应选取最优结果替换原始结论。


## LoAT、Golem Portfolio 与 MuCyc

原机使用 WSL2、cgroup v2、systemd 用户会话、Windows 主机时钟、Linux pidfd、CPU 0 至 7、冻结的 Python 环境和工具缓存。按项目根目录 README 准备 CHC-COMP 2026 与正式评测环境。补测入口只读取冻结配置和已公开的原始结果对应关系，不运行 LoopInv。下列命令从仓库根目录执行。已有 `external/` 足以离线复算，无需重新下载工具。

```bash
mkdir -p build/extension/tools
curl -fL 'https://github.com/LoAT-developers/LoAT/releases/download/chc-comp-2026-v1/LoAT.zip' \
  -o build/extension/tools/loat-release.zip
curl -fL 'https://dl.dropboxusercontent.com/scl/fi/1efr0lhbcqzb2o61citvm/mucyc-chccomp2026-9fdd35812.zip?rlkey=9v3x2x5760vvp7pseidsmgeha&st=9sjozz3c&dl=1' \
  -o build/extension/tools/mucyc.zip
build/venv/bin/python -m report.extra_baselines install
systemd-run --user --scope -p Delegate=yes -- taskset -c 0-7 \
  build/venv/bin/python -m report.extra_baselines pilot check01
systemd-run --user --scope -p Delegate=yes -- taskset -c 0-7 \
  build/venv/bin/python -m report.extra_baselines run replication01
taskset -c 0-7 build/venv/bin/python -m report.extra_baselines review replication01
python3 report/external_records.py --source build/extension/runs/replication01 \
  --dest build/extension/replication01-export
```

下载位置见 [CHC-COMP 2026 运行定义](https://github.com/chc-comp/chc-comp-2026/tree/main/benchmark-defs) 和 [LoAT 发布页](https://github.com/LoAT-developers/LoAT/releases/tag/chc-comp-2026-v1)。`install` 先匹配 SHA-256，再逐文件核验解压内容。复现时使用新批次名，`review` 只检查记录，`resume` 仅适用于排空后的暂停。环境不满足、主机暂停或日志异常时不应拼接批次。

- LoAT 以 `loat.sh lia_lin` 启动。发布脚本在查找答案的循环中执行 `sleep 1`，同轮可能有多个结果，日志的 winner 表示脚本最先读取的回答。启动和等待都计时。
- Golem 复用原 0.10.0，使用 `--engine imc,pdkind,spacer,split-tpa --validate`。冻结清单的 `tools.golem.engine` 描述原单引擎，补测实参看 `commands.golem-portfolio`。只采纳通过内部验证的答案。
- MuCyc 使用 CoAR 入口和 `mucyc_chc_comp_returnF_mbp0_indNF.json`，问题类型为 `pcsp`。LoAT 与 MuCyc 计入原生回答。二者按退出状态和输出格式复核，未将原生回答当作独立重放的证据。
- 扩展驱动沿用冻结计时器和日志复核，每题继承原 CPU，按 SHA-256 排序轮换三配置。每槽只用一个逻辑核心，原始单调时钟 10 秒，单进程地址空间 1 GiB。补测另外将整棵进程树置于专用的 1 GiB cgroup，禁用交换，超时整组终止。该附加约束比旧批次严格。仅对有轮询休眠的 LoAT 单列墙钟与进程树 CPU 差值至少 1 秒的记录，另外两个工具若达到此差值直接隔离批次。宿主机暂停、时钟偏差、超时、异常 CPU 超额和封存检查保留。
- `raw_status` 是工具层结果，`status` 是计分结果。弱参考的确定回答记为 UNRATED，反方向记为 CONFLICT。两者与超时、失败一样不计为解。封存日志另含退出码、原始与计分时间、进程树 CPU 和内存峰值。
- 第一批在第 1,072 条结果后等待 cgroup 排空失败，整批隔离。修复进程回收顺序后，第二批发现 CPU 2 被早期命令行试跑的子进程占用，整批停用。清理后把等待例外限制到 LoAT，预检 24 条记录通过，确认没有残留进程，再从零开始测量。仅完整封存的 full03 进入统计。正式版 `extra_baselines.py` 的摘要已写入协议文件，修改它会导致原始协议校验失败。