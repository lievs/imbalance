"""Pure stock reconciliation and supply forecasts; no mutation of shipment plans."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import floor, ceil, isfinite


def _qty(value):
    if value is None:
        return None
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError("Invalid stock quantity")
    return value


@dataclass(frozen=True)
class StockLine:
    account: str
    location: str
    barcode: str
    qty: float | None


def reconcile_stock(left, right):
    """Compare the SAME account, location and barcode on both sources.
    Missing row is unknown, not zero. Duplicate keys fail rather than sum
    potentially overlapping records. Caller must align snapshot timestamps.
    """
    def index(rows):
        result = {}
        for row in rows:
            key = (row.account, row.location, row.barcode)
            if any(not isinstance(x, str) or not x.strip() for x in key) or key in result:
                raise ValueError("Invalid or duplicate stock key")
            result[key] = _qty(row.qty)
        return result
    a, b = index(left), index(right)
    result = []
    for key in sorted(a.keys() | b.keys()):
        x, y = a.get(key), b.get(key)
        diff = x - y if x is not None and y is not None else None
        result.append({"account": key[0], "location": key[1], "barcode": key[2],
                       "left": x, "right": y, "difference": diff,
                       "status": "unknown" if diff is None else ("match" if diff == 0 else "mismatch")})
    return result


def forecast_supply(*, orders_per_day, buyout_fraction, horizon_days, available,
                    inbound_to_wb, to_client, from_client):
    """Expected demand = orders/day × buyout fraction × horizon.
    Return forecast = known WB-bound returns + floor(client-bound × non-buyout).
    Pipeline quantities must be disjoint and excluded from available.
    Horizon assumes all listed inbound and returns arrive within it.
    """
    values = [orders_per_day, horizon_days, available, inbound_to_wb, to_client, from_client]
    for value in values:
        _qty(value)
    if buyout_fraction is not None:
        if type(buyout_fraction) not in (int, float) or not isfinite(buyout_fraction):
            raise ValueError("Invalid buyout fraction")
        buyout_fraction = min(1, max(0, buyout_fraction))
    if buyout_fraction is None or any(v is None for v in values):
        return {"expected_returns": None, "expected_demand": None, "projected_stock": None,
                "required_supply": None, "coverage_days": None}
    returns = from_client + floor(to_client * (1 - buyout_fraction) + 1e-9)
    daily = orders_per_day * buyout_fraction
    demand = daily * horizon_days
    projected = available + inbound_to_wb + returns
    return {"expected_returns": returns, "expected_demand": demand,
            "projected_stock": projected, "required_supply": max(0, ceil(demand - projected)),
            "coverage_days": projected / daily if daily else None}
