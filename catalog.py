"""Resolve physical evidence, curated document identities and revision records separately."""
import difflib
from paper_identity import canonical, identify
import json
import re
from collections import defaultdict
from pathlib import PurePosixPath

from sources import candidates, forbidden, grouped, norm, table_rows


def filename(path):
    return PurePosixPath(path).name


def as_list(value):
    return value if isinstance(value, list) else [value]


def defined(value):
    return value is not None and value != "" and value != [] and value != {}


def resolve_evidence(loc, files, texts, quote=""):
    if not isinstance(loc, str) or not loc:
        raise ValueError("supply evidence as relative input path, optionally #L1 or #/json/pointer")
    path, anchor = (loc, "") if loc in files else (loc.rsplit("#", 1) if "#" in loc else (loc, ""))
    if path not in files:
        raise ValueError("unknown evidence file " + path)
    text = texts.get(path, "")
    start = re.fullmatch(r"L(\d+)(?:-L?(\d+))?", anchor)
    if start:
        lines = text.split("\n")
        a, b = int(start[1]), int(start[2] or start[1])
        if not (1 <= a <= b <= len(lines)):
            raise ValueError("invalid line locator " + loc)
        text = "\n".join(lines[a-1:b])
    elif anchor.startswith("/"):
        item = json.loads(text)
        for part in anchor[1:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            item = item[int(part)] if isinstance(item, list) else item[part]
        text = json.dumps(item, ensure_ascii=False)
    elif anchor:
        raise ValueError("unsupported locator " + loc)
    if quote and quote not in text:
        raise ValueError("quote not found at " + loc)
    return "exact_quote" if quote else "locator_only"


def assign(doc, key, fact, warn):
    if not defined(fact.get("value")):
        return
    old = doc["metadata"].get(key)
    if old is not None and old != fact["value"]:
        warn("metadata_conflict", doc=doc["id"], field=key, kept=old,
             kept_evidence=doc["provenance"][key]["evidence"], alternative=fact,
             action="verify against original; curate a resolution in plan")
        return
    if old is None:
        doc["metadata"][key] = fact["value"]
        doc["provenance"][key] = {k: v for k, v in fact.items() if k != "value"}


def references(docs, reserved=None):
    names = defaultdict(set)
    for key, ids in (reserved or {}).items():
        names[key].update(ids)
    for d in docs:
        for s in (d["id"], d["sha256"], d["source"], *d["aliases"]):
            names[norm(s)].add(d["id"])
    return names


def make_catalog(plan, files, texts, warn):
    tables = plan.get("tables", [])
    controls = {"case.json", "task.md", *(t["source"] for t in tables), *plan.get("exclude", [])}
    buckets = defaultdict(list)
    for p in files:
        if p not in controls:
            buckets[files[p]["sha256"]].append(p)
    selected = plan.get("documents")
    if selected is None:
        selected = {"D-" + h[:16]: p[0] for h, p in buckets.items()}
    if not isinstance(selected, dict):
        raise ValueError("documents must map id to source path or object")
    by_id = {}
    for ident, spec in selected.items():
        if isinstance(spec, str):
            spec = {"source": spec}
        if spec.get("withheld"):
            continue
        registered = p = spec["source"]
        if forbidden(registered, plan.get("skip", [])):
            warn("forbidden_registration", doc=ident, source=registered,
                 action="withheld; do not reconstruct restricted ID from a duplicate")
            continue
        expected = spec.get("expected_sha256", "").lower()
        actual = files.get(p, {}).get("sha256")
        if not actual or (expected and actual != expected):
            options = buckets.get(expected, [])
            if not options:
                warn("source_hash_mismatch" if actual else "missing_source", doc=ident, source=p,
                     actual=actual, expected=expected or None, action="not admitted; seek verified copy")
                continue
            p = options[0]
            warn("recovered_by_hash", doc=ident, source=registered, actual=actual, expected=expected,
                 matched=options, selected=p, action="admitted from exact copy; review registered path")
        h = files[p]["sha256"]
        copies = [s for s in buckets.get(h, []) if s != p]
        aliases = [filename(p), *copies, *(filename(s) for s in copies)]
        alias_sources = {}
        for raw in as_list(spec.get("aliases", [])):
            name = raw["value"] if isinstance(raw, dict) else raw
            if isinstance(raw, dict):
                try:
                    resolve_evidence(raw["evidence"], files, texts, raw.get("quote"))
                except (KeyError, TypeError, ValueError, IndexError) as e:
                    warn("invalid_alias_evidence", doc=ident, rejected=raw, reason=str(e))
                    continue
            if name in files and files[name]["sha256"] != h:
                warn("alias_different_bytes", doc=ident, source=name,
                     action="not merged; inspect as separate record or logical rename")
            elif name:
                aliases.append(name)
                alias_sources[name] = raw["evidence"] if isinstance(raw, dict) else spec.get("evidence", "plan")
        d = by_id[ident] = {"id": ident, "source": p, "registered": registered,
                            "registered_name": filename(registered), "sha256": h, "bytes": files[p]["bytes"],
                            "aliases": aliases, "copies": copies, "metadata": {}, "provenance": {},
                            "target": None, "dest": spec.get("dest"), "alias_sources": alias_sources}
        if spec.get("registry_row"):
            d["registry_row"] = spec["registry_row"]
        if registered != p:
            d["registered_source"] = registered
            d["registered_sha256"] = actual
            # A logical address remains a registration even after somebody
            # replaces its bytes. Do not count the occupant as a physical copy.
            for alias in (registered, filename(registered)):
                d["aliases"].append(alias)
                d["alias_sources"][alias] = spec.get("registry_row", "plan")
            if actual:
                warn("occupied_registration", doc=ident, source=registered, actual=actual,
                     selected=p, action="check registry and occupant separately before joining by path")
        for field, raw in spec.get("metadata", {}).items():
            fact = dict(raw) if isinstance(raw, dict) and "value" in raw else {"value": raw}
            if not defined(fact["value"]):
                continue
            fact.setdefault("evidence", spec.get("evidence", p))
            try:
                fact["checked"] = resolve_evidence(fact["evidence"], files, texts, fact.get("quote"))
            except (ValueError, KeyError, TypeError, IndexError) as e:
                warn("invalid_evidence", doc=ident, field=field, reason=str(e), rejected=fact)
                continue
            fact["method"] = "registry" if "registry_row" in d and "column" in fact else "curated"
            assign(d, field, fact, warn)
    docs = list(by_id.values())
    # A name is not unique just because a second registered item is unavailable.
    # Retain collision blockers from the authorized register, not its missing bytes.
    reserved = defaultdict(set)
    for ident, spec in selected.items():
        if ident in by_id:
            continue
        spec = {"source": spec} if isinstance(spec, str) else spec
        for raw in (ident, spec["source"], filename(spec["source"]), spec.get("expected_sha256"),
                    *as_list(spec.get("aliases", []))):
            val = raw.get("value") if isinstance(raw, dict) else raw
            if val:
                reserved[norm(val)].add(ident)
    if not docs:
        warn("no_documents", action="check input permissions and plan")
    # All authorized alias sources must participate in disambiguation before
    # assigning any metadata. Column declaration order must not decide identity.
    passes = [{**t, "fields": {}} for t in tables if t.get("aliases")]
    passes += [{**t, "aliases": []} for t in tables if t.get("fields") or not t.get("aliases")]
    for t in passes:
        p, key = t["source"], t["key"]
        names = references(docs, reserved)
        if t.get("by") == "registered":
            names = defaultdict(set)
            for ident, item in selected.items():
                source = {"source":item} if isinstance(item, str) else item
                for path in [source["source"], *source.get("reserved_paths", [])]:
                    if path:
                        names[path].add(ident)
        elif "by" in t:
            raise ValueError("tables.by may be omitted or set to registered")
        try:
            for loc, row in table_rows(texts[p], p, t.get("pointer", "")):
                ids = names.get(row[key] if t.get("by") == "registered" else norm(row[key]), set())
                if len(ids) != 1:
                    warn("ambiguous_key" if ids else "unmatched_key", locator=loc,
                         value=row[key], candidates=sorted(ids), action="use unique id or full path")
                    continue
                ident = next(iter(ids))
                if ident not in by_id:
                    # An alias register can precede a second table keyed by those aliases.
                    for col in as_list(t.get("aliases", [])):
                        for val in as_list(row.get(col, [])):
                            for a in str(val or "").split(t.get("delimiter", "|")):
                                if a.strip():
                                    reserved[norm(a.strip())].add(ident)
                    warn("unavailable_key", locator=loc, doc=ident, action="no fields assigned")
                    continue
                d = by_id[ident]
                for k, col in t.get("fields", {}).items():
                    if col not in row:
                        warn("missing_column", locator=loc, column=col)
                        continue
                    assign(d, k, {"value": row[col], "method": "table", "evidence": loc, "column": col}, warn)
                for col in as_list(t.get("aliases", [])):
                    for val in as_list(row.get(col, [])):
                        if val:
                            for alias in str(val).split(t.get("delimiter", "|")):
                                name = alias.strip()
                                if name in files and files[name]["sha256"] != d["sha256"]:
                                    warn("alias_different_bytes", doc=d["id"], source=name, locator=loc)
                                elif name:
                                    d["aliases"].append(name)
                                    d["alias_sources"][name] = loc
        except (ValueError, TypeError, IndexError, KeyError, AttributeError) as e:
            warn("table_error", source=p, reason=str(e), action="inspect mapping, encoding and row shape")
    for d in docs:
        d["aliases"] = list(dict.fromkeys(d["aliases"]))
        check = identify(texts.get(d["source"], ""))
        if check:
            d["doi_check"] = check
            explicit = canonical(d["metadata"].get("doi"))
            if check["status"] == "review" or (explicit and explicit not in check["labels"]):
                check["status"] = "review"
                warn("doi_review", doc=d["id"], registered=explicit, details=check,
                     action="inspect paper identity before relying on this identifier; keep entities separate")
        if plan.get("auto_fields", True):
            for key, fact in candidates(texts.get(d["source"], ""), d["source"]).items():
                if key == "doi" and canonical(d["metadata"].get(key)) == fact["value"]:
                    continue
                if fact["method"] == "heading candidate":
                    d["title_candidate"] = fact
                else:
                    assign(d, key, fact, warn)
        d["missing"] = [x for x in plan.get("required", []) if x not in d["metadata"]]
        if d["missing"]:
            warn("missing_metadata", doc=d["id"], fields=d["missing"], action="seek evidence; leave unknown")
    ambiguous = {key: sorted(ids) for key, ids in references(docs, reserved).items() if len(ids) > 1}
    for d in docs:
        d["ambiguous_aliases"] = {a: ambiguous[norm(a)] for a in d["aliases"] if norm(a) in ambiguous}
    return docs, ambiguous


def compare(left, right, texts):
    if left["sha256"] == right["sha256"]:
        return {"bytes_equal": True}
    a, b = [texts.get(d["source"], "") for d in (left, right)]
    result = {"bytes_equal": False, "size_change": right["bytes"] - left["bytes"]}
    if a and b:
        result["extracted_text_equal"] = a == b
        aa, bb = a[:50000].splitlines(), b[:50000].splitlines()
        changes = difflib.unified_diff(aa, bb, left["source"], right["source"], n=1, lineterm="")
        result["diff_excerpt"] = "\n".join(list(changes)[:24])[:1800]
        result["diff_scope"] = "first 50000 extracted characters, at most 24 lines / 1800 characters"
    return result


def relations(plan, files, texts, docs, ambiguous, warn):
    by_id = {d["id"]: d for d in docs}
    events, duplicate = {}, set()
    for supplied in plan.get("versions", []):
        v = supplied
        try:
            v = dict(supplied)
            v.setdefault("kind", "administrative")
            for key in ("id", "doc", "previous"):
                if key in v and v[key] is not None:
                    if not isinstance(v[key], (str, int)):
                        raise ValueError("event keys must be individual IDs")
                    v[key] = str(v[key])
            if not v.get("id"):
                raise ValueError("empty event ID")
            if v["id"] in events or v["id"] in duplicate:
                duplicate.add(v["id"])
                events.pop(v["id"], None)
                raise ValueError("duplicate event ID; withheld all rows with this ID")
            if v["doc"] not in by_id and v["doc"] not in plan.get("documents", {}):
                raise ValueError("unknown document ID")
            for field in ("checked", "comparison", "gap_before", "gap_after"):
                v.pop(field, None)
            v["checked"] = resolve_evidence(v["evidence"], files, texts, v.get("quote"))
            events[v["id"]] = v
        except (KeyError, TypeError, ValueError, IndexError) as e:
            warn("invalid_version", rejected=v, reason=str(e))
    rejected = set()
    for k in events:
        seen = set()
        head = k
        while head:
            if head not in events or head in seen:
                warn("version_cycle" if head in seen else "unknown_predecessor", event=k, at=head,
                     action="fix chain and rerun; withheld from index")
                rejected.add(k)
                break
            seen.add(head)
            head = events[head].get("previous")
    for key in rejected:
        del events[key]
    declared_tips = sorted(set(events) - {v.get("previous") for v in events.values()})
    # Validate the declared graph first. Project only byte-backed events into
    # the search index. Never join across a missing or inaccessible item.
    absent = {key:v for key,v in events.items() if v["doc"] not in by_id}
    gaps = []
    for key,v in absent.items():
        gaps.append({k:v[k] for k in ("id","doc","previous","evidence","checked") if k in v})
        warn("version_unavailable", event=key, doc=v["doc"],
             action="registry evidence only; no file comparison or inferred edge")
        prior = v.get("previous")
        if prior and prior not in absent:
            events[prior].setdefault("gap_after", []).append(key)
    for key in absent:
        del events[key]
    for v in events.values():
        if v.get("previous") in absent:
            v["gap_before"] = v.pop("previous")
    children = defaultdict(list)
    for v in events.values():
        prior = v.get("previous")
        if prior:
            children[prior].append(v["id"])
            v["comparison"] = compare(by_id[events[prior]["doc"]], by_id[v["doc"]], texts)
    duplicates = grouped(files, lambda s: files[s]["sha256"])
    collisions = []
    for name, paths in grouped(files, lambda s: norm(filename(s))).items():
        if len({files[p]["sha256"] for p in paths}) > 1:
            collisions.append({"name": name, "distinct_content": paths})
    # Only suggest review. Neither names nor filesystem times establish supersession.
    def stem(d):
        s = norm(PurePosixPath(d["source"]).stem)
        return re.sub(r"(?:[ ._-]?(?:v(?:er)?\d+(?:\.\d+)*|draft|final|copy|备份|修订|终稿|副本))+$", "", s)
    pairs = []
    for group in grouped(docs, stem).values():
        group.sort(key=lambda d: (files[d["source"]]["mtime_ns"], d["source"]))
        for a, b in zip(group, group[1:]):
            if a["sha256"] != b["sha256"]:
                pairs.append({"a": a["id"], "b": b["id"], "basis": "normalized stem; order by mtime only",
                              "comparison": compare(a, b, texts)})
    return {"byte_identical_sources": duplicates, "name_collisions": collisions,
            "unavailable_events": gaps,
            "ambiguous_identifiers": ambiguous, "versions": list(events.values()),
            "branch_points": {k: vv for k, vv in children.items() if len(vv) > 1},
            "chain_tips_not_necessarily_current": declared_tips,
            "available_fragment_ends": sorted(set(events) - set(children)),
            "review_only": pairs}
