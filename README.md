# SafqaDesk — MVP (local instructions)

[2026-11-30] — updated [2026-11-30]: six UN languages, Windows installer, AI model panel.
Updated [2026-12-01]: crash-safe PDF reading, search index kept between questions;
OpenRouter free models, questions in other languages rewritten into French keywords.
Updated [2026-12-01]: whole tender in the model's context (CAG) next to the passages (RAG).

Project guide, context and changelog: `My Projects/SafqaDesk/README.md` in the
business workspace. This file only covers running the code.

## What it does

One tender (DCE) at a time, PDF only, everything local on 127.0.0.1:

- **Questions with citations** — keyword search (BM25, French-aware) over RC /
  CPS chunks; each source gives document, page and article, and the viewer opens
  that page with the passage highlighted. Optional AI synthesis through any
  OpenAI-compatible endpoint (e.g. Ollama); only the question and the retrieved
  passages are sent, and the answer's citations are checked. Tested with
  `qwen2.5:3b`: usable for drafting only, so any "non trouvé" answer is
  flagged for checking against the sources.
- **BPDE audit** — table extraction (pdfplumber) + deterministic rules in
  Decimal: R1 Qté × PU = montant, R2 Σ lignes = Total HT, R3 TVA, R4 TTC,
  R5 unit normalization, R6 trade coherence (béton/acier/revêtements),
  R7 duplicate price number, R8 missing/negative quantity. A blank bordereau
  is "À CHIFFRER", not an error. Multi-page tables (repeated header, "À
  reporter"/"Report", sous-totals, lot headings, wrapped designations) and
  unruled tables (read from word positions) are handled. Export `.xlsx` with
  live formulas and the declared amount beside the recalculated one.
- **Six UN languages** — interface in Arabic (right-to-left), Chinese,
  English, French, Russian and Spanish (selector in the header, saved in the
  browser). The server keeps French texts and sends codes (`code`/`params`
  on findings, `answer_code`/`warning_code` on answers) that
  `static/i18n.js` translates. The AI model is asked to answer in the
  interface language. Default language: `SAFQA_LANG`, else `lang.txt` next
  to the exe (written by the installer).
- **Hand-drawn look** [2026-11-30] — after "Imperfect Doodles" (MIT,
  github.com/072777/imperfect-doodles): same layout; light background as in
  the style's example (header and sidebar no longer navy); borders are
  one wobbly stroke (SVG filters in `index.html`), icons are drawn by hand,
  titles and labels use the Windows handwriting fonts Ink Free / Segoe
  Print. Body text, numbers and tables stay in Segoe UI. Arabic and Chinese
  keep their plain font (no handwriting font covers them).
- **Evaluation** — `python -m safqadesk.evaluate <tender_id> golden.jsonl`
  reports hit@1 / hit@k / MRR against expected (document, page) citations.
- **AI model panel** [2026-11-30] — header button "Modèle IA" (or click the
  mode badge). Providers: Ollama on this PC (default, nothing leaves the PC;
  Hugging Face GGUF models install as `ollama pull hf.co/<user>/<repo>`),
  Hugging Face router, OpenCode, or any OpenAI-compatible address. "List
  models" reads the service's `/models`; "Test" sends one 8-token request
  with no document text. Stored in `<SAFQA_HOME>/llm_settings.json`; the
  API key is encrypted with Windows DPAPI and never returned. An external
  service needs `https://`, a key and a ticked consent; even then BPDE
  passages (prices) are never sent: they are withheld from the prompt, and
  a BPDE-only question gets the passages without the model. Settings
  routes (`/api/llm*`) only accept calls from the app's own page (local
  Host + `X-SafqaDesk: 1` header). `SAFQA_LLM_BASE_URL` / `SAFQA_LLM_MODEL`
  / `SAFQA_LLM_API_KEY` still override the panel.
- **OpenRouter free models** [2026-12-01] — preset "OpenRouter — modèles
  gratuits" (`https://openrouter.ai/api/v1`, free key from openrouter.ai/keys).
  "List models" keeps only free models that write text only (`:free` or
  zero price; Lyria music models dropped); anonymous "stealth" models
  (`openrouter/<codename>` or "stealth"/"cloaked" in the description) are
  marked in the list. Limit 50 requests/day across free models; free and
  stealth providers may keep prompts, the panel says so.
- **Question rewriting** [2026-12-01] — when a model is set and the question
  is probably not French (interface language, non-Latin script, English or
  Spanish words) or found nothing, `answer.expand_query` asks the model for
  10-15 French keywords (only the question is sent) and the search runs
  again on question + keywords. The answer carries `expanded`, shown under
  the answer. A failed rewrite keeps the plain search.
- **LandingAI cloud reader (optional)** [2026-12-01] — `safqadesk/ade.py`. Off
  until the user saves their own key (DPAPI, `ade_settings.json`, never
  returned) with the consent box; US or EU endpoint. "Read with LandingAI"
  under a document posts the whole PDF to ADE Parse (`dpt-2-latest`), in parts
  of 100 pages (PyMuPDF split; max 1,000 pages), then replaces that
  document's passages: normalized boxes become PDF points, HTML tables become
  `a | b | c` rows, chunks over 1,800 characters are cut, article labels are
  kept. Pages with no text stay in `ocr_pages`; `reader: "ade"` and the
  credits used go in meta.json. The BPDE is refused before any call. Errors
  (401/403, 402, 429, 422, network) leave the old passages untouched.
- **Arabic font** [2026-12-01] — Al Jazeera first (used when installed; not
  bundled), then Dubai (ships with Windows), for text, titles and fields.
- **Themes** [2026-12-01] — Light / Dark / Dark blue in the header, kept in
  `localStorage` (`safqa.theme`) and applied before the first paint. Every
  colour in `style.css` is a variable; `[data-theme="dark"]` and
  `[data-theme="blue"]` override them. The hand-drawn hairlines are CSS masks
  filled with `--ink`. The PDF page stays white.
- **Remove a document** [2026-12-01] — × on each document card, after a
  confirmation: `DELETE /api/tenders/{tid}/docs/{doc}` (same-app header and
  local Host required) drops its passages, its entry and the copy in the
  tender folder; the user's original file is not touched. Long file names
  wrap on two lines, then end in "…" (full name on hover).
- **Whole tender in cache (CAG)** [2026-12-01] — panel checkbox + the model's
  context size (filled from OpenRouter's model list). `Tender.full_text()`
  joins every readable page with `=== doc — page N ===` markers (built once
  per index version). It goes in the system message after the fixed
  instructions, so the prefix is identical for every question (Ollama and
  caching providers reuse it); passages and question follow. Too large
  (estimate: characters / 3 + 3,000 reserved tokens > context): passages
  only, and `cag.reason = "too_big"`. External model: BPDE pages left out.
  Ollama is called on its own `/api/chat` with `num_ctx` (its OpenAI route
  silently cuts a long prompt). The model may cite `[doc.pdf p.N]`; an
  existing page is added to the sources, an unknown one is flagged.
- **Robustness** [2026-12-01] — PDFs are read in a child process
  (`ingest_pdf_safe`): if PyMuPDF crashes or hangs on a page (more than 60 s),
  only the child dies; that page is read again with pdfplumber and listed in
  `fallback_pages`, or in `ocr_pages` if that fails too. A page PyMuPDF
  reads (almost) empty also gets a pdfplumber try before it is called
  unread: PyMuPDF 2.2, bundled in the exe, returns nothing for some text
  pages that 1.26 read. Found with a real 207-page building guide that
  crashed the whole server. The packaged exe calls
  `multiprocessing.freeze_support()` for this. The BM25 index is kept
  in memory per tender and rebuilt only when `index.json` changes (a question
  on a 400-page CPS went from about 420 ms to about 10 ms).

Not in this version: OCR (scanned pages are listed, not read), Word/Excel
input, Arabic-specific processing, knowledge graph, supplier datasheets,
Tauri shell, code signing, encryption.

## Run

```
pip install -r requirements.txt
run.bat                                # or: python -m safqadesk.server
```

Name files so the piece is recognised: `RC…`, `CPS…`/`CCTP…`, `BPDE…`/`Bordereau…`.

## Verify

```
python samples/make_samples.py         # fictional demo DCE in samples/demo_dce/
python -m pytest -q                    # 108 tests
```

## Windows installer

```
packaging\build_installer.bat
```

Needs Inno Setup 6.5+ (`%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`).
It creates a clean venv in `build\venv`, bundles the app with PyInstaller
6.22.2 (`build\dist\SafqaDesk\`), then builds
`build\installer\SafqaDesk-Setup-0.1.0.exe`. The wizard runs in the six UN
languages; the language chosen becomes the app's default. Per-user install
by default (no admin). Tender files in `%USERPROFILE%\SafqaDesk_Dossiers`
are kept on uninstall. The exe opens a console window: closing it quits
SafqaDesk. The installer is not signed, so SmartScreen will warn.

## Layout

| Path | Role |
|------|------|
| `safqadesk/ingest.py` | PDF → page chunks with bboxes and article labels; page rendering with highlight |
| `safqadesk/search.py` | BM25 + French normalization |
| `safqadesk/answer.py` | Extractive answer or optional LLM synthesis with citation check |
| `safqadesk/bpde.py` | BPDE extraction, audit rules, xlsx export |
| `safqadesk/store.py` | Tender folders under `SAFQA_HOME` |
| `safqadesk/server.py` | FastAPI on 127.0.0.1 + static UI |
| `safqadesk/evaluate.py` | Golden-set retrieval metrics |
| `safqadesk/static/` | UI (HTML/CSS/JS, no build step); `i18n.js` holds the six languages |
| `safqadesk/settings.py` | Model settings store (not wired in yet) |
| `packaging/` | Launcher, icon, Inno Setup script, Chinese wizard texts, build script |
| `samples/` | Fictional demo DCE generator + golden QA file |
| `tests/` | pytest suite |
