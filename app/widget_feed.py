"""產生 iPhone Widget 讀取的 mobile/widget-data.json

這個檔案會被 GitHub Actions 發布到公開網址（GitHub Pages），所以預設只放
「百分比與筆數」，不放金額。想讓 Widget 顯示剩餘金額，
把 GitHub Secrets（或 .env）的 WIDGET_SHOW_AMOUNTS 設成 1。
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import budget as bud
from app.db import ROOT

TZ = ZoneInfo("Asia/Taipei")
SYSTEM_PREFIXES = ("持股市價評價",)   # 系統自動產生的分錄不算「記帳」


def build(conn, today: date | None = None) -> dict:
    today = today or datetime.now(TZ).date()
    st = bud.budget_status(conn, today)
    show_amounts = os.getenv("WIDGET_SHOW_AMOUNTS") == "1"

    cats = [r for r in st["rows"] if r["budget"] > 0]
    cats.sort(key=lambda r: (r["used_pct"] or 0), reverse=True)
    budget = {
        "used_pct": float(st["used_pct"] or 0),
        "status": _overall_status(st),
        "over": sum(1 for r in cats if r["status"] == "over"),
        "cats": [{"name": r["name"].split("/")[0], "pct": float(r["used_pct"] or 0),
                  "status": r["status"]} for r in cats[:12]],
        "groups": {k: (round(float(v["actual"] / v["budget"] * 100), 1) if v["budget"] else None)
                   for k, v in st["by_priority"].items()},
    }
    if show_amounts:
        budget["remaining"] = float(st["remaining"])
        budget["per_day_left"] = float(st["per_day_left"])

    not_system = " and ".join(f"description not like '{p}%%'" for p in SYSTEM_PREFIXES)
    days = conn.execute(
        f"""select entry_date, count(*) as n from journal_entries
             where entry_date >= %s and {not_system}
             group by entry_date order by entry_date desc""",
        (today - timedelta(days=400),),
    ).fetchall()
    by_day = {r["entry_date"]: r["n"] for r in days}
    last = max((d for d in by_day if d <= today), default=None)

    streak, d = 0, today if today in by_day else today - timedelta(days=1)
    while d in by_day:
        streak += 1
        d -= timedelta(days=1)

    month_start = today.replace(day=1)
    return {
        "v": 1,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "month": f"{today:%Y-%m}",
        "days_in_month": st["days"],
        "budget": budget,
        "log": {
            "today": today.isoformat(),
            "today_count": by_day.get(today, 0),
            "last": last.isoformat() if last else None,
            "month_count": sum(n for dd, n in by_day.items() if dd >= month_start and dd <= today),
            "streak": streak,
            "week": [by_day.get(today - timedelta(days=i), 0) for i in range(6, -1, -1)],   # 6 天前 … 今天
            "month_days": [by_day.get(month_start + timedelta(days=i), 0) for i in range((today - month_start).days + 1)],
        },
    }


def _overall_status(st) -> str:
    if st["used_pct"] is None:
        return "none"
    if st["used_pct"] > 100:
        return "over"
    if st["used_pct"] > st["time_pct"] + 10:
        return "warn"
    return "ok"


def write(conn, path=None) -> dict:
    data = build(conn)
    path = path or ROOT / "mobile" / "widget-data.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data
