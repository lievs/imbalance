"""Account/category reporting and Telegram transport for normalized WB snapshots.

No credentials are stored here. The caller must supply complete daily snapshots
and authorize recipients; raw WB API responses are not accepted by this layer.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

import requests

from .wb_monitoring import DailyFacts, aggregate, render_daily, campaign_alerts, excess_stock


@dataclass(frozen=True)
class DailyRow:
    account: str
    category: str
    day: date
    facts: DailyFacts


def daily_reports(rows, day, accounts):
    """One report for each account and each category; no missing day as zero."""
    grouped = defaultdict(list)
    previous = day - timedelta(days=1)
    allowed = set(accounts)
    for row in rows:
        if row.account in allowed and row.day in (day, previous):
            grouped[row.account, row.category, row.day].append(row.facts)
    for account in sorted(allowed):
        categories = sorted({k[1] for k in grouped if k[0] == account})
        def total(which):
            # Missing category on one date means incomplete coverage.
            return aggregate(aggregate(grouped.get((account, category, which), []))
                             for category in categories)
        yield render_daily(f"{account} | {day:%d.%m.%Y}", total(day), total(previous))
        for category in categories:
            yield render_daily(
                f"{account} · {category} | {day:%d.%m.%Y}",
                aggregate(grouped.get((account, category, day), [])),
                aggregate(grouped.get((account, category, previous), [])),
            )


_ALERT_LABELS = {"cart_cost": "Цена корзины, ₽", "drr_orders": "ДРР заказов, %",
                 "drr_sales": "ДРР продаж, %", "main_share": "Доля главной, %",
                 "spend_without_carts": "Расходы без корзин, ₽"}


def campaign_report(account, facts, limits):
    alerts = campaign_alerts(facts, limits)
    if not alerts:
        return None
    lines = [f"🚨 {account} | РК {facts.campaign_id}"]
    for alert in alerts:
        value = f"{alert['value']:.1f}"
        limit = alert["limit"]
        suffix = f" / {limit:g}" if limit is not None else ""
        lines.append(f"🔴 {_ALERT_LABELS[alert['metric']]}: {value}{suffix}")
    return "\n".join(lines)


def stock_reports(rows, period_days=30, threshold=60):
    grouped = defaultdict(list)
    for row in excess_stock(rows, period_days, threshold):
        grouped[row["account"], row["category"]].append(row)
    for (account, category), items in sorted(grouped.items()):
        lines = [f"📦 {account} · {category} | запас > {threshold} дн."]
        for row in items:
            days = "нет продаж" if row["no_sales"] else f"{row['stock_days']:.0f} дн."
            lines.append(f"🟠 {row['article']} · {row['stock_qty']:g} шт. · {days}")
        yield "\n".join(lines)


def split_message(message, max_units=3900):
    """Telegram length is conservatively measured in UTF-16 code units."""
    if max_units < 2 or max_units > 4096:
        raise ValueError("invalid message limit")
    current = ""
    units = 0
    for ch in message:
        size = 2 if ord(ch) > 0xffff else 1
        if units + size > max_units:
            yield current
            current, units = "", 0
        current += ch
        units += size
    if current:
        yield current


class TelegramDeliveryError(RuntimeError):
    pass


def send_telegram(token, chat_id, message, session=None):
    """Send plain text to an explicitly configured recipient; no implicit retries.

    Avoid including request URLs, token or message body in errors/logs.
    A caller should persist delivery state and handle partial delivery.
    """
    if not token or not chat_id:
        raise ValueError("Telegram token and authorized chat ID required")
    client = session or requests
    delivered = []
    for part in split_message(message):
        try:
            response = client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": part,
                      "link_preview_options": {"is_disabled": True}},
                timeout=20,
            )
            data = response.json()
        except (requests.RequestException, ValueError):
            raise TelegramDeliveryError("Telegram transport failed") from None
        if response.status_code != 200 or not isinstance(data, dict) or not data.get("ok"):
            raise TelegramDeliveryError(f"Telegram rejected message (HTTP {response.status_code})")
        delivered.append(data.get("result", {}).get("message_id"))
    return delivered
