"""Pure entitlement rules.

Model
-----
Nights live in *buckets* keyed by their origin membership year. A membership year is the
calendar year (DECISIONS D-07). Each ledger entry carries a signed `delta` against one bucket:

    ALLOCATION(+) BONUS(+) HOLD(-) HOLD_RELEASE(+) DEDUCTION(-) DEDUCTION_ADJUST(+/-)
    CREDIT_BACK(+) EXPIRED(-) MANUAL_ADJUSTMENT(+/-)

Available nights in a bucket = sum(delta). A booking whose check-in falls in use-year Y may draw on:
  * SAVED buckets     Y-save_years .. Y-1 (not yet expired)
  * CURRENT bucket    Y
  * BORROWED buckets  Y+1 .. Y+borrow_years (never beyond last year of use)
Default consumption order: oldest saved -> current -> borrowed (nearest first).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from app.core.errors import RuleViolation
from app.core.money import ZERO, nights, round_to_half_night


class EntryType(StrEnum):
    ALLOCATION = "ALLOCATION"
    BONUS = "BONUS"
    HOLD = "HOLD"
    HOLD_RELEASE = "HOLD_RELEASE"
    DEDUCTION = "DEDUCTION"
    DEDUCTION_ADJUST = "DEDUCTION_ADJUST"
    CREDIT_BACK = "CREDIT_BACK"
    EXPIRED = "EXPIRED"
    MANUAL_ADJUSTMENT = "MANUAL_ADJUSTMENT"


class BucketKind(StrEnum):
    SAVED = "SAVED"
    CURRENT = "CURRENT"
    BORROWED = "BORROWED"


@dataclass(frozen=True)
class LedgerEntry:
    origin_year: int
    entry_type: EntryType
    delta: Decimal
    use_year: int | None = None  # year of stay for HOLD/DEDUCTION/CREDIT_BACK entries
    reservation_ref: str | None = None


@dataclass(frozen=True)
class EntitlementPolicy:
    first_year: int
    last_year: int
    save_years: int = 2
    borrow_years: int = 2
    consumption_order: tuple[BucketKind, ...] = (BucketKind.SAVED, BucketKind.CURRENT, BucketKind.BORROWED)


def balances(entries: Iterable[LedgerEntry]) -> dict[int, Decimal]:
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for e in entries:
        out[e.origin_year] = nights(out[e.origin_year] + e.delta)
    return dict(out)


def is_expired(origin_year: int, on: date, save_years: int) -> bool:
    """A bucket may be used until 31-Dec of origin_year + save_years."""
    return on.year > origin_year + save_years


def eligible_buckets(use_year: int, on: date, policy: EntitlementPolicy) -> list[tuple[int, BucketKind]]:
    if not policy.first_year <= use_year <= policy.last_year:
        raise RuleViolation(
            f"Stay year {use_year} is outside the membership period {policy.first_year}-{policy.last_year}",
            code="OutsideMembershipPeriod",
        )
    saved = [
        (y, BucketKind.SAVED)
        for y in range(use_year - policy.save_years, use_year)
        if y >= policy.first_year
        and not is_expired(y, on, policy.save_years)
        and not is_expired(y, date(use_year, 1, 1), policy.save_years)
    ]
    current = [(use_year, BucketKind.CURRENT)]
    borrowed = [
        (y, BucketKind.BORROWED)
        for y in range(use_year + 1, use_year + policy.borrow_years + 1)
        if y <= policy.last_year
    ]
    groups = {BucketKind.SAVED: saved, BucketKind.CURRENT: current, BucketKind.BORROWED: borrowed}
    ordered: list[tuple[int, BucketKind]] = []
    for kind in policy.consumption_order:
        ordered.extend(groups[kind])
    return ordered


@dataclass(frozen=True)
class PlanLine:
    origin_year: int
    kind: BucketKind
    nights: Decimal


@dataclass(frozen=True)
class ConsumptionPlan:
    lines: list[PlanLine]
    entitlement_nights: Decimal
    shortfall: Decimal  # nights not covered by entitlement; may be booked as paid ADDITIONAL_NIGHTS

    def by_year(self) -> dict[int, Decimal]:
        return {ln.origin_year: ln.nights for ln in self.lines}


def plan_consumption(
    required: Decimal,
    use_year: int,
    on: date,
    available: Mapping[int, Decimal],
    policy: EntitlementPolicy,
) -> ConsumptionPlan:
    required = nights(required)
    if required <= ZERO:
        raise RuleViolation("Nights to deduct must be positive", code="NightsPositive")
    remaining = required
    lines: list[PlanLine] = []
    for year, kind in eligible_buckets(use_year, on, policy):
        if remaining <= ZERO:
            break
        avail = available.get(year, ZERO)
        take = min(avail, remaining)
        if take > ZERO:
            lines.append(PlanLine(year, kind, nights(take)))
            remaining = nights(remaining - take)
    used = nights(required - remaining)
    return ConsumptionPlan(lines, used, remaining)


# ---------------------------------------------------------------- deduction matrix
@dataclass(frozen=True)
class MatrixRule:
    """None means wildcard. More specific rules (fewer wildcards) win."""

    booked_category: str | None
    booked_season: str | None
    booked_unit_type: str | None
    purchased_category: str | None
    purchased_season: str | None
    purchased_unit_type: str | None
    multiplier: Decimal

    def matches(self, booked: tuple[str, str, str], purchased: tuple[str, str, str]) -> bool:
        pairs = zip(
            (
                self.booked_category,
                self.booked_season,
                self.booked_unit_type,
                self.purchased_category,
                self.purchased_season,
                self.purchased_unit_type,
            ),
            (*booked, *purchased),
            strict=True,
        )
        return all(want is None or want == have for want, have in pairs)

    @property
    def specificity(self) -> int:
        return sum(
            x is not None
            for x in (
                self.booked_category,
                self.booked_season,
                self.booked_unit_type,
                self.purchased_category,
                self.purchased_season,
                self.purchased_unit_type,
            )
        )


@dataclass(frozen=True)
class DeductionCalc:
    stay_nights: int
    multiplier: Decimal
    nights_to_deduct: Decimal
    explanation: str


MULTIPLIER_PLACES = Decimal("0.00000001")  # deduction_matrix.multiplier is numeric(12,8): 1/3 -> 0.33333333
_SUM_PLACES = Decimal("0.0001")  # a stay's exact total is taken to 4 places before rounding to the half night


def rule_multiplier(
    booked: tuple[str, str, str], purchased: tuple[str, str, str], rules: Sequence[MatrixRule]
) -> tuple[Decimal, str]:
    """Nights used per night booked, and where it came from. Most specific matching rule wins; 1:1 when the booking
    matches the purchase and no rule says otherwise; any other combination is blocked."""
    candidates = [r for r in rules if r.matches(booked, purchased)]
    if candidates:
        return max(candidates, key=lambda r: r.specificity).multiplier, "night rules"
    if booked == purchased:
        return Decimal(1), "default 1:1 (booking matches purchase)"
    raise RuleViolation(
        f"No night rule is configured for booking {'/'.join(booked)} against purchased {'/'.join(purchased)}",
        code="NoDeductionRule",
    )


def _fmt(d: Decimal) -> str:
    """A multiplier as people read it: 2, 1.5, 0.33 (never 2.00000000)."""
    q = d.quantize(Decimal("0.01")) if d != d.quantize(Decimal("0.01")) else d
    return f"{q.normalize():f}"


def calculate_stay_deduction(
    night_seasons: Sequence[str],
    booked_category: str,
    booked_unit_type: str,
    purchased: tuple[str, str, str],
    rules: Sequence[MatrixRule],
    rounding_mode: str = "UP",
) -> DeductionCalc:
    """Nights used for one room (Club8 night rules v3, confirmed 10-12-2026): each night is priced with its own
    season, nights used = sum over nights of (category rate x room-type rate + season extra), which the night-rules
    table holds per cell; the stay's total is then rounded (default UP) to the half night."""
    if len(night_seasons) < 1:
        raise RuleViolation("Stay must be at least one night", code="StayNights")
    per_season: dict[str, tuple[int, Decimal, str]] = {}
    exact = ZERO
    for season in night_seasons:
        if season not in per_season:
            mult, src = rule_multiplier((booked_category, season, booked_unit_type), purchased, rules)
            per_season[season] = (0, mult, src)
        n, mult, src = per_season[season]
        per_season[season] = (n + 1, mult, src)
        exact += mult
    exact = exact.quantize(_SUM_PLACES)
    deduct = round_to_half_night(exact, rounding_mode)
    stay = len(night_seasons)
    parts = [f"{n} x {s} {_fmt(m)}" for s, (n, m, _src) in per_season.items()]
    srcs = sorted({src for _n, _m, src in per_season.values()})
    mult_shown = next(iter(per_season.values()))[1] if len(per_season) == 1 else (exact / stay).quantize(_SUM_PLACES)
    rounded = "" if deduct == exact else f" = {_fmt(exact)}, rounded {rounding_mode.lower()} to the half night"
    return DeductionCalc(
        stay,
        mult_shown,
        deduct,
        f"{stay} night(s): {' + '.join(parts)}{rounded} = {deduct} entitlement night(s) "
        f"({', '.join(srcs)}; booked {booked_category}/{booked_unit_type}, purchased {'/'.join(purchased)})",
    )


def calculate_deduction(
    stay_nights: int,
    booked: tuple[str, str, str],  # (category, season, unit_type) codes
    purchased: tuple[str, str, str],
    rules: Sequence[MatrixRule],
    rounding_mode: str = "UP",
) -> DeductionCalc:
    """Every night in the same season (see calculate_stay_deduction for a stay across seasons)."""
    if stay_nights < 1:
        raise RuleViolation("Stay must be at least one night", code="StayNights")
    return calculate_stay_deduction([booked[1]] * stay_nights, booked[0], booked[2], purchased, rules, rounding_mode)


# ---------------------------------------------------------------- reschedule adjust
def adjustment_entries(old: Mapping[int, Decimal], new: Mapping[int, Decimal]) -> dict[int, Decimal]:
    """Delta per bucket to move an existing deduction from `old` to `new` (never a second deduction).

    Positive delta = nights returned to bucket, negative = more nights taken.
    """
    out: dict[int, Decimal] = {}
    for y in set(old) | set(new):
        d = nights(old.get(y, ZERO) - new.get(y, ZERO))
        if d != ZERO:
            out[y] = d
    return out


# ---------------------------------------------------------------- cancellation credit
@dataclass(frozen=True)
class CancellationTier:
    min_days: int  # inclusive
    max_days: int | None  # inclusive; None = open-ended
    credit_percent: Decimal


DEFAULT_TIERS = (  # seed values; boundary decision D-11: exactly 30 and exactly 15 days -> 50%
    CancellationTier(31, None, Decimal(100)),
    CancellationTier(15, 30, Decimal(50)),
    CancellationTier(0, 14, Decimal(0)),
)


def cancellation_credit(
    deducted_by_year: Mapping[int, Decimal],
    cancel_date: date,
    check_in: date,
    tiers: Sequence[CancellationTier],
    rounding_mode: str = "DOWN",
) -> tuple[Decimal, dict[int, Decimal], CancellationTier]:
    """Returns (total credited, credit per bucket, tier applied).

    Credit is rounded to the half night (default DOWN, D-12) and returned to buckets in reverse
    consumption order (latest origin year first), never more than was taken from each bucket.
    """
    days = (check_in - cancel_date).days
    tier = next((t for t in tiers if days >= t.min_days and (t.max_days is None or days <= t.max_days)), None)
    if tier is None:
        tier = CancellationTier(days, days, ZERO)  # e.g. cancelled after check-in
    total = sum(deducted_by_year.values(), ZERO)
    credit = round_to_half_night(total * tier.credit_percent / Decimal(100), rounding_mode)
    per_year: dict[int, Decimal] = {}
    left = credit
    for y in sorted(deducted_by_year, reverse=True):
        if left <= ZERO:
            break
        give = min(deducted_by_year[y], left)
        per_year[y] = nights(give)
        left = nights(left - give)
    return credit, per_year, tier


# ---------------------------------------------------------------- expiry
def expiry_entries(entries: Iterable[LedgerEntry], on: date, policy: EntitlementPolicy) -> list[LedgerEntry]:
    """EXPIRED entries for every bucket whose save window has closed and still has a positive balance.
    Idempotent: once expired the balance is zero so nothing more is produced."""
    out = []
    for year, bal in sorted(balances(entries).items()):
        if bal > ZERO and is_expired(year, on, policy.save_years):
            out.append(LedgerEntry(year, EntryType.EXPIRED, -bal))
    return out


# ---------------------------------------------------------------- member view
@dataclass
class YearView:
    year: int
    allocated: Decimal = ZERO
    bonus: Decimal = ZERO
    saved_in: Decimal = ZERO  # nights from earlier years used for stays in this year
    used: Decimal = ZERO  # this bucket's nights deducted for stays in this year
    used_later: Decimal = ZERO  # this bucket's nights used in later years (saved)
    borrowed_out: Decimal = ZERO  # this bucket's nights used for stays in earlier years
    on_hold: Decimal = ZERO
    credited_back: Decimal = ZERO
    expired: Decimal = ZERO
    adjustments: Decimal = ZERO
    remaining: Decimal = ZERO
    flags: list[str] = field(default_factory=list)


def year_views(entries: Sequence[LedgerEntry], policy: EntitlementPolicy, today: date) -> list[YearView]:
    views = {y: YearView(y) for y in range(policy.first_year, policy.last_year + 1)}
    for e in entries:
        v = views.setdefault(e.origin_year, YearView(e.origin_year))
        t = e.entry_type
        if t is EntryType.ALLOCATION:
            v.allocated += e.delta
        elif t is EntryType.BONUS:
            v.bonus += e.delta
        elif t in (EntryType.HOLD, EntryType.HOLD_RELEASE):
            v.on_hold -= e.delta
        elif t in (EntryType.DEDUCTION, EntryType.DEDUCTION_ADJUST):
            n = -e.delta
            uy = e.use_year if e.use_year is not None else e.origin_year
            if uy == e.origin_year:
                v.used += n
            elif uy > e.origin_year:
                v.used_later += n
                if uy in views:
                    views[uy].saved_in += n
            else:
                v.borrowed_out += n
        elif t is EntryType.CREDIT_BACK:
            v.credited_back += e.delta
        elif t is EntryType.EXPIRED:
            v.expired -= e.delta
        else:
            v.adjustments += e.delta
    bal = balances(entries)
    for y, v in views.items():
        v.remaining = nights(bal.get(y, ZERO))
        if is_expired(y, today, policy.save_years):
            v.flags.append("EXPIRED_WINDOW")
    return [views[y] for y in sorted(views)]
