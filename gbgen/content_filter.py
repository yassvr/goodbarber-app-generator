"""Filtre de contenu sensible : une app vitrine ne publie jamais de faits divers sur l'établissement
(décès, accidents, procès, faillite...). Appliqué au plan (étape 4) et juste avant la publication.
"""
from __future__ import annotations

import re
import unicodedata

# Racines de mots, sans accents, en minuscules (français + anglais)
SENSITIVE = [
    "deces", "decede", "mort", "meurt", "tue", "tuee", "accident", "drame", "tragedie", "tragique",
    "obseques", "funerai", "deuil", "condoleance", "on ne t'oubliera", "repose en paix",
    "proces", "tribunal", "condamn", "garde a vue", "interpell", "mis en examen", "plainte",
    "agression", "agresse", "bagarre", "rixe", "meurtre", "homicide", "cambriol", "braquage",
    "incendie", "intoxication", "fermeture administrative", "liquidation judiciaire", "redressement judiciaire",
    "faillite", "licenciement", "scandale", "victime", "blesse", "hospitalise",
    "death", "died", "dies", "killed", "fatal", "funeral", "lawsuit", "arrested", "robbery", "assault",
    "bankrupt", "scandal", "injured",
]
# mots courts : mot entier (« mort » oui, « mortadelle » non) ; mots longs : racine
_RX = re.compile(r"\b(" + "|".join(re.escape(w) + (r"s?\b" if len(w) <= 5 else "") for w in SENSITIVE) + r")")
SENSITIVE_URL = ["faits-divers", "faitsdivers", "fait-divers", "justice", "necrolog", "obituar", "crime", "police"]


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s) + " "


def sensitive_reason(title: str = "", text: str = "", url: str = "") -> str | None:
    """Renvoie le mot qui rend le contenu sensible, ou None s'il est publiable."""
    m = _RX.search(_plain(f"{title} {text}"))
    if m:
        return m.group(1)
    u = (url or "").lower()
    for w in SENSITIVE_URL:
        if w in u:
            return w
    return None


def item_reason(it) -> str | None:
    return sensitive_reason(it.title, f"{it.summary} {it.body}"[:3000], f"{it.source_url or ''} {it.link or ''}")


def clean_sections(sections, log=lambda *_: None):
    """Retire les éléments sensibles de chaque section (en place) et renvoie les avertissements."""
    warnings = []
    for s in sections:
        keep = []
        for it in s.items:
            r = item_reason(it)
            if not r and re.search(r"[\u0400-\u04FF\u0590-\u06FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]", it.title or ""):
                log(f"   · retiré de « {s.title} » (langue étrangère) : {it.title[:60]}")
                continue
            if not r and getattr(s.type, "value", s.type) in ("article", "events"):
                from .sources.search import DIRECTORY_HOSTS
                u = f"{it.source_url or ''} {it.link or ''}".lower()
                if any(h in u for h in DIRECTORY_HOSTS) or re.match(r"^(way|node|relation)\s+\d+", it.title or "", re.I):
                    log(f"   · retiré de « {s.title} » (avis / carte, pas de la presse) : {it.title[:60]}")
                    continue
            if r:
                warnings.append(f"Contenu sensible écarté ({r}) : {it.title[:80]}")
                log(f"   ⚠ écarté ({r}) : {it.title[:80]}")
            else:
                keep.append(it)
        s.items = keep
    return warnings
