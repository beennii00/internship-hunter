"""Company discovery engine: seeds, verification, relevance, scores, feedback, similarity, provenance."""
from app import companies, intel
from app.discovery import runner, sources
from app.models import Company, Contact, DiscoveryRun, Skill
from app.services import llm, prompts

PAGES = {
    "https://nubetek.example": ("<html><a href='/empresa'>Empresa</a>Nubetek is a technology consulting company in Valencia. "
                           "We deliver software development, cloud and cybersecurity services to 2,000 clients.</html>"),
    "https://nubetek.example/empresa": "Nubetek has more than 600 employees. Our headquarters are in Valencia.",
    "https://pcarreglos.example": "PC Arreglos Valencia: reparación de ordenadores y venta de componentes informáticos. Tienda en Valencia.",
    "https://factunet.example": "Factunet is an EDI and e-invoicing SaaS platform. Headquarters in Valencia, Spain. Over 1,000 employees.",
}


def fake_html(url):
    return PAGES[url.rstrip("/")]


def profile_for(expected):
    def fake(schema, system, document, task, bulk=False):
        assert schema is prompts.CompanyProfile
        if "Nubetek" in task:
            return prompts.CompanyProfile(
                official_name="Nubetek", activity="Technology consulting, software and cloud services",
                category="TECH_CONSULTING", technologies=["cloud", "cybersecurity", "software"],
                activity_evidence="Nubetek is a technology consulting company in Valencia.",
                valencia_evidence="Our headquarters are in Valencia.",
                size_evidence="Nubetek has more than 600 employees.", size_bucket="251-1000",
                internal_it_evidence="We have an invented AI lab with 900 engineers.",  # NOT on the page -> dropped
                confidence=0.9)
        if "Factunet" in task:
            return prompts.CompanyProfile(
                official_name="Factunet", activity="EDI and e-invoicing SaaS", category="SOFTWARE_SAAS",
                technologies=["cloud", "EDI", "SaaS"], activity_evidence="Factunet is an EDI and e-invoicing SaaS platform.",
                valencia_evidence="Headquarters in Valencia, Spain.", size_evidence="Over 1,000 employees.",
                size_bucket="1000+", confidence=0.9)
        return prompts.CompanyProfile(
            official_name="PC Arreglos Valencia", activity="Computer repair shop", category="IT_RETAIL_REPAIR",
            activity_evidence="reparación de ordenadores y venta de componentes informáticos", confidence=0.9)
    return fake


def setup(db, monkeypatch):
    monkeypatch.setattr(companies.http, "get_html", fake_html)
    monkeypatch.setattr(companies, "render_html", lambda url: None)  # no real browser/network in tests
    monkeypatch.setattr(llm, "structured", profile_for(None))
    db.add(Skill(name="cloud", verified=True, source="cv"))
    db.commit()


def test_seed_insertion_is_idempotent_and_marks_seeds(db, monkeypatch):
    monkeypatch.setattr(companies, "SEEDS", ["Acme Software", "Globex Cloud"])
    assert companies.ensure_seeds(db) == 2
    assert companies.ensure_seeds(db) == 0  # no duplicates on re-run
    seeds = db.query(Company).filter(Company.is_seed.is_(True)).all()
    assert {c.name for c in seeds} == set(companies.SEEDS)
    assert all(c.website is None and c.verification is None for c in seeds)  # websites are looked up, never assumed


def test_verification_keeps_only_grounded_evidence_and_checks_identity(db, monkeypatch):
    setup(db, monkeypatch)
    c, _ = runner.upsert_company(db, name="Nubetek", source="seed", website="https://nubetek.example")
    v = companies.verify(db, c)
    assert v["status"] == "VERIFIED" and c.category == "TECH_CONSULTING"
    assert v["evidence"]["internal_it_evidence"] == ""  # invented quote was not on the page
    assert v["evidence"]["valencia_evidence"].startswith("Our headquarters")
    assert "https://nubetek.example/empresa" in v["sources"]  # provenance: which pages were read
    wrong, _ = runner.upsert_company(db, name="Totally Different SA", source="t", website="https://factunet.example")
    assert companies.verify(db, wrong)["status"] == "IDENTITY_MISMATCH"


def test_computer_shop_is_excluded_even_with_email(db, monkeypatch):
    setup(db, monkeypatch)
    shop, _ = runner.upsert_company(db, name="PC Arreglos Valencia", source="google_maps", website="https://pcarreglos.example",
                                    location="Valencia")
    db.add(Contact(company_id=shop.id, full_name="info", email="info@pcarreglos.example", email_status="VERIFIED", priority=5))
    companies.verify(db, shop)
    companies.classify(db, shop)
    assert shop.category == "IT_RETAIL_REPAIR" and shop.fit_score <= 10
    assert shop.classification == "DO_NOT_CONTACT" and shop.recommendation == "NOT_RELEVANT"


def test_company_without_vacancy_is_unsolicited_target_with_separate_scores(db, monkeypatch):
    setup(db, monkeypatch)
    c, _ = runner.upsert_company(db, name="Nubetek", source="seed", website="https://nubetek.example")
    db.add(Contact(company_id=c.id, full_name="rrhh", email="rrhh@nubetek.example", email_status="VERIFIED", priority=1))
    companies.verify(db, c)
    intel.analyze_company(db, c)
    assert c.classification == "UNSOLICITED_TARGET" and c.recommendation == "HIGH_PRIORITY"
    assert c.fit_score >= 75 and c.opportunity_score <= 20  # good fit, little hiring evidence: both shown separately
    assert any("Valencia" in w for w in c.verification["fit_breakdown"])
    db.commit()
    assert c.stage == "READY"  # verified, good fit, in Valencia, with an address: gets an email


def test_unverified_company_gets_no_points(db):
    c, _ = runner.upsert_company(db, name="Unknown Co", source="google_maps", location="Valencia")
    companies.classify(db, c)
    assert c.fit_score == 0 and c.classification == "NEEDS_RESEARCH" and c.recommendation == "NEEDS_MORE_RESEARCH"


def test_duplicates_by_domain_and_name(db):
    a, _ = runner.upsert_company(db, name="Factunet", source="seed")
    b, new = runner.upsert_company(db, name="Factunet Group", source="seed:x", website="https://www.factunet.example")
    c, new2 = runner.upsert_company(db, name="Factunet", source="google_maps", website="https://factunet.example/es")
    assert not new2 and b.id == c.id and db.query(Company).filter(Company.domain == "factunet.example").count() == 1


def test_feedback_penalises_similar_and_similarity_is_explained(db, monkeypatch):
    setup(db, monkeypatch)
    seed, _ = runner.upsert_company(db, name="Factunet", source="seed", website="https://factunet.example")
    seed.is_seed = True
    companies.verify(db, seed)
    nun, _ = runner.upsert_company(db, name="Nubetek", source="seed:Factunet", website="https://nubetek.example")
    companies.verify(db, nun)
    sim = companies.similarity(nun, [seed])
    assert sim and sim[0]["seed"] == "Factunet" and "cloud" in sim[0]["reason"]
    before, _ = companies.company_fit(db, nun)
    for i in range(2):
        x = Company(name=f"Consult {i}", normalized_name=f"consult {i}", category="TECH_CONSULTING", feedback="IRRELEVANT",
                    evidence_urls=[], raw={})
        db.add(x)
    db.commit()
    after, why = companies.company_fit(db, nun)
    assert after == before - 15 and any("descartaste" in w for w in why)


def test_seed_expansion_creates_candidates_only(db, monkeypatch):
    from app.config import get_settings
    setup(db, monkeypatch)
    runner.seed_sources(db)
    monkeypatch.setattr(get_settings(), "search_provider", "tavily")
    monkeypatch.setattr(get_settings(), "search_api_key", "k")
    seed, _ = runner.upsert_company(db, name="Factunet", source="seed", website="https://factunet.example")
    seed.is_seed = True
    companies.verify(db, seed)
    monkeypatch.setattr(sources, "tavily", lambda q, k, max_results=10: [
        {"url": "https://www.facturaplus.example/", "title": "Facturaplus | Facturación electrónica"},
        {"url": "https://www.empresite.es/x", "title": "Directorio"}])
    run = DiscoveryRun(module="company_expand", items_found=0, items_new=0)
    companies.mod_expand(db, run)
    cand = db.query(Company).filter(Company.domain == "facturaplus.example").one()
    assert cand.discovery_source == "seed:Factunet" and cand.verification is None  # unverified candidate
    assert "https://www.facturaplus.example/" in cand.evidence_urls  # provenance of the discovery
    assert db.query(Company).filter(Company.domain.like("%empresite%")).count() == 0


def test_api_seed_feedback_filters_and_export(client, db, monkeypatch):
    setup(db, monkeypatch)
    r = client.post("/api/companies/seed", json={"name": "Nubetek", "website": "https://nubetek.example"}).json()
    cid = r["id"]
    assert r["is_seed"] is True
    assert client.post(f"/api/companies/{cid}/feedback", json={"feedback": "FAVORITE"}).json()["feedback"] == "FAVORITE"
    assert client.post(f"/api/companies/{cid}/feedback", json={"feedback": "BAD"}).status_code == 422
    rows = client.get("/api/companies?seeds_only=true&area=").json()
    assert [x["name"] for x in rows] == ["Nubetek"]
    csv = client.get("/api/companies/export.csv").text
    assert csv.splitlines()[0].startswith("name,") and "Nubetek" in csv


def test_careers_subdomain_and_domain_identity_and_retail_guard(db, monkeypatch):
    assert companies.main_site("https://careers.factunet.example/jobs/1") == "https://factunet.example"
    setup(db, monkeypatch)
    c, _ = runner.upsert_company(db, name="Factunet", source="seed", website="https://careers.factunet.example")
    monkeypatch.setattr(llm, "structured", lambda *a, **k: prompts.CompanyProfile(
        official_name="x", activity="IT services", category="IT_RETAIL_REPAIR",
        activity_evidence="Factunet is an EDI and e-invoicing SaaS platform.", confidence=0.6))
    v = companies.verify(db, c)
    assert c.website == "https://factunet.example" and v["status"] == "UNCLEAR"  # no shop words on the site -> not a shop


def test_seed_merges_into_existing_company_with_same_website(db, monkeypatch):
    setup(db, monkeypatch)
    existing, _ = runner.upsert_company(db, name="Otra Marca SL", source="manual", website="https://nubetek.example")
    seed, _ = runner.upsert_company(db, name="Nubetek seed", source="seed")
    seed.is_seed = True
    monkeypatch.setattr(companies, "find_site", lambda db, c: "https://nubetek.example")
    companies.verify(db, seed)
    assert db.query(Company).filter(Company.domain == "nubetek.example").one().is_seed is True
    assert db.query(Company).filter(Company.name == "Nubetek seed").count() == 0


def test_unsolicited_emails_only_to_valencia_by_default(db, monkeypatch):
    from app.services import settings_store
    setup(db, monkeypatch)
    c, _ = runner.upsert_company(db, name="RemoteSoft", source="seed:x", website="https://remotesoft.es")
    c.category = "SOFTWARE_SAAS"
    c.verification = {"status": "VERIFIED", "confidence": 0.9, "size_bucket": "51-250",
                      "evidence": {"activity_evidence": "RemoteSoft builds software", "remote_evidence": "Remoto en toda España"}}
    db.add(Contact(company_id=c.id, full_name="jobs", email="jobs@remotesoft.es", email_status="VERIFIED", priority=1))
    db.commit()
    intel.analyze_company(db, c)
    db.commit()
    assert c.stage == "DISCARDED"  # remote-only company: not emailed by default
    settings_store.put(db, "outreach_areas", ["VALENCIA", "REMOTE"])
    db.commit()
    assert c.stage == "READY"  # allowed once you opt in (Spanish company)
