"""Orchestrateur : entrée -> données -> analyse -> identité -> sections -> GoodBarber.

Chaque étape est mise en cache dans runs/<run_id>/<stage>.json. `log` reçoit des lignes
de progression lisibles (diffusées en direct à l'interface).
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from . import cache
from .content_filter import clean_sections
from .ai import Analysis, analyze, design_sections
from .goodbarber import get_adapter
from .identity import build_identity
from .models import AppPlan, BusinessInput, Evidence, Section, SourceKind, VisualIdentity
from .preview import render_preview

Log = Callable[[str], None]


Ask = Callable[[str, list[str]], Optional[str]]


def prepare(inp: BusinessInput, log: Log = print) -> BusinessInput:
    """Le client ne donne qu'un nom et une description : on en tire la ville (« … à Corte »)."""
    from .sources.location import find_city, strip_city
    if not inp.city:
        city = find_city(inp.name, inp.description)
        if city:
            inp.city = city
            inp.name = strip_city(inp.name, city)
            log(f"📍 Ville détectée : {city}")
    return inp


def run(inp: BusinessInput, log: Log = print, fresh: bool = False, publish: bool = True,
        run_id: Optional[str] = None, ask: Optional[Ask] = None) -> AppPlan:
    inp = prepare(inp, log)
    key = cache.make_run_id(inp.name, inp.url, inp.app_type, inp.references, inp.description, inp.city)
    rid = run_id or cache.new_run_id(key)
    if not fresh and (src := cache.seed_from_previous(rid, key)):
        log(f"  (étapes reprises du lancement {src} ; « Repartir de zéro » pour tout recalculer)")
    from .ai import llm
    llm.ERROR_LOG.set(cache.run_dir(rid) / "llm_errors.log")  # erreurs complètes de l'IA pour ce run
    if fresh:
        cache.clear(rid)
    cache.save(rid, "input", inp.model_dump())
    log(f"▶ Run {rid}")

    # 1. Sources
    c = cache.load(rid, "evidence")
    if c is not None and not [x for x in c.get("sources", []) if x.get("kind") != "user"]:
        c = None  # ancien cache vide : on recollecte
        cache.clear(rid)
        cache.save(rid, "input", inp.model_dump())
    if c is not None:
        ev = Evidence.model_validate(c)
        log("1/6 Sources (cache)")
        if inp.city:  # le filtre des homonymes étrangers s'applique aussi au cache
            from .sources.search import is_foreign
            n = len(ev.sources)
            ev.sources = [x for x in ev.sources if x.kind in (SourceKind.user, SourceKind.website)
                          or not is_foreign(x.url, f"{x.title} {x.text[:600]}")]
            if len(ev.sources) < n:
                log(f"  ✕ {n - len(ev.sources)} source(s) étrangère(s) retirée(s) du cache")
    else:
        log("1/6 Collecte des sources")
        from .sources import gather
        ask_ = ask or (lambda *_: None)
        ev = gather(inp, log=log, ask=ask_)
        if not [x for x in ev.sources if x.kind != SourceKind.user]:
            # rien trouvé : on demande un indice (site, compte, ville) puis on recommence une fois
            hint = ask_(f"Je ne trouve rien sur « {inp.name} ». Avez-vous un site, un compte Instagram/Facebook ou une ville ?", [])
            if hint and hint.strip():
                h = hint.strip()
                if re.match(r"^(https?://|www\.|@)|\.[a-z]{2,}(/|$)", h, re.I):
                    h = f"https://instagram.com/{h[1:]}" if h.startswith("@") else (h if h.startswith("http") else f"https://{h}")
                    if any(x in h for x in ("instagram.", "facebook.", "tiktok.", "youtube.")):
                        inp.references.append(h)
                    else:
                        inp.url = h
                else:
                    inp.city = h
                log(f"  ↻ nouvel essai avec : {hint.strip()}")
                ev = gather(inp, log=log, ask=ask_)
        if not [x for x in ev.sources if x.kind != SourceKind.user]:
            # rien trouvé (réseau coupé, serveur en redémarrage...) : on ne met pas ce vide en cache
            # et on n'envoie pas une app vide dans GoodBarber
            log("❌ Aucune source trouvée : vérifiez le nom, ajoutez l'URL du site ou une référence, puis relancez.")
            raise RuntimeError("Aucune source trouvée")
        cache.save(rid, "evidence", ev.model_dump())
        for x in [x for x in ev.sources if x.url and x.kind != SourceKind.user][:30]:
            log(f"  ◦ [{x.kind.value}] {x.url}")  # alimente le radar des sources de l'interface
    kinds = {}
    for s in ev.sources:
        kinds[s.kind.value] = kinds.get(s.kind.value, 0) + 1
    log(f"   → {len(ev.sources)} sources {kinds}, {len(ev.images)} images, réseaux: {list(ev.socials)}")

    # 2. Analyse (refaite si le type d'app choisi a changé depuis le cache)
    c = cache.load(rid, "analysis")
    if c is not None and inp.app_type and c.get("category_key") != inp.app_type:
        c = None
        cache.clear(rid, ["sections"])
    if c is not None:
        an = Analysis.model_validate(c)
        log("2/6 Analyse (cache)")
    else:
        log("2/6 Compréhension de l'activité et des publics")
        an = analyze(inp, ev, log=log, ask=ask)
        cache.save(rid, "analysis", an.model_dump())
    log(f"   → {an.profile.category} | publics: {[a.name for a in an.profile.audiences]}")

    # 3. Identité
    log("3/6 Identité visuelle")
    about = " ".join([inp.name, inp.description or "", an.profile.category, an.profile.summary, " ".join(an.profile.activities)])
    ident = build_identity(ev, an.category_key, log=log, about=about)
    if an.font_heading:
        ident.font_heading = an.font_heading
    if an.font_body:
        ident.font_body = an.font_body
    if an.identity_notes:
        ident.rationale += f". {an.identity_notes}"
    cache.save(rid, "identity", ident.model_dump())
    log(f"   → {ident.found_or_proposed}: {ident.primary} / {ident.accent}")

    # 4. Sections + contenu
    if (c := cache.load(rid, "sections")) is not None:
        sections = [Section.model_validate(x) for x in c]
        log("4/6 Sections (cache)")
    else:
        log("4/6 Organisation des sections et du contenu")
        sections = design_sections(inp, ev, an, ident, log=log, ask=ask)
        cache.save(rid, "sections", [s.model_dump() for s in sections])
    # rubriques incontournables du type (tarifs, planning...) quand une page source existe, même si l'IA les a oubliées
    from .ai.fallback import ensure_core_sections
    sections = ensure_core_sections(inp, ev, an.category_key, sections, log=log)
    # accueil riche : blog, vidéos du site, galerie fournie ; puis textes de pages courts et ciblés (en cache)
    from .ai import polish_pages
    from .ai.fallback import enrich_sections
    if (c := cache.load(rid, "sections_final")) is not None:
        sections = [Section.model_validate(x) for x in c]
    else:
        sections = enrich_sections(inp, ev, an.category_key, sections, log=log)
        sections = polish_pages(inp, sections, log=log)
        cache.save(rid, "sections_final", [s.model_dump() for s in sections])
    log(f"   → {len(sections)} sections: {[s.title for s in sections]}")

    # Filtre : jamais de faits divers (décès, accidents, procès...) dans une app vitrine
    warnings = clean_sections(sections, log=log)
    sections = [s for s in sections if s.items or s.type.value in ("home", "contact", "maps", "social", "links", "custom_page")]
    if not any(s.kind == SourceKind.website for s in ev.sources):
        warnings.append("Aucun site web exploité")
    if not ev.logo_url:
        warnings.append("Logo non trouvé")
    plan = AppPlan(run_id=rid, input=inp, app_name=an.app_name, tagline=an.tagline, profile=an.profile,
                   identity=ident, sections=sections, warnings=warnings,
                   evidence_summary={"sources": kinds, "images": len(ev.images), "socials": ev.socials,
                                     "contact": ev.contact, "urls": [s.url for s in ev.sources if s.url][:30]})
    # règles de design (couleurs, longueurs de texte, doublons de rubriques, nombre de rubriques)
    from . import design_rules
    design_rules.enforce(plan, log=log)
    cache.save(rid, "app_plan", plan.model_dump())
    (cache.run_dir(rid) / "preview.html").write_text(render_preview(plan), encoding="utf-8")

    # 5. Juges IA : contrôle des données et de l'app AVANT publication, corrections, puis feu vert
    from . import config, judge
    allowed = True
    if config.JUDGE_GATE and judge.available():
        log("5/6 Contrôle par les juges IA")
        cache.save(rid, "app_plan_brut", plan.model_dump())  # plan avant corrections, pour comparer
        try:
            fixed, allowed = judge.gate(rid, plan.model_dump(), ev.model_dump(), log=log, ask=ask)
            plan = AppPlan.model_validate(fixed)
            cache.save(rid, "app_plan", plan.model_dump())
            (cache.run_dir(rid) / "preview.html").write_text(render_preview(plan), encoding="utf-8")
        except Exception as e:  # noqa: BLE001 - un panel en panne ne bloque pas la démo
            log(f"  ⚠ Juges indisponibles ({str(e)[:150]}) : on continue sans contrôle")
    else:
        log("5/6 Juges IA : aucun juge configuré (GOOGLE_API_KEY, GROQ_API_KEY ou MISTRAL_API_KEY)")

    # nettoyage final (après l'IA et les juges) : entités HTML, doublons, photos de pages tierces
    from .content_filter import fill_images, tidy_plan
    tidy_plan(plan, ev, log=log)
    design_rules.enforce(plan, log=log)  # les corrections des juges respectent aussi les règles
    for w in design_rules.audit(plan):
        if w not in plan.warnings:
            plan.warnings.append(w)
    if publish:
        fill_images(plan, ev, log=log)
    cache.save(rid, "app_plan", plan.model_dump())

    # 6. GoodBarber
    content = [x for x in plan.sections if x.type.value != "home" and x.items]
    if publish and not allowed:
        log("6/6 GoodBarber : publication annulée sur l'avis des juges, l'app GoodBarber n'est pas modifiée")
        cache.clear(rid, ["goodbarber_result"])
    elif publish and not content:
        log("❌ Rien à publier : aucune rubrique n'a de contenu. L'app GoodBarber n'est pas modifiée.")
        cache.clear(rid, ["goodbarber_result"])
    elif not publish:
        cache.clear(rid, ["goodbarber_result"])  # test sans publier : pas d'ancien aperçu GoodBarber affiché
        log("6/6 GoodBarber : test sans publier, l'app GoodBarber n'est pas modifiée")
    else:
        adapter = get_adapter()
        log(f"6/6 Création dans GoodBarber ({adapter.mode})")
        result = adapter.publish(plan, log=log)
        cache.save(rid, "goodbarber_result", result)
    log("✔ Terminé")
    return plan
