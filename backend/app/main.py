import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import pipeline  # noqa: F401  registers modules, pipelines and email executors
from .api import approvals, discovery, documents, outreach, profile, system, work
from .db import SessionLocal
from .discovery.runner import seed_sources
from .models import UserProfile

logging.basicConfig(level=logging.INFO, format='{"t":"%(asctime)s","lvl":"%(levelname)s","log":"%(name)s","msg":"%(message)s"}')


def seed(db: Session) -> None:
    """One profile row. User-stated basics go in fields; background notes stay as unverified hints."""
    if db.scalar(select(UserProfile)):
        return
    db.add(UserProfile(
        location="Valencia, Spain",
        degree="Bachelor's in Computer Engineering",
        university="Example University",
        academic_year=None,
        graduation_year=None,
        internship_type="Curricular internship",
        search_geography=["Valencia, Spain", "Remote (Europe)"],
        interests=["Software Engineering", "Backend Development", "Full-stack Development"],
        languages=[{"name": "Spanish", "level": None, "verified": False},
                   {"name": "English", "level": None, "verified": False}],
        hints={"note": "Example values, NOT verified. Edit them in Ajustes or upload your CV to verify.",
               "background": ["Personal software projects", "REST APIs", "Databases"],
               "availability": None},
    ))
    db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    with SessionLocal() as db:
        seed(db)
        seed_sources(db)
    yield


app = FastAPI(title="Internship Hunter", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",  # dashboard on any local port
                   allow_methods=["*"], allow_headers=["*"])
for r in (system.router, profile.router, documents.router, approvals.router, discovery.router, work.router,
          outreach.router):
    app.include_router(r)
