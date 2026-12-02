"""Tender workspace on local disk: <home>/<tender_id>/{pdf/, index.json, meta.json}."""

from __future__ import annotations

import json
import os
import re
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

from .ingest import guess_kind, ingest_pdf_safe
from .search import BM25Index

# Search index kept between questions [2026-12-01]: the server builds a new
# Tender per request, and rebuilding BM25 took ~380 ms on a 400-page CPS.
# Keyed by tender folder; reused while index.json is unchanged (mtime + size).
_INDEX_CACHE: dict[str, tuple[tuple[int, int], BM25Index]] = {}
_INDEX_LOCK = threading.Lock()
_TEXT_CACHE: dict[tuple[str, frozenset], tuple[tuple[int, int], str]] = {}


def home() -> Path:
    p = Path(os.environ.get("SAFQA_HOME", Path.home() / "SafqaDesk_Dossiers"))
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_name(name: str) -> str:
    """Reduce a user-supplied name to a safe single path component."""
    name = unicodedata.normalize("NFKC", Path(name.replace("\\", "/")).name)
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .")
    if not name or name in (".", ".."):
        raise ValueError("nom invalide")
    return name[:120]


class Tender:
    def __init__(self, tid: str):
        self.id = safe_name(tid)
        self.dir = home() / self.id
        if not self.dir.is_dir():
            raise FileNotFoundError(self.id)
        self.pdf_dir = self.dir / "pdf"
        self._index: BM25Index | None = None

    # ---------- creation / listing ----------
    @staticmethod
    def create(name: str) -> "Tender":
        tid = safe_name(name)
        d = home() / tid
        (d / "pdf").mkdir(parents=True, exist_ok=True)
        meta = d / "meta.json"
        if not meta.exists():
            meta.write_text(json.dumps({"name": name, "created": datetime.now().isoformat(timespec="seconds"),
                                        "docs": {}}, ensure_ascii=False, indent=2), encoding="utf-8")
        return Tender(tid)

    @staticmethod
    def list_all() -> list[dict]:
        out = []
        for d in sorted(home().iterdir()):
            if (d / "meta.json").exists():
                m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                out.append({"id": d.name, "name": m.get("name", d.name), "docs": len(m.get("docs", {}))})
        return out

    # ---------- meta / index ----------
    @property
    def meta(self) -> dict:
        return json.loads((self.dir / "meta.json").read_text(encoding="utf-8"))

    def _save_meta(self, meta: dict) -> None:
        (self.dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def chunks(self) -> list[dict]:
        p = self.dir / "index.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []

    def index(self) -> BM25Index:
        if self._index is None:
            p = self.dir / "index.json"
            key = str(self.dir)
            stamp = (p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else (0, 0)
            with _INDEX_LOCK:
                cached = _INDEX_CACHE.get(key)
            if cached and cached[0] == stamp:
                self._index = cached[1]
            else:
                self._index = BM25Index(self.chunks())
                with _INDEX_LOCK:
                    _INDEX_CACHE[key] = (stamp, self._index)
        return self._index

    def full_text(self, exclude: set[str] | frozenset = frozenset()) -> str:
        """Every readable page of the tender, in order, with a page marker [2026-12-01].

        Chunks do not overlap, so joining a page's chunks gives the page. Built once
        per index version (and per excluded set), like the BM25 index."""
        p = self.dir / "index.json"
        stamp = (p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else (0, 0)
        key = (str(self.dir), frozenset(exclude))
        with _INDEX_LOCK:
            cached = _TEXT_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
        pages: dict[tuple[str, int], list[str]] = {}
        for c in self.chunks():
            if c["doc"] not in exclude:
                pages.setdefault((c["doc"], c["page"]), []).append(c["text"])
        text = "\n\n".join(f"=== {doc} — page {page} ===\n" + "\n".join(parts)
                           for (doc, page), parts in sorted(pages.items()))
        with _INDEX_LOCK:
            _TEXT_CACHE[key] = (stamp, text)
        return text

    def kinds(self) -> dict[str, str]:
        return {name: d["kind"] for name, d in self.meta["docs"].items()}

    def pdf_path(self, doc: str) -> Path:
        name = safe_name(doc)
        p = self.pdf_dir / name
        if name not in self.meta["docs"] or not p.is_file():
            raise FileNotFoundError(doc)
        return p

    # ---------- ingestion ----------
    def add_pdf(self, filename: str, data: bytes, kind: str | None = None) -> dict:
        name = safe_name(filename)
        if not name.lower().endswith(".pdf") or not data.startswith(b"%PDF"):
            raise ValueError(f"{filename} : seuls les fichiers PDF sont acceptés dans cette version")
        self.pdf_dir.mkdir(exist_ok=True)
        path = self.pdf_dir / name
        path.write_bytes(data)
        result = ingest_pdf_safe(path, name)
        chunks = [c for c in self.chunks() if c["doc"] != name] + result["chunks"]
        (self.dir / "index.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
        meta = self.meta
        meta["docs"][name] = {
            "kind": kind if kind in ("RC", "CPS", "BPDE", "AUTRE") else guess_kind(name),
            "pages": result["pages"],
            "ocr_pages": result["ocr_pages"],
            "fallback_pages": result["fallback_pages"],
            "chunks": len(result["chunks"]),
            "added": datetime.now().isoformat(timespec="seconds"),
        }
        self._save_meta(meta)
        self._index = None
        with _INDEX_LOCK:
            _INDEX_CACHE.pop(str(self.dir), None)
        return {"doc": name, **meta["docs"][name]}

    def replace_chunks(self, doc: str, result: dict, reader: str, **extra) -> dict:
        """Swap a document's passages for those of another reader (LandingAI) [2026-12-01]."""
        name = safe_name(doc)
        meta = self.meta
        if name not in meta["docs"]:
            raise FileNotFoundError(doc)
        chunks = [c for c in self.chunks() if c["doc"] != name] + result["chunks"]
        (self.dir / "index.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
        meta["docs"][name].update({"ocr_pages": result["ocr_pages"], "fallback_pages": [],
                                   "chunks": len(result["chunks"]), "reader": reader,
                                   "read": datetime.now().isoformat(timespec="seconds"), **extra})
        self._save_meta(meta)
        self._index = None
        with _INDEX_LOCK:
            _INDEX_CACHE.pop(str(self.dir), None)
        return {"doc": name, **meta["docs"][name]}

    def remove_doc(self, doc: str) -> str:
        """Take a PDF out of the tender: its passages, its entry and its copy [2026-12-01].

        Only the copy in the tender folder is deleted; the user's original file
        stays wherever they uploaded it from."""
        name = safe_name(doc)
        meta = self.meta
        if name not in meta["docs"]:
            raise FileNotFoundError(doc)
        chunks = [c for c in self.chunks() if c["doc"] != name]
        (self.dir / "index.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
        del meta["docs"][name]
        self._save_meta(meta)
        (self.pdf_dir / name).unlink(missing_ok=True)
        self._index = None
        with _INDEX_LOCK:
            _INDEX_CACHE.pop(str(self.dir), None)
        return name

    def chunk(self, chunk_id: str) -> dict | None:
        return next((c for c in self.chunks() if c["id"] == chunk_id), None)
