"""Endpoints for the company-centred screens (docs/SPEC.md §6): Inicio and Empresas."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import intel, stage
from ..db import get_db
from ..models import (Application, Approval, ApprovalStatus, Company, CompanySignal, Contact, EmailMessage, EmailThread,
                      Job, utcnow)
from ..services import gmail, policy, settings_store

router = APIRouter(prefix="/api", tags=["outreach"])
_OPEN = (ApprovalStatus.PENDING, ApprovalStatus.APPROVED)


def _cols(obj, skip=("raw",)) -> dict:
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns if c.name not in skip}


@router.get("/home")
def home(db: Session = Depends(get_db)):
    """'Qué hacer hoy': what needs you, and what the app will do on its own."""
    now = utcnow()
    count = lambda m, *w: db.scalar(select(func.count()).select_from(m).where(*w)) or 0  # noqa: E731
    stages = dict(db.execute(select(Company.stage, func.count()).group_by(Company.stage)).all())
    approved = list(db.scalars(select(Approval).where(Approval.status == ApprovalStatus.APPROVED)))
    aware = lambda d: d if d.tzinfo else d.replace(tzinfo=now.tzinfo)  # noqa: E731
    return {
        "stages": {s: stages.get(s, 0) for s in stage.STAGES},
        "to_approve": count(Approval, Approval.status == ApprovalStatus.PENDING, Approval.action_type == "EMAIL_SEND_OUTREACH"),
        "inbox_to_approve": count(Approval, Approval.status == ApprovalStatus.PENDING,
                                  Approval.action_type != "EMAIL_SEND_OUTREACH"),  # replies and follow-ups
        "scheduled": sum(1 for a in approved if a.not_before and aware(a.not_before) > now),
        "waiting_slot": sum(1 for a in approved if not a.not_before or aware(a.not_before) <= now),
        "sent_24h": policy._sent_count(db, now - timedelta(days=1)),
        "max_per_day": settings_store.get(db, "max_emails_per_day"),
        "replies_7d": count(EmailMessage, EmailMessage.direction == "IN", EmailMessage.created_at >= now - timedelta(days=7),
                            EmailMessage.classification.not_in(["BOUNCE", "AUTO_REPLY"])),
        "paused": settings_store.get(db, "automation_paused") or settings_store.get(db, "outreach_paused"),
        "gmail": (g := gmail.status(db))["connected"],
        "gmail_error": g["error"],  # set when Google withdrew the permission: sending is on hold
    }


@router.get("/pipeline")
def pipeline_list(stage: str | None = None, q: str | None = None, limit: int = 500, db: Session = Depends(get_db)):
    """Companies in one stage, in the order the app works on them (★ first)."""
    stmt = select(Company)
    if stage:
        stmt = stmt.where(Company.stage == stage)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(Company.name).like(like), func.lower(Company.location).like(like)))
    rank = {"HIGH_PRIORITY": 0, "WORTH_CONTACTING": 1}
    rows = sorted(db.scalars(stmt.limit(5000)), key=lambda c: (c.feedback != "FAVORITE", rank.get(c.recommendation or "", 2),
                                                                -(c.fit_score or 0), c.name))[:min(limit, 2000)]
    ids = [c.id for c in rows]
    aps = {}
    for a in db.scalars(select(Approval).where(Approval.company_id.in_(ids), Approval.status.in_(_OPEN),
                                               Approval.action_type == "EMAIL_SEND_OUTREACH")):
        aps[a.company_id] = {"id": a.id, "status": a.status, "not_before": a.not_before, "subject": a.payload.get("subject")}
    sent, via = {}, {}  # last time you wrote to them, and how (EMAIL, or FORM / LINKEDIN by hand)
    for a in db.scalars(select(Application).where(Application.company_id.in_(ids), Application.applied_at.is_not(None))
                        .order_by(Application.applied_at)):
        sent[a.company_id] = a.applied_at
        via[a.company_id] = (a.draft or {}).get("channel", "FORM") if a.channel == "MANUAL" else "EMAIL"
    out = []
    for c in rows:
        ct = intel.best_contact(db, c.id)
        out.append({"id": c.id, "name": c.name, "website": c.website, "location": c.location, "stage": c.stage,
                    "stage_reason": c.stage_reason, "favorite": c.feedback == "FAVORITE", "fit_score": c.fit_score,
                    "category": c.category, "email": ct.email if ct else None, "approval": aps.get(c.id),
                    "sent_at": sent.get(c.id), "sent_via": via.get(c.id),
                    "contact_form": (c.verification or {}).get("contact_form")})
    if stage in ("SENT", "REPLIED", "CLOSED"):  # what you wrote to most recently first
        out.sort(key=lambda r: str(r["sent_at"] or ""), reverse=True)
    return out


@router.get("/pipeline/{cid}")
def pipeline_company(cid: int, db: Session = Depends(get_db)):
    """Everything about one company on one page: who they are, why they fit, contacts, messages and history."""
    c = db.get(Company, cid) or _404()
    apps = list(db.scalars(select(Application).where(Application.company_id == cid).order_by(Application.id)))
    msgs = []
    for th in db.scalars(select(EmailThread).where(EmailThread.application_id.in_([a.id for a in apps]))):
        msgs += [_cols(m, ("raw",)) for m in db.scalars(select(EmailMessage).where(EmailMessage.thread_id == th.id))]
    msgs.sort(key=lambda m: str(m["sent_at"] or m["created_at"]))
    return {**_cols(c, ("raw",)), "stage_label": stage.LABEL.get(c.stage or "", ""),
            "best_email": (ct.email if (ct := intel.best_contact(db, cid)) else None),
            "jobs": [_cols(j, ("raw", "description", "dedupe_hash")) for j in
                     db.scalars(select(Job).where(Job.company_id == cid).order_by(Job.discovered_at.desc()))],
            "signals": [_cols(s) for s in db.scalars(select(CompanySignal).where(CompanySignal.company_id == cid))],
            "contacts": [_cols(x) for x in db.scalars(select(Contact).where(Contact.company_id == cid))],
            "applications": [_cols(a) for a in apps],
            "approvals": [_cols(a) for a in db.scalars(select(Approval).where(Approval.company_id == cid)
                                                       .order_by(Approval.id.desc()))],
            "messages": msgs}


class DraftEdit(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=20, max_length=10000)


@router.post("/approvals/{ap_id}/edit")
def edit_draft(ap_id: int, body: DraftEdit, db: Session = Depends(get_db)):
    """You rewrote the email: what you approve is exactly this text."""
    ap = db.get(Approval, ap_id) or _404()
    if ap.status not in _OPEN or not ap.action_type.startswith("EMAIL"):
        raise HTTPException(409, f"approval is {ap.status}")
    ap.payload = {**ap.payload, "subject": body.subject, "body": body.body}
    if ap.application_id and (app := db.get(Application, ap.application_id)) and app.channel == "EMAIL":
        app.draft = {**app.draft, "subject": body.subject, "body": body.body}
    policy.log(db, "approvals", "edit", f"texto editado por ti: {ap.destination}")
    db.commit()
    return _cols(ap)


def _404():
    raise HTTPException(404, "not found")
