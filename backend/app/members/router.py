import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, select

from app.audit.models import RecordVersion
from app.auth.models import User
from app.core.db import TransactionalRoute
from app.core.deps import SessionDep, require_permission
from app.core.errors import NotFound
from app.core.repository import get_or_404, paginate
from app.core.schemas import Page, PageParams, SearchText, StrList
from app.core.scope import KycId, LeadId, MemberId, Scope, ScopeDep, can_see_member, lead_filter, member_filter
from app.leads.models import Lead
from app.members import duplicates, service
from app.members.models import Member, MemberApplicant, MemberStatusHistory
from app.members.schemas import (
    ApprovalCheck,
    KycReveal,
    MemberIn,
    MemberListItem,
    MemberOut,
    MemberPatch,
    StatusIn,
)
from app.search.service import member_search_clause

router = APIRouter(route_class=TransactionalRoute, tags=["members"])
SORTABLE = {
    "membership_number": Member.membership_number,
    "purchase_date": Member.purchase_date,
    "status": Member.status,
    "city": Member.city,
}


def _item(m: Member) -> MemberListItem:
    a1 = next((a for a in m.applicants if a.position == 1), None)
    return MemberListItem(
        id=m.id,
        membership_number=m.membership_number,
        status=m.status,
        company_id=m.company_id,
        email=m.email,
        city=m.city,
        purchase_date=m.purchase_date,
        applicant_name=a1.full_name if a1 else None,
        mobile=a1.mobile if a1 else None,
    )


class MemberFilters(BaseModel):
    """Members list and export filters. Sent in a POST body, never in the URL (D-PRIV-2)."""

    model_config = ConfigDict(extra="forbid")

    q: SearchText = None  # number, name, mobile or email
    status: StrList = None
    company_id: uuid.UUID | None = None
    relationship_manager_id: uuid.UUID | None = None
    purchase_from: date | None = None
    purchase_to: date | None = None
    custom_field: str | None = Field(None, max_length=200, description="key=value, matches custom fields")


class MemberSearch(MemberFilters, PageParams):
    pass


def member_list_query(f: MemberFilters, scope: Scope | None) -> Select[Any]:
    """`scope=None` only for a full export by a user with export.all."""
    stmt = select(Member).where(Member.deleted_at.is_(None))
    if scope is not None:
        stmt = stmt.where(member_filter(scope))
    if f.q:
        stmt = stmt.where(member_search_clause(f.q))
    if f.status:
        stmt = stmt.where(Member.status.in_(f.status))
    if f.company_id:
        stmt = stmt.where(Member.company_id == f.company_id)
    if f.relationship_manager_id:
        stmt = stmt.where(Member.relationship_manager_id == f.relationship_manager_id)
    if f.purchase_from:
        stmt = stmt.where(Member.purchase_date >= f.purchase_from)
    if f.purchase_to:
        stmt = stmt.where(Member.purchase_date <= f.purchase_to)
    if f.custom_field and "=" in f.custom_field:
        k, v = f.custom_field.split("=", 1)
        stmt = stmt.where(Member.custom_fields.contains({k: v}))
    return stmt


@router.post("/members/search", response_model=Page[MemberListItem])
async def search_members(
    body: MemberSearch, session: SessionDep, scope: ScopeDep, _: User = Depends(require_permission("member.view"))
) -> Page[MemberListItem]:
    """The members list: filters, paging and sort in the body (POST, so typed names and numbers stay out of URLs)."""
    items, total = await paginate(
        session, member_list_query(body, scope), body, SORTABLE, [Member.purchase_date.desc()]
    )
    return Page(items=[_item(m) for m in items], total=total, page=body.page, page_size=body.page_size)


class ReassignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_user_id: uuid.UUID
    to_user_id: uuid.UUID
    member_ids: list[uuid.UUID] | None = Field(None, max_length=5000)  # None: all of from_user's members
    reason: str = Field(min_length=5, max_length=500)


@router.post("/members/reassign")
async def reassign(
    body: ReassignIn, session: SessionDep, scope: ScopeDep, user: User = Depends(require_permission("member.reassign"))
) -> dict[str, Any]:
    """Bulk hand-over to another relationship manager, within the user's own record scope (D-ACC-1)."""
    moved = await service.reassign(
        session, scope, body.from_user_id, body.to_user_id, body.member_ids, body.reason.strip(), user
    )
    return {"count": len(moved), "membership_numbers": [m.membership_number for m in moved]}


@router.post("/members", response_model=MemberOut, status_code=201)
async def create_member(
    body: MemberIn, session: SessionDep, user: User = Depends(require_permission("member.create"))
) -> MemberOut:
    return MemberOut.model_validate(await service.create(session, body, user))


@router.get("/members/number-series")
async def number_series(
    session: SessionDep,
    company_id: uuid.UUID,
    purchase_date: date,
    venue_id: uuid.UUID | None = None,
    home_property_id: uuid.UUID | None = None,
    _: User = Depends(require_permission("member.create")),
) -> dict[str, Any]:
    """Membership number series that fit a new member (company, sales venue, home property, purchase date), most
    specific first, and the one to pre-select (null when none fits or two are equally specific)."""
    fits = await service.fitting_series(session, company_id, venue_id, home_property_id, purchase_date)
    default = service.default_series(fits)
    return {
        "items": [
            {
                "id": s.id,
                "prefix": s.prefix,
                "next_number": s.next_number,
                "venue_id": s.venue_id,
                "property_id": s.property_id,
                "to_be_confirmed": s.to_be_confirmed,
            }
            for s in fits
        ],
        "default_id": default.id if default else None,
    }


@router.get("/leads/{lead_id}/conversion-prefill")
async def prefill(
    lead_id: LeadId, session: SessionDep, _: User = Depends(require_permission("lead.convert"))
) -> dict[str, Any]:
    return service.prefill_from_lead(await get_or_404(session, Lead, lead_id, label="Lead"))


@router.post("/leads/{lead_id}/convert", response_model=MemberOut, status_code=201)
async def convert(
    lead_id: LeadId,
    body: MemberIn,
    session: SessionDep,
    user: User = Depends(require_permission("lead.convert", "member.create")),
) -> MemberOut:
    return MemberOut.model_validate(await service.convert_lead(session, lead_id, body, user))


class DuplicateCheckIn(BaseModel):
    names: list[str] = []
    dobs: list[date | None] = []
    mobiles: list[str] = []
    email: str | None = None
    pans: list[str] = []


@router.post("/duplicates/check")
async def duplicate_check(
    body: DuplicateCheckIn, session: SessionDep, scope: ScopeDep, _: User = Depends(require_permission("lead.view"))
) -> list[dict[str, Any]]:
    """Checks across all records; a match outside the user's scope shows only its kind and reasons."""
    dobs = body.dobs + [None] * (len(body.names) - len(body.dobs))
    matches = await duplicates.check(
        session,
        names_dobs=list(zip(body.names, dobs, strict=False)),
        mobiles=body.mobiles,
        email=body.email,
        pans=body.pans,
    )
    return await duplicates.describe(session, scope, matches)


@router.get("/members/{member_id}", response_model=MemberOut)
async def get_member(
    member_id: MemberId, session: SessionDep, _: User = Depends(require_permission("member.view"))
) -> MemberOut:
    return MemberOut.model_validate(await get_or_404(session, Member, member_id, label="Member"))


@router.patch("/members/{member_id}", response_model=MemberOut)
async def update_member(
    member_id: MemberId,
    body: MemberPatch,
    session: SessionDep,
    user: User = Depends(require_permission("member.update")),
) -> MemberOut:
    return MemberOut.model_validate(await service.update(session, member_id, body, user))


@router.get("/members/{member_id}/approval-check", response_model=ApprovalCheck)
async def approval_check(
    member_id: MemberId, session: SessionDep, _: User = Depends(require_permission("member.view"))
) -> ApprovalCheck:
    m = await get_or_404(session, Member, member_id, label="Member")
    b = await service.approval_blockers(session, m) if m.status == "PENDING_APPROVAL" else [f"Status is {m.status}"]
    return ApprovalCheck(can_approve=not b, blockers=b)


class ApproveIn(BaseModel):
    comments: str | None = None


@router.post("/members/{member_id}/approve", response_model=MemberOut)
async def approve(
    member_id: MemberId,
    body: ApproveIn,
    session: SessionDep,
    user: User = Depends(require_permission("member.approve")),
) -> MemberOut:
    return MemberOut.model_validate(await service.approve(session, member_id, user, body.comments))


@router.post("/members/{member_id}/status", response_model=MemberOut)
async def change_status(
    member_id: MemberId,
    body: StatusIn,
    session: SessionDep,
    user: User = Depends(require_permission("member.status.change")),
) -> MemberOut:
    return MemberOut.model_validate(await service.change_status(session, member_id, body.to_status, body.reason, user))


@router.get("/members/{member_id}/status-history")
async def status_history(
    member_id: MemberId, session: SessionDep, _: User = Depends(require_permission("member.view"))
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(MemberStatusHistory)
            .where(MemberStatusHistory.member_id == member_id)
            .order_by(MemberStatusHistory.changed_at)
        )
    ).scalars()
    return [
        {"from": r.from_status, "to": r.to_status, "at": r.changed_at, "by": r.changed_by, "reason": r.reason}
        for r in rows
    ]


@router.post("/kyc/{kyc_id}/reveal", response_model=KycReveal)
async def reveal(
    kyc_id: KycId, session: SessionDep, user: User = Depends(require_permission("kyc.view_full"))
) -> KycReveal:
    t, v = await service.reveal_kyc(session, kyc_id, user)
    return KycReveal(id_type=t, value=v)


@router.get("/history/{table}/{record_id}")
async def record_history(
    table: str,
    record_id: str,
    session: SessionDep,
    scope: ScopeDep,
    _: User = Depends(require_permission("member.view")),
) -> list[dict[str, Any]]:
    """Correction history of any business record: old/new values, who, when, reason. Outside "All records", only
    the history of a member's records (or a lead) the user may see; anything else is "not found"."""
    if not scope.all:
        ok: bool
        if table == "leads":
            ok = (
                await session.execute(select(Lead.id).where(Lead.id == _uuid_or_none(record_id), lead_filter(scope)))
            ).first() is not None
        else:
            mids = {
                r[0]
                for r in await session.execute(
                    select(RecordVersion.member_id)
                    .where(RecordVersion.table_name == table, RecordVersion.record_id == record_id)
                    .distinct()
                )
            }
            ok = len(mids) == 1 and await can_see_member(session, scope, next(iter(mids)))
        if not ok:
            raise NotFound("Record not found")
    rows = (
        await session.execute(
            select(RecordVersion)
            .where(RecordVersion.table_name == table, RecordVersion.record_id == record_id)
            .order_by(RecordVersion.id)
        )
    ).scalars()
    return [
        {
            "operation": r.operation,
            "changed_at": r.changed_at,
            "changed_by": r.changed_by,
            "reason": r.reason,
            "old": r.old_values,
            "new": r.new_values,
        }
        for r in rows
    ]


@router.get("/members/{member_id}/history")
async def member_history(
    member_id: MemberId, session: SessionDep, _: User = Depends(require_permission("member.view"))
) -> list[dict[str, Any]]:
    """History tab: every versioned change to this member and its child records."""
    rows = (
        await session.execute(
            select(RecordVersion)
            .where(RecordVersion.member_id == member_id)
            .order_by(RecordVersion.id.desc())
            .limit(1000)
        )
    ).scalars()
    return [
        {
            "table": r.table_name,
            "record_id": r.record_id,
            "operation": r.operation,
            "changed_at": r.changed_at,
            "changed_by": r.changed_by,
            "reason": r.reason,
            "old": r.old_values,
            "new": r.new_values,
        }
        for r in rows
    ]


def _uuid_or_none(v: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(v)
    except ValueError:
        return None


__all__ = ["MemberApplicant", "router"]
