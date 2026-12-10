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
                references: Optional[list[str]] = None, description: str = "", city: Optional[str] = None) -> str:
    """Clé de cache : nom, site, type, liens, description et ville. Les changer donne un nouveau cache."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "app"
    key = f"{name}|{url or ''}"
    if app_type or references:
        key += f"|{app_type or ''}|{'|'.join(sorted(references or []))}"
    if description or city:
        key += f"|{description.strip().lower()}|{(city or '').lower()}"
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


def new_run_id(cache_key: str) -> str:
    """Identifiant unique d'un lancement : deux lancements ne se mélangent jamais (publication vs test)."""
    import secrets
    from datetime import datetime
    return f"{cache_key}-{datetime.now().strftime('%H%M%S')}{secrets.token_hex(2)}"


def seed_from_previous(run_id: str, cache_key: str, stages=("evidence", "analysis", "sections")) -> Optional[str]:
    """Reprend les étapes déjà calculées du dernier lancement de même clé (sans repartir de zéro)."""
    import shutil
    prev = sorted((d for d in RUNS_DIR.glob(f"{cache_key}*") if d.is_dir() and d.name != run_id
                   and (d / "evidence.json").exists()), key=lambda d: d.stat().st_mtime, reverse=True)
    if not prev:
        return None
    dst = run_dir(run_id)
    for st in stages:
        src = prev[0] / f"{st}.json"
        if src.exists() and not (dst / f"{st}.json").exists():
            shutil.copy2(src, dst / f"{st}.json")
    return prev[0].name
