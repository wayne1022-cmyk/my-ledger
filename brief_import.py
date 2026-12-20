"""匯入每日金融市場晨報

    python brief_import.py 晨報.eml        # Gmail 開啟晨報 → 右上 ⋮ → 下載郵件
    python brief_import.py 晨報.html
    python brief_import.py ~/Downloads/    # 匯入資料夾裡最新的一封晨報 .eml
"""
from __future__ import annotations

import sys
from pathlib import Path

from app import brief
from app.db import get_conn


def pick(path: Path) -> Path:
    if path.is_dir():
        files = sorted(list(path.glob("*.eml")) + list(path.glob("*晨報*.html")),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for f in files:
            try:
                brief.parse_brief(brief.load_html(f))
                return f
            except Exception:  # noqa: BLE001
                continue
        raise SystemExit(f"在 {path} 找不到晨報 .eml")
    return path


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    f = pick(Path(sys.argv[1]).expanduser())
    parsed = brief.parse_brief(brief.load_html(f))
    with get_conn() as conn:
        notes = brief.personal_notes(conn, parsed)
        brief.save_brief(conn, parsed, notes)

    print(f"✅ 已匯入：{parsed['title']}")
    print("\n⭐ 今日三大重點")
    for i, h in enumerate(parsed["highlights"], 1):
        print(f"  {i}. {h}")
    print(f"\n📅 本週日曆 {len(parsed['calendar'])} 項，📈 指數 {len(parsed['indices'])} 檔")
    print("\n🙋 與我相關")
    for n in notes or [{"tag": "—", "text": "今天的重點和你的帳沒有直接關聯。"}]:
        print(f"  [{n['tag']}] {n['text']}")


if __name__ == "__main__":
    main()
