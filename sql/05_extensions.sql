-- =====================================================================
-- 05_extensions.sql  預算、持股、股價、匯率、晨報
-- 前提：01～04 已執行。可重複執行。
-- =====================================================================


-- ---------------------------------------------------------------------
-- 0. 新增科目：投資評價與處分
-- ---------------------------------------------------------------------
-- 1209 金融資產評價調整：持股「市價 − 成本」的差額（市價高於成本時為借餘）
-- 3201 未實現評價損益  ：對應的權益科目（類似企業的其他綜合損益）
-- 4105 投資處分損益    ：賣股時的已實現損益（虧損時為借方）
insert into accounts (code, name, type) values
    ('1209', '金融資產評價調整', 'asset'),
    ('3201', '未實現評價損益',   'equity'),
    ('4105', '投資處分損益',     'income'),
    ('5110', '投資手續費/稅',    'expense')
on conflict (code) do nothing;


-- ---------------------------------------------------------------------
-- 1. 預算
-- ---------------------------------------------------------------------
-- budget_defaults ：每個月都適用的預設預算
-- budget_overrides：某個月份特別調整（例如開學月學雜費比較高）
create table if not exists budget_defaults (
    account_id  bigint primary key references accounts(id),
    amount      numeric(14,2) not null check (amount >= 0),
    priority    text not null default 'flexible'
                check (priority in ('essential', 'flexible'))   -- 必要 / 彈性
);

create table if not exists budget_overrides (
    account_id  bigint not null references accounts(id),
    month       date   not null check (extract(day from month) = 1),  -- 一律存每月 1 日
    amount      numeric(14,2) not null check (amount >= 0),
    primary key (account_id, month)
);

-- 預設預算（學生、在外租屋，單位：元／月）。依自己情況用 main.py 或 Table Editor 調整。
insert into budget_defaults (account_id, amount, priority)
select a.id, v.amount, v.priority
  from (values
        ('5101', 6000, 'essential'),   -- 餐飲：一天約 200
        ('5105', 8000, 'essential'),   -- 房租水電：住家裡請改成 0
        ('5102', 1200, 'essential'),   -- 交通：TPASS 1200
        ('5106',  600, 'essential'),   -- 電信網路
        ('5104', 1000, 'essential'),   -- 學雜費/書籍（平均攤到每月）
        ('5109',  500, 'essential'),   -- 醫療
        ('5107', 1500, 'flexible'),    -- 娛樂/訂閱
        ('5108', 1000, 'flexible'),    -- 服飾
        ('5103',  800, 'flexible'),    -- 日用品
        ('5199', 1000, 'flexible')     -- 其他支出
       ) as v(code, amount, priority)
  join accounts a on a.code = v.code
on conflict (account_id) do nothing;

-- 某月份的預算 vs 實際（手機、Python、Widget 共用）
create or replace function budget_status(p_month date default current_date)
returns table (
    code text, name text, priority text,
    budget numeric, actual numeric, remaining numeric, used_pct numeric
)
language sql
stable
security invoker
as $$
    with m as (
        select date_trunc('month', p_month)::date as start,
               (date_trunc('month', p_month) + interval '1 month')::date as next
    ),
    spent as (
        select l.account_id, sum(l.debit - l.credit) as actual
          from entry_lines l
          join journal_entries e on e.id = l.entry_id, m
         where e.entry_date >= m.start and e.entry_date < m.next
         group by l.account_id
    )
    select a.code, a.name, coalesce(d.priority, 'flexible'),
           coalesce(o.amount, d.amount, 0)                        as budget,
           coalesce(s.actual, 0)                                  as actual,
           coalesce(o.amount, d.amount, 0) - coalesce(s.actual, 0) as remaining,
           case when coalesce(o.amount, d.amount, 0) > 0
                then round(coalesce(s.actual, 0) / coalesce(o.amount, d.amount) * 100, 1)
           end                                                     as used_pct
      from accounts a
      cross join m
      left join budget_defaults d  on d.account_id = a.id
      left join budget_overrides o on o.account_id = a.id and o.month = m.start
      left join spent s            on s.account_id = a.id
     where a.type = 'expense'
       and (d.account_id is not null or o.account_id is not null or coalesce(s.actual, 0) <> 0)
     order by a.code;
$$;


-- ---------------------------------------------------------------------
-- 2. 持股、股價、匯率
-- ---------------------------------------------------------------------
create table if not exists holdings (
    id            bigint generated always as identity primary key,
    symbol        text not null unique,      -- 台股填代號（2330、0050）；美股填代號（VOO、AAPL）
    name          text not null,
    market        text not null check (market in ('TW', 'TWO', 'US')),  -- 上市 / 上櫃 / 美股
    account_code  text not null references accounts(code),              -- 1201 股票 或 1202 ETF/基金
    shares        numeric(18,4) not null default 0 check (shares >= 0),
    cost          numeric(14,2) not null default 0 check (cost >= 0),   -- 總成本（台幣，含手續費）
    updated_at    timestamptz not null default now()
);

create table if not exists prices (
    symbol      text not null,
    price_date  date not null,
    close       numeric(18,4) not null,
    currency    text not null default 'TWD',
    source      text,
    primary key (symbol, price_date)
);

create table if not exists fx_rates (
    currency      text not null,           -- 'USD'
    rate_date     date not null,
    twd_per_unit  numeric(12,4) not null,
    source        text,
    primary key (currency, rate_date)
);

-- 每檔持股的最新市值（台幣）
create or replace view v_holding_values
with (security_invoker = true)
as
select h.symbol, h.name, h.market, h.account_code, h.shares, h.cost,
       p.close, p.price_date, p.currency,
       case when p.currency = 'TWD' then 1 else fx.twd_per_unit end as fx,
       round(h.shares * p.close * case when p.currency = 'TWD' then 1 else fx.twd_per_unit end, 2)
           as market_value,
       round(h.shares * p.close * case when p.currency = 'TWD' then 1 else fx.twd_per_unit end, 2) - h.cost
           as unrealized
  from holdings h
  left join lateral (
        select close, price_date, currency from prices
         where prices.symbol = h.symbol order by price_date desc limit 1) p on true
  left join lateral (
        select twd_per_unit from fx_rates
         where fx_rates.currency = p.currency order by rate_date desc limit 1) fx on true
 where h.shares > 0;


-- ---------------------------------------------------------------------
-- 3. 晨報
-- ---------------------------------------------------------------------
create table if not exists market_briefs (
    brief_date   date primary key,
    title        text not null,
    highlights   jsonb not null default '[]',   -- ["重點一", "重點二", "重點三"]
    calendar     jsonb not null default '[]',   -- [{"when","region","event","prev","consensus"}]
    indices      jsonb not null default '[]',   -- [{"name","close","change","pct"}]
    personal     jsonb not null default '[]',   -- 與我相關：[{"tag","text"}]
    created_at   timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 3-1. 手機用的彙總函式
-- ---------------------------------------------------------------------
-- 各科目正常方向餘額
create or replace function account_balances()
returns table (code text, name text, type text, balance numeric)
language sql stable security invoker
as $$
    select a.code, a.name, a.type,
           coalesce(sum(case when a.type in ('asset', 'expense') then l.debit - l.credit
                             else l.credit - l.debit end), 0)
      from accounts a
      left join entry_lines l on l.account_id = a.id
     group by a.code, a.name, a.type
     order by a.code;
$$;

-- 近 N 個月的收入與支出（退休設算預設「每月可投入」用）
create or replace function monthly_summary(p_months int default 3)
returns table (month date, income numeric, expense numeric)
language sql stable security invoker
as $$
    select date_trunc('month', e.entry_date)::date,
           coalesce(sum(case when a.type = 'income'  then l.credit - l.debit end), 0),
           coalesce(sum(case when a.type = 'expense' then l.debit - l.credit end), 0)
      from journal_entries e
      join entry_lines l on l.entry_id = e.id
      join accounts a on a.id = l.account_id
     where e.entry_date >= (date_trunc('month', current_date) - make_interval(months => p_months))::date
       and e.entry_date <  date_trunc('month', current_date)::date
     group by 1 order by 1;
$$;


-- ---------------------------------------------------------------------
-- 4. 手機頁面的讀取權限
-- ---------------------------------------------------------------------
alter table budget_defaults  enable row level security;
alter table budget_overrides enable row level security;
alter table holdings         enable row level security;
alter table prices           enable row level security;
alter table fx_rates         enable row level security;
alter table market_briefs    enable row level security;

do $$
declare t text;
begin
    foreach t in array array['budget_defaults','budget_overrides','holdings','prices','fx_rates','market_briefs'] loop
        execute format('drop policy if exists "登入可讀" on %I', t);
        execute format('create policy "登入可讀" on %I for select to authenticated using (true)', t);
    end loop;
end $$;

revoke execute on function budget_status(date) from public, anon;
grant  execute on function budget_status(date) to authenticated;
revoke execute on function account_balances() from public, anon;
grant  execute on function account_balances() to authenticated;
revoke execute on function monthly_summary(int) from public, anon;
grant  execute on function monthly_summary(int) to authenticated;
