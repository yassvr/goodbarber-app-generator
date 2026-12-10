"""Solution de secours sans API : une app raisonnable à partir des seules données collectées, avec des règles simples.

Garde la démo fonctionnelle si le LLM est indisponible ou si les clés manquent.
"""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse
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


AUDIENCES = {
    "person": [("Fans et public", ["actualités", "dates de concerts / apparitions", "photos", "vidéos"]),
               ("Médias et organisateurs", ["biographie", "contact"])],
    "association": [("Membres et bénévoles", ["actualités", "agenda", "adhérer"]), ("Grand public", ["découvrir", "contact"])],
    "municipality": [("Habitants", ["actualités", "démarches", "agenda"]), ("Visiteurs", ["découvrir", "s'y rendre"])],
    "brand": [("Clients", ["produits", "nouveautés", "boutique"]), ("Communauté", ["réseaux", "actualités"])],
    "media": [("Lecteurs", ["actualités", "vidéos"])],
    "culture": [("Public", ["programme", "billetterie", "s'y rendre"])],
}


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def name_tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"\w+", _ascii(name)) if len(t) > 2]


def about_entity(text: str, name: str) -> bool:
    """Le texte parle de l'entité (sans tenir compte des accents : « Liberte » = « Liberté »)."""
    t = _ascii(text)
    return any(tok in t for tok in name_tokens(name))


def clean_md(text: str) -> str:
    """Retire les titres markdown (#), liens et espaces en trop des extraits de recherche."""
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text or "")
    t = re.sub(r"^#+\s*", "", t, flags=re.M)
    t = re.sub(r"#+\s", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def tagline_of(text: str, name: str) -> str:
    t = clean_md(text)
    first = re.split(r"(?<=[.!?])\s", t)[0]
    if len(first) <= 90:
        return first
    cut = first[:90]
    return cut[: max(cut.rfind(","), cut.rfind(" — "), cut.rfind(" - "))].strip() or cut.rsplit(" ", 1)[0]


DATE_IN_TITLE = re.compile(r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})")
EVENT_WORDS = re.compile(r"concert|spectacle|festival|salon|match|tournée|tournee|exposition|conférence|soirée|gala", re.I)


def analyze(inp: BusinessInput, ev: Evidence) -> "Analysis":
    from . import Analysis
    cat = guess_category(inp, ev)
    web = [s for s in ev.sources if s.kind == SourceKind.website]
    meta = next((s.data.get("meta", {}) for s in web), {})
    meta_desc = meta.get("description") or meta.get("og:description") or ""
    summary = inp.description or meta_desc or next((_first_sentences(s.text) for s in web), "")
    if cat in ("person", "brand"):  # le « site » trouvé n'est souvent pas officiel : on préfère la description
        summary = inp.description or next((clean_md(s.text)[:400] for s in ev.sources
                                           if s.kind != SourceKind.user and about_entity(s.title, inp.name)), summary)
    auds = AUDIENCES.get(cat) or [("Clients locaux", ["infos pratiques", "actualités"]),
                                  ("Visiteurs / touristes", ["découvrir", "s'y rendre"])]
    return Analysis(
        app_name=inp.name[:30], tagline=tagline_of(meta_desc or summary, inp.name) if (meta_desc or summary) else inp.name,
        profile=BusinessProfile(
            summary=summary or inp.name, category=cat,
            audiences=[Audience(name=n, needs=needs) for n, needs in auds],
        ),
        category_key=cat,
    )


def _good_image(a, name: str) -> bool:
    """Écarte les images d'autres personnes / lieux (pages-annuaires) et les visuels génériques."""
    u = (a.url or "").lower()
    if any(w in u for w in ("og-default", "apple-touch-icon", "favicon", "/icons/", "logo-default")):
        return False
    alt = (a.alt or "").strip()
    if not alt or alt.lower().startswith("og:") or about_entity(alt, name):
        return True
    # un nom propre qui n'est pas celui de l'entité (ex. « David Hallyday ») : autre sujet
    return not re.fullmatch(r"([A-ZÉÈÀ][\w'’-]*\s?){1,4}", alt)


def sections(inp: BusinessInput, ev: Evidence, analysis: "Analysis") -> list[Section]:
    cat = analysis.category_key
    name = inp.name
    # site « officiel » seulement si son domaine parle de l'entité (sinon c'est un annuaire)
    web = [s for s in ev.sources if s.kind == SourceKind.website
           and (cat not in ("person", "brand") or about_entity(re.sub(r"[-.]", " ", urlparse(s.url or "").hostname or ""), name))]
    imgs = [a for a in ev.images if _good_image(a, name)]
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
    if not web:  # pas de site officiel : une présentation tirée des sources qui parlent de l'entité
        bio = next((s for s in ev.sources if s.kind in (SourceKind.search, SourceKind.article)
                    and re.search(r"biograph|portrait|qui est|histoire|à propos", s.title + s.text[:200], re.I)
                    and about_entity(s.title + s.text[:300], name)), None)
        if bio:
            out.append(Section(id="about", title="Biographie" if cat == "person" else "À propos", type=SectionType.custom_page,
                               icon="info", items=[ContentItem(title=name, body=clean_md(bio.text)[:1500], source_url=bio.url)],
                               why="Présenter l'entité"))
    # agenda : titres qui annoncent un événement daté (concert, salon, match...)
    events, news = [], []
    for s in ev.sources:
        if s.kind not in (SourceKind.search, SourceKind.article) or not about_entity(s.title, name):
            continue
        if re.search(r"[^\x00-\u024F\u2000-\u206F\u20AC«»’“”–—…]", s.title):  # titres hors alphabet latin
            continue
        m = DATE_IN_TITLE.search(s.title)
        if m and EVENT_WORDS.search(s.title):
            d, mo, y = m.groups()
            events.append(ContentItem(title=s.title, date=f"{y}-{int(mo):02d}-{int(d):02d}", link=s.url, source_url=s.url,
                                      summary=clean_md(s.text)[:300]))
        else:
            news.append(ContentItem(title=s.title, summary=clean_md(s.text)[:300], body=clean_md(s.text)[:1500],
                                    link=s.url, source_url=s.url))
    if events:
        out.append(Section(id="events", title="Concerts" if cat == "person" else "Agenda", type=SectionType.events,
                           icon="calendar", items=events[:8], why="Ne rien manquer"))
    if news:
        out.append(Section(id="press", title="Actualités" if cat in ("person", "brand", "media") else "On parle de nous",
                           type=SectionType.article, icon="megaphone", items=news[:8], why="Suivre l'actualité"))
    if len(imgs) >= 2:
        out.append(Section(id="gallery", title="Galerie", type=SectionType.gallery, icon="image",
                           items=[ContentItem(title=(a.alt if a.alt and not a.alt.startswith("og:") else name),
                                              image_url=a.url, source_url=a.source_url)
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
    # vidéos : clips / vidéos YouTube qui citent l'entité (lecteur intégré dans l'app)
    vids, seen_v = [], set()
    for s in ev.sources:
        m = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/)([\w-]{6,})", s.url or "")
        if m and about_entity(s.title, name) and m.group(1) not in seen_v:
            seen_v.add(m.group(1))
            vids.append(ContentItem(title=re.sub(r"\s*[-|]\s*YouTube$", "", s.title), link=s.url, source_url=s.url,
                                    image_url=f"https://img.youtube.com/vi/{m.group(1)}/hqdefault.jpg"))
    if vids:
        out.append(Section(id="videos", title="Clips" if cat == "person" else "Vidéos", type=SectionType.video,
                           icon="play", items=vids[:8], why="Voir et écouter"))
    if ev.socials:
        out.append(Section(id="social", title="Réseaux", type=SectionType.social, icon="share",
                           items=[ContentItem(title=k.capitalize(), link=v) for k, v in ev.socials.items()],
                           why="Suivre l'actualité"))
    return out
