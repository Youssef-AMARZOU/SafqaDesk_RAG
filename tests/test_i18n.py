"""Interface in the six UN languages [2026-11-30].

The server keeps its French texts (xlsx export, logs) and adds codes the UI
translates; the AI model answers in the interface language.
"""

import json
import re
import subprocess
from decimal import Decimal as D
from pathlib import Path
from shutil import which

import httpx
import pytest

from safqadesk import answer as answer_mod
from safqadesk import server
from safqadesk.bpde import audit

STATIC = Path(server.__file__).parent / "static"
LANGS = ["fr", "en", "ar", "zh", "es", "ru"]


def _setup(client, demo):
    tid = client.post("/api/tenders", json={"name": "AO i18n"}).json()["id"]
    files = [("files", (p.name, p.read_bytes(), "application/pdf")) for p in demo.values()]
    client.post(f"/api/tenders/{tid}/upload", files=files)
    return tid


def test_every_finding_has_a_code(client, demo):
    tid = _setup(client, demo)
    r = client.get(f"/api/tenders/{tid}/bpde").json()
    assert r["findings"] and all(f["code"] for f in r["findings"])
    r1 = next(f for f in r["findings"] if f["code"] == "r1")
    assert (r1["params"]["recomputed"], r1["params"]["declared"]) == (17400.0, 17900.0)  # as in the French message


def test_all_audit_codes_are_emitted():
    r = audit({"doc": "x.pdf", "declared": {"ht": D("1"), "tva": D("5"), "ttc": D("9")}, "lines": [
        {"num": "1", "designation": "Béton B25", "unit_raw": "kg", "qty": D("2"), "pu": D("3"),
         "total": D("7"), "page": 1, "doc": "x.pdf"},
        {"num": "1", "designation": "Fouilles", "unit_raw": "", "qty": None, "pu": None,
         "total": None, "page": 1, "doc": "x.pdf"},
        {"num": "3", "designation": "Divers", "unit_raw": "zz", "qty": D("-1"), "pu": None,
         "total": None, "page": 1, "doc": "x.pdf"}]})
    assert {f["code"] for f in r["findings"]} >= {
        "r1", "unit_unusual", "dup_num", "unit_missing", "qty_missing", "unit_unknown",
        "qty_negative", "unpriced"}
    assert audit({"doc": "x.pdf", "declared": {}, "lines": []})["findings"][0]["code"] == "no_lines"


def test_answer_codes(client, demo):
    tid = _setup(client, demo)
    none = client.post(f"/api/tenders/{tid}/ask", json={"question": "zzzz qwerty"}).json()
    assert none["answer_code"] == "not_found"
    ext = client.post(f"/api/tenders/{tid}/ask", json={"question": "caution provisoire"}).json()
    assert ext["answer_code"] == "extractive"


@pytest.mark.parametrize("lang,word", [("ar", "arabe"), ("zh", "chinois"), ("ru", "russe"), ("xx", "français")])
def test_model_is_asked_to_answer_in_ui_language(client, demo, monkeypatch, lang, word):
    tid = _setup(client, demo)
    sent = {}
    monkeypatch.setattr(answer_mod, "llm_config", lambda: {"base_url": "http://x/v1", "model": "m", "api_key": "k"})

    def fake_post(url, headers, json, timeout):
        sent["body"] = json
        return httpx.Response(200, json={"choices": [{"message": {"content": "120 000,00 [1]"}}]},
                              request=httpx.Request("POST", url))
    monkeypatch.setattr(answer_mod.httpx, "post", fake_post)
    client.post(f"/api/tenders/{tid}/ask", json={"question": "caution provisoire", "lang": lang})
    system = sent["body"]["messages"][0]["content"]
    assert f"Réponds en {word}" in system
    assert answer_mod.NOT_FOUND in system  # "not found" token stays French so it is still detected


def test_default_language_from_installer_file(client, monkeypatch, tmp_path):
    monkeypatch.delenv("SAFQA_LANG", raising=False)
    monkeypatch.setattr(server, "default_lang", server.default_lang)
    assert client.get("/api/status").json()["lang"] in (None, *LANGS)
    monkeypatch.setenv("SAFQA_LANG", "ru")
    assert client.get("/api/status").json()["lang"] == "ru"
    monkeypatch.setenv("SAFQA_LANG", "klingon")
    assert client.get("/api/status").json()["lang"] is None


@pytest.mark.skipif(not which("node"), reason="node not installed")
def test_dictionaries_complete_in_six_languages():
    script = r"""
    const fs=require("fs");global.localStorage={};global.navigator={};global.document={};
    eval(fs.readFileSync(process.argv[1],"utf8")+";global.I18N=I18N;global.LANGS=LANGS;");
    const out={};
    for (const l of Object.keys(I18N)) out[l]=Object.fromEntries(Object.entries(I18N[l]));
    console.log(JSON.stringify({langs:Object.keys(LANGS),dict:out}));
    """
    res = subprocess.run(["node", "-e", script, str(STATIC / "i18n.js")], capture_output=True,
                         text=True, encoding="utf-8", check=True)
    data = json.loads(res.stdout)
    assert data["langs"] == LANGS
    fr = data["dict"]["fr"]
    used = set(re.findall(r'\bt\("(\w+)"', (STATIC / "app.js").read_text(encoding="utf-8")))
    used |= set(re.findall(r'data-i18n(?:-ph|-aria|-title)?="(\w+)"', (STATIC / "index.html").read_text(encoding="utf-8")))
    assert used <= set(fr)
    for lang in LANGS:
        d = data["dict"][lang]
        assert set(d) == set(fr), lang
        for k, v in fr.items():
            assert sorted(re.findall(r"\{\w+\}", v)) == sorted(re.findall(r"\{\w+\}", d[k])), (lang, k)
