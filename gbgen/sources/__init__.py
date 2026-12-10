"""Étape 1 : collecter des informations sur l'entreprise à partir de tout ce qu'on trouve."""
from __future__ import annotations

from ..models import BusinessInput, Evidence, Source, SourceKind
from . import opendata, search, website


def gather(inp: BusinessInput, log=lambda *_: None) -> Evidence:
    ev = Evidence()
    if inp.description:
        ev.sources.append(Source(kind=SourceKind.user, title="Description fournie", text=inp.description))

    # 1. recherche web (sert aussi à trouver le site s'il manque)
    log("Recherche web...")
    found = search.discover(inp.name, inp.city, log=log)
    url = inp.url or search.guess_website(found, inp.name)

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

    ev.sources.extend(found)
    for s in found:
        if s.kind == SourceKind.social and s.url:
            for host, net in website.SOCIAL_HOSTS.items():
                if host in s.url:
                    ev.socials.setdefault(net, s.url)

    # 4. données ouvertes
    log("Données ouvertes (SIRENE)...")
    ev.sources.extend(opendata.lookup(inp.name, inp.city, log=log))
    for s in ev.sources:
        if s.kind == SourceKind.open_data and s.data.get("adresse"):
            ev.contact.setdefault("address", s.data["adresse"])
            break
    return ev
