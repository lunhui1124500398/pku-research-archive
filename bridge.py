"""Explicit work-order column mapping and projections. No schema guessing or code evaluation."""
import csv
import io
from pathlib import PurePosixPath

from retrieval import compact
from sources import sha, table_rows
from storage import RESERVED, jsonl, safe, write


def lookup(data, path):
    """Try the literal key before nested paths, preserving filenames with dots."""
    if isinstance(data, dict) and path in data:
        return data[path]
    for part in path.split("."):
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def project(row, columns, warn, locator):
    values = {}
    for name, key in columns.items():
        try:
            values[name] = lookup(row, key)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            warn("missing_mapping", locator=locator, field=name, path=key)
            values[name] = None
    return values


def expand(plan, texts, warn):
    """Convert only pre-authorized, scanned sources into the ordinary plan format."""
    result = dict(plan, exclude=list(plan.get("exclude", [])))
    for kind in ("registry", "versions", "queries", "restore"):
        spec = plan.get(kind)
        if not isinstance(spec, dict):
            if kind == "registry" and kind in plan:
                raise ValueError("registry must map columns and include from")
            continue
        conf = dict(spec)
        ref = conf.pop("from")
        path, pointer = (ref, "") if ref in texts else ref.rsplit("#", 1) if "#" in ref else (ref, "")
        result["exclude"].append(path)
        entries, blocked, declared_names, declared_paths = {}, set(), {}, {}
        if kind == "registry":
            fields = conf.pop("fields", {})
            delimiter = conf.pop("delimiter", "|")
            prefix = conf.pop("prefix", "").strip("/")
            result["documents"] = entries
        else:
            result[kind] = []
        if path not in texts:
            warn("unavailable_table", source=path, role=kind, action="check access and extraction")
            continue
        try:
            for loc, row in table_rows(texts[path], path, pointer):
                obj = project(row, conf, warn, loc) if conf else dict(row)
                obj = {k: v for k, v in obj.items() if v is not None and v != ""}
                for key in ("id", "doc", "previous"):
                    if key in obj:
                        obj[key] = str(obj[key])
                if kind != "registry":
                    if kind == "versions":
                        obj.setdefault("evidence", loc)
                    if kind == "restore" and not {"doc", "path"} <= obj.keys():
                        warn("invalid_restore", locator=loc)
                        continue
                    result[kind].append(obj)
                    continue
                ident = obj.pop("id", "")
                aliases = obj.get("aliases", [])
                aliases = (aliases if isinstance(aliases, list) else
                           [s.strip() for s in str(aliases).split(delimiter) if s.strip()])
                if ident:
                    names = declared_names.setdefault(ident, [])
                    names.extend(aliases)
                    if obj.get("source"):
                        path_value = obj["source"]
                        if prefix and not path_value.startswith(prefix + "/"):
                            path_value = prefix + "/" + path_value
                        names.extend([obj["source"],path_value,PurePosixPath(path_value).name])
                        declared_paths.setdefault(ident, []).append(path_value)
                if not ident or not obj.get("source"):
                    if ident:
                        blocked.add(ident)
                        entries.pop(ident, None)
                    warn("incomplete_registration", locator=loc, doc=ident)
                    continue
                if ident in entries or ident in blocked:
                    blocked.add(ident)
                    entries.pop(ident, None)
                    warn("duplicate_registration", locator=loc, doc=ident, action="withheld both; resolve IDs")
                    continue
                doc = {"source": path_value, "evidence": loc,
                       "registry_row": loc, "metadata": {}}
                if obj.get("sha256"):
                    doc["expected_sha256"] = str(obj["sha256"]).strip()
                if obj.get("dest"):
                    doc["dest"] = obj["dest"]
                doc["aliases"] = aliases
                for field, value in project(row, fields, warn, loc).items():
                    doc["metadata"][field] = {"value": value, "column": fields[field], "evidence": loc}
                entries[ident] = doc
        except (TypeError, ValueError, IndexError, KeyError, csv.Error) as e:
            warn("table_error", source=path, role=kind, reason=str(e))
        if kind == "registry":
            for ident in sorted(blocked):
                entries[ident] = {"source":"", "withheld":True, "aliases":declared_names[ident],
                                  "reserved_paths": declared_paths.get(ident, [])}
            for ident, override in plan.get("documents", {}).items():
                if ident in blocked:
                    continue
                if isinstance(override, str):
                    override = {"source": override}
                old = entries.get(ident, {})
                entries[ident] = {**old, **override, "metadata": {
                    **old.get("metadata", {}), **override.get("metadata", {})}}
    return result


def export_rows(out, plan, datasets, warn, previous):
    outputs = []
    for filename, mapping in plan.get("exports", {}).items():
        try:
            if filename == "versions.json" and mapping in ("versions", {"from": "versions"}):
                datasets[filename] = datasets["versions"]
                continue
            dest = safe(out, filename)
            if dest.relative_to(out).parts[0].casefold() in RESERVED:
                raise ValueError("reserved name; use a new path")
            if dest.exists() and (filename not in previous.get("exports", [])
                                  or previous["artifacts"][filename] != sha(dest)
                                  or any(d["target"] == filename for d in datasets["documents"])):
                raise ValueError("existing or modified file; choose another export name")
            columns = dict(mapping) if isinstance(mapping, dict) else {"from": mapping}
            rows = lookup(datasets, columns.pop("from"))
            if columns:
                rows = [project(row, columns, warn, f"{filename}[{i}]")
                        for i, row in enumerate(tuple(rows))]
            ext = PurePosixPath(filename).suffix.lower()
            if ext in (".tsv", ".csv"):
                s = io.StringIO()
                w = csv.writer(s, delimiter="\t" if ext == ".tsv" else ",")
                keys = list(columns) or list(dict.fromkeys(k for row in rows for k in row))
                w.writerow(keys)
                for row in rows:
                    w.writerow([compact(row[k]) if isinstance(row.get(k), (list, dict))
                                else row.get(k) for k in keys])
                value = s.getvalue()
            elif ext == ".jsonl":
                value = jsonl(rows)
            elif ext == ".json":
                value = rows
            else:
                raise ValueError("use .csv, .tsv, .json, .jsonl")
            write(dest, value)
            outputs.append(filename)
            datasets[filename] = rows
        except (AttributeError, KeyError, ValueError, OSError, TypeError, IndexError) as e:
            warn("export_failed", target=filename, reason=str(e))
    return outputs


def draft(value, data):
    if isinstance(value, str) and value.startswith("@"):
        return value[1:] if value.startswith("@@") else lookup(data, value[1:])
    if isinstance(value, list):
        return [draft(v, data) for v in value]
    if isinstance(value, dict):
        return {k: draft(v, data) for k, v in value.items()}
    return value
