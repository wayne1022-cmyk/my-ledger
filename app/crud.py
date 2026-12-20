"""增刪查改 CRUD（完成版）

練習版在 practice/crud_exercise.py，想自己重寫時可以用 check_crud.py 檢查。
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import psycopg

VALID_TYPES = ("asset", "liability", "equity", "income", "expense")


# =====================================================================
# 一、科目 accounts
# =====================================================================

def create_account(conn: psycopg.Connection, code: str, name: str, type: str) -> int:
    if type not in VALID_TYPES:
        raise ValueError(f"科目類別必須是 {VALID_TYPES} 之一，收到 {type!r}")
    row = conn.execute(
        "insert into accounts (code, name, type) values (%s, %s, %s) returning id",
        (code, name, type),
    ).fetchone()
    return row["id"]


def get_account_by_code(conn: psycopg.Connection, code: str) -> dict | None:
    return conn.execute(
        "select id, code, name, type, is_active from accounts where code = %s",
        (code,),
    ).fetchone()


def list_accounts(
    conn: psycopg.Connection,
    type: str | None = None,
    include_inactive: bool = False,
) -> list[dict]:
    conditions: list[str] = []
    params: list = []
    if type is not None:
        conditions.append("type = %s")
        params.append(type)
    if not include_inactive:
        conditions.append("is_active")

    sql = "select id, code, name, type, is_active from accounts"
    if conditions:
        sql += " where " + " and ".join(conditions)
    sql += " order by code"
    return conn.execute(sql, params).fetchall()


def update_account(
    conn: psycopg.Connection,
    account_id: int,
    name: str | None = None,
    is_active: bool | None = None,
) -> bool:
    sets: list[str] = []
    params: list = []
    if name is not None:
        sets.append("name = %s")
        params.append(name)
    if is_active is not None:
        sets.append("is_active = %s")
        params.append(is_active)
    if not sets:
        return False

    params.append(account_id)
    cur = conn.execute(f"update accounts set {', '.join(sets)} where id = %s", params)
    # 上面的 f-string 只拼「欄位名稱」（由程式決定，不是使用者輸入），值仍然用 %s，所以安全
    return cur.rowcount > 0


def delete_account(conn: psycopg.Connection, account_id: int) -> str:
    exists = conn.execute("select 1 from accounts where id = %s", (account_id,)).fetchone()
    if not exists:
        return "not_found"

    used = conn.execute(
        "select 1 from entry_lines where account_id = %s limit 1", (account_id,)
    ).fetchone()
    if used:
        conn.execute("update accounts set is_active = false where id = %s", (account_id,))
        return "deactivated"

    conn.execute("delete from accounts where id = %s", (account_id,))
    return "deleted"


# =====================================================================
# 二、分錄 journal_entries + entry_lines
# =====================================================================

def create_entry(
    conn: psycopg.Connection,
    entry_date: date,
    description: str,
    lines: list[dict],
) -> int:
    if not description or not description.strip():
        raise ValueError("摘要不能空白")
    if len(lines) < 2:
        raise ValueError("分錄至少要有兩行")

    total_debit = Decimal("0")
    total_credit = Decimal("0")
    resolved = []  # (account_id, debit, credit, memo)

    for i, line in enumerate(lines, start=1):
        debit = Decimal(str(line.get("debit", 0) or 0))
        credit = Decimal(str(line.get("credit", 0) or 0))
        if debit < 0 or credit < 0:
            raise ValueError(f"第 {i} 行金額不能是負數")
        if (debit > 0) == (credit > 0):
            raise ValueError(f"第 {i} 行必須借、貸剛好一邊有金額")

        account = get_account_by_code(conn, line["account_code"])
        if account is None or not account["is_active"]:
            raise ValueError(f"第 {i} 行科目 {line['account_code']} 不存在或已停用")

        total_debit += debit
        total_credit += credit
        resolved.append((account["id"], debit, credit, line.get("memo")))

    if total_debit != total_credit:
        raise ValueError(f"借貸不平衡：借方 {total_debit}，貸方 {total_credit}")

    entry_id = conn.execute(
        "insert into journal_entries (entry_date, description) values (%s, %s) returning id",
        (entry_date, description.strip()),
    ).fetchone()["id"]

    for account_id, debit, credit, memo in resolved:
        conn.execute(
            "insert into entry_lines (entry_id, account_id, debit, credit, memo)"
            " values (%s, %s, %s, %s, %s)",
            (entry_id, account_id, debit, credit, memo),
        )
    return entry_id


def get_entry(conn: psycopg.Connection, entry_id: int) -> dict | None:
    entry = conn.execute(
        "select id, entry_date, description, reverses_entry_id"
        " from journal_entries where id = %s",
        (entry_id,),
    ).fetchone()
    if entry is None:
        return None

    entry["lines"] = conn.execute(
        """
        select a.code as account_code, a.name as account_name,
               l.debit, l.credit, l.memo
          from entry_lines l
          join accounts a on a.id = l.account_id
         where l.entry_id = %s
         order by l.id
        """,
        (entry_id,),
    ).fetchall()
    return entry


def list_entries(
    conn: psycopg.Connection,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = 50,
) -> list[dict]:
    conditions: list[str] = []
    params: list = []
    if start_date is not None:
        conditions.append("e.entry_date >= %s")
        params.append(start_date)
    if end_date is not None:
        conditions.append("e.entry_date <= %s")
        params.append(end_date)

    sql = """
        select e.id, e.entry_date, e.description, sum(l.debit) as amount
          from journal_entries e
          join entry_lines l on l.entry_id = e.id
    """
    if conditions:
        sql += " where " + " and ".join(conditions)
    sql += """
         group by e.id, e.entry_date, e.description
         order by e.entry_date desc, e.id desc
         limit %s
    """
    params.append(limit)
    return conn.execute(sql, params).fetchall()


def update_entry_description(conn: psycopg.Connection, entry_id: int, description: str) -> bool:
    if not description or not description.strip():
        raise ValueError("摘要不能空白")
    cur = conn.execute(
        "update journal_entries set description = %s where id = %s",
        (description.strip(), entry_id),
    )
    return cur.rowcount > 0


def reverse_entry(conn: psycopg.Connection, entry_id: int, reason: str | None = None) -> int:
    original = get_entry(conn, entry_id)
    if original is None:
        raise ValueError(f"分錄 #{entry_id} 不存在")

    already = conn.execute(
        "select id from journal_entries where reverses_entry_id = %s", (entry_id,)
    ).fetchone()
    if already:
        raise ValueError(f"分錄 #{entry_id} 已經被分錄 #{already['id']} 沖銷過了")

    description = f"沖銷#{entry_id} {original['description']}"
    if reason:
        description += f"（{reason}）"

    swapped = [
        {
            "account_code": line["account_code"],
            "debit": line["credit"],
            "credit": line["debit"],
            "memo": line["memo"],
        }
        for line in original["lines"]
    ]
    new_id = create_entry(conn, date.today(), description, swapped)
    conn.execute(
        "update journal_entries set reverses_entry_id = %s where id = %s",
        (entry_id, new_id),
    )
    return new_id
