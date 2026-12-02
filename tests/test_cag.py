"""Whole tender in the model's context (CAG) next to the retrieved passages (RAG) [2026-12-01].

- The tender text (every readable page, with page markers) is built once per
  index version and placed first in the prompt, so its prefix stays the same
  from one question to the next (Ollama and some cloud providers reuse it).
- The BPDE is left out when the model is an external service.
- Too big for the model's context: plain RAG, and the answer says so.
- The model may cite a page ([CPS.pdf p.2]); that page is added to the sources.
"""
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient

from safqadesk import answer as answer_mod
from safqadesk import server
from safqadesk.store import Tender

H = {"X-SafqaDesk": "1"}


@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFQA_HOME", str(tmp_path / "home"))
    for v in ("SAFQA_LLM_BASE_URL", "SAFQA_LLM_MODEL", "SAFQA_LLM_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    return TestClient(server.app, base_url="http://127.0.0.1:8765")


def _tender(app_client, demo, kinds=("RC", "CPS", "BPDE")):
    tid = app_client.post("/api/tenders", json={"name": "AO cag"}).json()["id"]
    files = [("files", (demo[k].name, demo[k].read_bytes(), "application/pdf")) for k in kinds]
    app_client.post(f"/api/tenders/{quote(tid)}/upload", files=files)
    return tid


def _model(monkeypatch, sent, reply="Réponse [1]", local=False, cag=True, ctx=128000):
    monkeypatch.setattr(answer_mod, "llm_config", lambda: {
        "base_url": "http://localhost:11434/v1" if local else "https://x/v1", "model": "m", "api_key": "k",
        "local": local, "cag": cag, "ctx": ctx})

    def post(url, json=None, **kw):
        sent.append(json)
        text = "x" if "mots-clés" in json["messages"][0]["content"] else reply
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]},
                              request=httpx.Request("POST", url))
    monkeypatch.setattr(answer_mod.httpx, "post", post)


def _answer_calls(sent):
    return [j for j in sent if "mots-clés" not in j["messages"][0]["content"]]


# ---------- building the context ----------

def test_full_text_has_every_page_with_markers(app_client, demo):
    tid = _tender(app_client, demo)
    t = Tender(tid)
    full = t.full_text()
    assert "=== CPS_demo_fictif.pdf — page 1 ===" in full
    assert "6500 W" in full and "120 000,00 DH" in full and "385 000,00" in full
    assert "385 000,00" not in t.full_text(exclude={"BPDE_demo_fictif.pdf"})
    assert t.full_text() is full  # built once per index version


# ---------- settings ----------

def test_cag_setting_is_saved(app_client):
    r = app_client.put("/api/llm", headers=H, json={"provider": "ollama", "base_url": "http://localhost:11434/v1",
                                                    "model": "qwen2.5:3b", "cag": True, "ctx": 32768})
    assert r.status_code == 200, r.text
    assert r.json()["cag"] is True and r.json()["ctx"] == 32768
    from safqadesk import settings
    cfg = settings.llm_config()
    assert cfg["cag"] is True and cfg["ctx"] == 32768


def test_bad_context_size_is_refused(app_client):
    r = app_client.put("/api/llm", headers=H, json={"provider": "ollama", "base_url": "http://localhost:11434/v1",
                                                    "model": "qwen2.5:3b", "cag": True, "ctx": 10})
    assert r.status_code == 400


def test_model_list_gives_context_sizes(app_client, monkeypatch):
    data = {"data": [{"id": "a/b:free", "context_length": 262144, "pricing": {"prompt": "0", "completion": "0"},
                      "architecture": {"output_modalities": ["text"]}}]}
    monkeypatch.setattr(server.httpx, "get",
                        lambda url, **kw: httpx.Response(200, json=data, request=httpx.Request("GET", url)))
    r = app_client.post("/api/llm/models", headers=H, json={"provider": "openrouter",
                                                             "base_url": "https://openrouter.ai/api/v1", "api_key": "k"})
    assert r.json()["context"] == {"a/b:free": 262144}


# ---------- asking ----------

def test_whole_tender_goes_first_and_stays_the_same(app_client, demo, monkeypatch):
    tid = _tender(app_client, demo, kinds=("RC", "CPS"))
    sent = []
    _model(monkeypatch, sent)
    r1 = app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "pertes du transformateur"}).json()
    r2 = app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "montant de la caution provisoire"}).json()
    a1, a2 = _answer_calls(sent)
    sys1, sys2 = a1["messages"][0]["content"], a2["messages"][0]["content"]
    assert "6500 W" in sys1 and "120 000,00 DH" in sys1
    assert sys1 == sys2  # same prefix for every question: the provider can reuse its cache
    assert a1["messages"][-1]["content"].endswith("pertes du transformateur")
    assert r1["cag"]["used"] is True and r1["cag"]["tokens"] > 0
    assert r2["cag"]["used"] is True


def test_bpde_stays_out_of_an_external_model(app_client, demo, monkeypatch):
    tid = _tender(app_client, demo)
    sent = []
    _model(monkeypatch, sent, local=False)
    app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "pertes du transformateur"})
    assert "385 000,00" not in _answer_calls(sent)[0]["messages"][0]["content"]


def test_bpde_is_in_a_local_model(app_client, demo, monkeypatch):
    tid = _tender(app_client, demo)
    sent = []
    _model(monkeypatch, sent, local=True)
    app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "pertes du transformateur"})
    assert "385 000,00" in _answer_calls(sent)[0]["messages"][0]["content"]


def test_too_big_for_the_model_falls_back_to_passages(app_client, demo, monkeypatch):
    tid = _tender(app_client, demo, kinds=("RC", "CPS"))
    sent = []
    _model(monkeypatch, sent, ctx=1000)
    r = app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "pertes du transformateur"}).json()
    assert r["cag"]["used"] is False and r["cag"]["reason"] == "too_big"
    assert "=== " not in _answer_calls(sent)[0]["messages"][0]["content"]


def test_cag_off_sends_only_passages(app_client, demo, monkeypatch):
    tid = _tender(app_client, demo, kinds=("RC", "CPS"))
    sent = []
    _model(monkeypatch, sent, cag=False)
    r = app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "pertes du transformateur"}).json()
    assert r.get("cag") is None
    assert "=== " not in _answer_calls(sent)[0]["messages"][0]["content"]


def test_page_citation_adds_that_page_to_sources(app_client, demo, monkeypatch):
    tid = _tender(app_client, demo, kinds=("RC", "CPS"))
    sent = []
    _model(monkeypatch, sent, reply="Caution : 120 000,00 DH [RC_demo_fictif.pdf p.1].")
    r = app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "pertes du transformateur"}).json()
    pages = {(s["doc"], s["page"]) for s in r["sources"]}
    assert ("RC_demo_fictif.pdf", 1) in pages
    assert r["warning_code"] is None


def test_unknown_page_citation_is_flagged(app_client, demo, monkeypatch):
    tid = _tender(app_client, demo, kinds=("RC", "CPS"))
    sent = []
    _model(monkeypatch, sent, reply="Voir [CPS_demo_fictif.pdf p.99].")
    r = app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "pertes du transformateur"}).json()
    assert r["warning_code"] == "bad_citations"
