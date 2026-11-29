import json
from pathlib import Path

from radar.sources import ctgov, file_registry, openfda

FIX = Path(__file__).parent / "fixtures"
STUDIES = json.loads((FIX / "ctgov_real_studies.json").read_text(encoding="utf-8"))


def parsed(nct):
    return ctgov.parse_study(STUDIES[nct])


def test_terminated_study_real_record():
    p = parsed("NCT05009290")
    assert p["status"] == "terminated" and p["phase"] == "III"
    assert "development plan" in p["why_stopped"]
    assert p["enrollment"] == 391 and p["allocation"] == "RANDOMIZED"
    assert p["last_update_posted"] == "2026-04-03"
    assert p["sponsor"] and "Hengrui" in p["sponsor"] or "HengRui" in p["sponsor"]


def test_secondary_ids_link_registries():
    p = parsed("NCT06136650")
    regs = dict((r, i) for r, i in p["registry_ids"])
    assert regs["jRCT"].lower() == "jrct2031240030"
    assert any(r == "EUCT" for r, _ in p["registry_ids"])
    # первичный идентификатор всегда первый
    assert p["registry_ids"][0] == ("ClinicalTrials.gov", "NCT06136650")


def test_results_and_dates():
    p = parsed("NCT04493853")
    assert p["results_first_posted"] == "2026-09-10" and p["primary_completion_type"] == "ACTUAL"
    q = parsed("NCT06551324")
    assert q["primary_completion_type"] == "ESTIMATED" and q["primary_completion_date"] == "2027-02-28"


def test_intervention_names_include_codes_and_other_names():
    names = ctgov.all_intervention_names(parsed("NCT06136650"))
    assert "Opevesostat" in names and "MK-5684" in names and "Enzalutamide" in names


def test_phase1_real():
    p = parsed("NCT06104449")
    assert p["phase"] == "I" and p["status"] == "completed" and p["enrollment"] == 7


def test_query_params_contain_window_and_phases():
    prm = ctgov.build_params("2026-03-01", "2026-11-27", phases=("PHASE2", "PHASE3"))
    assert "RANGE[2026-03-01,2026-11-27]" in prm["filter.advanced"] and "PHASE2 OR PHASE3" in prm["filter.advanced"]


def test_fetch_window_paginates():
    pages = [{"studies": [{"a": 1}, {"a": 2}], "nextPageToken": "t1"}, {"studies": [{"a": 3}]}]
    calls = []

    def getter(url, params, stats):
        calls.append(params.get("pageToken"))
        return pages[len(calls) - 1]

    stats = {"records_fetched": 0}
    out = list(ctgov.fetch_window("2026-01-01", "2026-02-01", stats=stats, getter=getter))
    assert len(out) == 3 and calls == [None, "t1"] and stats["records_fetched"] == 3


def test_openfda_parse_and_event_types():
    apps = json.loads((FIX / "openfda_capivasertib.json").read_text(encoding="utf-8"))
    a = openfda.parse_application(apps[0])
    assert a["ingredients"] == ["CAPIVASERTIB"] and "TRUQAP" in a["brands"]
    types = {s["date"]: openfda.submission_to_event_type(s) for s in a["submissions"]}
    assert types["2023-11-16"] == "одобрение"
    assert types["2026-06-12"].startswith("новое показание")
    assert types["2026-05-27"] is None          # LABELING - не сигнал


def test_file_registry_adapter_links_by_secondary_id():
    rows = [{"id": "jRCT2031240030", "title": "A Study of Opevesostat", "phase": "3", "status": "Recruiting",
             "interventions": "Opevesostat; MK-5684", "conditions": "mCRPC", "secondary_ids": "NCT06136650"}]
    r = file_registry.parse_rows(rows, "jRCT")[0]
    assert ("ClinicalTrials.gov", "NCT06136650") in r["registry_ids"] and r["phase"] == "III"
