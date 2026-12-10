"""Explorateur de site web : page d'accueil + les pages internes les plus utiles.

Extrait : texte nettoyé, images, logo, réseaux sociaux, coordonnées, couleurs du thème, JSON-LD.
Responsable : rôle A (sources).
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .. import config
from ..models import Asset, Evidence, Source, SourceKind

SOCIAL_HOSTS = {
    "facebook.com": "facebook",
    "instagram.com": "instagram",
    "twitter.com": "x",
    "x.com": "x",
    "linkedin.com": "linkedin",
    "youtube.com": "youtube",
    "tiktok.com": "tiktok",
    "pinterest.": "pinterest",
    "tripadvisor.": "tripadvisor",
}
# Pages internes à visiter, par mot-clé dans l'URL ou le texte du lien (FR + EN)
PRIORITY_WORDS = [
    "about", "a-propos", "qui-sommes", "histoire", "presentation", "equipe",
    "contact", "acces", "horaires",
    "menu", "carte", "tarif", "prix", "services", "prestations", "produits", "boutique",
    "actualite", "actu", "news", "blog", "agenda", "evenement", "events", "programme",
    "galerie", "gallery", "photos",
    # pages métier (salle de sport, club, restaurant, association...)
    "abonnement", "planning", "cours", "coach", "activites", "seances", "essai", "reservation", "reserver",
    "adhesion", "adherer", "inscription", "equipe", "chambres", "soins", "itineraire",
]
# pages de liste (pagination, catégories, tags) : jamais des contenus à publier
LISTING_RE = re.compile(r"/page/\d+|[?&]page=|/(category|categorie|tag|tags|author|auteur)/|/feed/?$", re.I)
HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
PHONE_RE = re.compile(r"(?:\+33\s?|0)[1-9](?:[\s.-]?\d{2}){4}")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _client() -> httpx.Client:
    return httpx.Client(
        timeout=config.HTTP_TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": config.USER_AGENT, "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"},
    )


def fetch_html(url: str, client: Optional[httpx.Client] = None) -> Optional[str]:
    own = client is None
    client = client or _client()
    try:
        r = client.get(url)
        if r.status_code >= 400 or "html" not in r.headers.get("content-type", "html"):
            return None
        html = r.text
        # Sites 100 % JS : presque pas de texte -> essaie Playwright s'il est installé
        if len(BeautifulSoup(html, "html.parser").get_text(strip=True)) < 200:
            html = _fetch_with_playwright(url) or html
        return html
    except httpx.HTTPError:
        return _fetch_with_playwright(url)
    finally:
        if own:
            client.close()


def _fetch_with_playwright(url: str) -> Optional[str]:
    try:
        from playwright.sync_api import sync_playwright  # optional dependency
    except ImportError:
        return None
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(user_agent=config.USER_AGENT)
            page.goto(url, wait_until="networkidle", timeout=int(config.HTTP_TIMEOUT * 1000))
            html = page.content()
            b.close()
            return html
    except Exception:
        return None


def clean_text(soup: BeautifulSoup, limit: int = 6000) -> str:
    for t in soup(["script", "style", "noscript", "svg", "iframe", "form"]):
        t.decompose()
    text = soup.get_text("\n", strip=True)
    text = re.sub(r"\n{2,}", "\n", text)
    return text[:limit]


def _same_site(a: str, b: str) -> bool:
    return urlparse(a).netloc.replace("www.", "") == urlparse(b).netloc.replace("www.", "")


def parse_page(url: str, html: str, ev: Evidence) -> tuple[Source, list[str]]:
    """Analyse une page en Source et enrichit Evidence. Renvoie (source, liens_internes)."""
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title else ""
    meta = {}
    for m in soup.find_all("meta"):
        k = m.get("property") or m.get("name")
        if k and m.get("content"):
            meta[k.lower()] = m["content"].strip()

    # JSON-LD (contient souvent adresse, horaires, logo, réseaux sociaux via sameAs)
    jsonld = []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            jsonld.append(json.loads(s.string or ""))
        except Exception:
            pass

    # Couleur du thème + couleurs CSS
    if meta.get("theme-color"):
        ev.site_colors.append(meta["theme-color"])
    css_text = " ".join(s.get_text() for s in soup.find_all("style"))
    css_text += " ".join(t.get("style", "") for t in soup.find_all(style=True))
    for hexc, _ in Counter(h.lower() for h in HEX_RE.findall(css_text)).most_common(8):
        ev.site_colors.append(hexc)

    # Logo
    if not ev.logo_url:
        for img in soup.find_all("img"):
            blob = " ".join([img.get("alt", ""), " ".join(img.get("class", [])), img.get("id", ""), img.get("src", "")]).lower()
            if "logo" in blob and img.get("src"):
                ev.logo_url = urljoin(url, img["src"])
                break
    if not ev.logo_url:
        icon = soup.find("link", rel=lambda v: v and "apple-touch-icon" in v)
        if icon and icon.get("href"):
            ev.logo_url = urljoin(url, icon["href"])

    # Images
    if meta.get("og:image"):
        ev.images.append(Asset(url=urljoin(url, meta["og:image"]), alt="og:image", source_url=url))
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
        if not src or src.startswith("data:") or src.endswith(".svg"):
            continue
        w = img.get("width")
        if w and str(w).isdigit() and int(w) < 150:
            continue
        ev.images.append(Asset(url=urljoin(url, src), alt=img.get("alt", ""), source_url=url))

    # Liens : réseaux sociaux + internes
    internal = []
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        for host, net in SOCIAL_HOSTS.items():
            if host in href and net not in ev.socials and "share" not in href and "intent" not in href:
                ev.socials[net] = href
        if href.startswith("http") and _same_site(href, url):
            label = (a.get_text(" ", strip=True) + " " + href).lower()
            score = sum(w in label for w in PRIORITY_WORDS)
            if score and not LISTING_RE.search(href):
                internal.append((score, href))
        if href.startswith("tel:") and "phone" not in ev.contact:
            ev.contact["phone"] = href[4:]
        if href.startswith("mailto:") and "email" not in ev.contact:
            ev.contact["email"] = href[7:].split("?")[0]

    text = clean_text(soup)
    if "phone" not in ev.contact and (m := PHONE_RE.search(text)):
        ev.contact["phone"] = m.group(0)
    if "email" not in ev.contact and (m := EMAIL_RE.search(text)):
        ev.contact["email"] = m.group(0)
    _from_jsonld(jsonld, ev)

    src = Source(
        kind=SourceKind.website, url=url, title=title, text=text,
        data={"meta": {k: v for k, v in meta.items() if k.startswith(("og:", "description", "twitter:"))}, "jsonld": jsonld[:3]},
    )
    internal.sort(key=lambda x: -x[0])
    return src, [h for _, h in internal]


def _from_jsonld(items, ev: Evidence):
    stack = list(items)
    while stack:
        it = stack.pop()
        if isinstance(it, list):
            stack.extend(it)
            continue
        if not isinstance(it, dict):
            continue
        if "@graph" in it:
            stack.extend(it["@graph"])
        addr = it.get("address")
        if isinstance(addr, dict) and "address" not in ev.contact:
            ev.contact["address"] = " ".join(str(addr.get(k, "")) for k in ("streetAddress", "postalCode", "addressLocality")).strip()
        if it.get("telephone") and "phone" not in ev.contact:
            ev.contact["phone"] = str(it["telephone"])
        logo = it.get("logo")
        if logo and not ev.logo_url:
            ev.logo_url = logo if isinstance(logo, str) else logo.get("url")
        for s in it.get("sameAs", []) if isinstance(it.get("sameAs"), list) else []:
            for host, net in SOCIAL_HOSTS.items():
                if host in s:
                    ev.socials.setdefault(net, s)
        if it.get("openingHours") and "hours" not in ev.contact:
            oh = it["openingHours"]
            ev.contact["hours"] = ", ".join(oh) if isinstance(oh, list) else str(oh)


PRIORITY_RE = re.compile(r"tarif|abonnement|prix|formule|planning|cours|coach|equipe|essai|decouverte|horaire|carte|menu|"
                         r"reserv|chambre|programme|billet|adhe|benevol|soin|produit|collection|concert|agenda", re.I)


def crawl(url: str, ev: Evidence, max_pages: int = config.MAX_PAGES, log=lambda *_: None) -> Evidence:
    if not url.startswith("http"):
        url = "https://" + url
    seen: set[str] = set()
    queue = [url]
    # réseau / chaîne : si on part d'une page précise (…/salle-de-sport/corte/), on privilégie ses sous-pages
    branch = urlparse(url).path.rstrip("/")
    with _client() as client:
        while queue and len(seen) < max_pages:
            u = queue.pop(0)
            if u in seen:
                continue
            seen.add(u)
            html = fetch_html(u, client)
            if not html:
                log(f"  skip {u} (unreachable)")
                continue
            src, links = parse_page(u, html, ev)
            ev.sources.append(src)
            log(f"  page {u} ({len(src.text)} chars)")
            for l in links:
                if l not in seen and l not in queue:
                    queue.append(l)
            # pages métier d'abord (tarifs, planning, coachs, carte...) : ce sont elles qui font les rubriques
            queue.sort(key=lambda l: (len(branch) > 1 and not urlparse(l).path.startswith(branch),
                                      not PRIORITY_RE.search(urlparse(l).path)))
    # dédoublonne les images
    uniq, seen_img = [], set()
    for a in ev.images:
        if a.url not in seen_img:
            seen_img.add(a.url)
            uniq.append(a)
    ev.images = uniq[:40]
    return ev
