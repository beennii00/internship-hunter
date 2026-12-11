# Architecture

Single-user, local-first. One database (SQLite or PostgreSQL) is the source of truth; every process is stateless and
can be restarted at any time.

```
                ┌───────────────────────────┐
 browser ──────▶│ frontend/ (Next.js, :3000) │
                └────────────┬──────────────┘
                             │ REST (JSON)  /api/*
                ┌────────────▼──────────────┐        ┌──────────────────────┐
                │ backend API (FastAPI,:8000)│──────▶│ SQLite  or           │
                └────────────┬──────────────┘        │ PostgreSQL 16 (:5433)│
                             │ shares app/ package    └──────────▲───────────┘
                ┌────────────▼──────────────┐                   │
                │ worker (APScheduler)       │───────────────────┘
                │ discover / verify / score /│
                │ draft / send / gmail       │──▶ company sites, job boards,
                └───────────────────────────┘    Gmail API, LLM provider
```

| Process  | Command | Role |
|----------|---------|------|
| db       | `docker compose up -d db` (optional) | PostgreSQL in a named volume; or SQLite file in `data/` |
| api      | `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000` | REST API for the dashboard, manual triggers |
| worker   | `uv run python -m app.worker` | Scheduled routine; keeps running when the dashboard is closed |
| frontend | `npm run dev` (or `npm run build && npm start`) | Dashboard (Spanish UI) |

## Backend layout (`backend/app/`)

```
config.py        Settings (pydantic-settings, reads .env, validated at startup)
db.py            Engine + session factory
models.py        All SQLAlchemy models in one file (see DATABASE_SCHEMA.md)
schemas.py       Pydantic request/response models
main.py          FastAPI app, routers, first-run seed of an empty profile + source registry
companies.py     Company engine: seeds, own-website verification (grounded quotes), category,
                 Company Fit / Opportunity Evidence scores, seed-similarity expansion, feedback
intel.py         Hiring signals, public contacts on the company's own domain (MX check), outreach-zone check
pipeline.py      Outreach workflow per company: draft → policy gate → send → one follow-up → close;
                 registry of modules and daily pipelines
stage.py         Company stage (NEW … CLOSED): the single place that decides it, recomputed on commit
worker.py        APScheduler process: daily pipelines, send backlog every 5 min, Gmail every 30 min, catch-up
api/
  system.py      health, runtime settings (incl. kill switch), activity log
  profile.py     profile + skills/experience/projects/education CRUD, import parsed CV
  documents.py   CV upload (master files read-only), text, parse into profile
  approvals.py   approval queue: list, approve, reject
  discovery.py   runs, companies (seeds, feedback, verify, website, bulk add, CSV export), paste-an-ad
  outreach.py    company-centred screens: home, pipeline by stage, company detail, edit a draft
  work.py        prepare a draft now, submit, manual message / manual sent, inbox, Gmail connect/test, add contact
services/
  policy.py      THE action gate: decide() → AUTO / SCHEDULE / APPROVAL / DEFER / DENY, audit log, idempotency
  gmail.py       OAuth, send executor, inbox monitor, reply classification, bounce breaker
  llm.py         Provider abstraction (Ollama / Anthropic / Gemini), Pydantic-validated JSON output
  prompts.py     One prompt + output schema per task
  docgen.py      Emails / documents from verified data only, truthfulness check
  cv.py          CV text extraction (pypdf / python-docx) + structured parse + grounding check
  settings_store.py  Runtime settings in app_settings (limits, zones, schedules, autonomy)
  storage.py     Document files on disk, sha256-addressed
  notify.py      Windows desktop notifications
discovery/
  http.py        Polite client: generic UA, robots.txt for HTML, per-host pacing, retry 429/5xx
  text.py        Pure rules: normalisation, dedupe keys, ES/EN classification, tech terms, job fit score
  ats.py         Job-board fetchers (Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Workable, Recruitee,
                 Personio, Teamtailor) + ATS link detection
  sources.py     Company sources (open dataset, Startup Valencia, OpenStreetMap, Google Maps, web search)
                 + job aggregators (Arbeitnow, Remotive, Adzuna)
  runner.py      Run bookkeeping, company/job upserts with dedupe, expiry, scoring
```

Frontend (`frontend/src/app/`): five screens — `/` Inicio, `/empresas`, `/anadir`, `/bandeja`, `/ajustes`.

## Layer separation

1. **Research**: sources and analysers only *read* the outside world and write rows (`companies`, `jobs`,
   `company_signals`, `contacts`), keeping the original payload in `raw` apart from normalized fields.
2. **Decision**: verification and scoring write scores with written explanations; `stage.py` derives the stage.
3. **Preparation**: drafts and documents (`applications.draft`, `documents`). No network side effects.
4. **External action**: only `services/policy.py` may run an executor (send an email). It checks the rules, limits,
   kill switch and idempotency, and writes `automation_logs` before and after.

Untrusted text is passed to the LLM only inside delimited data blocks; LLM output can only *propose* drafts, which
still go through the policy gate.

## Company stage

`stage.py` listens to SQLAlchemy session events: `after_flush` collects the ids of companies whose company row,
applications, approvals, contacts or jobs changed, and `before_commit` recomputes their stage. Callers never set the
stage by hand, so it cannot drift from the underlying data.

## Connector contract

A job fetcher is a function `board -> list[dict]` with keys `external_id, title, url, location, description,
published_at, remote, raw` (optional `detail()` for lazily fetched descriptions), registered in `ats.FETCHERS`.
A discovery module is `fn(db, run, **kw)` registered in `runner.MODULES`, tied to a `source_registry` key
(enable/disable from the dashboard). Adding a source = one function + one registry entry.

## Scheduling and idempotency

- Schedules live in `app_settings` and are re-read every 10 minutes; a catch-up job runs any of today's pipelines
  missed while the PC was off.
- Single worker: the process binds a fixed localhost port as a lock, so a second worker exits immediately. Each job
  runs with `max_instances=1`, and `runner.run()` skips a module that is already running.
- Every external action carries an `idempotency_key` with a UNIQUE constraint in `automation_logs`; the row is
  committed before the external call, so a retry can never double-send.

## Why these choices

- **One models file, few modules**: single user, ~20 tables; splitting adds navigation cost with no benefit.
- **SQLite or PostgreSQL**: models use portable types only. Tests run on a temporary SQLite file, so they need no
  services, network or credentials (fake LLM, fake Gmail executor).
- **Files on disk, metadata in DB**: CVs and generated files under `data/documents/` (gitignored), DB stores
  path + sha256.
