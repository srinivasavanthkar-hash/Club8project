# Progress: passwords and account access (docs/PASSWORD_PROMPT.md)

## What already existed (reviewed 13-11-2026)
| Area | State before | Where |
|---|---|---|
| Sign-in | Username + password (bcrypt cost 12), constant-time check for unknown users, lockout after 5 failures for 15 min, per-IP rate limit 10/min | `auth/service.py:login`, `core/security.py` |
| Sessions | JWT access token (15 min) + rotating refresh token (7 days) in httpOnly cookies; refresh-token reuse revokes all of a user's refresh tokens; CSRF double-submit | `auth/service.py`, `core/middleware.py` |
| 2FA | Optional TOTP (API only, no screen); secret Fernet-encrypted | `/auth/totp/setup`, `/auth/totp/confirm` |
| Users | Admin created users and **typed their initial password**; `must_change_password` was set but never enforced; no way to change or reset a password | `admin/service.py:create_user` |
| Audit | Hash-chained activity log; `password_hash`/`totp_secret_enc` already redacted in change records | `audit/service.py` |

Gaps found during the review and fixed in Phase 1:
* `/auth/totp/setup` switched 2FA **off** for anyone holding a session, without a code (D-PW-5).
* Access tokens stayed valid for up to 15 minutes after any change (D-PW-4).
* The initial-password policy forced mixed case and a digit (composition rules) instead of length and screening.

## Phase 1 (this branch, no email needed)
| Requirement | Done | Notes |
|---|---|---|
| `<PasswordInput>` with show/hide toggle on every password field | ✓ | `components/PasswordInput.tsx`: button with `aria-label`/`aria-pressed`/`aria-controls`/tooltip, keeps value and caret, hidden again after submit / pagehide / bfcache restore / navigation, Caps Lock hint, correct `autocomplete`. Login, change password, temporary-password dialog. |
| Change password (current required, "sign out of all other devices" ticked by default) | ✓ | `/change-password`, `POST /auth/change-password`; wrong current password counts toward lockout |
| Enforce `must_change_password` (sign in → 2FA → forced change, nothing else reachable) | ✓ | server-side gate in `core/deps.py` (D-PW-2) |
| Admin reset with system-generated temporary password, shown once, 24 h, reason, no self-reset, `user.reset_password` | ✓ | `POST /admin/users/{id}/reset-password` |
| ADMIN-on-ADMIN: second-admin approval, super-admin fallback by configuration | ✓ | `/admin/reset-requests`, D-PW-3, OPEN_QUESTIONS 27 |
| New users get a generated temporary password (admins never type passwords) | ✓ | `POST /admin/users` |
| Reset 2FA (`user.reset_2fa`), forced re-enrolment, password untouched | ✓ | `POST /admin/users/{id}/reset-2fa`, `/setup-2fa` screen |
| Token version checked on every request (no Redis, no extra query) | ✓ | D-PW-4 |
| Policy: ≥ 12, no composition rules, breached (HIBP + offline), no username/name/club8/k8, last 5, strength meter | ✓ | `auth/policy.py`, `auth/breach.py`, `components/PasswordStrength.tsx`; values in `system_settings` |
| Rate limiting on login and change password (per IP and per account) | ✓ | D-PW-7 |
| Activity log for every event, no secrets; log-scrubbing test | ✓ | events: `LOGIN`, `LOGIN_FAILED`, `PASSWORD_CHANGED`, `PASSWORD_CHANGE_FAILED`, `PASSWORD_RESET_BY_ADMIN`, `PASSWORD_RESET_SUPER_ADMIN`, `TEMP_PASSWORD_ISSUED/USED/EXPIRED`, `ADMIN_RESET_REQUESTED/APPROVED/REJECTED/CANCELLED/EXPIRED`, `TOTP_ENABLED`, `TOTP_RESET_BY_ADMIN`, `SESSIONS_REVOKED`, `LOCKOUT_CLEARED`, `RATE_LIMITED` |
| Migration | ✓ | `0003_password_security`: existing users keep their passwords; history backfilled; permissions granted to ADMIN only |
| Expiry job | ✓ | `expire_account_recovery` every 15 min (temporary passwords, ADMIN reset requests) |
| Tests | ✓ | backend `tests/integration/test_passwords.py` (13), `tests/unit/test_passwords_unit.py` (13); frontend `PasswordInput.test.tsx`, `PasswordStrength.test.tsx`, `LoginForm.test.tsx`; Playwright `e2e/passwords.spec.ts` (7, incl. axe scans of the new screens) |
| Walkthrough chapter "Passwords and account access" | ✓ | `docs/demo-tour/index.html` chapter 11, screenshots 27–35 (`TOUR=1 npx playwright test passwords`) |
| Docs | ✓ | DECISIONS (D-PW-1…8), OPEN_QUESTIONS (27–30), BUSINESS_RULES (password settings), USER_GUIDE (staff + admin) |

Not in this repository: `docs/BUILD_PROMPT.md` (the prompt asks for its Section 3.1 to be updated; the file was never
added here). The equivalent content is in USER_GUIDE.md and DECISIONS.md.

## Phase 1 follow-ups (13-11-2026)
| Item | Done | Notes |
|---|---|---|
| Test data leaking into the demo | ✓ | Demo database rebuilt clean (8 demo users + Section 14 scenario). Data-writing Playwright specs refuse to run unless the API reports `e2e_target`; `scripts/run_e2e.py` runs them on a fresh `crm_e2e` database (D-PW-12) |
| 2FA before the forced change | ✓ | `mfa` token claim; change password refuses sessions without 2FA (`MfaRequired`); tests for the order and for a pre-2FA session (D-PW-9). `demo.admin` has 2FA on (D-PW-13) |
| Mandatory 2FA per role | ✓ | `security.require_2fa_roles` + admin card; off by default; OPEN_QUESTIONS 30 (D-PW-10) |
| Roles multi-select with reason | ✓ | D-PW-11 |
| Walkthrough | ✓ | Screenshots 27–35 retaken as demo.admin on the isolated stack; 36 (2FA step) and 37 (roles + 2FA policy) added |

## Phase 2 (13-11-2026): email and forgot password
| Requirement | Done | Notes |
|---|---|---|
| `EmailSender` interface, Mailpit (docker-compose + local binary), Azure Communication Services (Terraform, Key Vault, managed identity) | ✓ | D-PW-19, D-PW-20 |
| Forgot password: enumeration-safe answer and timing, registered email only, hashed single-use 30-minute tokens, newer invalidates older | ✓ | D-PW-14, D-PW-15 |
| Rate limits 3/account/hour and 10/IP/hour (same answer, nothing sent); CAPTCHA after 3 per IP (configurable) | ✓ | D-PW-16 |
| Reset page: checks the link first, removes the token from the address bar, no-referrer / no-store, policy checklist + strength meter, TOTP field with 2FA | ✓ | `/reset-password` |
| Completing a reset: sessions revoked, lockout cleared, `password_changed_at`, notification email, not signed in | ✓ | D-PW-17 |
| Admin option A (send reset link) next to option B; ADMIN-on-ADMIN approval for both; notifications | ✓ | D-PW-18 |
| Notifications: password changed (self, reset), admin reset, 2FA reset; never a password in an email | ✓ | `security_notice` template |
| Activity log: forgot requested (incl. unknown/inactive, truncated), email sent/failed, reset completed, link invalid/expired, rate limit | ✓ | |
| Demo users with `@example.test` addresses | ✓ | D-PW-21 |
| Tests | ✓ | backend `test_password_reset_email.py` (11) + template unit test; frontend `ResetPasswordPage.test.tsx`; Playwright `reset.spec.ts` (4, Mailpit): forgot → email → reset → sign in, used and replaced links, 2FA on the reset form, admin option A |
| Walkthrough | ✓ | chapter 11 screenshots 38–42 (forgot confirmation, the email in Mailpit, reset form, invalid link, admin options) |

Still outside this repository: `docs/BUILD_PROMPT.md` Section 3.1 (the file was never added here).

## Phase 2 plan (as agreed)
* `EmailSender` interface; Mailpit in docker-compose (local); Azure Communication Services Email for dev/prod
  (Terraform, Key Vault, managed identity, SPF/DKIM/DMARC); sending as a worker job with retry.
* "Forgot password" (Section 2): enumeration-safe response, SHA-256-hashed single-use 30-minute tokens, rate limits
  3/account/hour and 10/IP/hour, CAPTCHA after 3 attempts, `APP_BASE_URL` links, `Referrer-Policy: no-referrer`,
  token removed from the address bar, TOTP on the reset form.
* Admin reset option A "send reset link" (Section 3A); "password changed" notification emails.
* Telemetry scrubbing of URLs (reset tokens appear in URLs only from Phase 2).
* Demo users get `@example.test` addresses; e2e forgot → Mailpit → reset → login, expired link.

## Next phase, Phase 1: fixes (docs/NEXT_PHASE_PROMPT.md, branch `fix/pdf-and-forms`, 19-11-2026)
| Item | Done | Notes |
|---|---|---|
| 1. Branded PDFs, no silent fallback | ✓ | WeasyPrint only; api/worker refuse to start without it; "PDF engine unavailable" (503); `/healthz` `pdf_engine`; test stub marked "TEST STUB – NOT A REAL DOCUMENT", refused in staging/prod; payment-type names, currency-aware amounts; migration 0006 (admin-edited templates untouched); render tests per document type (CI with Pango, `scripts/test-pdf-render.sh` locally). D-PDF-1…3 |
| 2. Document viewer | ✓ | Loading state, then the document, or a clear error with Try again / Download; never an empty box |
| 3. Booking fee reservation | ✓ | Searchable list of the member's reservations (number, resort, dates, status), "none" allowed. D-MD-2 |
| 4. Master data forms | ✓ | One schema-driven form for all 25 tables (no JSON), plain-language checks, names in lists, letter-template preview with fictitious data, Advanced (JSON) for admins only. D-MD-1 |
| 5. Hydration error #418 | ✓ | Suspense content streamed without the user's permissions; `ClientSuspense`. `e2e/console.spec.ts` (8 pages, non-Indian time zone). Also: password and personal-data forms use POST. D-UI-1 |
| 6. Demo data and clips | ✓ | DEMO matrix upgrade 1.5 nights per night (D-DEMO-1); clip 1 shows the cost and the restored 2027 balance; clip 2 the corrected ₹2,000 entry; caption full stop; recorder runs the API from the backend image (`--db embedded` removed). Re-recorded: main 6:12, clips 2:32 / 2:26 / 1:59, all QC passed |
| 7. egg-info | ✓ | `*.egg-info/` ignored, tracked folder removed |
| Visual references | ✓ | Made and compared only in Playwright's official Linux image (`scripts/visual.sh`, CI step); a missing reference fails; 30 Linux references (24 until the report screens were added, 03-12-2026); Windows references removed |

## Next phase, Phase 2: membership number series (docs/NEXT_PHASE_PROMPT.md, branch `feature/membership-prefixes`, 26-11-2026)
| Item | Done | Notes |
|---|---|---|
| A. Date fields DD-MM-YYYY on every PC | ✓ | 24 date inputs, the EMI month and 3 date-and-time inputs replaced; calendar popup; week start setting `ui.week_start` (migration 0007); India time on any PC (`datetime-local` used the PC's zone); Playwright spec in an en-US / New York browser (`e2e/dates.spec.ts`). D-UI-2 |
| Fixed "today" for tests | ✓ | `CRM_FIXED_TODAY=2026-11-16` for backend tests and e2e stacks, browser clock set to match; security clocks keep real time. README "Tests", D-TEST-1 |
| Client files out of git | ✓ | `docs/*.xlsx` and Office `~$*` lock files ignored |
| B. Membership number series | ✓ | Admin master table (company, optional sales venue and property, prefix, next number, active from/to, to be confirmed) with plain-language checks; member form: sales venue, home property and series (most specific pre-selected); numbers from the chosen series with the row locked; migration 0008 (no number changes; tested up and down); demo series MSMBL, MSMC8, C8MPR, C8MTHN (+ MSMK8) FICTITIOUS, to be confirmed; search with a prefix matches only that number; OPEN_QUESTIONS #1 answered in part. D-MN-1 |

## After Phase 2 (on master, 27-11-2026)
| Item | Done | Notes |
|---|---|---|
| Brand icons without the image optimiser | ✓ | Next's optimiser once hung on an icon until the web container restarted; images are served as plain files (`images.unoptimized`), brand files cacheable for a day. `e2e/login-load.spec.ts`: login page and images in under 2 s, all from `/brand` |
| Database grants for the API's role | ✓ | Migration 0009: default privileges grant every new table to `crm_app`; `tests/integration/test_db_grants.py` (upgrade path from 0001 + a table added later) runs as its own CI step. D-DB-1 |
| CLAUDE.md (standing rules) | ✓ | Committed as given; differences from the code reported, then fixed in the next branch |

## Privacy fix (branch `fix/aadhaar-and-search-privacy`, 30-11-2026)
| Item | Done | Notes |
|---|---|---|
| Aadhaar masked only | ✓ | Full-storage setting, code path, encrypted copy and config flag removed; no hash of the full number; database CHECK; Reveal refused for Aadhaar; migration 0010 clears stored ciphertext and hashes on any database (masked digits and document copy untouched; activity log entry with counts). Tests: whole-database, log and response sweep for the 12 digits; CHECK; setting gone and refused; migration on old-style rows, twice. D-PRIV-1 |
| Search and filters by POST | ✓ | Global search, members/leads/reservations/activity lists, all exports and the cancellation preview; old GET routes removed; pages read only status/flags from their address; duplicate warnings link to the record. Route test over the whole OpenAPI description. Scrubbing kept. D-PRIV-2 |
| CLAUDE.md | ✓ | ASF on saved nights, cancellation notice date (D-32), where the PDF render tests run in CI |
| Duplicate detection after the change | ✓ | `tests/integration/test_member_duplicates.py`: a new member sharing only name + DOB, only mobile, only email or only PAN with an existing member is flagged with exactly that reason and the record's id; same name with another DOB, or the same Aadhaar alone, is not a duplicate |
| Checked on the demo stack (01-12-2026) | ✓ | Migration 0010 on the Docker demo database: 1 Aadhaar hash cleared (no ciphertext stored), setting removed, one log entry, masked digits and PAN rows unchanged (fingerprints), chain intact (155 entries). Browser network log (HAR, 274 requests): name and phone searches in global search, members and leads lists and a members export; neither appears in any URL or Referer; both exports downloaded with the right rows |

## Next phase, Phase 3: record-level access (branch `feature/record-access`, 01-12-2026)
| Item | Done | Notes |
|---|---|---|
| Scope per role | ✓ | All records / Own company only / Own team / Own records only; widest of a user's roles; Own team includes members whose team manager is anyone in the chain, and leads count by salesperson or creator (02-12-2026, as agreed); every role defaults to All records (OPEN_QUESTIONS 54–56). Admin → Users & roles → "Who sees which records", with a logged reason. D-ACC-1 |
| One rule everywhere | ✓ | `app/core/scope.py`: lists, global search, dashboard, follow-ups, finance totals and dashboard, every member page and tab, records by id (payment, instalment, reservation, KYC, email, call, document), generic history, exports. "Not found" outside the scope. Route test fails on any route that touches records without it |
| Reports to and companies | ✓ | Per user (Admin → Team…); a loop is refused with a plain message; warning when an "Own company only" user has no company |
| Company on leads | ✓ | Required for new leads (pre-filled from the salesperson's or user's only company, also at save time), never cleared; older leads: salesperson, their managers and All-records users only; Admin "Leads without a company" and "Set company" on the lead |
| Activity log guard | ✓ | Activity log unscoped; `auditlog.view` and new `export.all` refused for roles that aren't All records, both ways |
| Hand-overs | ✓ | RM change applies at once (logged); `member.reassign` bulk hand-over with a reason (per-member history + summary entry) |
| Exports | ✓ | Follow the scope unless `export.all` (ADMIN, MANAGEMENT); the export log records the scope |
| Duplicate warnings | ✓ | Still checked across all records; a match outside the scope shows only kind and reasons |
| Migration 0011 | ✓ | `roles.record_scope` (CHECK), `users.reports_to_id`, `user_companies`, `leads.company_id`, the two permissions for ADMIN and MANAGEMENT; idempotent; tested on an existing database |
| Tests | ✓ | Backend matrix (7 users, 4 scopes: lists, search, 15 member tabs, records by id, dashboard, follow-ups, exports; hand-over; duplicates), admin rules, migration, route guard; vitest duplicate warning; Playwright `record-scope.spec.ts` (own project, after the others, restores the role) |

## After Phase 3 (on master, 02-12-2026)
| Item | Done | Notes |
|---|---|---|
| ID lookup hash on its own key | ✓ | `CRM_PAN_LOOKUP_KEY` (Key Vault `pan-lookup-key`; local `.env`); migration 0012 recomputes stored hashes; prod refuses the dev value or the signing key. D-PRIV-3 |
| CI, 02-12-2026 | | `feature/record-access` run 46823348625: the frontend build step failed on the runner while lint, typecheck and tests passed; the same build passes locally and only help text had changed. An empty commit re-ran CI (46824510348): all green |
| e2e stack start-up retry | ✓ | `scripts/ci-stack-up.sh`: on a failed start the e2e job prints the container status and logs, stops the stack and tries once more; a second failure fails the step with the logs (agreed 02-12-2026 after two such failures) |
| Club8's member export | ✓ | Fictitious copy of one location's layout in `samples/import/`; its questions are OPEN_QUESTIONS 57–60 |

## Phase 4a: reports (branch `feature/reports`, 02-12-2026)
Phase 4 is delivered as two branches, reports first (agreed 02-12-2026): `feature/reports`, then `feature/import`.

| Item | Done | Notes |
|---|---|---|
| Reports section | ✓ | Six reports (B1) with period presets on the financial year, company / RM / TM / currency filters, per-currency totals, member and reservation links. D-REP-1 |
| Exports | ✓ | Excel (amounts as numbers, Indian grouping for INR) and branded PDF (A4 landscape; plain header when both companies are in it); logged with filters, period, rows and scope |
| Record access | ✓ | Every report, export and the dashboard figures through the Phase 3 rule; `report.view` for ADMIN, MANAGEMENT, FINANCE (migration 0013) |
| Dashboard Performance | ✓ | Headline figures vs the previous period (▲/▼ %), Monthly / Half-yearly / Yearly; collections (stacked by payment group), new memberships, outstanding ASF by age, overdue EMIs trend; table view and report link on each. D-REP-2 |
| Indexes and query plans | ✓ | Migration 0013 (also declared on the models). `docs/REPORT_QUERY_PLANS.md` on 50,000 fictitious members (throwaway container): Pending and overdue payments 2.3 s (was 5.3 s before its totals and subtotals became one GROUPING SETS query), Collections 0.7 s |
| Tests | ✓ | `test_reports.py`: hand-computed totals for each report on a fictitious dataset, matched against the members' Finance and ASF tabs; past-period "owed then" figures; scope; permission; export log; letterhead choice. Period presets (unit). Report PDF through the real engine |
| OPEN_QUESTIONS 35–46 | ✓ | Added under "New features (added 17-11-2026)" with current defaults |
| Intermittent access-test failure | ✓ | `test_each_scope_sees_exactly_its_records` failed once in a full run. Cause: the test's random hex tag is part of the search text, and search also matches a query's digits against mobiles: a tag such as "63A25" looked for "6325" and found another test's fictitious member (mobile 9916325041) for the "All records" user. Test data, not an access leak; reproduced on purpose. Fix: a letters-only tag; every list comparison prints expected, got and the records that are not the test's own; the dashboard's 50-item pending list is checked for leaks only once it is full. 30 single runs and 5 full-suite runs passed afterwards |
| Visual references for reports | ✓ | Reports list, Outstanding ASF and the dashboard with Performance (desktop and phone), made in the official image. The report responses are added to the recording with `RECORD_FIXTURES=reports` (existing responses unchanged; `report.view` added to the recorded user); 30 references |

## Club8 rules (branch `fix/club8-rules`, 10-12-2026)
Rules Club8 confirmed on 10-12-2026, as planned and agreed. Migration 0014; no new tables.

| Item | Done | Notes |
|---|---|---|
| Booking rules | ✓ | No booking while an EMI is overdue or a default notice is open; an EMI member books only from 50% of the price paid. Settings `booking.block_if_overdue`, `booking.emi_min_paid_percent` (on by default, checked in Admin). Shown on the quote; enforced on request, reschedule, approval and confirmation. D-BOOK-1 |
| Cash | ✓ | Cash active again. Cash of ₹2,00,000 or more from one member in one payment or on one day refused (s.269ST) with a plain message; ADMIN-only override (`payment.cash_override`) with a reason, logged `CASH_LIMIT_OVERRIDE`. D-CASH-1 |
| ASF part payments | ✓ | Any amount up to the balance; GST on each part at the charge's rate, the clearing part takes the GST still owed. ASF table shows ASF + GST, paid, balance; confirmation message shows each year's balance. On cancellation the unpaid balance is withdrawn and the paid part kept as a credit for that year's ASF, applied when it is raised again (D-14 revised, D-ASF-2) |
| Both logos | ✓ | Sidebar (both stacked; both icons when collapsed and on phones), account steps, 404 and error pages; login already showed both. Receipts and letters per company. D-BRAND-2 |
| Night rules | ✓ | Per night in each night's own season, total rounded up to the half night; multipliers to 8 decimals (thirds exact). Admin → Night rules → **Import night rules (Excel)**: check, then load from a date. Club8's `Club8_Night_Exchange_Rules_v3_FINAL.xlsx` (local only, not committed) reads as 324 cells, all equal to the formula; the demo seed builds the same table. D-NIGHT-1 |
| Sales report | ✓ | `report.sales`: Sales sees the Sales performance report only. D-REP-3 |
| OPEN_QUESTIONS | ✓ | Answered 2, 8 (Supreme ⅓ and ½ still to reconfirm), 20, 24, 27, 30, 54; 13 cash answered (Aadhaar masking to confirm); new 61–64 (50% basis, s.269ST "one event or occasion", membership-year start for EMI, booking before full payment) |
| Tests | ✓ | Unit `test_club8_rules.py` (the five examples in the brief and the workbook's nine confirmed examples, thirds, per-night seasons, Excel parsing, booking gates, cash limit, ASF parts incl. a property test); integration `test_club8_rules.py` (gates and settings, cash and override, part payments and confirmation, credit on cancellation, Sales report access, night-rules import, per-night quote); frontend `asfPart.test.ts`. e2e demo and tour flows pay four EMIs ahead so the EMI member may book; the reports e2e now expects Sales to see Sales performance only |
| Visual references | ✓ | Re-made in the official image (sidebar logos, ASF table). The recorded `/asf` responses were brought to the new shape (fields added, derived from each recorded charge; nothing else in the recording changed) |
| Demo video | ✓ | Kavya's clip seed pays four EMIs ahead; the recorder's payment step pays 80,000 (caption no longer says Cash is not offered). Not re-recorded |

## Membership year from the start date (Part A, after `fix/club8-rules`)
Impact assessment given 10-12-2026; recommendation to Club8: an EMI member's year starts on the day 50% is paid (option 2, OPEN_QUESTIONS 63). Agreed: if the payment that set the start date is reversed, the start date is cleared when there is no booking yet; otherwise it is kept and flagged for staff. If Club8 has not answered when `fix/club8-rules` is merged, Phase 4b starts anyway, and the import works out and stores each member's start date and how it was set (from the full payment history, before history is combined).

## CI incidents
| Date | What happened | Fix |
|---|---|---|
| 04-12-2026 | `feature/reports` run 47276625058 (`4ac0983`): the frontend job failed in "Run npm run build"; backend, audit and Terraform passed, e2e was skipped. The commit changed only e2e files and docs; the same build passed locally and inside the visual image. The job log needs a GitHub sign-in, so the exact error was not read; the build downloads its fonts from Google (`next/font/google`), a likely transient failure point | Re-run by the next push. If it repeats, read the log and consider self-hosting the two fonts so the build needs no network |
| 02-12-2026 | `master` run 46826488067 (merge of `feature/record-access`, `732bc66`): e2e failed in "Start the full stack (docker compose)" before any test ran; backend, frontend, audit and Terraform passed. The same tree passed e2e on the branch (run 46824510348) | Second start-up failure of this kind (see 27-11-2026). Re-run by the next push (46827984346, green). The step now retries once and prints the container logs (`scripts/ci-stack-up.sh`) |
| 27-11-2026 | `master` run 45948705807: the e2e job failed in "Start the full stack (docker compose)" before any test ran; backend (including the new grants step), frontend and audit passed. A fresh stack started exactly as in CI came up healthy locally (migrations to 0009, API and web healthy, login 200) | Not reproducible: most likely a transient download or start-up failure on the runner. Re-run by the next push; watch for a repeat |
| 18-11-2026 | First CI run on `master`: the backend Tests step hung for hours in `test_password_reset_email.py` (admin option A). Only under coverage tracing (with or without greenlet support): a finished inline email task's done-callback never ran, so `dispatch.drain()` (tests only; Docker and Azure send through the worker) looped forever | Email tasks remove themselves from the set when they end (no done-callback); `drain()` skips finished tasks; regression test `tests/unit/test_email_drain.py`; `pytest-timeout` 5 min per test and `timeout-minutes` on every CI job |

## Before go-live (added 17-11-2026)
| Task | Done | Notes |
|---|---|---|
| Upgrade Node 20 → Node 22 LTS: local machines, CI (`actions/setup-node`, three jobs in `.github/workflows/ci.yml`) and the Docker images (`frontend/Dockerfile`: `node:20-alpine`, three stages) | | Node 20 reached end of life in April 2026. Then run the full checks: lint, typecheck, unit, e2e (visual baselines), Docker rebuild, demo-video recording |
| Then: Azurite 3.33.0 → current (3.37.0 on 17-11-2026), in `docker-compose.yml` and `demo-video/package.json` together | | 3.36+ needs Node 21+. Clears the 3 high `axios` findings inside Azurite (demo-video `npm audit`). Re-check whether `--skipApiVersionCheck` is still needed |
| Make the full `npm audit` blocking again in CI (`.github/workflows/ci.yml`, audit job) **as soon as a fixed picomatch version exists** | | Advisory [GHSA-fc5q-39xc-vjpf](https://github.com/advisories/GHSA-fc5q-39xc-vjpf) (picomatch ≤ 4.0.7, ReDoS, published 19-10-2026) had no fixed version on 18-11-2026. It reaches only build/lint tools (eslint, tailwind, vite, vitest); the production audit (`npm audit --omit=dev`) is clean and stays blocking. Since 18-11-2026 the full audit runs non-blocking; `audit-weekly.yml` (Mondays 09:00 IST) fails once a fix is published. Then upgrade (`npm audit fix` or an `overrides` entry) and remove `continue-on-error` |
| Then: Vite 6.4 → current and Vitest 4.1 → current (5.x on 17-11-2026), with `@vitejs/plugin-react` to match | | Vite 7+ needs Node 20.19+, Vitest 5 needs Node 22.12+; kept on Node-20-compatible patched versions for CVE-2025-66478 work (`chore/docker-stack`) |
| Super admin (OPEN_QUESTIONS 27, answered 10-12-2026) | | Set `CRM_SUPER_ADMIN_USERNAME` to Jaysheel's username in Key Vault / the container settings. Configuration only, never in code or seed |
| Two-step login compulsory for Finance and Admin (OPEN_QUESTIONS 30, answered 10-12-2026) | | Admin → Users & roles → "Two-step verification policy": ADMIN and FINANCE |
| Go-live users | | Member Services ×2, Finance ×1, Sales ×3 and the super admin, created in Admin with placeholder emails until Club8 sends the real ones. Setup only: never in code, seed or tests |
| Night rules | | Admin → Night rules → Import night rules (Excel): Club8's final table, applying from the go-live date (after the Supreme rates are reconfirmed, OPEN_QUESTIONS 8) |
