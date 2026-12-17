from datetime import date, timedelta
from unittest.mock import Mock

import pytest

from wms.utils.wb_monitoring_sales import fetch_order_feed, buyouts_by_product
from wms.utils.wb_monitoring_merge import merge_daily
from wms.utils.wb_monitoring_source import MonitoringSourceError
from wms.utils.wb_monitoring import metrics


DAY = date(2026, 12, 16)
PREVIOUS = DAY - timedelta(days=1)


def test_status_day_not_order_day():
    records = [
        {"srid": "a", "status": "buyout", "createdAt": "2026-12-10T10:00:00+03:00",
         "updatedAt": "2026-12-15T22:00:00Z", "nmId": 123, "sellerPrice": 500},
        {"srid": "b", "status": "return", "nmId": 123, "sellerPrice": 500},
    ]
    assert buyouts_by_product(records, PREVIOUS, DAY) == {(DAY, 123): (1, 500)}


def test_snapshot_pagination():
    session = Mock()
    page = Mock(status_code=200)
    page.json.return_value = {"data": {"currency": "RUB", "snapshotTime": "stamp",
                                       "orders": [{"srid": "a"}]}}
    end = Mock(status_code=200)
    end.json.return_value = {"data": {"currency": "RUB", "orders": []}}
    session.post.side_effect = [page, end]
    assert fetch_order_feed("token", PREVIOUS, DAY, page_size=1, session=session,
                            sleep=lambda _: None) == [{"srid": "a"}]
    assert session.post.call_args.kwargs["json"]["pagination"] == {
        "offset": 1, "limit": 1, "snapshotTime": "stamp"}


def test_duplicate_order_rejected():
    row = {"srid": "a", "status": "cancel"}
    with pytest.raises(MonitoringSourceError):
        buyouts_by_product([row, row], PREVIOUS, DAY)


def product():
    def stats(day):
        return {"period": {"start": day.isoformat(), "end": day.isoformat()},
                "orderCount": 5, "orderSum": 1000, "cartCount": 12}
    return {"product": {"nmId": 123, "subjectName": "Обувь"},
            "statistic": {"selected": stats(DAY), "past": stats(PREVIOUS)}}


def test_merge_and_drr():
    rows = merge_daily("A", DAY, [product()], {(DAY, 123): (2, 400)},
                       {(DAY, 123): 100})
    assert rows[0].category == "Обувь"
    assert metrics(rows[0].facts)["drr_sales"] == 25
    assert metrics(rows[0].facts)["drr_orders"] == 10
    assert rows[1].facts.sales_qty == 0
    assert rows[0].facts.margin_rub is None


def test_missing_source_remains_unknown():
    rows = merge_daily("A", DAY, [product()])
    assert rows[0].facts.sales_qty is None and rows[0].facts.ad_rub is None
