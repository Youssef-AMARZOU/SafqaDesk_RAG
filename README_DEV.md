# SafqaDesk — Technical Guide for Developers

Deep implementation notes for engineers who want to read, review or extend the
code. The user-facing documentation lives in [README.md](README.md) (French)
and [README_EN.md](README_EN.md) (English).

Python 3.12 · FastAPI · PyMuPDF · pdfplumber · httpx · openpyxl — no build
step for the UI, no database, no message broker, no embedding server.

---

## Contents

1. [System model](#1-system-model)
2. [Ingestion and chunking](#2-ingestion-and-chunking)
3. [Fault isolation for native PDF parsing](#3-fault-isolation-for-native-pdf-parsing)
4. [Retrieval engine](#4-retrieval-engine)
5. [Answer synthesis and citation verification](#5-answer-synthesis-and-citation-verification)
6. [Cross-lingual query expansion](#6-cross-lingual-query-expansion)
7. [Whole-tender context (CAG)](#7-whole-tender-context-cag)
8. [Deterministic BPDE audit](#8-deterministic-bpde-audit)
9. [Security and privacy design](#9-security-and-privacy-design)
10. [Storage and cache coherence](#10-storage-and-cache-coherence)
11. [HTTP surface](#11-http-surface)
12. [Internationalization protocol](#12-internationalization-protocol)
13. [Evaluation methodology](#13-evaluation-methodology)
14. [Test strategy](#14-test-strategy)
15. [Packaging](#15-packaging)
16. [Measured performance](#16-measured-performance)
17. [Engineering trade-offs and future work](#17-engineering-trade-offs-and-future-work)

---

## 1. System model

One Python process serves everything. Uvicorn binds **loopback only**
(`127.0.0.1:8765`); the browser UI is static files with no bundler. The only
second process is a short-lived PDF-extraction worker (§3), spawned per upload
and per document read that needs it.

```
 browser (static UI, no build step)
        │  fetch / JSON
        ▼
 ┌──────────────────────── SafqaDesk process ────────────────────────┐
 │  FastAPI (server.py)                                              │
 │   ├─ upload ──► store.add_pdf ──► ingest.ingest_pdf_safe ──┐      │
 │   ├─ ask ─────► Tender.index (BM25, cached) ◄─────────────┘      │
 │   │             └─► answer.answer ──► [extractive | LLM httpx]    │
 │   ├─ bpde ────► bpde.extract_bpde ──► bpde.audit ──► xlsx        │
 │   ├─ page.png ► ingest.render_page_png (highlight bboxes)        │
 │   └─ llm/ade ─► settings / ade  (DPAPI key custody)              │
 └───────────────────────────────────────────────────────────────────┘
        │ spawn + Pipe (pages)                 │ HTTPS (only if enabled)
        ▼                                      ▼
  child: PyMuPDF reader              Ollama / OpenRouter / HF / LandingAI
        └─ on crash/hang: pdfplumber fallback (same process, pure Python)
```

Design stance: **determinism where money is involved, retrieval as a
measurable component, model output as untrusted input that must be verified**
(BPDE rules, BM25 + golden-set metrics, citation algebra in §5).

## 2. Ingestion and chunking

`ingest.py` turns a PDF into *chunks*: the unit of retrieval, citation,
highlighting and prompt assembly.

- **Block extraction.** `page.get_text("blocks", sort=True)` gives text blocks
  with coordinates; only type 0 (text) is kept, whitespace collapsed, boxes
  rounded to 0.1 pt. Reading order comes from PyMuPDF's `sort=True`.
- **Chunk budget.** Blocks accumulate until `MAX_CHUNK_CHARS = 900` would be
  exceeded, or until a block *starts a new article* — the boundary policy is
  article-anchored, so a chunk never straddles two articles. `article` is a
  running state (`ARTICLE_RE` matches `Article 78`, `ART. 78`, `Art. 78-2`)
  carried across pages: a chunk inherits the last article seen.
- **Identity.** `f"{doc}#p{page}c{k}"`, 1-based page, `k` per document.
- **No overlap, by design.** Chunks tile the page exactly, so joining a page's
  chunks reconstructs the page text — this invariant is what makes the
  whole-tender mode (§7) possible without storing a second copy of the corpus.
- **Unreadable pages.** A page whose text layer sums to fewer than
  `MIN_PAGE_CHARS = 25` characters goes to `ocr_pages` and is *reported*, never
  silently dropped. The MVP has no OCR; the list is surfaced in the UI.
- **Kind guessing.** `guess_kind()` maps the filename to `RC / CPS / BPDE /
  AUTRE` with word-boundary regexes (so `RC` does not match inside a hash), and
  the user can override the kind at upload time.

## 3. Fault isolation for native PDF parsing

PyMuPDF is a C extension: a malformed page can *segfault*, and a segfault
cannot be caught in-process. A real 207-page building guide (EHTP) killed the
whole server on pages 1 and 207. The fix is process-level isolation:

- The reader runs in a **daemon child** (`multiprocessing` `spawn` context —
  spawn, not fork, because Windows has no fork and because a clean interpreter
  is the point). Parent and child talk over a one-way `Pipe` with three message
  types: `("count", n)`, `("page", pno, blocks)`, `("done",)`.
- **Watchdog.** `parent.poll(PAGE_TIMEOUT=60)` per message. No message for 60 s
  or a dead pipe ⇒ the child is killed and the current page index is the
  failure point. The parent never trusts the child to finish.
- **Restart loop.** Reading resumes at `crashed + 1`, so one poisonous page
  costs one restart, not the document. Past `MAX_RESTARTS = 25` failing pages
  the remaining pages go straight to the fallback reader.
- **Second reader.** Pages PyMuPDF failed on — and pages it read as *almost
  empty* (`< MIN_PAGE_CHARS`, which also happens on perfectly good text pages
  under PyMuPDF 2.2 as bundled in the frozen exe) — are re-read with
  **pdfplumber**, pure Python: words grouped into lines by `top` within 3 pt,
  one bbox per line.
- **Classification invariant.** After both readers every page is in exactly one
  set: read (`got`), recovered (`fallback_pages`), or unread (`ocr_pages`).
  `_finish()` recomputes the thin set from scratch rather than trusting the
  child's bookkeeping.
- **Test hook.** `SAFQA_TEST_CRASH_PAGES=1,207` makes the child `os._exit(139)`
  on those pages, so `tests/test_robustness.py` exercises the real crash path
  without a corrupt fixture.

Rendering (`render_page_png`) is separate: page → PNG at `zoom=1.5`, with
optional highlight annotations built from the chunk's stored bboxes (expanded
by 2 pt, yellow at 0.45 opacity) — the highlight is therefore *the same data
the retriever scored*, not a re-derived search.

## 4. Retrieval engine

`search.py` is a self-contained BM25 over French technical text. ~60 lines, no
dependencies, no network.

**Tokenizer pipeline**

1. `normalize`: NFKD, lowercase, strip combining marks → `café` ≡ `cafe`,
   `Règlement` ≡ `reglement`. Queries and documents share the function, so the
   normalization mismatch class of bugs cannot exist.
2. Token regex `[a-z0-9]+(?:[.,][0-9]+)?` — keeps decimal numbers intact
   (`2,50` stays one token) while dropping punctuation.
3. French stopword list, including interrogatives (`quel`, `comment`,
   `combien`, `est-ce`) so question phrasing does not pollute the score.
4. **Suffix stripping** with a safety guard: skipped for digits and tokens
   ≤ 3 characters; suffixes (`ements`, `ement`, `ations`, `ation`, `ees`,
   `ee`, `es`, `s`, `x`, `e`) are only removed if ≥ 4 characters remain —
   a deliberately conservative light stemmer, not a linguistic one. Its job is
   to bridge `exécution / exécutera` and `voiles / voile`, not to be perfect.

**Scoring.** Standard BM25 with `k1 = 1.5`, `b = 0.75` and smoothed IDF

```
idf(t) = ln( 1 + (N − f(t) + 0.5) / (f(t) + 0.5) )
```

which stays positive for terms appearing in more than half the corpus — a
deliberate choice, since common contract terms (`marché`, `entreprise`) should
not be worth *negative* evidence. The **article number is injected as a text
field** (`"article 78 " + text`) rather than a numeric boost: a query containing
`78` then matches on equal footing with words, which is what users expect when
they ask about “article 78”.

**Filtering.** The UI's piece checkboxes (RC / CPS / BPDE / Others) become a
`kinds` set applied *before* scoring — excluded chunks never enter the top-k,
rather than being filtered afterwards (which would return fewer than k results).

**Complexity.** Score loop is `O(query tokens × chunks)` with precomputed
`Counter` term frequencies; a 436-page CPS with ~2,000 chunks answers in
single-digit milliseconds (§16).

## 5. Answer synthesis and citation verification

`answer.py` implements a two-tier contract, and a strict boundary between
*retrieval output* and *model output*.

**Tier 1 — extractive (default, zero model).** The answer *is* the retrieved
passages, numbered `[1]…[k]`, each carrying `doc / page / article / score`.
Nothing can be hallucinated because nothing is generated. With no model
configured, the fixed reply is a code (`extractive`) the UI translates.

**Tier 2 — LLM synthesis.** The system prompt pins four invariants: answer in
the interface language, only from the numbered extracts, cite every claim with
`[n]`, and if the extracts lack the answer reply with the exact sentinel
`NON TROUVÉ DANS LES DOCUMENTS DU PROJET`. Temperature 0. Only the question and
the retrieved passages are placed on the wire — never a whole document (unless
the user explicitly enabled CAG, §7).

**Post-hoc citation algebra.** Model text is treated as untrusted:

| Check | Mechanism | Result code |
|---|---|---|
| `[n]` not in the sent evidence set | set difference `cited − valid` | `bad_citations` (list of offenders in params) |
| `[doc.pdf p.N]` page marker (CAG only) | `PAGE_CITE` regex resolved against the chunk map | unknown page → `bad_citations`; known but unretrieved page → appended to sources with `cited_page: true` |
| no citation at all | `not cited and not page_cites` | `no_citation` |
| sentinel present in the reply | substring check | `model_not_found` — a *model* miss is reported separately from a retrieval miss |
| model unreachable | exception during call | `llm_down`, falls back to tier 1 — a network failure never fails the question |

The degradation ladder is total: no model → extractive; model down →
extractive; only BPDE passages found + external service → `private_only`
(passages shown, never sent); no passages at all → `not_found`.

All fixed server texts ship as `code` + `params`; French wording is for the
xlsx export, the browser translates (§12).

## 6. Cross-lingual query expansion

The index is French lexical. A question in English, Arabic or Chinese matches
almost nothing. `needs_expansion()` triggers when any of:

- the interface language is not `fr` (the model answers in the UI language, so
  a French UI + English question is still caught by the next rule),
- the question contains non-Latin script (Unicode ranges for Cyrillic, Arabic,
  CJK, kana, hangul),
- the question contains known English/Spanish function words
  (`what`, `required`, `qué`, `dónde`, …),
- the plain search returned **zero hits** — a lexical safety net regardless of
  language.

The configured model then rewrites the question into 10–15 French keywords
(two-shot prompt: English example + Arabic example; `temperature 0`,
`max_tokens 80`; reasoning-model `<think>` blocks stripped; output truncated to
300 characters). **Only the question travels** — no document text. The
rewritten string is re-run through the same BM25 and merged as
`question + keywords`; the response carries `expanded` so the UI shows the
keywords under the answer.

Measured on the 20-needle long CPS with `qwen2.5:3b`: English hit@5
**7 → 19/20**, Arabic **1 → 16/20**. A failed rewrite (no model, HTTP error)
silently keeps the plain result — expansion can only improve the search, never
break it.

## 7. Whole-tender context (CAG)

Opt-in: put *every readable page* into the model's context, RAG passages
included, so the model can answer cross-document questions a top-5 window
cannot.

- **Prompt shape.** `system = fixed instructions + full tender`; `user =
  numbered passages + question`. The system prefix is *byte-identical for every
  question of a tender* (built once per index version), which is exactly the
  contract prompt-caching providers (and Ollama's KV cache) need to reuse it.
- **Budget check.** `estimate_tokens = len/3 + 1` — deliberately conservative
  for French (≈3 characters/token) — plus `RESERVED_TOKENS = 3000` for
  instructions, passages, question and answer. If `tokens + reserved > ctx`
  the mode declines with `cag.reason = "too_big"` and the answer proceeds in
  passages-only mode. `ctx` comes from the model panel or from OpenRouter's
  `context_length`.
- **Ollama quirk.** Ollama's OpenAI-compatible route keeps its default context
  and *silently truncates the start* of long prompts; its native `/api/chat`
  accepts `options.num_ctx`. So for a local tender larger than the default
  window the call switches routes (`base_url[:-3] + "/api/chat"`) with
  `num_ctx = ctx` and `keep_alive: 30m`.
- **Privacy.** With an external (non-local) model, BPDE pages are excluded
  from `full_text()` — the price pages never enter the payload even in CAG mode.
- **Page citations.** The model may answer `[doc.pdf p.42]`. The server
  resolves that string against the chunk map: an existing page is promoted into
  the sources (so the viewer can open and highlight it), an unknown one is
  flagged as a bad citation. Page markers `=== doc — page N ===` are what make
  the model's page arithmetic checkable.

## 8. Deterministic BPDE audit

`bpde.py` (≈390 lines) is the module where **no language model is allowed to
participate**: every figure is `Decimal`, every rule is code, every tolerance
is explicit.

### 8.1 Extraction

Two strategies, in order:

1. **Ruled tables** — `pdfplumber.extract_tables()`.
2. **Word-position reconstruction** for unruled bordereaux:
   - words → visual lines (`top` within 3 pt) → phrases (x-gap ≤ 4 pt);
   - the header line is matched against normalized keyword sets
     (`n° prix`, `désignation`, `unite`, `quantite`, `prix unitaire`,
     `montant`) producing a column map; the map is *sticky* and re-applied on
     every repeated header of a multi-page table;
   - designation keeps everything from its header to the next header; numbers
     are assigned to the column they **overlap most** (right-aligned numbers
     sit under their header), with a nearest-midpoint fallback when overlap ≤ 0;
   - `1` + `980,000` printed as separate phrases 6 pt apart are merged back
     into one number (`_merge_number_fragments`).

**Row taxonomy:** carry-forward rows (`à reporter`, `report`, `total de la
page`) are dropped; `sous-total` rows go to `declared["subtotals"]`; total rows
are parsed into `ht / tva (with rate) / ttc`; a designation-only row is either
a **heading** (uppercase ratio > 0.6 or `lot|chapitre|titre|partie` regex →
becomes the `section` of following lines) or a **wrapped continuation** of the
previous line's designation.

**Numeric parsing** (`parse_num`) handles the locale traps explicitly: NBSP
and narrow-NSP stripped, currency suffixes (`dhs`, `mad`) removed, and when both
separators are present the *last* one decides (`1.234,56` → 1234.56,
`1,234.56` → 1234.56); a lone comma is a decimal point; repeated dots are
grouping separators. Everything lands in `Decimal`, money rounded
`ROUND_HALF_UP` to 0.01.

### 8.2 Rules

| Rule | Computation | Level |
|---|---|---|
| R1 horizontal | `qty × pu` vs declared amount, `|Δ| > 0.01` | ALERTE |
| R2 vertical | Σ recomputed lines vs declared HT | ALERTE |
| R3 | declared TVA vs `HT × rate` (rate read from the document, else 20 %) | ALERTE |
| R4 | declared TTC vs `HT + TVA` | ALERTE |
| R5 | unit normalized through the `UNITS` map (m³→m3, nbre→U, forfait→F…) | ALERTE if missing, VIGILANCE if unknown |
| R6 | trade coherence: keyword hit in designation (first keyword decides, exclusions win — “aciers pour béton” is steel) vs expected unit set | VIGILANCE |
| R7 | duplicate price number | ALERTE |
| R8 | quantity missing or negative | ALERTE |

**Cascade avoidance.** Recomputed totals exist only when *every* line is
priced; otherwise a single `VIGILANCE (unpriced)` explains why totals are
absent. Declared figures are each checked against the figure they are derived
from (TVA against declared HT, TTC against declared HT+TVA), so one wrong line
yields one R1 + one R2 — not a waterfall of downstream alerts. A blank
bordereau yields `À CHIFFRER` statuses, never errors; zero extracted lines is
itself an `EXTRACTION` alert (unrecognized table or scanned PDF).

**Export.** `export_xlsx` writes live formulas (`=IF(OR(D="";E="");"";ROUND(D*E;2))`,
`SUM`, `ROUND(HT×rate;2)`) so the pricing department can change a quantity and
watch the audit follow, plus a colour-filled status column (ALERTE red /
VIGILANCE amber / OK green / À CHIFFRER grey) and a second sheet listing every
finding with its rule and page.

## 9. Security and privacy design

Threat model: a single trusted local user; the adversary is *the Internet* and
*accidental disclosure*, not a malicious process running on the same machine.

- **Loopback bind.** `uvicorn.run(host="127.0.0.1")` — no LAN exposure by
  construction.
- **Same-origin gate (`same_app()`)** on every settings route (model panel,
  LandingAI, document deletion): the `Host` header must resolve to a local
  host **and** the request must carry `X-SafqaDesk: 1`. A foreign page cannot
  satisfy both: custom headers force a CORS preflight, and the server *never
  installs CORS middleware*, so the preflight fails; the Host check additionally
  blunts DNS-rebinding. No secrets in cookies, no auth token to steal — the
  guard is about *where requests may come from*, and changing the model
  settings is the sensitive action (it decides where document extracts go).
- **Key custody (DPAPI).** API keys are sealed with Windows
  `CryptProtectData` through `ctypes` (no extra dependency), with
  `CRYPTPROTECT_UI_FORBIDDEN` so no dialog can ever pop; the blob is base64 in
  `llm_settings.json` / `ade_settings.json`, scoped to the current Windows
  user. The API only ever exposes `has_key: bool`. **Fail-closed**: if
  decryption fails, `llm_config()` returns `None` and the app degrades to
  extractive mode instead of retrying with a broken key.
- **Consent + transport gates** in `settings.validate()`: a non-local provider
  requires `https://` and `consent_external`; without consent `llm_config()`
  returns `None` regardless of what is stored. Localhost detection is an exact
  hostname match against `{localhost, 127.0.0.1, ::1}`.
- **BPDE withholding is enforced in two places**: `server.ask` computes
  `private_docs` from the document kinds and passes it down; `answer()`
  filters those passages out of the payload for any external model
  (`withheld` count returned to the UI), and the LandingAI route refuses a BPDE
  *server-side before any HTTP call*. Belt and braces, because one layer's bug
  should not leak prices.
- **Input hygiene.** `safe_name()` NFKC-normalizes, takes the basename
  (defeating `..\` traversal), whitelists to `[\w.\- ()]`, caps at 120
  characters, rejects `.` / `..`. Uploads must start with the `%PDF` magic
  bytes and are capped at 200 MB. Tender IDs, document names and chunk IDs all
  pass through the same function before touching the filesystem.

## 10. Storage and cache coherence

```
$SAFQA_HOME (default %USERPROFILE%\SafqaDesk_Dossiers)/
└── <tender_id>/
    ├── meta.json      # name, created, per-doc kind/pages/ocr_pages/fallback_pages/chunks/reader
    ├── index.json     # flat list of chunks (the corpus)
    └── pdf/           # copies of the uploaded PDFs
```

No database: `index.json` *is* the corpus, and its bytes are the version.

- **Stamp-keyed caches.** Both the BM25 index (`_INDEX_CACHE`) and the
  assembled full text (`_TEXT_CACHE`) are keyed by
  `(path.stat().st_mtime_ns, path.stat().st_size)` — a write always changes
  size or nanosecond mtime, so staleness detection is exact without hashing
  the file. A `threading.Lock` guards the dict; the JSON parse happens outside
  the lock.
- **Invalidation is explicit**: every mutation (`add_pdf`, `replace_chunks`,
  `remove_doc`) pops the tender's entry — correctness does not depend on the
  stamp alone.
- **Reader swap.** `replace_chunks()` lets LandingAI replace one document's
  passages in place while the rest of the index is untouched; the meta records
  `reader: "ade"` and credits used.
- **Deletion semantics.** `remove_doc()` drops the passages, the meta entry and
  *the copy in the tender folder* — the user's original file, wherever they
  uploaded it from, is never touched.

## 11. HTTP surface

| Method & path | Notes |
|---|---|
| `GET /` | Serves `static/index.html` |
| `GET /api/status` | version, active model, default language |
| `GET/POST /api/tenders` | list / create |
| `GET /api/tenders/{tid}/docs` | pieces with kind, pages, chunk counts |
| `POST /api/tenders/{tid}/upload` | multipart, ≤ 200 MB, `%PDF` check |
| `DELETE /api/tenders/{tid}/docs/{doc}` | `same_app` gate |
| `POST /api/tenders/{tid}/ask` | search → optional expansion → answer |
| `GET /api/tenders/{tid}/page/{doc}/{n}.png` | rendered page, `?chunk=` highlights that chunk's bboxes |
| `GET /api/tenders/{tid}/bpde` · `bpde.xlsx` | audit JSON / Excel export |
| `GET/PUT/DELETE /api/llm` | model panel, `same_app` gate |
| `POST /api/llm/models` · `/api/llm/test` | list models / 8-token probe, `same_app` |
| `GET/PUT/DELETE /api/ade` | LandingAI panel, `same_app` |
| `POST /api/tenders/{tid}/docs/{doc}/ade` | cloud read, `same_app`, BPDE refused |

Notable response fields: `mode` (`extractive|llm`), `answer_code`,
`warning_code` + `warning_params`, `expanded`, `withheld`, `cag`
(`used/tokens/ctx/reason`), `sources[].cited_page`.

## 12. Internationalization protocol

Six UN languages (AR, ZH, EN, FR, RU, ES) with right-to-left layout for Arabic.

- The **server never translates**: it returns fixed French strings (for the
  xlsx export and logs) *plus* a machine code — `answer_code`, `warning_code`,
  and for findings `code` + `params` (e.g. `unit_unusual` with `unit`,
  `designation`, `expected`).
- `static/i18n.js` holds the six dictionaries and renders
  `t(code, params)` client-side. Adding a language is a dictionary entry, not a
  server change.
- Default language precedence: `SAFQA_LANG` env → `lang.txt` next to the
  executable (written by the installer for the language chosen in the wizard) →
  none (browser decides).
- UI strings in `i18n.js`; document text is never translated — the AI model is
  asked to answer in the interface language instead.

## 13. Evaluation methodology

`python -m safqadesk.evaluate <tender> golden.jsonl` — retrieval quality
**without any model in the loop**, so numbers are attributable to the index.

- Golden set: JSONL, one record per question
  (`question_id`, `question`, `answer_type`, `evidence: [{document_id, page}]`).
- Metrics at **page level**: `hit@1`, `hit@k` (default k=5), `MRR` over
  answerable questions.
- `insufficient_information` questions are quarantined into a separate list:
  an extractive search *always* returns its nearest passages, so “no answer
  exists” can only be judged by a human (or by the LLM tier's sentinel).
- `misses` lists every question whose first hit is wrong, with expected vs got
  — the working list for tuning the tokenizer or the chunker.

## 14. Test strategy

`python -m pytest -q` — **108 tests**. The load-bearing ones:

- `test_robustness.py` — drives the *real* crash path via
  `SAFQA_TEST_CRASH_PAGES` (child `os._exit(139)`), asserting the fallback page
  set and that the server survives.
- `test_bpde_multipage.py` / `test_bpde.py` — carried headers, à-reporter
  rows, wrapped designations, unruled tables, locale numbers, every rule R1–R8.
- `test_llm_panel.py` / `test_openrouter_expand.py` / `test_cag.py` — a fake
  OpenAI-compatible service asserts exactly what is put on the wire (and what
  is not: BPDE passages, document text during expansion).
- `test_i18n.py` — every code the server can emit exists in all six
  dictionaries (protocol completeness check).
- `test_ade.py` — LandingAI flow against a stubbed endpoint: consent gate,
  BPDE refusal, box normalization, credit accounting, error mapping.

## 15. Packaging

- `packaging/build_installer.bat`: clean venv in `build/venv` → PyInstaller →
  Inno Setup 6.5+ → `build/installer/SafqaDesk-Setup-0.1.0.exe`.
- **`multiprocessing.freeze_support()`** is called in the packaged entry point:
  without it the spawn-based extraction child re-imports the frozen app and
  deadlocks. This is the one packaging detail that silently breaks §3.
- Per-user install (no admin), the six-language wizard, and the chosen wizard
  language written to `lang.txt` next to the exe — which is where
  `default_lang()` reads it. Uninstall keeps `%USERPROFILE%\SafqaDesk_Dossiers`.
- Not code-signed: SmartScreen warns (honesty over polish).

## 16. Measured performance

| Operation | Figure | Condition |
|---|---|---|
| BM25 rebuild | ~380 ms | 400-page CPS, cold |
| Question with warm index | **~10 ms** | index kept in memory (`_INDEX_CACHE`) |
| Rebuild after a document change | on upload only | stamp invalidation |
| PDF ingestion | child process, 60 s/page watchdog | PyMuPDF + pdfplumber fallback |
| Query expansion latency | +1 model round-trip | only when triggered |
| CAG token estimate | `len/3 + 3000` | conservative for French |

The index cache exists because the server builds a fresh `Tender` per request:
without it every question paid the ~380 ms rebuild (this was the difference
between a 420 ms and a 10 ms question).

## 17. Engineering trade-offs and future work

Known, deliberate, documented:

- **Lexical retrieval only.** BM25 cannot match paraphrases
  (« caution provisoire » vs « garantie de soumission ») — the query-expansion
  patch (§6) is a workaround, not a solution. The natural upgrade is a hybrid
  index: BM25 for precision + a small local embedding model for recall, fused
  with reciprocal rank ranking; the chunk schema already carries everything a
  second retriever needs.
- **No local OCR.** Scanned pages are *listed* (`ocr_pages`), never silently
  answered from nothing. LandingAI is the optional escape hatch; a local OCR
  engine (Tesseract/Paddle) would restore the offline promise for scans.
- **`ARTICLE_RE` is Latin-script.** Arabic documents (`المادة 78`) do not get
  article labels — Arabic UI and Arabic *questions* work, Arabic article
  metadata does not.
- **Token estimate is a heuristic** (`len/3`): Arabic and CJK cost more tokens
  per character, so CAG may decline a tender that would have fit. The safe
  direction of error (refuse, fall back to passages) is chosen over overflow.
- **No chunk overlap.** A sentence split across a page boundary is retrievable
  only via its halves. Page reconstruction (§2) and CAG depend on the no-overlap
  invariant, so adding overlap means revisiting `full_text()`.
- **Single user, no auth.** Loopback binding is the entire access control.
  Multi-user deployment would need real authentication before `same_app()`
  could be relaxed — it should not be relaxed even then.
- **`index.json` in memory.** Fine at tender scale (thousands of chunks);
  a corpus of hundreds of documents would want SQLite or a memory-mapped
  posting list.
- **Provider facts are dated.** Free-tier quotas and catalogues (OpenRouter
  50/day, HF credits) are recorded in `settings.py`'s docstring with their
  verification date — re-check them before relying on them.

---

*Code base: ~1,800 lines of Python + ~2,600 lines of tests, no framework beyond
FastAPI. Read `server.py` first — every feature is one route deep.*
