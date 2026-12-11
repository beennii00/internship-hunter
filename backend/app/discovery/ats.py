"""Public job-board connectors. Each fetch(board) returns normalised dicts:
{external_id, title, url, location, description, published_at, remote, raw}.
Descriptions that need a second request are fetched lazily via `detail` only for relevant jobs."""
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from . import http
from .text import html_to_text


def _dt(v) -> datetime | None:
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc)
        if re.match(r"\w{3}, \d", str(v)):
            return parsedate_to_datetime(v)
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (ValueError, TypeError, OverflowError):
        return None


def greenhouse(b: str) -> list[dict]:
    d = http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{b}/jobs?content=true")
    return [{"external_id": str(j["id"]), "title": j["title"], "url": j["absolute_url"],
             "location": (j.get("location") or {}).get("name"), "description": html_to_text(j.get("content")),
             "published_at": _dt(j.get("first_published") or j.get("updated_at")), "remote": False, "raw": {"id": j["id"]}}
            for j in d.get("jobs", [])]


def lever(b: str) -> list[dict]:
    out = []
    for j in http.get_json(f"https://api.lever.co/v0/postings/{b}?mode=json"):
        lists = "\n".join(f"{x.get('text', '')}\n{html_to_text(x.get('content'))}" for x in j.get("lists") or [])
        cat = j.get("categories") or {}
        out.append({"external_id": j["id"], "title": j["text"], "url": j["hostedUrl"],
                    "location": ", ".join(cat.get("allLocations") or [cat.get("location") or ""]),
                    "description": f"{j.get('descriptionPlain', '')}\n{lists}\n{j.get('additionalPlain', '')}",
                    "published_at": _dt(j.get("createdAt")), "remote": j.get("workplaceType") == "remote",
                    "raw": {"id": j["id"], "commitment": cat.get("commitment")}})
    return out


def ashby(b: str) -> list[dict]:
    d = http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{b}")
    out = []
    for j in d.get("jobs", []):
        locs = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
        out.append({"external_id": j["id"], "title": j["title"], "url": j.get("jobUrl"), "location": ", ".join(filter(None, locs)),
                    "description": j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                    "published_at": _dt(j.get("publishedAt")), "remote": bool(j.get("isRemote")),
                    "raw": {"id": j["id"], "employmentType": j.get("employmentType")}})
    return out


def smartrecruiters(b: str) -> list[dict]:
    d = http.get_json(f"https://api.smartrecruiters.com/v1/companies/{b}/postings?country=es&limit=100")
    out = []
    for j in d.get("content", []):
        loc = j.get("location") or {}
        out.append({"external_id": j["id"], "title": j["name"], "url": f"https://jobs.smartrecruiters.com/{b}/{j['id']}",
                    "location": ", ".join(filter(None, [loc.get("city"), loc.get("country")])), "description": None,
                    "published_at": _dt(j.get("releasedDate")), "remote": bool(loc.get("remote")),
                    "raw": {"id": j["id"], "ref": j.get("ref")}, "detail": lambda r=j.get("ref"): _sr_detail(r)})
    return out


def _sr_detail(ref: str) -> str:
    sec = (http.get_json(ref).get("jobAd") or {}).get("sections") or {}
    return "\n\n".join(html_to_text((sec.get(k) or {}).get("text")) for k in ("jobDescription", "qualifications", "additionalInformation"))


def workday(b: str) -> list[dict]:
    tenant, wd, site = b.split("/")
    host = f"https://{tenant}.{wd}.myworkdayjobs.com"
    api = f"{host}/wday/cxs/{tenant}/{site}"
    out = []
    for offset in range(0, 100, 20):  # NOTE: first 100 "Spain" matches; raise if a tenant has more relevant ones
        d = http.request("POST", f"{api}/jobs", json={"limit": 20, "offset": offset, "searchText": "Spain", "appliedFacets": {}})
        d.raise_for_status()
        posts = d.json().get("jobPostings") or []
        for j in posts:
            path = j.get("externalPath", "")
            out.append({"external_id": path, "title": j.get("title", ""), "url": f"{host}/{site}{path}",
                        "location": j.get("locationsText"), "description": None, "published_at": None,
                        "remote": "remote" in (j.get("locationsText") or "").lower(), "raw": {"path": path},
                        "detail": lambda p=path: html_to_text((http.get_json(f"{api}{p}").get("jobPostingInfo") or {}).get("jobDescription"))})
        if len(posts) < 20:
            break
    return out


def workable(b: str) -> list[dict]:
    d = http.get_json(f"https://apply.workable.com/api/v1/widget/accounts/{b}?details=true")
    return [{"external_id": j.get("shortcode"), "title": j["title"], "url": j.get("url") or j.get("shortlink"),
             "location": ", ".join(filter(None, [j.get("city"), j.get("country")])),
             "description": html_to_text(j.get("description")), "published_at": _dt(j.get("published_on")),
             "remote": bool(j.get("telecommuting")), "raw": {"shortcode": j.get("shortcode")}}
            for j in d.get("jobs", [])]


def recruitee(b: str) -> list[dict]:
    d = http.get_json(f"https://{b}.recruitee.com/api/offers/")
    return [{"external_id": str(j["id"]), "title": j["title"], "url": j.get("careers_url"),
             "location": j.get("location") or ", ".join(filter(None, [j.get("city"), j.get("country")])),
             "description": html_to_text(f"{j.get('description', '')}\n{j.get('requirements', '')}"),
             "published_at": _dt(j.get("published_at")), "remote": bool(j.get("remote")), "raw": {"id": j["id"]}}
            for j in d.get("offers", [])]


def personio(b: str) -> list[dict]:
    r = http.request("GET", f"https://{b}.jobs.personio.de/xml")
    r.raise_for_status()
    out = []
    for p in ET.fromstring(r.content).findall("position"):
        g = lambda k: (p.findtext(k) or "").strip()  # noqa: E731
        desc = "\n".join(html_to_text(v.findtext("value")) for v in p.iter("jobDescription"))
        out.append({"external_id": g("id"), "title": g("name"), "url": f"https://{b}.jobs.personio.de/job/{g('id')}",
                    "location": g("office"), "description": desc, "published_at": _dt(g("createdAt")),
                    "remote": "remote" in g("office").lower(), "raw": {"id": g("id"), "schedule": g("schedule")}})
    return out


def teamtailor(b: str) -> list[dict]:
    host = b if "." in b else f"{b}.teamtailor.com"
    r = http.request("GET", f"https://{host}/jobs.rss")
    r.raise_for_status()
    out = []
    for it in ET.fromstring(r.content).iter("item"):
        locs = [e.text or "" for e in it.iter() if e.tag.endswith("city") or e.tag.endswith("country")]
        out.append({"external_id": it.findtext("guid") or it.findtext("link"), "title": it.findtext("title") or "",
                    "url": it.findtext("link"), "location": ", ".join(filter(None, locs)),
                    "description": html_to_text(it.findtext("description")), "published_at": _dt(it.findtext("pubDate")),
                    "remote": "remote" in (it.findtext("{https://teamtailor.com/locations}remoteStatus") or "").lower(),
                    "raw": {}})
    return out


FETCHERS: dict[str, Callable[[str], list[dict]]] = {
    "greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters,
    "workday": workday, "workable": workable, "recruitee": recruitee, "personio": personio, "teamtailor": teamtailor,
}

# href patterns on company sites -> (ats, board)
DETECT = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([a-z0-9_-]{1,80})", re.I)),
    ("lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/([a-z0-9_.-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([a-z0-9_.%-]+)", re.I)),
    ("smartrecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([a-z0-9_-]+)", re.I)),
    ("workday", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([a-z0-9_-]+)", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/([a-z0-9_-]+)", re.I)),
    ("recruitee", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.recruitee\.com", re.I)),
    ("personio", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.jobs\.personio\.(?:de|com)", re.I)),
    ("teamtailor", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63}\.teamtailor\.com)", re.I)),
]
_SKIP_BOARDS = {"embed", "api", "v1", "jobs", "www", "app"}


def detect(html: str) -> tuple[str, str] | None:
    html = html[:2_000_000]  # bound work on huge pages
    for ats, rx in DETECT:
        for m in rx.finditer(html):
            board = "/".join(m.groups()) if ats == "workday" else m.group(1)
            if board.lower() not in _SKIP_BOARDS:
                return ats, board
    return None
