"""LLM-as-a-judge : un panel de modèles gratuits contrôle l'app AVANT sa publication.

Étape du pipeline entre la construction du plan et GoodBarber :
  1. chaque juge (Gemini, Llama et GPT-OSS sur Groq, Mistral...) reçoit le même dossier : sources
     collectées + plan de l'app, chaque élément ayant un identifiant (S3.2 = rubrique 3, élément 2) ;
  2. il vérifie que les données concernent bien l'entité cherchée (pas un homonyme) et sont bien mises
     en forme, note l'app sur les critères du jury, et propose des corrections : éléments à retirer,
     remplacements de texte (mise en forme), problème bloquant ;
  3. les corrections soutenues par la majorité des juges sont appliquées au plan, puis le panel renote ;
  4. si la majorité signale un problème bloquant, on demande à l'utilisateur avant de publier.
Un juge dont la clé manque est ignoré. Rapport : runs/<id>/judge.json.

  python judge.py <run_id> [--judges gemini,llama,mistral]   (évaluation seule, sans corriger)
"""
from __future__ import annotations

import math
import re
import threading
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from . import cache, config, design_rules
from .ai import llm

Log = Callable[[str], None]
Ask = Callable[[str, list[str]], Optional[str]]

# ---------- Critères (ceux du jury du défi) ----------
CRITERIA: dict[str, str] = {
    "bonne_entite": "Bonne entité : les sources et les contenus parlent bien de l'entité demandée (même nom, même lieu, "
                    "même activité), pas d'un homonyme ni d'un sujet voisin.",
    "fidelite": "Fidélité aux sources : aucun fait inventé (prix, horaires, adresses, dates, noms, chiffres) ; "
                "tout fait précis doit se retrouver dans les sources.",
    "provenance": "Traçabilité : les contenus repris des sources ont une source_url, les textes rédigés par l'IA "
                  "sont bien marqués [IA] (et inversement).",
    "mise_en_forme": "Mise en forme : titres propres (pas de menu, de « Lire la suite », de texte coupé, de majuscules "
                     "criardes), textes lisibles, sans balises ni code, sans doublons.",
    "personnalisation": "Personnalisation : l'app est propre à CETTE entité (nom, lieu, activité, ton, couleurs), "
                        "pas un modèle générique interchangeable.",
    "pertinence_rubriques": "Pertinence des rubriques : les sections répondent aux besoins des publics cibles "
                            "du type d'activité, sans rubrique inutile ni manque évident.",
    "regles_design": "Règles de design : palette courte (marque + accent + neutres) sur fond clair, contrastes lisibles "
                     "(4,5:1), titres et textes courts, paragraphes de 3 phrases au plus, une rubrique par rôle, "
                     "4 à 8 rubriques, galerie fournie, un seul appel à l'action par page (voir RÈGLES DE DESIGN).",
    "coherence_ux": "Cohérence et expérience : navigation logique, accueil engageant, identité visuelle "
                    "lisible et cohérente avec l'entité, images pertinentes.",
}
DISAGREEMENT = 3  # écart (max - min) à partir duquel on signale un désaccord entre juges


class CriterionScore(BaseModel):
    criterion: str = Field(description="Clé du critère, ex. fidelite")
    score: int = Field(description="Note entière de 1 (très mauvais) à 10 (excellent)")
    justification: str = Field(description="Une ou deux phrases, factuelles, citant un exemple précis")


class Removal(BaseModel):
    target: str = Field(description="Identifiant de l'élément (ex. S3.2) ou de la rubrique entière (ex. S5)")
    reason: str = Field(description="Pourquoi : homonyme, hors sujet, doublon, vide, fait inventé...")


class Fix(BaseModel):
    target: str = Field(description="Identifiant de l'élément, ex. S3.2")
    field: Literal["title", "summary", "body", "price", "date", "address"]
    find: str = Field(description="Texte exact à remplacer, copié tel quel depuis le dossier")
    replace: str = Field(description="Nouveau texte : mise en forme corrigée, ou valeur exacte des SOURCES "
                                     "si le plan contient un fait faux (prix, date, adresse). Jamais de fait inventé.")
    reason: str = ""


class Verdict(BaseModel):
    scores: list[CriterionScore]
    remove: list[Removal] = Field(default_factory=list, description="Éléments ou rubriques à retirer avant publication")
    fixes: list[Fix] = Field(default_factory=list, description="Corrections de faits faux et de mise en forme (10 au plus)")
    suspect_facts: list[str] = Field(default_factory=list,
                                     description="Faits du plan absents ou contredits par les sources (citer le texte)")
    blocking: bool = Field(default=False, description="true seulement si l'app ne doit PAS être publiée "
                           "(mauvaise entité, contenu majoritairement faux ou vide)")
    blocking_reason: str = ""
    strengths: list[str] = Field(default_factory=list, description="3 points forts au plus")
    weaknesses: list[str] = Field(default_factory=list, description="3 points faibles au plus")
    verdict: Literal["pret", "a_retoucher", "a_refaire"] = Field(
        description="pret = publiable tel quel ; a_retoucher = corrections mineures ; a_refaire = problèmes graves")
    summary: str = Field(description="Avis global en une phrase")


# ---------- Le panel ----------
# (id, libellé, fournisseur, modèle par défaut) ; tous gratuits (avec limites de débit)
PANEL_DEFAULT = [
    ("claude", "Claude", "anthropic", lambda: config.JUDGE_CLAUDE_MODEL),
    ("gemini", "Gemini", "gemini", lambda: config.JUDGE_GEMINI_MODEL),
    ("llama", "Modèle ouvert (Groq)", "groq", lambda: config.JUDGE_LLAMA_MODEL),
    ("mistral", "Mistral", "mistral", lambda: config.JUDGE_MISTRAL_MODEL),
    ("gptoss", "GPT-OSS (Groq)", "groq", lambda: config.JUDGE_GPTOSS_MODEL),
    ("openrouter", "OpenRouter", "openrouter",
     lambda: config.JUDGE_OPENROUTER_MODEL or ((llm.openrouter_models() or ["openrouter/free"])[0]
                                               if config.OPENROUTER_API_KEY else "openrouter/free")),
]
KEYS = {"openrouter": lambda: config.OPENROUTER_API_KEY, "anthropic": lambda: config.ANTHROPIC_API_KEY, "gemini": lambda: config.GOOGLE_API_KEY, "groq": lambda: config.GROQ_API_KEY,
        "mistral": lambda: config.MISTRAL_API_KEY}
BASES = {"openrouter": lambda: config.OPENROUTER_BASE_URL, "groq": lambda: config.GROQ_BASE_URL, "mistral": lambda: config.MISTRAL_BASE_URL}
KEY_NAMES = {"openrouter": "OPENROUTER_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "gemini": "GOOGLE_API_KEY", "groq": "GROQ_API_KEY", "mistral": "MISTRAL_API_KEY"}


_GROQ_IDS: list[str] | None = None
_GROQ_LOCK = threading.Lock()


def _groq_models() -> list[str]:
    """Modèles actuellement servis par Groq (GET /models), mis en cache ; [] si la liste est inaccessible."""
    global _GROQ_IDS
    with _GROQ_LOCK:
        if _GROQ_IDS is None:
            try:
                import httpx
                r = httpx.get(f"{config.GROQ_BASE_URL}/models", timeout=10,
                              headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"})
                r.raise_for_status()
                _GROQ_IDS = [m["id"] for m in r.json().get("data", []) if m.get("active", True)]
            except Exception as e:  # noqa: BLE001
                llm.log_error("groq liste des modèles", repr(e))
                _GROQ_IDS = []
        return _GROQ_IDS


# Second juge Groq (id « llama » pour compatibilité) : le meilleur modèle de discussion ouvert que la clé
# peut utiliser, hors GPT-OSS (déjà juge). Groq change souvent son catalogue : on lit GET /models.
NOT_CHAT = re.compile(r"guard|whisper|tts|orpheus|playai|distil|safeguard|compound", re.I)
OPEN_PREFER = ("qwen", "llama-4-maverick", "70b", "llama-4-scout", "kimi", "deepseek", "llama", "mistral", "gemma")
GROQ_FALLBACKS = {
    "llama": ["qwen/qwen3.8-27b", "meta-llama/llama-4-maverick-17b-128e-instruct", "llama-3.3-70b-versatile"],
    "gptoss": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
}


def _family(jid: str, ids: list[str]) -> list[str]:
    """Modèles de discussion servis par Groq pour ce juge, du préféré au moins bon."""
    chat = [i for i in ids if not NOT_CHAT.search(i)]
    if jid == "gptoss":
        return sorted([i for i in chat if "gpt-oss" in i], key=lambda i: "120b" not in i)
    fam = [i for i in chat if "gpt-oss" not in i]
    rank = lambda i: next((k for k, p in enumerate(OPEN_PREFER) if p in i.lower()), len(OPEN_PREFER))  # noqa: E731
    return sorted(fam, key=rank)


def _groq_candidates(jid: str, first: str) -> list[str]:
    """Modèle choisi, puis les autres modèles servis par Groq, puis les secours connus."""
    ids = _groq_models()
    fam = _family(jid, ids)
    rest = [m for m in GROQ_FALLBACKS.get(jid, []) if not ids or m in ids]
    return list(dict.fromkeys(([first] if not ids or first in ids else []) + fam + rest)) or [first]


def _resolve_model(jid: str, prov: str, mdl: str) -> str:
    """Si le modèle configuré n'est pas servi par Groq pour cette clé, on prend le meilleur disponible."""
    if prov != "groq" or not config.GROQ_API_KEY:
        return mdl
    ids = _groq_models()
    if not ids or mdl in ids:
        return mdl
    fam = _family(jid, ids)
    return fam[0] if fam else mdl


def pretty_model(model: str, prov: str) -> str:
    """« qwen/qwen3.8-27b » -> « Qwen3.8 27B (Groq) »."""
    name = model.split("/")[-1]
    name = re.sub(r"-(instruct|versatile|instant|preview)$", "", name)
    words = [w.upper() if re.fullmatch(r"\d+(\.\d+)?[bm]|\d+e", w, re.I) else w for w in name.split("-")]
    name = " ".join(words)
    name = name[:1].upper() + name[1:]
    name = name.replace("Gpt oss", "GPT-OSS").replace("GPT OSS", "GPT-OSS")
    name = name.replace(":free", "")
    return f"{name} ({ {'groq': 'Groq', 'openrouter': 'OpenRouter'}.get(prov, prov.title()) })"


def panel(only: list[str] | None = None) -> list[dict]:
    """Juges configurés, avec leur disponibilité (clé présente ou non)."""
    wanted = only or [j.strip() for j in config.JUDGES.split(",") if j.strip()]
    out = []
    for jid, label, prov, mdl in PANEL_DEFAULT:
        if jid not in wanted:
            continue
        ok = bool(KEYS[prov]())
        model = _resolve_model(jid, prov, mdl()) if ok else mdl()
        if prov in ("groq", "openrouter") and ok:
            label = pretty_model(model, prov)  # le vrai modèle utilisé (Qwen, Llama...)
        out.append({"id": jid, "label": label, "provider": prov, "model": model, "available": ok, "key": KEY_NAMES[prov]})
    return out


def available() -> bool:
    return any(j["available"] for j in panel())


# ---------- Le dossier soumis aux juges ----------
SYSTEM = (
    "Tu es membre d'un jury exigeant et impartial qui contrôle, AVANT publication, une application mobile générée "
    "automatiquement à partir de données trouvées en ligne. Tu compares le plan de l'app aux SOURCES fournies : "
    "tout fait précis absent des sources est suspect, tout contenu sur un homonyme ou un autre lieu est à retirer. "
    "Tu notes chaque critère de 1 à 10 (5 = moyen, 8 = très bon, 10 = parfait, rare) et tu justifies par un exemple. "
    "Tes corrections de mise en forme ne changent jamais le sens et n'ajoutent aucun fait. "
    "Tu réponds en français, en JSON uniquement."
)


def _cut(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def build_dossier(plan: dict, evidence: dict | None, budget: int | None = None) -> str:
    """Résumé compact consigne + plan + sources, tenu sous `budget` caractères (offre gratuite de Groq)."""
    budget = budget or config.JUDGE_MAX_CHARS
    p = plan
    crit = "\n".join(f"- {k} : {v}" for k, v in CRITERIA.items())
    consigne = (f"# CONSIGNE\nNote chacun de ces critères (clé exacte dans `criterion`) :\n{crit}\n"
                "Puis, pour préparer la publication :\n"
                "- remove : les éléments (S3.2) ou rubriques (S5) qui parlent d'un homonyme, d'un autre lieu, "
                "sont hors sujet, vides ou en double. Jamais l'accueil (S1).\n"
                "- fixes : 10 corrections au plus. D'abord les FAITS FAUX : un prix, une date ou une adresse du plan "
                "qui diffère des sources est remplacé par la valeur exacte des sources (champ price, date, address, "
                "title, summary ou body). Puis la mise en forme. `find` doit être copié EXACTEMENT depuis le dossier.\n"
                "- suspect_facts : faits précis du plan introuvables dans les sources.\n"
                "- blocking : true seulement si l'app entière est fausse (mauvaise entité, contenu inutilisable).\n"
                "Les fixes de mise en forme suivent les RÈGLES DE DESIGN (titres courts, pas de pavé, pas de doublon).\n"
                + design_rules.rules("couleurs", "textes", "structure") + "\n")
    head = [f"# ENTITÉ CHERCHÉE\nNom saisi : {p['input'].get('name')} | ville : {p['input'].get('city') or '?'}",
            f"Description du client : {_cut(p['input'].get('description') or '', 400) or '(aucune)'}"]

    prof, ident = p.get("profile", {}), p.get("identity", {})
    plan_lines = [
        "\n# PLAN DE L'APP (à contrôler)",
        f"Nom de l'app : {p.get('app_name')} | accroche : {p.get('tagline')}",
        f"Catégorie : {prof.get('category')} | ton : {prof.get('tone')}",
        f"Résumé : {_cut(prof.get('summary', ''), 500)}",
        "Publics : " + "; ".join(f"{a.get('name')} ({', '.join(a.get('needs', [])[:4])})" for a in prof.get("audiences", [])),
        "Faits clés : " + "; ".join(prof.get("key_facts", [])[:10]),
        f"Identité ({ident.get('found_or_proposed')}) : principale {ident.get('primary')}, accent {ident.get('accent')}, "
        f"fond {ident.get('background')}, polices {ident.get('font_heading')}/{ident.get('font_body')}, "
        f"logo {'oui' if ident.get('logo_url') else 'non'}.",
    ]
    small = budget < 15000  # Groq gratuit : dossier compact
    nbody, nsum = (180, 120) if small else (400, 200)
    for i, s in enumerate(p.get("sections", []), 1):
        plan_lines.append(f"\n## S{i} : {s.get('title')} [{s.get('type')}] ({len(s.get('items', []))} éléments)"
                          + (f" | pourquoi : {_cut(s.get('why', ''), 150)}" if s.get("why") else ""))
        for k, it in enumerate(s.get("items", [])[:10], 1):
            tag = "IA" if it.get("generated") else "source"
            meta = " ".join(x for x in [
                f"date={it['date']}" if it.get("date") else "", f"prix={it['price']}" if it.get("price") else "",
                f"adresse={_cut(it['address'], 80)}" if it.get("address") else "",
                f"image={_cut(it['image_url'], 90)}" if it.get("image_url") else "",
                f"src={it['source_url']}" if it.get("source_url") else ""] if x)
            line = f"- S{i}.{k} [{tag}] titre: {_cut(it.get('title', ''), 120)} | {meta}"
            if it.get("summary"):
                line += f"\n  résumé: {_cut(it['summary'], nsum)}"
            if it.get("body"):
                line += f"\n  texte: {_cut(it['body'], nbody)}"
            plan_lines.append(line)
    if p.get("warnings"):
        plan_lines.append("Avertissements du générateur : " + "; ".join(p["warnings"]))
    try:  # mesures automatiques des règles de design (contrastes, écarts restants)
        from .models import AppPlan
        plan_lines.append("Contrôle automatique des règles de design : " + design_rules.audit_text(AppPlan.model_validate(p)))
    except Exception:  # noqa: BLE001 - plan partiel (tests) : pas de mesure
        pass
    plan_txt = "\n".join(plan_lines)
    # le plan a au plus 55 % de la place : les sources (au moins 30 %) ne sont jamais vidées
    fixed = len(consigne) + len("\n".join(head)) + 300
    plan_room = max(2000, int((budget - fixed) * 0.6))
    if len(plan_txt) > plan_room:
        plan_txt = plan_txt[:plan_room] + "\n…(plan tronqué)"

    # sources en dernier, entre repères : si un service gratuit refuse une requête trop grosse,
    # llm.fit_prompt raccourcit chaque source (titre, adresse et début gardés) sans toucher au plan
    src_lines = [llm.SRC_START.strip() + " collectées (seule vérité de référence)"]
    if evidence:
        if evidence.get("contact"):
            src_lines.append("Contact trouvé : " + "; ".join(f"{k}={v}" for k, v in evidence["contact"].items()))
        if evidence.get("socials"):
            src_lines.append("Réseaux trouvés : " + ", ".join(evidence["socials"].values()))
        srcs = [s for s in evidence.get("sources", []) if s.get("text") or s.get("title")][:12]
        room = max(1500, budget - fixed - len(plan_txt) - sum(len(x) for x in src_lines))
        per = max(150, room // max(1, len(srcs)) - 140)  # 140 : kind, adresse et titre
        for s in srcs:
            src_lines.append(f"## [{s.get('kind')}] {s.get('url') or ''} | {_cut(s.get('title', ''), 90)}\n"
                             f"{_cut(s.get('text', ''), per)}")
    if len(src_lines) <= 1 + bool(evidence and evidence.get("contact")) + bool(evidence and evidence.get("socials")):
        src_lines.append("(aucune source fournie : juger la fidélité avec prudence, sans pénaliser l'absence de dossier)")
    src_lines.append(llm.SRC_END.strip())
    return consigne + "\n".join(head) + "\n" + plan_txt + "\n\n" + "\n".join(src_lines)


# ---------- Appel d'un juge ----------
def _ask(judge: dict, dossier: str) -> Verdict:
    prov, mdl = judge["provider"], judge["model"]
    if prov == "anthropic":  # effort bas : un avis structuré, pas une longue réflexion
        return llm._structured_anthropic(Verdict, SYSTEM, dossier, 3500, "verdict", mdl=mdl, effort="low")
    if prov == "gemini":
        # Google conseille de laisser la température à 1 pour Gemini 3 (sinon risque de boucles)
        fb = [m.strip() for m in config.GEMINI_FALLBACK_MODEL.split(",") if m.strip()]
        return llm._structured_gemini(Verdict, SYSTEM, dossier, 8000, models=list(dict.fromkeys([mdl] + fb)),
                                      temperature=1.0 if "gemini-3" in mdl else 0.1)
    models = _groq_candidates(judge["id"], mdl) if prov == "groq" else \
        list(dict.fromkeys([mdl] + llm.openrouter_models())) if prov == "openrouter" else [mdl]
    last: Exception | None = None
    for m in models[:5]:
        try:
            out = llm._structured_openai(Verdict, SYSTEM, dossier, 3500, name=judge["id"],
                                         endpoint=(KEYS[prov](), BASES[prov](), m), temperature=0.1)
            if m != judge["model"]:  # modèle réellement utilisé, affiché dans le rapport
                judge["model"], judge["label"] = m, pretty_model(m, prov)
            return out
        except Exception as e:  # noqa: BLE001
            last = e
            # modèle retiré ; sur OpenRouter, un modèle gratuit saturé (429) passe aussi au suivant
            if not re.search(r"HTTP 404|model_not_found|does not exist|decommissioned|HTTP 400.*model"
                             + (r"|429|quota|50\d" if prov == "openrouter" else ""), str(e), re.I):
                raise
            llm.log_error(f"juge {judge['id']}", f"modèle {m} indisponible, essai du suivant")
    raise last or RuntimeError("aucun modèle")


def _norm_target(t: str) -> str:
    m = re.search(r"S\s*(\d+)(?:\s*[.\-]\s*(\d+))?", t or "", re.I)
    return (f"S{m.group(1)}" + (f".{m.group(2)}" if m.group(2) else "")) if m else ""


def short_error(e: Exception | str, judge: dict | None = None) -> str:
    """Message court et lisible pour l'interface (le détail complet est dans llm_errors.log)."""
    t = str(e)
    m = re.search(r"HTTP (\d{3})", t)
    code = int(m.group(1)) if m else None
    if code == 402 or "subscription" in t.lower() or "no_api_budget" in t:
        return "compte sans offre gratuite active (choisir l'offre Experiment sur console.mistral.ai)" \
            if judge and judge.get("provider") == "mistral" else "abonnement requis"
    if code == 404 or "model_not_found" in t or "does not exist" in t:
        return f"modèle {judge['model'] if judge else ''} introuvable chez le fournisseur".replace("  ", " ")
    if code in (401, 403):
        return "clé refusée (vérifier la clé dans .env)"
    if code == 429 or re.search(r"quota|rate.?limit", t, re.I):
        return "quota gratuit atteint, réessayer dans une minute"
    if code in (500, 502, 503, 504) or "indisponible" in t:
        return "service surchargé ou indisponible"
    if "réponse vide" in t or "invalide" in t:
        return "réponse vide ou JSON invalide"
    return t[:120]


def _one(judge: dict, dossier: str) -> dict:
    t0 = time.time()
    try:
        v = _ask(judge, dossier)
        scores = {}
        for s in v.scores:  # clés normalisées, notes bornées à 1..10
            k = s.criterion.strip().lower().replace("é", "e").replace(" ", "_")
            k = next((c for c in CRITERIA if c == k or c.startswith(k[:6])), None)
            if k and k not in scores:
                scores[k] = {"score": max(1, min(10, int(s.score))), "justification": s.justification}
        return {**judge, "ok": True, "seconds": round(time.time() - t0, 1), "scores": scores,
                "remove": [{"target": _norm_target(r.target), "reason": r.reason} for r in v.remove if _norm_target(r.target)],
                "fixes": [{**f.model_dump(), "target": _norm_target(f.target)} for f in v.fixes[:10] if _norm_target(f.target)],
                "suspect_facts": v.suspect_facts[:10], "blocking": v.blocking, "blocking_reason": v.blocking_reason,
                "strengths": v.strengths[:3], "weaknesses": v.weaknesses[:3], "verdict": v.verdict, "summary": v.summary}
    except Exception as e:  # noqa: BLE001 - un juge en panne n'arrête pas le panel
        llm.log_error(f"juge {judge['id']}", repr(e))
        return {**judge, "ok": False, "seconds": round(time.time() - t0, 1), "error": short_error(e, judge),
                "error_detail": str(e)[:300]}


# ---------- Agrégation ----------
def majority(n: int) -> int:
    """Nombre de juges qu'il faut pour appliquer une décision : plus de la moitié (1 sur 1, 2 sur 2 ou 3, 3 sur 4)."""
    return max(1, math.floor(n / 2) + 1)


def aggregate(results: list[dict]) -> dict:
    ok = [r for r in results if r.get("ok")]
    criteria = {}
    for c, desc in CRITERIA.items():
        vals = {r["id"]: r["scores"][c]["score"] for r in ok if c in r["scores"]}
        if not vals:
            continue
        v = list(vals.values())
        spread = max(v) - min(v)
        criteria[c] = {"description": desc, "mean": round(statistics.mean(v), 1), "median": statistics.median(v),
                       "min": min(v), "max": max(v), "spread": spread, "by_judge": vals,
                       "disagreement": len(v) > 1 and spread >= DISAGREEMENT}
    votes: dict[str, int] = {}
    for r in ok:
        votes[r["verdict"]] = votes.get(r["verdict"], 0) + 1
    # vote majoritaire ; égalité => le verdict le plus sévère (prudence)
    order = ["a_refaire", "a_retoucher", "pret"]
    verdict = max(votes, key=lambda k: (votes[k], -order.index(k))) if votes else None
    overall = round(statistics.mean(c["mean"] for c in criteria.values()), 1) if criteria else None
    # faits suspects relevés par plusieurs juges en tête
    facts: dict[str, dict] = {}
    for r in ok:
        for f in r.get("suspect_facts", []):
            key = " ".join(f.lower().split())[:80]
            facts.setdefault(key, {"fact": f, "judges": set()})["judges"].add(r["id"])
    suspects = sorted(({"fact": v["fact"], "judges": sorted(v["judges"])} for v in facts.values()),
                      key=lambda x: -len(x["judges"]))
    blockers = [r for r in ok if r.get("blocking")]
    return {"overall": overall, "overall_100": round(overall * 10) if overall is not None else None,
            "verdict": verdict, "votes": votes, "criteria": criteria,
            "disagreements": [c for c, x in criteria.items() if x["disagreement"]],
            "suspect_facts": suspects[:15], "judges_ok": len(ok), "judges_total": len(results),
            "blocking": bool(ok) and len(blockers) >= majority(len(ok)),
            "blocking_reasons": [f"{r['label']} : {r.get('blocking_reason') or r.get('summary', '')}" for r in blockers]}


# ---------- Corrections ----------
NUM = re.compile(r"\d+(?:[.,]\d+)?")


def _nums(s: str) -> set[str]:
    return {n.replace(",", ".") for n in NUM.findall(s or "")}


def source_numbers(evidence: dict | None) -> set[str]:
    """Tous les nombres présents dans les sources (prix, dates, numéros...) : seule origine permise d'un chiffre corrigé."""
    if not evidence:
        return set()
    txt = " ".join(f"{s.get('title', '')} {s.get('text', '')}" for s in evidence.get("sources", []))
    txt += " " + " ".join(str(v) for v in (evidence.get("contact") or {}).values())
    return _nums(txt)


def apply_corrections(plan: dict, results: list[dict], log: Log = print, evidence: dict | None = None) -> list[dict]:
    """Applique au plan (dict modifié sur place) les retraits voulus par la majorité, les faits corrigés d'après
    les sources et les corrections de mise en forme. Renvoie la liste des changements appliqués (rapport)."""
    ok = [r for r in results if r.get("ok")]
    need = majority(len(ok))
    sections = plan.get("sections", [])
    applied: list[dict] = []

    # 1. retraits : il faut la majorité des juges sur la même cible
    votes: dict[str, dict] = {}
    for r in ok:
        for rm in r.get("remove", []):
            v = votes.setdefault(rm["target"], {"judges": set(), "reasons": []})
            if r["id"] not in v["judges"]:
                v["judges"].add(r["id"])
                v["reasons"].append(rm["reason"])
    drop_sections, drop_items = set(), set()
    for t, v in votes.items():
        if len(v["judges"]) < need:
            continue
        m = re.match(r"S(\d+)(?:\.(\d+))?$", t)
        si = int(m.group(1)) - 1
        if not (0 <= si < len(sections)) or sections[si].get("type") == "home":
            continue  # jamais l'accueil
        if m.group(2):
            ii = int(m.group(2)) - 1
            if 0 <= ii < len(sections[si].get("items", [])):
                drop_items.add((si, ii))
                applied.append({"action": "retrait", "target": t, "title": sections[si]["items"][ii].get("title", ""),
                                "judges": sorted(v["judges"]), "reason": v["reasons"][0]})
        else:
            drop_sections.add(si)
            applied.append({"action": "retrait rubrique", "target": t, "title": sections[si].get("title", ""),
                            "judges": sorted(v["judges"]), "reason": v["reasons"][0]})

    # 2. faits faux et mise en forme : remplacement exact. Un chiffre nouveau n'est accepté que s'il figure
    # dans les sources (correction d'un prix faux) ; sinon c'est un fait inventé : refusé.
    # Une seule correction par champ, celle du premier juge du panel qui en propose une valable.
    known = source_numbers(evidence)
    done: set[tuple] = set()
    for r in ok:
        for f in r.get("fixes", []):
            m = re.match(r"S(\d+)\.(\d+)$", f["target"])
            if not m:
                continue
            si, ii = int(m.group(1)) - 1, int(m.group(2)) - 1
            if not (0 <= si < len(sections)) or not (0 <= ii < len(sections[si].get("items", []))):
                continue
            key = (si, ii, f["field"])
            item = sections[si]["items"][ii]
            old, find, new = item.get(f["field"]) or "", f["find"], (f["replace"] or "").strip()
            if key in done or (si, ii) in drop_items or si in drop_sections or not find or find not in old:
                continue
            if not new and f["field"] == "title":
                continue
            added = _nums(new) - _nums(find)
            if added - known:
                continue  # chiffre absent des sources = fait inventé : refusé
            item[f["field"]] = old.replace(find, new, 1)
            done.add(key)
            applied.append({"action": "fait corrigé" if added else "mise en forme", "target": f["target"], "field": f["field"],
                            "before": _cut(find, 160), "after": _cut(new, 160), "judges": [r["id"]],
                            "reason": f.get("reason", "")})

    for si, s in enumerate(sections):
        s["items"] = [it for ii, it in enumerate(s.get("items", [])) if (si, ii) not in drop_items]
    plan["sections"] = [s for si, s in enumerate(sections) if si not in drop_sections]
    for a in applied:
        log(f"  ✎ {a['action']} {a['target']} « {_cut(a.get('title') or a.get('before', ''), 60)} »"
            + (f" → « {_cut(a['after'], 60)} »" if a.get("after") else f" ({_cut(a['reason'], 80)})"))
    return applied


# ---------- Panel ----------
def evaluate(plan: dict, evidence: dict | None, only: list[str] | None = None, log: Log = print) -> tuple[list[dict], dict]:
    """Fait passer le plan devant tous les juges disponibles (en parallèle). Renvoie (résultats, agrégat)."""
    judges = panel(only)
    ready = [j for j in judges if j["available"]]
    if not ready:
        raise RuntimeError("Aucun juge disponible : ajoutez GOOGLE_API_KEY, GROQ_API_KEY ou MISTRAL_API_KEY dans .env")
    def dossier_for(j: dict) -> str:
        """Dossier à la taille du juge : compact pour Groq gratuit (limite de jetons par minute)."""
        budget = config.JUDGE_MAX_CHARS
        if j["provider"] == "groq":
            budget = min(budget, llm.prompt_chars(Verdict, SYSTEM, j["model"], 3500))
        return build_dossier(plan, evidence, budget)

    def go(j: dict) -> dict:
        r = _one(j, dossier_for(j))
        log(f"  {'✓' if r['ok'] else '✕'} {j['label']} ({r['seconds']} s)"
            + (f" : {r['verdict']}" if r["ok"] else f" : {r['error']}"))
        return r

    # juges en parallèle, chacun limité à JUDGE_TIMEOUT secondes : un juge qui traîne (503 en boucle...)
    # est compté en échec et on n'attend pas son thread
    ex = ThreadPoolExecutor(max_workers=len(ready))
    futs = {ex.submit(go, j): j for j in ready}
    done, _ = wait(futs, timeout=config.JUDGE_TIMEOUT)
    ex.shutdown(wait=False, cancel_futures=True)
    results = []
    for f, j in futs.items():
        if f in done:
            results.append(f.result())
        else:
            log(f"  ✕ {j['label']} : pas de réponse en {config.JUDGE_TIMEOUT} s, ignoré")
            results.append({**j, "ok": False, "seconds": config.JUDGE_TIMEOUT,
                            "error": f"pas de réponse en {config.JUDGE_TIMEOUT} s"})
    skipped = [{**j, "ok": False, "skipped": True, "error": f"{j['key']} manquante"} for j in judges if not j["available"]]
    return results + skipped, aggregate(results)


def _summary_line(ag: dict) -> str:
    return (f"{ag['overall']}/10, verdict {ag['verdict']}"
            + (f", désaccords sur {', '.join(ag['disagreements'])}" if ag["disagreements"] else ""))


def gate(rid: str, plan: dict, evidence: dict | None, log: Log = print, ask: Optional[Ask] = None) -> tuple[dict, bool]:
    """Contrôle avant publication : juge, corrige le plan, renote, et dit si l'on peut publier.
    Renvoie (plan corrigé, publication autorisée)."""
    judges = panel()
    for j in judges:
        if not j["available"]:
            log(f"  ⏭ {j['label']} ignoré : {j['key']} manquante")
    log(f"  ⚖ {sum(j['available'] for j in judges)} juge(s) relisent les données et l'app…")
    results, ag = evaluate(plan, evidence, log=log)
    report = {"run_id": rid, "created_at": datetime.now(timezone.utc).isoformat(), "mode": "gate",
              "criteria": CRITERIA, "before": ag, "judges_before": results, "corrections": [],
              "aggregate": ag, "judges": results, "rejudged": False, "publish": True, "decision": ""}
    if not ag["judges_ok"]:
        log("  ⚠ Aucun juge n'a répondu : on continue sans contrôle (voir runs/<id>/llm_errors.log)")
        report["decision"] = "aucun juge n'a répondu"
        cache.save(rid, "judge", report)
        return plan, True
    log(f"  ⚖ Note avant corrections : {_summary_line(ag)}")

    applied = apply_corrections(plan, results, log=log, evidence=evidence)
    report["corrections"] = applied
    if applied:
        log(f"  ✎ {len(applied)} correction(s) appliquée(s) au plan")
        if config.JUDGE_REJUDGE:
            log("  ⚖ Nouvelle lecture après corrections…")
            results2, ag2 = evaluate(plan, evidence, log=log)
            if ag2["judges_ok"]:
                report.update(aggregate=ag2, judges=results2, rejudged=True)
                log(f"  ⚖ Note après corrections : {_summary_line(ag2)}")
    else:
        log("  ✓ Aucune correction nécessaire")

    final = report["aggregate"]
    publish = True
    if final["blocking"]:
        reasons = " ; ".join(final["blocking_reasons"])[:400]
        log(f"  ⛔ Problème bloquant selon les juges : {reasons}")
        ans = ask(f"Les juges IA déconseillent de publier : {reasons}. Que faire ?",
                  ["Publier quand même", "Ne pas publier"]) if ask else None
        publish = bool(ans) and ans.strip().lower().startswith("publier")
        report["decision"] = "publié malgré l'avis des juges" if publish else "publication annulée (avis des juges)"
    else:
        report["decision"] = "publication autorisée"
    report["publish"] = publish
    cache.save(rid, "judge", report)
    return plan, publish


def judge_run(rid: str, only: list[str] | None = None, log: Log = print) -> dict:
    """Évaluation seule d'un run déjà fait (CLI, bouton « Relancer l'évaluation ») : ne corrige rien."""
    plan = cache.load(rid, "app_plan")
    if plan is None:
        raise FileNotFoundError(f"runs/{rid}/app_plan.json introuvable")
    llm.ERROR_LOG.set(cache.run_dir(rid) / "llm_errors.log")
    for j in panel(only):
        if not j["available"]:
            log(f"  ⏭ {j['label']} ignoré : {j['key']} manquante")
    log("⚖ Les juges évaluent l'app…")
    results, ag = evaluate(plan, cache.load(rid, "evidence"), only, log=log)
    prev = cache.load(rid, "judge") or {}
    out = {**prev, "run_id": rid, "created_at": datetime.now(timezone.utc).isoformat(), "criteria": CRITERIA,
           "aggregate": ag, "judges": results, "mode": prev.get("mode", "manual")}
    out.setdefault("corrections", [])
    cache.save(rid, "judge", out)
    if ag["overall"] is not None:
        log(f"⚖ Note du panel : {_summary_line(ag)}")
    return out
