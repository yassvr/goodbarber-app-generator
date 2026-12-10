"""Test de bout en bout hors ligne : site de test local, sans clé d'API, adaptateur dry-run.

  pytest -q
"""
import functools
import http.server
import threading
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixture_site"


@pytest.fixture(scope="module")
def site():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(FIXTURE))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/"
    srv.shutdown()


def test_pipeline_dry_run(site, tmp_path, monkeypatch):
    from gbgen import cache, config
    monkeypatch.setattr(cache, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(config, "GOODBARBER_MCP", "off")
    monkeypatch.setattr(config, "JUDGE_GATE", False)  # pas d'appel réel aux juges IA
    from gbgen.models import BusinessInput
    from gbgen.pipeline import run

    plan = run(BusinessInput(name="U Fornu", url=site, city="Ajaccio"), log=lambda *_: None, fresh=True)
    assert plan.profile.category == "restaurant"
    assert plan.identity.found_or_proposed == "found"
    assert plan.sections[0].type.value == "home"
    assert {"instagram", "facebook"} <= set(plan.evidence_summary["socials"])
    assert "phone" in plan.evidence_summary["contact"]
    d = tmp_path / plan.run_id
    assert (d / "app_plan.json").exists() and (d / "preview.html").exists()
    assert list((d / "feeds").glob("*.xml"))
