"""No API route takes search text (or any other free text) in the URL (docs/DECISIONS.md D-PRIV-2).

What staff type into a search box or a filter (names, phone numbers, emails) travels in a POST body, so it never
appears in a URL: not in Front Door or proxy logs, not in browser history, not in dev tools' address bar. Log and
telemetry scrubbing of query strings (core/logscrub.py, core/telemetry.py) stays as a second layer.

The check reads every route from the API's OpenAPI description, so routes added later are covered too: a text query
parameter is allowed only when its value is restricted to a fixed pattern or a fixed set of values (an id, a code, a
format), and no query parameter may carry a name that means search text. Routes hidden from the description
(health checks, /api/v1/meta) take no query parameters at all.
"""

from typing import Any

import pytest

from app.main import app

# Names that mean "what the user typed": never accepted as query parameters.
SEARCH_NAMES = {
    "q", "query", "search", "term", "text", "keyword", "keywords", "name", "full_name", "prospect_name", "mobile",
    "phone", "whatsapp", "email", "opc", "pan", "aadhaar", "reason", "note", "comments",
}  # fmt: skip
METHODS = {"get", "post", "put", "patch", "delete"}


@pytest.fixture(scope="module")
def spec() -> dict[str, Any]:
    return app.openapi()


def _free_text(schema: dict[str, Any]) -> bool:
    """A string with no pattern and no fixed set of values, directly, in a list, or as one option of several."""
    if "anyOf" in schema:
        return any(_free_text(s) for s in schema["anyOf"])
    if schema.get("type") == "array":
        return _free_text(schema.get("items", {}))
    if schema.get("type") == "string":
        return not (schema.get("pattern") or schema.get("enum") or schema.get("const") or schema.get("format"))
    return False


def test_lists_and_searches_are_post(spec: dict[str, Any]) -> None:
    paths = spec["paths"]
    for path in (
        "/api/v1/search",
        "/api/v1/members/search",
        "/api/v1/leads/search",
        "/api/v1/reservations/search",
        "/api/v1/activity-log/search",
        "/api/v1/exports/leads",
        "/api/v1/exports/members",
        "/api/v1/exports/payments",
        "/api/v1/exports/reservations",
        "/api/v1/exports/entitlement",
        "/api/v1/exports/activity-log",
        "/api/v1/reservations/{reservation_id}/cancellation-terms",
    ):
        assert set(paths[path]) & METHODS == {"post"}, path
    # the old GET lists are gone (POST /members and POST /leads create a record; there is no GET on either)
    for path in ("/api/v1/members", "/api/v1/leads", "/api/v1/reservations", "/api/v1/activity-log"):
        assert "get" not in paths.get(path, {}), path


def test_no_route_takes_search_text_as_a_query_parameter(spec: dict[str, Any]) -> None:
    offenders = []
    checked = 0
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            if method not in METHODS:
                continue
            for p in op.get("parameters", []):
                if p["in"] != "query":
                    continue
                checked += 1
                name = p["name"].lower()
                if name in SEARCH_NAMES:
                    offenders.append(f"{method.upper()} {path}: '{name}' is search text")
                elif _free_text(p.get("schema", {})):
                    offenders.append(f"{method.upper()} {path}: '{name}' takes free text")
    assert not offenders, "Send these in a POST body instead:\n" + "\n".join(offenders)
    assert checked > 0  # the description does list query parameters (ids, dates, flags)


def test_the_check_itself_catches_a_search_parameter() -> None:
    """The test above would fail for a route like the old GET /members?q=..."""
    from fastapi import FastAPI, Query

    probe = FastAPI()

    @probe.get("/members")
    def members(q: str | None = None, status: list[str] | None = Query(None), code: str = Query("A", pattern="^A$")):  # type: ignore[no-untyped-def]
        return {}

    params = {p["name"]: p for p in probe.openapi()["paths"]["/members"]["get"]["parameters"]}
    assert "q" in SEARCH_NAMES and _free_text(params["q"]["schema"])
    assert _free_text(params["status"]["schema"])
    assert not _free_text(params["code"]["schema"])


def test_list_and_search_bodies_refuse_unknown_fields() -> None:
    """A filter misspelt by a client is refused (422) rather than silently ignored."""
    from app.audit.router import ActivitySearch
    from app.core.schemas import SearchIn
    from app.exports.router import ActivityExport, LeadsExport, MembersExport, PaymentsExport
    from app.leads.schemas import LeadSearch
    from app.members.router import MemberSearch
    from app.reservations.router import CancellationTermsIn, ReservationSearch

    for model in (
        MemberSearch, LeadSearch, ReservationSearch, ActivitySearch, SearchIn, CancellationTermsIn,
        LeadsExport, MembersExport, PaymentsExport, ActivityExport,
    ):  # fmt: skip
        assert model.model_config.get("extra") == "forbid", model.__name__


def test_the_scrubber_still_removes_query_strings() -> None:
    """The second layer: if a URL with a query string is ever logged, the query is removed."""
    from app.core.logscrub import strip_query

    assert strip_query("/api/v1/anything?q=Asha%20Rao&mobile=9845012345") == "/api/v1/anything?[REDACTED]"
