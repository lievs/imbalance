from datetime import date

from wms.utils.wb_monitoring_delivery import DeliveryState, message_key
from wms.utils.wb_monitoring_reconciliation import StockLine, reconcile_stock_sources


def test_delivery_state_is_idempotent_and_contains_no_text(tmp_path):
    state = DeliveryState(tmp_path)
    key = message_key(date(2026, 12, 16), "A", 0, "секретный отчёт")
    assert not state.delivered(key)
    state.mark_delivered(key, [42])
    restored = DeliveryState(tmp_path)
    assert restored.delivered(key)
    assert "секретный" not in (tmp_path / "delivery-state.json").read_text()


def test_three_way_reconciliation_keeps_missing_mapping_unknown():
    row = StockLine("A", "WB", "001", 10)
    result = reconcile_stock_sources(wb=[row], wms=[row], selsup=[])
    assert result[0]["status"] == "missing_mapping"
    assert result[0]["wb_minus_wms"] == 0
    assert result[0]["selsup"] is None
