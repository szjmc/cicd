"""
RAG 流水线的文档解析与切片（阶段六）。

解析刻意做成显式的：每种格式要么由具名解析器产出文本，要么抛出
``UnsupportedDocument``，好让调用方把文档标记为 FAILED 并给出真实原因，
而不是悄悄索引一个空文档。
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser

TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".log", ".yaml", ".yml"}
CSV_EXTENSIONS = {".csv", ".tsv"}
JSON_EXTENSIONS = {".json", ".jsonl"}


class UnsupportedDocument(ValueError):
    """文档无法解析成文本时抛出。"""


@dataclass
class ParsedDocument:
    text: str
    parser: str
    warnings: list[str]

    def as_dict(self) -> dict:
        return {"parser": self.parser, "text_length": len(self.text), "warnings": self.warnings}


class _HtmlTextExtractor(HTMLParser):
    """极简 HTML → 文本（无外部依赖，丢弃 script/style）。"""

    def __init__(self):
        super().__init__()
        self._parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4"):
            self._parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self._parts.append(data.strip())

    def text(self) -> str:
        raw = " ".join(self._parts)
        return re.sub(r"\n\s*\n+", "\n", raw).strip()


def _decode(data: bytes, warnings: list[str]) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    warnings.append("DECODE_FALLBACK_LATIN1")
    return data.decode("latin-1", errors="ignore")


def _parse_pdf(data: bytes, warnings: list[str]) -> str:
    try:
        from pypdf import PdfReader
    except Exception as exc:  # pragma: no cover —— 依赖守卫
        raise UnsupportedDocument(f"PDF 解析依赖缺失（pypdf）：{exc}")
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise UnsupportedDocument(f"PDF 无法打开：{exc}")
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")  # 空密码
        except Exception:
            raise UnsupportedDocument("PDF 已加密，无法解析")
    pages: list[str] = []
    for index, page in enumerate(reader.pages):
        try:
            pages.append(page.extract_text() or "")
        except Exception as exc:
            warnings.append(f"PAGE_{index + 1}_EXTRACT_FAILED: {exc}")
    text = "\n\n".join(p.strip() for p in pages if p and p.strip())
    if not text.strip():
        raise UnsupportedDocument("PDF 未提取到任何文本（可能是扫描件，需要 OCR，本阶段未接入）")
    if len(pages) > 1:
        warnings.append(f"PDF_PAGES={len(pages)}")
    return text


def _parse_docx(data: bytes, warnings: list[str]) -> str:
    try:
        import docx
    except Exception as exc:  # pragma: no cover —— 覆盖率不统计
        raise UnsupportedDocument(f"DOCX 解析依赖缺失（python-docx）：{exc}")
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise UnsupportedDocument(f"DOCX 无法打开：{exc}")
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    text = "\n".join(parts)
    if not text.strip():
        raise UnsupportedDocument("DOCX 未提取到任何文本")
    return text


def _parse_csv(text: str, warnings: list[str]) -> str:
    reader = csv.reader(io.StringIO(text))
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        raise UnsupportedDocument("CSV 为空")
    header = rows[0]
    lines = [f"表头：{' | '.join(header)}"]
    for row in rows[1:401]:
        lines.append(" | ".join(row))
    if len(rows) > 401:
        warnings.append(f"CSV_ROWS_TRUNCATED={len(rows) - 1}")
    return "\n".join(lines)


def _parse_json(text: str, warnings: list[str]) -> str:
    stripped = text.strip()
    if not stripped:
        raise UnsupportedDocument("JSON 为空")
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        # JSONL：每行一个对象
        objects = []
        for line in stripped.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                objects.append(json.loads(line))
            except json.JSONDecodeError:
                warnings.append("JSONL_LINE_SKIPPED")
        if not objects:
            raise UnsupportedDocument("JSON 无法解析（既不是 JSON 也不是 JSONL）")
        return "\n".join(json.dumps(o, ensure_ascii=False) for o in objects)

    def flatten(value, prefix="") -> list[str]:
        out: list[str] = []
        if isinstance(value, dict):
            for k, v in value.items():
                out.extend(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        elif isinstance(value, list):
            for i, v in enumerate(value[:200]):
                out.extend(flatten(v, f"{prefix}[{i}]"))
        else:
            out.append(f"{prefix}: {value}")
        return out

    return "\n".join(flatten(payload))


def parse_document(data: bytes | None, filename: str | None = None,
                   content_type: str | None = None, *, text: str | None = None) -> ParsedDocument:
    """解析来自 MinIO 的字节或内联文本，得到可检索文本。"""
    warnings: list[str] = []
    name = (filename or "").lower()
    ctype = (content_type or "").lower()
    suffix = ""
    if "." in name:
        suffix = name[name.rfind("."):]

    if text is not None and text.strip():
        return ParsedDocument(text=text.strip(), parser="text", warnings=warnings)
    if not data:
        raise UnsupportedDocument("没有可解析的内容（既无原始对象也无正文）")

    if suffix == ".pdf" or "pdf" in ctype:
        return ParsedDocument(_parse_pdf(data, warnings), "pdf", warnings)
    if suffix == ".docx" or "wordprocessingml" in ctype:
        return ParsedDocument(_parse_docx(data, warnings), "docx", warnings)
    if suffix in CSV_EXTENSIONS or "csv" in ctype:
        return ParsedDocument(_parse_csv(_decode(data, warnings), warnings), "csv", warnings)
    if suffix in JSON_EXTENSIONS or "json" in ctype:
        return ParsedDocument(_parse_json(_decode(data, warnings), warnings), "json", warnings)
    if suffix in (".html", ".htm") or "html" in ctype:
        extractor = _HtmlTextExtractor()
        extractor.feed(_decode(data, warnings))
        parsed = extractor.text()
        if not parsed:
            raise UnsupportedDocument("HTML 未提取到正文")
        return ParsedDocument(parsed, "html", warnings)
    if suffix in (".md", ".markdown") or "markdown" in ctype:
        parsed = _decode(data, warnings).strip()
        if not parsed:
            raise UnsupportedDocument("Markdown 内容为空")
        return ParsedDocument(parsed, "markdown", warnings)
    if suffix in TEXT_EXTENSIONS or ctype.startswith("text/"):
        parsed = _decode(data, warnings).strip()
        if not parsed:
            raise UnsupportedDocument("文本内容为空")
        return ParsedDocument(parsed, "text", warnings)
    if suffix == ".doc":
        raise UnsupportedDocument("旧版 .doc 不支持（请另存为 .docx 或 PDF）")
    # 最后手段：尝试按 UTF-8 文本读取，否则明确报错
    try:
        parsed = data.decode("utf-8").strip()
    except UnicodeDecodeError:
        raise UnsupportedDocument(f"不支持的内容类型：{content_type or suffix or 'unknown'}")
    if not parsed:
        raise UnsupportedDocument("内容为空")
    warnings.append("EXTENSION_UNKNOWN_ASSUMED_TEXT")
    return ParsedDocument(parsed, "text", warnings)


_BOUNDARY = re.compile(r"(?<=[。！？；!?;\n])")


def split_sentences(text: str) -> list[str]:
    """按类句子边界切分，不会在中英混排的句子中间截断。"""
    parts = [p.strip() for p in _BOUNDARY.split(text) if p and p.strip()]
    return parts or [text]


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 80) -> list[dict]:
    """
    按句子边界滑窗，返回 ``[{content, char_start, char_end}]``。

    保证：每片 <= ``chunk_size + 最长句长``、无空片、
    且拼接后覆盖全文（不会悄悄丢内容）。

    """
    chunk_size = max(120, int(chunk_size or 600))
    overlap = max(0, min(int(overlap or 0), chunk_size // 2))
    text = (text or "").strip()
    if not text:
        return []

    chunks: list[dict] = []
    buffer = ""
    cursor = 0
    chunk_start = 0
    for sentence in split_sentences(text):
        if buffer and len(buffer) + len(sentence) + 1 > chunk_size:
            content = buffer.strip()
            end = chunk_start + len(content)
            chunks.append({"content": content, "char_start": chunk_start, "char_end": end})
            tail = content[-overlap:] if overlap else ""
            buffer = tail + (" " if tail and not tail.endswith("\n") else "") + sentence
            chunk_start = max(0, end - len(tail))
        else:
            buffer = f"{buffer} {sentence}".strip() if buffer else sentence
        cursor += len(sentence)
    if buffer.strip():
        content = buffer.strip()
        chunks.append({"content": content, "char_start": chunk_start,
                       "char_end": chunk_start + len(content)})
    return chunks


def estimate_tokens(text: str) -> int:
    """粗略 token 估算：中文字符算 1，英文单词算 1。"""
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    latin = len(re.findall(r"[A-Za-z0-9_]+", text))
    return int(cjk + latin)
