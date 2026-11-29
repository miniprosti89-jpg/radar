"""Помесячная модель потребности и выручки РФ. Все допущения - в таблице model_param (kind=fact|assumption).
Воспроизводимо: одни и те же параметры дают тот же результат; эксперт меняет одно допущение и видит пересчёт."""
import copy

SCENARIOS = ("low", "base", "high")
FUNNEL_STEPS = ["new_patients_year", "share_m1_denovo", "share_tested_pten", "share_pten_deficient",
                "share_eligible", "share_access", "share_prescribed"]
FUNNEL_LABELS = {"new_patients_year": "Впервые взятые на учёт с РПЖ", "share_m1_denovo": "M1 при первичном диагнозе",
                 "share_tested_pten": "С результатом теста PTEN", "share_pten_deficient": "PTEN-дефицитные",
                 "share_eligible": "Соответствуют клиническим критериям", "share_access": "Имеют доступ к терапии",
                 "share_prescribed": "Получат препарат"}


def load_params(con, candidate_id, scenario):
    rows = con.execute("SELECT param, value, kind, unit, source, comment FROM model_param WHERE candidate_id=? AND scenario=?",
                       (candidate_id, scenario)).fetchall()
    return {r["param"]: {"value": r["value"], "kind": r["kind"], "unit": r["unit"], "source": r["source"], "comment": r["comment"]} for r in rows}


def values(params):
    return {k: (v["value"] if isinstance(v, dict) else v) for k, v in params.items()}


def survival(k, median_months):
    """Доля продолжающих терапию через k месяцев (экспоненциальная кривая с заданной медианой). Допущение."""
    return 0.5 ** (k / median_months)


def run_model(params, year=None):
    """-> dict: воронка, помесячная таблица года, итоги. params: {имя: значение} или формат load_params."""
    p = values(params)
    year = int(year or p["model_year"])
    funnel, n = [], p["new_patients_year"]
    funnel.append((FUNNEL_STEPS[0], n))
    for step in FUNNEL_STEPS[1:]:
        n *= p[step]
        funnel.append((step, n))
    annual_starts = n                                   # пациентов, начинающих терапию за год при полном приёме
    ly, lm = int(p["launch_year"]), int(p["launch_month"])
    med = p["median_months_on_therapy"]
    rows = []
    for m in range(1, 13):
        idx = (year - ly) * 12 + (m - lm)               # номер месяца от запуска (0 = месяц запуска)
        starts = annual_starts / 12 if idx >= 0 else 0.0
        on_therapy = sum((annual_starts / 12) * survival(idx - s, med) for s in range(0, idx + 1)) if idx >= 0 else 0.0
        packs = on_therapy * p["packs_per_month"]
        rows.append({"month": m, "starts": starts, "on_therapy": on_therapy, "packs": packs, "revenue": packs * p["net_price_per_pack_rub"]})
    return {"year": year, "funnel": funnel, "annual_starts_full": annual_starts, "months": rows,
            "year_starts": sum(r["starts"] for r in rows), "year_packs": sum(r["packs"] for r in rows),
            "year_revenue": sum(r["revenue"] for r in rows),
            "year_patient_months": sum(r["on_therapy"] for r in rows)}


def run_scenarios(con, candidate_id, year=None):
    return {s: run_model(load_params(con, candidate_id, s), year) for s in SCENARIOS}


def sensitivity(con, candidate_id, year=None, base="base"):
    """Tornado: как меняется выручка, если один допущенный параметр принимает значение low/high, остальные - base."""
    basep = values(load_params(con, candidate_id, base))
    ref = run_model(basep, year)["year_revenue"]
    meta = load_params(con, candidate_id, base)
    out = []
    for name, m in meta.items():
        if m["kind"] != "assumption":
            continue
        lo = values(load_params(con, candidate_id, "low"))[name]
        hi = values(load_params(con, candidate_id, "high"))[name]
        res = []
        for v in (lo, hi):
            q = dict(basep)
            q[name] = v
            res.append(run_model(q, year)["year_revenue"])
        out.append({"param": name, "low_value": lo, "high_value": hi, "rev_at_low": res[0], "rev_at_high": res[1],
                    "swing": abs(res[1] - res[0]), "base_revenue": ref})
    return sorted(out, key=lambda x: -x["swing"])


def explain_change(before, after, year=None):
    """Сравнение двух наборов параметров и вывод, как поменялся результат и решение относительно порога выручки."""
    b, a = values(before), values(after)
    rb, ra = run_model(b, year), run_model(a, year)
    diffs = [f"{k}: {b[k]:g} -> {a[k]:g}" for k in a if k in b and a[k] != b[k]]
    thr = b.get("revenue_threshold_rub")
    d = ra["year_revenue"] - rb["year_revenue"]
    txt = f"Изменено: {'; '.join(diffs) or 'ничего'}. Выручка {rb['year_revenue']/1e6:.1f} -> {ra['year_revenue']/1e6:.1f} млн ₽ ({d/1e6:+.1f}). "
    if thr:
        sb, sa = rb["year_revenue"] >= thr, ra["year_revenue"] >= thr
        txt += (f"Порог {thr/1e6:.0f} млн ₽: было {'выше' if sb else 'ниже'}, стало {'выше' if sa else 'ниже'}. "
                + ("Вывод меняется: " + ("проект проходит порог выручки - основание перейти от наблюдения к оценке лицензии/производства." if sa
                                         else "проект перестаёт проходить порог - основание снизить приоритет.") if sb != sa
                   else "Вывод по порогу не меняется."))
    return {"before": rb, "after": ra, "delta": d, "text": txt, "changed": diffs}


def apply_overrides(params, **kw):
    p = copy.deepcopy(params)
    for k, v in kw.items():
        if k not in p:
            raise KeyError(k)
        if isinstance(p[k], dict):
            p[k]["value"] = v
        else:
            p[k] = v
    return p
