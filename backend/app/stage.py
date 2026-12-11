"""A company's stage (docs/SPEC.md §3): the one place that decides it.

Stages are recomputed automatically at every commit for each company whose data changed (the company itself, its
applications, approvals, contacts or jobs), so no caller has to remember to update them."""
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from .models import AppSetting, Application, AppStatus, Approval, ApprovalStatus, Company, Contact, Job

STAGES = ("NEW", "DISCARDED", "NO_CONTACT", "MANUAL", "READY", "PENDING", "SENT", "REPLIED", "CLOSED")
LABEL = {"NEW": "Nueva", "DISCARDED": "Descartada", "NO_CONTACT": "Sin contacto", "MANUAL": "Contacto manual",
         "READY": "Lista", "PENDING": "Por aprobar", "SENT": "Enviada", "REPLIED": "Respondió", "CLOSED": "Cerrada"}
_IN_PROGRESS = {AppStatus.QUALIFIED, AppStatus.READY, AppStatus.APPROVAL_REQUIRED, AppStatus.APPROVED}


def compute(db: Session, c: Company) -> tuple[str, str]:
    """(stage, reason in Spanish). The latest step wins: replies > sent > drafts > fit/contact checks."""
    from . import companies, intel
    every = [a for a in db.scalars(select(Application).where(Application.company_id == c.id)) if a.channel != "PORTAL"]
    apps = [a for a in every if a.outcome != "bounce"]  # a bounced email never reached them: not "sent"
    bounced = len(apps) < len(every)
    st = {a.status for a in apps}
    sent = st & {AppStatus.SENT, AppStatus.REPLIED, AppStatus.INTERVIEW, AppStatus.OFFER, AppStatus.REJECTED,
                 AppStatus.CLOSED}
    if sent and db.scalar(select(Contact.id).where(Contact.company_id == c.id, Contact.do_not_contact.is_(True))):
        return "CLOSED", "pidió no ser contactada"
    if st & {AppStatus.INTERVIEW, AppStatus.OFFER, AppStatus.REPLIED}:
        return "REPLIED", "entrevista" if AppStatus.INTERVIEW in st else "ha respondido"
    if AppStatus.REJECTED in st:
        return "CLOSED", "respondió que no"
    if AppStatus.SENT in st:
        return "SENT", "esperando respuesta"
    if AppStatus.CLOSED in st:
        return "CLOSED", "cerrada"
    for a in apps:
        if a.status in _IN_PROGRESS:
            ap = db.scalar(select(Approval).where(Approval.application_id == a.id).order_by(Approval.id.desc()))
            last = ap.status if ap else None
            if last != ApprovalStatus.REJECTED:
                if last == ApprovalStatus.APPROVED and ap.not_before and ap.decided_at is None:
                    from zoneinfo import ZoneInfo
                    at = (ap.not_before if ap.not_before.tzinfo else ap.not_before.replace(tzinfo=ZoneInfo("UTC")))
                    return "PENDING", f"★ programado: sale a las {at.astimezone(ZoneInfo('Europe/Madrid')):%H:%M}"
                return "PENDING", "aprobado, esperando hueco de envío" if last == ApprovalStatus.APPROVED else "mensaje redactado"
    if c.feedback == "IRRELEVANT":
        return "DISCARDED", "descartada por ti"
    if any(a.status in _IN_PROGRESS for a in apps):
        return "DISCARDED", "rechazaste el mensaje"
    if c.category == "RECRUITMENT_AGENCY":
        return "DISCARDED", "agencia de selección"
    fav = c.feedback == "FAVORITE"
    if c.category in companies.EXCLUDED and not fav:
        return "DISCARDED", {"NOT_TECH": "no es empresa tecnológica",
                             "IT_RETAIL_REPAIR": "tienda o reparación de informática"}.get(c.category, c.category)
    if (c.verification or {}).get("status") != "VERIFIED":
        return "NEW", "pendiente de verificar"
    if not fav and c.recommendation not in ("HIGH_PRIORITY", "WORTH_CONTACTING"):
        return "DISCARDED", f"encaja poco (puntuación {round(c.fit_score or 0)})"
    if not intel.reachable(db, c):
        return "DISCARDED", "fuera de Valencia y sin remoto desde España"
    if intel.best_contact(db, c.id):
        return "READY", "el correo anterior rebotó: se escribirá a otra dirección" if bounced else "tiene correo"
    if (c.verification or {}).get("contact_form"):
        return "MANUAL", "solo formulario de contacto"
    return "NO_CONTACT", "el correo rebotó: busca otra dirección" if bounced else "sin correo público"


def refresh(db: Session, c: Company) -> None:
    stage, reason = compute(db, c)
    if (c.stage, c.stage_reason) != (stage, reason):  # unchanged -> not dirty -> no endless refresh loop
        c.stage, c.stage_reason = stage, reason


# ---------- automatic recompute at commit ----------
_WATCHED = (Company, Application, Approval, Contact, Job)


@event.listens_for(Session, "after_flush")
def _collect(session, _ctx):
    ids = session.info.setdefault("stage_ids", set())
    for o in (*session.new, *session.dirty, *session.deleted):
        if isinstance(o, AppSetting) and o.key in ("outreach_areas",):  # changes who is reachable: recheck everyone
            session.info["stage_all"] = True
        if isinstance(o, _WATCHED):
            cid = o.id if isinstance(o, Company) else o.company_id
            if cid:
                ids.add(cid)


@event.listens_for(Session, "before_commit")
def _refresh(session):
    if session.info.get("stage_running"):
        return
    session.info["stage_running"] = True
    try:
        session.flush()
        ids = session.info.pop("stage_ids", set())
        if session.info.pop("stage_all", False):
            ids = set(session.scalars(select(Company.id)))
        for cid in ids:
            if c := session.get(Company, cid):
                refresh(session, c)
    finally:
        session.info["stage_running"] = False


@event.listens_for(Session, "after_rollback")
def _forget(session):
    session.info.pop("stage_ids", None)
    session.info.pop("stage_all", None)
