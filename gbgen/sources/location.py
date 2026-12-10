"""Ville de l'entité, tirée du nom ou de la description (« vita liberta à corte », « U Fornu Ajaccio »).

Le formulaire ne demande plus la ville : sans elle, la recherche tombe sur des homonymes à l'étranger.
On reconnaît d'abord les communes connues (Corse + grandes villes), puis « à / sur / près de X »,
vérifié auprès de l'API Géo de l'État quand elle répond.
"""
from __future__ import annotations

import re
import unicodedata

import httpx

KNOWN = [
    # Corse
    "Ajaccio", "Bastia", "Corte", "Porto-Vecchio", "Calvi", "Bonifacio", "Propriano", "Sartène", "L'Île-Rousse",
    "Île-Rousse", "Ghisonaccia", "Borgo", "Biguglia", "Lucciana", "Furiani", "Cargèse", "Saint-Florent", "Porticcio",
    "Aléria", "Prunelli-di-Fiumorbo", "Lecci", "Sainte-Lucie-de-Porto-Vecchio", "Zonza", "Piana", "Porto", "Ota",
    "Calenzana", "Algajola", "Lumio", "Erbalunga", "Brando", "Ville-di-Pietrabugno", "San-Martino-di-Lota",
    "Venaco", "Vivario", "Vico", "Sagone", "Afa", "Alata", "Bastelicaccia", "Grosseto-Prugna", "Albitreccia",
    "Olmeto", "Figari", "Pianottoli-Caldarello", "Solenzara", "Sari-Solenzara", "Moriani", "Cervione", "Penta-di-Casinca",
    "Folelli", "Casamozza", "Ponte-Leccia", "Morosaglia", "Patrimonio", "Oletta", "Nonza", "Canari", "Rogliano",
    "Macinaggio", "Centuri", "Belgodère", "Feliceto", "Speloncato", "Muro", "Cateri", "Galéria", "Évisa",
    "Zicavo", "Levie", "Sotta", "Quenza", "Serra-di-Ferro", "Coti-Chiavari", "Pietrosella", "Eccica-Suarella",
    "Corse", "Corse-du-Sud", "Haute-Corse",
    # grandes villes
    "Paris", "Marseille", "Lyon", "Toulouse", "Nice", "Nantes", "Montpellier", "Strasbourg", "Bordeaux", "Lille",
    "Rennes", "Reims", "Toulon", "Grenoble", "Dijon", "Angers", "Nîmes", "Aix-en-Provence", "Brest", "Tours",
    "Limoges", "Clermont-Ferrand", "Perpignan", "Metz", "Besançon", "Orléans", "Rouen", "Caen", "Nancy", "Avignon",
    "Cannes", "Antibes", "Fréjus", "Saint-Tropez", "Menton", "Monaco",
]


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def _key(s: str) -> str:
    return re.sub(r"[^a-z]+", " ", _ascii(s)).strip()


_KNOWN = sorted(((_key(c), c) for c in KNOWN), key=lambda x: -len(x[0]))


def _geo_lookup(word: str) -> str | None:
    """Nom officiel d'une commune française (API Géo), ou None (pas de réseau, pas de commune)."""
    try:
        r = httpx.get("https://geo.api.gouv.fr/communes", params={"nom": word, "fields": "nom,population", "limit": 5},
                      timeout=4)
        if r.status_code != 200:
            return None
        res = [c for c in r.json() if _key(c.get("nom", "")) == _key(word)]
        res.sort(key=lambda c: -(c.get("population") or 0))
        return res[0]["nom"] if res else None
    except Exception:  # noqa: BLE001
        return None


def find_city(*texts: str) -> str | None:
    """Commune citée dans les textes (nom, description), ou None."""
    for text in texts:
        k = f" {_key(text)} "
        for kk, city in _KNOWN:
            if f" {kk} " in k:
                return city
    # « à Corte », « sur Bastia », « près de Calvi », « in Nice »
    for text in texts:
        for m in re.finditer(r"(?:^|\s)(?:à|a|au|sur|pr[eè]s de|in|ville de|commune de)\s+([A-Za-zÀ-ÿ'’-]{3,}(?:[ -][A-Za-zÀ-ÿ'’-]{2,}){0,3})",
                             text or "", re.I):
            words = m.group(1).split()
            for n in range(len(words), 0, -1):  # « corte en haute-corse » -> « corte en haute corse », « corte en »… « corte »
                cand = " ".join(words[:n])
                if (off := _geo_lookup(cand)):
                    return off
    return None


def strip_city(name: str, city: str | None) -> str:
    """« Vita Liberté Ajaccio » -> « Vita Liberté » (la ville sert à la recherche, pas au nom)."""
    if not city:
        return name
    pat = r"[\s,\-–]*(?:à|a|de|-)?\s*" + r"[\s'-]*".join(re.escape(w) for w in re.findall(r"\w+", city)) + r"\s*$"
    out = re.sub(pat, "", name, flags=re.I).strip(" ,-–")
    return out or name
