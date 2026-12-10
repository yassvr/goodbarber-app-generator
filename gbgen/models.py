"""Le contrat central : tout aboutit dans AppPlan (app_plan.json).

Chaque membre de l'équipe gère une étape, mais tous s'accordent sur ces modèles.
Modifiez-les ensemble, pas seul.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, HttpUrl


# ---------- Entrée ----------
class BusinessInput(BaseModel):
    name: str
    description: str = ""
    url: Optional[str] = None
    references: list[str] = Field(default_factory=list, description="Extra links: socials, articles, directories")
    city: Optional[str] = None
    # type d'app choisi dans le formulaire (= une clé de catégorie : restaurant, sport, person...) ; None = détection auto
    app_type: Optional[str] = None
    # infos propres au type, saisies dans le formulaire (ex. "Dates du festival" -> "12-14 juillet")
    details: dict[str, str] = Field(default_factory=dict)


# ---------- Sources ----------
class SourceKind(str, Enum):
    website = "website"
    social = "social"
    directory = "directory"
    article = "article"
    open_data = "open_data"
    search = "search"
    user = "user"


class Source(BaseModel):
    kind: SourceKind
    url: Optional[str] = None
    title: str = ""
    text: str = ""  # texte nettoyé, tronqué
    data: dict = Field(default_factory=dict)  # données structurées en plus (champs SIRENE, balises og, ...)


class Asset(BaseModel):
    url: str
    kind: str = "image"  # image | logo | video
    alt: str = ""
    source_url: Optional[str] = None


class Evidence(BaseModel):
    """Matière brute collectée par l'étape des sources."""
    sources: list[Source] = Field(default_factory=list)
    images: list[Asset] = Field(default_factory=list)
    logo_url: Optional[str] = None
    socials: dict[str, str] = Field(default_factory=dict)  # réseau -> url
    contact: dict[str, str] = Field(default_factory=dict)  # téléphone, email, adresse
    site_colors: list[str] = Field(default_factory=list)  # hexa issus du CSS/theme-color


# ---------- Compréhension ----------
class Audience(BaseModel):
    name: str
    needs: list[str] = Field(default_factory=list)


class BusinessProfile(BaseModel):
    summary: str
    category: str  # ex. restaurant, association, commerce, média, tourisme, club de sport
    activities: list[str] = Field(default_factory=list)
    audiences: list[Audience] = Field(default_factory=list)
    tone: str = "friendly"
    languages: list[str] = Field(default_factory=lambda: ["fr"])
    key_facts: list[str] = Field(default_factory=list)


# ---------- Identité ----------
class VisualIdentity(BaseModel):
    primary: str = "#1F6FEB"
    secondary: str = "#0B1F33"
    accent: str = "#F2A541"
    background: str = "#FFFFFF"
    text: str = "#111111"
    font_heading: str = "Montserrat"
    font_body: str = "Open Sans"
    logo_url: Optional[str] = None
    icon_style: str = "rounded"
    template_hint: str = ""  # quel template/style GoodBarber convient
    rationale: str = ""
    found_or_proposed: str = "proposed"  # trouvé (found) | proposé (proposed) | mixte (mixed)


# ---------- Structure de l'app ----------
class SectionType(str, Enum):
    home = "home"
    article = "article"  # liste d'actus/blog
    custom_page = "custom_page"  # page statique (à propos, services)
    gallery = "gallery"
    events = "events"
    maps = "maps"  # lieux / emplacements
    contact = "contact"  # formulaire / appel en un clic
    video = "video"
    social = "social"  # liens vers les réseaux sociaux
    catalog = "catalog"  # carte, produits
    links = "links"


class ContentItem(BaseModel):
    title: str
    body: str = ""  # markdown/html autorisé
    summary: str = ""
    image_url: Optional[str] = None
    link: Optional[str] = None
    date: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    price: Optional[str] = None
    source_url: Optional[str] = None  # provenance, important pour le jury
    generated: bool = False  # True si rédigé par l'IA et non trouvé en ligne


class Section(BaseModel):
    id: str
    title: str
    type: SectionType
    icon: str = ""
    description: str = ""
    items: list[ContentItem] = Field(default_factory=list)
    why: str = ""  # justification affichée dans la démo


class AppPlan(BaseModel):
    run_id: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    input: BusinessInput
    app_name: str
    tagline: str = ""
    profile: BusinessProfile
    identity: VisualIdentity
    sections: list[Section]
    evidence_summary: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
