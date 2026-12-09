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
uvicorn api:app --port 8000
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
