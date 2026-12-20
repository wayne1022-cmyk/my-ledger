"""每日排程（Mac 手動執行，或由 GitHub Actions 自動執行）

    python daily.py              # 抓收盤價 → 市價評價 → 產生 widget 資料
    python daily.py --widget     # 只產生 widget 資料（每小時跑這個就好）
    python daily.py --prices     # 只抓股價與評價
"""
from __future__ import annotations

import sys

from app import market, widget_feed
from app.db import get_conn


def main(argv):
    do_prices = "--widget" not in argv
    do_widget = "--prices" not in argv

    if do_prices:
        print("📈 更新收盤價")
        with get_conn() as conn:
            market.update_prices(conn)
        with get_conn() as conn:
            r = market.revalue(conn)
            print(f"💰 持股市值 {r['market_value']:,.0f}／成本 {r['cost']:,.0f}／"
                  f"未實現 {r['target']:+,.0f}"
                  + (f"（已記調整分錄 #{r['entry_id']}，調整 {r['delta']:+,.0f}）" if r["entry_id"] else "（無需調整）"))

    if do_widget:
        with get_conn() as conn:
            d = widget_feed.write(conn)
        print(f"📱 widget-data.json：預算已用 {d['budget']['used_pct']:.0f}%，"
              f"今天記了 {d['log']['today_count']} 筆，連續 {d['log']['streak']} 天")


if __name__ == "__main__":
    main(sys.argv[1:])
