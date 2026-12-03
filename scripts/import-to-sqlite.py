#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import sqlite3
import sys
from pathlib import Path

from sqlite_migration_lib import connect_sqlite, load_schema, read_csv_rows, repo_root_from_script, prepare_database


def load_script_module(script_name: str, module_name: str):
    script_dir = Path(__file__).resolve().parent
    script_path = script_dir / script_name
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"無法載入腳本模組：{script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CSV_IMPORT = load_script_module("import-csv-to-sqlite.py", "import_csv_to_sqlite")
ITEM_IMPORT = load_script_module("import-items-to-sqlite.py", "import_items_to_sqlite")
SNAPSHOTS = load_script_module("rebuild-sqlite-snapshots.py", "rebuild_sqlite_snapshots")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Unified SQLite import entrypoint.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    csv_parser = subparsers.add_parser("csv", help="Import items + transactions CSV into SQLite.")
    csv_parser.add_argument("--db", required=True, help="Target SQLite database path.")
    csv_parser.add_argument("--items-csv", required=True, help="Items CSV path.")
    csv_parser.add_argument("--transactions-csv", required=True, help="Transactions CSV path.")
    csv_parser.add_argument("--user-id", default="local-user", help="Logical user id stored in SQLite.")
    csv_parser.add_argument("--user-email", default="", help="Optional user email stored in SQLite.")
    csv_parser.add_argument("--display-name", default="Local User", help="Optional display name stored in SQLite.")
    csv_parser.add_argument("--replace", action="store_true", help="Replace the target database if it already exists.")

    items_parser = subparsers.add_parser("items", help="Import item settings CSV into an existing SQLite database.")
    items_parser.add_argument("--db", required=True, help="SQLite database path.")
    items_parser.add_argument("--items-csv", required=True, help="Items CSV path.")
    items_parser.add_argument("--user-id", default="", help="Optional user id override. Defaults to the first user in the database.")


    return parser


def open_database(db_path: Path, replace: bool) -> sqlite3.Connection:
    if replace or not db_path.exists():
        schema_sql = load_schema(repo_root_from_script(__file__) / "sqlite" / "schema.sql")
        return prepare_database(db_path, schema_sql, replace)
    return connect_sqlite(db_path)


def ensure_user(connection: sqlite3.Connection, user_id: str, user_email: str = "", display_name: str = "") -> None:
    existing = connection.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
    if existing:
        connection.execute(
            """
            UPDATE users
            SET email = COALESCE(NULLIF(?, ''), email),
                display_name = COALESCE(NULLIF(?, ''), display_name)
            WHERE id = ?
            """,
            (user_email, display_name, user_id),
        )
    else:
        connection.execute(
            "INSERT INTO users (id, email, display_name) VALUES (?, ?, ?)",
            (user_id, user_email, display_name),
        )

    settings = connection.execute("SELECT user_id FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
    if not settings:
        connection.execute(
            """
            INSERT INTO user_settings (
              user_id, monthly_budget, recurring_applied_month, snapshot_dirty_from_month, legacy_transactions_checked_at
            ) VALUES (?, 0, '', '', 0)
            """,
            (user_id,),
        )


def require_no_transactions(connection: sqlite3.Connection, user_id: str) -> None:
    row = connection.execute("SELECT COUNT(*) AS count FROM transactions WHERE user_id = ?", (user_id,)).fetchone()
    if row and int(row["count"] or 0) > 0:
        raise RuntimeError(f"拒絕匯入：user `{user_id}` 在資料庫內已存在 transaction 記錄。")


def clear_user_data(connection: sqlite3.Connection, user_id: str) -> None:
    for table in [
        "common_summaries",
        "recurring_entries",
        "monthly_snapshots",
        "transactions",
        "accounts",
        "categories",
    ]:
        connection.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
    connection.execute(
        """
        UPDATE user_settings
        SET monthly_budget = 0,
            recurring_applied_month = '',
            snapshot_dirty_from_month = '',
            legacy_transactions_checked_at = 0,
            updated_at = unixepoch()
        WHERE user_id = ?
        """,
        (user_id,),
    )


def rebuild_snapshots(connection: sqlite3.Connection, user_id: str, from_month: str = "") -> dict:
    settings = connection.execute(
        "SELECT snapshot_dirty_from_month FROM user_settings WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    accounts, categories = SNAPSHOTS.load_items(connection, user_id)
    accounts_by_id = {item["id"]: item for item in accounts}
    categories_by_id = {item["id"]: item for item in categories}
    transactions = SNAPSHOTS.load_transactions(connection, user_id, accounts_by_id, categories_by_id)
    dirty_from_month = str(settings["snapshot_dirty_from_month"] or "") if settings else ""
    summary = SNAPSHOTS.build_snapshots(accounts, categories, transactions, from_month, dirty_from_month)
    connection.execute("DELETE FROM monthly_snapshots WHERE user_id = ?", (user_id,))
    if summary["snapshots"]:
        SNAPSHOTS.persist_snapshots(connection, user_id, summary["snapshots"])
    else:
        connection.execute(
            """
            UPDATE user_settings
            SET snapshot_dirty_from_month = '', updated_at = unixepoch()
            WHERE user_id = ?
            """,
            (user_id,),
        )
    return summary


def import_csv_command(args: argparse.Namespace) -> int:
    db_path = Path(args.db).expanduser().resolve()
    items_path = Path(args.items_csv).expanduser().resolve()
    transactions_path = Path(args.transactions_csv).expanduser().resolve()
    if not items_path.exists():
        raise FileNotFoundError(f"找不到 items CSV：{items_path}")
    if not transactions_path.exists():
        raise FileNotFoundError(f"找不到 transactions CSV：{transactions_path}")

    item_rows = read_csv_rows(items_path)
    transaction_rows = read_csv_rows(transactions_path)
    connection = open_database(db_path, args.replace)
    try:
        ensure_user(connection, args.user_id, args.user_email.strip(), args.display_name.strip())
        if not args.replace:
            require_no_transactions(connection, args.user_id)
            clear_user_data(connection, args.user_id)
        item_refs = CSV_IMPORT.import_items(connection, item_rows, args.user_id)
        transaction_count = CSV_IMPORT.import_transactions(connection, transaction_rows, args.user_id, item_refs)
        snapshot_summary = rebuild_snapshots(connection, args.user_id)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    print(f"SQLite database updated: {db_path}")
    print(f"Items imported: {len(item_refs)}")
    print(f"Transactions imported: {transaction_count}")
    print(f"Snapshots rebuilt: {len(snapshot_summary['snapshots'])}")
    return 0


def import_items_command(args: argparse.Namespace) -> int:
    db_path = Path(args.db).expanduser().resolve()
    items_path = Path(args.items_csv).expanduser().resolve()
    if not items_path.exists():
        raise FileNotFoundError(f"找不到 items CSV：{items_path}")

    rows = read_csv_rows(items_path)
    connection = connect_sqlite(db_path)
    try:
        user_id = ITEM_IMPORT.read_user_id(connection, args.user_id)
        require_no_transactions(connection, user_id)
        created_count, updated_count, skipped_count, dirty_month = ITEM_IMPORT.import_items(connection, user_id, rows)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    print(f"Items imported into: {db_path}")
    print(f"Created: {created_count}")
    print(f"Updated: {updated_count}")
    print(f"Skipped: {skipped_count}")
    if dirty_month:
        print(f"Snapshot dirty from month: {dirty_month}")
    return 0


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "csv":
        return import_csv_command(args)
    if args.command == "items":
        return import_items_command(args)
    raise RuntimeError(f"未知命令：{args.command}")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
