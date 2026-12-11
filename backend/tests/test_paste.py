"""Pasting a job ad: the AI is faked, nothing touches the network."""
from types import SimpleNamespace as NS

import pytest

from app import companies, intel, pipeline
from app.models import Company, Job, Opportunity
from app.services import llm, prompts

AD = ("Acme Software\nValencia, Comunidad Valenciana, España · Híbrido\nBecario/a desarrollo backend .NET\n"
      "En Acme Software desarrollamos aplicaciones para clientes de toda España. Buscamos estudiante en prácticas "
      "con C# y SQL. Más información en acme.es\n")
AGENCY_AD = ("TalentBridge Consulting\nValencia · Remoto\nJunior Backend Developer para importante cliente Nubetek\n"
             "TalentBridge Consulting selecciona para su cliente Nubetek un desarrollador junior con Java y Spring. "
             "Somos una consultora de selección de perfiles IT.\n")
STATE = {}


def fake(schema, system, document, task, bulk=False):
    assert schema is prompts.JobAd
    return STATE["ad"]


@pytest.fixture()
def paste(client, monkeypatch):
    monkeypatch.setattr(llm, "structured", fake)
    monkeypatch.setattr(companies, "verify", lambda db, c: None)  # background research: no network
    monkeypatch.setattr(intel, "find_contacts", lambda db, c: None)
    return lambda body: client.post("/api/jobs/paste", json=body)


def test_paste_creates_favourite_company_and_job(paste, db):
    STATE["ad"] = prompts.JobAd(company_name="Acme Software", is_recruitment_agency=False, title="Becario/a desarrollo backend .NET",
                                location="Valencia, España", modality="HYBRID", employment_type="INTERNSHIP",
                                technologies=["C#", "SQL"], company_website="https://www.acme.es", summary="backend intern")
    r = paste({"text": AD})
    assert r.status_code == 200 and r.json()["added"] and r.json()["favorite"]
    c = db.query(Company).one()
    assert c.feedback == "FAVORITE" and c.domain == "acme.es"
    j = db.query(Job).one()
    assert j.classification == "INTERNSHIP" and j.modality == "HYBRID" and j.raw["via"] == "paste"
    assert not db.query(Opportunity).filter(Opportunity.job_id.is_not(None)).count()  # evidence only: email, not portal
    assert paste({"text": AD}).json()["added"] is False and db.query(Job).count() == 1  # same ad twice: no duplicate


def test_agency_flagged_and_client_gets_the_job(paste, db):
    STATE["ad"] = prompts.JobAd(company_name="TalentBridge Consulting", is_recruitment_agency=True, end_client="Nubetek",
                                agency_evidence="Somos una consultora de selección de perfiles IT.", title="Junior Backend Developer",
                                location="Valencia", modality="REMOTE", employment_type="JUNIOR", summary="x")
    r = paste({"text": AGENCY_AD}).json()
    assert r["is_agency"] and r["company"] == "Nubetek" and r["publisher"] == "TalentBridge Consulting"
    agency = db.query(Company).filter_by(name="TalentBridge Consulting").one()
    assert agency.category == "RECRUITMENT_AGENCY" and agency.feedback != "FAVORITE"
    assert agency.stage == "DISCARDED"  # never contacted
    assert db.query(Job).one().company_id == db.query(Company).filter_by(name="Nubetek").one().id


def test_invented_company_rejected(paste, db):
    STATE["ad"] = prompts.JobAd(company_name="Globex", is_recruitment_agency=False, title="Dev", summary="x")
    assert paste({"text": AD}).status_code == 422 and not db.query(Company).count()


def test_prepare_applications_puts_favourites_first(db, monkeypatch):
    plain = Company(name="Big", normalized_name="big", evidence_urls=[], raw={}, recommendation="HIGH_PRIORITY",
                    fit_score=90, stage="READY")
    fav = Company(name="Mine", normalized_name="mine", evidence_urls=[], raw={}, feedback="FAVORITE", fit_score=40,
                  stage="READY")  # low fit, still first
    db.add_all([plain, fav])
    db.flush()  # stages set by hand (no commit, so the automatic recompute does not run)
    order = []
    monkeypatch.setattr(pipeline, "prepare", lambda db, c: order.append(c.id))
    monkeypatch.setattr(pipeline, "submit_email", lambda db, app: {"status": "APPROVAL_REQUIRED"})
    pipeline.mod_documents(db, NS(items_found=0, items_new=0, error=None))
    assert order[:2] == [fav.id, plain.id]


def test_manual_email_makes_favourite_reachable(client, db):
    c = Company(name="Mine", normalized_name="mine", location="Valencia", evidence_urls=[], raw={}, feedback="FAVORITE",
                category="SOFTWARE_SAAS", verification={"status": "VERIFIED"})
    db.add(c)
    db.commit()
    assert client.post(f"/api/companies/{c.id}/contacts", json={"email": "no-es-correo"}).status_code == 422
    assert client.post(f"/api/companies/{c.id}/contacts", json={"email": "RRHH@mine.es"}).status_code == 200
    assert intel.best_contact(db, c.id).email == "rrhh@mine.es"
    db.expire_all()
    assert db.get(Company, c.id).stage == "READY"


def test_sales_and_investor_mailboxes_not_used():
    for m in ("services", "investor.relations", "vertrieb", "ventas"):
        assert intel.NOT_FOR_APPLICATIONS.search(m)
    assert not intel.NOT_FOR_APPLICATIONS.search("rrhh") and not intel.NOT_FOR_APPLICATIONS.search("info")


def test_obfuscated_and_mailto_emails_found():
    assert intel._emails('Escríbenos: rrhh [at] acme [dot] es o <a href="mailto:info@acme.es">') == {"rrhh@acme.es", "info@acme.es"}
