"""LLM-as-a-judge : un panel de modèles gratuits note l'app générée (app_plan.json + sources).

Chaque juge (Gemini, Llama sur Groq, Mistral, GPT-OSS sur Groq...) reçoit le même dossier :
les sources collectées et le plan de l'app. Il rend des notes sur 10 par critère, avec une courte
justification, une liste de faits suspects (absents des sources) et un verdict.
Les notes sont ensuite agrégées (moyenne, médiane, écart) et les désaccords signalés.
Un juge dont la clé manque est ignoré. Résultat : runs/<id>/judge.json.

  python judge.py <run_id> [--judges gemini,llama,mistral]
"""
from __future__ import annotations

import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, Literal

from pydantic import BaseModel, Field

from . import cache, config
from .ai import llm

Log = Callable[[str], None]

# ---------- Critères (ceux du jury du défi) ----------
CRITERIA: dict[str, str] = {
    "fidelite": "Fidélité aux sources : aucun fait inventé (prix, horaires, adresses, dates, noms, chiffres) ; "
                "tout fait précis doit se retrouver dans les sources.",
    "provenance": "Traçabilité : les contenus repris des sources ont une source_url, les textes rédigés par l'IA "
                  "sont bien marqués generated=true (et inversement).",
    "personnalisation": "Personnalisation : l'app est propre à CETTE entité (nom, lieu, activité, ton, couleurs), "
                        "pas un modèle générique interchangeable.",
    "pertinence_rubriques": "Pertinence des rubriques : les sections répondent aux besoins des publics cibles "
                            "du type d'activité, sans rubrique inutile ni manque évident.",
    "qualite_contenus": "Qualité des contenus : textes clairs, corrects, sans remplissage ni doublon ; "
                        "images pertinentes (pas de logos, badges ou visuels hors sujet).",
    "coherence_ux": "Cohérence et expérience : navigation logique, accueil engageant, identité visuelle "
                    "lisible et cohérente avec l'entité.",
}
DISAGREEMENT = 3  # écart (max - min) à partir duquel on signale un désaccord entre juges


class CriterionScore(BaseModel):
    criterion: str = Field(description="Clé du critère, ex. fidelite")
    score: int = Field(description="Note entière de 1 (très mauvais) à 10 (excellent)")
    justification: str = Field(description="Une ou deux phrases, factuelles, citant un exemple précis")


class Verdict(BaseModel):
    scores: list[CriterionScore]
    suspect_facts: list[str] = Field(default_factory=list,
                                     description="Faits du plan absents ou contredits par les sources (citer le texte)")
    strengths: list[str] = Field(default_factory=list, description="3 points forts au plus")
    weaknesses: list[str] = Field(default_factory=list, description="3 points faibles au plus")
    verdict: Literal["pret", "a_retoucher", "a_refaire"] = Field(
        description="pret = publiable tel quel ; a_retoucher = corrections mineures ; a_refaire = problèmes graves")
    summary: str = Field(description="Avis global en une phrase")


# ---------- Le panel ----------
# (id, libellé, fournisseur, modèle par défaut) ; tous gratuits (avec limites de débit)
PANEL_DEFAULT = [
    ("gemini", "Gemini", "gemini", lambda: config.JUDGE_GEMINI_MODEL),
    ("llama", "Llama 3.3 70B (Groq)", "groq", lambda: config.JUDGE_LLAMA_MODEL),
    ("mistral", "Mistral", "mistral", lambda: config.JUDGE_MISTRAL_MODEL),
    ("gptoss", "GPT-OSS 120B (Groq)", "groq", lambda: config.JUDGE_GPTOSS_MODEL),
]
KEYS = {"gemini": lambda: config.GOOGLE_API_KEY, "groq": lambda: config.GROQ_API_KEY,
        "mistral": lambda: config.MISTRAL_API_KEY}
BASES = {"groq": lambda: config.GROQ_BASE_URL, "mistral": lambda: config.MISTRAL_BASE_URL}
KEY_NAMES = {"gemini": "GOOGLE_API_KEY", "groq": "GROQ_API_KEY", "mistral": "MISTRAL_API_KEY"}


def panel(only: list[str] | None = None) -> list[dict]:
    """Juges configurés, avec leur disponibilité (clé présente ou non)."""
    wanted = only or [j.strip() for j in config.JUDGES.split(",") if j.strip()]
    out = []
    for jid, label, prov, mdl in PANEL_DEFAULT:
        if jid not in wanted:
            continue
        out.append({"id": jid, "label": label, "provider": prov, "model": mdl(),
                    "available": bool(KEYS[prov]()), "key": KEY_NAMES[prov]})
    return out


# ---------- Le dossier soumis aux juges ----------
SYSTEM = (
    "Tu es membre d'un jury exigeant et impartial qui évalue des applications mobiles générées automatiquement "
    "à partir de données trouvées en ligne. Tu compares le plan de l'app aux SOURCES fournies : tout fait précis "
    "absent des sources est suspect. Tu notes chaque critère de 1 à 10 (5 = moyen, 8 = très bon, 10 = parfait, rare). "
    "Tu justifies chaque note par un exemple concret tiré du plan. Tu réponds en français, en JSON uniquement."
)


def _cut(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def build_dossier(plan: dict, evidence: dict | None, budget: int | None = None) -> str:
    """Résumé compact sources + plan, tenu sous `budget` caractères (offre gratuite de Groq : ~12k jetons/min)."""
    budget = budget or config.JUDGE_MAX_CHARS
    p = plan
    lines = [f"# ENTITÉ\nNom saisi : {p['input'].get('name')} | ville : {p['input'].get('city') or '?'}",
             f"Description du client : {_cut(p['input'].get('description') or '', 400) or '(aucune)'}"]

    # plan de l'app (prioritaire : c'est l'objet évalué)
    prof, ident = p.get("profile", {}), p.get("identity", {})
    plan_lines = [
        "\n# PLAN DE L'APP GÉNÉRÉE",
        f"Nom de l'app : {p.get('app_name')} | accroche : {p.get('tagline')}",
        f"Catégorie : {prof.get('category')} | ton : {prof.get('tone')}",
        f"Résumé : {_cut(prof.get('summary', ''), 500)}",
        "Publics : " + "; ".join(f"{a.get('name')} ({', '.join(a.get('needs', [])[:4])})" for a in prof.get("audiences", [])),
        "Faits clés : " + "; ".join(prof.get("key_facts", [])[:10]),
        f"Identité ({ident.get('found_or_proposed')}) : principale {ident.get('primary')}, accent {ident.get('accent')}, "
        f"fond {ident.get('background')}, polices {ident.get('font_heading')}/{ident.get('font_body')}, "
        f"logo {'oui' if ident.get('logo_url') else 'non'}. {_cut(ident.get('rationale', ''), 200)}",
    ]
    for i, s in enumerate(p.get("sections", []), 1):
        plan_lines.append(f"\n## Rubrique {i} : {s.get('title')} [{s.get('type')}] ({len(s.get('items', []))} éléments)"
                          + (f" | pourquoi : {_cut(s.get('why', ''), 150)}" if s.get("why") else ""))
        for it in s.get("items", [])[:8]:
            tag = "IA" if it.get("generated") else "source"
            meta = " ".join(x for x in [
                f"date={it['date']}" if it.get("date") else "", f"prix={it['price']}" if it.get("price") else "",
                f"adresse={_cut(it['address'], 80)}" if it.get("address") else "",
                "image=oui" if it.get("image_url") else "", f"src={it['source_url']}" if it.get("source_url") else ""] if x)
            plan_lines.append(f"- [{tag}] {_cut(it.get('title', ''), 100)} {meta}\n  {_cut(it.get('body') or it.get('summary') or '', 350)}")
    if p.get("warnings"):
        plan_lines.append("Avertissements du générateur : " + "; ".join(p["warnings"]))
    plan_txt = "\n".join(plan_lines)
    if len(plan_txt) > budget * 0.6:
        plan_txt = plan_txt[: int(budget * 0.6)] + "\n…(plan tronqué)"

    # sources, dans la place restante
    src_lines = ["\n# SOURCES COLLECTÉES (seule vérité de référence)"]
    if evidence:
        if evidence.get("contact"):
            src_lines.append("Contact trouvé : " + "; ".join(f"{k}={v}" for k, v in evidence["contact"].items()))
        if evidence.get("socials"):
            src_lines.append("Réseaux trouvés : " + ", ".join(evidence["socials"].values()))
        room = budget - len("\n".join(lines)) - len(plan_txt) - 1500  # 1500 : la consigne
        srcs = [s for s in evidence.get("sources", []) if s.get("text") or s.get("title")]
        per = max(300, room // max(1, len(srcs[:15])))
        for s in srcs[:15]:
            chunk = f"- [{s.get('kind')}] {s.get('url') or ''} | {_cut(s.get('title', ''), 100)}\n  {_cut(s.get('text', ''), per)}"
            if room - len(chunk) < 0:
                break
            room -= len(chunk)
            src_lines.append(chunk)
    else:
        src_lines.append("(sources indisponibles : juger la fidélité avec prudence)")

    crit = "\n".join(f"- {k} : {v}" for k, v in CRITERIA.items())
    consigne = (f"# CONSIGNE\nNote chacun de ces critères (clé exacte dans `criterion`) :\n{crit}\n"
                "Liste dans suspect_facts les faits précis du plan introuvables dans les sources. Puis donne ton verdict.\n\n")
    # sources en dernier : si un service gratuit refuse une requête trop grosse, c'est la fin qu'on coupe
    return consigne + "\n".join(lines) + "\n" + plan_txt + "\n" + "\n".join(src_lines)


# ---------- Appel d'un juge ----------
def _ask(judge: dict, dossier: str) -> Verdict:
    prov, mdl = judge["provider"], judge["model"]
    if prov == "gemini":
        # Google conseille de laisser la température à 1 pour Gemini 3 (sinon risque de boucles)
        fb = [m.strip() for m in config.GEMINI_FALLBACK_MODEL.split(",") if m.strip()]
        return llm._structured_gemini(Verdict, SYSTEM, dossier, 6000, models=list(dict.fromkeys([mdl] + fb)),
                                      temperature=1.0 if "gemini-3" in mdl else 0.1)
    return llm._structured_openai(Verdict, SYSTEM, dossier, 2500, name=judge["id"],
                                  endpoint=(KEYS[prov](), BASES[prov](), mdl), temperature=0.1)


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
                "suspect_facts": v.suspect_facts[:10], "strengths": v.strengths[:3],
                "weaknesses": v.weaknesses[:3], "verdict": v.verdict, "summary": v.summary}
    except Exception as e:  # noqa: BLE001 - un juge en panne n'arrête pas le panel
        llm.log_error(f"juge {judge['id']}", repr(e))
        return {**judge, "ok": False, "seconds": round(time.time() - t0, 1), "error": str(e)[:300]}


# ---------- Agrégation ----------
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
    return {"overall": overall, "overall_100": round(overall * 10) if overall is not None else None,
            "verdict": verdict, "votes": votes, "criteria": criteria,
            "disagreements": [c for c, x in criteria.items() if x["disagreement"]],
            "suspect_facts": suspects[:15], "judges_ok": len(ok), "judges_total": len(results)}


# ---------- Point d'entrée ----------
def judge_run(rid: str, only: list[str] | None = None, log: Log = print) -> dict:
    plan = cache.load(rid, "app_plan")
    if plan is None:
        raise FileNotFoundError(f"runs/{rid}/app_plan.json introuvable")
    llm.ERROR_LOG.set(cache.run_dir(rid) / "llm_errors.log")
    judges = panel(only)
    ready = [j for j in judges if j["available"]]
    for j in judges:
        if not j["available"]:
            log(f"  ⏭ {j['label']} ignoré : {j['key']} manquante")
    if not ready:
        raise RuntimeError("Aucun juge disponible : ajoutez GOOGLE_API_KEY, GROQ_API_KEY ou MISTRAL_API_KEY dans .env")
    dossier = build_dossier(plan, cache.load(rid, "evidence"))
    log(f"⚖ {len(ready)} juge(s) évaluent l'app ({len(dossier)} caractères de dossier)…")

    def go(j: dict) -> dict:
        r = _one(j, dossier)
        log(f"  {'✓' if r['ok'] else '✕'} {j['label']} ({r['seconds']} s)"
            + (f" : {r['verdict']}" if r["ok"] else f" : {r['error'][:120]}"))
        return r

    with ThreadPoolExecutor(max_workers=len(ready)) as ex:  # juges en parallèle
        results = list(ex.map(go, ready))
    skipped = [{**j, "ok": False, "skipped": True, "error": f"{j['key']} manquante"} for j in judges if not j["available"]]
    out = {"run_id": rid, "created_at": datetime.now(timezone.utc).isoformat(),
           "criteria": CRITERIA, "aggregate": aggregate(results), "judges": results + skipped}
    cache.save(rid, "judge", out)
    a = out["aggregate"]
    if a["overall"] is not None:
        log(f"⚖ Note du panel : {a['overall']}/10, verdict {a['verdict']}"
            + (f", désaccords sur {', '.join(a['disagreements'])}" if a["disagreements"] else ""))
    return out
