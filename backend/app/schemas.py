from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProfileIn(BaseModel):
    full_name: str | None = Field(None, max_length=255)
    email: str | None = Field(None, max_length=255)
    phone: str | None = Field(None, max_length=50)
    location: str | None = None
    degree: str | None = None
    university: str | None = None
    academic_year: str | None = None
    graduation_year: int | None = Field(None, ge=2000, le=2100)
    availability_from: date | None = None
    internship_type: str | None = None
    search_geography: list[str] = []
    interests: list[str] = []
    languages: list[dict] = []
    links: dict[str, str] = {}
    summary_en: str | None = None
    summary_es: str | None = None


class ProfileOut(ProfileIn, ORM):
    id: int
    hints: dict = {}
    updated_at: datetime


class SkillIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str | None = None
    level: str | None = None
    verified: bool = True  # manual entry by the user = user-confirmed


class ExperienceIn(BaseModel):
    title: str = Field(min_length=1)
    organization: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    description: str | None = None
    verified: bool = True


class ProjectIn(BaseModel):
    name: str = Field(min_length=1)
    description: str | None = None
    technologies: list[str] = []
    url: str | None = None
    verified: bool = True


class EducationIn(BaseModel):
    institution: str = Field(min_length=1)
    degree: str | None = None
    field: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    grade: str | None = None
    verified: bool = True


class DocumentOut(ORM):
    id: int
    kind: str
    language: str | None
    filename: str
    sha256: str
    mime: str | None
    size: int
    is_master: bool
    opportunity_id: int | None
    parent_document_id: int | None
    created_at: datetime
    meta: dict


class ApprovalOut(ORM):
    id: int
    company: str | None = None  # company name, filled by the API
    action_type: str
    status: str
    destination: str | None
    company_id: int | None
    opportunity_id: int | None
    application_id: int | None
    payload: dict
    attachments: list
    reason: str | None
    policy_reason: str | None
    decided_at: datetime | None
    decided_note: str | None
    not_before: datetime | None = None  # scheduled auto-send time (★ favourites)
    created_at: datetime


class Decision(BaseModel):
    note: str | None = None
    trust_destination: bool = False  # add the recipient's domain to the approved list
    defer: bool = False  # approve now, let the worker send it within the hourly/daily limits


class LogOut(ORM):
    id: int
    at: datetime
    module: str
    action: str
    level: str
    message: str | None
    data: dict
    external: bool
    outcome: str | None

