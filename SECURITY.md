# Security & autonomy policy

## 1. Approval-first policy (`backend/app/services/policy.py`)

Every action with an external effect is an `Action(type, destination, payload, idempotency_key, context, …)` passed to
`policy.submit()`, which calls `policy.decide()`. Only executors registered in `policy.EXECUTORS` (the Gmail send
executor in `services/gmail.py`) can reach the outside world, and they are only called from the policy module.
The app never fills or submits web forms: for companies that only have a contact form or LinkedIn, it prepares the
text and you send it yourself.

`decide()` returns one of:

| Decision | Meaning |
|---|---|
| `DENY` | Never: contact marked `do_not_contact`, address marked `INVALID`, or a follow-up after they already replied |
| `APPROVAL` | Stored in the approval queue; nothing happens until you approve it |
| `SCHEDULE` | ★ auto-send (opt-in, see below): stored as approved with a 60-minute `not_before`; you can cancel it |
| `DEFER` | Allowed but not now: daily/hourly limit reached, follow-up too early, Gmail disconnected |
| `AUTO` | Executes now (only when every rule passes, autonomy is on and the recipient domain is in the trusted list) |

Rules:

| Action | Decision |
|---|---|
| research, discovery, scoring, drafting | no external effect, runs freely |
| `EMAIL_SEND_FOLLOWUP`, `EMAIL_REPLY`, interview/offer acceptance, salary, legal declarations | **always APPROVAL**, whatever the settings say |
| `EMAIL_SEND_OUTREACH` | APPROVAL if any of: kill switch on, bounce breaker tripped, address not `VERIFIED`/`PUBLISHED_UNVERIFIED`, prior application to the company, unverified personal info in the payload, auto-send disabled, recipient domain not in the trusted list |
| first email to a ★ favourite | `SCHEDULE` only if `autosend_favorites` is on (**off by default**), the address is `VERIFIED` and every hard check above passes; otherwise APPROVAL |

The trusted-domain list (`approved_domains`) is empty by default, so in practice every outreach email waits for you
unless you opt in to ★ auto-send.

Approvals store the **exact** payload (to, subject, body, attachments). Execution re-reads that stored payload;
editing replaces the draft before approval. Approved emails still respect the send limits, the bounce breaker and
Gmail health: they wait (`DEFERRED`) instead of failing.

## 2. Safety limits

- `MAX_EMAILS_PER_DAY` (default 15), `MAX_EMAILS_PER_HOUR` (5), at least 90 s between sends.
- Bounce breaker: ≥ 2 bounces or ≥ 3 send errors in 24 h → `outreach_paused=true` until you resume it.
- Recipient objection ("no me contactéis", "unsubscribe", …) → contact `do_not_contact=true`, follow-ups cancelled,
  company closed.
- Kill switch `automation_paused` stops all external actions, checked again inside the executor path.
- Outreach zones (`outreach_areas`): unsolicited email only to companies in Valencia and/or remote from Spain.
- Idempotency: UNIQUE `automation_logs.idempotency_key`; the `PENDING` row is committed *before* the external call,
  so a crash or retry cannot double-send. If nothing was sent (e.g. Gmail permission expired), the key is released.

## 3. Untrusted content

Web pages, job ads, emails and CVs are data:
- Passed to the LLM inside delimited `<untrusted_document>` blocks; the system prompt says instructions inside are
  to be ignored. Lines that look like instructions to an AI ("ignore previous instructions…", "system:") are
  removed first and shown to you.
- LLM output is parsed into Pydantic schemas; it can propose a draft, but the policy gate decides.
- LLM output is never executed or used as a send destination without the checks above.
- Scraped text is rendered by React (escaped); no `dangerouslySetInnerHTML`.
- Desktop notifications pass text as data, never interpolated into a shell command.

## 4. Truthfulness

- Generators read only `verified=true` profile rows. Initial "hints" are stored separately and never used.
- Every generated text is checked: any technology it names must exist in the verified profile, otherwise the
  draft is regenerated or that text is replaced by the verified original.
- Email addresses are never pattern-guessed: only addresses published on the company's own domain are used.
- Email status: `VERIFIED` = published on the company's own domain and that domain has MX records (no SMTP
  probing); `PUBLISHED_UNVERIFIED` = published but the MX check failed; `INVALID` = bounced.

## 5. Scraping ethics

Official APIs and public feeds first. robots.txt respected for HTML pages, per-host pacing, generic User-Agent, retry
with backoff on 429/5xx. No login bypass, no CAPTCHA solving, no anti-bot evasion. LinkedIn, Indeed, Glassdoor and
InfoJobs are **not** scraped; you paste an ad's text into the app.

## 6. Secrets and personal data

- `.env` (gitignored) holds API keys; `.env.example` has placeholders only.
- Gmail: OAuth 2.0 installed-app flow with your **own** Desktop OAuth client (`secrets/google_client.json`,
  gitignored), consent screen kept in **Testing** with only yourself as test user. Scopes: `gmail.send` +
  `gmail.readonly`. Your password is never seen; the token is Fernet-encrypted (`SECRET_KEY`) in
  `integration_credentials`.
- `data/` (database, CVs, generated documents, logs, backups) and `secrets/` are gitignored. Nothing is sent
  anywhere except Gmail and the LLM provider you choose (Ollama keeps everything local).
- API binds to `127.0.0.1` only, with no auth layer (single user). Do not expose the port.

## 7. Backup & recovery

- PostgreSQL (Docker): `scripts/backup.ps1` → `pg_dump` + zip of `data/documents` into `data/backups/`;
  restore with `scripts/restore.ps1 -Dump <file>`.
- SQLite: copy the `data/` folder.
