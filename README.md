# 循环不变量合成器

本工具读取一个整数循环的 JSON 描述，自动寻找能证明退出断言的归纳不变量。

## 环境配置

- Linux 或 WSL，使用 Bash 运行评测脚本。
- Python 3.10 或更高版本，带 `venv` 和 `pip`。Ubuntu 或 Debian 缺少虚拟环境模块时，可运行 `sudo apt install python3-venv`。
- [requirements.txt](requirements.txt) 将 Z3 的 Python 依赖锁定在 `z3-solver==4.15.4.0`。首次运行需要能访问 PyPI 或 pip 配置的镜像。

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

## 单独运行一个样例

完成环境配置后，在默认虚拟环境中运行：

```bash
build/venv/bin/python -m loopinv examples/sheared_counter.json \
  --mode guard --search ice --proof-dir build/proof/sheared_counter
```

| 参数 | 可选值与含义 |
| --- | --- |
| `--mode` | `fixed` 使用固定模板。 `updates` 加入更新等式。 `guard` 加入按最大增量推导的守卫边界，也是默认模式。`guard-branch` 再结合分支条件求更紧的边界。 |
| `--search` | `ice` 用反例反馈选择候选，默认使用此方法。 `enumerate` 按子句数量枚举候选组合。 |
| `--max-rounds` | 候选组合的最大检查轮数，默认 `128`。 |
| `--timeout-ms` | 合成时间预算，默认 `10000` 毫秒。 |
| `--proof-dir` | 证明成功时导出 `initialization.smt2`、`preservation.smt2` 和 `exit.smt2`。 |

输出为一行 JSON。查看 `status` 和 `invariant` 获取结果。 `PROVED` 表示三个反例查询均为 `unsat`，从合法入口出发且最终退出的执行都满足断言。 `UNKNOWN` 表示当前搜索未找到证明，`reason` 给出停止原因。输出也包含候选数量、求解查询次数和耗时。上述样例在默认预算内应得到 `PROVED`。

`guard-branch` 对守卫中的线性表达式求上界，取值范围包括入口状态及满足守卫的一步后继状态。一步转移包含分支条件和更新关系。每个不同的守卫方向最多增加一次 Z3 优化查询。细化阶段最多使用当时剩余预算的五分之一，同时上限为 1 秒。求界超时或上界无穷时，工具继续用已有候选搜索。

## 等价换元与批量评测

先运行 `bash evaluate.sh` 准备默认虚拟环境。用下面的命令把 `x` 换成 `z = x + y`：

```bash
build/venv/bin/python -m loopinv.shear examples/scaled_counter.json build/sheared.json \
  --target x --source y --coefficient 1 --new-name z
```

`--coefficient` 指定非零整数 `k`，换元为 `z = x + k*y`，逆变换为 `x = z - k*y`。生成器重写入口、守卫、分支条件、同时赋值和退出断言。Z3 分别检查换元前后的入口、守卫、转移和退出断言是否存在差异。四项查询均为 `unsat` 时，命令才写出变体并打印核验结果。

运行四个模式的批量对照：

```bash
build/venv/bin/python -m loopinv.benchmark
```

脚本读取 [配对清单](benchmarks/pairs.json)，生成四种系数的改写并验证等价性，然后用相同的 ICE 预算比较 `fixed`、`updates`、`guard` 和 `guard-branch`。每对程序共享改写前后的候选常数并集。可以用 `--manifest` 替换清单，清单里的输入路径相对于清单文件所在目录。可用 `--output-dir`、`--max-rounds` 和 `--timeout-ms` 调整输出位置和合成预算。

默认产物位于 `build/benchmark/`：

| 文件 | 内容 |
| --- | --- |
| `variants/` | 通过 Z3 等价核验的 JSON 变体 |
| `equivalence.json` | 每个程序对的四项等价核验结果 |
| `results.csv` | 每个程序对、每种模式的原版和改写版结果、查询数及耗时 |
| `summary.md` | 配对和分样例汇总表 |

四模式的证明结果和求解开销已记入评测报告。[评测结果](benchmarks/RESULTS.md)

## 添加输入

可以从 [sheared_counter.json](examples/sheared_counter.json) 或 [多分支样例](examples/branching_counter.json) 复制一份 JSON 并修改。

| 字段 | 含义 |
| --- | --- |
| `variables` | 数学整数状态变量的列表。 |
| `pre` | 第一次到达循环头时的条件，包含初始化结果。 |
| `guard` | 继续执行循环的条件。 |
| `branches` | 循环体分支。每一项包含 `updates` 和可选的 `when`。省略 `when` 时使用 `True`。 |
| `post` | 退出时要检查的断言。 |

更新表达式读取同一轮的旧状态，省略的变量保持原值。多个分支同时启用时，验证覆盖所有这些转移。表达式支持整数加减、常数乘法、比较以及 `and`、`or`、`not`。更新等式和守卫边界生成适用于各分支具有固定增量的循环。

只运行单元测试可以使用：

```bash
build/venv/bin/python -m unittest discover -s tests -v
```
