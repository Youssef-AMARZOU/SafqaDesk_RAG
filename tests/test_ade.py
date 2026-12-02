"""Optional LandingAI ADE reader for scans and tables [2026-12-01].

LandingAI is never called for real here: httpx.post is replaced by a fake that
answers like ADE Parse (docs.landing.ai, read 2026-12-01): chunks with markdown,
type and grounding {box: normalized left/top/right/bottom, page: 0-based}.
"""
import json
from urllib.parse import quote

import fitz
import httpx
import pytest
from fastapi.testclient import TestClient

from safqadesk import ade, server

H = {"X-SafqaDesk": "1"}
SECRET = "ade_test_not_a_real_key_42"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFQA_HOME", str(tmp_path / "home"))
    for v in ("SAFQA_LLM_BASE_URL", "SAFQA_LLM_MODEL", "SAFQA_LLM_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    return TestClient(server.app, base_url="http://127.0.0.1:8765")


def _chunk(md, page=0, box=(0.1, 0.2, 0.9, 0.3), kind="text"):
    l, t, r, b = box
    return {"id": "x", "markdown": md, "type": kind,
            "grounding": {"page": page, "box": {"left": l, "top": t, "right": r, "bottom": b}}}


class FakeAde:
    """Records each call and answers with chunks built from the page count sent."""

    def __init__(self, make=None, status=200):
        self.calls = []
        self.make = make or (lambda n: [_chunk("<a id='u1'></a>Délai d'exécution : huit (8) mois.", page=0)])
        self.status = status

    def __call__(self, url, headers=None, files=None, data=None, timeout=None):
        name, blob, _ = files["document"]
        with fitz.open(stream=blob, filetype="pdf") as pdf:
            n = pdf.page_count
        self.calls.append({"url": url, "headers": headers, "name": name, "pages": n, "data": data})
        body = {"chunks": self.make(n), "markdown": "", "metadata": {"credit_usage": 3 * n, "page_count": n}}
        if self.status >= 400:
            body = {"detail": "nope"}
        return httpx.Response(self.status, json=body, request=httpx.Request("POST", url))


def _tender(client, demo):
    tid = client.post("/api/tenders", json={"name": "AO ADE"}).json()["id"]
    files = [("files", (p.name, p.read_bytes(), "application/pdf")) for p in demo.values()]
    assert client.post(f"/api/tenders/{tid}/upload", files=files).json()["errors"] == []
    return tid


def _configure(client, region="eu"):
    r = client.put("/api/ade", headers=H, json={"region": region, "api_key": SECRET, "consent": True})
    assert r.status_code == 200, r.text
    return r.json()


# ---------- pure functions ----------

def test_markdown_cleaned_and_tables_flattened():
    md = ("<a id='0b1c'></a>\n\n<table id=\"0-1\"><tr><th id=\"0-2\">N°</th><th>Désignation</th><th>P.U.</th></tr>"
          "<tr><td>1</td><td>Béton B25 &amp; coffrage</td><td>1 200,00</td></tr></table>")
    assert ade.clean_markdown(md) == "N° | Désignation | P.U.\n1 | Béton B25 & coffrage | 1 200,00"


def test_chunks_get_page_points_offset_and_article():
    sizes = {101: (600.0, 800.0), 102: (600.0, 800.0)}
    raw = [_chunk("ARTICLE 12 - Délais", page=0, box=(0.1, 0.25, 0.5, 0.3)),
           _chunk("Le délai est de 8 mois.", page=0, box=(0.1, 0.35, 0.9, 0.4)),
           _chunk("   ", page=1),
           _chunk("Suite du texte.", page=1, box=(0, 0, 1, 1))]
    out = ade.to_chunks("CPS.pdf", raw, sizes, page_offset=100)
    assert [(c["page"], c["article"], c["text"]) for c in out] == [
        (101, "12", "ARTICLE 12 - Délais"), (101, "12", "Le délai est de 8 mois."), (102, "12", "Suite du texte.")]
    assert out[0]["bboxes"] == [[60.0, 200.0, 300.0, 240.0]]
    assert out[2]["bboxes"] == [[0.0, 0.0, 600.0, 800.0]]
    assert len({c["id"] for c in out}) == 3 and out[0]["id"].startswith("CPS.pdf#p101")


def test_very_long_chunk_is_split_but_keeps_its_place():
    big = "\n".join(f"{i} | Poste numéro {i} | 1 000,00" for i in range(200))
    out = ade.to_chunks("T.pdf", [_chunk(big, kind="table")], {1: (595.0, 842.0)})
    assert len(out) > 1 and all(len(c["text"]) <= ade.MAX_TEXT for c in out)
    assert all(c["page"] == 1 and c["bboxes"] == out[0]["bboxes"] for c in out)


# ---------- settings ----------

def test_settings_need_app_header_consent_and_key_never_returned(client, tmp_path):
    assert client.get("/api/ade").status_code == 403
    assert TestClient(server.app, base_url="http://evil.example").get("/api/ade", headers=H).status_code == 403
    r = client.put("/api/ade", headers=H, json={"region": "eu", "api_key": SECRET, "consent": False})
    assert r.status_code == 400 and "accord" in r.json()["detail"]
    assert client.put("/api/ade", headers=H, json={"region": "mars", "api_key": SECRET, "consent": True}).status_code == 400
    assert client.put("/api/ade", headers=H, json={"region": "us", "consent": True}).status_code == 400  # no key yet
    got = _configure(client)
    assert got == {"region": "eu", "has_key": True, "consent": True}
    assert SECRET not in json.dumps(client.get("/api/ade", headers=H).json())
    assert SECRET not in (tmp_path / "home" / "ade_settings.json").read_text(encoding="utf-8")
    # key kept when not sent again, region can change
    assert client.put("/api/ade", headers=H, json={"region": "us", "consent": True}).json()["has_key"] is True
    assert client.delete("/api/ade", headers=H).json() == {"ok": True}
    assert client.get("/api/ade", headers=H).json()["settings"]["has_key"] is False


# ---------- reading a PDF with ADE ----------

def test_scanned_annex_becomes_searchable(client, demo, monkeypatch):
    fake = FakeAde()
    monkeypatch.setattr(ade.httpx, "post", fake)
    tid = _tender(client, demo)
    doc = "Annexe_scannee_demo.pdf"
    assert client.post(f"/api/tenders/{tid}/docs/{quote(doc)}/ade", headers=H).status_code == 400  # not configured
    _configure(client, "eu")
    assert client.post(f"/api/tenders/{tid}/docs/{quote(doc)}/ade").status_code == 403            # no app header
    r = client.post(f"/api/tenders/{tid}/docs/{quote(doc)}/ade", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ocr_pages"] == [] and body["chunks"] == 1 and body["credits"] == 3
    call = fake.calls[0]
    assert call["url"] == ade.ENDPOINTS["eu"] and call["headers"]["Authorization"] == f"Bearer {SECRET}"
    assert call["name"] == doc and call["data"]["model"] == ade.MODEL
    meta = {d["doc"]: d for d in client.get(f"/api/tenders/{tid}/docs").json()}[doc]
    assert meta["reader"] == "ade" and meta["ocr_pages"] == []
    hits = client.post(f"/api/tenders/{tid}/ask", json={"question": "délai d'exécution huit mois"}).json()["sources"]
    assert hits[0]["doc"] == doc and "8" in hits[0]["text"]
    png = client.get(f"/api/tenders/{tid}/page/{quote(doc)}/1.png", params={"chunk": hits[0]["chunk_id"]})
    assert png.status_code == 200


def test_bpde_is_never_sent(client, demo, monkeypatch):
    fake = FakeAde()
    monkeypatch.setattr(ade.httpx, "post", fake)
    tid = _tender(client, demo)
    _configure(client)
    r = client.post(f"/api/tenders/{tid}/docs/BPDE_demo_fictif.pdf/ade", headers=H)
    assert r.status_code == 400 and "BPDE" in r.json()["detail"] and fake.calls == []


def test_pages_without_text_stay_listed(client, demo, monkeypatch):
    monkeypatch.setattr(ade.httpx, "post", FakeAde(make=lambda n: [_chunk("Article 1 - Objet", page=0)]))
    tid = _tender(client, demo)
    _configure(client)
    body = client.post(f"/api/tenders/{tid}/docs/CPS_demo_fictif.pdf/ade", headers=H).json()
    assert body["pages"] == 2 and body["ocr_pages"] == [2]


@pytest.mark.parametrize("status,word", [(401, "clé"), (402, "crédits"), (429, "Trop"), (422, "lire")])
def test_errors_keep_the_old_passages(client, demo, monkeypatch, status, word):
    monkeypatch.setattr(ade.httpx, "post", FakeAde(status=status))
    tid = _tender(client, demo)
    _configure(client)
    before = client.get(f"/api/tenders/{tid}/docs").json()
    r = client.post(f"/api/tenders/{tid}/docs/CPS_demo_fictif.pdf/ade", headers=H)
    assert r.status_code == 502 and word.lower() in r.json()["detail"].lower()
    assert SECRET not in r.text
    assert client.get(f"/api/tenders/{tid}/docs").json() == before


def test_unreachable_service(client, demo, monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("no route")
    monkeypatch.setattr(ade.httpx, "post", boom)
    tid = _tender(client, demo)
    _configure(client)
    r = client.post(f"/api/tenders/{tid}/docs/CPS_demo_fictif.pdf/ade", headers=H)
    assert r.status_code == 502 and "injoignable" in r.json()["detail"]


def test_long_pdf_sent_in_parts_of_100_pages(tmp_path, monkeypatch):
    path = tmp_path / "long.pdf"
    with fitz.open() as pdf:
        for i in range(230):
            pdf.new_page(width=500, height=700).insert_text((50, 50), f"page {i + 1}")
        pdf.save(path)
    fake = FakeAde(make=lambda n: [_chunk(f"Texte {n}", page=n - 1)])  # one chunk on each part's last page
    monkeypatch.setattr(ade.httpx, "post", fake)
    res = ade.read_pdf(path, "long.pdf", {"url": ade.ENDPOINTS["us"], "key": SECRET})
    assert [c["pages"] for c in fake.calls] == [100, 100, 30]
    assert [c["page"] for c in res["chunks"]] == [100, 200, 230]
    assert res["pages"] == 230 and res["credits"] == 690
    assert res["chunks"][0]["bboxes"] == [[50.0, 140.0, 450.0, 210.0]]
