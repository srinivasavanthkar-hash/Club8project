"""Duplicate detection for members after the Aadhaar change (docs/DECISIONS.md D-03, D-PRIV-1).

A new application that shares exactly one of name + date of birth, mobile, email or PAN with an existing member is
flagged as a probable duplicate of that member, with that one reason and a link to the record. Sharing only an Aadhaar
number is not a signal any more: only its masked last 4 digits are stored. Fictitious data.
"""

import random
from typing import Any

import pytest

from app.demo_scenario import fake_aadhaar
from tests.integration.helpers import member_payload, ok

pytestmark = pytest.mark.integration


async def test_member_duplicates_by_name_dob_mobile_email_and_pan(api: Any) -> None:
    await api.login("demo.sales")
    aadhaar = fake_aadhaar(random.Random(20261201))
    base = await member_payload(api)
    base["applicant1"]["dob"] = "1979-05-17"
    base["applicant1"]["kyc"].append({"id_type": "AADHAAR", "value": aadhaar})
    existing = ok(await api.post("/api/v1/members", json=base), 201)
    a1 = base["applicant1"]

    async def flagged(change: Any) -> list[dict[str, Any]]:
        p = await member_payload(api)  # fresh name, mobile, email and PAN
        change(p)
        r = await api.post("/api/v1/members", json=p)
        assert r.status_code == 422 and r.json()["code"] == "ProbableDuplicate", r.text
        return [m for m in r.json()["matches"] if m["id"] == existing["id"]]

    cases = {
        "name + date of birth": lambda p: p["applicant1"].update(full_name=a1["full_name"].upper(), dob=a1["dob"]),
        "mobile": lambda p: p["applicant1"].update(mobile=a1["mobile"]),
        "email": lambda p: p.update(email=base["email"]),
        "PAN": lambda p: p["applicant1"].update(kyc=[{"id_type": "PAN", "value": a1["kyc"][0]["value"].lower()}]),
    }
    for reason, change in cases.items():
        match = await flagged(change)
        assert len(match) == 1 and match[0]["reasons"] == [reason], (reason, match)
        assert match[0]["kind"] == "MEMBER" and match[0]["ref"] == existing["membership_number"]

    # the same name with another date of birth, or the same Aadhaar alone, is not a duplicate
    other = await member_payload(api)
    other["applicant1"].update(full_name=a1["full_name"], dob="1981-02-03")
    other["applicant1"]["kyc"].append({"id_type": "AADHAAR", "value": aadhaar})
    ok(await api.post("/api/v1/members", json=other), 201)
