"""Tailored CV, cover letter and outreach email from VERIFIED profile data only.

The master CV file is never touched: tailored documents are new files built from verified rows, with
parent_document_id pointing at the master. Every generated text passes a truthfulness check: any technology
it names must exist in the verified profile, otherwise that text is replaced by the verified original."""
import html
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..discovery import text
from ..models import (Company, DocKind, Document, Education, Experience, Job, Opportunity, Project, Skill,
                      UserProfile)
from . import llm, prompts, storage

ES_WORDS = re.compile(r"\b(el|la|los|las|de|del|para|con|en|una|un|que|y|experiencia|requisitos|ofrecemos|empresa)\b")
EN_WORDS = re.compile(r"\b(the|and|for|with|you|our|we|experience|requirements|team|will|of|to)\b")


class NotReady(Exception):
    """Profile is not verified enough to generate truthful documents."""


class Untruthful(NotReady):
    """Every attempt at this one text named technologies your profile does not have (the profile itself is fine)."""


ATTEMPTS = 3


def _avoid(bad: list[str]) -> str:
    return (f" Do not name {', '.join(bad)} anywhere in the text, not even to describe the company or its work: "
            "the student's verified profile does not include it.")


def language_of(t: str) -> str:
    t = text._t(t)[:5000]
    return "es" if len(ES_WORDS.findall(t)) > len(EN_WORDS.findall(t)) else "en"


def pick_language(db: Session, target: str) -> str:
    """Settings -> application_language: "es" (default), "en", or "auto" (language of the company/job text)."""
    from . import settings_store
    choice = settings_store.get(db, "application_language")
    return language_of(target) if choice == "auto" else choice


def verified(db: Session) -> dict:
    p = db.scalar(select(UserProfile))
    v = lambda m: list(db.scalars(select(m).where(m.verified.is_(True)).order_by(m.id)))  # noqa: E731
    d = {"profile": p, "skills": v(Skill), "projects": v(Project), "experiences": v(Experience), "education": v(Education)}
    if not d["skills"] or not d["education"] or not (p and p.full_name and p.email):
        raise NotReady("Import your CV first (Documents -> Parse into profile) and fill in name and email in Profile.")
    return d


def _allowed_terms(v: dict) -> set[str]:
    blob = " ".join([*(s.name for s in v["skills"]), *(f"{p.name} {p.description} {' '.join(p.technologies or [])}" for p in v["projects"]),
                     *(f"{e.title} {e.description}" for e in v["experiences"])])
    return set(text.technologies(blob)) | {s.name for s in v["skills"]}


def unsupported(generated: str, allowed: set[str]) -> list[str]:
    """Technologies named in generated text that are not in the verified profile."""
    return [t for t in text.technologies(generated) if t not in allowed]


def _profile_block(v: dict) -> str:
    p = v["profile"]
    lines = [f"Name: {p.full_name}", f"Studies: {p.degree} at {p.university}, {p.academic_year}, graduating {p.graduation_year}",
             f"Location: {p.location}", f"Languages: {', '.join(f'{l['name']} {l.get('level') or ''}' for l in p.languages if l.get('verified'))}",
             f"Skills: {', '.join(s.name for s in v['skills'])}"]
    lines += [f"Project [{x.id}] {x.name}: {x.description} (tech: {', '.join(x.technologies or [])})" for x in v["projects"]]
    lines += [f"Experience [{x.id}] {x.title} at {x.organization} ({x.start_date}-{x.end_date}): {x.description}" for x in v["experiences"]]
    lines += [f"Education: {e.degree} {e.field or ''}, {e.institution} ({e.start_date}-{e.end_date})" for e in v["education"]]
    if p.summary_en:
        lines.append(f"Own summary: {p.summary_en}")
    if links := [x for x in dict.fromkeys((p.links or {}).values()) if x]:
        lines.append(f"Website and profiles: {', '.join(links)}")
    return "\n".join(lines)


def target_info(db: Session, opp: Opportunity) -> tuple[Company, Job | None, str]:
    c = db.get(Company, opp.company_id)
    job = db.get(Job, opp.job_id) if opp.job_id else None
    block = f"Company: {c.name}\nIndustry: {c.industry}\nAbout: {c.description}\n"
    if job:
        block += f"Role: {job.title}\nLocation: {job.location}\nAd:\n{(job.description or '')[:5000]}"
    else:
        block += "Unsolicited internship request (not an application to any advertised job).\n"
        hiring = [j.title for j in db.scalars(select(Job).where(Job.company_id == c.id, Job.status == "OPEN"))][:5]
        if hiring:
            block += ("They are currently hiring for: " + "; ".join(hiring) + ". You may say the team is growing, "
                      "but do NOT apply for these roles.\n")
        block += opp.opportunity_explanation or ""
    return c, job, block


def match(v: dict, job: Job | None, company: Company) -> dict:
    wanted = set(job.technologies or []) if job else set(company.tech_stack or [])
    mine = {s.name for s in v["skills"]} | _allowed_terms(v)
    return {"matching": sorted(wanted & mine), "gaps": sorted(wanted - mine)}


# ---------- generation ----------
def general_cv(db: Session, opp: Opportunity) -> tuple[Document, dict]:
    """CV built straight from your verified profile, no AI: same file for every unsolicited email
    (regenerated automatically when your profile changes, since the content hash changes)."""
    v = verified(db)
    company, job, target = target_info(db, opp)
    lang = pick_language(db, target)
    p = v["profile"]
    summary = (p.summary_es if lang == "es" else p.summary_en) or p.summary_en or p.summary_es or ""
    page = _cv_html(v, lang, summary, [s.name for s in v["skills"]], {})
    analysis = {**match(v, job, company), "warnings": [], "language": lang, "general_cv": True}
    doc = _save_pdf(db, page, f"CV_{_slug(p.full_name or 'CV')}_{lang}.pdf", DocKind.TAILORED_CV, lang, opp, v,
                    {"language": lang, "general": True})
    return doc, analysis


def outreach_email(db: Session, opp: Opportunity, to: str) -> dict:
    v = verified(db)
    company, job, target = target_info(db, opp)
    lang = pick_language(db, target)
    task, allowed = f"Write it in {'Spanish' if lang == 'es' else 'English'}.", _allowed_terms(v)
    for _ in range(ATTEMPTS):  # it named something you don't have: ask again, saying what to leave out
        d = llm.structured(prompts.EmailDraft, prompts.OUTREACH_SYSTEM, f"VERIFIED PROFILE:\n{_profile_block(v)}\n\n"
                           f"COMPANY:\n{target}", task)
        if not (bad := unsupported(f"{d.subject} {d.body}", allowed)):
            return {"to": to, "subject": d.subject.strip()[:120],
                    "body": d.body.strip() + "\n\n" + signature(v["profile"], lang), "language": lang}
        task += _avoid(bad)
    raise Untruthful(f"generated email mentioned unverified skills {bad}; not used")


def manual_message(db: Session, opp: Opportunity, channel: str, max_chars: int) -> str:
    """Text you paste into a contact form or a LinkedIn message: nothing can be attached, max_chars at most."""
    v = verified(db)
    _, _, target = target_info(db, opp)
    lang = pick_language(db, target)
    where = "a company contact form" if channel == "FORM" else "a LinkedIn message"
    task = (f"Write it in {'Spanish' if lang == 'es' else 'English'}. It is pasted into {where}, so nothing can be "
            f"attached: do not say a CV is attached; offer to send the CV by email and mention the student's website. "
            f"No subject line. Sign with the name only. At most {max_chars - 60} characters in total.")
    allowed, bad = _allowed_terms(v), []
    for _ in range(ATTEMPTS):
        d = llm.structured(prompts.EmailDraft, prompts.MANUAL_SYSTEM, f"VERIFIED PROFILE:\n{_profile_block(v)}\n\n"
                           f"COMPANY:\n{target}", task)
        if bad := unsupported(d.body, allowed):
            task += _avoid(bad)
        elif len(d.body.strip()) <= max_chars:
            return d.body.strip()
    if bad:
        raise Untruthful(f"generated message mentioned unverified skills {bad}; not used")
    raise NotReady(f"could not fit the message in {max_chars} characters; try a larger limit")


def followup_email(prev: dict, name: str) -> dict:
    es = prev.get("language") == "es"
    body = ("Hola,\n\nQuería hacer un breve seguimiento de mi mensaje anterior sobre unas prácticas curriculares. "
            "Si no es el momento o no es la persona adecuada, lo entiendo perfectamente; ¡gracias igualmente!"
            if es else
            "Hello,\n\nI wanted to briefly follow up on my previous message about a curricular internship. "
            "If this isn't the right time or person, I completely understand. Thank you either way!")
    return {"to": prev["to"], "subject": ("Re: " + prev.get("subject", "")).strip(), "body": f"{body}\n\n{name}",
            "language": prev.get("language")}


def signature(p: UserProfile, lang: str) -> str:
    role = "Estudiante de Ingeniería Informática" if lang == "es" else "Computer Engineering student"
    seen, uniq = set(), []
    for v in (p.links or {}).values():  # the same link can be stored under several keys
        k = (v or "").lower().rstrip("/").removeprefix("https://").removeprefix("http://").removeprefix("www.")
        if v and k not in seen:
            seen.add(k)
            uniq.append(v)
    links = " · ".join(uniq)
    return "\n".join(filter(None, [p.full_name, f"{role}, {p.university}", p.phone, p.email, links]))


# ---------- rendering ----------
CSS = """body{font-family:Segoe UI,Arial,sans-serif;font-size:10.5pt;color:#111;margin:28px 36px}
h1{font-size:20pt;margin:0}h2{font-size:11pt;text-transform:uppercase;letter-spacing:.06em;border-bottom:1px solid #999;
margin:16px 0 6px;padding-bottom:2px}.muted{color:#555}ul{margin:4px 0 0 18px;padding:0}li{margin:2px 0}p{margin:6px 0}"""
L = {"en": ("Profile", "Skills", "Projects", "Experience", "Education", "Languages"),
     "es": ("Perfil", "Habilidades", "Proyectos", "Experiencia", "Formación", "Idiomas")}


def _wrap(body: str) -> str:
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{body}</body></html>"


def _cv_html(v, lang, summary, skills, bullets) -> str:
    p, t, e = v["profile"], L[lang], html.escape
    contact = " · ".join(e(x) for x in [p.location, p.email, p.phone, *(p.links or {}).values()] if x)
    out = [f"<h1>{e(p.full_name)}</h1><p class='muted'>{contact}</p>"]
    if summary:
        out.append(f"<h2>{t[0]}</h2><p>{e(summary)}</p>")
    out.append(f"<h2>{t[1]}</h2><p>{e(', '.join(skills))}</p>")
    if v["projects"]:
        out.append(f"<h2>{t[2]}</h2><ul>" + "".join(
            f"<li><b>{e(x.name)}</b> — {e(bullets.get(('p', x.id), x.description or ''))}"
            f"{' <span class=muted>(' + e(', '.join(x.technologies)) + ')</span>' if x.technologies else ''}</li>"
            for x in v["projects"]) + "</ul>")
    if v["experiences"]:
        out.append(f"<h2>{t[3]}</h2><ul>" + "".join(
            f"<li><b>{e(x.title)}</b>{', ' + e(x.organization) if x.organization else ''} "
            f"<span class=muted>{e(x.start_date or '')}–{e(x.end_date or '')}</span><br>{e(bullets.get(('e', x.id), x.description or ''))}</li>"
            for x in v["experiences"]) + "</ul>")
    out.append(f"<h2>{t[4]}</h2><ul>" + "".join(
        f"<li><b>{e(x.degree or '')}</b> {e(x.field or '')}, {e(x.institution)} <span class=muted>{e(x.start_date or '')}–{e(x.end_date or '')}</span>"
        f"{' · ' + e(x.grade) if x.grade else ''}</li>" for x in v["education"]) + "</ul>")
    langs = [f"{l['name']}{': ' + l['level'] if l.get('level') else ''}" for l in p.languages if l.get("verified")]
    if langs:
        out.append(f"<h2>{t[5]}</h2><p>{e(' · '.join(langs))}</p>")
    return _wrap("".join(out))


def render_pdf(page_html: str) -> bytes:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page()
        pg.set_content(page_html)
        pdf = pg.pdf(format="A4", print_background=True)
        b.close()
    return pdf


def _save_pdf(db, page, filename, kind, lang, opp, v, meta) -> Document:
    data = render_pdf(page)
    path, sha = storage.save(data, filename)
    master = db.scalar(select(Document).where(Document.is_master.is_(True), Document.language == lang)) or \
        db.scalar(select(Document).where(Document.is_master.is_(True)))
    doc = db.scalar(select(Document).where(Document.sha256 == sha, Document.kind == kind))
    if doc is None:
        doc = Document(kind=kind, language=lang, filename=filename, path=path, sha256=sha, mime="application/pdf",
                       size=len(data), opportunity_id=opp.id, parent_document_id=master.id if master else None,
                       extracted_text=None, meta=meta)
        db.add(doc)
        db.flush()
    return doc


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:40]
