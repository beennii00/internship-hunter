"""Central action policy. The ONLY path for actions with external effects.

decide()  -> AUTO | SCHEDULE | APPROVAL | DEFER | DENY, with reasons
submit()  -> applies the decision: executes, schedules, queues an approval, or logs a block
SCHEDULE = first email to a ★ favourite that passes every check: it is stored as an approval already approved, sent
after AUTOSEND_DELAY unless you cancel it (docs/SPEC.md §11.5).
execute_approval() -> runs an approval the user explicitly approved
Every step is written to automation_logs. idempotency_key is UNIQUE in automation_logs,
and the PENDING row is committed *before* the external call, so a retry can never repeat it.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Approval, ApprovalStatus, AutomationLog, EmailStatus, utcnow
from . import settings_store

# Types that can never run without a human, whatever the settings say.
ALWAYS_APPROVAL = {"EMAIL_REPLY", "EMAIL_SEND_FOLLOWUP", "INTERVIEW_ACCEPT", "OFFER_ACCEPT", "SALARY_NEGOTIATION",
                   "LEGAL_DECLARATION"}
AUTOSEND_DELAY = timedelta(minutes=60)
EMAIL_TYPES = {"EMAIL_SEND_OUTREACH", "EMAIL_SEND_FOLLOWUP", "EMAIL_REPLY", "EMAIL_SEND_TEST"}
SENDABLE_STATUSES = {EmailStatus.VERIFIED, EmailStatus.PUBLISHED_UNVERIFIED}

class NotSent(RuntimeError):
    """Raised by an executor when nothing left this machine (e.g. Gmail permission expired): the action is not
    failed, it waits and can run again later."""


# action_type -> fn(db, payload) -> dict result. Registered by services/gmail.py.
EXECUTORS: dict[str, Callable[[Session, dict], dict]] = {}


@dataclass
class Action:
    type: str
    destination: str  # email address or URL
    payload: dict  # exact data that will be sent
    idempotency_key: str
    reason: str = ""
    company_id: int | None = None
    opportunity_id: int | None = None
    application_id: int | None = None
    attachments: list = field(default_factory=list)  # [{document_id, sha256, filename}]
    # facts gathered by the caller, evaluated here:
    # email_status, do_not_contact, prior_application, followups_sent, inbound_reply,
    # days_since_last_send, favorite, unverified_personal_info
    context: dict = field(default_factory=dict)


@dataclass
class Decision:
    mode: str  # AUTO | SCHEDULE | APPROVAL | DEFER | DENY
    reasons: list[str]


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower().strip()


def _sent_count(db: Session, since) -> int:
    return db.scalar(
        select(func.count()).select_from(AutomationLog).where(
            AutomationLog.action.in_(EMAIL_TYPES), AutomationLog.outcome == "OK", AutomationLog.at >= since
        )
    ) or 0


def decide(db: Session, a: Action) -> Decision:
    s = settings_store.get_all(db)
    c = a.context
    deny, need, defer, soft = [], [], [], []  # soft: needs that a ★ favourite's scheduled auto-send replaces

    # hard denials
    if c.get("do_not_contact"):
        deny.append("pidió no ser contactado")
    if a.type in EMAIL_TYPES and c.get("email_status") == EmailStatus.INVALID:
        deny.append("dirección marcada como inválida")
    if deny:
        return Decision("DENY", deny)

    if a.type in ALWAYS_APPROVAL:
        need.append("siempre necesita tu aprobación")
    if s["automation_paused"]:
        need.append("todo está en pausa (botón de emergencia)")
    if not s["autonomy_enabled"]:
        soft.append("envío automático desactivado en Ajustes")
    if c.get("unverified_personal_info"):
        need.append("contiene datos personales sin verificar")

    if a.type in EMAIL_TYPES:
        now = utcnow()
        if s["outreach_paused"]:
            need.append("envíos en pausa por rebotes o errores")
        if _domain(a.destination) not in {d.lower() for d in s["approved_domains"]}:
            soft.append(f"primer correo a {_domain(a.destination)}")
        if a.type != "EMAIL_SEND_TEST" and c.get("email_status") not in SENDABLE_STATUSES:
            need.append("la dirección no está verificada")
        if s.get("gmail_health") and not s["gmail_health"].get("ok", True):
            defer.append("Gmail está desconectado: sale cuando lo reconectes")
        if _sent_count(db, now - timedelta(days=1)) >= s["max_emails_per_day"]:
            defer.append("límite diario de correos alcanzado")
        if _sent_count(db, now - timedelta(hours=1)) >= s["max_emails_per_hour"]:
            defer.append("límite de correos por hora alcanzado")

    if a.type == "EMAIL_SEND_OUTREACH" and c.get("prior_application"):
        need.append("ya le escribiste antes (posible duplicado)")

    if a.type == "EMAIL_SEND_FOLLOWUP":
        if c.get("inbound_reply"):
            deny.append("ya han respondido: no se hace seguimiento")
            return Decision("DENY", deny)
        if c.get("followups_sent", 0) >= s["max_followups"]:
            need.append("límite de seguimientos alcanzado")
        if c.get("days_since_last_send", 0) < s["followup_after_days"]:
            defer.append("aún es pronto para el seguimiento")

    if need:
        return Decision("APPROVAL", need + soft)
    if soft:
        if (a.type == "EMAIL_SEND_OUTREACH" and c.get("favorite") and s["autosend_favorites"]
                and c.get("email_status") == EmailStatus.VERIFIED):
            return Decision("SCHEDULE", ["★ favorita: sale sola en 60 minutos salvo que la canceles"])
        return Decision("APPROVAL", soft)
    if defer:
        return Decision("DEFER", defer)
    return Decision("AUTO", ["cumple todas las reglas de envío automático"])


def log(db: Session, module: str, action: str, message: str, *, level="INFO", data=None,
        external=False, outcome=None, idempotency_key=None) -> AutomationLog:
    row = AutomationLog(module=module, action=action, message=message, level=level, data=data or {},
                        external=external, outcome=outcome, idempotency_key=idempotency_key)
    db.add(row)
    return row


def _run(db: Session, a: Action, approved_by_user: bool) -> dict:
    if settings_store.get(db, "automation_paused"):
        log(db, "policy", a.type, "bloqueado: todo está en pausa", outcome="BLOCKED", external=True)
        db.commit()
        return {"status": "BLOCKED", "reason": "automation paused"}
    executor = EXECUTORS.get(a.type)
    if executor is None:
        return {"status": "NO_EXECUTOR", "reason": f"no executor registered for {a.type} yet"}

    entry = log(db, "policy", a.type, f"enviando a {a.destination}", external=True, outcome="PENDING",
                idempotency_key=a.idempotency_key,
                data={"approved_by_user": approved_by_user, "application_id": a.application_id})
    try:
        db.commit()  # claim the idempotency key BEFORE the external call
    except IntegrityError:
        db.rollback()
        return {"status": "DUPLICATE", "reason": "idempotency key already used"}

    try:
        result = executor(db, a.payload)
        entry.outcome, entry.data = "OK", {**entry.data, "result": result}
        db.commit()
        return {"status": "OK", "result": result}
    except NotSent as e:  # nothing was sent: release the key so the same action can run once this is fixed
        db.rollback()
        entry = db.get(AutomationLog, entry.id)
        entry.outcome, entry.idempotency_key, entry.message = "DEFERRED", None, f"no enviado: {e}"[:500]
        db.commit()
        return {"status": "DEFERRED", "reason": str(e)}
    except Exception as e:  # executor failure is recorded, never swallowed silently
        db.rollback()
        entry = db.get(AutomationLog, entry.id)
        entry.outcome, entry.level, entry.message = "FAILED", "ERROR", f"{type(e).__name__}: {e}"
        db.commit()
        return {"status": "FAILED", "reason": str(e)}


def submit(db: Session, a: Action) -> dict:
    d = decide(db, a)
    if d.mode == "DENY":
        log(db, "policy", a.type, "; ".join(d.reasons), outcome="BLOCKED", data={"destination": a.destination})
        db.commit()
        return {"status": "DENIED", "reasons": d.reasons}
    if d.mode == "DEFER":
        log(db, "policy", a.type, "; ".join(d.reasons), outcome="DEFERRED")
        db.commit()
        return {"status": "DEFERRED", "reasons": d.reasons}
    if d.mode in ("APPROVAL", "SCHEDULE"):
        existing = db.scalar(select(Approval).where(Approval.idempotency_key == a.idempotency_key))
        if existing:
            return {"status": "APPROVAL_PENDING", "approval_id": existing.id, "reasons": d.reasons}
        ap = Approval(action_type=a.type, destination=a.destination, company_id=a.company_id,
                      opportunity_id=a.opportunity_id, application_id=a.application_id,
                      payload=a.payload, attachments=a.attachments, reason=a.reason,
                      policy_reason="; ".join(d.reasons), idempotency_key=a.idempotency_key)
        if d.mode == "SCHEDULE":  # approved by the rules, not by you (decided_at stays empty); you can cancel it
            ap.status, ap.not_before = ApprovalStatus.APPROVED, utcnow() + AUTOSEND_DELAY
        db.add(ap)
        log(db, "policy", a.type, f"{'programado' if d.mode == 'SCHEDULE' else 'por aprobar'} ({a.destination}): "
            f"{'; '.join(d.reasons)}", outcome="QUEUED")
        db.commit()
        if d.mode == "SCHEDULE":
            return {"status": "SCHEDULED", "approval_id": ap.id, "send_at": ap.not_before.isoformat(), "reasons": d.reasons}
        return {"status": "APPROVAL_REQUIRED", "approval_id": ap.id, "reasons": d.reasons}
    return _run(db, a, approved_by_user=False)


def execute_approval(db: Session, ap: Approval) -> dict:
    """Runs exactly the stored payload. Caller must have set ap.status=APPROVED from a user request."""
    if ap.status != ApprovalStatus.APPROVED:
        raise ValueError("approval is not in APPROVED state")
    if ap.not_before and (ap.not_before if ap.not_before.tzinfo else ap.not_before.replace(tzinfo=utcnow().tzinfo)) > utcnow():
        return {"status": "SCHEDULED", "reason": "esperando sus 60 minutos para poder cancelarlo"}
    if ap.action_type in ("EMAIL_SEND_OUTREACH", "EMAIL_SEND_FOLLOWUP"):  # approved emails still respect send limits
        s = settings_store.get_all(db)
        now = utcnow()
        if s.get("gmail_health") and not s["gmail_health"].get("ok", True):
            return {"status": "DEFERRED", "reason": "Gmail está desconectado: sigue aprobado y saldrá cuando lo reconectes"}
        if s.get("outreach_paused"):  # bounce breaker: approved emails wait too (also «Aprobar todo»)
            return {"status": "DEFERRED", "reason": "envíos en pausa por rebotes: sigue aprobado y saldrá cuando la quites"}
        if (_sent_count(db, now - timedelta(days=1)) >= s["max_emails_per_day"]
                or _sent_count(db, now - timedelta(hours=1)) >= s["max_emails_per_hour"]):
            return {"status": "DEFERRED", "reason": "límite de envíos alcanzado: sigue aprobado y saldrá solo más tarde"}
    a = Action(type=ap.action_type, destination=ap.destination or "", payload={**ap.payload, "approval_id": ap.id},
               idempotency_key=ap.idempotency_key, application_id=ap.application_id)
    res = _run(db, a, approved_by_user=ap.decided_at is not None)
    if res["status"] == "OK":
        ap.status = ApprovalStatus.EXECUTED
    elif res["status"] in ("FAILED",):
        ap.status = ApprovalStatus.FAILED
    db.commit()
    return res
