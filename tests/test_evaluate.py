from pathlib import Path

from safqadesk.evaluate import evaluate, load_jsonl
from safqadesk.store import Tender


def test_golden_demo(tmp_path, monkeypatch, demo):
    monkeypatch.setenv("SAFQA_HOME", str(tmp_path))
    t = Tender.create("demo")
    for key in ("RC", "CPS"):
        t.add_pdf(demo[key].name, demo[key].read_bytes())
    golden = load_jsonl(Path(__file__).resolve().parents[1] / "samples" / "golden_demo.jsonl")
    r = evaluate(t, golden, k=5)
    assert r["answerable"] == 6
    assert r["hit@1"] == 1.0 and r["mrr"] == 1.0
    assert r["insufficient_information_to_review"] == ["demo-q7"]
