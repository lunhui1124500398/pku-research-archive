"""Conservative bibliographic hints. No network, identifier-based merging or version inference."""
import re

_BIB = re.compile(
    r"(?im)^[ \t#*>_]*(?:(?:[0-9.]+|[ivxlcdm]+)[.、 \t]+)?"
    r"(?:references(?:[ \t]+and[ \t]+notes)?|works cited|bibliography|literature cited|参考文献|引用文献|参考资料)"
    r"[ \t:*：_#]*\r?$")
_LABEL = re.compile(r"(?i)^[-*#>\x60| \t]*(?:(?:article|paper|publication|本文)\s*)?"
                    r"(?:doi|do)(?:\*\*)?(?:\s*[:：=|-]\s*|\s+(?=(?:https?://|10\.)))"
                    r"(?:\*\*)?\s*(.*)")
_DOI = re.compile(r"(?i)(?:https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[a-z0-9._;()/:+\-]+)")

def header(text):
    """Limit automatic labels to the front of the document and stop before a reference list."""
    head = text[:12000].split("\f", 1)[0]
    boundary = _BIB.search(head)
    return head[:boundary.start()] if boundary else head

def canonical(value):
    s = str(value).strip(" \t<>\"'\x60*|")
    m = _DOI.fullmatch(s.rstrip(".,;。"))
    return m[1].casefold() if m else None

def identify(text):
    """Collect explicit self-labels. A free-text DOI is not evidence of the file's identity."""
    seen = {}
    rejected = []
    for no, line in enumerate(header(text).split("\n")[:80], 1):
        line = line.strip()
        if len(line)>1500:
            continue
        match = _LABEL.match(line)
        if not match:
            continue
        value = canonical(match[1])
        if value:
            seen.setdefault(value, {"line":no,"quote":line})
        else:
            rejected.append(no)
    if not (seen or rejected):
        return {}
    status = "unique_label" if len(seen)==1 and not rejected else "review"
    return {"status":status,"labels":seen,"unparsed_lines":rejected}


if __name__ == "__main__":
    # Synthetic identifiers, no resolver call. Check both extraction and withholding.
    a = "10.0000/example"
    cases = [
        ("DOI: 10.0000/EXAMPLE", a),
        ("doi https://doi.org/10.0000/example", a),
        ("DO  - 10.0000/example", a),
        ("**DOI:** 10.0000/example\nDOI: 10.0000/example", a),
        ("DOI: 10.0000/example\n## Bibliography\nDOI: 10.0000/other", a),
        ("参考文献：\nDOI: 10.0000/ref", None),
        ("# References\nDOI: 10.0000/ref", None),
        ("DOI: 10.0000/example\nDOI: 10.0000/other", None),
        ("DOI: pending", None),
        ("See also DOI: 10.0000/ref", None),
        ("Title\fDOI: 10.0000/ref", None),
    ]
    for sample, expected in cases:
        report = identify(sample)
        actual = next(iter(report["labels"])) if report.get("status") == "unique_label" else None
        if actual != expected:
            raise AssertionError((sample, expected, actual))
    print("Synthetic header decisions passed:", len(cases))
