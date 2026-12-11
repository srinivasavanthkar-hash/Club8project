"""Reports (permission `report.view`): run on screen, export to Excel or PDF, and the dashboard's Performance area.

Filters go in a POST body like every list and export (D-PRIV-2). Every report is limited to the viewer's records
(D-ACC-1), on screen and in its exports, and every export is written to the activity log.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import Company
from app.audit import service as audit
from app.auth.models import User
from app.core.db import TransactionalRoute
from app.core.deps import SessionDep, require_any_permission, require_permission
from app.core.errors import Forbidden, NotFound, RuleViolation
from app.core.scope import ScopeDep
from app.core.timeutil import today_ist
from app.reports import periods, queries, render
from app.reports.model import Report, to_json

router = APIRouter(route_class=TransactionalRoute, prefix="/reports", tags=["reports"])
ReportView = Depends(require_permission("report.view"))
# Sales staff hold `report.sales`: the Sales performance report only (OPEN_QUESTIONS 54, answered 10-12-2026).
AnyReport = Depends(require_any_permission("report.view", "report.sales"))
SALES_ONLY = {"sales"}


def _allowed_codes(user: User) -> set[str] | None:
    """None = every report (report.view); otherwise the report codes the user may run."""
    return None if "report.view" in user.permission_codes() else set(SALES_ONLY)


def _check_report(user: User, code: str) -> None:
    allowed = _allowed_codes(user)
    if allowed is not None and code not in allowed:
        raise Forbidden("Missing permission: report.view", code="PermissionDenied", extra={"missing": ["report.view"]})


CATALOGUE = [
    {
        "code": "outstanding-asf",
        "title": "Outstanding ASF",
        "description": "ASF raised and not yet paid, by age, with the reservations each charge is holding up.",
    },
    {
        "code": "pending-payments",
        "title": "Pending and overdue payments",
        "description": "EMIs due in the period and EMIs overdue, with subtotals by relationship and team manager.",
    },
    {
        "code": "collections",
        "title": "Collections",
        "description": "Money received by payment type, method and company, with base, GST and total.",
    },
    {
        "code": "sales",
        "title": "Sales performance",
        "description": "New memberships by RM, TM, consultant, category and unit type; lead conversion.",
    },
    {
        "code": "nights",
        "title": "Nights and reservations",
        "description": "Nights used, saved, borrowed and forfeited; reservations by status; cancellations; "
        "upcoming check-ins by resort.",
    },
    {
        "code": "notices",
        "title": "Default notices and terminations",
        "description": "Default notices issued in the period and what came of them; terminations.",
    },
]


class ReportFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset: periods.Preset = "this_month"
    date_from: date | None = None
    date_to: date | None = None
    company_id: uuid.UUID | None = None
    relationship_manager_id: uuid.UUID | None = None
    team_manager_id: uuid.UUID | None = None
    currency: str | None = Field(None, pattern=r"^[A-Z]{3}$")

    @model_validator(mode="after")
    def _custom(self) -> ReportFilters:
        if self.preset == "custom":
            if self.date_from is None or self.date_to is None:
                raise ValueError("Choose both a start date and an end date for a custom period")
            if self.date_from > self.date_to:
                raise ValueError("The start date is after the end date")
            if (self.date_to - self.date_from).days > 366 * 5:
                raise ValueError("A custom period can be at most five years")
        return self


class ReportExport(ReportFilters):
    fmt: Literal["xlsx", "pdf"] = "xlsx"


class PerformanceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: periods.PerformancePeriod = "MONTH"
    company_id: uuid.UUID | None = None


def _filters(body: ReportFilters, scope: Any, limit: int) -> queries.Filters:
    today = today_ist()
    try:
        period = periods.resolve(body.preset, today, body.date_from, body.date_to)
    except ValueError as e:
        raise RuleViolation(str(e), code="ReportPeriod") from e
    return queries.Filters(
        period=period,
        today=today,
        scope=scope,
        company_id=body.company_id,
        rm_id=body.relationship_manager_id,
        tm_id=body.team_manager_id,
        currency=body.currency,
        limit=limit,
    )


async def _run(session: Any, code: str, f: queries.Filters) -> Report:
    entry = queries.REPORTS.get(code)
    if entry is None:
        raise NotFound("Report not found")
    return await entry[1](session, f)


@router.get("")
async def catalogue(user: User = AnyReport) -> dict[str, Any]:
    """The reports the user may run and the period choices (no record data)."""
    allowed = _allowed_codes(user)
    reports = [c for c in CATALOGUE if allowed is None or c["code"] in allowed]
    return {"reports": reports, "presets": [{"code": k, "label": v} for k, v in periods.PRESETS.items()]}


@router.post("/performance")
async def performance(
    body: PerformanceIn, session: SessionDep, scope: ScopeDep, _: User = ReportView
) -> dict[str, Any]:
    base = queries.Filters(
        period=periods.month(today_ist()), today=today_ist(), scope=scope, company_id=body.company_id
    )
    return await queries.performance(session, base, body.period)


@router.post("/{code}")
async def run_report(
    code: str, body: ReportFilters, session: SessionDep, scope: ScopeDep, user: User = AnyReport
) -> dict[str, Any]:
    _check_report(user, code)
    return to_json(await _run(session, code, _filters(body, scope, queries.SCREEN_LIMIT)))


@router.post("/{code}/export")
async def export_report(
    code: str, body: ReportExport, session: SessionDep, scope: ScopeDep, user: User = AnyReport
) -> Response:
    _check_report(user, code)
    f = _filters(body, scope, queries.EXPORT_LIMIT)
    report = await _run(session, code, f)
    name = f"{code}-{f.start.isoformat()}-to-{f.end.isoformat()}"
    rows = sum(len(s.rows) for s in report.sections)
    audit.record(
        session,
        "EXPORT",
        f"Exported the {report.title} report ({report.period_label}) as {body.fmt.upper()}"
        + ("" if scope.all else f" (record scope {scope.kind})"),
        entity_type="reports",
        entity_ref=code,
        changes={
            "report": code,
            "filters": {k: str(v) for k, v in body.model_dump(exclude={"fmt"}).items() if v not in (None, "")},
            "period": [f.start.isoformat(), f.end.isoformat()],
            "rows": rows,
            "scope": scope.kind,
        },
    )
    if body.fmt == "xlsx":
        return Response(
            render.to_xlsx(report),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'},
        )
    from app.correspondence.pdf import html_to_pdf

    company = await _letterhead(session, f)
    return Response(
        html_to_pdf(render.to_html(report, company)),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'},
    )


async def _letterhead(session: AsyncSession, f: queries.Filters) -> Company | None:
    """The company whose letterhead heads the PDF: the filtered company, or the only company the viewer's members
    belong to; None (a plain header) when the report covers both."""
    if f.company_id:
        return await session.get(Company, f.company_id)
    from app.members.models import Member

    ids = (
        (await session.execute(select(Member.company_id).where(*queries.member_conditions(f)).distinct().limit(2)))
        .scalars()
        .all()
    )
    return await session.get(Company, ids[0]) if len(ids) == 1 else None
