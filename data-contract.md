# 资料约定

CSV 采用 UTF-8 编码。日期使用年、月、日，数值以十进制表示。字段为空表示来源未提供该项或该项不适用，含义以表约定为准。

榜单单位是持有成人陪同资格或儿童资格的实际入场人次，已识别的当日同游客重扫仅保留首次。其中 `family_size` 是闸机原录的人数，按票种显示，复点可以通过窗口编号或核销标识关联。现场复点的 frame 是适用门区与整点窗口，`random` 为有记录的等机会整窗抽取，`incident` 为跟随故障启动，不能按同一独立样本理解。shared_source 非空表示各馆复点可能有共同偏差，`shared_review` 给出同一来源适用的方向及共同允许比例。
榜单计划的 core 门区为参评共同范围；服务定义或窗口不同的记录可单独公布。排名由可比人次从高到低，同值并列并按竞赛名次编号。planned_distribution 是编辑部安排的榜单接收回执。

## 文件来源

- `entrance_windows.csv`。门区分层、口径及完整营业或故障窗口。 记录键为 `frame`。
- `manual_windows.csv`。人工实到复点，含故障时加派的巡查。 记录键为 `manual`。
- `scans.csv`。电子入口记录，family_eligible 为已认定或未知。 记录键为 `scan`。
- `supplement.csv`。团体及儿童门补录。 记录键为 `batch`。
- `shared_review.csv`。同一人工来源可能成比例漏记的复核区间。 记录键为 `review`。
- `planned_distribution.csv`。编辑部发布或内部看稿的任务归档。 记录键为 `edition`。
- `announced_ranks.csv`。已发送快照中的榜单行。 记录键为 `edition`、`venue`。
