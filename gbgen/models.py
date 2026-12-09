"""The central contract: everything flows into AppPlan (app_plan.json).

Each team member owns one stage but they all agree on these models.
Change them together, not alone.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, HttpUrl


# ---------- Input ----------
class BusinessInput(BaseModel):
    name: str
    description: str = ""
    url: Optional[str] = None
    references: list[str] = Field(default_factory=list, description="Extra links: socials, articles, directories")
    city: Optional[str] = None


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
    text: str = ""  # cleaned text, truncated
    data: dict = Field(default_factory=dict)  # structured extras (sirene fields, og tags, ...)


class Asset(BaseModel):
    url: str
    kind: str = "image"  # image | logo | video
    alt: str = ""
    source_url: Optional[str] = None


class Evidence(BaseModel):
    """Raw material gathered by the sources stage."""
    sources: list[Source] = Field(default_factory=list)
    images: list[Asset] = Field(default_factory=list)
    logo_url: Optional[str] = None
    socials: dict[str, str] = Field(default_factory=dict)  # network -> url
    contact: dict[str, str] = Field(default_factory=dict)  # phone, email, address
    site_colors: list[str] = Field(default_factory=list)  # hex from CSS/theme-color


# ---------- Understanding ----------
class Audience(BaseModel):
    name: str
    needs: list[str] = Field(default_factory=list)


class BusinessProfile(BaseModel):
    summary: str
    category: str  # e.g. restaurant, association, shop, media, tourism, sport club
    activities: list[str] = Field(default_factory=list)
    audiences: list[Audience] = Field(default_factory=list)
    tone: str = "friendly"
    languages: list[str] = Field(default_factory=lambda: ["fr"])
    key_facts: list[str] = Field(default_factory=list)


# ---------- Identity ----------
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
    template_hint: str = ""  # which GoodBarber template/style fits
    rationale: str = ""
    found_or_proposed: str = "proposed"  # found | proposed | mixed


# ---------- App structure ----------
class SectionType(str, Enum):
    home = "home"
    article = "article"  # news/blog list
    custom_page = "custom_page"  # static page (about, services)
    gallery = "gallery"
    events = "events"
    maps = "maps"  # places / locations
    contact = "contact"  # form / click-to-call
    video = "video"
    social = "social"  # social feed links
    catalog = "catalog"  # menu, products
    links = "links"


class ContentItem(BaseModel):
    title: str
    body: str = ""  # markdown/html allowed
    summary: str = ""
    image_url: Optional[str] = None
    link: Optional[str] = None
    date: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    price: Optional[str] = None
    source_url: Optional[str] = None  # provenance, important for the jury
    generated: bool = False  # True if written by AI and not found online


class Section(BaseModel):
    id: str
    title: str
    type: SectionType
    icon: str = ""
    description: str = ""
    items: list[ContentItem] = Field(default_factory=list)
    why: str = ""  # justification shown in the demo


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
