# 可复核的科研资料库修复工具　1.5

适用于手头已有一批本地文件，需要把原件、散落副本、历史登记、问答依据和可检索目录交接给下一位维护者的场景。实际操作都在输出副本上完成。对接账户、原位重命名、解锁受限材料、判定学术版本权威性和自动生成科研结论不在其能力范围内。

## 旧路径被占用时

以完整字节摘要判定当前实物，以原登记判定历史称呼。若 B 的登记路径现在是 C 的副本而 B 已移位，查旧名会提示两个候选。普通伴随表不按歧义键分配字段。只有明确使用登记相对路径作键的表，才在该项填 `"by":"registered"`。例如 `{"source":"分配.csv","key":"登记路径","by":"registered","fields":{"project":"项目"}}`。逐字匹配完整输入相对路径，重名登记或登记件不可用时留缺口。

## 打开一份交接记录

完成下方自测后，直接打开 `demo/output/review-batch.html`。它是给接手人看的离线阅读页。先查每份材料的实存位置、落库状态和摘要，再看同名异件与改名副本。展开检索结果可读命中原话与位置。页面不加载外部资源，不执行脚本。清单以入库时点为准，最终答案另看 result.json。分享前检查材料的披露范围。

每批入库会自动生成 byte-audit.json。范围只含 manifest.jsonl 中已认定为资料或字节副本的获准路径，排除控制材料、受限件和未认定的文件。最多 128 份且合计不超过 64 MiB，超过任一上限则明确跳过。少于两份也不做对照。先重读并检查本批来源未变，再按实际字节流相等性判定所有无序文件对。独立比较文件名完全一致规则和 SHA-256 一致规则的正确匹配、误并、漏认、正确区分。列明全部分歧对，零分歧照实保留。--verify 将重新读取同批原件复算。这个检查仅针对字节身份，不代表语义重复、修订关系或任何 Agent 得分。

## 安装与最小例子

复制本目录内的 UTF-8 文件并保持同级关系。使用 Python 3.9+，需标准库 sqlite3，推荐 3.11+。不联网，不用账户。命令从本目录运行，Windows 也可把 `python` 替换成 `uv run --offline --no-project python`。输入、工作、输出目录必须相互独立。用专属空输出目录开始，后续同一批可复跑。

下面会创建一组**合成示例**，运行完整流程、模拟损坏并恢复。选择一个全新的路径，省略 `--keep demo` 时使用临时目录。

```sh
python selftest.py --keep demo
python run.py --input demo/input --work demo/work --output demo/output --verify
python run.py --output demo/output --search '琥珀色'
```

示例输入含两组同名 `报告.md`、改名副本、补图修订稿、旧名注册表、行政登记与禁读目录。目标、版本和四条检索条件在 `demo/work/plan.json`。可再独立运行一次。

```sh
python run.py --input demo/input --work demo/work2 --output demo/out2 --plan demo/work/plan.json
python run.py --input demo/input --work demo/work2 --output demo/out2 --finalize demo/work/answer.json
```

示意输出节选，省略其他字段：

```json
{"case_id":"demo","documents":3,"archived":3,"version_records":3,"queries_executed":4,"verified":true,"status":"partial"}
```

`partial` 提醒执行 Agent 尚需满足原合同。第二条命令检查并安装合成示例的答案。不得将这个示例用作任务输入或答案。实际调用按 [SKILL.md](SKILL.md) 从工单构造自己的计划。

## 交付时核对原工单

从登记表提取所有原编号，然后逐个查最终答案或指定的交接表。只有工单明确要求的检查才写进计划的 `delivery`。例如档案馆有一张织物查件单，每项只能出现一次，只有找到实物的行才要求附上逐字摘录。可用以下计划片段：

```json
{
  "delivery": {
    "ids":[{"from":"查件.csv","key":"编号","to":"result.json#/答复","as":"请求号"}],
    "files":[{"from":"case.json#/交付文件","key":"相对路径"}],
    "quotes":[{"in":"result.json#/答复","when":{"状态":"找到"},"source":"原件位置","quote":"摘录"}]
  }
}
```

- `ids` 比较两边编号及其出现次数。源表从已授权输入读取，交付表从输出读取。`key` 默认为 `id`，`as` 默认沿用 `key`。CSV/TSV 编号按原字符串处理，保留前导零。JSON 数字与字符串分别核对。如果表格直接列出编号字符串，可显式写 `"key":null`。表格支持 UTF-8 的 CSV、TSV、JSONL、JSON 数组及 `文件.json#/层/数组`；行字段可写点分隔路径，含点的原键优先。
- `files` 接受相对输出的文件名，也可借 `from` 读取原工单的文件名数组；数组元素为对象时用 `key` 取文件名。指定附件可以是任意文件类型。核实存在后，程序保存其字节摘要。要核验附件里的编号，令 `ids.to` 指向该交接表。
- `quotes` 重读指定原件，并核对所选行的逐字摘录。按 `when` 中各字段的精确值筛行，未设 `when` 则检查该表每行。每条被选中的行应有非空 `quote` 和 `source`（可映射到原列名）。原件位置可写相对路径，或带提取文本定位 `#L2`、`#L2-L4`、`#p2:L8-L9`。页从 1 起算，行号为整个提取文本的行号。支持格式和逐件文本上限见下文。扫描件、释义、没有资料的行按工单另列说明。计数为零时确认筛选条件与原工单语义一致。
- 从 `--finalize` 的输出查看差异。未满足的核对项会阻止本次安装；可先修正并重试。缺件确实无法取得时，在答案记录缺口后加 `--partial '原因'` 保留部分结果及差异。此选项针对尚有差异的交付核验；合同类型与归档完整性仍需通过。核对规则、最终结果、逐项发现分别位于 `settings.json`、`result.json`、`contract_check.json`。接手人对相同输入和输出执行 `--verify` 会重读比对。明确记录的缺口未发生变化时，归档核验可返回 `ok: true`，同时显示 `delivery_status: partial`。如后来补齐附件，请重新收口。没有选交付核验的批次保留原用法。

运行 `python check_delivery.py` 可复算一个完整的合成查件单。程序真的交付并核验附件，分别修改原编号、逐字证据和附件，最后复核部分交付及修正的成品。

## 已有登记表或指定导出格式

`SKILL.md` 的两步例子适合有登记表的批次。`selftest.py --keep demo` 也会写出 `demo/mapped-work/plan.json`、`draft.json` 和 `demo/mapped-output/`，可对照缺件恢复和自定义字段。计划可用 `--plan 路径` 或 `--plan -` 从标准输入接收。脚本只读取已获准盘点的表。

1. `registry.from` 指 CSV、TSV、JSONL 或 JSON 数组，嵌套数组可用 `文件.json#/数组键`。`id` 和 `source` 给对应原列名，选填 `sha256`、`aliases`、`dest` 和元数据 `fields`。`prefix` 可补统一相对目录，`delimiter` 控制旧名分隔符，默认竖线。重复登记 ID 全部扣留并报错。`documents` 可补个别记录。表外的伴随信息用 `tables`。
2. `versions`、`queries`、`restore` 既接收数组，也接受 `{"from":"文件","目标键":"原列名"}`。原字段名一致时只写 `from`。版本行自动定位。`restore_gaps` 仅对哈希已匹配的登记缺口按模板写出。`registered` 总是登记路径，`source` 始终是实际取件处，`{name}`、`{stem}`、`{ext}` 取登记名，`{actual_name}` 取供件名。
3. `exports` 把目标相对路径映射到数据集名或列映射。`{"交接.tsv":{"from":"documents","编号":"id","题名":"metadata.title"}}` 生成两列。支持 CSV、TSV、JSON 和 JSONL。缺列写空并记 `missing_mapping`。用于结果的导出行保留原数值和数组类型。生成文件纳入校验。已改动的旧导出需另选路径或换新输出目录。
4. `result` 直接按合同组织对象。以 `@` 开头的字符串引用数据集或字段，`@@` 表示字面量 `@`。可用 `documents`、`manifest`、`aliases`、`versions`、`relations`、`changes`、`searches`、`issues`、`recovery`、`restored`、`index`、`summary`、`case_id` 或完整导出文件名。如 `"@summary.archived"`、`"@searches.0.hits"`。点号访问嵌套键和从零开始的数组下标。未定义引用请改计划或自行写完整答案。
5. 审阅并补全工作目录 `draft.json`，运行无参数 `--finalize`。若改用外部答案，传 `--finalize 路径`。工单核验引用的输出附件自动列入封存。也可加 `--include 文件`，相对输出、逐文件重复。再用 `--verify` 可发现结果、合同检查报告、导出表及指定附件的字节变动。未指定的手工文件须另查。

### 导出相对路径和直系关系

在 `registry` 设置 `"prefix":"柜内"` 时，原路径 `甲/稿.txt` 与 `柜内/甲/稿.txt` 都指向 `柜内/甲/稿.txt`。文档 `registered_relative` 为相对该目录的登记路径，`source_relative` 为相对该目录的实际取件路径。柜外供件时后者为空，完整来源保留在 `source`。不设前缀时以输入根目录为准。

- 表中一行一个修订事件时，`id` 指事件号，`doc` 指登记文档 ID，`previous` 指前一事件号。若登记号同时充当事件号，可以将 `id` 和 `doc` 映射到同一列。重复事件号、无效前驱和环不进入有效图。
- `versions.json` 逐事件给出登记位置、实际来源、目标、摘要、证据、`previous_doc`、`next_events` 和 `next_docs`。同一文件再次登记仍保留独立事件。
- `documents.json`、`catalog.csv` 的 `event_ids` 为该文档登记事件，`predecessors` 和 `successors` 只列直接相邻的其他文档 ID。`predecessor`、`successor` 仅在对应方向有唯一其他文档时填入，空值请结合数组检查。所有关系都来自明示登记，分支不跨接，行政更新和链尾不能证明出版现行版。
- 可直接运行 `python run.py --output demo/output --search '{"event":"r2"}' --search '{"alias":"旧甲"}'`。事件查询定位该条记录，别名查询返回各候选文档和相邻事件。正式回放请把相同查询写进 `queries`。`verification.json` 的 `version_check` 核对事件表、关系、索引、文档摘要及相对路径。

## 目录、字段和方法

`python run.py --input DIR --work DIR --output DIR` 可无计划执行。默认分别是 `/input`、`/app/work`、`/app/output`。`--inspect` 只在工作目录写 `inspect.json` 和按完整哈希命名的提取文本。未声明计划时排除根目录 `case.json`、`task.md` 后每个完整 SHA-256 建一条记录。这个模式适合纯文件批次。附有登记表、行政记录和明确编号时优先用 `--plan` 指定实体清单。

| 计划字段 | 使用约定 |
|---|---|
| `skip` | **禁读**相对路径数组，支持 `*` 和 `?`，方括号按原字面。无斜杠时匹配各层同名项。覆盖目录就停止遍历，禁读登记 ID 不按摘要回填。`--skip` 可重复。每次扫描或入库前设置，`--verify`、`--finalize`、`--repair` 均复用封存范围，不再传 `--skip` 或 `--plan`。 |
| `exclude` | 允许读取但不参与默认分组及副本回查的路径数组。只限定默认范围。 |
| `documents` | ID 到源路径或配置对象的映射。对象含 `source`，可设 `dest`、`aliases`、`metadata`、`evidence` 和 `expected_sha256`。原 ID 用字符串，保留前导零。文件名和同哈希副本名会加入检索。显式别名可为字符串或有 `value/evidence/quote` 的对象。 |
| `template` | 默认 `library/{type}/{stem}--{sha12}{ext}`。可换用 `{id}`、`{name}`、`{sha256}` 及任意元数据键，如 `library/{project}/{year}/{id}{ext}`。`ext` 带点，`type` 为小写扩展名。模板变量净化危险字符，缺值为 unknown。`dest` 完整指定相对路径，禁绝对路径、上移、链接和报告名。 |
| `metadata` | 值为原文值或 `{"value":"...","evidence":"表.json#/items/0","quote":"..."}`。未逐字段给出处时沿用文档 `evidence`，再缺则指原件。`locator_only` 仅确认路径与可解析的定位，`exact_quote` 确认引句存在。字段含义由执行者核实。 |
| `tables` | CSV、TSV、JSON 数组、JSONL。`source` 是路径，`key` 为源列名，对照 ID、路径、哈希或唯一别名。`fields` 把目标键映向源列。`aliases` 接受列名或列名数组，复合列按 `delimiter`（默认 `\|`）拆分。嵌套 JSON 可给 `pointer` 如 `/records`。 |
| `auto_fields`、`required` | 默认读取前 80 行中的显式标签，如 title、authors、year、doi、journal、project、version、instrument、rights、keywords。标题行只列候选。人工有据值、表值、标签值依次进入，冲突保留先到值并记录双方。可关自动字段。`required` 指定缺项检查数组，缺值不猜。 |
| `versions` | 每条含唯一事件 `id`、文档 `doc`、`evidence`。可填 `previous`、`note`、`quote`、`kind`（默认 administrative）。上一事件可在另一实体上。拒绝未解析前驱和环。对已连边文件比哈希、字节数与文本节选。分叉和终点单列。文件名相似和 mtime 仅生成复核候选。 |
| `queries` | 字符串或对象数组。`q` 保留请求，`terms` 显式检索词优先。`mode` 可 any、all、phrase。`scope` 可 body、alias、meta、meta.title、event、version，缺省跨域。`filters` 按元数据值、id、aliases、event、source 或 sha256 精确筛选。`k` 默认 5。可用 `--search` 临时补查。 |
| `restore`、`drill`、`package` | 恢复请求给 `doc` 和输出相对 `path`。默认开启临时副本恢复与索引重建演练。可关 `drill`。`package:true` 生成含实际入库文件、恢复目标和核心报告的 `library.zip` 并测 CRC，最终结果和校验文件独立保存。 |

字段名、别名和模板均可按工单调整。计划、导出字段和检索输出只允许包含可交付信息。不得把受限信息带进查询词或交接包。

## 如何复核

| 输出 | 复核内容 |
|---|---|
| `manifest.jsonl` | 每个实际路径一行，含目录、权限模式、当前进程可读写、字节数、修改时间（纳秒）、完整 SHA-256、抽取器、跳过原因和对应文档。禁读目录只记目录本身。控制材料也有来源记录。 |
| `documents.json`、`catalog.csv`、`aliases.json` | 实体到实际来源、目标、字段和证据。`copies` 是已比较摘要的物理副本，`aliases` 仅用于检索。`registered_source` 记录失效登记。CSV 供筛选，建议按文本导入以保留前导零并避免表格软件执行公式。 |
| `relations.json` | 同哈希组、同名异件、歧义标识、版本前驱、分叉、差异与待复核对。相同文本不代表字节相同。 |
| `tree.txt`、`changes.jsonl`、`issues.json`、`recovery.json` | 本次实际受管路径、逐件复制/复用/失败、冲突与处置、按摘要找回、指定恢复、隔离演练。`isolated_drill` 是临时副本试验。 |
| `index.sqlite`、`searches.json` | documents、passages、versions 表和可用时的 FTS5 trigram 索引。无 FTS5 时走 SQLite 子串扫描。NFKC、小写和空白归一后，优先覆盖词数，再按最佳四段权重排序，最后按 ID。标识精确匹配 12，标题 6，其他元数据 4，正文 3，其他 2。保留字段、定位、引句和筛选证据。负检索只针对已索引部分。 |
| `settings.json`、`seal.json`、`verification.json` | 本次计划、来源与产物摘要、SQLite 逻辑行摘要、重算与查询回放结果。`final_paths` 列出收口后另行纳入核验的路径。校验清单没有数字签名，应独立保管。 |
| `result.json`、`contract_check.json` | 中间摘要与后续完整合同结果、必填线索及基本类型检查。`--finalize` 安装完整对象并补缺省 case_id，严格核对已知 ID。无法识别的描述性合同由执行者逐项检查。 |

文本和文件名都可包含中文、空格与换行。工作目录中的提取文本对应行号。PDF 按换页符划分页段，HTML 为移除脚本和样式后的文本，DOCX 只读正文。文本按 UTF-8、带 BOM 的 UTF-16 或 GB18030 尝试。默认每件取 8 MiB、全批 128 MiB 文本预算，可用 `text_mib` 和 `batch_mib` 调整，文件哈希始终流式读完整字节。缺少 PDF 工具、加密件、扫描图像、压缩包和其他二进制可能只有哈希。切勿从文件名补正文。脚本不自动解包，不做 OCR。

## 故障、恢复和维护

- 退出 0 表示命令执行结束，仍应检查 `issues.json` 和状态。退出 2 表示缺可归档内容、校验或命令失败。权限不足、链接和特殊设备被记录并跳过。源内容变化、缺空间、解析失败时保留已写结果，处理原因后用相同计划重跑。目录内请避免并发写入。
- 同路径同内容会校验复用，异内容默认加摘要后缀保留双方。执行 `--verify` 独立重算，受管件损坏或缺件时，沿用原参数中的三个目录并加 `--repair`，不要另传计划。需保留原始输入和未改动的已存计划。损坏件隔离至 `quarantine/`，校验副本后再替换。修复会刷新结果，应重新执行合同收口。
- 同目录重跑和修复前，先比对当前可读来源、旧清单及封存摘要。发现来源新增、缺失、拒读、字节变化或旧清单不一致，会以状态码 2 停止，保持输出原样。逐项差异在工作目录 `preflight_failed.json`。先审查差异，若来源确实变更则另开工作和输出目录，保留原批次。排除项变化使可读来源范围改变时同样处理。
- 回退使用原输入、上次 `settings.json` 和新空目录重建。`restore` 可为每个所需原路径单独写出文件。修改计划时旧路径可能保留，见 `previous_paths`。本工具不清理原文件，也不复制访问控制列表。
- 维护入口为 `run.py`，`bridge.py` 负责导入列映射、定制导出和草稿，`sources.py` 维护抽取和标签词表，`catalog.py` 维护实体映射，`navigation.py` 维护版本导航和复核，`retrieval.py` 维护索引，`storage.py` 管理核验和写入，`contract.py` 做结构检查。随附资源和测试数据生成逻辑均为本项目自编。改动后运行 `python selftest.py` 验证。

### 登记缺口与别名冲突

运行 `python check_gaps.py`。同一组四项登记中，两项共用旧名。分别保持原位、缺一份、限制一份、移动一份和移动后原位被另一件副本占用。检查器逐项核实同名字段没有错配，完整部分的后继仍可检索，恢复成功必须有逐字节一致的实物。只给出错误编号或没有授权不构成可以恢复的依据。

- coverage.json 对每个已识别的登记 ID 保留一行，含已入库、改名副本找回、缺件、受限与复制失败。可用 `"from":"coverage"` 导出，或在结果模板引用 `"@coverage"`。无 ID 的行及有误的表另查 issues.json。此表针对登记与落库，路径范围仍看 manifest.jsonl。恢复请求的逐项结果看 recovery.json，restored 仅包含已验证成功的请求。
- 名称判断包含登记中未交件的旧名。先处理别名表再匹配字段。旧名有多个登记时，不把经费或年份自动赋给唯一可读的文件。即便检索只返回一个命中，也要查 ambiguous_aliases。别名表本身优先用唯一 ID，不依赖多层别名传递。
- 可读的管理表记录与可读的文件分开核实。relations.json 的 unavailable_events 留存已经核实管理出处、未取得对应实物的事件。其相邻事件标记 gap_before 或 gap_after。只比较两端都有证据的直接边，不会跨过缺失项建立替代关系。没有任何登记依据的前驱、重复事件编号和环仍会阻止无效链入库。

登记链末端见 chain_tips_not_necessarily_current，能核对到实物的各段末端另列为 available_fragment_ends。例如中间一份缺失时，前段最后一份材料属于后者。两种末端均不代表现行版。

### 文献身份

paper_identity.py 只把文档开头、独立参考文献标题以前的明确 DOI 标签作为候选。多个不一致标签会标记 doi_review。先核对登记与原件，再用 DOI 检索。参考文献中出现的标识和文件名都不足以判定资料身份。该功能不查注册机构，复杂的标点、排版或缺失标题需要人工核对。去重仍依据完整内容摘要。

## 历史快照

本页为当前版本。需要重放旧结果时请使用对应快照中的说明和全部文件。

[v1 · 基础归档与索引回放](https://github.com/lunhui1124500398/pku-research-archive/tree/1a0bb8aba4f4d76fd5f7143862fa9483fb7ca5b9)　｜　[v2 · 表格映射与版本导航](https://github.com/lunhui1124500398/pku-research-archive/tree/69d5db98c159c4020474eec50d5d4f1819abd5df)　｜　[v3 · 断口和歧义核验](https://github.com/lunhui1124500398/pku-research-archive/tree/5f27c13cecbd8c69587980083f80c2c60cffbcae)　｜　[v4 · 逐字节对照与离线阅读页](https://github.com/lunhui1124500398/pku-research-archive/tree/2c57e076e0f4bce41bcff9386d5322e6e87075c4)
