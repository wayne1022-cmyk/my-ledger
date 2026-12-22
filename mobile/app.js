// 手機記帳本主程式：記帳、預算、投資、晨報、工具
(() => {
  "use strict";
  const cfg = window.LEDGER_CONFIG || {};
  const T = window.LedgerTools;
  const $ = (id) => document.getElementById(id);
  if (!cfg.SUPABASE_URL || cfg.SUPABASE_URL.includes("你的")) {
    document.body.innerHTML = '<p style="padding:24px">請先在 mobile/config.js 填入 Supabase URL 和 key（見 README）。</p>';
    return;
  }
  const sb = window.supabase.createClient(cfg.SUPABASE_URL, cfg.SUPABASE_KEY);

  const fmt = (n, d = 0) => Number(n || 0).toLocaleString("zh-TW", { maximumFractionDigits: d, minimumFractionDigits: 0 });
  const money = (n) => "$" + fmt(Math.round(n));
  const pct = (x, d = 1) => (x == null || isNaN(x) ? "—" : (x * 100).toFixed(d) + "%");
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const today = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };

  let accounts = [], kind = "out", selectedCat = null, budgetRows = [];
  const loaded = {};

  // ================= 登入與分頁 =================
  async function boot() {
    const { data } = await sb.auth.getSession();
    data.session ? showApp() : showLogin();
  }
  function showLogin() { $("login").classList.remove("hidden"); $("app").classList.add("hidden"); }
  async function showApp() {
    $("login").classList.add("hidden"); $("app").classList.remove("hidden");
    $("date").value = today();
    await loadAccounts();
    renderEntry();
    loadRecent(); loadSummary(); loadBudget();
    openTab((location.hash || "#entry").slice(1));
  }
  $("loginBtn").onclick = async () => {
    $("loginMsg").textContent = "";
    const { error } = await sb.auth.signInWithPassword({ email: $("email").value.trim(), password: $("password").value });
    error ? ($("loginMsg").textContent = "登入失敗：" + error.message) : showApp();
  };
  $("logoutBtn").onclick = async () => { await sb.auth.signOut(); showLogin(); };

  function openTab(name) {
    if (!$("tab-" + name)) name = "entry";
    document.querySelectorAll("main > section").forEach((s) => s.classList.toggle("hidden", s.id !== "tab-" + name));
    document.querySelectorAll("#tabbar button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
    $("pageTitle").textContent = $("tab-" + name).dataset.title;
    history.replaceState(null, "", "#" + name);
    if (name === "budget") loadBudget();
    if (name === "invest" && !loaded.invest) loadInvest();
    if (name === "brief" && !loaded.brief) loadBrief();
    if (name === "tools" && !loaded.tools) { loaded.tools = true; initTools(); }
    window.scrollTo(0, 0);
  }
  document.querySelectorAll("#tabbar button").forEach((b) => (b.onclick = () => openTab(b.dataset.tab)));
  window.addEventListener("hashchange", () => openTab(location.hash.slice(1)));

  // ================= 底部彈出視窗 =================
  function sheet(title, bodyHtml, opts = {}) {
    return new Promise((resolve) => {
      const root = $("sheetRoot");
      root.innerHTML = `<div class="sheet-bg"><div class="sheet"><h3>${esc(title)}</h3>${opts.sub ? `<div class="s">${esc(opts.sub)}</div>` : ""}
        <div id="shBody">${bodyHtml}</div><div class="msg err" id="shMsg"></div>
        <div class="actions"><button class="ghost" id="shCancel">取消</button><button class="primary" id="shOk">${esc(opts.ok || "確定")}</button></div></div></div>`;
      const close = (v) => { root.innerHTML = ""; resolve(v); };
      root.querySelector(".sheet-bg").onclick = (e) => { if (e.target.classList.contains("sheet-bg")) close(null); };
      $("shCancel").onclick = () => close(null);
      $("shOk").onclick = async () => {
        $("shOk").disabled = true;
        try { const v = await opts.submit(); close(v ?? true); }
        catch (e) { $("shMsg").textContent = e.message || String(e); $("shOk").disabled = false; }
      };
      if (opts.init) opts.init();
      const first = root.querySelector("input"); if (first) setTimeout(() => first.focus(), 50);
    });
  }
  async function rpc(name, args) {
    const { data, error } = await sb.rpc(name, args);
    if (error) throw new Error(error.message);
    return data;
  }
  async function refreshAccounts() { await loadAccounts(); renderEntry(); loaded.invest = false; }

  const KINDS = {
    bank: "銀行帳戶", epay: "電子支付（LINE Pay、街口…）", cash: "現金／零錢包", credit: "信用卡", loan: "貸款",
  };
  async function addAccountSheet(defaultKind) {
    const opts = Object.entries(KINDS).map(([k, v]) => `<option value="${k}" ${k === defaultKind ? "selected" : ""}>${v}</option>`).join("");
    return sheet("新增帳戶", `
      <label class="lbl">類型</label><select id="naKind">${opts}</select>
      <label class="lbl">名稱</label><input id="naName" type="text" placeholder="例：中國信託、LINE Pay" maxlength="30">
      <label class="lbl" id="naOpenLbl">目前餘額</label><input id="naOpen" type="number" inputmode="decimal" placeholder="0">
      <div class="fine">會記一筆期初分錄（對方科目：期初淨值），之後的餘額就從這裡開始算。</div>`, {
      ok: "新增",
      init: () => { const f = () => { $("naOpenLbl").textContent = ["credit", "loan"].includes($("naKind").value) ? "目前欠款" : "目前餘額"; }; $("naKind").onchange = f; f(); },
      submit: async () => {
        const code = await rpc("add_account", { p_kind: $("naKind").value, p_name: $("naName").value, p_opening: parseFloat($("naOpen").value) || 0 });
        await refreshAccounts(); return code;
      },
    });
  }
  async function addCategorySheet(kindKey) {
    const isExp = kindKey === "out";
    return sheet(isExp ? "新增費用類別" : "新增收入類別", `
      <label class="lbl">名稱</label><input id="ncName" type="text" placeholder="${isExp ? "例：飲料、社團" : "例：家教、接案"}" maxlength="20">
      ${isExp ? `<label class="lbl">每月預算（可空白，之後在預算頁設定）</label><input id="ncBudget" type="number" inputmode="decimal" placeholder="0">` : ""}`, {
      ok: "新增",
      submit: async () => {
        const code = await rpc("add_account", { p_kind: isExp ? "expense" : "income", p_name: $("ncName").value, p_opening: 0 });
        const b = isExp ? parseFloat($("ncBudget").value) : NaN;
        if (b > 0) await rpc("set_budget", { p_code: code, p_amount: b, p_priority: "flexible", p_month: null });
        await refreshAccounts(); selectedCat = code; renderEntry(); loadBudget(); return code;
      },
    });
  }
  async function manageAccountSheet(acc) {
    let action = "rename";
    return sheet(acc.name, `
      <div class="seg" id="maSeg"><button data-a="rename" class="on">改名</button><button data-a="off">停用</button></div>
      <div id="maRename"><label class="lbl">新名稱</label><input id="maName" type="text" value="${esc(acc.name)}" maxlength="30"></div>
      <div id="maOff" class="hidden"><p class="s" style="line-height:1.6">停用後不會出現在選單裡，過去的帳和報表都會保留。之後用同樣的名稱新增，就會重新啟用。</p></div>`, {
      sub: "代碼 " + acc.code, ok: "確定",
      init: () => document.querySelectorAll("#maSeg button").forEach((b) => (b.onclick = () => {
        action = b.dataset.a;
        document.querySelectorAll("#maSeg button").forEach((x) => x.classList.toggle("on", x === b));
        $("maRename").classList.toggle("hidden", action !== "rename"); $("maOff").classList.toggle("hidden", action !== "off");
      })),
      submit: async () => {
        if (action === "rename") await rpc("rename_account", { p_code: acc.code, p_name: $("maName").value });
        else await rpc("set_account_active", { p_code: acc.code, p_active: false });
        await refreshAccounts(); loadBudget();
      },
    });
  }
  // 長按（0.6 秒）
  function onLongPress(el, fn) {
    let t = null, fired = false;
    const start = () => { fired = false; t = setTimeout(() => { fired = true; fn(); }, 600); };
    const cancel = () => clearTimeout(t);
    el.addEventListener("touchstart", start, { passive: true }); el.addEventListener("mousedown", start);
    ["touchend", "touchmove", "mouseup", "mouseleave"].forEach((ev) => el.addEventListener(ev, cancel));
    el.addEventListener("contextmenu", (e) => { e.preventDefault(); cancel(); if (!fired) { fired = true; fn(); } });
    el.addEventListener("click", (e) => { if (fired) { e.stopImmediatePropagation(); e.preventDefault(); } }, true);
  }

  // ================= 記帳 =================
  const byCode = (c) => accounts.find((a) => a.code === c);
  const MODES = {
    out:  { catLabel: "費用類別", fromLabel: "付款帳戶", cats: (a) => a.type === "expense" && a.code !== "5110",
            accs: (a) => (a.type === "asset" && a.code < "1200") || a.type === "liability", lines: (cat, acc) => ({ debit: cat, credit: acc }) },
    in:   { catLabel: "收入類別", fromLabel: "存入帳戶", cats: (a) => a.type === "income" && a.code !== "4105",
            accs: (a) => a.type === "asset" && a.code < "1200", lines: (cat, acc) => ({ debit: acc, credit: cat }) },
    move: { catLabel: "轉入（繳卡費選信用卡）", fromLabel: "轉出帳戶",
            cats: (a) => (a.type === "asset" && a.code !== "1209") || a.type === "liability",
            accs: (a) => (a.type === "asset" && a.code !== "1209") || a.type === "liability", lines: (to, from) => ({ debit: to, credit: from }) },
  };

  async function loadAccounts() {
    const { data, error } = await sb.from("accounts").select("code,name,type").eq("is_active", true).order("code");
    if (error) return setMsg("讀取科目失敗：" + error.message, true);
    accounts = data;
  }
  function renderEntry() {
    const m = MODES[kind];
    document.querySelectorAll("#kindSeg button").forEach((b) => b.classList.toggle("on", b.dataset.kind === kind));
    $("catLabel").textContent = m.catLabel + "（長按可改名或停用）"; $("fromLabel").textContent = m.fromLabel;
    const cats = accounts.filter(m.cats);
    if (!cats.some((c) => c.code === selectedCat)) selectedCat = cats[0] ? cats[0].code : null;
    $("cats").innerHTML = "";
    cats.forEach((c) => {
      const b = document.createElement("button");
      b.textContent = c.name.split("/")[0];
      b.className = c.code === selectedCat ? "on" : "";
      b.onclick = () => { selectedCat = c.code; renderEntry(); };
      onLongPress(b, () => manageAccountSheet(c));
      $("cats").appendChild(b);
    });
    const add = document.createElement("button");
    add.className = "add"; add.textContent = "＋ 新增";
    add.onclick = () => (kind === "move" ? addAccountSheet("bank") : addCategorySheet(kind));
    $("cats").appendChild(add);
    const prev = $("fromAcc").value;
    $("fromAcc").innerHTML = "";
    accounts.filter(m.accs).forEach((a) => { const o = new Option(a.name, a.code); $("fromAcc").appendChild(o); });
    $("fromAcc").appendChild(new Option("＋ 新增帳戶…", "__new"));
    if ([...$("fromAcc").options].some((o) => o.value === prev && prev !== "__new")) $("fromAcc").value = prev;
    preview();
  }
  const currentLines = () => (selectedCat ? MODES[kind].lines(selectedCat, $("fromAcc").value) : null);
  function preview() {
    const l = currentLines(), amt = parseFloat($("amount").value) || 0;
    if (!l) { $("preview").textContent = ""; return; }
    const d = byCode(l.debit), c = byCode(l.credit);
    $("preview").innerHTML = `借：${esc(d ? d.name : l.debit)}　${fmt(amt, 2)}<br>　　貸：${esc(c ? c.name : l.credit)}　${fmt(amt, 2)}`;
    // 記帳時順便提示這個類別的預算
    const b = kind === "out" && budgetRows.find((r) => r.code === selectedCat);
    if (b && Number(b.budget) > 0) {
      const after = Number(b.remaining) - amt;
      $("budgetHint").classList.remove("hidden");
      $("budgetHint").innerHTML = `${esc(b.name)} 本月預算剩 <b class="${after < 0 ? "out" : ""}">${money(after)}</b>（記這筆之後）`;
    } else $("budgetHint").classList.add("hidden");
  }
  document.querySelectorAll("#kindSeg button").forEach((b) => (b.onclick = () => { kind = b.dataset.kind; renderEntry(); }));
  $("amount").oninput = preview;
  $("fromAcc").onchange = async () => {
    if ($("fromAcc").value === "__new") {
      const code = await addAccountSheet(kind === "in" ? "bank" : "epay");
      $("fromAcc").value = typeof code === "string" ? code : $("fromAcc").options[0].value;
    }
    preview();
  };

  function setMsg(text, isErr) { $("msg").textContent = text; $("msg").className = "msg " + (isErr ? "err" : "ok"); }
  $("saveBtn").onclick = async () => {
    const amount = parseFloat($("amount").value), l = currentLines();
    if (!(amount > 0)) return setMsg("請輸入金額", true);
    if (!l) return setMsg("請選擇類別", true);
    if (l.debit === l.credit) return setMsg("轉入和轉出不能是同一個帳戶", true);
    const desc = $("desc").value.trim() || byCode(selectedCat).name;
    $("saveBtn").disabled = true;
    const { data, error } = await sb.rpc("record_simple", {
      p_date: $("date").value || today(), p_description: desc, p_amount: amount,
      p_debit_code: l.debit, p_credit_code: l.credit, p_memo: null,
    });
    $("saveBtn").disabled = false;
    if (error) return setMsg("記帳失敗：" + error.message, true);
    setMsg(`✓ 已記錄分錄 #${data}`);
    $("amount").value = ""; $("desc").value = "";
    await loadBudget(); preview(); loadRecent(); loadSummary();
  };

  function classify(lines) {
    if (lines.some((x) => x.accounts.type === "expense" && Number(x.debit) > 0)) return "out";
    if (lines.some((x) => x.accounts.type === "income" && Number(x.credit) > 0)) return "in";
    return "move";
  }
  async function loadRecent() {
    const { data, error } = await sb.from("journal_entries")
      .select("id,entry_date,description,entry_lines(debit,credit,accounts(name,type))")
      .order("entry_date", { ascending: false }).order("id", { ascending: false }).limit(15);
    const ul = $("recent"); ul.innerHTML = "";
    if (error) { ul.innerHTML = `<li><span class="s">讀取失敗：${esc(error.message)}</span></li>`; return; }
    if (!data.length) { ul.innerHTML = '<li><span class="s">還沒有紀錄</span></li>'; return; }
    data.forEach((e) => {
      const k = classify(e.entry_lines), amt = e.entry_lines.reduce((s, x) => s + Number(x.debit), 0);
      const dr = e.entry_lines.filter((x) => Number(x.debit) > 0).map((x) => x.accounts.name).join("、");
      const cr = e.entry_lines.filter((x) => Number(x.credit) > 0).map((x) => x.accounts.name).join("、");
      const li = document.createElement("li");
      li.innerHTML = `<div><div class="d">${esc(e.description)}</div><div class="s">${e.entry_date.slice(5)}　借 ${esc(dr)} / 貸 ${esc(cr)}</div></div>
        <div class="a ${k}">${k === "out" ? "−" : k === "in" ? "+" : ""}${fmt(amt)}</div>`;
      ul.appendChild(li);
    });
  }
  async function loadSummary() {
    const start = today().slice(0, 8) + "01";
    const { data, error } = await sb.from("entry_lines")
      .select("debit,credit,accounts!inner(type),journal_entries!inner(entry_date)")
      .gte("journal_entries.entry_date", start).in("accounts.type", ["income", "expense"]);
    if (error) return;
    let inc = 0, exp = 0;
    data.forEach((x) => { x.accounts.type === "income" ? (inc += x.credit - x.debit) : (exp += x.debit - x.credit); });
    $("sumIn").textContent = fmt(inc); $("sumOut").textContent = fmt(exp); $("sumNet").textContent = fmt(inc - exp);
  }

  // ================= 預算 =================
  async function loadBudget() {
    const { data, error } = await sb.rpc("budget_status", { p_month: today() });
    if (error) { $("bRows").innerHTML = `<div class="note">讀取失敗：${esc(error.message)}（是否已執行 05_extensions.sql？）</div>`; return; }
    budgetRows = data;
    const now = new Date(), days = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate(), day = now.getDate();
    const timePct = day / days;
    const rows = data.filter((r) => Number(r.budget) > 0 || Number(r.actual) > 0);
    const tb = rows.reduce((s, r) => s + Number(r.budget), 0), ta = rows.reduce((s, r) => s + Number(r.actual), 0);
    const remain = tb - ta, daysLeft = days - day + 1;
    $("bMonth").textContent = `${now.getMonth() + 1} 月預算剩餘　第 ${day}/${days} 天`;
    $("bRemain").textContent = money(remain); $("bRemain").className = "big " + (remain < 0 ? "out" : "");
    $("bPerDay").textContent = remain > 0 ? `每天可花 ${money(remain / daysLeft)}` : "已超出預算";
    const used = tb ? ta / tb : 0;
    setBar($("bTotalBar"), used, timePct);
    $("bTimeTick").style.left = (timePct * 100).toFixed(1) + "%";
    $("bTotalTxt").textContent = `已用 ${money(ta)} / ${money(tb)}（${pct(used, 0)}），時間進度 ${pct(timePct, 0)}`;
    const sum = (p, f) => rows.filter((r) => r.priority === p).reduce((s, r) => s + Number(r[f]), 0);
    $("bEss").textContent = `${money(sum("essential", "actual"))} / ${money(sum("essential", "budget"))}`;
    $("bFlex").textContent = `${money(sum("flexible", "actual"))} / ${money(sum("flexible", "budget"))}`;
    $("bRows").innerHTML = rows.map((r) => {
      const b = Number(r.budget), a = Number(r.actual), u = b ? a / b : (a > 0 ? 9 : 0);
      const st = u > 1 ? "over" : u > timePct + 0.15 ? "warn" : "";
      const diff = b - a;
      return `<div class="brow"><div class="top"><span><span class="tag">${r.priority === "essential" ? "必要" : "彈性"}</span>${esc(r.name)}</span>
        <span class="a ${diff < 0 ? "out" : ""}">${diff < 0 ? "超支 " + money(-diff) : "剩 " + money(diff)}</span></div>
        <div class="bar"><i class="${st}" style="width:${Math.min(u, 1) * 100}%"></i><span class="tick" style="left:${(timePct * 100).toFixed(1)}%"></span></div>
        <div class="s">${money(a)} / ${money(b)}　${b ? pct(u, 0) : "未設預算"}</div></div>`;
    }).join("");
  }
  // ---- 編輯預算 ----
  let bScope = "default", bEditState = [];
  $("bEditBtn").onclick = () => openBudgetEdit();
  $("bCancel").onclick = () => closeBudgetEdit();
  document.querySelectorAll("#bScope button").forEach((b) => (b.onclick = () => {
    bScope = b.dataset.scope;
    document.querySelectorAll("#bScope button").forEach((x) => x.classList.toggle("on", x === b));
    $("bScopeTip").textContent = bScope === "default" ? "修改後每個月都適用。" : `只改 ${new Date().getMonth() + 1} 月，下個月會回到每月預設。`;
  }));
  function openBudgetEdit() {
    const exp = accounts.filter((a) => a.type === "expense" && a.code !== "5110");
    bEditState = exp.map((a) => {
      const r = budgetRows.find((x) => x.code === a.code);
      return { code: a.code, name: a.name, amount: r ? Number(r.budget) : 0, priority: r ? r.priority : "flexible", orig: r ? Number(r.budget) : 0, origP: r ? r.priority : "flexible" };
    });
    $("bEditRows").innerHTML = bEditState.map((r, i) => `<div class="bedit"><span>${esc(r.name)}</span>
      <input type="number" inputmode="decimal" data-i="${i}" value="${r.amount || ""}" placeholder="0">
      <button data-p="${i}" class="${r.priority === "essential" ? "ess" : ""}">${r.priority === "essential" ? "必要" : "彈性"}</button></div>`).join("");
    $("bEditRows").querySelectorAll("input").forEach((el) => (el.oninput = () => { bEditState[el.dataset.i].amount = parseFloat(el.value) || 0; editTotal(); }));
    $("bEditRows").querySelectorAll("button").forEach((el) => (el.onclick = () => {
      const r = bEditState[el.dataset.p]; r.priority = r.priority === "essential" ? "flexible" : "essential";
      el.textContent = r.priority === "essential" ? "必要" : "彈性"; el.classList.toggle("ess", r.priority === "essential"); editTotal();
    }));
    editTotal(); $("bMsg").textContent = "";
    $("bView").classList.add("hidden"); $("bEdit").classList.remove("hidden"); $("bEditBtn").classList.add("hidden");
  }
  function editTotal() {
    const t = (p) => bEditState.filter((r) => !p || r.priority === p).reduce((s, r) => s + r.amount, 0);
    $("bEditTotal").textContent = `合計 ${money(t())}（必要 ${money(t("essential"))}、彈性 ${money(t("flexible"))}）`;
  }
  function closeBudgetEdit() { $("bView").classList.remove("hidden"); $("bEdit").classList.add("hidden"); $("bEditBtn").classList.remove("hidden"); }
  $("bSave").onclick = async () => {
    const changed = bEditState.filter((r) => r.amount !== r.orig || r.priority !== r.origP);
    if (!changed.length) return closeBudgetEdit();
    $("bSave").disabled = true; $("bMsg").className = "msg"; $("bMsg").textContent = "儲存中…";
    try {
      for (const r of changed) {
        await rpc("set_budget", { p_code: r.code, p_amount: r.amount, p_priority: r.priority, p_month: bScope === "month" ? today() : null });
      }
      await loadBudget(); closeBudgetEdit(); preview();
    } catch (e) { $("bMsg").className = "msg err"; $("bMsg").textContent = "儲存失敗：" + e.message; }
    $("bSave").disabled = false;
  };

  function setBar(el, u, timePct) {
    el.style.width = Math.min(u, 1) * 100 + "%";
    el.className = u > 1 ? "over" : u > timePct + 0.1 ? "warn" : "";
  }

  // ================= 投資 =================
  async function loadInvest() {
    loaded.invest = true;
    const [ov, hv, bal] = await Promise.all([
      sb.rpc("account_overview"), sb.from("v_holding_values").select("*").order("account_code"), sb.rpc("account_balances"),
    ]);
    if (ov.error) { $("accList").innerHTML = `<div class="note">讀取失敗：${esc(ov.error.message)}（是否已執行 06_manage.sql？）</div>`; return; }
    const accs = ov.data.filter((a) => a.is_active || Number(a.balance) !== 0);
    const cash = accs.filter((a) => a.type === "asset").reduce((s, a) => s + Number(a.balance), 0);
    const debt = accs.filter((a) => a.type === "liability").reduce((s, a) => s + Number(a.balance), 0);
    $("iCash").textContent = money(cash); $("iDebt").textContent = money(debt);
    const now = new Date(today());
    const row = (a) => {
      const days = a.last_recon ? Math.round((now - new Date(a.last_recon)) / 864e5) : null;
      const b = Number(a.balance), unused = !a.last_recon && b === 0;
      const recon = a.last_recon ? `上次對帳 ${a.last_recon.slice(5).replace("-", "/")}${days > 30 ? `（${days} 天前）` : ""}` : unused ? "尚未使用" : "尚未對帳";
      const neg = (a.type === "liability" && b > 0) || (a.type === "asset" && b < 0);
      return `<button class="rowbtn" data-code="${a.code}"><div><div class="d">${esc(a.name)}${a.is_active ? "" : ' <span class="tag">已停用</span>'}</div>
        <div class="s ${!unused && (!a.last_recon || days > 30) ? "old" : ""}">${recon}</div></div>
        <div class="a ${neg ? "out" : ""}">${neg ? "−" : ""}${money(Math.abs(b))}</div></button>`;
    };
    const assets = accs.filter((a) => a.type === "asset"), liabs = accs.filter((a) => a.type === "liability");
    $("accList").innerHTML = `<div class="s" style="padding-top:10px">現金與存款</div>${assets.map(row).join("")}`
      + (liabs.length ? `<div class="s" style="padding-top:10px">信用卡與貸款</div>${liabs.map(row).join("")}` : "");
    $("accList").querySelectorAll(".rowbtn").forEach((el) => {
      const a = accs.find((x) => x.code === el.dataset.code);
      el.onclick = () => reconcileSheet(a);
      onLongPress(el, () => manageAccountSheet(a));
    });

    const h = hv.data || [];
    const mv = h.reduce((s, x) => s + Number(x.market_value ?? x.cost), 0), cost = h.reduce((s, x) => s + Number(x.cost), 0);
    $("iMV").textContent = money(mv);
    $("iPL").innerHTML = h.length ? `成本 ${money(cost)}　未實現 <b class="${mv >= cost ? "in" : "out"}">${mv >= cost ? "+" : "−"}${money(Math.abs(mv - cost)).slice(1)}（${pct((mv - cost) / (cost || 1))}）</b>` : "還沒有持股：在電腦執行 main.py → 15 新增持股、16 買進";
    if (bal.data) {
      const A = bal.data.filter((b) => b.type === "asset").reduce((s, b) => s + Number(b.balance), 0);
      const L = bal.data.filter((b) => b.type === "liability").reduce((s, b) => s + Number(b.balance), 0);
      $("iNW").textContent = money(A - L);
      $("iShare").textContent = A ? `・占總資產 ${pct(mv / A, 0)}` : "";
    }
    $("iList").innerHTML = h.map((x) => {
      const up = Number(x.unrealized) >= 0;
      return `<li><div><div class="d">${esc(x.name)} <span class="s">${esc(x.symbol)}</span></div>
        <div class="s">${fmt(x.shares)} 股 × ${x.close ? fmt(x.close, 2) + " " + x.currency : "尚無股價"}${x.price_date ? "　" + x.price_date.slice(5) : ""}</div></div>
        <div class="a"><div>${x.market_value != null ? money(x.market_value) : "—"}</div>
        <div class="s ${up ? "in" : "out"}">${x.unrealized != null ? (up ? "+" : "−") + fmt(Math.abs(x.unrealized)) : ""}</div></div></li>`;
    }).join("");
  }
  $("accAddBtn").onclick = async () => { if (await addAccountSheet("bank")) loadInvest(); };

  function reconcileSheet(a) {
    const isL = a.type === "liability";
    return sheet("對帳：" + a.name, `
      <div class="kpis" style="margin-top:10px"><div class="kpi"><div class="s">帳上${isL ? "欠款" : "餘額"}</div><b>${money(a.balance)}</b></div>
      <div class="kpi"><div class="s">上次對帳</div><b>${a.last_recon ? a.last_recon.slice(5).replace("-", "/") : "—"}</b></div></div>
      <label class="lbl">${isL ? "銀行 App 顯示的目前欠款" : "銀行 App 顯示的實際餘額"}</label>
      <input id="rcActual" type="number" inputmode="decimal" placeholder="${Number(a.balance)}">
      <label class="lbl">對帳日期</label><input id="rcDate" type="date" value="${today()}">
      <div class="entry-preview" id="rcPrev">輸入後會顯示差額</div>
      <div class="fine">有差額時會自動記一筆「對帳調整」：${isL ? "欠款變多記其他支出、變少記其他收入" : "錢變少記其他支出、變多記其他收入"}。常見原因：漏記的小額消費、利息、手續費。</div>`, {
      ok: "完成對帳",
      init: () => { $("rcActual").oninput = () => {
        const v = parseFloat($("rcActual").value); if (isNaN(v)) { $("rcPrev").textContent = "輸入後會顯示差額"; return; }
        const d = v - Number(a.balance);
        $("rcPrev").innerHTML = d === 0 ? "✓ 和帳上一致，只會記下對帳日期" : `差額 <b class="${(d > 0) !== isL ? "in" : "out"}">${d > 0 ? "+" : "−"}${money(Math.abs(d)).slice(1)}</b>　→ 記為${(d > 0) !== isL ? "其他收入" : "其他支出"}`;
      }; },
      submit: async () => {
        const v = parseFloat($("rcActual").value);
        if (isNaN(v)) throw new Error("請輸入實際餘額");
        await rpc("reconcile_account", { p_code: a.code, p_actual: v, p_date: $("rcDate").value || today() });
        loadInvest(); loadRecent(); loadSummary(); loadBudget();
      },
    });
  }

  // ================= 晨報 =================
  const EMPTY_ROW = (n, t) => `<tr><td colspan="${n}" class="s" style="text-align:center;padding:12px 0">${t}</td></tr>`;
  async function loadBrief() {
    loaded.brief = true;
    const { data, error } = await sb.from("market_briefs").select("*").order("brief_date", { ascending: false }).limit(1);
    if (error || !data.length) {
      $("brMine").innerHTML = `<div class="note s">${error ? esc(error.message) : "晨報每天早上由排程自動匯入（約 08:30 後）"}</div>`;
      $("brSecWrap").classList.add("hidden");
      $("brIdx").innerHTML = EMPTY_ROW(3, "今天尚無資料");
      $("brCal").innerHTML = EMPTY_ROW(3, "今天尚無資料");
      return;
    }
    const b = data[0];
    const days = Math.round((new Date(today()) - new Date(b.brief_date)) / 864e5);
    $("brDate").innerHTML = esc(b.brief_date) + (days > 0 ? `<span class="tag" style="margin-left:8px">${days} 天前，今天的還沒匯入</span>` : "");
    $("brTitle").textContent = (b.title || "全球金融市場晨報").split("｜")[0];
    $("brHigh").innerHTML = (b.highlights || []).map((h) => `<li>${esc(h)}</li>`).join("");
    const mine = b.personal || [];
    $("brMine").innerHTML = (mine.length ? mine : [{ tag: "—", text: "今天的重點和你的帳沒有直接關聯。" }])
      .map((n) => `<div class="note"><span class="tag">${esc(n.tag)}</span>${esc(n.text)}</div>`).join("");
    const secs = (b.sections || []).filter((x) => x.items && x.items.length);
    $("brSecWrap").classList.toggle("hidden", !secs.length);
    const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : null);
    $("brSec").innerHTML = secs.map((sec) => `<div class="region">${esc(sec.region)}</div>` + sec.items.map((it) => {
      const u = safeUrl(it.url);
      const inner = `<b>${esc(it.title)}</b>${it.summary ? `<span>${esc(it.summary)}</span>` : ""}`;
      return u ? `<a class="news" href="${esc(u)}" target="_blank" rel="noopener">${inner}</a>` : `<div class="news">${inner}</div>`;
    }).join("")).join("");
    const idx = b.indices || [], cal = b.calendar || [];
    $("brIdx").innerHTML = "<tr><th>指數</th><th>收盤</th><th>漲跌幅</th></tr>" + (idx.length ? idx.map((x) => {
      const pc = String(x.pct ?? "—"), dn = /^[-−]/.test(pc);
      return `<tr><td>${esc(x.name)}</td><td class="n">${esc(x.close)}</td><td class="n ${pc === "—" ? "" : dn ? "dn" : "up"}">${esc(pc)}</td></tr>`;
    }).join("") : EMPTY_ROW(3, "這份晨報沒有指數資料"));
    $("brCal").innerHTML = "<tr><th>時間</th><th>事件</th><th>預期</th></tr>" + (cal.length ? cal.map((c) =>
      `<tr><td>${esc(c.when)}<div class="s">${esc(c.region)}</div></td><td>${esc(c.event)}</td><td class="n">${esc(c.consensus)}</td></tr>`).join("")
      : EMPTY_ROW(3, "本週沒有特別要關注的事件"));
  }

  // ================= 規劃 =================
  let tvmMode = "pmt";
  const PL = window.LedgerPlan;
  const plan = { profile: null, goals: [], policies: [], assets: 0, result: null };
  function initTools() {
    document.querySelectorAll("#toolSeg button").forEach((b) => (b.onclick = () => {
      document.querySelectorAll("#toolSeg button").forEach((x) => x.classList.toggle("on", x === b));
      ["plan", "goals", "ins", "track", "calc"].forEach((t) => $("tool-" + t).classList.toggle("hidden", t !== b.dataset.tool));
      if (b.dataset.tool === "track") loadTrack();
    }));
    document.querySelectorAll("#tvmSeg button").forEach((b) => (b.onclick = () => {
      tvmMode = b.dataset.m;
      document.querySelectorAll("#tvmSeg button").forEach((x) => x.classList.toggle("on", x === b));
      const L = { pmt: ["借款金額（現值）", "目標／尾款（終值）"], pv: ["每期金額", "期末一次金額"], fv: ["目前本金", "每期投入"] }[tvmMode];
      const V = { pmt: [10000000, 0], pv: [20000, 0], fv: [0, 5000] }[tvmMode];
      $("tALabel").textContent = L[0]; $("tBLabel").textContent = L[1]; $("tA").value = V[0]; $("tB").value = V[1];
      if (tvmMode === "pv") { $("tRate").value = 4; $("tYears").value = 25; }
      if (tvmMode === "fv") { $("tRate").value = 6; $("tYears").value = 30; }
      if (tvmMode === "pmt") { $("tRate").value = 2.2; $("tYears").value = 30; }
      calcTvm();
    }));
    ["tRate", "tYears", "tA", "tB", "tWhen"].forEach((id) => ($(id).oninput = calcTvm));
    ["lP", "lR", "lY", "lG"].forEach((id) => ($(id).oninput = calcLoan));
    $("pfEditBtn").onclick = () => openProfileForm();
    $("pfCancel").onclick = () => { $("pfForm").classList.add("hidden"); $("pfSummary").classList.remove("hidden"); $("pfEditBtn").classList.remove("hidden"); };
    $("pfSave").onclick = saveProfile;
    $("gAdd").onclick = () => goalSheet(null);
    $("insAdd").onclick = () => policySheet(null);
    $("plBaseline").onclick = saveBaseline;
    calcTvm(); calcLoan();
    loadPlan();
  }
  const num = (id) => parseFloat($(id).value) || 0;

  function calcTvm() {
    const r = num("tRate") / 100 / 12, n = Math.round(num("tYears") * 12), a = num("tA"), b = num("tB"), w = +$("tWhen").value;
    let html = "";
    try {
      if (tvmMode === "pmt") {
        const p = T.pmt(r, n, a, b, w);
        html = `每月需付／存 <b style="font-size:22px">${money(p)}</b>（共 ${n} 期）`;
        if (a > 0) html += `<br>總付款 ${money(p * n)}，其中利息 <b>${money(p * n - a - b)}</b>`;
        else if (b > 0) html += `<br>總投入 ${money(p * n)}，利息貢獻 ${money(b - p * n)}`;
      } else if (tvmMode === "pv") {
        const v = T.pv(r, n, a, b, w);
        html = `現值 <b style="font-size:22px">${money(v)}</b><br>每月 ${money(a)}、共 ${n} 期，以年報酬 ${num("tRate")}% 折現。<br><span class="s">例：退休後每月要領這麼多、領這些年，退休當天要準備的金額。</span>`;
      } else {
        const v = T.fv(r, n, b, a, w);
        html = `終值 <b style="font-size:22px">${money(v)}</b><br>投入本金 ${money(a + b * n)}，報酬 ${money(v - a - b * n)}`;
      }
    } catch (e) { html = esc(e.message); }
    $("tvmOut").innerHTML = html;
  }

  function calcLoan() {
    const P = num("lP"), R = num("lR") / 100, Y = num("lY"), G = num("lG");
    try {
      const a = T.loanSummary(P, R, Y, "annuity", G), p = T.loanSummary(P, R, Y, "principal", G);
      $("loanOut").innerHTML = `<tr><th></th><th>本息平均</th><th>本金平均</th></tr>
        <tr><td>首期月付</td><td class="n">${money(a.first)}</td><td class="n">${money(p.first)}</td></tr>
        ${G > 0 ? `<tr><td>寬限期後</td><td class="n">${money(a.afterGrace)}</td><td class="n">${money(p.afterGrace)}</td></tr>` : ""}
        <tr><td>末期月付</td><td class="n">${money(a.last)}</td><td class="n">${money(p.last)}</td></tr>
        <tr><td>總利息</td><td class="n"><b>${money(a.totalInterest)}</b></td><td class="n"><b>${money(p.totalInterest)}</b></td></tr>`;
    } catch (e) { $("loanOut").innerHTML = `<tr><td>${esc(e.message)}</td></tr>`; }
  }


  // ---------- 讀取與試算 ----------
  async function loadPlan() {
    const [pf, gs, ps, bal] = await Promise.all([
      sb.from("plan_profile").select("*").eq("id", 1).limit(1),
      sb.from("life_goals").select("*").order("target_age"),
      sb.from("insurance_policies").select("*").order("start_date"),
      sb.rpc("account_balances"),
    ]);
    if (pf.error) { $("plResult").innerHTML = `<div class="note">讀取失敗：${esc(pf.error.message)}（是否已執行 08_planning.sql？）</div>`; return; }
    plan.profile = pf.data[0]; plan.goals = gs.data || []; plan.policies = ps.data || [];
    plan.assets = (bal.data || []).filter((b) => /^1[123]/.test(b.code)).reduce((s, b) => s + Number(b.balance), 0)
      - (bal.data || []).filter((b) => b.code.startsWith("21")).reduce((s, b) => s + Number(b.balance), 0);
    renderProfileSummary(); renderGoals(); renderPolicies(); runPlan();
  }
  const nowYear = () => new Date().getFullYear();
  function planInput(overrides) {
    const p = PL.fromDb(plan.profile, plan.goals, plan.policies, plan.assets, nowYear());
    return Object.assign(p, overrides || {});
  }
  function runPlan() {
    const p = planInput();
    if (p.workEnd <= p.age || p.endAge <= p.workEnd) { $("plResult").innerHTML = `<div class="note">請確認年齡設定：目前 ${p.age} 歲 < 退休 < 規劃到</div>`; return; }
    $("plResult").innerHTML = '<div class="s">計算中…</div>';
    setTimeout(() => { plan.result = PL.analyze(p); renderPlan(p, plan.result); }, 20);
  }
  const wan = (x) => (Math.abs(x) >= 1e8 ? fmt(x / 1e8, 2) + " 億" : fmt(Math.round(x / 1e4)) + " 萬");
  function verdictOf(sr) { return sr >= 0.8 ? ["🟢", "大致可行"] : sr >= 0.5 ? ["🟡", "有缺口"] : ["🔴", "目標偏難"]; }
  function renderPlan(p, r) {
    const c = r.chosen, [icon, word] = verdictOf(c.success), e = r.expectation;
    const req = c.req.r == null ? (c.req.easy ? "就算報酬為負也足夠" : "報酬 25% 都不夠") : pct(c.req.r, 2);
    $("plResult").innerHTML = `<div class="s">月薪 ${money(c.salary)} 的情境（${p.age} 歲起，工作 ${p.workStart}–${p.workEnd} 歲，規劃到 ${p.endAge} 歲）</div>
      <div style="display:flex;align-items:baseline;gap:10px;margin-top:4px"><div class="big">${pct(c.success, 0)}</div><div style="font-size:15px">${icon} ${word}</div></div>
      <div class="kpis" style="margin-top:10px">
        <div class="kpi"><div class="s">需要的年化報酬</div><b>${req}</b></div>
        <div class="kpi"><div class="s">你的配置長期約</div><b>${pct(e.geometric, 2)}</b></div>
        <div class="kpi"><div class="s">退休時資產（中位數）</div><b>${wan(c.atRetire.p50)}</b></div>
        <div class="kpi"><div class="s">要 80% 成功每月多存</div><b>${c.extraFor80 == null ? "—" : c.extraFor80 === 0 ? "已達成" : money(c.extraFor80)}</b></div>
      </div>
      ${c.medianFailAge ? `<div class="fine">失敗的情境中，資產中位數在 ${Math.round(c.medianFailAge)} 歲用完。</div>` : ""}`;
    $("plScen").innerHTML = "<tr><th>月薪（實領）</th><th>需要報酬率</th><th>成功率</th></tr>" + r.scenarios.map((x) => {
      const rr = x.req.r == null ? (x.req.easy ? "≤ −5%" : "> 25%") : pct(x.req.r, 2);
      const [ic] = verdictOf(x.success);
      return `<tr class="click ${x.salary === c.salary ? "sel" : ""}" data-sal="${x.salary}"><td>${money(x.salary)}</td><td class="n">${rr}</td><td class="n">${ic} ${pct(x.success, 0)}</td></tr>`;
    }).join("");
    $("plScen").querySelectorAll("tr.click").forEach((tr) => (tr.onclick = async () => {
      plan.profile.chosen_salary = Number(tr.dataset.sal);
      await sb.from("plan_profile").update({ chosen_salary: plan.profile.chosen_salary }).eq("id", 1);
      renderProfileSummary(); runPlan();
    }));
    $("plExp").textContent = `年薪成長 ${pct(p.salaryGrowth, 1)}、年終 ${p.bonusMonths} 個月。需要報酬率低於配置長期報酬（${pct(e.geometric, 2)}）的情境比較穩。`;
    drawPlanFan(c, p);
    const em = r.emergency;
    $("plEmerg").innerHTML = `<div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline"><span>目標 ${money(em.target)}<span class="s">（${p.emergencyMonths} 個月生活費）</span></span><b style="white-space:nowrap">${em.have >= em.target ? "✅ 已達成" : em.age ? `預計 ${em.age} 歲達成` : "—"}</b></div>
      <div class="bar"><i style="width:${Math.min(1, em.have / (em.target || 1)) * 100}%"></i></div>
      <div class="s" style="margin-top:4px">目前 ${money(em.have)}。這筆錢在規劃中放現金、不投資，達成前多出來的錢才進入投資。</div>`;
    $("plTrade").innerHTML = r.tradeoffs.length ? "<tr><th>目標</th><th>拿掉</th><th>延後 3 年</th><th>延後 5 年</th></tr>" + r.tradeoffs.map((t) => {
      const d = (v) => { const x = v - c.success; return `${pct(v, 0)}<div class="s ${x > 0.005 ? "in" : ""}">${x > 0.005 ? "+" + (x * 100).toFixed(0) : "±0"}</div>`; };
      return `<tr><td>${esc(t.name)}</td><td class="n">${d(t.without)}</td><td class="n">${d(t.delay3)}</td><td class="n">${d(t.delay5)}</td></tr>`;
    }).join("") : '<tr><td class="s">還沒有人生目標，到「目標」分頁新增。</td></tr>';
    $("plStress").innerHTML = "<tr><th>情境</th><th>成功率</th><th>變化</th></tr>" + r.stress.map((x) => {
      const d = x.success - c.success;
      return `<tr><td>${esc(x.name)}</td><td class="n">${pct(x.success, 0)}</td><td class="n ${d < -0.005 ? "out" : ""}">${d < -0.005 ? (d * 100).toFixed(0) : "±0"}</td></tr>`;
    }).join("");
  }
  function drawPlanFan(c, p) {
    const W = 340, H = 190, pad = { l: 46, r: 8, t: 10, b: 22 }, b = c.bands, n = c.ages.length;
    const max = Math.max(...b.p90r) || 1, x = (i) => pad.l + (W - pad.l - pad.r) * i / (n - 1), y = (v) => H - pad.b - (H - pad.t - pad.b) * Math.max(v, 0) / max;
    const line = (arr) => arr.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
    const area = line(b.p90r) + b.p10r.map((v, i) => `L${x(n - 1 - i).toFixed(1)},${y(b.p10r[n - 1 - i]).toFixed(1)}`).join("") + "Z";
    const ri = p.workEnd - p.age;
    let g = `<path d="${area}" fill="#38a3dd" opacity=".22"/><path d="${line(b.p50r)}" stroke="#0369a1" stroke-width="2" fill="none"/>`;
    g += `<line x1="${x(ri)}" x2="${x(ri)}" y1="${pad.t}" y2="${H - pad.b}" stroke="#b8893d" stroke-dasharray="3 3"/>`;
    (p.goals || []).filter((go) => go.enabled && go.targetAge > p.age && go.targetAge < p.endAge).sort((a, b) => a.targetAge - b.targetAge).forEach((go, k) => {
      const i = go.targetAge - p.age; g += `<circle cx="${x(i)}" cy="${H - pad.b}" r="3" fill="#b5483a"/><text x="${x(i)}" y="${H - pad.b - 6 - (k % 2) * 11}" font-size="9" text-anchor="middle" fill="#b5483a">${esc(go.name)}</text>`;
    });
    [0, 0.5, 1].forEach((f) => { g += `<text x="${pad.l - 4}" y="${y(max * f) + 3}" font-size="9" text-anchor="end" fill="#5b7a8c">${wan(max * f)}</text>`; });
    [0, ri, n - 1].forEach((i) => { g += `<text x="${x(i)}" y="${H - 6}" font-size="9" text-anchor="middle" fill="#5b7a8c">${c.ages[i]}歲</text>`; });
    $("plFan").innerHTML = g;
  }

  // ---------- 基本設定 ----------
  const PF = ["birth_year", "work_start_age", "work_end_age", "end_age", "salary_growth", "bonus_months", "living_month", "pre_work_net_month",
    "retire_need_month", "pension_month", "inflation", "w_stock", "w_bond", "emergency_months", "assets_override"];
  function renderProfileSummary() {
    const f = plan.profile; if (!f) return;
    const age = nowYear() - f.birth_year;
    $("pfSummary").innerHTML = `${age} 歲，工作 ${f.work_start_age}–${f.work_end_age} 歲，規劃到 ${f.end_age} 歲<br>
      月薪情境 ${(f.salary_scenarios || []).map((x) => fmt(x / 1e4, 1) + " 萬").join("、")}（年終 ${f.bonus_months} 個月、年增 ${pct(f.salary_growth, 1)}）<br>
      生活支出每月 ${money(f.living_month)}；退休後每月需要 ${money(f.retire_need_month)}，勞保勞退約 ${money(f.pension_month)}<br>
      配置 股 ${pct(f.w_stock, 0)}／債 ${pct(f.w_bond, 0)}／現金 ${pct(Math.max(0, 1 - f.w_stock - f.w_bond), 0)}；目前資產 ${f.assets_override != null ? money(f.assets_override) + "（手動）" : money(plan.assets) + "（帳上）"}`;
  }
  function openProfileForm() {
    const f = plan.profile;
    PF.forEach((k) => { const el = $("pf_" + k); const v = f[k]; el.value = v == null ? "" : el.dataset.pct ? +(Number(v) * 100).toFixed(2) : Number(v); });
    $("pf_salary_scenarios").value = (f.salary_scenarios || []).join(", ");
    $("pfForm").classList.remove("hidden"); $("pfSummary").classList.add("hidden"); $("pfEditBtn").classList.add("hidden"); $("pfMsg").textContent = "";
  }
  async function saveProfile() {
    const upd = {};
    for (const k of PF) {
      const el = $("pf_" + k), raw = el.value.trim();
      if (raw === "") { if (k === "assets_override") { upd[k] = null; continue; } $("pfMsg").className = "msg err"; $("pfMsg").textContent = "請填寫所有欄位"; return; }
      const v = parseFloat(raw); upd[k] = el.dataset.pct ? v / 100 : v;
    }
    const sc = $("pf_salary_scenarios").value.split(/[,，、\s]+/).map((x) => parseFloat(x)).filter((x) => x > 0).map((x) => (x < 1000 ? x * 1e4 : x));
    if (!sc.length) { $("pfMsg").className = "msg err"; $("pfMsg").textContent = "請至少填一個月薪情境"; return; }
    upd.salary_scenarios = sc.sort((a, b) => a - b);
    if (!sc.includes(Number(plan.profile.chosen_salary))) upd.chosen_salary = sc[Math.floor(sc.length / 2)];
    if (upd.w_stock + upd.w_bond > 1) { $("pfMsg").className = "msg err"; $("pfMsg").textContent = "股票＋債券不能超過 100%"; return; }
    upd.updated_at = new Date().toISOString();
    const { error } = await sb.from("plan_profile").update(upd).eq("id", 1);
    if (error) { $("pfMsg").className = "msg err"; $("pfMsg").textContent = "儲存失敗：" + error.message; return; }
    Object.assign(plan.profile, upd);
    $("pfCancel").onclick(); renderProfileSummary(); runPlan();
  }

  // ---------- 人生目標 ----------
  const GKIND = { house: "🏠 房子", car: "🚗 車子", education: "🎓 進修／教育", wedding: "💍 結婚", travel: "✈️ 旅行", other: "🎯 其他" };
  function renderGoals() {
    const age = nowYear() - plan.profile.birth_year;
    $("gList").innerHTML = plan.goals.length ? plan.goals.map((g) => {
      const yrs = g.target_age - age, price = Number(g.amount) * Math.pow(1 + Number(g.growth ?? plan.profile.inflation), Math.max(yrs, 0));
      const detail = g.method === "loan"
        ? `頭期 ${wan(price * g.down_ratio)}＋貸款 ${g.loan_years} 年，月付約 ${money(window.LedgerTools.pmt(g.loan_rate / 12, g.loan_years * 12, price * (1 - g.down_ratio)))}`
        : `一次付清 ${wan(price)}`;
      return `<div class="rowbtn" data-id="${g.id}" style="cursor:pointer"><div><div class="d">${GKIND[g.kind] || ""} ${esc(g.name)}　<span class="s">${g.target_age} 歲（${yrs} 年後）</span></div>
        <div class="s">今日 ${wan(g.amount)} → 屆時約 ${wan(price)}；${detail}</div></div>
        <button class="switch ${g.enabled ? "on" : ""}" data-sw="${g.id}" aria-label="納入規劃"></button></div>`;
    }).join("") : '<div class="note s">還沒有目標。按「＋ 新增目標」加入買房、買車等計畫。</div>';
    $("gList").querySelectorAll(".rowbtn").forEach((el) => (el.onclick = (e) => { if (!e.target.dataset.sw) goalSheet(plan.goals.find((g) => g.id == el.dataset.id)); }));
    $("gList").querySelectorAll("[data-sw]").forEach((b) => (b.onclick = async (e) => {
      e.stopPropagation(); const g = plan.goals.find((x) => x.id == b.dataset.sw); g.enabled = !g.enabled;
      await sb.from("life_goals").update({ enabled: g.enabled }).eq("id", g.id); renderGoals(); runPlan();
    }));
  }
  function goalSheet(g) {
    const age = nowYear() - plan.profile.birth_year, isNew = !g;
    g = g || { name: "", kind: "house", target_age: age + 10, amount: "", method: "loan", down_ratio: 0.2, loan_years: 30, loan_rate: 0.022, growth: null };
    const kinds = Object.entries(GKIND).map(([k, v]) => `<option value="${k}" ${k === g.kind ? "selected" : ""}>${v}</option>`).join("");
    return sheet(isNew ? "新增人生目標" : "修改目標", `
      <div class="two"><div><label class="lbl">類型</label><select id="gKind">${kinds}</select></div>
        <div><label class="lbl">名稱</label><input id="gName" type="text" value="${esc(g.name)}" placeholder="例：第一間房"></div></div>
      <div class="two"><div><label class="lbl">預計幾歲</label><input id="gAge" type="number" value="${g.target_age}"></div>
        <div><label class="lbl">總價（今日價格）</label><input id="gAmt" type="number" inputmode="decimal" value="${g.amount}"></div></div>
      <label class="lbl">付款方式</label>
      <div class="seg" id="gMethod"><button data-m="loan" class="${g.method === "loan" ? "on" : ""}">頭期款＋貸款</button><button data-m="cash" class="${g.method === "cash" ? "on" : ""}">全額付款</button></div>
      <div id="gLoan" class="three ${g.method === "loan" ? "" : "hidden"}">
        <div><label class="lbl">頭期款 %</label><input id="gDown" type="number" value="${+(g.down_ratio * 100).toFixed(1)}"></div>
        <div><label class="lbl">貸款年限</label><input id="gYears" type="number" value="${g.loan_years}"></div>
        <div><label class="lbl">利率 %</label><input id="gRate" type="number" inputmode="decimal" value="${+(g.loan_rate * 100).toFixed(3)}"></div></div>
      <label class="lbl">價格每年成長 %（空白＝通膨 ${pct(plan.profile.inflation, 1)}）</label><input id="gGrow" type="number" inputmode="decimal" value="${g.growth == null ? "" : +(g.growth * 100).toFixed(2)}" placeholder="房價可填 3">
      ${isNew ? "" : '<button class="ghost danger" id="gDel" style="width:100%;margin-top:14px">刪除這個目標</button>'}`, {
      ok: isNew ? "新增" : "儲存",
      init: () => {
        let m = g.method;
        document.querySelectorAll("#gMethod button").forEach((b) => (b.onclick = () => { m = b.dataset.m; document.querySelectorAll("#gMethod button").forEach((x) => x.classList.toggle("on", x === b)); $("gLoan").classList.toggle("hidden", m !== "loan"); $("gMethod").dataset.m = m; }));
        $("gMethod").dataset.m = m;
        $("gKind").onchange = () => { if ($("gKind").value === "car" && isNew) { $("gYears").value = 5; $("gRate").value = 3; } };
        if (!isNew) $("gDel").onclick = async () => { await sb.from("life_goals").delete().eq("id", g.id); $("sheetRoot").innerHTML = ""; await loadPlan(); };
      },
      submit: async () => {
        const row = { name: $("gName").value.trim() || GKIND[$("gKind").value].slice(2).trim(), kind: $("gKind").value, target_age: parseInt($("gAge").value),
          amount: parseFloat($("gAmt").value), method: $("gMethod").dataset.m, down_ratio: (parseFloat($("gDown").value) || 0) / 100,
          loan_years: parseInt($("gYears").value) || 30, loan_rate: (parseFloat($("gRate").value) || 0) / 100,
          growth: $("gGrow").value.trim() === "" ? null : parseFloat($("gGrow").value) / 100 };
        if (!(row.amount > 0)) throw new Error("請輸入總價");
        if (!(row.target_age > age)) throw new Error(`年齡要大於目前的 ${age} 歲`);
        const res = isNew ? await sb.from("life_goals").insert(row) : await sb.from("life_goals").update(row).eq("id", g.id);
        if (res.error) throw new Error(res.error.message);
        await loadPlan();
      },
    });
  }

  // ---------- 保險 ----------
  const IKIND = { life: "壽險", medical: "醫療險", accident: "意外險", critical: "重大傷病／重疾", disability: "失能險", savings: "儲蓄險", investment: "投資型", other: "其他" };
  const FREQ = { year: ["年繳", 1], half: ["半年繳", 2], quarter: ["季繳", 4], month: ["月繳", 12] };
  function renderPolicies() {
    const ps = plan.policies.filter((x) => x.active), f = plan.profile;
    const annual = ps.reduce((s, x) => s + Number(x.premium) * FREQ[x.pay_freq][1], 0);
    const income = Number(f.chosen_salary) * (12 + Number(f.bonus_months));
    $("insSum").innerHTML = `<div class="kpis"><div class="kpi"><div class="s">每年保費</div><b>${money(annual)}</b></div>
      <div class="kpi"><div class="s">占年收入（月薪 ${wan(f.chosen_salary)} 情境）</div><b class="${annual / income > 0.1 ? "warnc" : ""}">${pct(annual / income, 1)}</b></div></div>
      <div class="fine">常見的參考是保費不超過年收入的 10%。</div>`;
    $("insList").innerHTML = plan.policies.length ? plan.policies.map((x) => {
      const end = Number(String(x.start_date).slice(0, 4)) + x.pay_years;
      return `<button class="rowbtn" data-id="${x.id}"><div><div class="d">${esc(x.name)} <span class="tag">${IKIND[x.kind]}</span>${x.active ? "" : '<span class="tag">已停效</span>'}</div>
        <div class="s">${esc(x.insurer)}・${FREQ[x.pay_freq][0]} ${money(x.premium)}・繳到 ${end} 年${x.insured_amount ? "・保額 " + wan(x.insured_amount) : ""}${x.coverage_until ? `・保障到 ${x.coverage_until} 歲` : ""}</div></div></button>`;
    }).join("") : '<div class="note s">還沒有保單。按「＋ 新增保單」記錄。</div>';
    $("insList").querySelectorAll(".rowbtn").forEach((el) => (el.onclick = () => policySheet(plan.policies.find((x) => x.id == el.dataset.id))));
    // 保障檢查
    const has = (k) => ps.some((x) => x.kind === k);
    const lifeAmt = ps.filter((x) => x.kind === "life").reduce((s, x) => s + Number(x.insured_amount || 0), 0);
    const loans = plan.goals.filter((g) => g.enabled && g.method === "loan").map((g) => Number(g.amount) * (1 - g.down_ratio));
    const items = [
      [has("medical"), "醫療險", has("medical") ? "已投保。可確認是否有實支實付（住院雜費）。" : "沒有醫療險。可以先確認公司團保的保障範圍。"],
      [has("accident"), "意外險", has("accident") ? "已投保。" : "沒有意外險；年輕時保費通常很低，CP 值高。"],
      [has("critical") || has("disability"), "重大傷病／失能", has("critical") || has("disability") ? "已投保。" : "沒有。這類是「無法工作」時的收入保障。"],
      [!loans.length || lifeAmt >= Math.max(...loans), "壽險", loans.length ? `規劃中最大的貸款約 ${wan(Math.max(...loans))}，目前壽險保額 ${wan(lifeAmt)}。壽險通常是背了房貸或有人要扶養時才需要。` : "目前沒有貸款或扶養責任時，壽險需求通常不高。"],
    ];
    $("insCheck").innerHTML = items.map(([ok, t, d]) => `<div class="note"><b>${ok ? "✅" : "⚠️"} ${t}</b><div class="s" style="margin-top:2px">${d}</div></div>`).join("");
  }
  function policySheet(x) {
    const isNew = !x;
    x = x || { insurer: "", name: "", kind: "medical", insured_amount: "", premium: "", pay_freq: "year", start_date: today(), pay_years: 20, coverage_until: "", beneficiary: "", note: "", active: true };
    const kinds = Object.entries(IKIND).map(([k, v]) => `<option value="${k}" ${k === x.kind ? "selected" : ""}>${v}</option>`).join("");
    const freqs = Object.entries(FREQ).map(([k, v]) => `<option value="${k}" ${k === x.pay_freq ? "selected" : ""}>${v[0]}</option>`).join("");
    return sheet(isNew ? "新增保單" : "修改保單", `
      <div class="two"><div><label class="lbl">保險公司</label><input id="pIns" type="text" value="${esc(x.insurer)}"></div>
        <div><label class="lbl">商品名稱</label><input id="pName" type="text" value="${esc(x.name)}"></div></div>
      <div class="two"><div><label class="lbl">類型</label><select id="pKind">${kinds}</select></div>
        <div><label class="lbl">保額（可空白）</label><input id="pAmt" type="number" inputmode="decimal" value="${x.insured_amount ?? ""}"></div></div>
      <div class="two"><div><label class="lbl">每期保費</label><input id="pPrem" type="number" inputmode="decimal" value="${x.premium}"></div>
        <div><label class="lbl">繳費方式</label><select id="pFreq">${freqs}</select></div></div>
      <div class="three"><div><label class="lbl">生效日</label><input id="pStart" type="date" value="${x.start_date}"></div>
        <div><label class="lbl">繳費年期</label><input id="pYears" type="number" value="${x.pay_years}"></div>
        <div><label class="lbl">保障到幾歲</label><input id="pUntil" type="number" value="${x.coverage_until ?? ""}" placeholder="終身"></div></div>
      <div class="two"><div><label class="lbl">受益人</label><input id="pBen" type="text" value="${esc(x.beneficiary || "")}"></div>
        <div><label class="lbl">備註</label><input id="pNote" type="text" value="${esc(x.note || "")}"></div></div>
      ${isNew ? "" : `<div class="two" style="margin-top:14px"><button class="ghost" id="pToggle">${x.active ? "設為停效" : "恢復有效"}</button><button class="ghost danger" id="pDel">刪除</button></div>`}`, {
      ok: isNew ? "新增" : "儲存",
      init: () => { if (!isNew) {
        $("pToggle").onclick = async () => { await sb.from("insurance_policies").update({ active: !x.active }).eq("id", x.id); $("sheetRoot").innerHTML = ""; await loadPlan(); };
        $("pDel").onclick = async () => { await sb.from("insurance_policies").delete().eq("id", x.id); $("sheetRoot").innerHTML = ""; await loadPlan(); };
      } },
      submit: async () => {
        const row = { insurer: $("pIns").value.trim(), name: $("pName").value.trim(), kind: $("pKind").value,
          insured_amount: $("pAmt").value === "" ? null : parseFloat($("pAmt").value), premium: parseFloat($("pPrem").value) || 0,
          pay_freq: $("pFreq").value, start_date: $("pStart").value || today(), pay_years: parseInt($("pYears").value) || 1,
          coverage_until: $("pUntil").value === "" ? null : parseInt($("pUntil").value), beneficiary: $("pBen").value.trim() || null, note: $("pNote").value.trim() || null };
        if (!row.insurer || !row.name) throw new Error("請填保險公司和商品名稱");
        const res = isNew ? await sb.from("insurance_policies").insert(row) : await sb.from("insurance_policies").update(row).eq("id", x.id);
        if (res.error) throw new Error(res.error.message);
        await loadPlan();
      },
    });
  }

  // ---------- 追蹤：計畫 vs 實際 ----------
  async function saveBaseline() {
    const r = plan.result; if (!r) return;
    const c = r.chosen, path = c.ages.map((a, i) => ({ age: a, p10: Math.round(c.bands.p10[i]), p50: Math.round(c.bands.p50[i]), p90: Math.round(c.bands.p90[i]) }));
    const { error } = await sb.from("plan_baselines").insert({ salary: c.salary, success: c.success, path, note: `月薪 ${c.salary}` });
    $("plBaseMsg").className = "msg " + (error ? "err" : "ok");
    $("plBaseMsg").textContent = error ? "儲存失敗：" + error.message : "✓ 已設為追蹤基準，到「追蹤」分頁看計畫和實際的差距。";
  }
  async function loadTrack() {
    const [bl, nh] = await Promise.all([
      sb.from("plan_baselines").select("*").order("created_at", { ascending: false }).limit(1),
      sb.rpc("networth_history", { p_months: 24 }),
    ]);
    if (bl.error || nh.error) { $("trSum").innerHTML = `<div class="note">讀取失敗：${esc((bl.error || nh.error).message)}</div>`; return; }
    const base = bl.data[0], hist = (nh.data || []).filter((h) => Number(h.investable) !== 0 || Number(h.net_worth) !== 0);
    const birth = plan.profile.birth_year;
    if (!base) { $("trSum").innerHTML = '<div class="s">還沒有追蹤基準。到「總覽」最下方按「📌 把目前結果設為追蹤基準」。</div>'; $("trChart").innerHTML = ""; return; }
    // 基準是每歲一點，用年齡（含小數）內插到每個月底
    const ageOf = (d) => { const dt = new Date(d); return dt.getFullYear() - birth + dt.getMonth() / 12; };
    const at = (age, key) => { const P = base.path; if (age <= P[0].age) return P[0][key]; for (let i = 1; i < P.length; i++) if (P[i].age >= age) { const f = (age - P[i - 1].age) / (P[i].age - P[i - 1].age); return P[i - 1][key] + (P[i][key] - P[i - 1][key]) * f; } return P[P.length - 1][key]; };
    const last = hist[hist.length - 1];
    if (last) {
      const a = ageOf(last.month_end), med = at(a, "p50"), v = Number(last.investable), gap = v - med;
      const zone = v >= at(a, "p90") ? "🟢 遠超前（高於 P90）" : v >= med ? "🟢 超前基準" : v >= at(a, "p10") ? "🟡 落後基準，仍在正常範圍" : "🔴 低於 P10，建議重新檢視規劃";
      $("trSum").innerHTML = `<div class="s">基準：${base.created_at.slice(0, 10)} 設定（${esc(base.note || "")}，當時成功率 ${pct(Number(base.success), 0)}）</div>
        <div class="kpis" style="margin-top:10px"><div class="kpi"><div class="s">${last.month_end.slice(0, 7)} 實際可投資資產</div><b>${money(v)}</b></div>
        <div class="kpi"><div class="s">基準中位數</div><b>${money(med)}</b></div></div>
        <div style="margin-top:10px;font-size:15px">${zone}　<b class="${gap >= 0 ? "in" : "out"}">${gap >= 0 ? "+" : "−"}${money(Math.abs(gap)).slice(1)}</b></div>`;
    } else $("trSum").innerHTML = '<div class="s">還沒有帳上資料。</div>';
    // 圖：基準從設定日到 5 年後，實際點
    const start = new Date(base.created_at.slice(0, 10)), a0 = Math.min(ageOf(start), hist.length ? ageOf(hist[0].month_end) : 99), a1 = a0 + 5;
    const W = 340, H = 190, pad = { l: 46, r: 8, t: 10, b: 22 }, steps = 60, ages = Array.from({ length: steps + 1 }, (_, i) => a0 + (a1 - a0) * i / steps);
    const max = Math.max(at(a1, "p90"), ...hist.map((h) => Number(h.investable)), 1);
    const x = (a) => pad.l + (W - pad.l - pad.r) * (a - a0) / (a1 - a0), y = (v) => H - pad.b - (H - pad.t - pad.b) * Math.max(v, 0) / max;
    const ln = (k) => ages.map((a, i) => `${i ? "L" : "M"}${x(a).toFixed(1)},${y(at(a, k)).toFixed(1)}`).join("");
    const area = ln("p90") + ages.slice().reverse().map((a) => `L${x(a).toFixed(1)},${y(at(a, "p10")).toFixed(1)}`).join("") + "Z";
    let g = `<path d="${area}" fill="#38a3dd" opacity=".2"/><path d="${ln("p50")}" stroke="#0369a1" stroke-width="1.5" stroke-dasharray="4 3" fill="none"/>`;
    g += hist.map((h) => `<circle cx="${x(ageOf(h.month_end)).toFixed(1)}" cy="${y(Number(h.investable)).toFixed(1)}" r="3" fill="#b5483a"/>`).join("");
    [0, 0.5, 1].forEach((f) => { g += `<text x="${pad.l - 4}" y="${y(max * f) + 3}" font-size="9" text-anchor="end" fill="#5b7a8c">${wan(max * f)}</text>`; });
    for (let k = 0; k <= 5; k++) g += `<text x="${x(a0 + k)}" y="${H - 6}" font-size="9" text-anchor="middle" fill="#5b7a8c">${start.getFullYear() + k}</text>`;
    $("trChart").innerHTML = g;
  }

  // ---------- 資產頁：新增投資 ----------
  function addInvestSheet() {
    let mode = "open";
    const pays = accounts.filter((a) => (a.type === "asset" && a.code < "1200") || a.type === "liability").map((a) => `<option value="${a.code}">${esc(a.name)}</option>`).join("");
    return sheet("新增投資", `
      <div class="seg" id="ivMode"><button data-m="open" class="on">已經持有（期初）</button><button data-m="buy">新買進</button></div>
      <div class="fine" id="ivTip">記一筆期初分錄：借 投資、貸 3101 期初淨值。適合把現有的持股直接放進帳裡。</div>
      <div class="two"><div><label class="lbl">代號</label><input id="ivSym" type="text" placeholder="0050、2330、VOO" autocapitalize="characters"></div>
        <div><label class="lbl">名稱</label><input id="ivName" type="text" placeholder="元大台灣50"></div></div>
      <div class="two"><div><label class="lbl">市場</label><select id="ivMkt"><option value="TW">台股上市</option><option value="TWO">台股上櫃</option><option value="US">美股</option></select></div>
        <div><label class="lbl">類別</label><select id="ivAcc"><option value="1202">ETF／基金</option><option value="1201">個股</option></select></div></div>
      <div class="two"><div><label class="lbl">股數</label><input id="ivSh" type="number" inputmode="decimal"></div>
        <div><label class="lbl">總成本（台幣）</label><input id="ivCost" type="number" inputmode="decimal" placeholder="股數×均價"></div></div>
      <div id="ivBuy" class="two hidden"><div><label class="lbl">付款帳戶</label><select id="ivPay">${pays}</select></div>
        <div><label class="lbl">手續費</label><input id="ivFee" type="number" inputmode="decimal" value="0"></div></div>
      <label class="lbl">日期</label><input id="ivDate" type="date" value="${today()}">
      <div class="fine">美股的成本請換算成台幣。市價會在下一次排程（台股 14:40、美股 06:40）自動更新並評價。</div>`, {
      ok: "新增",
      init: () => document.querySelectorAll("#ivMode button").forEach((b) => (b.onclick = () => {
        mode = b.dataset.m; document.querySelectorAll("#ivMode button").forEach((x) => x.classList.toggle("on", x === b));
        $("ivBuy").classList.toggle("hidden", mode !== "buy");
        $("ivTip").textContent = mode === "open" ? "記一筆期初分錄：借 投資、貸 3101 期初淨值。適合把現有的持股直接放進帳裡。" : "記一筆買進分錄：借 投資（含手續費）、貸 付款帳戶。";
      })),
      submit: async () => {
        await rpc("add_holding_entry", { p_symbol: $("ivSym").value, p_name: $("ivName").value, p_market: $("ivMkt").value, p_account: $("ivAcc").value,
          p_shares: parseFloat($("ivSh").value), p_cost: parseFloat($("ivCost").value),
          p_pay_code: mode === "open" ? "3101" : $("ivPay").value, p_fee: mode === "open" ? 0 : parseFloat($("ivFee").value) || 0, p_date: $("ivDate").value || today() });
        loaded.invest = false; loadInvest(); loadRecent();
      },
    });
  }
  $("invAddBtn").onclick = () => addInvestSheet();

  boot();
})();
