"""Adaptateur MCP : pousse l'AppPlan dans une vraie app GoodBarber via le serveur MCP officiel.

Déroulé (chaque étape est journalisée, une erreur n'arrête pas les suivantes) :
 0. export local (app_plan.json, checklist, flux RSS) : toujours fait, sert de secours ;
 1. choisir l'app : GOODBARBER_APP_ID, sinon la seule app de la connexion,
    ou en créer une (GOODBARBER_CREATE_APP=1 : myapp_propose puis myapp_create) ;
 2. renommer l'app, appliquer couleurs et polices (myapp_change, brouillon annulable) ;
 3. créer une page par section du plan, dans le menu (myapp_add) ;
 4. remplir les pages avec le contenu (content_add) : articles, événements, lieux, photos,
    vidéos, page À propos. Chaque élément est marqué « collecté » (avec sa source) ou « généré » ;
 5. récupérer un lien d'aperçu (myapp_get_preview).

Rappel GoodBarber : les changements de design/structure restent en brouillon jusqu'au bouton
« Publier » du back-office ; le contenu ajouté par content_add est visible tout de suite
(sauf statut draft/stock).
"""
from __future__ import annotations

import asyncio
import html
import json
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from .. import config
from ..cache import run_dir
from ..content_filter import clean_sections, sensitive_reason
from ..models import AppPlan, ContentItem, Section, SectionType
from . import mcp_client
from .mcp_client import GoodBarberMCP, run_async

# Type de page GoodBarber (myapp_add, add.type) pour chaque type de section du plan
PAGE_TYPE = {
    SectionType.article: "articles",
    SectionType.catalog: "articles",
    SectionType.custom_page: "about_page",
    SectionType.gallery: "photo_galleries",
    SectionType.events: "events",
    SectionType.maps: "map",
    SectionType.contact: "contact",
    SectionType.video: "videos",
    # « web_page cannot be added from the assistant yet » : les liens deviennent une page À propos
    # (un bloc par lien, avec son adresse cliquable)
    SectionType.links: "about_page",
    SectionType.social: None,  # une page lien par réseau social, voir SOCIAL_PAGE
    SectionType.home: None,  # la home existe déjà dans toute app
}
# Type de contenu (content_get / content_add) pour chaque type de page
CONTENT_TYPE = {"articles": "article", "events": "event", "map": "map",
                "photo_galleries": "photo", "videos": "video"}
SOCIAL_PAGE = {"facebook": "facebook_link", "instagram": "instagram_link", "x": "x_link",
               "twitter": "x_link", "tiktok": "tiktok_link", "threads": "threads_link",
               "whatsapp": "whatsapp_link", "snapchat": "snapchat_link", "discord": "discord_link"}
# Type d'entité -> mots-clés (catégorie, résumé, activités) ; sert au bouton d'accueil et au starter
ENTITY = [
    ("person", ("person", "chanteu", "artiste", "acteur", "actrice", "auteur", "écrivain", "influenceu", "sportif",
                "athlète", "musicien", "humoriste", "personnalité", "élu", "député")),
    ("municipality", ("municipality", "mairie", "commune", "municipal", "collectivité", "ville de")),
    ("association", ("association", "assoc", "club", "ong", "non_profit", "bénévol", "fédération")),
    ("sport", ("sport", "salle de sport", "fitness", "musculation", "crossfit", "coach", "gym")),
    ("brand", ("brand", "marque", "e-shop", "boutique en ligne", "créateur", "label")),
    ("hospitality", ("restau", "café", "cafe", "bar", "brasserie", "pizzeria", "hôtel", "hotel", "camping", "gîte")),
    ("shop", ("shop", "boutique", "magasin", "commerce", "épicerie", "artisan")),
    ("culture", ("culture", "musée", "festival", "théâtre", "concert", "exposition")),
    ("tourism", ("tourism", "touris", "visite", "excursion", "croisière")),
]
# Bouton du bandeau d'accueil selon l'entité : (libellé, cible préférée parmi phone / url / social / map / contact)
CTA = {
    "person": ("Me suivre", ("social", "videos", "events", "url", "contact")),
    "municipality": ("Contacter la mairie", ("phone", "contact", "url")),
    "sport": ("Essai gratuit", ("url", "contact", "phone")),
    "association": ("Nous soutenir", ("url", "social", "contact", "events", "phone")),
    "brand": ("Découvrir", ("url", "social", "contact")),
    "hospitality": ("Réserver", ("phone", "url", "map")),
    "shop": ("Nous rendre visite", ("map", "phone", "url")),
    "culture": ("Programme", ("events", "url", "contact", "phone")),
    "tourism": ("Réserver", ("url", "phone", "contact")),
    "default": ("Nous contacter", ("phone", "contact", "url")),
}


# type d'app choisi dans le formulaire -> famille GoodBarber
KIND_BY_TYPE = {"restaurant": "hospitality", "cafe": "hospitality", "hotel": "hospitality", "person": "person",
                "municipality": "municipality", "association": "association", "sport": "sport", "brand": "brand",
                "shop": "shop", "culture": "culture", "tourism": "tourism"}


def entity_kind(plan: AppPlan) -> str:
    if (t := getattr(plan.input, "app_type", None)) in KIND_BY_TYPE:  # le choix de l'utilisateur prime
        return KIND_BY_TYPE[t]
    # la catégorie détectée d'abord (« salle de sport » ne doit pas devenir « personne » parce que
    # le résumé parle « des sportifs »), puis le reste du texte
    cat = norm(plan.profile.category)
    for kind, keys in ENTITY:
        if any(k in cat for k in keys):
            return kind
    txt = norm(" ".join([plan.profile.category, plan.profile.summary[:300], " ".join(plan.profile.activities),
                         plan.input.description or ""]))
    for kind, keys in ENTITY:
        if any(k in txt for k in keys):
            return kind
    return "default"


STARTER_BY_KIND = {"person": "content_creator", "municipality": "internal_communication", "association": "non_profit",
                   "brand": "other_shop", "hospitality": "restaurant", "shop": "other_shop", "culture": "events",
                   "tourism": "tourism"}
REGISTER_BY_KIND = {"person": "expressive", "municipality": "institutional", "association": "warm",
                    "brand": "elegant", "hospitality": "warm", "shop": "neutral", "culture": "editorial",
                    "tourism": "natural"}


# Catégorie du profil -> starter GoodBarber (pour la création d'app)
STARTER = [("chanteu", "content_creator"), ("artiste", "content_creator"), ("influenceu", "content_creator"),
           ("person", "content_creator"), ("mairie", "internal_communication"), ("commune", "internal_communication"),
           ("marque", "ecommerce"), ("brand", "ecommerce"),("restau", "restaurant"), ("bar", "restaurant"), ("café", "restaurant"),
           ("touris", "tourism"), ("hôtel", "tourism"), ("hotel", "tourism"), ("camping", "tourism"),
           ("assoc", "non_profit"), ("ong", "non_profit"), ("club", "non_profit"),
           ("école", "school"), ("ecole", "school"), ("formation", "online_courses"),
           ("média", "newspaper"), ("media", "newspaper"), ("journal", "newspaper"), ("radio", "radio_station"),
           ("événement", "events"), ("evenement", "events"), ("festival", "events"),
           ("commerce", "other_shop"), ("boutique", "other_shop"), ("épicerie", "grocery"),
           ("église", "faith"), ("paroisse", "faith"), ("service", "services"), ("artisan", "services")]


# ---------- Utilitaires de lecture des réponses (format exact non documenté : lecture tolérante) ----------
def walk(obj: Any):
    """Parcourt récursivement tous les dicts d'une réponse."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def find_id(obj: Any, keys=("content_id", "page_id", "id", "app_id", "section_id")) -> Any:
    for d in walk(obj):
        for k in keys:
            if d.get(k) not in (None, ""):
                return d[k]
    if isinstance(obj, str):
        m = re.search(r"\b(?:id|ID)\s*[:=]?\s*[\"']?([A-Za-z0-9_-]+)", obj)
        return m.group(1) if m else None
    return None


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def pages_of(app_data: Any) -> list[dict]:
    """Pages lues avec myapp_get_app (dicts qui ont un nom et un id)."""
    out = []
    for d in walk(app_data):
        if isinstance(d.get("pages"), list):
            out += [p for p in d["pages"] if isinstance(p, dict)]
    return out


# titres qui ne sont pas du contenu (catégorie par défaut, modèle vide)
PLACEHOLDER_TITLE = re.compile(r"^(cat[ée]gorie principale|main category|untitled|sans titre|new article|nouvel article|photo \d+|image \d+|img[_ -]?\d+)$", re.I)
CATEGORY_TITLE = re.compile(r"^(cat[ée]gorie principale|main category)$", re.I)
CONTENT_KEYS = {"content_id", "photo_id", "status", "date", "summary", "blocks", "url", "image", "image_url",
                "created_at", "published_at", "starts_at", "latitude", "player_embed"}
NON_LATIN = re.compile(r"[\u0370-\u03FF\u0400-\u04FF\u0590-\u06FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]")


# ids des rubriques métier (gbgen/ai/fallback.TEMPLATES) : mises en avant dans le héros et la barre d'onglets
from ..design_rules import CORE_IDS  # noqa: E402 - rubriques métier, définies avec les règles de design


def sections_of(data: Any) -> list[dict]:
    """Sections lues avec content_get type section (avec leurs catégories).
    Les catégories (« Catégorie principale »…) portent aussi un section_id : on les exclut."""
    cats = {id(c) for d in walk(data) if isinstance(d.get("categories"), list) for c in d["categories"] if isinstance(c, dict)}
    out = []
    for d in walk(data):
        if id(d) in cats or "category_id" in d:
            continue
        if ("categories" in d or "section_id" in d) and (d.get("name") or d.get("title")):
            out.append(d)
    return out


def cat_ids(section: dict) -> list[int]:
    ids = []
    for c in section.get("categories") or []:
        cid = c.get("id") if isinstance(c, dict) else c
        try:
            ids.append(int(cid))
        except (TypeError, ValueError):
            pass
    return ids


def as_int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def parse_date(s: str | None) -> tuple[datetime | None, bool]:
    """Date d'un événement -> (datetime avec fuseau Paris, journée entière ?). None si illisible."""
    if not s:
        return None, False
    s = s.strip()
    tz = datetime.now().astimezone().tzinfo
    for fmt, all_day in (("%Y-%m-%dT%H:%M:%S%z", False), ("%Y-%m-%dT%H:%M:%S", False), ("%Y-%m-%dT%H:%M", False),
                         ("%Y-%m-%d %H:%M", False), ("%Y-%m-%d", True), ("%d/%m/%Y %H:%M", False),
                         ("%d/%m/%Y", True), ("%d-%m-%Y", True)):
        try:
            dt = datetime.strptime(s.replace("Z", "+0000"), fmt)
            return (dt if dt.tzinfo else dt.replace(tzinfo=tz)), all_day
        except ValueError:
            continue
    return None, False


def luminance(hex_color: str) -> float:
    h = (hex_color or "#000000").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        r, g, b = (int(h[k:k + 2], 16) / 255 for k in (0, 2, 4))
    except ValueError:
        return 0.0
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def on_color(bg: str) -> str:
    """Couleur de texte lisible sur ce fond (blanc sur foncé, quasi noir sur clair)."""
    return "#FFFFFF" if luminance(bg) < 0.4 else "#111111"


# zones colorées par la marque : leur texte est réglé par la palette (blanc sur la marque), pas par le garde-fou
_BRAND_ZONES = re.compile(r"header|button|bouton|navigation|nav\b|tab|badge|cta|toolbar|status", re.I)


def guard_color(item: str, current: Any, text: str = "#1F2328") -> str | None:
    """Garde-fou des règles de design pour une couleur du modèle que notre palette ne remplace pas :
    un fond de lecture coloré devient blanc, un texte peu lisible sur blanc devient quasi-noir. None = on garde."""
    from ..design_rules import CONTRAST_TEXT, light_neutral, valid_hex
    from ..identity import contrast
    if not isinstance(current, str) or not valid_hex(current) or _BRAND_ZONES.search(item):
        return None
    key = item.lower()
    if "background" in key or "fond" in key:
        return "#FFFFFF" if not light_neutral(current) else None
    if any(k in key for k in ("text", "title", "subtitle", "link", "font", "date", "summary")):
        return text if contrast(current, "#FFFFFF") < CONTRAST_TEXT else None
    return None


def geocode(query: str) -> tuple[float, float, str] | None:
    """Coordonnées d'un lieu par OpenStreetMap (Nominatim). None si introuvable."""
    import httpx
    try:
        r = httpx.get("https://nominatim.openstreetmap.org/search",
                      params={"q": query, "format": "json", "limit": 1, "countrycodes": "fr"},
                      headers={"User-Agent": config.USER_AGENT}, timeout=10)
        js = r.json()
        if js:
            return float(js[0]["lat"]), float(js[0]["lon"]), js[0].get("display_name", "")
    except Exception:
        pass
    try:  # secours : Base Adresse Nationale (adresses et communes françaises)
        r = httpx.get("https://api-adresse.data.gouv.fr/search/", params={"q": query, "limit": 1}, timeout=10)
        f = (r.json().get("features") or [None])[0]
        if f and (f.get("properties") or {}).get("score", 0) >= 0.4:
            lng, lat = f["geometry"]["coordinates"][:2]
            p = f["properties"]
            return float(lat), float(lng), ", ".join(x for x in (p.get("label"), p.get("context")) if x)
    except Exception:
        pass
    return None


OTHER_PLACE = re.compile(r"\([^)]{3,40}\)\s*$")
BOILERPLATE = re.compile(r"(read more|lire la suite|get your own copy|now part of|arrivalguides|pdf guide)", re.I)


def is_public_url(u: str | None) -> bool:
    if not u:
        return False
    p = urlparse(u)
    return p.scheme in ("http", "https") and p.hostname not in (None, "localhost", "127.0.0.1")


_IMG_OK: dict[str, bool] = {}
_IMG_SIZE: dict[str, tuple[int, int]] = {}  # url -> (largeur, hauteur), lu par usable_image


BADGE_URL = re.compile(r"app-?store|google-?play|play\.google|badge|logo|banner|bandeau|download|telecharg|disponible|"
                       r"icon|picto|sprite|placeholder|qr-?code|button|bouton", re.I)


def looks_like_photo(raw: bytes) -> bool:
    """Vraie photo plutôt que badge, logo ou visuel de texte : taille correcte, format pas trop étiré,
    et des couleurs variées (un badge App Store / Google Play est presque bicolore)."""
    try:
        import io

        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        w, h = im.size
        from ..design_rules import image_ok
        if not image_ok(w, h):  # règles de design : taille et format minimum
            return False
        small = im.convert("RGB").resize((48, 48)).quantize(colors=16)
        counts = sorted((c for c, _ in small.getcolors() or []), reverse=True)
        return sum(counts[:2]) / (48 * 48) < 0.75  # deux couleurs qui couvrent tout = graphisme / texte
    except Exception:  # noqa: BLE001 - illisible : pas une photo exploitable
        return False


def usable_image(u: str | None) -> bool:
    """Photo publique au format accepté par GoodBarber (JPEG, PNG, GIF) et qui ressemble à une vraie photo."""
    if not is_public_url(u):
        return False
    if re.search(r"cdninstagram|fbcdn|scontent[.-]", u or "", re.I):  # liens signés qui expirent
        return False
    if u in _IMG_OK:
        return _IMG_OK[u]
    ok = False
    if not BADGE_URL.search(urlparse(u).path):
        try:
            import httpx
            with httpx.Client(timeout=8, follow_redirects=True, headers={"User-Agent": config.USER_AGENT}) as c:
                with c.stream("GET", u) as g:
                    ctype = g.headers.get("content-type", "").split(";")[0].strip().lower() if g.status_code < 400 else ""
                    if ctype in ("image/jpeg", "image/jpg", "image/png", "image/gif"):
                        raw = b""
                        for chunk in g.iter_bytes():
                            raw += chunk
                            if len(raw) > 4_000_000:
                                break
                        ok = looks_like_photo(raw)
                        try:
                            import io

                            from PIL import Image
                            _IMG_SIZE[u] = Image.open(io.BytesIO(raw)).size
                        except Exception:  # noqa: BLE001
                            pass
        except Exception:  # noqa: BLE001 - injoignable : on ne l'envoie pas
            ok = False
    _IMG_OK[u] = ok
    return ok


def plain(t: str | None) -> str:
    """Texte sans balises HTML (les textes du héros de l'accueil refusent le HTML)."""
    t = re.sub(r"<br\s*/?>", " ", t or "", flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def provenance_html(it: ContentItem) -> str:
    """Mention collecté / généré ajoutée en fin de contenu (demandé par le brief)."""
    if not config.GOODBARBER_MARK_PROVENANCE:
        return ""
    src = it.source_url or it.link or ""
    dom = (urlparse(src).netloc or "").removeprefix("www.") if src.startswith("http") else ""
    # nom du site en texte simple : les liens sont retirés par certains blocs GoodBarber (« Source : » vide)
    if it.generated:  # pas de mention « texte généré » sous les textes (choix de l'équipe) ; la trace reste dans le plan
        return ""
    return f"<p><em>Source : {html.escape(dom)}</em></p>" if dom else ""


def clean_text(b: str) -> str:
    m = re.search(r"read more|lire la suite", b, re.I)
    if m:
        b = b[:m.start()]
    sentences = re.split(r"(?<=[.!?])\s+", b)
    return " ".join(x for x in sentences if not BOILERPLATE.search(x)).strip()


def body_html(it: ContentItem) -> str:
    b = (it.body or it.summary or "").strip()
    if b and "<" not in b:  # texte brut -> paragraphes courts (entités déjà présentes décodées : pas de double échappement)
        paras = [clean_text(html.unescape(p.strip())) for p in re.split(r"\n\s*\n", b) if p.strip()]
        if len(paras) == 1 and len(paras[0]) > 500:
            sents = re.split(r"(?<=[.!?])\s+", paras[0])
            paras = [" ".join(sents[i:i + 3]) for i in range(0, len(sents), 3)]
        b = "".join(f"<p>{html.escape(p)}</p>" for p in paras if p)
    return b + provenance_html(it)


def page_blocks(data) -> list[dict]:
    """Blocs d'une page lue par content_get (réponse : blocks.items[] avec id, type, content)."""
    out, seen = [], set()
    for d in walk(data):
        bl = d.get("blocks")
        items = bl.get("items") if isinstance(bl, dict) else bl if isinstance(bl, list) else None
        for b in items or []:
            if isinstance(b, dict) and (bid := as_int(b.get("id") or b.get("block_id"))) and bid not in seen:
                seen.add(bid)
                out.append({**b, "id": bid})
    return out


def block_key(text) -> str:
    """Clé de comparaison d'un bloc texte (sans balises, accents ni ponctuation)."""
    t = norm(re.sub(r"<[^>]+>", " ", html.unescape(str(text or ""))))
    return re.sub(r"\W+", " ", t).strip()[:200]


def dedupe_blocks(blocks: list[dict]) -> list[dict]:
    """Pas deux fois le même texte ni la même photo, pas de bloc texte vide."""
    out, seen = [], set()
    for b in blocks:
        k = ("t:" + block_key(b.get("text"))) if b["kind"] == "text" else ("p:" + img_key(b.get("image")))
        if k in ("t:", "p:") or k in seen:
            continue
        seen.add(k)
        out.append(b)
    return out


def img_key(url) -> str:
    """Même image malgré &amp;, paramètres de taille ou variantes -768x431."""
    u = html.unescape(str(url or "")).split("?")[0].split("#")[0].lower()
    return re.sub(r"-\d{2,4}x\d{2,4}(?=\.\w+$)", "", u)


def blocks_for(it: ContentItem, with_photo=True) -> list[dict]:
    blocks = []
    if with_photo and usable_image(it.image_url):
        blocks.append({"kind": "photo", "image": it.image_url, "is_thumbnail": True, "alt_text": it.title[:500]})
    txt = body_html(it)
    if txt:
        blocks.append({"kind": "text", "text": txt})
    return blocks[:10]


def youtube_embed(u: str | None) -> str | None:
    if not u:
        return None
    m = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([\w-]{6,})", u)
    if m:
        return (f'<iframe width="100%" height="100%" src="https://www.youtube.com/embed/{m.group(1)}" '
                'frameborder="0" allowfullscreen></iframe>')
    m = re.search(r"vimeo\.com/(\d+)", u)
    if m:
        return f'<iframe width="100%" height="100%" src="https://player.vimeo.com/video/{m.group(1)}" frameborder="0" allowfullscreen></iframe>'
    return None


# ---------- Adaptateur ----------
class McpPublisher:
    def __init__(self, gb: GoodBarberMCP, plan: AppPlan, log):
        self.gb, self.plan, self.log = gb, plan, log
        self.app: dict[str, str] = {}  # {"app": id} ou {"draft": secret}
        self.steps: list[dict] = []
        self.stats = {"collected": 0, "generated": 0, "skipped": 0}
        self.preview_url: str | None = None
        self.ours: set[str] = set()
        self.used_ids: set[str] = set()
        self._photo_shape: tuple | None = None
        self.filled: set[str] = set()
        self._img_shape: dict | None = None
        self._img_err = False  # ids des pages avec au moins un contenu publié
        self._photo_err_noted = False
        self._block_shape: tuple | None = None
        self._fallback_pool: list[str] | None = None
        self._fallback_k = 0
        self._block_err_noted = False
        self.created_app_id: str | None = None  # ids des pages remplies par ce run  # noms (normalisés) des pages créées ou reprises par ce run

    def step(self, name: str, ok: bool, detail: Any = "") -> None:
        d = detail if isinstance(detail, str) else str(detail)
        self.steps.append({"step": name, "ok": ok, "detail": d[:500]})
        self.log(f"  {'✅' if ok else '❌'} {name}" + ("" if ok else f" : {d[:200]}"))

    def info(self, name: str, detail: str) -> None:
        """Étape sautée sans gravité (réglage absent du serveur) : notée, mais pas comptée comme un échec."""
        self.steps.append({"step": name, "ok": True, "info": True, "detail": detail[:500]})
        self.log(f"  ℹ️ {name} : {detail[:200]}")

    async def call(self, tool: str, args: dict, label: str | None = None, quiet_ok=False):
        ok, data = await self.gb.call(tool, {**self.app, **args} if tool.startswith(("myapp_", "content_")) else args)
        if label and (not ok or not quiet_ok):
            self.step(label, ok, data if not ok else (find_id(data) or "ok"))
        return ok, data

    # 1. choix ou création de l'app
    async def resolve_app(self) -> bool:
        if config.GOODBARBER_CREATE_APP:
            return await self.create_app()
        if config.GOODBARBER_MCP_PER_APP:  # adresse propre à l'app : pas d'argument app
            self.app = {}
            self.step("app", True, config.GOODBARBER_MCP_URL)
            return True
        if config.GOODBARBER_APP_ID:
            self.app = {"app": config.GOODBARBER_APP_ID}
            self.step("app", True, config.GOODBARBER_APP_ID)
            return True
        ok, data = await self.gb.call("myapp_get_app", {})
        if not ok:
            self.step("liste des apps", False, data)
            return False
        apps = [d for d in walk(data) if d.get("id") and d.get("name")]
        if len(apps) == 1 or (apps and not isinstance(data, list)):
            self.app = {"app": str(apps[0]["id"])}
            self.step("app", True, f"{apps[0]['name']} ({apps[0]['id']})")
            return True
        self.step("app", False, f"plusieurs apps, renseignez GOODBARBER_APP_ID : {[(a['id'], a['name']) for a in apps]}")
        return False

    async def create_app(self) -> bool:
        """App neuve : myapp_propose (looks + pages facultatives) -> myapp_create (brouillon, sans les pages
        facultatives) -> myapp_create avec le brouillon pour la garder dans le compte (le contenu l'exige)."""
        p = self.plan
        kind = entity_kind(p)
        starter = STARTER_BY_KIND.get(kind) or next(
            (s for k, s in STARTER if k in norm(p.profile.category + " " + " ".join(p.profile.activities))), "other_content")
        ok, prop = await self.gb.call("myapp_propose", {"starter": starter, "name": p.app_name[:30], "locale": "fr",
                                                         "register": REGISTER_BY_KIND.get(kind, "neutral")})
        if not ok:
            self.step("myapp_propose", False, prop)
            return False
        themes = [str(d["theme"]) for d in walk(prop) if re.fullmatch(r"\d+", str(d.get("theme", "")))]
        themes += [str(d["id"]) for d in walk(prop) if re.fullmatch(r"\d+", str(d.get("id", "")))
                   and any(k in d for k in ("preview", "preview_url", "register", "look"))]
        if not themes:
            self.step("myapp_propose", False, f"aucun thème lu : {str(prop)[:300]}")
            return False
        # pages que le starter permet d'enlever : on part le plus vide possible
        droppable: list[str] = []
        for d in walk(prop):
            for k, v in d.items():
                if isinstance(v, list) and any(w in k.lower() for w in ("drop", "optional", "removable")):
                    droppable += [str(x.get("name") or x.get("id")) if isinstance(x, dict) else str(x) for x in v]
        args = {"base": {"starter": starter, "theme": themes[0]}, "name": p.app_name[:30], "locale": "fr-FR"}
        if droppable:
            args["drop_pages"] = droppable[:50]
        ok, res = await self.gb.call("myapp_create", args)
        if not ok and droppable:  # une page refusée : on recrée sans drop_pages
            args.pop("drop_pages")
            ok, res = await self.gb.call("myapp_create", args)
        if not ok:
            self.step("myapp_create", False, res)
            return False
        draft = next((str(d["draft"]) for d in walk(res) if str(d.get("draft", "")).startswith("dft_")), None)
        if not draft:
            m = re.search(r"dft_[0-9a-f]{16}_[A-Za-z0-9_-]{43}", json.dumps(res, default=str))
            draft = m.group(0) if m else None
        self.step("myapp_create", True, f"{kind} -> starter {starter}, look {themes[0]}, "
                                        f"{len(droppable)} page(s) du modèle retirée(s)")
        if not draft:
            app_id = find_id(res, ("app", "app_id", "id"))
            self.app = {"app": str(app_id)}
            return bool(app_id)
        # garder le brouillon dans le compte (le contenu ne peut pas être ajouté à un brouillon)
        for attempt in range(30):  # jusqu'à ~5 min si GoodBarber demande de se connecter
            ok, kept = await self.gb.call("myapp_create", {"draft": draft})
            app_id = None
            for d in walk(kept):
                for k in ("app", "app_id", "id"):
                    if re.fullmatch(r"\d{5,}", str(d.get(k, ""))):
                        app_id = str(d[k])
                        break
                if app_id:
                    break
            if ok and app_id:
                self.app = {"app": app_id}
                self.created_app_id = app_id
                self.step("app créée", True, f"{p.app_name} ({app_id})")
                return True
            link = re.search(r"https://\S+", json.dumps(kept, ensure_ascii=False, default=str))
            if attempt == 0:
                self.log("  GoodBarber demande de rattacher l'app à ton compte : ouvre ce lien, connecte-toi, "
                         "puis attends (le programme réessaie tout seul).")
                if link:
                    self.log("  " + link.group(0).rstrip('"\\,}'))
                    try:
                        import webbrowser
                        webbrowser.open(link.group(0).rstrip('"\\,}'))
                    except Exception:
                        pass
            await asyncio.sleep(10)
        self.step("app créée", False, f"l'app est restée en brouillon : {str(kept)[:300]}")
        self.app = {"draft": draft}  # on applique au moins le design sur le brouillon
        return True

    # 2. nom, couleurs, polices
    async def design(self) -> None:
        p, i = self.plan, self.plan.identity
        if not config.GOODBARBER_CREATE_APP:
            ok, _ = await self.call("myapp_change", {"target": {"scope": "app"},
                                                     "changes": [{"intent": "name", "value": p.app_name[:30]}]})
            if not ok:
                await self.call("myapp_change", {"target": {"scope": "app", "part": "app_name"},
                                                 "changes": [{"intent": "texts", "value": p.app_name[:30]}]}, "nom de l'app")
            else:
                self.step("nom de l'app", True, p.app_name)
        # Couleurs : on lit les adresses modifiables de la palette, puis on les associe par mots-clés
        ok, pal = await self.gb.call("myapp_get_app", {**self.app, "target": {"scope": "app", "part": "palette"},
                                                        "intent": "colors"})
        from ..identity import contrast, readable_on
        pc, ac, sc = readable_on(i.primary), i.accent, i.secondary
        on_p = on_color(pc)
        text = i.text if contrast(i.text, "#FFFFFF") >= 7 else "#1F2328"
        title = readable_on(sc, ratio=7)
        # Palette GoodBarber (items lus sur une vraie app) -> rôle de nos couleurs, texte toujours contrasté
        mapping = {
            "header.background": pc, "header.title": on_p,
            # couleurs principales (lu sur l'app publiée) : 1 = liens / accents, 2 = titres, 3 = texte,
            # 4 = fond des contenus. La marque ne va jamais en fond de texte.
            "main.color_1": pc, "main.color_2": title, "main.color_3": text, "main.color_4": "#FFFFFF",
            "app.background": "#FFFFFF",
            "menu.background": "#FFFFFF", "menu.enabled": pc, "menu.disabled": "#9AA5AB",
            "buttons.level1_background": pc, "buttons.level1_text": on_p,
            "buttons.level2_background": "#FFFFFF", "buttons.level2_text": pc, "buttons.level3_text": pc,
            "button.background": pc, "button.text": on_p,
        }
        changes = []
        for d in walk(pal) if ok else []:
            item = d.get("item")
            if not item or d.get("intent") not in (None, "colors"):
                continue
            if str(item) in mapping:
                changes.append({"intent": "colors", "item": str(item), "detail": "color", "value": mapping[str(item)]})
            elif (v := guard_color(str(item), d.get("current"), text)):
                # couleur du modèle non reprise par notre palette (fond rose, texte rouge...) : rendue lisible
                changes.append({"intent": "colors", "item": str(item), "detail": "color", "value": v})
        if changes:
            await self.change_batch({"scope": "app", "part": "palette"}, changes, "couleurs")
        else:
            self.step("couleurs", False, f"palette non reconnue, à régler à la main : {str(pal)[:300]}")
        # Polices : titres -> font_heading, le reste -> font_body
        ok, typo = await self.gb.call("myapp_get_app", {**self.app, "target": {"scope": "app", "part": "typography"},
                                                         "intent": "fonts"})
        changes, seen = [], set()
        parts = {"palette", "typography", "background", "buttons", "fields", "header", "spacing", "thumbnails",
                 "icon_set", "login_screen", "floating_button", "haptics"}
        for d in walk(typo) if ok else []:
            item = d.get("item")
            if not item or item in seen or str(item) in parts or d.get("intent") not in (None, "fonts"):
                continue
            seen.add(item)
            lab = norm(f"{item} {d.get('label', '')}")
            font = i.font_heading if any(k in lab for k in ("title", "titre", "heading", "header")) else i.font_body
            changes.append({"intent": "fonts", "item": str(item), "detail": "family", "value": font})
        if changes:
            await self.change_batch({"scope": "app", "part": "typography"}, changes, "polices")
        else:
            self.step("polices", False, f"typographie non reconnue, à régler à la main : {str(typo)[:300]}")
        site = urlparse(p.input.url or "").hostname or ""
        logo_host = urlparse(i.logo_url or "").hostname or ""
        if is_public_url(i.logo_url) and site and logo_host.removeprefix("www.").endswith(site.removeprefix("www.")):
            await self.call("myapp_change", {"target": {"scope": "app", "part": "header"},
                                             "changes": [{"intent": "logo", "value": i.logo_url}]}, "logo")
        elif i.logo_url:
            self.step("logo", True, f"ignoré : {logo_host or i.logo_url} n'est pas le site de l'établissement")

    async def change_batch(self, target: dict, changes: list[dict], label: str) -> None:
        """Envoie les changements en un lot ; si le lot est refusé (un seul élément suffit),
        on les renvoie un par un pour appliquer tous ceux qui passent."""
        ok, data = await self.gb.call("myapp_change", {**self.app, "target": target, "changes": changes[:20]})
        if ok:
            self.step(f"{label} ({len(changes[:20])})", True, "ok")
            return
        passed, refused = 0, []
        for ch in changes[:20]:
            ok, data = await self.gb.call("myapp_change", {**self.app, "target": target, "changes": [ch]})
            if ok:
                passed += 1
            else:
                refused.append(str(ch.get("item")))
        self.step(f"{label} ({passed}/{len(changes[:20])})", passed > 0,
                  "ok" + (f", refusés : {', '.join(refused)}" if refused else ""))

    # 3. pages
    async def existing_pages(self) -> dict[str, dict]:
        ok, data = await self.gb.call("myapp_get_app", self.app)
        return {norm(p.get("name") or p.get("title") or ""): p for p in pages_of(data)} if ok else {}

    async def add_page(self, name: str, ptype: str, existing: dict) -> dict | None:
        self.ours.add(norm(name))
        if norm(name) in existing:
            self.step(f"page {name}", True, "existe déjà")
            self.used_ids.add(str(existing[norm(name)].get("id")))
            return existing[norm(name)]
        ok, data = await self.call("myapp_add", {"add": {"kind": "page", "type": ptype, "name": name,
                                                          "where": {"in_menu": True}}}, f"page {name} ({ptype})")
        if not ok:
            return None
        page = {"name": name, "id": find_id(data, ("page_id", "id")), "type": ptype}
        self.used_ids.add(str(page["id"]))
        existing[norm(name)] = page
        return page

    async def ensure_categories(self, ctype: str, page: dict) -> tuple[list[int], int | None]:
        """(ids de catégories, id de section) de la section de contenu de cette page.
        La section est retrouvée par son id (= id de la page) ou son nom ; une page neuve est vide :
        on lui ajoute une catégorie (sauf les galeries photo, qui n'en ont pas)."""
        page_name, page_id = page["name"], as_int(page.get("id"))

        def pick(secs: list[dict]) -> dict | None:
            by_id = [x for x in secs if page_id and page_id in (as_int(x.get("section_id")), as_int(x.get("id")),
                                                                  as_int(x.get("page_id")))]
            by_name = [x for x in secs if norm(x.get("name") or x.get("title")) == norm(page_name)]
            # jamais « la seule section existante » : ce serait celle d'une autre page (ex. un blog du modèle)
            return (by_id or (by_name if not page_id or len(by_name) == 1 else []) or [None])[0]

        def ids_of(sec: dict) -> list[int]:
            ids = cat_ids(sec)
            ids += [i for d in walk(sec.get("categories") or []) if isinstance(d, dict)
                    for i in [as_int(d.get("category_id"))] if i and i not in ids]
            return ids

        ok, data = await self.gb.call("content_get", {**self.app, "type": "section", "section_type": ctype})
        sec = pick(sections_of(data) if ok else [])
        sid = (as_int(sec.get("section_id") or sec.get("id")) if sec else None) or page_id
        if ctype == "photo":  # les galeries n'ont pas de catégorie : l'id de la page suffit
            return [], sid
        ids = ids_of(sec) if sec else []
        if ids:
            return ids, sid
        # « in » = l'id de la page : deux pages peuvent porter le même nom (ambiguous_target)
        ok, added = await self.call("myapp_add", {"add": {"kind": "category", "in": str(page_id or page_name),
                                                          "name": page_name}},
                                    f"catégorie {page_name}")
        cid = as_int(find_id(added, ("category_id", "id"))) if ok else None
        if ok and not cid:  # réponse en texte libre : « category 123 ... »
            m = re.search(r"categor\w*\W{0,5}(?:id\W{0,5})?(\d{3,})", json.dumps(added, ensure_ascii=False), re.I)
            cid = as_int(m.group(1)) if m else None
        if cid:
            return [cid], sid
        ok, data = await self.gb.call("content_get", {**self.app, "type": "section", "section_type": ctype})
        sec = pick(sections_of(data) if ok else [])  # réponses brutes : runs/<id>/mcp_debug.json
        return (ids_of(sec) if sec else []), sid

    async def clean_all(self) -> None:
        """Toute l'app : retire les contenus publiés qui ne viennent pas du plan actuel (runs précédents,
        homonymes, modèle), les titres de remplissage ou en écriture étrangère, et les doublons d'un même titre.
        Galeries : suppression ; articles, vidéos, événements, lieux : brouillon."""
        keep = {norm(it.title[:250]) for s in self.plan.sections for it in s.items if it.title}
        keep |= {norm(self.plan.app_name)}
        for ctype in ("article", "video", "event", "photo", "map"):
            items: dict[int, str] = {}
            secs: dict[int, int | None] = {}
            for page_no in range(1, 11):
                args = {**self.app, "type": ctype, "status": "published", "per_page": 100, "page": page_no}
                ok, data = await self.gb.call("content_get", args)
                if not ok and page_no == 1:  # « page » refusé : une seule page de 100
                    args.pop("page")
                    ok, data = await self.gb.call("content_get", args)
                    page_no = 10
                if not ok:
                    break
                nested = {id(c) for d in walk(data) for k in ("categories", "category", "section", "author")
                          for c in (d.get(k) if isinstance(d.get(k), list) else [d.get(k)]) if isinstance(c, dict)}
                new = 0
                for d in walk(data):
                    if id(d) in nested or not isinstance(d.get("title"), str) or ("category_id" in d and "content_id" not in d):
                        continue
                    if CATEGORY_TITLE.match(d["title"].strip()) and not (CONTENT_KEYS & set(d)):
                        continue  # objet catégorie (« Catégorie principale »), pas un contenu
                    cid = as_int(d.get("content_id") or d.get("photo_id") or d.get("id"))
                    if cid and cid not in items:
                        items[cid] = d["title"].strip()
                        secs[cid] = as_int(d.get("section_id") or (d.get("section") or {}).get("id")
                                           if isinstance(d.get("section"), dict) else d.get("section_id"))
                        new += 1
                if new < 100:
                    break
            kept_titles: set[str] = set()
            n = 0
            for cid in sorted(items, reverse=True):  # le plus récent d'un titre est gardé, les doublons partent
                t = items[cid]
                base = re.sub(r"\s*\(\d+\)$", "", t)
                ok_title = (norm(t) in keep or (ctype == "photo" and norm(base) in keep)) \
                    and not NON_LATIN.search(t) and not PLACEHOLDER_TITLE.match(t)
                if ok_title and norm(t) not in kept_titles:
                    kept_titles.add(norm(t))
                    continue
                if ctype == "photo":
                    ok2 = await self.remove_photo(cid, secs.get(cid))
                else:
                    ok2, _ = await self.gb.call("content_change", {**self.app, "type": ctype, "content_id": cid,
                                                                   "status": "draft"})
                n += ok2
            if items:
                self.step(f"nettoyage {ctype}", True, f"{len(items)} publié(s), {n} retiré(s), {len(kept_titles)} gardé(s)")

    async def remove_block(self, pid: int, bid: int) -> bool:
        """Supprime un bloc d'une page ; la forme d'appel acceptée est retenue pour les suivants."""
        shapes = [{"target": "block", "content_id": pid, "block_id": bid},
                  {"target": "block", "content_id": pid, "block_ids": [bid]},
                  {"content_id": pid, "block_id": bid}, {"target": "block", "block_id": bid}]
        shapes.sort(key=lambda sh: tuple(sh) != self._block_shape)
        first_err = None
        for sh in shapes:
            ok, data = await self.gb.call("content_remove", {**self.app, "type": "page", **sh})
            if ok:
                self._block_shape = tuple(sh)
                return True
            first_err = first_err or data
        if not self._block_err_noted:
            self._block_err_noted = True
            self.step("suppression des anciens blocs", False, first_err)
        return False

    async def remove_photo(self, cid: int, sid: int | None) -> bool:
        """Suppression d'une photo : la forme d'appel acceptée par le serveur est retenue pour les suivantes ;
        sinon on la passe en brouillon. La première erreur est notée pour le débogage."""
        # le serveur exige target="item" pour supprimer une photo ; les autres formes restent en secours
        shapes = [{"target": "item", "content_id": cid}, {"target": "item", "content_ids": [cid]},
                  {"content_id": cid}, {"content_ids": [cid]}, {"photo_id": cid}]
        if sid:
            shapes.insert(1, {"target": "item", "content_id": cid, "section_id": sid})
        tries = [("content_remove", sh) for sh in shapes] + [("content_change", {"content_id": cid, "status": "draft"})]
        tries.sort(key=lambda t: (t[0], tuple(t[1])) != self._photo_shape)  # forme déjà acceptée en premier
        first_err = None
        for k, (tool, sh) in enumerate(tries):
            ok, data = await self.gb.call(tool, {**self.app, "type": "photo", **sh})
            if ok:
                self._photo_shape = (tool, tuple(sh))
                return True
            first_err = first_err or data
        if not self._photo_err_noted:
            self._photo_err_noted = True
            self.step("suppression des photos", False, first_err)
        return False

    def status_for(self, it: ContentItem) -> str:
        return config.GOODBARBER_GENERATED_STATUS if it.generated else "published"

    def count(self, it: ContentItem) -> None:
        self.stats["generated" if it.generated else "collected"] += 1

    def fallback_image(self) -> str | None:
        """Photo de repli (bandeau, galerie...) pour un élément sans image utilisable, différente à chaque appel :
        une vignette peut réutiliser une photo déjà publiée ailleurs, plutôt qu'une case grise."""
        if self._fallback_pool is None:
            self._fallback_pool = list(dict.fromkeys(self.hero_images(12)))
        if not self._fallback_pool:
            return None
        u = self._fallback_pool[self._fallback_k % len(self._fallback_pool)]
        self._fallback_k += 1
        return u

    async def fill(self, s: Section, page: dict) -> None:
        ptype = page["type"]
        items = s.items[: config.GOODBARBER_MAX_ITEMS]
        if not items:
            return
        if s.type not in (SectionType.gallery, SectionType.video, SectionType.social, SectionType.links):
            for it in items:  # image refusée (format, taille, lien expiré) : photo de repli
                if not usable_image(it.image_url) and (fb := self.fallback_image()):
                    it.image_url = fb
        if ptype == "about_page":
            pid = as_int(page.get("id"))
            blocks = []
            for it in items:
                if usable_image(it.image_url):
                    blocks.append({"kind": "photo", "image": it.image_url})
                title = self.plan.app_name if ("|" in it.title or len(it.title) > 60) else it.title
                link = (f'<p><a href="{html.escape(it.link)}">{html.escape(it.link if s.type == SectionType.links else "En savoir plus")}</a></p>'
                        if it.link and it.link.startswith("http") else "")
                body = body_html(it)
                if not plain(body) and not link:
                    continue  # pas de bloc texte vide
                blocks.append({"kind": "text", "text": f"<h2>{html.escape(html.unescape(title))}</h2>{body}{link}"})
                self.count(it)
            if pid:
                # on remplace le contenu laissé par un run précédent au lieu de l'empiler
                ok, cur = await self.gb.call("content_get", {**self.app, "type": "page", "content_id": pid,
                                                             "with_blocks": True})
                old_blocks = page_blocks(cur) if ok else []
                left = [b for b in old_blocks if not await self.remove_block(pid, b["id"])]
                if old_blocks:
                    self.step(f"page {s.title} : anciens blocs", not left,
                              f"{len(old_blocks) - len(left)} supprimé(s)" + (f", {len(left)} impossible(s)" if left else ""))
                # si un ancien bloc n'a pas pu partir, on n'ajoute pas un texte qu'il contient déjà
                have = {block_key(b.get("content")) for b in left}
                blocks = dedupe_blocks([b for b in blocks if b["kind"] != "text" or block_key(b["text"]) not in have])
                for k in range(0, len(blocks), 10):
                    ok, _ = await self.call("content_add", {"type": "page", "content_id": pid, "blocks": blocks[k:k + 10]},
                                            f"page {s.title} : blocs {k + 1}-{min(k + 10, len(blocks))}")
                    if ok:
                        self.filled.add(str(page.get("id")))
            else:
                self.step(f"page {s.title}", False, "id de page inconnu, contenu non ajouté")
            return
        ctype = CONTENT_TYPE.get(ptype)
        if not ctype:
            return
        cats, sid = await self.ensure_categories(ctype, page)
        if ctype == "photo":
            name = norm(self.plan.app_name)
            good = [it for it in items if usable_image(it.image_url) and not BOILERPLATE.search(it.title)
                    and not (OTHER_PLACE.search(it.title) and name not in norm(it.title))]
            photos, seen_img = [], set()
            for it in good:
                if img_key(it.image_url) in seen_img:  # même image (variante de taille, &amp;)
                    continue
                seen_img.add(img_key(it.image_url))
                t = ("" if it.title.startswith("og:") else it.title[:240]) or self.plan.app_name
                base, k = t, 2
                while norm(t) in {norm(x["title"]) for x in photos}:  # titres uniques (le nettoyage garde un par titre)
                    t, k = f"{base} ({k})", k + 1
                it.title = t
                photos.append({"image": it.image_url, "title": t, "description": (it.summary or "")[:500]})
            if not sid:
                self.step(f"galerie {s.title}", False, "section photo introuvable")
                return
            for k in range(0, len(photos), 10):
                ok, _ = await self.call("content_add", {"type": "photo", "section_id": sid, "photos": photos[k:k + 10]},
                                        f"galerie {s.title} : {len(photos[k:k + 10])} photo(s)")
                if ok:
                    self.filled.add(str(page.get("id")))
            for it in items:
                self.count(it)
            return
        if not cats and not sid:
            self.step(f"contenu {s.title}", False, "aucune catégorie lue pour cette page")
            return
        for it in items:
            if PLACEHOLDER_TITLE.match((it.title or "").strip()):
                self.stats["skipped"] += 1
                continue
            args: dict[str, Any] = {"type": ctype, "title": it.title[:250], "status": self.status_for(it),
                                    **({"category_ids": cats[:1]} if cats else {"section_id": sid})}
            if it.summary:
                args["summary"] = it.summary[:500]
            if ctype == "event":
                start, all_day = parse_date(it.date)
                if not start:
                    self.stats["skipped"] += 1
                    self.step(f"événement {it.title[:40]}", False, f"date illisible ({it.date!r}), ignoré")
                    continue
                end = start + (timedelta(hours=23, minutes=59) if all_day else timedelta(hours=2))
                args.update(starts_at=start.isoformat(timespec="seconds"), ends_at=end.isoformat(timespec="seconds"),
                            all_day=all_day)
                if it.address:
                    args["address"] = it.address
                if it.link:
                    args["event_url"] = it.link
            elif ctype == "map":
                city = norm(self.plan.input.city or "")
                addr = it.address or (self.plan.evidence_summary or {}).get("contact", {}).get("address")
                if (city and city not in norm(addr or "")) or it.lat is None or it.lng is None:
                    # adresse absente ou d'une autre ville : on cherche l'établissement, puis l'adresse, puis la ville
                    good_addr = addr if addr and (not city or city in norm(addr)) else None
                    tries = [good_addr, f"{self.plan.app_name}, {self.plan.input.city}" if city else self.plan.app_name,
                             addr, self.plan.input.city]
                    g = next((r for q in tries if q and (r := geocode(q))), None)
                    if g:
                        it.lat, it.lng = g[0], g[1]
                        parts = [x.strip() for x in g[2].split(",")]
                        it.address = ", ".join(parts[1:4]) if len(parts) > 3 else g[2]
                        self.step("géocodage", True, f"{it.address} ({it.lat:.4f}, {it.lng:.4f})")
                if not usable_image(it.image_url):
                    it.image_url = self.hero_image()
                if it.lat is None or it.lng is None:  # GoodBarber interdit d'inventer des coordonnées
                    self.stats["skipped"] += 1
                    self.step(f"lieu {it.title[:40]}", False, "coordonnées manquantes, ignoré")
                    continue
                args.update(address=it.address or it.title, latitude=it.lat, longitude=it.lng)
                if it.link:
                    args["website"] = it.link
                args["pin_color"] = self.plan.identity.primary if re.fullmatch(r"#[0-9a-fA-F]{6}", self.plan.identity.primary) else ""
            elif ctype == "video":
                emb = youtube_embed(it.link) or youtube_embed(it.source_url)
                if not emb:
                    self.stats["skipped"] += 1
                    continue
                args["player_embed"] = emb
            if ctype == "article" and it.date:
                d, _ = parse_date(it.date)
                if d:
                    args["date"] = d.isoformat(timespec="seconds")
            blocks = blocks_for(it, with_photo=ctype != "video")
            if blocks:
                args["blocks"] = blocks
            # pas de doublon si on relance : on cherche le titre avant d'ajouter
            ok, found = await self.gb.call("content_get", {**self.app, "type": ctype, "search": [it.title[:80]],
                                                           "per_page": 5})
            same = [d for d in walk(found) if norm(d.get("title", "")) == norm(it.title[:250])] if ok else []
            # un contenu du même titre rangé ailleurs (autre rubrique, ancien run) n'est pas réutilisé : on recrée
            # dans la bonne catégorie, le nettoyage final retire l'ancien
            if cats:
                same = [d for d in same if {as_int(c.get("id")) for c in d.get("categories") or []
                                            if isinstance(c, dict)} & set(cats)]
            if same:
                cid = as_int(same[0].get("id") or same[0].get("content_id"))
                if cid and args["status"] == "published" and str(same[0].get("status") or "published") != "published":
                    await self.call("content_change", {"type": ctype, "content_id": cid, "status": "published"},
                                    f"{ctype} {it.title[:40]} : republié")  # brouillon d'un run précédent
                if args["status"] == "published":
                    self.filled.add(str(page.get("id")))
                if ctype == "map" and cid:
                    await self.call("content_change", {"type": "map", "content_id": cid, "address": args["address"],
                                                       "latitude": args["latitude"], "longitude": args["longitude"]},
                                    f"lieu {it.title[:40]} : adresse")
                else:
                    self.step(f"{ctype} {it.title[:40]}", True, "existe déjà")
                # contenu repris d'un run précédent sans photo : on lui ajoute la photo (et donc la vignette)
                photo = [b for b in blocks if b["kind"] == "photo"]
                if cid and photo and ctype != "video":
                    ok2, cur = await self.gb.call("content_get", {**self.app, "type": ctype, "content_id": cid,
                                                                  "with_blocks": True})
                    has_photo = ok2 and any(d.get("kind") == "photo" or d.get("type") == "photo" for d in walk(cur))
                    if ok2 and not has_photo:
                        await self.call("content_add", {"type": ctype, "content_id": cid, "blocks": photo,
                                                        "insert_at": 1}, f"{ctype} {it.title[:40]} : photo ajoutée")
                continue
            ok, _ = await self.call("content_add", args,
                                    f"{ctype} {it.title[:40]} ({'généré' if it.generated else 'collecté'})")
            if ok:
                self.count(it)
                if args["status"] == "published":
                    self.filled.add(str(page.get("id")))

    async def social_pages(self, existing: dict) -> None:
        # Le MCP refuse encore les pages facebook_link, instagram_link... (missing_option) :
        # elles demandent le compte à l'ajout. On les liste pour les ajouter dans le back-office.
        socials = (self.plan.evidence_summary or {}).get("socials") or {}
        todo = [f"{net} ({url})" for net, url in socials.items() if SOCIAL_PAGE.get(norm(net))]
        if todo:
            self.step("réseaux sociaux", True, "à ajouter dans le back-office : " + ", ".join(todo))

    async def set_visible(self, target: dict, label: str) -> bool:
        """Masque une page ou un bloc (annulable avec myapp_undo, rien n'est supprimé)."""
        for value in (False, "hidden"):
            ok, data = await self.gb.call("myapp_change", {**self.app, "target": target,
                                                            "changes": [{"intent": "visibility", "value": value}]})
            if ok:
                self.step(label, True, "masqué")
                return True
        self.step(label, False, data)
        return False

    async def hide_template(self) -> None:
        """L'app part d'un modèle GoodBarber (pages et blocs d'accueil de démo) : on masque ce qui
        ne vient pas de notre plan, et on met nos pages de contenu sur l'accueil."""
        ok, data = await self.gb.call("myapp_get_app", self.app)
        if not ok or not pages_of(data):
            self.step("nettoyage du modèle", False, data if not ok else f"pages non lues : {str(data)[:300]}")
            return
        keep_types = {"home", "settings", "customer_account", "legal", "search", "more_tab", "shopping_bag"}
        keep_names = ("home", "accueil", "settings", "réglages", "paramètres", "my account", "mon compte",
                      "legal", "mentions", "terms", "cgu", "privacy", "confidentialité")
        mine = []
        # pour chaque nom de rubrique, la page gardée est celle de ce run ; si l'id renvoyé à la création
        # n'a pas été reconnu, on garde la plus récente (sinon notre propre page serait masquée comme doublon)
        by_name: dict[str, list[dict]] = {}
        for p in pages_of(data):
            n = norm(p.get("name") or p.get("title") or "")
            if n in self.ours and p.get("id"):
                by_name.setdefault(n, []).append(p)
        for n, ps in by_name.items():
            if not any(str(p["id"]) in self.used_ids for p in ps):
                newest = max(ps, key=lambda p: as_int(p["id"]) or 0)
                self.used_ids.add(str(newest["id"]))
        for p in pages_of(data):
            name, ptype = norm(p.get("name") or p.get("title") or ""), str(p.get("type") or "")
            pid = p.get("id")
            if not name or not pid:
                continue
            if name in self.ours:
                if self.used_ids and str(pid) not in self.used_ids:  # doublon d'un run précédent
                    if p.get("published", True):
                        await self.set_visible({"scope": "page", "page": str(pid)}, f"doublon {p.get('name')}")
                    continue
                if ptype in ("articles", "events", "videos", "map", "photo_galleries") and str(pid) not in self.filled:
                    # rubrique sans aucun contenu publié : masquée, et pas de bloc d'accueil vers une page vide
                    if p.get("published", True):
                        await self.set_visible({"scope": "page", "page": str(pid)}, f"page vide {p.get('name')}")
                    self.used_ids.discard(str(pid))
                    continue
                mine.append(p)
                if p.get("published") is False or p.get("visible") is False:  # notre page doit être en ligne
                    await self.set_visible_on({"scope": "page", "page": str(pid)}, f"publication {p.get('name')}")
                continue
            if ptype in keep_types or any(k in name for k in keep_names) or p.get("published") is False \
                    or p.get("visible") is False:
                continue
            await self.set_visible({"scope": "page", "page": str(pid)}, f"page modèle {p.get('name')}")
        # Blocs d'accueil : l'accueil est limité à 20 blocs, et un bloc masqué compte encore. On SUPPRIME donc
        # les blocs de contenu qui ne pointent pas vers une page de ce run (modèle, runs précédents) et les
        # doublons, puis on ajoute seulement ceux qui manquent.
        blocks = [b for d in walk(data) if isinstance(d.get("home_blocks"), list) for b in d["home_blocks"]
                  if isinstance(b, dict)]
        our_ids = {str(p.get("id")) for p in mine}
        keep_ids = (self.used_ids or set()) | our_ids
        kept, seen_pages, removed, hidden = [], set(), 0, 0
        for b in blocks:
            if b.get("type") in ("legal", "copyright", "login_button", "navigation"):
                kept.append(b)
                continue
            page = str(b.get("page"))
            if page in keep_ids and page not in seen_pages and page in self.filled:
                seen_pages.add(page)
                kept.append(b)
                continue
            ok, _ = await self.gb.call("myapp_remove", {**self.app, "target": {"scope": "home_block", "item": str(b.get("id"))}})
            if ok:
                removed += 1
            elif b.get("published", True):  # suppression refusée : au moins masqué
                await self.set_visible({"scope": "home_block", "item": str(b.get("id"))},
                                       f"bloc d'accueil {b.get('header_title') or b.get('name')}")
                hidden += 1
        if removed or hidden:
            self.step("blocs d'accueil anciens", True, f"{removed} supprimé(s), {hidden} masqué(s)")
        shown = {str(b.get("page")) for b in kept}
        room = 20 - len(kept)
        for p in mine:
            # une page vide donnerait des vignettes grises sur l'accueil : seulement les pages remplies
            # une page « about_page » ne peut pas être un bloc de contenu : elle est reliée par le bandeau (navigation)
            if str(p.get("type") or "") in ("articles", "events", "photo_galleries", "videos", "map", "") \
                    and str(p.get("id")) not in shown and str(p.get("id")) in self.filled:
                if room <= 0:
                    self.step(f"bloc d'accueil {p.get('name')}", False, "accueil plein (20 blocs), bloc non ajouté")
                    continue
                ok, _ = await self.call("myapp_add", {"add": {"kind": "home_block", "type": "content",
                                                              "source": str(p.get("id") or p.get("name"))}},
                                        f"bloc d'accueil {p.get('name')}")
                room -= ok

    def hero_image(self) -> str | None:
        name = norm(self.plan.app_name)
        cands = []
        for s in self.plan.sections:
            for it in s.items:
                if usable_image(it.image_url) and not (OTHER_PLACE.search(it.title) and name not in norm(it.title)):
                    cands.append((0 if s.type == SectionType.home else 1, it.image_url))
        if usable_image(self.plan.identity.logo_url):
            cands.append((3, self.plan.identity.logo_url))
        # règles de design : le héros est d'abord une photo paysage assez large (16:9 idéalement)
        from ..design_rules import image_ok
        cands = [(0 if image_ok(*_IMG_SIZE.get(u, (0, 0)), hero=True) else 1, r, u) for r, u in cands]
        return sorted(cands)[0][2] if cands else None

    def hero_images(self, n: int) -> list[str]:
        first = self.hero_image()
        name = norm(self.plan.app_name)
        out = [first] if first else []
        for s in self.plan.sections:
            for it in s.items:
                u = it.image_url
                if usable_image(u) and u not in out and not (OTHER_PLACE.search(it.title) and name not in norm(it.title)):
                    out.append(u)
        return (out * n)[:n] if out else []

    async def options(self, target: dict, intents: tuple[str, ...] = ()) -> list[dict]:
        """Réglages modifiables d'une cible. Quand la réponse est résumée (summarized), GoodBarber demande
        de relire intent par intent : on relit chaque intent utile et on fusionne."""
        def extract(data):
            opts = [d for d in walk(data) if isinstance(d.get("intent"), str) and d.get("current", "__") != "__"]
            return opts or [d for d in walk(data) if isinstance(d.get("intent"), str) and (d.get("item") or d.get("label"))]

        ok, data = await self.gb.call("myapp_get_app", {**self.app, "target": target})
        if not ok:
            return []
        summarized = isinstance(data, dict) and (data.get("summarized") or isinstance(data.get("intents"), list))
        if not summarized:
            return extract(data)
        avail = [i for i in (data.get("intents") or []) if isinstance(i, str)]
        out = []
        for intent in (intents or tuple(avail)):
            if avail and intent not in avail:
                continue
            ok, d2 = await self.gb.call("myapp_get_app", {**self.app, "target": target, "intent": intent})
            if ok:
                out += [o if o.get("intent") else {**o, "intent": intent} for o in extract(d2)]
        return out

    async def apply_options(self, target: dict, opts: list[dict], pick, label: str) -> int:
        """pick(option) -> valeur ou None ; envoie chaque changement seul (un refus n'en bloque pas d'autres)."""
        n = 0
        for o in opts:
            v = pick(o)
            if v is None:
                continue
            ch = {"intent": o["intent"], "value": v}
            for k in ("role", "item", "detail"):
                if o.get(k):
                    ch[k] = o[k]
            tgt = {**target, **({"element": o["element"]} if o.get("element") else {})}
            ok, _ = await self.gb.call("myapp_change", {**self.app, "target": tgt, "changes": [ch]})
            n += ok
        self.step(label, n > 0, f"{n} réglage(s) appliqué(s)" if n else "aucun réglage accepté (voir mcp_debug.json)")
        return n

    async def tab_bar(self, data: Any) -> None:
        """Barre d'onglets du bas : remplace les onglets du modèle (Mon compte, Réglages…) par nos rubriques
        métier, en gardant Accueil et Menu. Les réglages sont lus (comme pour le héros) avant d'être changés."""
        pages = {str(p.get("id")): p for p in pages_of(data)}
        core_titles = [norm(x.title) for x in self.plan.sections if x.id.split("-")[0] in CORE_IDS]
        ours = [pid for t in core_titles for pid, p in pages.items() if pid in self.used_ids and norm(p.get("name")) == t]
        ours += [pid for pid in pages if pid in self.used_ids and pid not in ours]
        if not ours:
            return
        for part in ("tab_bar", "tabbar", "navigation", "menu"):
            tgt = {"scope": "app", "part": part}
            opts = await self.options(tgt, ("link", "texts"))
            links = [o for o in opts if o.get("intent") == "link" and o.get("element")]
            if not links:
                continue
            replace = [o for o in links if not re.search(r"home|accueil|menu|more|plus", norm(
                f"{o.get('label')} {o.get('current')} {o.get('item')}"))]
            done = 0
            for o, pid in zip(replace, ours):
                et = {**tgt, "element": o["element"]}
                ok, _ = await self.gb.call("myapp_change", {**self.app, "target": et, "changes": [
                    {"intent": "link", "value": {"page": pid}}]})
                if ok:
                    await self.gb.call("myapp_change", {**self.app, "target": et, "changes": [
                        {"intent": "texts", "item": "title", "value": plain(pages[pid].get("name"))[:18]}]})
                done += ok
            self.step("barre d'onglets", done > 0, f"{done} onglet(s) vers nos rubriques ({part})" if done
                      else "onglets non modifiables (voir mcp_debug.json)")
            return
        self.info("barre d'onglets", "non réglable par le serveur : rubriques accessibles via Menu et le héros")

    async def home_title(self, data: Any) -> None:
        """Titre de la barre du haut de l'accueil (sinon il garde le nom du modèle, ex. « app generateur »)."""
        home = next((p for p in pages_of(data) if str(p.get("type")) == "home"), None)
        if not home or not home.get("id"):
            return
        tgt = {"scope": "page", "page": str(home["id"])}
        opts = [o for o in await self.options(tgt, ("texts",)) if o.get("intent") == "texts"]
        title = self.plan.app_name[:30]

        def pick(o):
            key = norm(f"{o.get('item')} {o.get('label')}")
            return title if ("title" in key or "titre" in key or "header" in key) and isinstance(o.get("current"), str) \
                and o.get("current") != title else None
        n = await self.apply_options(tgt, opts, pick, "titre de l'accueil") if opts else 0
        if n:
            return
        # pas de champ titre : on essaie les intents que le serveur annonce pour une page (name, title)
        ok, err = await self.gb.call("myapp_change", {**self.app, "target": tgt, "changes": [
            {"intent": "__liste__", "value": title}]})
        allowed = set(re.findall(r"[a-z_]+", str(err).split("one of", 1)[-1])) if not ok else set()
        for intent in ("title", "name"):
            if intent in allowed:
                ok, _ = await self.gb.call("myapp_change", {**self.app, "target": tgt,
                                                            "changes": [{"intent": intent, "value": title}]})
                if ok:
                    self.step("titre de l'accueil", True, title)
                    return
        self.info("titre de l'accueil", f"à renommer à la main en « {title} » (back-office > Accueil)")

    async def home_layout(self) -> None:
        """Accueil façon vraie app : héros (nom, photo, accroche, bouton) en haut, nos rubriques, mentions en bas."""
        ok, data = await self.gb.call("myapp_get_app", self.app)
        if not ok:
            return
        await self.home_title(data)
        await self.tab_bar(data)
        blocks = [b for d in walk(data) if isinstance(d.get("home_blocks"), list) for b in d["home_blocks"]
                  if isinstance(b, dict)]
        pages = {str(p.get("id")): p for p in pages_of(data)}
        map_page = next((pid for pid, p in pages.items() if p.get("type") == "map" and pid in self.used_ids), None)
        contact_page = next((pid for pid, p in pages.items() if p.get("type") == "contact" and pid in self.used_ids), None)
        events_page = next((pid for pid, p in pages.items() if p.get("type") == "events" and pid in self.used_ids), None)
        videos_page = next((pid for pid, p in pages.items() if p.get("type") == "videos" and pid in self.used_ids), None)
        ev = self.plan.evidence_summary or {}
        phone = (ev.get("contact") or {}).get("phone")
        social = next(iter((ev.get("socials") or {}).values()), None)
        kind = entity_kind(self.plan)
        cta_label, prefs = CTA.get(kind, CTA["default"])
        targets = {"phone": {"phone": phone} if phone else None,
                   "url": {"url": self.plan.input.url} if self.plan.input.url else None,
                   "social": {"url": social} if social else None,
                   "map": {"page": map_page} if map_page else None,
                   "contact": {"page": contact_page} if contact_page else None,
                   "events": {"page": events_page} if events_page else None,
                   "videos": {"page": videos_page} if videos_page else None}
        cta_link = next((targets[k] for k in prefs if targets.get(k)), None) or next(
            (v for v in targets.values() if v), None)
        if cta_link and "phone" in cta_link and kind == "association":
            cta_label = "Nous contacter"
        elif cta_link and "phone" in cta_link and kind not in ("hospitality", "municipality", "sport"):
            cta_label = "Appeler"
        elif cta_link and "page" in cta_link and cta_link["page"] == contact_page and kind == "person":
            cta_label = "Me contacter"
        elif cta_link and "page" in cta_link and cta_link["page"] == videos_page:
            cta_label = "Écouter"
        elif cta_link and "page" in cta_link and cta_link["page"] == events_page:
            cta_label = "Voir les dates" if kind == "person" else cta_label
        elif not cta_link:
            cta_label = "Découvrir"
        self.step("type d'entité", True, f"{kind} -> bouton « {cta_label} »")
        tagline = clean_text(self.plan.tagline or "")
        if not tagline or len(tagline) > 60:
            cat = self.plan.profile.category if self.plan.profile.category not in ("default", "person") else ""
            tagline = " · ".join(x for x in (cat.capitalize(), self.plan.input.city) if x) or self.plan.app_name
        # 1. héros : on réutilise le bloc « navigation » du modèle (slider). Chaque diapo est un élément
        #    « link:<id> » (ids = clés du champ current) : diapo 1 = l'entité, les suivantes = nos rubriques.
        hero = next((b for b in blocks if b.get("type") == "navigation"), None)
        if hero:
            await self.hero_slides(str(hero["id"]), pages, cta_label, cta_link, tagline)
        # 2. ordre : héros, nos rubriques (galerie, carte...), mentions légales à la fin
        ours = [b for b in blocks if b.get("type") == "content" and str(b.get("page")) in self.used_ids]
        prio = {"articles": 1, "about_page": 2, "videos": 3, "photo_galleries": 4, "events": 2, "map": 6}
        ours.sort(key=lambda b: prio.get(str(pages.get(str(b.get("page")), {}).get("type")), 5))
        legal = [b for b in blocks if b.get("type") in ("legal", "copyright")]
        order = ([hero] if hero else []) + ours + legal
        for pos, b in enumerate(order, 1):
            await self.gb.call("myapp_change", {**self.app, "target": {"scope": "home_block", "item": str(b["id"])},
                                                "changes": [{"intent": "order", "value": {"position": pos}}]})
        self.step("ordre de l'accueil", True, " > ".join(str(b.get("header_title") if b.get("type") != "navigation"
                                                               else "héros") for b in order))
        # 3. couleurs propres à chaque bloc (elles priment sur la palette) : fixées depuis notre palette
        for b in ([hero] if hero else []) + ours + legal:
            await self.block_colors(str(b["id"]), "hero" if b is hero else "block")

    async def block_colors(self, block_id: str, role: str) -> None:
        """Héros : voile sombre de la marque et textes blancs. Autres blocs : fond blanc, titres et textes foncés,
        liens et boutons à la couleur de la marque. Contraste vérifié (4,5:1)."""
        from ..design_rules import safe_pair
        from ..identity import darken, readable_on
        i = self.plan.identity
        pc = readable_on(i.primary)
        dark = readable_on(darken(pc, 0.55), ratio=7)
        text = "#1F2328"
        bg = dark if role == "hero" else "#FFFFFF"
        tgt = {"scope": "home_block", "item": block_id}
        opts = [o for o in await self.options(tgt, ("colors",)) if o.get("intent") == "colors"]

        def pick(o):
            if o.get("detail") not in (None, "color"):
                return None
            key = norm(f"{o.get('item')} {o.get('label')}")
            if "opacity" in key:
                return None
            if "button" in key or "cta" in key:
                return pc if "background" in key else on_color(pc)
            if "background" in key or ("cell" in key and "title" not in key and "text" not in key):
                return bg
            if "border" in key or "separator" in key:
                return "#E5E7EB" if role != "hero" else None
            if any(k in key for k in ("title", "text", "subtitle", "link", "summary", "date", "author", "color")):
                if role == "hero":
                    return "#FFFFFF"
                want = pc if "link" in key else (dark if "title" in key else text)
                return safe_pair(want, bg)
            return guard_color(key, o.get("current"), text) if role != "hero" else None
        if opts:
            await self.apply_options(tgt, opts, pick, f"couleurs du bloc {block_id}")

    async def hero_slides(self, block_id: str, pages: dict, cta_label: str, cta_link: dict | None, tagline: str) -> None:
        tgt = {"scope": "home_block", "item": block_id}
        opts = await self.options(tgt, ("texts", "link", "images"))
        ids: list[str] = []
        for o in opts:
            if isinstance(o.get("current"), dict):
                ids += [k for k in o["current"] if k not in ids]
        if not ids:
            self.step("héros de l'accueil", False, "diapos non lues (voir mcp_debug.json)")
            return
        # diapos : l'entité, puis nos rubriques (pages remplies par ce run), avec une photo chacune
        imgs = self.hero_images(len(ids) + 4)
        slides = [{"title": self.plan.app_name, "description": tagline, "button": cta_label, "link": cta_link,
                   "image": imgs[0] if imgs else None}]
        labels = {"photo_galleries": ("Voir les photos", "Galerie"), "map": ("Itinéraire", "Nous trouver"),
                  "contact": ("Contacter", "Contact"), "videos": ("Regarder", "Vidéos"), "events": ("Voir les dates", "Agenda"),
                  "articles": ("Lire", "Actualités"), "about_page": ("Découvrir", "À propos")}
        why = {s.title: (s.why or s.description) for s in self.plan.sections}
        # rubriques métier d'abord (tarifs, planning, essai…) : ce sont elles qu'on veut voir sans ouvrir le menu
        core_titles = {norm(x.title) for x in self.plan.sections if x.id.split("-")[0] in CORE_IDS}
        ours_pages = sorted(((pid, pg) for pid, pg in pages.items() if pid in self.used_ids),
                            key=lambda x: (norm(x[1].get("name")) not in core_titles,
                                           # pages « about » ensuite : elles n'ont pas de bloc d'accueil à elles
                                           str(x[1].get("type")) != "about_page",
                                           str(x[1].get("type")) not in labels))
        k = 1
        for pid, pg in ours_pages:
            if len(slides) >= len(ids):
                break
            btn, default_title = labels.get(str(pg.get("type")), ("Voir", pg.get("name") or ""))
            slides.append({"title": pg.get("name") or default_title, "description": why.get(pg.get("name"), ""),
                           "button": btn, "link": {"page": pid}, "image": imgs[k % len(imgs)] if imgs else None})
            k += 1
        done = 0
        for eid, sl in zip(ids, slides):
            et = {**tgt, "element": f"link:{eid}"}
            changes = [{"intent": "texts", "item": "link.title", "value": plain(sl["title"])[:35]},
                       {"intent": "texts", "item": "link.description", "value": plain(sl["description"])[:60]},
                       {"intent": "texts", "item": "link.button_title", "value": plain(sl["button"])[:22]}]
            if sl["link"]:
                changes.append({"intent": "link", "item": "link", "value": sl["link"]})
            ok, data = await self.gb.call("myapp_change", {**self.app, "target": et, "changes": changes})
            if not ok:  # un champ refusé : on passe champ par champ
                ok = False
                for ch in changes:
                    ok2, _ = await self.gb.call("myapp_change", {**self.app, "target": et, "changes": [ch]})
                    ok = ok or ok2
            if sl["image"]:  # une image va seule dans son appel ; formes essayées tour à tour, la bonne retenue
                shapes = [self._img_shape] if self._img_shape else []
                shapes += [s for s in ({"item": "link", "detail": "image"}, {"item": "link.image"},
                                       {"item": "image"}, {"item": "link", "detail": "background_image"}) if s not in shapes]
                err = None
                for sh in shapes:
                    ok_i, err = await self.gb.call("myapp_change", {**self.app, "target": et, "changes": [
                        {"intent": "images", **sh, "value": sl["image"]}]})
                    if ok_i:
                        self._img_shape = sh
                        break
                else:
                    if not self._img_err:
                        self._img_err = True
                        self.step("images du héros", False, err)
            done += ok
        # diapos du modèle en trop : on les retire (sinon « Lunch menu », « Open day »... restent)
        removed = 0
        for eid in ids[len(slides):]:
            ok, _ = await self.gb.call("myapp_remove", {**self.app, "target": {**tgt, "element": f"link:{eid}"}})
            removed += ok
        self.step("héros de l'accueil", done > 0, f"{done}/{len(slides)} diapo(s) réglée(s), {removed} retirée(s)")

    async def set_visible_on(self, target: dict, label: str) -> None:
        for value in (True, "visible"):
            ok, _ = await self.gb.call("myapp_change", {**self.app, "target": target,
                                                        "changes": [{"intent": "visibility", "value": value}]})
            if ok:
                return
        self.step(label, False, "impossible de l'afficher")

    async def unpublish_sensitive(self) -> None:
        """Repasse en brouillon les contenus sensibles déjà publiés (faits divers d'un run précédent)."""
        for ctype in ("article", "event"):
            ok, data = await self.gb.call("content_get", {**self.app, "type": ctype, "status": "published",
                                                          "per_page": 100})
            if not ok:
                continue
            nested = {id(c) for d in walk(data) for k in ("categories", "category", "section")
                      for c in (d.get(k) if isinstance(d.get(k), list) else [d.get(k)]) if isinstance(c, dict)}
            for d in walk(data):
                if id(d) in nested or "category_id" in d and "content_id" not in d:
                    continue  # une catégorie ou une section, pas un contenu
                cid, title = as_int(d.get("id") or d.get("content_id")), d.get("title")
                if not cid or not isinstance(title, str):
                    continue
                r = sensitive_reason(title, str(d.get("summary") or d.get("leadin") or ""))
                if not r and PLACEHOLDER_TITLE.match(title.strip()):
                    r = "titre de remplissage"
                if r:
                    await self.call("content_change", {"type": ctype, "content_id": cid, "status": "draft"},
                                    f"retiré ({r}) : {title[:50]}")

    async def run(self) -> None:
        if not await self.resolve_app():
            return
        for w in clean_sections(self.plan.sections, log=lambda *_: None):
            self.step("filtre", True, w)
        await self.design()
        existing = await self.existing_pages()
        for s in self.plan.sections:
            if s.type == SectionType.social:
                await self.social_pages(existing)
                continue
            ptype = PAGE_TYPE.get(s.type)
            if not ptype:
                continue
            if not s.items and ptype not in ("web_page", "contact", "map"):
                self.info(f"rubrique {s.title}", "rien trouvé à publier : page non créée")
                continue
            page = await self.add_page(s.title, ptype, existing)
            if not page:
                continue
            if ptype == "web_page" and self.plan.input.url:
                await self.call("myapp_change", {"target": {"scope": "page", "page": page.get("id") or page["name"]},
                                                 "changes": [{"intent": "link", "value": {"url": self.plan.input.url}}]},
                                f"lien {s.title}")
            await self.fill(s, page)
        await self.clean_all()
        await self.unpublish_sensitive()
        if config.GOODBARBER_HIDE_TEMPLATE:
            await self.hide_template()
            await self.home_layout()
        ok, prev = await self.gb.call("myapp_get_preview", self.app)
        if ok:
            m = re.search(r"https://\S+", prev if isinstance(prev, str) else str(prev))
            self.preview_url = next((d.get("url") or d.get("preview_url") for d in walk(prev)
                                     if d.get("url") or d.get("preview_url")), None) or (m.group(0).rstrip("'\",}") if m else None)
        self.step("aperçu", bool(self.preview_url), self.preview_url or prev)
        self.log(f"  contenu : {self.stats['collected']} collecté(s), {self.stats['generated']} généré(s), "
                 f"{self.stats['skipped']} ignoré(s)")


async def publish_async(plan: AppPlan, log) -> dict:
    import json
    mcp_client.DEBUG_LOG = []
    try:
        async with GoodBarberMCP(log) as gb:
            log(f"  MCP connecté : {len(gb.tools)} outils disponibles")
            pub = McpPublisher(gb, plan, log)
            await pub.run()
    finally:
        try:  # toutes les réponses brutes du serveur, pour déboguer
            (run_dir(plan.run_id) / "mcp_debug.json").write_text(
                json.dumps(mcp_client.DEBUG_LOG, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        except Exception:
            pass
        mcp_client.DEBUG_LOG = None
        return {"steps": pub.steps, "stats": pub.stats, "preview_url": pub.preview_url,
                "created_app_id": pub.created_app_id,
                "app": pub.app.get("app") or config.GOODBARBER_APP_ID or ("brouillon" if pub.app.get("draft") else None)}


def publish(plan: AppPlan, log) -> dict:
    return run_async(publish_async(plan, log))


async def _fresh_preview(app_id: str | None) -> str | None:
    async with GoodBarberMCP() as gb:
        args = {} if config.GOODBARBER_MCP_PER_APP or not app_id else {"app": str(app_id)}
        ok, prev = await gb.call("myapp_get_preview", args)
    if not ok:
        return None
    url = next((d.get("url") or d.get("preview_url") for d in walk(prev) if d.get("url") or d.get("preview_url")), None)
    if not url:
        m = re.search(r"https://\S+", prev if isinstance(prev, str) else json.dumps(prev))
        url = m.group(0).rstrip("'\",}") if m else None
    return url


def fresh_preview_url(app_id: str | None = None) -> str | None:
    """Nouveau lien d'aperçu (le jeton du lien expire au bout d'une heure)."""
    return run_async(_fresh_preview(app_id))
