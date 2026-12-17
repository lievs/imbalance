"""Pure calculations for WB monitoring. No network or database access.

Inputs must be normalized by an account-scoped provider for a complete Moscow
calendar day. None means unavailable, never zero. Monetary units are rubles.
"""
from dataclasses import dataclass, fields
from math import isfinite


@dataclass(frozen=True)
class DailyFacts:
    orders_qty: float | None = None
    orders_rub: float | None = None
    sales_qty: float | None = None
    sales_rub: float | None = None
    ad_rub: float | None = None
    margin_rub: float | None = None
    carts: float | None = None


def ratio(numerator, denominator):
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def aggregate(rows):
    """Sum only complete fields; recompute ratios after aggregation."""
    rows = list(rows)
    result = {}
    for field in fields(DailyFacts):
        values = [getattr(row, field.name) for row in rows]
        result[field.name] = sum(values) if values and all(v is not None for v in values) else None
    return DailyFacts(**result)


def metrics(facts):
    result = {f.name: getattr(facts, f.name) for f in fields(DailyFacts)}
    for name, numerator, denominator in (
        ("drr_orders", facts.ad_rub, facts.orders_rub),
        ("drr_sales", facts.ad_rub, facts.sales_rub),
        ("margin_pct", facts.margin_rub, facts.sales_rub),
    ):
        value = ratio(numerator, denominator)
        result[name] = value * 100 if value is not None else None
    return result


def change_pct(current, previous):
    if current is None or previous is None or previous == 0:
        return None
    return (current - previous) / abs(previous) * 100


def comparison(today, yesterday):
    current, previous = metrics(today), metrics(yesterday)
    return {
        key: {
            "value": value,
            "change_pct": change_pct(value, previous[key]),
            "change_pp": value - previous[key]
            if key in ("drr_orders", "drr_sales", "margin_pct")
            and value is not None and previous[key] is not None else None,
        }
        for key, value in current.items()
    }


@dataclass(frozen=True)
class CampaignFacts:
    campaign_id: str
    ad_rub: float | None = None
    carts: float | None = None
    orders_rub: float | None = None
    sales_rub: float | None = None
    main_impressions: float | None = None
    total_impressions: float | None = None


def campaign_metrics(facts):
    result = {"cart_cost": ratio(facts.ad_rub, facts.carts)}
    for key, n, d in (
        ("drr_orders", facts.ad_rub, facts.orders_rub),
        ("drr_sales", facts.ad_rub, facts.sales_rub),
        ("main_share", facts.main_impressions, facts.total_impressions),
    ):
        value = ratio(n, d)
        result[key] = value * 100 if value is not None else None
    return result


def campaign_alerts(facts, limits):
    """Limits are already resolved for the account/campaign; percentages 0..100+."""
    measured = campaign_metrics(facts)
    alerts = []
    for key, limit in limits.items():
        if key not in measured:
            raise ValueError("Unknown campaign metric: " + key)
        if limit is None:
            continue
        if not isfinite(limit) or limit < 0:
            raise ValueError("Invalid limit: " + key)
        value = measured[key]
        if value is not None and value > limit:
            alerts.append({"metric": key, "value": value, "limit": limit})
    if facts.ad_rub is not None and facts.ad_rub > 0 and facts.carts == 0:
        alerts.append({"metric": "spend_without_carts", "value": facts.ad_rub, "limit": None})
    return alerts


def stock_days(stock_qty, sales_qty, period_days):
    """Physical sellable stock / realized daily sales, not daily orders."""
    if period_days <= 0:
        raise ValueError("period_days must be positive")
    if stock_qty is None or sales_qty is None or stock_qty < 0 or sales_qty < 0:
        return None
    if sales_qty == 0:
        return float("inf") if stock_qty > 0 else None
    return stock_qty * period_days / sales_qty


def excess_stock(rows, period_days=30, threshold=60):
    """Rows must be preaggregated by account/category/article; no sales is separate."""
    result = []
    for row in rows:
        days = stock_days(row["stock_qty"], row["sales_qty"], period_days)
        if days is not None and days > threshold:
            result.append({**row, "stock_days": days if isfinite(days) else None,
                           "no_sales": not isfinite(days)})
    return sorted(result, key=lambda row: (not row["no_sales"], -(row["stock_days"] or 0)))


_LABELS = (
    ("orders_qty", "Заказы, шт."), ("orders_rub", "Заказы, ₽"),
    ("sales_qty", "Продажи, шт."), ("sales_rub", "Продажи, ₽"),
    ("drr_orders", "ДРР заказов"), ("drr_sales", "ДРР продаж"),
    ("ad_rub", "РК, ₽"), ("margin_rub", "Маржа, ₽"),
    ("margin_pct", "Маржа, %"), ("carts", "Корзины"),
)


def _number(value, decimals=0):
    return "н/д" if value is None else f"{value:,.{decimals}f}".replace(",", " ").replace(".", ",")


def render_daily(title, today, yesterday):
    """Plain-text Telegram-ready report; caller supplies account/category/date."""
    lines = ["📊 " + title]
    for key, label in _LABELS:
        entry = comparison(today, yesterday)[key]
        percent = key in ("drr_orders", "drr_sales", "margin_pct")
        value = _number(entry["value"], 1 if percent else 0)
        if percent and entry["value"] is not None:
            value += "%"
        delta = entry["change_pct"]
        if delta is None:
            trend = "⚪ н/д"
        elif delta == 0:
            trend = "⚪ 0%"
        else:
            favorable = delta < 0 if key.startswith("drr_") else delta > 0
            # Advertising expenditure is not inherently good or bad.
            icon = "⚪" if key == "ad_rub" else ("🟢" if favorable else "🔴")
            trend = f"{icon} {delta:+.1f}%".replace(".", ",")
        if entry["change_pp"] is not None:
            trend += f" ({entry['change_pp']:+.1f} п.п.)".replace(".", ",")
        lines.append(f"{label}: {value} · {trend}")
    return "\n".join(lines)
