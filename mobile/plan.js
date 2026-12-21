// 理財規劃引擎（純函式）：逐年現金流、收入情境、需要的報酬率、蒙地卡羅、目標取捨、壓力測試、緊急預備金
// 金額：輸入用「今日幣值」，模擬時依通膨或各自的成長率轉成名目金額；輸出的資產路徑也提供今日幣值。
(function (root) {
  "use strict";
  const T = root.LedgerTools || (typeof require !== "undefined" ? require("./tools.js") : null);

  const ASSETS = { stock: { mean: 0.07, vol: 0.16 }, bond: { mean: 0.03, vol: 0.06 }, cash: { mean: 0.015, vol: 0.005 } };
  const CORR = [[1, 0.1, 0.0], [0.1, 1, 0.2], [0.0, 0.2, 1]];

  // ---------------- 逐年現金流 ----------------
  // p: { age, workStart, workEnd, endAge, salary, salaryGrowth, bonusMonths, preWorkNet, living, retireNeed,
  //      pension, inflation, emergencyMonths, goals: [...], policies: [...], stress: {...} }
  function cashflows(p) {
    const n = p.endAge - p.age, inf = p.inflation, s = p.stress || {};
    const income = new Float64Array(n), spend = new Float64Array(n), goal = new Float64Array(n), reserve = new Float64Array(n);
    const rows = [];
    for (let t = 0; t < n; t++) {
      const a = p.age + t, px = Math.pow(1 + inf, t);
      let inc = 0, exp = 0;
      if (a < p.workStart) {
        inc = Math.max(p.preWorkNet, 0) * 12 * px; exp = Math.max(-p.preWorkNet, 0) * 12 * px;
      } else if (a < p.workEnd) {
        const start = p.salary * Math.pow(1 + inf, Math.max(p.workStart - p.age, 0));   // 起薪換成開始工作那年的名目
        let sal = start * Math.pow(1 + p.salaryGrowth, a - Math.max(p.workStart, p.age)) * (12 + p.bonusMonths);
        if (s.jobLossAge === a) sal *= 0.5;                                              // 失業 6 個月
        inc = sal; exp = p.living * 12 * px;
      } else {
        inc = p.pension * 12 * px; exp = p.retireNeed * 12 * px;
      }
      // 保險保費
      let prem = 0;
      for (const q of p.policies || []) {
        if (!q.active) continue;
        const k = a - q.startAge;
        if (k >= 0 && k < q.payYears) prem += q.annualPremium;
      }
      exp += prem;
      // 人生目標
      let g = 0;
      for (const go of p.goals || []) {
        if (!go.enabled) continue;
        const age0 = go.targetAge + (go.delay || 0);
        const price = go.amount * Math.pow(1 + (go.growth ?? inf), age0 - p.age);
        if (go.method === "loan") {
          const rate = go.loanRate + (s.rateUp || 0);
          const pay = T.pmt(rate / 12, go.loanYears * 12, price * (1 - go.downRatio)) * 12;
          if (a === age0) g += price * go.downRatio;
          if (a >= age0 && a < age0 + go.loanYears) g += pay;
        } else if (a === age0) g += price;
      }
      income[t] = inc; spend[t] = exp; goal[t] = g;
      reserve[t] = a < p.workEnd ? p.emergencyMonths * p.living * px : 0;
      rows.push({ age: a, income: inc, spend: exp, premium: prem, goal: g, net: inc - exp - g });
    }
    return { n, income, spend, goal, reserve, rows };
  }

  // 固定報酬率下：每年先支出，再成長，最後加上收入（簡化：收支都在年中結算的近似）
  function runConstant(p, cf, r) {
    let w = p.assets;
    for (let t = 0; t < cf.n; t++) {
      w += cf.income[t] - cf.spend[t] - cf.goal[t];
      if (w < 0) return { ok: false, w, failAge: p.age + t };
      const inv = Math.max(w - cf.reserve[t], 0);
      w = inv * (1 + r) + (w - inv) * (1 + ASSETS.cash.mean);
    }
    return { ok: true, w };
  }

  function requiredReturn(p, cf) {
    cf = cf || cashflows(p);
    let lo = -0.05, hi = 0.25;
    if (runConstant(p, cf, lo).ok) return { r: null, easy: true };
    if (!runConstant(p, cf, hi).ok) return { r: null, impossible: true, failAge: runConstant(p, cf, 0.07).failAge };
    for (let i = 0; i < 50; i++) { const m = (lo + hi) / 2; runConstant(p, cf, m).ok ? (hi = m) : (lo = m); }
    return { r: hi, real: (1 + hi) / (1 + p.inflation) - 1 };
  }

  // ---------------- 蒙地卡羅 ----------------
  function rng(seed) {
    let a = seed >>> 0, spare = null;
    const u = () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
    return () => {
      if (spare !== null) { const s = spare; spare = null; return s; }
      let x = 0; while (x === 0) x = u(); const y = u(), r = Math.sqrt(-2 * Math.log(x));
      spare = r * Math.sin(2 * Math.PI * y); return r * Math.cos(2 * Math.PI * y);
    };
  }
  function chol(A) {
    const L = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
    for (let i = 0; i < 3; i++) for (let j = 0; j <= i; j++) {
      let s = A[i][j]; for (let k = 0; k < j; k++) s -= L[i][k] * L[j][k];
      L[i][j] = i === j ? Math.sqrt(s) : s / L[j][j];
    }
    return L;
  }
  // 產生一次「各資產報酬」的隨機抽樣，之後所有情境共用（同一組隨機數，比較才公平）
  function draws(nPaths, nYears, seed) {
    const z = rng(seed || 7), L = chol(CORR), keys = ["stock", "bond", "cash"];
    const sl = keys.map((k) => Math.sqrt(Math.log(1 + Math.pow(ASSETS[k].vol / (1 + ASSETS[k].mean), 2))));
    const ml = keys.map((k, i) => Math.log(1 + ASSETS[k].mean) - sl[i] * sl[i] / 2);
    const out = { stock: new Float64Array(nPaths * nYears), bond: new Float64Array(nPaths * nYears), cash: new Float64Array(nPaths * nYears), nPaths, nYears };
    for (let i = 0; i < nPaths * nYears; i++) {
      const e = [z(), z(), z()];
      keys.forEach((k, j) => { out[k][i] = Math.exp(ml[j] + sl[j] * (L[j][0] * e[0] + L[j][1] * e[1] + L[j][2] * e[2])) - 1; });
    }
    return out;
  }
  function simulate(p, cf, D, keepPath) {
    const nP = D.nPaths, nY = cf.n, ws = p.wStock, wb = p.wBond, wc = Math.max(0, 1 - ws - wb);
    const retireT = p.workEnd - p.age, crashT = p.stress && p.stress.crashAtRetire ? retireT : -1;
    let ok = 0; const paths = keepPath ? new Float64Array(nP * (nY + 1)) : null, fails = [];
    for (let i = 0; i < nP; i++) {
      let w = p.assets, alive = true;
      if (paths) paths[i * (nY + 1)] = w;
      for (let t = 0; t < nY; t++) {
        if (alive) {
          w += cf.income[t] - cf.spend[t] - cf.goal[t];
          if (w < 0) { alive = false; fails.push(p.age + t); w = 0; }
          else {
            const k = i * D.nYears + Math.min(t, D.nYears - 1);
            const rs = t === crashT ? -0.30 : D.stock[k];
            const port = ws * rs + wb * D.bond[k] + wc * D.cash[k];
            const inv = Math.max(w - cf.reserve[t], 0);
            w = inv * (1 + port) + (w - inv) * (1 + D.cash[k]);
          }
        }
        if (paths) paths[i * (nY + 1) + t + 1] = w;
      }
      if (alive) ok++;
    }
    return { success: ok / nP, paths, fails };
  }
  function pct(sorted, q) { const i = (sorted.length - 1) * q / 100, lo = Math.floor(i), hi = Math.ceil(i); return sorted[lo] + (sorted[hi] - sorted[lo]) * (i - lo); }
  function bands(p, sim, nY, nP) {
    const out = { p10: [], p50: [], p90: [], p10r: [], p50r: [], p90r: [] }, col = new Float64Array(nP);
    for (let t = 0; t <= nY; t++) {
      for (let i = 0; i < nP; i++) col[i] = sim.paths[i * (nY + 1) + t];
      const s = Array.from(col).sort((a, b) => a - b), d = Math.pow(1 + p.inflation, t);
      const a = pct(s, 10), b = pct(s, 50), c = pct(s, 90);
      out.p10.push(a); out.p50.push(b); out.p90.push(c); out.p10r.push(a / d); out.p50r.push(b / d); out.p90r.push(c / d);
    }
    return out;
  }

  // 達到目標成功率需要「每月多存多少」（把生活支出往下調，等同每月多存）
  function extraSavingFor(p, D, target) {
    const rate = (x) => simulate(Object.assign({}, p, { living: p.living - x }), cashflows(Object.assign({}, p, { living: p.living - x })), D, false).success;
    if (rate(0) >= target) return 0;
    let lo = 0, hi = Math.max(p.living, 1);
    if (rate(hi) < target) return null;
    for (let i = 0; i < 18; i++) { const m = (lo + hi) / 2; rate(m) >= target ? (hi = m) : (lo = m); }
    return Math.ceil(hi / 100) * 100;
  }

  // ---------------- 一次跑完整份規劃 ----------------
  function analyze(p, opts) {
    opts = opts || {};
    const nPaths = opts.paths || 3000, nY = p.endAge - p.age;
    const D = draws(nPaths, nY, opts.seed || 7);
    const exp = (() => {
      const w = [p.wStock, p.wBond, Math.max(0, 1 - p.wStock - p.wBond)], k = ["stock", "bond", "cash"];
      let m = 0, v = 0;
      for (let i = 0; i < 3; i++) { m += w[i] * ASSETS[k[i]].mean; for (let j = 0; j < 3; j++) v += w[i] * w[j] * CORR[i][j] * ASSETS[k[i]].vol * ASSETS[k[j]].vol; }
      return { mean: m, vol: Math.sqrt(v), geometric: m - v / 2 };
    })();

    // 各收入情境
    const scenarios = p.salaries.map((sal) => {
      const q = Object.assign({}, p, { salary: sal }), cf = cashflows(q), sim = simulate(q, cf, D, false);
      return { salary: sal, req: requiredReturn(q, cf), success: sim.success };
    });

    // 選定情境的細節
    const q = Object.assign({}, p, { salary: p.chosenSalary }), cf = cashflows(q);
    const sim = simulate(q, cf, D, true), bd = bands(q, sim, nY, nPaths);
    const retireT = q.workEnd - q.age;
    const fails = sim.fails.sort((a, b) => a - b);

    // 目標取捨：拿掉、延後 3 年、延後 5 年
    const tradeoffs = (q.goals || []).filter((g) => g.enabled).map((g) => {
      const run = (mod) => { const gs = q.goals.map((x) => (x === g ? Object.assign({}, x, mod) : x)); const r = Object.assign({}, q, { goals: gs }); return simulate(r, cashflows(r), D, false).success; };
      return { id: g.id, name: g.name, without: run({ enabled: false }), delay3: run({ delay: 3 }), delay5: run({ delay: 5 }) };
    });

    // 壓力測試
    const stressRun = (s) => { const r = Object.assign({}, q, { stress: s }); return simulate(r, cashflows(r), D, false).success; };
    const jobAge = Math.min(Math.max(q.workStart, q.age) + 5, q.workEnd - 1);
    const stress = [
      { name: `${jobAge} 歲失業 6 個月`, success: stressRun({ jobLossAge: jobAge }) },
      { name: "房貸／車貸利率上升 1%", success: stressRun({ rateUp: 0.01 }) },
      { name: "退休第一年股市跌 30%", success: stressRun({ crashAtRetire: true }) },
    ];

    // 緊急預備金
    const emergencyTarget = q.emergencyMonths * q.living;
    let emergencyAge = null;
    if (q.assets >= emergencyTarget) emergencyAge = q.age;
    else { let w = q.assets; for (let t = 0; t < cf.n && emergencyAge === null; t++) { w += cf.rows[t].net; if (w >= cf.reserve[t]) emergencyAge = q.age + t + 1; } }

    return {
      expectation: exp, scenarios,
      chosen: {
        salary: q.salary, success: sim.success, req: requiredReturn(q, cf), bands: bd,
        ages: Array.from({ length: nY + 1 }, (_, t) => q.age + t),
        atRetire: { p10: bd.p10r[retireT], p50: bd.p50r[retireT], p90: bd.p90r[retireT] },
        medianFailAge: fails.length ? pct(fails, 50) : null,
        extraFor80: extraSavingFor(q, D, 0.8),
        rows: cf.rows,
      },
      tradeoffs, stress, emergency: { target: emergencyTarget, have: Math.min(q.assets, emergencyTarget), age: emergencyAge },
    };
  }

  // 由資料庫的設定、目標、保單組出引擎的輸入
  function fromDb(profile, goals, policies, assets, nowYear) {
    const age = nowYear - profile.birth_year;
    const freq = { year: 1, half: 2, quarter: 4, month: 12 };
    return {
      age, workStart: profile.work_start_age, workEnd: profile.work_end_age, endAge: profile.end_age,
      salaries: (profile.salary_scenarios || []).map(Number), chosenSalary: Number(profile.chosen_salary), salary: Number(profile.chosen_salary),
      salaryGrowth: Number(profile.salary_growth), bonusMonths: Number(profile.bonus_months),
      preWorkNet: Number(profile.pre_work_net_month), living: Number(profile.living_month),
      retireNeed: Number(profile.retire_need_month), pension: Number(profile.pension_month),
      inflation: Number(profile.inflation), wStock: Number(profile.w_stock), wBond: Number(profile.w_bond),
      emergencyMonths: Number(profile.emergency_months),
      assets: profile.assets_override != null ? Number(profile.assets_override) : assets,
      goals: (goals || []).map((g) => ({ id: g.id, name: g.name, kind: g.kind, enabled: g.enabled, targetAge: g.target_age, amount: Number(g.amount),
        method: g.method, downRatio: Number(g.down_ratio), loanYears: g.loan_years, loanRate: Number(g.loan_rate), growth: g.growth == null ? null : Number(g.growth) })),
      policies: (policies || []).map((x) => ({ active: x.active, annualPremium: Number(x.premium) * (freq[x.pay_freq] || 1),
        startAge: Number(String(x.start_date).slice(0, 4)) - profile.birth_year, payYears: x.pay_years })),
    };
  }

  root.LedgerPlan = { cashflows, requiredReturn, analyze, fromDb, ASSETS };
  if (typeof module !== "undefined") module.exports = root.LedgerPlan;
})(typeof window !== "undefined" ? window : globalThis);
