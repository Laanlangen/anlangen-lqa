"""文档解析：把「各种文件」变成纯文本。

原则：
- 只用标准库也能跑（txt/md/html/csv/srt/vtt/docx/pptx/xlsx 全部内置解析）；
- PDF 交给可选包（pdfplumber / pypdf），没装就明确说「不支持」，不装作读到了；
- 解析失败不抛异常，返回 None + 原因，由上层记 skipped，不拖垮整批。
"""
from __future__ import annotations

import csv
import html as _html
import io
import json
import os
import re
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import List, Optional, Tuple

from . import config

_NS_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_NS_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


@dataclass
class Doc:
    title: str = ""
    text: str = ""
    url: str = ""
    source: str = ""
    lang: str = ""
    level: str = "private"
    tags: List[str] = field(default_factory=list)
    published_at: str = ""
    ext: str = ""
    path: str = ""

    def as_dict(self) -> dict:
        d = {"title": self.title, "text": self.text, "level": self.level}
        if self.url:
            d["url"] = self.url
        if self.source:
            d["source"] = self.source
        if self.lang:
            d["lang"] = self.lang
        if self.tags:
            d["tags"] = self.tags
        if self.published_at:
            d["published_at"] = self.published_at
        return d


# --------------------------------------------------------------------------- #
# HTML
# --------------------------------------------------------------------------- #
class _HTMLText(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg"}
    BREAK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
             "section", "article", "blockquote", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._title = False
        self.title = ""
        self.parts: List[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._title = True
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._title = False
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip:
            return
        if self._title:
            self.title += data.strip()
            return
        s = data.strip()
        if s:
            self.parts.append(s)


def html_to_text(raw: str) -> Tuple[str, str]:
    p = _HTMLText()
    p.feed(raw)
    text = re.sub(r"[ \t]+\n", "\n", "".join(p.parts)).replace("\xa0", " ")
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines = [ln.strip() for ln in text.splitlines()]
    return p.title.strip(), "\n".join(ln for ln in lines if ln)


# --------------------------------------------------------------------------- #
# Office（zip + xml，标准库直读）
# --------------------------------------------------------------------------- #
def _docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    out = []
    for p in root.iter(_NS_W + "p"):
        s = "".join(t.text or "" for t in p.iter(_NS_W + "t"))
        if s.strip():
            out.append(s.strip())
    return "\n".join(out)


def _pptx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted((n for n in z.namelist()
                        if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                       key=lambda n: int(re.findall(r"(\d+)", n)[-1]))
        chunks = []
        for n in names:
            root = ET.fromstring(z.read(n))
            lines = []
            for p in root.iter(_NS_A + "p"):
                s = "".join(t.text or "" for t in p.iter(_NS_A + "t"))
                if s.strip():
                    lines.append(s.strip())
            if lines:
                chunks.append("\n".join(lines))
    return "\n\n".join(chunks)


def _xlsx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        shared: List[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join(t.text or "" for t in si.iter()
                                      if t.tag.endswith("}t")))
        sheets = sorted((n for n in z.namelist()
                         if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"(\d+)", n)[-1]))
        rows_out = []
        for n in sheets:
            root = ET.fromstring(z.read(n))
            for row in root.iter():
                if not row.tag.endswith("}row"):
                    continue
                cells = []
                for c in row:
                    if not c.tag.endswith("}c"):
                        continue
                    t = c.get("t")
                    v = ""
                    if t == "inlineStr":
                        v = "".join(x.text or "" for x in c.iter()
                                    if x.tag.endswith("}t"))
                    else:
                        node = next((x for x in c if x.tag.endswith("}v")), None)
                        if node is not None and node.text:
                            v = node.text
                            if t == "s" and v.isdigit():
                                i = int(v)
                                v = shared[i] if i < len(shared) else ""
                    cells.append(v.strip())
                if any(cells):
                    rows_out.append("\t".join(cells))
    return "\n".join(rows_out)


# --------------------------------------------------------------------------- #
# 字幕
# --------------------------------------------------------------------------- #
def _subtitle_text(raw: str) -> str:
    out = []
    for ln in raw.splitlines():
        s = ln.strip()
        if not s:
            continue
        if s.startswith("WEBVTT") or s == "NOTE":
            continue
        if s.isdigit():
            continue
        if "-->" in s:
            continue
        s = re.sub(r"<[^>]+>", "", s)
        s = re.sub(r"\{\\[^}]*\}", "", s)
        if s.strip():
            out.append(s.strip())
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# PDF（可选依赖）
# --------------------------------------------------------------------------- #
def _pdf_text(data: bytes) -> Optional[str]:
    try:
        import pdfplumber  # type: ignore
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n\n".join((pg.extract_text() or "") for pg in pdf.pages).strip()
    except ImportError:
        pass
    except Exception:
        return None
    try:
        from pypdf import PdfReader  # type: ignore
        r = PdfReader(io.BytesIO(data))
        return "\n\n".join((pg.extract_text() or "") for pg in r.pages).strip()
    except ImportError:
        return None
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def extract_bytes(name: str, data: bytes) -> Tuple[Optional[Doc], str]:
    """返回 (Doc|None, 失败原因)。"""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    title = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    title = title[: -(len(ext) + 1)] if ext and title.lower().endswith("." + ext) else title
    text = ""
    if ext == "pdf":
        text = _pdf_text(data) or ""
        if not text:
            return None, "PDF 需要可选包 pdfplumber 或 pypdf（未安装或扫描件无文字层）"
    else:
        try:
            raw = data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                raw = data.decode("gb18030")
            except UnicodeDecodeError:
                raw = data.decode("latin-1", "replace")
        if ext in ("html", "htm"):
            t, text = html_to_text(raw)
            title = t or title
        elif ext in ("md", "markdown", "txt"):
            text = raw
        elif ext == "csv":
            rows = list(csv.reader(io.StringIO(raw)))
            text = "\n".join("\t".join(c.strip() for c in r) for r in rows if any(r))
        elif ext == "json":
            try:
                obj = json.loads(raw)
            except ValueError:
                text = raw
            else:
                if isinstance(obj, list):
                    text = "\n".join(json.dumps(x, ensure_ascii=False) for x in obj)
                else:
                    text = str(obj.get("text") or obj.get("content") or json.dumps(obj, ensure_ascii=False))
        elif ext in ("srt", "vtt"):
            text = _subtitle_text(raw)
        elif ext == "docx":
            text = _docx_text(data)
        elif ext == "pptx":
            text = _pptx_text(data)
        elif ext == "xlsx":
            text = _xlsx_text(data)
        else:
            return None, "不支持的扩展名：.%s" % (ext or "?")
    text = text.strip()
    if not text:
        return None, "正文为空"
    return Doc(title=title.strip()[:200], text=text, source=title[:120], ext=ext, path=name), ""


def extract_file(path: str) -> Tuple[Optional[Doc], str]:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        return None, "读取失败：%s" % e
    doc, why = extract_bytes(os.path.basename(path), data)
    if doc:
        doc.path = path
        if not doc.url:
            doc.url = "file://" + os.path.abspath(path).replace("\\", "/")
    return doc, why


def extract_url(url: str) -> Tuple[Optional[Doc], str]:
    req = urllib.request.Request(url, headers={"User-Agent": config.UA})
    try:
        with urllib.request.urlopen(req, timeout=config.TIMEOUT) as r:
            ctype = r.headers.get("Content-Type", "")
            data = r.read(5 * 1024 * 1024)
    except Exception as e:  # noqa: BLE001
        return None, "抓取失败：%s" % e
    host = url.split("/")[2] if url.count("/") >= 2 else url
    if "pdf" in ctype.lower() or url.lower().endswith(".pdf"):
        doc, why = extract_bytes(host + ".pdf", data)
    else:
        try:
            raw = data.decode("utf-8")
        except UnicodeDecodeError:
            raw = data.decode("gb18030", "replace")
        t, text = html_to_text(raw)
        doc = Doc(title=t or host, text=text) if text else None
        why = "" if doc else "页面无正文"
    if not doc:
        return None, why
    doc.url = url
    doc.source = host
    return doc, ""


def collect(paths: List[str]) -> Tuple[List[Doc], List[Tuple[str, str]]]:
    """路径可以是本地文件/目录或 http(s) 链接。返回 (docs, skipped[(位置, 原因)])。"""
    docs: List[Doc] = []
    skipped: List[Tuple[str, str]] = []
    for p in paths:
        if p.startswith("http://") or p.startswith("https://"):
            doc, why = extract_url(p)
            (docs.append(doc) if doc else skipped.append((p, why)))
        elif os.path.isdir(p):
            for root, _dirs, files in os.walk(p):
                if any(part.startswith(".") for part in root.split(os.sep)):
                    continue
                for fn in sorted(files):
                    full = os.path.join(root, fn)
                    doc, why = extract_file(full)
                    (docs.append(doc) if doc else skipped.append((full, why)))
        else:
            doc, why = extract_file(p)
            (docs.append(doc) if doc else skipped.append((p, why)))
    return docs, skipped


def clean_text(text: str) -> str:
    return _html.unescape(text).replace("\r\n", "\n").replace("\r", "\n").strip()
