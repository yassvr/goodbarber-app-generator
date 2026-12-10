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
    queries = [f'"{name}"{loc}', f'"{name}"{loc} avis', f'"{name}"{loc} actualité article',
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
    return any(t in handle for t in _tokens(name))


def official_guesses(name: str) -> list[str]:
    """Domaines probables du site officiel quand la recherche ne le donne pas (patrickfiori.fr...)."""
    base = "".join(_tokens(name))
    dash = "-".join(_tokens(name))
    out = []
    for b in dict.fromkeys([base, dash]):
        out += [f"https://www.{b}.fr", f"https://www.{b}.com", f"https://{b}.corsica"]
    return out


def guess_website(results: list[Source], name: str) -> str | None:
    """Site officiel (domaine = nom) en priorité, sinon premier résultat qui n'est ni réseau, ni annuaire, ni presse."""
    for s in results:
        if s.kind == SourceKind.search and s.url and is_official(s.url, name):
            return s.url
    for s in results:
        if s.kind == SourceKind.search and s.url:
            return s.url
    return None
