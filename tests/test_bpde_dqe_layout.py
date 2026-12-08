# Defects found on a public DQE (Enabel, unruled table, "Num." column) [2026-12-06]
from decimal import Decimal as D
from pathlib import Path

import fitz

from safqadesk.bpde import audit, extract_bpde

COLS = [(40, "Num."), (90, "Désignation des travaux"), (330, "Unité"), (380, "Quantité"),
        (450, "Prix unitaires"), (530, "Prix total")]


def _dqe_pdf(path: Path) -> Path:
    """Unruled DQE like the Enabel one: numbered price lines under numbered section rows."""
    rows = [
        ["100", "Généralités", "", ""],
        ["102", "Installation de chantier", "ff", "1.0"],
        ["110", "Elaboration des dossiers d'exécution", "ff", "1.0"],
        ["200", "Terrassements", "", ""],
        ["211", "Déblais en terrain meuble", "m³", "26 157.8"],
        ["251", "Fourniture et pose de vannette métallique", "pce", "143"],
    ]
    doc = fitz.open()
    page = doc.new_page(width=600, height=842)
    y = 80
    for x, h in COLS:
        page.insert_text((x, y), h, fontsize=9)
    for r in rows:
        y += 22
        page.insert_text((COLS[0][0], y), r[0], fontsize=9)
        page.insert_text((COLS[1][0], y), r[1], fontsize=9)
        if r[2]:
            page.insert_text((COLS[2][0], y), r[2], fontsize=9)
        if r[3]:
            page.insert_text((COLS[3][0], y), r[3], fontsize=9)
    doc.save(path)
    return path


def test_dqe_keeps_price_numbers_and_sections(tmp_path):
    r = extract_bpde(_dqe_pdf(tmp_path / "DQE_test.pdf"))
    got = [(ln["num"], ln["designation"], ln["qty"]) for ln in r["lines"]]
    assert got == [("102", "Installation de chantier", D("1.0")),
                   ("110", "Elaboration des dossiers d'exécution", D("1.0")),
                   ("211", "Déblais en terrain meuble", D("26157.8")),
                   ("251", "Fourniture et pose de vannette métallique", D("143"))]
    assert [ln["section"] for ln in r["lines"]] == ["100 Généralités"] * 2 + ["200 Terrassements"] * 2


def test_second_bpde_can_be_audited_and_exported(client, demo, tmp_path):
    tid = client.post("/api/tenders", json={"name": "Deux BPDE"}).json()["id"]
    dqe = _dqe_pdf(tmp_path / "DQE_lot2.pdf")
    files = [("files", (demo["BPDE"].name, demo["BPDE"].read_bytes(), "application/pdf")),
             ("files", (dqe.name, dqe.read_bytes(), "application/pdf"))]
    added = client.post(f"/api/tenders/{tid}/upload", files=files, data={"kind": "BPDE"}).json()["added"]
    assert [a["kind"] for a in added] == ["BPDE", "BPDE"]
    r = client.get(f"/api/tenders/{tid}/bpde", params={"doc": "DQE_lot2.pdf"}).json()
    assert r["doc"] == "DQE_lot2.pdf" and r["totals"]["lines"] == 4
    x = client.get(f"/api/tenders/{tid}/bpde.xlsx", params={"doc": "DQE_lot2.pdf"})
    assert x.status_code == 200 and "DQE_lot2" in x.headers["content-disposition"]


def test_bpde_tab_offers_a_document_choice():
    static = Path(__file__).resolve().parents[1] / "safqadesk" / "static"
    assert 'id="bpdeDoc"' in (static / "index.html").read_text(encoding="utf-8")
    js = (static / "app.js").read_text(encoding="utf-8")
    assert "bpdeQuery()" in js and 'tUrl("/bpde" + bpdeQuery())' in js


def _line(unit):
    return {"num": "1", "designation": "Poste", "unit_raw": unit, "qty": D("1"), "pu": None,
            "total": None, "page": 1, "doc": "x.pdf"}


def test_forfait_and_piece_units_are_known():
    for raw, unit in [("ff", "F"), ("Fft", "F"), ("pce", "U"), ("pces", "U"), ("pc", "U"), ("pièce", "U")]:
        r = audit({"doc": "x.pdf", "declared": {}, "lines": [_line(raw)]})
        assert r["findings"] == [], raw
        assert r["lines"][0]["unit"] == unit, raw


def test_section_row_in_shifted_merged_cells(tmp_path, monkeypatch):
    # [2026-12-08] Enabel ruled DQE: the section row's number and title sit one cell
    # right of the Num. / Désignation columns, which stay empty
    import safqadesk.bpde as bpde
    head = ["Num.", None, None, "Désignation des travaux", None, None, "Unité", None, None,
            "Quantité", None, None, "Prix unitaires", None, None, "Prix total", None]
    blank = [""] * len(head)

    def row(num, desig, unit, qty):
        r = [None] * len(head)
        r[0], r[3], r[6], r[9] = num, desig, unit, qty
        return r

    def section(num, title):
        r = list(blank)
        r[1], r[4] = num, title
        return r

    rows = [head, section("100", "Généralités"), row("102", "Installation de chantier", "ff", "1.0"),
            section("200", "Terrassements"), row("211", "Déblais en terrain meuble", "m³", "26 157.8")]
    monkeypatch.setattr(bpde, "_page_rows", lambda page: rows)
    doc = fitz.open()
    doc.new_page()
    doc.save(tmp_path / "x.pdf")
    r = extract_bpde(tmp_path / "x.pdf")
    assert [(ln["num"], ln["section"]) for ln in r["lines"]] == [
        ("102", "100 Généralités"), ("211", "200 Terrassements")]
