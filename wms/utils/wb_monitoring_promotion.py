"""Read-only promotion v4 adapter. No campaign mutations."""
from collections import defaultdict
from datetime import date
import time

import requests

from .wb_monitoring import CampaignFacts
from .wb_monitoring_source import MonitoringSourceError, _number

URL = "https://advert-api.wildberries.ru/api/advert/v4/fullstats"


def fetch_promotion(token, campaign_ids, day, *, first=None, interval=3601, session=None, sleep=time.sleep):
    """Caller supplies eligible campaign IDs. Conservative base-token limit.
    For a verified personal/service token, interval=21 is permitted.
    A scheduler must also coordinate rate limits across runs/processes.
    """
    first = day if first is None else first
    if not isinstance(first, date) or not isinstance(day, date) or not 0 <= (day - first).days < 31:
        raise ValueError("invalid promotion period")
    ids = sorted(set(campaign_ids))
    if not token or not isinstance(day, date) or interval < 20:
        raise ValueError("token, day and valid interval required")
    if any(type(i) is not int or i <= 0 for i in ids):
        raise ValueError("invalid campaign ID")
    client = session or requests
    rows = []
    for offset in range(0, len(ids), 50):
        if offset:
            sleep(interval)
        batch = ids[offset:offset + 50]
        try:
            response = client.get(URL, headers={"Authorization": token}, params={
                "advertIds": ",".join(map(str, batch)),
                "beginDate": first.isoformat(), "endDate": day.isoformat(),
            }, timeout=45)
            if response.status_code != 200:
                raise MonitoringSourceError(f"WB promotion HTTP {response.status_code}")
            data = response.json()["rows"]
            if not isinstance(data, list):
                raise ValueError()
            for row in data:
                if row["advertId"] not in batch or not first.isoformat() <= row["date"] <= day.isoformat():
                    raise ValueError()
            rows.extend(data)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            raise MonitoringSourceError("WB promotion request or schema failed") from None
    return rows


def _required(row, key):
    value = _number(row.get(key))
    if value is None:
        raise MonitoringSourceError("Missing promotion metric: " + key)
    return value


def normalize_promotion(rows, main_placements=None):
    """Return campaign facts and ad spend by advertised nmId.
    main_placements must be explicitly mapped by the business: recommendations
    is NOT assumed to mean home page. Campaign sales attribution is unavailable.
    """
    totals = defaultdict(lambda: dict(ad_rub=0, carts=0, orders_rub=0,
                                     main_impressions=0, total_impressions=0))
    spend = defaultdict(float)
    seen = set()
    for row in rows:
        try:
            cid, nm = row["advertId"], row["nmId"]
            placement, conversion = row["placement"], row["conversionType"]
            key = (cid, nm, row["date"], placement, conversion)
            if key in seen or row["currency"] != "RUB":
                raise MonitoringSourceError("Duplicate promotion row or unsupported currency")
            seen.add(key)
            if conversion not in ("direct", "associated", "multicard"):
                raise MonitoringSourceError("Unknown conversion type")
            total = totals[cid]
            if conversion == "direct":
                cost = _required(row, "sum")
                views = _required(row, "views")
                total["ad_rub"] += cost
                total["total_impressions"] += views
                spend[nm] += cost
                if main_placements is not None and placement in main_placements:
                    total["main_impressions"] += views
            total["carts"] += _required(row, "atbs")
            total["orders_rub"] += _required(row, "sumPrice")
        except (KeyError, TypeError):
            raise MonitoringSourceError("Invalid promotion row") from None
    campaigns = []
    for cid, total in sorted(totals.items()):
        if main_placements is None:
            total["main_impressions"] = None
        campaigns.append(CampaignFacts(str(cid), **total))
    return campaigns, dict(spend)
