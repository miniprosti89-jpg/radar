"""Детерминированный скоринг кандидатов по срезу. Вход - данные БД, правила - config.py. Никаких ручных «оценок на глаз»;
ручная правка возможна только через таблицу score_override с обязательным обоснованием."""
import json

from . import config
from .db import now_iso

BLOCK_LABELS = {"clinical": "клинические данные", "ru_need": "неудовлетворённая потребность в РФ", "competition": "конкурентная среда",
                "rights": "доступность прав", "tech_fit": "технологическое соответствие", "time": "срок вывода в РФ"}
PHASE_NO_RESULTS = {"I": 1.0, "I (ранняя)": 1.0, "I/II": 1.5, "II": 2.0, "II/III": 2.2, "III": 2.5}
PHASE_WITH_RESULTS = {"I": 1.5, "I (ранняя)": 1.5, "I/II": 2.2, "II": 3.0, "II/III": 3.5, "III": 4.0}
APPROVAL_TYPES = ("одобрение", "новое показание")
AVAILABLE = ("AVAILABLE", "AVAILABLE_WITH_NOT_REACHED")


def clamp(x, lo=0.0, hi=5.0):
    return max(lo, min(hi, x))


def ancestors(con, cohort_id, include_self=True):
    out, cur = [], cohort_id
    while cur:
        if include_self or cur != cohort_id:
            out.append(cur)
        row = con.execute("SELECT parent_id FROM cohort WHERE cohort_id=?", (cur,)).fetchone()
        cur = row["parent_id"] if row else None
    return out


def related_cohorts(con, a, b):
    """Когорты связаны, если одна является предком другой (или совпадают)."""
    return a == b or a in ancestors(con, b) or b in ancestors(con, a)


def _has_results(t, cutoff=None):
    """Результаты считаются известными на дату среза: опубликованные в реестре - только если дата <= среза.
    Кураторские статусы st_* (справочник организаторов) не имеют дат: считаются известными (ограничение, см. README)."""
    posted = t["results_first_posted"]
    posted_ok = bool(posted) and (cutoff is None or posted <= cutoff)
    return t["st_pfs"] in AVAILABLE or t["st_os"] in AVAILABLE or posted_ok


def _terminated_as_of(t, cutoff):
    """Статус «остановлено» учитывается, только если запись обновлена не позже даты среза (иначе это данные из будущего)."""
    return t["trial_status"] == "terminated" and (t["last_update_posted"] or "") <= cutoff


def score_clinical(con, cid, cutoff):
    trials = con.execute("SELECT t.* FROM trial t JOIN candidate_trial ct USING(trial_id) WHERE ct.candidate_id=?", (cid,)).fetchall()
    best, why = 0.0, "нет исследований"
    for t in trials:
        ph = t["phase"] or "I"
        res = _has_results(t, cutoff)
        lvl = (PHASE_WITH_RESULTS if res else PHASE_NO_RESULTS).get(ph, 1.0)
        if _terminated_as_of(t, cutoff) and not res:
            lvl = min(lvl, 1.0)
        if lvl > best:
            best, why = lvl, f"{t['name'] or t['trial_id']}: фаза {ph}, результаты {'есть' if res else 'не опубликованы'}"
    appr = con.execute("""SELECT event_date, country, event_type FROM event WHERE candidate_id=? AND section='registration'
        AND event_date<=? AND (event_type LIKE 'одобрение%' OR event_type LIKE 'новое показание%') ORDER BY event_date""", (cid, cutoff)).fetchall()
    if appr:
        best += 0.5
        why += f"; +0.5 регуляторное одобрение ({appr[0]['country']}, {appr[0]['event_date']})"
    return clamp(best), why, bool(appr), appr[0]["event_date"] if appr else None


def score_ru_need(con, cohort_id):
    for c in ancestors(con, cohort_id):
        rows = con.execute("SELECT inn, weight FROM ru_alternative WHERE cohort_id=?", (c,)).fetchall()
        if rows:
            s = sum(r["weight"] for r in rows)
            return clamp(5 - 0.6 * s, 1.0, 5.0), f"в РФ для когорты {c}: {len(rows)} альтернатив (взвешенно {s:g}; вес 0.5 = регистрация не сверена)"
    return 3.0, "данных об альтернативах в РФ нет - нейтральная оценка"


def score_competition(con, cohort_id):
    coh = [c for c in ancestors(con, cohort_id) if c != "C00"]
    q = ",".join("?" * len(coh))
    n = con.execute(f"""SELECT COUNT(*) FROM trial WHERE origin='organizer' AND cohort_id IN ({q})
        AND (st_os IN ('AVAILABLE','AVAILABLE_WITH_NOT_REACHED'))""", coh).fetchone()[0]
    return clamp(5 - n / 3, 1.0, 5.0), f"в когортах {','.join(coh)} {n} исследований с опубликованной OS (справочник организаторов; конкуренты в разработке не учтены)"


def estimate_launch_year(con, cid, cutoff, approved, approval_date):
    d_year = int(cutoff[:4])
    if approved:
        y = max(int(approval_date[:4]) + config.RU_LAG_YEARS, d_year + config.RU_LAG_YEARS)
        return y, f"одобрено {approval_date}; допущение: запуск в РФ через {config.RU_LAG_YEARS} г. от регистрации/текущего года"
    t = con.execute("""SELECT t.primary_completion_date d, t.phase p, t.st_pfs, t.st_os, t.results_first_posted FROM trial t
        JOIN candidate_trial ct USING(trial_id) WHERE ct.candidate_id=? AND t.primary_completion_date IS NOT NULL
        ORDER BY (t.phase LIKE '%III%') DESC, t.primary_completion_date LIMIT 1""", (cid,)).fetchone()
    if t:
        has_res = t["st_pfs"] in AVAILABLE or t["st_os"] in AVAILABLE or (t["results_first_posted"] and t["results_first_posted"] <= cutoff)
        pcd_year = int(t["d"][:4])
        if has_res or t["d"] <= cutoff:
            return d_year + config.READOUT_TO_LAUNCH_YEARS, f"результаты уже есть, не одобрено: допущение {config.READOUT_TO_LAUNCH_YEARS} г. до запуска"
        return pcd_year + config.READOUT_TO_LAUNCH_YEARS, f"считывание ~{t['d']} + допущение {config.READOUT_TO_LAUNCH_YEARS} г. до запуска в РФ"
    return d_year + 5, "сроки считывания неизвестны - консервативное допущение +5 лет"


def launch_score(year):
    if year <= 2027:
        return 5.0
    return {2028: 4.0, 2029: 3.0, 2030: 2.0}.get(year, 1.0)


def stop_penalty(con, ev, target_cohort):
    base = config.PENALTY_STOP.get(ev["reason_class"] or "unknown", -1.0)
    row = con.execute("SELECT cohort_id FROM trial WHERE trial_id=?", (ev["trial_id"],)).fetchone()
    factor, note = 1.0, ""
    if row and row["cohort_id"] and target_cohort and not related_cohorts(con, row["cohort_id"], target_cohort):
        factor, note = 0.5, f" (КИ в другой когорте {row['cohort_id']}, целевая {target_cohort}: штраф ×0.5)"
    return base * factor, f"остановка КИ, класс причины «{ev['reason_class'] or 'unknown'}»{note}"


def compute_scores(con, snapshot_label):
    snap = con.execute("SELECT * FROM snapshot WHERE label=?", (snapshot_label,)).fetchone()
    sid, cutoff = snap["snapshot_id"], snap["cutoff_date"]
    con.execute("DELETE FROM candidate_score WHERE snapshot_id=?", (sid,))
    con.execute("DELETE FROM score_penalty WHERE snapshot_id=?", (sid,))
    overrides = {(r["candidate_id"], r["block"]): r for r in con.execute("SELECT * FROM score_override")}
    result = {}
    for c in con.execute("SELECT * FROM candidate").fetchall():
        cid, coh = c["candidate_id"], c["target_cohort_id"]
        clin, w_clin, approved, adate = score_clinical(con, cid, cutoff)
        need, w_need = score_ru_need(con, coh)
        comp, w_comp = score_competition(con, coh)
        rights = config.RIGHTS_SCORE.get(c["rights_type"], 2.0)
        tech = config.MODALITY_FIT.get(c["modality"], 2.0)
        ly, w_ly = estimate_launch_year(con, cid, cutoff, approved, adate)
        blocks = {"clinical": (clin, w_clin), "ru_need": (need, w_need), "competition": (comp, w_comp),
                  "rights": (rights, f"тип прав «{c['rights_type']}»: {c['rights_note'] or ''}"),
                  "tech_fit": (tech, f"модальность «{c['modality']}» (допущение о возможностях площадки)"),
                  "time": (launch_score(ly), f"расчётный запуск в РФ ~{ly}: {w_ly}")}
        for b, (sc, why) in blocks.items():
            ov = overrides.get((cid, b))
            if ov:
                sc, why = ov["score"], f"РУЧНАЯ ПРАВКА: {ov['rationale']} (расчётное значение было {blocks[b][0]:.2f})"
            con.execute("INSERT INTO candidate_score VALUES (?,?,?,?,?,?)", (cid, sid, b, float(sc), why, 1 if ov else 0))
        pen_total = 0.0
        for ev in con.execute("SELECT * FROM event WHERE candidate_id=? AND event_date IS NOT NULL AND event_date<=?", (cid, cutoff)):
            pts, reason = 0.0, None
            if ev["event_type"] == "остановка исследования":
                pts, reason = stop_penalty(con, ev, coh)
            elif ev["event_type"].startswith(("отказ", "отзыв")):
                pts, reason = config.PENALTY_REGULATOR_REFUSAL, "отказ или отзыв регуляторного решения"
            elif ev["event_type"] == "перенос сроков считывания":
                pts, reason = config.PENALTY_DELAY, "перенос сроков считывания"
            if pts:
                con.execute("INSERT INTO score_penalty(candidate_id,snapshot_id,event_id,points,reason) VALUES (?,?,?,?,?)",
                            (cid, sid, ev["event_id"], pts, reason))
                pen_total += pts
        base = sum(con.execute("SELECT weight FROM score_weight WHERE block=?", (b,)).fetchone()[0] * v[0] for b, v in blocks.items())
        result[cid] = {"base": round(base, 3), "penalty": pen_total, "final": round(base + pen_total, 3), "launch_year": ly}
    con.commit()
    return result


def priority_change(con, label_old, label_new, status=None):
    q = """SELECT c.candidate_id, c.name, a.final_score s_old, b.final_score s_new, ROUND(b.final_score-a.final_score,3) delta
           FROM candidate c JOIN v_score_total a ON a.candidate_id=c.candidate_id
           JOIN v_score_total b ON b.candidate_id=c.candidate_id
           WHERE a.snapshot_id=(SELECT snapshot_id FROM snapshot WHERE label=?) AND b.snapshot_id=(SELECT snapshot_id FROM snapshot WHERE label=?)
           ORDER BY b.final_score DESC"""
    rows = [dict(r) for r in con.execute(q, (label_old, label_new))]
    if status:
        keep = {r[0] for r in con.execute("SELECT candidate_id FROM candidate WHERE status=?", (status,))}
        rows = [r for r in rows if r["candidate_id"] in keep]
    return rows


def set_override(con, candidate_id, block, score, rationale, author="expert"):
    from .db import log_manual_edit
    old = con.execute("SELECT score FROM score_override WHERE candidate_id=? AND block=?", (candidate_id, block)).fetchone()
    con.execute("INSERT OR REPLACE INTO score_override VALUES (?,?,?,?,?,?)", (candidate_id, block, score, rationale, author, now_iso()))
    log_manual_edit(con, "score_override", f"{candidate_id}/{block}", "score", old[0] if old else None, score, rationale, author)
