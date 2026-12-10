"""Tests de l'adaptateur MCP avec un faux serveur GoodBarber (aucun réseau)."""
import asyncio

from gbgen.goodbarber.mcp_adapter import McpPublisher, parse_date, provenance_html
from gbgen.models import (AppPlan, BusinessInput, BusinessProfile, ContentItem, Section, SectionType,
                          VisualIdentity)


class FakeGB:
    def __init__(self):
        self.calls = []
        self.tools = {}
        self.sections = {}

    async def call(self, name, args=None):
        from gbgen.goodbarber.mcp_client import _unwrap
        ok, data = await self._call(name, args or {})
        return ok, _unwrap(data)

    async def _call(self, name, args):
        self.calls.append((name, args))
        if name == "myapp_get_app" and "target" not in args:
            if "app" not in args:
                return True, {"apps": [{"id": "123", "name": "Demo"}]}
            return True, {"result": '{"pages": [{"id": "1", "name": "Accueil", "type": "home"}, '
                                    '{"id": "2", "name": "Families", "type": "articles"}, '
                                    '{"id": "3", "name": "Actualités", "type": "articles"}], '
                                    '"home_blocks": [{"id": "9", "type": "content", "page": "2"}]}'}
        if name == "myapp_get_app":
            part = args["target"].get("part")
            if part is None:  # page, bloc d'accueil… : pas de réglage lu dans ce faux serveur
                return True, {"addresses": []}
            if part == "palette":
                return True, {"addresses": [{"intent": "colors", "item": "main.color_1", "label": "Main color 1", "detail": "color", "current": "#000000"},
                                            {"intent": "colors", "item": "header.title", "label": "Header title", "detail": "color", "current": "#FFFFFF"}]}
            return True, {"addresses": [{"intent": "fonts", "item": "titles", "label": "Titles"},
                                        {"intent": "fonts", "item": "texts", "label": "Body"}]}
        if name == "myapp_add":
            a = args["add"]
            if a["kind"] == "category":
                self.sections[a["in"]] = [{"id": 77}]
            return True, {"page_id": 500 + len(self.calls)}
        if name == "content_get" and args.get("type") == "section":
            return True, {"sections": [{"id": 9, "name": n, "categories": c} for n, c in self.sections.items()]}
        if name == "content_get":
            return True, {"items": []}
        if name == "myapp_get_preview":
            return True, "Preview: https://preview.goodbarber.example/abc"
        return True, {"id": 1}


def plan():
    return AppPlan(
        run_id="t", input=BusinessInput(name="Chez Test", url="https://chez-test.fr"), app_name="Chez Test",
        profile=BusinessProfile(summary="Restaurant", category="restaurant"),
        identity=VisualIdentity(primary="#112233"),
        sections=[
            Section(id="news", title="Actualités", type=SectionType.article, items=[
                ContentItem(title="Nouvelle carte", body="Texte", source_url="https://chez-test.fr/a"),
                ContentItem(title="Résumé IA", body="Texte IA", generated=True)]),
            Section(id="agenda", title="Agenda", type=SectionType.events, items=[
                ContentItem(title="Concert", date="2026-12-20"), ContentItem(title="Sans date")]),
            Section(id="lieux", title="Nous trouver", type=SectionType.maps, items=[
                ContentItem(title="Resto", address="1 rue", lat=41.9, lng=8.7), ContentItem(title="Sans GPS")]),
            Section(id="about", title="À propos", type=SectionType.custom_page, items=[ContentItem(title="Histoire", body="Depuis 1990")]),
        ])


def test_publish_with_fake_server():
    gb = FakeGB()
    pub = McpPublisher(gb, plan(), log=lambda *_: None)
    asyncio.run(pub.run())
    names = [c[0] for c in gb.calls]
    assert pub.app == {"app": "123"}
    adds = [c[1]["add"] for c in gb.calls if c[0] == "myapp_add" and c[1]["add"]["kind"] == "page"]
    assert [(a["name"], a["type"]) for a in adds] == [("Agenda", "events"),
                                                     ("Nous trouver", "map"), ("À propos", "about_page")]
    content = [c[1] for c in gb.calls if c[0] == "content_add"]
    types = [c["type"] for c in content]
    assert types.count("article") == 2 and types.count("event") == 1 and types.count("map") == 1 and "page" in types
    ev = next(c for c in content if c["type"] == "event")
    assert ev["all_day"] and ev["starts_at"].startswith("2026-12-20")
    art = [c for c in content if c["type"] == "article"]
    assert "Source" in art[0]["blocks"][-1]["text"] and "automatiquement" in art[1]["blocks"][-1]["text"]
    col = next(c for c in gb.calls if c[0] == "myapp_change" and c[1]["target"].get("part") == "palette")
    # couleur 1 = liens et accents (marque) ; le fond des contenus (couleur 4) reste blanc
    assert {"intent": "colors", "item": "main.color_1", "detail": "color", "value": "#112233"} in col[1]["changes"]
    assert {"intent": "colors", "item": "header.title", "detail": "color", "value": "#FFFFFF"} in col[1]["changes"]
    assert pub.preview_url == "https://preview.goodbarber.example/abc"
    hidden = [c[1]["target"] for c in gb.calls if c[0] == "myapp_change"
              and c[1]["changes"][0]["intent"] == "visibility"]
    removed = [c[1]["target"] for c in gb.calls if c[0] == "myapp_remove"]
    assert {"scope": "page", "page": "2"} in hidden
    # bloc d'accueil du modèle supprimé (un bloc masqué compte encore dans la limite de 20)
    assert {"scope": "home_block", "item": "9"} in removed or {"scope": "home_block", "item": "9"} in hidden
    assert all(t.get("page") != "3" for t in hidden)
    assert pub.stats["skipped"] == 2 and "myapp_get_preview" in names


def test_helpers():
    assert parse_date("2026-12-20T20:00")[0].hour == 20
    assert parse_date("n'importe quoi")[0] is None
    assert provenance_html(ContentItem(title="x", generated=True)).startswith("<p><em>Texte")


def test_sensitive_content_never_published():
    class GB(FakeGB):
        async def _call(self, name, args):
            if name == "content_get" and args.get("status") == "published":
                return True, {"status": "ok", "text": '{"items": [{"id": 55, "title": "Hommage au chef décédé"}]}'}
            return await super()._call(name, args)

    pl = plan()
    pl.sections[0].items.append(ContentItem(title="Le chef meurt dans un accident", body="x"))
    gb = GB()
    asyncio.run(McpPublisher(gb, pl, log=lambda *_: None).run())
    titles = [c[1].get("title") for c in gb.calls if c[0] == "content_add"]
    assert "Le chef meurt dans un accident" not in titles
    assert ("content_change", {"app": "123", "type": "article", "content_id": 55, "status": "draft"}) in gb.calls


def test_entity_kind_is_generic():
    from gbgen.goodbarber.mcp_adapter import entity_kind
    cases = {"Chanteur corse": "person", "Mairie de la commune": "municipality", "Association sportive": "association",
             "Marque de vêtements": "brand", "Brasserie du port": "hospitality", "": "default"}
    for desc, kind in cases.items():
        p = plan()
        p.profile.category, p.profile.summary, p.input.description = "default", desc, desc
        assert entity_kind(p) == kind, desc


def test_create_app_from_scratch(monkeypatch):
    from gbgen import config
    monkeypatch.setattr(config, "GOODBARBER_CREATE_APP", True)
    draft = "dft_0123456789abcdef_" + "A" * 43

    class GB(FakeGB):
        async def _call(self, name, args):
            if name.startswith("myapp_create") or name == "myapp_propose":
                self.calls.append((name, args))
            if name == "myapp_propose":
                return True, {"looks": [{"theme": "321", "preview": "https://x"}], "optional_pages": ["Shop", "Blog"]}
            if name == "myapp_create" and "base" in args:
                return True, {"status": "ok", "text": '{"draft": "%s"}' % draft}
            if name == "myapp_create":
                return True, {"status": "ok", "app": {"id": "4700001", "name": "Chez Test"}}
            return await super()._call(name, args)

    gb = GB()
    pub = McpPublisher(gb, plan(), log=lambda *_: None)
    asyncio.run(pub.run())
    create = [c[1] for c in gb.calls if c[0] == "myapp_create"]
    assert create[0]["base"] == {"starter": "restaurant", "theme": "321"} and create[0]["drop_pages"] == ["Shop", "Blog"]
    assert create[1] == {"draft": draft}
    assert pub.app == {"app": "4700001"} and pub.created_app_id == "4700001"


def test_hero_slides_use_element_ids():
    cur = {"111": "Welcome", "222": "Families", "333": "Lunch"}

    class GB(FakeGB):
        async def _call(self, name, args):
            t = args.get("target", {})
            if name == "myapp_get_app" and t.get("scope") == "home_block":
                self.calls.append((name, args))
                if "intent" not in args:
                    return True, {"summarized": True, "intents": [{"intent": "texts"}, {"intent": "link"}]}
                return True, {"options": [{"intent": args["intent"], "item": "link.title", "current": cur,
                                           "element": "link"}]}
            if name in ("myapp_change", "myapp_remove") and t.get("scope") == "home_block":
                self.calls.append((name, args))
                return True, {"status": "ok"}
            return await super()._call(name, args)

    gb = GB()
    pub = McpPublisher(gb, plan(), log=lambda *_: None)
    pub.used_ids = {"500"}
    asyncio.run(pub.hero_slides("9", {"500": {"id": "500", "name": "Galerie", "type": "photo_galleries"}},
                                "Réserver", {"phone": "+33 1"}, "Café · Ajaccio"))
    ch = [c[1] for c in gb.calls if c[0] == "myapp_change"]
    assert ch[0]["target"]["element"] == "link:111" and ch[0]["changes"][0]["value"] == "Chez Test"
    assert {"intent": "link", "item": "link", "value": {"phone": "+33 1"}} in ch[0]["changes"]
    assert any(c["target"]["element"] == "link:222" and c["changes"][0]["value"] == "Galerie" for c in ch)
    assert [c[1]["target"]["element"] for c in gb.calls if c[0] == "myapp_remove"] == ["link:333"]


def test_page_blocks_and_dedupe():
    from gbgen.goodbarber.mcp_adapter import dedupe_blocks, page_blocks
    ans = {"item": {"id": 1, "blocks": 3}, "blocks": {"items": [{"id": 11, "type": "text", "content": "<h2>A</h2><p>x</p>"},
                                                                {"id": 12, "type": "text", "content": ""}]}}
    assert [b["id"] for b in page_blocks(ans)] == [11, 12]
    out = dedupe_blocks([{"kind": "text", "text": "<h2>A</h2><p>x</p>"}, {"kind": "text", "text": "<h2>A</h2> <p>x</p>"},
                         {"kind": "text", "text": ""}, {"kind": "photo", "image": "https://a/i-768x431.jpg?w=1"},
                         {"kind": "photo", "image": "https://a/i.jpg"}])
    assert len(out) == 2


def test_tidy_plan_unescape_and_duplicates():
    from gbgen.content_filter import tidy_plan
    p = plan()
    p.sections[1].items = [p.sections[1].items[0].model_copy(update={"title": "L&amp;#x27;équipe"}),
                           p.sections[1].items[0].model_copy(update={"title": "L'équipe"})]
    tidy_plan(p)
    assert [i.title for i in p.sections[1].items] == ["L'équipe"]
