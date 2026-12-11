from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Education, Experience, Project, Skill, UserProfile
from ..schemas import EducationIn, ExperienceIn, ProfileIn, ProfileOut, ProjectIn, SkillIn
from ..services import policy
from ..services.cv import CVParse

router = APIRouter(prefix="/api/profile", tags=["profile"])

KINDS: dict[str, tuple[type, type[BaseModel]]] = {
    "skills": (Skill, SkillIn),
    "experiences": (Experience, ExperienceIn),
    "projects": (Project, ProjectIn),
    "education": (Education, EducationIn),
}


def get_profile(db: Session) -> UserProfile:
    p = db.scalar(select(UserProfile))
    if p is None:
        raise HTTPException(500, "profile not seeded")
    return p


@router.get("", response_model=ProfileOut)
def read_profile(db: Session = Depends(get_db)):
    return get_profile(db)


@router.put("", response_model=ProfileOut)
def update_profile(body: ProfileIn, db: Session = Depends(get_db)):
    p = get_profile(db)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    policy.log(db, "profile", "update", "perfil actualizado")
    db.commit()
    return p


@router.post("/import-cv")
def import_cv(body: CVParse, db: Session = Depends(get_db)):
    """Writes a reviewed CV parse into the profile as verified (source=cv). Skips existing names."""
    p = get_profile(db)
    for f in ("full_name", "email", "phone", "location"):
        if getattr(body, f):
            setattr(p, f, getattr(body, f))
    if body.summary and not p.summary_en:
        p.summary_en = body.summary
    p.links = {**(p.links or {}), **body.links}
    if body.languages:
        p.languages = [{"name": l.name, "level": l.level, "verified": True} for l in body.languages]

    existing = {s.lower() for s in db.scalars(select(Skill.name))}
    added = {"skills": 0, "experiences": 0, "projects": 0, "education": 0}
    for s in body.skills:
        if s.name.lower() not in existing:
            db.add(Skill(**s.model_dump(), verified=True, source="cv"))
            existing.add(s.name.lower())
            added["skills"] += 1
    for model, items, key, kind in (
        (Experience, body.experiences, "title", "experiences"),
        (Project, body.projects, "name", "projects"),
        (Education, body.education, "institution", "education"),
    ):
        have = {getattr(r, key).lower() for r in db.scalars(select(model))}
        for it in items:
            if getattr(it, key).lower() not in have:
                db.add(model(**it.model_dump(), verified=True, source="cv"))
                added[kind] += 1
    policy.log(db, "profile", "import_cv", "datos del CV pasados al perfil", data=added)
    db.commit()
    return added


def _kind(kind: str):
    if kind not in KINDS:
        raise HTTPException(404, f"unknown section {kind}")
    return KINDS[kind]


def _row(obj) -> dict:
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


@router.get("/{kind}")
def list_items(kind: str, db: Session = Depends(get_db)):
    model, _ = _kind(kind)
    return [_row(r) for r in db.scalars(select(model).order_by(model.id))]


@router.post("/{kind}")
def create_item(kind: str, body: dict, db: Session = Depends(get_db)):
    model, schema = _kind(kind)
    data = _validate(schema, body)
    obj = model(**data, source="manual")
    db.add(obj)
    db.commit()
    return _row(obj)


@router.put("/{kind}/{item_id}")
def update_item(kind: str, item_id: int, body: dict, db: Session = Depends(get_db)):
    model, schema = _kind(kind)
    obj = db.get(model, item_id) or _404()
    for k, v in _validate(schema, body).items():
        setattr(obj, k, v)
    db.commit()
    return _row(obj)


@router.delete("/{kind}/{item_id}")
def delete_item(kind: str, item_id: int, db: Session = Depends(get_db)):
    model, _ = _kind(kind)
    db.delete(db.get(model, item_id) or _404())
    db.commit()
    return {"ok": True}


def _validate(schema: type[BaseModel], body: dict) -> dict:
    try:
        return schema.model_validate(body).model_dump()
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))


def _404():
    raise HTTPException(404, "not found")
