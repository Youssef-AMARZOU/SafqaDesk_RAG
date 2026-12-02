"""Generate a 100 % FICTIONAL demo DCE (RC, CPS, BPDE) for tests and demos.

No real tender, owner or company is represented. The BPDE contains planted
anomalies so the audit has something to find:
  - price 3: declared amount differs from Qté × PU (R1),
  - price 5: reinforced-concrete walls measured in m2 (R6 warning),
  - price 6: non-normalized unit "m.l" (R5),
  - declared Total HT is the sum of the (wrong) declared amounts (R2 alert).
"""

from __future__ import annotations

import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import fitz

HEADER = "DÉMO FICTIVE — AO N° 00/2026 — Poste de transformation MT/BT (projet fictif)"


def _page(pdf: fitz.Document, lines: list[str]) -> None:
    page = pdf.new_page(width=595, height=842)
    page.insert_text((40, 30), HEADER, fontsize=7, color=(0.4, 0.4, 0.4))
    y = 70
    for ln in lines:
        if ln == "":
            y += 10
            continue
        bold = ln.startswith(("ARTICLE", "Article", "CHAPITRE"))
        rect = fitz.Rect(50, y, 545, y + 60)
        rc = page.insert_textbox(rect, ln, fontsize=11 if bold else 10,
                                 fontname="hebo" if bold else "helv")
        used = 60 - rc if rc >= 0 else 60
        y += max(14, used) + 6


def make_rc(path: Path) -> None:
    pdf = fitz.open()
    _page(pdf, [
        "RÈGLEMENT DE LA CONSULTATION (RC) — DÉMONSTRATION",
        "",
        "Article 1 - Objet de la consultation",
        "La présente consultation a pour objet la fourniture et la pose d'un poste de transformation "
        "préfabriqué MT/BT de 630 kVA (projet fictif).",
        "Article 5 - Caution provisoire",
        "Le montant de la caution provisoire est fixé à cent vingt mille dirhams (120 000,00 DH).",
        "Article 8 - Qualifications exigées",
        "Les concurrents doivent justifier du certificat de qualification et classification, "
        "secteur B, qualification B3, classe 2 au minimum.",
    ])
    _page(pdf, [
        "Article 12 - Date et heure limites de dépôt des plis",
        "Les plis doivent être déposés au plus tard le 15 janvier 2026 à 10h00, "
        "par voie électronique sur le portail des marchés publics.",
        "Article 14 - Critères d'évaluation",
        "L'offre économiquement la plus avantageuse est retenue après élimination des offres "
        "techniquement non conformes.",
    ])
    pdf.save(path)


def make_cps(path: Path) -> None:
    pdf = fitz.open()
    _page(pdf, [
        "CAHIER DES PRESCRIPTIONS SPÉCIALES (CPS) — DÉMONSTRATION",
        "",
        "Article 3 - Délai d'exécution",
        "Le délai d'exécution est fixé à six (6) mois à compter de la date de l'ordre de service.",
        "Article 7 - Retenue de garantie",
        "Une retenue de garantie de dix pour cent (10 %) est prélevée sur chaque décompte, "
        "plafonnée à sept pour cent (7 %) du montant initial du marché.",
        "Article 9 - Pénalités de retard",
        "Une pénalité de un pour mille (1/1000) du montant du marché est appliquée par jour calendaire de retard.",
    ])
    _page(pdf, [
        "Article 14.2 - Poste préfabriqué et transformateur",
        "Le transformateur est de type à cuve hermétique à remplissage intégral, puissance 630 kVA. "
        "Les pertes totales du transformateur doivent être inférieures ou égales à 6500 W.",
        "Article 14.3 - Cellules MT",
        "Les cellules moyenne tension sont de type modulaire sous enveloppe métallique, isolement SF6.",
        "Article 15 - Génie civil",
        "Le béton de propreté est dosé à 150 kg/m3 ; le béton armé des fondations est dosé à 350 kg/m3.",
    ])
    pdf.save(path)


BPDE_ROWS = [
    # num, designation, unit, qty, pu, declared amount (None = computed correctly)
    ("1", "Terrassement en pleine masse", "m3", "45,000", "60,00", None),
    ("2", "Béton de propreté dosé à 150 kg/m3", "m3", "3,500", "900,00", None),
    ("3", "Béton armé pour fondations dosé à 350 kg/m3", "m3", "12,000", "1 450,00", "17 900,00"),
    ("4", "Aciers pour béton armé HA FeE500", "kg", "960,000", "14,50", None),
    ("5", "Béton armé pour voiles du local technique", "m2", "18,000", "320,00", None),
    ("6", "Câble MT 3x1x150 mm² Alu", "m.l", "120,000", "380,00", None),
    ("7", "Poste préfabriqué MT/BT 630 kVA complet", "U", "1,000", "385 000,00", None),
]


def _d(s: str) -> Decimal:
    return Decimal(s.replace(" ", "").replace(",", "."))


def _fr(x: Decimal, nd: int = 2) -> str:
    q = x.quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)
    ent, _, dec = f"{q:.{nd}f}".partition(".")
    ent = f"{int(ent):,}".replace(",", " ")
    return f"{ent},{dec}"


def bpde_expected() -> dict:
    declared = []
    for num, des, u, q, pu, amt in BPDE_ROWS:
        declared.append(_d(amt) if amt else (_d(q) * _d(pu)).quantize(Decimal("0.01"), ROUND_HALF_UP))
    ht = sum(declared)
    tva = (ht * Decimal("0.20")).quantize(Decimal("0.01"), ROUND_HALF_UP)
    true_ht = sum((_d(q) * _d(pu)).quantize(Decimal("0.01"), ROUND_HALF_UP) for _, _, _, q, pu, _ in BPDE_ROWS)
    return {"declared": declared, "ht": ht, "tva": tva, "ttc": ht + tva, "true_ht": true_ht}


def make_bpde(path: Path) -> None:
    exp = bpde_expected()
    pdf = fitz.open()
    page = pdf.new_page(width=842, height=595)  # landscape
    page.insert_text((40, 30), HEADER, fontsize=7, color=(0.4, 0.4, 0.4))
    page.insert_text((40, 55), "BORDEREAU DES PRIX - DÉTAIL ESTIMATIF (BPDE) — DÉMONSTRATION",
                     fontsize=12, fontname="hebo")
    cols = [40, 90, 420, 480, 560, 670, 800]
    heads = ["N° prix", "Désignation des ouvrages", "Unité", "Quantité", "Prix unitaire HT", "Prix total HT"]
    rows = [heads]
    for (num, des, u, q, pu, _), amt in zip(BPDE_ROWS, exp["declared"]):
        rows.append([num, des, u, q, pu, _fr(amt)])
    rows.append(["", "TOTAL HT", "", "", "", _fr(exp["ht"])])
    rows.append(["", "TVA 20 %", "", "", "", _fr(exp["tva"])])
    rows.append(["", "TOTAL TTC", "", "", "", _fr(exp["ttc"])])
    y0, h = 75, 26
    ys = [y0 + i * h for i in range(len(rows) + 1)]
    shape = page.new_shape()
    for y in ys:
        shape.draw_line((cols[0], y), (cols[-1], y))
    for x in cols:
        shape.draw_line((x, ys[0]), (x, ys[-1]))
    shape.finish(color=(0, 0, 0), width=0.6)
    shape.commit()
    for r, row in enumerate(rows):
        for c, txt in enumerate(row):
            rect = fitz.Rect(cols[c] + 3, ys[r] + 7, cols[c + 1] - 3, ys[r + 1])
            align = fitz.TEXT_ALIGN_RIGHT if c >= 3 else fitz.TEXT_ALIGN_LEFT
            page.insert_textbox(rect, txt, fontsize=8.5, fontname="hebo" if r == 0 else "helv", align=align)
    pdf.save(path)


MULTI_HEADS = ["N° prix", "Désignation des ouvrages", "Unité", "Quantité", "Prix unitaire HT", "Prix total HT"]
MULTI_ROWS = [
    # num, designation, unit, qty, pu  (all amounts computed correctly)
    ("1.1", "Décapage de terre végétale", "m2", "800,000", "12,00"),
    ("1.2", "Fouilles en rigoles", "m3", "95,000", "75,00"),
    ("1.3", "Béton armé pour semelles", "m3", "22,000", "1 500,00"),
    ("1.4", "Aciers HA pour semelles", "kg", "1 980,000", "15,00"),
    ("1.5", "Maçonnerie d'agglos de 20 cm", "m2", "310,000", "140,00"),
    ("2.1", "Enduit au mortier de ciment", "m2", "620,000", "45,00"),
    ("2.2", "Peinture vinylique deux couches", "m2", "620,000", "28,00"),
]


def _amount(q: str, pu: str) -> Decimal:
    return (_d(q) * _d(pu)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def multipage_expected() -> dict:
    lot1 = sum(_amount(q, pu) for n, _, _, q, pu in MULTI_ROWS if n.startswith("1."))
    ht = sum(_amount(q, pu) for _, _, _, q, pu in MULTI_ROWS)
    tva = (ht * Decimal("0.20")).quantize(Decimal("0.01"), ROUND_HALF_UP)
    page1 = sum(_amount(q, pu) for _, _, _, q, pu in MULTI_ROWS[:3])
    return {"lot1": lot1, "page1": page1, "ht": ht, "tva": tva, "ttc": ht + tva}


def _draw_table(page, rows, y0, ruled=True, h=24):
    cols = [40, 90, 420, 480, 560, 670, 800]
    ys = [y0 + i * h for i in range(len(rows) + 1)]
    if ruled:
        shape = page.new_shape()
        for y in ys:
            shape.draw_line((cols[0], y), (cols[-1], y))
        for x in cols:
            shape.draw_line((x, ys[0]), (x, ys[-1]))
        shape.finish(color=(0, 0, 0), width=0.6)
        shape.commit()
    for r, row in enumerate(rows):
        for c, txt in enumerate(row):
            rect = fitz.Rect(cols[c] + 3, ys[r] + 7, cols[c + 1] - 3, ys[r + 1])
            align = fitz.TEXT_ALIGN_RIGHT if c >= 3 else fitz.TEXT_ALIGN_LEFT
            page.insert_textbox(rect, txt, fontsize=8.5, fontname="hebo" if r == 0 else "helv", align=align)


def make_bpde_multipage(path: Path, ruled: bool = True) -> None:
    """Two-page bordereau: lot headings, carry-forward rows, a lot sub-total and a
    header repeated on page 2. Amounts are all correct: the audit must find nothing."""
    exp = multipage_expected()
    line = lambda r: [r[0], r[1], r[2], r[3], r[4], _fr(_amount(r[3], r[4]))]  # noqa: E731
    pdf = fitz.open()
    p1 = pdf.new_page(width=842, height=595)
    p1.insert_text((40, 30), HEADER, fontsize=7, color=(0.4, 0.4, 0.4))
    p1.insert_text((40, 55), "BORDEREAU DES PRIX - DÉTAIL ESTIMATIF — DÉMONSTRATION MULTI-PAGES",
                   fontsize=12, fontname="hebo")
    rows1 = [MULTI_HEADS, ["", "LOT 1 : GROS OEUVRE", "", "", "", ""]]
    rows1 += [line(r) for r in MULTI_ROWS[:3]]
    rows1.append(["", "À reporter", "", "", "", _fr(exp["page1"])])
    _draw_table(p1, rows1, 75, ruled)
    p2 = pdf.new_page(width=842, height=595)
    p2.insert_text((40, 30), HEADER, fontsize=7, color=(0.4, 0.4, 0.4))
    rows2 = [MULTI_HEADS, ["", "Report", "", "", "", _fr(exp["page1"])]]
    rows2 += [line(r) for r in MULTI_ROWS[3:5]]
    rows2.append(["", "Sous-total LOT 1 HT", "", "", "", _fr(exp["lot1"])])
    rows2.append(["", "LOT 2 : REVÊTEMENTS", "", "", "", ""])
    rows2 += [line(r) for r in MULTI_ROWS[5:]]
    rows2 += [["", "TOTAL HT", "", "", "", _fr(exp["ht"])],
              ["", "TVA 20 %", "", "", "", _fr(exp["tva"])],
              ["", "TOTAL TTC", "", "", "", _fr(exp["ttc"])]]
    _draw_table(p2, rows2, 50, ruled)
    pdf.save(path)


def make_scanned(path: Path) -> None:
    """A page with no text layer (simulates a scanned annex)."""
    pdf = fitz.open()
    page = pdf.new_page(width=595, height=842)
    shape = page.new_shape()
    shape.draw_rect(fitz.Rect(100, 100, 495, 300))
    shape.finish(color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    shape.commit()
    pdf.save(path)


def make_all(out: Path) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "RC": out / "RC_demo_fictif.pdf",
        "CPS": out / "CPS_demo_fictif.pdf",
        "BPDE": out / "BPDE_demo_fictif.pdf",
        "SCAN": out / "Annexe_scannee_demo.pdf",
    }
    make_rc(files["RC"]); make_cps(files["CPS"]); make_bpde(files["BPDE"]); make_scanned(files["SCAN"])
    return files


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "demo_dce"
    for k, p in make_all(target).items():
        print(f"{k}: {p}")
