"""Étape 2 : identité visuelle. Trouve les couleurs à partir du logo/site, ou en propose selon la catégorie.

Responsable : rôle D (identité + démo).
"""
from __future__ import annotations

import io
import re
from typing import Optional

import httpx

from .. import config
from ..models import Evidence, VisualIdentity

# Palettes de secours par catégorie (primaire, secondaire, accent) + polices
CATEGORY_STYLES = {
    "restaurant": ("#B23A48", "#2D1E2F", "#F4A259", "Playfair Display", "Lato"),
    "cafe": ("#6F4E37", "#2B1D14", "#E3B23C", "Playfair Display", "Lato"),
    "hotel": ("#1D3557", "#0B1B2B", "#E9C46A", "Cormorant Garamond", "Raleway"),
    "tourism": ("#0077B6", "#023E8A", "#FFB703", "Montserrat", "Open Sans"),
    "shop": ("#3A0CA3", "#240046", "#F72585", "Poppins", "Inter"),
    "association": ("#2A9D8F", "#264653", "#E76F51", "Nunito", "Open Sans"),
    "sport": ("#E63946", "#1D3557", "#F1FAEE", "Oswald", "Roboto"),
    "media": ("#111111", "#333333", "#D62828", "Merriweather", "Source Sans Pro"),
    "culture": ("#7209B7", "#3C096C", "#FFD60A", "Abril Fatface", "Work Sans"),
    "health": ("#168AAD", "#184E77", "#76C893", "Nunito", "Open Sans"),
    "default": ("#1F6FEB", "#0B1F33", "#F2A541", "Montserrat", "Open Sans"),
}


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore


def rgb_to_hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb[:3])


def luminance(h: str) -> float:
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted([luminance(a), luminance(b)], reverse=True)
    return (la + 0.05) / (lb + 0.05)


def saturation(h: str) -> float:
    r, g, b = (c / 255 for c in hex_to_rgb(h))
    mx, mn = max(r, g, b), min(r, g, b)
    return 0 if mx == 0 else (mx - mn) / mx


def is_neutral(h: str) -> bool:
    lum = luminance(h)
    return saturation(h) < 0.15 or lum > 0.9 or lum < 0.02


def darken(h: str, f: float = 0.6) -> str:
    return rgb_to_hex(tuple(int(c * f) for c in hex_to_rgb(h)))


def readable_on(h: str, bg: str = "#FFFFFF", ratio: float = 4.5) -> str:
    """Assombrit la couleur jusqu'à un contraste WCAG AA (4,5:1) avec le fond (texte, boutons, barre du haut)."""
    f = 1.0
    out = h
    while contrast(out, bg) < ratio and f > 0.1:
        f -= 0.05
        out = darken(h, f)
    return out


def brand_score(h: str, rank: int, from_logo: bool) -> float:
    """Couleur de marque : franche (saturée), ni trop claire ni trop sombre, plutôt du logo, plutôt dominante.
    Un rose poudré ou un beige délavé perd face au bleu franc du logo."""
    lum = luminance(h)
    mid = 1 - min(abs(lum - 0.18) / 0.5, 1)
    return saturation(h) * 1.4 + mid * 0.5 + (0.35 if from_logo else 0) - rank * 0.06


def logo_palette(logo_url: Optional[str]) -> list[str]:
    if not logo_url:
        return []
    try:
        from colorthief import ColorThief
        r = httpx.get(logo_url, timeout=config.HTTP_TIMEOUT, follow_redirects=True, headers={"User-Agent": config.USER_AGENT})
        r.raise_for_status()
        if "svg" in r.headers.get("content-type", ""):
            return []
        ct = ColorThief(io.BytesIO(r.content))
        return [rgb_to_hex(c) for c in ct.get_palette(color_count=6, quality=3)]
    except Exception:
        return []


# univers évoqué par l'activité -> couleur de marque quand le logo et le site n'en donnent pas de franche
THEME_COLORS = [
    (("mer", "marin", "ocean", "océan", "plongée", "littoral", "nautique", "voile", "bateau", "plage"), "#0B5C8C"),
    (("forêt", "foret", "nature", "jardin", "bio", "environnement", "montagne", "randonn"), "#2F6B3A"),
    (("vin", "vignoble", "domaine viticole"), "#7A1F3D"),
]


def theme_color(about: str) -> Optional[str]:
    t = about.lower()
    return next((c for keys, c in THEME_COLORS if any(re.search(rf"\b{k}", t) for k in keys)), None)


def build_identity(ev: Evidence, category: str = "default", log=lambda *_: None, about: str = "") -> VisualIdentity:
    style = CATEGORY_STYLES.get(category, CATEGORY_STYLES["default"])
    logo_colors = logo_palette(ev.logo_url)
    if logo_colors:
        log(f"  logo palette: {logo_colors}")
    site = [c if len(c) == 7 else rgb_to_hex(hex_to_rgb(c)) for c in ev.site_colors]
    logo_set = {c.upper() for c in logo_colors}
    candidates = [c.upper() for c in logo_colors + site if not is_neutral(c)]
    # dédoublonne en gardant l'ordre
    seen, cands = set(), []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            cands.append(c)

    found = bool(cands)
    ranked = sorted(cands, key=lambda c: -brand_score(c, cands.index(c), c in logo_set))
    primary = ranked[0] if ranked else (theme_color(about) or style[0])
    if ranked and primary not in logo_set and saturation(primary) < 0.45:
        # couleur du site seulement, et délavée (rose poudré, beige...) : l'univers de l'activité la remplace
        alt = theme_color(about) or style[0]
        log(f"  couleur du site trop terne ({primary}) : {alt} à la place")
        primary, found = alt, False
    accent = next((c for c in ranked[1:] if contrast(c, primary) > 1.8 and saturation(c) > 0.35), style[2])
    # texte blanc sur la barre et les boutons, couleur de marque lisible sur fond blanc : 4,5:1 minimum
    primary = readable_on(primary)
    secondary = readable_on(darken(primary, 0.55), ratio=7)
    text = "#1F2328"
    ident = VisualIdentity(
        primary=primary, secondary=secondary, accent=accent, background="#FFFFFF", text=text,
        font_heading=style[3], font_body=style[4], logo_url=ev.logo_url,
        found_or_proposed="found" if found else "proposed",
        rationale=("Couleurs extraites du logo/site" if found else f"Palette proposée pour la catégorie '{category}'"),
    )
    # règles de design : fond neutre clair, contrastes WCAG AA, accent distinct de la marque
    from ..design_rules import fix_identity
    for f in fix_identity(ident):
        log(f"  palette : {f}")
    return ident
