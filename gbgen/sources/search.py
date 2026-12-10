"""Recherche web : trouve le site (s'il n'est pas fourni), les réseaux sociaux, annuaires, articles de presse.

Fonctionne avec Tavily, Serper ou Brave, selon la clé définie. Sans clé -> renvoie [].
Responsable : rôle A (sources).
"""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse

import httpx

from .. import config
from ..models import Source, SourceKind

DIRECTORY_HOSTS = ["pagesjaunes", "tripadvisor", "google.com/maps", "yelp", "thefork", "lafourchette",
                   "booking.com", "societe.com", "pappers", "annuaire", "petitfute", "routard",
                   # avis agrégés, cartes et fiches d'annuaire : jamais de la presse
                   "lib.reviews", "trustpilot", "avis-verifies", "openstreetmap", "osm.org", "mappy", "waze", "foursquare",
                   "justacote", "cylex", "hoodspot", "infobel", "118712", "kompass", "starofservice", "mapcarta",
                   "wikimapia", "yably", "horaires.lefigaro", "fitadvisor", "gymlib", "pagesjaunes", "sortlist", "local.fr"]
PRESS_HOSTS = ["corsematin", "corse-matin", "ouest-france", "lemonde", "lefigaro", "francebleu", "france3",
               "leparisien", "20minutes", "actu.fr", "ladepeche", "midilibre", "nicematin", "varmatin"]
SOCIAL = ["facebook.com", "instagram.com", "linkedin.com", "youtube.com", "tiktok.com", "x.com", "twitter.com"]


def provider() -> str | None:
    if config.TAVILY_API_KEY:
        return "tavily"
    if config.SERPER_API_KEY:
        return "serper"
    if config.BRAVE_API_KEY:
        return "brave"
    return None


def search(query: str, n: int = 8) -> list[dict]:
    """Renvoie [{title, url, snippet}]. « site:domaine » est géré par chaque fournisseur."""
    p = provider()
    m = re.search(r"\s*site:(\S+)", query)
    domain = m.group(1) if m else None
    if domain and p == "tavily":
        query = query.replace(m.group(0), "")
    try:
        if p == "tavily":
            body = {"api_key": config.TAVILY_API_KEY, "query": query, "max_results": n, "search_depth": "basic"}
            if domain:
                body["include_domains"] = [domain]
            r = httpx.post("https://api.tavily.com/search", timeout=20, json=body)
            r.raise_for_status()
            return [{"title": x.get("title", ""), "url": x["url"], "snippet": x.get("content", "")} for x in r.json().get("results", [])]
        if p == "serper":
            r = httpx.post("https://google.serper.dev/search", timeout=20,
                           headers={"X-API-KEY": config.SERPER_API_KEY},
                           json={"q": query, "num": n, "gl": "fr", "hl": "fr"})
            r.raise_for_status()
            return [{"title": x.get("title", ""), "url": x["link"], "snippet": x.get("snippet", "")} for x in r.json().get("organic", [])]
        if p == "brave":
            r = httpx.get("https://api.search.brave.com/res/v1/web/search", timeout=20,
                          headers={"X-Subscription-Token": config.BRAVE_API_KEY, "Accept": "application/json"},
                          params={"q": query, "count": n, "country": "fr", "search_lang": "fr"})
            r.raise_for_status()
            return [{"title": x.get("title", ""), "url": x["url"], "snippet": x.get("description", "")}
                    for x in r.json().get("web", {}).get("results", [])]
    except httpx.HTTPError:
        return []
    return []


def classify(url: str) -> SourceKind:
    u = url.lower()
    if any(s in u for s in SOCIAL):
        return SourceKind.social
    if any(s in u for s in DIRECTORY_HOSTS):
        return SourceKind.directory
    if any(s in u for s in PRESS_HOSTS):
        return SourceKind.article
    return SourceKind.search


def discover(name: str, city: str | None = None, log=lambda *_: None) -> list[Source]:
    """Lance quelques requêtes ciblées et renvoie des sources classées (extraits seulement)."""
    if not provider():
        log("  no search API key, skipping web search")
        return []
    loc = f" {city}" if city else ""
    queries = [f'"{name}"{loc}', *([f"{name}{loc}"] if city else []), f'"{name}"{loc} avis', f'"{name}"{loc} actualité article',
               f'{name} site:instagram.com', f'{name} site:facebook.com', f'{name} site:youtube.com',
               f'"{name}" site officiel']
    out, seen = [], set()
    for q in queries:
        for r in search(q):
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            out.append(Source(kind=classify(r["url"]), url=r["url"], title=r["title"], text=r["snippet"][:800]))
        log(f"  search '{q}': {len(out)} results so far")
    return out


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def _tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"\w+", unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode())
            if len(t) > 2]


FOREIGN_TLDS = (".hk", ".ru", ".it", ".cn", ".de", ".es", ".pt", ".co.uk", ".uk", ".jp", ".kr", ".tw", ".br", ".pl",
                ".nl", ".ro", ".ua", ".by", ".kz", ".in", ".sg", ".my", ".id", ".vn", ".th", ".tr", ".gr", ".cz", ".hu")
# domaines nationaux acceptés pour une entité française (.fr, .re…, et les génériques détournés)
FRENCH_OK_CC = {"fr", "re", "gp", "mq", "gf", "yt", "pm", "nc", "pf", "eu", "io", "co", "me", "tv", "ai", "app", "gg", "ly",
                "to", "fm", "cc", "ws", "la"}
FOREIGN_SUB = re.compile(r"^(ru|it|hk|cn|zh|de|es|pt|uk|jp|pl|nl|tr|br|in|id|ar)\.", re.I)
FOREIGN_PATH = re.compile(r"/(ru|it|zh|zh-hk|en-hk|hk|cn|de|es|pt|ja|ko|pl|tr)(/|$)", re.I)
_STOP = {
    "fr": {"le", "la", "les", "des", "est", "pour", "avec", "une", "du", "dans", "nous", "vous", "sur", "et"},
    "it": {"il", "della", "che", "per", "gli", "sono", "una", "non", "con", "del", "di", "nel", "alla"},
    "en": {"the", "and", "of", "to", "with", "for", "is", "our", "your", "we", "in", "on"},
}


def is_foreign(url: str | None, text: str = "") -> bool:
    """Source manifestement étrangère (domaine, sous-domaine ou chemin de langue, alphabet, langue du texte).
    Sert quand l'entité est située en France : écarte les homonymes de Hong Kong, de Russie, d'Italie…"""
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    if host.endswith(FOREIGN_TLDS) or FOREIGN_SUB.match(host) or FOREIGN_PATH.search(u.path or ""):
        return True
    tld = host.rsplit(".", 1)[-1] if "." in host else ""
    if len(tld) == 2 and tld not in FRENCH_OK_CC:  # domaine national étranger (.ae, .ch, .ma…), même en français
        return True
    if re.search(r"[\u0400-\u04FF\u0590-\u06FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]", text or ""):
        return True
    words = re.findall(r"[a-zà-ÿ']+", (text or "").lower())
    counts = {k: sum(w in v for w in words) for k, v in _STOP.items()}
    return counts["fr"] < max(counts["it"], counts["en"]) and max(counts["it"], counts["en"]) >= 4


def is_official(url: str, name: str) -> bool:
    """Le domaine reprend le nom (patrickfiori.fr, grandcafenapoleon.com...)."""
    host = (urlparse(url).hostname or "").replace("www.", "").replace("-", "")
    toks = _tokens(name)
    return bool(toks) and sum(t in host for t in toks) >= max(1, len(toks) - 1)


NOT_PROFILE = {"p", "reel", "reels", "tv", "stories", "popular", "explore", "tags", "hashtag", "watch", "results",
               "search", "posts", "status", "shorts", "groups", "events", "photo", "photos", "videos", "sharer",
               "share", "intent", "playlist", "public", "topic", "discover", "tag"}


def social_profile(url: str, name: str) -> bool:
    """URL de profil (instagram.com/compte, youtube.com/@chaine...) qui ressemble au nom :
    pas un post, une page sujet (instagram.com/popular/...), ni une page fan (Nom20233)."""
    u = urlparse(url)
    parts = [x for x in u.path.split("/") if x]
    if not parts or any(x.lower() in NOT_PROFILE for x in parts):
        return False
    host = (u.hostname or "").lower()
    if "youtube" in host:
        if not (parts[0].startswith("@") or (parts[0] in ("c", "channel", "user") and len(parts) == 2)):
            return False
    elif len(parts) != 1:
        return False
    handle = unicodedata.normalize("NFKD", parts[-1].lower()).encode("ascii", "ignore").decode()
    if re.search(r"\d{3,}$|[._-]\d{1,}$", handle) or re.search(r"(fan|fans|club|lovers|news)$", handle):
        return False
    # nom complet (« marevivu ») : un seul mot commun ne suffit pas (« VivuNhaTrang » n'est pas « Mare Vivu »)
    toks = _tokens(name)
    return bool(toks) and sum(t in handle for t in toks) >= max(1, len(toks) - (len(toks) > 2))


def official_guesses(name: str) -> list[str]:
    """Domaines probables du site officiel quand la recherche ne le donne pas (patrickfiori.fr...)."""
    base = "".join(_tokens(name))
    dash = "-".join(_tokens(name))
    out = []
    for b in dict.fromkeys([base, dash]):
        out += [f"https://www.{b}.fr", f"https://www.{b}.com", f"https://{b}.corsica"]
    return out


def host_core(url: str) -> str:
    """vitaliberte.fr -> vitaliberte ; www.u-fornu.corsica -> ufornu"""
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    parts = host.split(".")
    core = parts[-3] if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "gouv") else (parts[-2] if len(parts) >= 2 else host)
    return core.replace("-", "")


def name_similarity(url: str, name: str) -> float:
    """Ressemblance entre le domaine et le nom (1.0 = identique ; « vitaliberte » vs « vitaliberta » ≈ 0.9)."""
    import difflib
    key = "".join(_tokens(name)) or _ascii(name).replace(" ", "")
    core = host_core(url)
    if not key or not core:
        return 0.0
    if key in core:
        return 1.0
    return difflib.SequenceMatcher(None, key, core).ratio()


def guess_website(results: list[Source], name: str) -> str | None:
    """Site officiel (domaine = nom) en priorité, sinon premier résultat qui n'est ni réseau, ni annuaire, ni presse."""
    for s in results:
        if s.kind == SourceKind.search and s.url and is_official(s.url, name):
            return s.url
    for s in results:
        if s.kind == SourceKind.search and s.url:
            return s.url
    return None


# ---------- Images (Serper, recherche Google Images) ----------
_IMG_CACHE: dict[str, list[dict]] = {}
SIGNED_CDN = re.compile(r"cdninstagram|fbcdn|scontent[.-]|lookaside|gstatic\.com|googleusercontent", re.I)
IMG_JUNK = re.compile(r"logo|icon|favicon|avatar|sprite|placeholder|qr-?code|badge|\.svg", re.I)


def serper_images(query: str, name: str, n: int = 10, hero: bool = False) -> list[dict]:
    """Photos trouvées par Google Images (Serper) pour une requête : {url, title, page, w, h}.
    Filtres : taille et format des règles de design (paysage pour le bandeau), pas de lien signé
    Instagram / Facebook (expire), pas de logo, et le nom complet de l'entité dans le titre ou la page."""
    if not config.SERPER_API_KEY or not query.strip():
        return []
    if query not in _IMG_CACHE:
        try:
            r = httpx.post("https://google.serper.dev/images", timeout=20,
                           headers={"X-API-KEY": config.SERPER_API_KEY},
                           json={"q": query, "num": max(n, 10), "gl": "fr", "hl": "fr"})
            r.raise_for_status()
            _IMG_CACHE[query] = r.json().get("images", []) or []
        except httpx.HTTPError:
            _IMG_CACHE[query] = []
    from ..design_rules import image_ok
    toks = _tokens(name)
    out = []
    for x in _IMG_CACHE[query]:
        u = x.get("imageUrl") or ""
        w, h = int(x.get("imageWidth") or 0), int(x.get("imageHeight") or 0)
        if not u.startswith("http") or SIGNED_CDN.search(u) or IMG_JUNK.search(u):
            continue
        if not image_ok(w, h, hero=hero):
            continue
        blob = _ascii(f"{x.get('title', '')} {x.get('link', '')} {x.get('domain', '')} {x.get('source', '')}")
        blob_compact = re.sub(r"[^a-z0-9]", "", blob)
        if toks and not all(t in blob or t in blob_compact for t in toks):
            continue  # photo d'un homonyme ou d'un autre sujet
        out.append({"url": u, "title": x.get("title", ""), "page": x.get("link"), "w": w, "h": h})
    return out[:n]
