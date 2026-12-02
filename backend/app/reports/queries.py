"""The six reports and the dashboard's Performance figures, as SQL aggregates (docs/DECISIONS.md D-REP-1).

Every query is limited to the viewer's records through the record-access rule (`member_filter` / `lead_filter`,
D-ACC-1). Totals are GROUP BY queries in the database, one row per currency; Python never adds up rows. Detail rows
are cut to `limit` on screen (exports pass a much larger limit).

Figures match the member screens:

* Outstanding ASF = total - paid of charges still RAISED (the member's ASF tab).
* An instalment's balance = due - paid on the active schedule (the member's Finance tab); "paid as of" a past date
  leaves out allocations from payments dated after it, so a report for an earlier end date shows what was owed then.
* Collections = payments by payment date, corrections included (a reversal is a negative row), as on the Finance tab.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Date,
    Numeric,
    and_,
    case,
    cast,
    distinct,
    func,
    literal,
    literal_column,
    or_,
    select,
    tuple_,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.admin.models import Company, PaymentMethod, PaymentType, Property, ResortCategory, UnitType
from app.auth.models import User
from app.core.money import ZERO, money, nights
from app.core.scope import Scope, lead_filter, member_filter
from app.core.timeutil import IST
from app.entitlement.models import EntitlementLedger
from app.finance.models import (
    AsfCharge,
    DefaultNotice,
    Payment,
    PaymentAllocation,
    PaymentSchedule,
    ReservationAsfLink,
    ScheduleInstalment,
)
from app.leads.models import Lead
from app.members.models import Member, MemberApplicant, MemberStatusHistory
from app.reports import periods
from app.reports.model import Col, ColKind, Report, Section
from app.reservations.models import Reservation, ReservationStatusHistory

SCREEN_LIMIT = 500
EXPORT_LIMIT = 200_000
D = periods.DASH
AGEING = ((f"0{D}30 days", 0, 30), (f"31{D}60 days", 31, 60), (f"61{D}90 days", 61, 90), ("90+ days", 91, None))
OPEN_RESERVATION = ("REQUESTED", "APPROVED", "RESCHEDULED")
UPCOMING_RESERVATION = ("REQUESTED", "APPROVED", "CONFIRMED", "RESCHEDULED")
# The dashboard's collections chart groups payment types into five series (the brief's down payment, EMI, ASF,
# booking charges, other), so a stacked bar never needs more colours than it can tell apart.
PAYMENT_GROUPS = {
    "DOWN_PAYMENT": "Down payment",
    "MEMBERSHIP_EMI": "EMI",
    "ASF": "ASF",
    "BOOKING_FEE": "Booking charges",
    "UPGRADE_CHARGE": "Booking charges",
    "ADDITIONAL_NIGHTS": "Booking charges",
}
OTHER_GROUP = "Other"
CHART_GROUPS = ["Down payment", "EMI", "ASF", "Booking charges", OTHER_GROUP]
NOTICE_OUTCOME = {"OPEN": "Open (deadline running)", "CURED": "Paid within the deadline", "TERMINATED": "Terminated"}


@dataclass(frozen=True)
class Filters:
    period: periods.Period
    today: date
    scope: Scope
    company_id: uuid.UUID | None = None
    rm_id: uuid.UUID | None = None
    tm_id: uuid.UUID | None = None
    currency: str | None = None
    limit: int = SCREEN_LIMIT

    @property
    def start(self) -> date:
        return self.period.start

    @property
    def end(self) -> date:
        return self.period.end

    @property
    def as_of(self) -> date:
        """End of the range, or today when the range runs into the future."""
        return min(self.period.end, self.today)


def _instant(d: date) -> datetime:
    """Midnight at the start of d in India, as an aware datetime (for timestamptz comparisons that use indexes)."""
    return datetime.combine(d, time(0), IST)


def _in_day_range(col: Any, start: date, end: date) -> Any:
    return and_(col >= _instant(start), col < _instant(end + timedelta(days=1)))


def _ist_date(col: Any) -> Any:
    return cast(func.timezone("Asia/Kolkata", col), Date)


def member_conditions(f: Filters, currency_col: Any = None) -> list[Any]:
    """Record access plus the report's company / RM / TM / currency filters, on Member."""
    c: list[Any] = [Member.deleted_at.is_(None), member_filter(f.scope)]
    if f.company_id:
        c.append(Member.company_id == f.company_id)
    if f.rm_id:
        c.append(Member.relationship_manager_id == f.rm_id)
    if f.tm_id:
        c.append(Member.team_manager_id == f.tm_id)
    if f.currency:
        c.append((currency_col if currency_col is not None else Member.currency) == f.currency)
    return c


def _a1() -> Any:
    return aliased(MemberApplicant, name="a1")


def _with_a1(q: Any, a1: Any) -> Any:
    return q.outerjoin(a1, and_(a1.member_id == Member.id, a1.position == 1))


def _rows(result: Any) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in result]


async def _count(session: AsyncSession, q: Any) -> int:
    return int((await session.execute(select(func.count()).select_from(q.order_by(None).subquery()))).scalar_one())


def _money_totals(
    rows: list[dict[str, Any]], label_key: str, keys: list[str], label: str = "Total"
) -> list[dict[str, Any]]:
    """Turns GROUP BY currency rows into total rows labelled per currency."""
    out = []
    for r in rows:
        row = {label_key: f"{label} ({r['currency']})", "currency": r["currency"]}
        for k in keys:
            v = r.get(k)
            row[k] = money(v) if isinstance(v, Decimal) else v
        out.append(row)
    return out


async def _filter_labels(session: AsyncSession, f: Filters) -> list[str]:
    out = []
    if f.company_id:
        c = await session.get(Company, f.company_id)
        out.append(f"Company: {c.name if c else '(unknown)'}")
    for label, uid in (("Relationship manager", f.rm_id), ("Team manager", f.tm_id)):
        if uid:
            u = await session.get(User, uid)
            out.append(f"{label}: {u.full_name if u else '(unknown)'}")
    if f.currency:
        out.append(f"Currency: {f.currency}")
    if not f.scope.all:
        out.append(
            {
                "COMPANY": "Records: own company only",
                "TEAM": "Records: own team",
                "OWN": "Records: own records only",
            }[f.scope.kind]
        )
    return out


async def _report(
    session: AsyncSession, f: Filters, code: str, title: str, sections: list[Section], notes: list[str]
) -> Report:
    return Report(
        code=code,
        title=title,
        period_label=f.period.label,
        date_from=f.start,
        date_to=f.end,
        as_of=f.as_of,
        filters=await _filter_labels(session, f),
        sections=sections,
        notes=notes,
    )


# ================================================================== 1. Outstanding ASF
def _asf_age(f: Filters) -> Any:
    return literal(f.today, Date) - AsfCharge.raised_on


def _bucket(age: Any) -> Any:
    return case(
        *[(age <= hi, label) for label, _lo, hi in AGEING if hi is not None],
        else_=AGEING[-1][0],
    )


async def outstanding_asf(session: AsyncSession, f: Filters) -> Report:
    a1 = _a1()
    outstanding = AsfCharge.total_amount - AsfCharge.amount_paid
    base = (
        select(AsfCharge.id)
        .join(Member, Member.id == AsfCharge.member_id)
        .where(
            AsfCharge.status == "RAISED",
            outstanding > 0,
            AsfCharge.raised_on.between(f.start, f.end),
            *member_conditions(f, AsfCharge.currency),
        )
    )
    blocking = (
        select(
            func.string_agg(
                Reservation.reservation_number,
                aggregate_order_by(literal_column("', '"), Reservation.reservation_number),
            )
        )
        .join(ReservationAsfLink, ReservationAsfLink.reservation_id == Reservation.id)
        .where(
            ReservationAsfLink.asf_charge_id == AsfCharge.id,
            Reservation.status.in_(OPEN_RESERVATION),
            Reservation.deleted_at.is_(None),
        )
        .scalar_subquery()
    )
    age = _asf_age(f)
    detail = _with_a1(
        select(
            Member.id.label("member_id"),
            Member.membership_number,
            a1.full_name.label("member_name"),
            Company.name.label("company"),
            AsfCharge.membership_year,
            UnitType.name.label("unit_type"),
            AsfCharge.raised_on,
            AsfCharge.total_amount.label("amount"),
            AsfCharge.amount_paid.label("paid"),
            outstanding.label("outstanding"),
            AsfCharge.currency,
            age.label("days"),
            _bucket(age).label("ageing"),
            blocking.label("blocking"),
        )
        .select_from(AsfCharge)
        .join(Member, Member.id == AsfCharge.member_id)
        .join(Company, Company.id == Member.company_id)
        .join(UnitType, UnitType.id == Member.unit_type_id),
        a1,
    ).where(AsfCharge.id.in_(base))
    rows = _rows(await session.execute(detail.order_by(AsfCharge.raised_on, Member.membership_number).limit(f.limit)))
    total_rows = await _count(session, base)
    totals = _rows(
        await session.execute(
            select(
                AsfCharge.currency,
                func.count().label("count"),
                func.sum(AsfCharge.total_amount).label("amount"),
                func.sum(AsfCharge.amount_paid).label("paid"),
                func.sum(outstanding).label("outstanding"),
            )
            .where(AsfCharge.id.in_(base))
            .group_by(AsfCharge.currency)
            .order_by(AsfCharge.currency)
        )
    )
    buckets = _rows(
        await session.execute(
            select(
                _bucket(age).label("ageing"),
                AsfCharge.currency,
                func.count().label("count"),
                func.sum(outstanding).label("outstanding"),
            )
            .where(AsfCharge.id.in_(base))
            .group_by(literal_column("ageing"), AsfCharge.currency)  # by output name: the CASE has parameters
        )
    )
    order = {label: i for i, (label, _lo, _hi) in enumerate(AGEING)}
    buckets.sort(key=lambda r: (r["currency"], order[r["ageing"]]))
    blocked = (
        await session.execute(
            select(func.count(distinct(ReservationAsfLink.reservation_id)))
            .join(Reservation, Reservation.id == ReservationAsfLink.reservation_id)
            .where(
                ReservationAsfLink.asf_charge_id.in_(base),
                Reservation.status.in_(OPEN_RESERVATION),
                Reservation.deleted_at.is_(None),
            )
        )
    ).scalar_one()
    sections = [
        Section(
            "ageing",
            "By age",
            [Col("ageing", "Age"), Col("count", "Charges", "int"), Col("outstanding", "Outstanding", "money")],
            buckets,
            _money_totals(totals, "ageing", ["count", "outstanding"]),
        ),
        Section(
            "charges",
            "Unpaid ASF charges",
            [
                Col("membership_number", "Member", "ref"),
                Col("member_name", "Name"),
                Col("company", "Company"),
                Col("membership_year", "Year"),  # text: a year is never shown with digit grouping
                Col("unit_type", "Unit type"),
                Col("raised_on", "Raised on", "date"),
                Col("amount", "ASF + GST", "money"),
                Col("paid", "Paid", "money"),
                Col("outstanding", "Outstanding", "money"),
                Col("days", "Days", "int"),
                Col("ageing", "Age"),
                Col("blocking", "Blocking reservations"),
            ],
            rows,
            _money_totals(totals, "membership_number", ["amount", "paid", "outstanding"]),
            total_rows=total_rows,
            link="member",
        ),
    ]
    notes = [
        "ASF raised in the period and not yet paid, as on the members' ASF tabs. Age is counted from the date raised "
        "to today.",
        f"{blocked} reservation(s) are waiting for these charges before they can be confirmed.",
    ]
    return await _report(session, f, "outstanding-asf", "Outstanding ASF", sections, notes)


# ================================================================== 2. Pending and overdue payments
def _paid_after(as_of: date) -> Any:
    """Per instalment: money allocated from payments dated after `as_of` (subtracted to get "paid as of")."""
    return (
        select(PaymentAllocation.instalment_id, func.sum(PaymentAllocation.amount).label("after"))
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(Payment.payment_date > as_of, Payment.deleted_at.is_(None))
        .group_by(PaymentAllocation.instalment_id)
        .subquery()
    )


def _instalment_balance(as_of: date) -> tuple[Any, Any, Any]:
    """(subquery, paid-as-of expression, balance expression) for instalments on active schedules."""
    after = _paid_after(as_of)
    paid = ScheduleInstalment.amount_paid - func.coalesce(after.c.after, 0)
    return after, paid, ScheduleInstalment.amount_due - paid


def _may_owe(as_of: date, due_by: date) -> Any:
    """Only two kinds of instalment can have a balance on `as_of`: one not fully paid today (the partial index
    ix_instalments_unpaid_due), or one with money from a payment dated after `as_of`. Restricting to them keeps the
    report from reading every paid instalment, which grows with the years of history (scripts/load/report_plans.py)."""
    unpaid = select(ScheduleInstalment.id).where(
        ScheduleInstalment.amount_paid < ScheduleInstalment.amount_due, ScheduleInstalment.due_date <= due_by
    )
    paid_later = (
        select(PaymentAllocation.instalment_id)
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(Payment.payment_date > as_of, Payment.deleted_at.is_(None))
    )
    return ScheduleInstalment.id.in_(unpaid.union(paid_later))


async def pending_payments(session: AsyncSession, f: Filters) -> Report:
    as_of = f.as_of
    after, paid, balance = _instalment_balance(as_of)
    overdue = ScheduleInstalment.due_date < as_of
    rm, tm, a1 = aliased(User, name="rm"), aliased(User, name="tm"), _a1()

    def base(*cols: Any) -> Any:
        return (
            select(*cols)
            .select_from(ScheduleInstalment)
            .join(PaymentSchedule, PaymentSchedule.id == ScheduleInstalment.schedule_id)
            .join(Member, Member.id == ScheduleInstalment.member_id)
            .outerjoin(after, after.c.instalment_id == ScheduleInstalment.id)
            .where(
                PaymentSchedule.is_active.is_(True),
                _may_owe(as_of, f.end),
                balance > 0,
                or_(ScheduleInstalment.due_date.between(f.start, f.end), overdue),
                ScheduleInstalment.due_date <= f.end,
                *member_conditions(f),
            )
        )

    detail = _with_a1(
        base(
            Member.id.label("member_id"),
            Member.membership_number,
            a1.full_name.label("member_name"),
            rm.full_name.label("rm"),
            tm.full_name.label("tm"),
            ScheduleInstalment.number.label("instalment"),
            ScheduleInstalment.due_date,
            ScheduleInstalment.amount_due.label("due"),
            paid.label("paid"),
            balance.label("balance"),
            Member.currency,
            case((overdue, "Overdue"), else_="Due").label("state"),
            case((overdue, literal(as_of, Date) - ScheduleInstalment.due_date), else_=None).label("days_overdue"),
        )
        .outerjoin(rm, rm.id == Member.relationship_manager_id)
        .outerjoin(tm, tm.id == Member.team_manager_id),
        a1,
    )
    rows = _rows(
        await session.execute(detail.order_by(ScheduleInstalment.due_date, Member.membership_number).limit(f.limit))
    )
    # Totals, the RM subtotals and the TM subtotals in one pass (GROUPING SETS): the instalments are read once for all
    # three instead of three times (scripts/load/report_plans.py). grouping(x) = 1 marks the sets x is not part of.
    sums = [
        func.count().label("count"),
        func.sum(ScheduleInstalment.amount_due).label("due"),
        func.sum(paid).label("paid"),
        func.sum(balance).label("balance"),
        func.coalesce(func.sum(case((overdue, balance), else_=0)), 0).label("overdue"),
    ]
    grouped = _rows(
        await session.execute(
            base(
                func.grouping(rm.id).label("g_rm"),
                func.grouping(tm.id).label("g_tm"),
                rm.full_name.label("rm"),
                tm.full_name.label("tm"),
                Member.currency,
                *sums,
            )
            .outerjoin(rm, rm.id == Member.relationship_manager_id)
            .outerjoin(tm, tm.id == Member.team_manager_id)
            .group_by(
                func.grouping_sets(
                    tuple_(rm.id, rm.full_name, Member.currency),
                    tuple_(tm.id, tm.full_name, Member.currency),
                    tuple_(Member.currency),
                )
            )
        )
    )
    totals = sorted((r for r in grouped if r["g_rm"] and r["g_tm"]), key=lambda r: r["currency"])
    total_rows = sum(int(r["count"]) for r in totals)

    def by(key: str) -> list[dict[str, Any]]:
        own, other = ("g_rm", "g_tm") if key == "rm" else ("g_tm", "g_rm")
        keep = ("currency", "count", "due", "paid", "balance", "overdue")
        rows = [
            {key: r[key] or "(none)", **{k: r[k] for k in keep}} for r in grouped if not r[own] and r[other]
        ]  # this person's grouping set only
        return sorted(rows, key=lambda r: (r[key], r["currency"]))

    sum_cols = [
        Col("count", "Instalments", "int"),
        Col("due", "Due", "money"),
        Col("paid", "Paid", "money"),
        Col("balance", "Balance", "money"),
        Col("overdue", "Of which overdue", "money"),
    ]
    sections = [
        Section(
            "by_rm",
            "By relationship manager",
            [Col("rm", "Relationship manager"), *sum_cols],
            by("rm"),
            _money_totals(totals, "rm", ["count", "due", "paid", "balance", "overdue"]),
        ),
        Section(
            "by_tm",
            "By team manager",
            [Col("tm", "Team manager"), *sum_cols],
            by("tm"),
            _money_totals(totals, "tm", ["count", "due", "paid", "balance", "overdue"]),
        ),
        Section(
            "instalments",
            "Instalments",
            [
                Col("membership_number", "Member", "ref"),
                Col("member_name", "Name"),
                Col("rm", "RM"),
                Col("tm", "TM"),
                Col("instalment", "EMI #", "int"),
                Col("due_date", "Due date", "date"),
                Col("due", "Due", "money"),
                Col("paid", "Paid", "money"),
                Col("balance", "Balance", "money"),
                Col("state", "State"),
                Col("days_overdue", "Days overdue", "int"),
            ],
            rows,
            _money_totals(totals, "membership_number", ["due", "paid", "balance"]),
            total_rows=total_rows,
            link="member",
        ),
    ]
    notes = [
        f"EMIs due in the period, and every EMI overdue on {as_of:%d-%m-%Y} (the end of the period, or today if "
        "earlier), with what was still owed on that date. Active payment schedules only, as on the members' Finance "
        "tabs.",
    ]
    return await _report(session, f, "pending-payments", "Pending and overdue payments", sections, notes)


# ================================================================== 3. Collections
def _payment_base(f: Filters, *cols: Any) -> Any:
    return (
        select(*cols)
        .select_from(Payment)
        .join(Member, Member.id == Payment.member_id)
        .where(
            Payment.deleted_at.is_(None),
            Payment.payment_date.between(f.start, f.end),
            *member_conditions(f, Payment.currency),
            *([Payment.company_id == f.company_id] if f.company_id else []),
        )
    )


_PAY_SUMS = (
    func.count().label("count"),
    func.sum(Payment.base_amount).label("base"),
    func.sum(Payment.gst_amount).label("gst"),
    func.sum(Payment.total_amount).label("total"),
)
_PAY_COLS = [
    Col("count", "Payments", "int"),
    Col("base", "Base", "money"),
    Col("gst", "GST", "money"),
    Col("total", "Total", "money"),
]


async def collections(session: AsyncSession, f: Filters) -> Report:
    totals = _rows(
        await session.execute(
            _payment_base(f, Payment.currency, *_PAY_SUMS).group_by(Payment.currency).order_by(Payment.currency)
        )
    )

    async def grouped(label_col: Any, key: str, *joins: tuple[Any, Any]) -> list[dict[str, Any]]:
        q = _payment_base(f, label_col.label(key), Payment.currency, *_PAY_SUMS)
        for target, on in joins:
            q = q.join(target, on)
        return _rows(
            await session.execute(q.group_by(label_col, Payment.currency).order_by(label_col, Payment.currency))
        )

    a1 = _a1()
    detail = _with_a1(
        _payment_base(
            f,
            Member.id.label("member_id"),
            Payment.receipt_number,
            Payment.payment_date,
            Member.membership_number,
            a1.full_name.label("member_name"),
            PaymentType.name.label("payment_type"),
            PaymentMethod.name.label("method"),
            Payment.entry_kind,
            Payment.base_amount.label("base"),
            Payment.gst_amount.label("gst"),
            Payment.total_amount.label("total"),
            Payment.currency,
        )
        .join(PaymentType, PaymentType.code == Payment.payment_type_code)
        .join(PaymentMethod, PaymentMethod.id == Payment.payment_method_id),
        a1,
    )
    rows = _rows(await session.execute(detail.order_by(Payment.payment_date, Payment.receipt_number).limit(f.limit)))
    for r in rows:
        r["entry_kind"] = {"NORMAL": "Payment", "REVERSAL": "Reversal", "ADJUSTMENT": "Adjustment"}.get(
            r["entry_kind"], r["entry_kind"]
        )
    keys = ["count", "base", "gst", "total"]
    sections = [
        Section(
            "by_type",
            "By payment type",
            [Col("payment_type", "Payment type"), *_PAY_COLS],
            await grouped(
                PaymentType.name, "payment_type", (PaymentType, PaymentType.code == Payment.payment_type_code)
            ),
            _money_totals(totals, "payment_type", keys),
        ),
        Section(
            "by_method",
            "By payment method",
            [Col("method", "Method"), *_PAY_COLS],
            await grouped(PaymentMethod.name, "method", (PaymentMethod, PaymentMethod.id == Payment.payment_method_id)),
            _money_totals(totals, "method", keys),
        ),
        Section(
            "by_company",
            "By company",
            [Col("company", "Company"), *_PAY_COLS],
            await grouped(Company.name, "company", (Company, Company.id == Payment.company_id)),
            _money_totals(totals, "company", keys),
        ),
        Section(
            "payments",
            "Payments",
            [
                Col("receipt_number", "Receipt", "ref"),
                Col("payment_date", "Date", "date"),
                Col("membership_number", "Member", "ref"),
                Col("member_name", "Name"),
                Col("payment_type", "Type"),
                Col("method", "Method"),
                Col("entry_kind", "Entry"),
                Col("base", "Base", "money"),
                Col("gst", "GST", "money"),
                Col("total", "Total", "money"),
            ],
            rows,
            _money_totals(totals, "receipt_number", ["base", "gst", "total"]),
            total_rows=await _count(session, _payment_base(f, Payment.id)),
            link="member",
        ),
    ]
    notes = [
        "Money received in the period by payment date. Corrections are included: a reversal is a negative entry, so "
        "the totals are what was actually kept. GST is charged on ASF only.",
    ]
    return await _report(session, f, "collections", "Collections", sections, notes)


# ================================================================== 4. Sales performance
def _sales_base(f: Filters, *cols: Any) -> Any:
    return select(*cols).select_from(Member).where(Member.purchase_date.between(f.start, f.end), *member_conditions(f))


async def sales(session: AsyncSession, f: Filters) -> Report:
    sums = (func.count().label("count"), func.sum(Member.total_price).label("value"))
    totals = _rows(
        await session.execute(
            _sales_base(f, Member.currency, *sums).group_by(Member.currency).order_by(Member.currency)
        )
    )

    async def grouped(label: Any, key: str, target: Any, on: Any) -> list[dict[str, Any]]:
        lab = func.coalesce(label, "(none)")
        q = _sales_base(f, lab.label(key), Member.currency, *sums).outerjoin(target, on)
        return _rows(
            await session.execute(q.group_by(label, Member.currency).order_by(literal_column(key), Member.currency))
        )

    rm, tm, consultant = aliased(User, name="rm"), aliased(User, name="tm"), aliased(User, name="consultant")
    source = aliased(Lead, name="source_lead")
    lab_consultant = func.coalesce(consultant.full_name, "(no lead)")
    by_consultant = _rows(
        await session.execute(
            _sales_base(f, lab_consultant.label("consultant"), Member.currency, *sums)
            .outerjoin(source, source.id == Member.source_lead_id)
            .outerjoin(consultant, consultant.id == source.salesperson_id)
            .group_by(consultant.full_name, Member.currency)
            .order_by(literal_column("consultant"), Member.currency)
        )
    )
    cols = [Col("count", "Memberships", "int"), Col("value", "Value", "money")]
    keys = ["count", "value"]

    # Lead conversion: leads entered in the period, and how many of them became members (at any time so far)
    lc: list[Any] = [Lead.deleted_at.is_(None), Lead.entry_date.between(f.start, f.end), lead_filter(f.scope)]
    if f.company_id:
        lc.append(Lead.company_id == f.company_id)
    if f.rm_id:
        lc.append(Lead.salesperson_id == f.rm_id)
    sp = aliased(User, name="salesperson")
    lab_sp = func.coalesce(sp.full_name, "(no salesperson)")
    conv_q = (
        select(
            lab_sp.label("salesperson"),
            func.count().label("leads"),
            func.count(Lead.member_id).label("converted"),
        )
        .select_from(Lead)
        .outerjoin(sp, sp.id == Lead.salesperson_id)
        .where(*lc)
        .group_by(sp.full_name)
        .order_by(literal_column("salesperson"))
    )
    conv = _rows(await session.execute(conv_q))
    conv_total = _rows(
        await session.execute(
            select(func.count().label("leads"), func.count(Lead.member_id).label("converted")).where(*lc)
        )
    )[0]
    for r in [*conv, conv_total]:
        r["rate"] = (Decimal(r["converted"]) * 100 / r["leads"]).quantize(Decimal("0.1")) if r["leads"] else None
    a1 = _a1()
    detail = _with_a1(
        _sales_base(
            f,
            Member.id.label("member_id"),
            Member.membership_number,
            a1.full_name.label("member_name"),
            Member.purchase_date,
            rm.full_name.label("rm"),
            tm.full_name.label("tm"),
            ResortCategory.name.label("category"),
            UnitType.name.label("unit_type"),
            Member.status,
            Member.total_price.label("value"),
            Member.currency,
        )
        .outerjoin(rm, rm.id == Member.relationship_manager_id)
        .outerjoin(tm, tm.id == Member.team_manager_id)
        .join(ResortCategory, ResortCategory.id == Member.resort_category_id)
        .join(UnitType, UnitType.id == Member.unit_type_id),
        a1,
    )
    rows = _rows(await session.execute(detail.order_by(Member.purchase_date, Member.membership_number).limit(f.limit)))
    for r in rows:
        r["status"] = str(r["status"]).replace("_", " ").capitalize()
    conv_note = "Leads entered in the period and how many have become members so far."
    if f.tm_id:
        conv_note += " Leads have no team manager, so the team manager filter does not apply to them."
    sections = [
        Section(
            "by_rm",
            "By relationship manager",
            [Col("rm", "Relationship manager"), *cols],
            await grouped(rm.full_name, "rm", rm, rm.id == Member.relationship_manager_id),
            _money_totals(totals, "rm", keys),
        ),
        Section(
            "by_tm",
            "By team manager",
            [Col("tm", "Team manager"), *cols],
            await grouped(tm.full_name, "tm", tm, tm.id == Member.team_manager_id),
            _money_totals(totals, "tm", keys),
        ),
        Section(
            "by_consultant",
            "By consultant (the lead's salesperson)",
            [Col("consultant", "Consultant"), *cols],
            by_consultant,
            _money_totals(totals, "consultant", keys),
        ),
        Section(
            "by_category",
            "By resort category",
            [Col("category", "Category"), *cols],
            await grouped(
                ResortCategory.name, "category", ResortCategory, ResortCategory.id == Member.resort_category_id
            ),
            _money_totals(totals, "category", keys),
        ),
        Section(
            "by_unit_type",
            "By unit type",
            [Col("unit_type", "Unit type"), *cols],
            await grouped(UnitType.name, "unit_type", UnitType, UnitType.id == Member.unit_type_id),
            _money_totals(totals, "unit_type", keys),
        ),
        Section(
            "conversion",
            "Lead conversion",
            [
                Col("salesperson", "Salesperson"),
                Col("leads", "Leads", "int"),
                Col("converted", "Became members", "int"),
                Col("rate", "Conversion %", "pct"),
            ],
            conv,
            [{"salesperson": "Total", **conv_total}],
            note=conv_note,
        ),
        Section(
            "memberships",
            "New memberships",
            [
                Col("membership_number", "Member", "ref"),
                Col("member_name", "Name"),
                Col("purchase_date", "Purchased", "date"),
                Col("rm", "RM"),
                Col("tm", "TM"),
                Col("category", "Category"),
                Col("unit_type", "Unit type"),
                Col("status", "Status"),
                Col("value", "Value", "money"),
            ],
            rows,
            _money_totals(totals, "membership_number", ["value"]),
            total_rows=await _count(session, _sales_base(f, Member.id)),
            link="member",
        ),
    ]
    notes = ["Memberships by purchase date. Value is the total price (purchase price plus admin fees)."]
    return await _report(session, f, "sales", "Sales performance", sections, notes)


# ================================================================== 5. Nights and reservations
async def nights_report(session: AsyncSession, f: Filters) -> Report:
    L = EntitlementLedger
    used = -L.delta
    is_ded = L.entry_type.in_(("DEDUCTION", "DEDUCTION_ADJUST"))
    use_year = func.coalesce(L.use_year, L.origin_year)
    led = (
        select(
            Company.name.label("company"),
            func.coalesce(func.sum(case((and_(is_ded, use_year == L.origin_year), used), else_=0)), 0).label("used"),
            func.coalesce(func.sum(case((and_(is_ded, use_year > L.origin_year), used), else_=0)), 0).label("saved"),
            func.coalesce(func.sum(case((and_(is_ded, use_year < L.origin_year), used), else_=0)), 0).label("borrowed"),
            func.coalesce(func.sum(case((L.entry_type == "CREDIT_BACK", L.delta), else_=0)), 0).label("credited"),
            func.coalesce(func.sum(case((L.entry_type == "EXPIRED", used), else_=0)), 0).label("expired"),
        )
        .select_from(L)
        .join(Member, Member.id == L.member_id)
        .join(Company, Company.id == Member.company_id)
        .where(_in_day_range(L.created_at, f.start, f.end), *member_conditions(f))
        .group_by(Company.name)
    )
    moves = {r["company"]: r for r in _rows(await session.execute(led))}

    # Cancellations confirmed in the period (the day the status changed), with the nights they returned
    cancelled_on = (
        select(func.max(ReservationStatusHistory.changed_at))
        .where(
            ReservationStatusHistory.reservation_id == Reservation.id,
            ReservationStatusHistory.to_status == "CANCELLED",
        )
        .scalar_subquery()
    )

    def jnum(k: str) -> Any:
        return func.coalesce(cast(Reservation.cancellation[k].astext, Numeric(6, 1)), 0)

    canc_where = [
        Reservation.status == "CANCELLED",
        Reservation.deleted_at.is_(None),
        _in_day_range(cancelled_on, f.start, f.end),
        *member_conditions(f),
    ]
    forfeits = _rows(
        await session.execute(
            select(Company.name.label("company"), func.sum(jnum("forfeited")).label("forfeited"))
            .select_from(Reservation)
            .join(Member, Member.id == Reservation.member_id)
            .join(Company, Company.id == Member.company_id)
            .where(*canc_where)
            .group_by(Company.name)
        )
    )
    keys = ["used", "saved", "borrowed", "credited", "expired", "forfeited"]
    for r in forfeits:
        moves.setdefault(r["company"], {"company": r["company"]})["forfeited"] = r["forfeited"]
    movement_rows = []
    for name in sorted(moves):
        row = {"company": name, **{k: nights(moves[name].get(k) or ZERO) for k in keys}}
        movement_rows.append(row)
    movement_total = {"company": "Total", **{k: nights(sum((r[k] for r in movement_rows), ZERO)) for k in keys}}
    # (nights are not money: one unit, so a total across companies is meaningful)

    res_where = [Reservation.deleted_at.is_(None), Reservation.check_in.between(f.start, f.end), *member_conditions(f)]
    by_status = _rows(
        await session.execute(
            select(
                Reservation.status,
                func.count().label("count"),
                func.sum(Reservation.nights).label("stay_nights"),
                func.sum(Reservation.entitlement_nights).label("entitlement_nights"),
            )
            .join(Member, Member.id == Reservation.member_id)
            .where(*res_where)
            .group_by(Reservation.status)
            .order_by(Reservation.status)
        )
    )
    for r in by_status:
        r["status"] = str(r["status"]).capitalize()
    status_total = _rows(
        await session.execute(
            select(
                func.count().label("count"),
                func.coalesce(func.sum(Reservation.nights), 0).label("stay_nights"),
                func.coalesce(func.sum(Reservation.entitlement_nights), 0).label("entitlement_nights"),
            )
            .join(Member, Member.id == Reservation.member_id)
            .where(*res_where)
        )
    )[0]

    a1 = _a1()
    canc_q = _with_a1(
        select(
            Reservation.id.label("reservation_id"),
            Reservation.reservation_number,
            Member.membership_number,
            a1.full_name.label("member_name"),
            _ist_date(cancelled_on).label("cancelled_on"),
            Reservation.check_in,
            cast(Reservation.cancellation["notice_days"].astext, Numeric(6, 0)).label("notice_days"),
            Reservation.cancellation["tier_percent"].astext.label("tier"),
            jnum("deducted").label("deducted"),
            jnum("credited").label("credited"),
            jnum("forfeited").label("forfeited"),
        )
        .select_from(Reservation)
        .join(Member, Member.id == Reservation.member_id),
        a1,
    ).where(*canc_where)
    canc = _rows(await session.execute(canc_q.order_by(cancelled_on).limit(f.limit)))
    for r in canc:
        r["tier"] = f"{r['tier']}%" if r["tier"] is not None else "Before confirmation (100%)"
        r["notice_days"] = int(r["notice_days"]) if r["notice_days"] is not None else None
    canc_total = _rows(
        await session.execute(
            select(
                func.count().label("n"),
                func.coalesce(func.sum(jnum("deducted")), 0).label("deducted"),
                func.coalesce(func.sum(jnum("credited")), 0).label("credited"),
                func.coalesce(func.sum(jnum("forfeited")), 0).label("forfeited"),
            )
            .select_from(Reservation)
            .join(Member, Member.id == Reservation.member_id)
            .where(*canc_where)
        )
    )[0]

    up_from = max(f.start, f.today)
    up_where = [
        Reservation.deleted_at.is_(None),
        Reservation.status.in_(UPCOMING_RESERVATION),
        Reservation.check_in.between(up_from, f.end),
        *member_conditions(f),
    ]
    upcoming = _rows(
        await session.execute(
            select(
                Property.name.label("resort"),
                func.count().label("count"),
                func.sum(case((Reservation.status == "CONFIRMED", 1), else_=0)).label("confirmed"),
                func.sum(Reservation.rooms).label("rooms"),
                func.sum(Reservation.nights).label("stay_nights"),
                func.min(Reservation.check_in).label("first_check_in"),
            )
            .join(Member, Member.id == Reservation.member_id)
            .join(Property, Property.id == Reservation.property_id)
            .where(*up_where)
            .group_by(Property.name)
            .order_by(Property.name)
        )
    )
    up_total = _rows(
        await session.execute(
            select(
                func.count().label("count"),
                func.coalesce(func.sum(case((Reservation.status == "CONFIRMED", 1), else_=0)), 0).label("confirmed"),
                func.coalesce(func.sum(Reservation.rooms), 0).label("rooms"),
                func.coalesce(func.sum(Reservation.nights), 0).label("stay_nights"),
            )
            .join(Member, Member.id == Reservation.member_id)
            .where(*up_where)
        )
    )[0]
    n: ColKind = "nights"
    sections = [
        Section(
            "movements",
            "Nights used, saved, borrowed and forfeited",
            [
                Col("company", "Company"),
                Col("used", "Used in their own year", n),
                Col("saved", "Used from saved years", n),
                Col("borrowed", "Borrowed from later years", n),
                Col("credited", "Credited back", n),
                Col("expired", "Expired (save window closed)", n),
                Col("forfeited", "Forfeited on cancellation", n),
            ],
            movement_rows,
            [movement_total],
            note="Entitlement ledger movements recorded in the period (approval of a booking deducts its nights).",
        ),
        Section(
            "by_status",
            "Reservations by status (check-in in the period)",
            [
                Col("status", "Status"),
                Col("count", "Reservations", "int"),
                Col("stay_nights", "Stay nights", "int"),
                Col("entitlement_nights", "Entitlement nights", n),
            ],
            by_status,
            [{"status": "Total", **status_total}],
        ),
        Section(
            "cancellations",
            "Cancellations in the period",
            [
                Col("reservation_number", "Reservation", "ref"),
                Col("membership_number", "Member", "ref"),
                Col("member_name", "Name"),
                Col("cancelled_on", "Cancelled on", "date"),
                Col("check_in", "Check-in", "date"),
                Col("notice_days", "Notice (days)", "int"),
                Col("tier", "Nights back"),
                Col("deducted", "Deducted", n),
                Col("credited", "Returned", n),
                Col("forfeited", "Forfeited", n),
            ],
            canc,
            [
                {
                    "reservation_number": "Total",
                    "deducted": canc_total["deducted"],
                    "credited": canc_total["credited"],
                    "forfeited": canc_total["forfeited"],
                }
            ],
            total_rows=int(canc_total["n"]),
            link="reservation",
        ),
        Section(
            "upcoming",
            "Upcoming check-ins by resort",
            [
                Col("resort", "Resort"),
                Col("count", "Reservations", "int"),
                Col("confirmed", "Confirmed", "int"),
                Col("rooms", "Rooms", "int"),
                Col("stay_nights", "Stay nights", "int"),
                Col("first_check_in", "First check-in", "date"),
            ],
            upcoming,
            [{"resort": "Total", **up_total}],
            note=(
                f"Requested, approved, rescheduled and confirmed stays checking in from {up_from:%d-%m-%Y} to "
                f"{f.end:%d-%m-%Y}."
                if up_from <= f.end
                else "The period has ended, so there are no upcoming check-ins."
            ),
        ),
    ]
    return await _report(session, f, "nights", "Nights and reservations", sections, [])


# ================================================================== 6. Default notices and terminations
async def notices(session: AsyncSession, f: Filters) -> Report:
    where = [DefaultNotice.issued_on.between(f.start, f.end), *member_conditions(f, DefaultNotice.currency)]
    outcome = case(*[(DefaultNotice.status == k, v) for k, v in NOTICE_OUTCOME.items()], else_=DefaultNotice.status)
    summary = _rows(
        await session.execute(
            select(
                outcome.label("outcome"),
                DefaultNotice.currency,
                func.count().label("count"),
                func.sum(DefaultNotice.amount_overdue).label("amount"),
            )
            .join(Member, Member.id == DefaultNotice.member_id)
            .where(*where)
            .group_by(DefaultNotice.status, DefaultNotice.currency)
            .order_by(literal_column("outcome"), DefaultNotice.currency)
        )
    )
    totals = _rows(
        await session.execute(
            select(
                DefaultNotice.currency,
                func.count().label("count"),
                func.sum(DefaultNotice.amount_overdue).label("amount"),
            )
            .join(Member, Member.id == DefaultNotice.member_id)
            .where(*where)
            .group_by(DefaultNotice.currency)
            .order_by(DefaultNotice.currency)
        )
    )
    a1 = _a1()
    detail = _with_a1(
        select(
            Member.id.label("member_id"),
            Member.membership_number,
            a1.full_name.label("member_name"),
            DefaultNotice.issued_on,
            DefaultNotice.deadline,
            DefaultNotice.amount_overdue.label("amount"),
            DefaultNotice.currency,
            outcome.label("outcome"),
            _ist_date(DefaultNotice.resolved_at).label("resolved_on"),
        )
        .select_from(DefaultNotice)
        .join(Member, Member.id == DefaultNotice.member_id),
        a1,
    ).where(*where)
    rows = _rows(
        await session.execute(detail.order_by(DefaultNotice.issued_on, Member.membership_number).limit(f.limit))
    )
    term_where = [
        MemberStatusHistory.to_status == "TERMINATED",
        _in_day_range(MemberStatusHistory.changed_at, f.start, f.end),
        *member_conditions(f),
    ]
    a2 = _a1()
    terms_q = _with_a1(
        select(
            Member.id.label("member_id"),
            Member.membership_number,
            a2.full_name.label("member_name"),
            _ist_date(MemberStatusHistory.changed_at).label("terminated_on"),
            MemberStatusHistory.reason,
        )
        .select_from(MemberStatusHistory)
        .join(Member, Member.id == MemberStatusHistory.member_id),
        a2,
    ).where(*term_where)
    terms = _rows(await session.execute(terms_q.order_by(MemberStatusHistory.changed_at).limit(f.limit)))
    n_terms = (
        await session.execute(
            select(func.count())
            .select_from(MemberStatusHistory)
            .join(Member, Member.id == MemberStatusHistory.member_id)
            .where(*term_where)
        )
    ).scalar_one()
    sections = [
        Section(
            "by_outcome",
            "By outcome",
            [Col("outcome", "Outcome"), Col("count", "Notices", "int"), Col("amount", "Overdue when issued", "money")],
            summary,
            _money_totals(totals, "outcome", ["count", "amount"]),
        ),
        Section(
            "notices",
            "Default notices issued",
            [
                Col("membership_number", "Member", "ref"),
                Col("member_name", "Name"),
                Col("issued_on", "Issued", "date"),
                Col("deadline", "Deadline", "date"),
                Col("amount", "Overdue when issued", "money"),
                Col("outcome", "Outcome"),
                Col("resolved_on", "Resolved on", "date"),
            ],
            rows,
            _money_totals(totals, "membership_number", ["amount"]),
            total_rows=sum(int(t["count"]) for t in totals),
            link="member",
        ),
        Section(
            "terminations",
            "Terminations in the period",
            [
                Col("membership_number", "Member", "ref"),
                Col("member_name", "Name"),
                Col("terminated_on", "Terminated on", "date"),
                Col("reason", "Reason"),
            ],
            terms,
            [{"membership_number": "Total", "member_name": f"{n_terms} termination(s)"}],
            total_rows=int(n_terms),
            link="member",
        ),
    ]
    return await _report(session, f, "notices", "Default notices and terminations", sections, [])


REPORTS = {
    "outstanding-asf": ("Outstanding ASF", outstanding_asf),
    "pending-payments": ("Pending and overdue payments", pending_payments),
    "collections": ("Collections", collections),
    "sales": ("Sales performance", sales),
    "nights": ("Nights and reservations", nights_report),
    "notices": ("Default notices and terminations", notices),
}


# ================================================================== Dashboard: Performance
async def collections_total(session: AsyncSession, f: Filters) -> dict[str, Decimal]:
    rows = await session.execute(
        _payment_base(f, Payment.currency, func.sum(Payment.total_amount)).group_by(Payment.currency)
    )
    return {c: money(v or 0) for c, v in rows.all()}


async def new_memberships(session: AsyncSession, f: Filters) -> tuple[int, dict[str, Decimal]]:
    rows = (
        await session.execute(
            _sales_base(f, Member.currency, func.count(), func.sum(Member.total_price)).group_by(Member.currency)
        )
    ).all()
    return sum(int(r[1]) for r in rows), {r[0]: money(r[2] or 0) for r in rows}


async def asf_outstanding_on(session: AsyncSession, f: Filters, on: date) -> dict[str, Decimal]:
    """Unpaid ASF on a date: charges raised by then, less what had been paid by then. A charge withdrawn later was
    still owed on that date; one withdrawn by then was not. On today it equals the members' ASF tabs."""
    paid_after = (
        select(func.coalesce(func.sum(Payment.total_amount), 0))
        .where(Payment.asf_charge_id == AsfCharge.id, Payment.payment_date > on, Payment.deleted_at.is_(None))
        .scalar_subquery()
    )
    owed = AsfCharge.total_amount - (AsfCharge.amount_paid - paid_after)
    live = or_(
        AsfCharge.status.in_(("RAISED", "PAID")), and_(AsfCharge.status == "WITHDRAWN", AsfCharge.withdrawn_on > on)
    )
    rows = await session.execute(
        select(AsfCharge.currency, func.sum(func.greatest(owed, 0)))
        .join(Member, Member.id == AsfCharge.member_id)
        .where(AsfCharge.raised_on <= on, live, *member_conditions(f, AsfCharge.currency))
        .group_by(AsfCharge.currency)
    )
    return {c: money(v or 0) for c, v in rows.all() if (v or 0) > 0}


async def overdue_on(session: AsyncSession, f: Filters, on: date) -> tuple[int, dict[str, Decimal]]:
    """EMIs overdue on a date (due before it, not fully paid by it): count and amount per currency."""
    after, _paid, balance = _instalment_balance(on)
    rows = (
        await session.execute(
            select(Member.currency, func.count(), func.sum(balance))
            .select_from(ScheduleInstalment)
            .join(PaymentSchedule, PaymentSchedule.id == ScheduleInstalment.schedule_id)
            .join(Member, Member.id == ScheduleInstalment.member_id)
            .outerjoin(after, after.c.instalment_id == ScheduleInstalment.id)
            .where(
                PaymentSchedule.is_active.is_(True),
                _may_owe(on, on),
                ScheduleInstalment.due_date < on,
                balance > 0,
                *member_conditions(f),
            )
            .group_by(Member.currency)
        )
    ).all()
    return sum(int(r[1]) for r in rows), {r[0]: money(r[2] or 0) for r in rows}


def _pct(cur: Decimal | int, prev: Decimal | int) -> str | None:
    """Change on the previous period in %, one decimal; None when the previous figure is zero (no base)."""
    if not prev:
        return None
    return str(((Decimal(cur) - Decimal(prev)) * 100 / Decimal(prev)).quantize(Decimal("0.1")))


def _compare(cur: dict[str, Decimal], prev: dict[str, Decimal]) -> list[dict[str, Any]]:
    return [
        {
            "currency": c,
            "current": str(cur.get(c, ZERO)),
            "previous": str(prev.get(c, ZERO)),
            "change_pct": _pct(cur.get(c, ZERO), prev.get(c, ZERO)),
        }
        for c in sorted(set(cur) | set(prev))
    ]


async def performance(session: AsyncSession, base: Filters, kind: str) -> dict[str, Any]:
    today = base.today
    cur, prev = periods.performance_periods(kind, today)

    def within(p: periods.Period) -> Filters:
        return Filters(p, today, base.scope, base.company_id, base.rm_id, base.tm_id, base.currency)

    fc, fp = within(cur), within(prev)
    col_c, col_p = await collections_total(session, fc), await collections_total(session, fp)
    (n_c, v_c), (n_p, v_p) = await new_memberships(session, fc), await new_memberships(session, fp)
    asf_c, asf_p = await asf_outstanding_on(session, fc, today), await asf_outstanding_on(session, fp, prev.end)
    (od_n_c, od_c), (od_n_p, od_p) = await overdue_on(session, fc, today), await overdue_on(session, fp, prev.end)

    months = periods.chart_months(kind, today)
    window = Filters(
        periods.Period(date(*months[0], 1), periods.month_end(*months[-1]), ""),
        today,
        base.scope,
        base.company_id,
        base.rm_id,
        base.tm_id,
        base.currency,
    )
    m = func.date_trunc("month", Payment.payment_date)
    coll = (
        await session.execute(
            _payment_base(
                window, m.label("m"), Payment.payment_type_code, Payment.currency, func.sum(Payment.total_amount)
            ).group_by(m, Payment.payment_type_code, Payment.currency)
        )
    ).all()
    mm = func.date_trunc("month", Member.purchase_date)
    sales_rows = (
        await session.execute(
            _sales_base(window, mm.label("m"), Member.currency, func.count(), func.sum(Member.total_price)).group_by(
                mm, Member.currency
            )
        )
    ).all()
    key = {(y, mo): f"{y:04d}-{mo:02d}" for y, mo in months}
    coll_sum: dict[str, dict[str, dict[str, Decimal]]] = {}
    for mth, code, curr, total in coll:
        group = PAYMENT_GROUPS.get(code, OTHER_GROUP)
        cell = coll_sum.setdefault(curr, {}).setdefault(key[(mth.year, mth.month)], {})
        cell[group] = cell.get(group, ZERO) + total
    coll_by = {
        c: {mo: {g: str(money(v)) for g, v in groups.items()} for mo, groups in months_.items()}
        for c, months_ in coll_sum.items()
    }
    sales_by: dict[str, dict[str, Any]] = {}
    for mth, curr, n, val in sales_rows:
        s = sales_by.setdefault(key[(mth.year, mth.month)], {"count": 0, "value": {}})
        s["count"] += int(n)
        s["value"][curr] = str(money(val))
    trend: list[dict[str, Any]] = []
    for y, mo in months:
        on = min(periods.month_end(y, mo), today)  # overdue on the last day of the month (or today)
        if date(y, mo, 1) > today:
            trend.append({"month": key[(y, mo)], "count": None, "amount": {}})
            continue
        n_od, amt = await overdue_on(session, window, on)
        trend.append({"month": key[(y, mo)], "count": n_od, "amount": {c: str(v) for c, v in amt.items()}})
    ageing = _rows(
        await session.execute(
            select(
                _bucket(_asf_age(window)).label("bucket"),
                AsfCharge.currency,
                func.count().label("count"),
                func.sum(AsfCharge.total_amount - AsfCharge.amount_paid).label("amount"),
            )
            .join(Member, Member.id == AsfCharge.member_id)
            .where(
                AsfCharge.status == "RAISED",
                AsfCharge.total_amount > AsfCharge.amount_paid,
                AsfCharge.raised_on.between(window.start, window.end),  # as the report linked from the chart
                *member_conditions(window, AsfCharge.currency),
            )
            .group_by(literal_column("bucket"), AsfCharge.currency)
        )
    )
    return {
        "period": kind,
        "current": {"label": cur.label, "from": cur.start.isoformat(), "to": cur.end.isoformat()},
        "previous": {"label": prev.label, "from": prev.start.isoformat(), "to": prev.end.isoformat()},
        "headline": {
            "collections": _compare(col_c, col_p),
            "new_memberships": {
                "current": n_c,
                "previous": n_p,
                "change_pct": _pct(n_c, n_p),
                "value": _compare(v_c, v_p),
            },
            "outstanding_asf": _compare(asf_c, asf_p),
            "overdue_emis": {
                "current": od_n_c,
                "previous": od_n_p,
                "change_pct": _pct(od_n_c, od_n_p),
                "amount": _compare(od_c, od_p),
            },
        },
        "months": [key[k] for k in months],
        "charts": {
            "collections": coll_by,
            "new_memberships": sales_by,
            "overdue_trend": trend,
            "asf_ageing": [
                {
                    "bucket": r["bucket"],
                    "currency": r["currency"],
                    "count": int(r["count"]),
                    "amount": str(money(r["amount"])),
                }
                for r in sorted(ageing, key=lambda r: [a[0] for a in AGEING].index(r["bucket"]))
            ],
            "buckets": [a[0] for a in AGEING],
            "payment_groups": CHART_GROUPS,
        },
        "chart_range": {"from": window.start.isoformat(), "to": window.end.isoformat()},
    }
