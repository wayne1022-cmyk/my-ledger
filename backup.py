"""把雲端資料備份成 Mac 上的 SQLite 檔（已寫好）

    python backup.py

會在 backups/ 資料夾產生 ledger-YYYYMMDD-HHMMSS.sqlite。
可以用免費的「DB Browser for SQLite」打開來看，或用 Excel 以外的工具分析。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from app.db import ROOT, get_conn

TABLES = ["accounts", "journal_entries", "entry_lines",
          "budget_defaults", "budget_overrides", "holdings", "prices", "fx_rates", "market_briefs"]


def main():
    out_dir = ROOT / "backups"
    out_dir.mkdir(exist_ok=True)
    path = out_dir / f"ledger-{datetime.now():%Y%m%d-%H%M%S}.sqlite"

    lite = sqlite3.connect(path)
    with get_conn() as conn:
        for table in TABLES:
            if not conn.execute("select to_regclass(%s) is not null as ok", (table,)).fetchone()["ok"]:
                continue
            cols = [r["column_name"] for r in conn.execute(
                "select column_name from information_schema.columns where table_name = %s order by ordinal_position",
                (table,)).fetchall()]
            rows = conn.execute(f"select * from {table}").fetchall()
            # SQLite 沒有 numeric 精確型別，金額以「文字」保存避免誤差
            lite.execute(f"create table {table} ({', '.join(c + ' text' for c in cols)})")
            lite.executemany(
                f"insert into {table} values ({', '.join('?' for _ in cols)})",
                [[None if r[c] is None else str(r[c]) for c in cols] for r in rows],
            )
            print(f"  {table}: {len(rows)} 筆")
    lite.commit()
    lite.close()
    print(f"✅ 已備份到 {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
