"""Phase 3 research: hiring signals, public contacts, company-level opportunity classification.

Signals come from (a) the company's own open vacancies (no AI) and (b) public news headlines (Google News RSS)
classified by the local model. Contacts come only from the company's own public website.
Nothing here contacts anyone."""
import logging
import re
import xml.etree.ElementTree as ET
from datetime import timedelta
from urllib.parse import quote_plus, urljoin

from sqlalchemy import select
from sqlalchemy.orm import Session

from .discovery import http, text
from .discovery.ats import _dt
from .models import (Company, CompanySignal, Contact, DiscoveryRun, EmailStatus, Job, OppCategory, Opportunity,
                     UserProfile, utcnow)
from .services import llm, prompts

log = logging.getLogger("intel")
SIGNAL_TTL = timedelta(days=60)

# weight of each signal type in the opportunity score (before confidence)
WEIGHTS = {"GRADUATE_PROGRAM": 35, "INTERNSHIP_PROGRAM": 40, "JUNIOR_HIRING": 30, "ENGINEERING_HIRING": 25,
           "HIRING": 25, "FUNDING": 25, "EXPANSION": 20, "NEW_OFFICE": 20, "NEW_PRODUCT": 12,
           "TECH_TRANSFORMATION": 15, "PARTNERSHIP": 8, "ACQUISITION": 10}


def _add_signal(db: Session, c: Company, kind: str, url: str, evidence: str, rationale: str, conf: float,
                published=None) -> bool:
    if db.scalar(select(CompanySignal).where(CompanySignal.company_id == c.id, CompanySignal.signal_type == kind,
                                             CompanySignal.source_url == url)):
        return False
    db.add(CompanySignal(company_id=c.id, signal_type=kind, source_url=url, evidence=evidence[:2000],
                         rationale=rationale, confidence=round(conf, 2), published_at=published,
                         revalidate_at=utcnow() + SIGNAL_TTL))
    return True


# ---------- signals ----------
def job_signals(db: Session, c: Company) -> int:
    """Rule-based signals from the company's own open, relevant vacancies."""
    jobs = list(db.scalars(select(Job).where(Job.company_id == c.id, Job.status == "OPEN")))
    n = 0
    for j in jobs:
        t = text._t(j.title)
        if j.classification == "INTERNSHIP":
            n += _add_signal(db, c, "INTERNSHIP_PROGRAM", j.url, f"Open internship: {j.title}",
                             "The company is recruiting interns right now.", 0.95, j.published_at)
        elif text.JUNIOR.search(t):
            n += _add_signal(db, c, "JUNIOR_HIRING", j.url, f"Open junior role: {j.title}",
                             "Hiring juniors suggests capacity to mentor early-career people.", 0.8, j.published_at)
        else:
            n += _add_signal(db, c, "ENGINEERING_HIRING", j.url, f"Open tech role: {j.title}",
                             "The tech team is growing; growing teams often take interns.", 0.6, j.published_at)
    return n


def news(name: str, limit: int = 8) -> list[dict]:
    q = f'"{name}" (financiación OR ronda OR expansión OR "nueva oficina" OR contrata OR ingenieros OR funding OR hiring OR "new office" OR launches)'
    r = http.request("GET", f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=es&gl=ES&ceid=ES:es")
    r.raise_for_status()
    out = []
    cutoff = utcnow() - timedelta(days=240)
    for it in ET.fromstring(r.content).iter("item"):
        pub = _dt(it.findtext("pubDate"))
        if pub and pub < cutoff:
            continue
        out.append({"title": it.findtext("title") or "", "url": it.findtext("link") or "", "published": pub})
    return out[:limit]


def news_signals(db: Session, c: Company) -> int:
    items = [i for i in news(c.name) if text.norm_company(c.name) in text.norm(i["title"])]  # must name the company
    if not items:
        return 0
    listing = "\n".join(f"[{i}] {it['title']}" for i, it in enumerate(items))
    batch = llm.structured(prompts.SignalBatch, prompts.SIGNALS_SYSTEM, listing,
                           f"Company: {c.name}. Classify each headline by index.", bulk=True)
    n = 0
    for s in batch.signals:
        if s.signal_type == "NONE" or s.confidence < 0.4 or not 0 <= s.index < len(items):
            continue
        it = items[s.index]
        n += _add_signal(db, c, s.signal_type, it["url"], it["title"], s.rationale, s.confidence, it["published"])
    return n


# ---------- contacts ----------
EMAIL_RX = re.compile(r"(?<![\w.+-])([a-z0-9._%+-]{1,64}@[a-z0-9.-]+\.[a-z]{2,})(?![\w-])", re.I)
PAGE_WORDS = re.compile(r"team|equipo|about|nosotros|quienes|who-we-are|contact|contacto|careers?|empleo|trabaja|people", re.I)
ROLE_MAILBOX = {"jobs": 1, "careers": 1, "career": 1, "empleo": 1, "rrhh": 1, "hr": 1, "talent": 1, "talento": 1,
                "recruiting": 1, "recruitment": 1, "people": 1, "seleccion": 1, "practicas": 1, "internships": 1,
                "trabajo": 1, "cv": 1, "info": 9, "hello": 9, "hola": 9, "contact": 9, "contacto": 9}
PRIORITY = [(1, r"talent|recruit|seleccion|reclutamiento|people partner"), (2, r"technical recruit|tech recruit"),
            (3, r"\bhr\b|human resources|recursos humanos|rrhh|people"), (4, r"engineering manager|head of engineering"),
            (5, r"\bcto\b|chief technology"), (6, r"development manager|software manager|head of development|jefe de desarrollo"),
            (7, r"it manager|it director|director de sistemas|responsable de it"), (8, r"intern|practicas|university|campus")]


def priority(position: str) -> int:
    p = text._t(position)
    for pr, rx in PRIORITY:
        if re.search(rx, p):
            return pr
    return 9


def has_mx(domain: str) -> bool:
    try:
        import dns.resolver
        return bool(dns.resolver.resolve(domain, "MX", lifetime=5))
    except Exception:
        return False


AT_RX = re.compile(r"\s*(?:\[at\]|\(at\)|\[arroba\]|\(arroba\)|\{at\})\s*", re.I)
DOT_RX = re.compile(r"\s*(?:\[dot\]|\(dot\)|\[punto\]|\(punto\))\s*", re.I)


def _emails(blob: str) -> set[str]:
    """Addresses in a page, including 'info [at] acme [dot] es' and mailto: links."""
    blob = DOT_RX.sub(".", AT_RX.sub("@", blob))
    return {e.lower().rstrip(".") for e in EMAIL_RX.findall(blob)}


def find_contacts(db: Session, c: Company, use_ai: bool = False) -> int:
    """Published addresses on the company's own domain: its website (also JavaScript-built sites), then a web search
    for '@domain' as a last resort. Only addresses that are really written somewhere; nothing is guessed."""
    if not c.website or not c.domain:
        return 0
    pages = {c.website: http.get_html(c.website)}
    for href in re.findall(r'href="([^"#]+)"', pages[c.website][:2_000_000]):
        url = urljoin(c.website, href)
        if len(pages) >= 5:
            break
        if text.domain_of(url) == c.domain and PAGE_WORDS.search(url) and url not in pages:
            try:
                pages[url] = http.get_html(url)
            except Exception:
                continue
    mx = has_mx(c.domain)
    status = EmailStatus.VERIFIED if mx else EmailStatus.PUBLISHED_UNVERIFIED

    def take(found: dict[str, str]) -> int:
        n = 0
        for email, url in found.items():
            dom = email.split("@")[1]
            if dom.endswith((".png", ".jpg", ".svg", ".webp")) or "example" in dom or "sentry" in dom:
                continue
            if not (dom == c.domain or dom.endswith("." + c.domain)):
                continue  # only addresses on the company's own domain
            local = email.split("@")[0]
            name = f"{local}@ mailbox" if local in ROLE_MAILBOX else local
            n += _upsert_contact(db, c, name, "Published mailbox" if local in ROLE_MAILBOX else "Published address",
                                 email, status, url, ROLE_MAILBOX.get(local, 5))
        return n

    def own(found: dict[str, str]) -> bool:
        return any(e.split("@")[1].endswith(c.domain) for e in found)

    found = {e: u for u, h in pages.items() for e in _emails(h)}
    if not own(found):  # JavaScript site: the address appears only after rendering
        from .companies import render_html
        for u in list(pages)[:3]:
            if h := render_html(u):
                found.update({e: u for e in _emails(h)})
    if not own(found):
        from .config import get_settings
        cfg = get_settings()
        if cfg.search_provider == "tavily" and cfg.search_api_key:
            from .discovery import sources
            try:
                for r in sources.tavily(f'"@{c.domain}" {c.name} contacto email', cfg.search_api_key, max_results=5):
                    found.update({e: r.get("url", "web search") for e in _emails(f"{r.get('title', '')} {r.get('content', '')}")})
            except Exception as e:
                log.warning("contact search %s: %s", c.name, e)
    n = take(found)
    for url, html in pages.items():
        if use_ai and PAGE_WORDS.search(url) and re.search(r"team|equipo|about|nosotros|quienes|people", url, re.I):
            plain = text.html_to_text(html)
            try:
                people = llm.structured(prompts.PeopleList, prompts.CONTACTS_SYSTEM, plain[:6000],
                                        f"Company: {c.name}. List the people.", bulk=True).people
            except llm.LLMUnavailable as e:
                log.warning("contacts llm %s: %s", c.name, e)
                people = []
            for p in people:
                if text.norm(p.full_name) and text.norm(p.full_name) in text.norm(plain):  # grounding: name is on the page
                    n += _upsert_contact(db, c, p.full_name.strip(), p.position.strip(), None, EmailStatus.UNKNOWN,
                                         url, priority(p.position))
    return n


def _upsert_contact(db, c, name, position, email, status, source, prio) -> bool:
    ct = db.scalar(select(Contact).where(Contact.company_id == c.id, Contact.full_name == name))
    if ct:
        ct.last_verified_at = utcnow()
        if email and not ct.email:
            ct.email, ct.email_status = email, status
        return False
    db.add(Contact(company_id=c.id, full_name=name[:255], position=position[:255], email=email, email_status=status,
                   source_url=source, priority=prio, last_verified_at=utcnow()))
    db.flush()
    return True


NOT_FOR_APPLICATIONS = re.compile(r"^(comercial|ventas|sales|marketing|press|prensa|comunicacion|media|facturacion|"
                                  r"billing|invoices?|admin|compras|purchasing|pedidos|orders|shop|tienda|noreply|no-reply|dpo|privacy|privacidad|"
                                  r"gdpr|rgpd|lopd|legal|abuse|support|soporte|help|ayuda|members|socios|newsletter|webmaster|services?|servicios|"
                                  r"investors?|ir$|analyst|relations|hotline|vertrieb|partners?|clientes|customers?|accounts?|booking|reservas)")


def best_contact(db: Session, company_id: int) -> Contact | None:
    """Best published address for an application: jobs@/rrhh@ first, then general ones like info@.
    Never INFERRED/UNKNOWN addresses, and never sales/marketing/billing mailboxes."""
    for ct in db.scalars(select(Contact).where(
            Contact.company_id == company_id, Contact.do_not_contact.is_(False), Contact.email.is_not(None),
            Contact.email_status.in_([EmailStatus.VERIFIED, EmailStatus.PUBLISHED_UNVERIFIED]))
            .order_by(Contact.priority, Contact.email_status != EmailStatus.VERIFIED)):
        if not NOT_FOR_APPLICATIONS.search(ct.email.split("@")[0]):
            return ct
    return None


TECH_SECTORS = ("software", "cybersecurity", "fintech", "edtech", "healthtech", "medtech", "productivity",
                "enterprise", "gaming", "crypto", "web3", "deeptech", "industry 4.0", "civictech", "govtech",
                "legaltech", "recruiting", "traveltech", "it", "telecom", "artificial intelligence", "saas")
STRONG_SOFTWARE = re.compile(r"software|\bsaas\b|desarrollo (de )?(software|aplicaciones|apps|web)|developer|programaci|"
                             r"inteligencia artificial|artificial intelligence|machine learning|ciberseguridad|cybersecurity|"
                             r"\bcloud\b|\berp\b|\bcrm\b|servicios it|it services|consultoria (it|tecnologica)|aplicaciones moviles|"
                             r"mobile app")
SOFTWARE_WORDS = re.compile(r"software|platform|plataforma|\bapps?\b|\bsaas\b|\bai\b|\bia\b|data|datos|digital|web|online")


def is_it_company(db: Session, c: Company) -> bool:
    """Software/IT company: found by a tech map search, in the tech dataset, hiring for tech roles, described with
    clearly software-specific words, or in a software sector of the directory and describing a software product."""
    if c.discovery_source in ("google_maps", "dataset_spanish_tech"):
        return True
    if db.scalar(select(Job.id).where(Job.company_id == c.id, Job.status == "OPEN").limit(1)):
        return True
    desc = text._t(f"{c.name} {c.description or ''}")
    if STRONG_SOFTWARE.search(desc):
        return True
    sector = text._t(c.industry or "")
    return any(t in sector for t in TECH_SECTORS) and bool(SOFTWARE_WORDS.search(desc))


# ---------- company opportunity ----------
def analyze_company(db: Session, c: Company) -> None:
    """Scores and classifies the company (app/companies.py). Whether it gets an email is its stage (app/stage.py)."""
    from . import companies
    companies.classify(db, c)


def reachable(db: Session, c: Company) -> bool:
    """Workable for you: in the Valencia area, or remote for a company based in Spain (Settings -> outreach areas)."""
    from .services import settings_store
    ev = (c.verification or {}).get("evidence") or {}
    jobs = list(db.scalars(select(Job).where(Job.company_id == c.id, Job.status == "OPEN")))
    kinds = {text.location_kind(j.location, remote_flag=j.modality == "REMOTE") for j in jobs}
    allowed = settings_store.get(db, "outreach_areas")
    in_valencia = (text.location_kind(c.location or "") == "VALENCIA" or bool(ev.get("valencia_evidence"))
                   or "VALENCIA" in kinds)
    # NOTE: "based in Spain" = Spanish location/domain or a job posted for Spain; add HQ country if this misfires
    in_spain = (text.location_kind(c.location or "") in ("VALENCIA", "SPAIN") or (c.domain or "").endswith(".es")
                or any(text.SPAIN.search(text._t(j.location)) for j in jobs))
    remote = (bool(ev.get("remote_evidence")) or "REMOTE_EU" in kinds) and in_spain
    return (in_valencia and "VALENCIA" in allowed) or (remote and "REMOTE" in allowed)


def company_fit(db: Session, c: Company) -> tuple[float, str]:
    p = db.scalar(select(UserProfile))
    interests = [text.norm(i) for i in (p.interests if p else [])]
    blob = text.norm(f"{c.industry} {c.description} {' '.join(c.tech_stack or [])}")
    why, s = [], 40.0
    hits = [i for i in interests if i and any(w in blob for w in i.split() if len(w) > 3)]
    if hits:
        s += min(30, 10 * len(hits)); why.append(f"matches interests: {', '.join(hits[:3])}")
    loc = text.location_kind(c.location or "")
    if loc == "VALENCIA":
        s += 25; why.append("based in Valencia (+25)")
    elif loc == "SPAIN":
        s += 10; why.append("based in Spain (+10)")
    if text.TECH_ROLE.search(blob):
        s += 5; why.append("technology company (+5)")
    return min(s, 100.0), "; ".join(why) or "little information about the company"


def _aware(d):
    return d if d.tzinfo else d.replace(tzinfo=utcnow().tzinfo)


# ---------- modules (registered in pipeline.py) ----------
def _targets(db: Session, key: str, limit: int, days: int) -> list[Company]:
    cutoff = (utcnow() - timedelta(days=days)).isoformat()
    cs = [c for c in db.scalars(select(Company).where(Company.website.is_not(None)))
          if (c.raw or {}).get(key, "") < cutoff]
    # Valencia first, then companies with jobs/potential, then the rest
    rank = {"VALENCIA": 0, "SPAIN": 1}
    good = {"HIGH_PRIORITY": 0, "WORTH_CONTACTING": 1}
    cs.sort(key=lambda c: (good.get(c.recommendation or "", 2), rank.get(text.location_kind(c.location or ""), 2),
                           0 if c.classification in (OppCategory.CONFIRMED_INTERNSHIP, OppCategory.OTHER_VACANCY,
                                                     OppCategory.POTENTIAL) else 1, c.id))
    return cs[:limit]


def mod_signals(db: Session, run: DiscoveryRun, limit: int = 12) -> None:
    for c in db.scalars(select(Company)):
        run.items_new += job_signals(db, c)
    db.commit()
    for c in _targets(db, "signals_checked_at", limit, 14):
        run.items_found += 1
        try:
            run.items_new += news_signals(db, c)
        except llm.LLMUnavailable as e:
            run.error = str(e)
            break
        except Exception as e:
            log.warning("news %s: %s", c.name, e)
        c.raw = {**(c.raw or {}), "signals_checked_at": utcnow().isoformat()}
        db.commit()


def mod_contacts(db: Session, run: DiscoveryRun, limit: int = 40) -> None:
    for c in _targets(db, "contacts_checked_at", limit, 30):
        run.items_found += 1
        try:
            run.items_new += find_contacts(db, c)
        except Exception as e:
            log.warning("contacts %s: %s", c.name, e)
        c.raw = {**(c.raw or {}), "contacts_checked_at": utcnow().isoformat()}
        db.commit()


def mod_analyze(db: Session, run: DiscoveryRun) -> None:
    for c in db.scalars(select(Company)):
        job_signals(db, c)  # their non-internship tech jobs count as "they are hiring engineers"
        analyze_company(db, c)
        run.items_found += 1
    db.commit()
    run.items_new = db.query(Opportunity).filter(Opportunity.category == OppCategory.POTENTIAL).count()
