"""Record-level access: which members and leads a user may see (docs/DECISIONS.md D-ACC-1).

One rule, used by every list, search, dashboard widget, export, member page, tab and record opened by its own id:

* **All records** (`ALL`): everything.
* **Own company only** (`COMPANY`): members of the companies linked to the user, and leads for those companies.
* **Own team** (`TEAM`): the user's own records and those of everyone below them in "Reports to" (direct and
  indirect): members whose relationship manager or team manager is one of them, leads whose salesperson or creator is
  one of them.
* **Own records only** (`OWN`): members whose relationship manager is the user, leads whose salesperson or creator is
  the user.

A lead without a company is visible only to its salesperson, that person's reporting chain (the people above them) and
"All records" users, whatever the viewer's scope.

The scope belongs to the role; a user with several roles gets the widest (ALL > COMPANY > TEAM > OWN). Something
outside the scope is reported as "not found", never "forbidden", so its existence is not revealed.

Routes use `ScopeDep` for lists, and the `*Id` path dependencies below for records opened by id. The route test
(tests/unit/test_record_scope_routes.py) fails on any route that touches records without one of them.
"""

from __future__ import annotations

import inspect
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import ColumnElement, Select, and_, false, or_, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import RECORD_SCOPES, User, user_companies
from app.core.deps import CurrentUser, SessionDep
from app.core.errors import NotFound

WIDTH = {s: len(RECORD_SCOPES) - i for i, s in enumerate(RECORD_SCOPES)}  # ALL widest


@dataclass(frozen=True)
class Scope:
    kind: str
    user_id: uuid.UUID
    companies: frozenset[uuid.UUID] = field(default_factory=frozenset)
    chain: frozenset[uuid.UUID] = field(default_factory=frozenset)  # the user and everyone below them

    @property
    def all(self) -> bool:
        return self.kind == "ALL"


def role_scope(user: User) -> str:
    """The widest scope among the user's roles. No role: own records only (such a user has no permissions anyway)."""
    kinds = [r.record_scope for r in user.roles]
    return max(kinds, key=lambda k: WIDTH[k]) if kinds else "OWN"


async def reports_below(session: AsyncSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    """Everyone who reports to the user, directly or indirectly. UNION (not UNION ALL) stops at a cycle."""
    rows = await session.execute(
        text(
            "WITH RECURSIVE below(id) AS ("
            " SELECT id FROM users WHERE reports_to_id = :u"
            " UNION SELECT u.id FROM users u JOIN below b ON u.reports_to_id = b.id"
            ") SELECT id FROM below"
        ),
        {"u": user_id},
    )
    return {r[0] for r in rows} - {user_id}


async def company_ids(session: AsyncSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    rows = await session.execute(select(user_companies.c.company_id).where(user_companies.c.user_id == user_id))
    return {r[0] for r in rows}


async def scope_for(session: AsyncSession, user: User) -> Scope:
    kind = role_scope(user)
    if kind == "ALL":
        return Scope("ALL", user.id)
    chain = frozenset({user.id} | await reports_below(session, user.id))
    return Scope(kind, user.id, frozenset(c.id for c in user.companies), chain)


async def get_scope(user: CurrentUser, session: SessionDep) -> Scope:
    return await scope_for(session, user)


ScopeDep = Annotated[Scope, Depends(get_scope)]


# ---------------------------------------------------------------- the rule, as SQL
def member_filter(s: Scope) -> ColumnElement[bool]:
    from app.members.models import Member

    if s.kind == "ALL":
        return true()
    if s.kind == "COMPANY":
        return Member.company_id.in_(s.companies) if s.companies else false()
    if s.kind == "TEAM":
        return or_(Member.relationship_manager_id.in_(s.chain), Member.team_manager_id.in_(s.chain))
    return Member.relationship_manager_id == s.user_id


def lead_filter(s: Scope) -> ColumnElement[bool]:
    from app.leads.models import Lead

    if s.kind == "ALL":
        return true()
    if s.kind == "COMPANY":
        no_company = and_(Lead.company_id.is_(None), Lead.salesperson_id.in_(s.chain))
        return or_(Lead.company_id.in_(s.companies), no_company) if s.companies else no_company
    if s.kind == "TEAM":
        return or_(Lead.salesperson_id.in_(s.chain), Lead.created_by.in_(s.chain))
    return or_(Lead.salesperson_id == s.user_id, Lead.created_by == s.user_id)


def visible_members(s: Scope) -> Select[Any]:
    """The ids of the members the user may see, for `X.member_id.in_(...)`."""
    from app.members.models import Member

    return select(Member.id).where(member_filter(s))


def by_member(s: Scope, member_col: Any) -> ColumnElement[bool]:
    """A condition on any table with a member_id column: true for every row under ALL."""
    return true() if s.all else member_col.in_(visible_members(s))


async def can_see_member(session: AsyncSession, s: Scope, member_id: uuid.UUID | None) -> bool:
    if s.all:
        return True
    if member_id is None:
        return False
    from app.members.models import Member

    return (
        await session.execute(select(Member.id).where(Member.id == member_id, member_filter(s)))
    ).first() is not None


async def ensure_member(session: AsyncSession, s: Scope, member_id: uuid.UUID | None) -> None:
    if not await can_see_member(session, s, member_id):
        raise NotFound("Member not found")


async def visible_ids(session: AsyncSession, s: Scope, kind: str, ids: Iterable[str | None]) -> set[str]:
    """Of these member or lead ids, the ones the user may open (duplicate warnings use it)."""
    wanted = [uuid.UUID(i) for i in ids if i]
    if s.all:
        return {str(i) for i in wanted}
    if not wanted:
        return set()
    from app.leads.models import Lead
    from app.members.models import Member

    if kind == "MEMBER":
        rows = await session.execute(select(Member.id).where(Member.id.in_(wanted), member_filter(s)))
    else:
        rows = await session.execute(select(Lead.id).where(Lead.id.in_(wanted), lead_filter(s)))
    return {str(r[0]) for r in rows}


# ---------------------------------------------------------------- records opened by their own id
def _guard(param: str, label: str, query: Callable[[uuid.UUID, Scope], Select[Any]]) -> Any:
    """A path dependency: takes `param` from the URL, raises "not found" when the record is outside the user's scope,
    and returns the id. Under ALL it costs nothing (the route's own lookup still reports a missing record)."""

    async def dep(**kw: Any) -> uuid.UUID:
        rid: uuid.UUID = kw[param]
        s: Scope = kw["scope"]
        if not s.all and (await kw["session"].execute(query(rid, s))).first() is None:
            raise NotFound(f"{label} not found")
        return rid

    dep.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        [
            inspect.Parameter(param, inspect.Parameter.KEYWORD_ONLY, annotation=uuid.UUID),
            inspect.Parameter("scope", inspect.Parameter.KEYWORD_ONLY, annotation=ScopeDep),
            inspect.Parameter("session", inspect.Parameter.KEYWORD_ONLY, annotation=SessionDep),
        ]
    )
    dep.__name__ = f"scoped_{param}"
    return Annotated[uuid.UUID, Depends(dep)]


def _via_member(model_path: str) -> Callable[[uuid.UUID, Scope], Select[Any]]:
    def q(rid: uuid.UUID, s: Scope) -> Select[Any]:
        model = _model(model_path)
        return select(model.id).where(model.id == rid, model.member_id.in_(visible_members(s)))

    return q


def _model(path: str) -> Any:
    import importlib

    mod, name = path.rsplit(".", 1)
    return getattr(importlib.import_module(mod), name)


def _member_q(rid: uuid.UUID, s: Scope) -> Select[Any]:
    from app.members.models import Member

    return select(Member.id).where(Member.id == rid, member_filter(s))


def _lead_q(rid: uuid.UUID, s: Scope) -> Select[Any]:
    from app.leads.models import Lead

    return select(Lead.id).where(Lead.id == rid, lead_filter(s))


def _kyc_q(rid: uuid.UUID, s: Scope) -> Select[Any]:
    from app.members.models import ApplicantKyc, MemberApplicant

    return (
        select(ApplicantKyc.id)
        .join(MemberApplicant, MemberApplicant.id == ApplicantKyc.applicant_id)
        .where(ApplicantKyc.id == rid, MemberApplicant.member_id.in_(visible_members(s)))
    )


MemberId = _guard("member_id", "Member", _member_q)
LeadId = _guard("lead_id", "Lead", _lead_q)
KycId = _guard("kyc_id", "ID record", _kyc_q)
PaymentId = _guard("payment_id", "Payment", _via_member("app.finance.models.Payment"))
InstalmentId = _guard("instalment_id", "Instalment", _via_member("app.finance.models.ScheduleInstalment"))
ReservationId = _guard("reservation_id", "Reservation", _via_member("app.reservations.models.Reservation"))
EmailId = _guard("email_id", "Email", _via_member("app.correspondence.models.Email"))
CallId = _guard("call_id", "Call", _via_member("app.correspondence.models.Call"))
DocumentId = _guard("doc_id", "Document", _via_member("app.correspondence.models.Document"))
