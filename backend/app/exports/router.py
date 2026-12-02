"""Management exports to CSV / Excel. Filters mirror the list screens; every export is logged."""

import csv
import io
import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.audit import service as audit
from app.audit.router import ActivityFilters, activity_query
from app.auth.models import User
from app.core.db import TransactionalRoute
from app.core.deps import SessionDep, require_permission
from app.core.errors import Forbidden
from app.core.schemas import StrList
from app.core.scope import Scope, ScopeDep, by_member
from app.core.timeutil import today_ist
from app.entitlement import service as ent_service
from app.finance.models import Payment
from app.leads import service as lead_service
from app.leads.schemas import LeadFilters
from app.members.models import Member
from app.members.router import MemberFilters, member_list_query
from app.reservations.models import Reservation

router = APIRouter(route_class=TransactionalRoute, prefix="/exports", tags=["exports"])
MAX_ROWS = 200_000


def _render(rows: list[dict[str, Any]], fmt: str, name: str) -> Response:
    headers = list(rows[0].keys()) if rows else ["(no rows)"]
    if fmt == "xlsx":
        from openpyxl import Workbook

        wb = Workbook(write_only=True)
        ws = wb.create_sheet(name[:31])
        ws.append(headers)
        for r in rows:
            ws.append([_cell(r.get(h)) for h in headers])
        buf = io.BytesIO()
        wb.save(buf)
        return Response(
            buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{name}-{today_ist()}.xlsx"'},
        )
    sio = io.StringIO()
    w = csv.DictWriter(sio, fieldnames=headers, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({h: _csv_safe(_cell(r.get(h))) for h in headers})
    return Response(
        "﻿" + sio.getvalue(),  # byte-order mark, so Excel opens the file as UTF-8
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}-{today_ist()}.csv"'},
    )


def _cell(v: Any) -> Any:
    if v is None or isinstance(v, (int, str, date)):
        return v if not isinstance(v, date) else v.isoformat()
    return str(v)


def _csv_safe(v: Any) -> Any:
    # Prevent CSV/formula injection when opened in Excel
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _log(session: Any, entity: str, fmt: str, n: int, filters: dict[str, Any], scope: str = "ALL") -> None:
    audit.record(
        session,
        "EXPORT",
        f"Exported {n} {entity} row(s) as {fmt.upper()}" + ("" if scope == "ALL" else f" (record scope {scope})"),
        entity_type=entity,
        changes={"filters": {k: str(v) for k, v in filters.items() if v not in (None, [], "")}, "scope": scope},
    )


def _scope(user: User, scope: Scope) -> Scope | None:
    """None (no limit) for users with export.all; everyone else exports within their record scope (D-ACC-1)."""
    return None if "export.all" in user.permission_codes() else scope


def _kind(s: Scope | None) -> str:
    return "ALL" if s is None else s.kind


Fmt = Literal["csv", "xlsx"]


# Every export is a POST with its filters in the JSON body, like the lists, so a typed name or phone number never
# appears in a URL (D-PRIV-2). The browser downloads the response as a file.
class _Format(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fmt: Fmt = "csv"


class LeadsExport(LeadFilters, _Format):
    pass


class MembersExport(MemberFilters, _Format):
    pass


class PaymentsExport(_Format):
    date_from: date | None = None
    date_to: date | None = None
    payment_type: str | None = Field(None, pattern=r"^[A-Z0-9_]{1,40}$")
    member_id: uuid.UUID | None = None


class ReservationsExport(_Format):
    status: StrList = None
    check_in_from: date | None = None
    check_in_to: date | None = None


class EntitlementExport(_Format):
    status: StrList = None


class ActivityExport(ActivityFilters, _Format):
    pass


def _filters(body: BaseModel) -> dict[str, Any]:
    return body.model_dump(exclude={"fmt"})


@router.post("/leads")
async def export_leads(
    body: LeadsExport,
    session: SessionDep,
    scope: ScopeDep,
    user: User = Depends(require_permission("export.run", "lead.view")),
) -> Response:
    fmt, s = body.fmt, _scope(user, scope)
    stmt = lead_service.list_query(**body.model_dump(include=set(LeadFilters.model_fields)), scope=s)
    rows = [
        {
            "lead_number": x.lead_number,
            "entry_date": x.entry_date,
            "prospect_name": x.prospect_name,
            "mobile": x.mobile,
            "email": x.email,
            "city": x.city,
            "opc_name": x.opc_name,
            "status": x.status,
            "follow_up_date": x.follow_up_date,
            "member_id": x.member_id,
        }
        for x in (await session.execute(stmt.limit(MAX_ROWS))).scalars()
    ]
    _log(session, "leads", fmt, len(rows), _filters(body), _kind(s))
    return _render(rows, fmt, "leads")


@router.post("/members")
async def export_members(
    body: MembersExport,
    session: SessionDep,
    scope: ScopeDep,
    user: User = Depends(require_permission("export.run", "member.view")),
) -> Response:
    fmt, s = body.fmt, _scope(user, scope)
    stmt = member_list_query(body, s)
    rows = []
    for m in (await session.execute(stmt.limit(MAX_ROWS))).scalars():
        a1 = m.applicants[0] if m.applicants else None
        rows.append(
            {
                "membership_number": m.membership_number,
                "status": m.status,
                "applicant1": a1.full_name if a1 else None,
                "mobile": a1.mobile if a1 else None,
                "email": m.email,
                "city": m.city,
                "purchase_date": m.purchase_date,
                "tenure_years": m.tenure_years,
                "first_year": m.first_year_of_use,
                "last_year": m.last_year_of_use,
                "nights_per_year": m.nights_per_year,
                "currency": m.currency,
                "total_price": m.total_price,
                "balance": m.balance,
                **{f"cf_{k}": v for k, v in (m.custom_fields or {}).items()},
            }
        )
    _log(session, "members", fmt, len(rows), _filters(body), _kind(s))
    return _render(rows, fmt, "members")


@router.post("/payments")
async def export_payments(
    body: PaymentsExport,
    session: SessionDep,
    scope: ScopeDep,
    user: User = Depends(require_permission("export.run", "finance.view")),
) -> Response:
    fmt, date_from, date_to = body.fmt, body.date_from, body.date_to
    payment_type, member_id = body.payment_type, body.member_id
    s = _scope(user, scope)
    stmt = select(Payment, Member.membership_number).join(Member, Member.id == Payment.member_id)
    if s is not None:
        stmt = stmt.where(by_member(s, Payment.member_id))
    if date_from:
        stmt = stmt.where(Payment.payment_date >= date_from)
    if date_to:
        stmt = stmt.where(Payment.payment_date <= date_to)
    if payment_type:
        stmt = stmt.where(Payment.payment_type_code == payment_type)
    if member_id:
        stmt = stmt.where(Payment.member_id == member_id)
    rows = [
        {
            "receipt_number": p.receipt_number,
            "membership_number": num,
            "payment_date": p.payment_date,
            "type": p.payment_type_code,
            "entry_kind": p.entry_kind,
            "base": p.base_amount,
            "gst_rate": p.gst_rate,
            "gst": p.gst_amount,
            "total": p.total_amount,
            "currency": p.currency,
            "reference": p.transaction_ref or p.cheque_number,
            "forfeited": p.is_forfeited,
        }
        for p, num in (await session.execute(stmt.order_by(Payment.payment_date).limit(MAX_ROWS))).all()
    ]
    _log(session, "payments", fmt, len(rows), _filters(body), _kind(s))
    return _render(rows, fmt, "payments")


@router.post("/reservations")
async def export_reservations(
    body: ReservationsExport,
    session: SessionDep,
    scope: ScopeDep,
    user: User = Depends(require_permission("export.run", "reservation.view")),
) -> Response:
    fmt, status, check_in_from, check_in_to = body.fmt, body.status, body.check_in_from, body.check_in_to
    s = _scope(user, scope)
    stmt = select(Reservation, Member.membership_number).join(Member, Member.id == Reservation.member_id)
    if s is not None:
        stmt = stmt.where(by_member(s, Reservation.member_id))
    if status:
        stmt = stmt.where(Reservation.status.in_(status))
    if check_in_from:
        stmt = stmt.where(Reservation.check_in >= check_in_from)
    if check_in_to:
        stmt = stmt.where(Reservation.check_in <= check_in_to)
    rows = [
        {
            "reservation_number": r.reservation_number,
            "membership_number": num,
            "status": r.status,
            "check_in": r.check_in,
            "check_out": r.check_out,
            "nights": r.nights,
            "entitlement_nights": r.entitlement_nights,
            "additional_paid_nights": r.additional_paid_nights,
            "season": r.season_code,
            "category": r.resort_category_code,
            "confirmation": r.confirmation_number,
        }
        for r, num in (await session.execute(stmt.limit(MAX_ROWS))).all()
    ]
    _log(session, "reservations", fmt, len(rows), _filters(body), _kind(s))
    return _render(rows, fmt, "reservations")


@router.post("/entitlement")
async def export_entitlement(
    body: EntitlementExport,
    session: SessionDep,
    scope: ScopeDep,
    user: User = Depends(require_permission("export.run", "entitlement.view")),
) -> Response:
    fmt, status = body.fmt, body.status
    s = _scope(user, scope)
    stmt = select(Member).where(Member.deleted_at.is_(None))
    if s is not None:
        stmt = stmt.where(by_member(s, Member.id))
    if status:
        stmt = stmt.where(Member.status.in_(status))
    rows = []
    today = today_ist()
    for m in (await session.execute(stmt.limit(20_000))).scalars():
        for v in await ent_service.view(session, m, today):
            rows.append(
                {
                    "membership_number": m.membership_number,
                    "year": v.year,
                    "allocated": v.allocated,
                    "bonus": v.bonus,
                    "saved_in": v.saved_in,
                    "used": v.used,
                    "on_hold": v.on_hold,
                    "credited_back": v.credited_back,
                    "expired": v.expired,
                    "borrowed_out": v.borrowed_out,
                    "remaining": v.remaining,
                }
            )
    _log(session, "entitlement", fmt, len(rows), _filters(body), _kind(s))
    return _render(rows, fmt, "entitlement")


@router.post("/activity-log")
async def export_activity(
    body: ActivityExport, session: SessionDep, user: User = Depends(require_permission("export.run"))
) -> Response:
    if "auditlog.view" not in user.permission_codes():
        raise Forbidden("Permission auditlog.view is required", code="PermissionDenied")
    fmt = body.fmt
    q = activity_query(
        body.user_id, body.date_from, body.date_to, body.action, body.entity_type, body.entity_id, body.member_id
    )
    rows = [
        {
            "seq": r.seq,
            "occurred_at": r.occurred_at,
            "username": r.username,
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_ref": r.entity_ref,
            "summary": r.summary,
            "changes": r.changes,
            "ip": r.ip,
            "hash": r.hash,
        }
        for r in (await session.execute(q.order_by("seq").limit(MAX_ROWS))).scalars()
    ]
    _log(session, "activity_log", fmt, len(rows), _filters(body))
    return _render(rows, fmt, "activity-log")
