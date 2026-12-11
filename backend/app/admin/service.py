"""Master-data service: generic CRUD + effective-dated rate rules + users/roles."""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, create_model
from sqlalchemy import Integer, cast, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import models as m
from app.audit import service as audit
from app.auth.models import RECORD_SCOPE_LABELS, RECORD_SCOPES, Permission, Role, User
from app.auth.policy import policy_problems, remember
from app.auth.recovery import TemporaryPassword, issue_temporary_password
from app.core.errors import Conflict, NotFound, OverrideRequired, RuleViolation
from app.core.security import hash_password
from app.core.settings_store import REMOVED_SETTINGS, SETTING_CHOICES, get_setting
from app.core.timeutil import fmt_date
from app.finance.domain import asf_rate_cap_check

# slug -> model. Every table here is editable in the admin UI (permission admin.masterdata or admin.rates).
MASTER: dict[str, type[Any]] = {
    "companies": m.Company,
    "resort-categories": m.ResortCategory,
    "seasons": m.Season,
    "season-calendar": m.SeasonCalendar,
    "unit-types": m.UnitType,
    "products": m.Product,
    "custom-fields": m.ProductCustomField,
    "joining-offer-types": m.JoiningOfferType,
    "tax-rates": m.TaxRate,
    "asf-rates": m.AsfRate,
    "deduction-matrix": m.DeductionMatrix,
    "cancellation-tiers": m.CancellationTier,
    "payment-types": m.PaymentType,
    "payment-methods": m.PaymentMethod,
    "currencies": m.Currency,
    "document-types": m.DocumentType,
    "venues": m.Venue,
    "lead-sources": m.LeadSource,
    "destinations": m.Destination,
    "properties": m.Property,
    "reasons": m.Reason,
    "holidays": m.HolidayCalendar,
    "statuses": m.StatusDefinition,
    "settings": m.SystemSetting,
    "letter-templates": m.LetterTemplate,
    "number-series": m.MembershipNumberSeries,
}
RATE_TABLES = {"tax-rates", "asf-rates", "deduction-matrix", "cancellation-tiers", "settings"}
SYSTEM_COLS = {"id", "version", "created_at", "updated_at", "created_by", "updated_by"}

_schemas: dict[tuple[str, bool], type[BaseModel]] = {}


def schema_for(slug: str, partial: bool = False) -> type[BaseModel]:
    key = (slug, partial)
    if key in _schemas:
        return _schemas[key]
    model = MASTER[slug]
    fields: dict[str, Any] = {}
    for col in model.__table__.columns:
        if col.name in SYSTEM_COLS:
            continue
        try:
            py = col.type.python_type
        except NotImplementedError:
            py = Any
        if col.name in ("value", "options", "allowed_next", "allowed_tenures"):
            py = Any
        optional = partial or col.nullable or col.default is not None or col.server_default is not None
        fields[col.name] = ((py | None) if optional else py, None if optional else ...)
    cfg = ConfigDict(extra="forbid")
    _schemas[key] = create_model(
        f"{slug.title().replace('-', '')}{'Patch' if partial else 'In'}", __config__=cfg, **fields
    )
    return _schemas[key]


def to_dict(obj: Any) -> dict[str, Any]:
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


async def list_items(session: AsyncSession, slug: str, include_inactive: bool) -> list[Any]:
    model = MASTER[slug]
    stmt = select(model)
    if not include_inactive and hasattr(model, "is_active"):
        stmt = stmt.where(model.is_active.is_(True))
    order = [
        getattr(model, c)
        for c in ("sort_order", "code", "effective_from", "key", "start_date", "holiday_date", "prefix")
        if hasattr(model, c)
    ]
    return list((await session.execute(stmt.order_by(*order))).scalars())


async def _asf_checks(
    session: AsyncSession, data: dict[str, Any], can_override: bool, override_reason: str | None
) -> list[str]:
    prev = (
        await session.execute(
            select(m.AsfRate)
            .where(
                m.AsfRate.unit_type_id == data["unit_type_id"],
                m.AsfRate.company_id.is_(data.get("company_id"))
                if data.get("company_id") is None
                else m.AsfRate.company_id == data["company_id"],
                m.AsfRate.effective_from < data["effective_from"],
            )
            .order_by(m.AsfRate.effective_from.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    cap = Decimal(str(await get_setting(session, "asf.annual_cap_percent")))
    warning = asf_rate_cap_check(prev.amount if prev else None, Decimal(str(data["amount"])), cap)
    if warning:
        if not override_reason:
            raise OverrideRequired(warning, code="AsfCapExceeded")
        if not can_override:
            raise RuleViolation(
                "Permission admin.rates.override_cap is required to exceed the cap", code="AsfCapPermission"
            )
        data["override_reason"] = override_reason
    if prev and prev.effective_to is None:
        prev.effective_to = data["effective_from"] - timedelta(days=1)
    return [warning] if warning else []


async def _close_previous(session: AsyncSession, model: type[Any], data: dict[str, Any], match: list[str]) -> None:
    """Effective-dated tables: close the currently-open row(s) with the same key."""
    if "effective_from" not in data:
        return
    stmt = select(model).where(model.effective_to.is_(None), model.effective_from < data["effective_from"])
    for col in match:
        v = data.get(col)
        stmt = stmt.where(getattr(model, col).is_(None) if v is None else getattr(model, col) == v)
    for row in (await session.execute(stmt)).scalars():
        row.effective_to = data["effective_from"] - timedelta(days=1)


def _check(slug: str, row: dict[str, Any]) -> None:
    """Plain-language checks on the whole row (new values over the current ones on an update)."""

    def bad(msg: str, code: str) -> None:
        raise RuleViolation(msg, code=code)

    ef, et = row.get("effective_from"), row.get("effective_to")
    if ef is not None and et is not None and et < ef:
        bad("'Effective to' must be on or after 'Effective from'.", "EffectiveDates")
    if slug == "season-calendar" and row.get("start_date") and row.get("end_date"):
        if row["end_date"] < row["start_date"]:
            bad("The last day must be on or after the first day.", "SeasonDates")
    if slug == "cancellation-tiers":
        if row.get("max_days") is not None and row.get("min_days") is not None and row["max_days"] < row["min_days"]:
            bad("'To' days must be the same as or more than 'From' days.", "TierBounds")
        if row.get("credit_percent") is not None and not (0 <= Decimal(str(row["credit_percent"])) <= 100):
            bad("Nights credited back must be between 0 and 100%.", "TierPercent")
    if slug == "tax-rates" and row.get("rate_percent") is not None:
        if not (0 <= Decimal(str(row["rate_percent"])) <= 100):
            bad("The rate must be between 0 and 100%.", "TaxPercent")
    if slug == "deduction-matrix" and row.get("multiplier") is not None and Decimal(str(row["multiplier"])) <= 0:
        bad("Nights deducted per night stayed must be more than 0.", "Multiplier")
    if slug == "asf-rates" and row.get("amount") is not None and Decimal(str(row["amount"])) < 0:
        bad("The ASF amount cannot be negative.", "AsfAmount")
    if slug == "number-series":
        prefix = row.get("prefix")
        if prefix is not None and not re.fullmatch(r"[A-Z0-9]{2,10}", prefix):
            bad("The prefix is 2 to 10 capital letters or digits, e.g. MSMC8.", "SeriesPrefix")
        if row.get("next_number") is not None and int(row["next_number"]) < 1:
            bad("The next number must be 1 or more.", "SeriesNextNumber")
        af, at = row.get("active_from"), row.get("active_to")
        if af is not None and at is not None and at < af:
            bad("'Active to' must be on or after 'Active from'.", "SeriesDates")
    if slug == "settings" and row.get("key") in REMOVED_SETTINGS:
        bad(f"This setting no longer exists. {REMOVED_SETTINGS[row['key']]}", "SettingRemoved")
    if slug == "settings" and row.get("key") == "booking.emi_min_paid_percent":
        try:
            pct = Decimal(str(row.get("value")))
        except ArithmeticError:
            pct = Decimal(-1)
        if not 0 <= pct <= 100:
            bad("The percentage must be a number from 0 to 100 (0 turns the rule off).", "SettingPercent")
    if slug == "settings" and row.get("key") == "booking.block_if_overdue" and not isinstance(row.get("value"), bool):
        bad("Choose on (true) or off (false).", "SettingBool")
    if slug == "settings" and row.get("key") in SETTING_CHOICES:
        allowed = SETTING_CHOICES[row["key"]]
        if row.get("value") not in [v for v, _ in allowed]:
            bad(f"Choose one of: {', '.join(lbl for _, lbl in allowed)}.", "SettingChoice")
    for col in ("primary_colour", "accent_colour"):
        v = row.get(col)
        if v and not (len(v) == 7 and v.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in v[1:])):
            bad("Colours are written as # and six hex digits, e.g. #393186.", "Colour")


async def _series_checks(session: AsyncSession, row: dict[str, Any], current: Any) -> None:
    """Membership number series: one series per prefix; no two active at the same time for the same company, sales
    venue and property; the prefix and company are fixed once created; the counter never goes back below a number
    already issued (docs/DECISIONS.md D-MN-1)."""
    from app.members.models import Member

    S = m.MembershipNumberSeries
    other = S.id != current.id if current is not None else true()
    clash = (await session.execute(select(S.id).where(S.prefix == row["prefix"], other))).first()
    if clash:
        raise RuleViolation(f"The prefix {row['prefix']} is already used by another series.", code="SeriesPrefixTaken")
    same_scope = [
        S.company_id == row["company_id"],
        S.venue_id.is_(None) if row.get("venue_id") is None else S.venue_id == row["venue_id"],
        S.property_id.is_(None) if row.get("property_id") is None else S.property_id == row["property_id"],
    ]
    ends = row.get("active_to")
    overlap = (
        await session.execute(
            select(S).where(
                other,
                *same_scope,
                or_(S.active_to.is_(None), S.active_to >= row["active_from"]),
                *([S.active_from <= ends] if ends is not None else []),
            )
        )
    ).scalar_one_or_none()
    if overlap is not None:
        until = f" to {fmt_date(overlap.active_to)}" if overlap.active_to else " with no end date"
        raise RuleViolation(
            f"Series {overlap.prefix} already applies to the same company, sales venue and property "
            f"(from {fmt_date(overlap.active_from)}{until}). Give one of them an end date first.",
            code="SeriesOverlap",
        )
    if current is None:
        return
    if row["prefix"] != current.prefix or row["company_id"] != current.company_id:
        raise RuleViolation(
            "The prefix and company are fixed once the series exists: add a new series instead.",
            code="SeriesFixed",
        )
    issued = (
        await session.execute(
            select(func.max(cast(Member.membership_seq, Integer))).where(
                Member.number_series_id == current.id, Member.membership_seq.op("~")(r"^\d+$")
            )
        )
    ).scalar()
    if issued is not None and int(row["next_number"]) <= issued:
        raise RuleViolation(
            f"The next number must be above {issued}, the highest number already issued from this series.",
            code="SeriesNextNumberTooLow",
        )


async def create_item(
    session: AsyncSession, slug: str, payload: dict[str, Any], user: User, override_reason: str | None = None
) -> tuple[Any, list[str]]:
    model = MASTER[slug]
    data = schema_for(slug)(**payload).model_dump(exclude_unset=False)
    if slug == "number-series" and isinstance(data.get("prefix"), str):
        data["prefix"] = data["prefix"].strip().upper()
    _check(slug, data)
    if slug == "number-series":
        await _series_checks(session, data, None)
    warnings: list[str] = []
    if slug == "asf-rates":
        warnings = await _asf_checks(
            session, data, "admin.rates.override_cap" in user.permission_codes(), override_reason
        )
    elif slug == "tax-rates":
        await _close_previous(session, model, data, ["code"])
    elif slug == "deduction-matrix":
        await _close_previous(
            session,
            model,
            data,
            [
                "booked_category",
                "booked_season",
                "booked_unit_type",
                "purchased_category",
                "purchased_season",
                "purchased_unit_type",
            ],
        )
    if slug == "payment-methods" and str(data.get("code", "")).upper() == "CASH" and data.get("is_active"):
        warnings.append("The membership agreement states that no cash payments are accepted")
    obj = model(**{k: v for k, v in data.items() if v is not None or k in payload})
    obj.created_by = obj.updated_by = user.id
    session.add(obj)
    await session.flush()
    if slug in RATE_TABLES:
        audit.record(
            session,
            "RATE_CHANGE",
            f"{slug} entry created" + (f" (override: {override_reason})" if override_reason else ""),
            entity_type=model.__tablename__,
            entity_id=obj.id,
        )
    return obj, warnings


async def update_item(
    session: AsyncSession, slug: str, id_: uuid.UUID, payload: dict[str, Any], user: User, expected_version: int | None
) -> Any:
    model = MASTER[slug]
    obj = await session.get(model, id_, with_for_update=True)
    if obj is None:
        raise NotFound(f"{slug} item not found")
    if expected_version is not None and obj.version != expected_version:
        raise Conflict("Record was modified by someone else", code="VersionConflict")
    data = schema_for(slug, partial=True)(**payload).model_dump(exclude_unset=True)
    if slug == "number-series" and isinstance(data.get("prefix"), str):
        data["prefix"] = data["prefix"].strip().upper()
    _check(slug, to_dict(obj) | data)
    if slug == "number-series":
        await _series_checks(session, to_dict(obj) | data, obj)
    if slug == "asf-rates" and {"amount", "effective_from"} & data.keys():
        raise RuleViolation(
            "ASF rates are effective-dated: add a new rate instead of editing amounts", code="RateImmutable"
        )
    if slug == "payment-methods" and obj.code == "CASH" and data.get("is_active"):
        audit.record(
            session,
            "MASTERDATA_POLICY",
            "Cash payment method enabled despite agreement clause",
            entity_type="payment_methods",
            entity_id=obj.id,
        )
    for k, v in data.items():
        setattr(obj, k, v)
    obj.updated_by = user.id
    if slug in RATE_TABLES:
        audit.record(session, "RATE_CHANGE", f"{slug} entry updated", entity_type=model.__tablename__, entity_id=obj.id)
    await session.flush()
    return obj


# ---------------------------------------------------------------- users / roles
async def create_user(
    session: AsyncSession,
    username: str,
    full_name: str,
    role_codes: list[str],
    email: str | None = None,
    mobile: str | None = None,
    *,
    password: str | None = None,
) -> tuple[User, TemporaryPassword | None]:
    """Admins never type a password for anyone: without `password` (always, from the API) the system generates a
    temporary one, shown once to the admin, valid for 24 h and to be changed at first sign-in.

    `password` is for internal provisioning only (tests, scripted set-up). It is checked against the policy and does
    not force a change."""
    if (await session.execute(select(User).where(User.username == username.lower()))).scalar_one_or_none():
        raise Conflict("Username already exists", code="UsernameTaken")
    roles = list((await session.execute(select(Role).where(Role.code.in_(role_codes)))).scalars())
    if len(roles) != len(set(role_codes)):
        raise RuleViolation("Unknown role code", code="UnknownRole")
    if password is not None:
        problems = await policy_problems(session, password, username=username.lower(), full_name=full_name)
        if problems:
            raise RuleViolation(" ".join(p.message for p in problems), code="PasswordPolicy")
    u = User(
        username=username.lower(),
        full_name=full_name,
        password_hash=hash_password(password or secrets.token_urlsafe(32)),  # replaced below when generated
        email=email,
        mobile=mobile,
        roles=roles,
        companies=[],
        must_change_password=password is None,
    )
    session.add(u)
    await session.flush()
    audit.record(
        session,
        "PERMISSION_CHANGE",
        f"User {u.username} created with roles {sorted(role_codes)}",
        entity_type="users",
        entity_id=u.id,
        entity_ref=u.username,
    )
    if password is not None:
        u.password_changed_at = u.created_at
        await remember(session, u.id, u.password_hash, int(await get_setting(session, "password.history_count")))
        return u, None
    return u, await issue_temporary_password(session, u, why="new user", end_sessions=False)


async def set_user_roles(session: AsyncSession, user_id: uuid.UUID, role_codes: list[str], reason: str) -> User:
    """Replace a user's roles. Every change needs a reason and is logged with the old and new roles."""
    u = await session.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    codes = sorted(set(role_codes))
    if not codes:
        raise RuleViolation("Choose at least one role.", code="NoRole")
    roles = list((await session.execute(select(Role).where(Role.code.in_(codes)))).scalars())
    if len(roles) != len(codes):
        raise RuleViolation("Unknown role code", code="UnknownRole")
    before = sorted(r.code for r in u.roles)
    if before == codes:
        return u
    u.roles = roles
    audit.record(
        session,
        "PERMISSION_CHANGE",
        f"Roles for {u.username} changed from {', '.join(before) or 'none'} to {', '.join(codes)} (reason: {reason})",
        entity_type="users",
        entity_id=u.id,
        entity_ref=u.username,
        changes={"roles": [before, codes]},
    )
    return u


REQUIRE_2FA_KEY = "security.require_2fa_roles"


async def set_required_2fa_roles(session: AsyncSession, role_codes: list[str], reason: str) -> list[str]:
    """Roles that must use two-step verification (users enrol at their next sign-in). Logged with a reason."""
    codes = sorted(set(role_codes))
    known = set((await session.execute(select(Role.code).where(Role.code.in_(codes)))).scalars())
    if known != set(codes):
        raise RuleViolation("Unknown role code", code="UnknownRole")
    before = sorted(await get_setting(session, REQUIRE_2FA_KEY))
    row = (
        await session.execute(select(m.SystemSetting).where(m.SystemSetting.key == REQUIRE_2FA_KEY))
    ).scalar_one_or_none()
    if row is None:
        session.add(m.SystemSetting(key=REQUIRE_2FA_KEY, value=codes, description="See docs/BUSINESS_RULES.md"))
    else:
        row.value = codes
    audit.record(
        session,
        "SECURITY_POLICY_CHANGED",
        f"Two-step verification required for: {', '.join(codes) or 'no roles'} "
        f"(was: {', '.join(before) or 'no roles'}; "
        f"reason: {reason})",
        entity_type="system_settings",
        entity_ref=REQUIRE_2FA_KEY,
        changes={"require_2fa_roles": [before, codes]},
    )
    return codes


async def set_role_permissions(session: AsyncSession, role_code: str, perm_codes: list[str]) -> Role:
    role = (await session.execute(select(Role).where(Role.code == role_code))).scalar_one_or_none()
    if role is None:
        raise NotFound("Role not found")
    perms = list((await session.execute(select(Permission).where(Permission.code.in_(perm_codes)))).scalars())
    if len(perms) != len(set(perm_codes)):
        raise RuleViolation("Unknown permission code", code="UnknownPermission")
    _check_all_records_only(role, role.record_scope, set(perm_codes))
    before = sorted(p.code for p in role.permissions)
    role.permissions = perms
    audit.record(
        session,
        "PERMISSION_CHANGE",
        f"Permissions for role {role.code} changed",
        entity_type="roles",
        entity_id=role.id,
        entity_ref=role.code,
        changes={"permissions": [before, sorted(perm_codes)]},
    )
    return role


# ---------------------------------------------------------------- record-level access (D-ACC-1)
# Permissions that reach every record whatever the role's scope: only for roles that see all records.
ALL_RECORDS_ONLY = {
    "auditlog.view": "the activity log, which is not limited by record scope",
    "export.all": "exporting all records",
}


def _check_all_records_only(role: Role, scope: str, perm_codes: set[str]) -> None:
    clash = sorted(set(ALL_RECORDS_ONLY) & perm_codes)
    if scope != "ALL" and clash:
        what = "; ".join(f"{c} ({ALL_RECORDS_ONLY[c]})" for c in clash)
        raise RuleViolation(
            f"{', '.join(clash)} can only be given to a role that sees all records. Role {role.name} is set to "
            f'"{RECORD_SCOPE_LABELS[scope]}". It would give: {what}. Set the role to "All records" first, or '
            f"leave {'these permissions' if len(clash) > 1 else 'this permission'} out.",
            code="NeedsAllRecords",
            extra={"permissions": clash},
        )


async def set_role_scope(session: AsyncSession, role_code: str, scope: str, reason: str) -> Role:
    role = (await session.execute(select(Role).where(Role.code == role_code))).scalar_one_or_none()
    if role is None:
        raise NotFound("Role not found")
    if scope not in RECORD_SCOPES:
        raise RuleViolation("Unknown record scope", code="UnknownScope")
    _check_all_records_only(role, scope, {p.code for p in role.permissions})
    before = role.record_scope
    if before == scope:
        return role
    role.record_scope = scope
    audit.record(
        session,
        "PERMISSION_CHANGE",
        f'Record scope for role {role.code} changed from "{RECORD_SCOPE_LABELS[before]}" to '
        f'"{RECORD_SCOPE_LABELS[scope]}" (reason: {reason})',
        entity_type="roles",
        entity_id=role.id,
        entity_ref=role.code,
        changes={"record_scope": [before, scope]},
    )
    return role


async def set_user_team(
    session: AsyncSession,
    user_id: uuid.UUID,
    reports_to_id: uuid.UUID | None,
    company_ids: list[uuid.UUID],
    reason: str,
) -> tuple[User, list[str]]:
    """A user's "Reports to" and company links. A cycle in "Reports to" is refused. Returns warnings, such as a user
    whose role is "Own company only" but who has no company linked (they would see no records)."""
    from app.core.scope import reports_below, role_scope

    u = await session.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    if reports_to_id is not None:
        if reports_to_id == u.id:
            raise RuleViolation("A user can't report to themselves.", code="ReportsToCycle")
        manager = await session.get(User, reports_to_id)
        if manager is None:
            raise RuleViolation("Unknown user for Reports to.", code="UnknownUser")
        if reports_to_id in await reports_below(session, u.id):
            raise RuleViolation(
                f"{manager.full_name} already reports to {u.full_name} (directly or through others), so "
                f"{u.full_name} can't report to {manager.full_name}: that would make a loop.",
                code="ReportsToCycle",
            )
    companies = list((await session.execute(select(m.Company).where(m.Company.id.in_(company_ids)))).scalars())
    if len(companies) != len(set(company_ids)):
        raise RuleViolation("Unknown company.", code="UnknownCompany")
    before = {"reports_to_id": u.reports_to_id, "companies": sorted(c.code for c in u.companies)}
    after = {"reports_to_id": reports_to_id, "companies": sorted(c.code for c in companies)}
    if before != after:
        session.info["reason"] = reason
        u.reports_to_id = reports_to_id
        u.companies = companies
        audit.record(
            session,
            "PERMISSION_CHANGE",
            f"Team and companies for {u.username} changed (reason: {reason})",
            entity_type="users",
            entity_id=u.id,
            entity_ref=u.username,
            changes={k: [before[k], after[k]] for k in before if before[k] != after[k]},
        )
    warnings = []
    if role_scope(u) == "COMPANY" and not companies:
        warnings.append(
            f'{u.full_name}\'s role is set to "Own company only" and no company is linked: they will see no records.'
        )
    return u, warnings


async def leads_without_company(session: AsyncSession, scope: Any, limit: int = 500) -> list[dict[str, Any]]:
    from app.core.scope import lead_filter
    from app.leads.models import Lead

    rows = (
        await session.execute(
            select(Lead, User.full_name)
            .join(User, User.id == Lead.salesperson_id, isouter=True)
            .where(Lead.company_id.is_(None), Lead.deleted_at.is_(None), lead_filter(scope))
            .order_by(Lead.entry_date.desc(), Lead.lead_number.desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "id": ld.id,
            "lead_number": ld.lead_number,
            "prospect_name": ld.prospect_name,
            "entry_date": ld.entry_date,
            "status": ld.status,
            "salesperson": sp,
            "version": ld.version,
        }
        for ld, sp in rows
    ]


async def effective_rate(session: AsyncSession, model: type[Any], on: date, **match: Any) -> Any:
    stmt = select(model).where(model.effective_from <= on, (model.effective_to.is_(None)) | (model.effective_to >= on))
    for k, v in match.items():
        stmt = stmt.where(getattr(model, k) == v)
    return (await session.execute(stmt.order_by(model.effective_from.desc()).limit(1))).scalar_one_or_none()
