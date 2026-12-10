"""Règles de design : couleurs lisibles, textes courts, une rubrique par rôle."""
from gbgen import design_rules as dr
from gbgen.goodbarber.mcp_adapter import guard_color
from gbgen.identity import contrast
from gbgen.models import AppPlan, BusinessInput, BusinessProfile, ContentItem, Section, SectionType, VisualIdentity


def plan(sections, **ident):
    return AppPlan(run_id="t", input=BusinessInput(name="Test"), app_name="Test", profile=BusinessProfile(summary="", category="x"),
                   identity=VisualIdentity(**ident), sections=sections)


def test_rose_et_rouge_corriges():
    i = VisualIdentity(primary="#E63946", accent="#F4A0B5", background="#FCE4EC", text="#C2185B")
    dr.fix_identity(i)
    assert i.background == "#FFFFFF"
    assert contrast(i.text, i.background) >= dr.CONTRAST_BODY
    assert contrast("#FFFFFF", i.primary) >= dr.CONTRAST_TEXT
    assert dr.hue_gap(i.accent, i.primary) >= dr.ACCENT_HUE_GAP
    assert contrast(i.accent, "#FFFFFF") >= dr.CONTRAST_LARGE


def test_texte_fonce_sur_bleu_remplace():
    assert dr.safe_pair("#1F2328", "#1F6FEB") == "#FFFFFF"
    assert guard_color("main.background_cell", "#F8BBD0") == "#FFFFFF"
    assert guard_color("list.title", "#FF8A80") == "#1F2328"
    assert guard_color("header.title", "#FF8A80") is None  # zone de la marque : réglée par la palette


def test_police_decorative_pas_en_texte():
    i = VisualIdentity(font_body="Abril Fatface", font_heading="Dancing Script")
    dr.fix_identity(i)
    assert i.font_body == "Open Sans" and i.font_heading == "Open Sans"


def test_pave_decoupe_et_borne():
    long = " ".join(f"Phrase numéro {k} assez longue pour remplir la ligne." for k in range(60))
    p = plan([Section(id="about", title="Notre histoire et nos valeurs", type=SectionType.custom_page,
                      items=[ContentItem(title="x" * 120, body=long, summary=long)])])
    dr.fix_texts(p)
    s = p.sections[0]
    assert len(s.title) <= dr.SECTION_TITLE_MAX and not s.title.endswith(" et")
    it = s.items[0]
    assert len(it.title) <= dr.ITEM_TITLE_MAX and len(it.summary) <= dr.SUMMARY_MAX
    paras = it.body.split("\n\n")
    assert len(it.body) <= dr.PAGE_MAX + 10 and all(len(x) <= dr.PARA_MAX for x in paras)


def test_html_points_bornes_cta_garde():
    body = "<p>" + " ".join(["Une phrase."] * 9) + "</p><ul>" + "".join(f"<li>p{k}</li>" for k in range(10)) \
           + "</ul><p><strong>Adhérez !</strong></p>"
    out = dr.fix_body(body, dr.PAGE_MAX)
    assert out.count("<li>") == dr.POINTS_MAX and out.count("<p>") == 4 and out.endswith("<p><strong>Adhérez !</strong></p>")


def test_doublons_et_nombre_de_rubriques():
    secs = [Section(id="home", title="Accueil", type=SectionType.home),
            Section(id="g1", title="Photos", type=SectionType.gallery, items=[ContentItem(title="a", image_url="u1")]),
            Section(id="g2", title="Galerie", type=SectionType.gallery, items=[ContentItem(title="b", image_url="u2")]),
            Section(id="pricing", title="Tarifs", type=SectionType.custom_page, items=[ContentItem(title="t")])]
    secs += [Section(id=f"l{k}", title=f"Liens {k}", type=SectionType.article, items=[ContentItem(title="z")]) for k in range(9)]
    p = plan(secs)
    dr.fix_structure(p)
    assert sum(s.type == SectionType.gallery for s in p.sections) == 1
    assert len([s for s in p.sections if s.type == SectionType.gallery][0].items) == 2
    assert len(p.sections) == dr.SECTIONS_MAX
    assert any(s.id == "pricing" for s in p.sections) and p.sections[0].type == SectionType.home


def test_regles_dans_les_prompts():
    txt = dr.rules("textes")
    assert "{" not in txt and str(dr.SECTION_TITLE_MAX) in txt and "## couleurs" not in txt
    assert "## couleurs" in dr.rules()


def test_images():
    assert dr.image_ok(1600, 900, hero=True) and not dr.image_ok(600, 900, hero=True)
    assert not dr.image_ok(200, 150) and dr.image_ok(800, 600)
