"""Merge complete account-scoped source snapshots by WB nmId and date."""
from datetime import timedelta

from .wb_monitoring import DailyFacts
from .wb_monitoring_reports import DailyRow
from .wb_monitoring_source import MonitoringSourceError, _number


def merge_daily(account, day, funnel_products, buyouts=None, ad_spend=None, margins=None):
    """buyouts: {(date, nmId): (qty, rub)}; ad_spend/margins: {(date, nmId): rub}.
    None means unavailable source; empty dict means complete zero-activity source
    (margin is an exception: absent cost calculation stays unknown).
    Never combine data from different accounts in this function.
    """
    previous = day - timedelta(days=1)
    products = {}
    for item in funnel_products:
        try:
            product = item["product"]
            nm = product["nmId"]
            if type(nm) is not int or nm <= 0 or nm in products:
                raise ValueError()
            products[nm] = item
        except (KeyError, TypeError, ValueError):
            raise MonitoringSourceError("Invalid or duplicate funnel product") from None
    universe = set(products)
    for source in (buyouts, ad_spend, margins):
        if source is not None:
            for which, nm in source:
                if which in (day, previous):
                    universe.add(nm)
    result = []
    for nm in sorted(universe):
        item = products.get(nm)
        category = item["product"].get("subjectName") or "Без категории" if item else "Без категории"
        for which, period in ((day, "selected"), (previous, "past")):
            try:
                stat = item["statistic"][period] if item else {}
                if item and stat["period"] != {"start": which.isoformat(), "end": which.isoformat()}:
                    actual = stat["period"]
                    if actual["start"] != which.isoformat() or actual["end"] != which.isoformat():
                        raise ValueError()
                sales_qty, sales_rub = (None, None) if buyouts is None else buyouts.get((which, nm), (0, 0))
                ad_rub = None if ad_spend is None else ad_spend.get((which, nm), 0)
                margin = None if margins is None else margins.get((which, nm))
                result.append(DailyRow(account, category, which, DailyFacts(
                    orders_qty=_number(stat.get("orderCount")),
                    orders_rub=_number(stat.get("orderSum")),
                    carts=_number(stat.get("cartCount")),
                    sales_qty=_number(sales_qty), sales_rub=_number(sales_rub),
                    ad_rub=_number(ad_rub), margin_rub=margin,
                )))
            except (KeyError, ValueError, TypeError, AttributeError):
                raise MonitoringSourceError("Daily source merge failed") from None
    return result
