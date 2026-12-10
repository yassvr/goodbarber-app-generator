"""Juges IA hors ligne : juges simulés, agrégation, corrections du plan et feu vert de publication."""
import pytest

from gbgen import judge
from gbgen.judge import CriterionScore, Fix, Removal, Verdict


def _verdict(base: int, verdict: str = "a_retoucher", facts=(), remove=(), fixes=(), blocking=False) -> Verdict:
    return Verdict(scores=[CriterionScore(criterion=c, score=base + (4 if c == "fidelite" and base < 5 else 0),
                                          justification="ok") for c in judge.CRITERIA],
                   suspect_facts=list(facts), remove=list(remove), fixes=list(fixes), blocking=blocking,
                   blocking_reason="homonyme" if blocking else "", verdict=verdict, summary="avis")


def _plan():
    return {"input": {"name": "U Fornu", "city": "Ajaccio"}, "app_name": "U Fornu", "tagline": "t",
            "profile": {"category": "restaurant", "summary": "s", "audiences": [{"name": "touristes", "needs": ["menu"]}]},
            "identity": {"primary": "#a00"},
            "sections": [
                {"id": "home", "title": "Accueil", "type": "home", "items": [{"title": "U Fornu"}]},
                {"id": "carte", "title": "Carte", "type": "catalog", "items": [
                    {"title": "PIZZA AU FEU DE BOIS Lire la suite", "price": "12 €"},
                    {"title": "U Fornu (Bastia) : pizzeria", "body": "Autre restaurant à Bastia"}]},
                {"id": "x", "title": "Rubrique hors sujet", "type": "article", "items": [{"title": "Fait divers"}]}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    from gbgen import cache, config
    monkeypatch.setattr(cache, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "x")
    monkeypatch.setattr(config, "GROQ_API_KEY", "x")
    monkeypatch.setattr(config, "MISTRAL_API_KEY", "")  # Mistral sans clé : ignoré
    monkeypatch.setattr(config, "JUDGE_REJUDGE", True)
    monkeypatch.setattr(judge, "_GROQ_IDS", [])  # pas d'appel réseau à la liste des modèles Groq
    return cache


def test_aggregate_and_report(env, monkeypatch):
    env.save("r1", "app_plan", _plan())
    env.save("r1", "evidence", {"sources": [{"kind": "website", "url": "http://x", "title": "Accueil", "text": "pizza " * 5000}]})
    answers = {"gemini": _verdict(8, "pret", ["Ouvert 7j/7"]), "llama": _verdict(4, "a_retoucher", ["ouvert 7j/7 "]),
               "gptoss": _verdict(7, "a_retoucher")}
    monkeypatch.setattr(judge, "_ask", lambda j, d: answers[j["id"]])
    out = judge.judge_run("r1", log=lambda *_: None)
    ag = out["aggregate"]
    assert ag["judges_ok"] == 3 and ag["verdict"] == "a_retoucher"
    assert ag["criteria"]["personnalisation"]["disagreement"]  # 8 contre 4
    assert not ag["criteria"]["fidelite"]["disagreement"]  # 8, 8, 7
    assert ag["suspect_facts"][0]["judges"] == ["gemini", "llama"]
    assert any(j.get("skipped") and j["id"] == "mistral" for j in out["judges"])
    from gbgen import config
    assert len(judge.build_dossier(_plan(), env.load("r1", "evidence"))) <= config.JUDGE_MAX_CHARS + 500


def test_gate_corrects_plan(env, monkeypatch):
    homonym = Removal(target="S2.2", reason="homonyme à Bastia")
    fix = Fix(target="S2.1", field="title", find="PIZZA AU FEU DE BOIS Lire la suite", replace="Pizza au feu de bois")
    invented = Fix(target="S2.1", field="title", find="PIZZA", replace="Pizza 15 €")  # chiffre nouveau : refusé
    calls = []

    def ask(j, d):
        calls.append(j["id"])
        first = len(calls) <= 3
        return {"gemini": _verdict(6 if first else 8, remove=[homonym, Removal(target="S1", reason="x")], fixes=[invented, fix]),
                "llama": _verdict(5 if first else 8, remove=[homonym, Removal(target="S3", reason="hors sujet")]),
                "gptoss": _verdict(6 if first else 8, "pret")}[j["id"]]
    monkeypatch.setattr(judge, "_ask", ask)
    plan, ok = judge.gate("r2", _plan(), None, log=lambda *_: None)
    assert ok
    titles = [it["title"] for s in plan["sections"] for it in s["items"]]
    assert "Pizza au feu de bois" in titles  # mise en forme appliquée (pas la version avec un prix inventé)
    assert not any("Bastia" in t for t in titles)  # homonyme retiré (2 juges sur 3)
    assert len(plan["sections"]) == 3  # S3 : 1 seul juge, gardée ; S1 (accueil) jamais retirée
    rep = env.load("r2", "judge")
    assert rep["rejudged"] and rep["before"]["overall"] < rep["aggregate"]["overall"]
    assert len(rep["corrections"]) == 2 and len(calls) == 6


def test_gate_blocking_asks_user(env, monkeypatch):
    monkeypatch.setattr(judge, "_ask", lambda j, d: _verdict(2, "a_refaire", blocking=True))
    asked = []
    _, ok = judge.gate("r3", _plan(), None, log=lambda *_: None, ask=lambda q, c: asked.append(c) or "Ne pas publier")
    assert not ok and asked == [["Publier quand même", "Ne pas publier"]]
    _, ok = judge.gate("r4", _plan(), None, log=lambda *_: None, ask=lambda q, c: "Publier quand même")
    assert ok
    _, ok = judge.gate("r5", _plan(), None, log=lambda *_: None)  # pas d'interface pour répondre : on ne publie pas
    assert not ok


def test_slow_and_failing_judges_never_block(env, monkeypatch):
    import time
    from gbgen import config
    monkeypatch.setattr(config, "JUDGE_TIMEOUT", 1)

    def ask(j, d):
        if j["id"] == "gemini":
            time.sleep(3)  # bloqué en nouvelles tentatives
        raise RuntimeError("groq HTTP 404 : model_not_found")
    monkeypatch.setattr(judge, "_ask", ask)
    t0 = time.time()
    _, ok = judge.gate("r6", _plan(), None, log=lambda *_: None)
    assert ok and time.time() - t0 < 2.5  # on n'attend pas le juge lent, et on publie quand même
    rep = env.load("r6", "judge")
    errs = {j["id"]: j["error"] for j in rep["judges"]}
    assert "1 s" in errs["gemini"] and "introuvable" in errs["llama"]


def test_groq_model_resolution(env, monkeypatch):
    monkeypatch.setattr(judge, "_GROQ_IDS", ["llama-3.1-8b-instant", "meta-llama/llama-4-maverick-17b-128e-instruct",
                                             "meta-llama/llama-prompt-guard-2-86m", "openai/gpt-oss-20b"])
    p = {j["id"]: j["model"] for j in judge.panel()}
    assert p["llama"] == "meta-llama/llama-4-maverick-17b-128e-instruct"
    assert p["gptoss"] == "openai/gpt-oss-20b"
    assert "console.mistral.ai" in judge.short_error(RuntimeError('mistral HTTP 402 : {"code":"billing_no_api_budget"}'),
                                                     {"provider": "mistral", "model": "m"})


def test_llama_404_falls_back(env, monkeypatch):
    from gbgen.ai import llm
    tried = []

    def fake(model, system, prompt, max_tokens, name="openai", endpoint=None, temperature=None):
        tried.append(endpoint[2])
        if len(tried) == 1:
            raise RuntimeError("llama HTTP 404 : model_not_found")
        return _verdict(7)
    monkeypatch.setattr(llm, "_structured_openai", fake)
    j = next(x for x in judge.panel() if x["id"] == "llama")
    r = judge._one(j, "dossier")
    assert r["ok"] and len(tried) == 2 and r["model"] == tried[1] != tried[0]


def test_wrong_price_fixed_from_sources(env):
    plan = _plan()
    plan["sections"][1]["items"][0]["price"] = "39,90 €/semaine"
    ev = {"sources": [{"kind": "website", "title": "Tarifs", "text": "Premium 49,90 € par semaine"}]}
    good = Fix(target="S2.1", field="price", find="39,90 €/semaine", replace="49,90 €/semaine")
    bad = Fix(target="S2.2", field="title", find="U Fornu (Bastia)", replace="U Fornu 75 €")
    res = [{"id": "gptoss", "ok": True, "fixes": [good.model_dump(), bad.model_dump()], "remove": []}]
    applied = judge.apply_corrections(plan, res, log=lambda *_: None, evidence=ev)
    assert plan["sections"][1]["items"][0]["price"] == "49,90 €/semaine"
    assert plan["sections"][1]["items"][1]["title"].startswith("U Fornu (Bastia)")  # 75 absent des sources : refusé
    assert [a["action"] for a in applied] == ["fait corrigé"]


def test_open_model_judge_uses_qwen(env, monkeypatch):
    monkeypatch.setattr(judge, "_GROQ_IDS", ["allam-2-7b", "meta-llama/llama-prompt-guard-2-86m", "openai/gpt-oss-120b",
                                             "openai/gpt-oss-safeguard-20b", "qwen/qwen3.8-27b", "whisper-large-v3"])
    from gbgen import config
    monkeypatch.setattr(config, "JUDGE_LLAMA_MODEL", "llama-3.3-70b-versatile")  # absent du catalogue
    j = next(x for x in judge.panel() if x["id"] == "llama")
    assert j["model"] == "qwen/qwen3.8-27b" and j["label"] == "Qwen3.8 27B (Groq)"
