"""Multi-page bordereau (samples/make_samples.py::make_bpde_multipage).

Hand-computed figures:
1.1  800 × 12     =  9 600,00      1.4  1 980 × 15  = 29 700,00
1.2   95 × 75     =  7 125,00      1.5    310 × 140 = 43 400,00
1.3   22 × 1 500  = 33 000,00      2.1    620 × 45  = 27 900,00
                                   2.2    620 × 28  = 17 360,00
À reporter / Report (page 1)  = 49 725,00
Sous-total LOT 1 HT           = 122 825,00
Total HT = 168 085,00 ; TVA 20 % = 33 617,00 ; TTC = 201 702,00
Every amount is correct, so the audit must report nothing.
"""

from decimal import Decimal as D

import pytest

import make_samples
from safqadesk.bpde import audit, extract_bpde

NUMS = ["1.1", "1.2", "1.3", "1.4", "1.5", "2.1", "2.2"]


@pytest.fixture(scope="module", params=[True, False], ids=["ruled", "unruled"])
def result(request, tmp_path_factory):
    p = tmp_path_factory.mktemp("mp") / "BPDE_multipage.pdf"
    make_samples.make_bpde_multipage(p, ruled=request.param)
    return audit(extract_bpde(p))


def test_only_price_lines_are_kept(result):
    assert [ln["num"] for ln in result["lines"]] == NUMS
    assert [ln["page"] for ln in result["lines"]] == [1, 1, 1, 2, 2, 2, 2]


def test_declared_totals_ignore_subtotal_and_carry_rows(result):
    dec = result["declared"]
    assert dec["ht"] == D("168085.00")
    assert dec["tva"] == D("33617.00")
    assert dec["ttc"] == D("201702.00")
    assert dec["subtotals"] == [D("122825.00")]


def test_recomputed_totals_and_no_findings(result):
    t = result["totals"]
    assert (t["ht"], t["tva"], t["ttc"]) == (D("168085.00"), D("33617.00"), D("201702.00"))
    assert result["findings"] == []


def test_sections_are_attached_to_lines(result):
    lots = {ln["num"]: ln["section"] for ln in result["lines"]}
    assert lots["1.1"].startswith("LOT 1") and lots["1.5"].startswith("LOT 1")
    assert lots["2.1"].startswith("LOT 2")


def test_expected_figures_match_generator():
    exp = make_samples.multipage_expected()
    assert exp["page1"] == D("49725.00") and exp["lot1"] == D("122825.00")
    assert exp["ht"] == D("168085.00") and exp["ttc"] == D("201702.00")
