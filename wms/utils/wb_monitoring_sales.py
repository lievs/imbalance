"""Operational buyouts from WB Order Feed, grouped by Moscow status date.

This is a current-status snapshot, not an immutable sales ledger. Later
returns can change historical figures; financial reconciliation is separate.
"""
from collections import defaultdict
from datetime import date, datetime, time as clock, timedelta, timezone
import time

import requests

from .wb_monitoring_source import MonitoringSourceError, _number

URL = "https://seller-analytics-api.wildberries.ru/api/analytics/v1/order-feed"
MSK = timezone(timedelta(hours=3))


def fetch_order_feed(token, first, last, *, interval=10801, page_size=10000,
                     session=None, sleep=time.sleep):
    """For verified personal/service token use interval=61.
    Rate coordination across independent calls is the caller's responsibility.
    """
    if not token or not isinstance(first, date) or not isinstance(last, date):
        raise ValueError("token and dates required")
    if first > last or (last - first).days >= 31 or not 1 <= page_size <= 10000 or interval < 60:
        raise ValueError("invalid period, page size or interval")
    client = session or requests
    period = {"start": datetime.combine(first, clock.min, MSK).isoformat(),
              "end": datetime.combine(last, clock.max, MSK).isoformat()}
    snapshot = None
    seen = set()
    result = []
    for page in range(1000):
        if page:
            sleep(interval)
        pagination = {"offset": page * page_size, "limit": page_size}
        if snapshot:
            pagination["snapshotTime"] = snapshot
        try:
            response = client.post(URL, headers={"Authorization": token},
                                   json={"selectedPeriod": period, "pagination": pagination},
                                   timeout=45)
            if response.status_code != 200:
                raise MonitoringSourceError(f"WB order feed HTTP {response.status_code}")
            data = response.json()["data"]
            orders = data["orders"]
            if data["currency"] != "RUB" or not isinstance(orders, list) or len(orders) > page_size:
                raise ValueError()
            stamp = data.get("snapshotTime")
            if snapshot is None:
                snapshot = stamp
            if (stamp and stamp != snapshot) or (orders and not snapshot):
                raise ValueError()
            if not orders:
                return result
            for item in orders:
                key = item["srid"]
                if not isinstance(key, str) or not key or key in seen:
                    raise ValueError()
                seen.add(key)
                result.append(item)
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            raise MonitoringSourceError("WB order feed request or schema failed") from None
    raise MonitoringSourceError("WB order feed pagination limit exceeded")


def buyouts_by_product(records, first, last):
    """Return {(day, nmId): (quantity, seller-price revenue)}.
    Only current buyout statuses count, not cancellations or returns.
    """
    totals = defaultdict(lambda: [0, 0])
    seen = set()
    for row in records:
        try:
            key = row["srid"]
            if key in seen:
                raise ValueError()
            seen.add(key)
            if row["status"] not in ("created", "buyout", "cancel", "return", "returnDefective"):
                raise ValueError()
            if row["status"] != "buyout":
                continue
            updated = datetime.fromisoformat(row["updatedAt"].replace("Z", "+00:00"))
            if updated.tzinfo is None:
                raise ValueError()
            day = updated.astimezone(MSK).date()
            nm = row["nmId"]
            price = _number(row["sellerPrice"])
            if not first <= day <= last or type(nm) is not int or nm <= 0 or price is None:
                raise ValueError()
            totals[day, nm][0] += 1
            totals[day, nm][1] += price
        except (KeyError, ValueError, TypeError, AttributeError):
            raise MonitoringSourceError("Invalid WB buyout record") from None
    return {key: tuple(value) for key, value in totals.items()}
