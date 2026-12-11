"""Company discovery engine: seeds, website verification, Company Fit / Opportunity Evidence scores, statuses,
seed-similarity expansion and feedback learning.

Principles: a company only qualifies after its OWN website was read and the evidence (quoted sentences) was found in
that text. Missing evidence scores 0. Discovery sources only create candidates (NEEDS_RESEARCH); verification decides.
Nothing here contacts anyone."""
import logging
import re
from datetime import timedelta
from urllib.parse import urljoin

from sqlalchemy import select
from sqlalchemy.orm import Session

from .discovery import http, sources, text
from .discovery.runner import upsert_company
from .models import Company, CompanySignal, DiscoveryRun, Job, Skill, SourceRegistry, utcnow
from .services import llm, prompts

log = logging.getLogger("companies")

SEEDS: list[str] = []  # your favourite companies, e.g. ["Acme Software"]; or add them from the dashboard

RELEVANT = {"SOFTWARE_SAAS", "TECH_CONSULTING", "INTERNAL_IT_DEPT", "CLOUD_INFRA_MSP", "AI_DATA_PRODUCT",
            "INDUSTRY_WITH_IT", "LARGE_WITH_TECH"}
CORE_TECH = {"SOFTWARE_SAAS", "TECH_CONSULTING", "CLOUD_INFRA_MSP", "AI_DATA_PRODUCT"}  # technology IS the business
EXCLUDED = {"IT_RETAIL_REPAIR", "NOT_TECH", "RECRUITMENT_AGENCY"}
CATEGORY_LABEL = {
    "SOFTWARE_SAAS": "software / SaaS", "TECH_CONSULTING": "consultoría tecnológica", "INTERNAL_IT_DEPT": "departamento de IT interno",
    "CLOUD_INFRA_MSP": "cloud / sistemas / IT gestionado", "AI_DATA_PRODUCT": "IA / datos / producto tecnológico",
    "INDUSTRY_WITH_IT": "industria con IT", "LARGE_WITH_TECH": "gran empresa con departamentos tecnológicos",
    "IT_RETAIL_REPAIR": "tienda o reparación de informática (excluida)", "NOT_TECH": "no tecnológica (excluida)",
    "RECRUITMENT_AGENCY": "agencia de selección (no contrata para sí)", "UNCLEAR": "sin clasificar"}

SIGNAL = {"FUNDING": "financiación", "EXPANSION": "expansión", "NEW_OFFICE": "oficina nueva", "HIRING": "contratando",
          "NEW_PRODUCT": "producto nuevo", "TECH_TRANSFORMATION": "transformación tecnológica", "ACQUISITION": "adquisición"}
RETAIL_WORDS = re.compile(r"tienda|reparaci|repair|venta de (ordenadores|equipos|componentes|moviles)|shop online|"
                          r"servicio tecnico|componentes informaticos|accesorios|carrito|anadir al carrito|add to cart")
PAGE_HINT = re.compile(r"about|nosotros|quienes|qui[eé]nes|empresa|company|servicios|services|soluciones|solutions|"
                       r"productos|products|equipo|team|contact|careers|empleo|trabaja", re.I)
CAREERS = re.compile(r"careers?|empleo|trabaja|unete|join|jobs|talent|vacantes", re.I)


# ---------- seeds ----------
def ensure_seeds(db: Session) -> int:
    """Inserts the initial seed companies (names only; websites are looked up and verified, never assumed)."""
    n = 0
    for name in SEEDS:
        nn = text.norm_company(name)
        c = db.scalar(select(Company).where(Company.normalized_name == nn))
        if c is None:
            c, _ = upsert_company(db, name=name, source="seed", evidence="initial seed (your list)")
            n += 1
        c.is_seed = True
    db.commit()
    return n


def find_site(db: Session, c: Company) -> str | None:
    """Official website lookup for a company with no website (free web search, then Google Maps if configured)."""
    from .config import get_settings
    cfg = get_settings()
    capped = False
    if cfg.search_provider == "tavily" and cfg.search_api_key:
        try:
            if site := sources.find_website(c.name, cfg.search_api_key):
                return site
        except sources.CapReached:
            capped = True
    if cfg.google_maps_api_key:
        try:
            hits = sources.google_places(f"{c.name} empresa", cfg.google_maps_api_key)[:3]
        except sources.CapReached:
            capped, hits = True, []
        for hit in hits:
            if hit["website"] and any(t in (hit["website"] or "").lower() for t in _tokens(c.name)):
                return hit["website"]
    if capped:  # not "it has no website": the search allowance ran out; it stays queued for next month
        raise sources.CapReached("monthly search allowance used up")
    return None


SUBSITE = ("careers.", "career.", "jobs.", "empleo.", "talent.", "trabaja.", "join.", "blog.", "shop.", "tienda.")


def main_site(url: str) -> str:
    """https://careers.acme.example/x -> https://acme.example (the company's own homepage)."""
    dom = text.domain_of(url) or ""
    for p in SUBSITE:
        if dom.startswith(p):
            dom = dom[len(p):]
    return f"https://{dom}" if dom else url


def _tokens(name: str) -> list[str]:
    return [t for t in text.norm(name).split() if len(t) > 2 and t not in ("sl", "sa", "slu", "grupo", "group", "the")]


# ---------- verification ----------
def fetch_site(url: str, max_pages: int = 4, max_chars: int = 6000) -> tuple[str, list[str], dict]:
    """Text of the homepage plus a few about/services/contact pages. Returns (text, urls_read, extras)."""
    html = http.get_html(url)
    if len(text.html_to_text(html)) < 600:  # menu/scripts only: the site builds its content with JavaScript
        html = render_html(url) or html
    pages, extras = [(url, html)], {"careers_url": None, "contact_form": None}
    for href in re.findall(r"""href=["']([^"'#]+)["']""", html[:2_000_000]):
        full = urljoin(url, href)
        if len(pages) >= max_pages:
            break
        if text.domain_of(full) == text.domain_of(url) and PAGE_HINT.search(full) and full not in [p[0] for p in pages]:
            try:
                pages.append((full, http.get_html(full)))
            except Exception:
                continue
    for u, h in pages:
        if CAREERS.search(u) and not extras["careers_url"]:
            extras["careers_url"] = u
        if re.search(r"contact", u, re.I) and re.search(r"<form", h, re.I):
            extras["contact_form"] = u
    body = "\n\n".join(f"[{u}]\n{text.html_to_text(h)[:3000]}" for u, h in pages)
    return llm.sanitize(body)[0][:max_chars], [u for u, _ in pages], extras


def render_html(url: str) -> str | None:
    """Final HTML after JavaScript, via headless Chromium (robots.txt already checked by get_html)."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page(user_agent=http.UA)
            pg.goto(url, wait_until="networkidle", timeout=30000)
            html = pg.content()
            b.close()
        return html
    except Exception as e:
        log.warning("render %s: %s", url, e)
        return None


def grounded(quote: str, page_text: str) -> str:
    """Keeps an evidence quote only if it really appears in the page text (model can't invent evidence)."""
    q = text.norm(quote)
    if len(q) < 12:
        return ""
    return quote.strip() if q[:120] in text.norm(page_text) else ""


def identity_ok(c: Company, profile_name: str, page_text: str) -> bool:
    """The site belongs to this company: its name (or domain label) appears on it, or you set this website yourself."""
    if c.domain and (c.raw or {}).get("website_set_by_you") == c.domain:
        return True
    content = re.sub(r"^\[https?://[^\]]*\]$", " ", page_text, flags=re.M)  # page addresses are not content
    hay = text.norm(content)
    toks = _tokens(c.name)
    label = text.norm((c.domain or "").split(".")[0]).replace(" ", "")
    in_domain = bool(label) and any(t in label for t in toks if len(t) > 3)
    return bool(toks) and (in_domain or any(t in hay for t in toks)
                           or text.norm(c.name).replace(" ", "") in hay.replace(" ", ""))


def verify(db: Session, c: Company) -> dict:
    """Reads the company's own website and stores a grounded profile. Raises llm.LLMUnavailable if no model."""
    if not c.website:
        site = find_site(db, c)
        if not site:
            c.verification = {**(c.verification or {}), "status": "NO_WEBSITE", "checked_at": utcnow().isoformat()}
            c.verified_at = None
            return c.verification
        site = main_site(site)
        other = db.scalar(select(Company).where(Company.domain == text.domain_of(site), Company.id != c.id))
        if other:  # already known under another name (e.g. "Acme Group" vs seed "Acme Software"): merge into it
            other.is_seed = other.is_seed or c.is_seed
            other.feedback = other.feedback or c.feedback
            db.delete(c)
            db.flush()
            return verify(db, other)
        c.website, c.domain = site, text.domain_of(site)
    if c.domain != text.domain_of(main_site(c.website)) or text.domain_of(c.website) != text.domain_of(main_site(c.website)):
        c.website = main_site(c.website)
        dom = text.domain_of(c.website)
        other = db.scalar(select(Company).where(Company.domain == dom, Company.id != c.id))
        if other:  # e.g. seed "Acme" (careers.acme.example) and candidate "Acmegroup" (acme.example)
            other.is_seed, other.name = other.is_seed or c.is_seed, c.name if c.is_seed else other.name
            other.normalized_name = text.norm_company(other.name)
            other.feedback = other.feedback or c.feedback
            db.delete(c)
            db.flush()
            return verify(db, other)
        c.domain = dom
    try:
        page_text, urls, extras = fetch_site(c.website)
    except Exception as e:
        c.verification = {**(c.verification or {}), "status": "SITE_UNREACHABLE", "error": str(e)[:200],
                          "checked_at": utcnow().isoformat()}
        return c.verification
    prof = llm.structured(prompts.CompanyProfile, prompts.COMPANY_SYSTEM, page_text,
                          f"Company expected: {c.name}. Classify it.", bulk=True)
    ev = {k: grounded(getattr(prof, k), page_text) for k in
          ("activity_evidence", "internal_it_evidence", "valencia_evidence", "remote_evidence", "size_evidence")}
    ok = identity_ok(c, prof.official_name, page_text)
    category = prof.category if (ok and (ev["activity_evidence"] or prof.category in EXCLUDED)) else "UNCLEAR"
    if category == "IT_RETAIL_REPAIR" and not RETAIL_WORDS.search(text._t(page_text)):
        category = "UNCLEAR"  # small models mislabel software firms; require the site to mention selling/repairing
    c.category = category
    c.description = c.description or prof.activity
    c.careers_url = c.careers_url or extras["careers_url"]
    c.tech_stack = sorted(set((c.tech_stack or []) + [t for t in prof.technologies[:10] if len(t) < 40]))
    c.verification = {
        "status": "VERIFIED" if ok and category != "UNCLEAR" else ("IDENTITY_MISMATCH" if not ok else "UNCLEAR"),
        "official_name": prof.official_name, "activity": prof.activity, "category": category,
        "confidence": round(prof.confidence if ok else min(prof.confidence, 0.3), 2), "evidence": ev,
        "size_bucket": prof.size_bucket if ev["size_evidence"] else "unknown",
        "contact_form": extras["contact_form"], "sources": urls, "checked_at": utcnow().isoformat(),
        "model_note": "evidence quotes are kept only if found verbatim on the pages listed in sources",
    }
    c.verified_at = utcnow() if c.verification["status"] == "VERIFIED" else None
    db.flush()
    return c.verification


# ---------- scores ----------
SIZE_FROM_DATASET = {"1-50": "11-50", "51-200": "51-250", "201-1000": "251-1000", "1001-5000": "1000+", "5001+": "1000+"}


def company_fit(db: Session, c: Company) -> tuple[float, list[str]]:
    """Company Fit Score /100: tech 25, IT dept 20, internship compatibility 20, geography 15, size 10, contact 10.
    Excluded categories are capped so a contact email can never make a shop relevant."""
    from .intel import best_contact
    v = c.verification or {}
    cat, conf, ev = c.category, float(v.get("confidence") or 0), v.get("evidence") or {}
    why, s = [], 0.0
    if v.get("status") != "VERIFIED":
        return 0.0, ["sin verificar: no hay puntos sin pruebas de su propia web"]
    # 1. real technological activity (25)
    pts = 25 if cat in CORE_TECH else 15 if cat in {"INTERNAL_IT_DEPT", "LARGE_WITH_TECH"} else 10 if cat == "INDUSTRY_WITH_IT" else 0
    pts = round(pts * max(conf, 0.5), 1)
    s += pts
    why.append(f"actividad tecnológica: {CATEGORY_LABEL.get(cat, cat)} (+{pts}/25)")
    # 2. IT/software department evidence (20)
    if cat in CORE_TECH:
        s += 20; why.append("la tecnología es su negocio: todo su equipo es técnico (+20/20)")
    elif ev.get("internal_it_evidence"):
        s += 20; why.append(f"tiene equipo de IT/software: \"{ev['internal_it_evidence'][:100]}\" (+20/20)")
    else:
        why.append("no consta un departamento de IT/software propio (+0/20)")
    # 3. compatibility with a Computer Engineering internship (20)
    skills = {x.lower() for x in db.scalars(select(Skill.name).where(Skill.verified.is_(True)))}
    overlap = [t for t in (c.tech_stack or []) if t.lower() in skills]
    if cat in RELEVANT and (cat in CORE_TECH or ev.get("internal_it_evidence")):
        pts = min(20, 12 + 4 * len(overlap))
        s += pts
        why.append(f"encaja con prácticas de Ing. Informática{' (en común: ' + ', '.join(overlap[:4]) + ')' if overlap else ''} (+{pts}/20)")
    else:
        why.append("encaje con las prácticas sin demostrar (+0/20)")
    # 4. geography (15)
    loc = text.location_kind(c.location or "")
    if ev.get("valencia_evidence") or loc == "VALENCIA":
        s += 15; why.append("en Valencia o alrededores (+15/15)")
    elif ev.get("remote_evidence"):
        s += 10; why.append("trabaja en remoto (+10/15)")
    elif loc == "SPAIN":
        s += 3; why.append("en España, sin oficina en Valencia (+3/15)")
    else:
        why.append("no consta que esté en Valencia ni en remoto (+0/15)")
    # 5. size / capacity to host interns (10)
    bucket = v.get("size_bucket") if v.get("size_bucket") != "unknown" else SIZE_FROM_DATASET.get(c.size or "", "unknown")
    pts = {"1-10": 3, "11-50": 7, "51-250": 10, "251-1000": 10, "1000+": 10}.get(bucket, 0)
    s += pts
    why.append(f"tamaño: {bucket + ' personas' if bucket and bucket != 'unknown' else 'desconocido'} (+{pts}/10)")
    # 6. contact accessibility (10)
    ct = best_contact(db, c.id)
    if ct:
        s += 10; why.append(f"correo público: {ct.email} (+10/10)")
    elif v.get("contact_form"):
        s += 5; why.append("solo formulario de contacto (+5/10)")
    else:
        why.append("sin contacto público todavía (+0/10)")
    if cat in EXCLUDED:
        s = min(s, 10)
        why.append("tipo de empresa excluido: máximo 10")
    # feedback learning: categories you keep marking irrelevant are penalised
    pen = _category_penalty(db, cat)
    if pen:
        s = max(0, s - pen)
        why.append(f"descartaste empresas parecidas ({CATEGORY_LABEL.get(cat, cat)}) (-{pen})")
    return round(min(s, 100), 1), why


def _category_penalty(db: Session, cat: str | None) -> int:
    if not cat:
        return 0
    bad = db.query(Company).filter(Company.category == cat, Company.feedback == "IRRELEVANT").count()
    good = db.query(Company).filter(Company.category == cat, Company.feedback == "FAVORITE").count() + \
        db.query(Company).filter(Company.category == cat, Company.is_seed.is_(True)).count()
    return 15 if bad >= 2 and bad > good else 0


def opportunity_evidence(db: Session, c: Company) -> tuple[float, list[str], str]:
    """Opportunity Evidence Score /100 (independent of fit). Returns (score, reasons, strongest status)."""
    from .intel import best_contact
    jobs = list(db.scalars(select(Job).where(Job.company_id == c.id, Job.status == "OPEN")))
    sigs = [x for x in db.scalars(select(CompanySignal).where(CompanySignal.company_id == c.id))
            if not x.revalidate_at or (x.revalidate_at if x.revalidate_at.tzinfo else x.revalidate_at.replace(tzinfo=utcnow().tzinfo)) > utcnow()]
    why, s, status = [], 0.0, None
    if any(j.classification == "INTERNSHIP" for j in jobs):
        s += 45; status = "OPEN_INTERNSHIP"; why.append("tiene prácticas publicadas ahora mismo (+45)")
    elif jobs:
        s += 25; status = "OPEN_RELEVANT_JOB"; why.append(f"{len(jobs)} anuncio(s) técnico(s) abierto(s) (+25)")
    kinds = {x.signal_type for x in sigs}
    if kinds & {"INTERNSHIP_PROGRAM", "GRADUATE_PROGRAM"}:
        s += 15; why.append("tiene programa de prácticas o de recién titulados (+15)")
    news = kinds & {"FUNDING", "EXPANSION", "NEW_OFFICE", "HIRING", "NEW_PRODUCT", "TECH_TRANSFORMATION", "ACQUISITION"}
    if news:
        s += min(20, 8 * len(news)); status = status or "POSSIBLE_HIRING"
        why.append(f"señales recientes: {', '.join(sorted(SIGNAL.get(k, k.lower()) for k in news))} (+{min(20, 8 * len(news))})")
    ct = best_contact(db, c.id)
    if ct and ct.email.split("@")[0] in ("jobs", "careers", "career", "empleo", "rrhh", "hr", "talent", "talento",
                                         "recruiting", "seleccion", "practicas", "trabajo", "cv"):
        s += 10; why.append(f"correo de selección publicado: {ct.email} (+10)")
    if c.careers_url:
        s += 5; why.append("tiene página de empleo (+5)")
    if not why:
        why.append("no consta que esté contratando (0): la candidatura es espontánea")
    return round(min(s, 100), 1), why, status


def classify(db: Session, c: Company) -> None:
    """Sets fit_score, opportunity_score, classification (status) and recommendation with explanations."""
    from .intel import best_contact
    fit, fit_why = company_fit(db, c)
    opp, opp_why, status = opportunity_evidence(db, c)
    v = c.verification or {}
    contactless = not best_contact(db, c.id)
    if c.feedback == "IRRELEVANT" or c.category in EXCLUDED:
        status, rec = "DO_NOT_CONTACT", "NOT_RELEVANT"
    elif v.get("status") != "VERIFIED":
        status, rec = status or "NEEDS_RESEARCH", "NEEDS_MORE_RESEARCH"
    else:
        status = status or ("UNSOLICITED_TARGET" if fit >= 50 else "NEEDS_RESEARCH")
        rec = ("HIGH_PRIORITY" if fit >= 75 else "WORTH_CONTACTING" if fit >= 55
               else "NEEDS_MORE_RESEARCH" if fit >= 35 else "NOT_RELEVANT")
    c.fit_score, c.opportunity_score, c.classification, c.recommendation = fit, opp, status, rec
    c.verification = {**v, "fit_breakdown": fit_why, "opportunity_breakdown": opp_why,
                      "no_email_yet": bool(contactless)}


# ---------- similarity to seeds / favourites ----------
def _profile_terms(c: Company) -> set[str]:
    terms = {t.lower() for t in (c.tech_stack or [])}
    terms |= {w for w in text.norm((c.verification or {}).get("activity", "")).split() if len(w) > 4}
    return terms


def similarity(c: Company, seeds: list[Company]) -> list[dict]:
    out = []
    mine = _profile_terms(c)
    for s in seeds:
        if s.id == c.id or not s.category:
            continue
        theirs = _profile_terms(s)
        shared = sorted(mine & theirs)
        same_cat = s.category == c.category and c.category in RELEVANT
        both_tech = not same_cat and s.category in CORE_TECH and c.category in CORE_TECH
        score = (0.5 if same_cat else 0.25 if both_tech else 0) + min(0.5, 0.15 * len(shared))
        if score >= 0.35:
            kind = (f"both are {CATEGORY_LABEL[c.category]}" if same_cat else
                    "both are technology businesses" if both_tech else "different kind of company")
            reason = kind + (f"; shared: {', '.join(shared[:5])}" if shared else "")
            out.append({"seed": s.name, "score": round(score, 2), "reason": reason})
    return sorted(out, key=lambda x: -x["score"])[:3]


QUERY_TEMPLATES = {
    "SOFTWARE_SAAS": ["empresa de software {t} Valencia", "empresa SaaS {t} España"],
    "TECH_CONSULTING": ["consultora tecnológica {t} Valencia", "empresa transformación digital {t} Valencia"],
    "CLOUD_INFRA_MSP": ["empresa servicios cloud {t} Valencia", "proveedor servicios gestionados IT {t} Valencia"],
    "AI_DATA_PRODUCT": ["empresa inteligencia artificial {t} Valencia", "empresa datos automatización {t} Valencia"],
    "INTERNAL_IT_DEPT": ["empresa Valencia departamento de sistemas {t}", "empresa Valencia equipo de desarrollo propio"],
    "INDUSTRY_WITH_IT": ["empresa logística Valencia departamento IT", "empresa industrial Valencia transformación digital"],
    "LARGE_WITH_TECH": ["gran empresa con centro tecnológico en Valencia", "hub tecnológico multinacional Valencia"],
}


def seed_queries(seed: Company) -> list[str]:
    techs = [t for t in (seed.tech_stack or []) if 2 < len(t) < 25][:2] or [""]
    qs = [tpl.format(t=t).replace("  ", " ").strip() for tpl in QUERY_TEMPLATES.get(seed.category, []) for t in techs]
    qs.append(f"empresas similares a {seed.name} Valencia")
    return list(dict.fromkeys(qs))


# ---------- modules ----------
def mod_seeds(db: Session, run: DiscoveryRun) -> None:
    run.items_new = ensure_seeds(db)
    run.items_found = len(SEEDS)


def _verify_queue(db: Session, limit: int) -> list[Company]:
    stale = utcnow() - timedelta(days=60)
    cs = [c for c in db.scalars(select(Company).where(Company.feedback.is_distinct_from("IRRELEVANT")))
          if not c.verification or (c.verification.get("status") in (None, "SITE_UNREACHABLE") and
                                    c.verification.get("checked_at", "") < stale.isoformat())]
    rank = lambda c: (0 if c.is_seed else 1 if c.feedback == "FAVORITE" else 2 if (c.discovery_source or "").startswith("seed")  # noqa: E731
                      else 3 if text.location_kind(c.location or "") == "VALENCIA" else 4 if c.ats else 5,
                      c.website is None, c.id)  # a known website needs no web search to find it
    return sorted(cs, key=rank)[:limit]


def mod_verify(db: Session, run: DiscoveryRun, limit: int = 50) -> None:
    for c in _verify_queue(db, limit):
        run.items_found += 1
        try:
            v = verify(db, c)
            classify(db, c)
            run.items_new += v.get("status") == "VERIFIED"
            db.commit()
        except llm.LLMUnavailable as e:
            db.rollback()
            run.error = str(e)
            break
        except Exception as e:
            db.rollback()
            log.warning("verify %s: %s", c.name, e)


def mod_expand(db: Session, run: DiscoveryRun, per_run: int = 12) -> None:
    """Searches for companies similar to verified seeds and favourites. Results are only candidates."""
    from .config import get_settings
    cfg = get_settings()
    if not (cfg.search_provider == "tavily" and cfg.search_api_key):
        run.error = "web search not configured (free Tavily key): seed expansion skipped"
        return
    src = db.scalar(select(SourceRegistry).where(SourceRegistry.key == "seed_expansion"))
    done = set((src.config or {}).get("done", [])) if src else set()
    anchors = [c for c in db.scalars(select(Company).where((Company.is_seed.is_(True)) | (Company.feedback == "FAVORITE")))
               if c.category in RELEVANT]
    queries = [(a, q) for a in anchors for q in seed_queries(a) if q not in done][:per_run]
    for anchor, q in queries:
        try:
            results = sources.tavily(q, cfg.search_api_key)
        except Exception as e:
            run.error = f"search failed: {e}"
            break
        for res in results:
            cand = sources.company_from_result(res)
            if not cand:
                continue
            run.items_found += 1
            c, new = upsert_company(db, name=cand["name"], source=f"seed:{anchor.name}", website=cand["website"],
                                    evidence=res.get("url"), raw={"query": q})
            run.items_new += new
        done.add(q)
        db.commit()
    if src:
        src.config = {**(src.config or {}), "done": sorted(done)[-500:]}
    db.commit()


def mod_score(db: Session, run: DiscoveryRun) -> None:
    anchors = [c for c in db.scalars(select(Company).where((Company.is_seed.is_(True)) | (Company.feedback == "FAVORITE")))
               if c.category in RELEVANT]
    for c in db.scalars(select(Company)):
        classify(db, c)
        if c.verification and c.verification.get("status") == "VERIFIED" and not c.is_seed:
            c.similar_to = similarity(c, anchors)
        run.items_found += 1
    db.commit()
    run.items_new = db.query(Company).filter(Company.recommendation.in_(["HIGH_PRIORITY", "WORTH_CONTACTING"])).count()
