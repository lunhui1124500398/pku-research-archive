"""Research library recovery. Python 3.9+, standard library, offline."""
import sys
sys.dont_write_bytecode = True
import argparse
import datetime
import json
import os
from pathlib import Path
import tempfile
import traceback
import zipfile

import bridge
import batch
import contract
import delivery
import navigation
from catalog import make_catalog, relations
from retrieval import build, search, signature
from sources import candidates, extract, inventory, norm, sha
from storage import (csv_catalog, destination, jsonl, place, read, safe, verified_copy,
                     verify, write)


def show(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def timestamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def preflight(rows, previous, out):
    """Before writing anything in the batch, compare the current input to both retained records."""
    changes = []
    before = previous["sources"]
    try:
        path = safe(out, "manifest.jsonl")
        actual, expected = sha(path), previous["artifacts"]["manifest.jsonl"]
        if actual != expected:
            changes.append({"change": "manifest_modified", "path": "manifest.jsonl",
                            "expected": expected, "actual": actual})
        else:
            with path.open(encoding="utf-8") as f:
                recorded = [json.loads(line) for line in f if line.strip()]
            original = {r["source"]: r["sha256"] for r in recorded if
                        r.get("state") == "ok" and r.get("type") == "file"}
            if original != before:
                changes.append({"change": "manifest_disagrees_with_seal", "path": "manifest.jsonl"})
    except (ValueError, OSError, KeyError) as e:
        changes.append({"change": "manifest_unavailable", "path": "manifest.jsonl", "reason": str(e)})
    current = {r["source"]: r for r in rows}
    now = {p: r["sha256"] for p, r in current.items() if r["state"] == "ok" and r["type"] == "file"}
    for p in sorted(set(before) | set(now)):
        if before.get(p) == now.get(p):
            continue
        kind = "added" if p not in before else "missing" if p not in current else (
            "unavailable" if p not in now else "changed")
        changes.append({"change": kind, "path": p, "expected": before.get(p), "actual": now.get(p),
                        "reason": current.get(p, {}).get("reason")})
    return changes


def scan(root, work, plan, warn, rows):
    files = {}
    texts = {}
    saved = {}
    remaining = int(plan.get("batch_mib", 128)) * 1048576
    cap = int(plan.get("text_mib", 8)) * 1048576
    if cap <= 0 or remaining <= 0:
        raise ValueError("text_mib and batch_mib must be positive integers")
    for r in rows:
        p = r["source"]
        if r["state"] != "ok":
            warn(r["state"], source=p, reason=r["reason"],
                 action="respect exclusion" if r["state"] == "excluded" else "check access, request safe copy")
            continue
        if r["type"] != "file":
            continue
        files[p] = r
        h = r["sha256"]
        try:
            if h not in saved:
                if remaining > 0:
                    saved[h] = extract(root / p, min(cap, remaining))
                    remaining -= len(saved[h][0].encode())
                else:
                    saved[h] = "", "hash", "batch text limit"
            text, engine, note = saved[h]
            r.update(parser=engine, text_chars=len(text))
            if note:
                r["limitation"] = note
            if text:
                rel = f"text/{h}.txt"
                cache = safe(work, rel)
                if not cache.exists() or cache.read_text(encoding="utf-8") != text:
                    write(cache, text)
                r["work_text"] = rel
                texts[p] = text
        except Exception as e:
            r["limitation"] = f"text extraction failed: {e}"
    case = {}
    if "case.json" in files:
        try:
            case = read(root / "case.json")
            if not isinstance(case, dict):
                raise ValueError("case.json must be object")
        except ValueError as e:
            warn("case_error", reason=str(e))
            case = {}
    summary = {"case_id": case.get("case_id"), "output_contract": case.get("output_contract"),
               "files": [{**r, "candidates": candidates(texts.get(p, ""), p),
                          "preview": texts.get(p, "")[:300]} for p, r in files.items()],
               "other_entries": [r for r in rows if r["source"] not in files]}
    write(safe(work, "inspect.json"), summary)
    return rows, files, texts, case


def drill(work, out, docs, texts, events, searches, sig):
    d = min((d for d in docs if d["target"]), key=lambda d: d["bytes"])
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        path = Path(tmp) / "test-copy"
        source = safe(out, d["target"])
        verified_copy(source, path, d["sha256"])
        with path.open("ab") as f:
            f.write(b"\x00")
        corrupt = sha(path)
        if corrupt == d["sha256"]:
            raise ValueError("corruption not detected")
        path.unlink()
        verified_copy(source, path, d["sha256"])
        restored = sha(path)
        clone = Path(tmp) / "rebuilt.sqlite"
        engine = build(clone, docs, texts, events)
        same = signature(clone) == sig
        replay = all(search(clone, q["query"]) == q for q in searches)
        return {"kind": "isolated_drill", "source": d["target"], "doc": d["id"],
                "injected": "append one byte to disposable copy, detect, delete and restore",
                "expected": d["sha256"], "damaged_sha256": corrupt, "restored_sha256": restored,
                "index_rebuilt": engine, "logical_index_equal": same, "query_replay_equal": replay,
                "queries": len(searches), "ok": restored == d["sha256"] and same and replay}


def produce(args, root, work, out, plan):
    issues, changes, recovery = [], [], []
    started = timestamp()

    def warn(kind, **fields):
        issues.append({"kind": kind, **fields})

    previous = read(safe(out, "seal.json")) if not args.inspect and (out / "seal.json").exists() else {}
    rows = inventory(root, plan.get("skip", []))
    if previous:
        changes_found = preflight(rows, previous, out)
        if changes_found:
            notice = {"ok": False, "status": "blocked", "case_id": previous.get("case_id"),
                      "operation": "repair" if args.repair else "rerun", "time_utc": started,
                      "differences": changes_found,
                      "action": "No output changed. Review differences and start a new work/output pair."}
            write(safe(work, "preflight_failed.json"), notice)
            show(notice)
            return 2
    rows, files, texts, case = scan(root, work, plan, warn, rows)
    case_id = case.get("case_id", plan.get("case_id"))
    if args.inspect:
        show({"case_id": case_id, "files": len(files), "issues": issues[:12],
              "inspect": str(work / "inspect.json"), "fields": contract.required(case.get("output_contract"))})
        return 0
    out.mkdir(parents=True, exist_ok=True)
    if previous and previous.get("case_id") != case_id:
        raise ValueError("different case_id: use a fresh output directory")
    write(out / "manifest.jsonl", jsonl(rows))
    write(out / "result.json", {"case_id": case_id, "status": "partial", "stage": "scanned",
                                "source_inventory": "manifest.jsonl", "issues": issues})
    write(out / "settings.json", plan)
    plan = bridge.expand(plan, texts, warn)
    docs, ambiguous = make_catalog(plan, files, texts, warn)
    rel = relations(plan, files, texts, docs, ambiguous, warn)
    saved, used = {}, {}
    repairable = previous.get("managed", {}) if args.repair else {}

    def admit(src, target, d, operation):
        try:
            rec = place(out, src, target, d["sha256"], used, repairable, warn)
            saved[rec["target"]] = d["sha256"]
            rec.update(operation=operation, doc=d["id"], source=src.relative_to(
                root if operation == "archive" else out).as_posix(), at=timestamp())
            changes.append(rec)
            if rec["action"] in ("repaired", "restored_missing"):
                recovery.append({"kind": "repaired_output", **rec})
            return rec
        except (OSError, ValueError) as e:
            warn("copy_failed", doc=d["id"], target=target, reason=str(e),
                 action="resolve access, free space or verify source hash; rerun the same plan")
            changes.append({"operation": operation, "doc": d["id"], "target": target,
                            "action": "failed", "error": str(e), "at": timestamp()})
            return {}

    mapping = {}
    for d in docs:
        p = d["source"]
        if files[p].get("limitation"):
            warn("text_limit", source=p, reason=files[p]["limitation"],
                 action="inspect original or re-extract before using negative search results")
        record = admit(root / p, destination(d, plan), d, "archive")
        d["target"] = record.get("target")
        d.pop("dest", None)
        if "registered_source" in d:
            recovery.append({"kind": "registered_gap", "registered": d["registered_source"],
                             "registered_sha256": d["registered_sha256"], "actual_source": p,
                             "verified": bool(record), **record})
        for source in [p, *d["copies"]]:
            mapping.setdefault(source, []).append({"doc": d["id"], "target": d["target"],
                                                    "role": "primary" if source == p else "exact_copy"})
    by_id = {d["id"]: d for d in docs}
    requests = list(plan.get("restore", []))
    if plan.get("restore_gaps"):
        requests.extend({"doc": d["id"], "path": plan["restore_gaps"]}
                        for d in docs if "registered_source" in d)
    for request in requests:
        d = by_id.get(request["doc"])
        if not d or not d.get("target"):
            warn("restore_failed", doc=request["doc"], request=request, action="check admitted document ID")
            recovery.append({"kind":"requested_restore","request":request,"verified":False,
                             "doc":request["doc"],"reason":"not archived; check availability and permission"})
            continue
        target = destination(d, plan, request["path"])
        rec = admit(safe(out, d["target"]), target, d, "restore")
        recovery.append({"kind": "requested_restore", "request": request, "verified": bool(rec), **rec})
    for r in rows:
        if r["source"] in files:
            r["documents"] = mapping.get(r["source"], [])
            r["role"] = "document" if r["documents"] else (
                "control" if r["source"] in {"case.json", "task.md"} else "unselected_or_support")
    write(out / "manifest.jsonl", jsonl(rows))
    navigation.attach(docs, rel["versions"], plan.get("registry", {}).get("prefix", ""))
    write(out / "documents.json", docs)
    write(out / "versions.json", rel["versions"])
    aliases = [{"alias": a, "doc": d["id"], "source": d["source"], "target": d["target"],
                "event_ids": d["event_ids"], "predecessors": d["predecessors"], "successors": d["successors"],
                "evidence": d["alias_sources"].get(a, a if a in d["copies"] else d["source"]),
                "ambiguous_ids": ambiguous.get(norm(a), [])} for d in docs for a in d["aliases"]]
    write(out / "aliases.json", aliases)
    write(out / "relations.json", rel)
    write(out / "catalog.csv", csv_catalog(docs))
    write(out / "changes.jsonl", jsonl(changes))
    write(out / "tree.txt", "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in sorted(saved)))
    write(out / "issues.json", issues)
    db = safe(out, "index.sqlite")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        pending = Path(tmp) / "build.sqlite"
        engine = build(pending, docs, texts, rel["versions"])
        sig = signature(pending)
        if not db.exists() and "index.sqlite" in previous.get("artifacts", {}):
            recovery.append({"kind": "index_restored", "before": None, "after": sha(pending)})
        if db.exists() and previous.get("artifacts", {}).get("index.sqlite") not in (None, sha(db)):
            old = sha(db)
            saved_db = safe(out, "quarantine/" + old)
            if not saved_db.exists():
                verified_copy(db, saved_db, old)
            if sha(saved_db) != old:
                raise ValueError("index backup mismatch")
            recovery.append({"kind": "index_replaced", "before": old, "after": sha(pending),
                             "quarantine": saved_db.relative_to(out).as_posix()})
        os.replace(pending, db)
    queries = plan.get("queries", [])
    searches = []
    for q in queries:
        try:
            searches.append(search(db, q))
        except Exception as e:
            warn("query_failed", query=q, reason=str(e), action="check query syntax")
    write(out / "searches.json", searches)
    if plan.get("drill", True) and saved:
        try:
            test = drill(work, out, docs, texts, rel["versions"], searches, sig)
            recovery.append(test)
            if not test["ok"]:
                warn("drill_failed", detail=test)
        except Exception as e:
            warn("drill_failed", reason=str(e), action="check archive, temporary storage and index")
    stale = sorted(set(previous.get("managed", {})) - set(saved))
    if stale:
        warn("previous_paths", paths=stale, action="retained; rerun into empty output for clean delivery")
    coverage = navigation.reconcile(plan, docs, issues, recovery)
    write(out / "coverage.json", coverage)
    data = {"documents": docs, "aliases": aliases, "manifest": rows, "versions": rel["versions"],
            "coverage": coverage,
            "relations": rel, "changes": changes, "searches": searches, "issues": issues,
            "recovery": recovery, "restored": [r for r in recovery if r["kind"] == "requested_restore" and r.get("verified")],
            "index": sig, "case_id": case_id}
    exports = bridge.export_rows(out, plan, data, warn, previous)
    audit = batch.compare(root, rows, safe)
    if audit["status"] in ("source_drift", "unavailable"):
        warn("source_changed_before_comparison", source=audit["path"], action="review original and rebuild")
    data["byte_audit"] = audit
    write(out / "byte-audit.json", audit)
    write(out / "review-batch.html", batch.page(data, audit))
    write(out / "recovery.json", recovery)
    write(out / "issues.json", issues)
    reports = ["manifest.jsonl", "documents.json", "versions.json", "relations.json", "aliases.json",
               "catalog.csv", "tree.txt", "coverage.json", "byte-audit.json", "review-batch.html",
               "changes.jsonl", "searches.json", "index.sqlite", "recovery.json", "issues.json", "settings.json",
               *exports]
    if plan.get("package"):
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            bundle = Path(tmp) / "library.zip"
            with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name in sorted([*saved, *reports]):
                    archive.write(safe(out, name), name)
            with zipfile.ZipFile(bundle) as archive:
                if archive.testzip() is not None:
                    raise ValueError("archive CRC mismatch")
            os.replace(bundle, safe(out, "library.zip"))
        reports.append("library.zip")
    seal = {"case_id": case_id, "started_utc": started, "sealed_utc": timestamp(), "index": sig,
            "engine": engine, "managed": saved, "exports": exports,
            "sources": {s: r["sha256"] for s, r in files.items()},
            "artifacts": {**saved, **{k: sha(out / k) for k in reports}}}
    write(out / "seal.json", seal)
    checked = verify(out, root, seal)
    write(out / "verification.json", checked)
    needs_contract = "output_contract" in case
    incomplete = [i for i in issues if i["kind"] not in ("excluded", "recovered_by_hash")]
    result = {"case_id": case_id,
              "status": "partial" if incomplete or not checked["ok"] or needs_contract else "ok",
              "input_files": len(files), "documents": len(docs), "archived": sum(bool(d["target"]) for d in docs),
              "distinct_hashes": len({d["sha256"] for d in docs}), "same_name_conflicts": len(rel["name_collisions"]),
              "version_records": len(rel["versions"]), "queries_executed": len(searches),
              "verified": checked["ok"], "issues_count": len(issues),
              "sources": "manifest.jsonl", "uncertainty": "issues.json", "changes": "changes.jsonl",
              "coverage": "coverage.json", "declared_or_discovered": len(coverage),
              "unarchived_ids": [r["id"] for r in coverage if not r["target"]],
              "artifacts": reports + ["verification.json", "seal.json"]}
    if needs_contract:
        result["pending"] = "Agent must read work order, answer questions and apply original output_contract."
    write(out / "result.json", result)
    answer = result
    if "result" in plan:
        answer = bridge.draft(plan["result"], dict(data, summary=result))
        answer.setdefault("case_id", case_id)
        write(safe(work, "draft.json"), answer)
        seal["draft_ready"] = True
        write(out / "seal.json", seal)
    report = contract.check(case, answer)
    write(out / "contract_check.json", report)
    show({"output": str(out), "status": result["status"], "archived": result["archived"],
          "versions": len(rel["versions"]), "queries": len(searches), "verified": checked["ok"],
          "exports": exports, "draft": str(work / "draft.json") if "result" in plan else None,
          "missing": report["missing_hints"], "schema_errors": report["schema_errors"],
          "unarchived": result["unarchived_ids"], "issues_count": len(issues), "first_issues": issues[:4]})
    return 0 if checked["ok"] and saved else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key, default in (("input", "/input"), ("work", "/app/work"), ("output", "/app/output")):
        ap.add_argument("--" + key, type=Path, default=Path(default))
    ap.add_argument("--plan", type=Path, help="JSON settings from work order")
    ap.add_argument("--include", action="append", default=[], help="also seal a custom output path at finalize")
    ap.add_argument("--partial", metavar="REASON", help="install a documented partial delivery with unresolved checks")
    ap.add_argument("--skip", action="append", default=[], help="forbidden relative path/glob, repeatable")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--inspect", action="store_true", help="scan into work only")
    mode.add_argument("--verify", action="store_true", help="independently re-hash sources and results")
    mode.add_argument("--search", action="append", help="plain text or JSON query; repeatable")
    mode.add_argument("--finalize", type=Path, nargs="?", const=True,
                      help="install reviewed answer JSON (default: work/draft.json)")
    mode.add_argument("--repair", action="store_true", help="repair corrupt managed copies, keeping quarantine")
    args = ap.parse_args()
    if args.include and not args.finalize:
        raise ValueError("--include requires --finalize")
    if args.partial is not None and (not args.finalize or not args.partial.strip()):
        raise ValueError("--partial needs --finalize and a non-empty reason")
    root, work, out = [path.resolve() for path in (args.input, args.work, args.output)]
    if any(a.is_relative_to(b) or b.is_relative_to(a) for a, b in ((root, work), (root, out), (work, out))):
        raise ValueError("input, work and output must be disjoint directories")
    if args.search:
        show([search(safe(out, "index.sqlite"), json.loads(q) if q.lstrip().startswith("{") else q)
              for q in args.search])
        return 0
    if args.verify or args.finalize:
        seal = read(safe(out, "seal.json"))
        if args.skip or args.plan:
            raise ValueError("verify/finalize use the sealed source set; rerun ingest to change exclusions")
        checked = verify(out, root, seal, check_final=not args.finalize)
        if args.finalize:
            if not checked["ok"]:
                write(out / "verification.json", checked)
                show(checked)
                return 2
            case = read(safe(root, "case.json")) if "case.json" in seal["sources"] else {}
            if args.finalize is True and not seal.get("draft_ready"):
                raise ValueError("no result mapping in this batch; supply --finalize /path/to/answer.json")
            answer = read(safe(work, "draft.json") if args.finalize is True else args.finalize)
            answer.setdefault("case_id", seal["case_id"])
            report = contract.check(case, answer)
            if answer["case_id"] != seal["case_id"] or not checked["ok"] or report["schema_errors"]:
                show({"verification": checked, "contract": report})
                return 2
            extra = {}
            attachments = list(args.include)
            settings = read(safe(out, "settings.json"))
            if "delivery" in settings:
                report["delivery"] = review = delivery.check(settings["delivery"], answer, root, out,
                                                             seal["sources"], settings.get("text_mib", 8))
                if not review["ok"] and not args.partial:
                    show(report)
                    return 2
                attachments.extend(review["checked_output_files"])
            if args.partial:
                if "delivery" not in settings or report["delivery"]["ok"]:
                    raise ValueError("--partial applies to unresolved delivery checks; see contract_check.json")
                if str(answer.get("status", "")).casefold() in ("ok", "complete", "completed", "success", "passed"):
                    raise ValueError("answer claims completion; record the outstanding delivery in the answer first")
                report["partial_reason"] = args.partial.strip()
            for name in attachments:
                p = safe(out, name)
                if p.relative_to(out).as_posix() in ("seal.json", "verification.json"):
                    raise ValueError("cannot include a mutable verification record")
                extra[name] = sha(p)
            write(out / "result.json", answer)
            write(out / "contract_check.json", report)
            seal["final"] = {**extra, "result.json": sha(out / "result.json"),
                             "contract_check.json": sha(out / "contract_check.json")}
            seal["finalized_utc"] = timestamp()
            write(out / "seal.json", seal)
            checked = verify(out, root, seal)
            write(out / "verification.json", checked)
            show({"verification": checked, "contract": report})
            if not checked["ok"]:
                return 2
            return 0
        write(out / "verification.json", checked)
        show(checked)
        return 0 if checked["ok"] else 2
    if not root.is_dir():
        raise ValueError("missing input directory")
    work.mkdir(parents=True, exist_ok=True)
    if args.repair:
        settings = safe(out, "settings.json")
        if args.plan or args.skip or sha(settings) != read(safe(out, "seal.json"))["artifacts"]["settings.json"]:
            raise ValueError("repair requires unchanged sealed settings and takes no --plan or --skip")
        plan = read(settings)
    else:
        plan = json.load(sys.stdin) if str(args.plan) == "-" else read(args.plan) if args.plan else {}
    if args.skip:
        plan["skip"] = plan.get("skip", []) + args.skip
    return produce(args, root, work, out, plan)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(2)
