"""電腦端主選單（已寫好，會呼叫你在 app/crud.py 寫的函式）

    python main.py
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from functools import partial

from tabulate import tabulate as _tabulate

from app import brief, budget, crud, finance, market, reports, retirement
from app.db import get_conn

tabulate = partial(_tabulate, disable_numparse=True)  # 保留千分位逗號

TYPE_ZH = {"asset": "資產", "liability": "負債", "equity": "權益",
           "income": "收入", "expense": "費用"}


def ask(prompt: str, default: str | None = None) -> str:
    hint = f" [{default}]" if default else ""
    value = input(f"{prompt}{hint}：").strip()
    return value or (default or "")


def ask_date(prompt: str, default: date | None = None) -> date:
    while True:
        raw = ask(prompt + "（YYYY-MM-DD）", default.isoformat() if default else None)
        try:
            return date.fromisoformat(raw)
        except ValueError:
            print("  日期格式錯誤，例如 2026-12-18")


def ask_amount(prompt: str) -> Decimal:
    while True:
        try:
            v = Decimal(ask(prompt))
            if v > 0:
                return v
        except InvalidOperation:
            pass
        print("  請輸入大於 0 的數字")


def money(x) -> str:
    return f"{x:,.2f}"


# ---------------------------------------------------------------------
# 各功能
# ---------------------------------------------------------------------

def show_accounts(conn):
    rows = crud.list_accounts(conn, include_inactive=True)
    print(tabulate([[r["code"], r["name"], TYPE_ZH[r["type"]], "" if r["is_active"] else "停用"]
                    for r in rows], headers=["代碼", "名稱", "類別", "狀態"]))


def add_account(conn):
    code = ask("科目代碼（例 5110）")
    name = ask("科目名稱")
    print("類別：" + "、".join(f"{k}={v}" for k, v in TYPE_ZH.items()))
    t = ask("類別英文")
    new_id = crud.create_account(conn, code, name, t)
    print(f"✅ 已新增科目 #{new_id}")


def edit_account(conn):
    acc = crud.get_account_by_code(conn, ask("要修改的科目代碼"))
    if not acc:
        print("找不到科目")
        return
    print(f"目前：{acc['code']} {acc['name']}（{'啟用' if acc['is_active'] else '停用'}）")
    act = ask("1) 改名  2) 停用/啟用切換  3) 刪除", "1")
    if act == "1":
        crud.update_account(conn, acc["id"], name=ask("新名稱"))
        print("✅ 已改名")
    elif act == "2":
        crud.update_account(conn, acc["id"], is_active=not acc["is_active"])
        print("✅ 已切換")
    elif act == "3":
        result = crud.delete_account(conn, acc["id"])
        print({"deleted": "✅ 已刪除", "deactivated": "⚠️ 這個科目已有分錄，改為停用",
               "not_found": "找不到科目"}[result])


def quick_entry(conn):
    """跟手機一樣的簡易記帳：一借一貸。"""
    kind = ask("1) 支出  2) 收入  3) 轉帳", "1")
    d = ask_date("日期", date.today())
    desc = ask("摘要")
    amt = ask_amount("金額")
    if kind == "1":
        dr, cr = ask("費用科目代碼（例 5101 餐飲）"), ask("付款帳戶代碼（例 1101 現金 / 2101 信用卡）")
    elif kind == "2":
        dr, cr = ask("收款帳戶代碼（例 1102 銀行存款）"), ask("收入科目代碼（例 4102 打工）")
    else:
        dr, cr = ask("轉入帳戶代碼（繳卡費填 2101）"), ask("轉出帳戶代碼（例 1102）")
    eid = crud.create_entry(conn, d, desc, [
        {"account_code": dr, "debit": amt, "credit": Decimal("0")},
        {"account_code": cr, "debit": Decimal("0"), "credit": amt},
    ])
    print(f"✅ 已記錄分錄 #{eid}：借 {dr} / 貸 {cr} {money(amt)}")


def journal_entry(conn):
    """多行分錄（例如期初開帳、薪資扣項）。"""
    d = ask_date("日期", date.today())
    desc = ask("摘要")
    print("逐行輸入「科目代碼 借/貸 金額」，例如：1102 借 5000")
    print("借貸平衡後直接按 Enter 結束。")
    lines, dr, cr = [], Decimal(0), Decimal(0)
    while True:
        raw = input(f"  第 {len(lines) + 1} 行（借 {money(dr)} / 貸 {money(cr)}）：").strip()
        if not raw:
            if lines and dr == cr:
                break
            print("  借貸還沒平衡，或還沒輸入明細")
            continue
        try:
            code, side, amt = raw.split()
            amt = Decimal(amt)
            assert side in ("借", "貸") and amt > 0
        except (ValueError, AssertionError, InvalidOperation):
            print("  格式：科目代碼 借/貸 金額")
            continue
        if side == "借":
            lines.append({"account_code": code, "debit": amt, "credit": Decimal(0)})
            dr += amt
        else:
            lines.append({"account_code": code, "debit": Decimal(0), "credit": amt})
            cr += amt
    eid = crud.create_entry(conn, d, desc, lines)
    print(f"✅ 已記錄分錄 #{eid}")


def show_entries(conn):
    start = ask("起日（YYYY-MM-DD，空白=不限）")
    end = ask("迄日（空白=不限）")
    rows = crud.list_entries(conn,
                             date.fromisoformat(start) if start else None,
                             date.fromisoformat(end) if end else None)
    print(tabulate([[r["id"], r["entry_date"], r["description"], money(r["amount"])] for r in rows],
                   headers=["#", "日期", "摘要", "金額"]))
    eid = ask("輸入分錄編號看明細（Enter 返回）")
    if eid.isdigit():
        e = crud.get_entry(conn, int(eid))
        if not e:
            print("找不到")
            return
        print(f"\n#{e['id']} {e['entry_date']} {e['description']}"
              + (f"（沖銷 #{e['reverses_entry_id']}）" if e["reverses_entry_id"] else ""))
        print(tabulate([[l["account_code"], l["account_name"],
                         money(l["debit"]) if l["debit"] else "",
                         money(l["credit"]) if l["credit"] else "", l["memo"] or ""]
                        for l in e["lines"]], headers=["代碼", "科目", "借方", "貸方", "備註"]))


def edit_entry(conn):
    eid = int(ask("分錄編號"))
    act = ask("1) 修改摘要  2) 沖銷（記錯了）", "1")
    if act == "1":
        ok = crud.update_entry_description(conn, eid, ask("新摘要"))
        print("✅ 已修改" if ok else "找不到分錄")
    else:
        rid = crud.reverse_entry(conn, eid, ask("沖銷原因（可空白）") or None)
        print(f"✅ 已建立沖銷分錄 #{rid}。如果要重記正確的，請再新增一筆。")


def show_trial_balance(conn):
    tb = reports.trial_balance(conn)
    print(tabulate([[r["code"], r["name"], money(r["debit"]), money(r["credit"])] for r in tb["rows"]]
                   + [["", "合計", money(tb["total_debit"]), money(tb["total_credit"])]],
                   headers=["代碼", "科目", "借方", "貸方"]))
    print("✅ 借貸平衡" if tb["balanced"] else "❌ 借貸不平衡！")


def show_balance_sheet(conn):
    bs = reports.balance_sheet(conn, ask_date("截止日", date.today()))
    print(f"\n資產負債表　{bs['as_of']}")
    print(tabulate([[r["code"], r["name"], money(r["balance"])] for r in bs["assets"]]
                   + [["", "資產合計", money(bs["total_assets"])]], headers=["", "資產", "金額"]))
    print()
    print(tabulate([[r["code"], r["name"], money(r["balance"])] for r in bs["liabilities"]]
                   + [["", "負債合計", money(bs["total_liabilities"])]]
                   + [[r["code"], r["name"], money(r["balance"])] for r in bs["equity"]]
                   + [["", "累計損益", money(bs["retained_earnings"])],
                      ["", "權益合計", money(bs["total_equity"])],
                      ["", "負債＋權益", money(bs["total_liabilities"] + bs["total_equity"])]],
                   headers=["", "負債與權益", "金額"]))
    print("✅ 資產 = 負債 + 權益" if bs["balanced"] else "❌ 不平衡！")


def show_income_statement(conn):
    today = date.today()
    s = ask_date("起日", today.replace(day=1))
    e = ask_date("迄日", today)
    st = reports.income_statement(conn, s, e)
    print(f"\n損益表　{s} ～ {e}")
    print(tabulate([[r["name"], money(r["balance"])] for r in st["income"]]
                   + [["收入合計", money(st["total_income"])]], headers=["收入", "金額"]))
    print()
    print(tabulate([[r["name"], money(r["balance"])] for r in st["expense"]]
                   + [["支出合計", money(st["total_expense"])]], headers=["支出", "金額"]))
    print(f"\n本期淨額：{money(st['net'])}")


def show_health(conn):
    print()
    for m in reports.health_check(conn):
        print(f"{m['light']} {m['name']}：{m['display']}")
        print(f"     {m['meaning']}")


# ---------------------------------------------------------------------
# 預算
# ---------------------------------------------------------------------
STATUS_ICON = {"over": "🔴", "warn": "🟡", "ok": "🟢", "none": "⚪"}


def bar(pct, width=12) -> str:
    pct = max(0.0, float(pct or 0))
    filled = min(width, round(pct / 100 * width))
    return "█" * filled + "░" * (width - filled) + ("▶" if pct > 100 else " ")


def show_budget(conn):
    raw = ask("月份（YYYY-MM，空白=本月）")
    month = date.fromisoformat(raw + "-01") if raw else date.today()
    st = budget.budget_status(conn, month)
    print(f"\n{st['month']:%Y 年 %m 月} 預算執行　時間進度 {st['time_pct']:.0f}%（第 {st['day']}/{st['days']} 天）")
    print(tabulate(
        [[STATUS_ICON[r["status"]], r["name"], "必要" if r["priority"] == "essential" else "彈性",
          money(r["budget"]), money(r["actual"]), money(r["remaining"]),
          f"{bar(r['used_pct'])} {r['used_pct'] or 0:.0f}%"] for r in st["rows"]],
        headers=["", "科目", "類型", "預算", "實際", "差額", "使用率"]))
    bp = st["by_priority"]
    print(f"\n必要支出：{money(bp['essential']['actual'])} / {money(bp['essential']['budget'])}　"
          f"彈性支出：{money(bp['flexible']['actual'])} / {money(bp['flexible']['budget'])}")
    print(f"合計：已用 {st['used_pct'] or 0:.1f}%，剩 {money(st['remaining'])}，"
          f"本月剩下的日子每天可花約 {money(st['per_day_left'])}")
    print("🟢 正常　🟡 花得比時間快　🔴 超支")


def edit_budget(conn):
    code = ask("費用科目代碼（例 5101）")
    mode = ask("1) 改每月預設  2) 只改某個月", "1")
    amt = ask_amount("預算金額")
    if mode == "1":
        pri = ask("類型 1) 必要 2) 彈性（Enter 不變）")
        budget.set_default(conn, code, amt, {"1": "essential", "2": "flexible"}.get(pri))
    else:
        m = ask("月份（YYYY-MM）")
        budget.set_override(conn, code, date.fromisoformat(m + "-01"), amt)
    print("✅ 已更新預算")


# ---------------------------------------------------------------------
# 投資
# ---------------------------------------------------------------------

def show_holdings(conn):
    vals = market.holding_values(conn)
    if not vals:
        print("還沒有持股。先用「新增持股」，再用「買進」記錄。")
        return
    print(tabulate([[v["symbol"], v["name"], f"{v['shares']:,.0f}", money(v["cost"]),
                     f"{v['close']:,.2f} {v['currency']}" if v["close"] else "—",
                     str(v["price_date"] or "—"),
                     money(v["market_value"]) if v["market_value"] is not None else "—",
                     f"{v['unrealized']:+,.0f}" if v["unrealized"] is not None else "—"]
                    for v in vals],
                   headers=["代號", "名稱", "股數", "成本", "收盤", "日期", "市值(台幣)", "未實現"]))


def add_holding(conn):
    sym = ask("代號（台股如 0050、2330；美股如 VOO）")
    name = ask("名稱")
    mkt = ask("市場 TW=上市 TWO=上櫃 US=美股", "TW").upper()
    acc = ask("科目 1201=股票 1202=ETF/基金", "1202")
    market.upsert_holding(conn, sym, name, mkt, acc)
    print("✅ 已新增持股（股數 0），接著用「買進」記錄交易")


def buy_stock(conn):
    sym = ask("代號").upper()
    shares = ask_amount("股數")
    total = ask_amount("成交金額（台幣，不含手續費；美股請換算台幣）")
    fee = Decimal(ask("手續費（台幣）", "0") or "0")
    pay = ask("付款帳戶代碼", "1102")
    d = ask_date("交易日", date.today())
    eid = market.buy(conn, sym, shares, total, pay, fee, d)
    print(f"✅ 已記錄分錄 #{eid}，持股已更新")


def sell_stock(conn):
    sym = ask("代號").upper()
    shares = ask_amount("股數")
    proceeds = ask_amount("成交金額（台幣）")
    fee = Decimal(ask("手續費＋證交稅（台幣）", "0") or "0")
    recv = ask("收款帳戶代碼", "1102")
    d = ask_date("交易日", date.today())
    r = market.sell(conn, sym, shares, proceeds, recv, fee, d)
    print(f"✅ 已記錄分錄 #{r['entry_id']}：沖銷成本 {money(r['cost_out'])}，處分損益 {r['gain']:+,.0f}")


def update_prices(conn):
    market.update_prices(conn)
    r = market.revalue(conn)
    print(f"市值 {money(r['market_value'])}，成本 {money(r['cost'])}，未實現 {r['target']:+,.0f}"
          + (f"，已記評價調整分錄 #{r['entry_id']}" if r["entry_id"] else "，無需調整"))


# ---------------------------------------------------------------------
# 晨報
# ---------------------------------------------------------------------

def import_brief(conn):
    path = ask("晨報 .eml／.html 檔案路徑（可直接把檔案拖進終端機）").strip("'\" ")
    parsed = brief.parse_brief(brief.load_html(Path(path).expanduser()))
    notes = brief.personal_notes(conn, parsed)
    brief.save_brief(conn, parsed, notes)
    print(f"✅ 已匯入 {parsed['title']}（{len(notes)} 則與我相關）")


def show_brief(conn):
    b = brief.latest_brief(conn)
    if not b:
        print("還沒有匯入晨報")
        return
    print(f"\n{b['title']}\n\n⭐ 今日三大重點")
    for i, h in enumerate(b["highlights"], 1):
        print(f"  {i}. {h}")
    print("\n🙋 與我相關")
    for n in b["personal"] or [{"tag": "—", "text": "沒有直接相關的項目"}]:
        print(f"  [{n['tag']}] {n['text']}")
    if b["indices"]:
        print("\n📈 美股收盤")
        print(tabulate([[x["name"], x["close"], x["change"], x["pct"]] for x in b["indices"]]))
    if b["calendar"]:
        print("\n📅 本週財金日曆")
        print(tabulate([[c["when"], c["region"], c["event"], c["consensus"]] for c in b["calendar"]],
                       headers=["時間", "地區", "事件", "預期"]))


# ---------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------

def tvm_calculator(conn):
    print("1) 每期付款 PMT（貸款月付／存錢月存）  2) 現值 PV  3) 終值 FV  4) 房貸攤還比較")
    k = ask("選擇", "1")
    rate = float(ask("年利率（%）", "2.2")) / 100
    years = float(ask("年數", "30"))
    n = round(years * 12)
    r = rate / 12
    if k == "1":
        p = float(ask("借款金額（存錢目標請填 0）", "10000000"))
        f = float(ask("目標金額／到期尾款（沒有填 0）", "0"))
        print(f"\n每月需付／存：{finance.pmt(r, n, p, f):,.0f} 元（共 {n} 期）")
        if p:
            total = finance.pmt(r, n, p, f) * n
            print(f"總付款 {total:,.0f}，總利息 {total - p - f:,.0f}")
    elif k == "2":
        m = float(ask("每月金額", "20000"))
        f = float(ask("期末一次金額（沒有填 0）", "0"))
        print(f"\n現值：{finance.pv(r, n, m, f):,.0f} 元")
        print("（例：退休後每月要領這麼多、領這些年，退休當天需要準備的金額）")
    elif k == "3":
        p0 = float(ask("目前本金", "0"))
        m = float(ask("每月投入", "5000"))
        print(f"\n終值：{finance.fv(r, n, m, p0):,.0f} 元（投入本金 {p0 + m * n:,.0f}）")
    else:
        p = float(ask("貸款金額", "10000000"))
        g = int(ask("寬限期（年）", "0"))
        rows = []
        for method, label in (("annuity", "本息平均攤還"), ("principal", "本金平均攤還")):
            s = finance.loan_summary(p, rate, int(years), method, g)
            rows.append([label, money(s["first_payment"]), money(s["payment_after_grace"]),
                         money(s["last_payment"]), money(s["total_interest"])])
        print(tabulate(rows, headers=["方式", "首期月付", "寬限期後月付", "末期月付", "總利息"]))


def retirement_plan(conn):
    bs = reports.balance_sheet(conn)
    liquid_invest = sum((r["balance"] for r in bs["assets"] if r["code"][:2] in ("11", "12")), Decimal(0))
    last90 = reports.income_statement(conn, date.today() - timedelta(days=89), date.today())
    avg_save = max((last90["total_income"] - last90["total_expense"]) / 3, Decimal(0))
    print("（Enter 使用預設值；目前資產與每月投入預設取自你的帳）")
    p = retirement.Plan(
        age=int(ask("目前年齡", "22")),
        retire_age=int(ask("預計退休年齡", "65")),
        end_age=int(ask("規劃到幾歲", "90")),
        assets=float(ask("目前可投資資產", f"{liquid_invest:.0f}")),
        monthly_saving=float(ask("退休前每月投入（每月收入 − 每月預期支出）", f"{max(avg_save, 5000):.0f}")),
        saving_growth=float(ask("每月投入每年成長（%）", "2")) / 100,
        retire_monthly_income=float(ask("退休後每月應有收入（今日幣值）", "40000")),
        pension_monthly=float(ask("退休後其他每月收入：勞保＋勞退（今日幣值）", "15000")),
        inflation=float(ask("通膨（%）", "2")) / 100,
    )
    s = float(ask("資產配置：股票 %", "60"))
    b = float(ask("　　　　　債券 %", "30"))
    p.weights = {"stock": s / 100, "bond": b / 100, "cash": max(0, 100 - s - b) / 100}

    rr = retirement.required_return(p)
    mc = retirement.monte_carlo(p)
    exp = mc["expectation"]
    print("\n── 反推 ──")
    print(f"退休後每月缺口：今日 {p.monthly_gap_today:,.0f} 元 → 退休當年約 {rr['monthly_gap_at_retire']:,.0f} 元")
    print(f"退休時需要準備：{rr['nest_egg']:,.0f} 元（約今日幣值 {rr['nest_egg_today']:,.0f}）")
    if rr["required_return"] is None:
        print(rr["note"])
    else:
        print(f"需要的年化報酬率：{rr['required_return']:.2%}（扣除通膨約 {rr['real_required_return']:.2%}）")
    print(f"你的配置預期：平均 {exp['mean']:.2%}、波動 {exp['vol']:.2%}、長期複利約 {exp['geometric']:.2%}")
    print("\n── 蒙地卡羅（5,000 次）──")
    print(f"成功率（資產撐到 {p.end_age} 歲）：{mc['success_rate']:.0%}")
    a = mc["at_retire_real"]
    print(f"退休時資產（今日幣值）：悲觀 P10 {a[10]:,.0f}／中位數 {a[50]:,.0f}／樂觀 P90 {a[90]:,.0f}")
    if mc["median_depletion_age"]:
        print(f"失敗的情境中，資產中位數在 {mc['median_depletion_age']:.0f} 歲用完")
    if mc["saving_for_target"] is not None:
        print(f"要達到 {mc['target_success']:.0%} 成功率，每月需投入約 {mc['saving_for_target']:,.0f} 元")
    print("\n※ 報酬率假設：股票 7%/16%、債券 3%/6%、現金 1.5%/0.5%（平均/波動），僅為試算，不構成投資建議。")


# ---------------------------------------------------------------------
# 帳戶與對帳
# ---------------------------------------------------------------------
KIND_ZH = {"bank": "銀行帳戶", "epay": "電子支付", "cash": "現金/零錢包", "credit": "信用卡", "loan": "貸款",
           "expense": "費用類別", "income": "收入類別"}


def show_accounts_overview(conn):
    rows = conn.execute("select * from account_overview() where is_active or balance <> 0").fetchall()
    print(tabulate([[r["code"], r["name"], money(r["balance"]),
                     str(r["last_recon"] or "尚未對帳"), f"{r['last_diff']:+,.0f}" if r["last_diff"] is not None else ""]
                    for r in rows], headers=["代碼", "帳戶", "帳上餘額", "上次對帳", "上次差額"]))


def add_account_menu(conn):
    print("類型：" + "、".join(f"{k}={v}" for k, v in KIND_ZH.items()))
    kind = ask("類型英文", "bank")
    name = ask("名稱")
    opening = Decimal(ask("目前餘額（信用卡、貸款填欠款；類別填 0）", "0") or "0")
    code = conn.execute("select add_account(%s, %s, %s) as c", (kind, name, opening)).fetchone()["c"]
    print(f"✅ 已新增 {code} {name}")


def reconcile_menu(conn):
    show_accounts_overview(conn)
    code = ask("\n要對帳的帳戶代碼")
    actual = Decimal(ask("銀行 App 顯示的實際餘額（信用卡、貸款填欠款）"))
    d = ask_date("對帳日期", date.today())
    r = conn.execute("select reconcile_account(%s, %s, %s) as r", (code, actual, d)).fetchone()["r"]
    diff = Decimal(str(r["diff"]))
    print("✅ 和帳上一致" if diff == 0 else f"✅ 差額 {diff:+,.0f}，已記對帳調整分錄 #{r['entry_id']}")


MENU = [
    ("科目", None),
    ("1", "查看科目表", show_accounts),
    ("2", "新增科目", add_account),
    ("3", "修改／停用／刪除科目", edit_account),
    ("記帳", None),
    ("4", "快速記一筆（支出／收入／轉帳）", quick_entry),
    ("5", "多行分錄（期初開帳等）", journal_entry),
    ("6", "查詢分錄", show_entries),
    ("7", "修改摘要／沖銷分錄", edit_entry),
    ("報表", None),
    ("8", "試算表", show_trial_balance),
    ("9", "資產負債表", show_balance_sheet),
    ("10", "損益表", show_income_statement),
    ("11", "財務健康檢查", show_health),
    ("預算", None),
    ("12", "預算 vs 實際", show_budget),
    ("13", "設定預算", edit_budget),
    ("投資", None),
    ("14", "持股與市值", show_holdings),
    ("15", "新增持股", add_holding),
    ("16", "買進", buy_stock),
    ("17", "賣出", sell_stock),
    ("18", "更新收盤價並評價", update_prices),
    ("晨報", None),
    ("19", "匯入晨報", import_brief),
    ("20", "看最新晨報", show_brief),
    ("工具", None),
    ("21", "年金／貸款計算機（PMT、PV）", tvm_calculator),
    ("22", "退休設算＋蒙地卡羅", retirement_plan),
    ("帳戶", None),
    ("23", "帳戶餘額與對帳狀況", show_accounts_overview),
    ("24", "新增帳戶／類別", add_account_menu),
    ("25", "對帳", reconcile_menu),
]


def main():
    actions = {m[0]: m[2] for m in MENU if len(m) == 3}
    while True:
        print("\n" + "=" * 36)
        for m in MENU:
            print(f"── {m[0]} ──" if m[1] is None else f"  {m[0]:>2}) {m[1]}")
        print("   0) 離開")
        choice = input("請選擇：").strip()
        if choice == "0":
            break
        fn = actions.get(choice)
        if not fn:
            continue
        try:
            with get_conn() as conn:  # 正常結束自動 commit，出錯自動 rollback
                fn(conn)
        except NotImplementedError:
            print("⬜ 這個功能用到的 crud 函式還沒寫完，先跑 python check_crud.py 看看。")
        except (ValueError, KeyboardInterrupt) as e:
            print(f"⚠️ {e}" if str(e) else "已取消")
        except Exception as e:  # noqa: BLE001
            print(f"❌ {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
