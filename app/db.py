"""資料庫連線（已寫好）

用法：
    from app.db import get_conn

    with get_conn() as conn:
        rows = conn.execute("select * from accounts").fetchall()

- 連線字串放在專案根目錄的 .env 檔，變數名稱 DATABASE_URL。
- row_factory=dict_row：查詢結果每一列都是 dict，可以用 row["name"] 取值。
- `with get_conn() as conn:` 區塊正常結束時會自動 commit，
  中途發生錯誤會自動 rollback（整個區塊的寫入都不算數）。
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def get_conn() -> psycopg.Connection:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "找不到 DATABASE_URL。請把 .env.example 複製成 .env，"
            "並填入 Supabase 的連線字串（見 README 步驟 3）。"
        )
    return psycopg.connect(url, row_factory=dict_row)
