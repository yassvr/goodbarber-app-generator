"""Backend FastAPI. N'importe quel front (Streamlit, React, HTML simple) s'y connecte.

  uvicorn api:app --reload

POST /runs                      -> démarre une exécution, renvoie {run_id}
GET  /runs/{id}/events          -> Server-Sent Events : lignes de log en direct, puis "done"
GET  /runs/{id}                 -> app_plan.json
GET  /runs/{id}/preview         -> maquette téléphone en HTML
GET  /feeds/{id}/{section}.xml  -> flux RSS pour une section RSS GoodBarber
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
from gbgen.models import BusinessInput

app = FastAPI(title="GoodBarber App Generator")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

LOGS: dict[str, list[str]] = {}
DONE: dict[str, Optional[str]] = {}  # run_id -> None pendant l'exécution, "ok" ou message d'erreur


class RunRequest(BusinessInput):
    fresh: bool = False


@app.post("/runs")
def start_run(req: RunRequest):
    rid = cache.make_run_id(req.name, req.url)
    if rid in DONE and DONE[rid] is None:
        return {"run_id": rid, "status": "already running"}
    LOGS[rid], DONE[rid] = [], None
    inp = BusinessInput(**req.model_dump(exclude={"fresh"}))

    def work():
        try:
            pipeline.run(inp, log=LOGS[rid].append, fresh=req.fresh, run_id=rid)
            DONE[rid] = "ok"
        except Exception as e:  # remonte les erreurs à l'interface
            LOGS[rid].append(f"✖ Erreur: {e!r}")
            DONE[rid] = repr(e)

    threading.Thread(target=work, daemon=True).start()
    return {"run_id": rid, "status": "started"}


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


@app.get("/feeds/{rid}/{section}.xml")
def feed(rid: str, section: str):
    p = cache.run_dir(rid) / "feeds" / f"{section}.xml"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="application/rss+xml")
