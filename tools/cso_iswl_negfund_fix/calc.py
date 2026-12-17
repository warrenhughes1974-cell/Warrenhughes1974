"""QLAdmin monthly ISWL row math, fitted to production rows written after 11/7/2026.

The fit is in the desktop prove report. Short version:

* Death benefit is the greater of the face and the prior fund times the
  IRC 7702 corridor for the attained age. A negative fund is treated as zero
  for this step.
* Net amount at risk discounts that death benefit by one month at the
  policy's guaranteed rate, then subtracts the same floored fund.
* Cost of insurance is that net amount times the monthly rate per thousand.
* Interest is 4.5 percent compound for the actual days since the prior
  monthiversary, on the prior fund plus premium minus expense, cost of
  insurance, and loan. A negative base earns zero. It is not charged as
  debit interest.
* Cash value is stored equal to the account balance, including when negative.
* Expense is the monthly policy fee plus 3.5 percent of the premium.
"""
from __future__ import annotations

# IRC 7702 corridor, percent of cash value. Ages 75-90 are 105.
CORRIDOR = {age: 250 for age in range(0, 41)}
CORRIDOR.update({
    41: 243, 42: 236, 43: 229, 44: 222, 45: 215, 46: 209, 47: 203,
    48: 197, 49: 191, 50: 185, 51: 178, 52: 171, 53: 164, 54: 157,
    55: 150, 56: 146, 57: 142, 58: 138, 59: 134, 60: 130, 61: 128,
    62: 126, 63: 124, 64: 122, 65: 120, 66: 119, 67: 118, 68: 117,
    69: 116, 70: 115, 71: 113, 72: 111, 73: 109, 74: 107,
})
for _age in range(75, 91):
    CORRIDOR[_age] = 105
CORRIDOR.update({91: 104, 92: 103, 93: 102, 94: 101})
for _age in range(95, 121):
    CORRIDOR[_age] = 100

GUAR_RATES = (0.11, 0.09, 0.05, 0.045)
CURRENT_RATE = 0.045
PREMIUM_LOAD = 0.035


def money(value: float) -> float:
    """Cents, half away from zero. Matches the usual money round."""
    sign = 1.0 if value >= 0 else -1.0
    return sign * (int(abs(value) * 100.0 + 0.5 + 1e-8) / 100.0)


def era_rate(issue_yyyymmdd: str) -> float:
    """Guaranteed rate locked from the plan's QuikUint history at issue."""
    text = issue_yyyymmdd or ""
    if text < "19890101":
        return 0.11
    if text < "19990101":
        return 0.09
    if text < "20020101":
        return 0.05
    return CURRENT_RATE


def attained_age(issue_age: int, month_num: int) -> int:
    """Age used for the corridor. Duration is completed years before this month."""
    if month_num <= 0:
        duration = 0
    else:
        duration = (month_num - 1) // 12
    age = issue_age + duration
    if age < 0:
        return 0
    if age > 120:
        return 120
    return age


def coi_duration(month_num: int) -> int:
    """QuikCoi duration. The rate steps up the month after the anniversary."""
    if month_num <= 0:
        return 0
    return (month_num - 1) // 12


def corridor_factor(age: int) -> float:
    return CORRIDOR.get(min(max(age, 0), 120), 100) / 100.0


def death_benefit(face: float, fund: float, age: int) -> float:
    """Level face, or the corridor times the floored fund when that is higher."""
    floored = fund if fund > 0 else 0.0
    corridor_db = money(floored * corridor_factor(age))
    return face if face >= corridor_db else corridor_db


def discount(guar_rate: float) -> float:
    """One-month discount at a compound annual guaranteed rate."""
    return (1.0 + guar_rate) ** (-1.0 / 12.0)


def net_amount_at_risk(db: float, fund: float, guar_rate: float) -> float:
    floored = fund if fund > 0 else 0.0
    nar = money(db * discount(guar_rate) - floored)
    return nar if nar > 0 else 0.0


def cost_of_insurance(nar: float, per_thousand: float) -> float:
    """per_thousand is the monthly rate already. It is not divided by 12."""
    if nar <= 0 or per_thousand <= 0:
        return 0.0
    return money(per_thousand * nar / 1000.0)


def expense(fee: float, premium: float, load: float = PREMIUM_LOAD) -> float:
    return money(fee + money(premium * load))


def monthly_fee(annual_fee: float) -> float:
    if annual_fee <= 0:
        return 0.0
    return money(annual_fee / 12.0)


def interest(base: float, days: int, annual: float = CURRENT_RATE) -> float:
    """4.5 percent compound for the actual days. A negative base earns zero."""
    if days <= 0 or base <= 0.005:
        return 0.0
    factor = (1.0 + annual) ** (days / 365.0) - 1.0
    return money(base * factor)


def ending_balance(prior: float, premium: float, exp: float, coi: float, credited: float, surrender: float) -> float:
    return money(prior + premium - exp - coi + credited - surrender)


def project_month(
    *,
    old_prior: float,
    new_prior: float,
    old_premium: float,
    new_premium: float,
    stored_exp: float,
    stored_db: float,
    stored_nar: float,
    stored_coi: float,
    stored_interest: float,
    loan: float,
    surrender: float,
    stored_sum: float,
    days: int,
    face: float,
    issue_age: int,
    month_num: int,
    guar_rate: float,
    load: float = PREMIUM_LOAD,
) -> dict[str, float]:
    """One month, given the corrected prior and the premium that should be credited.

    When the floored fund does not change, death benefit, net amount at risk,
    and cost of insurance stay at the values QLAdmin already stored. Those
    three do not grow as a fund goes further negative.
    """
    old_fund = old_prior if old_prior > 0 else 0.0
    new_fund = new_prior if new_prior > 0 else 0.0
    age = attained_age(issue_age, month_num)
    fund_moved = abs(new_fund - old_fund) > 0.005

    new_exp = money(stored_exp + money(new_premium * load) - money(old_premium * load))
    if new_exp < 0:
        new_exp = 0.0

    if not fund_moved:
        new_db = stored_db
        new_nar = stored_nar
        new_coi = stored_coi
    else:
        # Absolute amounts at the corrected fund. Matching either the old fund
        # or the corrected fund keeps a second run from applying the move again.
        predicted_old_db = death_benefit(face, old_fund, age)
        predicted_new_db = death_benefit(face, new_fund, age)
        if abs(predicted_old_db - stored_db) <= 0.02 or abs(predicted_new_db - stored_db) <= 0.02:
            new_db = predicted_new_db
        else:
            new_db = stored_db
        predicted_old_nar = net_amount_at_risk(stored_db, old_fund, guar_rate)
        predicted_new_nar = net_amount_at_risk(new_db, new_fund, guar_rate)
        if abs(predicted_old_nar - stored_nar) <= 0.02 or abs(predicted_new_nar - stored_nar) <= 0.02:
            new_nar = predicted_new_nar
        else:
            new_nar = stored_nar
        if stored_nar > 1.0 and stored_coi > 0 and new_nar != stored_nar:
            per_thousand = stored_coi / stored_nar * 1000.0
            new_coi = cost_of_insurance(new_nar, per_thousand)
        else:
            new_coi = stored_coi

    new_base = new_prior + new_premium - new_exp - new_coi - loan
    formula_interest = 0.0 if new_base <= 0.005 else interest(new_base, days)
    base_changed = (
        abs(new_prior - old_prior) > 0.005
        or abs(new_premium - old_premium) > 0.005
        or abs(new_exp - stored_exp) > 0.005
        or abs(new_coi - stored_coi) > 0.005
    )
    if new_base <= 0.005:
        credited = 0.0
    elif not base_changed or abs(formula_interest - stored_interest) <= 0.005:
        credited = stored_interest
    else:
        credited = formula_interest
    balance = ending_balance(new_prior, new_premium, new_exp, new_coi, credited, surrender)
    return {
        "MACCTBAL": balance,
        "MCASHVAL": balance,
        "MPREMIUMS": money(new_premium),
        "MEXP": new_exp,
        "MINT": credited,
        "MDB": money(new_db),
        "MNAR": money(new_nar),
        "MCOI": money(new_coi),
        "MSUMPREM": money(stored_sum + new_premium - old_premium),
    }


def pick_guar_rate(db: float, fund: float, actual_nar: float) -> float | None:
    """Which standard rate reproduces this stored net amount, if one does."""
    if db <= 0:
        return None
    best = None
    for rate in GUAR_RATES:
        pred = net_amount_at_risk(db, fund, rate)
        err = abs(pred - actual_nar)
        if best is None or err < best[0]:
            best = (err, rate)
    if best is None or best[0] > 0.02:
        return None
    return best[1]
