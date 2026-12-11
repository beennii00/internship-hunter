import re
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..discovery import runner, text
from ..models import Company, Contact, DiscoveryRun, Job, utcnow
from ..services import policy

router = APIRouter(prefix="/api", tags=["discovery"])


def _cols(obj, skip=("raw",)) -> dict:
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns if c.name not in skip}


# ---------- runs & sources ----------


@router.get("/discovery/runs")
def list_runs(limit: int = 50, db: Session = Depends(get_db)):
    return [_cols(r) for r in db.scalars(select(DiscoveryRun).order_by(DiscoveryRun.id.desc()).limit(min(limit, 500)))]


@router.post("/discovery/run/{name}")
def start(name: str, bg: BackgroundTasks):
    if name in runner.PIPELINES:
        bg.add_task(runner.run_pipeline, name, SessionLocal)
    elif name in runner.MODULES:
        lock = runner._locks.get(name)
        if lock and lock.locked():
            raise HTTPException(409, f"{name} is already running")
        bg.add_task(runner.run, name, SessionLocal)
    else:
        raise HTTPException(404, f"unknown module; use one of {sorted([*runner.MODULES, *runner.PIPELINES])}")
    return {"started": name}


# ---------- companies ----------
@router.get("/companies")
def companies(q: str | None = None, classification: str | None = None, has_jobs: bool | None = None,
              area: str | None = None, category: str | None = None, recommendation: str | None = None,
              min_fit: float | None = None, min_opp: float | None = None, seeds_only: bool = False,
              feedback: str | None = None, has_email: bool | None = None, limit: int = 300,
              db: Session = Depends(get_db)):
    jobs = (select(Job.company_id, func.count().label("n")).where(Job.status == "OPEN").group_by(Job.company_id).subquery())
    stmt = select(Company, func.coalesce(jobs.c.n, 0)).outerjoin(jobs, jobs.c.company_id == Company.id)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(Company.name).like(like), func.lower(Company.industry).like(like),
                              func.lower(Company.location).like(like)))
    if classification:
        stmt = stmt.where(Company.classification == classification)
    if has_jobs is not None:
        stmt = stmt.where((func.coalesce(jobs.c.n, 0) > 0) if has_jobs else (func.coalesce(jobs.c.n, 0) == 0))
    stmt = stmt.order_by(Company.opportunity_score.desc().nulls_last(), Company.fit_score.desc().nulls_last(),
                         Company.name).limit(5000 if area else min(limit, 2000))  # filter by area before limiting
    emailable = _emailable(db)
    filtering = any(x is not None and x != "" and x is not False for x in
                    (category, recommendation, min_fit, min_opp, seeds_only or None, feedback, has_email))
    if filtering:
        stmt = stmt.limit(None).limit(5000)
    out = []
    for c, n in db.execute(stmt):
        kind = company_area(c.location)
        if area and kind != area:  # VALENCIA | SPAIN (rest of Spain) | UNKNOWN
            continue
        email = c.id in emailable
        if ((category and c.category != category) or (recommendation and c.recommendation != recommendation)
                or (min_fit is not None and (c.fit_score or 0) < min_fit)
                or (min_opp is not None and (c.opportunity_score or 0) < min_opp)
                or (seeds_only and not c.is_seed) or (feedback and c.feedback != feedback)
                or (has_email is not None and email != has_email)):
            continue
        out.append({**_cols(c, ("raw", "description", "verification")), "open_jobs": n, "area": kind,
                    "has_email": email, "verified": bool((c.verification or {}).get("status") == "VERIFIED")})
    return out[:min(limit, 2000)]


def company_area(location: str | None) -> str:
    loc = location or ""
    if text.VALENCIA.search(text._t(loc)) or re.search(r"\b46\d{3}\b", loc):  # 46xxx = Valencia province postcodes
        return "VALENCIA"
    return "SPAIN" if text.SPAIN.search(text._t(loc)) else "UNKNOWN"


def _emailable(db: Session) -> set[int]:
    """Companies with a published address suitable for an application (same rule as outreach)."""
    from ..intel import NOT_FOR_APPLICATIONS
    rows = db.execute(select(Contact.company_id, Contact.email).where(
        Contact.email.is_not(None), Contact.do_not_contact.is_(False),
        Contact.email_status.in_(["VERIFIED", "PUBLISHED_UNVERIFIED"])))
    return {cid for cid, e in rows if not NOT_FOR_APPLICATIONS.search(e.split("@")[0])}


@router.get("/companies/export.csv")
def export_companies(db: Session = Depends(get_db)):
    import csv
    import io
    from fastapi.responses import Response
    emailable = _emailable(db)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["name", "website", "location", "category", "status", "recommendation", "company_fit", "opportunity_evidence",
                "seed", "feedback", "has_email", "verified", "activity", "similar_to", "sources"])
    for c in db.scalars(select(Company).order_by(Company.fit_score.desc().nulls_last(), Company.name)):
        v = c.verification or {}
        w.writerow([c.name, c.website, c.location, c.category, c.classification, c.recommendation, c.fit_score,
                    c.opportunity_score, bool(c.is_seed), c.feedback, c.id in emailable, v.get("status") == "VERIFIED",
                    v.get("activity"), "; ".join(f"{x['seed']}: {x['reason']}" for x in (c.similar_to or [])),
                    " ".join(v.get("sources", []) or c.evidence_urls or [])])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=companies.csv"})


class SeedIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    website: HttpUrl | None = None


@router.post("/companies/seed")
def add_seed(body: SeedIn, db: Session = Depends(get_db)):
    """Adds (or marks) a seed company. Its website is verified before it shapes discovery."""
    c, _ = runner.upsert_company(db, name=body.name, source="seed", website=str(body.website) if body.website else None,
                                 evidence="seed added by you")
    c.is_seed = True
    policy.log(db, "companies", "seed_add", f"nueva semilla: {c.name}")
    db.commit()
    return _cols(c)


@router.delete("/companies/{cid}/seed")
def remove_seed(cid: int, db: Session = Depends(get_db)):
    c = db.get(Company, cid) or _404()
    c.is_seed = False
    db.commit()
    return _cols(c)


class FeedbackIn(BaseModel):
    feedback: str | None = Field(None, pattern="^(FAVORITE|IRRELEVANT)$")


@router.post("/companies/{cid}/feedback")
def set_feedback(cid: int, body: FeedbackIn, db: Session = Depends(get_db)):
    """FAVORITE: used as a discovery anchor like a seed. IRRELEVANT: never contacted; similar companies penalised."""
    from .. import companies as engine
    c = db.get(Company, cid) or _404()
    c.feedback = body.feedback
    engine.classify(db, c)
    policy.log(db, "companies", "feedback", f"{c.name}: {({'FAVORITE': 'marcada como ★ favorita', 'IRRELEVANT': 'descartada por ti'}).get(body.feedback or '', 'sin marca')}")
    db.commit()
    return _cols(c)


def _research(cid: int) -> None:
    """Reads the company's website, looks for a published email and rescores it (background task)."""
    from .. import companies as engine, intel
    from ..services import llm
    with SessionLocal() as db:
        c = db.get(Company, cid)
        try:
            engine.verify(db, c)
            intel.find_contacts(db, c) if c.website else None
            intel.analyze_company(db, c)
            policy.log(db, "companies", "verify", f"{c.name}: web verificada ({(c.verification or {}).get('status')})")
        except llm.LLMUnavailable as e:
            db.rollback()
            policy.log(db, "companies", "verify", f"{c.name}: {e}", level="ERROR")
        except Exception as e:
            db.rollback()
            policy.log(db, "companies", "verify", f"{c.name}: {type(e).__name__}: {e}"[:300], level="ERROR")
        db.commit()


@router.post("/companies/{cid}/verify")
def verify_company(cid: int, bg: BackgroundTasks):
    bg.add_task(_research, cid)
    return {"started": True}


class WebsiteIn(BaseModel):
    website: str = Field(min_length=4, max_length=500)


@router.post("/companies/{cid}/website")
def set_website(cid: int, body: WebsiteIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """The app found the wrong website: you give the right one. What came from the wrong site (its addresses, its
    description, an unsent email to it) is dropped, and the company is read again from the new site."""
    from .. import companies as engine
    from ..models import Application, AppStatus, Approval, ApprovalStatus
    c = db.get(Company, cid) or _404()
    site = body.website.strip()
    site = engine.main_site(site if site.startswith("http") else f"https://{site}")
    dom = text.domain_of(site)
    if not dom or "." not in dom:
        raise HTTPException(422, "Eso no parece una dirección web (p. ej. https://empresa.com)")
    if other := db.scalar(select(Company).where(Company.domain == dom, Company.id != c.id)):
        raise HTTPException(409, f"Esa web ya es de «{other.name}» en tu lista")
    old = c.domain
    if old and old != dom:
        on_old = lambda addr: (addr or "").lower().rsplit("@", 1)[-1] in (old,) or (addr or "").lower().endswith("." + old)  # noqa: E731
        for ct in db.scalars(select(Contact).where(Contact.company_id == cid)):
            if on_old(ct.email) and ct.position != "Added by you":
                db.delete(ct)
        for ap in db.scalars(select(Approval).where(Approval.company_id == cid, Approval.status.in_(
                [ApprovalStatus.PENDING, ApprovalStatus.APPROVED]))):
            if on_old(ap.destination):
                ap.status, ap.decided_at, ap.decided_note = ApprovalStatus.REJECTED, utcnow(), "la web era otra: correo descartado"
        for a in db.scalars(select(Application).where(Application.company_id == cid, Application.status.in_(
                [AppStatus.QUALIFIED, AppStatus.READY, AppStatus.APPROVAL_REQUIRED, AppStatus.APPROVED]))):
            if on_old((a.draft or {}).get("to")):
                db.delete(a)  # never sent: a new email is drafted for the right address
    c.website, c.domain, c.raw = site, dom, {**(c.raw or {}), "website_set_by_you": dom}
    c.verification, c.verified_at, c.description, c.careers_url, c.category, c.tech_stack = None, None, None, None, None, []
    policy.log(db, "companies", "website", f"{c.name}: web corregida por ti ({old or 'ninguna'} → {dom})")
    db.commit()
    bg.add_task(_research, cid)
    return {"website": site, "previous": old}


# ---------- jobs ----------


def _ingest_manual(db: Session, c: Company, item: dict) -> bool:
    h = text.job_hash(c.name, item["title"], item["location"])
    canon = text.canonical_url(item["url"])
    if db.scalar(select(Job).where(or_(Job.dedupe_hash == h, Job.canonical_url == canon))):
        return False
    d = item["description"]
    db.add(Job(company_id=c.id, title=item["title"], url=item["url"], canonical_url=canon, location=item["location"],
               description=d, technologies=text.technologies(f"{item['title']} {d}"),
               modality=text.modality(item["location"], d, item["remote"]), classification=text.classify(item["title"], d),
               source_key="manual", dedupe_hash=h, raw={}))
    db.flush()
    return True


def _404():
    raise HTTPException(404, "not found")


class BulkCompanies(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


@router.post("/companies/bulk")
def add_companies_bulk(body: BulkCompanies, db: Session = Depends(get_db)):
    """One company per line: 'Name' or 'Name, https://site'. Missing websites are looked up (web search or
    Google Maps if configured); careers page, job board and contacts follow in the next discovery runs."""
    import re as _re
    from ..config import get_settings
    from ..discovery import sources
    cfg = get_settings()
    out = []
    for line in [l.strip() for l in body.text.splitlines() if l.strip()][:60]:
        m = _re.search(r"(https?://\S+|\b[\w-]+\.(?:com|es|net|org|io|eu|tech|ai|app|dev)\b\S*)", line)
        site = m.group(1) if m else None
        name = _re.sub(r"[,;\t]+$", "", (line[:m.start()] if m else line)).strip(" ,;-\t") or (text.domain_of(site) or line)
        if site and not site.startswith("http"):
            site = "https://" + site
        how = "given"
        try:
            if not site and cfg.search_provider == "tavily" and cfg.search_api_key:
                site, how = sources.find_website(name, cfg.search_api_key), "web search"
            if not site and cfg.google_maps_api_key:
                hits = sources.google_places(f"{name} Valencia", cfg.google_maps_api_key)
                site, how = (hits[0]["website"] if hits else None), "Google Maps"
        except Exception as e:
            how = f"lookup failed: {e}"[:80]
        c, new = runner.upsert_company(db, name=name, source="manual", website=site, evidence="added by you")
        if not new and c.name != name:  # your name wins over a name guessed from a web page
            c.name, c.normalized_name = name, text.norm_company(name)
        out.append({"name": c.name, "website": c.website, "new": new, "website_from": how if site else "not found"})
    policy.log(db, "discovery", "companies_bulk", f"{sum(o['new'] for o in out)} empresas nuevas de {len(out)} añadidas a mano")
    db.commit()
    return out


# ---------- paste a job ad (LinkedIn, InfoJobs...) ----------
class PastedJob(BaseModel):
    text: str = Field(min_length=80, max_length=60000)
    url: HttpUrl | None = None


@router.post("/jobs/paste")
def paste_job(body: PastedJob, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """You copy a job ad (Ctrl+A, Ctrl+C) from any site and paste it here. The app never visits that site: the AI
    reads the pasted text, saves the job and the company, flags recruitment agencies, and marks the company as a
    favourite so it is prepared first."""
    import hashlib
    from .. import companies as engine, intel
    from ..services import llm, prompts
    clean, removed = llm.sanitize(body.text)
    try:
        ad = llm.structured(prompts.JobAd, prompts.JOBAD_SYSTEM, clean[:15000], "Extract this job ad.")
    except llm.LLMUnavailable as e:
        raise HTTPException(503, str(e))
    hay = text.norm(clean)
    if not ad.company_name.strip() or text.norm(ad.company_name) not in hay:
        raise HTTPException(422, "The company name was not found in the pasted text. Copy the whole ad (Ctrl+A, Ctrl+C).")
    site = ad.company_website.strip()
    dom = text.domain_of(site) if site else None
    website = f"https://{dom}" if dom and dom in clean.lower() else None  # only a website that is really in the ad
    source_url = str(body.url) if body.url else "pasted job ad"
    publisher, _ = runner.upsert_company(db, name=ad.company_name.strip(), source="job_paste", website=website,
                                         evidence=source_url)
    hiring = publisher
    if ad.is_recruitment_agency:
        publisher.category = "RECRUITMENT_AGENCY"
        publisher.verification = {**(publisher.verification or {}), "status": "VERIFIED", "category": "RECRUITMENT_AGENCY",
                                  "activity": "Recruitment agency (detected from a job ad it published)",
                                  "evidence": {"activity_evidence": engine.grounded(ad.agency_evidence, clean)},
                                  "confidence": 0.8, "sources": [source_url], "checked_at": utcnow().isoformat()}
        if ad.end_client.strip() and text.norm(ad.end_client) in hay:
            hiring, _ = runner.upsert_company(db, name=ad.end_client.strip(), source="job_paste",
                                              evidence=f"named as the client in an agency ad: {source_url}")
    if hiring.category != "RECRUITMENT_AGENCY":
        hiring.feedback = "FAVORITE"  # you picked it: prepared first, and used to find similar companies
    location = ad.location.strip() or "Spain"
    url = str(body.url) if body.url else f"pasted:{hashlib.sha1(clean.encode()).hexdigest()[:16]}"
    added = _ingest_manual(db, hiring, {"title": ad.title.strip(), "url": url, "location": location,
                                        "description": clean[:20000], "remote": ad.modality == "REMOTE"})
    job = db.scalar(select(Job).where(Job.dedupe_hash == text.job_hash(hiring.name, ad.title.strip(), location))) or \
        db.scalar(select(Job).where(Job.canonical_url == text.canonical_url(url)))
    if job:
        if ad.employment_type == "INTERNSHIP":
            job.classification = "INTERNSHIP"
        if ad.modality != "UNKNOWN":
            job.modality = ad.modality
        job.technologies = sorted(set(job.technologies or []) | {t for t in ad.technologies[:12] if len(t) < 40})
        job.experience_req = f"{ad.min_years_experience}+ years" if ad.min_years_experience else job.experience_req
        job.language_req = ", ".join(ad.languages) or job.language_req
        job.raw = {**(job.raw or {}), "via": "paste", "publisher": publisher.name, "agency": ad.is_recruitment_agency}
    runner.score_all(db)
    intel.analyze_company(db, hiring)
    policy.log(db, "discovery", "job_paste", f"anuncio pegado ({'nuevo' if added else 'ya lo tenías'}): {ad.title} en {hiring.name}"
               + (f" (vía la agencia {publisher.name})" if hiring is not publisher else ""))
    db.commit()
    hid, is_agency_only = hiring.id, hiring.category == "RECRUITMENT_AGENCY"

    def research():  # find the official website, verify it and look for a published email
        with SessionLocal() as s2:
            c = s2.get(Company, hid)
            try:
                engine.verify(s2, c)
                if c.website:
                    intel.find_contacts(s2, c)
                intel.analyze_company(s2, c)
                s2.commit()
            except Exception as e:
                s2.rollback()
                policy.log(s2, "discovery", "job_paste_verify", f"{c.name}: {type(e).__name__}: {e}"[:300], level="WARN")
                s2.commit()
    if not is_agency_only:
        bg.add_task(research)
    return {"added": added, "title": ad.title, "company": hiring.name, "publisher": publisher.name,
            "is_agency": ad.is_recruitment_agency, "location": location, "modality": ad.modality,
            "type": ad.employment_type, "technologies": ad.technologies[:12], "favorite": hiring.feedback == "FAVORITE",
            "ignored_lines": removed[:5]}
