"""CV ingestion: text extraction + Claude structured parse + grounding check.

The parse is a *proposal*. Each item is checked against the CV text; the user reviews it and
imports it, which writes profile rows with verified=True, source='cv'.
"""
import io
import re

from pydantic import BaseModel, Field

from . import llm


def extract_text(content: bytes, filename: str) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages).strip()
    if name.endswith(".docx"):
        from docx import Document
        return "\n".join(p.text for p in Document(io.BytesIO(content)).paragraphs).strip()
    if name.endswith((".txt", ".md")):
        return content.decode("utf-8", errors="replace").strip()
    raise ValueError("Unsupported CV format (use PDF, DOCX, TXT or MD)")


class CVSkill(BaseModel):
    name: str
    category: str | None = Field(None, description="language | framework | database | cloud | tool | soft | other")
    level: str | None = Field(None, description="Only if the CV states a level explicitly; else null")


class CVExperience(BaseModel):
    title: str
    organization: str | None = None
    start_date: str | None = Field(None, description="As written in the CV, e.g. '2024-06' or 'Jun 2024'")
    end_date: str | None = None
    description: str | None = None


class CVProject(BaseModel):
    name: str
    description: str | None = None
    technologies: list[str] = []
    url: str | None = None


class CVEducation(BaseModel):
    institution: str
    degree: str | None = None
    field: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    grade: str | None = None


class CVLanguage(BaseModel):
    name: str
    level: str | None = Field(None, description="Only as stated in the CV (e.g. 'C1', 'native'); else null")


class CVParse(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    summary: str | None = None
    links: dict[str, str] = {}
    skills: list[CVSkill] = []
    experiences: list[CVExperience] = []
    projects: list[CVProject] = []
    education: list[CVEducation] = []
    languages: list[CVLanguage] = []
    certifications: list[str] = []


SYSTEM = (
    "You extract structured data from a candidate's own CV. Copy facts exactly as stated. "
    "Never infer, embellish or add skills, dates, grades, levels or achievements that are not "
    "explicitly written in the CV. Leave unknown fields null or empty."
)


def parse(text: str) -> CVParse:
    return llm.structured(CVParse, SYSTEM, text, "Extract the CV into the schema.")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9#+.]", "", s.lower())


def grounding(parsed: CVParse, text: str) -> dict:
    """Flags extracted names that do not literally appear in the CV text (possible hallucination)."""
    hay = _norm(llm.sanitize(text)[0])  # injected lines must not "confirm" what they inject
    def missing(names):
        return [n for n in names if n and _norm(n) not in hay]
    return {
        "skills": missing(s.name for s in parsed.skills),
        "organizations": missing(e.organization for e in parsed.experiences),
        "institutions": missing(e.institution for e in parsed.education),
        "projects": missing(p.name for p in parsed.projects),
        "certifications": missing(parsed.certifications),
    }


if __name__ == "__main__":
    p = CVParse(skills=[CVSkill(name="C#"), CVSkill(name="Kubernetes")], education=[CVEducation(institution="UPV")])
    g = grounding(p, "Skills: C#, .NET, Flutter. Education: UPV")
    assert g["skills"] == ["Kubernetes"] and g["institutions"] == [], g
    print("ok")
