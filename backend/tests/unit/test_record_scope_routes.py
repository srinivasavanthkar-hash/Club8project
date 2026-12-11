"""Every API route that touches members or leads goes through the record-scope rule (docs/DECISIONS.md D-ACC-1).

The test walks every route the app serves, so a route added later is covered too. A route passes when its
dependencies include the scope (`get_scope`, directly or through a `scoped_<id>` guard), and every record id in its
path has its own guard. Routes that never return member or lead data are listed below, each with the reason; the list
may not keep entries for routes that no longer exist.
"""

from collections.abc import Iterator
from typing import Any

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from app.core.scope import get_scope
from app.main import app

# path ids that name a member's record (or a lead): each needs the guard of the same name
GUARDED_IDS = {"member_id", "lead_id", "kyc_id", "payment_id", "instalment_id", "reservation_id", "email_id",
               "call_id", "doc_id"}  # fmt: skip

NOT_RECORD_DATA = {
    # sign-in and the user's own account
    "POST /api/v1/auth/login": "sign-in",
    "POST /api/v1/auth/refresh": "sign-in",
    "POST /api/v1/auth/logout": "sign-in",
    "GET /api/v1/auth/me": "the user's own account",
    "POST /api/v1/auth/change-password": "the user's own account",
    "GET /api/v1/auth/password-policy": "the user's own account",
    "POST /api/v1/auth/totp/setup": "the user's own account",
    "POST /api/v1/auth/totp/confirm": "the user's own account",
    "GET /api/v1/auth/forgot-password/config": "password reset",
    "POST /api/v1/auth/forgot-password": "password reset",
    "POST /api/v1/auth/reset-password/check": "password reset",
    "POST /api/v1/auth/reset-password": "password reset",
    # administration: master data, users, roles
    "GET /api/v1/admin/master-forms": "master data",
    "POST /api/v1/admin/letter-templates/preview": "fictitious sample data only",
    "GET /api/v1/admin/master/{slug}": "master data",
    "POST /api/v1/admin/master/{slug}": "master data",
    "PATCH /api/v1/admin/master/{slug}/{item_id}": "master data",
    "POST /api/v1/admin/night-rules/import": "master data (night rules from Excel)",
    "GET /api/v1/admin/users": "staff accounts",
    "POST /api/v1/admin/users": "staff accounts",
    "GET /api/v1/admin/staff": "staff accounts",
    "POST /api/v1/admin/users/{user_id}/reset-password": "staff accounts",
    "POST /api/v1/admin/users/{user_id}/reset-2fa": "staff accounts",
    "GET /api/v1/admin/reset-requests": "staff accounts",
    "POST /api/v1/admin/reset-requests/{request_id}/approve": "staff accounts",
    "POST /api/v1/admin/reset-requests/{request_id}/reject": "staff accounts",
    "PUT /api/v1/admin/users/{user_id}/roles": "staff accounts",
    "PUT /api/v1/admin/users/{user_id}/team": "staff accounts",
    "PUT /api/v1/admin/users/{user_id}/active": "staff accounts",
    "GET /api/v1/admin/security-policy": "settings",
    "PUT /api/v1/admin/security-policy": "settings",
    "GET /api/v1/admin/roles": "roles",
    "GET /api/v1/admin/record-scopes": "roles",
    "PUT /api/v1/admin/roles/{code}/scope": "roles",
    "GET /api/v1/admin/permissions": "roles",
    "PUT /api/v1/admin/roles/{code}/permissions": "roles",
    "GET /api/v1/members/number-series": "master data",
    "GET /api/v1/leads/default-company": "the user's (or salesperson's) own company links",
    "GET /api/v1/ui-settings": "settings",
    "GET /api/v1/meta": "version and business date",
    "GET /api/v1/reports": "the list of reports and period choices",
    # creating a record reads none; its duplicate warning hides matches outside the scope (duplicates.enforce)
    "POST /api/v1/leads": "creates a record; duplicate warnings are scoped in duplicates.enforce",
    "POST /api/v1/members": "creates a record; duplicate warnings are scoped in duplicates.enforce",
    # the activity log is not limited by scope: auditlog.view is only for "All records" roles (Admin refuses others)
    "POST /api/v1/activity-log/search": "activity log: auditlog.view is only for All-records roles",
    "POST /api/v1/activity-log/verify": "activity log integrity check: hashes only",
    "POST /api/v1/exports/activity-log": "activity log: auditlog.view is only for All-records roles",
}


def _routes() -> Iterator[tuple[str, APIRoute]]:
    def walk(routes: Any, prefix: str) -> Iterator[tuple[str, APIRoute]]:
        for r in routes:
            if isinstance(r, APIRoute):
                yield prefix + r.path, r
            elif hasattr(r, "original_router"):  # FastAPI 0.14x: included routers
                yield from walk(r.original_router.routes, prefix + (r.include_context.prefix or ""))

    yield from walk(app.routes, "")


def _calls(d: Dependant) -> Iterator[Any]:
    for sub in d.dependencies:
        yield sub.call
        yield from _calls(sub)


def _keys() -> dict[str, APIRoute]:
    return {f"{m} {path}": r for path, r in _routes() if path.startswith("/api/v1") for m in sorted(r.methods)}


def test_every_record_route_is_scoped() -> None:
    unscoped = [k for k, r in _keys().items() if k not in NOT_RECORD_DATA and get_scope not in set(_calls(r.dependant))]
    assert unscoped == [], f"routes without the record scope (use ScopeDep or a scoped id): {unscoped}"


def test_every_record_id_in_a_path_has_its_guard() -> None:
    missing = []
    for k, r in _keys().items():
        names = {getattr(c, "__name__", "") for c in _calls(r.dependant)}
        for p in r.dependant.path_params + [q for d in r.dependant.dependencies for q in d.path_params]:
            if p.name in GUARDED_IDS and f"scoped_{p.name}" not in names:
                missing.append(f"{k} ({p.name})")
    assert missing == [], f"record ids without their scope guard: {missing}"


def test_the_exemption_list_names_only_real_routes() -> None:
    assert sorted(set(NOT_RECORD_DATA) - set(_keys())) == []


def test_the_checker_tells_scoped_from_unscoped() -> None:
    keys = _keys()
    assert get_scope not in set(_calls(keys["GET /api/v1/auth/me"].dependant))
    member = keys["GET /api/v1/members/{member_id}"]
    assert get_scope in set(_calls(member.dependant))
    assert "scoped_member_id" in {getattr(c, "__name__", "") for c in _calls(member.dependant)}


def test_the_walk_sees_the_whole_api() -> None:
    assert len(_keys()) == sum(len(v) for v in app.openapi()["paths"].values()) + 1  # /api/v1/meta is hidden
