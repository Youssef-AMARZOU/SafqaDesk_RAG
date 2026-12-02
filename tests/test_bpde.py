"""Expected figures are hand-computed from samples/make_samples.py:

1: 45 × 60 = 2 700,00          5: 18 × 320 = 5 760,00
2: 3,5 × 900 = 3 150,00        6: 120 × 380 = 45 600,00
3: 12 × 1 450 = 17 400,00      7: 1 × 385 000 = 385 000,00
   (declared 17 900,00)
4: 960 × 14,5 = 13 920,00
True HT = 473 530,00 ; declared HT = 474 030,00 (= sum of declared amounts)
Declared TVA = 20 % × 474 030,00 = 94 806,00 ; declared TTC = 568 836,00 (internally consistent)
"""

from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from safqadesk.bpde import audit, export_xlsx, extract_bpde, parse_num


@pytest.mark.parametrize("raw,expected", [
    ("1 234,56", D("1234.56")), ("1.234,56", D("1234.56")), ("1234.5", D("1234.5")),
    ("385 000,00", D("385000.00")), ("12,000", D("12.000")), ("1,234.56", D("1234.56")),
    ("2 500,00 DH", D("2500.00")), ("", None), ("-", None), (None, None),
])
def test_parse_num(raw, expected):
    assert parse_num(raw) == expected


@pytest.fixture(scope="module")
def result(demo):
    return audit(extract_bpde(demo["BPDE"]))


def test_extracts_all_lines_and_declared_totals(result):
    assert [ln["num"] for ln in result["lines"]] == ["1", "2", "3", "4", "5", "6", "7"]
    assert result["declared"]["ht"] == D("474030.00")
    assert result["declared"]["tva"] == D("94806.00")
    assert result["declared"]["ttc"] == D("568836.00")
    assert result["declared"]["tva_rate"] == D("20")


def test_recomputed_totals(result):
    t = result["totals"]
    assert t["ht"] == D("473530.00")
    assert t["tva"] == D("94706.00")
    assert t["ttc"] == D("568236.00")


def test_exactly_the_planted_findings(result):
    got = sorted((f["rule"], f["num"]) for f in result["findings"])
    assert got == [("R1-HORIZONTAL", "3"), ("R2-VERTICAL", None),
                   ("R5-UNITE", "6"), ("R6-COHERENCE", "5")]
    r1 = next(f for f in result["findings"] if f["rule"] == "R1-HORIZONTAL")
    assert "17400.00" in r1["message"] and r1["page"] == 1
    status = {ln["num"]: ln["status"] for ln in result["lines"]}
    assert status == {"1": "OK", "2": "OK", "3": "ALERTE", "4": "OK",
                      "5": "VIGILANCE", "6": "VIGILANCE", "7": "OK"}


def _line(num, des, unit, qty, pu=None, total=None):
    return {"num": num, "designation": des, "unit_raw": unit, "qty": qty, "pu": pu,
            "total": total, "page": 1, "doc": "x.pdf"}


def test_blank_bordereau_is_to_price_not_error():
    r = audit({"doc": "x.pdf", "declared": {}, "lines": [
        _line("1", "Terrassement", "m3", D("10")), _line("2", "Aciers HA", "kg", D("500"))]})
    assert [ln["status"] for ln in r["lines"]] == ["À CHIFFRER", "À CHIFFRER"]
    assert r["findings"] == [] and r["totals"]["ht"] is None


def test_duplicate_missing_qty_and_missing_unit():
    r = audit({"doc": "x.pdf", "declared": {}, "lines": [
        _line("1", "Terrassement", "m3", D("10")), _line("1", "Remblai", "m3", None),
        _line("2", "Peinture", "", D("5"))]})
    rules = sorted(f["rule"] for f in r["findings"])
    assert rules == ["R5-UNITE", "R7-DOUBLON", "R8-QUANTITE"]


def test_steel_is_not_judged_as_concrete():
    r = audit({"doc": "x.pdf", "declared": {}, "lines": [
        _line("1", "Aciers pour béton armé", "kg", D("100"))]})
    assert r["findings"] == []


def test_empty_extraction_is_an_alert():
    r = audit({"doc": "x.pdf", "declared": {}, "lines": []})
    assert r["findings"][0]["rule"] == "EXTRACTION"


def test_xlsx_has_live_formulas(result, tmp_path):
    out = export_xlsx(result, tmp_path / "a.xlsx")
    wb = load_workbook(out)
    ws = wb["BPDE"]
    assert ws["F2"].value == '=IF(OR(D2="",E2=""),"",ROUND(D2*E2,2))'
    assert ws["D4"].value == 12.0 and ws["E4"].value == 1450.0
    assert ws["F10"].value == "=SUM(F2:F8)"
    assert ws["F11"].value == "=ROUND(F10*0.2,2)"
    assert ws["F12"].value == "=F10+F11"
    assert ws["G4"].value == 17900.0  # declared amount kept next to the recomputed one
    assert ws["H4"].value == "ALERTE"
    assert wb["Audit"].max_row == 1 + len(result["findings"])


def test_wrapped_designation_continues_previous_line(tmp_path):
    import fitz
    p = tmp_path / "BPDE_wrap.pdf"
    doc = fitz.open(); page = doc.new_page(width=842, height=595)
    import make_samples
    make_samples._draw_table(page, [
        make_samples.MULTI_HEADS,
        ["1", "Béton armé dosé à 350 kg/m3 pour poteaux", "m3", "4,000", "1 600,00", "6 400,00"],
        ["", "et poutres, y compris vibration", "", "", "", ""],
        ["", "TOTAL HT", "", "", "", "6 400,00"]], 60)
    doc.save(p)
    r = extract_bpde(p)
    assert len(r["lines"]) == 1
    assert r["lines"][0]["designation"].endswith("poteaux et poutres, y compris vibration")
