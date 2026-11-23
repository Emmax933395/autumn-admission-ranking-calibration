# 分渠道漏计校准与秋假客流排名

景区入园客流的分层抽点和排名联报资料。 `data/` 中的记录均为虚构业务数据。

使用 Python 3.11.2。资料核验与排名工作流仅依赖标准库。

在仓库根目录核验资料格式、键值与关联记录,并跑通工作流行为测试:

```bash
python3 -m unittest discover -s tests -v
```

运行排名与核验工作流(结果写入 `out/`):

```bash
python3 -m workflow --data data --out out
# 按指定证据截止日复算(已发榜单原样回查):
python3 -m workflow --data data --out out --as-of 2026-11-23
```

各表来源及字段约定见 [资料约定](data-contract.md);
排名办法、不确定分解与发布工作流见 [方法说明](docs/methodology.md);
本期核验结论见 [out/edition_review.md](out/edition_review.md)。
