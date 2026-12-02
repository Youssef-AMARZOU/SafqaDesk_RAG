"""Measure cited-retrieval quality of a tender against a golden QA file.

Input: JSON Lines, one record per question, following the subset of the
SafqaDesk QA schema used here:
  {"question_id": "q1", "question": "...", "answer_type": "extractive|...|insufficient_information",
   "evidence": [{"document_id": "CPS.pdf", "page": 12}]}

Metrics (page-level, no model involved):
  hit@1 / hit@k  share of answerable questions whose first / any of k sources
                 is an expected (document, page)
  mrr            mean reciprocal rank of the first correct source
Questions of type "insufficient_information" are listed apart: extractive
search always returns its closest passages, so they must be judged by a person
(or by the LLM mode's NON TROUVÉ answer).

Usage: python -m safqadesk.evaluate <tender_id> golden.jsonl [--k 5]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .store import Tender


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate(tender: Tender, records: list[dict], k: int = 5) -> dict:
    idx, kinds = tender.index(), tender.kinds()
    rows, h1, hk, rr = [], 0, 0, 0.0
    insufficient = []
    for rec in records:
        if rec.get("answer_type") == "insufficient_information":
            insufficient.append(rec.get("question_id"))
            continue
        expected = {(e["document_id"], int(e["page"])) for e in rec.get("evidence", [])}
        hits = idx.search(rec["question"], k=k, kind_of=kinds)
        got = [(c["doc"], c["page"]) for _, c in hits]
        rank = next((i + 1 for i, g in enumerate(got) if g in expected), None)
        h1 += rank == 1
        hk += rank is not None
        rr += 1 / rank if rank else 0.0
        rows.append({"question_id": rec.get("question_id"), "rank": rank, "got": got[:3],
                     "expected": sorted(expected)})
    n = len(rows)
    return {
        "answerable": n,
        "hit@1": round(h1 / n, 3) if n else None,
        f"hit@{k}": round(hk / n, 3) if n else None,
        "mrr": round(rr / n, 3) if n else None,
        "insufficient_information_to_review": insufficient,
        "misses": [r for r in rows if r["rank"] != 1],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tender_id")
    ap.add_argument("golden", type=Path)
    ap.add_argument("--k", type=int, default=5)
    a = ap.parse_args()
    print(json.dumps(evaluate(Tender(a.tender_id), load_jsonl(a.golden), a.k), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
