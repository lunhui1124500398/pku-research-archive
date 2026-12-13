"""An offline example for a textile archive. Uses disposable files and the installed CLI."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def put(path, value):
    path.write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), encoding="utf-8")


def demo(folder):
    src, work, out = [folder / s for s in ("input", "work", "output")]
    for path in (src, work, out):
        path.mkdir()
    put(src / "case.json", {"case_id": "textiles", "deliver": ["cards.tsv"],
                            "output_contract": {"required": ["case_id", "entries", "status"]}})
    put(src / "task.md", "Return each request once. Quote the exact line for located cards. Deliver cards.tsv.")
    put(src / "orders.csv", "request,design\n01,linen\n02,hemp")
    put(src / "card.txt", "Swatch record\nLinen is dyed indigo.\nA separate note says violet.")
    rule = {"ids": [{"from": "orders.csv", "key": "request", "to": "result.json#/entries", "as": "ticket"}],
            "files": [{"from": "case.json#/deliver"}],
            "quotes": [{"in": "result.json#/entries", "source": "location", "quote": "verbatim",
                        "when": {"state": "located"}}]}
    plan = {"documents": {"L": "card.txt"}, "delivery": rule}
    put(work / "plan.json", plan)
    cmd = [sys.executable, "-B", str(Path(__file__).with_name("run.py")), "--input", str(src),
           "--work", str(work), "--output", str(out)]

    def cli(*args, rc=0):
        p = subprocess.run([*cmd, *map(str, args)], capture_output=True, encoding="utf-8")
        if p.returncode != rc:
            raise AssertionError((p.returncode, p.stdout, p.stderr))
        return json.loads(p.stdout)

    cli("--plan", work / "plan.json")
    found = {"ticket": "01", "state": "located", "location": "card.txt#L2", "verbatim": "dyed indigo"}
    absent = {"ticket": "02", "state": "no_match", "note": "No hemp swatch supplied"}
    answer = {"case_id": "textiles", "status": "partial", "entries": [found, absent]}
    put(work / "answer.json", answer)
    missing = cli("--finalize", work / "answer.json", rc=2)
    assert missing["delivery"]["findings"][0]["path"] == "cards.tsv"
    partial = cli("--finalize", work / "answer.json", "--partial", "Cards table awaits handover")
    assert partial["verification"]["delivery_status"] == "partial"
    assert cli("--verify")["delivery_status"] == "partial"
    put(out / "cards.tsv", "id\ttype\nL\tlinen")
    changed = cli("--verify", rc=2)
    assert not changed["ok"]

    for rows, failure in (([found, dict(absent, ticket="01")], "ids"),
                          ([dict(found, verbatim="violet"), absent], "quotes")):
        put(work / "answer.json", dict(answer, entries=rows))
        rejected = cli("--finalize", work / "answer.json", rc=2)
        assert [i["rule"] for i in rejected["delivery"]["findings"]] == [failure]
    put(work / "answer.json", answer)
    complete = cli("--finalize", work / "answer.json")
    assert complete["verification"]["delivery_status"] == "passed"
    assert "cards.tsv" in complete["verification"]["final_paths"]
    assert cli("--verify")["delivery_status"] == "passed"
    put(out / "cards.tsv", "id\ttype\nL\tchanged after handover")
    assert not cli("--verify", rc=2)["ok"]

    # A second work order names a custom TSV as its answer, and contains a JSON key with a slash.
    src2, work2, out2 = [folder / s for s in ("input2", "work2", "output2")]
    for path in (src2, work2, out2):
        path.mkdir()
    put(src2 / "case.json", {"case_id": "swatch-ledger", "card/IDs": ["001", "010"]})
    put(src2 / "cloth.txt", "plain weave")
    put(work2 / "plan.json", {"documents": {"W": "cloth.txt"}, "delivery": {
        "ids": [{"from": "case.json#/card~1IDs", "key": None, "to": "ledger.tsv", "as": "번호"}]}})
    cmd = [sys.executable, "-B", str(Path(__file__).with_name("run.py")), "--input", str(src2),
           "--work", str(work2), "--output", str(out2)]
    cli("--plan", work2 / "plan.json")
    put(out2 / "ledger.tsv", "번호\n010\n001")
    put(work2 / "answer.json", {"case_id": "swatch-ledger", "ledger": "ledger.tsv"})
    other = cli("--finalize", work2 / "answer.json")
    assert other["verification"]["delivery_status"] == "passed"
    assert "ledger.tsv" in cli("--verify")["final_paths"]


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        demo(Path(tmp))
    print("Textile example passed: missing and amended table, repeated ID, wrong line, honest no-match.")
