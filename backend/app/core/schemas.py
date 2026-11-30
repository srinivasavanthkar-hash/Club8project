"""Shared Pydantic types."""

from decimal import Decimal
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer

T = TypeVar("T")

# Money / nights: Decimal in, string out (never float on the wire)
MoneyIn = Annotated[Decimal, Field(max_digits=14, decimal_places=2, ge=0)]
SignedMoney = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
NightsIn = Annotated[Decimal, Field(max_digits=5, decimal_places=1, ge=0)]
DecStr = Annotated[Decimal, PlainSerializer(lambda v: str(v), return_type=str)]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class PageParams(BaseModel):
    """Paging and sort of a list search. Lists are searched by POST with these and the filters in the JSON body, so
    typed names and phone numbers never appear in a URL (docs/DECISIONS.md D-PRIV-2). Unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(1, ge=1)
    page_size: int = Field(25, ge=1, le=200)
    sort: str | None = Field(None, max_length=40)  # "field" or "-field"

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def _one_or_many(v: object) -> object:
    return [v] if isinstance(v, str) else v


# A filter that takes one value or several ("ACTIVE" or ["ACTIVE", "EXPIRED"]).
StrList = Annotated[list[Annotated[str, Field(max_length=40)]] | None, BeforeValidator(_one_or_many)]
SearchText = Annotated[str | None, Field(max_length=100)]


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(min_length=1, max_length=100)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class Warning_(BaseModel):
    code: str
    message: str
