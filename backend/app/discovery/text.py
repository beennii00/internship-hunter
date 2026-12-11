"""Pure text rules: normalisation, dedupe keys, bilingual classification, tech extraction, fit score.
No I/O here, so every rule is unit-tested in tests/test_text.py."""
import hashlib
import html
import re
import unicodedata
from urllib.parse import urlsplit

# ---------- normalisation ----------
NON_COMPANY_HOSTS = (
    "greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "myworkdayjobs.com", "workable.com",
    "recruitee.com", "personio.de", "personio.com", "teamtailor.com", "linkedin.com", "indeed.", "glassdoor.",
    "infojobs.net", "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "github.com",
    "google.com", "breezy.hr", "bamboohr.com", "join.com", "welcometothejungle.com", "startupvalencia.org",
)


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", strip_accents((s or "").lower())).strip()


def norm_company(name: str) -> str:
    n = norm(name)
    return re.sub(r"\b(s ?l ?u?|s ?a|sl|sa|slu|gmbh|ltd|inc|llc|bv|group|grupo|spain|espana)\b", "", n).strip() or n


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    if "://" not in url:
        url = "https://" + url
    host = urlsplit(url).hostname or ""
    host = host.lower().removeprefix("www.")
    if not host or "." not in host or any(h in host for h in NON_COMPANY_HOSTS):
        return None
    return host


def canonical_url(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{(p.hostname or '').lower()}{p.path.rstrip('/')}"


def job_hash(company: str, title: str, location: str | None) -> str:
    key = f"{norm_company(company)}|{norm(title)}|{norm(location)}"
    return hashlib.sha256(key.encode()).hexdigest()


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)  # Greenhouse returns escaped HTML
    s = re.sub(r"<(script|style|noscript|svg)\b[^>]*>.*?</\1>", " ", s, flags=re.I | re.S)  # code is not page text
    s = re.sub(r"<(br|/p|/li|/h\d|/div)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"[ \t\xa0]+", " ", re.sub(r"\n\s*\n+", "\n\n", s)).strip()


# ---------- bilingual vocabularies ----------
def _rx(words: list[str]) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])(" + "|".join(words) + r")(?![a-z0-9])")


INTERN = _rx([r"intern", r"interns", r"internship", r"internships", r"becari[oa]s?", r"becas?", r"practicas?", r"praktikum", r"praktikant",
              r"trainee", r"traineeship", r"working student", r"werkstudent", r"stage", r"stagiaire",
              r"pasantia", r"estudiante", r"student", r"apprentice", r"apprenticeship"])
JUNIOR = _rx([r"junior", r"jr", r"entry level", r"entry-level", r"graduate", r"new grad", r"recien titulad[oa]",
              r"early career", r"associate engineer"])
SENIOR = _rx([r"senior", r"sr", r"lead", r"principal", r"staff", r"head", r"manager", r"director", r"architect",
              r"vp", r"chief", r"expert", r"jefe", r"responsable"])
TECH_ROLE = _rx([
    r"software", r"developer", r"developers", r"desarrollo", r"development", r"desarrollador[a]?", r"programador[a]?", r"programmer", r"backend",
    r"back end", r"back-end", r"frontend", r"front end", r"front-end", r"full ?stack", r"full-stack", r"fullstack",
    r"net", r"c#", r"java", r"python", r"javascript", r"typescript", r"node", r"react", r"angular", r"flutter",
    r"mobile", r"ios", r"android", r"web", r"data", r"datos", r"analytics", r"bi", r"cloud", r"devops", r"sre",
    r"platform", r"infrastructure", r"infraestructura", r"qa", r"test", r"testing", r"automation", r"ml",
    r"machine learning", r"ai", r"ia", r"inteligencia artificial", r"artificial intelligence", r"llm", r"it",
    r"sistemas", r"systems", r"ciberseguridad", r"cybersecurity", r"security", r"seguridad informatica",
    r"informatica", r"informatico", r"tecnologia", r"technology", r"tech", r"digital", r"sap", r"erp", r"crm",
    r"consultor[a]? tecnologic[oa]", r"it consultant", r"technology consultant", r"it risk", r"tech risk",
    r"it governance", r"it audit", r"grc", r"ingenier[oa] informatic[oa]", r"computer", r"computing",
])
SPAIN = _rx([r"spain", r"espana", r"es", r"valencia", r"madrid", r"barcelona", r"sevilla", r"seville", r"malaga",
             r"bilbao", r"zaragoza", r"alicante", r"castellon", r"murcia", r"granada", r"vigo", r"a coruna",
             r"san sebastian", r"donostia", r"pamplona", r"valladolid", r"oviedo", r"palma", r"paterna",
             r"cordoba", r"salamanca", r"gijon", r"santander", r"tarragona", r"girona", r"barcelona"])
VALENCIA = _rx([r"valencia", r"paterna", r"burjassot", r"alboraya", r"mislata", r"manises", r"quart de poblet",
                r"comunitat valenciana", r"comunidad valenciana", r"sagunto", r"torrent"])
REMOTE = _rx([r"remote", r"remoto", r"teletrabajo", r"anywhere", r"work from home", r"distributed", r"full remote"])
# region-wide remote is open to someone in Spain; "Remote (Germany)" / "Remote Poland" usually isn't
EU_REGION = _rx([r"europe", r"european", r"emea", r"eu", r"europa", r"cet", r"worldwide", r"global"])
OTHER_COUNTRY = _rx([r"portugal", r"france", r"germany", r"deutschland", r"netherlands", r"ireland", r"italy",
                     r"poland", r"uk", r"united kingdom", r"belgium", r"austria", r"sweden", r"denmark", r"finland",
                     r"switzerland", r"romania", r"czech", r"greece", r"norway", r"estonia", r"lithuania", r"hungary"])
NON_EUROPE_ONLY = _rx([r"us", r"usa", r"united states", r"canada", r"latam", r"brazil", r"mexico", r"india",
                       r"apac", r"americas", r"north america", r"argentina", r"colombia", r"philippines"])
OTHER_LANG_REQ = re.compile(
    r"(fluent|fluency|native|proficien\w*|nivel|business|c1|c2)[^.\n]{0,40}"
    r"(german|deutsch|french|francais|italian|dutch|portuguese|aleman|frances|italiano|neerlandes|portugues|polish)"
    r"|(german|french|italian|dutch|portuguese|aleman|frances|italiano|portugues)[^.\n]{0,25}"
    r"(required|is a must|fluent|native|imprescindible|obligatorio|c1|c2)")
YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d+\s*)?(?:years?|yrs|anos|años)")
CS_DEGREE = _rx([r"computer science", r"computer engineering", r"software engineering", r"informatica",
                 r"ingenieria informatica", r"telecommunications?", r"telecomunicaciones", r"stem", r"it degree",
                 r"degree in engineering", r"technical degree", r"grado en ingenieria", r"related field"])

TECH_TERMS = {
    "C#": r"c#|csharp", ".NET": r"\.net|dotnet|asp\.net", "Java": r"java(?!script)", "Python": r"python",
    "JavaScript": r"javascript", "TypeScript": r"typescript", "Node.js": r"node\.?js|nodejs", "React": r"react",
    "Angular": r"angular", "Vue": r"vue", "Flutter": r"flutter", "Dart": r"dart", "Kotlin": r"kotlin",
    "Swift": r"swift", "Go": r"golang", "Rust": r"rust", "PHP": r"php", "Ruby": r"ruby", "SQL": r"sql",
    "PostgreSQL": r"postgres(?:ql)?", "MySQL": r"mysql", "SQL Server": r"sql server|mssql", "MongoDB": r"mongo(?:db)?",
    "Redis": r"redis", "REST APIs": r"rest(?:ful)?(?: api)?s?|api rest", "GraphQL": r"graphql", "Docker": r"docker",
    "Kubernetes": r"kubernetes|k8s", "AWS": r"aws|amazon web services", "Azure": r"azure", "GCP": r"gcp|google cloud",
    "Terraform": r"terraform", "CI/CD": r"ci/cd|ci cd|continuous integration", "Git": r"git", "Linux": r"linux",
    "Spark": r"spark", "Airflow": r"airflow", "dbt": r"dbt", "Kafka": r"kafka", "Power BI": r"power ?bi",
    "Machine Learning": r"machine learning|ml|aprendizaje automatico", "LLMs": r"llms?|large language models?|genai|generative ai",
    "PyTorch": r"pytorch", "TensorFlow": r"tensorflow", "SAP": r"sap", "Salesforce": r"salesforce",
    "Microservices": r"microservices?|microservicios", "Agile": r"agile|scrum", "HTML/CSS": r"html|css",
}
_TECH_RX = {k: re.compile(r"(?<![a-z0-9])(" + v + r")(?![a-z0-9])") for k, v in TECH_TERMS.items()}


def _t(s: str | None) -> str:
    return strip_accents((s or "").lower())


def technologies(text: str) -> list[str]:
    t = _t(text)
    return [k for k, rx in _TECH_RX.items() if rx.search(t)]


NON_TECH = _rx([r"business development", r"desarrollo de negocio", r"desarrollo corporativo",
               r"corporate development", r"product manager", r"product owner", r"sales", r"ventas", r"comercial", r"account",
               r"recruiter", r"talent acquisition", r"marketing", r"customer success", r"hr", r"rrhh", r"legal",
               r"finance", r"finanzas", r"accountant", r"contable"])


def is_tech_role(title: str) -> bool:
    t = _t(title)
    return bool(TECH_ROLE.search(t)) and not NON_TECH.search(t)


def classify(title: str, description: str = "") -> str:
    t, d = _t(title), _t(description)[:3000]
    if INTERN.search(t) or re.search(r"practicas (curriculares|extracurriculares)|convenio de practicas|internship program", d):
        return "INTERNSHIP"
    return "EMPLOYMENT"


def location_kind(location: str | None, description: str = "", remote_flag: bool = False) -> str | None:
    """VALENCIA | SPAIN | REMOTE_EU | None (outside the search geography)."""
    loc = _t(location)
    if VALENCIA.search(loc):
        return "VALENCIA"
    remote = remote_flag or bool(REMOTE.search(loc))
    if SPAIN.search(loc) and not remote:
        return "SPAIN"
    if remote:
        if SPAIN.search(loc) or EU_REGION.search(loc):
            return "REMOTE_EU"
        if OTHER_COUNTRY.search(loc):
            return None  # remote, but tied to another country's contracts/residency
        if NON_EUROPE_ONLY.search(loc):
            return None
        return "REMOTE_EU" if not loc.replace("remote", "").strip(" ,-/()") else None
    return None


def modality(location: str | None, description: str = "", remote_flag: bool = False) -> str | None:
    t = _t(f"{location} {description[:2000]}")
    if remote_flag or re.search(r"full remote|100% remot|fully remote|remote-first|remote first", t):
        return "REMOTE"
    if re.search(r"hybrid|hibrid", t):
        return "HYBRID"
    if REMOTE.search(_t(location)):
        return "REMOTE"
    return None


def min_years(text: str) -> int | None:
    t = _t(text)[:8000]
    # only "N years" near the word experience counts ("founded 10 years ago" must not)
    yrs = [int(m.group(1)) for m in YEARS.finditer(t)
           if int(m.group(1)) <= 15 and "experien" in t[max(0, m.start() - 80):m.end() + 80]]
    return min(yrs) if yrs else None


# ---------- fit score ----------
def fit_score(job: dict, skills: list[str], interests: list[str]) -> tuple[float, str]:
    """0-100 compatibility with the profile. Returns (score, explanation). Weights: tech 30, eligibility 20,
    experience 15, location 20, language 10, degree 5. Not a hiring probability."""
    title, desc = job.get("title", ""), job.get("description") or ""
    why: list[str] = []
    score = 0.0

    techs = set(job.get("technologies") or [])
    mine = {s.lower() for s in skills}
    if techs and mine:
        hit = sorted(t for t in techs if t.lower() in mine)
        pts = 30 * len(hit) / len(techs) if hit else 0
        why.append(f"tech: {len(hit)}/{len(techs)} required technologies match your verified skills"
                   + (f" ({', '.join(hit)})" if hit else ""))
    elif techs:
        pts = 10
        why.append("tech: no verified skills yet (import your CV) — neutral 10/30")
    else:
        pts = 15
        why.append("tech: no technologies detected in the ad — neutral 15/30")
    if any(norm(i) and norm(i) in norm(title) for i in interests):
        pts = min(30, pts + 5)
        why.append("title matches one of your interests")
    score += pts

    cls, t = job.get("classification"), _t(title)
    if cls == "INTERNSHIP":
        score += 20; why.append("eligibility: internship (+20)")
    elif SENIOR.search(t):
        why.append("eligibility: senior/lead role (0)")
    elif JUNIOR.search(t):
        score += 14; why.append("eligibility: junior/graduate role (+14)")
    else:
        score += 6; why.append("eligibility: regular vacancy, seniority unclear (+6)")

    yrs = job.get("min_years")
    exp = {None: 15, 0: 15, 1: 10, 2: 5}.get(yrs, 0)
    score += exp
    why.append(f"experience: {'none stated' if yrs is None else f'{yrs}+ years asked'} (+{exp})")

    loc = job.get("location_kind")
    lp = {"VALENCIA": 20, "REMOTE_EU": 18, "SPAIN": 6}.get(loc, 0)
    if loc == "SPAIN" and job.get("modality") == "REMOTE":
        lp = 18
    score += lp
    why.append(f"location: {loc or 'outside search area'} (+{lp})")

    if OTHER_LANG_REQ.search(_t(desc)):
        why.append("language: asks for a language other than Spanish/English (0)")
    else:
        score += 10; why.append("language: Spanish/English compatible (+10)")

    d = _t(desc)
    if CS_DEGREE.search(d) or not re.search(r"degree|grado|licenciatura|titulacion", d):
        score += 5; why.append("degree: compatible (+5)")
    else:
        score += 2; why.append("degree: different field mentioned (+2)")
    return round(score, 1), "; ".join(why)


# ---------- company relevance (Google Maps / directories) ----------
RETAIL = re.compile(r"tienda|reparaci|repair|movil(es)?\b|telefon|foto|copister|imprenta|outlet|bazar|servicio tecnico|"
                    r"a domicilio|\bsat\b|cartuchos|toner|consolas|videojuegos tienda|segunda mano|electrodomestic")
TECH_NAME = re.compile(r"soft|tech|tecno|digital|web|app|data|dato|cloud|code|dev|sistem|system|ingenier|engineer|"
                       r"consult|ia\b|ai\b|cyber|ciber|secur|lab|it\b|informatic|telecom|network|redes|solutions|soluciones")


def is_tech_company(name: str, types: str = "") -> bool:
    """False for shops, repair services and non-tech businesses found by map searches."""
    n, t = _t(name), (types or "").lower()
    if "store" in t or "shop" in t or RETAIL.search(n):
        return False
    if "marketing" in t and not TECH_NAME.search(n):
        return False  # pure marketing/advertising agencies
    return True
