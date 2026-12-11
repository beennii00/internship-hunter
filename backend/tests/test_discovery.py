import pytest

from app.db import SessionLocal
from app.discovery import ats, runner, sources
from app.models import Company, DiscoveryRun, Job, Opportunity, SourceRegistry
from app.services import settings_store


def job(title, loc="Valencia, Spain", url=None, desc="C# .NET REST APIs"):
    return {"external_id": title, "title": title, "url": url or f"https://acme.es/jobs/{title.replace(' ', '-')}",
            "location": loc, "description": desc, "published_at": None, "remote": False, "raw": {}}


def test_upsert_company_dedupes_by_domain_and_name(db):
    a, new_a = runner.upsert_company(db, name="Acme S.L.", source="x", website="https://www.acme.es")
    b, new_b = runner.upsert_company(db, name="ACME", source="y", website="https://acme.es/about", industry="Software")
    c, new_c = runner.upsert_company(db, name="acme", source="z")
    assert new_a and not new_b and not new_c and a.id == b.id == c.id
    assert a.industry == "Software" and db.query(Company).count() == 1


def test_ingest_filters_dedupes_and_expires(db):
    c, _ = runner.upsert_company(db, name="Acme", source="t", website="https://acme.es")
    items = [job("Backend Developer"), job("Backend Developer"),  # duplicate
             job("Account Executive"),  # not a tech role
             job("Data Engineer", loc="New York, US"),  # outside search area
             job("Becario Desarrollo")]
    found, new = runner.ingest_jobs(db, c, items, "ats_jobs", complete=True)
    assert (found, new) == (3, 2)
    assert db.query(Job).filter_by(classification="INTERNSHIP").count() == 1
    runner.ingest_jobs(db, c, [job("Becario Desarrollo")], "ats_jobs", complete=True)  # backend dev gone
    assert db.query(Job).filter_by(title="Backend Developer").one().status == "EXPIRED"


def test_scoring_creates_explained_opportunities(db):
    c, _ = runner.upsert_company(db, name="Acme", source="t", website="https://acme.es")
    runner.ingest_jobs(db, c, [job("Becario .NET"), job("Senior Java Architect", desc="10 years experience Java")], "t", False)
    runner.score_all(db)
    opps = {o.job_id: o for o in db.query(Opportunity)}
    intern = db.query(Job).filter_by(title="Becario .NET").one()
    senior = db.query(Job).filter_by(title="Senior Java Architect").one()
    assert opps[intern.id].category == "CONFIRMED_INTERNSHIP" and senior.id not in opps  # default filters: internships only
    assert "internship" in opps[intern.id].opportunity_explanation
    assert c.classification == "CONFIRMED_INTERNSHIP"
    settings_store.put(db, "job_filters", {"areas": ["VALENCIA"], "include_junior": True, "include_other": True})
    runner.score_all(db)
    assert {o.job_id for o in db.query(Opportunity)} == {intern.id}  # senior roles never listed


def test_company_hiring_engineers_without_internship_becomes_email_candidate(db):
    from app import intel
    from app.models import Contact
    c, _ = runner.upsert_company(db, name="Acme", source="t", website="https://acme.es")
    runner.ingest_jobs(db, c, [job("Senior Backend Engineer"), job("Data Engineer")], "t", False)
    db.add(Contact(company_id=c.id, full_name="jobs@ mailbox", email="jobs@acme.es", email_status="VERIFIED", priority=1))
    db.commit()
    runner.score_all(db)
    assert db.query(Opportunity).count() == 0  # nothing listed in Jobs
    intel.job_signals(db, c)
    intel.analyze_company(db, c)
    db.commit()
    assert c.stage == "NEW"  # not verified yet: never an email target on guesses
    assert c.classification == "OPEN_RELEVANT_JOB" and c.recommendation == "NEEDS_MORE_RESEARCH"
    c.category = "SOFTWARE_SAAS"
    c.verification = {"status": "VERIFIED", "confidence": 0.9, "evidence": {"activity_evidence": "We build software"},
                      "size_bucket": "51-250"}
    intel.analyze_company(db, c)
    db.commit()
    assert c.stage == "READY"  # the open jobs are hiring evidence; the email asks for an internship


def test_run_bookkeeping_and_failure_is_recorded(db, monkeypatch):
    runner.seed_sources(db)
    monkeypatch.setattr(sources, "spanish_tech_dataset", lambda: [
        {"name": "Acme", "slug": "acme", "careers_url": "https://jobs.lever.co/acme", "website": None, "ats": "lever",
         "ats_board": "acme", "location": "Spain", "description": "x", "size": "1-50", "evidence": "dataset"}])
    rid = runner.run("dataset", SessionLocal)
    with SessionLocal() as s:
        r = s.get(DiscoveryRun, rid)
        assert r.status == "OK" and r.items_new == 1
        assert s.query(Company).one().ats == "lever"

    def boom(b):
        raise RuntimeError("network down")
    monkeypatch.setitem(ats.FETCHERS, "lever", boom)
    rid = runner.run("ats_jobs", SessionLocal)
    with SessionLocal() as s:
        assert s.get(DiscoveryRun, rid).status == "PARTIAL"


def test_disabled_source_does_not_run(db):
    runner.seed_sources(db)
    db.query(SourceRegistry).filter_by(key="dataset_spanish_tech").one().enabled = False
    db.commit()
    assert runner.run("dataset", SessionLocal) is None


def test_ats_detection_patterns():
    assert ats.detect('<a href="https://boards.greenhouse.io/acme/jobs/1">') == ("greenhouse", "acme")
    assert ats.detect('<a href="https://jobs.lever.co/acme-io">') == ("lever", "acme-io")
    assert ats.detect('x https://acme.wd3.myworkdayjobs.com/en-US/External/job/1') == ("workday", "acme/wd3/External")
    assert ats.detect('<iframe src="https://acme.recruitee.com/o/x">') == ("recruitee", "acme")
    assert ats.detect("<a href='/about'>") is None


def test_detection_is_fast_on_minified_pages():
    import time
    page = "<script>" + "a1b2c3d4" * 64_000 + "</script>"  # 500 KB of one long token, like a bundled JS file
    t = time.perf_counter()
    assert ats.detect(page) is None
    assert time.perf_counter() - t < 1.0


def test_find_careers_skips_js_template_links(monkeypatch):
    pages = {"https://acme.es": """<a href="' + careerUrl + '">Careers</a><a href="/jobs">Jobs</a>""",
             "https://acme.es/jobs": '<a href="https://jobs.lever.co/acme">Open roles</a>'}
    monkeypatch.setattr(sources.http, "get_html", lambda url: pages[url])
    assert sources.find_careers("https://acme.es") == {"careers_url": "https://acme.es/jobs", "ats": "lever", "ats_board": "acme"}


def test_startup_valencia_parsers(monkeypatch):
    listing = ('<a href="https://startupvalencia.org/directory-list/listing/acme/"> <div data-entity-title="Acme &amp; Co" '
               'class="drts-entity"><div data-name="entity_field_directory_category"><i></i><span>Startup</span></div>'
               '<div data-name="entity_field_directory_custom_tax_sector"><i></i><span>Software</span></div>'
               '<div data-name="entity_field_post_content" class="x">We build apps.</div></div> </a>')
    detail = ('<div data-name="entity_field_field_website" class="x"><div class="drts-entity-field-label">Website</div>'
              '<div class="drts-entity-field-value"><a href="https://acme.es/">acme</a></div></div>'
              '<div data-name="entity_field_directory_custom_tax_location" class="x"><div class="l">Locations</div>'
              '<div class="drts-entity-field-value"><a href="#">Valencia</a></div></div>')
    monkeypatch.setattr(sources.http, "get_html", lambda url: listing if "_page" in url else detail)
    [e] = sources.sv_listing_page(1)
    assert e["name"] == "Acme & Co" and e["industry"] == "Software" and e["description"] == "We build apps."
    d = sources.sv_detail(e["sv_url"])
    assert d["website"] == "https://acme.es/" and d["location"] == "Valencia"


def test_api_lists_companies_with_jobs(client, db):
    c, _ = runner.upsert_company(db, name="Acme", source="t", website="https://acme.es")
    runner.ingest_jobs(db, c, [job("Becario Desarrollo Web")], "t", False)
    db.commit()
    comps = client.get("/api/companies?has_jobs=true").json()
    assert [x["name"] for x in comps] == ["Acme"] and comps[0]["open_jobs"] == 1
    assert client.post("/api/discovery/run/nope").status_code == 404


def test_web_search_results_keep_company_sites_only():
    keep = sources.company_from_result({"url": "https://www.nubetek.example/", "title": "Nubetek | Tecnología e innovación"})
    assert keep == {"name": "Nubetek", "website": "https://nubetek.example"}
    page = sources.company_from_result({"url": "https://www.nubetek.example/big-data", "title": "Big Data | Soluciones"})
    assert page["name"] == "Nubetek"  # a page's topic is not the company name
    assert sources.name_from_site("f1-connecting.com", "Inicio") == "F1 Connecting"
    for url, title in [("https://www.empresite.es/x", "Empresas informática Valencia"), ("https://clutch.co/es/it", "Top 10"),
                       ("https://www.linkedin.com/company/x", "X"), ("https://www.upv.es/", "UPV")]:
        assert sources.company_from_result({"url": url, "title": title}) is None


def test_bulk_add_with_and_without_websites(client, db, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "search_provider", "tavily")
    monkeypatch.setattr(get_settings(), "search_api_key", "k")
    monkeypatch.setattr(sources, "tavily", lambda q, key, max_results=10: [
        {"url": "https://www.empresite.es/floraventa", "title": "Floraventa - Empresite"},
        {"url": "https://floraventa.example/", "title": "Floraventa | Flores"}])
    r = client.post("/api/companies/bulk", json={"text": "Nubetek, https://www.nubetek.example\nFloraventa\n\nEjemplo example.com"}).json()
    got = {x["name"]: (x["website"], x["website_from"]) for x in r}
    assert got["Nubetek"] == ("https://www.nubetek.example", "given")
    assert got["Floraventa"] == ("https://floraventa.example", "web search")
    assert got["Ejemplo"][0] == "https://example.com"


def test_google_maps_respects_monthly_cap(db, monkeypatch, tmp_path):
    from app.config import get_settings
    runner.seed_sources(db)
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    monkeypatch.setattr(get_settings(), "google_maps_api_key", "k")
    monkeypatch.setattr(get_settings(), "google_maps_monthly_cap", 3)
    calls = []

    def fake_places(q, k):  # the real request is replaced; the shared counter is not
        sources.spend("google_maps")
        calls.append(q)
        return [{"name": f"Co {len(calls)}", "website": f"https://co{len(calls)}.es", "location": "Valencia",
                 "industry": "it", "evidence": "g"}]
    monkeypatch.setattr(sources, "google_places", fake_places)
    run = DiscoveryRun(module="google_maps", items_found=0, items_new=0)
    runner.mod_google_maps(db, run, per_run=10)
    assert len(calls) == 3 and "tope mensual" in run.error
    run2 = DiscoveryRun(module="google_maps", items_found=0, items_new=0)
    runner.mod_google_maps(db, run2, per_run=10)
    assert len(calls) == 3  # same month: no more requests


def test_limited_apis_share_one_monthly_cap(tmp_path, monkeypatch, db):
    from app import companies
    from app.config import get_settings
    from app.models import Company
    cfg = get_settings()
    monkeypatch.setattr(cfg, "data_dir", tmp_path)
    monkeypatch.setattr(cfg, "tavily_monthly_cap", 2)
    assert sources.spend("tavily") == 1 and sources.spend("tavily") == 2
    with pytest.raises(sources.CapReached):
        sources.spend("tavily")
    assert sources.spend("google_maps") == 1  # counted separately
    # out of searches: the company is not marked "no website", it waits for next month
    monkeypatch.setattr(cfg, "search_provider", "tavily")
    monkeypatch.setattr(cfg, "search_api_key", "k")
    monkeypatch.setattr(cfg, "google_maps_api_key", "")
    c = Company(name="Nowhere", normalized_name="nowhere", evidence_urls=[], raw={})
    with pytest.raises(sources.CapReached):
        companies.find_site(db, c)
