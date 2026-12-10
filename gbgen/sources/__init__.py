"""Étape 1 : collecter des informations sur l'entreprise à partir de tout ce qu'on trouve."""
from __future__ import annotations

import re
from typing import Callable, Optional
from urllib.parse import urlparse

from .. import config
from ..content_filter import sensitive_reason
from ..models import Asset, BusinessInput, Evidence, Source, SourceKind
from . import opendata, search, website


Ask = Callable[[str, list[str]], Optional[str]]


def _no_ask(question: str, choices: list[str]) -> Optional[str]:
    return None


def _as_url(ans: Optional[str]) -> Optional[str]:
    """Réponse libre qui est une adresse de site (« vitaliberte.fr ») -> URL complète."""
    a = (ans or "").strip()
    if re.match(r"^(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?$", a):
        return a if a.startswith("http") else f"https://{a}"
    return None


def _city_page(url: str, city_toks: list[str]) -> bool:
    """Page propre à une ville (…/salle-de-sport/corte/) : la ville est un mot entier du chemin
    (« mission-corseacare » ne compte pas pour « Corse »)."""
    words = set(re.findall(r"[a-z0-9]+", search._ascii(urlparse(url or "").path)))
    return bool(city_toks) and any(t in words for t in city_toks)


def site_name(url: str, found: list[Source]) -> Optional[str]:
    """Nom de l'entité tel que l'écrit son site : le morceau de titre le plus proche du domaine."""
    import difflib
    host = urlparse(url).hostname or ""
    core = search.host_core(url)
    titles = [s.title for s in found if s.url and (urlparse(s.url).hostname or "") == host and s.title]
    best, score = None, 0.0
    for t in titles:
        for part in re.split(r"\s[|\-–:·]\s", t):
            part = part.strip()
            if not part or len(part) > 40:
                continue
            r = difflib.SequenceMatcher(None, re.sub(r"[^a-z0-9]", "", search._ascii(part)), core).ratio()
            if r > score:
                best, score = part, r
    return best if score >= 0.8 else None


def _resolve(ans: Optional[str], cands: list[dict], opts: list[str], inp: BusinessInput, log,
             pool: Optional[list[dict]] = None) -> tuple[str, Optional[str]]:
    """Interprète la réponse de l'utilisateur : ("url", adresse) | ("none", None) | ("search", indice) | ("keep", None)."""
    from .location import find_city
    a = (ans or "").strip()
    if not a:
        return "keep", None
    if _as_url(a) and a not in opts:
        return "url", _as_url(a)
    if a in opts:
        return ("none", None) if a.startswith(("Aucun", "Non")) else ("url", cands[opts.index(a)]["url"]) \
            if opts.index(a) < len(cands) else ("keep", None)
    if re.match(r"^(oui|yes|c'est (ça|ca)|ok)\b", search._ascii(a)):
        return "keep", None
    # réponse libre (« c'est celui de corte en corse ») : ville + mots, puis le candidat qui y correspond le mieux
    city = find_city(a)
    if city and city != inp.city:
        inp.city = city
        log(f"  📍 ville précisée : {city}")
    toks = [t for t in search._tokens(a) if t not in {"celui", "celle", "cest", "est", "pas", "non", "oui", "bien", "site"}]
    scored = sorted(((sum(t in c["blob"] for t in toks), c) for c in (pool or cands) if not search.is_foreign(c["url"], c["blob"])
                     or not inp.city), key=lambda x: -x[0])
    if scored and scored[0][0] > 0:
        return "url", scored[0][1]["url"]
    return "search", a


def _pick_site(inp: BusinessInput, found: list[Source], log, ask: Ask, depth: int = 0) -> Optional[str]:
    """Choisit le site officiel parmi les résultats : nom proche du domaine, bonne ville, pas d'homonyme étranger.
    En cas de doute (orthographe différente, ville absente, plusieurs candidats), pose la question à l'utilisateur,
    et une réponse libre sert d'indice (nouvelle recherche si besoin)."""
    city_toks = search._tokens(inp.city or "")
    cands: dict[str, dict] = {}
    for s in found:
        if not s.url or s.kind != SourceKind.search:
            continue
        sim = search.name_similarity(s.url, inp.name)
        if sim < 0.75:
            continue
        host = urlparse(s.url).hostname or ""
        c = cands.setdefault(host, {"url": s.url, "sim": sim, "city": False, "foreign": False, "title": s.title, "blob": ""})
        blob = search._ascii(f"{s.url} {s.title} {s.text}")
        c["blob"] += " " + blob
        if city_toks and any(t in blob for t in city_toks):
            c["city"] = True
            if not _city_page(c["url"], city_toks) and _city_page(s.url, city_toks):
                c["url"] = s.url  # page de la ville d'un réseau (…/corte/)
        c["foreign"] = c["foreign"] or (bool(inp.city) and search.is_foreign(s.url, s.text))
    for c in cands.values():
        if c["foreign"]:
            log(f"  ✕ homonyme écarté (hors de France) : {c['url']}")
    ranked = sorted([c for c in cands.values() if not c["foreign"]], key=lambda c: (c["city"], c["sim"]), reverse=True)
    if not ranked:
        return None
    best = ranked[0]
    for c in ranked:  # on part de l'accueil du site, sauf page propre à la ville (réseau / chaîne)
        u = urlparse(c["url"])
        if not _city_page(c["url"], city_toks):
            c["url"] = f"{u.scheme}://{u.hostname}/"
    host = urlparse(best["url"]).hostname or best["url"]
    import difflib
    parts = [p.strip() for p in re.split(r"\s[|\-–:]\s", best["title"] or "") if p.strip()] or [host]
    label = max(parts, key=lambda p: difflib.SequenceMatcher(None, search._ascii(p), search._ascii(inp.name)).ratio())[:60]

    def handle(ans: Optional[str], shown: list[dict], opts: list[str]) -> Optional[str]:
        kind, val = _resolve(ans, shown, opts, inp, log, ranked)
        if kind == "url":
            return val
        if kind == "none":
            return None
        if kind == "search" and depth == 0:  # nouvel indice : on relance une recherche ciblée
            log(f"  ↻ nouvelle recherche : {inp.name} {val}")
            more = [Source(kind=search.classify(r["url"]), url=r["url"], title=r["title"], text=r["snippet"][:800])
                    for r in search.search(f"{inp.name} {val}")]
            return _pick_site(inp, more + found, log, ask, depth + 1)
        return best["url"]

    if inp.city and not best["city"]:
        # aucune page ne cite la ville : on ne devine pas
        shown = ranked[:3]
        opts = [urlparse(c["url"]).hostname or c["url"] for c in shown]
        return handle(ask(f"Je ne trouve pas de site de « {inp.name} » qui parle de {inp.city}. Est-ce l'un de ceux-ci ?",
                          opts + ["Aucun de ceux-là"]), shown, opts + ["Aucun de ceux-là"])
    close = [c for c in ranked[1:4] if c["sim"] >= 0.85 and c["city"] == best["city"]]
    if close and not best["city"]:  # plusieurs sites plausibles que la ville ne départage pas
        shown = [best, *close]
        opts = [urlparse(c["url"]).hostname or c["url"] for c in shown]
        return handle(ask(f"J'ai trouvé plusieurs sites pour « {inp.name} ». Lequel est le bon ?", opts + ["Aucun de ceux-là"]),
                      shown, opts + ["Aucun de ceux-là"])
    if best["sim"] < 1.0:  # orthographe proche mais différente : « vita liberta » -> vitaliberte.fr
        log(f"  ❔ Vous vouliez dire « {label} » ({host}) ?")
        in_label = any(t in search._ascii(label) for t in city_toks)
        opts = ["Oui, c'est ça", f"Non, je cherche bien « {inp.name} »"]
        return handle(ask(f"Vous vouliez dire « {label} » ({host})" + (f" à {inp.city}" if inp.city and not in_label else "")
                          + " ?", opts), [best], opts)
    return best["url"]


def gather(inp: BusinessInput, log=lambda *_: None, ask: Ask = _no_ask) -> Evidence:
    ev = Evidence()
    if inp.description:
        ev.sources.append(Source(kind=SourceKind.user, title="Description fournie", text=inp.description))

    # 1. recherche web (sert aussi à trouver le site s'il manque)
    log("Recherche web...")
    found = search.discover(inp.name, inp.city, log=log)
    if inp.city:  # entité située en France : on écarte les homonymes étrangers (Hong Kong, Russie, Italie…)
        kept = [s for s in found if not search.is_foreign(s.url, f"{s.title} {s.text}")]
        if len(kept) < len(found):
            log(f"  ✕ {len(found) - len(kept)} résultat(s) étranger(s) écarté(s)")
        found = kept
    had_city = bool(inp.city)
    url = inp.url or _pick_site(inp, found, log, ask)
    if inp.city and not had_city:  # ville apprise par la réponse de l'utilisateur : même filtre
        found = [s for s in found if not search.is_foreign(s.url, f"{s.title} {s.text}")]
    if url and not inp.url and search.name_similarity(url, inp.name) < 1.0:
        # site choisi avec une orthographe différente (« vita liberta » -> vitaliberte.fr) : l'entité prend
        # le nom du site, et réseaux / vidéos / presse sont recherchés à nouveau avec ce nom (sinon homonymes)
        real = site_name(url, found)
        if real and search._ascii(real) != search._ascii(inp.name):
            log(f"  ✎ nom corrigé : « {inp.name} » → « {real} »")
            inp.name = real
            log("Recherche web (nom corrigé)...")
            found = [s for s in search.discover(inp.name, inp.city, log=log)
                     if not (inp.city and search.is_foreign(s.url, f"{s.title} {s.text}"))]
    if not url and search.provider():  # le site officiel n'est pas dans les résultats : on essaie nom.fr / nom.com
        for guess in search.official_guesses(inp.name):
            html = website.fetch_html(guess)
            if html and any(t in html[:5000].lower() for t in search._tokens(inp.name)):
                url = guess
                log(f"  site officiel trouvé : {guess}")
                break
    if not url and not inp.city:
        url = search.guess_website(found, inp.name)

    # 2. exploration du site web : depuis l'accueil, sauf page de ville d'un réseau ou adresse donnée
    if url and not inp.url and not _city_page(url, search._tokens(inp.city or "")):
        u = urlparse(url if url.startswith("http") else f"https://{url}")
        url = f"{u.scheme}://{u.hostname}/"
    if url:
        log(f"Exploration du site {url}...")
        website.crawl(url, ev, log=log)
    else:
        log("Aucun site web trouvé")

    # 3. références de l'utilisateur (réseaux, articles...) - chacune récupérée comme une page unique
    for ref in inp.references:
        log(f"Référence {ref}...")
        html = website.fetch_html(ref)
        if html:
            src, _ = website.parse_page(ref, html, ev)
            src.kind = search.classify(ref)
            if src.kind == SourceKind.search:
                src.kind = SourceKind.article
            ev.sources.append(src)
        for host, net in website.SOCIAL_HOSTS.items():  # lien réseau saisi par l'utilisateur = profil officiel
            if host in ref:
                ev.socials[net] = ref

    ev.sources.extend(found)
    city_toks = search._tokens(inp.city or "")
    for s in found:
        # avec une ville : un profil trouvé par la recherche doit la citer (sinon homonyme probable)
        if city_toks and not any(t in search._ascii(f"{s.title} {s.text}") for t in city_toks):
            continue
        if s.kind == SourceKind.social and s.url and search.social_profile(s.url, inp.name):
            for host, net in website.SOCIAL_HOSTS.items():
                if host in s.url:
                    ev.socials.setdefault(net, s.url)

    # 3b. photos de presse : l'image de partage (og:image) des articles qui parlent de l'entité
    press = [s for s in found if s.kind in (SourceKind.article, SourceKind.search) and s.url
             and any(t in s.title.lower() for t in search._tokens(inp.name))
             and not sensitive_reason(s.title, s.text, s.url)][:5]
    for s in press:
        html = website.fetch_html(s.url)
        if not html:
            continue
        m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html) or \
            re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', html)
        if m and m.group(1).startswith("http"):
            ev.images.append(Asset(url=m.group(1), alt=s.title[:120], source_url=s.url))

    # 3c. photos Google Images (Serper) : bandeau et galerie quand le site en a peu
    if config.SERPER_API_KEY:
        q = " ".join(x for x in (inp.name, inp.city) if x)
        have = {a.url for a in ev.images}
        imgs = search.serper_images(q, inp.name, n=8, hero=True) + search.serper_images(q, inp.name, n=12)
        added = 0
        for x in imgs:
            if x["url"] not in have:
                have.add(x["url"])
                ev.images.append(Asset(url=x["url"], alt=x["title"][:120], source_url=x["page"]))
                added += 1
        if added:
            log(f"  {added} photo(s) trouvée(s) par la recherche d'images")

    # 4. données ouvertes
    log("Données ouvertes (SIRENE)...")
    ev.sources.extend(opendata.lookup(inp.name, inp.city, log=log))
    for s in ev.sources:
        if s.kind == SourceKind.open_data and s.data.get("adresse"):
            ev.contact.setdefault("address", s.data["adresse"])
            break
    return ev
