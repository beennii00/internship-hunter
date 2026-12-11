"""Gmail via the official API. Scopes: gmail.send + gmail.readonly (minimum for sending and reading replies).

Setup:  uv run python -m app.services.gmail auth     (opens Google's consent page in your browser)
Token:  stored Fernet-encrypted in integration_credentials; your Gmail password is never seen or stored.
Sending only happens through policy.EXECUTORS, i.e. after the autonomy policy allowed or you approved it."""
import base64
import hashlib
import json
import logging
import mimetypes
import re
import sys
import time
from datetime import timedelta
from email.message import EmailMessage as Mime
from email.utils import parsedate_to_datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (Application, AppStatus, AutomationLog, Contact, Document, EmailMessage, EmailStatus, EmailThread,
                      Followup, IntegrationCredential, UserProfile, utcnow)
from . import llm, policy, prompts, settings_store

log = logging.getLogger("gmail")
SCOPES = ["https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.readonly"]
BOUNCE_FROM = re.compile(r"mailer-daemon|postmaster|mail delivery", re.I)
BOUNCE_SUBJ = re.compile(r"delivery status notification|undeliverable|undelivered|returned mail|failure notice|no se ha podido entregar", re.I)


class GmailNotConnected(RuntimeError):
    pass


RECONNECT = "Ábrela y pulsa «Reconectar Gmail» (Inicio o Ajustes → Gmail y servicios)."


def set_health(db: Session, ok: bool, error: str | None = None) -> None:
    """Remembers whether Gmail works. When it stops working you get a notification once, and approved emails wait
    (policy.decide / execute_approval) instead of failing."""
    from . import notify
    cur = settings_store.get(db, "gmail_health") or {"ok": True}
    if cur.get("ok") == ok and (ok or cur.get("error") == error):
        return
    settings_store.put(db, "gmail_health", {"ok": ok, "error": error, "since": utcnow().isoformat()})
    if not ok and cur.get("ok", True):
        policy.log(db, "gmail", "disconnected", f"Gmail ha dejado de funcionar: {error}", level="ERROR")
        notify.send(db, "Gmail se ha desconectado", f"Los envíos están parados hasta que lo reconectes. {RECONNECT}")
    elif ok:
        policy.log(db, "gmail", "reconnected", "Gmail vuelve a funcionar")


def healthy(db: Session) -> bool:
    return (settings_store.get(db, "gmail_health") or {}).get("ok", True)


def _auth_problem(e: Exception) -> bool:
    """True when Google refused the permission (expired or revoked), not for a passing network error."""
    from google.auth.exceptions import RefreshError
    from googleapiclient.errors import HttpError
    return isinstance(e, (RefreshError, GmailNotConnected)) or (
        isinstance(e, HttpError) and e.resp.status in (401, 403) and b"ateLimitExceeded" not in (e.content or b""))  # not "too many requests"


def _fernet():
    from cryptography.fernet import Fernet
    try:
        return Fernet(get_settings().secret_key)
    except (ValueError, TypeError):
        raise GmailNotConnected("SECRET_KEY in .env is not a valid Fernet key (see docs/GUIDE.md)")


def auth() -> str:
    """Interactive OAuth (run from a terminal). Returns the connected address."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    cfg = get_settings()
    if not cfg.google_client_secrets_file.exists():
        raise GmailNotConnected(f"Missing OAuth client file: {cfg.google_client_secrets_file}")
    f = _fernet()
    creds = InstalledAppFlow.from_client_secrets_file(str(cfg.google_client_secrets_file), SCOPES).run_local_server(
        port=0, timeout_seconds=300)  # window closed or ignored: give up after 5 minutes
    from googleapiclient.discovery import build
    me = build("gmail", "v1", credentials=creds, cache_discovery=False).users().getProfile(userId="me").execute()["emailAddress"]
    from ..db import SessionLocal
    with SessionLocal() as db:
        row = db.scalar(select(IntegrationCredential).where(IntegrationCredential.provider == "gmail"))
        if row is None:
            row = IntegrationCredential(provider="gmail", account=me, encrypted_token="")
            db.add(row)
        row.account, row.scopes = me, SCOPES
        row.encrypted_token = f.encrypt(creds.to_json().encode()).decode()
        policy.log(db, "gmail", "connect", f"Gmail conectado: {me}", data={"scopes": SCOPES})
        set_health(db, True)
        db.commit()
    return me


def status(db: Session) -> dict:
    row = db.scalar(select(IntegrationCredential).where(IntegrationCredential.provider == "gmail"))
    h = settings_store.get(db, "gmail_health") or {}
    return {"connected": bool(row), "account": row.account if row else None, "ok": bool(row) and h.get("ok", True),
            "error": None if h.get("ok", True) else h.get("error"), "since": h.get("since"),
            "client_file": get_settings().google_client_secrets_file.exists()}


def service(db: Session):
    """Authorised Gmail client; refreshes and re-stores the token when needed."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    row = db.scalar(select(IntegrationCredential).where(IntegrationCredential.provider == "gmail"))
    if row is None:
        raise GmailNotConnected("Gmail is not connected. Run: uv run python -m app.services.gmail auth")
    f = _fernet()
    creds = Credentials.from_authorized_user_info(json.loads(f.decrypt(row.encrypted_token.encode())), SCOPES)
    if not creds.valid:
        if not creds.refresh_token:
            raise GmailNotConnected("el permiso de Gmail ha caducado")
        from google.auth.exceptions import RefreshError
        try:
            creds.refresh(Request())
        except RefreshError as e:  # Google withdrew the permission (every ~7 days while the app is in "Testing")
            raise GmailNotConnected(f"Google ha retirado el permiso de Gmail ({e})") from e
        row.encrypted_token = f.encrypt(creds.to_json().encode()).decode()
        db.commit()
    from googleapiclient.http import HttpRequest

    class Retrying(HttpRequest):  # Google's per-minute limit: reads wait (up to ~2 min) and retry instead of failing
        def execute(self, http=None, num_retries=0):  # sends never retry: a server error might have sent it already
            return super().execute(http=http, num_retries=num_retries or (7 if self.method == "GET" else 0))
    return build("gmail", "v1", credentials=creds, cache_discovery=False, requestBuilder=Retrying)


# ---------- send (policy executor) ----------
def _wait_spacing(db: Session) -> None:
    last = db.scalar(select(func.max(AutomationLog.at)).where(AutomationLog.action.like("EMAIL_SEND%"),
                                                               AutomationLog.outcome == "OK"))
    if last:
        last = last if last.tzinfo else last.replace(tzinfo=utcnow().tzinfo)
        gap = settings_store.get(db, "min_seconds_between_sends") - (utcnow() - last).total_seconds()
        if 0 < gap <= 300:
            time.sleep(gap)


def send(db: Session, payload: dict) -> dict:
    """payload: {to, subject, body, attachments:[{document_id, sha256, filename}], application_id?, gmail_thread_id?}"""
    try:
        svc = service(db)
    except GmailNotConnected as e:
        set_health(db, False, str(e)[:300])
        db.commit()
        raise policy.NotSent(f"Gmail desconectado: {e}") from e
    me = status(db)["account"]
    msg = Mime()
    msg["To"], msg["From"], msg["Subject"] = payload["to"], me, payload["subject"]
    msg.set_content(payload["body"])
    for a in payload.get("attachments", []):
        doc = db.get(Document, a["document_id"])
        data = Path(doc.path).read_bytes()
        if hashlib.sha256(data).hexdigest() != a["sha256"]:
            raise RuntimeError(f"attachment {doc.filename} changed after approval; not sent")
        mt = (mimetypes.guess_type(doc.filename)[0] or "application/octet-stream").split("/")
        msg.add_attachment(data, maintype=mt[0], subtype=mt[1], filename=doc.filename)
    _wait_spacing(db)
    if aid := payload.get("approval_id"):  # you may have cancelled it while it waited its turn
        from ..models import Approval
        if db.scalar(select(Approval.status).where(Approval.id == aid)) == "REJECTED":
            raise policy.NotSent("cancelado por ti antes de salir")
    body = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
    if payload.get("gmail_thread_id"):
        body["threadId"] = payload["gmail_thread_id"]
    try:
        sent = svc.users().messages().send(userId="me", body=body).execute()
    except Exception as e:
        if _auth_problem(e):  # Google refused the request itself: nothing was sent
            set_health(db, False, str(e)[:300])
            db.commit()
            raise policy.NotSent(f"Gmail desconectado: {e}") from e
        raise
    _record_sent(db, payload, sent)
    return {"gmail_message_id": sent["id"], "gmail_thread_id": sent.get("threadId")}


def _record_sent(db: Session, payload: dict, sent: dict) -> None:
    th = db.scalar(select(EmailThread).where(EmailThread.gmail_thread_id == sent["threadId"]))
    if th is None:
        th = EmailThread(gmail_thread_id=sent["threadId"], application_id=payload.get("application_id"),
                         subject=payload["subject"])
        db.add(th)
        db.flush()
    th.last_message_at = utcnow()
    db.add(EmailMessage(thread_id=th.id, gmail_message_id=sent["id"], direction="OUT", to_addr=payload["to"],
                        subject=payload["subject"], body_text=payload["body"], sent_at=utcnow()))
    if aid := payload.get("application_id"):
        app = db.get(Application, aid)
        app.email_thread_id = th.id
        if app.status not in (AppStatus.REPLIED, AppStatus.INTERVIEW, AppStatus.REJECTED, AppStatus.OFFER, AppStatus.CLOSED):
            app.status = AppStatus.SENT
        app.applied_at = app.applied_at or utcnow()
        app.followup_at = utcnow() + timedelta(days=settings_store.get(db, "followup_after_days"))
    db.flush()


for _t in ("EMAIL_SEND_OUTREACH", "EMAIL_SEND_FOLLOWUP", "EMAIL_REPLY", "EMAIL_SEND_TEST"):
    policy.EXECUTORS[_t] = send


# ---------- monitor ----------
def _body(part: dict) -> str:
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", "replace")
    for p in part.get("parts", []) or []:
        if t := _body(p):
            return t
    return ""


FREE_MAIL = {"gmail.com", "googlemail.com", "hotmail.com", "outlook.com", "live.com", "yahoo.com", "yahoo.es", "icloud.com"}


def _ingest(db: Session, th: EmailThread, m: dict, me: str, answered: bool = False) -> EmailMessage | None:
    """Stores one received Gmail message (once) and acts on it. None if it is ours or already stored."""
    if db.scalar(select(EmailMessage.id).where(EmailMessage.gmail_message_id == m["id"])):
        return None
    h = {x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])}
    if me in h.get("from", "").lower():
        return None  # our own message sent from another client
    when = parsedate_to_datetime(h["date"]) if h.get("date") else utcnow()
    msg = EmailMessage(thread_id=th.id, gmail_message_id=m["id"], direction="IN", from_addr=h.get("from"),
                       to_addr=h.get("to"), subject=h.get("subject"), snippet=m.get("snippet"),
                       body_text=_body(m["payload"])[:20000], sent_at=when)
    db.add(msg)
    db.flush()
    classify_and_act(db, th, msg, answered)
    return msg


def _contacted_domains(db: Session) -> dict[str, int]:
    """Domain of every company you wrote to (email or by hand) -> its latest application."""
    from ..models import Company
    out = {}
    for a in db.scalars(select(Application).where(Application.applied_at.is_not(None)).order_by(Application.applied_at)):
        c = db.get(Company, a.company_id)
        for d in {(c.domain or "") if c else "", (a.draft or {}).get("to", "").rsplit("@", 1)[-1]}:
            d = d.lower().strip()
            if d and "." in d and d not in FREE_MAIL:
                out[d] = a.id
    return out


NOREPLY = re.compile(r"no-?reply|newsletter|marketing|notifica|info@|news@|mailer", re.I)


def _picked_domains(db: Session, contacted: dict) -> dict[str, int]:
    """Domains of your ★ favourites and seeds that you have not written to from the app -> company id."""
    from ..models import Company
    out = {}
    for c in db.scalars(select(Company).where((Company.feedback == "FAVORITE") | (Company.is_seed.is_(True)))):
        d = (c.domain or "").lower()
        if d and "." in d and d not in FREE_MAIL and d not in contacted:
            out[d] = c.id
    return out


def _outside_application(db: Session, cid: int, hd: dict) -> Application:
    """A company you contacted another way (a job board, their portal, in person) wrote to you: recorded as
    'contacted by another way' so its reply has somewhere to go."""
    app = db.scalar(select(Application).where(Application.company_id == cid, Application.job_id.is_(None),
                                              Application.channel == "MANUAL"))
    if app is None:
        app = Application(company_id=cid, job_id=None, channel="MANUAL", analysis={})
        db.add(app)
    if app.status not in (AppStatus.REPLIED, AppStatus.INTERVIEW, AppStatus.OFFER, AppStatus.REJECTED):
        app.status = AppStatus.SENT
    app.applied_at = app.applied_at or (parsedate_to_datetime(hd["date"]) if hd.get("date") else utcnow())
    app.draft = app.draft or {"channel": "OTHER", "text": "Contacto por otra vía (detectado por su correo)"}
    db.flush()
    return app


MY_ASKS = ("in:sent newer_than:60d subject:(prácticas OR practicas OR internship OR becario OR candidatura OR "
           "bewerbung OR praktikum OR currículum OR curriculum)")


def _company_app(db: Session, to: str, hd: dict) -> int | None:
    """Application of the company whose domain is in these addresses (an outside one if you never wrote from the app)."""
    from ..models import Company
    for d in re.findall(r"@([\w.-]+)", to.lower()):
        parts = d.split(".")
        c = db.scalar(select(Company).where(Company.domain.in_([".".join(parts[i:]) for i in range(len(parts) - 1)])))
        if c:
            app = db.scalar(select(Application).where(Application.company_id == c.id, Application.applied_at.is_not(None))
                            .order_by(Application.applied_at.desc()))
            return (app or _outside_application(db, c.id, hd)).id
    return None


def _my_asks(db: Session, svc, me: str, count) -> None:
    """Replies to internship emails you wrote yourself from Gmail (outside the app): their threads get tracked."""
    seen = set()
    for ref in svc.users().messages().list(userId="me", q=MY_ASKS, maxResults=200).execute().get("messages", []):
        tid = ref["threadId"]
        if tid in seen or db.scalar(select(EmailThread.id).where(EmailThread.gmail_thread_id == tid)):
            continue
        seen.add(tid)
        msgs = svc.users().threads().get(userId="me", id=tid, format="full").execute().get("messages", [])
        heads = [{x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])} for m in msgs]
        if all(me in h.get("from", "").lower() for h in heads):
            continue  # no answer yet: looked at again next time
        mine = next((h for h in heads if me in h.get("from", "").lower()), heads[0])
        th = EmailThread(gmail_thread_id=tid, application_id=_company_app(db, mine.get("to", ""), mine),
                         subject=(mine.get("subject") or "")[:500])
        db.add(th)
        db.flush()
        for i, m in enumerate(msgs):  # you already answered it from Gmail: no reply draft
            count(_ingest(db, th, m, me, answered=any(me in h.get("from", "").lower() for h in heads[i + 1:])))
        th.last_message_at = utcnow()
        db.commit()


def monitor(db: Session) -> dict:
    """New messages in the threads we started, plus new emails from any company we contacted (they often answer
    from another person or an applicant-tracking system, in a new thread). Classifies them and applies the effects."""
    svc = service(db)
    me = status(db)["account"].lower()
    stats = {"new": 0, "bounces": 0}

    def count(msg):
        if msg:
            stats["new"] += 1
            stats["bounces"] += msg.classification == "BOUNCE"

    for th in db.scalars(select(EmailThread)):
        full = svc.users().threads().get(userId="me", id=th.gmail_thread_id, format="full").execute()
        for m in full.get("messages", []):
            count(_ingest(db, th, m, me))
        th.last_message_at = utcnow()
        db.commit()

    _my_asks(db, svc, me, count)
    domains = _contacted_domains(db)
    picked = _picked_domains(db, domains)  # ★ favourites and seeds you may have contacted outside the app
    searches = [(sorted(domains), ""), (sorted(picked), " category:primary")]  # no newsletters from your picks
    for names, extra in searches:
        for i in range(0, len(names), 15):  # Gmail search, 15 domains per query
            q = "newer_than:60d -in:sent" + extra + " from:(" + " OR ".join(names[i:i + 15]) + ")"
            for ref in svc.users().messages().list(userId="me", q=q, maxResults=100).execute().get("messages", []):
                if db.scalar(select(EmailMessage.id).where(EmailMessage.gmail_message_id == ref["id"])):
                    continue
                m = svc.users().messages().get(userId="me", id=ref["id"], format="full").execute()
                hd = {x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])}
                sender = hd.get("from", "").lower()
                dom = re.search(r"@([\w.-]+)", sender)
                match = lambda ds: next((v for d, v in ds.items() if dom and (dom.group(1) == d or dom.group(1).endswith("." + d))), None)  # noqa: E731
                aid = match(domains)
                if aid is None and (cid := match(picked)) is not None:
                    if NOREPLY.search(sender):
                        continue
                    aid = _outside_application(db, cid, hd).id
                if aid is None:
                    continue
                th = db.scalar(select(EmailThread).where(EmailThread.gmail_thread_id == m["threadId"]))
                if th is None:
                    th = EmailThread(gmail_thread_id=m["threadId"], application_id=aid, subject=(hd.get("subject") or "")[:500])
                    db.add(th)
                    db.flush()
                count(_ingest(db, th, m, me))
                th.last_message_at = utcnow()
                db.commit()
    set_health(db, True)  # every check worked: the permission is fine
    db.commit()
    return stats


def classify_and_act(db: Session, th: EmailThread, msg: EmailMessage, answered: bool = False) -> None:
    app = db.get(Application, th.application_id) if th.application_id else None
    contact = db.get(Contact, app.contact_id) if app and app.contact_id else None
    if BOUNCE_FROM.search(msg.from_addr or "") or BOUNCE_SUBJ.search(msg.subject or ""):
        msg.classification = th.classification = "BOUNCE"
        if contact:
            contact.email_status = EmailStatus.INVALID
        _bounce_breaker(db)
        _cancel_followups(db, app)
        if app and app.channel == "EMAIL" and app.status == AppStatus.SENT:
            app.status, app.outcome = AppStatus.CLOSED, "bounce"  # never arrived; stage.py treats it as not sent
        db.flush()
        from ..intel import best_contact
        from ..models import Company
        from . import notify
        who = db.get(Company, app.company_id) if app else None
        nxt = best_contact(db, app.company_id) if app else None
        policy.log(db, "gmail", "bounce", f"correo rebotado{f' ({who.name}: {contact.email})' if who and contact else ''}"
                   f"{f'; queda {nxt.email}' if nxt else ''}", level="WARN")
        if who:
            notify.send(db, f"El correo a {who.name} ha rebotado", f"{contact.email if contact else 'La dirección'} no existe o "
                        f"no admite correos. " + (f"Se le escribirá a {nxt.email}." if nxt else "Busca otra dirección en su ficha."),
                        "/empresas#READY" if nxt else "/empresas#NO_CONTACT")
        return
    try:
        c = llm.structured(prompts.EmailClass, prompts.CLASSIFY_SYSTEM, f"Subject: {msg.subject}\n\n{msg.body_text[:4000]}",
                           "Classify this reply.")
    except llm.LLMUnavailable:
        c = prompts.EmailClass(category="OTHER", summary="(not classified: local model unavailable)", needs_reply=True)
    msg.classification = th.classification = c.category
    _cancel_followups(db, app)  # any human reply stops follow-ups
    if app:
        app.status = {"INTERVIEW_REQUEST": AppStatus.INTERVIEW, "REJECTION": AppStatus.REJECTED}.get(
            c.category, AppStatus.REPLIED if c.category != "AUTO_REPLY" else app.status)
        app.notes = ((app.notes or "") + f"\n[{utcnow():%Y-%m-%d}] {c.category}: {c.summary}").strip()
    if c.category == "OBJECTION" and contact:
        contact.do_not_contact = True
    policy.log(db, "gmail", "reply", f"respuesta recibida ({c.category}): {c.summary}", data={"thread": th.id, "application_id": th.application_id})
    if c.category != "AUTO_REPLY":
        from ..models import Company
        from . import notify
        who = db.get(Company, app.company_id).name if app else (msg.from_addr or "Una empresa")
        notify.send(db, f"{who} te ha respondido", c.summary, "/bandeja")
    if c.needs_reply and not answered and c.category not in ("OBJECTION", "AUTO_REPLY", "REJECTION"):
        draft_reply(db, th, msg)


def draft_reply(db: Session, th: EmailThread, msg: EmailMessage) -> None:
    """Reply drafts always go to the approval queue (EMAIL_REPLY is never automatic)."""
    p = db.scalar(select(UserProfile))
    try:
        d = llm.structured(prompts.ReplyDraft, prompts.REPLY_SYSTEM, f"Received:\nSubject: {msg.subject}\n{msg.body_text[:4000]}",
                           f"Reply as {p.full_name}, in the same language as the received email.")
    except llm.LLMUnavailable:
        return
    to = re.search(r"[\w.+-]+@[\w.-]+", msg.from_addr or "")
    if not to:
        return
    policy.submit(db, policy.Action(
        type="EMAIL_REPLY", destination=to.group(0), application_id=th.application_id,
        idempotency_key=f"reply:{msg.gmail_message_id}", reason=f"Reply to: {msg.subject} ({msg.classification})",
        payload={"to": to.group(0), "subject": "Re: " + (msg.subject or ""), "body": f"{d.body}\n\n{p.full_name}",
                 "attachments": [], "application_id": th.application_id, "gmail_thread_id": th.gmail_thread_id}))


def _cancel_followups(db: Session, app: Application | None) -> None:
    if app:
        app.followup_at = None
        for f in db.scalars(select(Followup).where(Followup.application_id == app.id, Followup.status == "PENDING")):
            f.status = "CANCELLED"


def _bounce_breaker(db: Session) -> None:
    day = utcnow() - timedelta(days=1)
    bounces = db.scalar(select(func.count()).select_from(EmailMessage).where(
        EmailMessage.classification == "BOUNCE", EmailMessage.created_at >= day)) or 0
    errors = db.scalar(select(func.count()).select_from(AutomationLog).where(
        AutomationLog.action.like("EMAIL_SEND%"), AutomationLog.outcome == "FAILED", AutomationLog.at >= day)) or 0
    if bounces >= 2 or errors >= 3:  # the bounce being processed is already flushed, so it is counted
        settings_store.put(db, "outreach_paused", True)
        policy.log(db, "gmail", "breaker", f"envíos en pausa: {bounces} rebotes / {errors} errores en 24 h", level="WARN")


if __name__ == "__main__":
    if sys.argv[1:] == ["auth"]:
        print("Connected:", auth())
    else:
        print("usage: uv run python -m app.services.gmail auth")
