import httpx
import pytest

from safqadesk import answer as answer_mod


def _setup(client, demo):
    tid = client.post("/api/tenders", json={"name": "AO démo fictif"}).json()["id"]
    files = [("files", (p.name, p.read_bytes(), "application/pdf")) for p in demo.values()]
    r = client.post(f"/api/tenders/{tid}/upload", files=files).json()
    assert r["errors"] == []
    return tid, {a["doc"]: a for a in r["added"]}


def test_upload_classifies_and_reports_scans(client, demo):
    tid, added = _setup(client, demo)
    assert {d: a["kind"] for d, a in added.items()} == {
        "RC_demo_fictif.pdf": "RC", "CPS_demo_fictif.pdf": "CPS",
        "BPDE_demo_fictif.pdf": "BPDE", "Annexe_scannee_demo.pdf": "AUTRE"}
    assert added["Annexe_scannee_demo.pdf"]["ocr_pages"] == [1]
    assert len(client.get(f"/api/tenders/{tid}/docs").json()) == 4


def test_ask_extractive_cites_page_and_article(client, demo):
    tid, _ = _setup(client, demo)
    r = client.post(f"/api/tenders/{tid}/ask", json={"question": "montant de la caution provisoire",
                                                     "kinds": ["RC", "CPS"]}).json()
    assert r["mode"] == "extractive"
    top = r["sources"][0]
    assert (top["doc"], top["page"], top["article"]) == ("RC_demo_fictif.pdf", 1, "5")
    assert "120 000,00" in top["text"]
    png = client.get(f"/api/tenders/{tid}/page/{top['doc']}/{top['page']}.png",
                     params={"chunk": top["chunk_id"]})
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"


def test_ask_nothing_found(client, demo):
    tid, _ = _setup(client, demo)
    r = client.post(f"/api/tenders/{tid}/ask", json={"question": "zzzz qwerty"}).json()
    assert r["answer"] == answer_mod.NOT_FOUND and r["sources"] == []


def test_bpde_endpoints(client, demo):
    tid, _ = _setup(client, demo)
    r = client.get(f"/api/tenders/{tid}/bpde").json()
    assert r["totals"]["ht"] == 473530.0 and len(r["findings"]) == 4
    x = client.get(f"/api/tenders/{tid}/bpde.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_rejects_non_pdf_and_path_traversal(client, demo):
    tid, _ = _setup(client, demo)
    r = client.post(f"/api/tenders/{tid}/upload",
                    files=[("files", ("evil.pdf", b"MZ not a pdf", "application/pdf"))]).json()
    assert r["added"] == [] and r["errors"]
    assert client.get(f"/api/tenders/{tid}/page/..%2F..%2Fmeta.json/1.png").status_code == 404
    assert client.get(f"/api/tenders/{tid}/page/secret.pdf/1.png").status_code == 404
    assert client.get("/api/tenders/..%2F..%2Fwindows/docs").status_code == 404
    assert client.get(f"/api/tenders/{tid}/page/RC_demo_fictif.pdf/99.png").status_code == 404


def test_llm_mode_checks_citations(client, demo, monkeypatch):
    tid, _ = _setup(client, demo)
    monkeypatch.setenv("SAFQA_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("SAFQA_LLM_MODEL", "fake")
    sent = {}

    def fake_post(url, headers, json, timeout):
        sent["body"] = json
        return httpx.Response(200, json={"choices": [{"message": {"content": "120 000,00 DH [1] et [9]."}}]},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(answer_mod.httpx, "post", fake_post)
    r = client.post(f"/api/tenders/{tid}/ask", json={"question": "montant du marché et caution", "k": 3}).json()
    assert r["mode"] == "llm" and "[9]" in r["warning"]
    user_msg = sent["body"]["messages"][1]["content"]
    # only the retrieved passages (at most k=3) are sent, never whole documents
    assert user_msg.count("\n[") == len(r["sources"]) == 3
    assert "Pénalités" not in user_msg or "pénalité" in user_msg.lower()


def test_llm_failure_falls_back(client, demo, monkeypatch):
    tid, _ = _setup(client, demo)
    monkeypatch.setenv("SAFQA_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("SAFQA_LLM_MODEL", "fake")

    def boom(*a, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(answer_mod.httpx, "post", boom)
    r = client.post(f"/api/tenders/{tid}/ask", json={"question": "caution provisoire"}).json()
    assert r["mode"] == "extractive" and r["sources"]


@pytest.mark.parametrize("reply", [
    "NON TROUVÉ DANS LES DOCUMENTS DU PROJET [1]",
    "NON TROUVÉ DANS LES DOCUMENTS DU PROJET",
    "[1] Le délai est de 6 mois. [2] NON TROUVÉ DANS LES DOCUMENTS DU PROJET.",
])
def test_llm_not_found_with_passages_is_flagged(reply):
    """Seen with qwen2.5:3b: 'not found' although passage [1] held the answer."""
    import safqadesk.answer as answer_mod
    hits = [(3.2, {"id": "c1", "doc": "CPS.pdf", "page": 2, "article": "14.2",
                   "text": "Les pertes totales doivent être inférieures ou égales à 6500 W."})]
    orig = answer_mod.llm_config
    answer_mod.llm_config = lambda: {"base_url": "http://x/v1", "model": "fake", "api_key": "k"}
    orig_post = answer_mod.httpx.post
    answer_mod.httpx.post = lambda url, **kw: httpx.Response(
        200, json={"choices": [{"message": {"content": reply}}]}, request=httpx.Request("POST", url))
    try:
        r = answer_mod.answer("Pertes du transformateur ?", hits)
    finally:
        answer_mod.llm_config, answer_mod.httpx.post = orig, orig_post
    assert r["mode"] == "llm" and r["warning"] and "vérifie" in r["warning"].lower()
