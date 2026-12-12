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
    docs = get(out / "documents.json")
    assert all(not x["missing"] and x["provenance"]["batch"]["column"] == "批号" for x in docs)
    rel = get(out / "relations.json")
    assert rel["versions"][1]["comparison"]["bytes_equal"]
    assert "附图" in rel["versions"][2]["comparison"]["diff_excerpt"]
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

    def counts(predicted):
        return {"tp": len(predicted & gold), "fp": len(predicted - gold), "fn": len(gold - predicted)}

    return {"fixture": "synthetic, not platform cases", "primary_files": len(paths),
            "same_basename": counts(baseline), "sha256": counts(pairs), "catalog_documents": len(docs),
            "query_checks": 4, "repair_verified": True, "idempotent": True, "contract_type_guard": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", type=Path, help="save example to a new directory")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("disable -O to enable assertions")
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(test(args.keep or Path(tmp)), indent=2))
