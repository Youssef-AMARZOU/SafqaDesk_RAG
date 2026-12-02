"""Removing a PDF added by mistake [2026-12-01]."""
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

H = {"X-SafqaDesk": "1"}


@pytest.fixture
def client(client):
    """Same app as the shared fixture, reached on its real local address."""
    return TestClient(client.app, base_url="http://127.0.0.1:8765")


def _setup(client, demo):
    tid = client.post("/api/tenders", json={"name": "AO suppression"}).json()["id"]
    files = [("files", (p.name, p.read_bytes(), "application/pdf")) for p in demo.values()]
    assert client.post(f"/api/tenders/{tid}/upload", files=files).json()["errors"] == []
    return tid


def test_delete_removes_doc_passages_and_file(client, demo):
    tid = _setup(client, demo)
    # warm the search cache so a stale index would show up
    assert client.post(f"/api/tenders/{tid}/ask", json={"question": "caution provisoire"}).json()["sources"]
    r = client.delete(f"/api/tenders/{tid}/docs/{quote('RC_demo_fictif.pdf')}", headers=H)
    assert r.status_code == 200 and r.json() == {"ok": True, "doc": "RC_demo_fictif.pdf"}
    docs = [d["doc"] for d in client.get(f"/api/tenders/{tid}/docs").json()]
    assert "RC_demo_fictif.pdf" not in docs and len(docs) == 3
    srcs = client.post(f"/api/tenders/{tid}/ask", json={"question": "caution provisoire"}).json()["sources"]
    assert all(s["doc"] != "RC_demo_fictif.pdf" for s in srcs)
    assert client.get(f"/api/tenders/{tid}/page/RC_demo_fictif.pdf/1.png").status_code == 404
    # the same file can be added again afterwards
    rc = demo["RC"]
    again = client.post(f"/api/tenders/{tid}/upload", files=[("files", (rc.name, rc.read_bytes(), "application/pdf"))])
    assert again.json()["errors"] == []


def test_delete_needs_the_app_header_and_an_existing_doc(client, demo):
    tid = _setup(client, demo)
    assert client.delete(f"/api/tenders/{tid}/docs/RC_demo_fictif.pdf").status_code == 403
    foreign = TestClient(client.app, base_url="http://evil.example")  # DNS rebinding
    assert foreign.delete(f"/api/tenders/{tid}/docs/RC_demo_fictif.pdf", headers=H).status_code == 403
    assert client.delete(f"/api/tenders/{tid}/docs/absent.pdf", headers=H).status_code == 404
    assert client.delete(f"/api/tenders/{tid}/docs/..%2Fmeta.json", headers=H).status_code == 404
    assert len(client.get(f"/api/tenders/{tid}/docs").json()) == 4
