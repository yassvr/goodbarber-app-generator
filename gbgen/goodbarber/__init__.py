"""Étape 5 : pousser l'AppPlan dans GoodBarber.

Deux adaptateurs, choisis automatiquement :
- DryRunAdapter : pas de connexion GoodBarber. Écrit le plan, une checklist back-office et des flux RSS.
- McpAdapter : une connexion OAuth au serveur MCP GoodBarber existe (python gb_mcp.py login).
  Crée les pages, applique couleurs/polices et publie le contenu dans la vraie app
  (voir mcp_adapter.py). L'export local est toujours fait en plus, comme secours.

Chaque adaptateur produit aussi des flux RSS par section de contenu (servis par api.py sur
/feeds/<run_id>/<section_id>.xml). GoodBarber peut créer une section RSS à partir d'une URL,
ce qui reste une solution de secours fiable pour le contenu.
Responsable : rôle C (GoodBarber).
"""
from __future__ import annotations

import html
import json
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path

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
    todo = [
        "", "## À faire à la main (non modifiable par l'API GoodBarber)",
        f"- **Titre de l'accueil** : back-office > Structure > Accueil > Titre, remplacer le nom du modèle par « {plan.app_name[:30]} »",
        "- **Barre d'onglets** : back-office > Structure > Barre d'onglets, mettre nos rubriques à la place de « Mon compte » / « Réglages »",
    ]
    for n, s in enumerate(plan.sections, 1):
        lines.append(f"{n}. **{s.title}** - type GoodBarber : {GB_SECTION[s.type]} - icône `{s.icon}` - {len(s.items)} élément(s)")
        if s.why:
            lines.append(f"   - Pourquoi : {s.why}")
        if s.type in (SectionType.article, SectionType.gallery, SectionType.catalog, SectionType.events):
            lines.append(f"   - Source RSS : `/feeds/{plan.run_id}/{s.id}.xml`")
    return "\n".join(lines + todo) + "\n"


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


def _all_messages(e: BaseException) -> str:
    """Texte de toutes les erreurs imbriquées (les groupes d'exceptions d'anyio cachent la vraie cause)."""
    out = [str(e)]
    for sub in getattr(e, "exceptions", []) or []:
        out.append(_all_messages(sub))
    if e.__cause__:
        out.append(_all_messages(e.__cause__))
    return " | ".join(out)


class McpAdapter(DryRunAdapter):
    mode = "mcp"

    def publish(self, plan: AppPlan, log=lambda *_: None) -> Result:
        from . import mcp_adapter

        res = super().publish(plan, log)  # garde toujours l'export local en secours
        try:
            out = mcp_adapter.publish(plan, log)
        except BaseException as e:  # MCP injoignable, jeton expiré... : on reste sur l'export local
            from ..cancel import FLAG
            if isinstance(e, (KeyboardInterrupt, SystemExit)) or (FLAG.get() is not None and FLAG.get().is_set()):
                raise
            from .mcp_client import LOGIN_HINT
            msg = LOGIN_HINT if LOGIN_HINT in _all_messages(e) else f"{type(e).__name__}: {e}"
            log(f"  ❌ {msg} (export local conservé, l'app GoodBarber n'est pas modifiée)")
            res["steps"].append({"step": "mcp", "ok": False, "detail": msg[:500]})
            return res
        res["steps"] += out["steps"]
        res.update(mode=self.mode, stats=out["stats"], preview_url=out["preview_url"], app=out["app"])
        return res


def get_adapter():
    from .mcp_client import has_credentials

    if config.GOODBARBER_MCP != "off" and (config.GOODBARBER_MCP == "on" or has_credentials()):
        return McpAdapter()
    return DryRunAdapter()
