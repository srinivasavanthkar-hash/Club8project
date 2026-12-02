from typing import Any

from fastapi import APIRouter

from app.core.db import TransactionalRoute
from app.core.deps import CurrentUser, SessionDep
from app.core.schemas import SearchIn
from app.core.scope import ScopeDep
from app.search.service import global_search

router = APIRouter(route_class=TransactionalRoute, tags=["search"])


@router.post("/search")
async def search(
    body: SearchIn, user: CurrentUser, session: SessionDep, scope: ScopeDep
) -> dict[str, list[dict[str, Any]]]:
    """Global search. POST so what is typed (names, phone numbers) never appears in a URL (D-PRIV-2)."""
    return await global_search(session, body.q, user.permission_codes(), scope)
