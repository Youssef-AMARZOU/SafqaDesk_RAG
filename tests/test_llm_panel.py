"""AI model panel [2026-11-30].

Settings are only changed from the app's own page (local Host + X-SafqaDesk header),
the API key is never returned, an external service needs explicit consent, and
BPDE passages are never sent to an external service.
"""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from safqadesk import answer as answer_mod
from safqadesk import server, settings

H = {"X-SafqaDesk": "1"}
SECRET = "hf_test_not_a_real_key_123"


@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFQA_HOME", str(tmp_path / "home"))
    for v in ("SAFQA_LLM_BASE_URL", "SAFQA_LLM_MODEL", "SAFQA_LLM_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    return TestClient(server.app, base_url="http://127.0.0.1:8765")


def test_settings_calls_need_the_app_header_and_a_local_host(app_client, tmp_path):
    assert app_client.get("/api/llm").status_code == 403                      # no header
    assert app_client.get("/api/llm", headers=H).status_code == 200
    foreign = TestClient(server.app, base_url="http://evil.example")          # DNS rebinding
    assert foreign.get("/api/llm", headers=H).status_code == 403
    assert app_client.put("/api/llm", json={"provider": "ollama", "base_url": "http://localhost:11434/v1",
                                            "model": "qwen2.5:3b"}).status_code == 403


def test_local_model_round_trip(app_client):
    r = app_client.put("/api/llm", headers=H, json={"provider": "ollama", "base_url": "http://localhost:11434/v1/",
                                                    "model": "hf.co/bartowski/Qwen2.5-3B-Instruct-GGUF:Q4_K_M"})
    assert r.status_code == 200, r.text
    got = app_client.get("/api/llm", headers=H).json()
    assert got["settings"]["model"] == "hf.co/bartowski/Qwen2.5-3B-Instruct-GGUF:Q4_K_M"
    assert got["settings"]["local"] is True and got["settings"]["base_url"] == "http://localhost:11434/v1"
    st = app_client.get("/api/status").json()
    assert st["llm_local"] is True and st["llm"].startswith("hf.co/")
    assert app_client.delete("/api/llm", headers=H).status_code == 200
    assert app_client.get("/api/status").json()["llm"] is None


def test_external_needs_consent_and_key_is_never_returned(app_client, tmp_path):
    body = {"provider": "huggingface", "base_url": "https://router.huggingface.co/v1",
            "model": "Qwen/Qwen2.5-7B-Instruct", "api_key": SECRET}
    r = app_client.put("/api/llm", headers=H, json=body)
    assert r.status_code == 400 and "accord" in r.json()["detail"]
    assert app_client.get("/api/status").json()["llm"] is None              # nothing saved
    r = app_client.put("/api/llm", headers=H, json={**body, "consent": True})
    assert r.status_code == 200 and SECRET not in r.text
    got = app_client.get("/api/llm", headers=H)
    assert SECRET not in got.text and got.json()["settings"]["has_key"] is True
    raw = (tmp_path / "home" / "llm_settings.json").read_text(encoding="utf-8")
    assert SECRET not in raw                                               # encrypted at rest
    assert settings.llm_config()["api_key"] == SECRET                      # usable by the app
    # saving again without a key keeps the stored one
    r = app_client.put("/api/llm", headers=H, json={**body, "api_key": None, "consent": True,
                                                    "model": "meta-llama/Llama-3.1-8B-Instruct"})
    assert r.status_code == 200 and settings.llm_config()["api_key"] == SECRET


def test_external_must_use_https(app_client):
    r = app_client.put("/api/llm", headers=H, json={"provider": "custom", "base_url": "http://api.example.com/v1",
                                                    "model": "m", "api_key": "k", "consent": True})
    assert r.status_code == 400 and "https" in r.json()["detail"]


def _tender(client, demo):
    tid = client.post("/api/tenders", json={"name": "AO panel"}).json()["id"]
    files = [("files", (p.name, p.read_bytes(), "application/pdf")) for p in demo.values()]
    client.post(f"/api/tenders/{tid}/upload", files=files)
    docs = client.get(f"/api/tenders/{tid}/docs").json()
    return tid, {d["doc"] for d in docs if d["kind"] == "BPDE"}


def _fake_llm(sent):
    def fake_post(url, headers=None, json=None, timeout=None):
        sent.append(json["messages"][-1]["content"])
        return httpx.Response(200, request=httpx.Request("POST", url),
                              content=b'{"choices":[{"message":{"content":"Voir [1]."}}]}')
    return fake_post


def test_bpde_passages_never_go_to_an_external_model(app_client, demo, monkeypatch):
    tid, bpde = _tender(app_client, demo)
    assert bpde
    sent = []
    monkeypatch.setattr(answer_mod, "llm_config", lambda: {"base_url": "https://x/v1", "model": "m",
                                                           "api_key": "k", "local": False})
    monkeypatch.setattr(answer_mod.httpx, "post", _fake_llm(sent))
    # BPDE only: nothing may leave, the passages are shown without the model
    r = app_client.post(f"/api/tenders/{tid}/ask", json={"question": "béton prix total", "kinds": ["BPDE"]}).json()
    assert r["answer_code"] == "private_only" and r["sources"] and not sent
    # mixed: the model gets RC/CPS passages only
    r = app_client.post(f"/api/tenders/{tid}/ask",
                        json={"question": "béton caution délai prix", "kinds": ["RC", "CPS", "BPDE"]}).json()
    assert r["mode"] == "llm" and sent
    assert not any(doc in sent[-1] for doc in bpde)
    assert r["withheld"] == sum(s["doc"] in bpde for s in r["sources"])


def test_local_model_still_sees_bpde(app_client, demo, monkeypatch):
    tid, bpde = _tender(app_client, demo)
    sent = []
    monkeypatch.setattr(answer_mod, "llm_config", lambda: {"base_url": "http://localhost:11434/v1", "model": "m",
                                                           "api_key": "local", "local": True})
    monkeypatch.setattr(answer_mod.httpx, "post", _fake_llm(sent))
    r = app_client.post(f"/api/tenders/{tid}/ask", json={"question": "béton prix total", "kinds": ["BPDE"]}).json()
    assert r["mode"] == "llm" and r["withheld"] == 0 and any(doc in sent[-1] for doc in bpde)


def test_list_models_and_test_call(app_client, monkeypatch):
    calls = []

    def fake_get(url, headers=None, timeout=None):
        calls.append((url, headers["Authorization"]))
        return httpx.Response(200, request=httpx.Request("GET", url),
                              content=json.dumps({"data": [{"id": "qwen2.5:3b"}, {"id": "hf.co/a/b"}]}).encode())
    monkeypatch.setattr(server.httpx, "get", fake_get)
    r = app_client.post("/api/llm/models", headers=H, json={"provider": "ollama", "base_url": "http://localhost:11434/v1"})
    assert r.json() == {"models": ["hf.co/a/b", "qwen2.5:3b"], "stealth": [], "context": {}} and calls[0][0] == "http://localhost:11434/v1/models"

    assert app_client.post("/api/llm/test", headers=H).status_code == 400   # nothing saved yet
    app_client.put("/api/llm", headers=H, json={"provider": "ollama", "base_url": "http://localhost:11434/v1",
                                                "model": "qwen2.5:3b"})
    seen = []

    def fake_post(url, headers=None, json=None, timeout=None):
        seen.append(json)
        return httpx.Response(200, request=httpx.Request("POST", url),
                              content=b'{"choices":[{"message":{"content":"OK"}}]}')
    monkeypatch.setattr(server.httpx, "post", fake_post)
    r = app_client.post("/api/llm/test", headers=H).json()
    assert r["ok"] and r["model"] == "qwen2.5:3b" and seen[0]["max_tokens"] == 8

    def down(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(server.httpx, "post", down)
    r = app_client.post("/api/llm/test", headers=H)
    assert r.status_code == 502 and r.json()["detail"] == "Service injoignable (ConnectError)"


def test_new_server_errors_are_translated():
    """Every French error the panel can return maps to a key (checked against i18n.js)."""
    from pathlib import Path
    js = (Path(server.__file__).parent / "static" / "i18n.js").read_text(encoding="utf-8")
    for key in ("e_provider", "e_url", "e_https", "e_model_name", "e_consent", "e_key_required",
                "e_service_status", "e_service_down", "e_no_model", "e_refused", "e_server_down"):
        assert js.count(f"{key}:") == 6, key
