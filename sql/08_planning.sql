-- =====================================================================
-- 08_planning.sql  理財規劃：基本設定、人生目標、保險、追蹤基準、淨值歷史
--                  以及手機「新增投資」（期初持有或新買進）
-- 前提：01～07 已執行。可重複執行。
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. 規劃的基本設定（只有一列，id = 1）
-- ---------------------------------------------------------------------
create table if not exists plan_profile (
    id                  int primary key default 1 check (id = 1),
    birth_year          int     not null default 2004,
    work_start_age      int     not null default 23,
    work_end_age        int     not null default 65,     -- 退休年齡
    end_age             int     not null default 90,     -- 規劃到幾歲
    salary_scenarios    numeric[] not null default '{45000,50000,55000,60000,65000}',
    chosen_salary       numeric not null default 50000,  -- 用來看細節的情境（每月實領）
    salary_growth       numeric not null default 0.03,   -- 年薪成長率（名目）
    bonus_months        numeric not null default 2,      -- 年終月數
    pre_work_net_month  numeric not null default 0,      -- 開始工作前每月淨現金流（打工＋生活費−支出）
    living_month        numeric not null default 25000,  -- 工作期間每月生活支出（今日幣值，不含目標與保費）
    retire_need_month   numeric not null default 40000,  -- 退休後每月應有收入（今日幣值）
    pension_month       numeric not null default 15000,  -- 勞保＋勞退每月估計（今日幣值）
    inflation           numeric not null default 0.02,
    w_stock             numeric not null default 0.6,
    w_bond              numeric not null default 0.3,
    emergency_months    numeric not null default 6,      -- 緊急預備金＝每月生活支出 × 月數，放現金不投資
    assets_override     numeric,                         -- 空白＝用帳上的現金＋存款＋投資
    updated_at          timestamptz not null default now()
);
insert into plan_profile (id) values (1) on conflict (id) do nothing;


-- ---------------------------------------------------------------------
-- 2. 人生目標
-- ---------------------------------------------------------------------
create table if not exists life_goals (
    id           bigint generated always as identity primary key,
    name         text    not null,
    kind         text    not null default 'other'
                 check (kind in ('house', 'car', 'education', 'wedding', 'travel', 'other')),
    target_age   int     not null,
    amount       numeric not null check (amount >= 0),       -- 總價（今日幣值）
    method       text    not null default 'cash' check (method in ('cash', 'loan')),
    down_ratio   numeric not null default 0.2 check (down_ratio between 0 and 1),   -- 頭期款比例
    loan_years   int     not null default 30 check (loan_years between 1 and 40),
    loan_rate    numeric not null default 0.022,
    growth       numeric,                                     -- 價格年成長率，空白＝通膨
    enabled      boolean not null default true,
    created_at   timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 3. 保險
-- ---------------------------------------------------------------------
create table if not exists insurance_policies (
    id              bigint generated always as identity primary key,
    insurer         text not null,                  -- 保險公司
    name            text not null,                  -- 商品名稱
    kind            text not null default 'other'
                    check (kind in ('life', 'medical', 'accident', 'critical', 'disability', 'savings', 'investment', 'other')),
    insured_amount  numeric,                        -- 保額
    premium         numeric not null default 0,     -- 每期保費
    pay_freq        text not null default 'year' check (pay_freq in ('year', 'half', 'quarter', 'month')),
    start_date      date not null default current_date,
    pay_years       int  not null default 20,       -- 繳費年期
    coverage_until  int,                            -- 保障到幾歲，空白＝終身
    beneficiary     text,
    note            text,
    active          boolean not null default true,
    created_at      timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 4. 追蹤基準（把某一次的規劃結果存下來，之後和實際淨值比較）
-- ---------------------------------------------------------------------
create table if not exists plan_baselines (
    id          bigint generated always as identity primary key,
    created_at  timestamptz not null default now(),
    salary      numeric not null,
    success     numeric,
    path        jsonb not null,      -- [{"age": 22, "p10": …, "p50": …, "p90": …}]  名目可投資資產
    note        text
);


-- ---------------------------------------------------------------------
-- 5. 每月月底的淨值與可投資資產（追蹤用）
-- ---------------------------------------------------------------------
-- 可投資資產＝11xx 現金存款＋12xx 投資（含 1209 評價調整）＋13xx 其他資產 − 21xx 短期負債
-- 淨值＝全部資產 − 全部負債
create or replace function networth_history(p_months int default 24)
returns table (month_end date, net_worth numeric, investable numeric)
language sql stable security invoker as $$
    with months as (
        select (date_trunc('month', current_date) - make_interval(months => g) + interval '1 month - 1 day')::date as d
          from generate_series(0, greatest(p_months, 1) - 1) g
    )
    select m.d,
           coalesce(sum(case when a.type = 'asset' then l.debit - l.credit
                             when a.type = 'liability' then l.credit - l.debit end
                        * case when a.type = 'liability' then -1 else 1 end), 0),
           coalesce(sum(case when a.code ~ '^1[123]' then l.debit - l.credit
                             when a.code like '21%' then -(l.credit - l.debit) end), 0)
      from months m
      left join journal_entries e on e.entry_date <= m.d
      left join entry_lines l on l.entry_id = e.id
      left join accounts a on a.id = l.account_id
     group by m.d
     order by m.d;
$$;


-- ---------------------------------------------------------------------
-- 6. 手機新增投資：期初持有（對方 3101 期初淨值）或新買進（對方 付款帳戶）
-- ---------------------------------------------------------------------
create or replace function add_holding_entry(
    p_symbol text, p_name text, p_market text, p_account text,
    p_shares numeric, p_cost numeric,
    p_pay_code text default '3101', p_fee numeric default 0, p_date date default current_date)
returns bigint
language plpgsql security definer set search_path = public as $$
declare
    v_sym text := upper(trim(p_symbol)); v_total numeric; v_entry bigint; v_inv bigint; v_pay bigint;
begin
    if coalesce(v_sym, '') = '' then raise exception '請輸入代號'; end if;
    if p_market not in ('TW', 'TWO', 'US') then raise exception '市場只能是 TW、TWO、US'; end if;
    if p_account not in ('1201', '1202') then raise exception '投資科目只能是 1201 股票或 1202 ETF/基金'; end if;
    if coalesce(p_shares, 0) <= 0 then raise exception '股數必須大於 0'; end if;
    if coalesce(p_cost, 0) <= 0 then raise exception '成本必須大於 0'; end if;

    select id into v_inv from accounts where code = p_account;
    select id into v_pay from accounts where code = coalesce(p_pay_code, '3101') and is_active
           and (code = '3101' or type in ('asset', 'liability'));
    if v_pay is null then raise exception '找不到付款帳戶 %', p_pay_code; end if;
    v_total := round(p_cost + coalesce(p_fee, 0), 2);

    insert into holdings (symbol, name, market, account_code)
    values (v_sym, coalesce(nullif(trim(p_name), ''), v_sym), p_market, p_account)
    on conflict (symbol) do update set name = coalesce(nullif(trim(p_name), ''), holdings.name),
                                       market = excluded.market, account_code = excluded.account_code;

    insert into journal_entries (entry_date, description)
    values (coalesce(p_date, current_date),
            case when coalesce(p_pay_code, '3101') = '3101' then '期初持股 ' else '買進 ' end
            || coalesce(nullif(trim(p_name), ''), v_sym) || ' ' || p_shares || ' 股')
    returning id into v_entry;
    insert into entry_lines (entry_id, account_id, debit, credit) values
        (v_entry, v_inv, v_total, 0), (v_entry, v_pay, 0, v_total);

    update holdings set shares = shares + p_shares, cost = cost + v_total, updated_at = now()
     where symbol = v_sym;
    return v_entry;
end;
$$;


-- ---------------------------------------------------------------------
-- 7. 權限：規劃資料可由登入的使用者直接讀寫（不是帳務資料）
-- ---------------------------------------------------------------------
do $$
declare t text;
begin
    foreach t in array array['plan_profile', 'life_goals', 'insurance_policies', 'plan_baselines'] loop
        execute format('alter table %I enable row level security', t);
        execute format('drop policy if exists "登入可讀寫" on %I', t);
        execute format('create policy "登入可讀寫" on %I for all to authenticated using (true) with check (true)', t);
        execute format('grant select, insert, update, delete on %I to authenticated', t);
    end loop;
end $$;
grant usage on all sequences in schema public to authenticated;

revoke execute on function networth_history(int) from public, anon;
grant  execute on function networth_history(int) to authenticated;
revoke execute on function add_holding_entry(text, text, text, text, numeric, numeric, text, numeric, date) from public, anon;
grant  execute on function add_holding_entry(text, text, text, text, numeric, numeric, text, numeric, date) to authenticated;

notify pgrst, 'reload schema';
