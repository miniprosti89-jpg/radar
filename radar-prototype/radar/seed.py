"""Наполнение БД: справочник организаторов (Excel) + стартовые данные радара."""
import openpyxl

from . import config, seed_data as sd
from .db import ensure_snapshot, now_iso
from .normalize import classify_cohort, normalize_phase
from .resolve import norm_key

ORG_NCT = {"KI-34": "NCT02200614", "KI-05": "NCT02799602", "KI-16": "NCT02987543", "KI-17": "NCT03732820"}  # из docx организаторов


def _rows(wb, sheet, header):
    it = list(wb[sheet].iter_rows(values_only=True))
    for i, r in enumerate(it):
        if r and r[0] == header:
            return [x for x in it[i + 1:] if x and any(c is not None for c in x)]
    raise ValueError(f"нет заголовка {header} на листе {sheet}")


def _s(v):
    return None if v is None else str(v).strip()


def add_source(con, key):
    name, url, country, kind, note = sd.SOURCES[key]
    con.execute("INSERT OR IGNORE INTO source(name,url,country,kind,note) VALUES (?,?,?,?,?)", (name, url, country, kind, note))
    return con.execute("SELECT source_id FROM source WHERE name=?", (name,)).fetchone()[0]


def add_drug(con, inn_ru, inn_en=None, cls=None, aliases=(), status="curated", source_id=None):
    con.execute("INSERT OR IGNORE INTO drug(inn_ru,inn_en,class,status) VALUES (?,?,?,?)", (inn_ru, inn_en, cls, status))
    did = con.execute("SELECT drug_id FROM drug WHERE inn_ru=?", (inn_ru,)).fetchone()[0]
    if inn_en:
        con.execute("UPDATE drug SET inn_en=COALESCE(inn_en,?) WHERE drug_id=?", (inn_en, did))
    for a, t, lang in [(inn_ru, "inn", "ru")] + ([(inn_en, "inn", "en")] if inn_en else []) + list(aliases):
        con.execute("INSERT OR IGNORE INTO drug_alias(drug_id,alias,alias_key,alias_type,language,source_id) VALUES (?,?,?,?,?,?)",
                    (did, a, norm_key(a), t, lang, source_id))
    return did


def load_cohorts(con):
    for c in sd.COHORTS:
        con.execute("INSERT OR IGNORE INTO cohort VALUES (?,?,?,?,?,?,?,?,?,?,?)", c)


def load_organizer(con, xlsx=None):
    load_cohorts(con)
    wb = openpyxl.load_workbook(xlsx or config.ORGANIZER_XLSX, data_only=True)
    src = add_source(con, "org")
    n = 0
    for r in _rows(wb, "Исследования", "ID"):
        r = list(r) + [None] * (23 - len(r))
        cl = classify_cohort(" ".join(filter(None, [_s(r[4]), _s(r[5]), _s(r[1])])))
        con.execute("""INSERT INTO trial(trial_id,origin,name,publications,phase,disease_state,population,n_enrolled,experimental_arm,
            control_arm,progression_endpoint_type,progression_result,os_result,orr_result,pr_rate_result,safety_result,context_limits,
            source_urls,checked_date,st_pfs,st_os,st_orr,st_pr,st_safety,cohort_id,cohort_confidence,cohort_rules)
            VALUES (?,'organizer',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    [_s(r[0])] + [_s(x) if i != 6 else x for i, x in enumerate(r[1:23])] +
                    [cl["cohort_id"], cl["confidence"], ";".join(cl["rules"])])
        n += 1
    for tid, nct in ORG_NCT.items():
        con.execute("INSERT OR IGNORE INTO trial_registry_id(trial_id,registry,reg_id,url) VALUES (?,?,?,?)",
                    (tid, "ClinicalTrials.gov", nct, f"https://clinicaltrials.gov/study/{nct}"))
    for r in _rows(wb, "Препараты", "МНН"):
        inn, _studies, ids, role, regctx = [_s(x) for x in (list(r) + [None] * 5)[:5]]
        en, extra = sd.DRUGS_EN.get(inn, (None, []))
        did = add_drug(con, inn, en, None, extra, source_id=src)
        con.execute("UPDATE drug SET note=? WHERE drug_id=?", (f"{role or ''} | РФ: {regctx or ''}", did))
        for t in (ids or "").split(";"):
            if t.strip():
                con.execute("INSERT OR IGNORE INTO trial_drug VALUES (?,?,?)", (t.strip(), did, role))
    for r in _rows(wb, "Регистрация РФ", "МНН или режим"):
        con.execute("INSERT INTO ru_registration(regimen,product,indication,check_level,grls_status,source_urls,checked_date) VALUES (?,?,?,?,?,?,?)",
                    [_s(x) for x in (list(r) + [None] * 7)[:7]])
    for r in _rows(wb, "Критерии", "Код"):
        con.execute("INSERT OR REPLACE INTO endpoint_definition VALUES (?,?,?,?,?)", [_s(x) for x in (list(r) + [None] * 5)[:5]])
    for r in _rows(wb, "РФ 2024", "Показатель"):
        r = (list(r) + [None] * 5)[:5]
        if isinstance(r[1], (int, float)):
            con.execute("INSERT INTO ru_epidemiology(indicator,value,unit,page,source_url,kind) VALUES (?,?,?,?,?,'observation')",
                        (_s(r[0]), r[1], _s(r[2]), _s(r[3]), _s(r[4])))
    con.commit()
    return n


def load_seed(con):
    for k in sd.SOURCES:
        add_source(con, k)
    for inn, (en, cls, aliases) in sd.NEW_DRUGS.items():
        add_drug(con, inn, en, cls, aliases)
    load_cohorts(con)
    stock = con.execute("SELECT value FROM ru_epidemiology WHERE indicator LIKE 'На учете на конец%'").fetchone()
    if stock:
        con.execute("UPDATE cohort SET ru_patients=?, ru_patients_kind='observation' WHERE cohort_id='C00'", (stock[0],))
    for cid, inn, regimen, w, srcnote in sd.RU_ALTERNATIVES:
        con.execute("INSERT INTO ru_alternative(cohort_id,inn,regimen,weight,source) VALUES (?,?,?,?,?)", (cid, inn, regimen, w, srcnote))
    # исследования радара
    for t in sd.RAD_TRIALS:
        cl = classify_cohort(f"{t['disease_state']} {t.get('population') or ''} {t['name']}")
        st = t["st"]
        con.execute("""INSERT INTO trial(trial_id,origin,name,disease_state,population,experimental_arm,control_arm,progression_endpoint_type,
            progression_result,os_result,safety_result,context_limits,checked_date,st_pfs,st_os,st_orr,st_pr,st_safety,cohort_id,cohort_confidence,cohort_rules)
            VALUES (?,'seed',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (t["trial_id"], t["name"], t["disease_state"], t.get("population"), t.get("experimental_arm"), t.get("control_arm"),
                     t.get("progression_endpoint_type"), t.get("progression_result"), t.get("os_result"), t.get("safety_result"),
                     t.get("context_limits"), now_iso()[:10], *st, cl["cohort_id"], cl["confidence"], ";".join(cl["rules"])))
        for i, (reg, rid) in enumerate(t["ids"]):
            url = f"https://clinicaltrials.gov/study/{rid}" if reg == "ClinicalTrials.gov" else None
            con.execute("INSERT OR IGNORE INTO trial_registry_id(trial_id,registry,reg_id,url,is_primary) VALUES (?,?,?,?,?)",
                        (t["trial_id"], reg, rid, url, 1 if i == 0 else 0))
    for cid, inn, name, dev, mech, mod, coh, rh, rt, rn, rus, pat in sd.CANDIDATES:
        did = con.execute("SELECT drug_id FROM drug WHERE inn_ru=?", (inn,)).fetchone()[0]
        con.execute("""INSERT INTO candidate(candidate_id,drug_id,name,developer,mechanism,modality,target_cohort_id,rights_holder,rights_type,
            rights_note,ru_status,patent_note,status,first_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'seed',?)""",
                    (cid, did, name, dev, mech, mod, coh, rh, rt, rn, rus, pat, now_iso()[:10]))
    for c, t in sd.CANDIDATE_TRIALS:
        con.execute("INSERT INTO candidate_trial VALUES (?,?)", (c, t))
        did = con.execute("SELECT drug_id FROM candidate WHERE candidate_id=?", (c,)).fetchone()[0]
        con.execute("INSERT OR IGNORE INTO trial_drug VALUES (?,?,?)", (t, did, "эксперимент"))
    for cand, trial, country, section, typ, ed, pd_, desc, skey, url, eff, reason, est in sd.EVENTS:
        con.execute("""INSERT INTO event(candidate_id,trial_id,country,section,event_type,event_date,event_date_basis,publish_date,load_date,
            description,source_id,source_url,priority_effect,reason_class,verified,is_estimate,origin) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,'seed')""",
                    (cand, trial, country, section, typ, ed, "источник (вторичный)", pd_, now_iso()[:10], desc, add_source(con, skey), url, eff, reason, est))
    # веса, срезы, модель, пробелы
    for b, (w, rule) in config.WEIGHTS.items():
        con.execute("INSERT INTO score_weight VALUES (?,?,?)", (b, w, rule))
    ensure_snapshot(con, "S1-2026-03-01", "2026-03-01", "Срез 1: до остановки КИ резвилутамида и до одобрения капивасертиба FDA")
    ensure_snapshot(con, "S2-2026-11-27", "2026-11-27", "Срез 2: конец ноября 2026")
    for i, s in enumerate(["low", "base", "high"], 1):
        con.execute("INSERT INTO model_scenario VALUES (?,?)", (s, i))
    for p, lo, ba, hi, unit, kind, source, comment in sd.MODEL_PARAMS:
        lo = ba if lo is None else lo
        hi = ba if hi is None else hi
        for scn, v in zip(("low", "base", "high"), (lo, ba, hi)):
            con.execute("INSERT INTO model_param VALUES ('CAN-01',?,?,?,?,?,?,?,?)", (p, scn, v, unit, kind, source, comment, now_iso()))
    for g in sd.DATA_GAPS:
        con.execute("INSERT INTO data_gap(candidate_id,area,gap_type,description,next_step) VALUES (?,?,?,?,?)", g)
    con.commit()
