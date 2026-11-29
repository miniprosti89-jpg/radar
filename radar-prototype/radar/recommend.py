"""Правила решения: какое действие рекомендовать, главное основание, основной риск, условие пересмотра.
Допустимые автоматические решения: лицензирование, наблюдать, снизить приоритет.
Разработка и производство требуют данных о технологии и правах, которых нет в реестрах: назначаются экспертом вручную (is_manual=1)."""
from . import config
from .scoring import BLOCK_LABELS, related_cohorts


def decide(con, candidate_id, snapshot_label):
    snap = con.execute("SELECT * FROM snapshot WHERE label=?", (snapshot_label,)).fetchone()
    sid, cutoff = snap["snapshot_id"], snap["cutoff_date"]
    cand = con.execute("SELECT * FROM candidate WHERE candidate_id=?", (candidate_id,)).fetchone()
    tot = con.execute("SELECT * FROM v_score_total WHERE candidate_id=? AND snapshot_id=?", (candidate_id, sid)).fetchone()
    blocks = {r["block"]: r for r in con.execute("SELECT cs.*, w.weight FROM candidate_score cs JOIN score_weight w USING(block) "
                                                  "WHERE candidate_id=? AND snapshot_id=?", (candidate_id, sid))}
    pens = con.execute("""SELECT p.points, p.reason, e.event_type, e.event_date, e.reason_class, e.trial_id, e.verified FROM score_penalty p
        JOIN event e USING(event_id) WHERE p.candidate_id=? AND p.snapshot_id=? ORDER BY p.points""", (candidate_id, sid)).fetchall()
    final = tot["final_score"]
    approved = blocks["clinical"]["rationale"].find("одобрение") >= 0
    hard_stop = [p for p in pens if p["event_type"] == "остановка исследования" and p["reason_class"] in ("efficacy", "safety")
                 and "×0.5" not in (p["reason"] or "")]
    refusal = [p for p in pens if p["event_type"].startswith(("отказ", "отзыв"))]

    if hard_stop or refusal:
        action = "снизить приоритет"
        reason = "остановка исследования по эффективности/безопасности или отказ регулятора в целевой когорте"
    elif final < config.THRESH_LOW_PRIORITY:
        action = "снизить приоритет"
        reason = f"итоговый балл {final:.2f} ниже порога {config.THRESH_LOW_PRIORITY}"
    elif approved and blocks["rights"]["score"] >= config.RIGHTS_OPEN_MIN and blocks["clinical"]["score"] >= 3 \
            and final >= config.THRESH_LICENSE:
        action = "лицензирование"
        reason = "есть регуляторное одобрение, клинические данные и права потенциально доступны для переговоров"
    else:
        action = "наблюдать"
        failed = []
        if not approved:
            failed.append("нет регуляторного одобрения")
        if blocks["rights"]["score"] < config.RIGHTS_OPEN_MIN:
            failed.append(f"права для РФ не подтверждены как доступные (тип «{cand['rights_type']}»)")
        if blocks["clinical"]["score"] < 3:
            failed.append("клинических данных недостаточно (нет результатов III фазы)")
        if final < config.THRESH_LICENSE:
            failed.append(f"итоговый балл {final:.2f} ниже порога лицензирования {config.THRESH_LICENSE}")
        reason = "условия для лицензирования не выполнены: " + "; ".join(failed)

    unverified = sum(p["points"] for p in pens if not p["verified"])
    if unverified and ((final < config.THRESH_LOW_PRIORITY) != (final - unverified < config.THRESH_LOW_PRIORITY)):
        reason += f". ВНИМАНИЕ: решение зависит от несверенных событий (штрафы {unverified:+.1f}); без них итог {final - unverified:.2f}"
    top = max(blocks.values(), key=lambda b: b["score"] * b["weight"])
    main_reason = f"{reason}. Сильнейший блок: {BLOCK_LABELS[top['block']]} ({top['score']:.1f}) - {top['rationale']}"

    if pens:
        w = pens[0]
        main_risk = f"{w['reason']} ({w['event_date']}, штраф {w['points']:+.1f})" + ("" if w["verified"] else " [событие не сверено с первоисточником]")
    else:
        low = max(blocks.values(), key=lambda b: (5 - b["score"]) * b["weight"])
        main_risk = f"слабейший блок: {BLOCK_LABELS[low['block']]} ({low['score']:.1f}) - {low['rationale']}"

    revisit = []
    fut = con.execute("""SELECT event_type, event_date, description FROM event WHERE candidate_id=? AND is_estimate=1 AND event_date>?
        ORDER BY event_date LIMIT 1""", (candidate_id, cutoff)).fetchone()
    if fut:
        revisit.append(f"ожидаемое событие {fut['event_date']}: {fut['event_type']}")
    if blocks["rights"]["score"] < config.RIGHTS_OPEN_MIN:
        revisit.append("появление возможности лицензирования для территории РФ")
    if (cand["ru_status"] or "").startswith(("в РФ не", "нет")):
        revisit.append("регистрация в РФ / подтверждение показания в ГРЛС")
    if not approved:
        revisit.append("результаты III фазы или регистрация в США/ЕС/КНР")
    revisit_s = "; ".join(revisit) or "выход новых клинических или регуляторных данных"

    con.execute("INSERT OR REPLACE INTO recommendation VALUES (?,?,?,?,?,?,?,0)",
                (candidate_id, sid, action, main_reason, main_risk, revisit_s, final))
    return {"action": action, "final": final, "main_reason": main_reason, "main_risk": main_risk, "revisit": revisit_s}


def decide_all(con, snapshot_label):
    manual = {r["candidate_id"] for r in con.execute(
        "SELECT candidate_id FROM recommendation r JOIN snapshot s USING(snapshot_id) WHERE s.label=? AND is_manual=1", (snapshot_label,))}
    out = {}
    for c in con.execute("SELECT candidate_id FROM candidate"):
        if c["candidate_id"] not in manual:
            out[c["candidate_id"]] = decide(con, c["candidate_id"], snapshot_label)
    con.commit()
    return out
