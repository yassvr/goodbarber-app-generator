"""Cache par exécution : chaque étape écrit sa sortie dans runs/<run_id>/<stage>.json.

Relancer avec le même run_id saute les étapes déjà produites,
ce qui permet d'itérer sur le prompt IA sans tout re-scraper.
"""
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Optional

from .config import RUNS_DIR


def make_run_id(name: str, url: Optional[str], app_type: Optional[str] = None,
                references: Optional[list[str]] = None) -> str:
    """Le type choisi et les liens saisis font partie de la clé : les changer donne un nouveau cache."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "app"
    key = f"{name}|{url or ''}"
    if app_type or references:
        key += f"|{app_type or ''}|{'|'.join(sorted(references or []))}"
    h = hashlib.sha1(key.encode()).hexdigest()[:6]
    return f"{slug}-{h}"


def run_dir(run_id: str) -> Path:
    d = RUNS_DIR / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def load(run_id: str, stage: str) -> Optional[Any]:
    p = run_dir(run_id) / f"{stage}.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


def save(run_id: str, stage: str, data: Any) -> Path:
    p = run_dir(run_id) / f"{stage}.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return p


def clear(run_id: str, stages: Optional[list[str]] = None) -> None:
    d = run_dir(run_id)
    for p in d.glob("*.json"):
        if stages is None or p.stem in stages:
            p.unlink()
