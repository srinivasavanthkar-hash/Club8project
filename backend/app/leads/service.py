from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import Select, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import Company
from app.audit import service as audit
from app.auth.models import User
from app.core.errors import Conflict, RuleViolation
from app.core.repository import get_or_404
from app.core.scope import Scope, company_ids, lead_filter
from app.core.sequences import lead_number
from app.core.state_machine import lead_sm
from app.core.timeutil import now_utc, today_ist
from app.core.validators import normalize_email, normalize_name
from app.leads.models import Lead, LeadNote, LeadStatusHistory
from app.leads.schemas import LeadIn, LeadPatch, StatusIn
from app.members import duplicates

READ_ONLY_AFTER_CONVERSION = {"prospect_name", "mobile", "email", "member_id", "status"}


async def default_company(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID | None:
    """The company a new lead gets when none is chosen: the one the salesperson (or, without one, the user saving
    the lead) is linked to, if exactly one. The form pre-fills the same (GET /leads/default-company)."""
    ids = await company_ids(session, user_id)
    return next(iter(ids)) if len(ids) == 1 else None


async def create(session: AsyncSession, data: LeadIn, user: User) -> Lead:
    matches = await duplicates.check(
        session,
        names_dobs=[(data.prospect_name, None)],
        mobiles=[data.mobile, data.whatsapp or ""],
        email=data.email,
        pans=[],
    )
    override = await duplicates.enforce(
        session, matches, data.duplicate_override_reason, user, "lead.duplicate_override"
    )
    entry = data.entry_date or today_ist()
    company_id = data.company_id or await default_company(session, data.salesperson_id or user.id)
    if company_id is None:
        raise RuleViolation("Choose the company (brand) this lead is for.", code="LeadCompanyRequired")
    if await session.get(Company, company_id) is None:
        raise RuleViolation("Unknown company.", code="UnknownCompany")
    lead = Lead(
        company_id=company_id,
        lead_number=await lead_number(session, entry.year),
        entry_date=entry,
        prospect_name=data.prospect_name.strip(),
        name_norm=normalize_name(data.prospect_name),
        mobile=data.mobile,
        whatsapp=data.whatsapp,
        whatsapp_same_as_mobile=data.whatsapp_same_as_mobile,
        email=normalize_email(data.email),
        city=data.city,
        venue_id=data.venue_id,
        source_id=data.source_id,
        opc_name=data.opc_name,
        salesperson_id=data.salesperson_id,
        follow_up_date=data.follow_up_date,
        status="NEW",
        duplicate_override_reason=override,
        created_by=user.id,
        updated_by=user.id,
    )
    session.add(lead)
    await session.flush()
    session.add(LeadStatusHistory(lead_id=lead.id, from_status=None, to_status="NEW", changed_by=user.id))
    if data.note:
        session.add(LeadNote(lead_id=lead.id, note=data.note, created_by=user.id))
    if override:
        audit.record(
            session,
            "DUPLICATE_OVERRIDE",
            f"Lead {lead.lead_number} saved despite probable duplicate: {override}",
            entity_type="leads",
            entity_id=lead.id,
            entity_ref=lead.lead_number,
            changes={"matches": [m.ref for m in matches]},
        )
    await session.refresh(lead, ["notes"])
    return lead


async def update(session: AsyncSession, lead_id: uuid.UUID, data: LeadPatch, user: User) -> Lead:
    lead = await get_or_404(session, Lead, lead_id, label="Lead")
    if lead.version != data.version:
        raise Conflict("Lead was modified by someone else. Reload and retry.", code="VersionConflict")
    changes = data.model_dump(exclude_unset=True, exclude={"version"})
    if "company_id" in changes:
        if changes["company_id"] is None:
            raise RuleViolation("A lead needs a company: choose another one instead.", code="LeadCompanyRequired")
        if await session.get(Company, changes["company_id"]) is None:
            raise RuleViolation("Unknown company.", code="UnknownCompany")
    if lead.status == "CONVERTED" and READ_ONLY_AFTER_CONVERSION & changes.keys():
        raise RuleViolation("Converted leads are read-only for identity and conversion fields", code="LeadConverted")
    if changes.get("whatsapp_same_as_mobile"):
        changes["whatsapp"] = changes.get("mobile", lead.mobile)
    for k, v in changes.items():
        setattr(lead, k, normalize_email(v) if k == "email" else v)
    if "prospect_name" in changes:
        lead.name_norm = normalize_name(lead.prospect_name)
    lead.updated_by = user.id
    await session.flush()
    return lead


async def change_status(session: AsyncSession, lead_id: uuid.UUID, data: StatusIn, user: User) -> Lead:
    lead = await get_or_404(session, Lead, lead_id, for_update=True, label="Lead")
    if data.status == "CONVERTED":
        raise RuleViolation("Use the Convert-to-member action to convert a lead", code="UseConversion")
    lead_sm.check(lead.status, data.status)
    if data.status == "PRESENTATION_SCHEDULED":
        if data.presentation_at is None:
            raise RuleViolation("Presentation date and time are required", code="PresentationAt")
        lead.presentation_at = data.presentation_at
    old = lead.status
    lead.status = data.status
    lead.updated_by = user.id
    session.add(
        LeadStatusHistory(lead_id=lead.id, from_status=old, to_status=data.status, changed_by=user.id, note=data.note)
    )
    audit.record(
        session,
        "STATUS_CHANGE",
        f"Lead {lead.lead_number}: {old} -> {data.status}",
        entity_type="leads",
        entity_id=lead.id,
        entity_ref=lead.lead_number,
        changes={"status": [old, data.status]},
    )
    await session.flush()
    return lead


async def add_note(session: AsyncSession, lead_id: uuid.UUID, note: str, user: User) -> LeadNote:
    lead = await get_or_404(session, Lead, lead_id, label="Lead")
    n = LeadNote(lead_id=lead.id, note=note, created_by=user.id)
    session.add(n)
    await session.flush()
    return n


def list_query(
    *,
    q: str | None,
    status: list[str] | None,
    venue_id: uuid.UUID | None,
    opc: str | None,
    salesperson_id: uuid.UUID | None,
    date_from: date | None,
    date_to: date | None,
    follow_up_due: bool,
    company_id: uuid.UUID | None = None,
    scope: Scope | None,
) -> Select[Any]:
    """scope=None only for a full export by a user with export.all."""
    stmt = select(Lead).where(Lead.deleted_at.is_(None))
    if scope is not None:
        stmt = stmt.where(lead_filter(scope))
    if company_id:
        stmt = stmt.where(Lead.company_id == company_id)
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(Lead.name_norm.like(like), Lead.lead_number.ilike(like), Lead.mobile.like(like), Lead.email.ilike(like))
        )
    if status:
        stmt = stmt.where(Lead.status.in_(status))
    if venue_id:
        stmt = stmt.where(Lead.venue_id == venue_id)
    if opc:
        stmt = stmt.where(Lead.opc_name.ilike(f"%{opc}%"))
    if salesperson_id:
        stmt = stmt.where(Lead.salesperson_id == salesperson_id)
    if date_from:
        stmt = stmt.where(Lead.entry_date >= date_from)
    if date_to:
        stmt = stmt.where(Lead.entry_date <= date_to)
    if follow_up_due:
        stmt = stmt.where(Lead.follow_up_date <= today_ist(), Lead.status.notin_(["CONVERTED", "NOT_INTERESTED"]))
    return stmt


async def follow_up_dashboard(session: AsyncSession, scope: Scope) -> list[dict[str, Any]]:
    today = today_ist()
    rows = (
        await session.execute(
            select(
                Lead.salesperson_id,
                User.full_name,
                Lead.follow_up_date,
                Lead.id,
                Lead.lead_number,
                Lead.prospect_name,
                Lead.status,
            )
            .join(User, User.id == Lead.salesperson_id, isouter=True)
            .where(
                Lead.deleted_at.is_(None),
                lead_filter(scope),
                Lead.follow_up_date <= today,
                Lead.status.notin_(["CONVERTED", "NOT_INTERESTED"]),
            )
            .order_by(User.full_name, Lead.follow_up_date)
        )
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for sp_id, sp_name, fu, lid, num, name, st in rows:
        k = str(sp_id) if sp_id else "unassigned"
        b = out.setdefault(
            k, {"salesperson_id": sp_id, "salesperson": sp_name or "Unassigned", "due_today": [], "overdue": []}
        )
        (b["due_today"] if fu == today else b["overdue"]).append(
            {"id": lid, "lead_number": num, "prospect_name": name, "status": st, "follow_up_date": fu}
        )
    return list(out.values())


def mark_converted(lead: Lead, member_id: uuid.UUID, user: User, session: AsyncSession) -> None:
    lead_sm.check(lead.status, "CONVERTED")
    old = lead.status
    lead.status = "CONVERTED"
    lead.member_id = member_id
    lead.converted_at = now_utc()
    lead.updated_by = user.id
    session.add(
        LeadStatusHistory(
            lead_id=lead.id, from_status=old, to_status="CONVERTED", changed_by=user.id, note="Converted to member"
        )
    )
