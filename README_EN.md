# SafqaDesk

![platform](https://img.shields.io/badge/platform-Windows-0F172A)
![tests](https://img.shields.io/badge/tests-108-16A34A)
![languages](https://img.shields.io/badge/languages-6%20UN-2563EB)
![search](https://img.shields.io/badge/RAG-100%25%20local-7C3AED)

> **One question about your tender → the answer, the page, the article, the highlighted passage.**

**SafqaDesk** opens the PDFs of a tender (specifications, rules of consultation,
priced bill of quantities, annexes), indexes them on your machine, and answers
questions **with the exact citation**: document, page, article — the viewer
opens on the right page with the passage highlighted in yellow. The bill of
quantities is audited line by line by eight deterministic rules. By default,
**no AI model, no Internet: nothing leaves your PC.**

**[▶ Watch the demo — 2 min 35](docs/demo_safqadesk_complete.mp4)**
· [Français](README.md)
· [Technical guide for developers](README_DEV.md)

*Windows MVP, interface in Arabic, Chinese, English, French, Russian and
Spanish. Looking for testers in Morocco. By Youssef AMARZOU.*

---

## Contents

1. [The problem](#1-the-problem)
2. [Screenshots](#2-screenshots)
3. [What SafqaDesk does](#3-what-safqadesk-does)
4. [Comparison](#4-comparison)
5. [Do your documents go anywhere?](#5-do-your-documents-go-anywhere)
6. [Installation](#6-installation)
7. [How to name your files](#7-how-to-name-your-files)
8. [Known limitations](#8-known-limitations)
9. [Architecture at a glance](#9-architecture-at-a-glance)
10. [Get involved](#10-get-involved)

---

## 1. The problem

A building tender easily runs to 400–500 pages: specifications, rules,
priced bill of quantities, annexes. Two questions keep coming back:

- *“What concrete strength is required for the walls of tower B?”*
  → hunting for the article, sometimes twenty minutes, sometimes twice.
- *“Is the declared HT total correct?”*
  → recalculating by hand, line by line, with the risk of missing one.

SafqaDesk answers both. The first answer cites the document, the page and the
article, and shows the passage. The second is a full arithmetic audit,
exported to Excel with live formulas.

## 2. Screenshots

**A tender loaded** — DCE pieces on the left, PDF in the middle, questions on the right.

![Tender loaded](docs/1_dossier_charge.png)

**One question, one cited answer** — each source gives document, page and
article; clicking opens the page with the passage highlighted.

![Question and cited answer](docs/2_question_reponse_citee.png)

**BPDE audit** — lines recomputed, status per line, findings R1 to R8.

![BPDE audit](docs/3_audit_bpde.png)

**Dark blue theme** — three themes, remembered in the browser.

![Dark blue theme](docs/4_theme_bleu_nuit.png)

**Arabic interface** — same search, same citation, right to left.

![Arabic dark interface](docs/5_interface_arabe_sombre.png)

**AI mode on a 436-page specification** — the model answers, the sources stay visible.

![AI mode, 436-page CPS](docs/8_rag_llm_cps_436p_FR.png)

## 3. What SafqaDesk does

### 3.1 Questions with citations

| What happens | Detail |
|---|---|
| Search | BM25 over keywords, French-aware (accents stripped, plurals and endings reduced, stopwords removed). No network call. |
| Default answer | **Extractive mode**: the retrieved passages *are* the answer, numbered, each with document, page, article and score. No AI model required. |
| Answer with an AI model | Optional. The model sees only the question and the numbered passages — never the whole document. Temperature 0, brief answer, every claim must carry its `[n]`. |
| Citation control | Non-existent number, page unknown to the answer, answer with no citation at all, model saying “not found” while passages were retrieved: each case raises a visible warning. |
| No answer | “NON TROUVÉ DANS LES DOCUMENTS DU PROJET” — the exact wording, never an invention. |
| Question in English or Arabic | The model rewrites it into 10–15 French keywords (only the question is sent) and the search runs again. Measured on a 436-page specification with `qwen2.5:3b`: English hit@5 **7 → 19/20**, Arabic **1 → 16/20**. |
| Whole tender in context (CAG) | Checkbox: the whole tender, page by page, shares the model's context after the fixed instructions — prompt-caching providers do not re-read it per question. If the tender does not fit, automatic fallback to passages only. |

### 3.2 BPDE audit

pdfplumber extraction (ruled tables, or column reconstruction from word
positions for unruled tables), then eight deterministic rules in `Decimal` —
no model involved.

| Rule | Check | Level |
|---|---|---|
| R1 | Quantity × unit price = declared amount (tolerance 0.01) | ALERT |
| R2 | Sum of lines = declared HT total | ALERT |
| R3 | Declared VAT = HT × rate | ALERT |
| R4 | Declared TTC = HT + VAT | ALERT |
| R5 | Unit normalized (m3, m2, ml, kg, T, U, F…) | ALERT / CAUTION |
| R6 | Trade coherence: steel → kg/T, concrete → m3, paint/tiles → m2 | CAUTION |
| R7 | Duplicate price number | ALERT |
| R8 | Missing or negative quantity | ALERT |

Details that matter on a real bill of quantities:

- **Multi-page**: repeated header re-maps the columns, “À reporter” / “Report”
  rows skipped, subtotals kept apart, lot headings reused as the section of the
  lines below, a designation wrapped over two lines re-attached to its line.
- **Unruled tables**: columns placed under the detected headers, numbers
  right-aligned under their column, thousands separated by a space reassembled
  (`1` + `980,000` → `1 980,000`).
- **Blank bill of quantities**: a line without a price is “À CHIFFRER”, not an error.
- **Totals recomputed** only when every line is priced — one wrong line
  produces one R1 and one R2 alert, not a cascade.
- **Excel export** (`bpde.xlsx`): live formulas `=ROUND(qty*price,2)`, sums,
  VAT, a “declared” column beside “recomputed”, colour-coded status per line,
  a separate sheet of findings.

### 3.3 The AI model is your choice

| Provider | Address | Key | Cost | Note |
|---|---|---|---|---|
| **Ollama** (default) | `localhost:11434` | No | Free | The model runs on this PC; nothing leaves it. Hugging Face models: `ollama pull hf.co/<user>/<repo>` (GGUF). |
| Hugging Face | `router.huggingface.co/v1` | Yes | Free accounts get no monthly credits | To stay free, use Ollama + GGUF. |
| OpenRouter | `openrouter.ai/api/v1` | Yes | `:free` models | 50 requests/day total; free providers may keep your prompts. |
| OpenCode | `opencode.ai/inference/openai/v1` | Yes | Paid from SafqaDesk | Its free models are reserved for its own client. |
| Any OpenAI-compatible | your choice | Yes | — | Any address accepting `/chat/completions` over `https`. |

- **“List models”** reads the service's `/models`; **“Test”** sends one 8-token
  request with no document text at all.
- The key is encrypted with **Windows DPAPI** (current user only) and is never
  returned by the API.
- An external service requires `https` and a ticked consent box.
- Overrides: `SAFQA_LLM_BASE_URL` / `SAFQA_LLM_MODEL` / `SAFQA_LLM_API_KEY`
  take precedence over the panel (scripts, tests).

### 3.4 Six languages and themes

| Language | Note |
|---|---|
| العربية | Right-to-left interface, Al Jazeera / Dubai fonts |
| 中文 | — |
| English | — |
| French | Default language of server texts |
| Русский | — |
| Español | — |

The server keeps French texts and sends **codes** (`answer_code`,
`warning_code`, findings `code` + `params`) that `static/i18n.js` translates in
the browser. Three themes (light, dark, blue) applied before first paint and
stored in `localStorage`.

### 3.5 Reading scans (optional)

A scanned annex has no text layer: SafqaDesk says so (“6 pp. scanned — not
read”) instead of pretending. If you want, the **LandingAI ADE** cloud reader
can take over:

- explicit consent + your own key (DPAPI), US or EU region;
- the whole PDF sent in parts of 100 pages, **1,000 pages maximum**;
- 3 credits per page (counter shown), normalized boxes converted to PDF
  points, HTML tables turned into `a | b | c` rows;
- **the BPDE is refused before any call** — prices never leave;
- an error (bad key, out of credits, limit, network) leaves the old passages
  untouched.

### 3.6 Robustness on large PDFs

- Pages are read in a **child process**: if PyMuPDF segfaults or hangs on a
  page (over 60 s), only the child dies. The page is re-read with pdfplumber,
  or listed as unread — nothing is silently skipped.
  (Found with a 207-page building guide that killed the whole server.)
- Almost-empty pages get a second pdfplumber pass before being called a scan
  (PyMuPDF 2.2, as bundled in the exe, returns nothing for some text pages).
- **Index kept between questions**: rebuilding the BM25 index of a 400-page
  specification takes ~380 ms; the in-memory index brings a question down to
  **~10 ms**.

## 4. Comparison

| | **SafqaDesk** | Online AI service | Manual review |
|---|---|---|---|
| Where your documents go | Nothing leaves the PC in local mode | Sent to the service provider | Nothing moves, nothing answers either |
| Cited answer | Page + article + highlighted passage, citations checked | Often no verifiable source | Hunting by hand |
| BPDE audit | 8 rules, Excel export with formulas | No | Recalculating by hand |
| Bill-of-quantities prices | **Never** sent to an external model | Depends on the service | — |
| Works offline | Yes (local mode, the default) | No | Yes |
| Large tenders (400+ pp.) | Local index, ~10 ms per question after indexing | Context limits | Reading everything |
| Running cost | No subscription: it runs on your PC | Subscription or quota | Quantity surveyor hours |
| Interface languages | 6 UN languages incl. right-to-left Arabic | Varies | — |

## 5. Do your documents go anywhere?

| Action | Local mode (default) | Ollama | External service (consent required) | LandingAI |
|---|---|---|---|---|
| Question + RC/CPS passages | No | No | Yes | — |
| Whole tender (CAG) | No | No | Yes (BPDE excluded) | — |
| BPDE passages (prices) | **Never** | **Never** | **Never** | **Never** (server-side refusal) |
| Your API key | — | — | DPAPI-encrypted, never returned | DPAPI-encrypted |
| The full PDF | No | No | No | Yes, in parts of 100 pp. |

## 6. Installation

### Option A — Windows installer

Download `SafqaDesk-Setup-0.1.0.exe` (see *Releases*) and run it. Per-user
install, **no admin rights**. The wizard ships in the six languages; the
language you pick becomes the app's default. Folders in
`%USERPROFILE%\SafqaDesk_Dossiers` survive uninstall. The installer is not
signed, so SmartScreen will warn.

### Option B — from source

```
pip install -r requirements.txt
run.bat                                # or: python -m safqadesk.server
```

The server opens at `http://127.0.0.1:8765/` (pass `--port` to change).

### Verify

```
python samples/make_samples.py         # fictional demo DCE in samples/demo_dce/
python -m pytest -q                    # 108 tests
python -m safqadesk.evaluate <tender> samples/golden_demo.jsonl   # hit@1, hit@k, MRR
```

### Build the installer

```
packaging\build_installer.bat
```

Requires Inno Setup 6.5+ (`%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`).
The script creates a clean venv, bundles the app with PyInstaller, then
produces `build\installer\SafqaDesk-Setup-0.1.0.exe`.

## 7. How to name your files

The document type is guessed from the file name:

| File name | Recognized piece |
|---|---|
| `RC…` / `Règlement…` | Rules of consultation |
| `CPS…` / `CCTP…` / `Cahier…` | Technical specifications |
| `BPDE…` / `Bordereau…` / `DQE…` | Priced bill of quantities |
| anything else | Other (still indexed) |

## 8. Known limitations

An honest MVP: no local OCR (scanned pages are listed, not read — see §3.5 for
LandingAI), no Word/Excel input, no Arabic-specific processing beyond display,
no knowledge graph, no supplier datasheets, no code signing.

## 9. Architecture at a glance

![Architecture](docs/architecture_safqadesk_EN.png)

| Path | Role |
|---|---|
| `safqadesk/ingest.py` | PDF → page chunks with bboxes and article labels; page rendering with highlight |
| `safqadesk/search.py` | BM25 + French normalization |
| `safqadesk/answer.py` | Extractive answer or optional LLM synthesis with citation check |
| `safqadesk/bpde.py` | BPDE extraction, audit rules, xlsx export |
| `safqadesk/store.py` | Tender folders under `SAFQA_HOME` |
| `safqadesk/server.py` | FastAPI on 127.0.0.1 + static UI |
| `safqadesk/settings.py` | Model settings store (key encrypted with DPAPI) |
| `safqadesk/ade.py` | Optional LandingAI cloud reader |
| `safqadesk/evaluate.py` | Golden-set retrieval metrics |
| `safqadesk/static/` | UI (HTML/CSS/JS, no build step); `i18n.js` holds the six languages |
| `packaging/` | Launcher, icon, Inno Setup script, wizard texts |
| `samples/` | Fictional demo DCE generator + golden QA file |
| `tests/` | pytest suite (108 tests) |

Implementation detail for developers: **[README_DEV.md](README_DEV.md)**.

## 10. Get involved

SafqaDesk is in testing. To try it, report a bug or suggest a feature, open an
**[issue](https://github.com/Youssef-AMARZOU/SafqaDesk_RAG/issues)**. The most
useful feedback comes from real tenders: multi-page files, unruled bills of
quantities, scanned annexes.

Release history: [CHANGELOG.md](CHANGELOG.md).
