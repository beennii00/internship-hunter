from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Approval, ApprovalStatus, utcnow
from ..schemas import ApprovalOut, Decision
from ..services import policy, settings_store

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


@router.get("", response_model=list[ApprovalOut])
def list_approvals(status: str | None = "PENDING", db: Session = Depends(get_db)):
    q = select(Approval).order_by(Approval.created_at.desc())
    if status:
        q = q.where(Approval.status == status)
    from ..models import Company
    out = []
    for ap in db.scalars(q.limit(200)):
        row = ApprovalOut.model_validate(ap)
        row.company = (c := db.get(Company, ap.company_id)) and c.name if ap.company_id else None
        out.append(row)
    return out


@router.get("/{ap_id}", response_model=ApprovalOut)
def get_approval(ap_id: int, db: Session = Depends(get_db)):
    return db.get(Approval, ap_id) or _404()


@router.post("/{ap_id}/approve")
def approve(ap_id: int, body: Decision, db: Session = Depends(get_db)):
    ap = db.get(Approval, ap_id) or _404()
    if ap.status != ApprovalStatus.PENDING:
        raise HTTPException(409, f"approval is {ap.status}")
    if settings_store.get(db, "automation_paused"):
        raise HTTPException(409, "todo está en pausa: reanúdalo en Ajustes")
    ap.status, ap.decided_at, ap.decided_note = ApprovalStatus.APPROVED, utcnow(), body.note
    if body.trust_destination and ap.destination and "@" in ap.destination:
        domain = ap.destination.rsplit("@", 1)[-1].lower()
        if domain not in (current := settings_store.get(db, "approved_domains")):
            settings_store.put(db, "approved_domains", [*current, domain])
    policy.log(db, "approvals", "approve", f"aprobado por ti: {ap.destination}",
               data={"action_type": ap.action_type, "destination": ap.destination, "note": body.note})
    db.commit()
    if body.defer:
        return {"approval": ApprovalOut.model_validate(ap), "execution": {"status": "QUEUED"}}
    return {"approval": ApprovalOut.model_validate(ap), "execution": policy.execute_approval(db, ap)}


@router.post("/{ap_id}/reject", response_model=ApprovalOut)
def reject(ap_id: int, body: Decision, db: Session = Depends(get_db)):
    ap = db.get(Approval, ap_id) or _404()
    if ap.status not in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED):  # APPROVED = scheduled or waiting for a send slot
        raise HTTPException(409, f"approval is {ap.status}")
    ap.status, ap.decided_at, ap.decided_note = ApprovalStatus.REJECTED, utcnow(), body.note
    policy.log(db, "approvals", "reject", f"rechazado por ti: {ap.destination}", data={"note": body.note})
    db.commit()
    return ap


def _404():
    raise HTTPException(404, "not found")
