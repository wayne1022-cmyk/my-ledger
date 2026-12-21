-- =====================================================================
-- 07_brief_sections.sql  晨報加上「各地區新聞」欄位（標題、摘要、連結）
-- 前提：05 已執行。可重複執行。
-- =====================================================================
alter table market_briefs add column if not exists sections jsonb not null default '[]';
-- sections 格式：[{"region": "美國", "items": [{"title", "summary", "url"}]}]
notify pgrst, 'reload schema';
