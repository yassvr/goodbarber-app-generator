"""Backend FastAPI. N'importe quel front (Streamlit, React, HTML simple) s'y connecte.

  uvicorn api:app --reload

POST /runs                      -> démarre une exécution, renvoie {run_id}
GET  /runs/{id}/events          -> Server-Sent Events : lignes de log en direct, puis "done"
GET  /runs/{id}                 -> app_plan.json
GET  /runs/{id}/preview         -> maquette téléphone en HTML
GET  /feeds/{id}/{section}.xml  -> flux RSS pour une section RSS GoodBarber
GET  /judges                    -> panel de juges IA (disponibles / clé manquante)
POST /runs/{id}/judge           -> nouvelle évaluation par les juges IA (sans corriger), renvoie judge.json
GET  /runs/{id}/judge           -> rapport des juges (contrôle avant publication + corrections)
"""
from __future__ import annotations

import asyncio
import threading
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from gbgen import cache, pipeline
from gbgen.cancel import FLAG as CANCEL_FLAG, Cancelled
from gbgen.models import BusinessInput

app = FastAPI(title="GoodBarber App Generator")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

LOGS: dict[str, list[str]] = {}
# questions de l'agent en attente : run_id -> {"event", "answer"} (l'agent attend la réponse de l'utilisateur)
PENDING: dict[str, dict] = {}
ASK_TIMEOUT = 300  # s ; sans réponse, l'agent continue avec son meilleur choix
CANCEL: dict[str, threading.Event] = {}  # run_id -> drapeau « Arrêter » levé par l'interface
STOPPED = "Arrêté"


DONE: dict[str, Optional[str]] = {}  # run_id -> None pendant l'exécution, "ok" ou message d'erreur


class RunRequest(BusinessInput):
    fresh: bool = False
    publish: bool = True  # False = « Tester sans publier » : plan + maquette, GoodBarber intact


@app.post("/runs")
def start_run(req: RunRequest):
    # ville tirée du nom / de la description, puis un identifiant par lancement :
    # relancer le même nom ne rejoint jamais un run en cours
    early: list[str] = []
    inp = pipeline.prepare(BusinessInput(**req.model_dump(exclude={"fresh", "publish"})), log=early.append)
    rid = cache.new_run_id(cache.make_run_id(inp.name, inp.url, inp.app_type, inp.references, inp.description, inp.city))
    LOGS[rid], DONE[rid] = early, None
    stop = CANCEL[rid] = threading.Event()

    def log(line: str) -> None:
        """Chaque ligne du journal est un point de contrôle : arrêt demandé = on sort entre deux étapes."""
        if stop.is_set():
            raise Cancelled()
        LOGS[rid].append(line)

    def ask(question: str, choices: list[str]) -> Optional[str]:
        """Met le run en pause : la question part à l'interface (ligne « ❓ » du flux), la réponse revient par POST."""
        import json
        ev = threading.Event()
        PENDING[rid] = {"event": ev, "answer": None}
        LOGS[rid].append("❓" + json.dumps({"question": question, "choices": choices}, ensure_ascii=False))
        ev.wait(ASK_TIMEOUT)
        if stop.is_set():
            PENDING.pop(rid, None)
            raise Cancelled()
        ans = PENDING.pop(rid, {}).get("answer")
        LOGS[rid].append(f"  ↳ réponse : {ans}" if ans else "  ↳ pas de réponse : l'agent continue avec son meilleur choix")
        return ans

    def work():
        CANCEL_FLAG.set(stop)
        try:
            pipeline.run(inp, log=log, fresh=req.fresh, publish=req.publish, run_id=rid, ask=ask)
            DONE[rid] = STOPPED if stop.is_set() else "ok"
        except BaseException as e:  # remonte les erreurs à l'interface (Cancelled peut arriver groupée par le MCP)
            if stop.is_set():
                LOGS[rid].append("⏹ Arrêté à la demande : les étapes déjà faites sont conservées")
                DONE[rid] = STOPPED
            else:
                LOGS[rid].append(f"✖ Erreur: {e!r}")
                DONE[rid] = repr(e)
                if not isinstance(e, Exception):
                    raise

    threading.Thread(target=work, daemon=True).start()
    return {"run_id": rid, "status": "started"}


GUESSES: dict[str, dict] = {}
# catégorie du pipeline -> type proposé dans l'interface
TYPE_OF_CATEGORY = {"culture": "event", "cafe": "restaurant", "media": "auto", "default": "auto"}


@app.get("/guess")
def guess(q: str):
    """Devine le type d'app pendant la saisie : mots-clés du nom + extraits d'une recherche web rapide."""
    key = q.strip().lower()
    if len(key) < 3:
        return {"type": "auto"}
    if key in GUESSES:
        return GUESSES[key]
    from gbgen.ai.fallback import KEYWORDS
    from gbgen.sources import search
    hits = search.search(f'"{q.strip()}"', n=6) if search.provider() else []
    text = (q + " " + " ".join(h["title"] + " " + h["snippet"] for h in hits)).lower()
    scores = {k: sum(text.count(w) for w in ws if not w.isdigit()) for k, ws in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    cat = best if scores[best] > 0 else "default"
    res = {"type": TYPE_OF_CATEGORY.get(cat, cat), "category": cat, "hint": hits[0]["title"] if hits else ""}
    GUESSES[key] = res
    return res


@app.get("/runs/{rid}/events")
async def events(rid: str):
    if rid not in LOGS:
        raise HTTPException(404)

    async def gen():
        i = 0
        while True:
            lines = LOGS[rid]
            while i < len(lines):
                yield f"data: {lines[i]}\n\n"
                i += 1
            if DONE.get(rid) is not None and i >= len(LOGS[rid]):
                yield f"event: done\ndata: {DONE[rid]}\n\n"
                return
            await asyncio.sleep(0.3)

    return StreamingResponse(gen(), media_type="text/event-stream")


class Answer(BaseModel):
    answer: str


@app.post("/runs/{rid}/answer")
def answer(rid: str, a: Answer):
    """Réponse de l'utilisateur à la question en attente : le run reprend."""
    p = PENDING.get(rid)
    if not p:
        raise HTTPException(409, "aucune question en attente")
    p["answer"] = a.answer.strip()
    p["event"].set()
    return {"ok": True}


@app.post("/runs/{rid}/cancel")
def cancel(rid: str):
    """Bouton « Arrêter » : le run s'interrompt à sa prochaine étape (une question en attente est abandonnée)."""
    ev = CANCEL.get(rid)
    if not ev or DONE.get(rid) is not None:
        raise HTTPException(409, "aucun run en cours")
    ev.set()
    LOGS[rid].append("⏹ Arrêt demandé…")
    if rid in PENDING:
        PENDING[rid]["event"].set()
    return {"ok": True}


@app.get("/runs/{rid}/status")
def status(rid: str):
    return {"done": DONE.get(rid), "logs": LOGS.get(rid, [])}


@app.get("/runs/{rid}")
def get_plan(rid: str):
    plan = cache.load(rid, "app_plan")
    if plan is None:
        raise HTTPException(404, "plan not ready")
    return plan


@app.get("/runs/{rid}/preview", response_class=HTMLResponse)
def preview(rid: str):
    p = cache.run_dir(rid) / "preview.html"
    if not p.exists():
        raise HTTPException(404)
    return p.read_text(encoding="utf-8")


@app.get("/runs/{rid}/setup", response_class=PlainTextResponse)
def setup(rid: str):
    p = cache.run_dir(rid) / "goodbarber_setup.md"
    if not p.exists():
        raise HTTPException(404)
    return p.read_text(encoding="utf-8")


@app.get("/runs/{rid}/result")
def gb_result(rid: str):
    return cache.load(rid, "goodbarber_result") or {}


# ---------- LLM-as-a-judge ----------
JUDGING: dict[str, threading.Lock] = {}


@app.get("/judges")
def judges():
    from gbgen import config
    from gbgen.judge import CRITERIA, panel
    return {"gate": config.JUDGE_GATE, "judges": panel(), "criteria": CRITERIA}


@app.get("/runs/{rid}/judge")
def get_judge(rid: str):
    j = cache.load(rid, "judge")
    if j is None:
        raise HTTPException(404, "pas encore évalué")
    return j


@app.post("/runs/{rid}/judge")
def post_judge(rid: str, fresh: bool = False):
    """Lance le panel (juges en parallèle, ~10 à 60 s). Une seule évaluation à la fois par run."""
    from gbgen.judge import judge_run
    if cache.load(rid, "app_plan") is None:
        raise HTTPException(404, "plan introuvable")
    lock = JUDGING.setdefault(rid, threading.Lock())
    with lock:  # un second appel simultané attend le premier puis relit son résultat
        if not fresh and (j := cache.load(rid, "judge")) is not None:
            return j
        log = LOGS.setdefault(rid, [])
        try:
            return judge_run(rid, log=log.append)
        except Exception as e:
            raise HTTPException(503, str(e)[:300])


@app.get("/feeds/{rid}/{section}.xml")
def feed(rid: str, section: str):
    p = cache.run_dir(rid) / "feeds" / f"{section}.xml"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="application/rss+xml")


# ---------- Vrai aperçu GoodBarber ----------
# GoodBarber interdit d'afficher son aperçu dans un cadre d'un autre site (X-Frame-Options: DENY) :
# le front l'ouvre donc dans une fenêtre au format téléphone, avec un QR code pour le voir sur un vrai
# téléphone. Le lien contient un jeton valable 1 h, renouvelé via le MCP quand il a expiré.


def _preview_valid(url: str | None) -> bool:
    import base64
    import json as _json
    import re as _re
    import time as _time
    m = _re.search(r"#t=([^&]+)", url or "")
    if not m:
        return False
    try:
        payload = m.group(1).split(".")[1]
        exp = _json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("exp", 0)
        return exp - _time.time() > 120
    except Exception:
        return False


@app.get("/runs/{rid}/gbpreview")
def gb_preview(rid: str):
    """{published, url}: lien de l'aperçu GoodBarber du run (renouvelé s'il a expiré)."""
    res = cache.load(rid, "goodbarber_result") or {}
    if res.get("mode") != "mcp":
        return {"published": False, "url": None}
    url = res.get("preview_url")
    if not _preview_valid(url):
        from gbgen.goodbarber.mcp_adapter import fresh_preview_url
        try:
            url = fresh_preview_url(res.get("app"))
        except Exception as e:  # connexion expirée...
            return {"published": True, "url": None, "error": str(e)[:300]}
        if url:
            res["preview_url"] = url
            cache.save(rid, "goodbarber_result", res)
    return {"published": True, "url": url}


@app.get("/runs/{rid}/gbpreview-qr.svg")
def gb_preview_qr(rid: str):
    """QR code du lien d'aperçu, à scanner avec un téléphone (l'aperçu y prend tout l'écran)."""
    info = gb_preview(rid)
    if not info.get("url"):
        raise HTTPException(404)
    import io

    import qrcode
    import qrcode.image.svg
    from fastapi.responses import Response
    buf = io.BytesIO()
    qrcode.make(info["url"], image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2).save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml")
