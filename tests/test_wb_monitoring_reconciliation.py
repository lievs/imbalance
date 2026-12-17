from decimal import Decimal

import pytest

from wms.utils.wb_monitoring_reconciliation import StockLine, reconcile_stock, forecast_supply
from wms.utils.wb_monitoring_finance import ActLine, reconcile_acts, contribution_margin


def test_stock_comparison_does_not_cross_accounts_or_warehouses():
    a = [StockLine("A", "WB", "001", 10), StockLine("A", "WMS", "001", 3)]
    b = [StockLine("A", "WB", "001", 8), StockLine("B", "WB", "001", 10)]
    rows = reconcile_stock(a, b)
    assert [row["status"] for row in rows] == ["mismatch", "unknown", "unknown"]
    assert rows[0]["difference"] == 2


def test_duplicate_stock_rejected():
    row = StockLine("A", "WB", "001", 10)
    with pytest.raises(ValueError):
        reconcile_stock([row, row], [])


def test_forecast_includes_expected_returns_once():
    result = forecast_supply(orders_per_day=10, buyout_fraction=.7, horizon_days=30,
                             available=80, inbound_to_wb=20, to_client=30, from_client=10)
    assert result["expected_returns"] == 19
    assert result["expected_demand"] == pytest.approx(210)
    assert result["required_supply"] == 91


def test_unknown_returns_not_zero():
    result = forecast_supply(orders_per_day=10, buyout_fraction=.7, horizon_days=30,
                             available=80, inbound_to_wb=20, to_client=None, from_client=10)
    assert result["required_supply"] is None


def test_margin():
    result = contribution_margin(revenue="1000", wb_charges="200",
                                 cost_of_goods="300", ad_cost="100", other_costs="20")
    assert result == {"margin_rub": Decimal("380.00"), "margin_pct": Decimal("38.00")}
    result = contribution_margin(revenue="1000", wb_charges="200",
                                 cost_of_goods=None, ad_cost="100", other_costs="20")
    assert result["margin_rub"] is None


def test_finance_reconciliation():
    def row(number, amount):
        return ActLine("A", number, "2026-12-01", "2026-12-07", amount)
    rows = reconcile_acts([row("1", "100.10"), row("2", "20")],
                          [row("1", "100.00"), row("3", "20")])
    assert rows[0]["difference"] == Decimal("0.10")
    assert [r["status"] for r in rows] == ["mismatch", "missing_accounting", "missing_wb"]
