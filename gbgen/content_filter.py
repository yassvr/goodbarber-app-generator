"""Filtre de contenu sensible : une app vitrine ne publie jamais de faits divers sur l'établissement
(décès, accidents, procès, faillite...). Appliqué au plan (étape 4) et juste avant la publication.
"""
from __future__ import annotations

import html
import re
import unicodedata
from urllib.parse import urlparse

# Racines de mots, sans accents, en minuscules (français + anglais)
SENSITIVE = [
    "deces", "decede", "mort", "meurt", "tue", "tuee", "accident", "drame", "tragedie", "tragique",
    "obseques", "funerai", "deuil", "condoleance", "on ne t'oubliera", "repose en paix",
    "proces", "tribunal", "condamn", "garde a vue", "interpell", "mis en examen", "plainte",
    "agression", "agresse", "bagarre", "rixe", "meurtre", "homicide", "cambriol", "braquage",
    "incendie", "intoxication", "fermeture administrative", "liquidation judiciaire", "redressement judiciaire",
    "faillite", "licenciement", "scandale", "victime", "blesse", "hospitalise",
    "death", "died", "dies", "killed", "fatal", "funeral", "lawsuit", "arrested", "robbery", "assault",
    "bankrupt", "scandal", "injured",
]
# mots courts : mot entier (« mort » oui, « mortadelle » non) ; mots longs : racine
_RX = re.compile(r"\b(" + "|".join(re.escape(w) + (r"s?\b" if len(w) <= 5 else "") for w in SENSITIVE) + r")")
SENSITIVE_URL = ["faits-divers", "faitsdivers", "fait-divers", "justice", "necrolog", "obituar", "crime", "police"]


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s) + " "


def sensitive_reason(title: str = "", text: str = "", url: str = "") -> str | None:
    """Renvoie le mot qui rend le contenu sensible, ou None s'il est publiable."""
    m = _RX.search(_plain(f"{title} {text}"))
    if m:
        return m.group(1)
    u = (url or "").lower()
    for w in SENSITIVE_URL:
        if w in u:
            return w
    return None


def item_reason(it) -> str | None:
    return sensitive_reason(it.title, f"{it.summary} {it.body}"[:3000], f"{it.source_url or ''} {it.link or ''}")


def clean_sections(sections, log=lambda *_: None):
    """Retire les éléments sensibles de chaque section (en place) et renvoie les avertissements."""
    warnings = []
    for s in sections:
        keep = []
        for it in s.items:
            r = item_reason(it)
            if not r and re.search(r"[\u0400-\u04FF\u0590-\u06FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]", it.title or ""):
                log(f"   · retiré de « {s.title} » (langue étrangère) : {it.title[:60]}")
                continue
            if not r and getattr(s.type, "value", s.type) in ("article", "events"):
                from .sources.search import DIRECTORY_HOSTS
                u = f"{it.source_url or ''} {it.link or ''}".lower()
                if any(h in u for h in DIRECTORY_HOSTS) or re.match(r"^(way|node|relation)\s+\d+", it.title or "", re.I):
                    log(f"   · retiré de « {s.title} » (avis / carte, pas de la presse) : {it.title[:60]}")
                    continue
            if r:
                warnings.append(f"Contenu sensible écarté ({r}) : {it.title[:80]}")
                log(f"   ⚠ écarté ({r}) : {it.title[:80]}")
            else:
                keep.append(it)
        s.items = keep
    return warnings


def _unescape(s):
    """« &amp;#x27; » -> « ' » : on décode jusqu'à ce que le texte ne change plus."""
    if not isinstance(s, str):
        return s
    for _ in range(3):
        t = html.unescape(s)
        if t == s:
            break
        s = t
    return s


def _img_key(url) -> str:
    u = _unescape(str(url or "")).split("?")[0].split("#")[0].lower()
    return re.sub(r"-\d{2,4}x\d{2,4}(?=\.\w+$)", "", u)


def _host(u) -> str:
    return (urlparse(u or "").hostname or "").replace("www.", "")


def tidy_plan(plan, ev=None, log=lambda *_: None) -> None:
    """Dernier nettoyage avant publication (après l'IA et les juges) : entités HTML décodées,
    pas de doublon dans une rubrique (titre, texte ou image), pas de photo d'une page tierce."""
    from .ai.fallback import about_entity
    name = plan.input.name
    from .sources.search import is_official
    srcs = ev.sources if ev else []
    official = {_host(plan.input.url)} | {_host(s.url) for s in srcs if getattr(s.kind, "value", s.kind) == "website"
                                          or (s.url and is_official(s.url, name))}
    official.discard("")
    # pages de financeurs / partenaires (« Mare Vivu | HLD, groupe d'investissement ») : leur image est la leur
    foreign = {s.url.rstrip("/") for s in srcs if s.url and _host(s.url) not in official
               and re.search(r"invest|fonds|\bfunds?\b|capital|banque|\bbank|sponsor|mecen|partenaire|partner",
                             _plain(f"{s.title} {s.url}"))}
    foreign_imgs = {_img_key(a.url) for a in (ev.images if ev else []) if (a.source_url or "").rstrip("/") in foreign}
    for sec in plan.sections:
        for it in sec.items:
            for f in ("title", "body", "summary", "image_url", "link", "source_url", "address"):
                setattr(it, f, _unescape(getattr(it, f)))
            if it.image_url and re.search(r"cdninstagram|fbcdn|scontent[.-]", it.image_url, re.I):
                it.image_url = None  # lien signé Instagram / Facebook : expire, GoodBarber ne peut pas le lire
        keep, seen = [], set()
        gallery = getattr(sec.type, "value", sec.type) == "gallery"
        for it in sec.items:
            if re.fullmatch(r"\s*(cat[ée]gorie principale|main category)\s*", it.title or "", re.I):
                continue
            if getattr(sec.type, "value", sec.type) == "video" and _host(it.source_url) not in official \
                    and not about_entity(it.title or "", name, strict=True):
                log(f"   · vidéo retirée (ne cite pas « {name} ») : {it.title[:60]}")
                continue
            if it.image_url and _img_key(it.image_url) in foreign_imgs:
                if not gallery:
                    it.image_url = None  # le texte reste, l'image du financeur part
            if gallery and ((it.source_url or "").rstrip("/") in foreign or not it.image_url
                            or _img_key(it.image_url) in foreign_imgs):
                log(f"   · photo retirée de « {sec.title} » (page d'un financeur / partenaire) : {it.title[:60]}")
                continue
            keys = {"t:" + _plain(it.title).strip()}
            if it.image_url and (gallery or not it.body):
                keys.add("i:" + _img_key(it.image_url))
            if len(_plain(it.body)) > 80:
                keys.add("b:" + _plain(re.sub(r"<[^>]+>", " ", it.body))[:200])
            if keys & seen:
                log(f"   · doublon retiré de « {sec.title} » : {it.title[:60]}")
                continue
            seen |= keys
            keep.append(it)
        sec.items = keep


OG_IMAGE = re.compile(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)'
                      r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)', re.I)


def fill_images(plan, ev=None, log=lambda *_: None, max_fetch: int = 10, max_search: int = 10) -> None:
    """Pas de case grise dans l'app : chaque article / événement / page reçoit une image.
    1) l'image de partage (og:image) de la page source de l'article ; 2) sinon une photo de l'établissement
    (galerie, accueil, site), différente d'un élément à l'autre.
    Entre les deux : recherche d'images (Serper) sur le titre de l'élément et le nom, si la clé est là."""
    from urllib.parse import urljoin
    from .sources import website
    pool, seen = [], set()
    for sec in plan.sections:
        if getattr(sec.type, "value", sec.type) in ("gallery", "home"):
            for it in sec.items:
                if it.image_url and _img_key(it.image_url) not in seen:
                    seen.add(_img_key(it.image_url))
                    pool.append(it.image_url)
    for a in (ev.images if ev else []):
        if a.url.startswith("http") and _img_key(a.url) not in seen and not re.search(r"logo|icon|favicon|\.svg", a.url, re.I):
            seen.add(_img_key(a.url))
            pool.append(a.url)
    from .sources.search import serper_images
    name = plan.input.name
    used = {_img_key(it.image_url) for sec in plan.sections for it in sec.items if it.image_url}
    fetched, k, n_og, n_pool, searched, n_search = 0, 0, 0, 0, 0, 0
    for sec in plan.sections:
        typ = getattr(sec.type, "value", sec.type)
        if typ not in ("article", "events", "custom_page", "maps", "catalog"):
            continue
        for it in sec.items:
            if it.image_url:
                continue
            src = it.source_url or it.link or ""
            if fetched < max_fetch and src.startswith("http") and len(urlparse(src).path.strip("/")) > 0:
                fetched += 1
                html_ = website.fetch_html(src) or ""
                m = OG_IMAGE.search(html_[:200000])
                img = m and (m.group(1) or m.group(2))
                if img and not re.search(r"logo|favicon|default", img, re.I):
                    it.image_url = urljoin(src, _unescape(img))
                    n_og += 1
                    continue
            if searched < max_search:  # recherche d'images (Serper) : « titre de l'article + nom de l'entité »
                searched += 1
                q = f"{it.title if typ != 'custom_page' else sec.title} {name} {plan.input.city or ''}".strip()
                hit = next((x["url"] for x in serper_images(q, name, n=5) if _img_key(x["url"]) not in used), None)
                if hit:
                    used.add(_img_key(hit))
                    it.image_url = hit
                    n_search += 1
                    continue
            if pool:
                it.image_url = pool[k % len(pool)]
                k += 1
                n_pool += 1
    if n_og or n_pool or n_search:
        log(f"   · images ajoutées : {n_og} depuis les articles, {n_search} par recherche d'images, "
            f"{n_pool} photos de l'établissement")
