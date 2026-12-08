"""Local HTTP sidecar (127.0.0.1 only) + static UI."""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from . import ade, settings
from .answer import LANG_NAMES, answer, expand_query, llm_config, needs_expansion
from .bpde import audit, export_xlsx, extract_bpde, to_jsonable
from .ingest import render_page_png
from .store import Tender

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 200 * 1024 * 1024

app = FastAPI(title="SafqaDesk", version=__version__)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def _tender(tid: str) -> Tender:
    try:
        return Tender(tid)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Dossier introuvable")


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/api/status")
def status():
    cfg = llm_config()
    return {"version": __version__, "llm": cfg["model"] if cfg else None,
            "llm_local": cfg["local"] if cfg else None, "lang": default_lang()}


def default_lang() -> str:
    """Language chosen in the installer (lang.txt next to the program), else SAFQA_LANG, else none."""
    import os
    import sys
    lang = os.environ.get("SAFQA_LANG", "").strip().lower()
    if not lang:
        base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent.parent
        try:
            lang = (base / "lang.txt").read_text(encoding="utf-8").strip().lower()
        except OSError:
            lang = ""
    return lang if lang in LANG_NAMES else None


class NewTender(BaseModel):
    name: str


@app.get("/api/tenders")
def tenders():
    return Tender.list_all()


@app.post("/api/tenders")
def create_tender(body: NewTender):
    try:
        t = Tender.create(body.name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": t.id}


@app.get("/api/tenders/{tid}/docs")
def docs(tid: str):
    t = _tender(tid)
    return [{"doc": k, **v} for k, v in t.meta["docs"].items()]


@app.post("/api/tenders/{tid}/upload")
async def upload(tid: str, files: list[UploadFile] = File(...), kind: str | None = Form(None)):
    t = _tender(tid)
    results, errors = [], []
    for f in files:
        data = await f.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            errors.append(f"{f.filename} : fichier trop volumineux")
            continue
        try:
            results.append(t.add_pdf(f.filename or "document.pdf", data, kind))
        except Exception as e:
            errors.append(f"{f.filename} : {e}")
    return {"added": results, "errors": errors}


@app.delete("/api/tenders/{tid}/docs/{doc}")
def delete_doc(tid: str, doc: str, request: Request):
    same_app(request)  # only this page may delete a document
    t = _tender(tid)
    try:
        return {"ok": True, "doc": t.remove_doc(doc)}
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Document introuvable")


class Question(BaseModel):
    question: str
    kinds: list[str] | None = None
    k: int = 5
    lang: str = "fr"


@app.post("/api/tenders/{tid}/ask")
def ask(tid: str, q: Question):
    t = _tender(tid)
    if not q.question.strip():
        raise HTTPException(400, "Question vide")
    lang = q.lang if q.lang in LANG_NAMES else "fr"
    k = max(1, min(q.k, 10))
    kinds = set(q.kinds) if q.kinds else None
    ix = t.index()
    hits = ix.search(q.question, k=k, kinds=kinds, kind_of=t.kinds())
    # [2026-12-01] Question in another language, or no keyword hit: the chosen model
    # rewrites it into French keywords. Only the question is sent, never the documents.
    kw = None
    if needs_expansion(q.question, lang, bool(hits)):  # expand_query returns None without a model
        kw = expand_query(q.question)
        if kw:
            hits = ix.search(f"{q.question} {kw}", k=k, kinds=kinds, kind_of=t.kinds())
    private = {d for d, k in t.kinds().items() if k == "BPDE"}  # prices never leave the PC
    result = answer(q.question, hits, lang=lang, private_docs=private, tender=t)
    result["expanded"] = kw
    return result


@app.get("/api/tenders/{tid}/page/{doc}/{page}.png")
def page_png(tid: str, doc: str, page: int, chunk: str | None = None):
    t = _tender(tid)
    try:
        path = t.pdf_path(doc)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Document introuvable")
    boxes = None
    if chunk:
        c = t.chunk(chunk)
        if c and c["doc"] == path.name and c["page"] == page:
            boxes = c["bboxes"]
    try:
        png = render_page_png(path, page, boxes)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return Response(png, media_type="image/png")


def _bpde_result(t: Tender, doc: str | None):
    bpde_docs = [d for d, k in t.kinds().items() if k == "BPDE"]
    name = doc or (bpde_docs[0] if bpde_docs else None)
    if not name:
        raise HTTPException(404, "Aucun BPDE dans ce dossier (nommez le fichier avec BPDE ou Bordereau)")
    try:
        path = t.pdf_path(name)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Document introuvable")
    return audit(extract_bpde(path, path.name))


@app.get("/api/tenders/{tid}/bpde")
def bpde(tid: str, doc: str | None = None):
    return to_jsonable(_bpde_result(_tender(tid), doc))


@app.get("/api/tenders/{tid}/bpde.xlsx")
def bpde_xlsx(tid: str, doc: str | None = None):
    t = _tender(tid)
    result = _bpde_result(t, doc)
    # [2026-12-06] the audited bordereau is named in the file: a dossier may hold several
    stem = re.sub(r"[^\w\- ]+", "_", Path(result["doc"]).stem).strip() or "BPDE"
    out = Path(tempfile.gettempdir()) / f"SafqaDesk_BPDE_{t.id}_{stem}.xlsx"
    export_xlsx(result, out)
    return FileResponse(out, filename=f"BPDE_audit_{t.id}_{stem}.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------- AI model chosen in the app [2026-11-30] ----------
# Changing the model decides where tender extracts are sent, so these routes only
# accept requests from SafqaDesk's own page: the Host must be this PC and the
# request must carry the X-SafqaDesk header, which a foreign web page cannot add
# without a CORS preflight that this server never grants.

def same_app(request: Request):
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
    if host not in settings.LOCAL_HOSTS or request.headers.get("x-safqadesk") != "1":
        raise HTTPException(403, "Requête refusée")


class LlmSettings(BaseModel):
    provider: str
    base_url: str
    model: str
    api_key: str | None = None  # None keeps the stored key, "" removes it
    consent: bool = False
    cag: bool = False          # whole tender in the model's context [2026-12-01]
    ctx: int | None = None     # model context size, tokens


class LlmProbe(BaseModel):
    provider: str
    base_url: str
    api_key: str | None = None


def _env_override() -> bool:
    import os
    return bool(os.environ.get("SAFQA_LLM_BASE_URL", "").strip() and os.environ.get("SAFQA_LLM_MODEL", "").strip())


@app.get("/api/llm", dependencies=[Depends(same_app)])
def llm_get():
    return {"presets": {k: {"base_url": v["base_url"], "needs_key": v["needs_key"]} for k, v in settings.PRESETS.items()},
            "settings": settings.public(), "env_override": _env_override()}


@app.put("/api/llm", dependencies=[Depends(same_app)])
def llm_put(body: LlmSettings):
    try:
        return settings.save(body.provider, body.base_url, body.model, body.api_key, body.consent,
                             body.cag, body.ctx)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@app.delete("/api/llm", dependencies=[Depends(same_app)])
def llm_delete():
    settings.clear()
    return {"ok": True}


def _probe_key(body: LlmProbe) -> str:
    """Key typed in the form, else the stored key for the same address."""
    if body.api_key:
        return body.api_key.strip()
    s = settings.load()
    if s.get("api_key_enc") and s.get("base_url") == body.base_url.strip().rstrip("/"):
        try:
            return settings.decrypt_key(s["api_key_enc"])
        except Exception:
            pass
    return "local"


@app.post("/api/llm/models", dependencies=[Depends(same_app)])
def llm_models(body: LlmProbe):
    """Model names offered by the service (sends only the key, no document text)."""
    base = body.base_url.strip().rstrip("/")
    try:
        settings.validate(body.provider, base, "x", True)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        r = httpx.get(f"{base}/models", headers={"Authorization": f"Bearer {_probe_key(body)}"}, timeout=15)
        r.raise_for_status()
        data = [m for m in r.json().get("data", []) if isinstance(m, dict) and m.get("id")]
    except httpx.HTTPStatusError as e:
        raise HTTPException(502, f"Service : erreur {e.response.status_code}")
    except Exception as e:
        raise HTTPException(502, f"Service injoignable ({type(e).__name__})")
    stealth: list[str] = []
    if settings.PRESETS[body.provider].get("free_only"):
        data = [m for m in data if _free_text_model(m)]
        stealth = sorted(m["id"] for m in data if _stealth(m))
    ids = sorted({m["id"] for m in data})
    context = {m["id"]: m["context_length"] for m in data if isinstance(m.get("context_length"), int)}
    return {"models": ids[:500], "stealth": stealth, "context": context}


def _free_text_model(m: dict) -> bool:
    """OpenRouter: a model that costs nothing and writes text [2026-12-01]."""
    price = m.get("pricing") or {}
    zero = ("0", "0.0", "0.00")
    free = m["id"].endswith(":free") or (str(price.get("prompt")) in zero and str(price.get("completion")) in zero)
    out = (m.get("architecture") or {}).get("output_modalities") or ["text"]
    return free and set(out) == {"text"}  # Lyria writes text + audio: a music model, not for Q&A


def _stealth(m: dict) -> bool:
    """Anonymous models under test: OpenRouter publishes them as openrouter/<codename>."""
    desc = (m.get("description") or "").lower()
    return ("stealth" in desc or "cloaked" in desc
            or (m["id"].startswith("openrouter/") and m["id"] not in ("openrouter/free", "openrouter/auto")))


@app.post("/api/llm/test", dependencies=[Depends(same_app)])
def llm_test():
    """One tiny request with the saved model; no document text is sent."""
    cfg = llm_config()
    if cfg is None:
        raise HTTPException(400, "Aucun modèle IA enregistré")
    t0 = time.monotonic()
    try:
        r = httpx.post(f"{cfg['base_url']}/chat/completions",
                       headers={"Authorization": f"Bearer {cfg['api_key']}"},
                       json={"model": cfg["model"], "temperature": 0, "max_tokens": 8,
                             "messages": [{"role": "user", "content": "Reply with the single word: OK"}]},
                       timeout=180)
        r.raise_for_status()
        reply = r.json()["choices"][0]["message"]["content"].strip()
    except httpx.HTTPStatusError as e:
        raise HTTPException(502, f"Service : erreur {e.response.status_code}")
    except Exception as e:
        raise HTTPException(502, f"Service injoignable ({type(e).__name__})")
    return {"ok": True, "model": cfg["model"], "ms": round((time.monotonic() - t0) * 1000), "reply": reply[:80]}


def main():
    import argparse
    import webbrowser

    import uvicorn

    ap = argparse.ArgumentParser(description="SafqaDesk MVP (serveur local)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    if not args.no_browser:
        webbrowser.open(f"http://127.0.0.1:{args.port}/")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()


# ---------- optional LandingAI ADE reader for scans and tables [2026-12-01] ----------

class AdeSettings(BaseModel):
    region: str = "eu"
    api_key: str | None = None  # None keeps the stored key
    consent: bool = False


@app.get("/api/ade", dependencies=[Depends(same_app)])
def ade_get():
    return {"settings": ade.public(), "credits_per_page": ade.CREDITS_PER_PAGE, "max_pages": ade.MAX_PAGES}


@app.put("/api/ade", dependencies=[Depends(same_app)])
def ade_put(body: AdeSettings):
    try:
        return ade.save(body.region, body.api_key, body.consent)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@app.delete("/api/ade", dependencies=[Depends(same_app)])
def ade_delete():
    ade.clear()
    return {"ok": True}


@app.post("/api/tenders/{tid}/docs/{doc}/ade", dependencies=[Depends(same_app)])
def ade_read(tid: str, doc: str):
    t = _tender(tid)
    try:
        path = t.pdf_path(doc)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Document introuvable")
    if t.kinds().get(path.name) == "BPDE":
        raise HTTPException(400, "Le BPDE n'est jamais envoyé à LandingAI (prix de l'offre)")
    cfg = ade.config()
    if cfg is None:
        raise HTTPException(400, "LandingAI n'est pas configuré : ajoutez votre clé dans le panneau LandingAI")
    try:
        result = ade.read_pdf(path, path.name, cfg)
    except ade.AdeError as e:
        raise HTTPException(502, str(e))
    meta = t.replace_chunks(path.name, result, "ade", ade_credits=result["credits"])
    return {"doc": path.name, "pages": result["pages"], "chunks": meta["chunks"],
            "ocr_pages": meta["ocr_pages"], "credits": result["credits"]}
