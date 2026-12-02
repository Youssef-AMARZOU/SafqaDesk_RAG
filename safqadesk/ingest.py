"""PDF ingestion: page-level text chunks with bounding boxes and article labels.

Each chunk keeps (doc, page, article, bbox list) so an answer can cite the exact
page and the viewer can highlight the exact zone.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import fitz  # PyMuPDF

MAX_CHUNK_CHARS = 900
MIN_PAGE_CHARS = 25  # below this a page is considered image-only (needs OCR)

ARTICLE_RE = re.compile(
    r"^\s*(?:ARTICLE|Article|ART\.|Art\.)\s*(\d+(?:[.\-]\d+)*)\b", re.MULTILINE
)

DOC_KINDS = ("RC", "CPS", "BPDE", "AUTRE")


@dataclass
class Chunk:
    id: str
    doc: str
    page: int  # 1-based
    article: str | None
    text: str
    bboxes: list[list[float]] = field(default_factory=list)


def guess_kind(filename: str) -> str:
    """Guess the DCE piece from its file name (RC, CPS, BPDE, or AUTRE)."""
    name = filename.upper()
    if re.search(r"(?<![A-Z0-9])RC(?![A-Z0-9])|REGLEMENT|RÈGLEMENT|R\.C\.", name):
        return "RC"
    if re.search(r"CPS|CAHIER|CCTP|CCAP", name):
        return "CPS"
    if re.search(r"BPDE|BORDEREAU|DQE|DETAIL|DÉTAIL|ESTIMATIF", name):
        return "BPDE"
    return "AUTRE"


def _blocks(page: fitz.Page) -> list[tuple[list[float], str]]:
    out = []
    for b in page.get_text("blocks", sort=True):
        x0, y0, x1, y1, text, _no, btype = b[:7]
        if btype != 0:
            continue
        text = " ".join(text.split())
        if text:
            out.append(([round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)], text))
    return out


def _chunk_pages(doc_name: str, n_pages: int, page_blocks) -> dict:
    """Cut pages into chunks. page_blocks yields (0-based page, blocks) in order."""
    chunks: list[Chunk] = []
    ocr_pages: list[int] = []
    current_article: str | None = None
    for pno, blocks in page_blocks:
        if sum(len(t) for _, t in blocks) < MIN_PAGE_CHARS:
            ocr_pages.append(pno + 1)
            continue
        buf_text: list[str] = []
        buf_boxes: list[list[float]] = []
        buf_article = current_article

        def flush():
            if buf_text:
                chunks.append(
                    Chunk(
                        id=f"{doc_name}#p{pno + 1}c{len(chunks)}",
                        doc=doc_name,
                        page=pno + 1,
                        article=buf_article,
                        text=" ".join(buf_text),
                        bboxes=list(buf_boxes),
                    )
                )

        for box, text in blocks:
            m = ARTICLE_RE.match(text)
            starts_article = m is not None
            too_long = sum(len(t) for t in buf_text) + len(text) > MAX_CHUNK_CHARS
            if buf_text and (starts_article or too_long):
                flush()
                buf_text, buf_boxes = [], []
            if starts_article:
                current_article = m.group(1)
            if not buf_text:
                buf_article = current_article
            buf_text.append(text)
            buf_boxes.append(box)
        flush()
    return {
        "doc": doc_name,
        "pages": n_pages,
        "ocr_pages": ocr_pages,
        "chunks": [asdict(c) for c in chunks],
    }


def ingest_pdf(path: Path, doc_name: str | None = None) -> dict:
    """Read a PDF in this process and return {'doc', 'pages', 'ocr_pages', 'chunks'}.

    Pages whose text layer is (almost) empty are listed in 'ocr_pages': the MVP
    does not OCR them, it reports them so nothing is silently skipped.
    The server uses ingest_pdf_safe, which cannot be crashed by a bad PDF.
    """
    doc_name = doc_name or path.name
    with fitz.open(path) as pdf:
        n = pdf.page_count
        return _chunk_pages(doc_name, n, ((pno, _blocks(pdf[pno])) for pno in range(n)))


# ---------- crash-safe reading [2026-12-01] ----------
# PyMuPDF can crash the whole process (segfault) on some malformed PDFs; the
# EHTP building guide did it on pages 1 and 207. The server therefore reads
# PDFs in a child process. A page that kills or hangs the child is read again
# with pdfplumber (pure Python), or reported as unread if that fails too.

TEST_CRASH_ENV = "SAFQA_TEST_CRASH_PAGES"  # tests only: 1-based pages where the child dies
PAGE_TIMEOUT = 60  # seconds allowed for one page before the child is stopped
MAX_RESTARTS = 25  # past this many crashing pages, the rest goes to pdfplumber


def _extract_worker(path: str, start: int, conn) -> None:
    crash = {int(x) for x in os.environ.get(TEST_CRASH_ENV, "").split(",") if x.strip()}
    with fitz.open(path) as pdf:
        conn.send(("count", pdf.page_count))
        for pno in range(start, pdf.page_count):
            if pno + 1 in crash:
                os._exit(139)
            conn.send(("page", pno, _blocks(pdf[pno])))
    conn.send(("done",))
    conn.close()


def _run_child(path: Path, start: int, got: dict, timeout: float):
    """Read pages from `start` in a child process, storing them in `got`.

    Returns (page count or None, page that crashed or hung, or None when done).
    """
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_extract_worker, args=(str(path), start, child), daemon=True)
    proc.start()
    child.close()
    n, nxt = None, start
    try:
        while True:
            if not parent.poll(timeout):
                proc.kill()
                return n, nxt
            msg = parent.recv()
            if msg[0] == "count":
                n = msg[1]
            elif msg[0] == "page":
                got[msg[1]] = msg[2]
                nxt = msg[1] + 1
            else:
                return n, None
    except (EOFError, OSError):
        return n, nxt
    finally:
        parent.close()
        proc.join(5)
        if proc.is_alive():
            proc.kill()


def _plumber_blocks(path: Path, pages: list[int]) -> dict[int, list]:
    """Fallback text, one block per line with its box, for some 0-based pages.

    A page pdfplumber cannot read either is left out (it then counts as unread).
    """
    out: dict[int, list] = {}
    try:
        import pdfplumber

        with pdfplumber.open(path) as pdf:
            for pno in pages:
                try:
                    words = pdf.pages[pno].extract_words()
                except Exception:
                    continue
                lines: list[list[dict]] = []
                for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
                    if lines and abs(lines[-1][0]["top"] - w["top"]) < 3:
                        lines[-1].append(w)
                    else:
                        lines.append([w])
                blocks = []
                for ln in lines:
                    text = " ".join(" ".join(w["text"] for w in ln).split())
                    if text:
                        box = [min(w["x0"] for w in ln), min(w["top"] for w in ln),
                               max(w["x1"] for w in ln), max(w["bottom"] for w in ln)]
                        blocks.append(([round(v, 1) for v in box], text))
                out[pno] = blocks
    except Exception:
        pass
    return out


def _plumber_count(path: Path) -> int:
    try:
        import pdfplumber

        with pdfplumber.open(path) as pdf:
            return len(pdf.pages)
    except Exception:
        return 0


def ingest_pdf_safe(path: Path, doc_name: str | None = None,
                    page_timeout: float = PAGE_TIMEOUT) -> dict:
    """Like ingest_pdf, but a crash or hang inside PyMuPDF cannot stop the caller.

    Adds 'fallback_pages': pages PyMuPDF could not read, read with pdfplumber
    instead. A page neither library can read is listed in 'ocr_pages' (unread).
    """
    doc_name = doc_name or path.name
    got: dict[int, list] = {}
    failed: list[int] = []
    n, start = None, 0
    while True:
        count, crashed = _run_child(path, start, got, page_timeout)
        n = count if count is not None else n
        if crashed is None:
            break
        if n is None:  # PyMuPDF could not even open the file
            n = _plumber_count(path)
            failed = [p for p in range(n) if p not in got]
            break
        failed.append(crashed)
        start = crashed + 1
        if start >= n:
            break
        if len(failed) >= MAX_RESTARTS:
            failed += [p for p in range(start, n) if p not in got]
            break
    return _finish(path, doc_name, n, got, failed)


def _chars(blocks) -> int:
    return sum(len(t) for _, t in blocks)


def _finish(path: Path, doc_name: str, n: int, got: dict[int, list], failed: list[int]) -> dict:
    """Second reader for pages PyMuPDF crashed on or read (almost) empty, then chunk.

    An almost empty page is usually a scan (pdfplumber finds nothing either and
    it stays unread), but PyMuPDF 2.2 also returns nothing for some text pages
    that pdfplumber reads (EHTP guide page 207) [2026-12-01].
    """
    thin = [p for p in range(n) if p not in failed and _chars(got.get(p, [])) < MIN_PAGE_CHARS]
    retry = sorted(set(failed) | set(thin))
    second = _plumber_blocks(path, retry) if retry else {}
    used = []
    for p, blocks in second.items():
        if _chars(blocks) >= MIN_PAGE_CHARS or p in failed:
            got[p] = blocks
            used.append(p)
    result = _chunk_pages(doc_name, n, ((p, got.get(p, [])) for p in range(n)))
    result["fallback_pages"] = sorted(p + 1 for p in used if p + 1 not in result["ocr_pages"])
    return result


def render_page_png(path: Path, page: int, highlight: list[list[float]] | None = None,
                    zoom: float = 1.5) -> bytes:
    """Render one page (1-based) to PNG, with optional highlight rectangles."""
    with fitz.open(path) as pdf:
        if not 1 <= page <= pdf.page_count:
            raise ValueError(f"page {page} hors limites (1..{pdf.page_count})")
        p = pdf[page - 1]
        if highlight:
            for x0, y0, x1, y1 in highlight:
                r = fitz.Rect(x0 - 2, y0 - 2, x1 + 2, y1 + 2)
                annot = p.add_highlight_annot(r)
                annot.set_colors(stroke=(1.0, 0.85, 0.2))
                annot.update(opacity=0.45)
        pix = p.get_pixmap(matrix=fitz.Matrix(zoom, zoom), annots=True)
        return pix.tobytes("png")
