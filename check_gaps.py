"""Same declarations with a file available, absent, restricted or moved. Offline."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys


def test(folder, mode):
    src,work,out = [folder / x for x in ("input","work","output")]
    for d in (src,work,out):
        d.mkdir(parents=True)
    def save(path, text):
        path.write_text(text if isinstance(text,str) else json.dumps(text),encoding="utf8")
    def read(name):
        return json.loads((out / name).read_text(encoding="utf8"))
    save(src/"case.json", {"case_id":"series"})
    register = ["name,path,sha"]
    for name in "ABCD":
        body = ("field note " + name).encode()
        filename = name+".txt"
        register.append(",".join([name,filename,sha256(body).hexdigest()]))
        if name=="B" and mode=="missing":
            continue
        displaced = name == "B" and mode in ("moved", "occupied")
        (src / ("copy.txt" if displaced else filename)).write_bytes(body)
    if mode == "occupied":
        (src/"B.txt").write_bytes((src/"C.txt").read_bytes())
    save(src/"register.csv","\n".join(register))
    save(src/"events.csv","id,doc,previous\nr1,A,\nr2,B,r1\nr3,C,r2\nr4,D,r3")
    save(src/"names.csv","name,alias\nB,notebook\nC,notebook")
    save(src/"credit.csv","alias,project\nnotebook,X")
    save(src/"owner.csv","path,owner\nB.txt,archive-B")
    plan = dict(skip=["B.txt"] if mode=="restricted" else [],
                registry={"from":"register.csv","id":"name","source":"path","sha256":"sha"},
                tables=[{"source":"credit.csv","key":"alias","fields":{"project":"project"}},
                        {"source":"names.csv","key":"name","aliases":"alias"}],
                versions={"from":"events.csv"}, queries=[{"alias":"notebook"},{"event":"r4"}],
                restore=[{"doc":"B","path":"restore/B.txt"}])
    if mode == "occupied":
        plan["tables"] += [{"source":"owner.csv", "key":"path","fields":{"guessed":"owner"}},
                           {"source":"owner.csv", "key":"path","by":"registered","fields":{"owner":"owner"}}]
        plan["queries"].append({"alias":"B.txt"})
    save(work/"plan.json", plan)
    cmd = [sys.executable, "-B", Path(__file__).with_name("run.py").resolve(),
           "--input",src,"--work",work,"--output",out]
    for args in (["--plan",work/"plan.json"], ["--verify"]):
        subprocess.run(cmd+args, check=True, stdout=subprocess.PIPE)
    coverage = {r["id"]:r for r in read("coverage.json")}
    docs = {r["id"]:r for r in read("documents.json")}
    assert set(coverage)==set("ABCD")
    assert all("project" not in d["metadata"] for d in docs.values())
    assert docs["C"]["successor"]=="D"
    assert read("relations.json")["chain_tips_not_necessarily_current"]==["r4"]
    assert docs["C"]["ambiguous_aliases"]["notebook"]==["B","C"]
    if mode == "occupied":
        assert all("guessed" not in d["metadata"] for d in docs.values())
        assert [k for k,d in docs.items() if d["metadata"].get("owner")=="archive-B"] == ["B"]
        assert {h["doc"] for h in read("searches.json")[2]["hits"]} == {"B","C"}
        assert "B.txt" not in docs["B"]["copies"] and "B.txt" in docs["C"]["copies"]
    assert read("searches.json")[1]["hits"][0]["doc"]=="D"
    restore, = [r for r in read("recovery.json") if r["kind"]=="requested_restore"]
    if mode in ("missing","restricted"):
        assert "B" not in docs and not coverage["B"]["target"]
        assert not docs["C"]["predecessors"] and not docs["A"]["successors"]
        assert read("relations.json")["unavailable_events"][0]["id"]=="r2"
        assert read("relations.json")["available_fragment_ends"]==["r1","r4"]
        assert not restore["verified"] and not (out/"restore/B.txt").exists()
    else:
        assert docs["C"]["predecessor"]=="B" and docs["A"]["successor"]=="B"
        assert restore["verified"] and (out/"restore/B.txt").read_bytes()==b"field note B"
    print(mode, len(docs),"archived, 4 accounted for, no false alias join, C to D verified")


def shared(folder):
    src,work,out = [folder / x for x in ("input","work","output")]
    (src/"files").mkdir(parents=True)
    work.mkdir()
    (src/"case.json").write_text('{"case_id":"shared"}',encoding="utf8")
    (src/"files/log.txt").write_bytes(b"station C")
    (src/"register.csv").write_text("id,path\nB,log.txt\nC,log.txt\nB,old.txt\n",encoding="utf8")
    (src/"owner.csv").write_text("path,owner\nfiles/log.txt,B-lab\n",encoding="utf8")
    plan = dict(registry={"from":"register.csv","id":"id","source":"path","prefix":"files"},
                tables=[{"source":"owner.csv","key":"path","by":"registered","fields":{"owner":"owner"}}])
    (work/"plan.json").write_text(json.dumps(plan),encoding="utf8")
    cmd = [sys.executable,"-B",Path(__file__).with_name("run.py").resolve(),
           "--input",src,"--work",work,"--output",out]
    subprocess.run(cmd+["--plan",work/"plan.json"], check=True, stdout=subprocess.PIPE)
    doc, = json.loads((out/"documents.json").read_bytes())
    assert doc["id"]=="C" and "owner" not in doc["metadata"]
    assert any(row["kind"]=="ambiguous_key" for row in json.loads((out/"issues.json").read_bytes()))
    print("Duplicate registration with a shared prefixed path prevented a false join")


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        for scenario in ("available","missing","restricted","moved","occupied"):
            test(Path(tmp)/scenario,scenario)
        shared(Path(tmp)/"shared")
