"""All tables. See DATABASE_SCHEMA.md. Portable types only (tests run on SQLite)."""
from datetime import date, datetime, timezone
from enum import StrEnum

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ---------- enums (stored as strings) ----------
class EmailStatus(StrEnum):
    VERIFIED = "VERIFIED"
    PUBLISHED_UNVERIFIED = "PUBLISHED_UNVERIFIED"
    INFERRED = "INFERRED"
    UNKNOWN = "UNKNOWN"
    INVALID = "INVALID"


class AppStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    ANALYZED = "ANALYZED"
    QUALIFIED = "QUALIFIED"
    READY = "READY"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    APPROVED = "APPROVED"
    SENT = "SENT"
    REPLIED = "REPLIED"
    INTERVIEW = "INTERVIEW"
    REJECTED = "REJECTED"
    OFFER = "OFFER"
    CLOSED = "CLOSED"


class OppCategory(StrEnum):
    CONFIRMED_INTERNSHIP = "CONFIRMED_INTERNSHIP"
    OTHER_VACANCY = "OTHER_VACANCY"
    POTENTIAL = "POTENTIAL"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"


class DocKind(StrEnum):
    MASTER_CV = "MASTER_CV"
    TAILORED_CV = "TAILORED_CV"
    COVER_LETTER = "COVER_LETTER"
    OTHER = "OTHER"


S = String(255)
Dt = DateTime(timezone=True)


# ---------- profile ----------
class UserProfile(Base):
    __tablename__ = "user_profile"
    full_name: Mapped[str | None] = mapped_column(S)
    email: Mapped[str | None] = mapped_column(S)
    phone: Mapped[str | None] = mapped_column(String(50))
    location: Mapped[str | None] = mapped_column(S)
    degree: Mapped[str | None] = mapped_column(S)
    university: Mapped[str | None] = mapped_column(S)
    academic_year: Mapped[str | None] = mapped_column(String(50))
    graduation_year: Mapped[int | None] = mapped_column(Integer)
    availability_from: Mapped[date | None] = mapped_column(Date)
    internship_type: Mapped[str | None] = mapped_column(S)
    search_geography: Mapped[list] = mapped_column(JSON, default=list)
    interests: Mapped[list] = mapped_column(JSON, default=list)
    languages: Mapped[list] = mapped_column(JSON, default=list)  # [{name, level, verified}]
    links: Mapped[dict] = mapped_column(JSON, default=dict)  # github, linkedin, portfolio
    summary_en: Mapped[str | None] = mapped_column(Text)
    summary_es: Mapped[str | None] = mapped_column(Text)
    hints: Mapped[dict] = mapped_column(JSON, default=dict)  # unverified initial notes; never used in documents


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("name"),)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(60))
    level: Mapped[str | None] = mapped_column(String(40))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20), default="manual")  # cv | manual


class Experience(Base):
    __tablename__ = "experiences"
    title: Mapped[str] = mapped_column(S)
    organization: Mapped[str | None] = mapped_column(S)
    start_date: Mapped[str | None] = mapped_column(String(20))  # free-form "2024-06" as in the CV
    end_date: Mapped[str | None] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20), default="manual")


class Project(Base):
    __tablename__ = "projects"
    name: Mapped[str] = mapped_column(S)
    description: Mapped[str | None] = mapped_column(Text)
    technologies: Mapped[list] = mapped_column(JSON, default=list)
    url: Mapped[str | None] = mapped_column(String(500))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20), default="manual")


class Education(Base):
    __tablename__ = "education"
    institution: Mapped[str] = mapped_column(S)
    degree: Mapped[str | None] = mapped_column(S)
    field: Mapped[str | None] = mapped_column(S)
    start_date: Mapped[str | None] = mapped_column(String(20))
    end_date: Mapped[str | None] = mapped_column(String(20))
    grade: Mapped[str | None] = mapped_column(String(50))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20), default="manual")


# ---------- discovery ----------
class SourceRegistry(Base):
    __tablename__ = "source_registry"
    __table_args__ = (UniqueConstraint("key"),)
    key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(S)
    kind: Mapped[str] = mapped_column(String(30))  # search | ats | board | directory | rss
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, default=10)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    tos_notes: Mapped[str | None] = mapped_column(Text)
    last_run_at: Mapped[datetime | None] = mapped_column(Dt)


class DiscoveryRun(Base):
    __tablename__ = "discovery_runs"
    __table_args__ = (Index("ix_runs_module_started", "module", "started_at"),)
    module: Mapped[str] = mapped_column(String(60))
    source_key: Mapped[str | None] = mapped_column(String(80))
    started_at: Mapped[datetime] = mapped_column(Dt, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(Dt)
    status: Mapped[str] = mapped_column(String(20), default="RUNNING")
    items_found: Mapped[int] = mapped_column(Integer, default=0)
    items_new: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (UniqueConstraint("domain"), Index("ix_companies_norm", "normalized_name"))
    name: Mapped[str] = mapped_column(S)
    normalized_name: Mapped[str] = mapped_column(S)
    website: Mapped[str | None] = mapped_column(String(500))
    domain: Mapped[str | None] = mapped_column(S)
    location: Mapped[str | None] = mapped_column(S)
    industry: Mapped[str | None] = mapped_column(S)
    size: Mapped[str | None] = mapped_column(String(60))
    tech_stack: Mapped[list] = mapped_column(JSON, default=list)
    careers_url: Mapped[str | None] = mapped_column(String(500))
    # company discovery engine (see app/companies.py)
    is_seed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=True)
    feedback: Mapped[str | None] = mapped_column(String(20))  # FAVORITE | IRRELEVANT
    category: Mapped[str | None] = mapped_column(String(40), index=True)  # SOFTWARE_SAAS | TECH_CONSULTING | ...
    recommendation: Mapped[str | None] = mapped_column(String(30))  # HIGH_PRIORITY | WORTH_CONTACTING | ...
    verification: Mapped[dict | None] = mapped_column(JSON)  # profile, grounded evidence, score breakdowns, sources
    verified_at: Mapped[datetime | None] = mapped_column(Dt)
    similar_to: Mapped[list | None] = mapped_column(JSON)  # [{seed, score, reason}]
    ats: Mapped[str | None] = mapped_column(String(30))  # greenhouse | lever | workday | ...
    ats_board: Mapped[str | None] = mapped_column(S)
    description: Mapped[str | None] = mapped_column(Text)
    linkedin_url: Mapped[str | None] = mapped_column(String(500))
    department: Mapped[str | None] = mapped_column(S)
    discovery_source: Mapped[str | None] = mapped_column(String(80))
    discovered_at: Mapped[datetime] = mapped_column(Dt, default=utcnow)
    evidence_urls: Mapped[list] = mapped_column(JSON, default=list)
    last_verified_at: Mapped[datetime | None] = mapped_column(Dt)
    fit_score: Mapped[float | None] = mapped_column(Float)
    opportunity_score: Mapped[float | None] = mapped_column(Float)
    classification: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    stage: Mapped[str | None] = mapped_column(String(20), index=True)  # see app/stage.py (docs/SPEC.md §3)
    stage_reason: Mapped[str | None] = mapped_column(String(200))


class CompanySignal(Base):
    __tablename__ = "company_signals"
    __table_args__ = (UniqueConstraint("company_id", "signal_type", "source_url"),)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    signal_type: Mapped[str] = mapped_column(String(60))
    source_url: Mapped[str] = mapped_column(String(1000))
    published_at: Mapped[datetime | None] = mapped_column(Dt)
    detected_at: Mapped[datetime] = mapped_column(Dt, default=utcnow)
    evidence: Mapped[str] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    revalidate_at: Mapped[datetime | None] = mapped_column(Dt)


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("company_id", "full_name"),)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    full_name: Mapped[str] = mapped_column(S)
    position: Mapped[str | None] = mapped_column(S)
    profile_url: Mapped[str | None] = mapped_column(String(500))
    email: Mapped[str | None] = mapped_column(S)
    email_status: Mapped[str] = mapped_column(String(30), default=EmailStatus.UNKNOWN)
    source_url: Mapped[str | None] = mapped_column(String(1000))
    priority: Mapped[int] = mapped_column(Integer, default=9)
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(Dt)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("dedupe_hash"), Index("ix_jobs_status", "status"))
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1000))
    canonical_url: Mapped[str | None] = mapped_column(String(1000), index=True)
    location: Mapped[str | None] = mapped_column(S)
    modality: Mapped[str | None] = mapped_column(String(30))  # ONSITE | HYBRID | REMOTE
    description: Mapped[str | None] = mapped_column(Text)
    technologies: Mapped[list] = mapped_column(JSON, default=list)
    experience_req: Mapped[str | None] = mapped_column(S)
    language_req: Mapped[str | None] = mapped_column(S)
    classification: Mapped[str] = mapped_column(String(20), default="UNKNOWN")  # INTERNSHIP | EMPLOYMENT | UNKNOWN
    published_at: Mapped[datetime | None] = mapped_column(Dt)
    discovered_at: Mapped[datetime] = mapped_column(Dt, default=utcnow)
    last_verified_at: Mapped[datetime | None] = mapped_column(Dt)
    status: Mapped[str] = mapped_column(String(20), default="OPEN")
    source_key: Mapped[str | None] = mapped_column(String(80))
    dedupe_hash: Mapped[str] = mapped_column(String(64))
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


# ---------- decision / CRM ----------
class Opportunity(Base):
    __tablename__ = "opportunities"
    __table_args__ = (UniqueConstraint("company_id", "job_id"),)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(String(40), default=OppCategory.INSUFFICIENT_EVIDENCE)
    fit_score: Mapped[float | None] = mapped_column(Float)
    fit_explanation: Mapped[str | None] = mapped_column(Text)
    opportunity_score: Mapped[float | None] = mapped_column(Float)
    opportunity_explanation: Mapped[str | None] = mapped_column(Text)
    analyzed_at: Mapped[datetime | None] = mapped_column(Dt)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("sha256", "kind"),)
    kind: Mapped[str] = mapped_column(String(20))
    language: Mapped[str | None] = mapped_column(String(5))  # en | es
    filename: Mapped[str] = mapped_column(S)
    path: Mapped[str] = mapped_column(String(1000))
    sha256: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str | None] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer, default=0)
    is_master: Mapped[bool] = mapped_column(Boolean, default=False)
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id", ondelete="SET NULL"))
    parent_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    extracted_text: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class EmailThread(Base):
    __tablename__ = "email_threads"
    __table_args__ = (UniqueConstraint("gmail_thread_id"),)
    gmail_thread_id: Mapped[str] = mapped_column(S)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL", use_alter=True))
    subject: Mapped[str | None] = mapped_column(String(500))
    last_message_at: Mapped[datetime | None] = mapped_column(Dt)
    classification: Mapped[str | None] = mapped_column(String(40))


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("company_id", "job_id", "channel"),)
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id", ondelete="SET NULL"))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    channel: Mapped[str] = mapped_column(String(10))  # EMAIL | MANUAL (form / LinkedIn, sent by you)
    status: Mapped[str] = mapped_column(String(30), default=AppStatus.DISCOVERED, index=True)
    applied_at: Mapped[datetime | None] = mapped_column(Dt)
    cv_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    cover_letter_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    email_thread_id: Mapped[int | None] = mapped_column(ForeignKey("email_threads.id", ondelete="SET NULL"))
    followup_at: Mapped[datetime | None] = mapped_column(Dt)
    notes: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(S)
    draft: Mapped[dict] = mapped_column(JSON, default=dict, nullable=True)  # {to, subject, body, language} or {channel, text, url}
    analysis: Mapped[dict] = mapped_column(JSON, default=dict, nullable=True)  # matching skills, gaps, warnings


class EmailMessage(Base):
    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("gmail_message_id"),)
    thread_id: Mapped[int] = mapped_column(ForeignKey("email_threads.id", ondelete="CASCADE"), index=True)
    gmail_message_id: Mapped[str] = mapped_column(S)
    direction: Mapped[str] = mapped_column(String(3))  # IN | OUT
    from_addr: Mapped[str | None] = mapped_column(S)
    to_addr: Mapped[str | None] = mapped_column(S)
    subject: Mapped[str | None] = mapped_column(String(500))
    snippet: Mapped[str | None] = mapped_column(Text)
    body_text: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(Dt)
    classification: Mapped[str | None] = mapped_column(String(40))
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class Followup(Base):
    __tablename__ = "followups"
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    due_at: Mapped[datetime] = mapped_column(Dt)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    draft: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)


# ---------- control ----------
class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (UniqueConstraint("idempotency_key"), Index("ix_approvals_status", "status"))
    action_type: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default=ApprovalStatus.PENDING)
    destination: Mapped[str | None] = mapped_column(String(500))
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"))
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id", ondelete="SET NULL"))
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    attachments: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str | None] = mapped_column(Text)  # why the agent wants to do it
    policy_reason: Mapped[str | None] = mapped_column(Text)  # why it needs approval
    decided_at: Mapped[datetime | None] = mapped_column(Dt)
    decided_note: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(200))
    not_before: Mapped[datetime | None] = mapped_column(Dt)  # scheduled auto-send: not executed before this time


class AutomationLog(Base):
    __tablename__ = "automation_logs"
    __table_args__ = (UniqueConstraint("idempotency_key"), Index("ix_logs_at", "at"))
    at: Mapped[datetime] = mapped_column(Dt, default=utcnow)
    module: Mapped[str] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(60))
    level: Mapped[str] = mapped_column(String(10), default="INFO")
    message: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    external: Mapped[bool] = mapped_column(Boolean, default=False)
    outcome: Mapped[str | None] = mapped_column(String(20))  # PENDING | OK | FAILED | BLOCKED | QUEUED
    idempotency_key: Mapped[str | None] = mapped_column(String(200))


class IntegrationCredential(Base):
    __tablename__ = "integration_credentials"
    __table_args__ = (UniqueConstraint("provider", "account"),)
    provider: Mapped[str] = mapped_column(String(40))
    account: Mapped[str] = mapped_column(S)
    encrypted_token: Mapped[str] = mapped_column(Text)
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(Dt)


class AppSetting(Base):
    __tablename__ = "app_settings"
    __table_args__ = (UniqueConstraint("key"),)
    key: Mapped[str] = mapped_column(String(80))
    value: Mapped[dict | list | str | int | bool | None] = mapped_column(JSON)
