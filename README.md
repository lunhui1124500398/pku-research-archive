# 可复核的科研资料库修复工具　1.0

适用于手头已有一批本地文件，需要把原件、散落副本、历史登记、问答依据和可检索目录交接给下一位维护者的场景。实际操作都在输出副本上完成。对接账户、原位重命名、解锁受限材料、判定学术版本权威性和自动生成科研结论不在其能力范围内。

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
| `queries` | 字符串或对象数组。`q` 保留请求，`terms` 显式检索词优先。`mode` 可 any、all、phrase。`scope` 可 body、alias、meta、meta.title、version，缺省跨域。`filters` 按元数据值、id、aliases、source 或 sha256 精确筛选。`k` 默认 5。可用 `--search` 临时补查。 |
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
| `settings.json`、`seal.json`、`verification.json` | 本次计划、来源与产物摘要、SQLite 逻辑行摘要、重算与查询回放结果。校验清单没有数字签名，应独立保管。手工答案和另存导出物需另查。 |
| `result.json`、`contract_check.json` | 中间摘要与后续完整合同结果、必填线索及基本类型检查。`--finalize` 安装完整对象并补缺省 case_id，严格核对已知 ID。无法识别的描述性合同由执行者逐项检查。 |

文本和文件名都可包含中文、空格与换行。工作目录中的提取文本对应行号。PDF 按换页符划分页段，HTML 为移除脚本和样式后的文本，DOCX 只读正文。文本按 UTF-8、带 BOM 的 UTF-16 或 GB18030 尝试。默认每件取 8 MiB、全批 128 MiB 文本预算，可用 `text_mib` 和 `batch_mib` 调整，文件哈希始终流式读完整字节。缺少 PDF 工具、加密件、扫描图像、压缩包和其他二进制可能只有哈希。切勿从文件名补正文。脚本不自动解包，不做 OCR。

## 故障、恢复和维护

- 退出 0 表示命令执行结束，仍应检查 `issues.json` 和状态。退出 2 表示缺可归档内容、校验或命令失败。权限不足、链接和特殊设备被记录并跳过。源内容变化、缺空间、解析失败时保留已写结果，处理原因后用相同计划重跑。目录内请避免并发写入。
- 同路径同内容会校验复用，异内容默认加摘要后缀保留双方。执行 `--verify` 独立重算，受管件损坏或缺件时，沿用原参数中的三个目录并加 `--repair`，不要另传计划。需保留原始输入和未改动的已存计划。损坏件隔离至 `quarantine/`，校验副本后再替换。修复会刷新结果，应重新执行合同收口。来源有变时另开批次。
- 回退使用原输入、上次 `settings.json` 和新空目录重建。`restore` 可为每个所需原路径单独写出文件。修改计划时旧路径可能保留，见 `previous_paths`。本工具不清理原文件，也不复制访问控制列表。
- 维护入口为 `run.py`，`sources.py` 维护抽取和标签词表，`catalog.py` 维护实体映射，`retrieval.py` 维护索引，`storage.py` 管理核验和写入，`contract.py` 做结构检查。随附资源和测试数据生成逻辑均为本项目自编。改动后运行 `python selftest.py` 验证。
