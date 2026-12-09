# GoodBarber App Generator (hackathon MVP)

Donne un nom d'entreprise (+ description, lien, références) → l'outil collecte les sources,
comprend l'activité et les publics, propose une identité visuelle, organise les sections,
sélectionne le contenu et crée l'app dans GoodBarber.

```
BusinessInput ─► 1 sources ─► 2 analyse (IA) ─► 3 identité ─► 4 sections+contenu (IA) ─► 5 GoodBarber
                    │                                                                         │
                    └──────────── runs/<run_id>/*.json (cache par étape) ──────► app_plan.json ┘
```

## Démarrage

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # mettre les clés ici, jamais dans le code
python cli.py "U Fornu" --url https://exemple.fr --city Ajaccio
open runs/<run_id>/preview.html
uvicorn api:app --reload    # API pour le front
pytest -q                   # test bout-en-bout hors ligne (site fixture, sans clés)
```

Front (Next.js, dossier `web/`) :

```bash
uvicorn api:app --port 8000          # terminal 1
cd web && npm install && npm run dev  # terminal 2 -> http://localhost:3000
```
`web/.env.local` : `NEXT_PUBLIC_API_URL=http://localhost:8000` (valeur par défaut).
Écran : formulaire → étapes en direct (SSE) → onglets Analyse / Sections / GoodBarber / Sources + maquette téléphone.

Sans aucune clé, tout tourne quand même : analyse heuristique + adaptateur GoodBarber en **dry-run**
(écrit `app_plan.json`, `goodbarber_setup.md`, flux RSS par section, `preview.html`).

## Répartition (4 personnes)

| Rôle | Dossier | À faire demain |
|---|---|---|
| A Collecte | `gbgen/sources/` | clé Tavily/Serper, Instagram/Facebook (og tags), Playwright pour sites JS, plus d'annuaires |
| B IA | `gbgen/ai/` | prompts, qualité du contenu, sections events/catalog, langue corse ? |
| C GoodBarber | `gbgen/goodbarber/` | **vérifier les endpoints** Builder/Content API (`ENDPOINTS`), auth, ou passer par le MCP GoodBarber |
| D Identité + démo | `gbgen/identity/`, `gbgen/preview.py`, `web/` | palettes, polices, aperçu, front de démo |

Le contrat entre tout le monde : `gbgen/models.py`. On le modifie ensemble.

## API

- `POST /runs` `{name, description, url, references[], city, fresh}` → `{run_id}`
- `GET /runs/{id}/events` : logs en direct (SSE), puis `event: done`
- `GET /runs/{id}` : app_plan.json · `GET /runs/{id}/preview` : maquette téléphone
- `GET /feeds/{id}/{section}.xml` : flux RSS à brancher dans une section RSS GoodBarber

## GoodBarber : ce qui est sûr / pas sûr

- Aucune API ne crée une app : créer l'app vide à la main (essai 30 jours), puis clé API avec le module « My App ».
- Builder API (design, sections, navigation) : https://classic.goodbarber.dev/myappapi/v1/documentation/ (endpoints **non vérifiés**)
- Content API : https://classic.goodbarber.dev/publicapi/v1/documentation/
- MCP : `https://mcp.goodbarber.dev/v2/mcp` (~150 outils, OAuth avec clé du back office)
- Plan B fiable : sections RSS alimentées par nos flux `/feeds/...` + checklist `goodbarber_setup.md`.
