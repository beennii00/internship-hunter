"""Company stages (docs/SPEC.md §3) are recomputed automatically on every commit."""
from app.models import Application, Approval, Company, Contact, Job
from app.services import settings_store


def company(db, **kw):
    c = Company(**{"name": "Acme", "normalized_name": "acme", "location": "Valencia", "evidence_urls": [], "raw": {},
                   "category": "SOFTWARE_SAAS", "recommendation": "WORTH_CONTACTING",
                   "verification": {"status": "VERIFIED"}, **kw})
    db.add(c)
    db.commit()
    return c


def test_lifecycle_from_new_to_replied(db):
    c = company(db, verification=None)
    assert c.stage == "NEW"
    c.verification = {"status": "VERIFIED", "contact_form": "https://acme.es/contacto"}
    db.commit()
    assert c.stage == "MANUAL"
    db.add(Contact(company_id=c.id, full_name="info", position="Published mailbox", email="info@acme.es",
                   email_status="VERIFIED", priority=1))
    db.commit()
    assert c.stage == "READY"
    app = Application(company_id=c.id, channel="EMAIL", status="APPROVAL_REQUIRED", draft={})
    db.add(app)
    db.commit()
    assert c.stage == "PENDING"
    ap = Approval(action_type="EMAIL_SEND_OUTREACH", company_id=c.id, application_id=app.id, idempotency_key="k")
    db.add(ap)
    db.commit()
    ap.status = "REJECTED"
    db.commit()
    assert (c.stage, c.stage_reason) == ("DISCARDED", "rechazaste el mensaje")
    app.status = "SENT"
    db.commit()
    assert c.stage == "SENT"
    app.status = "INTERVIEW"
    db.commit()
    assert (c.stage, c.stage_reason) == ("REPLIED", "entrevista")
    db.query(Contact).one().do_not_contact = True
    db.commit()
    assert c.stage == "CLOSED"


def test_discard_reasons(db):
    assert company(db, name="A", normalized_name="a", category="RECRUITMENT_AGENCY").stage_reason == "agencia de selección"
    assert company(db, name="B", normalized_name="b", recommendation="NOT_RELEVANT", fit_score=30).stage == "DISCARDED"
    fav = company(db, name="C", normalized_name="c", recommendation="NOT_RELEVANT", feedback="FAVORITE")
    assert fav.stage == "NO_CONTACT"  # your favourites are never discarded for a low score
    assert company(db, name="D", normalized_name="d", location="Madrid").stage == "DISCARDED"


def test_remote_only_for_companies_based_in_spain(db):
    settings_store.put(db, "outreach_areas", ["VALENCIA", "REMOTE"])
    abroad = company(db, name="Maple", normalized_name="maple", location="Toronto", domain="maple.com",
                     verification={"status": "VERIFIED", "evidence": {"remote_evidence": "We are remote-first"}})
    assert abroad.stage == "DISCARDED"
    db.add(Job(company_id=abroad.id, title="Backend", url="u", location="Spain", modality="REMOTE", dedupe_hash="h"))
    db.commit()
    assert abroad.stage == "NO_CONTACT"  # hires remotely in Spain
