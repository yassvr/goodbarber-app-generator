"""Règles de design (couleurs, textes, images, structure) : une seule source de vérité.

- `rules(...)` : le texte de `design_rules.md` (seuils remplis) à coller dans les consignes des IA ;
- `fix_identity`, `fix_texts`, `fix_structure` : les mêmes règles appliquées dans le code (corrigent le plan) ;
- `audit` : liste des écarts restants, montrée aux juges et dans les avertissements.
Changer un seuil = changer une constante ci-dessous (le .md se met à jour tout seul).
"""
from __future__ import annotations

import colorsys
import html as _html
import re
from pathlib import Path

# ---------- Seuils ----------
CONTRAST_TEXT = 4.5      # WCAG AA texte courant
CONTRAST_BODY = 7.0      # visé pour le texte de lecture (AAA)
CONTRAST_LARGE = 3.0     # gros titres, icônes, boutons
ACCENT_HUE_GAP = 35      # écart de teinte minimal accent / marque (degrés)
BG_MIN_LUM = 0.88        # fond de lecture : très clair...
BG_MAX_SAT = 0.08        # ... et neutre (pas de rose, beige, bleu pâle)
NEUTRAL_TEXT = "#1F2328"

APP_NAME_MAX = 30
TAGLINE_MAX = 60
SECTION_TITLE_MAX = 18
ITEM_TITLE_MAX = 70
SUMMARY_MAX = 160
PARA_SENTENCES = 3
PARA_MAX = 320
POINTS_MIN, POINTS_MAX, POINT_MAX = 3, 6, 100
PAGE_MAX = 1400
ARTICLE_MAX = 3000
CTA_MAX = 60

IMG_MIN_W, IMG_MIN_H = 400, 250
IMG_RATIO_MIN, IMG_RATIO_MAX = 0.5, 2.2
HERO_MIN_W = 800
HERO_RATIO_MIN, HERO_RATIO_MAX = 1.2, 2.2

SECTIONS_MIN, SECTIONS_MAX = 4, 8
LIST_MIN, LIST_MAX = 3, 30
GALLERY_MIN = 6
HOME_BLOCKS_MIN, HOME_BLOCKS_MAX = 3, 6

# rubriques métier (tarifs, planning...) : jamais retirées pour tenir le nombre max de rubriques
CORE_IDS = {"pricing", "planning", "trial", "hours", "coachs", "menu", "booking", "rooms", "services", "activities",
            "products", "join", "care", "program", "tickets", "practical", "dates", "collections", "story"}
# polices lisibles pour le texte courant ; les polices décoratives restent pour les titres
BODY_FONTS = ("Inter", "Open Sans", "Lato", "Roboto", "Source Sans Pro", "Nunito", "Work Sans", "Raleway",
              "Montserrat", "Poppins", "Noto Sans", "PT Sans")
DISPLAY_FONT = re.compile(r"script|display|fatface|lobster|pacifico|bangers|hand|brush|dancing|caveat|cursive|"
                          r"comic|marker|shadows|satisfy|great vibes|sacramento|amatic|creepster|press start", re.I)
# accents de secours (teintes variées, lisibles sur blanc en gros) quand l'accent trouvé est trop proche de la marque
ACCENTS = ("#C77D0A", "#1F8A70", "#2F6FD6", "#C2512F", "#6A4C93", "#B5179E")

_VALUES = {k: v for k, v in globals().items() if k.isupper() and isinstance(v, (int, float))}
_MD = Path(__file__).with_name("design_rules.md")


def rules(*parts: str) -> str:
    """Règles à coller dans un prompt. parts : couleurs, typographie, textes, images, structure (rien = tout)."""
    md = _MD.read_text(encoding="utf-8")
    blocks = re.split(r"^## ", md, flags=re.M)[1:]
    keep = [b for b in blocks if not parts or b.split("\n", 1)[0].strip() in parts]
    txt = "\n".join("## " + b.strip() for b in keep)
    txt = re.sub(r"\{(\w+)\}", lambda m: str(_VALUES.get(m.group(1), m.group(0))), txt)
    return "\n\n# RÈGLES DE DESIGN (obligatoires)\n" + txt + "\n"


# ---------- Couleurs ----------
def _rgb(h: str) -> tuple[float, float, float]:
    from .identity import hex_to_rgb
    return tuple(c / 255 for c in hex_to_rgb(h))  # type: ignore


def hue(h: str) -> float:
    return colorsys.rgb_to_hsv(*_rgb(h))[0] * 360


def hue_gap(a: str, b: str) -> float:
    d = abs(hue(a) - hue(b)) % 360
    return min(d, 360 - d)


def valid_hex(h: str | None) -> bool:
    return bool(h) and bool(re.fullmatch(r"#[0-9A-Fa-f]{6}|#[0-9A-Fa-f]{3}", h or ""))


def light_neutral(h: str) -> bool:
    from .identity import luminance, saturation
    return luminance(h) >= BG_MIN_LUM and saturation(h) <= BG_MAX_SAT


def fix_identity(ident) -> list[str]:
    """Palette lisible : fond blanc neutre, texte quasi-noir, marque et titres contrastés, accent distinct."""
    from .identity import contrast, is_neutral, readable_on
    out: list[str] = []
    for f, d in (("primary", "#1F6FEB"), ("secondary", "#0B1F33"), ("accent", "#C77D0A"), ("background", "#FFFFFF"),
                 ("text", NEUTRAL_TEXT)):
        if not valid_hex(getattr(ident, f)):
            setattr(ident, f, d)
    if not light_neutral(ident.background):
        out.append(f"fond {ident.background} coloré -> blanc")
        ident.background = "#FFFFFF"
    bg = ident.background
    if contrast(ident.text, bg) < CONTRAST_BODY:
        out.append(f"texte {ident.text} peu lisible -> {NEUTRAL_TEXT}")
        ident.text = NEUTRAL_TEXT
    p = readable_on(ident.primary, bg, CONTRAST_TEXT)
    if p != ident.primary:
        out.append(f"marque {ident.primary} -> {p} (contraste {CONTRAST_TEXT}:1)")
        ident.primary = p
    s = readable_on(ident.secondary, bg, CONTRAST_BODY)
    if s != ident.secondary:
        out.append(f"titres {ident.secondary} -> {s}")
        ident.secondary = s
    a = ident.accent
    if is_neutral(a) or (not is_neutral(ident.primary) and hue_gap(a, ident.primary) < ACCENT_HUE_GAP):
        a = max(ACCENTS, key=lambda c: hue_gap(c, ident.primary))
    a = readable_on(a, bg, CONTRAST_LARGE)
    if a.upper() != ident.accent.upper():
        out.append(f"accent {ident.accent} -> {a} (distinct de la marque, lisible)")
        ident.accent = a
    if DISPLAY_FONT.search(ident.font_body or "") or not ident.font_body:
        out.append(f"police de texte {ident.font_body} décorative -> Open Sans")
        ident.font_body = "Open Sans"
    if DISPLAY_FONT.search(ident.font_heading or "") and re.search(r"script|hand|brush|dancing|cursive|comic|marker",
                                                                  ident.font_heading, re.I):
        out.append(f"police de titre {ident.font_heading} manuscrite -> {ident.font_body}")
        ident.font_heading = ident.font_body
    return out


def text_on(bg: str) -> str:
    """Texte lisible sur ce fond : blanc ou quasi-noir, celui qui contraste le plus."""
    from .identity import contrast
    return "#FFFFFF" if contrast("#FFFFFF", bg) >= contrast(NEUTRAL_TEXT, bg) else NEUTRAL_TEXT


def safe_pair(fg: str, bg: str, min_ratio: float = CONTRAST_TEXT) -> str:
    """Garde la couleur de texte si elle est lisible sur ce fond, sinon blanc ou quasi-noir."""
    from .identity import contrast
    if valid_hex(fg) and valid_hex(bg) and contrast(fg, bg) >= min_ratio:
        return fg
    return text_on(bg) if valid_hex(bg) else NEUTRAL_TEXT


# ---------- Textes ----------
_STOP = re.compile(r"\s+(de|du|des|la|le|les|l'|d'|et|ou|à|a|au|aux|en|pour|par|avec|sur|dans|un|une|nos|vos|notre)$",
                   re.I)
_HTML = re.compile(r"<(p|ul|ol|li|br|h\d|strong|em|div)\b", re.I)


def short(s: str, n: int, ellipsis: bool = True) -> str:
    """Coupe à n caractères sur une fin de mot (jamais au milieu d'un mot ni sur « de », « la »...)."""
    s = " ".join((s or "").split())
    if len(s) <= n:
        return s
    cut = s[: n - (1 if ellipsis else 0)].rsplit(" ", 1)[0].rstrip(" ,;:-–—(")
    while _STOP.search(cut):
        cut = _STOP.sub("", cut)
    return cut + ("…" if ellipsis else "")


def short_sentence(s: str, n: int) -> str:
    """Coupe à n caractères en finissant si possible sur une phrase entière."""
    s = " ".join((s or "").split())
    if len(s) <= n:
        return s
    sents = re.split(r"(?<=[.!?])\s+", s)
    out = ""
    for x in sents:
        if len(out) + len(x) + 1 > n:
            break
        out = f"{out} {x}".strip()
    return out or short(s, n)


def _sentences(t: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", t) if x.strip()]


def split_para(t: str) -> list[str]:
    """Un paragraphe trop long devient plusieurs paragraphes de PARA_SENTENCES phrases au plus."""
    t = " ".join(t.split())
    if len(t) <= PARA_MAX and len(_sentences(t)) <= PARA_SENTENCES:
        return [t] if t else []
    out, cur = [], []
    for s in _sentences(t):
        if cur and (len(cur) >= PARA_SENTENCES or len(" ".join(cur + [s])) > PARA_MAX):
            out.append(" ".join(cur))
            cur = []
        cur.append(s)
    if cur:
        out.append(" ".join(cur))
    return out


def _visible(h: str) -> int:
    return len(_html.unescape(re.sub(r"<[^>]+>", "", h or "")))


def fix_body(body: str, limit: int) -> str:
    """Paragraphes courts, listes bornées, longueur totale bornée (texte brut ou HTML simple)."""
    if not body:
        return body
    if not _HTML.search(body):
        paras = [p for raw in re.split(r"\n\s*\n", body) for p in split_para(raw)]
        out, n = [], 0
        for p in paras:
            if n + len(p) > limit:
                if not out:
                    out.append(short_sentence(p, limit))
                break
            out.append(p)
            n += len(p)
        return "\n\n".join(out)
    # HTML : on découpe les <p> trop longs, on borne les listes, puis on garde les blocs dans le budget
    blocks = re.findall(r"<(p|ul|ol|h\d)\b[^>]*>.*?</\1>", body, flags=re.S | re.I)
    if not blocks or sum(len(m) for m in re.findall(r"<(?:p|ul|ol|h\d)\b[^>]*>.*?</(?:p|ul|ol|h\d)>", body,
                                                      flags=re.S | re.I)) < len(body) * 0.8:
        return body  # HTML trop libre : on n'y touche pas
    parts = []
    for m in re.finditer(r"<(p|ul|ol|h\d)\b[^>]*>(.*?)</\1>", body, flags=re.S | re.I):
        tag, inner = m.group(1).lower(), m.group(2)
        if tag == "p" and "<" not in inner:
            parts += [f"<p>{x}</p>" for x in split_para(inner)]
        elif tag in ("ul", "ol"):
            lis = re.findall(r"<li\b[^>]*>(.*?)</li>", inner, flags=re.S | re.I)[:POINTS_MAX]
            parts.append(f"<{tag}>" + "".join(f"<li>{short(x, POINT_MAX) if '<' not in x else x}</li>" for x in lis)
                         + f"</{tag}>")
        else:
            parts.append(m.group(0))
    cta = parts[-1] if parts and parts[-1].startswith("<p><strong>") else None
    out, n = [], 0
    for p in parts[:-1] if cta else parts:
        if out and n + _visible(p) > limit:
            break
        out.append(p)
        n += _visible(p)
    return "".join(out + ([cta] if cta else []))


def fix_texts(plan) -> list[str]:
    """Longueurs des noms, titres, résumés et textes ; paragraphes courts."""
    out: list[str] = []
    if len(plan.app_name or "") > APP_NAME_MAX:
        plan.app_name = short(plan.app_name, APP_NAME_MAX, ellipsis=False)
        out.append("nom de l'app raccourci")
    if len(plan.tagline or "") > TAGLINE_MAX:
        plan.tagline = short_sentence(plan.tagline, TAGLINE_MAX)
        out.append("accroche raccourcie")
    for s in plan.sections:
        if len(s.title) > SECTION_TITLE_MAX:
            new = short(s.title, SECTION_TITLE_MAX, ellipsis=False)
            out.append(f"rubrique « {s.title} » -> « {new} »")
            s.title = new
        t = getattr(s.type, "value", s.type)
        limit = PAGE_MAX if t == "custom_page" else ARTICLE_MAX
        for it in s.items:
            if len(it.title or "") > ITEM_TITLE_MAX:
                it.title = short(it.title, ITEM_TITLE_MAX)
                out.append(f"titre raccourci dans « {s.title} »")
            if len(it.summary or "") > SUMMARY_MAX:
                it.summary = short_sentence(it.summary, SUMMARY_MAX)
            if it.body:
                new = fix_body(it.body, limit)
                if new != it.body:
                    out.append(f"texte découpé / raccourci dans « {s.title} »")
                    it.body = new
    return out


# ---------- Structure ----------
UNIQUE_TYPES = {"maps", "contact", "social", "gallery", "events", "video", "links"}
WEIGHT = {"home": 100, "contact": 80, "maps": 75, "events": 70, "catalog": 70, "article": 65, "custom_page": 60,
          "gallery": 62, "video": 40, "social": 35, "links": 20}


def _norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def is_core(s) -> bool:
    return s.id.split("-")[0] in CORE_IDS


def fix_structure(plan) -> list[str]:
    """Une rubrique par rôle (fusion des doublons), listes bornées, SECTIONS_MAX rubriques au plus."""
    out: list[str] = []
    keep: list = []
    by_role: dict[str, object] = {}
    for s in plan.sections:
        t = getattr(s.type, "value", s.type)
        key = t if t in UNIQUE_TYPES or t == "home" else f"{t}:{_norm(s.title)}"
        first = by_role.get(key)
        if first is not None:
            seen = {(_norm(i.title), i.image_url, i.link) for i in first.items}
            first.items += [i for i in s.items if (_norm(i.title), i.image_url, i.link) not in seen]
            out.append(f"rubrique « {s.title} » fusionnée dans « {first.title} » (même rôle)")
            continue
        by_role[key] = s
        keep.append(s)
    for s in keep:
        if len(s.items) > LIST_MAX:
            s.items = s.items[:LIST_MAX]
            out.append(f"« {s.title} » limitée à {LIST_MAX} éléments")
    if len(keep) > SECTIONS_MAX:
        # poids du rôle + rubrique métier + contenu, moins une pénalité par rubrique du même type (variété)
        score, count = {}, {}
        for s in keep:
            t = getattr(s.type, "value", s.type)
            score[id(s)] = WEIGHT.get(t, 50) + (60 if is_core(s) else 0) + min(len(s.items), 5) - 15 * count.get(t, 0)
            count[t] = count.get(t, 0) + 1
        best = set(sorted(score, key=lambda k: -score[k])[:SECTIONS_MAX])
        dropped = [s.title for s in keep if id(s) not in best]
        keep = [s for s in keep if id(s) in best]
        out.append(f"{len(dropped)} rubrique(s) en trop retirée(s) : {', '.join(dropped)}")
    plan.sections = keep
    return out


# ---------- Images ----------
def image_ok(w: int, h: int, hero: bool = False) -> bool:
    if not w or not h:
        return False
    r = w / h
    if hero:
        return w >= HERO_MIN_W and HERO_RATIO_MIN <= r <= HERO_RATIO_MAX
    return w >= IMG_MIN_W and h >= IMG_MIN_H and IMG_RATIO_MIN <= r <= IMG_RATIO_MAX


# ---------- Ensemble ----------
def enforce(plan, log=lambda *_: None) -> list[str]:
    """Applique toutes les règles au plan (sur place). Renvoie les corrections faites."""
    fixes = fix_identity(plan.identity) + fix_structure(plan) + fix_texts(plan)
    if fixes:
        log(f"  📐 Règles de design : {len(fixes)} correction(s)")
        for f in fixes[:12]:
            log(f"   · {f}")
    return fixes


def audit(plan) -> list[str]:
    """Écarts aux règles qui restent (non corrigeables automatiquement) : pour les juges et les avertissements."""
    from .identity import contrast
    i = plan.identity
    out = []
    if valid_hex(i.primary) and contrast("#FFFFFF", i.primary) < CONTRAST_TEXT:
        out.append(f"texte blanc sur la marque {i.primary} : contraste {contrast('#FFFFFF', i.primary):.1f}:1")
    if valid_hex(i.text) and valid_hex(i.background) and contrast(i.text, i.background) < CONTRAST_TEXT:
        out.append(f"texte {i.text} sur fond {i.background} : contraste {contrast(i.text, i.background):.1f}:1")
    if valid_hex(i.background) and not light_neutral(i.background):
        out.append(f"fond {i.background} coloré (attendu : blanc ou gris très clair)")
    if valid_hex(i.accent) and valid_hex(i.background) and contrast(i.accent, i.background) < CONTRAST_LARGE:
        out.append(f"accent {i.accent} peu visible sur le fond ({contrast(i.accent, i.background):.1f}:1)")
    n = len(plan.sections)
    if n < SECTIONS_MIN:
        out.append(f"seulement {n} rubriques (minimum {SECTIONS_MIN})")
    for s in plan.sections:
        t = getattr(s.type, "value", s.type)
        if t == "gallery" and len(s.items) < GALLERY_MIN:
            out.append(f"galerie « {s.title} » : {len(s.items)} photos (minimum {GALLERY_MIN})")
        elif t in ("article", "catalog", "events", "video") and 0 < len(s.items) < LIST_MIN:
            out.append(f"« {s.title} » : {len(s.items)} élément(s) (minimum {LIST_MIN})")
        elif t == "custom_page" and not any((it.body or it.summary) for it in s.items):
            out.append(f"page « {s.title} » sans texte")
    return out


def audit_text(plan) -> str:
    """Résumé chiffré pour le dossier des juges."""
    from .identity import contrast
    i = plan.identity
    lines = [f"Contrastes : texte/fond {contrast(i.text, i.background):.1f}:1, blanc sur marque "
             f"{contrast('#FFFFFF', i.primary):.1f}:1, accent/fond {contrast(i.accent, i.background):.1f}:1, "
             f"écart de teinte accent/marque {hue_gap(i.accent, i.primary):.0f}°"]
    issues = audit(plan)
    lines.append("Écarts restants : " + ("; ".join(issues) if issues else "aucun"))
    return "\n".join(lines)
