"""Étape 1 : collecter des informations sur l'entreprise à partir de tout ce qu'on trouve."""
from __future__ import annotations

import re
from urllib.parse import urlparse

from ..content_filter import sensitive_reason
from ..models import Asset, BusinessInput, Evidence, Source, SourceKind
from . import opendata, search, website


def gather(inp: BusinessInput, log=lambda *_: None) -> Evidence:
    ev = Evidence()
    if inp.description:
        ev.sources.append(Source(kind=SourceKind.user, title="Description fournie", text=inp.description))

    # 1. recherche web (sert aussi à trouver le site s'il manque)
    log("Recherche web...")
    found = search.discover(inp.name, inp.city, log=log)
    official = [s.url for s in found if s.url and s.kind == SourceKind.search and search.is_official(s.url, inp.name)]
    # réseau / chaîne : on préfère la page de la ville (…/salle-de-sport/corte) à la page région ou à l'accueil
    city_toks = search._tokens(inp.city or "")
    def in_city(u: str) -> bool:
        return bool(city_toks) and any(t in search._ascii(u) for t in city_toks)
    hosts = {urlparse(u).hostname for u in official}
    same_site = [s.url for s in found if s.url and urlparse(s.url).hostname in hosts]  # toutes les pages du site officiel
    url = inp.url or next((u for u in official + same_site if in_city(u)), None) or (official[0] if official else None)
    if not url and search.provider():  # le site officiel n'est pas dans les résultats : on essaie nom.fr / nom.com
        for guess in search.official_guesses(inp.name):
            html = website.fetch_html(guess)
            if html and any(t in html[:5000].lower() for t in search._tokens(inp.name)):
                url = guess
                log(f"  site officiel trouvé : {guess}")
                break
    url = url or search.guess_website(found, inp.name)

    # 2. exploration du site web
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
    for s in found:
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

    # 4. données ouvertes
    log("Données ouvertes (SIRENE)...")
    ev.sources.extend(opendata.lookup(inp.name, inp.city, log=log))
    for s in ev.sources:
        if s.kind == SourceKind.open_data and s.data.get("adresse"):
            ev.contact.setdefault("address", s.data["adresse"])
            break
    return ev
