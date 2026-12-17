"""Read-only admin dashboard for private WB monitoring snapshots."""
from datetime import date
import csv
from io import StringIO
from flask import Blueprint, abort, current_app, render_template, request, Response
from flask_login import current_user
from ..utils.wb_monitoring_archive import available_days, read_snapshot
from ..utils.wb_monitoring import DailyFacts, aggregate, comparison

bp = Blueprint("wb_monitoring", __name__)
LABELS = [("orders_qty", "Заказы, шт."), ("orders_rub", "Заказы, ₽"),
          ("sales_qty", "Продажи, шт."), ("sales_rub", "Продажи, ₽"),
          ("drr_orders", "ДРР заказов, %"), ("drr_sales", "ДРР продаж, %"),
          ("ad_rub", "Реклама, ₽"), ("margin_rub", "Маржа, ₽"),
          ("margin_pct", "Маржа, %"), ("carts", "Корзины")]


@bp.route("/")
def dashboard():
    if not current_user.is_authenticated or not current_user.is_admin:
        abort(403)
    directory = current_app.config["WB_MONITORING_ARCHIVE"]
    days = available_days(directory)
    selected = request.args.get("day")
    try:
        day = date.fromisoformat(selected) if selected else (days[0] if days else None)
    except ValueError:
        abort(400)
    snapshot = None
    archive_error = False
    if day:
        try:
            snapshot = read_snapshot(directory, day)
        except (OSError, ValueError, KeyError, TypeError):
            archive_error = True
    accounts = snapshot["accounts"] if snapshot else []
    account = request.args.get("account", "")
    chosen = [a for a in accounts if not account or a["name"] == account]
    category = request.args.get("category", "")
    categories = sorted({item["category"] for a in chosen for item in a.get("categories", [])})
    comparisons = []
    for a in chosen:
        items = [i for i in a.get("categories", []) if not category or i["category"] == category]
        today = aggregate(DailyFacts(**i["today"]) for i in items)
        yesterday = aggregate(DailyFacts(**i["yesterday"]) for i in items)
        comparisons.append({"name": a["name"], "metrics": comparison(today, yesterday),
                            "categories": items, "errors": a.get("errors", []),
                            "campaigns": [] if category else a.get("campaigns", []),
                            "stock": [r for r in a.get("stock", []) if not category or r["category"] == category]})
    return render_template("wb_monitoring/dashboard.html", days=days, day=day,
                           accounts=accounts, account=account, categories=categories,
                           category=category, comparisons=comparisons, labels=LABELS,
                           archive_error=archive_error, snapshot=snapshot)


@bp.route("/export.csv")
def export_csv():
    """Download the selected snapshot without exposing raw WB responses."""
    if not current_user.is_authenticated or not current_user.is_admin:
        abort(403)
    directory = current_app.config["WB_MONITORING_ARCHIVE"]
    selected = request.args.get("day")
    try:
        day = date.fromisoformat(selected) if selected else None
    except ValueError:
        abort(400)
    if day is None:
        days = available_days(directory)
        day = days[0] if days else None
    if day is None:
        abort(404)
    try:
        snapshot = read_snapshot(directory, day)
    except (OSError, ValueError, KeyError, TypeError):
        abort(404)
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["day", "account", "category", "article", "stock_qty",
                     "stock_days", "no_sales"])
    account_filter = request.args.get("account", "")
    category_filter = request.args.get("category", "")
    for account in snapshot["accounts"]:
        if account_filter and account["name"] != account_filter:
            continue
        for row in account.get("stock", []):
            if category_filter and row.get("category") != category_filter:
                continue
            writer.writerow([day.isoformat(), account["name"], row.get("category"),
                             row.get("article"), row.get("stock_qty"),
                             row.get("stock_days"), row.get("no_sales")])
    return Response("\\ufeff" + output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=wb-monitoring-{day}.csv"})
