from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings

_url = get_settings().database_url
if _url.startswith("sqlite:///"):  # fallback when Docker/Postgres is unavailable: make sure the folder exists
    Path(_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(_url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


from . import stage  # noqa: E402,F401  keeps company stages up to date on every commit


def get_db() -> Iterator[Session]:
    with SessionLocal() as s:
        yield s
