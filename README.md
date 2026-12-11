# Internship Hunter

A local, human-in-the-loop agent that finds software companies, verifies they are a good fit, finds a public contact
and drafts a truthful, personal email asking for an internship, which you approve before it leaves your Gmail.

**Stack:** FastAPI · SQLAlchemy/Alembic · APScheduler worker · Next.js 16 / React 19 · SQLite or PostgreSQL ·
local or hosted LLM (Ollama, Claude, Gemini) · 91 offline pytest tests.

It is deliberately not a mass mailer: at most 15 emails a day, one email plus at most one follow-up per company,
and every email is approved by you unless you opt in to auto-send for starred companies.

![Animated walkthrough of the dashboard](docs/screenshots/demo.gif)

> The UI is in Spanish on purpose: the target market is Valencia, Spain, and the emails go to Spanish companies.
> All screenshots use fictional demo data.

## Why I built it

I'm a software engineering student in Valencia looking for a curricular internship. Most local companies never post
internship ads, so I built a tool that finds the ones that are hiring, checks that they fit, and helps me write to
them one at a time. I use it every day for my own search, and companies have replied to the emails it prepared.

## Features

- **Company discovery**: open datasets, the Startup Valencia directory, OpenStreetMap, public job boards
  (Greenhouse, Lever, Ashby, Workday, ...), optional web search / Google Maps, plus "paste a job ad" and manual entry.
- **Website verification**: each company's own site is read and classified (software, consulting, agency, retail...);
  evidence must be a quote found on that page, otherwise it scores 0.
- **Explainable scoring**: deterministic Company Fit and Opportunity Evidence scores with a written breakdown.
- **Contact research**: only addresses published on the company's own domain, with an MX check; no guessed `rrhh@`.
- **Drafting**: a personal email in Spanish or English built only from verified profile data, with your CV attached.
- **Approval queue**: review, edit, approve or reject every email from one screen.
- **Gmail integration**: sends from your account, then watches the thread for replies, bounces and opt-outs.
- **Follow-ups and replies**: one follow-up after 7 days and reply drafts, always approved by you.
- **Company pipeline**: every company has exactly one stage (New, Discarded, No contact, Manual, Ready,
  Pending approval, Sent, Replied, Closed).
- **Scheduler**: a daily routine (discover, verify, research, score, draft) that catches up after the PC was off.
- **Pluggable LLM**: Ollama (free, local, default), Anthropic Claude or Google Gemini.

## Screenshots

| | |
|---|---|
| ![Home: what needs your attention today](docs/screenshots/home.png) | ![Company detail: fit explanation, contacts, draft and history](docs/screenshots/company.png) |
| **Home**: what needs your attention today | **Company**: why it fits, contacts, the draft email and its history |
| ![Inbox: replies and reply drafts](docs/screenshots/inbox.png) | ![Pipeline: companies by stage](docs/screenshots/pipeline.png) |
| **Inbox**: classified replies and reply drafts | **Pipeline**: every company by stage |
| ![Settings: sending limits, zones and kill switch](docs/screenshots/settings.png) | |
| **Settings**: limits, outreach zones, schedules, kill switch | |

## Human in the loop & safety

Sending email on someone's behalf is the risky part, so every external action goes through one gate:
[`backend/app/services/policy.py`](backend/app/services/policy.py). Details in [SECURITY.md](SECURITY.md).

- **Policy gate**: `decide()` returns `AUTO`, `SCHEDULE`, `APPROVAL`, `DEFER` or `DENY` with human-readable reasons.
  Nothing else in the codebase can call Gmail send.
- **Approval queue**: approvals store the exact payload (recipient, subject, body, attachments); execution re-reads
  that stored payload, so what you approved is what is sent.
- **Follow-ups and replies always need approval**, as do interview, offer, salary and legal actions, whatever the
  settings say.
- **★ Auto-send is opt-in and off by default**: when enabled, the first email to a company you starred, with a
  verified address, is scheduled 60 minutes ahead and can be cancelled during that window.
- **Kill switch**: one toggle stops every external action, checked again at execution time.
- **Bounce breaker**: 2 bounces or 3 send errors in 24 h pause outreach until you resume it.
- **Rate limits**: 15 emails/day, 5/hour and at least 90 s between sends (configurable).
- **Idempotency**: the audit row with a UNIQUE idempotency key is committed *before* the external call, so a crash or
  retry can never send twice.
- **Audit log**: every decision, send, block and error is written to `automation_logs` and visible in the dashboard.
- **Outreach zones and `do_not_contact`**: unsolicited email only to companies in the zones you choose (Valencia
  and/or remote from Spain); an opt-out ("no me contactéis") marks the contact permanently and closes the company.
  Recruitment agencies are never contacted.
- **Truthfulness guard**: drafts may only state facts from your verified profile; any technology a draft names that is
  not in it causes that text to be replaced by the verified original. Unverified CV hints are never used.
- **Untrusted input**: web pages, ads and emails are passed to the LLM as delimited data, with instruction-like lines
  stripped; LLM output is parsed into Pydantic schemas and can only *propose* actions.
- **Gmail scopes**: `gmail.send` and `gmail.readonly` only. The OAuth token is Fernet-encrypted in the local
  database. Everything (database, CV, tokens) stays on your machine; the API binds to `127.0.0.1`.

## Architecture

```mermaid
flowchart LR
    UI["Dashboard<br/>Next.js 16 · :3000"] -->|REST /api| API["FastAPI · :8000"]
    API --> DB[("SQLite or PostgreSQL")]
    W["Worker<br/>APScheduler"] --> DB
    API --> CORE["Domain modules<br/>companies · intel · pipeline · stage"]
    W --> CORE
    CORE --> GATE{"policy.decide()"}
    GATE -->|AUTO / approved| GMAIL["Gmail API"]
    GATE -->|APPROVAL / SCHEDULE| DB
    CORE --> LLM["LLM provider<br/>Ollama · Anthropic · Gemini"]
    CORE --> WEB["Public sources<br/>company sites · job boards · directories"]
    GMAIL -->|replies, bounces| W
```

| Module | Responsibility |
|---|---|
| `backend/app/companies.py` | Seeds, website verification, category, Company Fit / Opportunity Evidence scores |
| `backend/app/intel.py` | Hiring signals, public contacts (MX check), outreach-zone check |
| `backend/app/pipeline.py` | Draft → policy gate → send → follow-up; module/pipeline registry |
| `backend/app/stage.py` | The one place that decides a company's stage, recomputed on every commit |
| `backend/app/services/policy.py` | Action gate, approvals, rate limits, idempotency, audit log |
| `backend/app/services/gmail.py` | OAuth, send executor, inbox monitor, reply classification, bounce breaker |
| `backend/app/services/llm.py` | Provider abstraction with structured (Pydantic-validated) output |
| `backend/app/services/docgen.py` | Email / document generation from verified data + truthfulness check |
| `backend/app/discovery/` | Polite HTTP client, sources, ATS connectors, pure text rules |
| `backend/app/worker.py` | Scheduler process, daily routine, catch-up after downtime |
| `frontend/src/app/` | Five screens: Inicio, Empresas, Añadir, Bandeja, Ajustes |

More in [ARCHITECTURE.md](ARCHITECTURE.md) and [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md).

## Engineering highlights

- **Stage machine via SQLAlchemy session events**: `after_flush` collects companies whose applications, approvals,
  contacts or jobs changed and `before_commit` recomputes their stage, so no caller can forget to update it.
- **Deterministic, explainable scoring**: fit and evidence scores are plain rules over verified data, each with a
  written reason; the LLM extracts facts but never decides the score.
- **Contact hygiene**: addresses must be published on the company's own domain; MX lookup via `dnspython`;
  sales, support, billing and similar mailboxes are skipped; bounces mark addresses invalid and move to the next contact.
- **Structured LLM output**: one prompt + Pydantic schema per task; the same code path works with Ollama's JSON
  schema mode, Anthropic and Gemini, with rate-limit-aware retries.
- **Policy in one function**: `decide()` takes an action, the facts the caller gathered, the current settings and
  recent send counts, and returns a decision with reasons, which keeps the safety rules in one unit-tested place.
- **Offline test suite**: 91 pytest tests with a fake LLM and a fake Gmail on a temporary SQLite database; no
  network or Google account needed. End-to-end tests drive a company from draft through approval, send and reply.

## Tech stack

Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · Pydantic v2 · APScheduler · httpx · Google API client ·
dnspython · pytest · uv — Next.js 16 · React 19 · TypeScript · Tailwind CSS 4 — SQLite or PostgreSQL 16 (Docker) —
Ollama / Anthropic / Gemini.

## Quick start

Requirements: [uv](https://docs.astral.sh/uv/) (fetches Python 3.12), Node 20+, and either
[Ollama](https://ollama.com) (`ollama pull qwen3:4b`) or an Anthropic / Gemini API key. Docker is optional.

```bash
cp .env.example .env            # Windows: copy .env.example .env
```

Edit `.env`:

- `SECRET_KEY`: generate one with
  `uv run --directory backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- Database: keep the Postgres URL and run `docker compose up -d db`, **or** use SQLite:
  `DATABASE_URL=sqlite:///../data/internship_hunter.db` (create the `data/` folder first).
- LLM: `LLM_PROVIDER=ollama` (default), `anthropic` or `gemini` plus its key.

Run each process in its own terminal, from the repository root:

```bash
# 1. API (docs at http://127.0.0.1:8000/docs)
cd backend && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2. Scheduler / worker
cd backend && uv run python -m app.worker

# 3. Dashboard at http://localhost:3000
cd frontend && npm ci && npm run dev
```

Then in **Ajustes**: upload your CV, review the extracted profile (only verified items are ever used), choose zones
and limits.

### Gmail (optional, needed to send)

Each user creates **their own** OAuth client; there is no shared app:

1. In Google Cloud Console create a project, enable the Gmail API and configure the OAuth consent screen as
   **External**, publishing status **Testing**, with only your own address as test user. Do not publish it.
2. Create an OAuth client of type **Desktop app** and save the JSON as `secrets/google_client.json` (gitignored).
3. Click **Conectar Gmail** in Ajustes (or run `uv run python -m app.services.gmail auth` in `backend/`).

In Testing mode Google expires the permission about every 7 days; the dashboard shows it and approved emails wait
until you click **Reconectar Gmail**.

A Spanish user guide (daily use, stages, schedule, troubleshooting) is in [docs/GUIDE.md](docs/GUIDE.md); the
product spec and decisions are in [docs/SPEC.md](docs/SPEC.md).

## Running tests

```bash
(cd backend && uv run pytest -q)                 # offline: temp SQLite, fake LLM, fake Gmail
(cd frontend && npm run lint && npm run build)
```

## Project status and limitations

- Built for one user on one machine: no authentication layer, so never expose the API port.
- Daily use on Windows 11; the helper scripts in `scripts/` (one-click start/stop, autostart, backups) are PowerShell.
  The backend and dashboard themselves are cross-platform.
- Tuned for Spain: Spanish UI and Spanish-language classification rules, Valencia / remote-from-Spain zones.
- LinkedIn, Indeed, Glassdoor and InfoJobs are never scraped; you paste an ad and the app extracts it.

## Data sources & attribution

- [Spanish Top Tech Companies](https://github.com/pugarte7/spanish-top-tech-companies) dataset, CC BY-SA 4.0.
- [Startup Valencia directory](https://startupvalencia.org/directory-list/) (robots.txt respected, 1 request/second).
- OpenStreetMap data © OpenStreetMap contributors, ODbL.
- Public job-board endpoints (Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Workable, Recruitee, Personio,
  Teamtailor), Arbeitnow and Remotive APIs, Adzuna with a free key.

## License

MIT — see [LICENSE](LICENSE).
