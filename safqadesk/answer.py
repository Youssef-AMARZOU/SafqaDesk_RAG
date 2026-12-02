"""Cited answers.

Default mode is extractive and fully offline: the answer is the retrieved
passages themselves, each with document, page and article.

Optional LLM mode (model chosen in the app's "AI model" panel, see settings.py,
or SAFQA_LLM_BASE_URL + SAFQA_LLM_MODEL; OpenAI-compatible, e.g. Ollama at
http://localhost:11434/v1) writes a short synthesis that may only use the
numbered passages. Only the question and the retrieved passages are sent,
never whole documents. With an external (non-local) service, passages from
private documents (the BPDE: prices) are never sent [2026-11-30].
"""

from __future__ import annotations

import re

import httpx

from .settings import llm_config

NOT_FOUND = "NON TROUVÉ DANS LES DOCUMENTS DU PROJET"

# Interface languages (the six official UN languages); the model answers in the user's language.
LANG_NAMES = {"fr": "français", "en": "anglais", "ar": "arabe", "zh": "chinois",
              "es": "espagnol", "ru": "russe"}


def system_prompt(lang: str = "fr") -> str:
    return (
        "Tu es un assistant d'analyse de Dossiers de Consultation des Entreprises (marchés publics, Maroc). "
        f"Réponds en {LANG_NAMES.get(lang, 'français')}, brièvement, UNIQUEMENT à partir des extraits numérotés fournis. "
        "Cite chaque affirmation avec son numéro d'extrait entre crochets, par exemple [2]. "
        "N'invente aucun chiffre, prix, délai, norme ou exigence. "
        f"Si les extraits ne contiennent pas la réponse, réponds exactement, en français : {NOT_FOUND}"
    )


SYSTEM_PROMPT = system_prompt("fr")


def _sources(hits: list[tuple[float, dict]]) -> list[dict]:
    out = []
    for n, (score, c) in enumerate(hits, start=1):
        out.append({
            "n": n,
            "chunk_id": c["id"],
            "doc": c["doc"],
            "page": c["page"],
            "article": c.get("article"),
            "score": round(score, 3),
            "text": c["text"],
        })
    return out


def build_user_prompt(question: str, sources: list[dict]) -> str:
    parts = [f"Question : {question}", "", "Extraits :"]
    for s in sources:
        ref = f"{s['doc']}, page {s['page']}" + (f", article {s['article']}" if s["article"] else "")
        parts.append(f"[{s['n']}] ({ref}) {s['text']}")
    return "\n".join(parts)


# ---------- question rewriting [2026-12-01] ----------
# The keyword search only matches French words. A question in another language
# (or with no keyword hit) is rewritten by the chosen model into French keywords.
# Measured on the 20-needle long CPS with qwen2.5:3b: English hit@5 7 -> 19/20,
# Arabic 1 -> 16/20. Only the question is sent, never document text.

REWRITE_PROMPT = (
    "Tu prépares une recherche par mots-clés dans un dossier d'appel d'offres BTP rédigé en français "
    "(CPS, RC, CCTP, marchés publics au Maroc). Traduis la question en français si besoin, puis donne "
    "10 à 15 mots-clés français : les mots de la question et les termes techniques ou administratifs "
    "qu'un tel document utiliserait pour la même idée (synonymes, termes de marché public). "
    "Réponds uniquement par les mots-clés séparés par des espaces."
)
REWRITE_SHOTS = [
    ("What is the amount of the bid bond?", "caution provisoire montant cautionnement garantie soumission dirhams"),
    ("ما هو أجل التنفيذ؟", "délai exécution travaux mois ordre de service durée achèvement"),
]
_NON_LATIN = re.compile(r"[Ѐ-ӿ؀-ۿݐ-ݿ぀-ヿ一-鿿가-힯]")
_FOREIGN_WORDS = {
    # English
    "what", "where", "which", "how", "who", "when", "why", "does", "did", "do", "is", "are", "the",
    "of", "for", "with", "and", "required", "must", "should", "much", "many",
    # Spanish
    "qué", "cuál", "cuánto", "cuánta", "dónde", "cómo", "el", "los", "las", "para", "del", "es",
}


def needs_expansion(question: str, lang: str, has_hits: bool) -> bool:
    """Rewrite when the question is probably not French, or found nothing."""
    if not has_hits or lang != "fr" or _NON_LATIN.search(question):
        return True
    words = re.findall(r"[^\W\d_]+", question.lower())
    return any(w in _FOREIGN_WORDS for w in words)


def expand_query(question: str, timeout: float = 60.0) -> str | None:
    """French keywords for the question from the configured model, or None."""
    cfg = llm_config()
    if cfg is None:
        return None
    msgs = [{"role": "system", "content": REWRITE_PROMPT}]
    for q, kw in REWRITE_SHOTS:
        msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": kw}]
    msgs.append({"role": "user", "content": question})
    try:
        r = httpx.post(f"{cfg['base_url']}/chat/completions",
                       headers={"Authorization": f"Bearer {cfg['api_key']}"},
                       json={"model": cfg["model"], "temperature": 0, "max_tokens": 80, "messages": msgs},
                       timeout=timeout)
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"] or ""
    except Exception:
        return None  # the plain search result stays
    text = re.sub(r"<think>.*?</think>", " ", text, flags=re.S)  # reasoning models
    text = " ".join(text.replace(",", " ").split())[:300]
    return text or None


# ---------- whole tender in context (CAG) [2026-12-01] ----------
# With "cag" on, the tender text (every readable page, with page markers) goes in
# the system message, after the fixed instructions. That prefix is the same for
# every question of the tender, so Ollama (and cloud providers with prompt
# caching) can reuse it instead of reading the tender again. The retrieved
# passages (RAG) and the question come after it.

CHARS_PER_TOKEN = 3.0      # conservative for French; Arabic/Chinese text costs more per char
RESERVED_TOKENS = 3000     # instructions, passages, question and answer
PAGE_CITE = re.compile(r"\[([^\[\]]+?\.pdf)\s*(?:p\.|page)\s*(\d+)\]", re.I)


def estimate_tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN) + 1


def cag_system_prompt(lang: str, full: str) -> str:
    return (system_prompt(lang) + " Le dossier complet est fourni ci-dessous, page par page ; les extraits "
            "numérotés du message sont les passages retrouvés par la recherche. Cite chaque affirmation avec "
            "le numéro d'extrait [n] ou avec la page sous la forme [document.pdf p.N]."
            "\n\nDOSSIER COMPLET :\n" + full)


def _cag_user_prompt(question: str, sources: list[dict]) -> str:
    parts = ["Extraits retrouvés :"] if sources else ["Extraits retrouvés : aucun."]
    for s in sources:
        ref = f"{s['doc']}, page {s['page']}" + (f", article {s['article']}" if s["article"] else "")
        parts.append(f"[{s['n']}] ({ref}) {s['text']}")
    parts += ["", f"Question : {question}"]
    return "\n".join(parts)


def _call_model(cfg: dict, messages: list[dict], timeout: float, num_ctx: int | None = None) -> str:
    if num_ctx and cfg.get("provider") == "ollama" and cfg["base_url"].endswith("/v1"):
        # Ollama's OpenAI route keeps its default context and silently cuts the
        # start of a long prompt; its own route takes num_ctx.
        r = httpx.post(f"{cfg['base_url'][:-3]}/api/chat", timeout=timeout,
                       json={"model": cfg["model"], "messages": messages, "stream": False,
                             "keep_alive": "30m", "options": {"temperature": 0, "num_ctx": num_ctx}})
        r.raise_for_status()
        return r.json()["message"]["content"].strip()
    r = httpx.post(f"{cfg['base_url']}/chat/completions", headers={"Authorization": f"Bearer {cfg['api_key']}"},
                   json={"model": cfg["model"], "temperature": 0, "messages": messages}, timeout=timeout)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


def answer(question: str, hits: list[tuple[float, dict]], timeout: float = 120.0, lang: str = "fr",
           private_docs: set[str] | None = None, tender=None) -> dict:
    """Each fixed French text comes with a code the UI translates (answer_code, warning_code).

    private_docs: documents whose passages never go to an external service (BPDE).
    tender: needed for the whole-tender mode (CAG)."""
    sources = _sources(hits)
    cfg = llm_config()
    external = cfg is not None and not cfg.get("local", False)
    full, cag, pages = None, None, {}
    if cfg is not None and cfg.get("cag") and tender is not None:
        exclude = frozenset(private_docs or ()) if external else frozenset()
        text = tender.full_text(exclude=exclude)
        tokens = estimate_tokens(text)
        fits = bool(text) and tokens + RESERVED_TOKENS <= int(cfg.get("ctx") or 0)
        cag = {"used": fits, "tokens": tokens, "ctx": cfg.get("ctx"), "reason": None if fits else "too_big"}
        if fits:
            full = text
            for c in tender.chunks():
                if c["doc"] not in exclude:
                    pages.setdefault((c["doc"].lower(), c["page"]), c)
    extra = {"cag": cag} if cag else {}
    if not sources and full is None:
        return {"mode": "extractive", "answer": NOT_FOUND, "answer_code": "not_found", "sources": [], **extra}
    if cfg is None:
        return {
            "mode": "extractive",
            "answer": "Passages les plus pertinents (aucun modèle IA configuré) — voir les sources citées.",
            "answer_code": "extractive",
            "sources": sources,
        }
    sent = sources
    if external and private_docs:
        sent = [s for s in sources if s["doc"] not in private_docs]
        if not sent and full is None:
            return {"mode": "extractive", "answer_code": "private_only",
                    "answer": "Les passages trouvés viennent du BPDE, jamais envoyé à un service externe : "
                              "voir les passages ci-dessous.",
                    "sources": sources, **extra}
    if full is not None:
        messages = [{"role": "system", "content": cag_system_prompt(lang, full)},
                    {"role": "user", "content": _cag_user_prompt(question, sent)}]
    else:
        messages = [{"role": "system", "content": system_prompt(lang)},
                    {"role": "user", "content": build_user_prompt(question, sent)}]
    try:
        text = _call_model(cfg, messages, timeout=max(timeout, 600.0) if full else timeout,
                           num_ctx=cfg.get("ctx") if full else None)
    except Exception as e:  # network/model failure: fall back, never fail the question
        return {
            "mode": "extractive",
            "answer": f"Modèle IA indisponible ({type(e).__name__}) — passages pertinents ci-dessous.",
            "answer_code": "llm_down", "params": {"error": type(e).__name__},
            "sources": sources, **extra,
        }
    cited = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
    valid = {s["n"] for s in sent}
    bad: list[str] = [str(n) for n in sorted(cited - valid)]
    page_cites = PAGE_CITE.findall(text) if full is not None else []
    shown = {(s["doc"].lower(), s["page"]) for s in sources}
    for doc, page in page_cites:
        c = pages.get((doc.strip().lower(), int(page)))
        if c is None:
            bad.append(f"{doc.strip()} p.{page}")
        elif (c["doc"].lower(), c["page"]) not in shown:  # a page the search did not find: show it too
            shown.add((c["doc"].lower(), c["page"]))
            sources.append({"n": len(sources) + 1, "chunk_id": c["id"], "doc": c["doc"], "page": c["page"],
                            "article": c.get("article"), "score": 0.0, "text": c["text"], "cited_page": True})
    warning, wcode, wparams = None, None, {}
    if NOT_FOUND in text.upper():
        # The model only sees passages that retrieval matched, so "not found" here may be
        # a model miss (seen with qwen2.5:3b while passage [1] held the answer).
        warning = ("Le modèle répond « non trouvé » alors que des passages ont été retrouvés : "
                   "vérifiez les sources ci-dessous avant de conclure.")
        wcode = "model_not_found"
    elif not cited and not page_cites:
        warning, wcode = "Réponse sans citation : à vérifier dans les sources.", "no_citation"
    elif bad:
        listed = ", ".join(bad)
        warning, wcode, wparams = f"Citations inexistantes : [{listed}].", "bad_citations", {"list": listed}
    withheld = len(sources) - len(sent)
    return {"mode": "llm", "model": cfg["model"], "local": cfg.get("local", False), "answer": text,
            "warning": warning, "warning_code": wcode, "warning_params": wparams, "sources": sources,
            "withheld": withheld, **extra}
