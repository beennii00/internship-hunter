
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import (AutomationLog)
from ..schemas import LogOut
from ..services import policy, settings_store

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("select 1"))
        db_ok = True
    except Exception:
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "database": db_ok,
            "integrations": get_settings().integrations()}


@router.get("/settings")
def read_settings(db: Session = Depends(get_db)):
    return settings_store.get_all(db)


@router.put("/settings/{key}")
def write_settings(key: str, body: dict, db: Session = Depends(get_db)):
    """body = {"value": ...}. Type must match the default's type."""
    defaults = settings_store.defaults()
    if key not in defaults:
        raise HTTPException(404, f"unknown setting {key}")
    value = body.get("value")
    if type(value) is not type(defaults[key]):
        raise HTTPException(422, f"{key} must be {type(defaults[key]).__name__}")
    settings_store.put(db, key, value)
    policy.log(db, "settings", "update", f"ajuste cambiado: {key}", data={"value": value})
    db.commit()
    return {"key": key, "value": value}


@router.get("/logs", response_model=list[LogOut])
def logs(external: bool | None = None, limit: int = 200, db: Session = Depends(get_db)):
    q = select(AutomationLog).order_by(AutomationLog.at.desc()).limit(min(limit, 1000))
    if external is not None:
        q = q.where(AutomationLog.external == external)
    return db.scalars(q).all()
