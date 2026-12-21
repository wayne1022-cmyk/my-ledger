"""匯入每日金融市場晨報

    python brief_import.py --from-repo     # 匯入 briefs/ 裡還沒匯入的晨報（GitHub Actions 每次都會跑）
    python brief_import.py briefs/2026-12-22.json
    python brief_import.py 晨報.eml          # 手動：Gmail 開啟晨報 → 右上 ⋮ → 下載郵件
    python brief_import.py ~/Downloads/      # 手動：匯入資料夾裡最新的一封晨報 .eml
"""
from __future__ import annotations

import sys
from pathlib import Path

from app import brief
from app.db import ROOT, get_conn


def parse_any(f: Path) -> dict:
    if f.suffix.lower() == ".json":
        return brief.parse_json(f)
    return brief.parse_brief(brief.load_html(f))


def pick(path: Path) -> Path:
    if path.is_dir():
        files = sorted(list(path.glob("*.eml")) + list(path.glob("*晨報*.html")),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for f in files:
            try:
                parse_any(f)
                return f
            except Exception:  # noqa: BLE001
                continue
        raise SystemExit(f"在 {path} 找不到晨報 .eml")
    return path


def import_one(conn, parsed: dict, quiet: bool = False) -> None:
    notes = brief.personal_notes(conn, parsed)
    brief.save_brief(conn, parsed, notes)
    if quiet:
        print(f"✅ 已匯入 {parsed['brief_date']}（{len(notes)} 則與我相關）")
        return
    print(f"✅ 已匯入：{parsed['title']}")
    print("\n⭐ 今日三大重點")
    for i, h in enumerate(parsed["highlights"], 1):
        print(f"  {i}. {h}")
    n_items = sum(len(s["items"]) for s in parsed.get("sections", []))
    print(f"\n📰 新聞 {n_items} 則，📅 日曆 {len(parsed['calendar'])} 項，📈 指數 {len(parsed['indices'])} 檔")
    print("\n🙋 與我相關")
    for n in notes or [{"tag": "—", "text": "今天的重點和你的帳沒有直接關聯。"}]:
        print(f"  [{n['tag']}] {n['text']}")


def from_repo() -> None:
    """匯入 briefs/*.json 中資料庫還沒有的日期（最近 14 份），今天的那份一律重新匯入。"""
    files = sorted((ROOT / "briefs").glob("????-??-??.json"))[-14:]
    if not files:
        print("briefs/ 裡還沒有晨報")
        return
    with get_conn() as conn:
        have = brief.imported_dates(conn)
        latest = files[-1]
        for f in files:
            try:
                parsed = brief.parse_json(f)
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ 略過 {f.name}：{e}")
                continue
            if parsed["brief_date"] in have and f != latest:
                continue
            import_one(conn, parsed, quiet=True)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    if sys.argv[1] == "--from-repo":
        from_repo()
        return
    f = pick(Path(sys.argv[1]).expanduser())
    parsed = parse_any(f)
    with get_conn() as conn:
        import_one(conn, parsed)


if __name__ == "__main__":
    main()
