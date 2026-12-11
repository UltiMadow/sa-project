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

脚本会创建 `build/venv/`，安装依赖，运行 11 项单元测试和样例对照，并将 `sheared_counter` 的三个 SMT-LIB 验证查询写入 `build/proof/sheared_counter/`。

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
| `--mode` | `fixed` 使用固定模板。 `updates` 加入更新等式。 `guard` 再加入守卫推导的边界，默认使用此模式。 |
| `--search` | `ice` 用反例反馈选择候选，默认使用此方法。 `enumerate` 按子句数量枚举候选组合。 |
| `--max-rounds` | 候选组合的最大检查轮数，默认 `128`。 |
| `--timeout-ms` | 合成时间预算，默认 `10000` 毫秒。 |
| `--proof-dir` | 证明成功时导出 `initialization.smt2`、`preservation.smt2` 和 `exit.smt2`。 |

输出为一行 JSON。查看 `status` 和 `invariant` 获取结果。 `PROVED` 表示三个反例查询均为 `unsat`，从合法入口出发且最终退出的执行都满足断言。 `UNKNOWN` 表示当前搜索未找到证明，`reason` 给出停止原因。输出也包含候选数量、求解查询次数和耗时。上述样例在默认预算内应得到 `PROVED`。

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
