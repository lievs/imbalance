"""Current WB warehouse stock (FBW) and operational 30-day stock cover."""
from collections import defaultdict
from datetime import timedelta
import time

import requests

from .wb_monitoring_source import MonitoringSourceError, _number

URL = "https://seller-analytics-api.wildberries.ru/api/analytics/v1/stocks-report/wb-warehouses"


def fetch_warehouse_stock(token, *, session=None, sleep=time.sleep, page_size=250000):
    if not token or not 1 <= page_size <= 250000:
        raise ValueError("token and valid page size required")
    client = session or requests
    rows = []
    seen = set()
    for page in range(1000):
        if page:
            sleep(21)
        try:
            response = client.post(URL, headers={"Authorization": token},
                                   json={"nmIds": [], "chrtIds": [], "limit": page_size,
                                         "offset": page * page_size}, timeout=60)
            if response.status_code == 204:
                return rows
            if response.status_code != 200:
                raise MonitoringSourceError(f"WB stock HTTP {response.status_code}")
            items = response.json()["data"]["items"]
            if not isinstance(items, list) or len(items) > page_size:
                raise ValueError()
            for item in items:
                key = (item["nmId"], item["chrtId"], item["warehouseId"])
                if key in seen:
                    raise ValueError()
                seen.add(key)
                rows.append(item)
            if len(items) < page_size:
                return rows
        except (requests.RequestException, ValueError, KeyError, TypeError):
            raise MonitoringSourceError("WB stock request or schema failed") from None
    raise MonitoringSourceError("WB stock pagination limit exceeded")


def stock_by_product(items):
    totals = defaultdict(lambda: dict(stock_qty=0, to_client=0, from_client=0))
    for item in items:
        try:
            nm = item["nmId"]
            if type(nm) is not int or nm <= 0:
                raise ValueError()
            for target, source in (("stock_qty", "quantity"), ("to_client", "inWayToClient"),
                                   ("from_client", "inWayFromClient")):
                value = _number(item[source])
                if value is None:
                    raise ValueError()
                totals[nm][target] += value
        except (ValueError, KeyError, TypeError):
            raise MonitoringSourceError("Invalid WB stock row") from None
    return dict(totals)


def cover_rows(account, products, stock, buyouts, day, period_days=30):
    """Current sellable WB stock / average operational buyouts over closed days.
    Excludes pipeline stock; unknown sales history must be passed as None.
    """
    if period_days <= 0:
        raise ValueError("period_days must be positive")
    metadata = {p["product"]["nmId"]: p["product"] for p in products}
    start = day - timedelta(days=period_days - 1)
    sales = defaultdict(int)
    if buyouts is not None:
        for (which, nm), (qty, _) in buyouts.items():
            if start <= which <= day:
                sales[nm] += qty
    for nm, quantities in sorted(stock.items()):
        product = metadata.get(nm, {})
        yield {"account": account, "category": product.get("subjectName") or "Без категории",
               "article": str(nm), "vendor_code": product.get("vendorCode"),
               **quantities, "sales_qty": None if buyouts is None else sales[nm]}
