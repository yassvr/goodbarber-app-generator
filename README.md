# GoodBarber App Generator (hackathon MVP)

Donne un nom d'entreprise (+ description, lien, références) → l'outil collecte les sources,
comprend l'activité et les publics, propose une identité visuelle, organise les sections,
sélectionne le contenu et crée l'app dans GoodBarber.

```
BusinessInput ─► 1 sources ─► 2 analyse (IA) ─► 3 identité ─► 4 sections+contenu (IA) ─► 5 GoodBarber
                    │                                                                         │
                    └──────────── runs/<run_id>/*.json (cache par étape) ──────► app_plan.json ┘
```

## Démarrage (Windows / PowerShell)

Une commande par ligne :

```powershell
git clone https://github.com/yassvr/goodbarber-app-generator
cd goodbarber-app-generator
python -m venv .venv
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned   # une seule fois, si l'activation est bloquée
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env                                          # mettre les clés ici, jamais dans le code
python cli.py "U Fornu" --url https://exemple.fr --city Ajaccio
start runs\<run_id>\preview.html
pytest -q                                             # test hors ligne (site fixture, sans clés)
```

Front (Next.js, dossier `web/`), deux fenêtres PowerShell :

```powershell
# fenêtre 1 (venv activé, à la racine du repo)
# --reload surveille le code Python seulement : web/ et runs/ ne déclenchent pas de redémarrage pendant un run
uvicorn api:app --port 8000 --reload --reload-exclude web --reload-exclude runs
# fenêtre 2
cd web
npm install
npm run dev
# puis ouvrir http://localhost:3000
```
`web/.env.local` : `NEXT_PUBLIC_API_URL=http://localhost:8000` (valeur par défaut).

<details><summary>macOS / Linux</summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && cp .env.example .env
```
</details>

Sans aucune clé, tout tourne quand même : analyse heuristique + adaptateur GoodBarber en **dry-run**
(écrit `app_plan.json`, `goodbarber_setup.md`, flux RSS par section, `preview.html`).

## Répartition (4 personnes)

| Rôle | Dossier | À faire demain |
|---|---|---|
| A Collecte | `gbgen/sources/` | clé Tavily/Serper, Instagram/Facebook (og tags), Playwright pour sites JS, plus d'annuaires |
| B IA | `gbgen/ai/` | prompts, qualité du contenu, sections events/catalog, langue corse ? |
| C GoodBarber | `gbgen/goodbarber/` | connexion MCP (`gb_mcp.py login`), vérifier couleurs/polices/pages sur une vraie app |
| D Identité + démo | `gbgen/identity/`, `gbgen/preview.py`, `web/` | palettes, polices, aperçu, front de démo |

Le contrat entre tout le monde : `gbgen/models.py`. On le modifie ensemble.

## API

- `POST /runs` `{name, description, url, references[], city, fresh}` → `{run_id}`
- `GET /runs/{id}/events` : logs en direct (SSE), puis `event: done`
- `GET /runs/{id}` : app_plan.json · `GET /runs/{id}/preview` : maquette téléphone
- `GET /feeds/{id}/{section}.xml` : flux RSS à brancher dans une section RSS GoodBarber
- `GET /judges` : panel de juges IA · `POST /runs/{id}/judge` : nouvelle évaluation · `GET /runs/{id}/judge` : judge.json

## Juges IA (LLM-as-a-judge), avant publication

Étape 5 du pipeline, juste avant GoodBarber. Un panel de modèles **gratuits** de familles différentes
relit les sources collectées et tout le plan de l'app, chaque élément ayant un identifiant (S3.2) :

1. **Contrôle** : bonne entité (pas d'homonyme), fidélité aux sources, traçabilité source / IA,
   mise en forme, personnalisation, pertinence des rubriques, cohérence et UX, notés de 1 à 10.
2. **Corrections** : les retraits (contenu hors sujet, homonyme, doublon) voulus par la majorité des juges
   et les corrections de mise en forme (remplacement exact, refusé s'il ajoute un chiffre) sont appliqués au plan.
3. **Nouvelle note** après corrections (note avant / après), désaccords (écart ≥ 3) et faits suspects signalés.
4. **Feu vert** : si la majorité juge l'app bloquante (mauvaise entité...), l'agent pose la question
   « Publier quand même / Ne pas publier » au lieu de publier.

Rapport : `runs/<id>/judge.json` (plan avant corrections : `app_plan_brut.json`), onglet « Juges IA » de l'interface.
`JUDGE_GATE=0` pour publier sans les juges, `JUDGE_REJUDGE=0` pour sauter la seconde lecture.

| Juge | Clé (gratuite) | Modèle par défaut |
|---|---|---|
| Gemini | `GOOGLE_API_KEY` (aistudio.google.com) | `GEMINI_MODEL` |
| Modèle ouvert (Qwen, Llama...) | `GROQ_API_KEY` (console.groq.com) | `qwen/qwen3.8-27b`, ou le meilleur modèle ouvert servi par Groq pour la clé |
| GPT-OSS | `GROQ_API_KEY` | `openai/gpt-oss-120b` |
| Mistral | `MISTRAL_API_KEY` (console.mistral.ai, offre Experiment) | `mistral-small-latest` |

Un juge sans clé est ignoré. En ligne de commande :

```powershell
python judge.py --list
python judge.py --last
python judge.py <run_id> --judges llama,mistral   (évaluation seule, sans corriger)
```

## GoodBarber via MCP

L'étape 5 passe par le serveur MCP officiel `https://mcp.goodbarber.dev/v2/mcp` (OAuth 2.1, 34 outils).

1. Dans le back-office de l'app : page **Serveur MCP & API Publique**, noter l'adresse
   `https://mcp.goodbarber.dev/v2/<id>/mcp` et mettre `<id>` dans `GOODBARBER_APP_ID` du `.env`
   (le client utilise alors cette adresse propre à l'app). Créer un jeu de clés pour avoir la **clé Public API**.
2. Se connecter une fois (le navigateur s'ouvre, coller la clé, valider) :

```powershell
python gb_mcp.py login
```

3. Vérifier : `python gb_mcp.py app` (pages de l'app) et `python gb_mcp.py tools` (schémas dans `runs/mcp_tools.json`).
4. Ensuite chaque run (API, front ou `cli.py`) pousse le plan dans l'app. Pour repousser un run déjà fait :

```powershell
python gb_mcp.py publish <run_id>
```

Ce que fait l'adaptateur (`gbgen/goodbarber/mcp_adapter.py`) :
- nom de l'app, couleurs (palette) et polices (`myapp_change`), logo si URL publique ;
- une page par section, dans le menu (`myapp_add`) : articles, agenda, carte, galerie, vidéos, À propos, contact, liens réseaux sociaux ;
- le contenu (`content_add`) : chaque élément finit par « Source : … » (collecté) ou « Texte rédigé automatiquement » (généré) ;
- un lien d'aperçu (`myapp_get_preview`), renvoyé dans `goodbarber_result`.

Les changements de design/structure restent en brouillon jusqu'au bouton **Publier** du back-office ;
le contenu est visible tout de suite. Sans connexion, on reste en **dry-run** (export local + flux RSS).
`GOODBARBER_CREATE_APP=1` crée une app neuve à chaque run (`myapp_propose` + `myapp_create`).
Débogage d'un appel : `python gb_mcp.py call content_get '{"type":"section","section_type":"article"}'`.
