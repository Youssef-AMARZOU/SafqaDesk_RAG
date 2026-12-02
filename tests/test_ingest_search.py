from safqadesk.ingest import guess_kind, ingest_pdf, render_page_png
from safqadesk.search import BM25Index, tokenize


def test_guess_kind():
    assert guess_kind("RC_AO42.pdf") == "RC"
    assert guess_kind("CPS lot unique.pdf") == "CPS"
    assert guess_kind("Bordereau des prix.pdf") == "BPDE"
    assert guess_kind("BPDE_AO42.pdf") == "BPDE"
    assert guess_kind("plan_masse.pdf") == "AUTRE"


def test_chunks_carry_page_and_article(demo):
    r = ingest_pdf(demo["CPS"])
    assert r["pages"] == 2 and r["ocr_pages"] == []
    art = {c["article"]: c for c in r["chunks"] if c["article"]}
    assert art["14.2"]["page"] == 2
    assert "6500 W" in art["14.2"]["text"]
    assert art["3"]["page"] == 1
    assert all(c["bboxes"] for c in r["chunks"])


def test_scanned_page_is_reported_not_skipped_silently(demo):
    r = ingest_pdf(demo["SCAN"])
    assert r["ocr_pages"] == [1]
    assert r["chunks"] == []


def test_tokenize_folds_accents_and_plurals():
    assert tokenize("Pénalités") == tokenize("penalite")
    assert "630" in tokenize("630 kVA")


def _index(demo):
    chunks = ingest_pdf(demo["RC"])["chunks"] + ingest_pdf(demo["CPS"])["chunks"]
    return BM25Index(chunks)


def test_search_finds_the_right_article(demo):
    idx = _index(demo)
    cases = [
        ("Quel est le montant de la caution provisoire ?", "RC_demo_fictif.pdf", 1, "5"),
        ("pertes totales du transformateur", "CPS_demo_fictif.pdf", 2, "14.2"),
        ("délai d'exécution du marché", "CPS_demo_fictif.pdf", 1, "3"),
        ("date limite de dépôt des plis", "RC_demo_fictif.pdf", 2, "12"),
        ("pénalités de retard", "CPS_demo_fictif.pdf", 1, "9"),
    ]
    for q, doc, page, article in cases:
        top = idx.search(q, k=1)[0][1]
        assert (top["doc"], top["page"], top["article"]) == (doc, page, article), q


def test_search_kind_filter(demo):
    idx = _index(demo)
    kinds = {"RC_demo_fictif.pdf": "RC", "CPS_demo_fictif.pdf": "CPS"}
    hits = idx.search("article", k=10, kinds={"RC"}, kind_of=kinds)
    assert hits and all(c["doc"] == "RC_demo_fictif.pdf" for _, c in hits)


def test_no_hit_returns_empty(demo):
    assert _index(demo).search("zzzz qwerty", k=3) == []


def test_render_with_highlight(demo):
    png = render_page_png(demo["CPS"], 2, [[50, 100, 300, 120]])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
