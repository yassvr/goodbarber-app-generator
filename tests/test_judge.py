"""LLM-as-a-judge hors ligne : juges simulés, agrégation et désaccords."""
from gbgen import judge
from gbgen.judge import CriterionScore, Verdict


def _verdict(base: int, verdict: str, facts: list[str]) -> Verdict:
    return Verdict(scores=[CriterionScore(criterion=c, score=base + (4 if c == "fidelite" and base < 5 else 0),
                                          justification="ok") for c in judge.CRITERIA],
                   suspect_facts=facts, verdict=verdict, summary="avis")


def test_judge_panel(tmp_path, monkeypatch):
    from gbgen import cache, config
    monkeypatch.setattr(cache, "RUNS_DIR", tmp_path)
    for k in ("GOOGLE_API_KEY", "GROQ_API_KEY"):
        monkeypatch.setattr(config, k, "x")
    monkeypatch.setattr(config, "MISTRAL_API_KEY", "")  # Mistral sans clé : ignoré
    plan = {"input": {"name": "U Fornu", "city": "Ajaccio"}, "app_name": "U Fornu", "tagline": "t",
            "profile": {"category": "restaurant", "summary": "s", "audiences": [{"name": "touristes", "needs": ["menu"]}]},
            "identity": {"primary": "#a00"},
            "sections": [{"title": "Carte", "type": "catalog", "items": [{"title": "Pizza", "price": "12 €", "generated": False}]}]}
    cache.save("r1", "app_plan", plan)
    cache.save("r1", "evidence", {"sources": [{"kind": "website", "url": "http://x", "title": "Accueil", "text": "pizza " * 5000}]})
    answers = {"gemini": _verdict(8, "pret", ["Ouvert 7j/7"]), "llama": _verdict(4, "a_retoucher", ["ouvert 7j/7 "]),
               "gptoss": _verdict(7, "a_retoucher", [])}
    monkeypatch.setattr(judge, "_ask", lambda j, d: answers[j["id"]])
    out = judge.judge_run("r1", log=lambda *_: None)
    ag = out["aggregate"]
    assert ag["judges_ok"] == 3 and ag["verdict"] == "a_retoucher"
    assert ag["criteria"]["personnalisation"]["disagreement"]  # 8 vs 4
    assert not ag["criteria"]["fidelite"]["disagreement"]  # 8, 8, 7
    assert ag["suspect_facts"][0]["judges"] == ["gemini", "llama"]
    assert any(j.get("skipped") and j["id"] == "mistral" for j in out["judges"])
    assert (tmp_path / "r1" / "judge.json").exists()
    assert len(judge.build_dossier(plan, cache.load("r1", "evidence"))) <= config.JUDGE_MAX_CHARS + 2000
