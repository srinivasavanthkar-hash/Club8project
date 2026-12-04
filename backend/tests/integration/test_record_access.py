"""Record-level access (docs/DECISIONS.md D-ACC-1). Fictitious users, members and leads only.

The set-up: a manager ("Own team") with a direct report (rm1) who has a report of their own (rm2); an outsider; a
K8-only user ("Own company only"); a company-scoped user with no company; and an "All records" user. Members:

    mA  Club8, RM rm1 (active, with a payment, document, call and reservation)
    mB  Club8, RM rm2
    mC  K8,    RM outsider
    mD  Club8, RM outsider, team manager = manager
    mE  Club8, RM outsider, team manager = rm1 (one level below the manager)
    mF  Club8, RM outsider, team manager = rm2 (two levels below)

Leads: lA (Club8, rm1), lB (K8, rm2), lN (no company, rm2: an older lead), lO (Club8, outsider), lC (Club8, no
salesperson, entered by rm2).

Every user must see exactly the right members and leads across the lists, global search, every member page and tab,
records opened by id, the dashboard and exports, and get "not found" for the rest.
"""

import csv
import io
import random
import string
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.permissions import ROLE_DEFAULTS
from app.demo_scenario import master
from tests.integration.helpers import a_stay, active_member, booking, member_payload, ok

pytestmark = pytest.mark.integration

PW = "Amber-Lantern-Quietly-58"  # fictitious
PERMS = ROLE_DEFAULTS["SALES"][1] | {"export.run"}  # a salesperson who can also export

MEMBER_TABS = [
    "",
    "/history",
    "/status-history",
    "/approval-check",
    "/payments",
    "/schedule",
    "/asf",
    "/finance-summary",
    "/default-notices",
    "/entitlement",
    "/entitlement/ledger",
    "/email-threads",
    "/calls",
    "/documents",
    "/timeline",
]


async def _role(scope: str, api: Any, tag: str) -> str:
    """A test role with the salesperson's permissions; its scope is set through Admin."""
    from app.auth.models import Permission, Role
    from app.core.db import sessionmaker

    code = f"T_{scope}_{tag}"
    async with sessionmaker()() as s:
        perms = list((await s.execute(Permission.__table__.select().where(Permission.code.in_(PERMS)))).all())
        role = Role(code=code, name=f"Test {scope.title()} {tag}", record_scope="ALL")
        role.permissions = [await s.get(Permission, p.id) for p in perms]  # type: ignore[misc]
        s.add(role)
        await s.commit()
    if scope != "ALL":
        await api.login("demo.admin")
        ok(await api.put(f"/api/v1/admin/roles/{code}/scope", json={"record_scope": scope, "reason": "Scope test"}))
    return code


async def _user(name: str, role: str, tag: str, usernames: dict[str, str]) -> str:
    from app.admin.service import create_user
    from app.core.db import sessionmaker

    async with sessionmaker()() as s:
        u, _ = await create_user(s, f"scope{name}.{tag}", f"Scope {name.title()} {tag}", [role], password=PW)
        await s.commit()
    usernames[name] = u.username
    return str(u.id)


async def _team(api: Any, user_id: str, reports_to: str | None = None, companies: list[str] | None = None) -> Any:
    await api.login("demo.admin")
    return ok(
        await api.put(
            f"/api/v1/admin/users/{user_id}/team",
            json={"reports_to_id": reports_to, "company_ids": companies or [], "reason": "Team set-up for the test"},
        )
    )


def scope_tag() -> str:
    """Letters only. The tag is part of the search text "Scope <tag>", and search also matches the digits of a
    query against mobile numbers: a hex tag such as "3B417" looked for "3417" in every mobile, and found the
    fictitious members of other tests whenever one of their mobiles contained it (the intermittent failure)."""
    return "".join(random.SystemRandom().choices(string.ascii_uppercase, k=6))


def same(got: list[dict[str, Any]], by_id: dict[str, str], want: set[str], what: str) -> None:
    """Compare the records a list returned with the expected keys; on a mismatch, show both sides in full and every
    record that is not one of this test's, so a failure can never be just an unexplained id."""
    keys = {by_id.get(x["id"], f"other:{x['id']}") for x in got}
    if keys != want:
        strangers = [x for x in got if x["id"] not in by_id]
        pytest.fail(
            f"{what}\n  expected: {sorted(want)}\n  got:      {sorted(keys)}\n"
            f"  missing:  {sorted(want - keys)}\n  extra:    {sorted(keys - want)}\n"
            f"  records not created by this test: {strangers}"
        )


@pytest.fixture
async def world(api: Any, engine: AsyncEngine) -> dict[str, Any]:
    tag = scope_tag()
    await api.login("demo.manager")
    club8 = (await master(api, "companies", "CLUB8"))["id"]
    k8 = (await master(api, "companies", "K8"))["id"]
    roles = {s: await _role(s, api, tag) for s in ("ALL", "COMPANY", "TEAM", "OWN")}
    names: dict[str, str] = {}
    u = {
        key: await _user(key, roles[scope], tag, names)
        for key, scope in (
            ("manager", "TEAM"),
            ("rm1", "OWN"),
            ("rm2", "OWN"),
            ("outsider", "OWN"),
            ("k8", "COMPANY"),
            ("nocompany", "COMPANY"),
            ("everyone", "ALL"),
        )
    }
    await _team(api, u["rm1"], reports_to=u["manager"])
    await _team(api, u["rm2"], reports_to=u["rm1"])
    await _team(api, u["k8"], companies=[k8])
    warned = await _team(api, u["nocompany"])
    assert warned["warnings"] and "no company is linked" in warned["warnings"][0]

    async def member(key: str, **over: Any) -> dict[str, Any]:
        p = await member_payload(api, **over)
        p["applicant1"]["full_name"] = f"Scope {tag} {key}"
        return p

    mA = await active_member(
        api, **{"applicant1": (await member("mA"))["applicant1"], "relationship_manager_id": u["rm1"]}
    )
    await api.login("demo.sales")
    members = {"mA": mA}
    for key, over in (
        ("mB", {"relationship_manager_id": u["rm2"]}),
        ("mC", {"relationship_manager_id": u["outsider"], "company_id": k8}),
        ("mD", {"relationship_manager_id": u["outsider"], "team_manager_id": u["manager"]}),
        ("mE", {"relationship_manager_id": u["outsider"], "team_manager_id": u["rm1"]}),
        ("mF", {"relationship_manager_id": u["outsider"], "team_manager_id": u["rm2"]}),
    ):
        members[key] = ok(await api.post("/api/v1/members", json=await member(key, **over)), 201)

    await api.login("demo.marketing")
    leads = {}
    for key, company, sp in (
        ("lA", club8, u["rm1"]),
        ("lB", k8, u["rm2"]),
        ("lN", club8, u["rm2"]),
        ("lO", club8, u["outsider"]),
    ):
        body = {"prospect_name": f"Scope {tag} {key}", "mobile": f"98{uuid.uuid4().int % 10**8:08d}"}
        leads[key] = ok(
            await api.post("/api/v1/leads", json={**body, "company_id": company, "salesperson_id": sp}), 201
        )
    async with engine.begin() as c:  # lN is an older lead, saved before a company was required
        await c.execute(text("UPDATE leads SET company_id = NULL WHERE id = :i"), {"i": leads["lN"]["id"]})
    await api.login(names["rm2"], PW)  # lC: entered by rm2, no salesperson assigned yet
    body = {"prospect_name": f"Scope {tag} lC", "mobile": f"98{uuid.uuid4().int % 10**8:08d}", "company_id": club8}
    leads["lC"] = ok(await api.post("/api/v1/leads", json=body), 201)
    assert leads["lC"]["salesperson_id"] is None

    # mA's records opened by their own id
    await api.login("demo.manager")
    payment = ok(await api.get(f"/api/v1/members/{mA['id']}/payments"))[0]["id"]
    document = ok(await api.get(f"/api/v1/members/{mA['id']}/documents"))[0]["id"]
    await api.login("demo.service")
    call = ok(
        await api.post(
            f"/api/v1/members/{mA['id']}/calls",
            json={"direction": "OUTGOING", "called_at": "2026-11-16T10:00:00+05:30", "contact_number": "9845000001",
                  "summary": "Fictitious call", "next_action_date": "2026-11-16"},
        ),
        201,
    )["id"]  # fmt: skip
    await api.login("demo.reservations")
    reservation = ok(await api.post(f"/api/v1/members/{mA['id']}/reservations", json=await booking(api, a_stay())), 201)
    return {
        "tag": tag,
        "users": u,
        "usernames": names,
        "roles": roles,
        "members": members,
        "leads": leads,
        "ids": {"payment": payment, "document": document, "call": call, "reservation": reservation["id"]},
    }


EXPECTED = {
    "rm1": ({"mA"}, {"lA"}),  # own records only: not mE, although rm1 is its team manager
    "rm2": ({"mB"}, {"lB", "lN", "lC"}),  # lN has no company: its salesperson still sees it; lC: its creator
    # two-level chain manager -> rm1 -> rm2: their members by RM (mA, mB) and by team manager at every level (mD the
    # manager, mE rm1, mF rm2), and their leads by salesperson or creator (lC was entered by rm2)
    "manager": ({"mA", "mB", "mD", "mE", "mF"}, {"lA", "lB", "lN", "lC"}),
    "outsider": ({"mC", "mD", "mE", "mF"}, {"lO"}),
    "k8": ({"mC"}, {"lB"}),  # K8's records; lN (no company) is not theirs
    "nocompany": (set(), set()),
    "everyone": ({"mA", "mB", "mC", "mD", "mE", "mF"}, {"lA", "lB", "lN", "lO", "lC"}),
}


async def test_each_scope_sees_exactly_its_records(api: Any, world: dict[str, Any]) -> None:
    members, leads, ids = world["members"], world["leads"], world["ids"]
    by_mid = {m["id"]: k for k, m in members.items()}
    by_lid = {ld["id"]: k for k, ld in leads.items()}
    numbers = {m["membership_number"]: k for k, m in members.items()}
    q = f"Scope {world['tag']}"
    for who, (want_m, want_l) in EXPECTED.items():
        await api.login(world["usernames"][who], PW)
        ctx = f"{who}: "

        # lists and global search
        listed = ok(await api.post("/api/v1/members/search", json={"q": q, "page_size": 100}))["items"]
        same(listed, by_mid, want_m, ctx + f"members list for {q!r}")
        listed = ok(await api.post("/api/v1/leads/search", json={"q": q, "page_size": 100}))["items"]
        same(listed, by_lid, want_l, ctx + f"leads list for {q!r}")
        found = ok(await api.post("/api/v1/search", json={"q": q}))
        same(found["members"], by_mid, want_m, ctx + f"global search, members, for {q!r}")
        same(found["leads"], by_lid, want_l, ctx + f"global search, leads, for {q!r}")

        # every member page and tab, and the generic history
        for key, m in members.items():
            for tab in MEMBER_TABS:
                r = await api.get(f"/api/v1/members/{m['id']}{tab}")
                assert r.status_code == (200 if key in want_m else 404), f"{ctx}{key}{tab}: {r.status_code} {r.text}"
            r = await api.get(f"/api/v1/history/members/{m['id']}")
            assert r.status_code == (200 if key in want_m else 404), f"{ctx}{key} history"
        for key, ld in leads.items():
            for tail in ("", "/status-history"):
                r = await api.get(f"/api/v1/leads/{ld['id']}{tail}")
                assert r.status_code == (200 if key in want_l else 404), f"{ctx}{key}{tail}"

        # mA's records opened by their own id
        sees_a = "mA" in want_m
        for url in (
            f"/api/v1/payments/{ids['payment']}",
            f"/api/v1/payments/{ids['payment']}/allocations",
            f"/api/v1/reservations/{ids['reservation']}",
            f"/api/v1/documents/{ids['document']}/url",
        ):
            r = await api.get(url)
            assert r.status_code == (200 if sees_a else 404), f"{ctx}{url}: {r.status_code}"
            if not sees_a:
                assert r.json()["title"] == "Not found"  # never "forbidden": the record's existence is not revealed
        r = await api.post(f"/api/v1/reservations/{ids['reservation']}/cancellation-terms", json={})
        assert (r.status_code == 404) == (not sees_a), f"{ctx}cancellation terms"
        reservations = ok(await api.post("/api/v1/reservations/search", json={"member_id": members["mA"]["id"]}))
        assert len(reservations["items"]) == (1 if sees_a else 0), ctx + "reservations list"

        # dashboard and follow-ups
        dash = ok(await api.get("/api/v1/dashboard"))
        # the widget lists the 50 oldest; members other tests left pending can push these newer ones off a full list
        pending = dash["approvals_pending"]
        mine_pending = [x for x in pending if x["id"] in by_mid]
        leaked = {by_mid[x["id"]] for x in mine_pending} - want_m
        assert not leaked, f"{ctx}dashboard shows members outside the scope: {sorted(leaked)}"
        if len(pending) < 50:
            same(mine_pending, by_mid, want_m - {"mA"}, ctx + "dashboard approvals pending")
        mine = {x["id"] for b in dash.get("follow_ups", []) for x in b["due_today"] + b["overdue"]}
        assert not (mine & set(by_lid)) - {leads[k]["id"] for k in want_l}, ctx + "lead follow-ups"
        due_calls = {c["id"] for c in ok(await api.get("/api/v1/calls/follow-ups"))}
        assert (ids["call"] in due_calls) == sees_a, ctx + "call follow-ups"

        # exports follow the scope (none of these roles has export.all)
        r = await api.post("/api/v1/exports/members", json={"q": q})
        rows = list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))
        exported = {numbers[x["membership_number"]] for x in rows if x.get("membership_number") in numbers}
        assert exported == want_m, f"{ctx}members export: expected {sorted(want_m)}, got {sorted(exported)}"
        r = await api.post("/api/v1/exports/payments", json={"member_id": members["mA"]["id"]})
        assert (len(list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))) > 0) == sees_a, ctx + "payments"


async def test_a_lead_without_a_salesperson_belongs_to_its_creator(api: Any, world: dict[str, Any]) -> None:
    """Own records: the salesperson or the creator. Own team: the same for everyone below in the chain. Assigning a
    salesperson later adds them; the creator keeps it."""
    lead, names, u = world["leads"]["lC"], world["usernames"], world["users"]

    async def sees(who: str) -> bool:
        await api.login(names[who], PW)
        return (await api.get(f"/api/v1/leads/{lead['id']}")).status_code == 200

    assert {w: await sees(w) for w in ("rm2", "manager", "rm1", "outsider", "k8")} == {
        "rm2": True,  # created it
        "manager": True,  # rm2 is two levels below
        "rm1": False,  # own records only: rm1 neither sells it nor created it
        "outsider": False,
        "k8": False,  # a Club8 lead
    }
    await api.login("demo.manager")
    ok(
        await api.patch(
            f"/api/v1/leads/{lead['id']}", json={"salesperson_id": u["outsider"], "version": lead["version"]}
        )
    )
    assert await sees("outsider") and await sees("rm2")


async def test_hand_over_and_bulk_reassignment(api: Any, world: dict[str, Any]) -> None:
    u, mA, names = world["users"], world["members"]["mA"], world["usernames"]

    async def sees(who: str) -> bool:
        await api.login(names[who], PW)
        return (await api.get(f"/api/v1/members/{mA['id']}")).status_code == 200

    assert await sees("rm1") and not await sees("rm2")
    await api.login("demo.manager")
    m = ok(await api.get(f"/api/v1/members/{mA['id']}"))
    ok(
        await api.patch(
            f"/api/v1/members/{mA['id']}", json={"relationship_manager_id": u["rm2"], "version": m["version"]}
        )
    )
    assert await sees("rm2") and not await sees("rm1")  # at once, both ways
    assert await sees("manager")  # rm2 is still in the manager's chain

    # bulk: back to rm1, with a reason; refused for someone without member.reassign
    body = {"from_user_id": u["rm2"], "to_user_id": u["rm1"], "member_ids": [mA["id"]], "reason": "Portfolio hand-over"}
    await api.login(names["rm2"], PW)
    assert (await api.post("/api/v1/members/reassign", json=body)).status_code == 403
    await api.login("demo.manager")
    assert ok(await api.post("/api/v1/members/reassign", json=body)) == {
        "count": 1,
        "membership_numbers": [mA["membership_number"]],
    }
    assert await sees("rm1") and not await sees("rm2")
    await api.login("demo.manager")
    log = ok(await api.post("/api/v1/activity-log/search", json={"member_id": mA["id"], "page_size": 100}))["items"]
    rm_changes = [x for x in log if x["action"] == "UPDATE" and "relationship_manager_id" in (x["changes"] or {})]
    assert len(rm_changes) == 2 and any("Portfolio hand-over" in x["summary"] for x in rm_changes)
    summary = ok(await api.post("/api/v1/activity-log/search", json={"action": "MEMBERS_REASSIGNED"}))["items"]
    assert any(mA["membership_number"] in (x["changes"] or {}).get("members", []) for x in summary)


async def test_duplicate_warnings_hide_records_outside_the_scope(api: Any, world: dict[str, Any]) -> None:
    members = world["members"]
    await api.login("demo.manager")
    mobile = {
        k: ok(await api.get(f"/api/v1/members/{members[k]['id']}"))["applicants"][0]["mobile"] for k in ("mA", "mC")
    }
    await api.login(world["usernames"]["rm1"], PW)
    club8 = (await master(api, "companies", "CLUB8"))["id"]
    for key, outside in (("mA", False), ("mC", True)):
        r = await api.post(
            "/api/v1/leads", json={"prospect_name": "Dup Check", "mobile": mobile[key], "company_id": club8}
        )
        assert r.status_code == 422 and r.json()["code"] == "ProbableDuplicate"
        match = next(x for x in r.json()["matches"] if x["kind"] == "MEMBER")
        assert match["outside_scope"] is outside and match["reasons"] == ["mobile"]
        if outside:
            assert match["ref"] is None and match["id"] is None and members[key]["membership_number"] not in r.text
        else:
            assert match["ref"] == members[key]["membership_number"] and match["id"] == members[key]["id"]
