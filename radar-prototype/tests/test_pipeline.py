import copy
import json
from pathlib import Path

from radar import pipeline, quality, recommend, scoring
from radar.events import derive_events, diff_records, in_window, pad_date
from radar.resolve import AliasIndex, extract_registry_ids, find_existing_trial, norm_key
from radar.sources import ctgov

FIX = Path(__file__).parent / "fixtures"
STUDIES = json.loads((FIX / "ctgov_real_studies.json").read_text(encoding="utf-8"))
W = ("2026-03-01", "2026-11-27")


# ---------- события ----------
def test_month_precision_dates():
    assert pad_date("2026-04") == "2026-04-01" and in_window("2026-04", *W) and not in_window("2027-01", *W)


def test_terminated_event_has_business_reason_and_down_effect():
    p = ctgov.parse_study(STUDIES["NCT05009290"])
    evs = derive_events(p, W)
    stop = [e for e in evs if e["event_type"] == "остановка исследования"]
    assert len(stop) == 1 and stop[0]["reason_class"] == "business" and stop[0]["priority_effect"] == "down"
    assert stop[0]["event_date"] == "2026-04-03" and "lastUpdatePostDate" in stop[0]["event_date_basis"]


def test_future_estimates_only_for_candidates():
    p = ctgov.parse_study(STUDIES["NCT06551324"])
    assert not [e for e in derive_events(p, W, is_candidate_trial=False) if e["is_estimate"]]
    est = [e for e in derive_events(p, W, is_candidate_trial=True) if e["is_estimate"]]
    assert est and est[0]["event_date"] == "2027-02-28"


def test_window_excludes_old_events():
    p = ctgov.parse_study(STUDIES["NCT04493853"])
    assert not [e for e in derive_events(p, ("2024-01-01", "2024-12-31")) if e["event_type"] == "результаты опубликованы"]
    assert [e for e in derive_events(p, W) if e["event_type"] == "результаты опубликованы"]


def test_diff_detects_delay_stop_and_results():
    """Синтетическое изменение реальной записи (для проверки логики сравнения срезов)."""
    old = ctgov.parse_study(STUDIES["NCT06551324"])
    new = copy.deepcopy(old)
    new["primary_completion_date"] = "2027-06-30"
    new["status"], new["status_raw"], new["why_stopped"] = "terminated", "TERMINATED", "Futility"
    new["results_first_posted"] = "2027-08-01"
    types = {e["event_type"]: e for e in diff_records(old, new)}
    assert types["перенос сроков считывания"]["priority_effect"] == "down"
    assert types["остановка исследования"]["reason_class"] == "efficacy"
    assert "результаты опубликованы" in types
    assert not diff_records(old, copy.deepcopy(old))             # без изменений - без событий


# ---------- разрешение сущностей ----------
def test_alias_normalisation_and_matching(con):
    assert norm_key("MK-5684") == norm_key("mk 5684") == "mk5684"
    idx = AliasIndex(con)
    for name in ("MK-5684", "Opevesostat", "ODM-208"):
        ids, _ = idx.match(name)
        assert len(ids) == 1
    assert idx.match("Enzalutamide")[0] == idx.match("XTANDI")[0]            # торговое имя -> та же молекула
    assert idx.match("Abiraterone Acetate")[0]                               # соль/форма: совпадение по вхождению
    assert idx.match("Placebo")[0] == set()


def test_registry_id_extraction():
    ids = extract_registry_ids("NCT06136650 jRCT2031240030 2023-504957-11-00 ChiCTR2100012345")
    regs = {r for r, _ in ids}
    assert {"ClinicalTrials.gov", "jRCT", "EUCT", "ChiCTR"} <= regs


def test_same_trial_in_two_registries_is_one_record(con):
    # реальная запись OMAHA-004 содержит jRCT-номер: поиск по нему находит ту же запись
    assert find_existing_trial(con, [("jRCT", "jRCT2031240030")]) == "RAD-05"
    n = con.execute("SELECT COUNT(*) FROM trial WHERE trial_id='RAD-05' OR trial_id LIKE 'CT-NCT06136650'").fetchone()[0]
    assert n == 1


def test_pipeline_is_idempotent(con):
    before = (con.execute("SELECT COUNT(*) FROM trial").fetchone()[0], con.execute("SELECT COUNT(*) FROM event").fetchone()[0])
    studies = list(STUDIES.values())
    pipeline.enrich_known_trials(con, "S2-2026-11-27", W, studies=studies)
    after = (con.execute("SELECT COUNT(*) FROM trial").fetchone()[0], con.execute("SELECT COUNT(*) FROM event").fetchone()[0])
    assert before == after


def test_new_molecule_discovered_by_code_name(empty_con):
    from radar import seed
    seed.load_cohorts(empty_con)
    study = {"protocolSection": {
        "identificationModule": {"nctId": "NCT99999999", "briefTitle": "First-in-human study of ZZX-12345 in mCRPC"},
        "statusModule": {"overallStatus": "RECRUITING", "startDateStruct": {"date": "2026-05-01", "type": "ACTUAL"},
                         "studyFirstPostDateStruct": {"date": "2026-04-20"}, "lastUpdatePostDateStruct": {"date": "2026-05-02"}},
        "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Example Bio", "class": "INDUSTRY"}},
        "conditionsModule": {"conditions": ["Metastatic Castration-resistant Prostate Cancer"]},
        "designModule": {"phases": ["PHASE1"], "designInfo": {"allocation": "NA", "primaryPurpose": "TREATMENT"}, "enrollmentInfo": {"count": 30}},
        "armsInterventionsModule": {"armGroups": [{"label": "A", "type": "EXPERIMENTAL", "interventionNames": ["Drug: ZZX-12345"]}], "interventions": [{"type": "DRUG", "name": "ZZX-12345"}, {"type": "DRUG", "name": "Placebo"}]}}}
    stats = pipeline.run_ctgov(empty_con, *W, "T1", studies=[study])
    assert stats["discovered"] == 1 and stats["trials_new"] == 1
    c = empty_con.execute("SELECT * FROM candidate WHERE status='discovered'").fetchone()
    assert c["name"] == "ZZX-12345" and c["target_cohort_id"] == "C06" and c["developer"] == "Example Bio"
    types = {r["event_type"] for r in empty_con.execute("SELECT event_type FROM event")}
    assert {"новый протокол", "начало набора"} <= types
    # повторная загрузка не создаёт ни дублей кандидата, ни дублей событий
    pipeline.run_ctgov(empty_con, *W, "T1", studies=[study])
    assert empty_con.execute("SELECT COUNT(*) FROM candidate WHERE status='discovered'").fetchone()[0] == 1
    assert empty_con.execute("SELECT COUNT(*) FROM event WHERE event_type='новый протокол'").fetchone()[0] == 1


def test_non_prostate_records_skipped(empty_con):
    study = {"protocolSection": {"identificationModule": {"nctId": "NCT88888888", "briefTitle": "Breast cancer study"},
                                 "conditionsModule": {"conditions": ["Breast Cancer"]}, "statusModule": {}}}
    stats = pipeline.run_ctgov(empty_con, *W, "T2", studies=[study])
    assert stats.get("skipped_non_prostate") == 1 and empty_con.execute("SELECT COUNT(*) FROM trial").fetchone()[0] == 0


def test_fda_event_confirms_seed_event(con):
    ev = con.execute("SELECT * FROM event WHERE candidate_id='CAN-01' AND event_date='2026-06-12'").fetchone()
    assert ev["verified"] == 1 and "accessdata.fda.gov" in ev["source_url"] and "Drugs@FDA" in ev["event_date_basis"]
    new = con.execute("SELECT * FROM event WHERE candidate_id='CAN-01' AND event_date='2026-09-16'").fetchone()
    assert new and new["origin"] == "auto" and "показание" in new["description"]


# ---------- скоринг и решения ----------
def _final(con, cid, label):
    return con.execute("SELECT final_score FROM v_score_total WHERE candidate_id=? AND snapshot_id=(SELECT snapshot_id FROM snapshot WHERE label=?)",
                       (cid, label)).fetchone()[0]


def test_scores_are_deterministic(con):
    a = scoring.compute_scores(con, "S2-2026-11-27")
    b = scoring.compute_scores(con, "S2-2026-11-27")
    assert a == b


def test_priority_changes_between_snapshots(con):
    ch = {r["candidate_id"]: r["delta"] for r in scoring.priority_change(con, "S1-2026-03-01", "S2-2026-11-27")}
    assert ch["CAN-01"] > 0          # одобрение FDA повысило
    assert ch["CAN-02"] < 0          # остановка КИ понизила
    assert ch["CAN-03"] < 0          # перенос сроков понизил
    assert ch["CAN-04"] == 0


def test_stop_in_other_cohort_is_halved(con):
    pen = con.execute("""SELECT points, reason FROM score_penalty p JOIN event e USING(event_id)
        WHERE p.candidate_id='CAN-02' AND e.event_type='остановка исследования'""").fetchone()
    assert pen["points"] == -0.5 and "×0.5" in pen["reason"]       # business (-1.0) x 0.5, КИ в когорте C01, цель C03


def test_no_automatic_licensing_without_open_rights(con):
    acts = {r["candidate_id"]: r["action"] for r in con.execute(
        "SELECT * FROM recommendation WHERE snapshot_id=(SELECT snapshot_id FROM snapshot WHERE label='S2-2026-11-27')")}
    assert "лицензирование" not in acts.values()
    assert acts["CAN-03"] == "снизить приоритет"


def test_decision_flags_dependence_on_unverified_event(con):
    r = con.execute("SELECT main_reason FROM recommendation WHERE candidate_id='CAN-03' AND snapshot_id="
                    "(SELECT snapshot_id FROM snapshot WHERE label='S2-2026-11-27')").fetchone()[0]
    assert "несверенных" in r


def test_every_recommendation_has_reason_risk_and_revisit(con):
    for r in con.execute("SELECT * FROM recommendation"):
        assert r["main_reason"] and r["main_risk"] and r["revisit_condition"]


def test_manual_override_is_logged_and_flagged(con):
    scoring.set_override(con, "CAN-02", "rights", 4.5, "Hengrui подтвердила интерес к лицензированию в РФ", "test")
    scoring.compute_scores(con, "S2-2026-11-27")
    row = con.execute("SELECT * FROM candidate_score WHERE candidate_id='CAN-02' AND block='rights' AND snapshot_id="
                      "(SELECT snapshot_id FROM snapshot WHERE label='S2-2026-11-27')").fetchone()
    assert row["score"] == 4.5 and row["is_override"] == 1 and "РУЧНАЯ ПРАВКА" in row["rationale"]
    assert con.execute("SELECT COUNT(*) FROM manual_edit WHERE table_name='score_override'").fetchone()[0] == 1
    # откат, чтобы не влиять на другие тесты
    con.execute("DELETE FROM score_override")
    scoring.compute_scores(con, "S2-2026-11-27")
    recommend.decide_all(con, "S2-2026-11-27")


# ---------- качество ----------
def test_recall_against_gold(con):
    r = quality.evaluate_recall(con)
    assert r["gold_total"] == 8 and r["recall"] == 1.0, r["missed"]


def test_quality_summary_keys(con):
    s = quality.summary(con)
    assert s["events_unverified"] >= 1 and s["trials_with_multiple_registry_ids"] >= 4 and s["runs"] >= 1


def _synthetic(code, sponsor_class="INDUSTRY", purpose="TREATMENT", arm="EXPERIMENTAL", phase="PHASE1", posted="2026-04-20", nct="NCT77777777"):
    return {"protocolSection": {
        "identificationModule": {"nctId": nct, "briefTitle": f"Study of {code} in mCRPC"},
        "statusModule": {"overallStatus": "RECRUITING", "studyFirstPostDateStruct": {"date": posted}, "lastUpdatePostDateStruct": {"date": "2026-05-02"}},
        "sponsorCollaboratorsModule": {"leadSponsor": {"name": "X", "class": sponsor_class}},
        "conditionsModule": {"conditions": ["Metastatic Castration-resistant Prostate Cancer"]},
        "designModule": {"phases": [phase], "designInfo": {"primaryPurpose": purpose}},
        "armsInterventionsModule": {"armGroups": [{"label": "A", "type": arm, "interventionNames": [f"Drug: {code}"]}],
                                    "interventions": [{"type": "DRUG", "name": code}]}}}


def test_discovery_filters_reject_false_positives(empty_con):
    from radar import seed
    seed.load_cohorts(empty_con)
    bad = [_synthetic("AAA-1111", sponsor_class="NIH", nct="NCT70000001"),            # академический спонсор
           _synthetic("BBB-2222", purpose="DIAGNOSTIC", nct="NCT70000002"),            # диагностика
           _synthetic("CCC-3333", arm="ACTIVE_COMPARATOR", nct="NCT70000003"),         # не экспериментальная группа
           _synthetic("DDD-4444", phase="PHASE3", nct="NCT70000004"),                  # поздняя фаза
           _synthetic("EEE-5555", posted="2010-01-01", nct="NCT70000005")]             # старая запись
    stats = pipeline.run_ctgov(empty_con, "2000-01-01", "2030-01-01", "T3", studies=bad)
    assert stats.get("discovered", 0) == 0
    assert empty_con.execute("SELECT COUNT(*) FROM candidate").fetchone()[0] == 0
    good = pipeline.run_ctgov(empty_con, "2000-01-01", "2030-01-01", "T4", studies=[_synthetic("FFF-6666", nct="NCT70000006")])
    assert good["discovered"] == 1


def test_known_old_codes_resolve_to_known_drugs(con):
    idx = AliasIndex(con)
    for code, inn in (("ARN-509", "апалутамид"), ("AZD 2281", "олапариб"), ("TAK 385", "релуголикс"), ("MK-3475", "пембролизумаб")):
        ids, _ = idx.match(code)
        assert len(ids) == 1 and con.execute("SELECT inn_ru FROM drug WHERE drug_id=?", tuple(ids)).fetchone()[0] == inn, code
