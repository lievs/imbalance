from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from wms.utils.wb_monitoring_sales import MSK
from wms.utils.wb_monitoring_stock import fetch_warehouse_stock, stock_by_product, cover_rows
from wms.utils.wb_monitoring_source import MonitoringSourceError
from wms.utils.wb_monitoring import excess_stock
from wms.utils.wb_monitoring_service import Account, collect_reports
from wms.utils.wb_monitoring_cli import load_accounts


def test_stock_pagination_and_pipeline():
    client = Mock()
    page = Mock(status_code=200)
    page.json.return_value = {"data": {"items": [
        {"nmId": 123, "chrtId": 42, "warehouseId": 1,
         "quantity": 120, "inWayToClient": 20, "inWayFromClient": 8}]}}
    client.post.side_effect = [page, Mock(status_code=204)]
    rows = fetch_warehouse_stock("fake", session=client, page_size=1, sleep=lambda _: None)
    assert stock_by_product(rows) == {123: {"stock_qty": 120, "to_client": 20, "from_client": 8}}


def test_stock_cover_not_inflated_by_pipeline():
    day = datetime.now(MSK).date() - timedelta(days=1)
    rows = list(cover_rows("A", [{"product": {"nmId": 123, "subjectName": "Обувь"}}],
                 {123: {"stock_qty": 120, "to_client": 100, "from_client": 30}},
                 {(day, 123): (50, 1000)}, day))
    assert excess_stock(rows)[0]["stock_days"] == 72


def test_service_preserves_missing_and_resolves_limits(monkeypatch):
    import wms.utils.wb_monitoring_service as service
    day = datetime.now(MSK).date() - timedelta(days=1)
    def bad(*args, **kwargs):
        raise MonitoringSourceError("unavailable")
    for name in ("fetch_funnel", "fetch_order_feed", "campaign_ids", "fetch_warehouse_stock"):
        monkeypatch.setattr(service, name, bad)
    account = Account("A", "secret-a", "secret-b",
                      limits={"cart_cost": 100}, campaign_limits={"123": {"cart_cost": 50}})
    result = collect_reports(account, day)
    assert len(result.errors) == 4
    assert "н/д" in result.messages[0]
    assert "secret" not in repr(account)
    assert account.limits_for(123)["cart_cost"] == 50


def test_config_rejects_reused_tokens():
    row = {"name": "A", "analytics_token_env": "A", "promotion_token_env": "B"}
    with pytest.raises(ValueError):
        load_accounts({"accounts": [row, {**row, "name": "B"}]}, {"A": "a", "B": "b"})
