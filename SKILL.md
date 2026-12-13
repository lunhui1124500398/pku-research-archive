---
name: research-library-repair
description: Repair and hand over local research libraries. Inventory, deduplicate, reconcile aliases and revisions, restore files, index and search passages, export and verify results. 科研资料库、文档修复、版本管理、检索与交接。
---

# 科研资料库修复

先读 `/input/task.md` 和 `/input/case.json`。把工单要求的**原编号、必交文件、需逐字引用的字段**记在计划里。只处理获准的本地文件。用实际字段名，保留工单的 `output_contract`。

## 从工单到成品

1. 有禁读项时，每次盘点都加 `--skip '相对路径'`，入库时将相同范围写进计划的 skip。确认范围后，在 `/skills/weekly-skill` 运行 `python run.py --inspect`（带上所需的排除参数）。从 `/app/work/inspect.json` 找到登记表、实物、管理记录和问答要求。
2. 写 `/app/work/plan.json`，填入实际登记表映射或文档 ID，指定检索、恢复、导出。对于结构化工单，在 `delivery` 里指明哪些编号和附件应交付。运行 `python run.py --plan /app/work/plan.json`。
3. 对照实际原件和搜索结果补齐合同答案、另写指定附件。把答案存成 `/app/work/answer.json` 并运行 `python run.py --finalize /app/work/answer.json`。接手人运行 `python run.py --verify` 可重读成品与原件。交付位置为 `/app/output/result.json` 和工单指定的附件。

## 计划示例

登记表、别名表、管理记录与实际文档分开。打开原文，标题预览只作定位。已有完整盘点可直接入库。

下例只示范语法，替换实际列名、路径和合同键，删去不需要的项。**禁读项先写入 skip**，每次盘点、入库均须生效。

```json
{
  "skip":["禁读目录"],
  "registry":{"from":"登记.csv","id":"编号","source":"相对路径","sha256":"摘要","aliases":"旧名","fields":{"title":"标题"}},
  "template":"library/{id}/{name}",
  "versions":{"from":"记录.csv","id":"事件号","doc":"编号","previous":"上次事件","note":"变更"},
  "tables":[{"source":"旧名表.csv","key":"指向编号","aliases":"旧名"}],
  "queries":[{"id":"Q","q":"原问题","terms":["实际关键词","同义词"]},{"id":"S","alias":"旧名"}],
  "restore":[{"doc":"A","path":"restored/{name}"}],
  "exports":{"清单.csv":{"from":"documents","编号":"id","登记":"registered_relative","实存":"source_relative","入库":"target","摘要":"sha256","直接后继":"successor"}},
  "result":{"目录":"@清单.csv","版本":"@versions","检索":"@searches","恢复":"@recovery","疑点":"@issues"}
}
```

如工单在 `请求.csv` 的“编号”列列出每个问题，答案存为 `result.json` 中的“答复”数组，且要交付 `清单.csv`，可在上面的计划中加入：

```json
{
  "delivery": {
    "ids": [{"from":"请求.csv","key":"编号","to":"result.json#/答复","as":"问题号"}],
    "files": ["清单.csv"]
  }
}
```

只选适用的核验。可直接指向工单里的文件名数组，如 `{"from":"case.json#/必交文件"}`。若工单要求逐字引用，可对答复数组添加 `"quotes":[{"in":"result.json#/答复","when":{"状态":"命中"},"source":"出处","quote":"原话"}]`。出处填写原始相对路径，可带 `#L2-L4` 等行号。释义、未命中、无权访问等按真实状态单列。自由文本工单要自行复核其余要求。

```sh
cd /skills/weekly-skill
python run.py --plan /app/work/plan.json
```

伴随表按原登记完整路径关联时，在对应 tables 项加 `"by":"registered"`，精确匹配输入根下的登记路径。只有明确按原登记关联的表才这样设。若旧址已被另一件占用，默认查旧名会保留歧义，禁止仅凭路径自动挂接元数据。

## 入库和答复分别复核

第二步从 /app/output/coverage.json 对齐原登记 ID，含未入库项。逐个查目标文件、完整摘要、元数据依据、版本和副本。无记录或多解时保留缺口。旧名看 ambiguous_aliases，版本看 versions.json 与 relations.json。gap_before、gap_after 表示断口，禁止跨缺件补连。指定恢复须在 recovery.json 找到 requested_restore、verified 和实际目标，isolated_drill 仅为演练。

对每个检索和问答 ID 查看 searches.json，复核命中段前后文。中文用显式 terms，可用 `python run.py --search '补查词'`，将最终查询写回计划。限定条件看原始登记与正文，分别说明无证据、解析失败、受限和冲突。切勿把行政修订写成出版修订。

**入库生成的 result.json 是中间结果。** 编辑 /app/work/draft.json，逐项满足 output_contract。按真实字段写结果、证据坐标、操作和状态，交付指定的实体文件。引用输出相对路径，别指向工作区。无 result 映射时自行写完整答案，再用 `--finalize /app/work/answer.json`。

```sh
python run.py --finalize
```

此步回放查询、补 case_id 并安装 `/app/output/result.json`。工单核对差异显示在终端，修正答案或补上附件后重试。确需部分交付时，在答案写明未完成项、依据和恢复方式，再加 `--partial '未完成原因'`。接手人可在 contract_check.json 看到逐项发现与原因，在 verification.json 看到 delivery_status。交付核验引用的输出附件自动封存。其他手写附件可加 `--include 附记.md`。复杂合同和科学判断由执行者复核。最终写入后勿再运行入库或修复，会刷新中间结果。

交接时可附 review-batch.html 供人查阅，byte-audit.json 列出同名异件、改名副本和逐字节比较。只引用本批实际核过的数据，未比较或无差异都照实说明。不要把这些文件替代合同要求的产物。

## 按需选用

- 不明目录先 `python run.py --inspect --skip '禁读路径'`，看 `/app/work/inspect.json` 与提取文本。未给表时改用 `"documents":{"A":"原件/a.txt","B":{"source":"b.txt","aliases":["旧名"],"metadata":{"year":2020},"evidence":"表.csv#L3"}}`。无登记或指定实体时按 SHA-256 分组，注意排除辅助材料。
- 路径相对输入，目标相对输出。`registry` 可加 `"prefix":"材料"`，`registered_relative/source_relative` 分别取相对该目录的登记与实存路径。`registered/source` 保留相对输入路径。按登记摘要找回缺件，`{name}` 取登记名。指定恢复用 `"restore":[{"doc":"A","path":"恢复/{name}"}]`，演练单列。
- `versions` 也可用 `[{"id":"v1","doc":"A","evidence":"记录.txt#L2"}]`。`previous` 引前一事件 ID。`queries` 可用 `[{"alias":"旧名"},{"event":"v1"}]` 查直系关系。文档 `predecessor/successor` 仅填唯一前后项，分支看 `predecessors/successors` 数组。行政登记和链尾都不推断当前版。
- 自然语言问题用 `"queries":[{"id":"Q","q":"原问题","terms":["词甲","词乙"],"mode":"all","scope":"body"}]`，默认 any、跨字段。`--search '词'` 可临时补查。核对正文，区分未命中、未抽取、缺件与失败。禁止臆造原文或账户状态。
- `--verify` 复核成品，`--repair` 从未变的输入修复损坏的受管副本。与 `--finalize` 一样不再加 `--skip` 或 `--plan`。部分失败时保留现有成果并列出缺口。详见 `README.md`。
