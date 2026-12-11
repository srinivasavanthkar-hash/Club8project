# Data model

64 tables. Conventions: UUID primary keys plus human-readable numbers (`L-2026-000123`, `MSMC8-9030`,
`R-2026-000001`, `RC8-2026-000001`); money `numeric(14,2)` with an ISO-4217 `currency`; nights `numeric(5,1)`;
timestamps `timestamptz` (UTC); a `version` column on editable records for optimistic locking; soft delete
(`deleted_at/by/reason`); `created_by/updated_by`. Unique constraints cover membership number, receipt number,
lead number and reservation number. Check constraints cover totals, balances, years, card last-4 and statuses.
Every search column is indexed (trigram GIN when `pg_trgm` is available).

```mermaid
erDiagram
  companies ||--o{ members : brand
  companies ||--o{ membership_number_series : "prefixes"
  membership_number_series ||--o{ members : "number from"
  venues |o--o{ membership_number_series : "only for a venue"
  properties |o--o{ membership_number_series : "only for a property"
  properties |o--o{ members : "home property"
  products ||--o{ product_custom_fields : defines
  leads |o--o| members : "source_lead_id / member_id"
  leads ||--o{ lead_notes : has
  leads ||--o{ lead_status_history : has
  members ||--|{ member_applicants : "1..2"
  member_applicants ||--o{ applicant_kyc : "encrypted / masked IDs"
  members ||--o{ joining_offers : has
  members ||--o{ member_status_history : has
  members ||--o| payment_schedules : "active EMI schedule"
  payment_schedules ||--|{ schedule_instalments : has
  members ||--o{ payments : "ledger (incl. reversals)"
  payments ||--o{ payment_allocations : allocates
  schedule_instalments ||--o{ payment_allocations : receives
  members ||--o{ asf_charges : "one per membership year"
  asf_charges ||--o{ reservation_asf_links : gates
  members ||--o{ default_notices : has
  members ||--o{ entitlement_years : "bucket header"
  members ||--o{ entitlement_ledger : "append-only movements"
  members ||--o{ reservations : books
  reservations ||--o| reservation_deductions : "one active"
  reservations ||--o{ reservation_status_history : has
  reservations ||--o{ reservation_date_versions : "never overwritten"
  reservations ||--o{ reservation_asf_links : needs
  members ||--o{ email_threads : has
  email_threads ||--o{ emails : groups
  emails ||--o{ email_recipients : has
  members ||--o{ calls : has
  members ||--o{ documents : owns
  documents ||--o{ document_links : "member/applicant/payment/reservation/email/call"
  users }o--o{ roles : user_roles
  users }o--o{ companies : "user_companies (works for)"
  users |o--o{ users : "reports_to_id"
  companies |o--o{ leads : "brand pitched"
  roles }o--o{ permissions : role_permissions
  activity_log }o--|| users : "who"
  record_versions }o--|| users : "who"
```

## Groups
| Group | Tables |
|---|---|
| Users and access | `users` (`reports_to_id`: "Reports to"), `roles` (`record_scope`: ALL / COMPANY / TEAM / OWN, CHECK `record_scope`; D-ACC-1), `permissions`, `user_roles`, `role_permissions`, `user_companies` (the companies a user works for), `refresh_tokens` |
| Companies and catalogue | `companies`, `membership_number_series` (prefix + counter per company, optionally per sales venue and/or property; D-MN-1), `products`, `product_custom_fields`, `joining_offer_types` |
| Leads | `leads` (`company_id`: required for new leads by the API; older leads may have none, D-ACC-1), `lead_notes`, `lead_status_history` |
| Members | `members` (incl. `custom_fields` JSONB; `number_series_id`, optional `venue_id` and `home_property_id`), `member_applicants`, `applicant_kyc` (Aadhaar rows: `masked` and `document_id` only; CHECK `aadhaar_masked_only` refuses `value_encrypted` or `lookup_hash` on them, D-PRIV-1), `joining_offers`, `member_status_history` |
| Finance | `payment_schedules`, `schedule_instalments`, `payments`, `payment_allocations`, `receipts`, `asf_charges`, `reservation_asf_links`, `default_notices` |
| Reservations and entitlement | `reservations`, `reservation_status_history`, `reservation_date_versions`, `entitlement_years`, `entitlement_ledger`, `reservation_deductions` |
| Correspondence | `email_threads`, `emails`, `email_recipients`, `calls`, `documents`, `document_links`, `letter_templates` |
| Audit | `activity_log` (hash-chained, append-only), `record_versions` (append-only) |
| Master data | `resort_categories`, `seasons`, `season_calendar`, `unit_types`, `asf_rates`, `tax_rates`, `deduction_matrix`, `cancellation_tiers`, `payment_types`, `payment_methods`, `currencies`, `document_types`, `destinations`, `properties`, `reasons`, `venues`, `lead_sources`, `holiday_calendar`, `status_definitions`, `system_settings`, `saved_searches`, `number_sequences` |

## Indexes for reports (migration 0013, D-REP-1)
`asf_charges (raised_on) WHERE status='RAISED'`, `schedule_instalments (due_date) WHERE amount_paid < amount_due`, `members (purchase_date)`, `members (company_id)`, `leads (entry_date)`, `entitlement_ledger (created_at)`, `default_notices (issued_on)`, `member_status_history (to_status, changed_at)`, `reservation_status_history (to_status, changed_at)`. Reports add no tables: they read the tables above.

## Club8 rules (migration 0014, D-NIGHT-1, D-CASH-1, D-ASF-2)
* `deduction_matrix.multiplier` is `numeric(12,8)` (was `numeric(6,3)`): nights used per night booked, one row per bought × booked combination of category, season and room type (18 × 18 for Club8), loaded from Excel in Admin.
* `asf_charges`: a part-paid charge stays `RAISED` with `0 < amount_paid < total_amount` (shown as PART_PAID). A `WITHDRAWN` charge with `amount_paid > 0` holds that amount as a credit for the year's ASF; raising the charge again keeps it as paid.
* `payment_methods` CASH is active again; permissions `payment.cash_override` (ADMIN) and `report.sales` (SALES); settings `booking.block_if_overdue`, `booking.emi_min_paid_percent`, `finance.cash_limit_inr`. No new tables.

## Key invariants (enforced in the database)
* `members.total_price = purchase_price + admin_fees`; `balance = total_price − down_payment_amount`.
* `payments.total_amount = base_amount + gst_amount`; `card_last4 ~ '^[0-9]{4}$'`; a NORMAL entry is positive.
* `asf_charges (member_id, membership_year)` is unique.
* `reservation_deductions (reservation_id) WHERE state IN ('HELD','DEDUCTED')` is unique (one active deduction).
* `entitlement_ledger.idempotency_key` is unique; `delta <> 0`.
* `payment_schedules (member_id) WHERE is_active` is unique; `default_notices (member_id) WHERE status='OPEN'` is unique.
* `activity_log`, `record_versions`, `entitlement_ledger`: UPDATE, DELETE and TRUNCATE are rejected by trigger.
