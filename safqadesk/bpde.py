"""BPDE (Bordereau des Prix - Détail Estimatif): extraction and deterministic audit.

Every figure is computed with Decimal in code; no language model is involved.
A blank DCE bordereau (no unit prices yet) is normal: lines are marked
"À CHIFFRER", not as errors.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from .search import normalize

TOL = Decimal("0.01")
DEFAULT_TVA = Decimal("20")

UNITS = {
    "m3": "m3", "m³": "m3", "m2": "m2", "m²": "m2", "ml": "ml", "m": "m",
    "kg": "kg", "t": "T", "u": "U", "f": "F", "ft": "F", "forfait": "F",
    "ens": "Ens", "ensemble": "Ens", "l": "L", "nbre": "U", "nb": "U",
    # [2026-12-06] forfait / pièce abbreviations seen in public DQEs
    "ff": "F", "fft": "F", "pce": "U", "pces": "U", "pc": "U", "pcs": "U", "piece": "U", "pieces": "U",
}

# (keywords in designation, expected units, exclusions) — trade coherence, warnings only
COHERENCE_RULES = [
    (("acier", "armature", "ferraillage"), {"kg", "T"}, ("treillis",)),
    (("beton",), {"m3"}, ("coffrage", "dallage", "chape", "prefabrique", "regard", "poste",
                          "bordure", "pave", "tuyau", "buse", "poteau electrique")),
    (("peinture", "enduit", "carrelage", "revetement", "etancheite"), {"m2", "ml"}, ()),
]

HEADER_KEYS = {
    "num": ("n° prix", "n°prix", "prix n", "n°", "no", "numero", "art"),
    "designation": ("designation", "nature des", "libelle", "description"),
    "unit": ("unite", "u.", "u"),
    "qty": ("quantite", "qte", "qté"),
    "pu": ("prix unitaire", "p.u", "pu"),
    "total": ("montant", "prix total", "total"),
}

TOTAL_ROW_RE = re.compile(r"total\s*(general\s*)?(h\.?t|hors)|^\s*tva|t\.?t\.?c|total\s*general")
# Carry-forward rows of a multi-page bordereau: not price lines, not totals.
CARRY_RE = re.compile(r"^\s*(a\s+reporter|report\b|reporte\b|total\s+(de\s+la\s+)?page|total\s+a\s+reporter)")
SUBTOTAL_RE = re.compile(r"sous[\s-]*total")
HEADING_RE = re.compile(r"^\s*(lot|sous[\s-]*lot|chapitre|titre|partie|section)\b|^\s*[ivx]+\s*[-.:)]\s")
NUM_FRAGMENT_RE = re.compile(r"^-?\d{1,3}([ .]\d{3})*([.,]\d+)?$")


def parse_num(raw) -> Decimal | None:
    """Parse '1 234,56', '1.234,56', '1234.5'. A single '.' is read as a decimal point."""
    if raw is None:
        return None
    s = str(raw).strip().replace(" ", " ").replace(" ", " ")
    s = re.sub(r"(dhs?|mad|dh)\.?$", "", s, flags=re.I).strip()
    s = s.replace(" ", "")
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".") if s.count(",") == 1 else s.replace(",", "")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def money(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _map_header(row: list) -> dict | None:
    cells = [normalize(str(c or "")).replace("\n", " ").strip() for c in row]
    mapping: dict[str, int] = {}
    for i, c in enumerate(cells):
        if not c:
            continue
        for key in ("designation", "qty", "pu", "total", "unit", "num"):
            if key in mapping:
                continue
            words = HEADER_KEYS[key]
            if key == "unit":
                hit = c.startswith("unite") or c in ("u", "u.")
            elif key == "num":
                hit = c.startswith(("n°", "no", "num", "prix n", "art")) and "unitaire" not in c
            elif key == "pu":
                hit = ("unitaire" in c and "lettre" not in c) or c in ("pu", "p.u", "p.u.")
            elif key == "total":
                hit = ("montant" in c or c.startswith("prix total") or c == "total") and "unitaire" not in c
            else:
                hit = any(w in c for w in words)
            if hit:
                mapping[key] = i
                break
    if {"designation", "qty"} <= mapping.keys():
        return mapping
    return None


def _text_lines(page) -> list[list[dict]]:
    """Words of a page grouped into visual lines, left to right."""
    words = sorted(page.extract_words(x_tolerance=1.5, y_tolerance=2),
                   key=lambda w: (w["top"], w["x0"]))
    lines: list[list[dict]] = []
    for w in words:
        if lines and abs(w["top"] - lines[-1][0]["top"]) <= 3:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(ln, key=lambda w: w["x0"]) for ln in lines]


def _phrases(line: list[dict], gap: float) -> list[dict]:
    """Merge words closer than `gap` points into phrases with their x span."""
    out: list[dict] = []
    for w in line:
        if out and w["x0"] - out[-1]["x1"] <= gap:
            out[-1] = {"text": out[-1]["text"] + " " + w["text"], "x0": out[-1]["x0"], "x1": w["x1"]}
        else:
            out.append({"text": w["text"], "x0": w["x0"], "x1": w["x1"]})
    return out


def _merge_number_fragments(phrases: list[dict]) -> list[dict]:
    """'1' + '980,000' printed with a thousands space → one phrase '1 980,000'."""
    out: list[dict] = []
    for p in phrases:
        if (out and re.fullmatch(r"-?\d{1,3}( \d{3})*", out[-1]["text"])
                and re.fullmatch(r"\d{3}([.,]\d+)?", p["text"]) and p["x0"] - out[-1]["x1"] <= 6):
            out[-1] = {"text": out[-1]["text"] + " " + p["text"], "x0": out[-1]["x0"], "x1": p["x1"]}
        else:
            out.append(p)
    return out


def _word_rows(page) -> list[list[str]]:
    """Rows of an unruled table, columns placed under the detected header.

    The header line fixes one column per header phrase. The designation column
    keeps everything from its header up to the next header; text left of it goes
    to the column before it (N° prix). Any other phrase goes to the header it
    overlaps most (numbers sit right-aligned under their header), else the nearest.
    """
    rows: list[list[str]] = []
    cols: list[dict] | None = None
    di = 0
    desig_end = float("inf")
    for line in _text_lines(page):
        phrases = _phrases(line, gap=4)
        m = _map_header([p["text"] for p in phrases])
        if m:
            cols, di = phrases, m["designation"]
            desig_end = cols[di + 1]["x0"] - 2 if di + 1 < len(cols) else float("inf")
            rows.append([c["text"] for c in cols])
            continue
        if cols is None:
            continue
        cells = [""] * len(cols)
        right = [i for i in range(di + 1, len(cols))]
        for p in _merge_number_fragments(phrases):
            if p["x0"] < desig_end:
                idx = di if p["x0"] >= cols[di]["x0"] - 2 or di == 0 else di - 1
            elif right:
                def overlap(i):
                    return min(p["x1"], cols[i]["x1"]) - max(p["x0"], cols[i]["x0"])
                idx = max(right, key=overlap)
                if overlap(idx) <= 0:
                    mid = (p["x0"] + p["x1"]) / 2
                    idx = min(right, key=lambda i: abs(mid - (cols[i]["x0"] + cols[i]["x1"]) / 2))
            else:
                continue
            cells[idx] = (cells[idx] + " " + p["text"]).strip()
        rows.append(cells)
    return rows


def _is_heading(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    upper = sum(c.isupper() for c in letters) / len(letters) if letters else 0
    return upper > 0.6 or bool(HEADING_RE.search(normalize(text)))


def _page_rows(page) -> list[list]:
    """Rows from ruled tables; falls back to word positions when no ruling exists."""
    rows = [row for table in page.extract_tables() for row in table]
    if not rows:
        rows = _word_rows(page)
    return rows


def extract_bpde(pdf_path: Path, doc_name: str | None = None) -> dict:
    """Extract BPDE lines and declared totals, across pages, ruled or not.

    Repeated headers re-map the columns; "À reporter" / "Report" rows are skipped;
    "Sous-total" rows are kept apart in declared["subtotals"]; lot headings become
    the `section` of the following lines; a row with only designation text that is
    not a heading continues the previous line's designation.
    """
    doc_name = doc_name or pdf_path.name
    lines: list[dict] = []
    declared: dict = {}
    mapping = None
    section = ""
    with pdfplumber.open(pdf_path) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            for row in _page_rows(page):
                if not row or all(c in (None, "") for c in row):
                    continue
                m = _map_header(row)
                if m:
                    mapping = m
                    continue
                if mapping is None or len(row) <= max(mapping.values()):
                    continue
                joined = normalize(" ".join(str(c or "") for c in row))
                get = lambda k: row[mapping[k]] if k in mapping else None  # noqa: E731
                designation = " ".join(str(get("designation") or "").split())
                dnorm = normalize(designation)

                def row_value():
                    value = parse_num(get("total")) if "total" in mapping else None
                    if value is None:
                        nums = [parse_num(c) for c in row]
                        nums = [n for n in nums if n is not None]
                        value = nums[-1] if nums else None
                    return value

                if CARRY_RE.search(dnorm or joined):
                    continue
                if SUBTOTAL_RE.search(joined):
                    declared.setdefault("subtotals", []).append(row_value())
                    continue
                if TOTAL_ROW_RE.search(joined):
                    value = row_value()
                    if re.search(r"^\s*tva|\btva\b", joined):
                        rate = re.search(r"(\d+(?:[.,]\d+)?)\s*%", joined)
                        if rate:
                            declared["tva_rate"] = parse_num(rate.group(1))
                        declared["tva"] = value
                    elif "ttc" in joined.replace(".", ""):
                        declared["ttc"] = value
                    else:
                        declared["ht"] = value
                    continue
                num = str(get("num") or "").strip()
                others = [get(k) for k in ("unit", "qty", "pu", "total") if k in mapping]
                if not designation:
                    # [2026-12-08] merged cells can shift a section row off the Num. /
                    # Désignation columns ("['', '100', '', '', 'Généralités', ...]"):
                    # a short "number + title" row with no unit or quantity is a heading
                    texts = [" ".join(str(c).split()) for c in row if str(c or "").strip()]
                    title = " ".join(texts)
                    if (not num and all(str(o or "").strip() == "" for o in others)
                            and len(texts) >= 2 and len(title) <= 100
                            and (re.match(r"^\d+(?:\.\d+)*$", texts[0]) or _is_heading(title))):
                        section = title
                    continue
                if all(str(o or "").strip() == "" for o in others):
                    # [2026-12-06] a numbered row with no unit or quantity ("100 Généralités")
                    # is a section heading, not a price line
                    if num or _is_heading(designation) or not lines:
                        section = f"{num} {designation}".strip()
                    else:
                        lines[-1]["designation"] += " " + designation
                    continue
                lines.append({
                    "num": num,
                    "designation": designation,
                    "unit_raw": str(get("unit") or "").strip(),
                    "qty": parse_num(get("qty")),
                    "pu": parse_num(get("pu")),
                    "total": parse_num(get("total")),
                    "section": section,
                    "page": pno,
                    "doc": doc_name,
                })
    return {"doc": doc_name, "lines": lines, "declared": declared}


def audit(extracted: dict, tva_rate: Decimal | None = None) -> dict:
    """Run the deterministic audit. Returns lines with status + findings + totals."""
    findings: list[dict] = []
    rate = extracted["declared"].get("tva_rate") or tva_rate or DEFAULT_TVA

    def find(level, rule, msg, line=None, code=None, **params):
        # "message" stays French (xlsx export); "code" + "params" let the UI translate it.
        findings.append({"level": level, "rule": rule, "message": msg, "code": code, "params": params,
                         "num": line["num"] if line else None,
                         "page": line["page"] if line else None})

    seen: dict[str, int] = {}
    computed_ht = Decimal("0")
    priced = 0
    out_lines = []
    for ln in extracted["lines"]:
        status = "OK"
        unit_key = normalize(ln["unit_raw"]).replace(" ", "").rstrip(".")
        unit = UNITS.get(unit_key) or UNITS.get(ln["unit_raw"].strip().lower())
        if not ln["unit_raw"]:
            find("ALERTE", "R5-UNITE", "Unité manquante", ln, "unit_missing"); status = "ALERTE"
        elif unit is None:
            find("VIGILANCE", "R5-UNITE", f"Unité non normalisée « {ln['unit_raw']} »", ln, "unit_unknown",
                 unit=ln["unit_raw"])
            status = "VIGILANCE"
        else:
            d = normalize(ln["designation"])
            for keys, expected, excl in COHERENCE_RULES:
                if not any(k in d for k in keys):
                    continue
                # the first trade keyword found decides (e.g. "aciers pour béton" is steel)
                if not any(x in d for x in excl) and unit not in expected:
                    find("VIGILANCE", "R6-COHERENCE",
                         f"Unité {unit} inhabituelle pour « {ln['designation'][:60]} » (attendu : {', '.join(sorted(expected))})", ln,
                         "unit_unusual", unit=unit, designation=ln["designation"][:60],
                         expected=", ".join(sorted(expected)))
                    status = "VIGILANCE" if status == "OK" else status
                break
        if ln["num"]:
            if ln["num"] in seen:
                find("ALERTE", "R7-DOUBLON", f"N° de prix {ln['num']} en double", ln, "dup_num", num=ln["num"]); status = "ALERTE"
            seen[ln["num"]] = 1
        if ln["qty"] is None:
            find("ALERTE", "R8-QUANTITE", "Quantité manquante ou illisible", ln, "qty_missing"); status = "ALERTE"
        elif ln["qty"] < 0:
            find("ALERTE", "R8-QUANTITE", "Quantité négative", ln, "qty_negative"); status = "ALERTE"
        recomputed = None
        if ln["qty"] is not None and ln["pu"] is not None:
            priced += 1
            recomputed = money(ln["qty"] * ln["pu"])
            computed_ht += recomputed
            if ln["total"] is not None and abs(recomputed - ln["total"]) > TOL:
                find("ALERTE", "R1-HORIZONTAL",
                     f"Qté × PU = {recomputed} ≠ montant déclaré {ln['total']} (écart {recomputed - ln['total']})", ln,
                     "r1", recomputed=recomputed, declared=ln["total"], diff=recomputed - ln["total"])
                status = "ALERTE"
        elif ln["pu"] is None and status == "OK":
            status = "À CHIFFRER"
        out_lines.append({**ln, "unit": unit or ln["unit_raw"], "recomputed": recomputed, "status": status})

    dec = extracted["declared"]
    totals = {"tva_rate": rate, "ht": None, "tva": None, "ttc": None, "priced_lines": priced,
              "lines": len(out_lines)}
    if priced and priced == len(out_lines):
        ht = money(computed_ht)
        tva = money(ht * rate / 100)
        totals.update(ht=ht, tva=tva, ttc=ht + tva)
        # Each declared figure is checked against the figure it is derived from,
        # so one wrong line produces one R1 + one R2 alert, not a cascade.
        d_ht, d_tva, d_ttc = (dec.get(k) if isinstance(dec.get(k), Decimal) else None
                              for k in ("ht", "tva", "ttc"))
        if d_ht is not None and abs(d_ht - ht) > TOL:
            find("ALERTE", "R2-VERTICAL", f"Total HT déclaré {d_ht} ≠ somme recalculée des lignes {ht} (écart {d_ht - ht})",
                 None, "r2", declared=d_ht, computed=ht, diff=d_ht - ht)
        if d_tva is not None and d_ht is not None:
            exp_tva = money(d_ht * rate / 100)
            if abs(d_tva - exp_tva) > TOL:
                find("ALERTE", "R3-TVA", f"TVA déclarée {d_tva} ≠ {rate} % × HT déclaré = {exp_tva}",
                     None, "r3", declared=d_tva, rate=rate, expected=exp_tva)
        if d_ttc is not None and d_ht is not None and d_tva is not None and abs(d_ttc - (d_ht + d_tva)) > TOL:
            find("ALERTE", "R4-TTC", f"TTC déclaré {d_ttc} ≠ HT + TVA déclarés = {d_ht + d_tva}",
                 None, "r4", declared=d_ttc, expected=d_ht + d_tva)
    elif priced:
        find("VIGILANCE", "R2-VERTICAL",
             f"{len(out_lines) - priced} ligne(s) sans prix : totaux non recalculés",
             None, "unpriced", n=len(out_lines) - priced)
    if not out_lines:
        find("ALERTE", "EXTRACTION", "Aucune ligne de bordereau détectée (tableau non reconnu ou PDF scanné)",
             None, "no_lines")
    return {"doc": extracted["doc"], "lines": out_lines, "declared": dec, "totals": totals,
            "findings": findings}


def to_jsonable(obj):
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [to_jsonable(v) for v in obj]
    return obj


def export_xlsx(result: dict, out_path: Path) -> Path:
    """Write an .xlsx with live formulas, ready for the pricing department."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "BPDE"
    navy = PatternFill("solid", fgColor="0F172A")
    head = ["N° prix", "Désignation", "Unité", "Quantité", "PU HT", "Montant HT recalculé",
            "Montant HT déclaré", "Statut audit", "Source (page)"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = navy
        c.alignment = Alignment(vertical="center", wrap_text=True)
    fills = {"ALERTE": "FECACA", "VIGILANCE": "FDE68A", "OK": "D1FAE5", "À CHIFFRER": "E2E8F0"}
    first = 2
    for i, ln in enumerate(result["lines"], start=first):
        ws.append([ln["num"], ln["designation"], ln["unit"],
                   float(ln["qty"]) if ln["qty"] is not None else None,
                   float(ln["pu"]) if ln["pu"] is not None else None,
                   f"=IF(OR(D{i}=\"\",E{i}=\"\"),\"\",ROUND(D{i}*E{i},2))",
                   float(ln["total"]) if ln.get("total") is not None else None,
                   ln["status"], f"{ln['doc']} p.{ln['page']}"])
        ws.cell(i, 8).fill = PatternFill("solid", fgColor=fills.get(ln["status"], "FFFFFF"))
        ws.cell(i, 4).number_format = "#,##0.000"
        ws.cell(i, 5).number_format = "#,##0.00"
        ws.cell(i, 6).number_format = "#,##0.00"
        ws.cell(i, 7).number_format = "#,##0.00"
    last = first + len(result["lines"]) - 1
    r = last + 2
    rate = float(result["totals"]["tva_rate"])
    ws.cell(r, 5, "Total HT").font = Font(bold=True)
    ws.cell(r, 6, f"=SUM(F{first}:F{max(last, first)})")
    ws.cell(r + 1, 5, f"TVA {rate:g} %").font = Font(bold=True)
    ws.cell(r + 1, 6, f"=ROUND(F{r}*{rate / 100},2)")
    ws.cell(r + 2, 5, "Total TTC").font = Font(bold=True)
    ws.cell(r + 2, 6, f"=F{r}+F{r + 1}")
    for rr in (r, r + 1, r + 2):
        ws.cell(rr, 6).number_format = "#,##0.00"
    for col, w in zip("ABCDEFGHI", (9, 60, 8, 12, 13, 15, 15, 14, 18)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"

    wa = wb.create_sheet("Audit")
    wa.append(["Niveau", "Règle", "N° prix", "Page", "Constat"])
    for c in wa[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = navy
    for f in result["findings"]:
        wa.append([f["level"], f["rule"], f["num"], f["page"], f["message"]])
    if not result["findings"]:
        wa.append(["OK", "-", None, None, "Aucune anomalie détectée par les règles R1–R8"])
    for col, w in zip("ABCDE", (12, 16, 9, 7, 90)):
        wa.column_dimensions[col].width = w
    wb.save(out_path)
    return out_path
