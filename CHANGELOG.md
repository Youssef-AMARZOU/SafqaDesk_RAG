# Changelog — SafqaDesk

[2026-11-30] — MVP : six langues ONU, installateur Windows, panneau de modèle IA.

[2026-12-01] — Lecture PDF à l'épreuve des crashes ; index de recherche conservé
entre deux questions ; modèles gratuits OpenRouter ; question posée dans une
autre langue réécrite en mots-clés français.

[2026-12-01] — Tout le dossier d'appel d'offres dans le contexte du modèle (CAG)
à côté des passages (RAG).

[2026-12-06] — SafqaDesk s'ouvre dans sa propre fenêtre Windows (pywebview /
Edge WebView2) : ni console ni navigateur, fermer la fenêtre arrête l'application.
Choix du bordereau quand un dossier contient plusieurs BPDE (audit et export
.xlsx nommé d'après le bordereau). Extraction BPDE élargie : sections numérotées
à cellules fusionnées, unités `ff`/`fft` (forfait) et `pce`/`pcs`/`pc` (pièce).

[2026-12-08] — Chaîne de release automatisée : à chaque tag `v*`, GitHub Actions
lance les tests, construit l'installateur et le publie sur le Release. Signature
du code via SignPath (programme open source) quand le dépôt est configuré,
sinon l'installateur sort non signé avec un avertissement dans le log.

Le détail des fonctions figure dans le `README.md` (sections « Ce que fait
SafqaDesk »).
