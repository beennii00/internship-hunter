import threading

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import intel, pipeline
from ..config import get_settings
from ..db import SessionLocal, get_db
from ..models import (Application, Company, Contact, EmailMessage, EmailThread, UserProfile, utcnow)
from ..services import docgen, gmail, llm, policy

router = APIRouter(prefix="/api", tags=["work"])


def _cols(o, skip=("raw",)):
    return {c.name: getattr(o, c.name) for c in o.__table__.columns if c.name not in skip}


def _404():
    raise HTTPException(404, "not found")


@router.post("/companies/{cid}/prepare")
def prepare(cid: int, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Drafts the email for one company in the background and hands it to the approval queue."""
    db.get(Company, cid) or _404()

    def job():
        with SessionLocal() as s:
            try:
                pipeline.submit_email(s, pipeline.prepare(s, s.get(Company, cid)))
            except (docgen.NotReady, llm.LLMUnavailable, ValueError) as e:
                policy.log(s, "applications", "prepare", f"no se pudo redactar (empresa #{cid}): {e}", level="ERROR")
                s.commit()
    bg.add_task(job)
    return {"started": True}


@router.post("/applications/{aid}/submit")
def submit(aid: int, db: Session = Depends(get_db)):
    a = db.get(Application, aid) or _404()
    try:
        return pipeline.submit_email(db, a)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ManualIn(BaseModel):
    channel: str = Field(pattern="^(FORM|LINKEDIN)$")
    max_chars: int = Field(750, ge=200, le=3000)


@router.post("/companies/{cid}/manual-message")
def manual_message(cid: int, body: ManualIn, db: Session = Depends(get_db)):
    """Text for a contact form / LinkedIn message (you paste it yourself; nothing is sent)."""
    c = db.get(Company, cid) or _404()
    try:
        text = docgen.manual_message(db, pipeline.company_opportunity(db, c), body.channel, body.max_chars)
    except (docgen.NotReady, llm.LLMUnavailable) as e:
        raise HTTPException(503, str(e))
    db.commit()
    return {"text": text, "chars": len(text)}


class ManualSentIn(BaseModel):
    channel: str = Field(pattern="^(FORM|LINKEDIN|OTHER)$")
    text: str = Field("", max_length=5000)
    url: str | None = Field(None, max_length=1000)


@router.post("/companies/{cid}/manual-sent")
def manual_sent(cid: int, body: ManualSentIn, db: Session = Depends(get_db)):
    """You sent it yourself: recorded, and the company moves to Enviada."""
    c = db.get(Company, cid) or _404()
    return _cols(pipeline.mark_manual_sent(db, c, body.channel, body.text, body.url))


# ---------- inbox & gmail ----------
@router.get("/inbox")
def inbox(db: Session = Depends(get_db)):
    q = (select(EmailMessage, EmailThread.application_id, Company.name)
         .join(EmailThread, EmailThread.id == EmailMessage.thread_id)
         .outerjoin(Application, Application.id == EmailThread.application_id)
         .outerjoin(Company, Company.id == Application.company_id)
         .where(EmailMessage.direction == "IN").order_by(EmailMessage.sent_at.desc()))
    return [{**_cols(m, ("raw", "body_text")), "body": (m.body_text or "")[:3000], "application_id": aid, "company": cn}
            for m, aid, cn in db.execute(q.limit(500))]


@router.get("/gmail/status")
def gmail_status(db: Session = Depends(get_db)):
    return {**gmail.status(db), "connecting": _connecting.is_set()}


_connecting = threading.Event()  # one Google window at a time


@router.post("/gmail/connect")
def gmail_connect():
    """Opens Google's permission page in your browser (same as the `gmail auth` command). The app never sees your
    password; Google hands back a token that is stored encrypted."""
    if _connecting.is_set():
        return {"started": False, "reason": "ya hay una ventana de Google abierta: termina allí"}
    if not get_settings().google_client_secrets_file.exists():
        raise HTTPException(400, "falta secrets/google_client.json (ver docs/GUIDE.md)")

    def run():
        try:
            gmail.auth()
        except Exception as e:  # closed the window, denied access...
            with SessionLocal() as s:
                policy.log(s, "gmail", "connect", f"no se pudo conectar Gmail: {e}"[:300], level="ERROR")
                s.commit()
        finally:
            _connecting.clear()
    _connecting.set()
    threading.Thread(target=run, daemon=True).start()
    return {"started": True}


class TestEmail(BaseModel):
    to: EmailStr


@router.post("/gmail/test")
def gmail_test(body: TestEmail, db: Session = Depends(get_db)):
    """Queues a test email to an address you choose (normally your own). Goes through the policy like everything else."""
    p = db.scalar(select(UserProfile))
    return policy.submit(db, policy.Action(
        type="EMAIL_SEND_TEST", destination=str(body.to), idempotency_key=f"test:{body.to}:{utcnow():%Y%m%d%H%M%S}",
        reason="Test email requested from Settings",
        payload={"to": str(body.to), "subject": "Internship Hunter test email",
                 "body": f"This is a test email sent by Internship Hunter for {p.full_name or 'you'}.", "attachments": []}))


class ContactIn(BaseModel):
    email: EmailStr
    source_url: str = ""


@router.post("/companies/{cid}/contacts")
def add_contact(cid: int, body: ContactIn, db: Session = Depends(get_db)):
    """An address you found yourself (company website, LinkedIn page...). Used first for that company."""
    c = db.get(Company, cid) or _404()
    email = body.email.strip().lower()
    ct = db.scalar(select(Contact).where(Contact.company_id == cid, Contact.email == email))
    if ct is None:
        ct = Contact(company_id=cid, full_name=f"{email} (added by you)", position="Added by you", email=email)
        db.add(ct)
    ct.email_status, ct.priority, ct.do_not_contact = "VERIFIED", 0, False
    ct.source_url = body.source_url or "added manually"
    db.flush()
    intel.analyze_company(db, c)
    policy.log(db, "companies", "contact_added", f"{c.name}: correo añadido por ti ({email})")
    db.commit()
    return _cols(ct)
