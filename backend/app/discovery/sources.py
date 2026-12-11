"""Company sources and job aggregators (all free, public)."""
import html as htmlmod
import re
from urllib.parse import urljoin

from . import http
from .ats import _dt, detect
from .text import domain_of, html_to_text

# ---------- Spanish tech companies open dataset (CC BY-SA 4.0) ----------
DATASET = "https://raw.githubusercontent.com/pugarte7/spanish-top-tech-companies/main/data"


def spanish_tech_dataset() -> list[dict]:
    boards = http.get_json(f"{DATASET}/boards.json")
    careers = http.get_json(f"{DATASET}/careers.json")
    about = http.get_json(f"{DATASET}/about.json").get("companies", {})
    sizes = http.get_json(f"{DATASET}/sizes.json").get("companies", {})
    out = []
    for slug in sorted(set(boards) | set(careers) | set(about)):
        b = boards.get(slug) or {}
        c = careers.get(slug)
        careers_url = c if isinstance(c, str) else None
        size = sizes.get(slug)
        out.append({
            "name": slug.replace("-", " ").title(), "slug": slug, "careers_url": careers_url,
            "website": f"https://{domain_of(careers_url)}" if domain_of(careers_url) else None,
            "ats": b.get("ats"), "ats_board": b.get("board"), "location": "Spain",
            "description": (about.get(slug) or {}).get("en"), "size": size[0] if isinstance(size, list) else None,
            "evidence": f"https://spanishtoptechcompanies.com (dataset slug {slug})",
        })
    return out


# ---------- Startup Valencia directory ----------
SV = "https://startupvalencia.org/directory-list/"
_FIELD = r'data-name="entity_field_{}"[\s\S]{{0,400}}?drts-entity-field-value">([\s\S]*?)</div>'


def sv_listing_page(page: int) -> list[dict]:
    s = http.get_html(f"{SV}?_page={page}&num=21&sort=")
    out = []
    for m in re.finditer(r'<a href="(https://startupvalencia\.org/directory-list/listing/[^"]+)">\s*<div[^>]*data-entity-title="([^"]*)"([\s\S]*?)</a>', s):
        block = m.group(3)
        cat = re.search(r'directory_category[\s\S]*?<span>([^<]+)</span>', block)
        sector = re.search(r'custom_tax_sector[\s\S]*?<span>([^<]+)</span>', block)
        desc = re.search(r'entity_field_post_content[^>]*>([\s\S]*?)</div>', block)
        out.append({"sv_url": m.group(1), "name": htmlmod.unescape(m.group(2)),
                    "category": cat and htmlmod.unescape(cat.group(1)), "industry": sector and htmlmod.unescape(sector.group(1)),
                    "description": desc and html_to_text(desc.group(1))})
    return out


def sv_detail(url: str) -> dict:
    s = http.get_html(url)
    def field(name):
        m = re.search(_FIELD.format(name), s)
        return html_to_text(m.group(1)) if m else None
    web = re.search(r'entity_field_field_website[\s\S]{0,400}?href="([^"]+)"', s)
    year = field("field_year_founded")
    return {"website": web and web.group(1), "location": field("directory_custom_tax_location"),
            "founded": int(year) if year and year.isdigit() else None}


# ---------- careers page / ATS detection on a company website ----------
CAREER_LINK = re.compile(r'href="([^"#]+)"[^>]*>([^<]{0,80})', re.I)
CAREER_WORDS = re.compile(r"careers?|jobs?|empleo|trabaja|unete|únete|join|work[- ]with[- ]us|vacantes|talent|carreras", re.I)


def find_careers(website: str) -> dict:
    """Returns {careers_url, ats, ats_board} found on the homepage or its careers page."""
    home = http.get_html(website)
    if hit := detect(home):
        return {"careers_url": website, "ats": hit[0], "ats_board": hit[1]}
    for href, text in CAREER_LINK.findall(home[:2_000_000]):
        if any(ch in href for ch in "'+ {}\\") or href.startswith(("javascript:", "mailto:", "tel:")):
            continue  # template strings from inline JS, not real links
        if CAREER_WORDS.search(href) or CAREER_WORDS.search(text):
            url = urljoin(website, href)
            if not url.startswith("http"):
                continue
            if hit := detect(url):  # the link itself points to an ATS
                return {"careers_url": url, "ats": hit[0], "ats_board": hit[1]}
            if domain_of(url) and domain_of(url) != domain_of(website):
                continue  # don't wander to other sites
            try:
                page = http.get_html(url)
            except Exception:
                return {"careers_url": url}
            hit = detect(page)
            return {"careers_url": url, **({"ats": hit[0], "ats_board": hit[1]} if hit else {})}
    return {}


# ---------- aggregators ----------
def arbeitnow(pages: int = 3) -> list[dict]:
    out = []
    for p in range(1, pages + 1):
        for j in http.get_json(f"https://www.arbeitnow.com/api/job-board-api?page={p}").get("data", []):
            out.append({"company": j["company_name"], "external_id": j["slug"], "title": j["title"], "url": j["url"],
                        "location": j.get("location"), "description": html_to_text(j.get("description")),
                        "published_at": _dt(j.get("created_at")), "remote": bool(j.get("remote")),
                        "raw": {"tags": j.get("tags"), "job_types": j.get("job_types")}})
    return out


def remotive() -> list[dict]:
    out = []
    for cat in ("software-dev", "data", "devops"):  # Remotive asks for low request rates: 3 calls per run
        for j in http.get_json(f"https://remotive.com/api/remote-jobs?category={cat}").get("jobs", []):
            out.append({"company": j["company_name"], "external_id": str(j["id"]), "title": j["title"], "url": j["url"],
                        "location": f"Remote, {j.get('candidate_required_location', '')}",
                        "description": html_to_text(j.get("description")), "published_at": _dt(j.get("publication_date")),
                        "remote": True, "raw": {"job_type": j.get("job_type"), "source": "Remotive"}})
    return out


ADZUNA_QUERIES = ["becario informatica", "practicas desarrollador", "practicas software", "internship software",
                  "junior developer", "programador junior", "becario datos", "practicas ciberseguridad"]


def adzuna(app_id: str, app_key: str) -> list[dict]:
    out = []
    for q in ADZUNA_QUERIES:
        d = http.get_json("https://api.adzuna.com/v1/api/jobs/es/search/1", params={
            "app_id": app_id, "app_key": app_key, "what": q, "where": "valencia", "results_per_page": 50,
            "content-type": "application/json"})
        for j in d.get("results", []):
            out.append({"company": (j.get("company") or {}).get("display_name") or "Unknown", "external_id": str(j["id"]),
                        "title": j["title"], "url": j["redirect_url"], "location": (j.get("location") or {}).get("display_name"),
                        "description": j.get("description"), "published_at": _dt(j.get("created")), "remote": False,
                        "raw": {"source": "Adzuna", "query": q}})
    return out


# ---------- web search (Tavily free tier: 1,000 searches/month, no card) ----------
DIRECTORY_HOSTS = (
    "empresite", "einforma", "infoempresa", "paginasamarillas", "clutch.co", "sortlist", "goodfirms", "cylex",
    "guiaempresas", "axesor", "infocif", "iberinform", "kompass", "europages", "yelp", "tripadvisor", "wikipedia",
    "elpais", "lasprovincias", "levante-emv", "valenciaplaza", "eleconomista", "expansion.com", "cincodias",
    "emprendedores", "milanuncios", "tecnoempleo", "jooble", "trabajos.com", "gva.es", "gob.es", "upv.es", "uv.es",
    "ceu.es", "europapress", "20minutos", "abc.es", "elmundo", "medium.com", "reddit", "quora", "pinterest",
    "tiktok", "amazon.", "apple.com", "microsoft.com", "ranking", "directorio", "listado", "top10", "techbehemoths",
    "designrush", "themanifest", "upcity", "hotfrog", "habitissimo", "cronoshare", "starofservice", "dateas",
    "empresia", "infonif", "boe.es", "borme", "camaravalencia", "valenciatech", "startupvalencia")

SEARCH_TERMS = ["empresa desarrollo software", "consultoría tecnológica", "desarrollo aplicaciones móviles",
                "empresa ciberseguridad", "empresa inteligencia artificial", "empresa big data analítica",
                "agencia desarrollo web", "empresa ERP software gestión", "integrador sistemas IT", "startup tecnológica"]
SEARCH_PLACES = ["Valencia", "Paterna", "Alboraya", "Burjassot", "Torrent", "Gandía", "Sagunto"]


def search_queries() -> list[str]:
    return [f"{t} {p}" for p in SEARCH_PLACES for t in SEARCH_TERMS]


class CapReached(RuntimeError):
    """A limited API (web search, Google Maps) used up this month's allowance."""


def spend(service: str) -> int:
    """Counts one call to a limited API this month in data/api_usage.json and returns the new total; refuses past
    the cap. Every caller goes through here, so the free allowances are never exceeded."""
    import json
    from datetime import date
    from ..config import get_settings
    cfg = get_settings()
    cap = {"tavily": cfg.tavily_monthly_cap, "google_maps": cfg.google_maps_monthly_cap}[service]
    f, month = cfg.data_dir / "api_usage.json", date.today().strftime("%Y-%m")
    try:
        usage = json.loads(f.read_text())
    except (OSError, ValueError):
        usage = {}
    counts = usage.get(month, {})
    if counts.get(service, 0) >= cap:
        raise CapReached(f"{service}: tope mensual alcanzado ({counts.get(service, 0)}/{cap}); vuelve el mes que viene")
    counts[service] = counts.get(service, 0) + 1
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({month: counts}))
    return counts[service]


def tavily(query: str, api_key: str, max_results: int = 10) -> list[dict]:
    spend("tavily")
    r = http.request("POST", "https://api.tavily.com/search", headers={"Authorization": f"Bearer {api_key}"},
                     json={"query": query, "max_results": max_results, "search_depth": "basic", "country": "spain"})
    r.raise_for_status()
    return r.json().get("results", [])


def company_from_result(res: dict) -> dict | None:
    """A search result that is a company's own site -> {name, website}; directories, news, portals -> None."""
    url = res.get("url") or ""
    dom = domain_of(url)
    if not dom or any(h in dom for h in DIRECTORY_HOSTS):
        return None
    return {"name": name_from_site(dom, res.get("title") or ""), "website": f"https://{dom}"}


def name_from_site(dom: str, title: str) -> str:
    """Company name for a website. Page titles are often a page's topic ("Big Data | Acme"), so a title segment
    is used only if it contains the domain's name; otherwise the domain itself (acme.example -> Acme)."""
    from .text import norm
    label = dom.split(".")[-2] if "." in dom else dom
    key = norm(label).replace(" ", "")
    for seg in re.split(r"\s[|\-–—:·]\s", title):
        seg = seg.strip()
        if 2 <= len(seg) <= 50 and key and key in norm(seg).replace(" ", ""):
            return seg
    return label.replace("-", " ").title()


def find_website(name: str, api_key: str) -> str | None:
    """Official website for a company name: first non-directory result whose domain resembles the name."""
    from .text import norm
    tokens = [t for t in norm(name).split() if len(t) > 2 and t not in ("sl", "sa", "slu", "grupo", "group")]
    for res in tavily(f'"{name}" Valencia empresa', api_key, max_results=8):
        c = company_from_result(res)
        if c and tokens and any(t in norm(c["website"]).replace(" ", "") for t in tokens):
            return c["website"]
    return None


# ---------- OpenStreetMap (free, ODbL) ----------
OSM_QUERY = """[out:json][timeout:90];
area["name"="València / Valencia"]["admin_level"="6"]->.prov;
(nwr["office"~"^(it|software|telecommunication|company|consulting|engineer|research)$"](area.prov);
 nwr["craft"~"^(electronics|computer)$"](area.prov););
out tags center;"""


def openstreetmap() -> list[dict]:
    r = http.request("POST", "https://overpass-api.de/api/interpreter", data={"data": OSM_QUERY}, timeout=120,
                     headers={"User-Agent": "internship-hunter/0.1 (personal, low volume)", "Accept": "application/json"})
    r.raise_for_status()
    out = []
    for e in r.json().get("elements", []):
        t = e.get("tags", {})
        if not t.get("name"):
            continue
        city = t.get("addr:city") or "Valencia"
        out.append({"name": t["name"], "website": t.get("website") or t.get("contact:website"),
                    "location": f"{city}, Valencia", "industry": t.get("office") or t.get("craft"),
                    "evidence": f"https://www.openstreetmap.org/{e['type']}/{e['id']}"})
    return out


# ---------- Google Maps (Places API, optional) ----------
GOOGLE_FIELDS = "places.id,places.displayName,places.websiteUri,places.formattedAddress,places.types,nextPageToken"


def google_places(query: str, api_key: str) -> list[dict]:
    """One Text Search request (up to 20 places). Billed by Google as 'Text Search Enterprise' (website field);
    Counted against GOOGLE_MAPS_MONTHLY_CAP, below Google's free monthly allowance."""
    spend("google_maps")
    r = http.request("POST", "https://places.googleapis.com/v1/places:searchText",
                     headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": GOOGLE_FIELDS},
                     json={"textQuery": query, "languageCode": "es", "regionCode": "ES", "pageSize": 20,
                           "locationBias": {"circle": {"center": {"latitude": 39.47, "longitude": -0.376}, "radius": 30000}}})
    r.raise_for_status()
    out = []
    for p in r.json().get("places", []):
        name = (p.get("displayName") or {}).get("text")
        if name:
            out.append({"name": name, "website": p.get("websiteUri"), "location": p.get("formattedAddress"),
                        "industry": ", ".join(t for t in p.get("types", []) if t not in ("point_of_interest", "establishment"))[:120],
                        "evidence": f"https://www.google.com/maps/place/?q=place_id:{p.get('id')}"})
    return out
