# SafqaDesk

![plateforme](https://img.shields.io/badge/plateforme-Windows-0F172A)
![tests](https://img.shields.io/badge/tests-108-16A34A)
![langues](https://img.shields.io/badge/langues-6%20ONU-2563EB)
![recherche](https://img.shields.io/badge/RAG-100%20%25%20local-7C3AED)

> **Une question sur votre dossier d'appel d'offres → la réponse, la page, l'article, le passage surligné.**

**SafqaDesk** ouvre les PDF d'un DCE (RC, CPS/CCTP, BPDE, annexes), les indexe sur
place, et répond à vos questions **avec la citation exacte** : document, page,
article — le document s'ouvre à la bonne page et le passage est surligné en jaune.
Le bordereau de prix est audité ligne par ligne par huit règles de calcul.
Par défaut, **sans modèle IA, sans Internet : rien ne quitte votre PC.**

**[▶ Voir la démo — 2 min 35](docs/demo_safqadesk_complete.mp4)**
· [English](README_EN.md)
· [Technical guide for developers](README_DEV.md)

*MVP Windows, interface en arabe, anglais, chinois, français, russe et espagnol.
Je cherche des testeurs au Maroc. Par Youssef AMARZOU.*

---

## Sommaire

1. [Le problème](#1-le-problème)
2. [En images](#2-en-images)
3. [Ce que fait SafqaDesk](#3-ce-que-fait-safqadesk)
4. [Comparatif](#4-comparatif)
5. [Vos documents partent-ils quelque part ?](#5-vos-documents-partent-ils-quelque-part-)
6. [Installation](#6-installation)
7. [Comment nommer ses fichiers](#7-comment-nommer-ses-fichiers)
8. [Limites connues](#8-limites-connues)
9. [Architecture en bref](#9-architecture-en-bref)
10. [Participer](#10-participer)

---

## 1. Le problème

Un appel d'offres de bâtiment, c'est facilement 400 à 500 pages : CPS, RC,
BPDE, annexes. Deux questions reviennent en permanence :

- *« Quelle est la résistance du béton exigée pour les voiles de la tour B ? »*
  → chercher l'article, parfois pendant vingt minutes, parfois deux fois.
- *« Le total HT du bordereau est-il juste ? »*
  → recalculer à la main, ligne par ligne, avec le risque de rater une ligne.

SafqaDesk répond aux deux. La première réponse cite le document, la page et
l'article, et affiche le passage. La deuxième est un audit arithmétique complet,
exporté en Excel avec les formules.

## 2. En images

**Un dossier chargé** — les pièces du DCE à gauche, le PDF au centre, les questions à droite.

![Dossier chargé](docs/1_dossier_charge.png)

**Une question, une réponse citée** — chaque source indique document, page et article ;
le clic ouvre la page avec le passage surligné.

![Question et réponse citée](docs/2_question_reponse_citee.png)

**Audit du BPDE** — lignes recalculées, statut par ligne, constats R1 à R8.

![Audit BPDE](docs/3_audit_bpde.png)

**Mode nuit bleu** — trois thèmes, mémorisés dans le navigateur.

![Thème bleu nuit](docs/4_theme_bleu_nuit.png)

**Interface en arabe** — même recherche, même citation, de droite à gauche.

![Interface arabe sombre](docs/5_interface_arabe_sombre.png)

**Mode IA sur un CPS de 436 pages** — le modèle répond, les sources restent visibles.

![Mode IA, CPS 436 pages](docs/8_rag_llm_cps_436p_FR.png)

## 3. Ce que fait SafqaDesk

### 3.1 Questions avec citations

| Ce qui se passe | Détail |
|---|---|
| Recherche | BM25 sur les mots-clés, conscient du français (accents retirés, pluriels et terminaisons réduits, mots vides enlevés). Aucun appel réseau. |
| Réponse par défaut | **Mode extractif** : les passages retrouvés sont la réponse, numérotés, chacun avec document, page, article et score. Aucun modèle IA requis. |
| Réponse avec modèle IA | Optionnelle. Le modèle ne voit que la question et les extraits numérotés — jamais le document entier. Température 0, réponse brève, chaque affirmation doit porter son numéro `[n]`. |
| Contrôle des citations | Numéro inexistant, page inconnue du dossier, réponse sans aucune citation, modèle qui répond « non trouvé » alors que des passages ont été trouvés : chaque cas déclenche un avertissement visible. |
| Pas de réponse | « NON TROUVÉ DANS LES DOCUMENTS DU PROJET » — la mention exacte, jamais une invention. |
| Question en anglais ou en arabe | Le modèle la réécrit en 10 à 15 mots-clés français (seule la question est envoyée), la recherche repart. Mesuré sur un CPS de 436 pages avec `qwen2.5:3b` : hit@5 anglais **7 → 19/20**, arabe **1 → 16/20**. |
| Document entier en contexte (CAG) | Case à cocher : tout le dossier, page par page, partage le contexte du modèle après les instructions fixes — les fournisseurs avec cache de prompt ne le relisent pas à chaque question. Si le dossier ne tient pas dans le contexte, retour automatique aux seuls extraits. |

### 3.2 Audit du BPDE

Extraction pdfplumber (tableaux réglés, ou reconstruction colonne par colonne à
partir des positions des mots pour les tableaux sans filets), puis huit règles
déterministes en `Decimal` — aucun modèle impliqué.

| Règle | Contrôle | Niveau |
|---|---|---|
| R1 | Quantité × PU = montant déclaré (tolérance 0,01) | ALERTE |
| R2 | Somme des lignes = Total HT déclaré | ALERTE |
| R3 | TVA déclarée = HT × taux | ALERTE |
| R4 | TTC déclaré = HT + TVA | ALERTE |
| R5 | Unité normalisée (m3, m2, ml, kg, T, U, F…) | ALERTE / VIGILANCE |
| R6 | Cohérence métier : acier → kg/T, béton → m3, peinture/carrelage → m2 | VIGILANCE |
| R7 | N° de prix en double | ALERTE |
| R8 | Quantité manquante ou négative | ALERTE |

Détails qui comptent sur un vrai bordereau :

- **Multi-pages** : en-tête répété qui re-mappe les colonnes, lignes « À reporter »
  et « Report » ignorées, sous-totals mis à part, lots et chapitres repris comme
  section, désignation coupée sur deux lignes rattachée à sa ligne.
- **Tableaux sans filets** : les colonnes sont placées sous les en-têtes détectés,
  les nombres alignés à droite sous leur colonne, les milliers séparés par un
  espace réassemblés (`1` + `980,000` → `1 980,000`).
- **Bordereau vide** : une ligne sans prix est « À CHIFFRER », pas une erreur.
- **Totaux recalculés** seulement si toutes les lignes sont chiffrées — une seule
  ligne fausse produit une alerte R1 et une alerte R2, pas une cascade.
- **Export Excel** (`bpde.xlsx`) : formules vivantes `=ROUND(qté*pu;2)`, sommes,
  TVA, colonne « déclaré » à côté de « recalculé », statut coloré par ligne,
  feuille séparée des constats.

### 3.3 Modèle IA au choix

| Fournisseur | Adresse | Clé requise | Coût | Remarque |
|---|---|---|---|---|
| **Ollama** (défaut) | `localhost:11434` | Non | Gratuit | Le modèle tourne sur ce PC, rien ne sort. Modèles Hugging Face : `ollama pull hf.co/<user>/<repo>` (GGUF). |
| Hugging Face | `router.huggingface.co/v1` | Oui | Comptes gratuits sans crédits mensuels | Pour rester gratuit, Ollama + GGUF. |
| OpenRouter | `openrouter.ai/api/v1` | Oui | Modèles `:free` | 50 requêtes/jour au total ; les fournisseurs gratuits peuvent conserver les prompts. |
| OpenCode | `opencode.ai/inference/openai/v1` | Oui | Payant depuis SafqaDesk | Ses modèles gratuits sont réservés à son propre client. |
| Autre compatible OpenAI | au choix | Oui | — | Toute adresse qui accepte `/chat/completions` en `https`. |

- **« Lister les modèles »** lit `/models` du service ; **« Test »** envoie une
  requête de 8 tokens sans aucun texte de document.
- La clé est chiffrée avec **Windows DPAPI** (utilisateur courant uniquement) et
  n'est jamais renvoyée par l'API.
- Un service externe exige `https://` et la case d'accord cochée.
- Enveloppes : `SAFQA_LLM_BASE_URL` / `SAFQA_LLM_MODEL` / `SAFQA_LLM_API_KEY`
  passent avant le panneau (scripts, tests).

### 3.4 Six langues et thèmes

| Langue | Remarque |
|---|---|
| العربية | Interface de droite à gauche, police Al Jazeera / Dubai |
| 中文 | — |
| English | — |
| Français | Langue par défaut des réponses du serveur |
| Русский | — |
| Español | — |

Le serveur garde les textes français et envoie des **codes** (`answer_code`,
`warning_code`, `code` + `params` sur les constats) que `static/i18n.js`
traduit côté navigateur. Trois thèmes (clair, nuit, bleu) appliqués avant le
premier rendu, mémorisés dans `localStorage`.

### 3.5 Lectures des scans (optionnel)

Une annexe scannée n'a pas de couche texte : SafqaDesk le dit (« 6 p. scannées
— non lues ») au lieu de faire semblant. Si vous le souhaitez, le lecteur cloud
**LandingAI ADE** peut prendre le relais :

- accord explicite + votre clé (DPAPI), région US ou EU ;
- tout le PDF envoyé par parts de 100 pages, **1 000 pages maximum** ;
- 3 crédits par page (compteur affiché), boîtes normalisées converties en points
  PDF, tableaux HTML en lignes `a | b | c` ;
- **le BPDE est refusé avant tout appel** — les prix ne partent jamais ;
- une erreur (clé refusée, crédits épuisés, limite, réseau) laisse les anciens
  passages intacts.

### 3.6 Robustesse sur les gros PDF

- Lecture dans un **processus enfant** : si PyMuPDF segfaulte ou bloque sur une
  page (plus de 60 s), seul l'enfant meurt. La page est relue avec pdfplumber,
  sinon elle est listée comme illisible — rien n'est sauté en silence.
  (Constaté sur un guide de 207 pages de l'EHTP qui tuait le serveur entier.)
- Pages quasi vides : deuxième lecture pdfplumber avant de conclure « scanné »
  (PyMuPDF 2.2, empaqueté dans l'exécutant, rend vide certaines pages texte).
- **Index conservé entre deux questions** : reconstruire le BM25 d'un CPS de
  400 pages prend ~380 ms ; l'index gardé en mémoire fait descendre une question
  à **~10 ms**.

## 4. Comparatif

| | **SafqaDesk** | Service IA en ligne | Relecture manuelle |
|---|---|---|---|
| Où vont vos documents | Rien ne quitte le PC en mode local | Envoyés au fournisseur du service | Rien, mais rien ne répond non plus |
| Réponse avec source | Page + article + passage surligné, citations contrôlées | Souvent sans source vérifiable | Chercher à la main |
| Audit du BPDE | 8 règles, export Excel avec formules | Non | Recalcul à la main |
| Prix du bordereau | **Jamais** envoyés à un modèle externe | Dépend du service | — |
| Sans Internet | Oui (mode local, défaut) | Non | Oui |
| Gros dossiers (400+ p.) | Index local, ~10 ms par question après indexation | Limites de contexte | Lecture intégrale |
| Coût d'usage | Aucun abonnement : ça tourne sur votre PC | Abonnement ou quota | Heures de métreur |
| Langues de l'interface | 6 langues ONU, y compris l'arabe RTL | Variable | — |

## 5. Vos documents partent-ils quelque part ?

| Action | Mode local (défaut) | Ollama | Service externe (accord requis) | LandingAI |
|---|---|---|---|---|
| Question + extraits RC/CPS | Non | Non | Oui | — |
| Dossier entier (CAG) | Non | Non | Oui (BPDE exclu) | — |
| Extraits du BPDE (prix) | **Jamais** | **Jamais** | **Jamais** | **Jamais** (refus côté serveur) |
| Votre clé API | — | — | Chiffrée DPAPI, jamais renvoyée | Chiffrée DPAPI |
| Le PDF complet | Non | Non | Non | Oui, par parts de 100 p. |

## 6. Installation

### Option A — installateur Windows

Téléchargez `SafqaDesk-Setup-0.1.1.exe` (onglet *Releases*), lancez-le.
Installation par utilisateur, **sans administrateur**. Le wizard existe dans les
six langues ; la langue choisie devient celle de l'application. Les dossiers dans
`%USERPROFILE%\SafqaDesk_Dossiers` survivent à la désinstallation.
L'installateur n'est pas signé : SmartScreen affichera un avertissement.

### Option B — depuis les sources

```
pip install -r requirements.txt
run.bat                                # ou : python -m safqadesk.server
```

Le serveur s'ouvre sur `http://127.0.0.1:8765/` (port `--port` pour changer).

### Vérifier

```
python samples/make_samples.py         # DCE de démonstration fictif dans samples/demo_dce/
python -m pytest -q                    # 108 tests
python -m safqadesk.evaluate <dossier> samples/golden_demo.jsonl   # hit@1, hit@k, MRR
```

### Construire l'installateur

```
packaging\build_installer.bat
```

Inno Setup 6.5+ requis (`%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`).
Le script crée un venv propre, empaquette avec PyInstaller, puis produit
`build\installer\SafqaDesk-Setup-0.1.1.exe`.

## 7. Comment nommer ses fichiers

Le type de pièce est déduit du nom du fichier :

| Nom du fichier | Pièce reconnue |
|---|---|
| `RC…` / `Règlement…` | Règlement de la Consultation |
| `CPS…` / `CCTP…` / `Cahier…` | Cahier des Prescriptions Spéciales |
| `BPDE…` / `Bordereau…` / `DQE…` | Bordereau des Prix |
| tout autre | Autre (indexé quand même) |

## 8. Limites connues

Honneteté d'un MVP : pas d'OCR local (les pages scannées sont listées, pas
lues — voir §3.5 pour LandingAI), pas d'entrée Word/Excel, pas de traitement
spécifique à l'arabe au-delà de l'affichage, pas de graphe de connaissances,
pas de fiches fournisseurs, pas de code signé.

## 9. Architecture en bref

![Architecture](docs/architecture_safqadesk.png)

| Chemin | Rôle |
|---|---|
| `safqadesk/ingest.py` | PDF → passages par page avec zones (bboxes) et numéro d'article ; rendu de page avec surlignage |
| `safqadesk/search.py` | BM25 + normalisation française |
| `safqadesk/answer.py` | Réponse extractive ou synthèse IA avec contrôle des citations |
| `safqadesk/bpde.py` | Extraction du BPDE, règles d'audit, export xlsx |
| `safqadesk/store.py` | Dossiers sous `SAFQA_HOME` |
| `safqadesk/server.py` | FastAPI sur 127.0.0.1 + interface statique |
| `safqadesk/settings.py` | Réglages du modèle (clé chiffrée DPAPI) |
| `safqadesk/ade.py` | Lecteur cloud optionnel LandingAI |
| `safqadesk/evaluate.py` | Métriques de récupération sur jeu de référence |
| `safqadesk/static/` | Interface HTML/CSS/JS sans build ; `i18n.js` tient les six langues |
| `packaging/` | Launcher, icône, script Inno Setup, texts du wizard |
| `samples/` | Générateur de DCE fictif + jeu de questions de référence |
| `tests/` | Suite pytest (108 tests) |

Détail d'implémentation pour les développeurs : **[README_DEV.md](README_DEV.md)** (en anglais).

## 10. Participer

SafqaDesk est en phase de test. Pour essayer, signaler un bug ou proposer une
fonction : ouvrez une **[issue](https://github.com/Youssef-AMARZOU/SafqaDesk_RAG/issues)**.
Les retours les plus utiles portent sur de vrais DCE : fichiers multi-pages,
bordereaux sans filets, annexes scannées.

Historique des versions : [CHANGELOG.md](CHANGELOG.md).
