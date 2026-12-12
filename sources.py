"""Read-only discovery, bounded text extraction, and source locators."""
import csv
from paper_identity import header, identify
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import unicodedata
import zipfile
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree


def sha(path):
    dig = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            dig.update(block)
    return dig.hexdigest()


def norm(value):
    return " ".join(unicodedata.normalize("NFKC", str(value)).casefold().split())


def link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def forbidden(path, patterns):
    """Literal square brackets in real file names. * and ? are the only wildcards."""
    parts = path.casefold().split("/")
    for raw in patterns:
        pat = raw.replace("\\", "/").removeprefix("/input/").removeprefix("./").rstrip("/").casefold()
        choices = ["/".join(parts[:i+1]) for i in range(len(parts))] if "/" in pat else parts
        if pat in choices:
            return True
        if ("*" in pat or "?" in pat) and any(
                re.fullmatch(re.escape(pat).replace(r"\*", ".*").replace(r"\?", "."), s, re.S)
                for s in choices):
            return True
    return False


def inventory(root, skip=()):
    rows, stack = [], [root]
    while stack:
        p = stack.pop()
        r = {"source": p.relative_to(root).as_posix(), "type": "unknown", "state": "ok"}
        rows.append(r)
        try:
            s = p.lstat()
            r.update(mode=oct(stat.S_IMODE(s.st_mode)), mtime_ns=s.st_mtime_ns,
                     readable=os.access(p, os.R_OK), writable=os.access(p, os.W_OK),
                     uid=s.st_uid, gid=s.st_gid)
            is_dir = stat.S_ISDIR(s.st_mode)
            if forbidden(r["source"], skip):
                r.update(type="directory" if is_dir else "file", state="excluded", reason="work order: no read")
            elif link(p):
                r.update(type="link", state="skipped", reason="link not followed")
            elif os.name == "posix" and (not s.st_mode & 0o444 or (is_dir and not s.st_mode & 0o111)):
                r.update(type="directory" if is_dir else "file", state="skipped", reason="no read/traverse mode")
            elif is_dir:
                r.update(type="directory", traversable=os.access(p, os.X_OK))
                stack.extend(sorted(p.iterdir(), key=lambda x: x.name, reverse=True))
            elif stat.S_ISREG(s.st_mode):
                r.update(type="file", bytes=s.st_size)
                r["sha256"] = sha(p)
                after = p.stat()
                if (s.st_size, s.st_mtime_ns, s.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
                    raise OSError("file changed during hashing")
            else:
                r.update(type="special", state="skipped", reason="non-regular file")
        except OSError as e:
            r.update(state="failed", reason=str(e))
    return rows


class TextHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.skip += 1
        if tag in ("p", "div", "br", "tr", "h1", "h2", "li", "title"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = max(0, self.skip - 1)
        if tag in ("title", "h1", "h2", "p"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def extract(path, cap):
    """Return text, provenance of parser, explicit limitation. Never execute input files."""
    ext = path.suffix.lower()
    with path.open("rb") as f:
        head = f.read(1024)
        if not head:
            return "", "empty", "empty file"
        if b"%PDF-" in head[:128] or ext == ".pdf":
            if shutil.which("pdftotext"):
                p = subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout", str(path), "-"],
                                   capture_output=True, timeout=45)
                if p.returncode:
                    raise ValueError(p.stderr[:240].decode(errors="replace"))
                return p.stdout[:cap].decode("utf-8", "ignore"), "pdftotext", (
                    "partial text" if len(p.stdout) > cap else "" if p.stdout.strip() else "no text; inspect scans")
            try:
                import pypdf
            except ImportError:
                return "", "pdf", "no pdftotext or pypdf; hash only"
            pages, n = [], 0
            for page in pypdf.PdfReader(str(path)).pages:
                pages.append(page.extract_text() or "")
                n += len(pages[-1])
                if n > cap:
                    break
            text = "\f".join(pages)
            return text[:cap], "pypdf", "partial text" if n > cap else "" if text.strip() else "no text"
        if ext == ".docx":
            with zipfile.ZipFile(path) as z:
                info = z.getinfo("word/document.xml")
                if info.file_size > cap * 4:
                    return "", "docx", "oversize XML; hash only"
                tree = ElementTree.fromstring(z.read(info))
                text = "\n".join("".join(t.text or "" for t in p.iter("{*}t")) for p in tree.findall(".//{*}p"))
                return text[:cap], "docx/body", "partial text" if len(text) > cap else ""
        if head.startswith((b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff", b"\x1f\x8b")):
            return "", "binary", "hash only"
        bom = head.startswith((b"\xff\xfe", b"\xfe\xff"))
        if b"\0" in head and not bom:
            return "", "binary", "hash only"
        f.seek(0)
        blob = f.read(cap + 1)
    limited = len(blob) > cap
    for codec in (["utf-16"] if bom else ["utf-8-sig", "gb18030"]):
        try:
            import codecs
            txt = codecs.getincrementaldecoder(codec)().decode(blob[:cap], final=not limited)
            break
        except UnicodeError:
            pass
    else:
        return "", "undecoded", "unknown encoding; hash only"
    if ext in (".htm", ".html", ".xhtml"):
        parser = TextHTML()
        parser.feed(txt)
        txt = "".join(parser.parts)
        codec += "+html"
    return txt.replace("\r\n", "\n").replace("\r", "\n"), codec, "partial text" if limited else ""


LABELS = {
    "title": ("title", "标题", "题名", "标题名", "题目", "文献标题", "论文标题", "ti"),
    "authors": ("authors", "author", "作者", "作者列表", "au"),
    "year": ("year", "publication year", "年份", "发表年份", "出版年", "py"),
    "doi": ("doi", "do"), "journal": ("journal", "venue", "期刊", "来源期刊", "jo"),
    "project": ("project", "project id", "项目号", "项目", "课题"),
    "version": ("version", "版本", "版次", "版本号"),
    "date": ("date", "日期", "时间"), "instrument": ("instrument", "仪器", "仪器型号"),
    "rights": ("rights", "access", "license", "权限", "许可"),
    "keywords": ("keywords", "关键词", "tags", "标签"),
}
KEYS = {name: key for key, names in LABELS.items() for name in names}


def candidates(text, path):
    out = {}
    identity = identify(text)
    if identity.get("status") == "unique_label":
        doi, loc = next(iter(identity["labels"].items()))
        out["doi"] = {"value": doi, "evidence": f"{path}#L{loc['line']}", "quote": loc["quote"],
                      "method": "header DOI label"}
    for i, line in enumerate(io.StringIO(header(text)), 1):
        if i > 80:
            break
        line = line.strip()
        if len(line) > 1500:
            continue
        m = re.match(r'''^[-*| >"']*([^:=|：]{1,30}?)["'* ]*(?::|：|=|\||  - )\s*[* ]*(.+?)\s*$''', line)
        key = KEYS.get(norm(m[1])) if m else None
        if key == "doi":
            continue
        if key:
            val = m[2].strip(' ,"{}|')
            method = "label"
        elif line.startswith("# "):
            key, val, method = "title", line[2:].strip(), "heading candidate"
        else:
            continue
        if val and key not in out:
            out[key] = {"value": val, "evidence": f"{path}#L{i}", "quote": line, "method": method}
    return out


def table_rows(text, source, pointer=""):
    if source.lower().endswith((".jsonl", ".ndjson")):
        for n, line in enumerate(text.splitlines(), 1):
            if line.strip():
                yield f"{source}#L{n}", json.loads(line)
    elif source.lower().endswith(".json"):
        data = json.loads(text)
        for part in pointer.strip("/").split("/") if pointer else []:
            data = data[int(part)] if isinstance(data, list) else data[part]
        if not isinstance(data, list):
            raise ValueError("JSON table needs array or pointer to array")
        for n, row in enumerate(data):
            yield f"{source}#{pointer}/{n}", row
    else:
        reader = csv.DictReader(io.StringIO(text), delimiter="\t" if source.lower().endswith(".tsv") else ",")
        for row in reader:
            yield f"{source}#L{reader.line_num}", row


def grouped(items, key):
    groups = defaultdict(list)
    for item in items:
        groups[key(item)].append(item)
    return {k: v for k, v in groups.items() if len(v) > 1}
