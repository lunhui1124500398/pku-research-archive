"""Small-batch direct byte comparison and a static, portable handover page."""
from collections import Counter
from hashlib import sha256
from html import escape
from itertools import combinations
from pathlib import PurePosixPath
from urllib.parse import quote


def compare(root, manifest, safe):
    paths = {r["source"]:r for r in manifest if r.get("role")=="document" and r.get("state")=="ok"}
    result = dict(files=len(paths), universe=sorted(paths), compared_pairs=0,
                  meaning="byte identity only, no inference of common authorship or edition")
    if len(paths)>128 or sum(r["bytes"] for r in paths.values())>64*1024*1024:
        return dict(result, status="skipped_size_limit")
    if len(paths)<2:
        return dict(result, status="insufficient_files")
    data = {}
    for path in sorted(paths):
        try:
            content = safe(root, path, native=True).read_bytes()
        except (ValueError,OSError):
            return dict(result, status="unavailable", path=path)
        if sha256(content).hexdigest()!=paths[path]["sha256"]:
            return dict(result, status="source_drift", path=path)
        data[path] = content
    keys = ("true_match","false_merge","missed_copy","true_distinct")
    counts = {label:dict.fromkeys(keys,0) for label in ("basename","sha256")}
    differences = []
    for a,b in combinations(data,2):
        result["compared_pairs"] += 1
        actual = data[a]==data[b]
        predictions = dict(basename=PurePosixPath(a).name==PurePosixPath(b).name,
                           sha256=paths[a]["sha256"]==paths[b]["sha256"])
        for method, prediction in predictions.items():
            counts[method][keys[(0 if prediction else 2)+(0 if actual else 1)]] += 1
        if any(v!=actual for v in predictions.values()):
            differences.append(dict(left=a,right=b,bytes_equal=actual,**predictions))
    return dict(result,status="compared",counts=counts,disagreements=differences)


def page(data, audit):
    """No active content. Only link fixed reports, never an untrusted original."""
    def esc(v):
        return escape(str(v),quote=True)
    def text_list(items):
        return "、".join(map(esc,items)) or "—"
    def table(labels,content):
        return ('<div class="scroll"><table><thead><tr>' +
                ''.join('<th>'+esc(col)+'</th>' for col in labels) +
                '</tr></thead><tbody>' +
                ''.join('<tr>'+''.join('<td>'+str(cell)+'</td>' for cell in row)+'</tr>' for row in content) +
                '</tbody></table></div>')
    docs, rows = data["documents"], data["coverage"]
    titles = {d["id"]:d["metadata"].get("title",d["registered_name"]) for d in docs}
    receipts = data["restored"]
    archived = sum(bool(r["target"]) for r in rows)
    opening = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
    <title>科研资料交接</title><style>
    *{box-sizing:border-box}body{font:15px/1.65 system-ui,sans-serif;color:#1e3440;background:#f4f6f5;margin:0}
    main{max-width:1120px;margin:auto;padding:36px 5% 64px}header{border-top:5px solid #12615a}
    h1{font-size:2rem;letter-spacing:.04em;margin:16px 0 4px}h2{font-size:1.23rem;margin:32px 0 8px}
    a{color:#116a62;text-underline-offset:4px}nav{display:flex;flex-wrap:wrap;gap:6px 18px}
    p{margin:6px 0 14px}small{font-size:13px;color:#506677}
    .stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));margin-top:20px;background:#133d40;color:#f1fcfa}
    .stats div{padding:16px 20px}.stats b{display:block;font-size:25px;font-variant-numeric:tabular-nums}
    .scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;min-width:570px;background:white;font-size:14px}
    th{text-align:left;background:#ddeae7;font-weight:600;white-space:nowrap}td,th{padding:10px 12px;vertical-align:top;border-bottom:1px solid #e0e9e8}
    td,summary,small{overflow-wrap:anywhere}summary{cursor:pointer;color:#135e56}td:first-child{min-width:68px}
    details{margin:8px 0}blockquote{margin:7px 0 15px;padding:6px 12px;border-left:3px solid #479b89;background:white}
    @media print{body{background:white}main{padding:0}.scroll{overflow:visible}table{min-width:0;font-size:10px}tr{break-inside:avoid}}
    </style><main><header><h1>科研资料交接</h1>"""
    h = [opening, '<p>工单 '+esc(data["case_id"])+' · 入库阶段记录，最终结论请按任务要求查看 result.json。</p></header>']
    links = [("coverage.json","逐项清单"),("documents.json","元数据依据"),("versions.json","版本"),
             ("searches.json","检索"),("recovery.json","恢复"),("changes.jsonl","操作日志"),("byte-audit.json","副本对照")]
    h.append('<nav>'+''.join(f'<a href="{quote(path)}">{title}</a>' for path,title in links)+'</nav>')
    metrics = [(f"{archived} / {len(rows)}","入库 / 已识别编号"),(len({d["sha256"] for d in docs}),"不同内容"),
               (len(data["searches"]),"已运行检索"),(len(receipts),"指定恢复成功")]
    h.append('<section class="stats">'+''.join(f'<div><b>{n}</b>{k}</div>' for n,k in metrics)+'</section>')
    h.append('<h2>逐件核对</h2>')
    def row(r):
        source = esc(r.get("source") or "—")
        title = esc(titles.get(r["id"], "未入库"))
        state = {"archived":"已入库","archived_from_copy":"按摘要找回","restricted":"受限",
                 "copy_failed":"复制失败","unavailable":"待核实"}[r["status"]]
        if r["source"]!=r.get("registered"):
            source += '<br><small>登记 '+esc(r.get("registered") or "—")+'</small>'
        if r.get("sha256"):
            title+= '<details><summary>SHA-256</summary><small>'+esc(r["sha256"])+'</small></details>'
        if r.get("ambiguous_aliases"):
            title+= '<small>旧名有歧义，见 aliases.json</small>'
        return (esc(r["id"]),title,state,source,esc(r.get("target") or "—"),text_list(r.get("successors",[])))
    h.append(table(["编号","题名或登记名","状态","实际来源","入库路径","直系后项"], map(row,rows)))
    h.append('<h2>待查与例外</h2>')
    h.append('<p>事件断口 '+text_list([e["id"] for e in data["relations"]["unavailable_events"]])+
             '。只按明示记录连边，不能由链尾判定现行版。</p>')
    counts = Counter(i["kind"] for i in data["issues"])
    h.append('<p>'+('　'.join(f'{esc(k)} × {v}' for k,v in counts.items()) or "未记异常")+
             '　<a href="issues.json">核查明细与处理建议</a></p>')
    h.append('<h2>同批文件逐字节复算</h2>')
    if audit["status"]=="compared":
        h.append(f'<p>同一批可读的 {audit["files"]} 份文档与副本，共 {audit["compared_pairs"]} 对。'
                 '逐字节比较作为参照。只判内容完全一致，不能据此合并登记身份或推断版本。</p>')
        h.append(table(["方法","识别副本","误并","漏认","正确区分"],
                       [(label,*[c[k] for k in ("true_match","false_merge","missed_copy","true_distinct")])
                        for key,label in [("basename","同文件名"),("sha256","同完整摘要")] for c in [audit["counts"][key]]]))
        for d in audit["disagreements"][:5]:
            h.append('<p>'+esc(d["left"])+' ／ '+esc(d["right"])+' · '+
                     ("逐字节相同" if d["bytes_equal"] else "内容不同")+'</p>')
    else:
        h.append('<p>未进行对照，原因见 byte-audit.json · '+esc(audit["status"])+'</p>')
    h.append('<h2>检索回查</h2><p>以下仅作定位，证据含义与授权范围须另核。</p>')
    for s in data["searches"]:
        q=s["query"]
        if isinstance(q,dict):
            detail = q.get("q") or q.get("alias") or q.get("event") or "、".join(map(str,q.get("terms") or [])) or "—"
            if detail=="—" and q.get("filters"):
                detail = "、".join(f"{name} = {v}" for name,v in q["filters"].items())
            label = " · ".join(str(v) for v in (q.get("id"), detail) if v)
        else:
            label=q
        h.append('<details><summary>'+esc(label)+' · '+str(s["total"])+' 件</summary>')
        for hit in s["hits"][:5]:
            h.append('<b>'+esc(hit["doc"])+'</b> '+esc(hit["source"]))
            for e in hit["evidence"][:1]:
                h.append('<blockquote>'+esc(e["quote"])+'<br><small>'+esc(e["locator"])+'</small></blockquote>')
        h.append('</details>')
    h.append('<p><small>仅展示前五项。核验时将原件、输出目录与工具一起交接，运行 run.py --verify。'
             '保护原始清单，校验摘要不提供数字签名。</small></p></main></html>')
    return "\n".join(h)
