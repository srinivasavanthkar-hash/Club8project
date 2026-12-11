# User guide (by role)

Sign in with your own username. Use the **search bar** at the top for any membership number (with or without
prefix, e.g. `9030`), lead ID, name, mobile (any format, e.g. `+91 98450 12345`) or email. You only see the
menus and actions your role allows; the server enforces the same rules.

Dates are shown as DD-MM-YYYY (India time) and amounts as ₹2,55,000.00. Every change you make is recorded with
your name, the time, and the old and new values.

**Typing dates.** Every date box takes day-month-year, whatever language your PC is set to: type `05032027`,
`05-03-2027` or `5/3/2027` for 5 March 2027, or pick it from the calendar (the button at the right of the box; arrow
keys move, Enter chooses, Esc closes). Month boxes (EMI start) take `03-2027`. Times take `16:30` or `4:30 pm` and
are always India time, even on a PC set to another time zone. A date that does not exist, such as 31-02-2027, is
reported under the box and is not saved.

## Your password and two-step verification (everyone)
* **Show / hide:** every password field has an eye button to check what you typed. It hides again when you submit
  or leave the page. A "Caps Lock is on" note appears under the field when Caps Lock is on.
* **Change password:** user menu (your initials, top right) → **Change password**. Enter your current password and
  a new one twice. Use a long passphrase: a few unrelated words. The rules are shown on the screen: at least 12
  characters; not your username or name, and not "club8" or "k8"; not one of your last 5 passwords; not a password
  known from data breaches. The strength meter is a guide only. **Sign out of all other devices** is ticked by
  default; leave it ticked if you think someone else may know your password.
* **Forgot your password, or locked out?** On the sign-in page click **Forgot password?**, enter your username or
  registered email and check your inbox. The link works once, for 30 minutes; a newer request replaces older links.
  Choose a new password (and enter your 2FA code if you use 2FA). You're signed out everywhere and then sign in with
  the new password. The page always says the same thing, whether or not the account exists. Don't recognise a
  "password changed" email? Contact your administrator immediately.
* **No registered email, or no access to it?** Ask an administrator. They can email you a reset link or give you a
  **temporary password** (in person or by phone). A temporary password works for 24 hours; when you sign in with it
  (and your 2FA code, if you use 2FA), you must choose your own password before you can do anything else.
* **Two-step verification (2FA):** when it's on, sign-in asks for the 6-digit code *before* anything else, including
  the change-password screen after a temporary password. To turn it on: user menu → **Set up two-step verification**. Scan the QR code with an
  authenticator app (Microsoft Authenticator, Google Authenticator), then enter the 6-digit code. From then on each
  sign-in asks for a code. New phone or lost phone? Ask an administrator to **Reset 2FA**; you will set it up again
  at your next sign-in.
* **"Your session ended"** on the sign-in page means your password or 2FA was changed (by you on another device or
  by an administrator). Sign in again.

## Marketing (OPCs / street marketing)
1. **Leads → New lead.** Choose the **company** (the brand you are offering; it is filled in for you when you, or
   the assigned salesperson, work for only one company), then enter the prospect's name, mobile (tick "WhatsApp same
   as mobile" if it is), email, city, venue and your name as OPC. Add a first note.
2. If the system warns about a **possible duplicate**, open the matches. Only save anyway if you are sure, and
   give a reason (it is logged). A match on a record you don't have access to shows only what matched, not the
   record; ask your manager if you need to know more.
3. Move the lead through **Contacted → Presentation scheduled** (enter the date and time) **→ Attended**, or
   **Not interested**. Use **Notes** for each conversation; old notes are never overwritten.

## Sales

**Membership numbers.** On a new application, choose the company, and the sales venue and home property if they apply. The **membership number series** box then shows the prefixes that fit, with the most specific one already chosen (for example a prefix for one venue before the company-wide one); the hint shows the next number. Leave *Membership Number* blank to get that number, or type the number part only for an existing paper member (the prefix is added). If no series fits, or two fit equally, the form says so: ask an administrator. Prefixes marked "to be confirmed" are examples until Club8 confirms which location or property they belong to. Search finds a member by the number part alone (`9030`) or the full number with any prefix (`MSMBL-1001`).
* **Dashboard → Lead follow-ups** lists your leads due today and overdue.
* **Convert to member** appears on a lead once it is **Attended**. The application form opens pre-filled and
  follows the **paper form, top to bottom**:
  1. Purchaser details (both applicants, address, mobiles, email) and KYC IDs. Aadhaar: type the number (it is
     checked and only the last 4 digits are kept) and upload only a **masked** copy.
  2. Membership details: company/brand, membership number (leave blank to auto-assign), purchase date, tenure,
     first year (last year is calculated), category, season, unit type, nights per year. The current ASF is shown
     for information.
  3. Payment details: price, admin fees, down payment and how it was paid (reference and card **last 4 digits
     only**), balance mode and EMI details.
  4. Joining offer lines (bonus nights are credited automatically on approval).
  5. Relationship manager, team manager, signatures and comments.
* After saving, upload the **signed agreement** under *Correspondence & Documents*. The member stays
  **Pending approval** until a manager approves.

## Management
* **Approve** members from *Profile*. The approval panel lists anything missing (down payment, signed agreement,
  KYC, mandatory fields).
* **Activity log**: filter by user, date, action, entity or member. **Verify integrity** checks the tamper-proof
  hash chain. Export to Excel. Every member's *History* tab shows that member's trail.
* **Exports**: leads, members, payments, reservations, entitlement balances and the activity log, with filters.
  Exports are logged.
* **Terminate** a membership only after an unpaid default notice has expired (*Finance* tab).
* **Admin → Users & roles**: create users, assign roles, tick permissions per role.
  * **Roles** are ticked from the list of existing roles (**Edit roles…** on a user, or in **New user**). Changing a
    user's roles needs a reason, which goes in the activity log.
  * **Two-step verification policy:** tick the roles that must use 2FA and give a reason. People in those roles who
    don't have 2FA yet must set it up at their next sign-in. Off by default (Administrator, Management and Finance
    are marked "Recommended").
  * **New user:** enter username, name and roles. You never type a password: the system creates a temporary one and
    shows it **once** (Show and Copy buttons). Pass it on in person or by phone, never by WhatsApp, SMS or email.
  * **Reset password…** (permission `user.reset_password`, ADMIN only): choose **Email a reset link** (default when
    the user has a registered email; the link goes to that address) or **Give a temporary password** (shown once;
    the user must choose a new password at sign-in). Give a reason. Either way the user is signed out on every device
    and gets a notice by email if they have an address. 2FA is not changed. You cannot reset your own password here
    (use Change password or Forgot password).
  * **Resetting another administrator** creates a request that a **different** administrator must approve within
    24 hours (Admin → "Administrator resets waiting for approval" → Approve, with a reason). The approver receives the
    temporary password. If no second administrator exists, only the designated super-admin can reset directly.
  * **Reset 2FA…** (permission `user.reset_2fa`): for a lost authenticator phone. The user is signed out everywhere
    and must set up 2FA again at next sign-in. The password is not changed.
  * The **Sign-in** column shows 2FA status, "Must change password" and "Locked". Every action is in the activity
    log with your reason.
  * **Team…** on a user: **Reports to** (their manager) and the **companies** they work for. A loop is refused
    ("X already reports to Y…"). The companies are used by "Own company only" and to fill in the company of their new
    leads. Give a reason; it is logged.
  * **Who sees which records** (one setting per role): **All records**; **Own company only** (members and leads of
    the user's companies); **Own team** (their own records and those of everyone who reports to them, directly or
    not, including members whose team manager is any of them); **Own records only** (members they manage as
    relationship manager, and leads where they are the salesperson or which they entered). Someone with several roles gets the widest. Anything outside it is
    reported as "not found" everywhere: lists, search, the dashboard, a member's tabs, exports and direct links. Every
    role is on **All records** until Club8 decides (open questions 54–56). `auditlog.view` and `export.all` reach
    every record, so they are kept for "All records" roles: Admin refuses them for a narrower role, and refuses to
    narrow a role that has them.
* **Admin → Hand-overs & lead companies**:
  * **Reassign members** (permission `member.reassign`, Administrator and Management): choose the old and the new
    relationship manager, untick any member who should stay, give a reason and press **Hand over**. The new manager
    sees the members at once and the old one no longer does (if their role is narrower than "All records"); each
    member's History tab shows the change with the reason. A single member's relationship manager can also be
    changed on its Profile.
  * **Leads without a company**: leads saved before a company was required. Until they get one, only their
    salesperson, that person's managers and "All records" users see them. Choose the company and press **Set** (or
    use **Set company** on the lead itself).
* **Exports** follow the same record access, except for users with `export.all` (Administrator and Management).
* **Admin → Master data & rates**: every table (companies, ASF and tax rates, the night-deduction matrix,
  cancellation tiers, the season calendar, properties, letter templates …) has its own form. Pick related records by
  **name** from a searchable list (never type an ID), choose dates with the date picker and tick yes/no boxes; the
  form explains any problem next to the field ("The last day must be on or after the first day."). Lists show names,
  dates as DD-MM-YYYY and amounts in ₹. **Edit** changes a row; **Disable** hides it from new choices while keeping
  it on old records.
* **Admin → Master data & rates → Membership number series**: one row per prefix, for a company and, if needed, only
  one sales venue, one property or both, with the next number and the dates it is in use. To change a prefix, end the
  old series (Active to) and add a new one; the prefix and company cannot be edited once the series exists, and the
  next number cannot go back below a number already issued. **Business-rule settings → ui.week_start** sets whether
  calendars start on Monday or Sunday.
  * Rates are **effective-dated**: add a new row from a later date; the previous row is closed automatically and
    the current row is highlighted. ASF amounts cannot be edited (add a new rate). ASF increases above 5% need an
    override reason and the special permission.
  * **Night rules** hold how many entitlement nights one night booked uses, for every combination of what the member
    bought and what they book (category × season × room type: 18 × 18 cells for Club8). To load Club8's table, use
    **Import night rules (Excel)** at the top of the table: choose the workbook (the "Full table (per night)" sheet:
    what was bought down the side, what is booked across the top, e.g. "Classic Blue Studio"), set **Applies from**,
    press **Check file**, read the result (how many cells change; every problem with its cell, e.g. "Cell F5: empty"),
    then **Load**. Nothing is loaded while any cell has a problem; the rules in force the day before are closed.
    Cells may be numbers or fractions such as 1/3. Single rows can still be added by hand: "Any" matches every value
    and the most specific row wins.
  * **Letter templates**: edit the wording in the large text box and press **Preview with sample data** to see the
    letter with its letterhead, filled with fictitious sample details. The logo, company name and address are added
    automatically.
  * Administrators also see **Advanced (JSON)** at the bottom of a form, folded away: a fallback for unusual cases.

## Finance
* *Member → Finance*: totals per payment type and currency (GST shown separately), the ASF status per membership
  year, the EMI schedule and the payment ledger.
* **Generate EMI schedule** uses the application's EMI details. If EMI × count ≠ balance, the last instalment is
  adjusted and a warning is shown. Editing an instalment requires a reason.
* **Record payment**: choose the type and method, enter the reference, and a PDF receipt is
  produced (with the brand's logo, the payment type by name, e.g. "Down payment", and ₹ amounts). EMI payments are
  applied to the oldest instalments first; any overpayment is kept as credit. For a **booking fee**, upgrade charge
  or additional nights, choose the stay from the **Reservation** list (type its number, resort or month to search).
* **Opening a document** (receipt, notice, voucher) shows "Opening…" until it appears. If it takes too long, use
  **Download**; if it cannot be produced, the message says why (e.g. "PDF engine unavailable": tell your
  administrator). The CRM never issues a plain-text receipt.
* **Cash** is accepted, except that **cash of ₹2,00,000 or more from one member in one payment, or in total on one
  day, is refused** (Income Tax Act section 269ST): the screen says so and the payment is not saved. Use a bank method
  instead. Only an **administrator** can accept such a payment, by giving a reason; the override and the reason go
  into the activity log.
* **Pay ASF** appears on each year whose ASF is raised and not yet fully paid. The ASF table shows, per year, the
  **ASF + GST**, the amount **paid** and the **balance**. The ASF can be paid **in parts**: the amount is filled in
  with the base still owed; enter less for a part payment (GST at the charge's rate is added and shown before you
  save). The part that clears the balance takes exactly the GST still owed, so the parts always add up to the charge.
  A booking is confirmed only once that year's ASF, with GST, is fully paid.
* If a booking is cancelled or declined and no other booking uses that year, the **unpaid balance** of its ASF is
  withdrawn. Money already paid is **never refunded**: it is kept as a **credit** for that year's ASF (shown in the
  ASF table as "Credit … kept for this year's ASF") and counts towards the ASF if the member books in that year again.
* **Correct**: never edit a payment. Use *Correct* to post a reversal or a signed adjustment with a reason.
* **Issue default notice** (members with overdue EMIs): a PDF notice with a 14-day deadline is generated and filed.
  If the overdue amount is paid in time, the member returns to Active automatically.
* **Finance dashboard**: overdue EMIs, reservations waiting on ASF, and members in default with days remaining,
  filterable by company and managers.

## Reports (Administrator, Management, Finance; Sales: Sales performance only)
* **Reports** in the left menu lists six reports: *Outstanding ASF*, *Pending and overdue payments*, *Collections*,
  *Sales performance*, *Nights and reservations*, *Default notices and terminations*. Each shows only the records your
  role lets you see. **Sales** staff see the *Sales performance* report only (permission `report.sales`), with all
  sales, and not the dashboard's Performance area.
* Choose a **Period** (this month, last month, this quarter, this half-year (April–September or October–March), this
  financial year (April–March), last financial year, or *Custom* with two dates), and optionally a company,
  relationship manager, team manager or currency, then **Show report**.
* Amounts are always shown in their own currency; each table ends with **one total per currency** (₹ and $ are never
  added together). Long lists show the first 500 rows on screen; the totals still cover everything.
* Member and reservation numbers open the record.
* **Export to Excel** (every row, amounts as numbers) or **Export to PDF** (A4 landscape, with the company's letterhead
  when the report is for one company). Every export is recorded in the activity log.
* What the figures mean: *Outstanding ASF* is ASF raised in the period and still unpaid, aged from the date it was
  raised. *Pending and overdue* shows EMIs due in the period and everything overdue at the end of it, with what was
  owed on that date. *Collections* counts payments by payment date, corrections included. *Sales* counts memberships
  by purchase date; the consultant is the salesperson of the lead the member came from.
* **Dashboard → Performance** (same people): collections, new memberships, outstanding ASF and overdue EMIs for this
  month, half-year or financial year (**Monthly / Half-yearly / Yearly**), with ▲/▼ and the change against the
  previous period. Four charts show the months; hover a bar or point for the figures, use **Show as table** for the
  numbers, and **Open report** for the matching report with the same dates.

## Reservations
* *Member → Reservations → New reservation*: choose destination, property, unit, dates and guests. Before you
  submit, the screen shows **how many entitlement nights will be used and from which years** (saved, current,
  borrowed), any paid additional nights, and the **ASF payable**. Warnings (booking window, occupancy, gift/rent
  rules) explain what is needed.
* **Nights used** follow Club8's night rules: for each night, *category rate × room-type rate + season extra*, using
  that night's own season, so a stay across White and Red nights is priced night by night. The stay's total is
  rounded up to the half night. The screen shows the working, e.g. "4 night(s): 2 x WHITE 1.5 + 2 x RED 2 = 7.0".
* **A member cannot book** while an EMI is overdue or a default notice is open, and a member paying **by EMI cannot
  book until at least 50% of the price** (price + admin fees) is paid. The screen says why, e.g. "Booking blocked:
  the member is on EMI and has paid 42% of the price (₹1,26,000.00 of ₹3,00,000.00); 50% is needed before booking
  (₹24,000.00 more)." The same checks apply when a booking is approved and confirmed. Both rules are settings
  (Admin → Business-rule settings: `booking.block_if_overdue`, `booking.emi_min_paid_percent`), on by default.
* On the reservation page: **Approve** (deducts nights), then **Confirm** with the property's confirmation number.
  Confirmation is blocked until the ASF (with GST) for the years used is fully paid; the message shows each year's
  balance.
* **Reschedule** keeps the original dates in the history; the nights are adjusted, never deducted twice. A third
  reschedule needs a manager.
* **Decline / Cancel** need a reason. Cancelling a confirmed booking needs the member's written request (link
  their email or uploaded letter). Nights are credited back by notice period: more than 30 days 100%, 15–30 days
  50%, under 15 days none.
* **Generate voucher** for confirmed bookings.

## Member services
* *Correspondence & Documents*: add emails (or import `.eml`/`.msg` files; replies are threaded automatically),
  log calls with outcome and next action, upload PDF/JPEG/PNG documents and preview them. Deleting a document
  needs a reason.
* The **timeline** shows everything about the member in date order; filter by type.
