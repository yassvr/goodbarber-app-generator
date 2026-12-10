"""Solution de secours sans API : une app raisonnable à partir des seules données collectées, avec des règles simples.

Garde la démo fonctionnelle si le LLM est indisponible ou si les clés manquent.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..models import Audience, BusinessInput, BusinessProfile, ContentItem, Evidence, Section, SectionType, SourceKind

if TYPE_CHECKING:
    from . import Analysis

KEYWORDS = {
    "restaurant": ["restaurant", "cuisine", "menu", "carte", "plat", "chef", "brasserie", "pizzeria", "5610"],
    "cafe": ["café", "coffee", "salon de thé", "boulangerie", "pâtisserie"],
    "hotel": ["hôtel", "hotel", "chambre", "gîte", "camping", "5510", "5520", "5530"],
    "tourism": ["visite", "excursion", "plage", "randonnée", "tourisme", "croisière", "location"],
    "shop": ["boutique", "magasin", "produits", "achat", "commande", "4711", "47"],
    "association": ["association", "bénévole", "adhérent", "adhésion", "9499"],
    "sport": ["club", "sport", "match", "entraînement", "licence", "9312"],
    "media": ["journal", "actualité", "rédaction", "média"],
    "culture": ["musée", "festival", "concert", "théâtre", "exposition", "patrimoine"],
    "health": ["santé", "cabinet", "médecin", "kiné", "soin", "8690"],
    "person": ["chanteur", "chanteuse", "artiste", "acteur", "actrice", "auteur", "autrice", "écrivain", "influenceur",
               "influenceuse", "sportif", "sportive", "athlète", "musicien", "musicienne", "humoriste", "élu", "député",
               "personnalité", "biographie", "né le", "née le", "carrière", "album"],
    "brand": ["marque", "collection", "gamme", "e-shop", "boutique en ligne", "livraison offerte", "nos produits"],
    "municipality": ["mairie", "commune", "municipal", "conseil municipal", "collectivité", "habitants", "état civil"],
}


def _all_text(inp: BusinessInput, ev: Evidence) -> str:
    return (inp.description + " " + " ".join(s.title + " " + s.text for s in ev.sources)).lower()


def guess_category(inp: BusinessInput, ev: Evidence) -> str:
    text = _all_text(inp, ev)
    scores = {k: sum(text.count(w) for w in ws) for k, ws in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "default"


def _first_sentences(text: str, n: int = 3, max_len: int = 600) -> str:
    sents = re.split(r"(?<=[.!?])\s+", text.replace("\n", " "))
    sents = [s for s in sents if 40 < len(s) < 300]
    return " ".join(sents[:n])[:max_len]


def analyze(inp: BusinessInput, ev: Evidence) -> "Analysis":
    from . import Analysis
    cat = guess_category(inp, ev)
    web = [s for s in ev.sources if s.kind == SourceKind.website]
    meta = next((s.data.get("meta", {}) for s in web), {})
    meta_desc = meta.get("description") or meta.get("og:description") or ""
    summary = inp.description or meta_desc or next((_first_sentences(s.text) for s in web), "")
    return Analysis(
        app_name=inp.name[:30], tagline=(meta_desc or summary)[:90].rsplit(" ", 1)[0] if (meta_desc or summary) else inp.name,
        profile=BusinessProfile(
            summary=summary or inp.name, category=cat,
            audiences=[Audience(name="Clients locaux", needs=["infos pratiques", "actualités"]),
                       Audience(name="Visiteurs / touristes", needs=["découvrir", "s'y rendre"])],
        ),
        category_key=cat,
    )


def sections(inp: BusinessInput, ev: Evidence, analysis: "Analysis") -> list[Section]:
    web = [s for s in ev.sources if s.kind == SourceKind.website]
    imgs = ev.images
    out = [Section(id="home", title="Accueil", type=SectionType.home, icon="home",
                   items=[ContentItem(title=analysis.app_name, body=analysis.profile.summary,
                                      image_url=imgs[0].url if imgs else None, source_url=inp.url)],
                   why="Point d'entrée de l'app")]
    if web:
        about = next((s for s in web if re.search(r"propos|histoire|qui|about|presentation", (s.url or "") + s.title, re.I)), web[0])
        out.append(Section(id="about", title="À propos", type=SectionType.custom_page, icon="info",
                           items=[ContentItem(title=about.title or "Qui sommes-nous", body=_first_sentences(about.text, 6, 1500),
                                              source_url=about.url)], why="Présenter l'activité"))
        news = [s for s in web if re.search(r"actu|news|blog|article", s.url or "", re.I)]
        if news:
            out.append(Section(id="news", title="Actualités", type=SectionType.article, icon="newspaper",
                               items=[ContentItem(title=s.title, summary=_first_sentences(s.text, 2), body=_first_sentences(s.text, 8, 2000),
                                                  source_url=s.url) for s in news[:5]], why="Fidéliser"))
    articles = [s for s in ev.sources if s.kind == SourceKind.article]
    if articles:
        out.append(Section(id="press", title="On parle de nous", type=SectionType.article, icon="megaphone",
                           items=[ContentItem(title=s.title, summary=s.text[:300], link=s.url, source_url=s.url) for s in articles[:5]],
                           why="Crédibilité"))
    if len(imgs) >= 3:
        out.append(Section(id="gallery", title="Galerie", type=SectionType.gallery, icon="image",
                           items=[ContentItem(title=a.alt or f"Photo {i+1}", image_url=a.url, source_url=a.source_url)
                                  for i, a in enumerate(imgs[:12])], why="Montrer le lieu et les produits"))
    od = next((s for s in ev.sources if s.kind == SourceKind.open_data), None)
    addr = ev.contact.get("address")
    # pas de carte pour une personne (l'adresse trouvée serait celle d'une société homonyme)
    if addr and analysis.category_key not in ("person", "brand"):
        out.append(Section(id="map", title="Nous trouver", type=SectionType.maps, icon="map-pin",
                           items=[ContentItem(title=inp.name, address=addr,
                                              lat=(od.data.get("lat") and float(od.data["lat"])) if od else None,
                                              lng=(od.data.get("lng") and float(od.data["lng"])) if od else None)],
                           why="S'y rendre"))
    if ev.contact:
        body = "\n".join(f"**{k}**: {v}" for k, v in ev.contact.items())
        out.append(Section(id="contact", title="Contact", type=SectionType.contact, icon="phone",
                           items=[ContentItem(title="Contact", body=body)], why="Joindre l'entreprise"))
    if ev.socials:
        out.append(Section(id="social", title="Réseaux", type=SectionType.social, icon="share",
                           items=[ContentItem(title=k.capitalize(), link=v) for k, v in ev.socials.items()],
                           why="Suivre l'actualité"))
    return out
