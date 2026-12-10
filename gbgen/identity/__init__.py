"""Étape 2 : identité visuelle. Trouve les couleurs à partir du logo/site, ou en propose selon la catégorie.

Responsable : rôle D (identité + démo).
"""
from __future__ import annotations

import io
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


def build_identity(ev: Evidence, category: str = "default", log=lambda *_: None) -> VisualIdentity:
    style = CATEGORY_STYLES.get(category, CATEGORY_STYLES["default"])
    logo_colors = logo_palette(ev.logo_url)
    if logo_colors:
        log(f"  logo palette: {logo_colors}")
    site = [c if len(c) == 7 else rgb_to_hex(hex_to_rgb(c)) for c in ev.site_colors]
    candidates = [c.upper() for c in logo_colors + site if not is_neutral(c)]
    # dédoublonne en gardant l'ordre
    seen, cands = set(), []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            cands.append(c)

    found = bool(cands)
    primary = cands[0] if cands else style[0]
    accent = next((c for c in cands[1:] if contrast(c, primary) > 1.8), style[2])
    secondary = darken(primary, 0.45)
    text = "#111111"
    # vérifie que la couleur primaire fonctionne comme barre de navigation avec texte blanc
    if contrast(primary, "#FFFFFF") < 3:
        primary = darken(primary, 0.75)
    return VisualIdentity(
        primary=primary, secondary=secondary, accent=accent, background="#FFFFFF", text=text,
        font_heading=style[3], font_body=style[4], logo_url=ev.logo_url,
        found_or_proposed="found" if found else "proposed",
        rationale=("Couleurs extraites du logo/site" if found else f"Palette proposée pour la catégorie '{category}'"),
    )
