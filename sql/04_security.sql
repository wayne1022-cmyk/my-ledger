-- =====================================================================
-- 04_security.sql  （已寫好，直接執行）
-- 手機頁面的權限設定（Row Level Security, RLS）
-- =====================================================================
-- 為什麼需要？
--   手機網頁會放在公開網址上，網頁裡的 Supabase「公開金鑰」任何人都看得到。
--   開啟 RLS 後，沒有規則允許的操作一律被擋下。這裡只允許
--   「已登入的使用者」讀寫；再到 Supabase 後台關閉註冊，就只有你能登入。
--
--   你在 Mac 上用 Python 連線時，用的是資料庫密碼（postgres 身分），
--   不受 RLS 限制，所以增刪查改練習不會被擋。
-- =====================================================================

alter table accounts        enable row level security;
alter table journal_entries enable row level security;
alter table entry_lines     enable row level security;

-- 科目：登入後可以讀（手機下拉選單要用），不能從手機改
drop policy if exists "登入可讀科目" on accounts;
create policy "登入可讀科目" on accounts
    for select to authenticated using (true);

-- 分錄：登入後可以讀、新增；刪改請在電腦上用 Python 做（沖銷）
drop policy if exists "登入可讀分錄" on journal_entries;
create policy "登入可讀分錄" on journal_entries
    for select to authenticated using (true);

drop policy if exists "登入可新增分錄" on journal_entries;
create policy "登入可新增分錄" on journal_entries
    for insert to authenticated with check (true);

drop policy if exists "登入可讀明細" on entry_lines;
create policy "登入可讀明細" on entry_lines
    for select to authenticated using (true);

drop policy if exists "登入可新增明細" on entry_lines;
create policy "登入可新增明細" on entry_lines
    for insert to authenticated with check (true);

-- 沒登入的人（anon）不能呼叫記帳函式
revoke execute on function record_simple(date, text, numeric, text, text, text) from public, anon;
grant  execute on function record_simple(date, text, numeric, text, text, text) to authenticated;
