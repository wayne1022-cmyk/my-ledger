"""退休設算：反推需要的報酬率＋蒙地卡羅模擬

模型（年為單位、名目金額）：
  退休前：每年底投入「每月投入 × 12」，投入金額每年成長 saving_growth。
  退休後：每年初提領「(期望月收入 − 其他月收入) × 12」，金額隨通膨成長。
  資產活到 end_age 都沒有變負數 = 成功。

報酬率假設（DEFAULT_ASSETS）只是常見的長期參考值，不是預測，請依自己的看法調整。
本工具只是個人規劃試算，不構成投資建議。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# 名目年化：期望報酬、波動度
DEFAULT_ASSETS = {
    "stock": {"name": "股票（全球股市）", "mean": 0.07, "vol": 0.16},
    "bond":  {"name": "債券（投資等級）", "mean": 0.03, "vol": 0.06},
    "cash":  {"name": "現金／定存",       "mean": 0.015, "vol": 0.005},
}
DEFAULT_CORR = {("stock", "bond"): 0.1, ("stock", "cash"): 0.0, ("bond", "cash"): 0.2}
ORDER = ("stock", "bond", "cash")


@dataclass
class Plan:
    age: int = 22
    retire_age: int = 65
    end_age: int = 90                 # 規劃活到幾歲
    assets: float = 0.0               # 目前可投資資產
    monthly_saving: float = 5000.0    # 退休前每月投入（今日幣值）
    saving_growth: float = 0.02       # 投入金額每年成長（加薪）
    retire_monthly_income: float = 40000.0   # 退休後每月「應有收入」（今日幣值）
    pension_monthly: float = 15000.0         # 退休後其他每月收入：勞保年金、勞退月領（今日幣值）
    inflation: float = 0.02
    weights: dict = field(default_factory=lambda: {"stock": 0.6, "bond": 0.3, "cash": 0.1})
    assets_assumption: dict = field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_ASSETS.items()})

    @property
    def years_to_retire(self) -> int:
        return max(self.retire_age - self.age, 0)

    @property
    def years_in_retirement(self) -> int:
        return max(self.end_age - self.retire_age, 0)

    @property
    def monthly_gap_today(self) -> float:
        """退休後每月要由投資補足的缺口（今日幣值）。"""
        return max(self.retire_monthly_income - self.pension_monthly, 0.0)


# ---------------------------------------------------------------------
# 現金流
# ---------------------------------------------------------------------

def _cashflows(p: Plan) -> tuple[np.ndarray, np.ndarray]:
    """每年的投入（正）與提領（正）序列，長度 = 總年數。"""
    n = p.years_to_retire + p.years_in_retirement
    contrib = np.zeros(n)
    withdraw = np.zeros(n)
    for t in range(n):
        if t < p.years_to_retire:
            contrib[t] = p.monthly_saving * 12 * (1 + p.saving_growth) ** t
        else:
            withdraw[t] = p.monthly_gap_today * 12 * (1 + p.inflation) ** t
    return contrib, withdraw


def _run_constant(p: Plan, r: float) -> tuple[float, float]:
    """固定報酬率 r 下的（退休時資產, 期末資產）。"""
    contrib, withdraw = _cashflows(p)
    w, at_retire = p.assets, p.assets
    for t in range(len(contrib)):
        if t == p.years_to_retire:
            at_retire = w
        w -= withdraw[t]
        if w < 0:
            return at_retire, -1.0
        w = w * (1 + r) + contrib[t]
    if p.years_in_retirement == 0:
        at_retire = w
    return at_retire, w


def required_return(p: Plan) -> dict:
    """反推：每年至少要多少名目報酬率，資產才撐得到 end_age。"""
    lo, hi = -0.05, 0.30
    if _run_constant(p, lo)[1] >= 0:
        r = None
        note = "就算年報酬 −5% 也足夠：目前的儲蓄已經能支撐退休目標。"
    elif _run_constant(p, hi)[1] < 0:
        r = None
        note = "年報酬 30% 都不夠：目標不切實際，需要多存、延後退休或降低退休支出。"
    else:
        for _ in range(60):
            mid = (lo + hi) / 2
            if _run_constant(p, mid)[1] >= 0:
                hi = mid
            else:
                lo = mid
        r = hi
        note = ""
    target_r = r if r is not None else 0.04
    nest_egg = _nest_egg(p, target_r)
    return {
        "required_return": r,
        "real_required_return": None if r is None else (1 + r) / (1 + p.inflation) - 1,
        "note": note,
        "nest_egg": nest_egg,                       # 退休當年需要的資產（名目）
        "nest_egg_today": nest_egg / (1 + p.inflation) ** p.years_to_retire,
        "monthly_gap_at_retire": p.monthly_gap_today * (1 + p.inflation) ** p.years_to_retire,
    }


def _nest_egg(p: Plan, r: float) -> float:
    """退休時需要的資產：退休後每年提領的現值（成長型年金、期初）。"""
    first = p.monthly_gap_today * 12 * (1 + p.inflation) ** p.years_to_retire
    n, g = p.years_in_retirement, p.inflation
    if n == 0:
        return 0.0
    if abs(r - g) < 1e-9:
        return first * n
    return first * (1 - ((1 + g) / (1 + r)) ** n) / (r - g) * (1 + r)


def portfolio_expectation(p: Plan) -> dict:
    w = np.array([p.weights.get(k, 0) for k in ORDER], dtype=float)
    w = w / w.sum()
    mu = np.array([p.assets_assumption[k]["mean"] for k in ORDER])
    sd = np.array([p.assets_assumption[k]["vol"] for k in ORDER])
    cov = _corr_matrix() * np.outer(sd, sd)
    m = float(w @ mu)
    v = float(np.sqrt(w @ cov @ w))
    return {"mean": m, "vol": v, "geometric": m - v * v / 2}


def _corr_matrix() -> np.ndarray:
    c = np.eye(3)
    for (a, b), rho in DEFAULT_CORR.items():
        i, j = ORDER.index(a), ORDER.index(b)
        c[i, j] = c[j, i] = rho
    return c


# ---------------------------------------------------------------------
# 蒙地卡羅
# ---------------------------------------------------------------------

def _simulate_returns(p: Plan, n_paths: int, n_years: int, seed: int) -> np.ndarray:
    """每條路徑每年的投資組合報酬（每年再平衡）。各資產報酬為相關的對數常態。"""
    rng = np.random.default_rng(seed)
    w = np.array([p.weights.get(k, 0) for k in ORDER], dtype=float)
    w = w / w.sum()
    m = np.array([p.assets_assumption[k]["mean"] for k in ORDER])
    s = np.array([p.assets_assumption[k]["vol"] for k in ORDER])
    s_ln = np.sqrt(np.log(1 + (s / (1 + m)) ** 2))
    mu_ln = np.log(1 + m) - s_ln ** 2 / 2
    L = np.linalg.cholesky(_corr_matrix())
    z = rng.standard_normal((n_paths, n_years, 3)) @ L.T
    asset_r = np.exp(mu_ln + s_ln * z) - 1
    return asset_r @ w


def _paths(p: Plan, port_r: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    contrib, withdraw = _cashflows(p)
    n_paths, n_years = port_r.shape
    wealth = np.empty((n_paths, n_years + 1))
    wealth[:, 0] = p.assets
    alive = np.full(n_paths, True)
    depleted_year = np.full(n_paths, -1)
    w = np.full(n_paths, float(p.assets))
    for t in range(n_years):
        w = w - withdraw[t]
        newly = alive & (w < 0)
        depleted_year[newly] = t
        alive &= ~newly
        w = np.where(alive, w * (1 + port_r[:, t]) + contrib[t], 0.0)
        wealth[:, t + 1] = w
    return wealth, depleted_year


def monte_carlo(p: Plan, n_paths: int = 5000, seed: int = 42, target_success: float = 0.8) -> dict:
    n_years = p.years_to_retire + p.years_in_retirement
    port_r = _simulate_returns(p, n_paths, n_years, seed)
    wealth, dep = _paths(p, port_r)
    success = float((dep < 0).mean())

    deflator = (1 + p.inflation) ** np.arange(n_years + 1)
    real = wealth / deflator
    pct = {q: np.percentile(real, q, axis=0) for q in (10, 25, 50, 75, 90)}
    fail_ages = p.age + dep[dep >= 0]

    return {
        "success_rate": success,
        "ages": list(range(p.age, p.age + n_years + 1)),
        "percentiles_real": {q: v.tolist() for q, v in pct.items()},   # 今日幣值
        "at_retire_real": {q: float(pct[q][p.years_to_retire]) for q in pct},
        "median_depletion_age": float(np.median(fail_ages)) if len(fail_ages) else None,
        "saving_for_target": _saving_for_target(p, port_r, target_success),
        "target_success": target_success,
        "expectation": portfolio_expectation(p),
    }


def _saving_for_target(p: Plan, port_r: np.ndarray, target: float) -> float | None:
    """用同一組隨機報酬（common random numbers），二分搜尋達到目標成功率的每月投入。"""
    def rate(saving):
        q = Plan(**{**p.__dict__, "monthly_saving": saving})
        return float((_paths(q, port_r)[1] < 0).mean())

    lo, hi = 0.0, max(p.monthly_saving, 1000.0)
    if rate(lo) >= target:
        return 0.0
    for _ in range(20):
        if rate(hi) >= target:
            break
        hi *= 2
    else:
        return None
    for _ in range(30):
        mid = (lo + hi) / 2
        if rate(mid) >= target:
            hi = mid
        else:
            lo = mid
    return float(np.ceil(hi / 100) * 100)
