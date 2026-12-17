"""Coordinate read-only monitoring for configured WB seller accounts."""
from dataclasses import asdict, dataclass, field
from collections import defaultdict
from datetime import date, datetime, timedelta
from math import isfinite

import requests

from .wb_monitoring import campaign_metrics, aggregate, excess_stock
from .wb_monitoring_merge import merge_daily
from .wb_monitoring_promotion import fetch_promotion, normalize_promotion
from .wb_monitoring_reports import campaign_report, daily_reports, stock_reports
from .wb_monitoring_sales import MSK, buyouts_by_product, fetch_order_feed
from .wb_monitoring_stock import fetch_warehouse_stock, stock_by_product, cover_rows
from .wb_monitoring_source import MonitoringSourceError, fetch_funnel

CAMPAIGN_URL = "https://advert-api.wildberries.ru/adv/v1/promotion/count"
METRICS = {"cart_cost", "drr_orders", "drr_sales", "main_share"}


@dataclass(frozen=True)
class Account:
    name: str
    analytics_token: str = field(repr=False)
    promotion_token: str = field(repr=False)
    limits: dict = field(default_factory=dict)
    campaign_limits: dict = field(default_factory=dict)
    fast_token: bool = False
    main_placements: tuple | None = None

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Account name required")
        if not self.analytics_token or not self.promotion_token:
            raise ValueError("Both WB tokens required")
        if type(self.fast_token) is not bool:
            raise ValueError("Invalid token mode")
        for limits in (self.limits, *self.campaign_limits.values()):
            for key, value in limits.items():
                if key not in METRICS or (value is not None and
                    (type(value) not in (int, float) or not isfinite(value) or value < 0)):
                    raise ValueError("Invalid campaign limit")

    def limits_for(self, campaign_id):
        return {**self.limits, **self.campaign_limits.get(str(campaign_id), {})}


def campaign_ids(token, session=None):
    """List all campaigns eligible for fullstats: active, paused and ended."""
    client = session or requests
    try:
        response = client.get(CAMPAIGN_URL, headers={"Authorization": token}, timeout=45)
        if response.status_code != 200:
            raise MonitoringSourceError(f"WB campaign list HTTP {response.status_code}")
        data = response.json()
        groups = data["adverts"]
        if not isinstance(groups, list):
            raise ValueError()
        ids = set()
        for group in groups:
            if group["status"] not in (7, 9, 11):
                continue
            adverts = group["advert_list"]
            if not isinstance(adverts, list) or len(adverts) != group["count"]:
                raise ValueError()
            for advert in adverts:
                cid = advert["advertId"]
                if type(cid) is not int or cid <= 0 or cid in ids:
                    raise ValueError()
                ids.add(cid)
        return sorted(ids)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise MonitoringSourceError("WB campaign list request or schema failed") from None


@dataclass
class AccountReport:
    name: str
    messages: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    categories: list = field(default_factory=list)
    campaigns: list = field(default_factory=list)
    stock: list = field(default_factory=list)


def collect_reports(account, day):
    """A failing source stays unknown, never a fabricated zero.
    No Telegram side effects. Caller handles scheduling and authorized recipients.
    """
    if not isinstance(day, date):
        raise ValueError("date required")
    result = AccountReport(account.name)
    previous = day - timedelta(days=1)
    products = []
    buyouts = spend = None
    campaign_stats = []
    stock_today = day == datetime.now(MSK).date() - timedelta(days=1)
    first = day - timedelta(days=29) if stock_today else previous
    try:
        products = list(fetch_funnel(account.analytics_token, day))
    except MonitoringSourceError:
        result.errors.append("Заказы и корзины: источник недоступен")
    try:
        records = fetch_order_feed(account.analytics_token, first, day,
                                   interval=61 if account.fast_token else 10801)
        buyouts = buyouts_by_product(records, first, day)
    except MonitoringSourceError:
        result.errors.append("Продажи: источник недоступен")
    try:
        ids = campaign_ids(account.promotion_token)
        raw = fetch_promotion(account.promotion_token, ids, day, first=previous,
                              interval=21 if account.fast_token else 3601)
        all_spend = {}
        for which in (previous, day):
            stats, costs = normalize_promotion(
                [row for row in raw if row["date"] == which.isoformat()],
                account.main_placements,
            )
            all_spend.update({(which, nm): cost for nm, cost in costs.items()})
            if which == day:
                campaign_stats = stats
        spend = all_spend
    except MonitoringSourceError:
        campaign_stats = []
        result.errors.append("Реклама: источник недоступен")

    try:
        rows = merge_daily(account.name, day, products, buyouts, spend)
        result.messages.extend(daily_reports(rows, day, [account.name]))
        grouped = defaultdict(list)
        for row in rows:
            grouped[row.category, row.day].append(row.facts)
        for category in sorted({row.category for row in rows}):
            result.categories.append({
                "category": category,
                "today": asdict(aggregate(grouped[category, day])),
                "yesterday": asdict(aggregate(grouped[category, previous])),
            })
    except MonitoringSourceError:
        result.errors.append("Не удалось объединить данные кабинета")
    if stock_today:
        try:
            stock = stock_by_product(fetch_warehouse_stock(account.analytics_token))
            if buyouts is None:
                result.errors.append("Сток: нет полной истории продаж для расчёта")
            else:
                rows = list(cover_rows(account.name, products, stock, buyouts, day))
                result.stock = excess_stock(rows)
                reports = list(stock_reports(rows))
                result.messages.extend(reports or [f"📦 {account.name} | нет запаса > 60 дней"])
        except MonitoringSourceError:
            result.errors.append("Сток WB: источник недоступен")
    else:
        result.errors.append("Сток WB: исторический остаток не запрашивается")
    unknown = 0
    for facts in campaign_stats:
        limits = account.limits_for(facts.campaign_id)
        measured = campaign_metrics(facts)
        unknown += sum(value is not None and measured[key] is None
                       for key, value in limits.items())
        message = campaign_report(account.name, facts, limits)
        if message:
            result.messages.append(message)
            result.campaigns.append(message)
    if unknown:
        result.errors.append(f"Рекламные лимиты без данных: {unknown}")
    if result.errors:
        result.messages.append("⚠️ " + account.name + "\n" + "\n".join(result.errors))
    return result
