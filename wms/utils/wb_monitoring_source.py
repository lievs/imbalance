"""Read-only WB sales funnel adapter (orders and carts by order cohort).

Buyouts from the funnel are attributed to the order date, not the actual
sale date; do not report them as daily realized sales.
"""
from datetime import date, timedelta
from math import isfinite
import time

import requests

from .wb_monitoring import DailyFacts
from .wb_monitoring_reports import DailyRow

URL = "https://seller-analytics-api.wildberries.ru/api/analytics/v3/sales-funnel/products"


class MonitoringSourceError(RuntimeError):
    pass


def _number(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
        raise MonitoringSourceError("Invalid numeric field in WB funnel")
    return value


def fetch_funnel(token, day, session=None, sleep=time.sleep, page_size=1000):
    """Fetch complete pages for one account and date, fail on incomplete data."""
    if not token or not isinstance(day, date) or not 1 <= page_size <= 1000:
        raise ValueError("token, date and valid page size required")
    client = session or requests
    seen = set()
    previous = day - timedelta(days=1)
    for page_no in range(1000):
        if page_no:
            sleep(21)
        payload = {
            "selectedPeriod": {"start": day.isoformat(), "end": day.isoformat()},
            "pastPeriod": {"start": previous.isoformat(), "end": previous.isoformat()},
            "skipDeletedNm": False, "limit": page_size, "offset": page_no * page_size,
        }
        try:
            response = client.post(URL, headers={"Authorization": token}, json=payload, timeout=45)
            if response.status_code != 200:
                raise MonitoringSourceError(f"WB funnel HTTP {response.status_code}")
            data = response.json()
            products = data["data"]["products"]
            if not isinstance(products, list) or len(products) > page_size:
                raise ValueError()
        except (requests.RequestException, ValueError, KeyError, TypeError):
            raise MonitoringSourceError("WB funnel request or schema failed") from None
        for item in products:
            try:
                nm_id = item["product"]["nmId"]
            except (KeyError, TypeError):
                raise MonitoringSourceError("WB funnel product ID missing") from None
            if not isinstance(nm_id, int) or nm_id in seen:
                raise MonitoringSourceError("WB funnel pagination contains invalid or duplicate ID")
            seen.add(nm_id)
            yield item
        if len(products) < page_size:
            return
    raise MonitoringSourceError("WB funnel pagination limit exceeded")


def funnel_rows(account, day, products):
    """Convert both periods from one full response; keep unavailable KPIs null."""
    rows = []
    for item in products:
        try:
            product = item["product"]
            category = product.get("subjectName") or "Без категории"
            for key, which in (("selected", day), ("past", day - timedelta(days=1))):
                stat = item["statistic"][key]
                period = stat["period"]
                if period["start"] != which.isoformat() or period["end"] != which.isoformat():
                    raise MonitoringSourceError("WB funnel returned an unexpected period")
                rows.append(DailyRow(account, category, which, DailyFacts(
                    orders_qty=_number(stat.get("orderCount")),
                    orders_rub=_number(stat.get("orderSum")),
                    carts=_number(stat.get("cartCount")),
                )))
        except (KeyError, TypeError, AttributeError):
            raise MonitoringSourceError("WB funnel statistic schema failed") from None
    return rows


def collect_account(account, token, day, **kwargs):
    # Materialize before returning: never publish partially retrieved pages.
    return funnel_rows(account, day, list(fetch_funnel(token, day, **kwargs)))
