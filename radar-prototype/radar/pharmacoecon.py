"""Фармакоэкономические формулы из кейса организаторов (разделы «Методы вычислений», кейсы 2-4)."""


def cagr(n_end, n_start, years):
    """CAGR = (N_end / N_start)^(1/t) - 1. При нулевой базе, единственном наблюдении или t<=0 не рассчитывается (None)."""
    if n_start in (None, 0) or n_end is None or years is None or years <= 0:
        return None
    return (n_end / n_start) ** (1 / years) - 1


def cer(cost, effect):
    """CER = затраты / эффект (на пациента, общий горизонт, одна единица эффекта)."""
    if not effect:
        return None
    return cost / effect


def icer(cost_new, cost_old, eff_new, eff_old):
    """ICER = (затраты новой - затраты сравнения) / (эффект новой - эффект сравнения).
    При нулевой разнице эффектов возвращается разность затрат отдельно (по кейсу)."""
    d_cost, d_eff = cost_new - cost_old, eff_new - eff_old
    if d_eff == 0:
        return {"icer": None, "delta_cost": d_cost, "delta_effect": 0, "note": "разность эффектов равна нулю: показана только разность затрат"}
    return {"icer": d_cost / d_eff, "delta_cost": d_cost, "delta_effect": d_eff, "note": ""}


def qaly(time_pf, util_pf, time_pd, util_pd, ae_loss=0.0):
    """QALY = время без прогрессирования x utility + время после x utility - потери из-за НЯ."""
    return time_pf * util_pf + time_pd * util_pd - ae_loss


def screening_chain(n_eligible, share_access, share_treated, months_per_patient, packs_per_month, price):
    """Учебная цепочка кейса: подходящие -> получат -> упаковки -> выручка."""
    treated = n_eligible * share_access * share_treated
    packs = treated * months_per_patient * packs_per_month
    return {"treated": treated, "packs": packs, "revenue": packs * price}


def genetic_funnel(n_cohort, share_tested, share_variant, share_clinical, share_start):
    """Пример кейса 2: тестирование -> вариант -> критерии -> старт."""
    detected = n_cohort * share_tested * share_variant
    eligible = detected * share_clinical
    return {"detected": detected, "eligible": eligible, "starts": eligible * share_start}


def patient_cycles(starts, retention):
    """Пациенто-циклы: сумма starts * доля продолжающих на начало цикла k. retention[0] = 1.0."""
    return sum(starts * r for r in retention)


def ltv(retention, volume_per_cycle, net_price):
    """LTV = сумма по циклам: доля продолжающих x объём продукта x чистая цена."""
    return sum(r * volume_per_cycle * net_price for r in retention)
