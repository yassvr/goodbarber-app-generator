"""Étapes 3+4 : comprendre l'entreprise, puis concevoir l'app (sections + contenu).

Utilise le LLM quand ANTHROPIC_API_KEY, GOOGLE_API_KEY ou OPENAI_API_KEY est défini, sinon une solution de secours
heuristique, pour que le pipeline tourne toujours de bout en bout.
Responsable : rôle B (analyse IA + contenu).
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from ..models import BusinessInput, BusinessProfile, ContentItem, Evidence, Section, SectionType, SourceKind, VisualIdentity
from . import fallback, llm

SYSTEM = (
    "Tu es un expert en stratégie digitale et en conception d'applications mobiles GoodBarber "
    "pour des petites entreprises, associations et commerces locaux, notamment en Corse. "
    "Tu travailles uniquement à partir des sources fournies. Tu n'inventes jamais de faits "
    "(prix, horaires, adresses, noms, dates). Quand tu rédiges un texte qui n'est pas tiré "
    "d'une source, marque l'élément generated=true. Réponds en français."
)

CATEGORIES = "restaurant, cafe, hotel, tourism, shop, association, sport, media, culture, health, person, brand, municipality, default"
CATEGORY_KEYS = {c.strip() for c in CATEGORIES.split(",")}

# libellé lisible du type d'app choisi par l'utilisateur, repris dans les prompts
TYPE_LABELS = {
    "restaurant": "restaurant / café", "cafe": "café / salon de thé", "hotel": "hôtel / hébergement",
    "tourism": "tourisme / loisirs", "shop": "commerce / boutique", "association": "association",
    "sport": "salle de sport / club sportif", "media": "média", "culture": "événement / festival / lieu culturel",
    "health": "santé / bien-être", "person": "artiste / personnalité", "brand": "marque",
    "municipality": "mairie / collectivité",
}


def chosen_type(inp: BusinessInput) -> Optional[str]:
    """Type d'app imposé par l'utilisateur (clé de catégorie valide), sinon None."""
    t = (inp.app_type or "").strip().lower()
    return t if t in CATEGORY_KEYS and t != "default" else None


def type_hint(inp: BusinessInput) -> str:
    t = chosen_type(inp)
    if not t:
        return ""
    return (f"\n\n# Type d'app choisi par l'utilisateur : {TYPE_LABELS.get(t, t)} (category_key = {t})\n"
            "Ce choix est une consigne forte : garde cette catégorie, et lis les sources dans ce sens "
            "(en cas d'homonyme, retiens l'entité qui correspond à ce type).")


def evidence_digest(inp: BusinessInput, ev: Evidence, max_chars: int = 30000) -> str:
    parts = [f"# Entreprise: {inp.name}", f"Description fournie: {inp.description or '(aucune)'}",
             f"Site: {inp.url or '(inconnu)'}", f"Ville: {inp.city or '(inconnue)'}",
             *(f"{k}: {v}" for k, v in inp.details.items() if v),
             f"Réseaux sociaux trouvés: {ev.socials}", f"Contact: {ev.contact}", f"Logo: {ev.logo_url}"]
    parts.append("\n# Images disponibles (utilise ces URLs exactes)")
    for i, a in enumerate(ev.images[:25]):
        parts.append(f"[{i}] {a.url} alt='{a.alt[:60]}'")
    parts.append("\n# Sources")
    budget = max_chars - sum(len(p) for p in parts)
    for s in ev.sources:
        chunk = f"\n## [{s.kind.value}] {s.title} ({s.url})\n{s.text}"
        if len(chunk) > budget:
            chunk = chunk[:max(budget, 0)]
        parts.append(chunk)
        budget -= len(chunk)
        if budget <= 0:
            break
    parts.append("\n# Fin des sources")  # repère : llm.fit_prompt raccourcit les sources, jamais la consigne
    return "\n".join(parts)


class Analysis(BaseModel):
    app_name: str = Field(description="Nom court de l'app (max 30 caractères)")
    tagline: str
    profile: BusinessProfile
    category_key: str = Field(description=f"Une valeur parmi: {CATEGORIES}")
    identity_notes: str = Field("", description="Remarques sur l'identité visuelle observée (style, ambiance)")
    font_heading: Optional[str] = Field(None, description="Google Font de titre adaptée, si pertinent")
    font_body: Optional[str] = None


class SectionsPlan(BaseModel):
    sections: list[Section] = Field(description="5 à 8 sections. La première est de type home.")


def _note_backup(log) -> None:
    used = llm.LAST_PROVIDER.get()
    if used and used != llm.provider():
        log(f"  IA principale indisponible : relais par {({'openai': 'ChatGPT', 'groq': 'Groq'}).get(used, used)}")


def _ai_down(e: Exception, ask) -> bool:
    """L'IA a échoué : on demande s'il faut réessayer (True) ou continuer sans IA (False)."""
    if ask is None:
        return False
    ans = ask(f"L'IA est indisponible pour le moment ({str(e)[:90]}). Que faire ?",
              ["Réessayer", "Continuer sans IA (mode simple)"])
    return bool(ans) and ans.startswith("Réessayer")


def analyze(inp: BusinessInput, ev: Evidence, log=lambda *_: None, ask=None) -> Analysis:
    if not llm.available():
        log("  (pas de clé IA: analyse heuristique)")
        return force_type(inp, fallback.analyze(inp, ev), log)
    log("  IA: analyse de l'activité et des publics...")
    prompt = (
        evidence_digest(inp, ev)
        + "\n\nAnalyse cette entreprise: résumé, catégorie, activités, publics cibles et leurs besoins, "
          "ton de communication, faits clés vérifiés. Propose un nom d'app et un slogan."
        + type_hint(inp)
    )
    try:
        try:
            an = llm.structured(Analysis, SYSTEM, prompt, max_tokens=4000)
            _note_backup(log)
        except Exception as e:  # noqa: BLE001
            llm.log_error("analyse", repr(e))
            if not _ai_down(e, ask):
                raise
            log("  IA : nouvelle tentative...")
            an = llm.structured(Analysis, SYSTEM, prompt, max_tokens=4000)
    except Exception as e:  # noqa: BLE001 - clé invalide, quota, réseau : on continue sans IA
        llm.log_error("analyse", repr(e))
        log(f"  ⚠ IA indisponible ({str(e)[:120]}) : analyse heuristique (détails : llm_errors.log)")
        return force_type(inp, fallback.analyze(inp, ev), log)
    return force_type(inp, an, log)


def force_type(inp: BusinessInput, an: "Analysis", log=lambda *_: None) -> "Analysis":
    """Le type choisi dans le formulaire l'emporte sur la catégorie détectée."""
    t = chosen_type(inp)
    if t and an.category_key != t:
        log(f"  Type choisi : {TYPE_LABELS.get(t, t)} (détecté : {an.category_key})")
        an.category_key = t
    if t and t not in an.profile.category.lower():
        an.profile.category = f"{t} ({an.profile.category})" if an.profile.category else t
    return an


def design_sections(inp: BusinessInput, ev: Evidence, analysis: Analysis, identity: VisualIdentity,
                    log=lambda *_: None, ask=None) -> list[Section]:
    if not llm.available():
        log("  (pas de clé IA: sections heuristiques)")
        return fallback.sections(inp, ev, analysis)
    log("  IA: organisation des sections et sélection du contenu...")
    prompt = (
        evidence_digest(inp, ev)
        + f"\n\n# Analyse\n{analysis.model_dump_json(indent=1)}"
        + "\n\nConçois l'application GoodBarber: 5 à 8 sections adaptées aux publics identifiés. "
          "Types disponibles: home, article, custom_page, gallery, events, maps, contact, video, social, catalog, links. "
          "Pour chaque section: id (slug), titre court, icône (nom simple), 'why' (justification liée à un public), "
          "et des items de contenu réels tirés des sources (texte réécrit proprement, image_url choisie dans la liste, "
          "source_url). Section maps: adresse et coordonnées si connues. Section contact: téléphone/email/horaires. "
          "Au moins 3 items pour les sections article/gallery/catalog quand les sources le permettent. "
          "Ne pas inventer d'événements ni de prix. "
          "Le site fourni par l'utilisateur est le site officiel. Les vidéos et articles doivent citer le nom complet "
          "(pas un homonyme), et pour une entreprise locale concerner la bonne ville. Pas de pages de liste (/page/2)."
        + (f"\nRubriques attendues pour ce type d'activité (si une page source existe) : "
           + ", ".join(t[1] for t in fallback.TEMPLATES.get(analysis.category_key, [])) + "."
           if fallback.TEMPLATES.get(analysis.category_key) else "")
        + type_hint(inp)
        + ("\nCes rubriques métier sont obligatoires dès qu'une page source correspond (garde ces titres)."
           if fallback.TEMPLATES.get(analysis.category_key) else "")
    )
    try:
        try:
            out = llm.structured(SectionsPlan, SYSTEM, prompt, max_tokens=12000).sections
            _note_backup(log)
        except Exception as e:  # noqa: BLE001
            llm.log_error("sections", repr(e))
            if not _ai_down(e, ask):
                raise
            log("  IA : nouvelle tentative...")
            out = llm.structured(SectionsPlan, SYSTEM, prompt, max_tokens=12000).sections
    except Exception as e:  # noqa: BLE001
        llm.log_error("sections", repr(e))
        log(f"  ⚠ IA indisponible ({str(e)[:120]}) : sections heuristiques (détails : llm_errors.log)")
        return fallback.sections(inp, ev, analysis)
    # les réseaux sociaux trouvés ont toujours leur rubrique
    if ev.socials and not any(s.type == SectionType.social for s in out):
        out.append(Section(id="social", title="Réseaux", type=SectionType.social, icon="share",
                           items=[ContentItem(title=k.capitalize(), link=v) for k, v in ev.socials.items()],
                           why="Suivre l'actualité"))
    return out
