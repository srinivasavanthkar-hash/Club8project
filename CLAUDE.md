# Club8 CRM: standing rules for Claude Code

Read this at the start of every session. These rules apply to all work in this repository unless Srinivas says otherwise in the conversation.

## The project

- Cloud CRM for Club8 Holidays and K8 (holiday memberships): leads, members, finance (EMI, ASF + GST), reservations and entitlement, correspondence, documents, activity log.
- Stack: FastAPI (Python 3.12, SQLAlchemy 2 async, Alembic, Pydantic v2), Next.js 15, PostgreSQL 16, Redis + Dramatiq worker and scheduler, Azure (Container Apps, Blob, Key Vault, Front Door + WAF, Communication Services Email) via Terraform; GitHub Actions CI with OIDC deploys.
- Key docs: `docs/BUSINESS_RULES.md`, `docs/DATA_MODEL.md`, `docs/DECISIONS.md`, `docs/DESIGN_SYSTEM.md`, `docs/OPEN_QUESTIONS.md`, `docs/PROGRESS.md`, and the current phase prompt `docs/NEXT_PHASE_PROMPT.md` (Phase 4 also uses `docs/IMPORT_REPORTS_PROMPT.md`).

## How we work

- **Plan first.** At the start of each phase or any non-trivial change, give a short plan (what changes, new tables/endpoints/screens, open decisions) and wait for Srinivas's OK before writing code.
- **One branch per phase** (`fix/…` or `feature/…`). Merge into `master` only after CI is green and Srinivas says OK, as a merge commit. Small agreed fixes may go straight to `master` as their own commits.
- **Report at the end** of each phase: what changed by item, test counts, CI run and result, problems found, anything beyond the plan, screenshots. Ask before merging.
- **Decisions belong to Srinivas.** When something isn't covered by the plan, ask; offer a recommendation.
- Phase 7 (TravClan/RezLive API) does not start until Srinivas provides the API documents and test credentials.

## Git

- **Never add `Co-Authored-By` lines, Claude session links or any Claude attribution to commits, PR text or tags.**
- Keep `git status` clean: no stray files, no tracked build artefacts. `docs/*.xlsx`, Excel `~$*` lock files and `*.egg-info/` stay out of git.
- Don't rewrite published history (no force-push to `master`).

## Data and privacy

- **Fictitious data only** in seed data, tests, samples, screenshots, demo videos and docs. Never real member data.
- **Never touch the `crm_local` database** (its own server folder `.local/club8-crm-pgserver`). Tests, demos and the recorder use their own databases.
- **Aadhaar is stored masked only** (last 4 digits plus a masked copy). A full number is never stored, logged, echoed in errors or shown, and neither is an encrypted copy or a hash of it (D-PRIV-1; a database CHECK enforces it).
- Personal data and passwords never go in URLs, query strings, logs or telemetry; forms with personal data submit by POST. Searches, list filters and exports are POSTs with the filters in the body (D-PRIV-2); `tests/unit/test_no_search_in_urls.py` fails on any route that takes search or free text as a query parameter.
- Secrets live only in Key Vault (cloud) or a git-ignored `.env` (local). Never in code, commits, logs, chat or docs.

## Business rules that must not drift

- ASF: a fixed fee per membership year by unit type, raised at the first booking using that year, at the current rate, plus 5% GST on ASF only. Confirmation is blocked until it's paid. Saved nights: no repeat ASF for a year whose ASF was already raised; if the saved nights' own year never had its ASF raised, it is raised at their first use (setting `asf.charge_unraised_saved_source`, default on). Borrowed year: full ASF raised at booking. Unpaid ASF is withdrawn when a booking is cancelled or declined (if no other booking uses that year); paid ASF is never refunded.
- The entitlement ledger is the only source of nights: hold on request, deduct once on approval; save up to 2 years ahead, borrow up to 2 years.
- Cancellation: more than 30 days' notice = 100% of nights back, 15–30 days = 50% (rounded down to the half night), under 15 days = 0%; notice counts from the date the written request was received; a request received before the booking was confirmed counts from the confirmation date (D-32). Staff may change the date with a logged reason, never to a future date or to before the confirmation. The tiers are master data: the 30/15-day split above is the seeded demo set, and production enters its own in Admin.
- Currencies are never added together. INR shows as ₹ with Indian digit grouping.
- Dates on screen are DD-MM-YYYY, times are India time (Asia/Kolkata), whatever the browser's language or time zone. Store ISO.
- Every data change is recorded in the activity log; corrections use reversals with a reason, never silent edits.

## Quality

- CI must be green before any merge: backend (lint, mypy, tests, coverage gate), frontend, audit, Terraform, Playwright e2e and the visual comparison.
- New behaviour comes with tests. Time-dependent tests use the fixed business date, never the real calendar.
- Visual references are generated only in Playwright's official Linux image via `scripts/visual.sh`; a missing reference fails the run.
- The PDF engine (WeasyPrint) runs in the api and worker Docker images. Locally, the real-render tests run in Docker (`scripts/test-pdf-render.sh`); in CI the backend job runs them directly on the runner, with Pango and fonts installed in its Install step. No plain-text PDF fallback, ever. The test stub is only for backend tests and is refused in staging and production.
- Update the docs a change affects (USER_GUIDE, DECISIONS, DATA_MODEL, PROGRESS, OPEN_QUESTIONS) in the same branch.

## Safety on Srinivas's PC

- Write file edits through files, not shell heredocs.
- Docker Desktop's disk lives on `D:\DockerDesktopWSL`. Never run `docker volume prune`, `docker system prune --volumes` or anything else that deletes volumes. Clearing the build cache is fine.
- Ask before uninstalling or changing anything outside the repository (system services, the PostgreSQL 13 Windows service, Windows settings).
- Never delete or overwrite Srinivas's own files (client workbooks, prompts in `docs/`) unless asked.
