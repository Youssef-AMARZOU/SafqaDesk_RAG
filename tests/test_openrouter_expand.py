"""OpenRouter free models and question rewriting [2026-12-01].

- OpenRouter preset: key required, only free text models are listed.
- A question in another language than the documents (or one with no keyword
  hit) is rewritten by the chosen AI model into French keywords before the
  search. Only the question is sent; a failed rewrite falls back silently.
"""
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient

from safqadesk import answer as answer_mod
from safqadesk import server, settings

H = {"X-SafqaDesk": "1"}


@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFQA_HOME", str(tmp_path / "home"))
    for v in ("SAFQA_LLM_BASE_URL", "SAFQA_LLM_MODEL", "SAFQA_LLM_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    return TestClient(server.app, base_url="http://127.0.0.1:8765")


# ---------- OpenRouter ----------

def test_openrouter_preset_needs_a_key(app_client):
    p = app_client.get("/api/llm", headers=H).json()["presets"]["openrouter"]
    assert p["base_url"] == "https://openrouter.ai/api/v1" and p["needs_key"] is True
    r = app_client.put("/api/llm", headers=H, json={"provider": "openrouter", "base_url": p["base_url"],
                                                    "model": "openrouter/free", "consent": True})
    assert r.status_code == 400 and "Clé" in r.json()["detail"]


def test_openrouter_lists_only_free_text_models(app_client, monkeypatch):
    data = {"data": [
        {"id": "nvidia/nemotron-3-ultra-550b-a55b:free", "pricing": {"prompt": "0", "completion": "0"},
         "architecture": {"output_modalities": ["text"]}},
        {"id": "openrouter/free", "pricing": {"prompt": "0", "completion": "0"},
         "architecture": {"output_modalities": ["text"]}},
        {"id": "openrouter/cloaked-alpha", "pricing": {"prompt": "0", "completion": "0"},
         "architecture": {"output_modalities": ["text"]}, "description": "A stealth model."},
        {"id": "google/lyria-3-pro-preview", "pricing": {"prompt": "0", "completion": "0"},
         "architecture": {"output_modalities": ["text", "audio"]}},  # real catalogue, 2026-12-01
        {"id": "anthropic/claude-x", "pricing": {"prompt": "0.000003", "completion": "0.000015"},
         "architecture": {"output_modalities": ["text"]}},
    ]}
    monkeypatch.setattr(server.httpx, "get",
                        lambda url, **kw: httpx.Response(200, json=data, request=httpx.Request("GET", url)))
    r = app_client.post("/api/llm/models", headers=H, json={"provider": "openrouter",
                                                             "base_url": "https://openrouter.ai/api/v1",
                                                             "api_key": "sk-or-test"})
    assert r.status_code == 200, r.text
    assert r.json()["models"] == ["nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter/cloaked-alpha",
                                  "openrouter/free"]
    assert r.json()["stealth"] == ["openrouter/cloaked-alpha"]


# ---------- when to rewrite ----------

@pytest.mark.parametrize("q,lang,want", [
    ("Quel est le délai d'exécution ?", "fr", False),
    ("where did he study", "fr", True),           # English typed in the French interface
    ("أين درس؟", "fr", True),                      # Arabic script
    ("Quel est le délai d'exécution ?", "en", True),  # interface in another language
])
def test_needs_expansion(q, lang, want):
    assert answer_mod.needs_expansion(q, lang, has_hits=True) is want


def test_no_keyword_hit_triggers_rewrite():
    assert answer_mod.needs_expansion("capacité portante du terrain", "fr", has_hits=False) is True


# ---------- end to end ----------

def _upload_cps(app_client, demo):
    tid = app_client.post("/api/tenders", json={"name": "AO rewrite"}).json()["id"]
    app_client.post(f"/api/tenders/{quote(tid)}/upload",
                    files=[("files", ("CPS.pdf", demo["CPS"].read_bytes(), "application/pdf"))])
    return tid


def _fake_model(sent, keywords):
    def post(url, json=None, **kw):
        sent.append(json)
        if "mots-clés" in json["messages"][0]["content"]:
            text = keywords
        else:
            text = "Réponse [1]"
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]},
                              request=httpx.Request("POST", url))
    return post


def test_english_question_is_rewritten_then_found(app_client, demo, monkeypatch):
    tid = _upload_cps(app_client, demo)
    plain = app_client.post(f"/api/tenders/{quote(tid)}/ask",
                            json={"question": "What are the maximum losses of the transformer?", "lang": "en"}).json()
    sent = []
    monkeypatch.setattr(answer_mod, "llm_config", lambda: {"base_url": "https://x/v1", "model": "m",
                                                           "api_key": "k", "local": False})
    monkeypatch.setattr(answer_mod.httpx, "post", _fake_model(sent, "pertes totales transformateur puissance"))
    r = app_client.post(f"/api/tenders/{quote(tid)}/ask",
                        json={"question": "What are the maximum losses of the transformer?", "lang": "en"}).json()
    assert r["expanded"] == "pertes totales transformateur puissance"
    assert "6500 W" in r["sources"][0]["text"]
    assert plain["sources"] == [] or "6500 W" not in plain["sources"][0]["text"]
    rewrite_call = sent[0]
    assert rewrite_call["messages"][-1]["content"] == "What are the maximum losses of the transformer?"
    assert all("6500" not in m["content"] for m in rewrite_call["messages"])  # only the question went out


def test_french_question_with_hits_is_not_rewritten(app_client, demo, monkeypatch):
    tid = _upload_cps(app_client, demo)
    sent = []
    monkeypatch.setattr(answer_mod, "llm_config", lambda: {"base_url": "http://localhost:11434/v1",
                                                           "model": "m", "api_key": "local", "local": True})
    monkeypatch.setattr(answer_mod.httpx, "post", _fake_model(sent, "x"))
    r = app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "puissance maximale"}).json()
    assert r.get("expanded") is None
    assert len(sent) == 1  # the answer only


def test_failed_rewrite_falls_back(app_client, demo, monkeypatch):
    tid = _upload_cps(app_client, demo)
    monkeypatch.setattr(answer_mod, "llm_config", lambda: {"base_url": "https://x/v1", "model": "m",
                                                           "api_key": "k", "local": False})

    def down(url, **kw):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(answer_mod.httpx, "post", down)
    r = app_client.post(f"/api/tenders/{quote(tid)}/ask",
                        json={"question": "What is the maximum power?", "lang": "en"})
    assert r.status_code == 200 and r.json().get("expanded") is None


def test_no_model_means_no_rewrite(app_client, demo):
    tid = _upload_cps(app_client, demo)
    r = app_client.post(f"/api/tenders/{quote(tid)}/ask", json={"question": "where", "lang": "en"}).json()
    assert r.get("expanded") is None
