"""End-to-end with a fake AI and a fake Gmail: no network, no Google account needed (docs/SPEC.md §3-§5)."""
from datetime import timedelta
from types import SimpleNamespace as NS

import pytest

from app import pipeline
from app.models import (Application, Approval, AutomationLog, Company, Contact, Document, Education, EmailMessage,
                        IntegrationCredential, Opportunity, Project, Skill, UserProfile, utcnow)
from app.services import docgen, gmail, llm, policy, prompts, settings_store, storage

STATE = {"body": "Hola, soy estudiante de la UPV y trabajo con C# y .NET...", "reply": "INTERVIEW_REQUEST"}
RUN = NS(items_found=0, items_new=0, error=None)


def fake_structured(schema, system, document, task, bulk=False):
    if schema is prompts.EmailDraft:
        STATE.setdefault("tasks", []).append(task)
        b = STATE["body"]  # a list = one answer per attempt
        return prompts.EmailDraft(subject="Prácticas curriculares en backend", body=b.pop(0) if isinstance(b, list) else b)
    if schema is prompts.EmailClass:
        return prompts.EmailClass(category=STATE["reply"], summary="test", needs_reply=STATE["reply"] == "INTERVIEW_REQUEST")
    if schema is prompts.ReplyDraft:
        return prompts.ReplyDraft(body="Gracias, confirmaré personalmente la disponibilidad.")
    return schema()


class FakeGmail:
    def __init__(self):
        self.sent, self.inbound, self.loose, self.queries, self.mine = [], {}, {}, [], []

    def users(self):
        return self

    def messages(self):
        return self

    def threads(self):
        return self

    def send(self, userId, body):
        n = len(self.sent) + 1
        self.sent.append(body)
        return NS(execute=lambda: {"id": f"m{n}", "threadId": body.get("threadId", f"t{n}")})

    def get(self, userId, id, format):
        if id in self.loose:  # messages().get
            return NS(execute=lambda: self.loose[id])
        return NS(execute=lambda: {"messages": self.inbound.get(id, [])})

    def list(self, userId, q, maxResults):
        self.queries.append(q)
        if q.startswith("in:sent"):  # threads you started yourself in Gmail
            return NS(execute=lambda: {"messages": [{"id": f"s-{t}", "threadId": t} for t in self.mine]})
        return NS(execute=lambda: {"messages": [{"id": k, "threadId": v.get("threadId", k)} for k, v in self.loose.items()]})


def inbound(mid, frm, subject="Re: Prácticas", body="Hola"):
    import base64
    return {"id": mid, "snippet": body[:50], "payload": {"mimeType": "text/plain", "headers": [
        {"name": "From", "value": frm}, {"name": "Subject", "value": subject}, {"name": "Date", "value": "Tue, 24 Nov 2026 10:00:00 +0100"}],
        "body": {"data": base64.urlsafe_b64encode(body.encode()).decode()}}}


@pytest.fixture()
def world(db, monkeypatch):
    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setattr(docgen, "render_pdf", lambda html: b"%PDF-1.4\n" + html.encode())
    fake = FakeGmail()
    monkeypatch.setattr(gmail, "service", lambda db: fake)
    monkeypatch.setattr(gmail.time, "sleep", lambda s: None)
    db.add(IntegrationCredential(provider="gmail", account="me@gmail.com", encrypted_token="x"))
    db.add(UserProfile(full_name="Test Student", email="me@gmail.com", location="Valencia, Spain", university="UPV",
                       degree="Computer Engineering", languages=[{"name": "English", "level": "B2", "verified": True}],
                       interests=["Backend Development"], search_geography=[], links={"web": "https://me.dev"}, hints={}))
    db.add_all([Skill(name="C#", verified=True, source="cv"), Skill(name=".NET", verified=True, source="cv"),
                Project(id=1, name="TaskFlow API", description="REST API in C#", technologies=["C#", "PostgreSQL"], verified=True),
                Education(institution="UPV", degree="Computer Engineering", verified=True)])
    path, sha = storage.save(b"%PDF master cv", "master.pdf", read_only=False)
    db.add(Document(kind="MASTER_CV", language="es", filename="master.pdf", path=path, sha256=sha, size=14, is_master=True, meta={}))
    c = Company(name="Acme Software", normalized_name="acme software", domain="acme.test", website="https://acme.test",
                location="Valencia", industry="Software", evidence_urls=[], raw={}, tech_stack=[], category="SOFTWARE_SAAS",
                recommendation="WORTH_CONTACTING", fit_score=70,
                verification={"status": "VERIFIED", "confidence": 0.9, "size_bucket": "11-50",
                              "evidence": {"activity_evidence": "Acme Software builds custom software in Valencia"}})
    db.add(c)
    db.commit()
    assert c.stage == "NO_CONTACT"
    db.add(Contact(company_id=c.id, full_name="jobs@ mailbox", position="Published mailbox", email="jobs@acme.test",
                   email_status="VERIFIED", priority=1))
    db.commit()
    return NS(db=db, company=c, gmail=fake, master_path=path)


def test_company_goes_from_ready_to_replied(world, client):
    db, c = world.db, world.company
    assert c.stage == "READY"
    pipeline.mod_documents(db, RUN)  # drafts it and hands it to the policy gate
    app = db.query(Application).one()
    assert app.channel == "EMAIL" and app.job_id is None and app.draft["to"] == "jobs@acme.test"
    assert app.draft["language"] == "es" and "Test Student" in app.draft["body"]
    assert db.get(Document, app.cv_document_id).kind != "MASTER_CV" and open(world.master_path, "rb").read() == b"%PDF master cv"
    assert c.stage == "PENDING" and not world.gmail.sent  # not a favourite: waits for you
    ap = db.query(Approval).one()
    assert ap.status == "PENDING" and ap.payload["to"] == "jobs@acme.test" and ap.not_before is None

    res = client.post(f"/api/approvals/{ap.id}/approve", json={}).json()
    assert res["execution"]["status"] == "OK" and len(world.gmail.sent) == 1
    db.expire_all()
    assert db.get(Company, c.id).stage == "SENT"
    assert pipeline.submit_email(db, db.get(Application, app.id))["status"] in ("DUPLICATE", "APPROVAL_PENDING")
    assert len(world.gmail.sent) == 1  # retrying can never send twice

    world.gmail.inbound["t1"] = [inbound("in1", "Ana Prueba <ana@acme.test>", body="¿Te viene bien una entrevista esta semana?")]
    gmail.monitor(db)
    db.commit()
    db.expire_all()
    assert (db.get(Company, c.id).stage, db.get(Company, c.id).stage_reason) == ("REPLIED", "entrevista")
    assert db.query(Approval).filter_by(action_type="EMAIL_REPLY").one().status == "PENDING"  # never auto-sent
    assert db.query(AutomationLog).filter_by(external=True, outcome="OK").count() == 1


def test_favourite_is_scheduled_and_can_be_cancelled(world, client):
    db, c = world.db, world.company
    c.feedback = "FAVORITE"
    settings_store.put(db, "autosend_favorites", True)  # opt-in (off by default)
    db.commit()
    pipeline.mod_documents(db, RUN)
    ap = db.query(Approval).one()
    assert ap.status == "APPROVED" and ap.decided_at is None and ap.not_before is not None
    assert c.stage == "PENDING"
    pipeline.mod_approved_backlog(db, RUN)
    assert not world.gmail.sent  # inside the 60-minute window
    assert client.post(f"/api/approvals/{ap.id}/reject", json={"note": "not yet"}).status_code == 200
    db.expire_all()
    assert db.get(Company, c.id).stage == "DISCARDED"  # you cancelled it
    pipeline.mod_approved_backlog(db, RUN)
    assert not world.gmail.sent


def test_favourite_sends_after_the_window(world):
    db, c = world.db, world.company
    c.feedback = "FAVORITE"
    settings_store.put(db, "autosend_favorites", True)  # opt-in (off by default)
    db.commit()
    pipeline.mod_documents(db, RUN)
    ap = db.query(Approval).one()
    ap.not_before = utcnow() - timedelta(minutes=1)
    db.commit()
    pipeline.mod_approved_backlog(db, RUN)
    assert len(world.gmail.sent) == 1 and c.stage == "SENT"
    log = db.query(AutomationLog).filter_by(external=True, outcome="OK").one()
    assert log.data["approved_by_user"] is False  # recorded as sent by the rules, not by you


def test_one_followup_then_closed(world):
    db, c = world.db, world.company
    settings_store.put(db, "approved_domains", ["acme.test"])
    contact = db.query(Contact).one()
    app = Application(company_id=c.id, channel="EMAIL", status="SENT", contact_id=contact.id, applied_at=utcnow() - timedelta(days=9),
                      followup_at=utcnow() - timedelta(days=1), draft={"to": "jobs@acme.test", "subject": "Prácticas", "language": "es"})
    db.add(app)
    db.commit()
    pipeline.mod_followups(db, RUN)
    pipeline.mod_followups(db, RUN)
    fu = db.query(Approval).filter_by(action_type="EMAIL_SEND_FOLLOWUP").one()  # once, even on a trusted domain
    assert fu.status == "PENDING" and not world.gmail.sent
    fu.status = "REJECTED"
    db.commit()
    pipeline.mod_followups(db, RUN)
    assert app.followup_at is None and app.status == "SENT"
    app.applied_at = utcnow() - timedelta(days=15)
    db.commit()
    pipeline.mod_followups(db, RUN)
    assert app.status == "CLOSED" and c.stage == "CLOSED"


def test_manual_message_and_manual_send(world, client):
    db, c = world.db, world.company
    STATE["body"] = "Hola, soy estudiante de la UPV. Trabajo con C#. Mi web: https://me.dev. ¿Con quién puedo hablar?"
    try:
        r = client.post(f"/api/companies/{c.id}/manual-message", json={"channel": "LINKEDIN", "max_chars": 750}).json()
    finally:
        STATE["body"] = "Hola, soy estudiante de la UPV y trabajo con C# y .NET..."
    assert r["chars"] <= 750 and "me.dev" in r["text"]
    assert client.post(f"/api/companies/{c.id}/manual-sent", json={"channel": "LINKEDIN", "text": r["text"]}).status_code == 200
    db.expire_all()
    assert db.get(Company, c.id).stage == "SENT" and not world.gmail.sent


def test_bounces_pause_outreach_and_objection_closes_company(world):
    db, c = world.db, world.company
    contact = db.query(Contact).one()
    for i in range(2):
        app = Application(company_id=c.id, job_id=None, channel="EMAIL" if i == 0 else "MANUAL", status="SENT",
                          contact_id=contact.id, draft={})
        db.add(app)
        db.flush()
        db.add(gmail.EmailThread(gmail_thread_id=f"b{i}", application_id=app.id))
        world.gmail.inbound[f"b{i}"] = [inbound(f"bm{i}", "Mail Delivery Subsystem <mailer-daemon@googlemail.com>",
                                                subject="Delivery Status Notification (Failure)")]
    db.commit()
    gmail.monitor(db)
    assert settings_store.get(db, "outreach_paused") is True
    assert db.query(Contact).one().email_status == "INVALID"

    STATE["reply"] = "OBJECTION"
    try:
        app = db.query(Application).first()
        db.add(gmail.EmailThread(gmail_thread_id="o1", application_id=app.id))
        db.commit()
        world.gmail.inbound["o1"] = [inbound("om1", "boss@acme.test", body="Please do not contact us again.")]
        gmail.monitor(db)
        db.commit()
        assert db.query(Contact).one().do_not_contact is True
        assert db.query(EmailMessage).filter_by(classification="OBJECTION").count() == 1
        assert c.stage == "CLOSED"
    finally:
        STATE["reply"] = "INTERVIEW_REQUEST"


GOOD = "Hola, soy estudiante de la UPV y trabajo con C# y .NET..."


def test_truthfulness_guard_blocks_unverified_skills(world):
    db, c = world.db, world.company
    STATE["body"], STATE["tasks"] = "Soy experto en Kubernetes y AWS.", []
    try:
        with pytest.raises(docgen.Untruthful):
            pipeline.prepare(db, c)
    finally:
        STATE["body"] = GOOD
    assert len(STATE["tasks"]) == docgen.ATTEMPTS and "Do not name Kubernetes, AWS" in STATE["tasks"][-1]
    db.commit()
    assert db.query(Application).count() == 0  # nothing half-made is left behind


def test_draft_naming_something_you_lack_is_asked_again(world):
    db, c = world.db, world.company
    STATE["body"] = ["Me encanta vuestro trabajo en machine learning.", GOOD]
    try:
        app = pipeline.prepare(db, c)
    finally:
        STATE["body"] = GOOD
    assert app.draft["body"].startswith(GOOD) and app.status == "READY"


def test_one_company_that_cannot_be_drafted_does_not_block_the_rest(world):
    db, c = world.db, world.company
    c.feedback = "FAVORITE"  # first in the queue
    other = Company(name="Beta Soft", normalized_name="beta soft", domain="beta.es", website="https://beta.es",
                    location="Valencia", industry="Software", evidence_urls=[], raw={}, tech_stack=[],
                    category="SOFTWARE_SAAS", recommendation="WORTH_CONTACTING", fit_score=60, verification=c.verification)
    db.add(other)
    db.commit()
    db.add(Contact(company_id=other.id, full_name="hola@", position="Published mailbox", email="hola@beta.es",
                   email_status="VERIFIED", priority=1))
    db.commit()
    assert other.stage == "READY"
    STATE["body"] = ["Machine Learning"] * docgen.ATTEMPTS + [GOOD]  # Acme never works, Beta does
    run = NS(items_found=0, items_new=0, error=None)
    try:
        pipeline.mod_documents(db, run)
    finally:
        STATE["body"] = GOOD
    assert run.items_new == 1 and "Acme Software" in run.error
    assert [a.company_id for a in db.query(Application)] == [other.id]
    assert "draft_failed" in db.get(Company, c.id).raw  # next time it waits behind the others


def test_no_documents_without_verified_cv(db, monkeypatch):
    monkeypatch.setattr(llm, "structured", fake_structured)
    c = Company(name="X", normalized_name="x", evidence_urls=[], raw={})
    db.add(c)
    db.add(UserProfile(search_geography=[], interests=[], languages=[], links={}, hints={}))
    db.flush()
    o = Opportunity(company_id=c.id, category="POTENTIAL")
    db.add(o)
    db.commit()
    with pytest.raises(docgen.NotReady):
        docgen.general_cv(db, o)


def test_policy_never_schedules_followups_or_unverified_addresses(db):
    base = dict(destination="a@b.es", payload={}, idempotency_key="k")
    fav = {"favorite": True, "email_status": "VERIFIED"}
    settings_store.put(db, "autosend_favorites", True)  # opt-in (off by default)
    assert policy.decide(db, policy.Action(type="EMAIL_SEND_OUTREACH", context=fav, **base)).mode == "SCHEDULE"
    assert policy.decide(db, policy.Action(type="EMAIL_SEND_FOLLOWUP", context=fav, **base)).mode == "APPROVAL"
    unverified = {"favorite": True, "email_status": "PUBLISHED_UNVERIFIED"}
    assert policy.decide(db, policy.Action(type="EMAIL_SEND_OUTREACH", context=unverified, **base)).mode == "APPROVAL"
    assert policy.decide(db, policy.Action(type="EMAIL_SEND_OUTREACH", context={**fav, "prior_application": True},
                                           **base)).mode == "APPROVAL"


def test_worker_schedules_every_pipeline(db):
    from apscheduler.schedulers.background import BackgroundScheduler
    from app import worker
    s = BackgroundScheduler()
    worker._sync_schedules(s)
    assert {j.id for j in s.get_jobs()} == set(settings_store.defaults()["schedules"])


def test_worker_catches_up_on_missed_tasks(db):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app import worker
    from app.models import DiscoveryRun
    noon = datetime.now(ZoneInfo(worker.TZ)).replace(hour=12, minute=0)
    missed = worker.missed_today(noon)
    assert "discover_jobs" in missed and "gmail_monitor" not in missed  # 07:30 passed, 16:00 not yet
    db.add(DiscoveryRun(module="dataset", started_at=noon.astimezone(ZoneInfo("UTC")), status="OK"))
    db.commit()
    assert "discover_jobs" not in worker.missed_today(noon)  # already ran today


def test_screens_api(world, client):
    db, c = world.db, world.company
    pipeline.mod_documents(db, RUN)
    h = client.get("/api/home").json()
    assert h["stages"]["PENDING"] == 1 and h["to_approve"] == 1
    rows = client.get("/api/pipeline", params={"stage": "PENDING"}).json()
    assert [r["name"] for r in rows] == ["Acme Software"] and rows[0]["approval"]["status"] == "PENDING"
    ap_id = rows[0]["approval"]["id"]
    assert client.post(f"/api/approvals/{ap_id}/edit", json={"subject": "Prácticas", "body": "Texto revisado por mí, gracias."}).status_code == 200
    d = client.get(f"/api/pipeline/{c.id}").json()
    assert d["stage_label"] == "Por aprobar" and d["approvals"][0]["payload"]["body"] == "Texto revisado por mí, gracias."
    assert d["applications"][0]["draft"]["body"] == "Texto revisado por mí, gracias."


def test_gmail_disconnected_emails_wait_then_go(world, client, monkeypatch):
    db, c = world.db, world.company
    pipeline.mod_documents(db, RUN)
    ap = db.query(Approval).one()

    def expired(db):
        raise gmail.GmailNotConnected("invalid_grant: Token has been expired or revoked")
    monkeypatch.setattr(gmail, "service", expired)
    r = client.post(f"/api/approvals/{ap.id}/approve", json={}).json()
    assert r["execution"]["status"] == "DEFERRED" and not world.gmail.sent
    db.expire_all()
    assert db.get(Approval, ap.id).status == "APPROVED"  # not failed: it waits
    st = client.get("/api/gmail/status").json()
    assert st["ok"] is False and "revoked" in st["error"]
    assert client.get("/api/home").json()["gmail_error"]
    pipeline.mod_approved_backlog(db, RUN)  # still down: nothing is attempted
    assert not world.gmail.sent

    monkeypatch.setattr(gmail, "service", lambda db: world.gmail)  # you reconnected
    gmail.set_health(db, True)
    db.commit()
    pipeline.mod_approved_backlog(db, RUN)
    assert len(world.gmail.sent) == 1 and db.get(Approval, ap.id).status == "EXECUTED"


def test_notification_text_cannot_break_out():
    from app.services import notify
    x = notify.toast_xml('Acme"><script>', "a < b & c", "/bandeja")
    assert "<script>" not in x and "&lt;script&gt;" in x and "a &lt; b &amp; c" in x
    assert 'launch="http://localhost:3000/bandeja"' in x


def test_reply_in_a_new_thread_from_another_person_is_found(world):
    db, c = world.db, world.company
    contact = db.query(Contact).one()
    app = Application(company_id=c.id, channel="EMAIL", status="SENT", contact_id=contact.id, applied_at=utcnow(),
                      draft={"to": "jobs@acme.test", "subject": "Prácticas"})
    db.add(app)
    db.commit()
    m = inbound("x1", "Luis Ejemplo <luis@mail.acme.test>", subject="Candidatura recibida", body="Gracias, la estamos revisando.")
    m["threadId"] = "new-thread"
    world.gmail.loose["x1"] = m
    STATE["reply"] = "POSITIVE_REPLY"
    try:
        assert gmail.monitor(db)["new"] == 1
        assert gmail.monitor(db)["new"] == 0  # stored once
    finally:
        STATE["reply"] = "INTERVIEW_REQUEST"
    assert any("acme.test" in q for q in world.gmail.queries)
    db.expire_all()
    assert db.get(Application, app.id).status == "REPLIED" and db.get(Company, c.id).stage == "REPLIED"


def test_wrong_website_is_replaced_and_its_email_dropped(world, client, monkeypatch):
    db, c = world.db, world.company
    pipeline.mod_documents(db, RUN)  # a draft to jobs@acme.test waits for approval
    from app.api import discovery as api_disc
    researched = []
    monkeypatch.setattr(api_disc, "_research", lambda cid: researched.append(cid))
    assert client.post(f"/api/companies/{c.id}/website", json={"website": "no es web"}).status_code == 422
    r = client.post(f"/api/companies/{c.id}/website", json={"website": "www.acme-real.test/contacto"}).json()
    assert r == {"website": "https://acme-real.test", "previous": "acme.test"} and researched == [c.id]
    db.expire_all()
    co = db.get(Company, c.id)
    assert co.domain == "acme-real.test" and co.verification is None and co.stage == "NEW"
    assert db.query(Approval).one().status == "REJECTED" and not db.query(Application).count()
    assert not db.query(Contact).filter(Contact.email.like("%@acme.test")).count()
    from app import companies
    assert companies.identity_ok(co, "Otra cosa SL", "texto sin el nombre")  # you set it: trusted


def test_bounced_address_does_not_count_and_next_one_is_used(world):
    db, c = world.db, world.company
    db.add(Contact(company_id=c.id, full_name="info@ mailbox", position="Published mailbox", email="info@acme.test",
                   email_status="VERIFIED", priority=5))
    db.commit()
    settings_store.put(db, "approved_domains", ["acme.test"])  # sends straight away in this test
    db.commit()
    pipeline.mod_documents(db, RUN)
    app = db.query(Application).one()
    assert app.status == "SENT" and app.draft["to"] == "jobs@acme.test" and c.stage == "SENT"
    world.gmail.inbound["t1"] = [inbound("b1", "Mail Delivery Subsystem <mailer-daemon@googlemail.com>",
                                         subject="Delivery Status Notification (Failure)")]
    gmail.monitor(db)
    db.commit()
    db.expire_all()
    co = db.get(Company, c.id)
    assert (co.stage, co.stage_reason) == ("READY", "el correo anterior rebotó: se escribirá a otra dirección")
    pipeline.mod_documents(db, RUN)
    db.expire_all()
    app = db.query(Application).one()  # same record, new email to the next address
    assert app.draft["to"] == "info@acme.test" and app.status == "SENT" and len(world.gmail.sent) == 2


def test_email_from_a_favourite_contacted_another_way_is_found(world):
    db, c = world.db, world.company
    c.feedback = "FAVORITE"  # you applied through a job board, not from the app
    db.commit()
    m = inbound("e1", "Eva Demo <eva@acme.test>", subject="Prácticas de desarrollo", body="¿Nos envías tu CV actualizado?")
    m["threadId"] = "board"
    world.gmail.loose["e1"] = m
    STATE["reply"] = "INFO_REQUEST"
    try:
        assert gmail.monitor(db)["new"] == 1
    finally:
        STATE["reply"] = "INTERVIEW_REQUEST"
    assert any("category:primary" in q and "acme.test" in q for q in world.gmail.queries)
    db.expire_all()
    app = db.query(Application).one()
    assert app.channel == "MANUAL" and app.draft["channel"] == "OTHER" and app.status == "REPLIED"
    assert db.get(Company, c.id).stage == "REPLIED"


def test_already_contacted_another_way(world, client):
    db, c = world.db, world.company
    r = client.post(f"/api/companies/{c.id}/manual-sent", json={"channel": "OTHER", "text": "me inscribí por la bolsa de empleo"})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(Company, c.id).stage == "SENT"
    rows = client.get("/api/pipeline", params={"stage": "SENT"}).json()
    assert rows[0]["sent_via"] == "OTHER"
    assert client.post(f"/api/companies/{c.id}/manual-sent", json={"channel": "FAX"}).status_code == 422


def test_reply_to_an_email_you_wrote_from_gmail_reaches_the_inbox(world, client):
    db, c = world.db, world.company
    mine = inbound("s1", "Me <me@gmail.com>", subject="Solicitud de prácticas")
    mine["payload"]["headers"].append({"name": "To", "value": "Ana Prueba <ana@acme.test>"})
    world.gmail.inbound["own"] = [mine, inbound("r1", "Ana Prueba <ana@acme.test>", subject="RE: Solicitud de prácticas")]
    world.gmail.inbound["other"] = [inbound("r2", "Carlos Demo <carlos@unknown.test>", subject="Consulta sobre prácticas"), mine]  # answered
    world.gmail.inbound["quiet"] = [mine]  # not answered yet
    world.gmail.mine = ["own", "other", "quiet"]
    assert gmail.monitor(db)["new"] == 2
    assert gmail.monitor(db)["new"] == 0  # read once
    db.expire_all()
    app = db.query(Application).one()  # company known: recorded as contacted another way
    assert app.company_id == c.id and app.channel == "MANUAL" and db.get(Company, c.id).stage == "REPLIED"
    senders = {m["from_addr"] for m in client.get("/api/inbox").json()}
    assert senders == {"Ana Prueba <ana@acme.test>", "Carlos Demo <carlos@unknown.test>"}
    drafts = db.query(Approval).filter_by(action_type="EMAIL_REPLY").all()
    assert [a.destination for a in drafts] == ["ana@acme.test"]  # Carlos was already answered from Gmail


def test_approve_all_queues_then_the_worker_sends(world, client):
    db, c = world.db, world.company
    pipeline.mod_documents(db, RUN)
    row = client.get("/api/pipeline", params={"stage": "PENDING"}).json()[0]  # what «Aprobar todo» loops over
    assert row["approval"]["status"] == "PENDING"
    r = client.post(f"/api/approvals/{row['approval']['id']}/approve", json={"defer": True}).json()
    assert r["execution"]["status"] == "QUEUED" and not world.gmail.sent  # nothing leaves on the click itself
    pipeline.mod_approved_backlog(db, NS(items_found=0, items_new=0, error=None))
    assert len(world.gmail.sent) == 1
    db.expire_all()
    assert db.get(Company, c.id).stage == "SENT"


def test_cancelled_while_waiting_its_turn_is_not_sent(world, client, monkeypatch):
    db = world.db
    pipeline.mod_documents(db, RUN)
    ap = db.query(Approval).filter_by(action_type="EMAIL_SEND_OUTREACH").one()
    client.post(f"/api/approvals/{ap.id}/approve", json={"defer": True})
    db.expire_all()

    def you_cancel_meanwhile(db):  # the spacing wait between sends
        db.execute(Approval.__table__.update().where(Approval.id == ap.id).values(status="REJECTED"))
        db.commit()  # the cancel button commits in its own request
    monkeypatch.setattr(gmail, "_wait_spacing", you_cancel_meanwhile)
    pipeline.mod_approved_backlog(db, NS(items_found=0, items_new=0, error=None))
    db.expire_all()
    assert not world.gmail.sent and db.get(Approval, ap.id).status == "REJECTED"
