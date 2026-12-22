# briefs/：每日晨報資料

這個資料夾由「每日全球金融市場晨報」排程任務每天自動寫入 `YYYY-MM-DD.json`，
推到 GitHub 後，Actions 會用 `python brief_import.py --from-repo` 匯入 Supabase，
並在 Supabase 裡依你的帳產生「與我相關」（那部分不會出現在這個公開資料夾）。

## 格式（version 1）

```json
{
  "version": 1,
  "date": "2026-12-22",
  "title": "全球金融市場晨報｜2026/12/22（週二）",
  "highlights": ["重點一", "重點二", "重點三"],
  "sections": [
    {"region": "美國", "items": [{"title": "標題", "summary": "一到兩句摘要", "url": "https://..."}]},
    {"region": "日本", "items": []},
    {"region": "亞洲其他", "items": []},
    {"region": "歐洲", "items": []}
  ],
  "calendar": [{"when": "12/23（二）21:30", "region": "美國", "event": "Q3 GDP 終值", "prev": "4.3%", "consensus": "4.3%"}],
  "indices": [{"name": "S&P 500", "close": "7,301.33", "change": "+104.71", "pct": "+1.46%"}]
}
```

- `calendar` 只有週日（財金日曆）或當週有重要事件時才有內容，其他日子可以是空陣列。
- 抓不到的數值寫 `"—"`。
