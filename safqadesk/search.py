"""Keyword retrieval (BM25) tuned for French technical text. No model, no network."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

STOPWORDS = set(
    """
    a au aux avec ce ces cet cette dans de des du elle en et est etre il ils je la le les leur
    lui ma mais me meme mes moi mon ne nos notre nous on ou par pas pour qu que qui sa se ses
    son sur ta te tes toi ton tu un une vos votre vous y d l s n c j m t qu quel quelle quels
    quelles sont ont a-t-il doit doivent peut peuvent faut il-y quoi comment combien est-ce
    """.split()
)

TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)?")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _stem(tok: str) -> str:
    if tok.isdigit() or len(tok) <= 3:
        return tok
    for suf in ("ements", "ement", "ations", "ation", "ees", "ee", "es", "s", "x", "e"):
        if tok.endswith(suf) and len(tok) - len(suf) >= 4:
            return tok[: -len(suf)]
    return tok


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in TOKEN_RE.findall(normalize(text)) if t not in STOPWORDS]


class BM25Index:
    def __init__(self, chunks: list[dict], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [tokenize((c.get("article") and f"article {c['article']} " or "") + c["text"])
                     for c in chunks]
        self.tf = [Counter(d) for d in self.docs]
        self.avgdl = (sum(len(d) for d in self.docs) / len(self.docs)) if self.docs else 0.0
        df: Counter = Counter()
        for d in self.docs:
            df.update(set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, k: int = 5, kinds: set[str] | None = None,
               kind_of: dict[str, str] | None = None) -> list[tuple[float, dict]]:
        q = tokenize(query)
        if not q or not self.docs:
            return []
        scored = []
        for i, tf in enumerate(self.tf):
            c = self.chunks[i]
            if kinds and kind_of and kind_of.get(c["doc"]) not in kinds:
                continue
            dl = len(self.docs[i])
            s = 0.0
            for t in q:
                f = tf.get(t)
                if not f:
                    continue
                s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            if s > 0:
                scored.append((s, c))
        scored.sort(key=lambda x: -x[0])
        return scored[:k]
