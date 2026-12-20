"""預算：預算 vs 實際、設定預算"""
from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

import psycopg

ZERO = Decimal("0")


def budget_status(conn: psycopg.Connection, month: date | None = None) -> dict:
    """某月預算執行狀況。

    回傳 rows（各科目）與彙總：總預算、總實際、時間進度、必要／彈性小計、
    每日還能花多少。
    """
    month = (month or date.today()).replace(day=1)
    rows = conn.execute("select * from budget_status(%s)", (month,)).fetchall()

    today = date.today()
    days = calendar.monthrange(month.year, month.month)[1]
    if (today.year, today.month) == (month.year, month.month):
        day = today.day
    elif today > month:
        day = days
    else:
        day = 0
    time_pct = round(day / days * 100, 1)

    total_b = sum((r["budget"] for r in rows), ZERO)
    total_a = sum((r["actual"] for r in rows), ZERO)
    by_pri = {}
    for p in ("essential", "flexible"):
        b = sum((r["budget"] for r in rows if r["priority"] == p), ZERO)
        a = sum((r["actual"] for r in rows if r["priority"] == p), ZERO)
        by_pri[p] = {"budget": b, "actual": a, "remaining": b - a}

    days_left = days - day + (1 if day else 0)  # 含今天
    remaining = total_b - total_a
    for r in rows:
        r["status"] = _status(r["used_pct"], time_pct)
    return {
        "month": month, "days": days, "day": day, "time_pct": time_pct,
        "rows": rows, "total_budget": total_b, "total_actual": total_a,
        "remaining": remaining,
        "used_pct": round(total_a / total_b * 100, 1) if total_b else None,
        "per_day_left": (remaining / days_left).quantize(Decimal("1")) if days_left > 0 and remaining > 0 else ZERO,
        "by_priority": by_pri,
    }


def _status(used_pct, time_pct) -> str:
    """over：超支；warn：花得比時間快 15 個百分點以上；ok：正常。"""
    if used_pct is None:
        return "none"
    if used_pct > 100:
        return "over"
    if used_pct > time_pct + 15:
        return "warn"
    return "ok"


def set_default(conn, account_code: str, amount: Decimal, priority: str | None = None) -> None:
    acc = conn.execute("select id, type from accounts where code = %s", (account_code,)).fetchone()
    if not acc or acc["type"] != "expense":
        raise ValueError(f"{account_code} 不是費用科目")
    conn.execute(
        """insert into budget_defaults (account_id, amount, priority)
           values (%s, %s, coalesce(%s, 'flexible'))
           on conflict (account_id) do update
              set amount = excluded.amount,
                  priority = coalesce(%s, budget_defaults.priority)""",
        (acc["id"], amount, priority, priority),
    )


def set_override(conn, account_code: str, month: date, amount: Decimal) -> None:
    acc = conn.execute("select id, type from accounts where code = %s", (account_code,)).fetchone()
    if not acc or acc["type"] != "expense":
        raise ValueError(f"{account_code} 不是費用科目")
    conn.execute(
        """insert into budget_overrides (account_id, month, amount) values (%s, %s, %s)
           on conflict (account_id, month) do update set amount = excluded.amount""",
        (acc["id"], month.replace(day=1), amount),
    )


def essential_monthly_budget(conn) -> Decimal:
    row = conn.execute(
        "select coalesce(sum(amount), 0) as s from budget_defaults where priority = 'essential'"
    ).fetchone()
    return row["s"]
