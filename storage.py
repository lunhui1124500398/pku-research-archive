"""Safe relative paths, verified copy/repair, and replayable integrity checks."""
import csv
import io
import json
import os
import re
import shutil
import tempfile
from pathlib import Path, PurePosixPath

from contextlib import closing

import navigation
import batch
from retrieval import compact, connect, search, signature
from sources import link, norm, sha


RESERVED = {"result.json", "manifest.jsonl", "catalog.csv", "documents.json", "changes.jsonl",
            "relations.json", "recovery.json", "issues.json", "searches.json", "index.sqlite",
            "seal.json", "verification.json", "settings.json", "tree.txt", "contract_check.json",
            "aliases.json", "versions.json", "coverage.json", "byte-audit.json", "review-batch.html",
            "quarantine", "library.zip"}


def safe(root, name, native=False):
    rel = PurePosixPath(name)
    portable = not native or os.name == "nt"
    if not rel.parts or (portable and "\\" in name) or rel.is_absolute() or any(
            p in ("..", ".") or (portable and ":" in p) or "\0" in p for p in rel.parts):
        raise ValueError("unsafe relative path: " + repr(name))
    target = root
    for p in rel.parts:
        target = target / p
        if link(target):
            raise ValueError("link refused: " + str(target))
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("outside root")
    return target


def write(path, value):
    text = value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)
    if link(path):
        raise ValueError("refuse linked target")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as f:
        pending = Path(f.name)
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def jsonl(rows):
    return "".join(compact(row) + "\n" for row in rows)


def csv_catalog(docs):
    columns = ["id", "source", "target", "sha256", "bytes", "aliases", "copies", "missing",
               "registered_relative", "source_relative", "event_ids", "predecessor", "successor",
               "predecessors", "successors"]
    fields = sorted({k for d in docs for k in d["metadata"]})
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(columns + ["meta." + key for key in fields])
    for d in docs:
        values = [d.get(k) for k in columns] + [d["metadata"].get(k) for k in fields]
        w.writerow([compact(v) if isinstance(v, (list, dict)) else v for v in values])
    return "\ufeff" + out.getvalue()


def slug(s):
    value = re.sub(r'[\x00-\x1f\\/:*?"<>|]', "_", str(s)).strip(" .")
    return value.encode()[:120].decode("utf8", "ignore") or "unknown"


def destination(d, plan, template=None):
    if template is None and d.get("dest"):
        return d["dest"]
    p = PurePosixPath(d["registered"])
    params = {**d["metadata"], "id": d["id"], "name": p.name, "stem": p.stem,
              "actual_name": PurePosixPath(d["source"]).name,
              "ext": p.suffix, "type": p.suffix.lower().lstrip(".") or "other",
              "sha256": d["sha256"], "sha12": d["sha256"][:12]}
    fmt = template if template is not None else plan.get("template", "library/{type}/{stem}--{sha12}{ext}")
    return re.sub(r"\{([^{}]+)\}", lambda m: slug(params.get(m[1], "unknown"))
                  if m[1] != "ext" else p.suffix, fmt)


def verified_copy(src, dest, expected, replace_hash=None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.stat().st_size > shutil.disk_usage(dest.parent).free:
        raise OSError("insufficient free space")
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        shutil.copyfile(src, tmp)
        if sha(tmp) != expected:
            raise ValueError("staged copy differs from expected hash")
        if replace_hash is not None:
            if link(dest) or sha(dest) != replace_hash:
                raise ValueError("destination changed before repair")
            os.replace(tmp, dest)
        elif dest.exists() or link(dest):
            raise FileExistsError("destination now occupied")
        else:
            # Link exclusively, then release the temporary name. No link to source.
            try:
                os.link(tmp, dest)
            except FileExistsError:
                raise
            except OSError:
                with dest.open("xb") as f, tmp.open("rb") as reader:
                    shutil.copyfileobj(reader, f)
        if sha(dest) != expected:
            raise ValueError("destination differs after writing")
    finally:
        tmp.unlink(missing_ok=True)


def place(out, src, requested, expected, used, repairable, warn):
    dest = safe(out, requested)
    if norm(dest.relative_to(out).parts[0]) in RESERVED:
        raise ValueError("reserved report name")
    original = dest
    info = {"requested": requested, "sha256": expected}
    step = 0
    while True:
        rel = dest.relative_to(out).as_posix()
        taken = norm(rel) in used and used[norm(rel)] != rel
        if not taken and not dest.exists():
            action = "restored_missing" if repairable.get(rel) == expected else "copied"
            verified_copy(src, dest, expected)
            break
        if not taken and dest.is_file():
            before = sha(dest)
            if before == expected:
                action = "reused_verified"
                break
            if step == 0 and repairable.get(rel) == expected:
                saved = safe(out, "quarantine/" + before)
                if not saved.exists():
                    verified_copy(dest, saved, before)
                if sha(saved) != before or sha(dest) != before or sha(src) != expected:
                    raise ValueError("repair precondition changed")
                info.update(before_sha256=before, quarantine=saved.relative_to(out).as_posix())
                verified_copy(src, dest, expected, replace_hash=before)
                action = "repaired"
                break
        step += 1
        suffix = "--" + expected[:12] + ("-" + str(step) if step > 1 else "")
        dest = original.with_name(original.stem + suffix + original.suffix)
        safe(out, dest.relative_to(out).as_posix())
    if step:
        warn("target_collision", requested=requested, actual=rel, action="both retained; inspect naming")
    used[norm(rel)] = rel
    return dict(info, action=action, target=rel, verified=True)


def verify(out, root, seal, skip_source=False, check_final=True):
    errors, source_count, output_count = [], 0, 0
    for base, label in ((out, "artifacts"), (root, "sources"), (out, "final")):
        if label == "sources" and skip_source:
            continue
        if label == "final" and not check_final:
            continue
        for rel, expected in seal.get(label, {}).items():
            try:
                actual = sha(safe(base, rel, native=label == "sources"))
                if actual != expected:
                    errors.append({"where": label, "path": rel, "expected": expected, "actual": actual})
                elif label == "sources":
                    source_count += 1
                else:
                    output_count += 1
            except (ValueError, OSError) as e:
                errors.append({"where": label, "path": rel, "error": str(e)})
    replayed, links, pair_count = 0, None, None
    if "byte-audit.json" in seal["artifacts"] and not skip_source and not errors:
        try:
            with safe(out,"manifest.jsonl").open(encoding="utf8") as stream:
                rows = [json.loads(line) for line in stream if line.strip()]
            direct = batch.compare(root, rows, safe)
            if direct != read(safe(out,"byte-audit.json")):
                errors.append({"error":"same-batch byte comparison differs"})
            elif direct["status"]=="compared":
                pair_count = direct["compared_pairs"]
        except (OSError, KeyError, ValueError, TypeError) as exc:
            errors.append({"error":"byte comparison replay: "+str(exc)})
    try:
        db = safe(out, "index.sqlite")
        if signature(db) != seal["index"]:
            errors.append({"error": "index logical signature differs"})
        if "versions.json" in seal["artifacts"]:
            with closing(connect(db)) as con:
                indexed = {k: json.loads(v) for k, v in con.execute("SELECT id,data FROM versions")}
            prefix = read(safe(out, "settings.json")).get("registry", {}).get("prefix", "")
            links = navigation.validate(read(safe(out, "documents.json")), read(safe(out, "versions.json")),
                                        read(safe(out, "relations.json")), indexed, prefix, seal)
        for result in read(safe(out, "searches.json")):
            if search(db, result["query"]) != result:
                errors.append({"error": "query replay differs", "query": result["query"]})
            else:
                replayed += 1
    except Exception as e:
        errors.append({"error": "index integrity/replay: " + str(e)})
    delivery_status = None
    if check_final and not skip_source and seal.get("final") and not errors:
        try:
            settings = read(safe(out, "settings.json"))
            if "delivery" in settings:
                from delivery import check
                report = read(safe(out, "contract_check.json"))
                replay = check(settings["delivery"], read(safe(out, "result.json")), root, out,
                               seal["sources"], settings.get("text_mib", 8))
                delivery_status = "passed" if replay["ok"] else "partial"
                if replay != report.get("delivery") or (not replay["ok"] and not report.get("partial_reason")):
                    errors.append({"error": "delivery differs from handover record", "replay": replay})
        except Exception as exc:
            errors.append({"error": "delivery replay: " + str(exc)})
    return {"ok": not errors, "sources_checked": source_count, "source_check_skipped": skip_source,
            "final_paths": sorted(seal.get("final", {})) if check_final else [],
            "artifacts_checked": output_count, "queries_replayed": replayed,
            "version_check": links, "pairs_rechecked":pair_count, "delivery_status": delivery_status, "errors": errors}
