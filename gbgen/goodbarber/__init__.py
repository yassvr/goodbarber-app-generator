"""Étape 5 : pousser l'AppPlan dans GoodBarber.

Trois adaptateurs, choisis automatiquement :
- DryRunAdapter : sans clés. Écrit le plan, une checklist back-office et des flux RSS.
- ApiAdapter : GOODBARBER_API_KEY + GOODBARBER_APP_ID définis. Appelle l'API Builder/Content.
  !! Les chemins d'endpoints ci-dessous ne sont PAS encore vérifiés (doc rendue en JS). Le rôle C
  doit les confirmer sur https://classic.goodbarber.dev/myappapi/v1/documentation/ et
  https://classic.goodbarber.dev/publicapi/v1/documentation/ puis corriger ENDPOINTS.
- Le contenu peut aussi passer par le serveur MCP GoodBarber (mcp.goodbarber.dev/v2/mcp,
  ~150 outils, OAuth avec la clé API du back-office) si les chemins REST sont une impasse.

Chaque adaptateur produit aussi des flux RSS par section de contenu (servis par api.py sur
/feeds/<run_id>/<section_id>.xml). GoodBarber peut créer une section RSS à partir d'une URL,
ce qui est une solution de secours fiable pour le contenu.
Responsable : rôle C (GoodBarber).
"""
from __future__ import annotations

import html
import json
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .. import config
from ..cache import run_dir
from ..models import AppPlan, Section, SectionType

# Noms des types de section GoodBarber vers lesquels on mappe (vocabulaire du back-office)
GB_SECTION = {
    SectionType.home: "Home",
    SectionType.article: "Article",
    SectionType.custom_page: "Custom page (HTML)",
    SectionType.gallery: "Photo gallery",
    SectionType.events: "Events",
    SectionType.maps: "Maps",
    SectionType.contact: "Form / Click-to-call",
    SectionType.video: "Video",
    SectionType.social: "Social (Facebook/Instagram)",
    SectionType.catalog: "Article (catalogue) or Shop",
    SectionType.links: "Link / Web page",
}

# TODO(rôle C) : vérifier chaque chemin dans la doc.
ENDPOINTS = {
    "design": "/myapp/v1/apps/{app_id}/design/",
    "sections": "/myapp/v1/apps/{app_id}/sections/",
    "articles": "/publicapi/v1/apps/{app_id}/sections/{section_id}/articles/",
}


class Result(dict):
    """{'mode', 'files', 'steps': [{'step', 'ok', 'detail'}]}"""


def rss_for_section(plan: AppPlan, s: Section) -> str:
    now = format_datetime(datetime.now(timezone.utc))
    items = []
    for it in s.items:
        enc = f'<enclosure url="{html.escape(it.image_url)}" type="image/jpeg"/>' if it.image_url else ""
        body = it.body or it.summary
        if it.image_url:
            body = f'<img src="{html.escape(it.image_url)}"/><br/>' + body
        items.append(
            f"<item><title>{html.escape(it.title)}</title>"
            f"<link>{html.escape(it.link or it.source_url or '')}</link>"
            f"<description><![CDATA[{body}]]></description>"
            f"<pubDate>{now}</pubDate>{enc}</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
        f"<title>{html.escape(plan.app_name)} - {html.escape(s.title)}</title>"
        f"<link>{html.escape(plan.input.url or '')}</link><description>{html.escape(s.description or s.title)}</description>"
        + "".join(items) + "</channel></rss>"
    )


def checklist_md(plan: AppPlan) -> str:
    i = plan.identity
    lines = [
        f"# Mise en place GoodBarber : {plan.app_name}", "",
        f"_{plan.tagline}_", "",
        "## 1. Design (Back office > Design > Couleurs / Polices)",
        f"- Couleur principale : `{i.primary}`", f"- Couleur secondaire : `{i.secondary}`",
        f"- Accent : `{i.accent}`", f"- Fond : `{i.background}` / Texte : `{i.text}`",
        f"- Polices : titres **{i.font_heading}**, texte **{i.font_body}**",
        f"- Logo : {i.logo_url or '(à fournir)'}", f"- Origine : {i.found_or_proposed} ({i.rationale})", "",
        "## 2. Sections (Back office > Structure > Ajouter une section)",
    ]
    for n, s in enumerate(plan.sections, 1):
        lines.append(f"{n}. **{s.title}** - type GoodBarber : {GB_SECTION[s.type]} - icône `{s.icon}` - {len(s.items)} élément(s)")
        if s.why:
            lines.append(f"   - Pourquoi : {s.why}")
        if s.type in (SectionType.article, SectionType.gallery, SectionType.catalog, SectionType.events):
            lines.append(f"   - Source RSS : `/feeds/{plan.run_id}/{s.id}.xml`")
    return "\n".join(lines) + "\n"


class DryRunAdapter:
    mode = "dry-run"

    def publish(self, plan: AppPlan, log=lambda *_: None) -> Result:
        d = run_dir(plan.run_id)
        files = []
        p = d / "app_plan.json"
        p.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
        files.append(str(p))
        p = d / "goodbarber_setup.md"
        p.write_text(checklist_md(plan), encoding="utf-8")
        files.append(str(p))
        feeds = d / "feeds"
        feeds.mkdir(exist_ok=True)
        for s in plan.sections:
            if s.items:
                fp = feeds / f"{s.id}.xml"
                fp.write_text(rss_for_section(plan, s), encoding="utf-8")
                files.append(str(fp))
        log(f"  dry-run: {len(files)} fichiers écrits dans {d}")
        return Result(mode=self.mode, files=files, steps=[{"step": "export", "ok": True, "detail": str(d)}])


class ApiAdapter(DryRunAdapter):
    mode = "api"

    def __init__(self):
        self.base = config.GOODBARBER_API_BASE.rstrip("/")
        self.app_id = config.GOODBARBER_APP_ID
        # TODO(rôle C) : confirmer le nom de l'en-tête d'auth dans la doc
        self.headers = {"token": config.GOODBARBER_API_KEY, "Authorization": f"Bearer {config.GOODBARBER_API_KEY}"}

    def _call(self, method: str, key: str, payload: dict, **kw) -> dict:
        url = self.base + ENDPOINTS[key].format(app_id=self.app_id, **kw)
        r = httpx.request(method, url, json=payload, headers=self.headers, timeout=30)
        return {"ok": r.is_success, "status": r.status_code, "url": url, "body": r.text[:300]}

    def publish(self, plan: AppPlan, log=lambda *_: None) -> Result:
        res = super().publish(plan, log)  # garde toujours l'export local en secours
        steps = res["steps"]
        i = plan.identity
        out = self._call("PUT", "design", {"colors": {"primary": i.primary, "secondary": i.secondary, "accent": i.accent,
                                                     "background": i.background, "text": i.text},
                                          "fonts": {"title": i.font_heading, "text": i.font_body}})
        steps.append({"step": "design", **out})
        log(f"  design -> {out['status']}")
        for s in plan.sections:
            out = self._call("POST", "sections", {"title": s.title, "type": GB_SECTION[s.type], "icon": s.icon})
            steps.append({"step": f"section {s.id}", **out})
            log(f"  section {s.title} -> {out['status']}")
        res["mode"] = self.mode
        return res


def get_adapter():
    if config.GOODBARBER_API_KEY and config.GOODBARBER_APP_ID:
        return ApiAdapter()
    return DryRunAdapter()
