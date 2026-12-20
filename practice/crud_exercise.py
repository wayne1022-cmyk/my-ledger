"""增刪查改 CRUD  ✏️ 練習題

每個函式都已經寫好名稱、參數、回傳值說明，函式本體由你完成。
把 `raise NotImplementedError` 換成你的程式碼即可。

寫完一個就跑一次檢查：
    python check_crud.py

────────────────────────────────────────────────────────────
寫之前先看這三條規則
────────────────────────────────────────────────────────────
1. 一律用 %s 佔位符傳參數，不要用 f-string 拼 SQL（會被 SQL injection）
       ✅ conn.execute("select * from accounts where code = %s", (code,))
       ❌ conn.execute(f"select * from accounts where code = '{code}'")
   注意：只有一個參數時，tuple 要寫成 (code,)，逗號不能少。

2. 函式裡不要 conn.commit()。交給呼叫的人決定要不要存檔，
   這樣 check_crud.py 才能測完就 rollback，不會弄髒你的資料。

3. 金額一律用 Decimal，不要用 float。
       from decimal import Decimal
       Decimal("120.50")   ✅      120.50   ❌

────────────────────────────────────────────────────────────
psycopg 常用語法小抄
────────────────────────────────────────────────────────────
    cur = conn.execute(sql, params)      # 執行
    cur.fetchone()                       # 取一列（dict）或 None
    cur.fetchall()                       # 取全部（list of dict）
    cur.rowcount                         # 受影響的列數（update/delete 用）

    # 新增後拿回自動編號的 id：
    row = conn.execute(
        "insert into accounts (code, name, type) values (%s, %s, %s) returning id",
        ("5110", "保險", "expense"),
    ).fetchone()
    new_id = row["id"]

難度：★ 簡單  ★★ 中等  ★★★ 需要想一下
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
    """★ 新增科目，回傳新科目的 id。

    - type 不在 VALID_TYPES 裡 → raise ValueError
    - code 重複時資料庫會自己報錯（unique），不用特別處理
    """
    # TODO
    raise NotImplementedError


def get_account_by_code(conn: psycopg.Connection, code: str) -> dict | None:
    """★ 用科目代碼查一個科目。

    回傳 dict（包含 id, code, name, type, is_active），找不到回傳 None。
    """
    # TODO
    raise NotImplementedError


def list_accounts(
    conn: psycopg.Connection,
    type: str | None = None,
    include_inactive: bool = False,
) -> list[dict]:
    """★★ 列出科目，依 code 排序。

    - type 有給值時，只列該類別
    - include_inactive=False 時，只列 is_active = true 的科目

    💡 提示：條件是「有給才加」，可以先準備一個 list 收集 where 條件和參數，
       最後再用 " and ".join(...) 組起來。
    """
    # TODO
    raise NotImplementedError


def update_account(
    conn: psycopg.Connection,
    account_id: int,
    name: str | None = None,
    is_active: bool | None = None,
) -> bool:
    """★★ 修改科目名稱或啟用狀態，只改有給值（不是 None）的欄位。

    - 兩個都是 None → 什麼都不做，回傳 False
    - 有更新到資料 → 回傳 True；account_id 不存在 → 回傳 False
    """
    # TODO
    raise NotImplementedError


def delete_account(conn: psycopg.Connection, account_id: int) -> str:
    """★★ 刪除科目，但要符合會計原則：

    - 這個科目「已經有分錄用過」→ 不能真的刪，改成停用（is_active = false），
      回傳 "deactivated"
    - 沒有被用過 → 真的刪除，回傳 "deleted"
    - account_id 不存在 → 回傳 "not_found"

    💡 提示：先查 entry_lines 裡有沒有這個 account_id。
    """
    # TODO
    raise NotImplementedError


# =====================================================================
# 二、分錄 journal_entries + entry_lines
# =====================================================================

def create_entry(
    conn: psycopg.Connection,
    entry_date: date,
    description: str,
    lines: list[dict],
) -> int:
    """★★★ 新增一筆分錄（表頭＋多行明細），回傳分錄 id。

    lines 範例（午餐 120，用信用卡付）：
        [
            {"account_code": "5101", "debit": Decimal("120"), "credit": Decimal("0")},
            {"account_code": "2101", "debit": Decimal("0"),   "credit": Decimal("120"), "memo": "便當"},
        ]
    memo 可能不存在，用 line.get("memo") 取。

    寫入前先在 Python 檢查，不符合就 raise ValueError：
      1. description 不可空白
      2. 至少兩行
      3. 每行借、貸剛好一邊大於 0，另一邊等於 0，且不能是負數
      4. 借方合計 == 貸方合計
      5. 每個 account_code 都要存在而且是啟用中（可以用你寫的 get_account_by_code）

    步驟：insert 表頭 returning id → 逐行 insert 明細。

    （資料庫在 commit 時也會再檢查一次借貸平衡，這裡先擋可以給比較清楚的錯誤訊息。）
    """
    # TODO
    raise NotImplementedError


def get_entry(conn: psycopg.Connection, entry_id: int) -> dict | None:
    """★★ 查一筆分錄和它的所有明細。找不到回傳 None。

    回傳格式：
        {
            "id": 1,
            "entry_date": date(2026, 12, 18),
            "description": "午餐",
            "reverses_entry_id": None,
            "lines": [
                {"account_code": "5101", "account_name": "餐飲",
                 "debit": Decimal("120.00"), "credit": Decimal("0.00"), "memo": None},
                ...
            ],
        }
    lines 依 entry_lines.id 排序。

    💡 提示：明細要 join accounts 才拿得到 account_code / account_name。
       欄位改名用 as：select a.code as account_code ...
    """
    # TODO
    raise NotImplementedError


def list_entries(
    conn: psycopg.Connection,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = 50,
) -> list[dict]:
    """★★ 列出分錄，日期新的在前（同日期再用 id 新的在前）。

    每一筆回傳：{"id", "entry_date", "description", "amount"}
      amount = 這筆分錄的借方合計

    - start_date / end_date 有給才篩選（含當天）
    - 最多 limit 筆

    💡 提示：join entry_lines 後 group by，amount 用 sum(l.debit)。
    """
    # TODO
    raise NotImplementedError


def update_entry_description(conn: psycopg.Connection, entry_id: int, description: str) -> bool:
    """★ 修改分錄摘要（只能改摘要，金額和科目不能直接改，要用沖銷）。

    description 空白 → raise ValueError
    有更新到 → True；entry_id 不存在 → False
    """
    # TODO
    raise NotImplementedError


def reverse_entry(conn: psycopg.Connection, entry_id: int, reason: str | None = None) -> int:
    """★★★ 沖銷分錄：記錯的帳不刪除，而是新增一筆「借貸相反」的分錄抵銷。

    新分錄：
      - entry_date = 今天（date.today()）
      - description = "沖銷#原分錄id " + 原摘要，有 reason 的話後面加上 "（reason）"
            例："沖銷#12 午餐（金額記錯）"
      - reverses_entry_id = 原分錄 id
      - 明細：原本的借方變貸方、貸方變借方，科目和金額不變

    錯誤處理（raise ValueError）：
      - 原分錄不存在
      - 原分錄已經被沖銷過（已有別的分錄的 reverses_entry_id 指向它）

    回傳新分錄的 id。

    💡 提示：可以重用你寫好的 get_entry 和 create_entry，
       但 create_entry 不會設定 reverses_entry_id，所以建好之後要再 update 一次；
       或者自己直接寫 insert。
    """
    # TODO
    raise NotImplementedError
