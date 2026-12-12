"""Direct recorded relationships only. No transitive closure or 'current' inference."""
from collections import defaultdict
from pathlib import PurePosixPath


def relative(path, prefix):
    try:
        return PurePosixPath(path).relative_to(prefix.strip("/") or ".").as_posix()
    except ValueError:
        return None


def reconcile(plan, docs, issues, recovery):
    """One row per declared ID, even if no bytes were admitted for it."""
    present = {d["id"]: d for d in docs}
    declared = plan.get("documents") or {}
    rows = []
    for ident in dict.fromkeys([*declared, *present]):
        d = present.get(ident)
        original = declared.get(ident, {})
        if isinstance(original, str):
            original = {"source": original}
        blockers = [i["kind"] for i in issues if i.get("doc")==ident]
        registered = original.get("source")
        if not d:
            state = "restricted" if "forbidden_registration" in blockers else "unavailable"
            rows.append(dict(id=ident, registered=registered, status=state, source=None, target=None,
                             sha256=None, issues=blockers, restored=[]))
            continue
        recovered = [r["target"] for r in recovery if r["kind"]=="requested_restore"
                     and r.get("verified") and r.get("doc")==ident]
        state = "copy_failed" if not d["target"] else (
                "archived_from_copy" if d["source"]!=d["registered"] else "archived")
        rows.append(dict(id=ident, registered=d["registered"], status=state,
                         source=d["source"], target=d["target"], sha256=d["sha256"],
                         issues=blockers, restored=recovered, missing=d["missing"],
                         aliases=d["aliases"], ambiguous_aliases=d["ambiguous_aliases"],
                         metadata=d["metadata"], events=d["event_ids"],
                         predecessors=d["predecessors"], successors=d["successors"]))
    return rows


def neighbors(doc, events):
    before = sorted({e["previous_doc"] for e in events if e["previous_doc"] and e["previous_doc"] != doc})
    after = sorted({k for e in events for k in e["next_docs"] if k != doc})
    return {"event_ids": [e["id"] for e in events],
            "predecessors": before, "successors": after,
            "predecessor": before[0] if len(before) == 1 and not any(e.get("gap_before") for e in events) else None,
            "successor": after[0] if len(after) == 1 and not any(e.get("gap_after") for e in events) else None}


def attach(docs, events, prefix=""):
    by_id = {d["id"]: d for d in docs}
    owner = {e["id"]: e["doc"] for e in events}
    children, by_doc = defaultdict(list), defaultdict(list)
    for e in events:
        by_doc[e["doc"]].append(e)
        if e.get("previous"):
            children[e["previous"]].append(e["id"])
    for e in events:
        d = by_id[e["doc"]]
        next_ids = sorted(children[e["id"]])
        e.update(previous_doc=owner[e["previous"]] if e.get("previous") else None,
                 next_events=next_ids, next_docs=sorted({owner[k] for k in next_ids}),
                 registered=d["registered"], registry_row=d.get("registry_row"),
                 source=d["source"], sha256=d["sha256"], target=d["target"])
    for d in docs:
        d.update(registered_relative=relative(d["registered"], prefix),
                 source_relative=relative(d["source"], prefix),
                 **neighbors(d["id"], by_doc[d["id"]]))


def validate(docs, events, relations, indexed, prefix, seal):
    """Reconstruct projections and compare with the event mirror, SQLite and sealed file hashes."""
    if events != relations["versions"] or indexed != {e["id"]: e for e in events}:
        raise ValueError("versions.json differs from relations or SQLite")
    if len(indexed) != len(events):
        raise ValueError("duplicate version ID")
    for d in docs:
        if d["sha256"] != seal["sources"].get(d["source"]) or (
                d["target"] and d["sha256"] != seal["managed"].get(d["target"])):
            raise ValueError("document hash disagrees with source/target: " + d["id"])
    rebuilt_docs, rebuilt_events = [dict(d) for d in docs], [dict(e) for e in events]
    attach(rebuilt_docs, rebuilt_events, prefix)
    if docs != rebuilt_docs or events != rebuilt_events:
        raise ValueError("version links or relative paths disagree with direct edges")
    return {"events": len(events), "direct_edges": sum(bool(e.get("previous")) for e in events),
            "documents": len(docs)}
