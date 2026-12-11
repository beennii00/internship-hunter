"""Runtime-editable settings (schedules, autonomy, limits) stored in app_settings."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AppSetting


def defaults() -> dict:
    cfg = get_settings()
    return {
        "automation_paused": False,  # kill switch: no external action executes
        "outreach_paused": False,  # set by bounce breaker; manual resume
        "autonomy_enabled": True,  # False = every external action needs approval
        "approved_domains": [],  # recipient email domains trusted for auto-send
        "autosend_favorites": False,  # first email to a ★ favourite goes out after 60 minutes unless you cancel it
        "notifications": True,  # Windows pop-ups: replies, ★ scheduled emails, drafts to approve, Gmail problems
        "gmail_health": None,  # {"ok": bool, "error": str|None, "since": iso}; set by the app, not by you
        "max_emails_per_day": cfg.max_emails_per_day,
        "max_emails_per_hour": cfg.max_emails_per_hour,
        "min_seconds_between_sends": 90,
        "followup_after_days": 7,
        "max_followups": 1,
        "search_geography": ["Valencia, Spain", "Remote (Europe)"],
        "outreach_areas": ["VALENCIA"],  # unsolicited emails only to companies in: VALENCIA and/or REMOTE
        "application_language": "es",  # es | en | auto: language of your emails
        "job_filters": {  # what appears in Jobs / gets prepared; other tech jobs only count as hiring evidence
            "areas": ["VALENCIA", "REMOTE_EU"],  # VALENCIA (any mode) | REMOTE_EU (remote, open to Spain) | SPAIN (on-site elsewhere: needs moving)
            "include_junior": False,  # also show junior / graduate (non-intern) roles
            "include_other": False,  # also show other non-senior tech roles
        },
        "job_categories": [
            "Software Engineering", "Backend", "C# / .NET", "Full-stack", "Web & Mobile",
            "AI / ML", "Data Engineering", "Cloud / DevOps", "IT Consulting", "Tech Risk / IT Governance",
        ],
        "schedules": {  # daily "HH:MM", Spain time (docs/SPEC.md §7); Gmail is checked every 30 min by the worker
            "discover_jobs": "07:30",  # public job ads: hiring evidence only
            "discover_companies": "08:00",
            "research_contacts": "08:30",
            "analyze_opportunities": "08:45",
            "generate_documents": "09:00",  # drafts -> approval queue (★ favourites: scheduled)
            "process_followups": "17:00",
        },
    }


def get_all(db: Session) -> dict:
    out = defaults()
    for row in db.scalars(select(AppSetting)):
        out[row.key] = row.value
    return out


def get(db: Session, key: str):
    row = db.scalar(select(AppSetting).where(AppSetting.key == key))
    if key == "schedules":  # only today's tasks; your times are kept, retired tasks are dropped
        return {k: (row.value or {}).get(k, v) if row else v for k, v in defaults()["schedules"].items()}
    return row.value if row else defaults().get(key)


def put(db: Session, key: str, value) -> None:
    if key not in defaults():
        raise KeyError(key)
    row = db.scalar(select(AppSetting).where(AppSetting.key == key))
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
