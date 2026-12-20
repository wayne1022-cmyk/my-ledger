-- =====================================================================
-- 02_functions.sql  （已寫好，直接執行）
-- 前提：01_schema.sql 已經執行成功
-- =====================================================================
-- 內容：
--   1. 借貸平衡檢查（trigger）：每筆分錄借方合計必須等於貸方合計
--   2. 同一筆分錄只能被沖銷一次
--   3. record_simple()：手機頁面記帳時呼叫的函式
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. 借貸平衡檢查
-- ---------------------------------------------------------------------
-- 為什麼用「deferrable initially deferred」？
--   一筆分錄的明細是一行一行寫進去的，寫完第一行時一定還不平衡。
--   deferred 的意思是：等整個交易（transaction）要 commit 時才檢查，
--   這時所有明細都寫完了，才判斷借貸是否相等。不平衡就整筆退回。

create or replace function check_entry_balanced(p_entry_id bigint)
returns void
language plpgsql
as $$
declare
    v_debit  numeric;
    v_credit numeric;
    v_lines  int;
begin
    -- 分錄已被刪除（例如 cascade 刪除）就不用檢查
    if not exists (select 1 from journal_entries where id = p_entry_id) then
        return;
    end if;

    select coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*)
      into v_debit, v_credit, v_lines
      from entry_lines
     where entry_id = p_entry_id;

    if v_lines < 2 then
        raise exception '分錄 #% 至少要有兩行明細（目前 % 行）', p_entry_id, v_lines;
    end if;

    if v_debit <> v_credit then
        raise exception '分錄 #% 借貸不平衡：借方 %，貸方 %', p_entry_id, v_debit, v_credit;
    end if;
end;
$$;

create or replace function trg_lines_balanced()
returns trigger
language plpgsql
as $$
begin
    if tg_op in ('INSERT', 'UPDATE') then
        perform check_entry_balanced(new.entry_id);
    end if;
    if tg_op in ('UPDATE', 'DELETE') then
        perform check_entry_balanced(old.entry_id);
    end if;
    return null;
end;
$$;

create or replace function trg_entry_has_lines()
returns trigger
language plpgsql
as $$
begin
    perform check_entry_balanced(new.id);
    return null;
end;
$$;

drop trigger if exists lines_must_balance on entry_lines;
create constraint trigger lines_must_balance
    after insert or update or delete on entry_lines
    deferrable initially deferred
    for each row execute function trg_lines_balanced();

drop trigger if exists entry_must_have_lines on journal_entries;
create constraint trigger entry_must_have_lines
    after insert on journal_entries
    deferrable initially deferred
    for each row execute function trg_entry_has_lines();


-- ---------------------------------------------------------------------
-- 2. 同一筆分錄只能被沖銷一次
-- ---------------------------------------------------------------------
create unique index if not exists uq_reverses_once
    on journal_entries(reverses_entry_id)
    where reverses_entry_id is not null;


-- ---------------------------------------------------------------------
-- 3. 手機記帳用的函式
-- ---------------------------------------------------------------------
-- 手機只需要傳「借方科目代碼、貸方科目代碼、金額」，這裡負責產生分錄。
--   支出：借 費用科目      / 貸 付款帳戶（現金、存款、信用卡…）
--   收入：借 收款帳戶      / 貸 收入科目
--   轉帳：借 轉入帳戶      / 貸 轉出帳戶（例如繳卡費：借 信用卡 / 貸 存款）
--
-- security invoker：用「呼叫者」的權限執行，所以 04_security.sql
-- 的權限規則依然有效，沒登入的人呼叫會被擋下。

create or replace function record_simple(
    p_date          date,
    p_description   text,
    p_amount        numeric,
    p_debit_code    text,
    p_credit_code   text,
    p_memo          text default null
)
returns bigint
language plpgsql
security invoker
as $$
declare
    v_debit_id  bigint;
    v_credit_id bigint;
    v_entry_id  bigint;
begin
    if p_amount is null or p_amount <= 0 then
        raise exception '金額必須大於 0';
    end if;
    if p_debit_code = p_credit_code then
        raise exception '借方和貸方不能是同一個科目';
    end if;
    if coalesce(trim(p_description), '') = '' then
        raise exception '摘要不能空白';
    end if;

    select id into v_debit_id  from accounts where code = p_debit_code  and is_active;
    select id into v_credit_id from accounts where code = p_credit_code and is_active;
    if v_debit_id is null then
        raise exception '找不到啟用中的借方科目 %', p_debit_code;
    end if;
    if v_credit_id is null then
        raise exception '找不到啟用中的貸方科目 %', p_credit_code;
    end if;

    insert into journal_entries (entry_date, description)
    values (coalesce(p_date, current_date), trim(p_description))
    returning id into v_entry_id;

    insert into entry_lines (entry_id, account_id, debit, credit, memo)
    values (v_entry_id, v_debit_id,  round(p_amount, 2), 0, p_memo),
           (v_entry_id, v_credit_id, 0, round(p_amount, 2), p_memo);

    return v_entry_id;
end;
$$;
