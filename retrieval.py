"""Portable SQLite index and deterministic, citation-bearing lexical retrieval."""
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing

from navigation import neighbors
from sources import norm


def compact(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def passages(doc, text, versions):
    source = doc["source"]
    for alias in dict.fromkeys([doc["id"], source, *doc["aliases"]]):
        loc = doc["alias_sources"].get(alias, alias if alias in doc["copies"] else source)
        yield "alias", loc, alias
    for field, value in doc["metadata"].items():
        yield "meta." + field, doc["provenance"][field]["evidence"], (
            value if isinstance(value, str) else compact(value))
    for ev in versions:
        if ev.get("doc") == doc["id"]:
            yield "event", ev["evidence"], ev["id"]
            # Derived neighbor IDs belong to navigation, not to the event's own searchable text.
            yield "version", ev["evidence"], compact({k: ev[k] for k in
                  ("kind", "note", "date", "quote", "status", "label") if k in ev})
    # Preserve exact excerpts. Limit long lines and overlap windows for minified input.
    page = 1
    begin = 1
    buf = ""
    for n, line in enumerate(text.split("\n"), 1):
        for i, part in enumerate(line.split("\f")):
            if buf and (i or len(buf) + len(part) > 600):
                yield "body", f"{source}#p{page}:L{begin}-L{n if i else n-1}", buf.rstrip("\n")
                buf = ""
            page += bool(i)
            if not buf:
                begin = n
            while len(part) > 600:
                yield "body", f"{source}#p{page}:L{n}", part[:600]
                part = part[480:]
            if part.strip() or buf:
                buf += part + "\n"
    if buf.strip():
        yield "body", f"{source}#p{page}:L{begin}-L{n}", buf.rstrip("\n")


def build(db, docs, texts, versions):
    with closing(sqlite3.connect(str(db))) as con:
        con.executescript("""
        CREATE TABLE documents(id TEXT PRIMARY KEY, source TEXT, target TEXT,
                               sha256 TEXT, metadata TEXT, aliases TEXT);
        CREATE TABLE passages(pid INTEGER PRIMARY KEY, doc TEXT, field TEXT,
                              locator TEXT, quote TEXT, normalized TEXT);
        CREATE INDEX by_doc ON passages(doc, field);
        CREATE INDEX exact ON passages(normalized);
        CREATE TABLE versions(id TEXT PRIMARY KEY, doc TEXT, data TEXT);
        CREATE TABLE ambiguous_aliases(doc TEXT, name TEXT, candidates TEXT);
        """)
        for d in docs:
            con.execute("INSERT INTO documents VALUES (?,?,?,?,?,?)",
                        (d["id"], d["source"], d.get("target"), d["sha256"],
                         compact(d["metadata"]), compact(d["aliases"])))
            con.executemany("INSERT INTO ambiguous_aliases VALUES (?,?,?)",
                            ((d["id"], a, compact(ids)) for a, ids in d.get("ambiguous_aliases", {}).items()))
            con.executemany("INSERT INTO passages(doc,field,locator,quote,normalized) VALUES (?,?,?,?,?)",
                            ((d["id"], field, loc, q, norm(q)) for field, loc, q
                             in passages(d, texts.get(d["source"], ""), versions) if q.strip()))
        for v in versions:
            con.execute("INSERT INTO versions VALUES (?,?,?)", (v["id"], v["doc"], compact(v)))
        try:
            con.execute("CREATE VIRTUAL TABLE trigrams USING fts5(normalized, tokenize='trigram')")
        except sqlite3.OperationalError:
            engine = "sqlite/instr"
        else:
            con.execute("INSERT INTO trigrams(rowid, normalized) SELECT pid, normalized FROM passages")
            engine = "sqlite/fts5-trigram"
        con.commit()
        return engine


def connect(db):
    return sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)


def signature(db):
    dig = hashlib.sha256()
    with closing(connect(db)) as con:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity_check failed")
        counts = {}
        tables = ["documents", "passages", "versions"]
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ambiguous_aliases'").fetchone():
            tables.append("ambiguous_aliases")
        for t in tables:
            n = 0
            for row in con.execute(f"SELECT * FROM {t} ORDER BY 1"):
                dig.update((compact(row) + "\n").encode())
                n += 1
            counts[t] = n
        return dict(counts, logical_sha256=dig.hexdigest())


def excerpt(s, terms):
    if len(s) <= 270:
        return s
    at = [norm(s).find(t) for t in terms]
    i = max(0, min((p for p in at if p >= 0), default=0) - 80)
    return s[i:i + 270]


def search(db, query):
    obj = {"q": query} if isinstance(query, str) else query
    q = obj.get("q", "")
    filters = dict(obj.get("filters", {}))
    for key, field in (("alias", "aliases"), ("event", "event")):
        if key in obj:
            if field in filters and filters[field] != obj[key]:
                raise ValueError("conflicting exact filter: " + key)
            filters[field] = obj[key]
    k = min(1000, max(1, int(obj.get("k", 5))))
    mode = obj.get("mode", "any")
    if mode not in ("all", "any", "phrase"):
        raise ValueError("mode requires all/any/phrase")
    parts = obj.get("terms", [q] if mode == "phrase" else q.split())
    if isinstance(parts, str):
        parts = [parts]
    terms = list(dict.fromkeys(norm(t) for t in parts if norm(t)))
    if not terms and not filters:
        raise ValueError("empty query without filters")
    scope = obj.get("scope", "")
    hits = defaultdict(dict)
    evidence = defaultdict(list)
    with closing(connect(db)) as con:
        docs = {}
        ambiguities = defaultdict(dict)
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ambiguous_aliases'").fetchone():
            for did, alias, candidates in con.execute("SELECT * FROM ambiguous_aliases"):
                ambiguities[did][alias] = json.loads(candidates)
        events = defaultdict(list)
        for did, record in con.execute("SELECT doc,data FROM versions ORDER BY rowid"):
            events[did].append(json.loads(record))
        navigation_enabled = any("next_events" in e for group in events.values() for e in group)
        for ident, src, target, h, md, aliases in con.execute("SELECT * FROM documents"):
            meta = json.loads(md)
            lookup = {**meta, "id": ident, "source": src, "sha256": h, "aliases": json.loads(aliases),
                      "event": [e["id"] for e in events[ident]]}
            if all(f in lookup and norm(val) in [norm(x) for x in (
                    lookup[f] if isinstance(lookup[f], list) else [lookup[f]])] for f, val in filters.items()):
                docs[ident] = (src, target, meta.get("title"))
                for key, value in filters.items():
                    if key == "sha256":
                        evidence[ident].append({"field": key, "locator": src, "value": h})
                        continue
                    field = "event" if key == "event" else (
                        "alias" if key in ("id", "source", "aliases") else "meta." + key)
                    for loc, quote in con.execute(
                            "SELECT locator,quote FROM passages WHERE doc=? AND field=?", (ident, field)):
                        if field not in ("alias", "event") or norm(quote) == norm(value):
                            evidence[ident].append({"field": key, "locator": loc, "value": quote})
                            break
        trigram = con.execute("SELECT 1 FROM sqlite_master WHERE name='trigrams'").fetchone()
        for t in terms:
            sql = "SELECT pid,doc,field,locator,quote,normalized FROM passages WHERE instr(normalized,?)"
            params = [t]
            if trigram and len(t) >= 3 and "\x00" not in t:
                sql += " AND pid IN (SELECT rowid FROM trigrams WHERE trigrams MATCH ?)"
                params.append('"' + t.replace('"', '""') + '"')
            for pid, did, field, loc, quote, normalized in con.execute(sql, params):
                if did not in docs or (scope and not (field == scope or field.startswith(scope + ".")
                                                       or (scope == "version" and field == "event"))):
                    continue
                if field == "event" and t != normalized:
                    continue
                w = 12 if field in ("alias", "event") and t == normalized else (
                    6 if field == "meta.title" else 4 if field.startswith("meta.") else
                    3 if field == "body" else 2)
                hit = hits[did].setdefault(pid, {"field": field, "locator": loc, "quote": quote,
                                                  "terms": [], "weight": 0})
                hit["terms"].append(t)
                hit["weight"] += w
    ranked = []
    for did, (src, dest, title) in docs.items():
        best = sorted(hits[did].values(), key=lambda r: (-len(r["terms"]), -r["weight"], r["locator"]))
        found = sorted({t for h in best for t in h["terms"]})
        if (terms and not found) or (mode == "all" and len(found) != len(terms)):
            continue
        for h in best[:4]:
            h["quote"] = excerpt(h["quote"], h["terms"])
        ranked.append({"doc": did, "source": src, "target": dest, "title": title,
                       "matched_terms": found, "score": sum(h["weight"] for h in best[:4]),
                       "evidence": best[:4], "filter_evidence": evidence[did]})
        if ambiguities[did]:
            ranked[-1]["ambiguous_aliases"] = ambiguities[did]
        if navigation_enabled:
            ranked[-1].update(neighbors(did, events[did]))
            keys = ("id", "doc", "kind", "evidence", "previous", "previous_doc", "next_events", "next_docs",
                    "gap_before", "gap_after")
            ranked[-1]["events"] = [{k: e.get(k) for k in keys} for e in events[did]
                                    if "event" not in filters or norm(e["id"]) == norm(filters["event"])]
    ranked.sort(key=lambda h: (-len(h["matched_terms"]), -h["score"], h["doc"]))
    return {"query": obj, "terms": terms, "status": "matched" if ranked else "no_match",
            "total": len(ranked), "hits": ranked[:k]}
