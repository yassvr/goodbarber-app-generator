"""Recherche web : trouve le site (s'il n'est pas fourni), les réseaux sociaux, annuaires, articles de presse.

Fonctionne avec Tavily, Serper ou Brave, selon la clé définie. Sans clé -> renvoie [].
Responsable : rôle A (sources).
"""
from __future__ import annotations

import httpx

from .. import config
from ..models import Source, SourceKind

DIRECTORY_HOSTS = ["pagesjaunes", "tripadvisor", "google.com/maps", "yelp", "thefork", "lafourchette",
                   "booking.com", "societe.com", "pappers", "annuaire", "petitfute", "routard"]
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
    """Renvoie [{title, url, snippet}]"""
    p = provider()
    try:
        if p == "tavily":
            r = httpx.post("https://api.tavily.com/search", timeout=20, json={
                "api_key": config.TAVILY_API_KEY, "query": query, "max_results": n, "search_depth": "basic"})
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
    queries = [f'"{name}"{loc}', f'"{name}"{loc} avis', f'"{name}"{loc} actualité article']
    out, seen = [], set()
    for q in queries:
        for r in search(q):
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            out.append(Source(kind=classify(r["url"]), url=r["url"], title=r["title"], text=r["snippet"][:800]))
        log(f"  search '{q}': {len(out)} results so far")
    return out


def guess_website(results: list[Source], name: str) -> str | None:
    """Premier résultat qui n'est pas un réseau social, un annuaire ou un site de presse."""
    for s in results:
        if s.kind == SourceKind.search and s.url:
            return s.url
    return None
