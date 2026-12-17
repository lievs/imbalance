from datetime import date
from dataclasses import asdict

from wms.utils.wb_monitoring import DailyFacts
from wms.utils.wb_monitoring_service import AccountReport
from wms.utils.wb_monitoring_archive import save_snapshot, read_snapshot, available_days
from wms.models import User


def test_archive_round_trip(tmp_path):
    day = date(2026, 12, 16)
    report = AccountReport("A", messages=["test"], errors=["incomplete"])
    save_snapshot(tmp_path, day, [report])
    assert available_days(tmp_path) == [day]
    assert read_snapshot(tmp_path, day)["accounts"] == [asdict(report)]


def test_dashboard_admin_and_filters(app, client_logged_in, tmp_path):
    # Register optional blueprint for this isolated test application.
    from wms.blueprints.wb_monitoring import bp
    app.register_blueprint(bp, url_prefix="/wb-monitoring")
    app.config["WB_MONITORING_ARCHIVE"] = str(tmp_path)
    day = date(2026, 12, 16)
    item = {"category": "Обувь", "today": asdict(DailyFacts(orders_qty=25)),
            "yesterday": asdict(DailyFacts(orders_qty=20))}
    save_snapshot(tmp_path, day, [AccountReport("A", categories=[item]), AccountReport("B")])
    response = client_logged_in.get("/wb-monitoring/?day=2026-12-16&account=A&category=Обувь")
    assert response.status_code == 200
    assert "25" in response.get_data(as_text=True)
    assert "Обувь" in response.get_data(as_text=True)
    assert client_logged_in.get("/wb-monitoring/?day=../../etc/passwd").status_code == 400


def test_dashboard_disabled_by_default(client_logged_in):
    assert client_logged_in.get("/wb-monitoring/").status_code == 404
