"""Polite HTTP: generic User-Agent, robots.txt for HTML pages, per-host pacing, retry on 429/5xx."""
import threading
import time
import urllib.robotparser
from urllib.parse import urlsplit

import httpx

UA = "Mozilla/5.0 (compatible; personal-internship-search/0.1; single user, low volume)"
MIN_INTERVAL = 1.0  # seconds between requests to the same host
# NOTE: in-process pacing only; one worker process is assumed (phase 6 enforces it)

_client = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "en,es;q=0.8"}, timeout=30, follow_redirects=True)
_last: dict[str, float] = {}
_robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
_lock = threading.Lock()


class Blocked(Exception):
    """robots.txt disallows the URL."""


def _pace(host: str) -> None:
    with _lock:
        wait = _last.get(host, 0) + MIN_INTERVAL - time.monotonic()
        _last[host] = time.monotonic() + max(wait, 0)
    if wait > 0:
        time.sleep(wait)


def allowed(url: str) -> bool:
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = _client.get(f"{base}/robots.txt", timeout=10)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            _robots[base] = rp
        except httpx.HTTPError:
            _robots[base] = None  # unreachable robots.txt: treat as allowed (standard behaviour)
    rp = _robots[base]
    return rp is None or rp.can_fetch(UA, url)


def request(method: str, url: str, *, html: bool = False, retries: int = 2, **kw) -> httpx.Response:
    """html=True applies robots.txt (scraping). Public JSON APIs are documented endpoints, so they skip it."""
    if html and not allowed(url):
        raise Blocked(url)
    host = urlsplit(url).netloc
    for attempt in range(retries + 1):
        _pace(host)
        r = _client.request(method, url, **kw)
        if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
            time.sleep(float(r.headers.get("retry-after", 0) or 0) or 2 ** (attempt + 1))
            continue
        return r
    return r


def get_json(url: str, **kw):
    r = request("GET", url, **kw)
    r.raise_for_status()
    return r.json()


def get_html(url: str) -> str:
    r = request("GET", url, html=True)
    r.raise_for_status()
    return r.text
