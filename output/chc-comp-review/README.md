# CHC-COMP 2026 公开成绩核对

这里记录选取增补基线时，原五种本地配置与[官方 LIA-Lin Solver Track 成绩](https://chc-comp.github.io/chc-comp-2026/tables/results-LIA-Lin-solver.table.html)的覆盖交集。官方表使用 1,800 秒、30,000 MB 和 8 核上限。论文以本地统一预算下的[八配置结果](../../report/overall.csv)为准。

- [summary.csv](summary.csv) 汇总官方全表和 1,151 个入选程序上的覆盖。`covers_local_unique` 和 `covers_local_five_miss` 参照新增三种基线之前的五配置结果。
- [matched.csv](matched.csv) 给出逐题匹配，[wrong.csv](wrong.csv) 列出官方标为错误的回答及其是否属于入选程序。

从仓库根目录执行下列命令。首次需要下载官方网页。脚本会核对网页 SHA-256，按任务名称与输入摘要匹配，并重新生成本目录的三份 CSV。若网页发生变化，校验会停止，原始 CSV 仍可直接查看。

```bash
mkdir -p build/chc26/roadmap
curl -fL https://chc-comp.github.io/chc-comp-2026/tables/results-LIA-Lin-solver.table.html \
  -o build/chc26/roadmap/official.html
python3 output/chc-comp-review/compare.py build/chc26/roadmap/official.html
```
