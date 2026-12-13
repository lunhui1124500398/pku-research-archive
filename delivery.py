"""Check explicitly mapped handover obligations against the final answer and readable originals."""
from collections import Counter
import json
import re

from bridge import lookup
from sources import extract, table_rows
from storage import safe


def value(row, key):
    return lookup(row, key) if key is not None else row


def table(text, path, pointer):
    if path.lower().endswith(".json"):
        return select(json.loads(text), pointer)
    if pointer and not path.lower().endswith(".json"):
        raise ValueError("use a JSON file for a nested table: " + path)
    return [row for _, row in table_rows(text, path, pointer)]


def select(items, pointer):
    for key in pointer.strip("/").split("/") if pointer else []:
        key = key.replace("~1", "/").replace("~0", "~")
        items = items[int(key)] if isinstance(items, list) else items[key]
    if not isinstance(items, list):
        raise ValueError("expected a list at " + pointer)
    return items


def excerpt(text, anchor):
    if not anchor:
        return text
    match = re.fullmatch(r"(?:p([1-9]\d*):)?L([1-9]\d*)(?:-L?([1-9]\d*))?", anchor)
    if not match:
        raise ValueError("expected #L2, #L2-L4 or #p1:L2-L4")
    page, first, last = match.groups()
    start, end, offset = int(first), int(last or first), 1
    if page:
        pages = text.split("\f")
        index = int(page) - 1
        if index >= len(pages):
            raise ValueError("page outside extracted original")
        offset += sum(p.count("\n") for p in pages[:index])
        text = pages[index]
    lines = text.split("\n")
    if not offset <= start <= end < offset + len(lines):
        raise ValueError("lines outside extracted original")
    return "\n".join(lines[start-offset:end-offset+1])


def check(spec, answer, root, out, sources, text_mib):
    if not isinstance(spec, dict) or not spec or set(spec) - {"ids", "files", "quotes"}:
        raise ValueError("delivery accepts ids, files and quotes")
    findings, counts, attachments, originals = [], {}, set(), {}
    for name, rules in spec.items():
        if not isinstance(rules, list):
            raise ValueError("delivery." + name + " must be a list")
        allowed = {"ids": {"from", "to", "key", "as"}, "files": {"from", "key"},
                   "quotes": {"in", "source", "quote", "when"}}[name]
        for rule in rules:
            if name == "files" and isinstance(rule, str):
                continue
            if not isinstance(rule, dict) or set(rule) - allowed:
                raise ValueError(f"invalid delivery.{name} rule: {rule!r}")
            if "when" in rule and not isinstance(rule["when"], dict):
                raise ValueError("quote condition must map fields to exact values")
    if not any(spec.values()):
        raise ValueError("supply at least one explicit delivery check")

    def original(name):
        if name not in sources:
            raise ValueError("source outside sealed readable inventory: " + name)
        return safe(root, name, native=True)

    def artifact(name):
        path = safe(out, name)
        name = path.relative_to(out).as_posix()
        if name.casefold() in ("seal.json", "verification.json", "contract_check.json") or (
                name.casefold() == "result.json" and name != "result.json"):
            raise ValueError("mutable verification record: " + name)
        if name != "result.json":
            if not path.is_file():
                raise ValueError("missing output file: " + name)
            attachments.add(name)
        return path

    def rows(ref, from_input=False):
        if from_input and ref in sources:
            path, pointer = ref, ""
        else:
            path, _, pointer = ref.partition("#/")
            pointer = "/" + pointer if path != ref else ""
        if path == "result.json" and not from_input:
            return select(answer, pointer)
        item = original(path) if from_input else artifact(path)
        return table(item.read_text(encoding="utf-8-sig"), path, pointer)

    def ids(items, key):
        values = Counter()
        for row in items:
            ident = value(row, key)
            if type(ident) not in (int, str) or ident == "":
                raise ValueError("blank or non-scalar ID")
            values[ident] += 1
        return values

    def error(rule, number, reason, **detail):
        findings.append(dict(rule=rule, number=number, reason=str(reason), **detail))

    def quotation(row, rule):
        quote = value(row, rule.get("quote", "quote"))
        if not isinstance(quote, str) or not quote.strip():
            raise ValueError("missing verbatim quotation")
        locator = value(row, rule.get("source", "source"))
        path, anchor = (locator, "") if locator in sources else (
            locator.rsplit("#", 1) if "#" in locator else (locator, ""))
        if path not in originals:
            originals[path] = extract(original(path), int(text_mib) * 1048576)[0]
        if quote not in excerpt(originals[path], anchor):
            raise ValueError("quoted text absent at " + locator)

    problems = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError)
    for number, rule in enumerate(spec.get("ids", []), 1):
        try:
            key = rule.get("key", "id")
            expected = ids(rows(rule["from"], True), key)
            found = ids(rows(rule["to"]), rule.get("as", key))
            counts[f"ids.{number}"] = {"requested": sum(expected.values()), "returned": sum(found.values())}
            if expected != found:
                error("ids", number, "ID counts differ", missing=list((expected-found).elements()),
                      unexpected=list((found-expected).elements()))
        except problems as exc:
            error("ids", number, exc)
    for number, rule in enumerate(spec.get("files", []), 1):
        try:
            names = [rule] if isinstance(rule, str) else [
                value(row, rule.get("key")) for row in rows(rule["from"], True)]
            counts[f"files.{number}"] = {"requested": len(names)}
            for name in names:
                try:
                    artifact(name)
                except problems as exc:
                    error("files", number, exc, path=name)
        except problems as exc:
            error("files", number, exc)
    for number, rule in enumerate(spec.get("quotes", []), 1):
        matched = 0
        try:
            for index, row in enumerate(rows(rule["in"])):
                try:
                    if any(value(row, k) != v for k, v in rule.get("when", {}).items()):
                        continue
                    matched += 1
                    quotation(row, rule)
                except problems as exc:
                    error("quotes", number, exc, row=index)
            counts[f"quotes.{number}"] = {"selected": matched}
        except problems as exc:
            error("quotes", number, exc)
    return {"ok": not findings, "counts": counts, "findings": findings,
            "checked_output_files": sorted(attachments)}
