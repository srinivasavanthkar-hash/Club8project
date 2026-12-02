# FICTITIOUS_C8MTHN_members_sample.xlsx

**Every person, phone number, email, address, Aadhaar and PAN in this file is made up.** Aadhaar values start with 0, which no real Aadhaar number does; phones are +91 90000…; emails use example.com/example.in.

It copies the layout and the quirks of a real Club8 member export (one location, prefix C8MTHN), so the import can be designed and tested against something realistic:

- One sheet, named `C8MTHN Members ` (trailing space); headers exactly as in Club8's file, including `Payment Update ` with a trailing space.
- 63 members in rows 2–64, a blank row 65, and a **totals row 66** (SUM formulas, no membership number). The importer must skip it.
- `Date` mostly real dates (format mm-dd-yy), but one typed as text: `17/05/024`.
- `Tenure` as text: `01 Years `, `10 Years `, `03 Years`, once just `1`.
- `First Year` / `Last Year` stored as text. Last Year is usually first year + tenure, but many 1- and 3-year memberships end 1–2 years later (unexplained in Club8's data; flag, don't "fix").
- Names with titles and stray spaces: `Mr.Name Surname `, `Mrs.Name  Name  Surname`.
- `Mobile`: two numbers joined by `/` in 55 rows.
- `KYC`: full 12-digit Aadhaar in 46 rows (must be masked on import), plus free text in 2 rows; blank otherwise.
- `Pan No` in 12 rows, one of them `PAN applied`.
- `Admin Fees` 0; `Discount Offered` in 5 rows.
- `Total EMI Received` = `=SUM(AF:CC)` of the monthly columns; `Balance` = `=R-SUM(S+T+U)`.
- `DP MODE` with spelling variants and trailing spaces: `Razor Pay `, `POS Machine `, `POC Machin `, `Cash `, `UPI `, `GPAY `.
- `Payment Update ` statuses: Fully Paid, Defaulter, several cancelled/refunded wordings, Paying EMI.
- `Balance Method`: free-text follow-up notes in 26 rows.
- `No of EMI` / `EMI Amount` / `EMI Date` filled in only 4 rows; one EMI Date is text (`10th of every month`).
- `REP` (9 people), `MANAGER` (2, one blank), `Tele Rep` empty.
- Monthly payment columns from column AF: header cells are real dates (Jan 2023 – Feb 2027, format mmm-yy), 23 amounts in total.
- Not in the file (as in Club8's): unit type, ASF payments, reservations / nights used, receipt numbers, per-payment method.
