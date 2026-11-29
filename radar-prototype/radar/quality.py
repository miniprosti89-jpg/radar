"""Контроль качества: полнота (recall) против эталонного набора, точность (precision) по ручной разметке, повторы, пробелы,
время и стоимость запуска, объём ручных правок. Это отдельные измеримые показатели для критериев жюри."""
import csv
from datetime import date
from pathlib import Path

from . import config


def load_gold(con, path=None):
    p = Path(path or config.SEED_DIR / "gold_events.csv")
    con.execute("DELETE FROM gold_event")
    with open(p, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            con.execute("INSERT INTO gold_event(trial_ref,candidate_id,event_type,event_date,note) VALUES (?,?,?,?,?)",
                        (r["trial_ref"], r["candidate_id"], f"{r['section']}|{r['event_type_like']}|{r['tolerance_days']}", r["event_date"], r["note"]))
    con.commit()


def _days(a, b):
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def evaluate_recall(con):
    gold = con.execute("SELECT * FROM gold_event").fetchall()
    found, missed = [], []
    for g in gold:
        section, like, tol = g["event_type"].split("|")
        q = "SELECT e.event_id, e.event_date, e.event_type FROM event e WHERE e.section=? AND e.event_type LIKE ? AND e.event_date IS NOT NULL"
        args = [section, like]
        if g["trial_ref"]:
            q += " AND e.trial_id IN (SELECT trial_id FROM trial_registry_id WHERE reg_id=?)"
            args.append(g["trial_ref"])
        if g["candidate_id"]:
            q += " AND e.candidate_id=?"
            args.append(g["candidate_id"])
        hit = [r for r in con.execute(q, args) if _days(r["event_date"], g["event_date"]) <= int(tol)]
        (found if hit else missed).append({"gold": dict(g), "event_id": hit[0]["event_id"] if hit else None})
    n = len(gold)
    return {"gold_total": n, "found": len(found), "recall": (len(found) / n) if n else None, "missed": [m["gold"] for m in missed]}


def evaluate_precision(con):
    r = {row["verdict"]: row["n"] for row in con.execute("SELECT verdict, COUNT(*) n FROM event_review GROUP BY verdict")}
    t, f = r.get("true", 0), r.get("false", 0)
    return {"reviewed": sum(r.values()), "true": t, "false": f, "duplicate": r.get("duplicate", 0),
            "precision": (t / (t + f)) if (t + f) else None}


def summary(con):
    q = lambda s: con.execute(s).fetchone()[0]
    dup_title = con.execute("""SELECT COUNT(*) FROM (SELECT LOWER(title_official) t, COUNT(DISTINCT trial_id) n FROM trial
        WHERE title_official IS NOT NULL GROUP BY LOWER(title_official) HAVING n>1)""").fetchone()[0]
    return {
        "events_total": q("SELECT COUNT(*) FROM event"),
        "events_auto": q("SELECT COUNT(*) FROM event WHERE origin='auto'"),
        "events_verified": q("SELECT COUNT(*) FROM event WHERE verified=1"),
        "events_unverified": q("SELECT COUNT(*) FROM event WHERE verified=0"),
        "events_estimate_dates": q("SELECT COUNT(*) FROM event WHERE is_estimate=1"),
        "events_without_date": q("SELECT COUNT(*) FROM event WHERE event_date IS NULL"),
        "trials_total": q("SELECT COUNT(*) FROM trial"),
        "trials_with_multiple_registry_ids": q("SELECT COUNT(*) FROM v_duplicate_trial_ids"),
        "possible_duplicate_trials_by_title": dup_title,
        "unresolved_names_open": q("SELECT COUNT(*) FROM unresolved_alias WHERE status='open'"),
        "discovered_candidates": q("SELECT COUNT(*) FROM candidate WHERE status='discovered'"),
        "ru_registration_unverified": q("SELECT COUNT(*) FROM ru_registration WHERE grls_status='не сверен'"),
        "assumptions_in_model": q("SELECT COUNT(DISTINCT param) FROM model_param WHERE kind='assumption'"),
        "data_gaps": q("SELECT COUNT(*) FROM data_gap"),
        "manual_edits": q("SELECT COUNT(*) FROM manual_edit"),
        "score_overrides": q("SELECT COUNT(*) FROM score_override"),
        "runs": q("SELECT COUNT(*) FROM run_log"),
        "run_seconds_total": round(q("SELECT COALESCE(SUM(duration_s),0) FROM run_log"), 1),
        "api_calls_total": q("SELECT COALESCE(SUM(api_calls),0) FROM run_log"),
        "llm_cost_usd_total": q("SELECT COALESCE(SUM(llm_cost_usd),0) FROM run_log"),
    }
