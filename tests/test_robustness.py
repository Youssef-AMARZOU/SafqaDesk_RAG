"""Crash-safe PDF reading and per-question index cache [2026-12-01].

A PDF that makes PyMuPDF crash (segfault) must not take the whole server down,
and asking a question must not rebuild the search index every time.
"""
from urllib.parse import quote

from safqadesk import ingest, store
from safqadesk.ingest import ingest_pdf, ingest_pdf_safe


def _cps_bytes(demo):
    return demo["CPS"].read_bytes()


def test_safe_ingest_matches_plain_ingest(demo):
    plain = ingest_pdf(demo["CPS"])
    safe = ingest_pdf_safe(demo["CPS"])
    assert safe["chunks"] == plain["chunks"]
    assert safe["ocr_pages"] == plain["ocr_pages"] == []
    assert safe["fallback_pages"] == []


def test_crashing_page_is_read_another_way(demo, monkeypatch):
    # the child process dies hard on page 2, as PyMuPDF does on some real PDFs
    monkeypatch.setenv(ingest.TEST_CRASH_ENV, "2")
    r = ingest_pdf_safe(demo["CPS"])
    assert r["pages"] == 2
    assert r["fallback_pages"] == [2]
    assert r["ocr_pages"] == []
    p1 = [c for c in r["chunks"] if c["page"] == 1]
    assert p1 == [c for c in ingest_pdf(demo["CPS"])["chunks"] if c["page"] == 1]
    p2 = " ".join(c["text"] for c in r["chunks"] if c["page"] == 2)
    assert "6500 W" in p2  # article 14.2 is still findable
    assert all(c["bboxes"] for c in r["chunks"])


def test_empty_page_gets_a_second_reader(demo):
    # PyMuPDF 2.2 (in the packaged exe) returns almost no text for EHTP page 207,
    # which pdfplumber reads: here PyMuPDF "returned" nothing for page 2.
    import fitz

    with fitz.open(demo["CPS"]) as pdf:
        got = {0: ingest._blocks(pdf[0]), 1: []}
    r = ingest._finish(demo["CPS"], "CPS.pdf", 2, got, failed=[])
    assert r["fallback_pages"] == [2] and r["ocr_pages"] == []
    assert "6500 W" in " ".join(c["text"] for c in r["chunks"] if c["page"] == 2)


def test_scanned_page_stays_unread_with_safe_reader(demo):
    r = ingest_pdf_safe(demo["SCAN"])
    assert r["ocr_pages"] == [1] and r["fallback_pages"] == [] and r["chunks"] == []


def test_every_page_crashing_still_returns(demo, monkeypatch):
    monkeypatch.setenv(ingest.TEST_CRASH_ENV, "1,2")
    r = ingest_pdf_safe(demo["CPS"])
    assert r["fallback_pages"] == [1, 2]
    assert r["chunks"]


def test_crashing_pdf_does_not_stop_the_server(client, demo, monkeypatch):
    monkeypatch.setenv(ingest.TEST_CRASH_ENV, "1,2")
    tid = client.post("/api/tenders", json={"name": "AO crash"}).json()["id"]
    r = client.post(f"/api/tenders/{quote(tid)}/upload",
                    files=[("files", ("CPS.pdf", _cps_bytes(demo), "application/pdf"))]).json()
    assert r["errors"] == []
    assert r["added"][0]["fallback_pages"] == [1, 2]
    assert client.get("/api/status").status_code == 200
    a = client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "puissance 6500 W"}).json()
    assert a["sources"]


def test_index_is_reused_between_questions(client, demo, monkeypatch):
    tid = client.post("/api/tenders", json={"name": "AO cache"}).json()["id"]
    client.post(f"/api/tenders/{quote(tid)}/upload",
                files=[("files", ("CPS.pdf", _cps_bytes(demo), "application/pdf"))])
    builds = []
    real = store.BM25Index

    def counting(chunks):
        builds.append(len(chunks))
        return real(chunks)

    monkeypatch.setattr(store, "BM25Index", counting)
    for q in ("pénalités de retard", "puissance", "délai"):
        client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": q})
    assert len(builds) <= 1

    # a new document must be searchable at once (cache invalidated)
    client.post(f"/api/tenders/{quote(tid)}/upload",
                files=[("files", ("RC.pdf", demo["RC"].read_bytes(), "application/pdf"))])
    a = client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "caution provisoire"}).json()
    assert len(builds) == 2
    assert a["sources"][0]["doc"] == "RC.pdf"
