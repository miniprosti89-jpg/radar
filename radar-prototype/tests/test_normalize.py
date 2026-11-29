from radar.normalize import (classify_cohort, classify_stop_reason, detect_biomarkers, is_prostate, looks_like_code_name,
                             normalize_phase, normalize_status, phase_section)


def test_phase_keeps_combined_designations():
    assert normalize_phase(["PHASE1", "PHASE2"]) == "I/II"
    assert normalize_phase(["PHASE2", "PHASE3"]) == "II/III"
    assert normalize_phase(["PHASE3"]) == "III"
    assert normalize_phase(["NA"]) is None and normalize_phase(None) is None


def test_phase_section():
    assert phase_section("I") == "phase1"
    assert phase_section("I/II") == "phase2"
    assert phase_section("II/III") == "phase3"


def test_status():
    assert normalize_status("ACTIVE_NOT_RECRUITING") == "active"
    assert normalize_status("TERMINATED") == "terminated"


def test_cohort_states():
    assert classify_cohort("Metastatic Castration-resistant Prostate Cancer (mCRPC)")["cohort_id"] == "C06"
    assert classify_cohort("non-metastatic castration-resistant prostate cancer")["cohort_id"] == "C05"
    assert classify_cohort("Hormone-Sensitive Prostate Cancer, metastatic")["cohort_id"] == "C03"
    assert classify_cohort("mHSPC")["cohort_id"] == "C03"
    assert classify_cohort("нмКРРПЖ; PSADT ≤10 месяцев")["cohort_id"] == "C05"
    assert classify_cohort("Биохимический рецидив")["cohort_id"] == "C02"
    assert classify_cohort("Высокорисковый локализованный РПЖ, кандидаты на простатэктомию")["cohort_id"] == "C01"


def test_nm_not_confused_with_m():
    # «non-metastatic CRPC» не должен попасть в mCRPC
    assert classify_cohort("non-metastatic CRPC (nmCRPC)")["cohort_id"] == "C05"


def test_biomarker_cohorts():
    assert classify_cohort("mCRPC with BRCA1/2 mutation")["cohort_id"] == "C07"
    assert classify_cohort("PSMA-positive mCRPC lutetium")["cohort_id"] == "C08"
    assert classify_cohort("PTEN-deficient metastatic hormone-sensitive prostate cancer")["cohort_id"] == "C04"
    assert "PSMA" in detect_biomarkers("177Lu-PSMA-617")


def test_unmatched_goes_to_root_with_low_confidence():
    r = classify_cohort("Prostate cancer")
    assert r["cohort_id"] == "C00" and r["confidence"] < 0.5 and "fallback:no_state_match" in r["rules"]


def test_crpc_without_m_is_low_confidence():
    r = classify_cohort("castration-resistant prostate cancer")
    assert r["cohort_id"] == "C06" and r["confidence"] <= 0.5


def test_stop_reason_classes():
    assert classify_stop_reason("Due to the adjustment of the sponsor's development plan") == "business"
    assert classify_stop_reason("Futility at interim analysis") == "efficacy"
    assert classify_stop_reason("Unacceptable toxicity") == "safety"
    assert classify_stop_reason("Slow accrual") == "enrollment"
    assert classify_stop_reason(None) == "unknown"
    assert classify_stop_reason("Abandoned prior to launch.") == "unknown"


def test_code_names_and_prostate():
    for c in ("MK-5684", "AZD5363", "PF-06821497", "GSK5471713", "SHR3680"):
        assert looks_like_code_name(c), c
    for c in ("Placebo", "Docetaxel", "abiraterone acetate"):
        assert not looks_like_code_name(c), c
    assert is_prostate("Metastatic Castrate Resistant Prostate Cancer") and not is_prostate("Breast Cancer")
