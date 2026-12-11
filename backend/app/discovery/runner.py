"""Discovery orchestration: run bookkeeping, company/job upserts with dedupe, expiry, scoring."""
import logging
import re
import threading
import traceback
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Company, DiscoveryRun, Job, OppCategory, Opportunity, Skill, SourceRegistry, UserProfile, utcnow
from ..services import policy
from . import ats, sources, text

log = logging.getLogger("discovery")

SOURCES = [  # key, name, kind, tos notes
    ("dataset_spanish_tech", "Spanish Top Tech Companies dataset", "directory",
     "Open data, CC BY-SA 4.0 (github.com/pugarte7/spanish-top-tech-companies). Attribution kept in evidence."),
    ("startup_valencia", "Startup Valencia directory", "directory",
     "Public HTML; robots.txt allows. Paced at 1 req/s, incremental pages per run."),
    ("web_search", "Web search (Tavily free tier)", "search",
     "1,000 free searches/month, no card: SEARCH_PROVIDER=tavily + SEARCH_API_KEY in .env. Company sites only; directories skipped."),
    ("google_maps", "Google Maps (Places API, optional)", "directory",
     "GOOGLE_MAPS_API_KEY in .env. Free up to 1,000 requests/month; the app stops at GOOGLE_MAPS_MONTHLY_CAP (900)."),
    ("seed_expansion", "Companies similar to your seeds/favourites (web search)", "search",
     "Uses the free Tavily key; every result is only a candidate until its own website is verified."),
    ("openstreetmap", "OpenStreetMap (Valencia province)", "directory", "Free open data (ODbL) via the Overpass API."),
    ("ats_detect", "Careers page / ATS detection", "directory", "Company homepages; robots.txt respected."),
    ("ats_jobs", "Company job boards (Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Workable, Recruitee, Personio, Teamtailor)",
     "ats", "Public job-board endpoints used by the companies' own career sites."),
    ("arbeitnow", "Arbeitnow API", "board", "Free public API, Europe-focused."),
    ("remotive", "Remotive API", "board", "Free public API; low request rate requested; link back to Remotive."),
    ("adzuna", "Adzuna API (Spain)", "board", "Free developer key required (ADZUNA_APP_ID/KEY)."),
    ("manual", "Added by you", "manual", "LinkedIn/Indeed/InfoJobs links you paste in. Not scraped."),
]
_locks: dict[str, threading.Lock] = {}


def seed_sources(db: Session) -> None:
    have = set(db.scalars(select(SourceRegistry.key)))
    for key, name, kind, notes in SOURCES:
        if key not in have:
            db.add(SourceRegistry(key=key, name=name, kind=kind, tos_notes=notes, enabled=key != "adzuna" or
                                  bool(get_settings().adzuna_app_id)))
    db.commit()


# ---------- upserts ----------
def upsert_company(db: Session, *, name: str, source: str, website: str | None = None, **fields) -> tuple[Company, bool]:
    domain = text.domain_of(website)
    nn = text.norm_company(name)
    c = None
    if domain:
        c = db.scalar(select(Company).where(Company.domain == domain))
    if c is None:
        # same name: a record without domain can merge into anything; two different domains stay separate
        q = select(Company).where(Company.normalized_name == nn)
        c = db.scalar(q.where(Company.domain.is_(None)) if domain else q.order_by(Company.domain.is_(None)))
    new = c is None
    if new:
        c = Company(name=name, normalized_name=nn, domain=domain, website=website, discovery_source=source,
                    evidence_urls=[], raw={})
        db.add(c)
    elif domain and not c.domain:
        c.domain, c.website = domain, website
    evidence = fields.pop("evidence", None)
    raw = fields.pop("raw", None)
    for k, v in fields.items():
        if v and not getattr(c, k, None):  # never overwrite existing data with another source's guess
            setattr(c, k, v)
    if evidence and evidence not in (c.evidence_urls or []):
        c.evidence_urls = [*(c.evidence_urls or []), evidence]
    if raw:
        c.raw = {**(c.raw or {}), source: raw}
    c.last_verified_at = utcnow()
    db.flush()
    return c, new


def ingest_jobs(db: Session, company: Company, items: list[dict], source_key: str, complete: bool) -> tuple[int, int]:
    """Stores relevant jobs. complete=True means `items` is the company's whole board -> missing jobs expire."""
    found = new = 0
    seen: set[int] = set()
    for it in items:
        title = (it.get("title") or "").strip()
        if not title or not it.get("url") or not text.is_tech_role(title):
            continue
        if text.location_kind(it.get("location"), remote_flag=it.get("remote", False)) is None:
            continue
        found += 1
        h = text.job_hash(company.name, title, it.get("location"))
        canon = text.canonical_url(it["url"])
        job = db.scalar(select(Job).where(or_(Job.dedupe_hash == h, Job.canonical_url == canon)))
        if job is None:
            desc = it.get("description")
            if desc is None and it.get("detail"):
                try:
                    desc = it["detail"]()
                except Exception as e:  # keep the job even if its detail page fails
                    log.warning("detail failed %s: %s", it["url"], e)
            desc = desc or ""
            job = Job(company_id=company.id, title=title, url=it["url"], canonical_url=canon, location=it.get("location"),
                      description=desc, technologies=text.technologies(f"{title}\n{desc}"),
                      modality=text.modality(it.get("location"), desc, it.get("remote", False)),
                      experience_req=_years_label(text.min_years(desc)),
                      language_req=_languages(desc), classification=text.classify(title, desc),
                      published_at=it.get("published_at"), source_key=source_key, dedupe_hash=h,
                      raw={"external_id": it.get("external_id"), **(it.get("raw") or {})})
            db.add(job)
            new += 1
        job.status, job.last_verified_at = "OPEN", utcnow()
        db.flush()
        seen.add(job.id)
    if complete:
        for j in db.scalars(select(Job).where(Job.company_id == company.id, Job.source_key == source_key,
                                              Job.status == "OPEN")):
            if j.id not in seen:
                j.status = "EXPIRED"
    return found, new


def _years_label(y: int | None) -> str | None:
    return None if y is None else f"{y}+ years"


def _languages(desc: str) -> str | None:
    t = text._t(desc)
    langs = [n for n, k in (("English", "english|ingles"), ("Spanish", "spanish|espanol|castellano"),
                            ("German", "german|aleman"), ("French", "french|frances")) if re.search(k, t)]
    return ", ".join(langs) or None


# ---------- scoring ----------
def job_matches(job: Job, f: dict) -> bool:
    """Your Jobs filters. Manual entries always match (you chose them)."""
    if job.source_key == "manual":
        # a pasted ad only shows the company hires: you email them asking for an internship, not for that job
        return (job.raw or {}).get("via") != "paste"
    if text.location_kind(job.location, remote_flag=job.modality == "REMOTE") not in f.get("areas", []):
        return False
    if job.classification == "INTERNSHIP":
        return True
    t = text._t(job.title)
    if text.SENIOR.search(t):
        return False
    return bool(f.get("include_junior") and text.JUNIOR.search(t)) or bool(f.get("include_other"))


def score_all(db: Session) -> tuple[int, int]:
    p = db.scalar(select(UserProfile))
    skills = list(db.scalars(select(Skill.name).where(Skill.verified.is_(True))))
    interests = (p.interests if p else []) or []
    now = utcnow()
    n = 0
    from ..services import settings_store
    filters = settings_store.get(db, "job_filters")
    for job in db.scalars(select(Job).where(Job.status == "OPEN", Job.company_id.is_not(None))):
        # re-apply current rules so rule fixes also clean up jobs stored earlier (manual entries are your choice)
        if job.source_key != "manual" and (not text.is_tech_role(job.title) or
                                           text.location_kind(job.location, remote_flag=job.modality == "REMOTE") is None):
            job.status = "FILTERED"
            continue
        job.classification = text.classify(job.title, job.description or "")
        if not job_matches(job, filters):  # kept as hiring evidence for the company, but not listed/prepared
            if o := db.scalar(select(Opportunity).where(Opportunity.job_id == job.id)):
                db.delete(o)
            continue
        d = {"title": job.title, "description": job.description, "technologies": job.technologies,
             "classification": job.classification, "modality": job.modality,
             "min_years": text.min_years(job.description or ""),
             "location_kind": text.location_kind(job.location, remote_flag=job.modality == "REMOTE")}
        fit, fit_why = text.fit_score(d, skills, interests)
        opp, opp_why = _job_opportunity(job, now)
        o = db.scalar(select(Opportunity).where(Opportunity.company_id == job.company_id, Opportunity.job_id == job.id))
        if o is None:
            o = Opportunity(company_id=job.company_id, job_id=job.id)
            db.add(o)
        o.category = OppCategory.CONFIRMED_INTERNSHIP if job.classification == "INTERNSHIP" else OppCategory.OTHER_VACANCY
        o.fit_score, o.fit_explanation, o.opportunity_score, o.opportunity_explanation = fit, fit_why, opp, opp_why
        o.analyzed_at = now
        n += 1
    db.flush()
    # roll up to companies: best job wins; no relevant open jobs -> insufficient evidence until signals (phase 3)
    m = 0
    for c in db.scalars(select(Company)):
        opps = list(db.scalars(select(Opportunity).join(Job, Opportunity.job_id == Job.id)
                               .where(Opportunity.company_id == c.id, Job.status == "OPEN")))
        if opps:
            best = max(opps, key=lambda o: (o.opportunity_score or 0, o.fit_score or 0))
            c.fit_score, c.opportunity_score = max(o.fit_score or 0 for o in opps), best.opportunity_score
            c.classification = (OppCategory.CONFIRMED_INTERNSHIP if any(o.category == OppCategory.CONFIRMED_INTERNSHIP for o in opps)
                                else OppCategory.OTHER_VACANCY)
        elif c.classification in (None, OppCategory.CONFIRMED_INTERNSHIP, OppCategory.OTHER_VACANCY):
            c.classification, c.opportunity_score = OppCategory.INSUFFICIENT_EVIDENCE, None
        m += 1
    return n, m


def _job_opportunity(job: Job, now) -> tuple[float, str]:
    """Evidence that a real opening exists (not fit). An open, verified ad is strong evidence."""
    why = ["open vacancy verified on the source today (+50)"]
    s = 50.0
    t = text._t(job.title)
    if job.classification == "INTERNSHIP":
        s += 30; why.append("explicitly an internship (+30)")
    elif text.JUNIOR.search(t):
        s += 20; why.append("junior/graduate hiring (+20)")
    elif not text.SENIOR.search(t):
        s += 5; why.append("non-senior role (+5)")
    if job.published_at:
        pub = job.published_at if job.published_at.tzinfo else job.published_at.replace(tzinfo=now.tzinfo)
        age = (now - pub).days
        pts = 20 if age <= 14 else 10 if age <= 45 else 0
        s += pts; why.append(f"published {age} days ago (+{pts})")
    else:
        why.append("publication date unknown (+0)")
    return min(s, 100.0), "; ".join(why)


# ---------- modules ----------
def _source_enabled(db: Session, key: str) -> bool:
    s = db.scalar(select(SourceRegistry).where(SourceRegistry.key == key))
    return bool(s and s.enabled)


def mod_dataset(db: Session, run: DiscoveryRun, limit: int | None = None) -> None:
    for item in sources.spanish_tech_dataset()[:limit]:
        _, new = upsert_company(db, source="dataset_spanish_tech", **{k: v for k, v in item.items() if k != "slug"},
                                raw={"slug": item["slug"]})
        run.items_found += 1
        run.items_new += new
    db.commit()


def mod_startup_valencia(db: Session, run: DiscoveryRun, pages: int = 15) -> None:
    src = db.scalar(select(SourceRegistry).where(SourceRegistry.key == "startup_valencia"))
    start = (src.config or {}).get("next_page", 1)
    known = {e for c in db.scalars(select(Company).where(Company.discovery_source == "startup_valencia"))
             for e in (c.evidence_urls or [])}
    page = start
    for page in range(start, start + pages):
        entries = sources.sv_listing_page(page)
        if not entries:
            page = 0  # wrapped around: next run starts again from page 1 to pick up new members
            break
        for e in entries:
            run.items_found += 1
            if e["sv_url"] in known:
                continue
            try:
                det = sources.sv_detail(e["sv_url"])
            except Exception as ex:
                log.warning("sv detail %s: %s", e["sv_url"], ex)
                det = {}
            _, new = upsert_company(db, name=e["name"], source="startup_valencia", website=det.get("website"),
                                    location=det.get("location") or "Valencia", industry=e.get("industry"),
                                    description=e.get("description"), evidence=e["sv_url"],
                                    raw={"category": e.get("category"), "founded": det.get("founded")})
            run.items_new += new
        db.commit()
    src.config = {**(src.config or {}), "next_page": page + 1}
    db.commit()


def mod_web_search(db: Session, run: DiscoveryRun, per_run: int = 25) -> None:
    """Searches like a person would ("empresa desarrollo software Paterna"), rotating through the query list."""
    cfg = get_settings()
    if cfg.search_provider != "tavily" or not cfg.search_api_key:
        run.error = "not configured: get a free key at tavily.com, then set SEARCH_PROVIDER=tavily and SEARCH_API_KEY in .env"
        return
    src = db.scalar(select(SourceRegistry).where(SourceRegistry.key == "web_search"))
    qs = sources.search_queries()
    start = (src.config or {}).get("next_query", 0) % len(qs)
    for i in range(per_run):
        q = qs[(start + i) % len(qs)]
        try:
            results = sources.tavily(q, cfg.search_api_key)
        except Exception as e:
            run.error = f"search failed: {e}"
            break
        for res in results:
            c = sources.company_from_result(res)
            if not c:
                continue
            run.items_found += 1
            _, new = upsert_company(db, name=c["name"], source="web_search", website=c["website"],
                                    location="Valencia area", evidence=res.get("url"), raw={"query": q})
            run.items_new += new
        db.commit()
    src.config = {**(src.config or {}), "next_query": (start + per_run) % len(qs)}
    db.commit()


def mod_google_maps(db: Session, run: DiscoveryRun, per_run: int = 25) -> None:
    """Same queries as web search, on Google Maps. Hard monthly cap so the free allowance is never exceeded."""
    cfg = get_settings()
    if not cfg.google_maps_api_key:
        run.error = "not configured: GOOGLE_MAPS_API_KEY in .env (optional source)"
        return
    src = db.scalar(select(SourceRegistry).where(SourceRegistry.key == "google_maps"))
    conf = dict(src.config or {})
    qs = sources.search_queries()
    start = conf.get("next_query", 0) % len(qs)
    done = 0
    for i in range(per_run):
        q = qs[(start + i) % len(qs)]
        try:
            places = sources.google_places(q, cfg.google_maps_api_key)  # stops at the shared monthly cap
        except Exception as e:
            run.error = str(e) if isinstance(e, sources.CapReached) else f"Google Maps request failed: {e}"
            break
        done += 1
        for c in places:
            if not text.is_tech_company(c["name"], c["industry"] or ""):
                continue  # shops, repair services, pure marketing agencies
            run.items_found += 1
            _, new = upsert_company(db, name=c["name"], source="google_maps", website=c["website"], location=c["location"],
                                    industry=c["industry"], evidence=c["evidence"], raw={"query": q})
            run.items_new += new
        db.commit()
    src.config = {**conf, "next_query": (start + done) % len(qs)}
    db.commit()


def mod_openstreetmap(db: Session, run: DiscoveryRun) -> None:
    for c in sources.openstreetmap():
        run.items_found += 1
        _, new = upsert_company(db, name=c["name"], source="openstreetmap", website=c["website"], location=c["location"],
                                industry=c["industry"], evidence=c["evidence"])
        run.items_new += new
    db.commit()


def mod_ats_detect(db: Session, run: DiscoveryRun, limit: int = 60) -> None:
    cutoff = (utcnow() - timedelta(days=30)).isoformat()
    todo = [c for c in db.scalars(select(Company).where(Company.ats.is_(None), Company.website.is_not(None)))
            if (c.raw or {}).get("ats_detect", {}).get("checked_at", "") < cutoff][:limit]
    for c in todo:
        run.items_found += 1
        try:
            res = sources.find_careers(c.website)
        except Exception as e:
            res = {"error": f"{type(e).__name__}: {e}"[:200]}
        if res.get("careers_url") and not c.careers_url:
            c.careers_url = res["careers_url"]
        if res.get("ats"):
            c.ats, c.ats_board = res["ats"], res["ats_board"]
            run.items_new += 1
        c.raw = {**(c.raw or {}), "ats_detect": {"checked_at": utcnow().isoformat(), **res}}
        db.commit()


def mod_ats_jobs(db: Session, run: DiscoveryRun, limit: int | None = None) -> None:
    companies = list(db.scalars(select(Company).where(Company.ats.in_(list(ats.FETCHERS)), Company.ats_board.is_not(None))
                                .order_by(Company.id)))[:limit]
    errors = 0
    for c in companies:
        try:
            items = ats.FETCHERS[c.ats](c.ats_board)
        except Exception as e:
            errors += 1
            log.warning("ats %s %s/%s: %s", c.name, c.ats, c.ats_board, e)
            continue
        found, new = ingest_jobs(db, c, items, "ats_jobs", complete=True)
        run.items_found += found
        run.items_new += new
        db.commit()
    if errors:
        run.error = f"{errors}/{len(companies)} boards failed (see logs); others processed"


def mod_aggregators(db: Session, run: DiscoveryRun) -> None:
    cfg = get_settings()
    feeds = [("arbeitnow", sources.arbeitnow), ("remotive", sources.remotive)]
    if cfg.adzuna_app_id and cfg.adzuna_app_key:
        feeds.append(("adzuna", lambda: sources.adzuna(cfg.adzuna_app_id, cfg.adzuna_app_key)))
    problems = []
    for key, fn in feeds:
        if not _source_enabled(db, key):
            continue
        try:
            items = fn()
        except Exception as e:
            problems.append(f"{key}: {e}")
            continue
        by_company: dict[str, list[dict]] = {}
        for it in items:
            by_company.setdefault(it["company"], []).append(it)
        for name, its in by_company.items():
            if not any(text.is_tech_role(i["title"]) and text.location_kind(i.get("location"), remote_flag=i.get("remote")) for i in its):
                continue  # don't create companies with nothing relevant
            c, _ = upsert_company(db, name=name, source=key)
            found, new = ingest_jobs(db, c, its, key, complete=False)
            run.items_found += found
            run.items_new += new
        db.commit()
    if problems:
        run.error = "; ".join(problems)


def mod_score(db: Session, run: DiscoveryRun) -> None:
    n, m = score_all(db)
    run.items_found = n
    run.items_new = m
    db.commit()


def mod_expire(db: Session, run: DiscoveryRun) -> None:
    """Aggregator/manual jobs aren't re-listed as whole boards; re-check their URL instead."""
    from . import http
    stale = utcnow() - timedelta(days=3)
    for j in db.scalars(select(Job).where(Job.status == "OPEN", Job.source_key.in_(["arbeitnow", "remotive", "adzuna", "manual"]),
                                          or_(Job.last_verified_at.is_(None), Job.last_verified_at < stale)).limit(100)):
        run.items_found += 1
        try:
            r = http.request("GET", j.url, html=True)
            if r.status_code in (404, 410):
                j.status = "EXPIRED"
                run.items_new += 1
            elif r.status_code < 400:
                j.last_verified_at = utcnow()
        except Exception:
            pass  # unreachable != expired; try again next run
    db.commit()


MODULES = {
    "dataset": ("dataset_spanish_tech", mod_dataset),
    "startup_valencia": ("startup_valencia", mod_startup_valencia),
    "ats_detect": ("ats_detect", mod_ats_detect),
    "web_search": ("web_search", mod_web_search),
    "openstreetmap": ("openstreetmap", mod_openstreetmap),
    "google_maps": ("google_maps", mod_google_maps),
    "ats_jobs": ("ats_jobs", mod_ats_jobs),
    "aggregators": (None, mod_aggregators),
    "expire": (None, mod_expire),
    "score": (None, mod_score),
}
PIPELINES = {
    "discover_companies": ["dataset", "startup_valencia", "ats_detect"],
    "discover_jobs": ["dataset", "ats_jobs", "aggregators", "expire", "score"],
    "all": ["dataset", "startup_valencia", "ats_detect", "ats_jobs", "aggregators", "expire", "score"],
}


RUN_STATUS = {"OK": "hecho", "PARTIAL": "a medias", "FAILED": "falló"}


def run(module: str, db_factory, **kw) -> int | None:
    """Runs one module with bookkeeping. Returns run id, or None if that module is already running."""
    source_key, fn = MODULES[module]
    lock = _locks.setdefault(module, threading.Lock())
    if not lock.acquire(blocking=False):
        return None
    try:
        with db_factory() as db:
            if source_key and not _source_enabled(db, source_key):
                return None
            r = DiscoveryRun(module=module, source_key=source_key)
            db.add(r)
            db.commit()
            try:
                fn(db, r, **kw)
                r.status = "PARTIAL" if r.error else "OK"
            except Exception as e:
                db.rollback()
                r = db.get(DiscoveryRun, r.id)
                r.status, r.error = "FAILED", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}"
            r.finished_at = utcnow()
            if source_key:
                src = db.scalar(select(SourceRegistry).where(SourceRegistry.key == source_key))
                src.last_run_at = r.finished_at
            policy.log(db, "discovery", module, f"{module}: {RUN_STATUS.get(r.status, r.status)} — {r.items_found} encontrados, "
                       f"{r.items_new} nuevos",
                       level="ERROR" if r.status == "FAILED" else "INFO", data={"run_id": r.id})
            db.commit()
            return r.id
    finally:
        lock.release()


def run_pipeline(name: str, db_factory) -> list[int | None]:
    return [run(m, db_factory) for m in PIPELINES[name]]
