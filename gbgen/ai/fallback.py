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
    "sport": ["club", "sport", "match", "entraînement", "licence", "9312", "9313", "salle de sport", "fitness",
              "musculation", "coach", "cours collectifs", "abonnement", "cardio", "crossfit", "yoga", "pilates"],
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
    return (inp.description + " " + " ".join(inp.details.values()) + " " + " ".join(s.title + " " + s.text for s in ev.sources)).lower()


def guess_category(inp: BusinessInput, ev: Evidence) -> str:
    if inp.app_type and (inp.app_type in KEYWORDS or inp.app_type in TEMPLATES):  # type choisi dans le formulaire
        return inp.app_type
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
    "sport": [("Adhérents", ["planning des cours", "horaires", "coachs", "actualités du club"]),
              ("Futurs adhérents", ["tarifs et abonnements", "séance d'essai", "s'y rendre"])],
    "restaurant": [("Clients", ["carte / menu", "horaires", "réserver"]), ("Touristes", ["s'y rendre", "avis", "photos"])],
    "cafe": [("Habitués", ["carte", "horaires", "nouveautés"]), ("Passants / touristes", ["s'y rendre", "photos"])],
    "hotel": [("Voyageurs", ["chambres", "tarifs", "réserver"]), ("Visiteurs", ["services", "s'y rendre"])],
    "tourism": [("Touristes", ["activités", "tarifs", "réserver"]), ("Groupes", ["offres", "contact"])],
    "shop": [("Clients", ["produits", "horaires", "nouveautés"]), ("Nouveaux clients", ["s'y rendre", "contact"])],
    "health": [("Patients", ["prendre rendez-vous", "horaires", "soins proposés"]), ("Nouveaux patients", ["s'y rendre", "contact"])],
}

# Sections métier par catégorie : (id, titre, icône, type, motif cherché dans l'URL / le titre des pages du site, pourquoi).
# Chaque section n'est créée que si une page du site officiel correspond : le contenu vient de cette page.
TEMPLATES = {
    "sport": [("pricing", "Tarifs & abonnements", "tag", "custom_page", r"tarif|abonnement|prix|formule|offre", "Choisir sa formule"),
              ("hours", "Horaires", "clock", "custom_page", r"horaire|ouverture", "Savoir quand venir"),
              ("planning", "Planning des cours", "calendar", "custom_page", r"planning|cours|activit|seance|programme", "Réserver son cours"),
              ("coachs", "Coachs", "users", "custom_page", r"coach|equipe|staff|entraineur", "Connaître l'équipe"),
              ("trial", "Essai gratuit", "star", "custom_page", r"essai|seance.gratuite|decouverte|inscription", "Venir tester")],
    "restaurant": [("menu", "La carte", "book", "custom_page", r"carte|menu|plats|formule", "Voir ce qu'on mange"),
                   ("hours", "Horaires", "clock", "custom_page", r"horaire|ouverture", "Savoir quand venir"),
                   ("booking", "Réserver", "calendar", "custom_page", r"reserv|booking", "Réserver une table")],
    "cafe": [("menu", "La carte", "book", "custom_page", r"carte|menu|boissons|patisserie", "Voir la carte"),
             ("hours", "Horaires", "clock", "custom_page", r"horaire|ouverture", "Savoir quand venir")],
    "hotel": [("rooms", "Chambres", "bed", "custom_page", r"chambre|suite|hebergement|logement", "Choisir son séjour"),
              ("pricing", "Tarifs", "tag", "custom_page", r"tarif|prix|offre", "Comparer les offres"),
              ("services", "Services", "star", "custom_page", r"service|equipement|spa|piscine", "Préparer son séjour"),
              ("booking", "Réserver", "calendar", "custom_page", r"reserv|booking", "Réserver")],
    "tourism": [("activities", "Activités", "compass", "custom_page", r"activit|excursion|visite|balade|sortie", "Choisir une activité"),
                ("pricing", "Tarifs", "tag", "custom_page", r"tarif|prix", "Comparer les offres"),
                ("booking", "Réserver", "calendar", "custom_page", r"reserv|booking", "Réserver")],
    "shop": [("products", "Produits", "bag", "custom_page", r"produit|boutique|collection|gamme|catalogue", "Découvrir les produits"),
             ("hours", "Horaires", "clock", "custom_page", r"horaire|ouverture", "Savoir quand venir")],
    "association": [("join", "Adhérer", "user-plus", "custom_page", r"adhe|inscription|rejoindre|benevol|cotisation", "Nous rejoindre"),
                    ("activities", "Nos actions", "heart", "custom_page", r"activit|action|projet|mission", "Comprendre nos actions")],
    "health": [("care", "Soins", "heart", "custom_page", r"soin|prestation|specialit|consultation", "Connaître les soins"),
               ("hours", "Horaires", "clock", "custom_page", r"horaire|ouverture|rendez", "Prendre rendez-vous")],
    "municipality": [("services", "Démarches", "file", "custom_page", r"demarche|etat.civil|service|urbanisme", "Faire ses démarches")],
    "culture": [("program", "Programme", "calendar", "custom_page", r"programme|agenda|saison|exposition|line.?up", "Voir le programme"),
                ("tickets", "Billetterie", "tag", "custom_page", r"billet|tarif|ticket|pass", "Acheter sa place"),
                ("practical", "Infos pratiques", "info", "custom_page", r"infos?.pratique|acces|venir|faq", "Préparer sa venue")],
    "person": [("dates", "Concerts & dates", "calendar", "custom_page", r"concert|tournee|tour|dates|agenda|spectacle", "Voir les dates")],
    "brand": [("collections", "Collections", "bag", "custom_page", r"collection|gamme|produit|boutique|shop", "Découvrir les produits"),
              ("story", "Notre histoire", "info", "custom_page", r"histoire|savoir.faire|marque|about", "Connaître la marque")],
}
# pages de liste (pagination, catégories, tags) : jamais publiées telles quelles
LISTING_RE = re.compile(r"/page/\d+|[?&]page=|/(category|categorie|tag|tags|author|auteur)/|/(blog|actualites?|news)/?$", re.I)


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def name_tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"\w+", _ascii(name)) if len(t) > 2]


def about_entity(text: str, name: str, strict: bool = False) -> bool:
    """Le texte parle de l'entité (sans tenir compte des accents : « Liberte » = « Liberté »).
    strict : tous les mots du nom doivent apparaître (évite les homonymes : « Liberte » seul ≠ « Vita Liberte »)."""
    t = _ascii(text)
    toks = name_tokens(name)
    hits = [tok for tok in toks if re.search(rf"\b{re.escape(tok)}", t)]
    return bool(toks) and (len(hits) == len(toks) if strict else bool(hits))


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
    # le résumé vient d'abord de ce qu'on a trouvé (site officiel), pas de la description recopiée telle quelle
    found = meta_desc or next((t for s in web if (t := _first_sentences(s.text))), "")
    if cat in ("person", "brand") and not found:  # pas de site : un extrait qui parle de l'entité
        found = next((clean_md(s.text)[:400] for s in ev.sources
                      if s.kind not in (SourceKind.user, SourceKind.website) and about_entity(s.title, inp.name, strict=True)), "")
    desc = (inp.description or "").strip()
    dtoks = [t for t in re.findall(r"\w{4,}", _ascii(desc))]
    redundant = not dtoks or sum(t in _ascii(found) for t in dtoks) >= 0.6 * len(dtoks)
    if found and desc and not redundant:  # la description n'apporte quelque chose que si elle dit autre chose
        summary = f"{found.rstrip('. ')}. {desc[0].upper() + desc[1:]}"
    else:
        summary = found or desc
    auds = AUDIENCES.get(cat) or [("Clients locaux", ["infos pratiques", "actualités"]),
                                  ("Visiteurs / touristes", ["découvrir", "s'y rendre"])]
    return Analysis(
        app_name=inp.name[:30], tagline=tagline_of(meta_desc or found or summary, inp.name) if summary else inp.name,
        profile=BusinessProfile(
            summary=summary or inp.name, category=cat,
            audiences=[Audience(name=n, needs=needs) for n, needs in auds],
        ),
        category_key=cat,
    )


def _good_image(a, name: str) -> bool:
    """Écarte les images d'autres personnes / lieux (pages-annuaires) et les visuels génériques."""
    u = (a.url or "").lower()
    if any(w in u for w in ("og-default", "apple-touch-icon", "favicon", "/icons/", "logo-default", "placeholder",
                            "illustration", "clipart", "picto", "sprite", "avatar", "icon-", "-icon", "vector", ".svg",
                            "app-store", "appstore", "google-play", "googleplay", "badge", "banner", "bandeau",
                            "download", "telecharg")):
        return False
    if re.search(r"app ?store|google ?play|t[ée]l[ée]charg|disponible sur|logo|badge", a.alt or "", re.I):
        return False
    if re.search(r"[\u0400-\u04FF\u0590-\u06FF\u3040-\u30FF\u4E00-\u9FFF]", a.alt or ""):
        return False
    alt = (a.alt or "").strip()
    if not alt or alt.lower().startswith("og:") or about_entity(alt, name):
        return True
    # un nom propre qui n'est pas celui de l'entité (ex. « David Hallyday ») : autre sujet
    return not re.fullmatch(r"([A-ZÉÈÀ][\w'’-]*\s?){1,4}", alt)


def _host(u: str | None) -> str:
    return (urlparse(u or "").hostname or "").replace("www.", "")


def _page_key(s) -> str:
    return _ascii(urlparse(s.url or "").path.replace("-", " ").replace("_", " ") + " " + s.title)


def core_pages(inp: BusinessInput, ev: Evidence) -> list:
    """Pages exploitables pour les rubriques métier : site officiel + liens saisis dans le formulaire."""
    refs = set(inp.references)
    return [s for s in ev.sources if s.url and not LISTING_RE.search(s.url)
            and (s.kind == SourceKind.website or s.url in refs) and len(s.text or "") > 80]


def core_sections(inp: BusinessInput, ev: Evidence, cat: str, pages: list | None = None,
                  used: set | None = None) -> list[Section]:
    """Rubriques incontournables du type (ex. salle de sport : tarifs, planning, coachs, essai),
    créées seulement quand une page correspondante existe : le contenu vient de cette page."""
    pages = core_pages(inp, ev) if pages is None else pages
    used = set() if used is None else used
    out = []
    for sid, title, icon, typ, pattern, why in TEMPLATES.get(cat, []):
        page = next((s for s in pages if s.url not in used and re.search(pattern, _page_key(s))), None)
        if page:
            used.add(page.url)
            out.append(Section(id=sid, title=title, type=SectionType(typ), icon=icon,
                               items=[ContentItem(title=title, body=clean_md(page.text)[:2500], source_url=page.url)], why=why))
        elif sid == "hours" and ev.contact.get("hours"):
            out.append(Section(id=sid, title=title, type=SectionType.custom_page, icon=icon,
                               items=[ContentItem(title=title, body=ev.contact["hours"], source_url=inp.url)], why=why))
        elif (found := _passages(pages, pattern, 1 if sid in ("trial", "booking", "join", "tickets") else 2)):
            # pas de page dédiée : les phrases du site qui en parlent (ex. « séance d'essai offerte »)
            body, src = found
            out.append(Section(id=sid, title=title, type=SectionType(typ), icon=icon,
                               items=[ContentItem(title=title, body=body, source_url=src)], why=why))
    return out


def _passages(pages: list, pattern: str, need: int = 2) -> tuple[str, str] | None:
    """Phrases des pages qui contiennent le motif (au moins `need`), et la page d'où vient la première."""
    rx = re.compile(pattern, re.I)
    hits, src, seen = [], None, set()
    for p in pages:
        for sent in re.split(r"(?<=[.!?])\s+|\n+", p.text or ""):
            sent = sent.strip(" -•*#")
            if 30 < len(sent) < 280 and rx.search(_ascii(sent)) and sent.lower() not in seen:
                seen.add(sent.lower())
                hits.append(sent)
                src = src or p.url
        if len(hits) >= 8:
            break
    return ("\n\n".join(clean_md(h) for h in hits[:8]), src) if len(hits) >= need else None


def ensure_core_sections(inp: BusinessInput, ev: Evidence, cat: str, out: list[Section], log=lambda *_: None) -> list[Section]:
    """Après l'IA : ajoute les rubriques métier du type qu'elle a oubliées (si une page source existe)."""
    # mot-clé du titre de la rubrique (tarif, plann, coach, essai, carte...) : l'IA l'a-t-elle déjà ?
    pattern_of = {t[0]: next((w[:5] for w in re.findall(r"\w+", _ascii(t[1])) if len(w) > 3), t[0]) for t in TEMPLATES.get(cat, [])}
    covered = {it.source_url for sec in out for it in sec.items if it.source_url}
    added = []
    for sec in core_sections(inp, ev, cat):
        pat = pattern_of.get(sec.id, "")
        present = any(re.search(pat, _ascii(x.title + " " + x.id)) for x in out) if pat else False
        if sec.id == "hours":
            present = present or any(re.search(r"horaire", _ascii(x.title)) for x in out)
        src = sec.items[0].source_url if sec.items else None
        if present or (src and src in covered and src != inp.url):
            continue
        if any(x.id == sec.id for x in out):
            sec.id = f"{sec.id}-{cat}"
        added.append(sec)
    if added:
        log(f"  + rubriques métier ajoutées : {[x.title for x in added]}")
        pos = 1 + sum(1 for x in out[1:3] if x.type == SectionType.custom_page and re.search(r"propos|presentation|histoire", _ascii(x.title)))
        out[pos:pos] = added
    return out


def sections(inp: BusinessInput, ev: Evidence, analysis: "Analysis") -> list[Section]:
    from ..sources.search import DIRECTORY_HOSTS, SOCIAL
    cat = analysis.category_key
    name = inp.name
    user_host = _host(inp.url)
    # site « officiel » : l'URL donnée par l'utilisateur l'est toujours ; sinon son domaine doit parler de l'entité
    web = [s for s in ev.sources if s.kind == SourceKind.website
           and ((user_host and _host(s.url) == user_host) or cat not in ("person", "brand")
                or about_entity(re.sub(r"[-.]", " ", _host(s.url)), name))]
    official_hosts = {h for h in [user_host, *(_host(s.url) for s in web)] if h}
    imgs = [a for a in ev.images if _good_image(a, name)]
    out = [Section(id="home", title="Accueil", type=SectionType.home, icon="home",
                   items=[ContentItem(title=analysis.app_name, body=analysis.profile.summary,
                                      image_url=imgs[0].url if imgs else None, source_url=inp.url)],
                   why="Point d'entrée de l'app")]
    used: set[str] = set()
    pages = [s for s in web if not LISTING_RE.search(s.url or "")]
    if pages:
        about = next((s for s in pages if re.search(r"propos|histoire|qui sommes|about|presentation|concept", _page_key(s))), pages[0])
        used.add(about.url)
        out.append(Section(id="about", title="À propos", type=SectionType.custom_page, icon="info",
                           items=[ContentItem(title=about.title or "Qui sommes-nous", body=_first_sentences(about.text, 6, 1500)
                                              or clean_md(about.text)[:1500], source_url=about.url)], why="Présenter l'activité"))
    # sections métier propres à la catégorie, remplies avec la page correspondante du site
    out.extend(core_sections(inp, ev, cat, pages, used))
    if pages:
        # actualités : uniquement des articles (pas les pages de liste /blog/page/2)
        news = [s for s in pages if s.url not in used and s.url != inp.url
                and re.search(r"actu|news|blog|article|\d{4}/\d{2}/", s.url or "", re.I)]
        if news:
            out.append(Section(id="news", title="Actualités", type=SectionType.article, icon="newspaper",
                               items=[ContentItem(title=s.title, summary=_first_sentences(s.text, 2), body=_first_sentences(s.text, 8, 2000),
                                                  source_url=s.url) for s in news[:5]], why="Fidéliser"))
    if not pages:  # pas de site officiel : une présentation tirée des sources qui parlent de l'entité
        bio = next((s for s in ev.sources if s.kind in (SourceKind.search, SourceKind.article)
                    and re.search(r"biograph|portrait|qui est|histoire|à propos", s.title + s.text[:200], re.I)
                    and about_entity(s.title + s.text[:300], name, strict=True)), None)
        if bio:
            out.append(Section(id="about", title="Biographie" if cat == "person" else "À propos", type=SectionType.custom_page,
                               icon="info", items=[ContentItem(title=name, body=clean_md(bio.text)[:1500], source_url=bio.url)],
                               why="Présenter l'entité"))
    # agenda / presse : sources externes qui parlent bien de CETTE entité
    city_toks = name_tokens(inp.city or "") if cat not in ("person", "brand") else []
    events, news = [], []
    for s in ev.sources:
        if s.kind not in (SourceKind.search, SourceKind.article) or not about_entity(s.title, name, strict=True):
            continue
        h = _host(s.url)
        if h in official_hosts or any(d in (s.url or "") for d in DIRECTORY_HOSTS + SOCIAL):
            continue  # notre propre site, un annuaire ou un réseau social : pas de la presse
        if city_toks and not any(t in _ascii(s.title + " " + (s.url or "") + " " + s.text[:600]) for t in city_toks):
            continue  # une autre agence / un autre club du même réseau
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
        items, used_t = [], set()
        for i, a in enumerate(imgs[:12], 1):
            alt = (a.alt or "").strip()
            good = alt and not alt.startswith("og:") and len(alt) > 3 and _ascii(alt) != _ascii(name) and _ascii(alt) not in used_t
            if good:
                t = alt[:80]
            else:  # titre de la page d'où vient la photo (« Planning des cours »), sinon le nom de l'entité
                page_t = next((s.title for s in web if s.url == a.source_url and s.title), "")
                page_t = re.split(r"\s[|\-–:]\s", page_t)[0].strip() if page_t else ""
                t = page_t if page_t and _ascii(page_t) != _ascii(name) else name
                base, k = t, 2
                while _ascii(t) in used_t:
                    t, k = f"{base} ({k})", k + 1
            used_t.add(_ascii(t))
            items.append(ContentItem(title=t, image_url=a.url, source_url=a.source_url))
        out.append(Section(id="gallery", title="Galerie", type=SectionType.gallery, icon="image",
                           items=items, why="Montrer le lieu et les produits"))
    # vidéos : le nom complet doit figurer dans le titre (pas un homonyme)
    vids, seen_v = [], set()
    for s in ev.sources:
        m = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/)([\w-]{6,})", s.url or "")
        if m and about_entity(s.title, name, strict=True) and m.group(1) not in seen_v:
            seen_v.add(m.group(1))
            vids.append(ContentItem(title=re.sub(r"\s*[-|]\s*YouTube$", "", s.title), link=s.url, source_url=s.url,
                                    image_url=f"https://img.youtube.com/vi/{m.group(1)}/hqdefault.jpg"))
    if vids:
        out.append(Section(id="videos", title="Clips" if cat == "person" else "Vidéos", type=SectionType.video,
                           icon="play", items=vids[:8], why="Voir et écouter"))
    od = next((s for s in ev.sources if s.kind == SourceKind.open_data), None)
    addr = ev.contact.get("address")
    # pas de carte pour une personne (l'adresse trouvée serait celle d'une société homonyme)
    if addr and cat not in ("person", "brand"):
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


def enrich_sections(inp: BusinessInput, ev: Evidence, cat: str, out: list[Section], log=lambda *_: None) -> list[Section]:
    """Accueil riche : actualités du blog, vidéos du site, galerie d'au moins 6 photos, quand les sources le
    permettent (l'IA ou l'heuristique en laisse souvent trop peu)."""
    name = inp.name
    added = []
    # 1. actualités : articles du flux RSS du site
    posts = [s for s in ev.sources if s.data.get("feed")]
    if posts:
        # seulement une rubrique d'actualités (pas « Tarifs » ou « Horaires » même si elles sont de type article)
        news = next((x for x in out if x.type == SectionType.article
                     and re.search(r"actu|news|blog|conseil|article|journal|nouveaut", _ascii(f"{x.id} {x.title}"))), None)
        if news is None:
            news = Section(id="news", title="Actualités", type=SectionType.article, icon="newspaper", items=[],
                           why="Suivre la vie de la structure")
            out.insert(min(2, len(out)), news)
        have = {_ascii(it.title) for it in news.items}
        for s in posts:
            if len(news.items) >= 8:
                break
            if _ascii(s.title) in have:
                continue
            have.add(_ascii(s.title))
            news.items.append(ContentItem(title=s.title, date=s.data.get("date"), image_url=s.data.get("image"),
                                          summary=_first_sentences(s.text, 2, 300), body=_first_sentences(s.text, 10, 2500),
                                          link=s.url, source_url=s.url))
        added.append(f"{news.title} ({len(news.items)})")
    # 2. vidéos intégrées au site officiel
    vids = [s for s in ev.sources if s.data.get("on_site")]
    if vids:
        sec = next((x for x in out if x.type == SectionType.video), None)
        if sec is None:
            sec = Section(id="videos", title="Vidéos", type=SectionType.video, icon="play", items=[], why="Voir les actions en images")
            out.append(sec)
        have = {it.link for it in sec.items}
        for s in vids[:8]:
            vid = s.url.rsplit("=", 1)[-1]
            if s.url not in have and len(sec.items) < 8:
                sec.items.append(ContentItem(title=s.title or name, link=s.url, source_url=s.data.get("page") or s.url,
                                             image_url=f"https://img.youtube.com/vi/{vid}/hqdefault.jpg"))
        added.append(f"{sec.title} ({len(sec.items)})")
    # 3. galerie : au moins 6 photos quand le site en a
    imgs = [a for a in ev.images if _good_image(a, name)]
    gal = next((x for x in out if x.type == SectionType.gallery), None)
    if len(imgs) >= 3 and (gal is None or len(gal.items) < 6):
        if gal is None:
            gal = Section(id="gallery", title="Galerie", type=SectionType.gallery, icon="image", items=[],
                          why="Montrer les actions et les lieux")
            out.append(gal)
        have = {it.image_url for it in gal.items}
        titles = {_ascii(it.title) for it in gal.items}
        for a in imgs:
            if len(gal.items) >= 12:
                break
            if a.url in have:
                continue
            t = (a.alt or "").strip()
            t = t if t and not t.lower().startswith("og:") and len(t) < 90 else name
            base, k = t, 2
            while _ascii(t) in titles:
                t, k = f"{base} ({k})", k + 1
            titles.add(_ascii(t))
            have.add(a.url)
            gal.items.append(ContentItem(title=t, image_url=a.url, source_url=a.source_url))
        added.append(f"{gal.title} ({len(gal.items)})")
    if added:
        log(f"  + contenus ajoutés depuis le site : {', '.join(added)}")
    return out


def split_paragraphs(text: str, per: int = 3) -> str:
    """Sans IA : un long bloc devient des paragraphes courts (3 phrases), sans doublon de phrase."""
    sents, seen = [], set()
    for x in re.split(r"(?<=[.!?])\s+", clean_md(text or "")):
        k = _ascii(x)[:80]
        if x.strip() and k not in seen:
            seen.add(k)
            sents.append(x.strip())
    return "\n\n".join(" ".join(sents[i:i + per]) for i in range(0, len(sents), per))
