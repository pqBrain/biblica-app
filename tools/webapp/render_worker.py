"""Render one PDF page to PNG. Runs in a worker process of tools/webapp/server.py, so a PDFium
crash on an untrusted PDF only loses the worker. Kept tiny so a worker starts fast.

`pdf` is a local path, or (P8.3b) a dict describing a big remote book read over HTTP Range
through a sparse cache file: {url, cookies, size, part, blocks} (see pdf_source.range_spec)."""
from __future__ import annotations

import io

STATS: dict = {}            # last Range read: requests and bytes fetched (read by tests)


def render(pdf, index: int, width: int) -> tuple[bytes, float, float]:
    import pypdfium2 as pdfium
    rf = None
    if isinstance(pdf, dict):
        from pdf_source import RangeBlockFile
        rf = RangeBlockFile(pdf["url"], pdf.get("cookies") or {}, int(pdf["size"]), pdf["part"], pdf["blocks"])
        rf.raise_errors = False
        try:
            doc = pdfium.PdfDocument(rf)
        except Exception:
            rf.close()
            if rf.error is not None:
                raise rf.error from None
            raise
    else:
        doc = pdfium.PdfDocument(pdf)
    try:
        try:
            page = doc[index]
        except Exception:
            if rf is not None and rf.error is not None:
                raise rf.error from None
            raise
        w, h = page.get_size()
        img = page.render(scale=width / w).to_pil()
        if rf is not None and rf.error is not None:
            raise rf.error                  # pdfium may draw a page with missing data
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "PNG", optimize=False)
        return buf.getvalue(), w, h
    finally:
        doc.close()
        if rf is not None:
            STATS.update(requests=rf.requests, bytes=rf.fetched)
            rf.close()
