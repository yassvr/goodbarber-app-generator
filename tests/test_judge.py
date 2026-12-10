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
