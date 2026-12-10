"""Données ouvertes françaises : recherche-entreprises.api.gouv.fr (SIRENE, gratuit, sans clé).

Fournit raison sociale, code d'activité NAF, adresse, date de création, effectif, GPS.
Responsable : rôle A (sources).
"""
from __future__ import annotations

import httpx

from ..models import Source, SourceKind

API = "https://recherche-entreprises.api.gouv.fr/search"


def lookup(name: str, city: str | None = None, log=lambda *_: None) -> list[Source]:
    q = f"{name} {city}" if city else name
    try:
        r = httpx.get(API, params={"q": q, "per_page": 3}, timeout=15)
        r.raise_for_status()
        results = r.json().get("results", [])
    except httpx.HTTPError as e:
        log(f"  SIRENE unreachable: {e.__class__.__name__}")
        return []
    out = []
    for e in results[:2]:
        siege = e.get("siege", {}) or {}
        data = {
            "siren": e.get("siren"),
            "nom_complet": e.get("nom_complet"),
            "activite_principale": e.get("activite_principale"),
            "libelle_activite": siege.get("libelle_activite_principale") or e.get("libelle_activite_principale"),
            "date_creation": e.get("date_creation"),
            "tranche_effectif": e.get("tranche_effectif_salarie"),
            "adresse": siege.get("adresse") or siege.get("geo_adresse"),
            "lat": siege.get("latitude"),
            "lng": siege.get("longitude"),
            "nature_juridique": e.get("nature_juridique"),
        }
        text = "; ".join(f"{k}: {v}" for k, v in data.items() if v)
        out.append(Source(kind=SourceKind.open_data, url=f"https://annuaire-entreprises.data.gouv.fr/entreprise/{e.get('siren')}",
                          title=e.get("nom_complet", ""), text=text, data=data))
    log(f"  SIRENE: {len(out)} match(es)")
    return out
