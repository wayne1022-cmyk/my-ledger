"""晨報匯入：把「全球金融市場晨報」的重點放進記帳本，並產生「與我相關」

用法：
    python brief_import.py --from-repo    # 匯入 briefs/ 資料夾裡還沒匯入的 JSON（GitHub Actions 自動執行）
    python brief_import.py 晨報.json       # 晨報排程任務存到 GitHub 的檔案
    python brief_import.py 晨報.eml       # Gmail → 開啟晨報 → ⋮ → 下載郵件
    python brief_import.py 晨報.html

擷取內容：
  - 今日三大重點
  - 財金日曆「本週預告」
  - 美股四大指數收盤
並依你的帳（持股、負債、預算、外幣）用 PERSONAL_RULES 產生「與我相關」的提醒。
"""
from __future__ import annotations

import email
import html as htmllib
import re
from datetime import date
from email import policy
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb


# ---------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------

def load_html(path: str | Path) -> str:
    p = Path(path)
    raw = p.read_bytes()
    if p.suffix.lower() == ".eml" or raw[:200].lower().find(b"mime-version") >= 0:
        msg = email.message_from_bytes(raw, policy=policy.default)
        part = msg.get_body(preferencelist=("html",))
        if part is None:
            raise ValueError("這封郵件沒有 HTML 內容")
        return part.get_content()
    return raw.decode("utf-8", errors="replace")


def _text(fragment: str) -> str:
    t = re.sub(r"<[^>]+>", "", fragment)
    return re.sub(r"\s+", " ", htmllib.unescape(t)).strip()


def _tables(h: str) -> list[list[list[str]]]:
    out = []
    for t in re.findall(r"<table.*?</table>", h, re.S | re.I):
        rows = []
        for r in re.findall(r"<tr.*?</tr>", t, re.S | re.I):
            cells = [_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S | re.I)]
            if cells:
                rows.append(cells)
        out.append(rows)
    return out


def parse_brief(h: str) -> dict:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S | re.I)
    title = _text(m.group(1)) if m else "全球金融市場晨報"
    dm = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", title)
    brief_date = date(int(dm.group(1)), int(dm.group(2)), int(dm.group(3))) if dm else date.today()

    highlights = []
    k = h.find("今日三大重點")
    if k >= 0:
        ul = re.search(r"<ul.*?</ul>", h[k:], re.S | re.I)
        if ul:
            highlights = [_text(li) for li in re.findall(r"<li[^>]*>(.*?)</li>", ul.group(0), re.S | re.I)]

    calendar, indices = [], []
    for rows in _tables(h):
        head = rows[0] if rows else []
        if "市場預期" in head and not calendar:
            for r in rows[1:]:
                if len(r) >= 3:
                    calendar.append({"when": r[0], "region": r[1], "event": r[2],
                                     "prev": r[3] if len(r) > 3 else "—",
                                     "consensus": r[4] if len(r) > 4 else "—"})
        elif head[:1] == ["指數"] and "漲跌幅" in head and not indices:
            for r in rows[1:]:
                if len(r) >= 4:
                    indices.append({"name": r[0], "close": r[1], "change": r[2], "pct": r[3]})

    if not highlights:
        raise ValueError("找不到「今日三大重點」，這可能不是晨報的 HTML")
    return {"brief_date": brief_date, "title": title, "highlights": highlights,
            "calendar": calendar, "indices": indices, "full_text": _text(h)}


def parse_json(path: str | Path) -> dict:
    """讀取晨報排程任務存到 GitHub 的 briefs/YYYY-MM-DD.json（格式見 briefs/README.md）。"""
    import json
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("version") != 1 or not d.get("highlights"):
        raise ValueError(f"{path} 不是晨報 JSON（缺少 version 或 highlights）")
    brief_date = date.fromisoformat(d["date"])
    sections = []
    for sec in d.get("sections") or []:
        items = [{"title": str(i.get("title", "")).strip(), "summary": str(i.get("summary", "")).strip(),
                  "url": str(i.get("url", "")).strip()} for i in sec.get("items") or [] if i.get("title")]
        if items:
            sections.append({"region": str(sec.get("region", "")).strip(), "items": items})
    calendar = [{"when": str(c.get("when", "")), "region": str(c.get("region", "")), "event": str(c.get("event", "")),
                 "prev": str(c.get("prev", "—") or "—"), "consensus": str(c.get("consensus", "—") or "—")}
                for c in d.get("calendar") or []]
    indices = [{"name": str(x.get("name", "")), "close": str(x.get("close", "—")), "change": str(x.get("change", "—")),
                "pct": str(x.get("pct", "—"))} for x in d.get("indices") or []]
    text = " ".join([d.get("title", ""), *d["highlights"]]
                    + [i["title"] + " " + i["summary"] for sec in sections for i in sec["items"]]
                    + [c["event"] for c in calendar])
    return {"brief_date": brief_date, "title": d.get("title") or f"全球金融市場晨報｜{brief_date:%Y/%m/%d}",
            "highlights": [str(h) for h in d["highlights"]][:5], "calendar": calendar, "indices": indices,
            "sections": sections, "full_text": text}


# ---------------------------------------------------------------------
# 與我相關
# ---------------------------------------------------------------------
# 每條規則：關鍵字（任一出現在晨報裡）＋ 條件（看你的帳）＋ 提醒文字。
# 文字裡的 {變數} 由 _context() 提供。可以自行增修。

PERSONAL_RULES = [
    {
        "tag": "利率",
        "keywords": ["升息", "降息", "利率決策", "央行", "Fed", "FOMC"],
        "when": lambda c: c["loans"] > 0,
        "text": "晨報提到央行利率動向。你有負債 {loans:,.0f} 元：若是機動利率（如部分學貸、信貸），升息會增加利息支出，可確認自己的計息方式。",
    },
    {
        "tag": "利率",
        "keywords": ["升息", "降息", "利率決策", "央行"],
        "when": lambda c: c["cash"] > 0,
        "text": "利率變動時，數位帳戶的優惠利率常跟著調整。你的存款約 {cash:,.0f} 元，可以比較各家活存利率。",
    },
    {
        "tag": "台股",
        "keywords": ["台股", "台積", "半導體", "費半", "SOX", "記憶體", "南亞科", "輝達"],
        "when": lambda c: c["tw_value"] > 0,
        "text": "晨報提到半導體／台股相關消息。你的台股部位市值約 {tw_value:,.0f} 元（占投資 {tw_share:.0%}）。",
    },
    {
        "tag": "美股",
        "keywords": ["S&P", "Nasdaq", "道瓊", "美股"],
        "when": lambda c: c["us_value"] > 0,
        "text": "你的美股部位市值約 {us_value:,.0f} 元，會直接受美股走勢與美元匯率影響。",
    },
    {
        "tag": "匯率",
        "keywords": ["美元", "日圓", "匯率", "USD"],
        "when": lambda c: c["us_value"] > 0,
        "text": "美元計價資產會受匯率影響：新台幣升值 1%，你的美股部位約少 {us_fx_1pct:,.0f} 元。",
    },
    {
        "tag": "物價",
        "keywords": ["油價", "布蘭特", "WTI", "CPI", "PCE", "通膨"],
        "when": lambda c: c["transport_budget"] > 0,
        "text": "油價與通膨消息可能影響交通、餐飲等生活成本。本月交通預算已用 {transport_pct:.0f}%、餐飲 {food_pct:.0f}%。",
    },
    {
        "tag": "提醒",
        "keywords": ["四巫日", "波動", "VIX", "大漲", "重挫", "大跌"],
        "when": lambda c: c["invest_share"] > 0 and c["emergency_months"] < 3,
        "text": "市場波動較大時，先確認緊急預備金：目前約 {emergency_months:.1f} 個月必要支出，低於 3 個月時不建議加碼投資。",
    },
]


def _context(conn) -> dict:
    from app import budget as bud  # 避免循環匯入

    def bal(prefix, debit_normal=True):
        r = conn.execute(
            """select coalesce(sum(l.debit - l.credit), 0) as b
                 from entry_lines l join accounts a on a.id = l.account_id
                where a.code like %s""", (prefix + "%",)).fetchone()["b"]
        return float(r if debit_normal else -r)

    vals = conn.execute("select market, coalesce(market_value, cost) as v from v_holding_values").fetchall()
    tw = sum(float(v["v"]) for v in vals if v["market"] in ("TW", "TWO"))
    us = sum(float(v["v"]) for v in vals if v["market"] == "US")
    cash = bal("11")
    invest = tw + us
    total_assets = cash + bal("12") + bal("13")
    st = bud.budget_status(conn)
    pct = {r["code"]: float(r["used_pct"] or 0) for r in st["rows"]}
    budgets = {r["code"]: float(r["budget"]) for r in st["rows"]}
    essential = float(bud.essential_monthly_budget(conn)) or 1
    return {
        "loans": bal("2", debit_normal=False), "cash": cash,
        "tw_value": tw, "us_value": us, "us_fx_1pct": us * 0.01,
        "tw_share": tw / invest if invest else 0,
        "invest_share": invest / total_assets if total_assets else 0,
        "transport_budget": budgets.get("5102", 0), "transport_pct": pct.get("5102", 0),
        "food_pct": pct.get("5101", 0),
        "emergency_months": cash / essential,
    }


def personal_notes(conn, parsed: dict) -> list[dict]:
    text = parsed["full_text"]
    ctx = _context(conn)
    notes, seen = [], set()
    for rule in PERSONAL_RULES:
        if not any(k in text for k in rule["keywords"]):
            continue
        try:
            if not rule["when"](ctx):
                continue
            msg = rule["text"].format(**ctx)
        except Exception:  # noqa: BLE001
            continue
        if msg not in seen:
            seen.add(msg)
            notes.append({"tag": rule["tag"], "text": msg})
    return notes


def _has_sections(conn) -> bool:
    return conn.execute(
        "select 1 from information_schema.columns where table_name = 'market_briefs' and column_name = 'sections'"
    ).fetchone() is not None


def save_brief(conn: psycopg.Connection, parsed: dict, notes: list[dict]) -> None:
    cols = ["brief_date", "title", "highlights", "calendar", "indices", "personal"]
    vals = [parsed["brief_date"], parsed["title"], Jsonb(parsed["highlights"]),
            Jsonb(parsed["calendar"]), Jsonb(parsed["indices"]), Jsonb(notes)]
    if _has_sections(conn):          # 07_brief_sections.sql 執行後才有這個欄位
        cols.append("sections")
        vals.append(Jsonb(parsed.get("sections", [])))
    sets = ", ".join(f"{c} = excluded.{c}" for c in cols[1:])
    conn.execute(
        f"""insert into market_briefs ({", ".join(cols)}) values ({", ".join(["%s"] * len(cols))})
            on conflict (brief_date) do update set {sets}, created_at = now()""",
        vals,
    )


def imported_dates(conn) -> set:
    return {r["brief_date"] for r in conn.execute("select brief_date from market_briefs").fetchall()}


def latest_brief(conn) -> dict | None:
    return conn.execute("select * from market_briefs order by brief_date desc limit 1").fetchone()
