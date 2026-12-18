"""Universal material renderer: PDF, DOCX/DOC, PPTX/PPT slides, XLSX, TXT/MD, Images, and fallback."""

from __future__ import annotations

import asyncio
import gc
import html
import io
import os
import resource
import shutil
import subprocess
import tempfile
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

OFFICE_EXTS = {".docx", ".doc", ".pptx", ".ppt", ".odp", ".odt", ".rtf", ".xlsx", ".xls", ".ods"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}
TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".log"}

# Strict low-RAM in-memory LRU cache: max 20 MB total, max 2 documents, 15 min TTL
MAX_CACHE_BYTES = 20 * 1024 * 1024
MAX_SINGLE_CACHE_ITEM_BYTES = 12 * 1024 * 1024
MAX_CACHE_ITEMS = 2
CACHE_TTL_SEC = 900.0

_CONVERTED_PDF_CACHE: OrderedDict[str, tuple[bytes, float]] = OrderedDict()
_CACHE_TOTAL_BYTES = 0


def _purge_expired_locked() -> None:
    global _CACHE_TOTAL_BYTES
    now = time.monotonic()
    expired = [k for k, (_data, ts) in _CONVERTED_PDF_CACHE.items() if (now - ts) > CACHE_TTL_SEC]
    for k in expired:
        data, _ts = _CONVERTED_PDF_CACHE.pop(k)
        _CACHE_TOTAL_BYTES = max(0, _CACHE_TOTAL_BYTES - len(data))


def get_cached_bytes(cache_key: str) -> bytes | None:
    _purge_expired_locked()
    entry = _CONVERTED_PDF_CACHE.get(cache_key)
    if entry is None:
        return None
    data, _ts = entry
    _CONVERTED_PDF_CACHE[cache_key] = (data, time.monotonic())
    _CONVERTED_PDF_CACHE.move_to_end(cache_key)
    return data


def put_cached_bytes(cache_key: str, data: bytes) -> bool:
    """Stores bytes only if within strict low-RAM budget; evicts oldest items automatically."""
    global _CACHE_TOTAL_BYTES
    _purge_expired_locked()
    size = len(data)
    if size > MAX_SINGLE_CACHE_ITEM_BYTES:
        return False

    if cache_key in _CONVERTED_PDF_CACHE:
        old_data, _ = _CONVERTED_PDF_CACHE.pop(cache_key)
        _CACHE_TOTAL_BYTES = max(0, _CACHE_TOTAL_BYTES - len(old_data))

    while _CONVERTED_PDF_CACHE and (
        len(_CONVERTED_PDF_CACHE) >= MAX_CACHE_ITEMS or (_CACHE_TOTAL_BYTES + size) > MAX_CACHE_BYTES
    ):
        _k, (evicted, _ts) = _CONVERTED_PDF_CACHE.popitem(last=False)
        _CACHE_TOTAL_BYTES = max(0, _CACHE_TOTAL_BYTES - len(evicted))

    _CONVERTED_PDF_CACHE[cache_key] = (data, time.monotonic())
    _CACHE_TOTAL_BYTES += size
    return True


def clear_memory_cache() -> dict[str, Any]:
    global _CACHE_TOTAL_BYTES
    freed = _CACHE_TOTAL_BYTES
    items = len(_CONVERTED_PDF_CACHE)
    _CONVERTED_PDF_CACHE.clear()
    _CACHE_TOTAL_BYTES = 0
    gc.collect()
    return {"cleared_items": items, "freed_mb": round(freed / (1024 * 1024), 2)}


def get_process_memory_stats() -> dict[str, Any]:
    """Reads current process RSS memory without requiring external psutil."""
    _purge_expired_locked()
    rss_kb = 0
    # Linux /proc/self/status gives live current VmRSS (not peak)
    status_file = Path("/proc/self/status")
    if status_file.is_file():
        try:
            for line in status_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        rss_kb = int(parts[1])
                    break
        except Exception:
            pass
    if rss_kb == 0:
        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_kb = int(usage / 1024) if os.name != "posix" else int(usage)

    return {
        "rss_mb": round(rss_kb / 1024.0, 1),
        "cache_mb": round(_CACHE_TOTAL_BYTES / (1024.0 * 1024.0), 2),
        "cache_items": len(_CONVERTED_PDF_CACHE),
        "cache_limit_mb": round(MAX_CACHE_BYTES / (1024.0 * 1024.0), 1),
    }


def detect_material_kind(filename_or_path: str, mime_type: str = "") -> dict[str, str]:
    """Classifies any attached lesson/simulado material into a rendering mode."""
    ext = Path(filename_or_path or "").suffix.lower()
    mime = (mime_type or "").lower()

    if ext == ".pdf" or mime == "application/pdf":
        return {"kind": "pdf", "ext": ".pdf", "label": "PDF"}
    if ext in OFFICE_EXTS or any(
        k in mime for k in ("wordprocessingml", "presentationml", "spreadsheetml", "msword", "ms-powerpoint", "ms-excel", "opendocument", "rtf")
    ):
        if not ext:
            if "presentationml" in mime or "powerpoint" in mime:
                ext = ".pptx"
            elif "spreadsheetml" in mime or "excel" in mime:
                ext = ".xlsx"
            else:
                ext = ".docx"
        label = ext.lstrip(".").upper()
        return {"kind": "office", "ext": ext, "label": label}
    if ext in IMAGE_EXTS or mime.startswith("image/"):
        return {"kind": "image", "ext": ext or ".png", "label": (ext.lstrip(".") or "IMG").upper()}
    if ext in TEXT_EXTS or mime.startswith("text/"):
        return {"kind": "text", "ext": ext or ".txt", "label": (ext.lstrip(".") or "TXT").upper()}
    return {"kind": "other", "ext": ext or "", "label": (ext.lstrip(".") or "ARQUIVO").upper()}


def libreoffice_available() -> bool:
    return bool(shutil.which("soffice") or shutil.which("libreoffice"))


def _convert_office_to_pdf_sync(raw_bytes: bytes, ext: str) -> bytes | None:
    """Converts DOCX/PPTX/DOC/PPT/ODP/ODT/XLSX bytes to PDF via headless LibreOffice in a temp dir."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    suffix = ext if ext.startswith(".") else f".{ext}"
    with tempfile.TemporaryDirectory(prefix="medinteli_conv_") as tmp:
        tmp_path = Path(tmp)
        src = tmp_path / f"input{suffix}"
        src.write_bytes(raw_bytes)
        cmd = [
            soffice,
            "--headless",
            "--nologo",
            "--nofirststartwizard",
            "--convert-to",
            "pdf",
            "--outdir",
            str(tmp_path),
            str(src),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=45, check=False)
            pdf_out = tmp_path / "input.pdf"
            if proc.returncode == 0 and pdf_out.is_file():
                return pdf_out.read_bytes()
        except Exception:
            return None
    return None


async def convert_office_to_pdf(cache_key: str, raw_bytes: bytes, ext: str) -> bytes | None:
    cached = get_cached_bytes(cache_key)
    if cached is not None:
        return cached

    pdf_bytes = await asyncio.to_thread(_convert_office_to_pdf_sync, raw_bytes, ext)
    if pdf_bytes:
        put_cached_bytes(cache_key, pdf_bytes)
    return pdf_bytes


def render_docx_html(raw_bytes: bytes) -> tuple[str, str]:
    """Pure-Python fallback renderer for .docx -> (html, plain_text_excerpt)."""
    import docx  # type: ignore[import-untyped]

    doc = docx.Document(io.BytesIO(raw_bytes))
    html_parts: list[str] = []
    text_parts: list[str] = []

    for para in doc.paragraphs:
        txt = para.text.strip()
        if not txt:
            continue
        text_parts.append(txt)
        style_name = (para.style.name or "").lower() if para.style else ""
        safe = html.escape(txt)
        if "heading 1" in style_name or "title" in style_name:
            html_parts.append(f"<h2>{safe}</h2>")
        elif "heading 2" in style_name:
            html_parts.append(f"<h3>{safe}</h3>")
        elif "heading" in style_name:
            html_parts.append(f"<h4>{safe}</h4>")
        elif "list" in style_name:
            html_parts.append(f"<p class='doc-bullet'>• {safe}</p>")
        else:
            html_parts.append(f"<p>{safe}</p>")

    for table in doc.tables:
        rows_html = []
        for row in table.rows:
            cells = "".join(f"<td>{html.escape(c.text.strip())}</td>" for c in row.cells)
            rows_html.append(f"<tr>{cells}</tr>")
        if rows_html:
            html_parts.append(f"<table class='doc-table'>{''.join(rows_html)}</table>")

    body = "\n".join(html_parts) or "<p class='muted'>Documento sem texto visível.</p>"
    return f"<div class='doc-preview'>{body}</div>", "\n".join(text_parts)[:4000]


def render_pptx_html(raw_bytes: bytes) -> tuple[str, str]:
    """Pure-Python fallback renderer for .pptx slides -> (html, plain_text_excerpt)."""
    from pptx import Presentation  # type: ignore[import-untyped]

    prs = Presentation(io.BytesIO(raw_bytes))
    slides_html: list[str] = []
    text_parts: list[str] = []

    for idx, slide in enumerate(prs.slides, start=1):
        lines = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                for p in shape.text_frame.paragraphs:
                    t = p.text.strip()
                    if t:
                        lines.append(t)
                        text_parts.append(t)
        title_html = f"<h3>Slide {idx}</h3>"
        body_html = (
            "".join(f"<p>{html.escape(line)}</p>" for line in lines)
            if lines
            else "<p class='muted'>(Slide visual sem texto extraível)</p>"
        )
        slides_html.append(f"<div class='slide-card'>{title_html}{body_html}</div>")

    return f"<div class='slides-preview'>{''.join(slides_html)}</div>", "\n".join(text_parts)[:4000]


def render_text_html(raw_bytes: bytes) -> tuple[str, str]:
    try:
        txt = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        txt = raw_bytes.decode("latin-1", errors="replace")
    safe = html.escape(txt)
    return f"<pre class='text-doc-preview'>{safe}</pre>", txt[:4000]
