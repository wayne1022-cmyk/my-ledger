"""自動檢查你寫的 app/crud.py（已寫好）

    python check_crud.py

所有測試都在一個交易裡執行，結束時全部 rollback，
不會在你的資料庫留下任何測試資料。
"""
from __future__ import annotations

import traceback
from datetime import date
from decimal import Decimal as D

from app import crud
from app.db import get_conn

results: list[tuple[str, str, str]] = []  # (名稱, 狀態, 訊息)


def check(name: str):
    """裝飾器：把測試函式包在 savepoint 裡，失敗不影響其他測試。"""
    def wrapper(fn):
        def run(conn, ctx):
            try:
                with conn.transaction(force_rollback=True):  # 每個測試各自 rollback
                    fn(conn, ctx)
                results.append((name, "PASS", ""))
            except NotImplementedError:
                results.append((name, "TODO", "還沒寫"))
            except AssertionError as e:
                results.append((name, "FAIL", str(e) or "結果不符合預期"))
            except Exception as e:  # noqa: BLE001
                tb = traceback.extract_tb(e.__traceback__)
                where = next((f"crud.py 第 {f.lineno} 行" for f in reversed(tb)
                              if f.filename.endswith("crud.py")), "")
                results.append((name, "FAIL", f"{type(e).__name__}: {e} {where}".strip()))
        run.__name__ = fn.__name__
        TESTS.append(run)
        return run
    return wrapper


TESTS = []


def expect_value_error(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    except NotImplementedError:
        raise
    raise AssertionError(f"{fn.__name__} 應該要 raise ValueError，但沒有")


def make_account(conn, code="5998", name="測試科目") -> int:
    """直接用 SQL 建測試科目（不依賴你的函式，讓每個測試互相獨立）。"""
    return conn.execute(
        "insert into accounts (code, name, type) values (%s, %s, 'expense') returning id",
        (code, name),
    ).fetchone()["id"]


def make_lunch(conn, d=date(2026, 1, 15), desc="測試午餐", amount=D("120")) -> int:
    """直接用 SQL 建一筆「借 餐飲 / 貸 信用卡」的測試分錄。"""
    eid = conn.execute(
        "insert into journal_entries (entry_date, description) values (%s, %s) returning id",
        (d, desc),
    ).fetchone()["id"]
    conn.execute(
        """insert into entry_lines (entry_id, account_id, debit, credit, memo)
           select %s, id, %s, 0, null from accounts where code = '5101'
           union all
           select %s, id, 0, %s, '便當' from accounts where code = '2101'""",
        (eid, amount, eid, amount),
    )
    return eid


# ---------------------------------------------------------------------
# 科目
# ---------------------------------------------------------------------
@check("create_account：新增科目並回傳 id")
def t_create_account(conn, ctx):
    new_id = crud.create_account(conn, "5998", "測試科目", "expense")
    assert isinstance(new_id, int), f"應回傳 int，收到 {type(new_id).__name__}"
    row = conn.execute("select * from accounts where id = %s", (new_id,)).fetchone()
    assert row and row["code"] == "5998" and row["name"] == "測試科目", "資料庫裡找不到剛新增的科目"


@check("create_account：類別錯誤要 raise ValueError")
def t_create_account_bad_type(conn, ctx):
    expect_value_error(crud.create_account, conn, "5997", "錯誤", "cost")


@check("get_account_by_code：查得到 / 查不到回傳 None")
def t_get_account(conn, ctx):
    acc = crud.get_account_by_code(conn, "1101")
    assert acc is not None, "查不到 1101（有沒有執行 03_seed_accounts.sql？）"
    for k in ("id", "code", "name", "type", "is_active"):
        assert k in acc, f"回傳的 dict 缺少欄位 {k}"
    assert crud.get_account_by_code(conn, "0000") is None, "查不到時應回傳 None"


@check("list_accounts：篩選類別、排序、隱藏停用")
def t_list_accounts(conn, ctx):
    acc_id = make_account(conn)
    allx = crud.list_accounts(conn)
    codes = [a["code"] for a in allx]
    assert codes == sorted(codes), "結果沒有依 code 排序"
    exp = crud.list_accounts(conn, type="expense")
    assert exp and all(a["type"] == "expense" for a in exp), "type='expense' 篩選結果不對"
    conn.execute("update accounts set is_active = false where id = %s", (acc_id,))
    assert "5998" not in [a["code"] for a in crud.list_accounts(conn)], "預設不該列出停用科目"
    assert "5998" in [a["code"] for a in crud.list_accounts(conn, include_inactive=True)], \
        "include_inactive=True 時應列出停用科目"


@check("update_account：只改有給值的欄位")
def t_update_account(conn, ctx):
    acc_id = make_account(conn)
    assert crud.update_account(conn, acc_id) is False, "沒給任何欄位應回傳 False"
    assert crud.update_account(conn, acc_id, name="改名後") is True
    row = conn.execute("select name, is_active from accounts where id = %s", (acc_id,)).fetchone()
    assert row["name"] == "改名後", "名稱沒有被更新"
    assert row["is_active"] is True, "只改名稱時，is_active 不應被動到"
    assert crud.update_account(conn, acc_id, is_active=False) is True
    row = conn.execute("select name, is_active from accounts where id = %s", (acc_id,)).fetchone()
    assert row["is_active"] is False and row["name"] == "改名後"
    assert crud.update_account(conn, 999999999, name="x") is False, "id 不存在應回傳 False"


@check("delete_account：沒用過就刪除、用過就停用")
def t_delete_account(conn, ctx):
    unused = conn.execute(
        "insert into accounts (code, name, type) values ('5996','暫時','expense') returning id"
    ).fetchone()["id"]
    assert crud.delete_account(conn, unused) == "deleted"
    assert conn.execute("select 1 from accounts where id = %s", (unused,)).fetchone() is None, \
        "回傳 deleted 但資料還在"
    used = conn.execute("select id from accounts where code = '1101'").fetchone()["id"]
    e = conn.execute("insert into journal_entries (description) values ('t') returning id").fetchone()["id"]
    cash2 = conn.execute("select id from accounts where code = '1102'").fetchone()["id"]
    conn.execute("insert into entry_lines (entry_id, account_id, debit) values (%s,%s,1)", (e, used))
    conn.execute("insert into entry_lines (entry_id, account_id, credit) values (%s,%s,1)", (e, cash2))
    assert crud.delete_account(conn, used) == "deactivated"
    row = conn.execute("select is_active from accounts where id = %s", (used,)).fetchone()
    assert row and row["is_active"] is False, "回傳 deactivated 但科目沒被停用"
    assert crud.delete_account(conn, 999999999) == "not_found"


# ---------------------------------------------------------------------
# 分錄
# ---------------------------------------------------------------------
LUNCH = [
    {"account_code": "5101", "debit": D("120"), "credit": D("0")},
    {"account_code": "2101", "debit": D("0"), "credit": D("120"), "memo": "便當"},
]


@check("create_entry：新增平衡的分錄")
def t_create_entry(conn, ctx):
    eid = crud.create_entry(conn, date(2026, 1, 15), "測試午餐", LUNCH)
    assert isinstance(eid, int), "應回傳分錄 id（int）"
    lines = conn.execute(
        "select debit, credit, memo from entry_lines where entry_id = %s order by id", (eid,)
    ).fetchall()
    assert len(lines) == 2, f"應寫入 2 行明細，實際 {len(lines)} 行"
    assert lines[0]["debit"] == D("120") and lines[1]["credit"] == D("120"), "金額寫入錯誤"
    assert lines[1]["memo"] == "便當", "memo 沒有寫入"
    conn.execute("set constraints all immediate")  # 讓資料庫的借貸平衡 trigger 立即檢查
    conn.execute("set constraints all deferred")


@check("create_entry：擋下不合理的分錄（5 種情況）")
def t_create_entry_invalid(conn, ctx):
    d = date(2026, 1, 15)
    expect_value_error(crud.create_entry, conn, d, "  ", LUNCH)
    expect_value_error(crud.create_entry, conn, d, "一行", LUNCH[:1])
    expect_value_error(crud.create_entry, conn, d, "不平衡", [
        {"account_code": "5101", "debit": D("120"), "credit": D("0")},
        {"account_code": "2101", "debit": D("0"), "credit": D("100")},
    ])
    expect_value_error(crud.create_entry, conn, d, "兩邊都有", [
        {"account_code": "5101", "debit": D("120"), "credit": D("120")},
        {"account_code": "2101", "debit": D("0"), "credit": D("0")},
    ])
    expect_value_error(crud.create_entry, conn, d, "科目不存在", [
        {"account_code": "0000", "debit": D("120"), "credit": D("0")},
        {"account_code": "2101", "debit": D("0"), "credit": D("120")},
    ])


@check("get_entry：回傳表頭和明細")
def t_get_entry(conn, ctx):
    eid = make_lunch(conn)
    e = crud.get_entry(conn, eid)
    assert e is not None, "查不到剛建立的分錄"
    assert e["description"] == "測試午餐"
    assert "lines" in e and len(e["lines"]) == 2, "lines 應該有 2 行"
    first = e["lines"][0]
    for k in ("account_code", "account_name", "debit", "credit", "memo"):
        assert k in first, f"明細缺少欄位 {k}"
    assert first["account_code"] == "5101" and first["account_name"] == "餐飲"
    assert crud.get_entry(conn, 999999999) is None, "查不到應回傳 None"


@check("list_entries：排序、日期篩選、金額")
def t_list_entries(conn, ctx):
    eid = make_lunch(conn)
    eid2 = crud.create_entry(conn, date(2026, 1, 20), "測試晚餐", [
        {"account_code": "5101", "debit": D("80"), "credit": D("0")},
        {"account_code": "1101", "debit": D("0"), "credit": D("80")},
    ])
    rows = crud.list_entries(conn, start_date=date(2026, 1, 15), end_date=date(2026, 1, 20))
    ids = [r["id"] for r in rows]
    assert eid in ids and eid2 in ids, "日期區間內的分錄沒有全部列出（記得含當天）"
    assert ids.index(eid2) < ids.index(eid), "應該日期新的排前面"
    row = next(r for r in rows if r["id"] == eid)
    assert row["amount"] == D("120"), f"amount 應為 120（借方合計），收到 {row['amount']}"
    only = crud.list_entries(conn, start_date=date(2026, 1, 16), end_date=date(2026, 1, 31))
    assert eid not in [r["id"] for r in only], "start_date 篩選沒有作用"
    assert len(crud.list_entries(conn, limit=1)) <= 1, "limit 沒有作用"


@check("update_entry_description：修改摘要")
def t_update_desc(conn, ctx):
    eid = make_lunch(conn)
    assert crud.update_entry_description(conn, eid, "改過的午餐") is True
    row = conn.execute("select description from journal_entries where id = %s", (eid,)).fetchone()
    assert row["description"] == "改過的午餐"
    assert crud.update_entry_description(conn, 999999999, "x") is False
    expect_value_error(crud.update_entry_description, conn, eid, "")


@check("reverse_entry：沖銷分錄，且不能重複沖銷")
def t_reverse(conn, ctx):
    eid = make_lunch(conn)
    rid = crud.reverse_entry(conn, eid, "金額記錯")
    head = conn.execute("select * from journal_entries where id = %s", (rid,)).fetchone()
    assert head["reverses_entry_id"] == eid, "reverses_entry_id 沒有指向原分錄"
    assert head["entry_date"] == date.today(), "沖銷分錄日期應為今天"
    assert head["description"].startswith(f"沖銷#{eid}"), f"摘要格式不對：{head['description']}"
    assert "金額記錯" in head["description"], "摘要沒有包含 reason"
    net = conn.execute(
        """select a.code, sum(l.debit - l.credit) as net
             from entry_lines l join accounts a on a.id = l.account_id
            where l.entry_id in (%s, %s) group by a.code""", (eid, rid)
    ).fetchall()
    assert all(r["net"] == 0 for r in net), "原分錄＋沖銷分錄加總後，各科目應該歸零"
    expect_value_error(crud.reverse_entry, conn, eid)
    expect_value_error(crud.reverse_entry, conn, 999999999)


def main():
    with get_conn() as conn:
        seeded = conn.execute(
            "select count(*) as n from information_schema.tables where table_name = 'accounts'"
        ).fetchone()["n"]
        if not seeded:
            print("❌ 找不到 accounts 資料表，請先完成 sql/01_schema.sql 並在 Supabase 執行。")
            return
        with conn.transaction(force_rollback=True):
            ctx: dict = {}
            for t in TESTS:
                t(conn, ctx)

    icons = {"PASS": "✅", "FAIL": "❌", "TODO": "⬜"}
    print()
    for name, status, msg in results:
        line = f"{icons[status]} {name}"
        if msg and status != "TODO":
            line += f"\n     → {msg}"
        print(line)
    passed = sum(1 for r in results if r[1] == "PASS")
    print(f"\n通過 {passed} / {len(results)}（測試資料已全部 rollback）")
    if passed == len(results):
        print("🎉 全部通過！可以執行 python main.py 開始記帳了。")


if __name__ == "__main__":
    main()
