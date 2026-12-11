"""Outreach workflow, one company at a time (docs/SPEC.md §3, §5):
draft the email for a company in stage READY -> policy gate (approval, or a scheduled auto-send for ★ favourites)
-> send -> one follow-up -> close. Plus the module/pipeline registry used by the API and the scheduler."""
import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import intel
from .discovery import runner
from .models import (Application, AppStatus, Approval, ApprovalStatus, Company, Contact, DiscoveryRun, Document,
                     EmailThread, Followup, OppCategory, Opportunity, UserProfile, utcnow)
from .services import docgen, gmail, llm, policy, settings_store  # noqa: F401  (gmail registers the email executors)

log = logging.getLogger("pipeline")
SENT_LIKE = (AppStatus.SENT, AppStatus.REPLIED, AppStatus.INTERVIEW, AppStatus.REJECTED, AppStatus.OFFER, AppStatus.CLOSED)
RANK = {"HIGH_PRIORITY": 0, "WORTH_CONTACTING": 1}


def company_opportunity(db: Session, c: Company) -> Opportunity:
    """The company-level record the documents hang from (job_id is always None: we never apply to an ad)."""
    o = db.scalar(select(Opportunity).where(Opportunity.company_id == c.id, Opportunity.job_id.is_(None)))
    if o is None:
        o = Opportunity(company_id=c.id, job_id=None)
        db.add(o)
    o.category, o.fit_score, o.opportunity_score, o.analyzed_at = (OppCategory.POTENTIAL, c.fit_score,
                                                                  c.opportunity_score, utcnow())
    o.opportunity_explanation = "; ".join((c.verification or {}).get("opportunity_breakdown", []))
    db.flush()
    return o


def prepare(db: Session, c: Company) -> Application:
    """Draft only (no external effect): general CV + personal email to the company's best published address."""
    contact = intel.best_contact(db, c.id)
    if contact is None:
        raise ValueError(f"{c.name} has no usable email address")
    app = db.scalar(select(Application).where(Application.company_id == c.id, Application.job_id.is_(None),
                                              Application.channel == "EMAIL"))
    if app and app.status in SENT_LIKE and app.outcome != "bounce":
        return app  # never re-prepare something already sent
    opp = company_opportunity(db, c)
    cv, analysis = docgen.general_cv(db, opp)
    draft = docgen.outreach_email(db, opp, contact.email)  # may fail: the application is only touched once it worked
    if app and app.outcome == "bounce":  # the last address bounced: a new email to the next one
        app.outcome, app.applied_at, app.followup_at, app.email_thread_id = None, None, None, None
    if app is None:
        app = Application(company_id=c.id, job_id=None, channel="EMAIL", draft={}, analysis={})
        db.add(app)
    app.opportunity_id, app.cv_document_id, app.contact_id, app.analysis = opp.id, cv.id, contact.id, analysis
    app.draft, app.status = draft, AppStatus.READY
    if (c.raw or {}).get("draft_failed"):
        c.raw = {k: v for k, v in c.raw.items() if k != "draft_failed"}
    db.flush()
    policy.log(db, "applications", "prepare", f"{c.name}: correo redactado para {contact.email}",
               data={"application_id": app.id, "cv": cv.id})
    db.commit()
    return app


def submit_email(db: Session, app: Application) -> dict:
    """Hands a drafted email to the policy gate: approval queue, scheduled auto-send (★ favourites) or send."""
    if app.channel != "EMAIL" or not app.draft.get("body"):
        raise ValueError("no email draft for this application")
    contact = db.get(Contact, app.contact_id) if app.contact_id else None
    docs = [db.get(Document, app.cv_document_id)] if app.cv_document_id else []
    prior = db.scalar(select(Application.id).where(Application.company_id == app.company_id, Application.id != app.id,
                                                   Application.status.in_(SENT_LIKE)))
    company = db.get(Company, app.company_id)
    files = [{"document_id": d.id, "sha256": d.sha256, "filename": d.filename} for d in docs]
    res = policy.submit(db, policy.Action(
        type="EMAIL_SEND_OUTREACH", destination=app.draft["to"], idempotency_key=f"outreach:{app.id}:{app.draft['to']}",
        company_id=app.company_id, opportunity_id=app.opportunity_id, application_id=app.id,
        reason=f"Unsolicited internship email to {company.name}", attachments=files,
        payload={**{k: app.draft[k] for k in ("to", "subject", "body")}, "application_id": app.id, "attachments": files},
        context={"email_status": contact.email_status if contact else None, "favorite": company.feedback == "FAVORITE",
                 "do_not_contact": bool(contact and contact.do_not_contact), "prior_application": bool(prior)}))
    if res["status"] in ("APPROVAL_REQUIRED", "SCHEDULED"):
        app.status = AppStatus.APPROVAL_REQUIRED
    db.commit()
    if res["status"] == "SCHEDULED":
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from .services import notify
        at = datetime.fromisoformat(res["send_at"]).astimezone(ZoneInfo("Europe/Madrid"))
        notify.send(db, f"★ Correo programado a {company.name}", f"Sale solo a las {at:%H:%M}. Si quieres leerlo o "
                    "cancelarlo, ábrelo antes.", "/empresas#PENDING")
    return res


def mark_manual_sent(db: Session, c: Company, channel: str, text: str, url: str | None) -> Application:
    """You sent a message yourself (contact form / LinkedIn): recorded so the company moves to SENT."""
    app = db.scalar(select(Application).where(Application.company_id == c.id, Application.job_id.is_(None),
                                              Application.channel == "MANUAL"))
    if app is None:
        app = Application(company_id=c.id, job_id=None, channel="MANUAL", analysis={})
        db.add(app)
    app.status, app.applied_at, app.followup_at = AppStatus.SENT, utcnow(), None
    app.draft = {"channel": channel, "text": text, "url": url}
    db.flush()
    policy.log(db, "applications", "manual_sent", f"{c.name}: enviado por ti ({ {'FORM': 'formulario', 'LINKEDIN': 'LinkedIn'}.get(channel, 'otra vía') })",
               data={"application_id": app.id, "url": url})
    db.commit()
    return app


# ---------- modules ----------
def draft_capacity(db: Session) -> int:
    """Drafts waiting to go out never exceed one day's sending limit."""
    waiting = db.query(Approval).filter(Approval.action_type == "EMAIL_SEND_OUTREACH", Approval.status.in_(
        [ApprovalStatus.PENDING, ApprovalStatus.APPROVED])).count()
    ready = db.query(Application).filter(Application.status == AppStatus.READY, Application.channel == "EMAIL").count()
    return settings_store.get(db, "max_emails_per_day") - waiting - ready


def mod_documents(db: Session, run: DiscoveryRun, limit: int = 5) -> None:
    """Draft emails for companies in stage READY (★ favourites first) and hand each to the policy gate."""
    targets = sorted(db.scalars(select(Company).where(Company.stage == "READY")),  # ones that failed before go last
                     key=lambda c: ((c.raw or {}).get("draft_failed") or "", c.feedback != "FAVORITE",
                                    RANK.get(c.recommendation or "", 2), -(c.fit_score or 0)))
    waiting, made, cap = 0, 0, max(0, min(limit, draft_capacity(db)))
    for c in targets[:2 * cap]:  # failures don't block the rest, nor make a run endless
        if made >= cap:
            break
        run.items_found += 1
        try:
            waiting += submit_email(db, prepare(db, c))["status"] == "APPROVAL_REQUIRED"
            run.items_new += 1
            made += 1
        except (docgen.Untruthful, ValueError) as e:  # this company only (e.g. no usable address): the next one goes
            run.error = f"{c.name}: {e}"
            c.raw = {**(c.raw or {}), "draft_failed": utcnow().isoformat()}
            policy.log(db, "applications", "prepare", f"no se pudo redactar para {c.name}: {e}"[:300], level="WARN")
            db.commit()
        except (docgen.NotReady, llm.LLMUnavailable) as e:  # profile incomplete / AI down: stop, retry next run
            run.error = str(e)
            break
    if waiting:
        from .services import notify
        notify.send(db, f"{waiting} correo{'s' if waiting > 1 else ''} nuevo{'s' if waiting > 1 else ''} por aprobar",
                    "Léelos y apruébalos en Empresas → Por aprobar.", "/empresas#PENDING")


def mod_outreach(db: Session, run: DiscoveryRun) -> None:
    """Drafts left READY (e.g. edited by you) go to the policy gate."""
    for app in db.scalars(select(Application).where(Application.status == AppStatus.READY, Application.channel == "EMAIL")):
        run.items_found += 1
        run.items_new += submit_email(db, app)["status"] == "OK"


def mod_followups(db: Session, run: DiscoveryRun) -> None:
    """One polite follow-up (always approved by you) once followup_after_days pass without a reply;
    still no reply after twice that time -> the company is closed."""
    now = utcnow()
    days = settings_store.get(db, "followup_after_days")
    p = db.scalar(select(UserProfile))
    aware = lambda d: d if d.tzinfo else d.replace(tzinfo=now.tzinfo)  # noqa: E731
    for app in db.scalars(select(Application).where(Application.status == AppStatus.SENT)):
        if app.followup_at is None:
            if app.applied_at and aware(app.applied_at) < now - timedelta(days=2 * days):
                app.status, app.outcome = AppStatus.CLOSED, "no reply"
            continue
        if aware(app.followup_at) > now or app.channel != "EMAIL" or not app.draft.get("to"):
            continue
        key = f"followup:{app.id}:1"
        if existing := db.scalar(select(Approval).where(Approval.idempotency_key == key)):
            if existing.status not in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED):
                app.followup_at = None  # sent, rejected by you or failed: no second follow-up
            continue
        run.items_found += 1
        draft = docgen.followup_email(app.draft, p.full_name)
        db.add(Followup(application_id=app.id, due_at=app.followup_at, status="PENDING", draft=draft["body"],
                        reason="no reply yet"))
        thread = db.get(EmailThread, app.email_thread_id) if app.email_thread_id else None
        contact = db.get(Contact, app.contact_id) if app.contact_id else None
        r = policy.submit(db, policy.Action(
            type="EMAIL_SEND_FOLLOWUP", destination=draft["to"], idempotency_key=key,
            application_id=app.id, company_id=app.company_id, reason="Polite follow-up, no reply received",
            payload={**draft, "application_id": app.id, "attachments": [],
                     "gmail_thread_id": thread.gmail_thread_id if thread else None},
            context={"email_status": contact.email_status if contact else None, "followups_sent": 0,
                     "do_not_contact": bool(contact and contact.do_not_contact),
                     "days_since_last_send": (now - aware(app.applied_at)).days, "inbound_reply": False}))
        if r["status"] == "DENIED":
            app.followup_at = None
        run.items_new += r["status"] == "APPROVAL_REQUIRED"
    db.commit()


def mod_gmail(db: Session, run: DiscoveryRun) -> None:
    try:
        s = gmail.monitor(db)
    except Exception as e:
        db.rollback()
        if gmail._auth_problem(e):  # permission expired/revoked: remember it, warn once, don't retry three times
            gmail.set_health(db, False, str(e)[:300])
            db.commit()
            run.error = f"Gmail desconectado: {e}"[:500]
            return
        raise
    run.items_found, run.items_new = s["new"], s["new"]


def mod_approved_backlog(db: Session, run: DiscoveryRun) -> None:
    """Sends what you approved (and ★ favourites whose 60-minute window is over), within the send limits."""
    for ap in db.scalars(select(Approval).where(Approval.status == ApprovalStatus.APPROVED)):
        if ap.action_type in policy.EXECUTORS:
            run.items_found += 1
            run.items_new += policy.execute_approval(db, ap)["status"] == "OK"


def mod_daily_report(db: Session, run: DiscoveryRun) -> None:
    from .api.outreach import home
    o = {k: v for k, v in home(db).items() if not isinstance(v, dict)}
    policy.log(db, "report", "daily", "Resumen del día: " + ", ".join(f"{k}={v}" for k, v in o.items()), data=o)
    db.commit()


def register() -> None:
    from . import companies
    runner.MODULES.update({
        "company_seeds": (None, companies.mod_seeds), "company_expand": ("seed_expansion", companies.mod_expand),
        "company_verify": (None, companies.mod_verify), "company_score": (None, companies.mod_score),
        "signals": (None, intel.mod_signals), "contacts": (None, intel.mod_contacts), "analyze": (None, intel.mod_analyze),
        "documents": (None, mod_documents), "outreach": (None, mod_outreach), "followups": (None, mod_followups),
        "gmail_monitor": (None, mod_gmail), "approved_backlog": (None, mod_approved_backlog),
        "daily_report": (None, mod_daily_report),
    })
    runner.PIPELINES.update({  # names = schedule keys in Settings
        "discover_jobs": ["dataset", "ats_jobs", "aggregators", "expire", "score", "analyze"],
        "discover_companies": ["company_seeds", "startup_valencia", "company_expand", "google_maps", "company_verify",
                               "company_score"],  # Maps is secondary; everything is verified on its own site
        "verify_companies": ["company_verify", "contacts", "company_score", "analyze"],
        "research_contacts": ["company_verify", "contacts", "company_score", "analyze"],
        "analyze_opportunities": ["score", "signals", "company_score", "analyze"],
        "generate_documents": ["outreach", "documents"],  # leftover drafts first, then new ones
        "gmail_monitor": ["gmail_monitor"],
        "process_followups": ["followups"],
        "all": ["dataset", "startup_valencia", "ats_detect", "ats_jobs", "aggregators", "expire", "score",
                "signals", "contacts", "analyze"],
    })


register()
