"""Aperçu statique du plan en maquette de téléphone (un seul fichier HTML, sans framework JS).

Utile pour la démo avant même que GoodBarber soit branché, et indépendant du front :
n'importe quelle interface peut l'intégrer dans une iframe (GET /runs/<id>/preview).
"""
from __future__ import annotations

import html

from .models import AppPlan

ICONS = {"home": "⌂", "info": "ℹ", "newspaper": "▤", "image": "▣", "map-pin": "⚲", "phone": "✆",
         "share": "⤴", "megaphone": "📣", "calendar": "▦", "menu": "☰"}


def _e(s) -> str:
    return html.escape(str(s or ""))


def render_preview(plan: AppPlan) -> str:
    from .design_rules import text_on
    i = plan.identity
    tabs, pages = [], []
    for n, s in enumerate(plan.sections):
        tabs.append(f'<a href="#{_e(s.id)}" class="tab">{ICONS.get(s.icon, "•")}<span>{_e(s.title)}</span></a>')
        cards = []
        for it in s.items:
            img = f'<img src="{_e(it.image_url)}" loading="lazy" onerror="this.remove()">' if it.image_url else ""
            meta = " · ".join(x for x in [it.date, it.price, it.address] if x)
            link = f'<a class="more" href="{_e(it.link)}" target="_blank">Ouvrir ↗</a>' if it.link else ""
            badge = '<span class="badge">IA</span>' if it.generated else ""
            text = _e(it.summary or it.body)[:500].replace("\n", "<br>")
            cards.append(f'<div class="card">{img}<div class="c"><h3>{_e(it.title)} {badge}</h3>'
                         f'<small>{_e(meta)}</small><p>{text}</p>{link}</div></div>')
        why = f'<p class="why">💡 {_e(s.why)}</p>' if s.why else ""
        pages.append(f'<section id="{_e(s.id)}"><h2>{_e(s.title)}</h2>{why}{"".join(cards)}</section>')
    logo = f'<img class="logo" src="{_e(i.logo_url)}" onerror="this.remove()">' if i.logo_url else ""
    fonts = "+".join(f.replace(" ", "+") for f in {i.font_heading, i.font_body})
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_e(plan.app_name)} - aperçu</title>
<link href="https://fonts.googleapis.com/css2?family={fonts.replace('+', '+')}&display=swap" rel="stylesheet">
<style>
body{{margin:0;background:#e9ecef;font-family:'{i.font_body}',system-ui,sans-serif;color:{i.text}}}
.phone{{width:390px;height:780px;margin:24px auto;background:{i.background};border-radius:40px;overflow:hidden;
 box-shadow:0 20px 60px #0004;display:flex;flex-direction:column;border:10px solid #111}}
header{{background:{i.primary};color:#fff;padding:18px 16px;display:flex;gap:10px;align-items:center}}
header h1{{margin:0;font:700 20px '{i.font_heading}',serif}} header small{{opacity:.85}}
.logo{{height:36px;border-radius:8px;background:#fff;padding:2px}}
main{{flex:1;overflow-y:auto;padding:0 12px}}
h2{{font-family:'{i.font_heading}',serif;color:{i.secondary};border-left:4px solid {i.accent};padding-left:8px}}
.card{{background:#fff;border-radius:14px;margin:10px 0;box-shadow:0 2px 8px #0001;overflow:hidden}}
.card img{{width:100%;max-height:180px;object-fit:cover;display:block}} .c{{padding:10px 12px}}
.card h3{{margin:0 0 4px;font-size:15px}} .card p{{font-size:13px;line-height:1.4;margin:4px 0}}
.more{{color:{i.primary};font-weight:600;font-size:13px}} .why{{font-size:12px;color:#666}}
.badge{{background:{i.accent};color:{text_on(i.accent)};font-size:10px;padding:1px 5px;border-radius:6px}}
nav{{display:flex;overflow-x:auto;background:{i.secondary};}}
.tab{{flex:1;min-width:64px;color:#fff;text-decoration:none;text-align:center;padding:8px 4px;font-size:18px}}
.tab span{{display:block;font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
</style></head><body><div class="phone">
<header>{logo}<div><h1>{_e(plan.app_name)}</h1><small>{_e(plan.tagline)}</small></div></header>
<main>{"".join(pages)}</main><nav>{"".join(tabs)}</nav></div></body></html>"""
