"""Optional cloud reader: LandingAI ADE Parse, for scans and tables [2026-12-01].

Off unless the user saves their own LandingAI key and ticks the consent: the
whole PDF is then sent to LandingAI. Facts from docs.landing.ai (read 2026-12-01):
- POST /v1/ade/parse, multipart `document`, header `Authorization: Bearer <key>`,
  optional `model` (dpt-2-latest); US or EU (GDPR residency) endpoint;
- answer: `chunks[]` with `markdown`, `type` and `grounding {box: left/top/right/
  bottom normalized 0-1, page: 0-based}`, `metadata.credit_usage`; 206 when some
  pages failed;
- at most 100 pages per request; 3 credits per page; new accounts start with
  1,000 free credits; zero data retention only on Team/Enterprise plans.
The BPDE is never sent (server side check).
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import fitz
import httpx

from .ingest import ARTICLE_RE
from .settings import decrypt_key, encrypt_key
from .store import home

ENDPOINTS = {
    "us": "https://api.va.landing.ai/v1/ade/parse",
    "eu": "https://api.va.eu-west-1.landing.ai/v1/ade/parse",
}
MODEL = "dpt-2-latest"
PART_PAGES = 100          # ADE Parse limit per request
MAX_PAGES = 1000          # refuse larger PDFs here (cost guard)
CREDITS_PER_PAGE = 3
MAX_TEXT = 1800           # longer chunks (big tables) are cut into pieces
TIMEOUT = 600


class AdeError(Exception):
    """Message safe to show to the user (never contains the key)."""


# ---------- settings: <home>/ade_settings.json, key encrypted with DPAPI ----------

def _path() -> Path:
    return home() / "ade_settings.json"


def _load() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def public() -> dict:
    s = _load()
    return {"region": s.get("region", "eu"), "has_key": bool(s.get("key_enc")), "consent": bool(s.get("consent"))}


def save(region: str, api_key: str | None, consent: bool) -> dict:
    """api_key None keeps the stored key."""
    if region not in ENDPOINTS:
        raise ValueError("Région LandingAI inconnue (us ou eu)")
    if not consent:
        raise ValueError("LandingAI : cochez l'accord d'envoi des PDF avant d'enregistrer")
    data = {"region": region, "consent": True}
    if api_key and api_key.strip():
        data["key_enc"] = encrypt_key(api_key.strip())
    elif _load().get("key_enc"):
        data["key_enc"] = _load()["key_enc"]
    else:
        raise ValueError("Clé LandingAI requise")
    _path().write_text(json.dumps(data, indent=2), encoding="utf-8")
    return public()


def clear() -> None:
    _path().unlink(missing_ok=True)


def config() -> dict | None:
    s = _load()
    if not (s.get("key_enc") and s.get("consent") and s.get("region") in ENDPOINTS):
        return None
    try:
        return {"url": ENDPOINTS[s["region"]], "key": decrypt_key(s["key_enc"])}
    except Exception:
        return None


# ---------- markdown -> plain text ----------

_ANCHOR = re.compile(r"<a\s+id=['\"][^'\"]*['\"]\s*>\s*</a>", re.I)
_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.I | re.S)
_CELL = re.compile(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", re.I | re.S)
_TABLE = re.compile(r"<table\b[^>]*>.*?</table>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")


def _plain(fragment: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", fragment)).split())


def clean_markdown(md: str) -> str:
    """ADE markdown to searchable text: anchors dropped, HTML tables as 'a | b | c' rows."""
    md = _ANCHOR.sub("", md or "")

    def table(m):
        rows = [" | ".join(_plain(c) for c in _CELL.findall(r)) for r in _ROW.findall(m.group(0))]
        return "\n" + "\n".join(r for r in rows if r.strip(" |")) + "\n"

    md = _TABLE.sub(table, md)
    lines = [" ".join(html.unescape(_TAG.sub(" ", ln)).split()) for ln in md.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _pieces(text: str) -> list[str]:
    if len(text) <= MAX_TEXT:
        return [text]
    out, buf = [], ""
    for line in text.split("\n"):
        while len(line) > MAX_TEXT:          # a single huge line
            if buf:
                out.append(buf); buf = ""
            out.append(line[:MAX_TEXT]); line = line[MAX_TEXT:]
        if buf and len(buf) + 1 + len(line) > MAX_TEXT:
            out.append(buf); buf = line
        else:
            buf = f"{buf}\n{line}" if buf else line
    if buf:
        out.append(buf)
    return out


def to_chunks(doc: str, ade_chunks: list[dict], page_sizes: dict[int, tuple[float, float]],
              page_offset: int = 0, article: str | None = None, start: int = 0) -> list[dict]:
    """ADE chunks -> SafqaDesk chunks (1-based page, box in PDF points, article label)."""
    items = []
    for c in ade_chunks:
        g = c.get("grounding") or {}
        page = int(g.get("page", 0)) + page_offset + 1
        text = clean_markdown(c.get("markdown", ""))
        if not text or page not in page_sizes:
            continue
        b = g.get("box") or {}
        w, h = page_sizes[page]
        box = [round(float(b.get("left", 0)) * w, 1), round(float(b.get("top", 0)) * h, 1),
               round(float(b.get("right", 1)) * w, 1), round(float(b.get("bottom", 1)) * h, 1)]
        items.append((page, box[1], box[0], text, box))
    items.sort(key=lambda x: (x[0], x[1], x[2]))
    out = []
    for page, _, _, text, box in items:
        m = ARTICLE_RE.match(text)
        if m:
            article = m.group(1)
        for piece in _pieces(text):
            out.append({"id": f"{doc}#p{page}a{start + len(out)}", "doc": doc, "page": page,
                        "article": article, "text": piece, "bboxes": [box]})
    return out


# ---------- calling LandingAI ----------

def _post(cfg: dict, name: str, blob: bytes) -> dict:
    try:
        r = httpx.post(cfg["url"], headers={"Authorization": f"Bearer {cfg['key']}"},
                       files={"document": (name, blob, "application/pdf")}, data={"model": MODEL},
                       timeout=TIMEOUT)
    except httpx.HTTPError:
        raise AdeError("LandingAI injoignable : vérifiez la connexion Internet")
    if r.status_code in (401, 403):
        raise AdeError("LandingAI a refusé la clé : vérifiez-la dans ade.landing.ai")
    if r.status_code == 402:
        raise AdeError("LandingAI : crédits épuisés sur ce compte")
    if r.status_code == 429:
        raise AdeError("LandingAI : trop de demandes, réessayez dans une minute")
    if r.status_code == 422:
        raise AdeError("LandingAI n'a pas pu lire ce PDF")
    if r.status_code >= 400:
        raise AdeError(f"LandingAI : erreur {r.status_code}")
    try:
        return r.json()
    except ValueError:
        raise AdeError("LandingAI : réponse illisible")


def read_pdf(path: Path, doc: str, cfg: dict) -> dict:
    """Send the PDF (in parts of 100 pages) and return {'pages', 'chunks', 'ocr_pages', 'credits'}."""
    with fitz.open(path) as pdf:
        n = pdf.page_count
        if n > MAX_PAGES:
            raise AdeError(f"PDF trop long pour LandingAI ici ({n} pages, maximum {MAX_PAGES})")
        sizes = {i + 1: (pdf[i].rect.width, pdf[i].rect.height) for i in range(n)}
        parts = []
        for first in range(0, n, PART_PAGES):
            last = min(first + PART_PAGES, n) - 1
            if first == 0 and last == n - 1:
                parts.append((0, path.read_bytes()))
            else:
                with fitz.open() as part:
                    part.insert_pdf(pdf, from_page=first, to_page=last)
                    parts.append((first, part.tobytes()))
    chunks, credits, article = [], 0, None
    for offset, blob in parts:
        res = _post(cfg, doc, blob)
        new = to_chunks(doc, res.get("chunks") or [], sizes, offset, article, start=len(chunks))
        if new:
            article = new[-1]["article"]
        chunks += new
        try:
            credits += float((res.get("metadata") or {}).get("credit_usage") or 0)
        except (TypeError, ValueError):
            pass
    seen = {c["page"] for c in chunks}
    return {"pages": n, "chunks": chunks, "ocr_pages": [p for p in range(1, n + 1) if p not in seen],
            "credits": int(credits) if credits == int(credits) else credits}
