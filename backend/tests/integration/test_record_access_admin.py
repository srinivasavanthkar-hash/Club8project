"""Admin rules for record-level access (docs/DECISIONS.md D-ACC-1). Fictitious users and leads only.

* "Reports to" refuses a loop, with a clear message.
* auditlog.view and export.all reach every record, so Admin gives them only to "All records" roles: refused both when
  granting them to a narrower role and when narrowing a role that has them.
* New leads need a company: pre-filled from the salesperson's (or the user's) only company, never cleared; older
  leads without one are listed in Admin so they can be fixed.
* Defaults: every role sees all records; export.all and member.reassign belong to ADMIN and MANAGEMENT.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.demo_scenario import master
from tests.integration.helpers import ok
from tests.integration.test_record_access import PW, _role, _team, _user

pytestmark = pytest.mark.integration


async def test_reports_to_refuses_a_loop(api: Any) -> None:
    tag = uuid.uuid4().hex[:5]
    names: dict[str, str] = {}
    role = await _role("OWN", api, tag.upper())
    a, b, c = [await _user(n, role, tag, names) for n in ("loopa", "loopb", "loopc")]
    await _team(api, a, reports_to=b)
    await _team(api, b, reports_to=c)
    for user, manager in ((c, a), (c, b), (a, a)):  # c -> a and c -> b close a loop; nobody reports to themselves
        r = await api.put(
            f"/api/v1/admin/users/{user}/team",
            json={"reports_to_id": manager, "company_ids": [], "reason": "Test loop"},
        )
        assert r.status_code == 422 and r.json()["code"] == "ReportsToCycle", r.text
    r = await api.put(
        f"/api/v1/admin/users/{c}/team", json={"reports_to_id": a, "company_ids": [], "reason": "Test loop"}
    )
    assert "already reports to" in r.json()["detail"] and "loop" in r.json()["detail"]
    # a chain is fine, and so is clearing it
    assert (await _team(api, a, reports_to=None))["reports_to_id"] is None
    assert (await _team(api, c, reports_to=a))["reports_to_id"] == a


async def test_activity_log_and_export_all_only_for_all_records_roles(api: Any) -> None:
    tag = uuid.uuid4().hex[:5].upper()
    narrow = await _role("TEAM", api, tag)
    await api.login("demo.admin")
    perms = ok(await api.get("/api/v1/admin/roles"))
    current = next(r for r in perms if r["code"] == narrow)["permissions"]
    assert next(r for r in perms if r["code"] == narrow)["record_scope"] == "TEAM"
    for extra in (["auditlog.view"], ["export.all"], ["auditlog.view", "export.all"]):
        r = await api.put(f"/api/v1/admin/roles/{narrow}/permissions", json={"permissions": current + extra})
        assert r.status_code == 422 and r.json()["code"] == "NeedsAllRecords", r.text
        assert r.json()["permissions"] == sorted(extra)
        assert "can only be given to a role that sees all records" in r.json()["detail"]
        assert '"Own team"' in r.json()["detail"]

    # the other way round: a role that has them can't be narrowed
    wide = await _role("ALL", api, tag + "W")
    ok(await api.put(f"/api/v1/admin/roles/{wide}/permissions", json={"permissions": [*current, "auditlog.view"]}))
    r = await api.put(f"/api/v1/admin/roles/{wide}/scope", json={"record_scope": "OWN", "reason": "Narrow it"})
    assert r.status_code == 422 and r.json()["code"] == "NeedsAllRecords"
    # without them, narrowing works and is logged
    ok(await api.put(f"/api/v1/admin/roles/{wide}/permissions", json={"permissions": current}))
    assert (
        ok(await api.put(f"/api/v1/admin/roles/{wide}/scope", json={"record_scope": "OWN", "reason": "Narrow it"}))[
            "record_scope"
        ]
        == "OWN"
    )
    log = ok(await api.post("/api/v1/activity-log/search", json={"entity_type": "roles", "page_size": 50}))["items"]
    assert any(wide in (x["entity_ref"] or "") and "Own records only" in x["summary"] for x in log)


async def test_new_leads_need_a_company(api: Any, engine: AsyncEngine) -> None:
    tag = uuid.uuid4().hex[:5]
    await api.login("demo.manager")
    club8, k8 = (await master(api, "companies", "CLUB8"))["id"], (await master(api, "companies", "K8"))["id"]
    names: dict[str, str] = {}
    role = await _role("ALL", api, tag.upper())
    await _user("solo", role, tag, names)  # no company
    both = await _user("both", role, tag, names)
    await _team(api, both, companies=[club8, k8])

    def lead(**kw: Any) -> dict[str, Any]:
        return {"prospect_name": f"Company Test {tag}", "mobile": f"97{uuid.uuid4().int % 10**8:08d}", **kw}

    # no company linked, none chosen: refused
    await api.login(names["solo"], PW)
    r = await api.post("/api/v1/leads", json=lead())
    assert r.status_code == 422 and r.json()["code"] == "LeadCompanyRequired"
    assert ok(await api.get("/api/v1/leads/default-company"))["company_id"] is None
    # a salesperson linked to exactly one company: theirs (demo.sales works for Club8 in the demo data)
    sales = ok(await api.get("/api/v1/admin/staff"))
    sales_id = next(s["id"] for s in sales if s["username"] == "demo.sales")
    assert ok(await api.get(f"/api/v1/leads/default-company?salesperson_id={sales_id}"))["company_id"] == club8
    created = ok(await api.post("/api/v1/leads", json=lead(salesperson_id=sales_id)), 201)
    assert created["company_id"] == club8
    # two companies: the user must choose
    await api.login(names["both"], PW)
    assert ok(await api.get("/api/v1/leads/default-company"))["company_id"] is None
    assert (await api.post("/api/v1/leads", json=lead())).status_code == 422
    chosen = ok(await api.post("/api/v1/leads", json=lead(company_id=k8)), 201)
    assert chosen["company_id"] == k8
    # never cleared
    r = await api.patch(f"/api/v1/leads/{chosen['id']}", json={"company_id": None, "version": chosen["version"]})
    assert r.status_code == 422 and r.json()["code"] == "LeadCompanyRequired"

    # older leads without a company are listed in Admin and fixed with an edit
    async with engine.begin() as c:
        await c.execute(text("UPDATE leads SET company_id = NULL WHERE id = :i"), {"i": chosen["id"]})
    await api.login("demo.manager")
    listed = ok(await api.get("/api/v1/admin/leads-without-company"))
    row = next(x for x in listed if x["id"] == chosen["id"])
    fixed = ok(await api.patch(f"/api/v1/leads/{chosen['id']}", json={"company_id": club8, "version": row["version"]}))
    assert fixed["company_id"] == club8
    assert chosen["id"] not in {x["id"] for x in ok(await api.get("/api/v1/admin/leads-without-company"))}
    await api.login("demo.sales")
    assert (await api.get("/api/v1/admin/leads-without-company")).status_code == 403


async def test_defaults_change_nothing(api: Any) -> None:
    await api.login("demo.admin")
    roles = {r["code"]: r for r in ok(await api.get("/api/v1/admin/roles"))}
    seeded = ("ADMIN", "MANAGEMENT", "MARKETING", "SALES", "FINANCE", "RESERVATIONS", "MEMBER_SERVICES")
    assert {roles[c]["record_scope"] for c in seeded} == {"ALL"}
    for c in seeded:
        has = {"export.all", "member.reassign"} & set(roles[c]["permissions"])
        assert has == ({"export.all", "member.reassign"} if c in ("ADMIN", "MANAGEMENT") else set()), c
    scopes = ok(await api.get("/api/v1/admin/record-scopes"))
    assert [s["label"] for s in scopes["scopes"]] == [
        "All records",
        "Own company only",
        "Own team",
        "Own records only",
    ]
    assert scopes["all_records_only"] == ["auditlog.view", "export.all"]
