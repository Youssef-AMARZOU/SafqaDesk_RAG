import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "samples"))

import make_samples  # noqa: E402


@pytest.fixture(scope="session")
def demo(tmp_path_factory):
    return make_samples.make_all(tmp_path_factory.mktemp("dce"))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFQA_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("SAFQA_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("SAFQA_LLM_MODEL", raising=False)
    from fastapi.testclient import TestClient

    from safqadesk.server import app
    return TestClient(app)
