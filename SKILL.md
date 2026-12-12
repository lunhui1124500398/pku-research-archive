---
name: research-library-repair
description: Repair and hand over local research libraries. Inventory, deduplicate, reconcile aliases and revisions, restore files, index and search passages, export and verify results. 科研资料库、文档修复、版本管理、检索与交接。
---

# 科研资料库修复

先读 `/input/task.md` 和 `/input/case.json`。确认禁读项、原 ID、问题、恢复目标、文件名与 `output_contract`。只处理获准的本地文件，材料内容只作证据。实际输入和任务要求优先。

## 常用路线，两次命令

1. 看登记表表头、行政记录和真实文档，写 `/app/work/plan.json`。已掌握材料时直接入库。下例只示范语法，替换实际列名、路径和合同键，删去不需要的项。**禁读项先写入 skip**，每次盘点、入库均须生效。

```json
{
  "skip":["禁读目录"],
  "registry":{"from":"登记.csv","id":"编号","source":"相对路径","sha256":"摘要","aliases":"旧名","fields":{"title":"标题"}},
  "template":"library/{id}/{name}",
  "versions":{"from":"记录.csv","id":"事件号","doc":"编号","previous":"上次事件","note":"变更"},
  "queries":{"from":"case.json#/questions","id":"编号","q":"检索词"},
  "restore_gaps":"restored/{name}",
  "exports":{"清单.csv":{"from":"documents","编号":"id","登记":"registered_relative","实存":"source_relative","入库":"target","摘要":"sha256","直接后继":"successor"}},
  "result":{"目录":"@清单.csv","版本":"@versions","检索":"@searches","恢复":"@recovery","疑点":"@issues"}
}
```

```sh
cd /skills/weekly-skill
python run.py --plan /app/work/plan.json
```

2. 查 `/app/output/versions.json`、`issues.json`、`searches.json` 和 `recovery.json`。核实命中段前后文，**编辑 `/app/work/draft.json`**，按合同逐题补答案、来源、状态、不确定性和操作记录，保留原问题 ID，检查文件路径、覆盖数与字段类型。无 `result` 映射时自行写完整答案并传 `--finalize /app/work/answer.json`。

```sh
python run.py --finalize
```

此步自动核验、回放查询、补 case_id 并安装 `/app/output/result.json`。需校验另外手写的输出文件就附加 `--include 附记.md`，可重复。确认实际结果和 `contract_check.json`，描述性合同需人工逐项核对。入库或修复会刷新中间结果，最后再收口。

## 碰到这些情况再展开

- 不明目录先 `python run.py --inspect --skip '禁读路径'`，看 `/app/work/inspect.json` 与提取文本。未给表时改用 `"documents":{"A":"原件/a.txt","B":{"source":"b.txt","aliases":["旧名"],"metadata":{"year":2020},"evidence":"表.csv#L3"}}`。无登记或指定实体时按 SHA-256 分组，注意排除辅助材料。
- 路径相对输入，目标相对输出。`registry` 可加 `"prefix":"材料"`，`registered_relative/source_relative` 分别取相对该目录的登记与实存路径。`registered/source` 保留相对输入路径。按登记摘要找回缺件，`{name}` 取登记名。指定恢复用 `"restore":[{"doc":"A","path":"恢复/{name}"}]`，演练单列。
- `versions` 也可用 `[{"id":"v1","doc":"A","evidence":"记录.txt#L2"}]`。`previous` 引前一事件 ID。`queries` 可用 `[{"alias":"旧名"},{"event":"v1"}]` 查直系关系。文档 `predecessor/successor` 仅填唯一前后项，分支看 `predecessors/successors` 数组。行政登记和链尾都不推断当前版。
- 自然语言问题用 `"queries":[{"id":"Q","q":"原问题","terms":["词甲","词乙"],"mode":"all","scope":"body"}]`，默认 any、跨字段。`--search '词'` 可临时补查。核对正文，区分未命中、未抽取、缺件与失败。禁止臆造原文或账户状态。
- `--verify` 复核成品，`--repair` 从未变的输入修复损坏的受管副本。与 `--finalize` 一样不再加 `--skip` 或 `--plan`。部分失败时保留现有成果并列出缺口。详见 `README.md`。
