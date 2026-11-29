import math

import pytest

from radar import pharmacoecon as pe
from radar import ru_model


# ---------- примеры из кейса организаторов ----------
def test_case_chain_1000_patients():
    r = pe.screening_chain(1000, 0.6, 0.2, 6, 1, 40_000)
    assert round(r["treated"]) == 120 and round(r["packs"]) == 720 and round(r["revenue"]) == 28_800_000


def test_case_genetic_funnel():
    r = pe.genetic_funnel(10_000, 0.70, 0.12, 0.60, 0.80)
    assert round(r["detected"]) == 840 and round(r["eligible"]) == 504 and round(r["starts"]) == 403


def test_case_patient_cycles():
    assert pe.patient_cycles(100, [1.0, 0.8, 0.6]) == pytest.approx(240)


def test_case_cer_icer_qaly():
    assert pe.cer(1_200_000, 2.0) == 600_000 and pe.cer(1_800_000, 2.5) == 720_000
    r = pe.icer(1_800_000, 1_200_000, 2.5, 2.0)
    assert r["icer"] == 1_200_000 and r["delta_cost"] == 600_000
    qa, qb = pe.qaly(1.0, 0.8, 1.0, 0.6), pe.qaly(1.5, 0.8, 1.0, 0.6)
    assert qa == pytest.approx(1.4) and qb == pytest.approx(1.8)
    assert pe.icer(1_800_000, 1_200_000, qb, qa)["icer"] == pytest.approx(1_500_000)


def test_icer_zero_effect_difference_reports_cost_only():
    r = pe.icer(2_000_000, 1_000_000, 2.0, 2.0)
    assert r["icer"] is None and r["delta_cost"] == 1_000_000 and r["note"]


def test_cagr_rules():
    assert pe.cagr(121, 100, 2) == pytest.approx(0.10)
    assert pe.cagr(100, 0, 3) is None and pe.cagr(100, None, 3) is None and pe.cagr(100, 50, 0) is None


def test_ltv():
    assert pe.ltv([1.0, 0.8, 0.6], 1, 40_000) == pytest.approx(96_000)


# ---------- модель РФ ----------
BASE = dict(new_patients_year=59405, share_m1_denovo=0.13, share_tested_pten=0.3, share_pten_deficient=0.2, share_eligible=0.8,
            share_access=0.5, share_prescribed=0.4, median_months_on_therapy=24, packs_per_month=1, net_price_per_pack_rub=120000,
            launch_year=2028, launch_month=7, model_year=2029, revenue_threshold_rub=50_000_000)


def test_funnel_multiplies_shares():
    r = ru_model.run_model(BASE)
    expect = 59405 * 0.13 * 0.3 * 0.2 * 0.8 * 0.5 * 0.4
    assert r["annual_starts_full"] == pytest.approx(expect)


def test_before_launch_year_is_zero():
    r = ru_model.run_model({**BASE, "launch_year": 2030})
    assert r["year_revenue"] == 0 and r["year_packs"] == 0


def test_launch_month_limits_first_year_starts():
    r = ru_model.run_model({**BASE, "launch_year": 2029, "launch_month": 7})
    assert r["year_starts"] == pytest.approx(r["annual_starts_full"] * 6 / 12)    # июль-декабрь
    full = ru_model.run_model({**BASE, "launch_year": 2029, "launch_month": 1})
    assert full["year_starts"] == pytest.approx(full["annual_starts_full"])


def test_closed_form_matches_direct_sum():
    """Формула Excel (геометрическая сумма) совпадает с прямым суммированием по когортам."""
    med, idx, a = 24, 17, 100.0
    q = 0.5 ** (1 / med)
    direct = sum((a / 12) * ru_model.survival(idx - s, med) for s in range(idx + 1))
    closed = a / 12 * (1 - q ** (idx + 1)) / (1 - q)
    assert direct == pytest.approx(closed)


def test_revenue_monotonic_in_price_and_share():
    r0 = ru_model.run_model(BASE)["year_revenue"]
    assert ru_model.run_model({**BASE, "net_price_per_pack_rub": 150000})["year_revenue"] > r0
    assert ru_model.run_model({**BASE, "share_prescribed": 0.2})["year_revenue"] < r0
    assert ru_model.run_model({**BASE, "launch_year": 2027})["year_revenue"] > r0       # раньше запуск - больше пациентов на терапии


def test_explain_change_threshold_flips_conclusion():
    e = ru_model.explain_change(BASE, {**BASE, "net_price_per_pack_rub": 40000})
    assert "Вывод меняется" in e["text"] and e["delta"] < 0 and "ниже" in e["text"]
    e2 = ru_model.explain_change(BASE, {**BASE, "share_access": 0.51})
    assert "Вывод по порогу не меняется" in e2["text"]


def test_scenarios_ordered(con):
    res = ru_model.run_scenarios(con, "CAN-01")
    assert res["low"]["year_revenue"] < res["base"]["year_revenue"] < res["high"]["year_revenue"]


def test_sensitivity_sorted_and_only_assumptions(con):
    s = ru_model.sensitivity(con, "CAN-01")
    assert all(s[i]["swing"] >= s[i + 1]["swing"] for i in range(len(s) - 1))
    assert "new_patients_year" not in {x["param"] for x in s}            # факт не варьируется


def test_apply_overrides_rejects_unknown_param():
    with pytest.raises(KeyError):
        ru_model.apply_overrides(BASE, no_such_param=1)
