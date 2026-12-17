"""Financial reconciliation primitives for normalized WB and accounting records.

Currency is RUB; input money is decimal text or Decimal, never binary float.
No inference of missing financial components or article-level allocations.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")


def money(value):
    if value is None:
        return None
    if isinstance(value, (float, bool)):
        raise ValueError("Use exact decimal money")
    try:
        result = Decimal(value)
        if not result.is_finite():
            raise ValueError("Invalid money")
        return result.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError):
        raise ValueError("Invalid money") from None


def contribution_margin(*, revenue, wb_charges, cost_of_goods, ad_cost, other_costs):
    """Net realized sales less distinct costs; signed refunds/credits allowed.
    Charges must exclude advertising if ad_cost is provided separately.
    All cost categories must be explicitly supplied (zero if confirmed absent).
    """
    revenue, charges, cogs, ad, other = map(
        money, (revenue, wb_charges, cost_of_goods, ad_cost, other_costs))
    if any(x is None for x in (revenue, charges, cogs, ad, other)):
        return {"margin_rub": None, "margin_pct": None}
    margin = revenue - charges - cogs - ad - other
    return {"margin_rub": margin,
            "margin_pct": (margin * 100 / revenue).quantize(CENT, rounding=ROUND_HALF_UP)
            if revenue > 0 else None}


@dataclass(frozen=True)
class ActLine:
    account: str
    document_id: str
    period_start: str
    period_end: str
    amount: str | Decimal | None


def reconcile_acts(wb_rows, accounting_rows, tolerance="0.01"):
    """Compare explicitly aligned document IDs and periods, not fuzzy amounts.
    Documents present only on one side are flagged separately.
    """
    tolerance = money(tolerance)
    if tolerance is None or tolerance < 0:
        raise ValueError("Invalid tolerance")
    def index(rows):
        result = {}
        for row in rows:
            key = (row.account, row.document_id, row.period_start, row.period_end)
            if any(not isinstance(x, str) or not x.strip() for x in key) or key in result:
                raise ValueError("Invalid or duplicate document key")
            result[key] = money(row.amount)
        return result
    a, b = index(wb_rows), index(accounting_rows)
    result = []
    for key in sorted(a.keys() | b.keys()):
        wb, accounting = a.get(key), b.get(key)
        diff = wb - accounting if wb is not None and accounting is not None else None
        status = ("missing_wb" if key not in a else "missing_accounting" if key not in b
                  else "unknown" if diff is None else "match" if abs(diff) <= tolerance else "mismatch")
        result.append(dict(zip(("account", "document_id", "period_start", "period_end"), key),
                           wb=wb, accounting=accounting, difference=diff, status=status))
    return result
