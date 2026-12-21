-- =====================================================================
-- 06_manage.sql  手機上管理類別／帳戶、修改預算、銀行對帳
-- 前提：01～05 已執行。可重複執行。
-- =====================================================================
-- 這些函式用 security definer（以資料表擁有者的權限執行），
-- 所以手機不需要直接修改資料表的權限；只開放給「已登入的使用者」呼叫。
-- =====================================================================


-- ---------------------------------------------------------------------
-- 0. 對帳紀錄
-- ---------------------------------------------------------------------
create table if not exists account_reconciliations (
    id           bigint generated always as identity primary key,
    account_id   bigint not null references accounts(id),
    recon_date   date   not null,
    book_balance numeric(14,2) not null,     -- 對帳前帳上餘額
    actual       numeric(14,2) not null,     -- 銀行 App 顯示的實際餘額
    diff         numeric(14,2) not null,     -- actual − book
    entry_id     bigint references journal_entries(id),
    created_at   timestamptz not null default now()
);
alter table account_reconciliations enable row level security;
drop policy if exists "登入可讀" on account_reconciliations;
create policy "登入可讀" on account_reconciliations for select to authenticated using (true);

-- 系統科目不能從手機停用或改名
create or replace function _is_core_account(p_code text) returns boolean
language sql immutable as $$
    select p_code in ('1209', '3101', '3201', '4105', '4199', '5110', '5199')
$$;


-- ---------------------------------------------------------------------
-- 1. 新增類別／帳戶（自動編碼，可帶期初餘額）
-- ---------------------------------------------------------------------
-- p_kind：
--   expense 費用類別    → 5111～5189
--   income  收入類別    → 4106～4189
--   bank    銀行帳戶    → 1110～1149
--   epay    電子支付    → 1150～1179（LINE Pay、街口、悠遊付…）
--   cash    現金／零錢包 → 1180～1189
--   credit  信用卡      → 2103～2149
--   loan    貸款        → 2202～2249
-- p_opening：帳戶目前的餘額（信用卡、貸款填目前欠款），會記一筆期初分錄，對方科目 3101 期初淨值
create or replace function add_account(p_kind text, p_name text, p_opening numeric default 0)
returns text
language plpgsql
security definer
set search_path = public
as $$
declare
    v_lo int; v_hi int; v_type text; v_code text; v_id bigint; v_entry bigint;
    v_name text := trim(p_name);
begin
    if coalesce(v_name, '') = '' then raise exception '名稱不能空白'; end if;
    select lo, hi, t into v_lo, v_hi, v_type from (values
        ('expense', 5111, 5189, 'expense'), ('income', 4106, 4189, 'income'),
        ('bank',    1110, 1149, 'asset'),   ('epay',   1150, 1179, 'asset'),
        ('cash',    1180, 1189, 'asset'),   ('credit', 2103, 2149, 'liability'),
        ('loan',    2202, 2249, 'liability')) k(kind, lo, hi, t)
     where kind = p_kind;
    if v_lo is null then raise exception '不支援的類型 %', p_kind; end if;

    if exists (select 1 from accounts where name = v_name and type = v_type and is_active) then
        raise exception '已經有名為「%」的項目', v_name;
    end if;

    -- 停用過的同名科目：直接重新啟用，保留舊帳
    select code into v_code from accounts where name = v_name and type = v_type and not is_active limit 1;
    if v_code is not null then
        update accounts set is_active = true where code = v_code;
    else
        select min(n)::text into v_code
          from generate_series(v_lo, v_hi) n
         where n::text not in (select code from accounts);
        if v_code is null then raise exception '這個類型的代碼已用完（%～%）', v_lo, v_hi; end if;
        insert into accounts (code, name, type) values (v_code, v_name, v_type);
    end if;

    if coalesce(p_opening, 0) <> 0 and v_type in ('asset', 'liability') then
        select id into v_id from accounts where code = v_code;
        insert into journal_entries (description) values ('期初餘額 ' || v_name) returning id into v_entry;
        insert into entry_lines (entry_id, account_id, debit, credit) values
            (v_entry, v_id,
             case when (v_type = 'asset') = (p_opening > 0) then abs(p_opening) else 0 end,
             case when (v_type = 'asset') = (p_opening > 0) then 0 else abs(p_opening) end),
            (v_entry, (select id from accounts where code = '3101'),
             case when (v_type = 'asset') = (p_opening > 0) then 0 else abs(p_opening) end,
             case when (v_type = 'asset') = (p_opening > 0) then abs(p_opening) else 0 end);
    end if;
    return v_code;
end;
$$;

create or replace function rename_account(p_code text, p_name text)
returns void language plpgsql security definer set search_path = public as $$
begin
    if _is_core_account(p_code) then raise exception '系統科目不能改名'; end if;
    if coalesce(trim(p_name), '') = '' then raise exception '名稱不能空白'; end if;
    update accounts set name = trim(p_name) where code = p_code;
    if not found then raise exception '找不到科目 %', p_code; end if;
end;
$$;

-- 停用（不刪除，保留過去的帳）；p_active = true 為重新啟用
create or replace function set_account_active(p_code text, p_active boolean)
returns void language plpgsql security definer set search_path = public as $$
begin
    if _is_core_account(p_code) then raise exception '系統科目不能停用'; end if;
    update accounts set is_active = p_active where code = p_code;
    if not found then raise exception '找不到科目 %', p_code; end if;
end;
$$;


-- ---------------------------------------------------------------------
-- 2. 修改預算
-- ---------------------------------------------------------------------
-- p_month 為 null：修改「每月預設」；有給日期：只改那個月
create or replace function set_budget(p_code text, p_amount numeric, p_priority text default null, p_month date default null)
returns void language plpgsql security definer set search_path = public as $$
declare v_id bigint;
begin
    select id into v_id from accounts where code = p_code and type = 'expense';
    if v_id is null then raise exception '% 不是費用科目', p_code; end if;
    if p_amount is null or p_amount < 0 then raise exception '預算不能是負數'; end if;
    if p_priority is not null and p_priority not in ('essential', 'flexible') then
        raise exception '類型只能是 essential 或 flexible';
    end if;

    if p_month is null then
        insert into budget_defaults (account_id, amount, priority)
        values (v_id, p_amount, coalesce(p_priority, 'flexible'))
        on conflict (account_id) do update
           set amount = excluded.amount,
               priority = coalesce(p_priority, budget_defaults.priority);
    else
        insert into budget_overrides (account_id, month, amount)
        values (v_id, date_trunc('month', p_month)::date, p_amount)
        on conflict (account_id, month) do update set amount = excluded.amount;
        if p_priority is not null then
            insert into budget_defaults (account_id, amount, priority) values (v_id, 0, p_priority)
            on conflict (account_id) do update set priority = excluded.priority;
        end if;
    end if;
end;
$$;

-- 取消某個月的特別預算（回到每月預設）
create or replace function clear_budget_override(p_code text, p_month date)
returns void language sql security definer set search_path = public as $$
    delete from budget_overrides
     where account_id = (select id from accounts where code = p_code)
       and month = date_trunc('month', p_month)::date;
$$;


-- ---------------------------------------------------------------------
-- 3. 對帳
-- ---------------------------------------------------------------------
-- 輸入實際餘額（信用卡、貸款輸入目前欠款），差額自動調整：
--   資產多了／負債少了：借或貸本帳戶，對方 4199 其他收入
--   資產少了／負債多了：借 5199 其他支出，對方本帳戶
create or replace function reconcile_account(p_code text, p_actual numeric, p_date date default current_date)
returns jsonb language plpgsql security definer set search_path = public as $$
declare
    v_acc accounts%rowtype; v_book numeric; v_diff numeric; v_entry bigint := null;
    v_gain boolean; v_other bigint;
begin
    select * into v_acc from accounts where code = p_code and type in ('asset', 'liability');
    if v_acc.id is null then raise exception '% 不是資產或負債帳戶', p_code; end if;
    if p_actual is null then raise exception '請輸入實際餘額'; end if;

    select coalesce(sum(case when v_acc.type = 'asset' then l.debit - l.credit else l.credit - l.debit end), 0)
      into v_book
      from entry_lines l join journal_entries e on e.id = l.entry_id
     where l.account_id = v_acc.id and e.entry_date <= p_date;

    v_diff := round(p_actual - v_book, 2);
    if v_diff <> 0 then
        v_gain := (v_acc.type = 'asset') = (v_diff > 0);     -- 對你有利的差額
        v_other := (select id from accounts where code = case when v_gain then '4199' else '5199' end);
        insert into journal_entries (entry_date, description)
        values (p_date, '對帳調整 ' || v_acc.name) returning id into v_entry;
        insert into entry_lines (entry_id, account_id, debit, credit) values
            (v_entry, v_acc.id,
             case when (v_acc.type = 'asset') = (v_diff > 0) then abs(v_diff) else 0 end,
             case when (v_acc.type = 'asset') = (v_diff > 0) then 0 else abs(v_diff) end),
            (v_entry, v_other,
             case when (v_acc.type = 'asset') = (v_diff > 0) then 0 else abs(v_diff) end,
             case when (v_acc.type = 'asset') = (v_diff > 0) then abs(v_diff) else 0 end);
    end if;

    insert into account_reconciliations (account_id, recon_date, book_balance, actual, diff, entry_id)
    values (v_acc.id, p_date, v_book, p_actual, v_diff, v_entry);
    return jsonb_build_object('book', v_book, 'actual', p_actual, 'diff', v_diff, 'entry_id', v_entry);
end;
$$;

-- 帳戶總覽：現金、銀行、電子支付、信用卡、貸款的餘額與最近一次對帳
create or replace function account_overview()
returns table (code text, name text, type text, is_active boolean, balance numeric,
               last_recon date, last_actual numeric, last_diff numeric)
language sql stable security invoker as $$
    select a.code, a.name, a.type, a.is_active,
           coalesce((select sum(case when a.type = 'asset' then l.debit - l.credit else l.credit - l.debit end)
                       from entry_lines l where l.account_id = a.id), 0),
           r.recon_date, r.actual, r.diff
      from accounts a
      left join lateral (select recon_date, actual, diff from account_reconciliations
                          where account_id = a.id order by recon_date desc, id desc limit 1) r on true
     where (a.code like '11%' or a.code like '21%' or a.code like '22%')
     order by a.code;
$$;


-- ---------------------------------------------------------------------
-- 4. 權限：只有登入的使用者能呼叫
-- ---------------------------------------------------------------------
do $$
declare f text;
begin
    foreach f in array array[
        'add_account(text, text, numeric)', 'rename_account(text, text)',
        'set_account_active(text, boolean)', 'set_budget(text, numeric, text, date)',
        'clear_budget_override(text, date)', 'reconcile_account(text, numeric, date)',
        'account_overview()'] loop
        execute format('revoke execute on function %s from public, anon', f);
        execute format('grant execute on function %s to authenticated', f);
    end loop;
end $$;
grant select on account_reconciliations to authenticated;

notify pgrst, 'reload schema';
