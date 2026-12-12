"""Offline reproducible smoke test and same-batch filename baseline; no official data."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def get(p):
    return json.loads(p.read_text(encoding="utf8"))


def put(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf8")


def test(base):
    root, work, out = [base / p for p in ("input", "work", "output")]
    plan = work / "plan.json"
    if any(p.exists() for p in (root, work, out)):
        raise ValueError("choose a new test directory")
    a, b, c, d = ("甲组/报告.md", "乙组/报告.md", "备份/复制 #1.md", "甲组/报告_v2.md")
    put(root / a, "标题：样品甲\n作者：周某\n高温组呈琥珀色。\n")
    put(root / b, "标题：样品乙\n作者：吴某\n低温组呈蓝色。\n")
    (root / c).parent.mkdir()
    (root / c).write_bytes((root / a).read_bytes())
    put(root / d, "标题：样品甲\n作者：周某\n高温组呈琥珀色。附图已补。\n")
    put(root / "注册表.csv", "编号,批号,旧名\nA,071,旧甲|甲本\nB,072,旧乙\nC,073,修订稿\n")
    put(root / "登记.txt", "甲本首次登记\n仅更新标签，附件未变\n修订稿补充图示\n")
    put(root / "名单.tsv", "键\t原址\t摘要\t批次\nA\t遗失的记录.txt\t" + digest(root / a) + "\t07\n")
    put(root / "禁止/内部.txt", "forbidden")
    put(root / "case.json", {"case_id": "demo", "output_contract": {
        "required": ["case_id", "answer"], "properties": {"answer": {"type": "string"}}}})
    settings = {"skip": ["禁止"], "template": "library/{batch}/{id}{ext}",
                "documents": {"A": {"source": "丢失.md", "expected_sha256": digest(root / a)},
                              "B": b, "C": d},
                "tables": [{"source": "注册表.csv", "key": "编号", "fields": {"batch": "批号"},
                            "aliases": "旧名"}],
                "required": ["title", "authors", "batch"],
                "versions": [{"id": "r1", "doc": "A", "evidence": "登记.txt#L1"},
                             {"id": "r2", "doc": "A", "previous": "r1", "evidence": "登记.txt#L2"},
                             {"id": "r3", "doc": "C", "previous": "r2", "evidence": "登记.txt#L3",
                              "kind": "content"}],
                "queries": [{"q": "旧甲", "scope": "alias"}, {"q": "蓝色", "scope": "body"},
                            {"terms": ["高温", "附图"], "mode": "all", "filters": {"batch": "073"}},
                            {"q": "不存在的颜色"}],
                "restore": [{"doc": "A", "path": "restored/丢失.md"}]}
    put(plan, settings)

    def run(*arguments, rc=0):
        p = subprocess.run([sys.executable, str(Path(__file__).with_name("run.py")), "--input", str(root),
                            "--work", str(work), "--output", str(out), *map(str, arguments)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode != rc:
            raise RuntimeError((p.stdout + p.stderr).decode("utf8", "replace"))
        return json.loads(p.stdout)

    run("--inspect", "--plan", plan)
    assert not out.exists() and "内部.txt" not in (work / "inspect.json").read_text(encoding="utf8")
    result = run("--plan", plan)
    assert result["verified"] and result["status"] == "partial" and result["archived"] == 3
    audit = get(out / "byte-audit.json")
    assert audit["compared_pairs"] == 6 and audit["files"] == 4
    assert audit["counts"]["basename"] == dict(true_match=0,false_merge=1,missed_copy=1,true_distinct=4)
    assert audit["counts"]["sha256"] == dict(true_match=1,false_merge=0,missed_copy=0,true_distinct=5)
    assert run("--verify")["pairs_rechecked"]==6
    page = out / "review-batch.html"
    original = page.read_bytes()
    assert "内部.txt" not in original.decode("utf8")
    page.write_bytes(original + b"!")
    assert not run("--verify",rc=2)["ok"]
    page.write_bytes(original)
    docs = get(out / "documents.json")
    assert all(not x["missing"] and x["provenance"]["batch"]["column"] == "批号" for x in docs)
    rel = get(out / "relations.json")
    assert rel["versions"][1]["comparison"]["bytes_equal"]
    assert "附图" in rel["versions"][2]["comparison"]["diff_excerpt"]
    assert get(out / "versions.json")[1]["next_docs"] == ["C"]
    assert docs[0]["predecessor"] is None and docs[0]["successor"] == "C"
    assert docs[2]["predecessor"] == "A" and not docs[2]["successors"]
    nav = run("--search", '{"event":"r2"}', "--search", '{"alias":"旧甲"}')
    assert nav[0]["total"] == 1 and nav[0]["hits"][0]["events"][0]["next_events"] == ["r3"]
    assert nav[1]["hits"][0]["event_ids"] == ["r1", "r2"]
    assert [x["hits"][0]["doc"] if x["total"] else None
            for x in get(out / "searches.json")] == ["A", "B", "C", None]
    assert get(out / "recovery.json")[-1]["ok"] and digest(out / "restored/丢失.md") == digest(root / a)
    paths = [a, b, c, d]
    gold = {frozenset((a, c))}
    baseline = {frozenset(pair) for pair in itertools.combinations(paths, 2)
                if Path(pair[0]).name == Path(pair[1]).name}
    pairs = {frozenset(pair) for group in rel["byte_identical_sources"].values()
             for pair in itertools.combinations(group, 2)}
    assert pairs == gold
    run("--plan", plan)
    assert all(json.loads(x)["action"] == "reused_verified"
               for x in (out / "changes.jsonl").read_text(encoding="utf8").splitlines())
    target = out / "library/071/A.md"
    put(target, "damaged")
    put(out / "index.sqlite", "broken index")
    assert not run("--verify", rc=2)["ok"]
    run("--repair")
    assert digest(target) == digest(root / a)
    assert {"index_replaced", "repaired_output"} <= {r["kind"] for r in get(out / "recovery.json")}
    assert run("--verify")["queries_replayed"] == 4
    answer = work / "answer.json"
    put(answer, {"answer": []})
    assert run("--finalize", answer, rc=2)["contract"]["schema_errors"]
    put(answer, {"answer": "自测示意"})
    run("--finalize", answer)
    assert get(out / "result.json") == {"case_id": "demo", "answer": "自测示意"}
    # The same source batch, different work order. Keep the original example untouched.
    work, out = base / "mapped-work", base / "mapped-output"
    mapped = work / "plan.json"
    put(mapped, {"skip": ["禁止"], "template": "files/{name}", "restore_gaps": "restore/{name}",
                 "registry": {"from": "名单.tsv", "id": "键", "source": "原址", "sha256": "摘要",
                              "fields": {"batch": "批次"}},
                 "exports": {"handoff.json": {"from": "documents", "key": "id", "given": "registered",
                                              "real": "source", "batch": "metadata.batch"}},
                 "result": {"answer": "@documents.0.metadata.title", "rows": "@handoff.json"}})
    run("--plan", mapped)
    put(out / "notes.txt", "备注")
    run("--finalize", "--include", "notes.txt")
    assert run("--verify")["ok"]
    doc = get(out / "result.json")["rows"][0]
    assert doc["given"] == "遗失的记录.txt" and doc["real"] in (a, c) and doc["batch"] == "07"
    assert digest(out / "files/遗失的记录.txt") == digest(out / "restore/遗失的记录.txt") == digest(root / a)
    for file in ("handoff.json", "notes.txt", "result.json"):
        path = out / file
        old = path.read_bytes()
        path.write_bytes(old + b" ")
        assert any(x.get("path") == file for x in run("--verify", rc=2)["errors"])
        path.write_bytes(old)
    assert run("--verify")["ok"]

    def counts(predicted):
        return {"tp": len(predicted & gold), "fp": len(predicted - gold), "fn": len(gold - predicted)}

    return {"fixture": "synthetic, not platform cases", "primary_files": len(paths),
            "same_basename": counts(baseline), "sha256": counts(pairs), "catalog_documents": len(docs),
            "query_checks": 4, "repair_verified": True, "idempotent": True, "contract_type_guard": True,
            "registry_recovery": True, "final_mutations_detected": 3, "direct_navigation": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", type=Path, help="save example to a new directory")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("disable -O to enable assertions")
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(test(args.keep or Path(tmp)), indent=2))
