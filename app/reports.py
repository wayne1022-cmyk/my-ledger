"""財務報表與風險指標（已寫好）

只依賴 01_schema.sql 規定的欄位名稱，和 03_seed_accounts.sql 的代碼規則：
    11xx 流動資產   12xx 投資   21xx 短期負債
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import psycopg

ZERO = Decimal("0")

# 正常餘額方向：資產、費用在借方；負債、權益、收入在貸方
DEBIT_NORMAL = ("asset", "expense")


def _balances(conn, start: date | None, end: date) -> list[dict]:
    """各科目在期間內的「正常方向餘額」。start=None 表示從頭累計到 end。"""
    return conn.execute(
        """
        select a.code, a.name, a.type,
               coalesce(sum(l.debit), 0)  as debit,
               coalesce(sum(l.credit), 0) as credit
          from accounts a
          left join entry_lines l on l.account_id = a.id
          left join journal_entries e on e.id = l.entry_id
         where l.id is null
            or (e.entry_date <= %(end)s and (%(start)s::date is null or e.entry_date >= %(start)s))
         group by a.code, a.name, a.type
         order by a.code
        """,
        {"start": start, "end": end},
    ).fetchall()


def _with_balance(rows: list[dict]) -> list[dict]:
    for r in rows:
        if r["type"] in DEBIT_NORMAL:
            r["balance"] = r["debit"] - r["credit"]
        else:
            r["balance"] = r["credit"] - r["debit"]
    return rows


# ---------------------------------------------------------------------
# 報表
# ---------------------------------------------------------------------

def trial_balance(conn: psycopg.Connection, as_of: date | None = None) -> dict:
    """試算表：各科目借貸合計，檢查總借方 = 總貸方。"""
    as_of = as_of or date.today()
    rows = [r for r in _balances(conn, None, as_of) if r["debit"] or r["credit"]]
    total_d = sum((r["debit"] for r in rows), ZERO)
    total_c = sum((r["credit"] for r in rows), ZERO)
    return {"as_of": as_of, "rows": rows, "total_debit": total_d,
            "total_credit": total_c, "balanced": total_d == total_c}


def balance_sheet(conn: psycopg.Connection, as_of: date | None = None) -> dict:
    """資產負債表。

    個人帳不做「結帳分錄」，所以權益 = 權益科目 + 累計損益（收入 − 費用）。
    """
    as_of = as_of or date.today()
    rows = _with_balance(_balances(conn, None, as_of))
    pick = lambda t: [r for r in rows if r["type"] == t and r["balance"] != 0]  # noqa: E731
    assets, liabilities, equity = pick("asset"), pick("liability"), pick("equity")
    income = sum((r["balance"] for r in rows if r["type"] == "income"), ZERO)
    expense = sum((r["balance"] for r in rows if r["type"] == "expense"), ZERO)
    retained = income - expense

    total_a = sum((r["balance"] for r in assets), ZERO)
    total_l = sum((r["balance"] for r in liabilities), ZERO)
    total_e = sum((r["balance"] for r in equity), ZERO) + retained
    return {
        "as_of": as_of, "assets": assets, "liabilities": liabilities, "equity": equity,
        "retained_earnings": retained, "total_assets": total_a,
        "total_liabilities": total_l, "total_equity": total_e,
        "balanced": total_a == total_l + total_e,
    }


def income_statement(conn: psycopg.Connection, start: date, end: date) -> dict:
    """損益表（期間）。"""
    rows = _with_balance(_balances(conn, start, end))
    income = [r for r in rows if r["type"] == "income" and r["balance"] != 0]
    expense = [r for r in rows if r["type"] == "expense" and r["balance"] != 0]
    ti = sum((r["balance"] for r in income), ZERO)
    te = sum((r["balance"] for r in expense), ZERO)
    return {"start": start, "end": end, "income": income, "expense": expense,
            "total_income": ti, "total_expense": te, "net": ti - te}


# ---------------------------------------------------------------------
# 財務健康檢查
# ---------------------------------------------------------------------

def _has_table(conn, name: str) -> bool:
    return conn.execute("select to_regclass(%s) is not null as ok", (name,)).fetchone()["ok"]


def _sum_prefix(rows, prefix: str) -> Decimal:
    return sum((r["balance"] for r in rows if r["code"].startswith(prefix)), ZERO)


def _light(value, red, green, higher_is_better=True) -> str:
    if value is None:
        return "⚪"
    if higher_is_better:
        return "🔴" if value < red else ("🟢" if value >= green else "🟡")
    return "🔴" if value > red else ("🟢" if value <= green else "🟡")


def health_check(conn: psycopg.Connection, as_of: date | None = None) -> list[dict]:
    """回傳各項指標：name, value, display, light, meaning。

    警戒值是以學生為對象的保守預設，可以依自己的情況調整。
    """
    as_of = as_of or date.today()
    bal = _with_balance(_balances(conn, None, as_of))
    liquid = _sum_prefix(bal, "11")
    invest = _sum_prefix(bal, "12")
    short_liab = _sum_prefix(bal, "21")
    total_assets = sum((r["balance"] for r in bal if r["type"] == "asset"), ZERO)
    total_liab = sum((r["balance"] for r in bal if r["type"] == "liability"), ZERO)

    last90 = income_statement(conn, as_of - timedelta(days=89), as_of)
    # 緊急預備金的分母：有設定「必要支出」預算就用它，否則用近 90 天平均月支出
    essential = conn.execute(
        "select coalesce(sum(amount), 0) as s from budget_defaults where priority = 'essential'"
    ).fetchone()["s"] if _has_table(conn, "budget_defaults") else ZERO
    monthly_expense = essential if essential > 0 else last90["total_expense"] / 3
    basis = "必要支出預算" if essential > 0 else "近三個月平均月支出"
    month_start = as_of.replace(day=1)
    this_month = income_statement(conn, month_start, as_of)

    def ratio(a, b):
        return (a / b) if b else None

    emergency = ratio(liquid, monthly_expense)
    current = ratio(liquid, short_liab)
    debt = ratio(total_liab, total_assets)
    saving90 = ratio(last90["net"], last90["total_income"])
    invest_share = ratio(invest, total_assets)

    def fmt_pct(x):
        return "—" if x is None else f"{x * 100:.1f}%"

    def fmt_x(x, unit=""):
        return "—" if x is None else f"{x:.2f}{unit}"

    return [
        {"name": "緊急預備金", "value": emergency, "display": fmt_x(emergency, " 個月"),
         "light": _light(emergency, 1, 3),
         "meaning": f"流動資產 {liquid:,.0f} ÷ {basis} {monthly_expense:,.0f}。"
                    "對應企業的「速動比率」：沒有收入時能撐幾個月。建議 ≥ 3 個月。"},
        {"name": "流動比率", "value": current, "display": fmt_x(current, " 倍"),
         "light": _light(current, 1, 2),
         "meaning": f"流動資產 ÷ 短期負債（信用卡等）{short_liab:,.0f}。"
                    "< 1 代表手上的錢不夠還下期卡費。沒有短期負債時顯示 —。"},
        {"name": "負債比", "value": debt, "display": fmt_pct(debt),
         "light": _light(debt, Decimal("0.5"), Decimal("0.3"), higher_is_better=False),
         "meaning": f"總負債 {total_liab:,.0f} ÷ 總資產 {total_assets:,.0f}。學貸也算在內。"},
        {"name": "儲蓄率（近 90 天）", "value": saving90, "display": fmt_pct(saving90),
         "light": _light(saving90, Decimal("0"), Decimal("0.2")),
         "meaning": f"（收入 {last90['total_income']:,.0f} − 支出 {last90['total_expense']:,.0f}）÷ 收入。"
                    "對應企業的「淨利率」。負數代表在吃老本。"},
        {"name": "本月收支", "value": this_month["net"], "display": f"{this_month['net']:+,.0f}",
         "light": "🟢" if this_month["net"] >= 0 else "🔴",
         "meaning": f"本月收入 {this_month['total_income']:,.0f}，支出 {this_month['total_expense']:,.0f}。"},
        {"name": "投資占總資產", "value": invest_share, "display": fmt_pct(invest_share),
         "light": "⚪" if invest_share is None else (
             "🟡" if invest_share > Decimal("0.7") or (emergency is not None and emergency < 3 and invest > 0)
             else "🟢"),
         "meaning": "投資部位含 1209 市價評價調整（執行 daily.py 後為市價）。緊急預備金不足 3 個月時就投資，會標黃燈。"},
    ]
