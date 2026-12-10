"""Étape 1 : collecter des informations sur l'entreprise à partir de tout ce qu'on trouve."""
from __future__ import annotations

import re
from typing import Callable, Optional
from urllib.parse import urlparse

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


def _pick_site(inp: BusinessInput, found: list[Source], log, ask: Ask) -> Optional[str]:
    """Choisit le site officiel parmi les résultats : nom proche du domaine, bonne ville, pas d'homonyme étranger.
    En cas de doute (orthographe différente, plusieurs candidats), pose la question à l'utilisateur."""
    city_toks = search._tokens(inp.city or "")
    cands: dict[str, dict] = {}
    for s in found:
        if not s.url or s.kind != SourceKind.search:
            continue
        sim = search.name_similarity(s.url, inp.name)
        if sim < 0.75:
            continue
        host = urlparse(s.url).hostname or ""
        c = cands.setdefault(host, {"url": s.url, "sim": sim, "city": False, "foreign": False, "title": s.title})
        blob = search._ascii(f"{s.url} {s.title} {s.text}")
        if city_toks and any(t in blob for t in city_toks):
            c["city"] = True
            if not any(t in search._ascii(c["url"]) for t in city_toks) and any(t in search._ascii(s.url) for t in city_toks):
                c["url"] = s.url  # page de la ville d'un réseau (…/corte/)
        c["foreign"] = c["foreign"] or (bool(inp.city) and search.is_foreign(s.url, s.text))
    ranked = sorted(cands.values(), key=lambda c: (not c["foreign"], c["city"], c["sim"]), reverse=True)
    ranked = [c for c in ranked if not c["foreign"]] or ([] if inp.city else ranked)
    for c in cands.values():
        if c["foreign"]:
            log(f"  ✕ homonyme écarté (hors de France) : {c['url']}")
    if not ranked:
        return None
    best = ranked[0]
    host = urlparse(best["url"]).hostname or best["url"]
    # plusieurs sites plausibles que la ville ne départage pas : on demande
    close = [c for c in ranked[1:4] if c["sim"] >= best["sim"] - 0.05 and c["city"] == best["city"]]
    if close and not best["city"]:
        opts = [urlparse(c["url"]).hostname or c["url"] for c in [best, *close]]
        ans = ask(f"J'ai trouvé plusieurs sites pour « {inp.name} ». Lequel est le bon ?", opts + ["Aucun de ceux-là"])
        if _as_url(ans) and ans not in opts:
            return _as_url(ans)
        if ans and ans in opts:
            return next(c["url"] for c in [best, *close] if (urlparse(c["url"]).hostname or c["url"]) == ans)
        if ans == "Aucun de ceux-là":
            return None
    if best["sim"] < 1.0:  # orthographe proche mais différente : « vita liberta » -> vitaliberte.fr
        label = (best["title"] or host).split("|")[0].split(" - ")[0].strip()[:60]
        log(f"  ❔ Vous vouliez dire « {label} » ({host}) ?")
        in_label = any(t in search._ascii(label) for t in city_toks)
        ans = ask(f"Vous vouliez dire « {label} » ({host})" + (f" à {inp.city}" if inp.city and not in_label else "") + " ?",
                  ["Oui, c'est ça", f"Non, je cherche bien « {inp.name} »"])
        if _as_url(ans):
            return _as_url(ans)
        if ans and ans.startswith("Non"):
            return None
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
    url = inp.url or _pick_site(inp, found, log, ask)
    if not url and search.provider():  # le site officiel n'est pas dans les résultats : on essaie nom.fr / nom.com
        for guess in search.official_guesses(inp.name):
            html = website.fetch_html(guess)
            if html and any(t in html[:5000].lower() for t in search._tokens(inp.name)):
                url = guess
                log(f"  site officiel trouvé : {guess}")
                break
    if not url and not inp.city:
        url = search.guess_website(found, inp.name)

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

    # 4. données ouvertes
    log("Données ouvertes (SIRENE)...")
    ev.sources.extend(opendata.lookup(inp.name, inp.city, log=log))
    for s in ev.sources:
        if s.kind == SourceKind.open_data and s.data.get("adresse"):
            ev.contact.setdefault("address", s.data["adresse"])
            break
    return ev
