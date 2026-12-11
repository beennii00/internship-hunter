from app.models import Approval, AutomationLog, EmailStatus
from app.services import policy, settings_store
from app.services.policy import Action


def outreach(key="k1", to="hr@acme.es", **ctx):
    c = {"email_status": EmailStatus.VERIFIED, **ctx}
    return Action(type="EMAIL_SEND_OUTREACH", destination=to, payload={"to": to, "subject": "s", "body": "b"},
                  idempotency_key=key, context=c)


def trust(db, domain="acme.es"):
    settings_store.put(db, "approved_domains", [domain])
    db.commit()


def test_new_domain_needs_approval(db, fake_sender):
    r = policy.submit(db, outreach())
    assert r["status"] == "APPROVAL_REQUIRED" and not fake_sender
    assert db.query(Approval).one().payload["to"] == "hr@acme.es"


def test_auto_send_when_rules_hold_and_idempotent(db, fake_sender):
    trust(db)
    assert policy.submit(db, outreach())["status"] == "OK"
    assert policy.submit(db, outreach())["status"] == "DUPLICATE"
    assert len(fake_sender) == 1
    assert db.query(AutomationLog).filter_by(outcome="OK", external=True).count() == 1


def test_inferred_email_never_auto(db, fake_sender):
    trust(db)
    r = policy.submit(db, outreach(email_status=EmailStatus.INFERRED))
    assert r["status"] == "APPROVAL_REQUIRED" and not fake_sender


def test_do_not_contact_denied(db, fake_sender):
    trust(db)
    assert policy.submit(db, outreach(do_not_contact=True))["status"] == "DENIED"


def test_daily_limit_defers(db, fake_sender):
    trust(db)
    settings_store.put(db, "max_emails_per_day", 1)
    db.commit()
    policy.submit(db, outreach("a"))
    assert policy.submit(db, outreach("b"))["status"] == "DEFERRED"
    assert len(fake_sender) == 1


def test_kill_switch(db, fake_sender):
    trust(db)
    settings_store.put(db, "automation_paused", True)
    db.commit()
    assert policy.submit(db, outreach())["status"] == "APPROVAL_REQUIRED" and not fake_sender


def test_interview_acceptance_always_needs_approval(db):
    settings_store.put(db, "approved_domains", ["acme.es"])
    a = Action(type="INTERVIEW_ACCEPT", destination="hr@acme.es", payload={}, idempotency_key="i")
    assert policy.decide(db, a).mode == "APPROVAL"


def test_followup_stops_on_reply(db):
    a = Action(type="EMAIL_SEND_FOLLOWUP", destination="hr@acme.es", payload={}, idempotency_key="f",
               context={"inbound_reply": True})
    assert policy.decide(db, a).mode == "DENY"


def test_executor_failure_is_logged(db):
    trust(db)
    real = policy.EXECUTORS.get("EMAIL_SEND_OUTREACH")
    policy.EXECUTORS["EMAIL_SEND_OUTREACH"] = lambda db, p: 1 / 0
    try:
        r = policy.submit(db, outreach())
    finally:
        policy.EXECUTORS["EMAIL_SEND_OUTREACH"] = real
    assert r["status"] == "FAILED"
    assert db.query(AutomationLog).filter_by(outcome="FAILED").count() == 1


def test_approved_emails_still_respect_send_limits(db, fake_sender):
    settings_store.put(db, "max_emails_per_hour", 1)
    db.commit()
    for k in ("x1", "x2"):
        r = policy.submit(db, outreach(k, to="hr@new.es"))
        ap = db.get(Approval, r["approval_id"])
        ap.status = "APPROVED"
        db.commit()
        res = policy.execute_approval(db, ap)
    assert len(fake_sender) == 1 and res["status"] == "DEFERRED" and ap.status == "APPROVED"
