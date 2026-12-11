# Database schema

SQLite or PostgreSQL 16 (portable types only). Source of truth: `backend/app/models.py`; migrations in `backend/alembic/versions/`.
All tables have `id` (int PK), `created_at`, `updated_at` (UTC). JSON columns use the portable `JSON` type.

Convention: **raw vs normalized** — tables fed by external sources keep the original payload in `raw` (JSON) plus `source_url`, separate from the cleaned columns used by the app.

## Profile (verified data only)

| table | key columns | notes |
|---|---|---|
| `user_profile` | full_name, email, phone, location, degree, university, academic_year, graduation_year, availability_from, internship_type, search_geography (JSON), interests (JSON), languages (JSON `[{name, level, verified}]`), links (JSON: github, linkedin, portfolio), summary_en, summary_es, hints (JSON) | exactly one row. `hints` = the initial unverified notes; never used in generated documents |
| `skills` | name, category, level, verified (bool), source (`cv`/`manual`) | UNIQUE(name) |
| `experiences` | title, organization, start_date, end_date, description, verified, source | |
| `projects` | name, description, technologies (JSON), url, verified, source | |
| `education` | institution, degree, field, start_date, end_date, grade, verified, source | |

`verified=true` means: came from the uploaded CV or was confirmed by the user in the editor. Generators only read `verified=true` rows.

## Discovery

| table | key columns | constraints |
|---|---|---|
| `source_registry` | key, name, kind (`search`/`ats`/`board`/`directory`/`rss`), enabled, rate_limit_per_min, config (JSON), tos_notes, last_run_at | UNIQUE(key) |
| `discovery_runs` | source_key, module, started_at, finished_at, status, items_found, items_new, error | idx(module, started_at) |
| `companies` | name, normalized_name, website, domain, location, industry, size, tech_stack (JSON), careers_url, ats, ats_board, description, linkedin_url, department, discovery_source, discovered_at, evidence_urls (JSON), last_verified_at, is_seed, feedback (`FAVORITE`/`IRRELEVANT`), category, recommendation, verification (JSON: grounded evidence, score breakdowns), verified_at, similar_to (JSON), fit_score, opportunity_score, classification, notes, stage, stage_reason, raw (JSON) | UNIQUE(domain); idx(normalized_name), idx(category), idx(stage) |
| `company_signals` | company_id FK, signal_type, source_url, published_at, detected_at, evidence, rationale, confidence (0-1), revalidate_at | UNIQUE(company_id, signal_type, source_url) |
| `contacts` | company_id FK, full_name, position, profile_url, email, email_status (`VERIFIED`/`PUBLISHED_UNVERIFIED`/`INFERRED`/`UNKNOWN`/`INVALID`), source_url, priority, last_verified_at, do_not_contact | UNIQUE(company_id, full_name) |
| `jobs` | company_id FK, title, url, canonical_url, location, modality, description, technologies (JSON), experience_req, language_req, classification (`INTERNSHIP`/`EMPLOYMENT`/`UNKNOWN`), published_at, discovered_at, last_verified_at, status (`OPEN`/`EXPIRED`/`UNKNOWN`), source_key, dedupe_hash, raw (JSON) | UNIQUE(dedupe_hash); idx(status) |

Dedupe: company by registrable domain (fallback normalized name); job by `sha256(normalized company + normalized title + location)` plus canonical URL.

The company `stage` (`NEW`, `DISCARDED`, `NO_CONTACT`, `MANUAL`, `READY`, `PENDING`, `SENT`, `REPLIED`, `CLOSED`) is derived by `app/stage.py` on every commit; never set it by hand.

## Decision / CRM

| table | key columns | constraints |
|---|---|---|
| `opportunities` | company_id FK, job_id FK nullable, category (`CONFIRMED_INTERNSHIP`/`OTHER_VACANCY`/`POTENTIAL`/`INSUFFICIENT_EVIDENCE`), fit_score, fit_explanation, opportunity_score, opportunity_explanation, analyzed_at | UNIQUE(company_id, job_id) |
| `applications` | opportunity_id FK, company_id FK, contact_id FK, job_id FK, channel (`EMAIL`/`MANUAL`), status (DISCOVERED…CLOSED), applied_at, cv_document_id FK, cover_letter_document_id FK, email_thread_id FK, followup_at, notes, outcome, draft (JSON: to, subject, body, language — or channel, text, url for manual messages), analysis (JSON) | UNIQUE(company_id, job_id, channel) — duplicate-application guard; idx(status) |
| `documents` | kind (`MASTER_CV`/`TAILORED_CV`/`COVER_LETTER`/`OTHER`), language, filename, path, sha256, mime, size, is_master, opportunity_id FK, parent_document_id FK, extracted_text, meta (JSON) | UNIQUE(sha256, kind) |
| `email_threads` | gmail_thread_id, application_id FK, subject, last_message_at, classification | UNIQUE(gmail_thread_id) |
| `email_messages` | thread_id FK, gmail_message_id, direction (`IN`/`OUT`), from_addr, to_addr, subject, snippet, body_text, sent_at, classification, raw (JSON) | UNIQUE(gmail_message_id) |
| `followups` | application_id FK, due_at, status (`PENDING`/`DRAFTED`/`SENT`/`CANCELLED`), draft, reason | |

## Control

| table | key columns | constraints |
|---|---|---|
| `approvals` | action_type, status (`PENDING`/`APPROVED`/`REJECTED`/`EXECUTED`/`FAILED`/`EXPIRED`), destination, company_id, opportunity_id, application_id, payload (JSON: exact email data), attachments (JSON doc ids), reason, policy_reason, decided_at, decided_note, idempotency_key, not_before (★ scheduled send: not executed before this time) | UNIQUE(idempotency_key); idx(status) |
| `automation_logs` | at, module, action, level, message, data (JSON), external (bool), outcome (`PENDING`/`OK`/`FAILED`/`BLOCKED`/`QUEUED`/`DEFERRED`), idempotency_key | UNIQUE(idempotency_key) (NULL allowed, released when nothing was sent) — prevents double sends; idx(at) |
| `integration_credentials` | provider, account, encrypted_token (Fernet), scopes, expires_at | UNIQUE(provider, account) |
| `app_settings` | key, value (JSON) | UNIQUE(key) — schedules, autonomy rules, limits, outreach zones, kill switch, trusted domains |

## Sensitive data

- OAuth tokens: encrypted with Fernet key from `.env` (`SECRET_KEY`), never logged.
- Phone/email/personal fields live only in `user_profile`; logs store ids, not content.
- Backups: `scripts/backup.ps1` → `pg_dump` into `data/backups/` (gitignored); with SQLite, copy `data/`.
