from wms.utils.wb_monitoring import (
    CampaignFacts, DailyFacts, aggregate, campaign_alerts, comparison,
    excess_stock, metrics, render_daily, stock_days,
)
import pytest


def test_aggregate_ratios_are_weighted():
    facts = aggregate([
        DailyFacts(orders_rub=100, sales_rub=50, ad_rub=10),
        DailyFacts(orders_rub=900, sales_rub=450, ad_rub=30),
    ])
    assert metrics(facts)["drr_orders"] == pytest.approx(4)
    assert metrics(facts)["drr_sales"] == pytest.approx(8)
    assert facts.margin_rub is None


def test_missing_is_not_zero():
    assert aggregate([DailyFacts(carts=10), DailyFacts()]).carts is None
    assert comparison(DailyFacts(carts=3), DailyFacts(carts=0))["carts"]["change_pct"] is None


def test_changes_percent_and_points():
    result = comparison(
        DailyFacts(orders_rub=100, ad_rub=15),
        DailyFacts(orders_rub=100, ad_rub=10),
    )
    assert result["drr_orders"]["change_pct"] == pytest.approx(50)
    assert result["drr_orders"]["change_pp"] == pytest.approx(5)


def test_campaign_thresholds():
    facts = CampaignFacts("123", 1000, 5, 5000, 2500, 80, 100)
    alerts = campaign_alerts(facts, {"cart_cost": 150, "drr_orders": 20, "main_share": 70})
    assert {a["metric"] for a in alerts} == {"cart_cost", "main_share"}
    assert campaign_alerts(CampaignFacts("124", 200, 0), {})[0]["metric"] == "spend_without_carts"
    assert campaign_alerts(CampaignFacts("125"), {"cart_cost": 10}) == []


def test_stock():
    assert stock_days(100, 50, 30) == 60
    rows = [
        {"article": "A", "stock_qty": 100, "sales_qty": 50},
        {"article": "B", "stock_qty": 120, "sales_qty": 50},
        {"article": "C", "stock_qty": 10, "sales_qty": 0},
        {"article": "D", "stock_qty": 10, "sales_qty": None},
    ]
    result = excess_stock(rows)
    assert [r["article"] for r in result] == ["C", "B"]
    assert result[0]["no_sales"] and result[0]["stock_days"] is None
    assert result[1]["stock_days"] == 72


def test_compact_report():
    report = render_daily("IMBA", DailyFacts(orders_qty=120), DailyFacts(orders_qty=100))
    assert "🟢 +20,0%" in report
    assert "н/д" in report
    assert len(report.splitlines()) == 11
