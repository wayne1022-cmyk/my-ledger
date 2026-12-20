"""持股、每日收盤價、市價評價

資料來源（都不需要金鑰）：
  台股上市：證交所 OpenAPI  STOCK_DAY_ALL（每日收盤後更新）
  台股上櫃：櫃買中心 OpenAPI tpex_mainboard_daily_close_quotes
  美股與匯率：Yahoo Finance chart API（非官方，偶爾會擋；失敗時改用 Stooq／台銀牌告）

評價方式（類似企業的「透過其他綜合損益按公允價值衡量」）：
  帳上 1201/1202 記「成本」，另以 1209 金融資產評價調整 記「市價 − 成本」，
  對應 3201 未實現評價損益（權益）。每次更新股價就把 1209 調整到最新差額。
"""
from __future__ import annotations

import csv
import io
import json
import urllib.request
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

import psycopg

from app import crud

UA = {"User-Agent": "Mozilla/5.0 (ledger personal app)"}
TWSE_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=5d&interval=1d"
STOOQ_URL = "https://stooq.com/q/l/?s={sym}.us&f=sd2t2ohlcv&h&e=csv"
BOT_URL = "https://rate.bot.com.tw/xrt/flcsv/0/day"

ADJ_ACCOUNT, OCI_ACCOUNT = "1209", "3201"
GAIN_ACCOUNT, FEE_ACCOUNT = "4105", "5110"
CENT = Decimal("0.01")


def _get(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig")


def _roc_to_date(s: str) -> date:
    """民國日期 '1151218' → date(2026, 12, 18)"""
    s = s.strip().replace("/", "")
    return date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:]))


def _num(x) -> Decimal | None:
    try:
        v = Decimal(str(x).replace(",", "").strip())
        return v if v > 0 else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------
# 抓價
# ---------------------------------------------------------------------

def parse_twse(text: str) -> dict[str, tuple[date, Decimal]]:
    out = {}
    for row in json.loads(text):
        close = _num(row.get("ClosingPrice"))
        if close and row.get("Code") and row.get("Date"):
            out[row["Code"].strip()] = (_roc_to_date(row["Date"]), close)
    return out


def parse_tpex(text: str) -> dict[str, tuple[date, Decimal]]:
    out = {}
    for row in json.loads(text):
        code = (row.get("SecuritiesCompanyCode") or row.get("Code") or "").strip()
        close = _num(row.get("Close") or row.get("ClosingPrice"))
        d = row.get("Date")
        if code and close and d:
            out[code] = (_roc_to_date(d), close)
    return out


def parse_yahoo(text: str) -> tuple[date, Decimal, str]:
    res = json.loads(text)["chart"]["result"][0]
    closes = res["indicators"]["quote"][0]["close"]
    stamps = res["timestamp"]
    for ts, c in zip(reversed(stamps), reversed(closes)):
        if c is not None:
            tz = res["meta"].get("gmtoffset", 0)
            d = datetime.fromtimestamp(ts + tz, tz=timezone.utc).date()
            return d, Decimal(str(round(c, 4))), res["meta"].get("currency", "USD")
    raise ValueError("Yahoo 沒有收盤價")


def parse_stooq(text: str) -> tuple[date, Decimal]:
    rows = list(csv.DictReader(io.StringIO(text)))
    r = rows[0]
    if r.get("Close") in (None, "", "N/D"):
        raise ValueError("Stooq 沒有資料")
    return date.fromisoformat(r["Date"]), Decimal(r["Close"])


def parse_bot_usd(text: str) -> Decimal:
    """台銀牌告 CSV：取美元「即期」買入與賣出的中價。"""
    for row in csv.reader(io.StringIO(text)):
        if row and row[0].strip() == "USD":
            buy = _num(row[3])
            sell_idx = next(i for i, c in enumerate(row) if c.strip() == "本行賣出")
            sell = _num(row[sell_idx + 2])
            return ((buy + sell) / 2).quantize(Decimal("0.0001"))
    raise ValueError("台銀牌告找不到 USD")


def fetch_us(symbol: str) -> tuple[date, Decimal, str, str]:
    try:
        d, c, cur = parse_yahoo(_get(YAHOO_URL.format(sym=symbol)))
        return d, c, cur, "yahoo"
    except Exception:  # noqa: BLE001
        d, c = parse_stooq(_get(STOOQ_URL.format(sym=symbol.lower())))
        return d, c, "USD", "stooq"


def fetch_usd_twd() -> tuple[date, Decimal, str]:
    try:
        d, c, _ = parse_yahoo(_get(YAHOO_URL.format(sym="TWD=X")))
        return d, c, "yahoo"
    except Exception:  # noqa: BLE001
        return date.today(), parse_bot_usd(_get(BOT_URL)), "bot"


def update_prices(conn: psycopg.Connection, log=print) -> dict:
    """抓所有持股的最新收盤價，存進 prices；有美股就順便抓美元匯率。"""
    holds = conn.execute("select symbol, market from holdings where shares > 0").fetchall()
    markets = {h["market"] for h in holds}
    saved, failed = [], []

    tw, two = {}, {}
    if "TW" in markets:
        try:
            tw = parse_twse(_get(TWSE_URL))
        except Exception as e:  # noqa: BLE001
            log(f"⚠️ 證交所資料抓取失敗：{e}")
    if "TWO" in markets:
        try:
            two = parse_tpex(_get(TPEX_URL))
        except Exception as e:  # noqa: BLE001
            log(f"⚠️ 櫃買中心資料抓取失敗：{e}")

    for h in holds:
        sym, mkt = h["symbol"], h["market"]
        try:
            if mkt in ("TW", "TWO"):
                src = tw if mkt == "TW" else two
                if sym not in src:
                    raise ValueError("今日資料中找不到這個代號")
                d, close = src[sym]
                cur, source = "TWD", "twse" if mkt == "TW" else "tpex"
            else:
                d, close, cur, source = fetch_us(sym)
            conn.execute(
                """insert into prices (symbol, price_date, close, currency, source)
                   values (%s, %s, %s, %s, %s)
                   on conflict (symbol, price_date) do update
                      set close = excluded.close, source = excluded.source""",
                (sym, d, close, cur, source),
            )
            saved.append((sym, d, close, cur))
        except Exception as e:  # noqa: BLE001
            failed.append((sym, str(e)))
            log(f"⚠️ {sym} 抓價失敗：{e}")

    if "US" in markets:
        try:
            d, rate, source = fetch_usd_twd()
            conn.execute(
                """insert into fx_rates (currency, rate_date, twd_per_unit, source)
                   values ('USD', %s, %s, %s)
                   on conflict (currency, rate_date) do update set twd_per_unit = excluded.twd_per_unit""",
                (d, rate, source),
            )
            log(f"  USD/TWD {rate}（{d}，{source}）")
        except Exception as e:  # noqa: BLE001
            log(f"⚠️ 匯率抓取失敗：{e}（沿用上次匯率）")

    for sym, d, close, cur in saved:
        log(f"  {sym:<8} {d}  {close:>12,.2f} {cur}")
    return {"saved": saved, "failed": failed}


# ---------------------------------------------------------------------
# 評價
# ---------------------------------------------------------------------

def holding_values(conn) -> list[dict]:
    return conn.execute("select * from v_holding_values order by account_code, symbol").fetchall()


def _account_balance(conn, code: str) -> Decimal:
    row = conn.execute(
        """select coalesce(sum(l.debit - l.credit), 0) as b
             from entry_lines l join accounts a on a.id = l.account_id where a.code = %s""",
        (code,),
    ).fetchone()
    return row["b"]


def revalue(conn: psycopg.Connection, post: bool = True, log=print) -> dict:
    """把 1209 金融資產評價調整 調到「Σ(市值 − 成本)」，差額記一筆調整分錄。"""
    vals = holding_values(conn)
    missing = [v["symbol"] for v in vals if v["market_value"] is None]
    if missing:
        log(f"⚠️ 這些持股還沒有股價或匯率，先不納入評價：{', '.join(missing)}")
    priced = [v for v in vals if v["market_value"] is not None]
    target = sum((v["unrealized"] for v in priced), Decimal("0")).quantize(CENT, ROUND_HALF_UP)
    current = _account_balance(conn, ADJ_ACCOUNT)
    delta = target - current
    result = {"target": target, "current": current, "delta": delta, "entry_id": None,
              "market_value": sum((v["market_value"] for v in priced), Decimal("0")),
              "cost": sum((v["cost"] for v in priced), Decimal("0"))}
    if post and delta != 0:
        amt = abs(delta)
        lines = [
            {"account_code": ADJ_ACCOUNT, "debit": amt if delta > 0 else 0, "credit": 0 if delta > 0 else amt},
            {"account_code": OCI_ACCOUNT, "debit": 0 if delta > 0 else amt, "credit": amt if delta > 0 else 0},
        ]
        result["entry_id"] = crud.create_entry(conn, date.today(), f"持股市價評價 {date.today():%m/%d}", lines)
    return result


# ---------------------------------------------------------------------
# 買賣（同時更新持股與分錄）
# ---------------------------------------------------------------------

def upsert_holding(conn, symbol: str, name: str, market: str, account_code: str) -> None:
    if market not in ("TW", "TWO", "US"):
        raise ValueError("市場只能是 TW（上市）、TWO（上櫃）、US（美股）")
    if account_code not in ("1201", "1202"):
        raise ValueError("投資科目請用 1201 股票 或 1202 ETF/基金")
    conn.execute(
        """insert into holdings (symbol, name, market, account_code) values (%s, %s, %s, %s)
           on conflict (symbol) do update set name = excluded.name, market = excluded.market,
                                              account_code = excluded.account_code""",
        (symbol.upper(), name, market, account_code),
    )


def buy(conn, symbol: str, shares: Decimal, total_twd: Decimal, pay_account: str,
        fee_twd: Decimal = Decimal("0"), on: date | None = None) -> int:
    """買進：總成本（含手續費）記入投資科目。
    借 1201/1202（價金＋手續費）／貸 付款帳戶
    """
    h = conn.execute("select * from holdings where symbol = %s", (symbol.upper(),)).fetchone()
    if not h:
        raise ValueError(f"請先新增持股 {symbol}（upsert_holding）")
    cost = (total_twd + fee_twd).quantize(CENT, ROUND_HALF_UP)
    eid = crud.create_entry(conn, on or date.today(), f"買進 {h['name']} {shares} 股", [
        {"account_code": h["account_code"], "debit": cost, "credit": 0},
        {"account_code": pay_account, "debit": 0, "credit": cost},
    ])
    conn.execute(
        "update holdings set shares = shares + %s, cost = cost + %s, updated_at = now() where id = %s",
        (shares, cost, h["id"]),
    )
    return eid


def sell(conn, symbol: str, shares: Decimal, proceeds_twd: Decimal, receive_account: str,
         fee_tax_twd: Decimal = Decimal("0"), on: date | None = None) -> dict:
    """賣出：以平均成本沖銷，差額為投資處分損益。
    借 收款帳戶（實收）、借 5110 手續費/稅
      貸 1201/1202（平均成本 × 股數）、貸（或借）4105 投資處分損益
    """
    h = conn.execute("select * from holdings where symbol = %s", (symbol.upper(),)).fetchone()
    if not h or h["shares"] < shares:
        raise ValueError("持股不足")
    avg = h["cost"] / h["shares"]
    cost_out = (avg * shares).quantize(CENT, ROUND_HALF_UP)
    if shares == h["shares"]:
        cost_out = h["cost"]
    net = (proceeds_twd - fee_tax_twd).quantize(CENT, ROUND_HALF_UP)
    gain = (proceeds_twd - cost_out).quantize(CENT, ROUND_HALF_UP)   # 處分損益不含手續費（手續費另列費用）
    lines = [{"account_code": receive_account, "debit": net, "credit": 0}]
    if fee_tax_twd > 0:
        lines.append({"account_code": FEE_ACCOUNT, "debit": fee_tax_twd.quantize(CENT), "credit": 0})
    lines.append({"account_code": h["account_code"], "debit": 0, "credit": cost_out})
    if gain > 0:
        lines.append({"account_code": GAIN_ACCOUNT, "debit": 0, "credit": gain})
    elif gain < 0:
        lines.append({"account_code": GAIN_ACCOUNT, "debit": -gain, "credit": 0})
    eid = crud.create_entry(conn, on or date.today(), f"賣出 {h['name']} {shares} 股", lines)
    conn.execute(
        "update holdings set shares = shares - %s, cost = cost - %s, updated_at = now() where id = %s",
        (shares, cost_out, h["id"]),
    )
    return {"entry_id": eid, "cost_out": cost_out, "gain": gain}
