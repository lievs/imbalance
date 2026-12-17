from datetime import date, timedelta
from unittest.mock import Mock

import pytest

from wms.utils.wb_monitoring import CampaignFacts, DailyFacts
from wms.utils.wb_monitoring_reports import (
    DailyRow, daily_reports, campaign_report, stock_reports,
    split_message, send_telegram, TelegramDeliveryError,
)


def test_daily_reports_separate_accounts_and_categories():
    day = date(2026, 12, 17)
    rows = [
        DailyRow("A", "Одежда", day, DailyFacts(orders_qty=20)),
        DailyRow("A", "Одежда", day - timedelta(days=1), DailyFacts(orders_qty=10)),
        DailyRow("B", "Одежда", day, DailyFacts(orders_qty=99)),
    ]
    reports = list(daily_reports(rows, day, ["A"]))
    assert len(reports) == 2
    assert all("+100,0%" in report for report in reports)
    assert all("99" not in report for report in reports)


def test_missing_category_does_not_become_zero():
    day = date(2026, 12, 17)
    rows = [DailyRow("A", "Обувь", day, DailyFacts(orders_qty=20)),
            DailyRow("A", "Одежда", day - timedelta(days=1), DailyFacts(orders_qty=10))]
    assert "Заказы, шт.: н/д" in next(daily_reports(rows, day, ["A"]))


def test_campaign_report():
    assert campaign_report("A", CampaignFacts("123", ad_rub=20, carts=2), {"cart_cost": 10}) is None
    report = campaign_report("A", CampaignFacts("123", ad_rub=40, carts=2), {"cart_cost": 10})
    assert "РК 123" in report and "20.0 / 10" in report


def test_stock_reports():
    report = next(stock_reports([{"account": "A", "category": "Обувь",
                                  "article": "123", "stock_qty": 10, "sales_qty": 0}]))
    assert "нет продаж" in report and "123" in report


def test_split_unicode():
    message = "🚨abc" * 100
    chunks = list(split_message(message, 10))
    assert "".join(chunks) == message
    assert all(len(part.encode("utf-16-le")) // 2 <= 10 for part in chunks)


def test_telegram_send():
    client = Mock()
    client.post.return_value.status_code = 200
    client.post.return_value.json.return_value = {"ok": True, "result": {"message_id": 42}}
    assert send_telegram("fake-token", "123", "report", client) == [42]
    assert client.post.call_args.kwargs["json"]["chat_id"] == "123"


def test_telegram_error_not_leak_token():
    client = Mock()
    client.post.return_value.status_code = 401
    client.post.return_value.json.return_value = {"ok": False}
    with pytest.raises(TelegramDeliveryError, match="HTTP 401"):
        send_telegram("fake-token", "123", "report", client)
