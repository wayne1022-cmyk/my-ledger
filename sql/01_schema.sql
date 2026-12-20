-- =====================================================================
-- 01_schema.sql（完成版）：三張基礎資料表
-- 練習版在 practice/01_schema_exercise.sql
-- =====================================================================

create table accounts (
    id          bigint generated always as identity primary key,
    code        text        not null unique,
    name        text        not null,
    type        text        not null
                check (type in ('asset', 'liability', 'equity', 'income', 'expense')),
    is_active   boolean     not null default true,
    created_at  timestamptz not null default now()
);

create table journal_entries (
    id                 bigint generated always as identity primary key,
    entry_date         date        not null default current_date,
    description        text        not null,
    reverses_entry_id  bigint      references journal_entries(id),
    created_at         timestamptz not null default now()
);

create table entry_lines (
    id          bigint generated always as identity primary key,
    entry_id    bigint        not null references journal_entries(id) on delete cascade,
    account_id  bigint        not null references accounts(id),
    debit       numeric(14,2) not null default 0 check (debit  >= 0),
    credit      numeric(14,2) not null default 0 check (credit >= 0),
    memo        text,
    -- 一行只能是借或貸其中之一，且不能都是 0
    check ((debit > 0 and credit = 0) or (credit > 0 and debit = 0))
);

create index idx_lines_account on entry_lines(account_id);
create index idx_lines_entry   on entry_lines(entry_id);
create index idx_entries_date  on journal_entries(entry_date);
