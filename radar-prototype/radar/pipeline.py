"""Конвейер: загрузка -> нормализация -> разрешение сущностей -> события. Идемпотентен: повторный запуск не плодит дубли."""
import hashlib
import json
from datetime import date
from pathlib import Path

from . import config
from .db import ensure_snapshot, now_iso, run_logged
from .events import derive_events, diff_records, insert_event
from .normalize import classify_cohort, is_prostate, phase_section
from .resolve import AliasIndex, find_existing_trial, link_registry_ids, norm_key, resolve_interventions
from .seed import add_source
from .sources import ctgov, openfda
from .sources.base import SourceUnavailable, http_get_json


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _source_id(con, key):
    return add_source(con, key)


def save_raw(con, snapshot_id, source, record_id, payload):
    con.execute("""INSERT INTO raw_record(snapshot_id,source,record_id,fetched_at,content_hash,payload) VALUES (?,?,?,?,?,?)
        ON CONFLICT(snapshot_id,source,record_id) DO UPDATE SET fetched_at=excluded.fetched_at,
        content_hash=excluded.content_hash, payload=excluded.payload""",
                (snapshot_id, source, record_id, now_iso(), _hash(payload), json.dumps(payload, ensure_ascii=False)))


REGISTRY_FIELDS = ["phase", "phase_raw", "status_raw", "sponsor", "sponsor_class", "primary_purpose", "why_stopped", "allocation", "start_date", "start_date_type",
                   "primary_completion_date", "primary_completion_type", "completion_date", "first_posted", "last_update_posted",
                   "results_first_posted"]


def upsert_trial(con, p, origin_default="registry"):
    """Создаёт или обновляет trial. Дубли между реестрами устраняются по любому известному идентификатору.
    Кураторские поля (disease_state, результаты, N организаторов) у существующих записей не перезаписываются."""
    existing = find_existing_trial(con, p["registry_ids"])
    cond_text = " ".join(p["conditions"] + p["keywords"] + [p["title"] or "", p["title_official"] or ""] + p["arm_labels"] +
                         [n for iv in p["interventions"] for n in iv["names"]])
    cl = classify_cohort(cond_text)
    if existing:
        trial_id, created = existing, False
        row = con.execute("SELECT origin, n_enrolled, cohort_confidence FROM trial WHERE trial_id=?", (trial_id,)).fetchone()
        sets = {k: p.get(k) for k in REGISTRY_FIELDS}
        sets["status_raw"] = p.get("status_raw")
        sets["trial_status"] = p.get("status")
        sets["conditions"] = "; ".join(p["conditions"])
        if row["origin"] != "organizer":
            if row["n_enrolled"] is None and p.get("enrollment") is not None:
                sets["n_enrolled"] = p["enrollment"]
            if (row["cohort_confidence"] or 0) < cl["confidence"]:
                sets.update(cohort_id=cl["cohort_id"], cohort_confidence=cl["confidence"], cohort_rules=";".join(cl["rules"]))
        else:
            sets.pop("phase", None)                    # у организаторов фаза уже задана (в т.ч. совмещённая)
            sets.pop("phase_raw", None)
        sets = {k: v for k, v in sets.items() if v is not None or k in ("why_stopped",)}
        con.execute(f"UPDATE trial SET {','.join(k+'=?' for k in sets)} WHERE trial_id=?", [*sets.values(), trial_id])
        link_registry_ids(con, trial_id, p["registry_ids"])        # новые вторичные ID (jRCT, EUCT) приклеиваются к той же записи
    else:
        trial_id, created = f"CT-{p['nct_id']}", True
        con.execute("""INSERT INTO trial(trial_id,origin,name,title_official,phase,phase_raw,disease_state,conditions,n_enrolled,allocation,
            trial_status,status_raw,sponsor,sponsor_class,primary_purpose,why_stopped,start_date,start_date_type,primary_completion_date,primary_completion_type,
            completion_date,first_posted,last_update_posted,results_first_posted,cohort_id,cohort_confidence,cohort_rules,checked_date,source_urls)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (trial_id, origin_default, p["title"], p["title_official"], p["phase"], p["phase_raw"], "; ".join(p["conditions"][:3]),
                     "; ".join(p["conditions"]), p["enrollment"], p["allocation"], p["status"], p["status_raw"], p["sponsor"], p["sponsor_class"], p["primary_purpose"], p["why_stopped"],
                     p["start_date"], p["start_date_type"], p["primary_completion_date"], p["primary_completion_type"], p["completion_date"],
                     p["first_posted"], p["last_update_posted"], p["results_first_posted"], cl["cohort_id"], cl["confidence"],
                     ";".join(cl["rules"]), now_iso()[:10], p["url"]))
        link_registry_ids(con, trial_id, p["registry_ids"], primary=("ClinicalTrials.gov", p["nct_id"]))
    return trial_id, created


def attach_candidates(con, trial_id, res, p, cohort_id):
    """Связывает исследование с кандидатами; для найденных по коду разработки молекул создаёт кандидата-черновик."""
    cands = set()
    for did in res["drug_ids"]:
        for r in con.execute("SELECT candidate_id FROM candidate WHERE drug_id=?", (did,)).fetchall():
            cands.add(r["candidate_id"])
    for did, code in res["discovered"]:
        cid = f"CAN-D{did:03d}"
        con.execute("""INSERT OR IGNORE INTO candidate(candidate_id,drug_id,name,developer,target_cohort_id,rights_holder,rights_type,
            status,first_seen,ru_status,patent_note) VALUES (?,?,?,?,?,?,?,'discovered',?,?,?)""",
                    (cid, did, code, p.get("sponsor"), cohort_id, p.get("sponsor"), "unknown", now_iso()[:10],
                     "не проверено", "Не проверено"))
        cands.add(cid)
    for cid in cands:
        con.execute("INSERT OR IGNORE INTO candidate_trial VALUES (?,?)", (cid, trial_id))
    # все кандидаты, уже связанные с исследованием (например, через seed)
    linked = {r["candidate_id"] for r in con.execute("SELECT candidate_id FROM candidate_trial WHERE trial_id=?", (trial_id,))}
    return sorted(linked)


def discovery_allowed(p, name):
    """Фильтр обнаружения: молекула берётся как кандидат только если все условия выполнены. Причины отказа возвращаются для аудита."""
    reasons = []
    if (p.get("sponsor_class") or "") not in config.DISCOVERY_SPONSOR_CLASSES:
        reasons.append(f"спонсор не промышленный ({p.get('sponsor_class')})")
    if p.get("phase") not in config.DISCOVERY_PHASES:
        reasons.append(f"фаза {p.get('phase')} вне {config.DISCOVERY_PHASES}")
    if (p.get("primary_purpose") not in config.THERAPEUTIC_PURPOSES):
        reasons.append(f"цель исследования {p.get('primary_purpose')}")
    if name.strip().lower() not in set(p.get("experimental_interventions") or []):
        reasons.append("не вмешательство экспериментальной группы")
    fp = p.get("first_posted") or ""
    if fp and int(fp[:4]) < date.today().year - config.DISCOVERY_MAX_AGE_YEARS:
        reasons.append(f"запись старше {config.DISCOVERY_MAX_AGE_YEARS} лет ({fp})")
    return (not reasons), reasons


def ingest_ctgov_study(con, study, index, snapshot_id, window, stats, discover=True):
    p = ctgov.parse_study(study)
    text = " ".join(p["conditions"] + p["keywords"] + [p["title"] or "", p["title_official"] or ""])
    if not is_prostate(text):
        stats["skipped_non_prostate"] = stats.get("skipped_non_prostate", 0) + 1
        return None
    known = find_existing_trial(con, p["registry_ids"])
    if not known and p.get("primary_purpose") not in config.THERAPEUTIC_PURPOSES:
        stats["skipped_non_therapeutic"] = stats.get("skipped_non_therapeutic", 0) + 1     # диагностика, скрининг и т.п.
        return None
    save_raw(con, snapshot_id, "ctgov", p["nct_id"], study)
    trial_id, created = upsert_trial(con, p)
    stats["trials_new" if created else "trials_updated"] = stats.get("trials_new" if created else "trials_updated", 0) + 1
    res = resolve_interventions(con, index, trial_id, ctgov.all_intervention_names(p), now_iso()[:10], create_discovered=discover,
                                gate=lambda name: discovery_allowed(p, name), stats=stats)
    cohort_id = con.execute("SELECT cohort_id FROM trial WHERE trial_id=?", (trial_id,)).fetchone()["cohort_id"]
    cands = attach_candidates(con, trial_id, res, p, cohort_id)
    stats["discovered"] = stats.get("discovered", 0) + len(res["discovered"])
    sid = _source_id(con, "ctgov")
    n_ev = 0
    for ev in derive_events(p, window, is_candidate_trial=bool(cands)):
        for cid in (cands or [None]):
            n_ev += insert_event(con, ev, cid, trial_id, sid)
    stats["events"] = stats.get("events", 0) + n_ev
    return trial_id


def run_ctgov(con, date_from, date_to, snapshot_label, snapshot_cutoff=None, condition=None, phases=None,
              studies=None, discover=True, getter=http_get_json):
    """Загрузка окна из ClinicalTrials.gov. Если передан studies (список сырых записей) - офлайн-режим для тестов и демо."""
    window = (date_from, date_to)
    sid = ensure_snapshot(con, snapshot_label, snapshot_cutoff or date_to, f"ClinicalTrials.gov, окно обновлений {date_from}..{date_to}")
    index = AliasIndex(con)
    with run_logged(con, f"ctgov {date_from}..{date_to}", note=snapshot_label) as stats:
        source = studies if studies is not None else ctgov.fetch_window(date_from, date_to, condition, phases, stats, getter=getter)
        for st in source:
            if studies is not None:
                stats["records_fetched"] += 1
            ingest_ctgov_study(con, st, index, sid, window, stats, discover)
        con.commit()
        return dict(stats)


def enrich_known_trials(con, snapshot_label, window, studies=None, getter=http_get_json):
    """Подтягивает факты из реестра по уже известным NCT (seed и организаторы): даты, статус, N, причина остановки."""
    sid = ensure_snapshot(con, snapshot_label, window[1], "Обогащение известных исследований из реестра")
    index = AliasIndex(con)
    ncts = [r["reg_id"] for r in con.execute(
        "SELECT reg_id FROM trial_registry_id r JOIN trial t USING(trial_id) WHERE registry='ClinicalTrials.gov' AND t.origin IN ('seed','organizer')")]
    with run_logged(con, "enrich known trials", note=snapshot_label) as stats:
        if studies is None:
            studies = []
            for n in ncts:
                try:
                    studies.append(getter(f"{config.CTGOV_BASE}/{n}", None, stats))
                except SourceUnavailable as e:
                    con.execute("INSERT INTO data_gap(candidate_id,area,gap_type,description,next_step) VALUES (NULL,?,?,?,?)",
                                (f"CT.gov {n}", "unavailable", str(e)[:200], "Повторить загрузку"))
        wanted = set(ncts)
        for st in studies:
            nid = st.get("protocolSection", {}).get("identificationModule", {}).get("nctId")
            if nid in wanted:
                stats["records_fetched"] += 1
                ingest_ctgov_study(con, st, index, sid, window, stats, discover=False)
        con.commit()
        return dict(stats)


# ---------- openFDA ----------
def ingest_fda(con, apps, window, stats=None):
    """Одобрения FDA в окне -> события для наблюдаемых препаратов. Сверяет и подтверждает ранее внесённые вручную события."""
    index = AliasIndex(con)
    sid = _source_id(con, "openfda")
    date_from, date_to = window
    n_new = n_verified = 0
    for app in apps:
        a = openfda.parse_application(app)
        drug_ids = set()
        for ing in a["ingredients"]:
            ids, _ = index.match(ing)
            drug_ids |= ids
        if not drug_ids:
            continue
        cands = [r["candidate_id"] for did in drug_ids for r in con.execute("SELECT candidate_id FROM candidate WHERE drug_id=?", (did,))]
        for sub in a["submissions"]:
            typ = openfda.submission_to_event_type(sub)
            if not typ or not (date_from <= sub["date"] <= date_to):
                continue
            url = sub["letter_url"] or sub["label_url"]
            desc = (f"{typ}: {', '.join(a['brands']) or ', '.join(a['ingredients'])} ({a['application_number']}, заявка №{sub['number']}, "
                    f"{sub['class_desc'] or sub['class_code']}), спонсор {a['sponsor']}. Показание по данным Drugs@FDA не указано: прочитать письмо FDA")
            ev = {"event_type": typ, "event_date": sub["date"], "event_date_basis": "Drugs@FDA: submission_status_date",
                  "section": "registration", "country": "US", "description": desc, "priority_effect": "up" if sub["type"] == "ORIG" else "neutral",
                  "reason_class": None, "is_estimate": 0, "source_url": url, "publish_date": sub["date"], "verified": 1}
            for cid in (cands or [None]):
                match = None
                if cid:
                    match = con.execute("""SELECT event_id FROM event WHERE candidate_id=? AND country='US' AND section='registration'
                        AND event_date=? AND origin='seed'""", (cid, sub["date"])).fetchone()
                if match:   # ранее внесённое событие подтверждено первоисточником
                    con.execute("""UPDATE event SET verified=1, source_id=?, source_url=?, event_date_basis=?,
                        description=description||' [подтверждено Drugs@FDA: '||?||']' WHERE event_id=?""",
                                (sid, url, ev["event_date_basis"], f"заявка {a['application_number']} №{sub['number']}", match["event_id"]))
                    n_verified += 1
                else:
                    tid = None
                    if cid:
                        r = con.execute("SELECT trial_id FROM candidate_trial WHERE candidate_id=? LIMIT 1", (cid,)).fetchone()
                        tid = r["trial_id"] if r else None
                    n_new += insert_event(con, ev, cid, tid, sid)
    con.commit()
    return {"new": n_new, "verified_seed": n_verified}


def run_fda(con, date_from, date_to, apps=None, getter=http_get_json):
    with run_logged(con, f"openfda {date_from}..{date_to}") as stats:
        if apps is None:
            index = AliasIndex(con)
            names = [r["inn_en"] for r in con.execute("SELECT inn_en FROM drug WHERE inn_en IS NOT NULL")]
            apps, seen = [], set()
            for nm in names:                       # запрос по каждому наблюдаемому веществу (охват = наш список наблюдения)
                for app in openfda.fetch_by_ingredient(nm, stats, getter):
                    if app["application_number"] not in seen:
                        seen.add(app["application_number"])
                        apps.append(app)
            stats["records_fetched"] = len(apps)
        res = ingest_fda(con, apps, (date_from, date_to), stats)
        stats.update(res)
        return dict(stats)


# ---------- Сравнение срезов ----------
def diff_snapshots(con, old_label, new_label):
    """События-изменения между двумя сохранёнными срезами (по raw_record)."""
    old = con.execute("SELECT snapshot_id FROM snapshot WHERE label=?", (old_label,)).fetchone()["snapshot_id"]
    new = con.execute("SELECT snapshot_id FROM snapshot WHERE label=?", (new_label,)).fetchone()["snapshot_id"]
    sid = _source_id(con, "ctgov")
    n = 0
    for r in con.execute("""SELECT n.record_id, o.payload AS old_p, n.payload AS new_p FROM raw_record n JOIN raw_record o
            ON o.source=n.source AND o.record_id=n.record_id AND o.snapshot_id=? WHERE n.snapshot_id=? AND n.source='ctgov'
            AND o.content_hash<>n.content_hash""", (old, new)).fetchall():
        po, pn = ctgov.parse_study(json.loads(r["old_p"])), ctgov.parse_study(json.loads(r["new_p"]))
        row = con.execute("SELECT trial_id FROM trial_registry_id WHERE registry='ClinicalTrials.gov' AND reg_id=?", (r["record_id"],)).fetchone()
        if not row:
            continue
        cands = [x["candidate_id"] for x in con.execute("SELECT candidate_id FROM candidate_trial WHERE trial_id=?", (row["trial_id"],))]
        for ev in diff_records(po, pn):
            for cid in (cands or [None]):
                n += insert_event(con, ev, cid, row["trial_id"], sid)
    con.commit()
    return n


def load_fixture(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return list(data.values()) if isinstance(data, dict) else data
