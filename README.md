# AppGen — une présence en ligne → une app mobile GoodBarber

> Défi n°3 GoodBarber · Hackathon des 10 et 11 décembre 2026
> « Créer une application GoodBarber clés en main, à partir d'une présence en ligne. »

On tape **un nom** (et, si on veut, une phrase de description). L'agent cherche partout sur le web,
comprend l'activité et ses publics, propose une identité visuelle, organise les rubriques, sélectionne
et réécrit les contenus, fait relire le tout par un **jury d'IA**, puis **crée réellement l'app dans GoodBarber**
via le serveur MCP officiel. L'aperçu s'ouvre sur téléphone grâce à un QR code.

![Écran d'accueil](docs/img/formulaire-simple.jpg)

---

## Sommaire

1. [Le défi](#1-le-défi)
2. [Fonctionnalités](#2-fonctionnalités)
3. [Le parcours dans l'interface](#3-le-parcours-dans-linterface)
4. [Architecture](#4-architecture)
5. [Le pipeline en 6 étapes](#5-le-pipeline-en-6-étapes)
6. [IA : fournisseurs et secours](#6-ia--fournisseurs-et-secours)
7. [Juges IA avant publication](#7-juges-ia-avant-publication)
8. [Règles de design](#8-règles-de-design)
9. [Publication dans GoodBarber (MCP)](#9-publication-dans-goodbarber-mcp)
10. [Installation (Windows / PowerShell)](#10-installation-windows--powershell)
11. [Configuration `.env`](#11-configuration-env)
12. [Connexion au MCP GoodBarber](#12-connexion-au-mcp-goodbarber)
13. [Ligne de commande](#13-ligne-de-commande)
14. [API HTTP](#14-api-http)
15. [Tests](#15-tests)
16. [Exemples réels](#16-exemples-réels)
17. [Limites connues](#17-limites-connues)
18. [Prochaines étapes](#18-prochaines-étapes)
19. [Organisation du code et de l'équipe](#19-organisation-du-code-et-de-léquipe)

---

## 1. Le défi

> Concevoir et développer un système réutilisable qui prend en entrée un nom, une description, un lien ou un
> ensemble de références. Il devra identifier et exploiter les sources accessibles et pertinentes : site web,
> réseaux sociaux, annuaires, articles, données ouvertes ou autres. À partir de cela, le système devra comprendre
> l'activité et ses publics, trouver ou proposer une identité visuelle, organiser les rubriques, sélectionner ou
> enrichir les contenus et créer effectivement l'application dans GoodBarber.

Ce qui rend le sujet difficile :

- **Trouver la bonne entité** : homonymes (« Mare Vivu » existe aussi au Vietnam), fautes de frappe (« vita liberta »).
- **Des sources hétérogènes** : sites statiques ou très JavaScript, RSS, réseaux sociaux, annuaires, registre SIRENE.
- **Ne rien inventer** : une app vitrine doit rester fidèle aux prix, horaires et adresses publiés.
- **Créer pour de vrai** : piloter GoodBarber (pages, blocs d'accueil, palette, catégories, contraintes d'images).

### La règle produit

**Le client ne donne qu'un nom et, s'il le souhaite, une description.** Pas de choix de type, pas de champ
« site web » ou « Instagram » obligatoire : l'agent trouve lui-même le type d'activité, la ville, le site officiel,
les réseaux, l'adresse, les images et les vidéos. Le type détecté est affiché dans les résultats.

---

## 2. Fonctionnalités

| | |
|---|---|
| 🔎 **Collecte** | Recherche web (Tavily, Serper ou Brave), crawl du site officiel, flux RSS du blog, réseaux sociaux, presse, annuaires, SIRENE, géocodage OpenStreetMap, recherche d'images |
| 🧭 **Désambiguïsation** | Homonymes étrangers écartés, faute de frappe détectée (« Vous vouliez dire… ? »), réponse libre comprise |
| 🧠 **Compréhension** | Catégorie, publics et besoins, ton, faits clés, nom d'app et accroche ; 12 types d'activité avec rubriques métier |
| 🎨 **Identité visuelle** | Palette du logo et du site, couleur de marque, accent distinct, contrastes WCAG AA, polices |
| 🗂️ **Rubriques et contenus** | 4 à 8 rubriques, articles, vidéos, galerie, carte, agenda, pages réécrites courtes, filtres qualité |
| 📐 **Règles de design** | Un fichier de règles lu par les IA et appliqué par le code |
| ⚖️ **Juges IA** | Panel multi-modèles avant publication : notes, vote à la majorité, corrections, feu vert ou question |
| 🚀 **Publication** | Via le MCP officiel GoodBarber : nom, palette, pages, contenus, accueil, nettoyage, lien d'aperçu |
| 🔁 **Multi-IA** | Claude, Groq, OpenRouter, Gemini, OpenAI-compatible, avec secours automatiques ; mode heuristique sans clé |
| 🖥️ **Interface** | Next.js : radar des sources, étapes en direct (SSE), questions de l'agent, bouton Arrêter, aperçu + QR code, 4 thèmes |
| 🧪 **Démo robuste** | Cache par étape, « Tester sans publier », « Repartir de zéro », dry-run sans clé, tests hors ligne |

---

## 3. Le parcours dans l'interface

1. **Saisir** le nom (« Vita Liberté Ajaccio ») et, au choix, une phrase de contexte. La ville est détectée dans le texte.
2. **Choisir le mode** :
   - **Tester sans publier** : tout le pipeline tourne, l'app GoodBarber reste intacte ;
   - **Repartir de zéro** : ignore le cache et recalcule toutes les étapes.
3. **Lancer l'agent** : le radar « L'agent regarde… » affiche chaque site lu, la barre de progression suit les étapes,
   le journal défile en direct.
4. **Répondre** si l'agent a un doute (homonyme, rien trouvé, juges bloquants) : réponses en un clic ou réponse libre.
5. **Arrêter** à tout moment : le run s'interrompt proprement entre deux étapes.
6. **Lire les résultats** dans les onglets **Analyse**, **Rubriques**, **Juges IA** (note sur 10), **GoodBarber**, **Sources**.
7. **Ouvrir l'aperçu** : maquette téléphone générée, plus le lien d'aperçu GoodBarber réel et son **QR code**.

| L'agent pose une question | L'agent au travail |
|---|---|
| ![Question de l'agent](docs/img/question-agent.jpg) | ![Radar et étapes](docs/img/theme-terracotta-2.jpg) |

**Quatre thèmes d'interface** : Méditerranée (par défaut), Éditorial, Corse maquis, Agent néon, partageables par l'URL
(`http://localhost:3000/?theme=neon`).

<details><summary>Voir les 4 thèmes</summary>

![Comparaison des thèmes](docs/img/themes-comparaison.jpg)
</details>

---

## 4. Architecture

```mermaid
flowchart TD
    UI["Interface Next.js (web/)<br/>saisie · radar · étapes en direct · questions · aperçu + QR"]
    API["API FastAPI (api.py)<br/>runs en tâche de fond · SSE · réponses · arrêt · aperçus"]
    P["Pipeline (gbgen/pipeline.py)"]
    S["sources/<br/>recherche, crawl, RSS, SIRENE, géoloc"]
    AI["ai/<br/>analyse, rubriques, réécriture<br/>couche LLM multi-fournisseurs"]
    ID["identity/<br/>palette, contrastes, polices"]
    DR["design_rules.md / .py"]
    J["judge.py<br/>panel d'IA, vote, corrections"]
    GB["goodbarber/<br/>client MCP + adaptateur"]
    C[("runs/run_id/*.json<br/>cache par étape")]
    WEB["Web : Tavily / Serper / Brave<br/>sites, réseaux, presse, annuaires"]
    OD["Données ouvertes : SIRENE, OpenStreetMap"]
    LLM["Fournisseurs d'IA : Claude, Groq,<br/>OpenRouter, Gemini, OpenAI-compatible, Mistral"]
    MCP["Serveur MCP GoodBarber<br/>OAuth 2.1 + PKCE · 34 outils"]

    UI -- "POST /runs · SSE /events · /answer · /cancel" --> API
    API --> P
    P --> S & AI & ID & DR & J & GB
    P <--> C
    S --> WEB & OD
    AI --> LLM
    J --> LLM
    GB --> MCP
```

Tout aboutit dans un seul contrat de données, **`AppPlan`** (`gbgen/models.py`) : entrée, profil, identité,
rubriques, contenus (avec URL source ou marque « rédigé par l'IA »), avertissements.

---

## 5. Le pipeline en 6 étapes

```mermaid
flowchart LR
    A["0 · Préparation<br/>ville détectée"] --> B["1 · Sources"] --> C["2 · Analyse"] --> D["3 · Identité"] --> E["4 · Rubriques"] --> F["5 · Juges IA"] --> G["6 · GoodBarber"]
```

Chaque étape est mise en cache dans `runs/<run_id>/`. Relancer le même nom reprend les étapes déjà faites ;
« Repartir de zéro » (ou `--fresh`) vide le cache.

| Étape | Ce qui se passe | Fichiers |
|---|---|---|
| **0 · Préparation** | La ville est extraite du nom ou de la description (« … à Corte ») et retirée du nom. | `input.json` |
| **1 · Collecte** | Recherches ciblées (nom exact, nom + ville, avis, actualité, `site:instagram.com`, `site:facebook.com`, `site:youtube.com`, « site officiel »), choix du site officiel (question si doute), crawl depuis l'accueil (Playwright en option), JSON-LD, balises og, `theme-color`, flux RSS, réseaux, presse, SIRENE. Homonymes étrangers filtrés. Si rien n'est trouvé, l'agent demande un indice et réessaie une fois ; il n'envoie jamais une app vide. | `evidence.json` |
| **2 · Compréhension** | L'IA renvoie un JSON validé (Pydantic) : catégorie, résumé, activités, publics et besoins, ton, faits clés, nom d'app, accroche, polices. Sans IA : heuristique par mots-clés. | `analysis.json` |
| **3 · Identité** | Couleurs du logo (ColorThief) et du site, score de couleur de marque, accent distinct, fond neutre, contrastes WCAG, polices. Marquée trouvée / proposée / mixte. | `identity.json` |
| **4 · Rubriques** | L'IA organise les sections ; les rubriques métier du type sont ajoutées si une page source existe ; enrichissement (blog, vidéos, galerie, images) ; pages réécrites courtes ; filtre des faits divers ; règles de design appliquées ; maquette téléphone. | `sections.json`, `sections_final.json`, `app_plan.json`, `preview.html` |
| **5 · Juges** | Panel d'IA : notes, retraits et corrections votés à la majorité, seconde lecture, feu vert ou question bloquante. | `judge.json`, `app_plan_brut.json` |
| **6 · Publication** | Nettoyage final, images vérifiées, puis l'adaptateur MCP pousse l'app et récupère le lien d'aperçu. | `goodbarber_result.json`, `mcp_debug.json` |

### Types d'activité et rubriques métier

| Type | Rubriques incontournables (si une page source existe) |
|---|---|
| Salle de sport, club | Tarifs & abonnements · Horaires · Planning des cours · Coachs · Essai gratuit |
| Restaurant | La carte · Horaires · Réserver |
| Café | La carte · Horaires |
| Hôtel | Chambres · Tarifs · Services · Réserver |
| Tourisme | Activités · Tarifs · Réserver |
| Commerce | Produits · Horaires |
| Association | Adhérer · Nos actions |
| Santé | Soins · Horaires |
| Mairie | Démarches |
| Culture, festival | Programme · Billetterie · Infos pratiques |
| Artiste, personnalité | Concerts & dates |
| Marque, industrie | Collections · Notre histoire |

### Filtres de qualité

- Jamais de faits divers (décès, accidents, procès) dans une app vitrine.
- Pages de liste (pagination, tags, auteurs) jamais publiées telles quelles.
- Entités HTML décodées, doublons de textes et de photos supprimés.
- Photos de financeurs et partenaires écartées ; badges App Store, logos et visuels pleins de texte refusés comme photos.
- Image d'article refusée (format, taille, lien Instagram signé) : image trouvée par la recherche d'images Serper, sinon photo de repli prise ailleurs dans l'app.

---

## 6. IA : fournisseurs et secours

Toute la couche IA passe par une seule fonction, `structured(modèle Pydantic, consigne, texte)` (`gbgen/ai/llm.py`),
qui renvoie un JSON validé. Derrière, les fournisseurs dont la clé est renseignée sont essayés dans l'ordre :
si l'un échoue (indisponible, quota, réponse vide), le suivant prend le relais.

```mermaid
flowchart LR
    C["Claude<br/>ANTHROPIC_API_KEY"] --> G["Groq<br/>GPT-OSS 120B → Qwen → GPT-OSS 20B"] --> O["OpenRouter<br/>meilleur modèle :free"] --> Ge["Gemini<br/>+ modèles de secours"] --> OA["OpenAI-compatible<br/>OpenAI, Mistral, Ollama…"] --> H["Heuristique<br/>sans clé"]
```

- `LLM_PROVIDER` force le fournisseur principal (`anthropic`, `groq`, `openrouter`, `gemini`, `openai`) ; les autres restent en secours.
- **Offres gratuites** : pour Groq (≈ 8 000 jetons/minute), la consigne est dimensionnée avant l'envoi (sources raccourcies,
  budget de sortie ajusté) ; en cas de quota, on attend le délai indiqué par le fournisseur.
- Toutes les erreurs complètes sont écrites dans `runs/<id>/llm_errors.log`.

| Moment | Rôle de l'IA |
|---|---|
| Étape 2 | Comprendre l'activité, les publics, le ton |
| Étape 4 | Organiser les rubriques, sélectionner les contenus, réécrire les pages |
| Étape 5 | Juger, corriger, autoriser la publication |

---

## 7. Juges IA avant publication

LLM-as-a-judge, placé **avant** GoodBarber. Plusieurs modèles de familles différentes relisent les sources et tout le plan,
chaque élément ayant un identifiant (`S3.2` = rubrique 3, élément 2).

```mermaid
flowchart TD
    D["Dossier : sources + plan complet"] --> E["1 · Contrôle en parallèle<br/>7 critères notés de 1 à 10"]
    E --> V["2 · Vote à la majorité<br/>retraits et corrections"]
    V --> R["3 · Seconde lecture<br/>note avant / après, désaccords"]
    R --> OK{"Majorité bloquante ?"}
    OK -- non --> P["Publication"]
    OK -- oui --> Q["Question : Publier quand même / Ne pas publier"]
```

| Critère | Ce qui est vérifié |
|---|---|
| Bonne entité | Même nom, lieu, activité ; pas d'homonyme |
| Fidélité | Aucun prix, horaire, adresse ou chiffre inventé |
| Traçabilité | Source pour le contenu collecté, marque [IA] pour le rédigé |
| Mise en forme | Titres propres, pas de « Lire la suite », pas de doublons |
| Personnalisation | Propre à cette entité, pas un modèle générique |
| Pertinence des rubriques | Utiles aux publics ciblés |
| Règles de design | Palette, contrastes, longueurs, 4 à 8 rubriques |

- Un retrait (homonyme, hors sujet, doublon) n'est appliqué que si **la majorité** le veut.
- Une correction est un remplacement exact, **refusée si elle ajoute un chiffre** absent des sources.
- Rapport dans `runs/<id>/judge.json` et l'onglet « Juges IA » ; plan d'avant dans `app_plan_brut.json`.
- Un juge sans clé est ignoré, un juge trop lent est ignoré (`JUDGE_TIMEOUT`), un panel en panne ne bloque pas la démo.

| Juge (id) | Clé | Modèle par défaut |
|---|---|---|
| `claude` | `ANTHROPIC_API_KEY` | `JUDGE_CLAUDE_MODEL` |
| `gemini` | `GOOGLE_API_KEY` | `JUDGE_GEMINI_MODEL` |
| `llama` (modèle ouvert sur Groq) | `GROQ_API_KEY` | `qwen/qwen3.8-27b` ou le meilleur modèle ouvert servi |
| `gptoss` | `GROQ_API_KEY` | `openai/gpt-oss-120b` |
| `mistral` | `MISTRAL_API_KEY` | `mistral-small-latest` |
| `openrouter` | `OPENROUTER_API_KEY` | meilleur modèle gratuit du moment |

---

## 8. Règles de design

Les règles vivent dans [`gbgen/design_rules.md`](gbgen/design_rules.md) et sont injectées dans les consignes de l'identité,
des rubriques, de la réécriture et des juges. Les seuils sont des constantes en haut de
[`gbgen/design_rules.py`](gbgen/design_rules.py), qui les applique aussi dans le code (`fix_identity`, `fix_texts`,
`fix_structure`, `audit`), avant et après les juges. **Changer un seuil = changer une constante** : le texte lu par les IA suit.

| Domaine | Règle | Seuil |
|---|---|---|
| Couleurs | Contraste texte courant / lecture visé / gros titres | 4,5:1 / 7:1 / 3:1 |
| Couleurs | Écart de teinte accent / marque ; fond clair et neutre | ≥ 35° |
| Typographie | Familles de polices ; texte en sans-serif lisible | 2 au plus |
| Textes | Nom d'app / accroche / titre d'onglet | 30 / 60 / 18 caractères |
| Textes | Titre d'élément / résumé / paragraphe | 70 / 160 / 320 car. (3 phrases) |
| Textes | Page : accroche, 3 à 6 points, un seul appel à l'action | 1 400 car. |
| Images | Photo minimale ; bandeau d'accueil en paysage | 400×250 ; ≥ 800 px, ratio 1,2 à 2,2 |
| Structure | Rubriques (accueil compris), une rubrique par rôle | 4 à 8 |
| Structure | Éléments par liste / photos de galerie / blocs d'accueil | 3 à 30 / ≥ 6 / 3 à 6 |

Côté GoodBarber, l'adaptateur repeint aussi les couleurs du modèle que la palette ne couvre pas (`guard_color`) :
un fond de lecture coloré devient blanc, un texte peu lisible devient quasi-noir.

---

## 9. Publication dans GoodBarber (MCP)

L'étape 6 passe par le serveur MCP officiel `https://mcp.goodbarber.dev/v2/<app_id>/mcp` (HTTP streamable, OAuth 2.1
avec enregistrement dynamique et PKCE, 34 outils `myapp_*` et `content_*`).

Ce que fait l'adaptateur (`gbgen/goodbarber/mcp_adapter.py`), dans l'ordre :

1. **Retrouver l'app** et ses pages (`myapp_get_app`).
2. **Design** : nom de l'app, palette, polices, logo si URL publique (`myapp_change`, en lot puis un par un si refus).
3. **Pages** : une page par rubrique dans le menu (`myapp_add`) ; une rubrique sans contenu n'est pas créée.
4. **Contenus** (`content_add`) : articles dans la bonne catégorie, vidéos par catégorie, lieux géocodés sur la carte,
   galerie, pages « À propos » en blocs texte et photo, liens réseaux sociaux.
5. **Nettoyage** : anciens blocs de page supprimés, photos dédoublonnées, contenus sensibles dépubliés, pages du modèle de départ masquées.
6. **Accueil** : bandeau (photos paysage, nom, accroche, bouton principal adapté à l'activité), puis blocs vers les rubriques clés.
7. **Aperçu** : lien `myapp_get_preview`, renvoyé à l'interface avec son QR code.

| Rubrique du plan | Page GoodBarber |
|---|---|
| Articles, blog, actus | Section articles + catégories |
| Agenda | Événements (fuseau Paris) |
| Carte, nous trouver | Carte avec lieux géocodés |
| Galerie | Galerie photo |
| Vidéos | Section vidéos (YouTube) |
| Page (tarifs, à propos…) | Page à blocs |
| Contact | Contact, appel en un clic |
| Réseaux | Liens Instagram, Facebook… |

Les changements de design et de structure restent **en brouillon** jusqu'au bouton **Publier** du back-office ;
le contenu est visible tout de suite. Sans connexion, on reste en **dry-run** (plan, guide de configuration,
flux RSS par rubrique et maquette écrits dans `runs/<id>/`).

---

## 10. Installation (Windows / PowerShell)

Prérequis : **Git**, **Python 3.11+**, **Node.js 20+**. Une commande par ligne.

### 10.1 Récupérer le code

```powershell
git clone https://github.com/yassvr/goodbarber-app-generator
cd goodbarber-app-generator
```

### 10.2 Environnement Python

```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

`Set-ExecutionPolicy` n'est à faire qu'une fois, si Windows bloque l'activation du venv.

Facultatif, pour les sites très JavaScript :

```powershell
pip install playwright
playwright install chromium
```

### 10.3 Les clés

```powershell
Copy-Item .env.example .env
notepad .env
```

Mettre les clés dans `.env` (voir la [section 11](#11-configuration-env)), **jamais dans le code**. `.env` n'est pas commité.

### 10.4 Connexion à GoodBarber (une fois)

```powershell
python gb_mcp.py login
```

Détails dans la [section 12](#12-connexion-au-mcp-goodbarber).

### 10.5 Lancer l'API (fenêtre PowerShell n°1, venv activé, à la racine)

```powershell
uvicorn api:app --port 8000 --reload --reload-exclude web --reload-exclude runs
```

Les `--reload-exclude` évitent que le serveur redémarre pendant un run quand `web/` ou `runs/` changent.

### 10.6 Lancer l'interface (fenêtre PowerShell n°2)

```powershell
cd web
npm install
npm run dev
```

Puis ouvrir **http://localhost:3000**. L'adresse de l'API se règle dans `web/.env.local` :
`NEXT_PUBLIC_API_URL=http://localhost:8000` (valeur par défaut).

### 10.7 Mettre à jour

```powershell
git pull
pip install -r requirements.txt
```

Puis relancer `uvicorn` (quand aucun run n'est en cours) et recharger la page avec **Ctrl+F5**.

<details><summary>macOS / Linux</summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && cp .env.example .env
uvicorn api:app --port 8000 --reload --reload-exclude web --reload-exclude runs
cd web && npm install && npm run dev
```
</details>

> Sans aucune clé, tout tourne quand même : analyse heuristique et GoodBarber en dry-run.

---

## 11. Configuration `.env`

Toutes les variables sont facultatives ; un service sans clé est simplement ignoré.

### IA principale et secours

| Variable | Rôle |
|---|---|
| `ANTHROPIC_API_KEY` | Claude (payant). Renseignée = IA principale, les autres en secours |
| `LLM_MODEL` | Modèle Claude (ex. `claude-sonnet-5-5`) |
| `ANTHROPIC_EFFORT` | `low`, `medium`, `high` : coût contre soin |
| `GOOGLE_API_KEY` (ou `GEMINI_API_KEY`) | Gemini, clé gratuite sur aistudio.google.com |
| `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL` | Modèle Gemini et modèles de secours (liste séparée par des virgules) |
| `GROQ_API_KEY` | Groq, gratuit (console.groq.com) |
| `GROQ_MODEL`, `GROQ_FALLBACK_MODELS` | Défaut `openai/gpt-oss-120b`, secours `qwen/qwen3.8-27b,openai/gpt-oss-20b` |
| `GROQ_TPM` | Limite de jetons par minute utilisée pour dimensionner les consignes (8000) |
| `OPENROUTER_API_KEY` | OpenRouter, modèles gratuits (openrouter.ai/keys) |
| `OPENROUTER_MODEL`, `OPENROUTER_FALLBACK_MODELS` | Vide = le meilleur modèle `:free` du moment est choisi |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL` | OpenAI ou tout service compatible (Mistral, Ollama…) |
| `MISTRAL_API_KEY` | Mistral, offre Experiment gratuite (console.mistral.ai) ; utilisé comme juge |
| `LLM_PROVIDER` | Force le principal : `anthropic`, `groq`, `openrouter`, `gemini`, `openai` |

### Juges

| Variable | Rôle |
|---|---|
| `JUDGES` | Composition du panel, ex. `claude,gemini,llama,mistral,gptoss,openrouter` |
| `JUDGE_CLAUDE_MODEL`, `JUDGE_GEMINI_MODEL`, `JUDGE_LLAMA_MODEL`, `JUDGE_GPTOSS_MODEL`, `JUDGE_MISTRAL_MODEL`, `JUDGE_OPENROUTER_MODEL` | Modèle de chaque juge |
| `JUDGE_GATE` | `1` (défaut) : juges avant publication ; `0` : publier sans juges |
| `JUDGE_REJUDGE` | `1` (défaut) : seconde lecture après corrections ; `0` : plus rapide |
| `JUDGE_TIMEOUT` | Secondes max par juge (60) |

### Recherche web

| Variable | Rôle |
|---|---|
| `TAVILY_API_KEY` | Tavily (le premier fournisseur renseigné l'emporte : tavily, serper, brave) |
| `SERPER_API_KEY` | Serper ; fournit aussi la recherche d'images (bandeau, galerie, articles) |
| `BRAVE_API_KEY` | Brave Search |

### GoodBarber

| Variable | Rôle |
|---|---|
| `GOODBARBER_MCP` | `auto` (défaut) : MCP si connecté, sinon dry-run |
| `GOODBARBER_APP_ID` | Id de l'app (dans l'adresse `https://mcp.goodbarber.dev/v2/<id>/mcp`) |
| `GOODBARBER_MCP_URL` | Forcer une autre adresse de serveur MCP |
| `GOODBARBER_CREATE_APP` | `1` = app neuve à chaque run (pas encore disponible sur notre compte) |
| `GOODBARBER_GENERATED_STATUS` | `published` ou `draft` pour les textes rédigés par l'IA |
| `GOODBARBER_MARK_PROVENANCE` | Mention de provenance en bas des contenus |
| `GOODBARBER_HIDE_TEMPLATE` | `1` : masque les pages et blocs du modèle de départ |
| `GOODBARBER_MAX_ITEMS` | Éléments max par rubrique (12) |
| `GOODBARBER_OAUTH_PORT` | Port local du retour OAuth (8765) |

### Divers

| Variable | Rôle |
|---|---|
| `RUNS_DIR` | Dossier des runs (défaut `runs/`) |
| `MAX_PAGES` | Pages du site explorées (12) |
| `HTTP_TIMEOUT` | Délai des requêtes HTTP en secondes (15) |

---

## 12. Connexion au MCP GoodBarber

1. Créer une app GoodBarber (essai gratuit) : il n'existe pas d'outil pour créer une app depuis notre compte, on en crée donc une vierge une fois.
2. Dans le back-office : page **Serveur MCP & API Publique**. Noter l'adresse `https://mcp.goodbarber.dev/v2/<id>/mcp`
   et mettre `<id>` dans `GOODBARBER_APP_ID`. Créer un jeu de clés pour obtenir la **clé Public API**.
3. Se connecter une fois :

   ```powershell
   python gb_mcp.py login
   ```

   Le navigateur s'ouvre, on colle la clé Public API et on valide. Les jetons sont stockés dans `.goodbarber_oauth.json` (non commité).
4. Vérifier :

   ```powershell
   python gb_mcp.py app
   python gb_mcp.py tools
   ```

   `app` liste les pages de l'app, `tools` écrit les schémas des 34 outils dans `runs/mcp_tools.json`.

Chaque run (interface, API ou CLI) publie ensuite dans cette app.

---

## 13. Ligne de commande

```powershell
python cli.py "Vita Liberté" --city Corte
python cli.py "U Fornu" --url https://exemple.fr --desc "Restaurant de pizzas au feu de bois" --fresh
python cli.py "Mare Vivu" --no-publish --judge
start runs\<run_id>\preview.html
```

| Option | Rôle |
|---|---|
| `--desc` | Description libre |
| `--url`, `--city`, `--ref` | Indices facultatifs (site, ville, référence répétable) |
| `--fresh` | Ignore le cache |
| `--no-publish` | Test sans publier |
| `--judge` | Fait noter l'app par le panel de juges |

Juges seuls :

```powershell
python judge.py --list
python judge.py --last
python judge.py <run_id> --judges llama,mistral
```

GoodBarber :

```powershell
python gb_mcp.py publish <run_id>
python gb_mcp.py call content_get '{"type":"section","section_type":"article"}'
```

---

## 14. API HTTP

| Route | Rôle |
|---|---|
| `POST /runs` | Lancer un run : `{name, description, publish, fresh, ...}` → `{run_id}` |
| `GET /runs/{id}/events` | Journal en direct (SSE), puis `event: done` |
| `POST /runs/{id}/answer` | Répondre à une question de l'agent |
| `POST /runs/{id}/cancel` | Arrêter le run |
| `GET /runs/{id}/status` | État du run |
| `GET /runs/{id}` | Plan de l'app (`app_plan.json`) |
| `GET /runs/{id}/preview` | Maquette téléphone |
| `GET /runs/{id}/setup` | Guide de configuration GoodBarber (dry-run) |
| `GET /runs/{id}/result` | Résultat de la publication |
| `GET /runs/{id}/gbpreview`, `/gbpreview-qr.svg` | Lien d'aperçu GoodBarber et son QR code |
| `GET /judges` | Panel de juges disponible |
| `GET` / `POST /runs/{id}/judge` | Rapport des juges, nouvelle évaluation |
| `GET /feeds/{id}/{section}.xml` | Flux RSS d'une rubrique (secours) |
| `GET /guess?q=` | Devine le type d'activité pendant la saisie |

---

## 15. Tests

```powershell
pytest -q
```

29 tests hors ligne (site de démonstration local dans `tests/fixture_site/`), sans réseau ni clé :
pipeline complet, règles de design, juges, adaptateur MCP, couche LLM compatible OpenAI.

---

## 16. Exemples réels

Lancements réels du 10 décembre 2026 dans notre app GoodBarber de test.

- **Mare Vivu** (association, Corse) : rubriques *Nos actions*, *Adhérer*, *Événements* ; couleurs lisibles (fonds blancs,
  bandeau bleu foncé, texte blanc) ; homonyme étranger écarté, photos de financeurs retirées.
- **Vita Liberté Corte** (salle de sport) : saisi « vita liberta » ; l'agent détecte la ville, trouve `vitaliberte.fr`
  et demande confirmation. Rubriques sport (Tarifs, Planning, articles). 51 anciens blocs effacés, aucun doublon.
  Note du jury d'IA : **8,4 / 10**.
- **CCA Corse Composites** (industrie) : *Collections* (4 articles), *Vidéos* (1 vidéo), *Nous trouver* (1 lieu avec photo),
  accueil sans bloc vide.

---

## 17. Limites connues

| Limite | Détail et contournement |
|---|---|
| Pas de création d'app par API | `myapp_propose` / `myapp_create` ne sont pas exposés pour notre compte : on crée une app vierge à la main, l'agent la remplit et la remodèle à chaque run. Le code de création existe (`GOODBARBER_CREATE_APP=1`). |
| Titre de l'en-tête de l'accueil | Le titre de l'accueil et la barre d'onglets ne sont pas modifiables par l'API : renommer l'accueil à la main (Structure > Accueil). L'interface le rappelle. |
| Design en brouillon | Visible après le bouton **Publier** du back-office ; le contenu est visible tout de suite. |
| Quotas des IA gratuites | Quota journalier Gemini, limite par minute Groq, modèles gratuits OpenRouter plus lents. Les secours absorbent les pannes, au prix de la durée. |
| Images | Liens Instagram signés qui expirent, formats refusés : image de remplacement. Droits à confirmer avec le client. |
| Sources | SIRENE couvre la France ; réseaux lus via la recherche web et les balises publiques, pas via leurs API. |
| Réseau | Le serveur MCP GoodBarber doit être joignable depuis la machine qui lance l'API. |

---

## 18. Prochaines étapes

- Création d'app de bout en bout dès que `myapp_create` est ouvert.
- Écran de validation humaine du plan avant publication.
- Mise en ligne de l'interface et de l'API.
- Synchronisation continue (nouveaux articles, événements, vidéos).
- Multilingue : français, anglais, corse.
- Nouvelles sources : avis, agendas culturels, billetteries, catalogues e-commerce.
- Jeu d'évaluation sur des dizaines d'activités et juge visuel sur captures de l'aperçu.

---

## 19. Organisation du code et de l'équipe

```
api.py            API FastAPI (runs, SSE, questions, aperçus)
cli.py            lancement en ligne de commande
judge.py          juges en ligne de commande
gb_mcp.py         connexion et outils GoodBarber MCP
gbgen/
  models.py       le contrat AppPlan (à modifier ensemble)
  pipeline.py     les 6 étapes
  sources/        recherche web, crawl, RSS, SIRENE, géolocalisation
  ai/             analyse, rubriques, réécriture ; llm.py = couche multi-fournisseurs
  identity/       palette, contrastes, polices
  design_rules.md règles lues par les IA ; design_rules.py = seuils et application
  judge.py        panel de juges
  content_filter.py  filtres de qualité, images
  goodbarber/     mcp_client.py (OAuth 2.1) et mcp_adapter.py (publication)
web/              interface Next.js 16, React 19, Tailwind CSS 4
tests/            tests hors ligne + site fixture
runs/             cache des runs (non commité)
```

| Rôle | Dossier |
|---|---|
| A · Collecte | `gbgen/sources/` |
| B · IA et juges | `gbgen/ai/`, `gbgen/judge.py` |
| C · GoodBarber | `gbgen/goodbarber/` |
| D · Identité et démo | `gbgen/identity/`, `gbgen/preview.py`, `web/` |

**Stack** : Python 3.11+, Pydantic 2, FastAPI, Uvicorn, httpx, BeautifulSoup 4, Playwright (option), ColorThief, Pillow,
SDK MCP Python, SDK Anthropic, API Gemini et compatibles OpenAI (Groq, OpenRouter, Mistral), Next.js, React, Tailwind CSS,
TypeScript, pytest.
