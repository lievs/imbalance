"""Run via python -m wms.utils.wb_monitoring_cli on the WMS server."""
import argparse
from datetime import date, datetime, timedelta
import json
import os
import sys

from .wb_monitoring_sales import MSK
from .wb_monitoring_archive import save_snapshot
from .wb_monitoring_service import Account, collect_reports
from .wb_monitoring_reports import send_telegram, TelegramDeliveryError
from .wb_monitoring_delivery import (DeliveryState, MonitoringAlreadyRunning,
                                     message_key, process_lock)


def load_accounts(config, env):
    accounts = []
    for row in config["accounts"]:
        accounts.append(Account(
            name=row["name"],
            analytics_token=env[row["analytics_token_env"]],
            promotion_token=env[row["promotion_token_env"]],
            limits=row.get("limits", {}),
            campaign_limits=row.get("campaign_limits", {}),
            fast_token=row.get("fast_token", False),
            main_placements=tuple(row["main_placements"]) if row.get("main_placements") else None,
        ))
    if not accounts or len({a.name for a in accounts}) != len(accounts):
        raise ValueError("Account names must be unique and nonempty")
    if len({a.analytics_token for a in accounts}) != len(accounts) or len({a.promotion_token for a in accounts}) != len(accounts):
        raise ValueError("Do not reuse seller tokens across accounts")
    return accounts


def main(argv=None):
    parser = argparse.ArgumentParser(description="WB daily monitoring")
    parser.add_argument("--config", required=True, help="Path to private configuration JSON")
    parser.add_argument("--day", type=date.fromisoformat, help="Completed Moscow day; default yesterday")
    parser.add_argument("--send", action="store_true", help="Actually send reports; default preview")
    args = parser.parse_args(argv)
    day = args.day or datetime.now(MSK).date() - timedelta(days=1)
    if day >= datetime.now(MSK).date():
        parser.error("Select a completed Moscow calendar day")
    try:
        with open(args.config, encoding="utf-8") as file:
            config = json.load(file)
        accounts = load_accounts(config, os.environ)
        if args.send:
            token = os.environ[config["telegram_token_env"]]
            chat = os.environ[config["telegram_chat_env"]]
            if not token or not chat:
                raise ValueError()
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        print("Invalid configuration or missing secret environment variables", file=sys.stderr)
        return 2
    archive = config.get("archive_dir")
    if not archive:
        archive = os.path.join(os.path.dirname(args.config), ".wb-monitoring-state")
    try:
        with process_lock(archive):
            failed = False
            reports = [collect_reports(account, day) for account in accounts]
            if any(report.errors for report in reports):
                failed = True
            else:
                try:
                    save_snapshot(archive, day, reports)
                except (OSError, ValueError, TypeError):
                    print("Could not save private monitoring archive", file=sys.stderr)
                    return 2
            state = DeliveryState(archive)
            for account, report in zip(accounts, reports):
                for index, message in enumerate(report.messages):
                    key = message_key(day, account.name, index, message)
                    if args.send and state.delivered(key):
                        continue
                    if args.send:
                        try:
                            ids = send_telegram(token, chat, message)
                            state.mark_delivered(key, ids)
                        except TelegramDeliveryError:
                            print("Telegram delivery failed; inspect before repeating (partial delivery possible)", file=sys.stderr)
                            return 3
                    else:
                        print(message, end="\n\n")
            return 1 if failed else 0
    except MonitoringAlreadyRunning:
        print("WB monitoring is already running; no duplicate collection or delivery", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
