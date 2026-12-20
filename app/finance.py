"""貨幣時間價值計算器

慣例（和 Excel 相同）：
    rate  = 每期利率（年利率 3% 按月計 → 0.03/12）
    nper  = 期數
    when  = 0 期末付款（一般貸款、定期定額）；1 期初付款
金額一律回傳正數（Excel 的 PV/PMT 會用負號表示現金流出，這裡不用，比較直覺）。
"""
from __future__ import annotations

import math


def pv(rate: float, nper: int, pmt: float = 0.0, fv: float = 0.0, when: int = 0) -> float:
    """現值：未來每期收到 pmt、到期再收到 fv，今天值多少。

    例：每月領 2 萬、領 25 年、年報酬 4% → pv(0.04/12, 300, 20000)
    """
    if rate == 0:
        return pmt * nper + fv
    disc = (1 + rate) ** -nper
    annuity = pmt * (1 - disc) / rate * (1 + rate * when)
    return annuity + fv * disc


def fv(rate: float, nper: int, pmt: float = 0.0, pv_: float = 0.0, when: int = 0) -> float:
    """終值：今天投入 pv_，之後每期再投入 pmt，到期會累積多少。"""
    if rate == 0:
        return pv_ + pmt * nper
    g = (1 + rate) ** nper
    return pv_ * g + pmt * (g - 1) / rate * (1 + rate * when)


def pmt(rate: float, nper: int, pv_: float = 0.0, fv_: float = 0.0, when: int = 0) -> float:
    """每期付款：
    - 貸款：借 pv_，nper 期還清，每期要付多少（本息平均攤還）
    - 存錢：nper 期後想存到 fv_，每期要存多少
    兩者可同時給（例如貸款到期還有尾款）。
    """
    if nper <= 0:
        raise ValueError("期數必須大於 0")
    if rate == 0:
        return (pv_ + fv_) / nper
    g = (1 + rate) ** nper
    return (pv_ * g * rate + fv_ * rate) / ((g - 1) * (1 + rate * when))


def nper(rate: float, pmt_: float, pv_: float) -> float:
    """還款期數：借 pv_、每期付 pmt_，要幾期才還得完。"""
    if rate == 0:
        return pv_ / pmt_
    if pmt_ <= pv_ * rate:
        raise ValueError("每期付款低於利息，永遠還不完")
    return -math.log(1 - pv_ * rate / pmt_) / math.log(1 + rate)


def effective_annual_rate(nominal: float, periods: int = 12) -> float:
    """名目年利率換算有效年利率。"""
    return (1 + nominal / periods) ** periods - 1


def loan_schedule(principal: float, annual_rate: float, years: int,
                  method: str = "annuity", grace_years: int = 0) -> list[dict]:
    """房貸／信貸攤還表（按月）。

    method:
      "annuity"   本息平均攤還：每月付款固定（台灣房貸最常見）
      "principal" 本金平均攤還：每月本金固定，前期付比較多、總利息較少
    grace_years：寬限期年數，寬限期內只繳利息（期間計入總年限）。
    """
    r = annual_rate / 12
    n_total = years * 12
    n_grace = grace_years * 12
    n_pay = n_total - n_grace
    if n_pay <= 0:
        raise ValueError("寬限期不能大於等於貸款年限")

    rows, bal = [], float(principal)
    fixed_pmt = pmt(r, n_pay, principal) if method == "annuity" else None
    fixed_principal = principal / n_pay
    for k in range(1, n_total + 1):
        interest = bal * r
        if k <= n_grace:
            principal_part = 0.0
        elif method == "annuity":
            principal_part = fixed_pmt - interest
        else:
            principal_part = fixed_principal
        if k == n_total:
            principal_part = bal  # 最後一期把尾差還清
        payment = principal_part + interest
        bal -= principal_part
        rows.append({"month": k, "payment": payment, "principal": principal_part,
                     "interest": interest, "balance": max(bal, 0.0)})
    return rows


def loan_summary(principal: float, annual_rate: float, years: int,
                 method: str = "annuity", grace_years: int = 0) -> dict:
    s = loan_schedule(principal, annual_rate, years, method, grace_years)
    after_grace = s[grace_years * 12] if grace_years else s[0]
    return {
        "first_payment": s[0]["payment"],
        "payment_after_grace": after_grace["payment"],
        "last_payment": s[-1]["payment"],
        "total_interest": sum(x["interest"] for x in s),
        "total_paid": sum(x["payment"] for x in s),
        "schedule": s,
    }
