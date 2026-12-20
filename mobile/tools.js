// 計算工具（純函式，手機頁面與測試共用）：年金計算、房貸攤還、退休設算、蒙地卡羅
// 公式與 app/finance.py、app/retirement.py 相同。
(function (root) {
  "use strict";

  // ---------------- 貨幣時間價值 ----------------
  function pv(rate, nper, pmt, fv, when) {
    fv = fv || 0; when = when || 0;
    if (rate === 0) return pmt * nper + fv;
    const disc = Math.pow(1 + rate, -nper);
    return pmt * (1 - disc) / rate * (1 + rate * when) + fv * disc;
  }
  function fv(rate, nper, pmt, pv0, when) {
    pv0 = pv0 || 0; when = when || 0;
    if (rate === 0) return pv0 + pmt * nper;
    const g = Math.pow(1 + rate, nper);
    return pv0 * g + pmt * (g - 1) / rate * (1 + rate * when);
  }
  function pmt(rate, nper, pv0, fv0, when) {
    pv0 = pv0 || 0; fv0 = fv0 || 0; when = when || 0;
    if (nper <= 0) throw new Error("期數必須大於 0");
    if (rate === 0) return (pv0 + fv0) / nper;
    const g = Math.pow(1 + rate, nper);
    return (pv0 * g * rate + fv0 * rate) / ((g - 1) * (1 + rate * when));
  }
  function loanSummary(principal, annualRate, years, method, graceYears) {
    const r = annualRate / 12, nTotal = Math.round(years * 12), nGrace = Math.round((graceYears || 0) * 12);
    const nPay = nTotal - nGrace;
    if (nPay <= 0) throw new Error("寬限期不能大於等於貸款年限");
    const fixed = method === "annuity" ? pmt(r, nPay, principal) : null;
    const fixedP = principal / nPay;
    let bal = principal, totalInterest = 0, first = 0, afterGrace = 0, last = 0;
    for (let k = 1; k <= nTotal; k++) {
      const interest = bal * r;
      let p = k <= nGrace ? 0 : (method === "annuity" ? fixed - interest : fixedP);
      if (k === nTotal) p = bal;
      const pay = p + interest;
      bal -= p; totalInterest += interest;
      if (k === 1) first = pay;
      if (k === nGrace + 1) afterGrace = pay;
      last = pay;
    }
    return { first, afterGrace, last, totalInterest, totalPaid: principal + totalInterest };
  }

  // ---------------- 退休 ----------------
  const ASSETS = {
    stock: { name: "股票", mean: 0.07, vol: 0.16 },
    bond: { name: "債券", mean: 0.03, vol: 0.06 },
    cash: { name: "現金", mean: 0.015, vol: 0.005 },
  };
  const ORDER = ["stock", "bond", "cash"];
  const CORR = [[1, 0.1, 0.0], [0.1, 1, 0.2], [0.0, 0.2, 1]];

  function cashflows(p) {
    const yr = Math.max(p.retireAge - p.age, 0), yn = Math.max(p.endAge - p.retireAge, 0);
    const gap = Math.max(p.retireIncome - p.pension, 0);
    const c = [], w = [];
    for (let t = 0; t < yr + yn; t++) {
      c.push(t < yr ? p.saving * 12 * Math.pow(1 + p.savingGrowth, t) : 0);
      w.push(t >= yr ? gap * 12 * Math.pow(1 + p.inflation, t) : 0);
    }
    return { c, w, yr, yn, gap };
  }
  function runConstant(p, r) {
    const { c, w, yr } = cashflows(p);
    let x = p.assets;
    for (let t = 0; t < c.length; t++) {
      x -= w[t];
      if (x < 0) return -1;
      x = x * (1 + r) + c[t];
    }
    return x;
  }
  function requiredReturn(p) {
    let lo = -0.05, hi = 0.30;
    const { yr, yn, gap } = cashflows(p);
    const res = { gapToday: gap, gapAtRetire: gap * Math.pow(1 + p.inflation, yr) };
    if (runConstant(p, lo) >= 0) return Object.assign(res, { r: null, note: "就算年報酬 −5% 也足夠：目前的儲蓄已能支撐退休目標。" });
    if (runConstant(p, hi) < 0) return Object.assign(res, { r: null, note: "年報酬 30% 都不夠：需要多存、延後退休或降低退休支出。" });
    for (let i = 0; i < 60; i++) {
      const mid = (lo + hi) / 2;
      if (runConstant(p, mid) >= 0) hi = mid; else lo = mid;
    }
    const r = hi, g = p.inflation, first = res.gapAtRetire * 12;
    const egg = yn === 0 ? 0 : Math.abs(r - g) < 1e-9 ? first * yn
      : first * (1 - Math.pow((1 + g) / (1 + r), yn)) / (r - g) * (1 + r);
    return Object.assign(res, { r, real: (1 + r) / (1 + g) - 1, nestEgg: egg, nestEggToday: egg / Math.pow(1 + g, yr), note: "" });
  }

  function weightsOf(p) {
    const w = ORDER.map((k) => p.weights[k] || 0);
    const s = w.reduce((a, b) => a + b, 0) || 1;
    return w.map((x) => x / s);
  }
  function expectation(p) {
    const w = weightsOf(p), a = p.assets_ || ASSETS;
    const mu = ORDER.map((k) => a[k].mean), sd = ORDER.map((k) => a[k].vol);
    let m = 0, v = 0;
    for (let i = 0; i < 3; i++) { m += w[i] * mu[i]; for (let j = 0; j < 3; j++) v += w[i] * w[j] * CORR[i][j] * sd[i] * sd[j]; }
    v = Math.sqrt(v);
    return { mean: m, vol: v, geometric: m - v * v / 2 };
  }
  function cholesky3(A) {
    const L = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
    for (let i = 0; i < 3; i++) for (let j = 0; j <= i; j++) {
      let s = A[i][j];
      for (let k = 0; k < j; k++) s -= L[i][k] * L[j][k];
      L[i][j] = i === j ? Math.sqrt(s) : s / L[j][j];
    }
    return L;
  }
  function rng(seed) { // mulberry32 + Box-Muller
    let a = seed >>> 0, spare = null;
    const u = () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
    return () => {
      if (spare !== null) { const s = spare; spare = null; return s; }
      let x = 0, y = 0; while (x === 0) x = u(); y = u();
      const r = Math.sqrt(-2 * Math.log(x)); spare = r * Math.sin(2 * Math.PI * y); return r * Math.cos(2 * Math.PI * y);
    };
  }
  function simulateReturns(p, nPaths, nYears, seed) {
    const w = weightsOf(p), a = p.assets_ || ASSETS, L = cholesky3(CORR), z = rng(seed || 42);
    const m = ORDER.map((k) => a[k].mean), s = ORDER.map((k) => a[k].vol);
    const sl = s.map((x, i) => Math.sqrt(Math.log(1 + Math.pow(x / (1 + m[i]), 2))));
    const ml = m.map((x, i) => Math.log(1 + x) - sl[i] * sl[i] / 2);
    const out = new Float64Array(nPaths * nYears);
    for (let i = 0; i < nPaths * nYears; i++) {
      const e = [z(), z(), z()];
      let r = 0;
      for (let k = 0; k < 3; k++) {
        const c = L[k][0] * e[0] + L[k][1] * e[1] + L[k][2] * e[2];
        r += w[k] * (Math.exp(ml[k] + sl[k] * c) - 1);
      }
      out[i] = r;
    }
    return out;
  }
  function runPaths(p, R, nPaths, nYears, keepWealth) {
    const { c, w } = cashflows(p);
    const wealth = keepWealth ? new Float64Array(nPaths * (nYears + 1)) : null;
    const dep = new Int16Array(nPaths).fill(-1);
    let ok = 0;
    for (let i = 0; i < nPaths; i++) {
      let x = p.assets, alive = true;
      if (wealth) wealth[i * (nYears + 1)] = x;
      for (let t = 0; t < nYears; t++) {
        if (alive) {
          x -= w[t];
          if (x < 0) { alive = false; dep[i] = t; x = 0; } else x = x * (1 + R[i * nYears + t]) + c[t];
        }
        if (wealth) wealth[i * (nYears + 1) + t + 1] = x;
      }
      if (alive) ok++;
    }
    return { success: ok / nPaths, wealth, dep };
  }
  function percentile(sorted, q) {
    const idx = (sorted.length - 1) * q / 100, lo = Math.floor(idx), hi = Math.ceil(idx);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (idx - lo);
  }
  function monteCarlo(p, opts) {
    opts = opts || {};
    const nPaths = opts.paths || 5000, target = opts.target || 0.8;
    const { yr, yn } = cashflows(p), nYears = yr + yn;
    const R = simulateReturns(p, nPaths, nYears, opts.seed || 42);
    const res = runPaths(p, R, nPaths, nYears, true);
    const qs = [10, 50, 90], bands = { 10: [], 50: [], 90: [] }, col = new Float64Array(nPaths);
    for (let t = 0; t <= nYears; t++) {
      const defl = Math.pow(1 + p.inflation, t);
      for (let i = 0; i < nPaths; i++) col[i] = res.wealth[i * (nYears + 1) + t] / defl;
      const s = Array.from(col).sort((a, b) => a - b);
      qs.forEach((q) => bands[q].push(percentile(s, q)));
    }
    const fails = Array.from(res.dep).filter((d) => d >= 0).map((d) => p.age + d).sort((a, b) => a - b);
    // 達到目標成功率所需的每月投入（同一組隨機報酬）
    const rate = (saving) => runPaths(Object.assign({}, p, { saving }), R, nPaths, nYears, false).success;
    let need = null, lo = 0, hi = Math.max(p.saving, 1000);
    if (rate(0) >= target) need = 0;
    else {
      let k = 0; while (rate(hi) < target && k++ < 20) hi *= 2;
      if (k <= 20) { for (let i = 0; i < 30; i++) { const mid = (lo + hi) / 2; if (rate(mid) >= target) hi = mid; else lo = mid; } need = Math.ceil(hi / 100) * 100; }
    }
    return {
      success: res.success, ages: Array.from({ length: nYears + 1 }, (_, t) => p.age + t), bands,
      atRetire: { 10: bands[10][yr], 50: bands[50][yr], 90: bands[90][yr] },
      medianDepletionAge: fails.length ? percentile(fails, 50) : null,
      savingForTarget: need, target, expectation: expectation(p),
    };
  }

  root.LedgerTools = { pv, fv, pmt, loanSummary, requiredReturn, monteCarlo, expectation, ASSETS };
  if (typeof module !== "undefined") module.exports = root.LedgerTools;
})(typeof window !== "undefined" ? window : globalThis);
