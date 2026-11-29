"""Отчёты: выпуск радара, досье кандидата (по структуре кейса), редактируемая Excel-модель с формулами."""
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config, quality, ru_model
from .scoring import BLOCK_LABELS, priority_change

ACTION_NOTE = {"наблюдать": "наблюдать", "снизить приоритет": "снизить приоритет", "лицензирование": "лицензирование"}
SECTION_LABEL = {"phase1": "I фаза", "phase2": "II фаза (включая I/II)", "phase3": "III фаза (включая II/III)", "registration": "Регистрация"}


def _md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join("" if x is None else str(x).replace("\n", " ").replace("|", "/") for x in r) + " |")
    return "\n".join(out)


def _new_patients(con):
    row = con.execute("SELECT value FROM ru_epidemiology WHERE indicator LIKE 'Пациенты с впервые%'").fetchone()
    return row[0] if row else float("nan")


def _fmt_rub(x):
    return f"{x/1e6:,.1f} млн ₽".replace(",", " ")


# ------------------------- Выпуск -------------------------
def render_release(con, date_from, date_to, snap_old, snap_new):
    ev = con.execute("""SELECT e.*, c.name cname, t.name tname FROM event e LEFT JOIN candidate c USING(candidate_id)
        LEFT JOIN trial t ON t.trial_id=e.trial_id WHERE e.event_date BETWEEN ? AND ? ORDER BY e.section, e.event_date""",
                     (date_from, date_to)).fetchall()
    L = [f"# Выпуск радара: {date_from} — {date_to}", "",
         f"Сформирован {date.today().isoformat()}. Срезы сравнения: {snap_old} → {snap_new}. Событий в окне: {len(ev)}.", ""]
    for sec in ("phase1", "phase2", "phase3", "registration"):
        part = [e for e in ev if e["section"] == sec]
        L += [f"## {SECTION_LABEL[sec]} ({len(part)})", ""]
        if part:
            L.append(_md_table(["Дата", "Страна", "Кандидат", "Событие", "Влияние", "Проверено", "Описание", "Источник"],
                               [(e["event_date"] + (" (оценка)" if e["is_estimate"] else ""), e["country"], e["cname"] or "-", e["event_type"],
                                 e["priority_effect"], "да" if e["verified"] else "нет", e["description"][:220], e["source_url"] or "-") for e in part]))
        else:
            L.append("Событий нет.")
        L.append("")
    L += ["## Кандидаты и изменение приоритета", ""]
    seeds = {r["candidate_id"] for r in con.execute("SELECT candidate_id FROM candidate WHERE status='seed'")}
    ch = [c for c in priority_change(con, snap_old, snap_new) if c["candidate_id"] in seeds]
    rec = {r["candidate_id"]: r for r in con.execute(
        "SELECT r.* FROM recommendation r JOIN snapshot s USING(snapshot_id) WHERE s.label=?", (snap_new,))}
    L.append(_md_table(["Кандидат", f"Балл {snap_old}", f"Балл {snap_new}", "Δ", "Решение", "Главное основание"],
                       [(c["name"], c["s_old"], c["s_new"], f"{c['delta']:+.2f}", rec[c["candidate_id"]]["action"] if c["candidate_id"] in rec else "-",
                         (rec[c["candidate_id"]]["main_reason"][:200] if c["candidate_id"] in rec else "")) for c in ch]))
    L += ["", "### События, изменившие приоритет (штрафы в срезе " + snap_new + ")", ""]
    pens = con.execute("""SELECT c.name, e.event_date, e.event_type, p.points, p.reason, CASE e.verified WHEN 1 THEN 'да' ELSE 'нет' END FROM score_penalty p
        JOIN event e USING(event_id) JOIN candidate c ON c.candidate_id=p.candidate_id JOIN snapshot s ON s.snapshot_id=p.snapshot_id
        WHERE s.label=? AND c.status='seed' ORDER BY p.points""", (snap_new,)).fetchall()
    L.append(_md_table(["Кандидат", "Дата", "Событие", "Баллы", "Основание", "Событие сверено"], [tuple(r) for r in pens]) if pens else "Штрафов нет.")
    L += ["", "## Новые молекулы, найденные радаром (кандидаты-черновики, требуют проверки человеком)", ""]
    disc = con.execute("""SELECT c.candidate_id, c.name, c.developer, c.target_cohort_id, MIN(t.phase) phase, MAX(t.first_posted) fp, COUNT(*) n,
        (SELECT ROUND(final_score,2) FROM v_score_total v WHERE v.candidate_id=c.candidate_id AND v.snapshot_id=(SELECT snapshot_id FROM snapshot WHERE label=?)) sc
        FROM candidate c JOIN candidate_trial ct USING(candidate_id) JOIN trial t USING(trial_id)
        WHERE c.status='discovered' GROUP BY c.candidate_id ORDER BY fp DESC""", (snap_new,)).fetchall()
    if disc:
        L.append(f"Найдено {len(disc)} молекул по кодам разработки (фильтры: промышленный спонсор, лечебная цель, экспериментальная группа, фаза I–II, запись не старше {config.DISCOVERY_MAX_AGE_YEARS} лет). Показаны первые 25 по дате регистрации. Балл ориентировочный: права, модальность и статус в РФ не проверены.\n")
        L.append(_md_table(["ID", "Код", "Разработчик", "Когорта", "Фаза", "Регистрация", "Исследований", "Балл"],
                           [(d["candidate_id"], d["name"], d["developer"], d["target_cohort_id"], d["phase"], d["fp"], d["n"], d["sc"]) for d in disc[:25]]))
    else:
        L.append("В загруженном окне новых молекул по кодам разработки не найдено.")
    L += ["", "## Пробелы и ограничения данных", ""]
    L.append(_md_table(["Область", "Тип", "Описание", "Следующий шаг"],
                       [(g["area"], g["gap_type"], g["description"], g["next_step"]) for g in con.execute("SELECT * FROM data_gap")]))
    q = quality.summary(con)
    L += ["", "## Качество запуска", "",
          f"События: всего {q['events_total']}, автоматических {q['events_auto']}, сверено с первоисточником {q['events_verified']}, не сверено {q['events_unverified']}; "
          f"оценочных дат {q['events_estimate_dates']}. Исследований: {q['trials_total']}, с несколькими реестровыми номерами (слиты в одну запись): {q['trials_with_multiple_registry_ids']}. "
          f"Запусков: {q['runs']}, время {q['run_seconds_total']} с, запросов к API {q['api_calls_total']}, стоимость LLM ${q['llm_cost_usd_total']:.2f}; ручных правок {q['manual_edits']}."]
    rc = quality.evaluate_recall(con)
    if rc["gold_total"]:
        L.append(f"\nПолнота против эталонного набора: {rc['found']}/{rc['gold_total']} ({rc['recall']:.0%}).")
    return "\n".join(L)


# ------------------------- Досье -------------------------
def render_dossier(con, candidate_id, snapshot_label):
    c = con.execute("SELECT * FROM candidate WHERE candidate_id=?", (candidate_id,)).fetchone()
    snap = con.execute("SELECT * FROM snapshot WHERE label=?", (snapshot_label,)).fetchone()
    coh = con.execute("SELECT * FROM cohort WHERE cohort_id=?", (c["target_cohort_id"],)).fetchone()
    L = [f"# Досье: {c['name']}", "", f"Срез: {snapshot_label} (данные на {snap['cutoff_date']}). Кандидат: {candidate_id}, статус записи: {c['status']}.", "",
         "## 1. Когорта пациентов", "",
         f"- Целевая когорта: **{coh['name']}** ({coh['cohort_id']}); стадия {coh['stage']}, метастазы {coh['metastases']}, гормональная чувствительность {coh['hormone_sensitivity']}, линия {coh['line']}, биомаркер {coh['biomarker'] or 'нет'}.",
         f"- Численность когорты по РФ: {'нет данных в источниках (см. пробелы)' if coh['ru_patients'] is None else coh['ru_patients']}; приток впервые выявленных (2024): "
         f"{_new_patients(con):.0f} (Каприн и соавт., 2025, табл. 51).", "",
         "## 2. Препарат и схема лечения", "",
         f"- Разработчик: {c['developer']}; механизм: {c['mechanism']}; модальность: {c['modality']}.", ""]
    trials = con.execute("SELECT t.* FROM trial t JOIN candidate_trial ct USING(trial_id) WHERE ct.candidate_id=? ORDER BY t.phase DESC", (candidate_id,)).fetchall()
    L.append(_md_table(["Исследование", "Фаза", "Реестры", "Статус", "N", "Эксперимент", "Контроль", "Первичное завершение"],
                       [(t["name"], t["phase"] or "—",
                         ", ".join(f"{r['registry']}:{r['reg_id']}" for r in con.execute("SELECT * FROM trial_registry_id WHERE trial_id=?", (t["trial_id"],))),
                         t["status_raw"] or t["trial_status"] or "не проверен", t["n_enrolled"], t["experimental_arm"], t["control_arm"],
                         f"{t['primary_completion_date']} ({t['primary_completion_type']})" if t["primary_completion_date"] else "—") for t in trials]))
    L += ["", "## 3. Клинические доказательства", ""]
    for t in trials:
        L += [f"**{t['name']}** (фаза {t['phase'] or '—'}; проверено {t['checked_date']})", "",
              f"- {t['progression_endpoint_type'] or 'Точка прогрессирования'}: {t['progression_result'] or 'не извлечено (не означает отсутствие эффекта)'}",
              f"- OS: {t['os_result'] or 'не извлечено'}", f"- Безопасность: {t['safety_result'] or 'не извлечено'}",
              f"- Ограничения: {t['context_limits'] or '—'}", f"- Статусы извлечения: PFS {t['st_pfs']}, OS {t['st_os']}, ORR {t['st_orr']}, безопасность {t['st_safety']}", ""]
    L += ["## 4. Конкуренты и российская практика", "",
          "Сравнение только внутри того же состояния болезни; медианы разных исследований напрямую не ранжируются.", ""]
    from .scoring import ancestors
    coh_set = [x for x in ancestors(con, c["target_cohort_id"]) if x != "C00"]
    q = ",".join("?" * len(coh_set))
    comp = con.execute(f"SELECT * FROM trial WHERE origin='organizer' AND cohort_id IN ({q}) AND st_os IN ('AVAILABLE','AVAILABLE_WITH_NOT_REACHED') ORDER BY cohort_id, name", coh_set).fetchall()
    L.append(_md_table(["Исследование", "Когорта", "Фаза", "Схема", "Контроль", "Точка", "Результат точки", "OS"],
                       [(t["name"], t["cohort_id"], t["phase"], t["experimental_arm"], t["control_arm"], t["progression_endpoint_type"],
                         (t["progression_result"] or "")[:90], (t["os_result"] or "")[:90]) for t in comp]))
    alts = []
    for cid in ancestors(con, c["target_cohort_id"]):
        alts = con.execute("SELECT * FROM ru_alternative WHERE cohort_id=?", (cid,)).fetchall()
        if alts:
            break
    L += ["", "**Альтернативы, зарегистрированные в РФ (из справочника организаторов; статус ГРЛС не сверен):**", "",
          _md_table(["МНН", "Режим", "Вес", "Источник"], [(a["inn"], a["regimen"], a["weight"], a["source"]) for a in alts]), ""]
    L += ["## 5. Годовая потребность и выручка в РФ", ""]
    if con.execute("SELECT COUNT(*) FROM model_param WHERE candidate_id=?", (candidate_id,)).fetchone()[0]:
        res = ru_model.run_scenarios(con, candidate_id)
        base = ru_model.load_params(con, candidate_id, "base")
        L.append(f"Год расчёта: {res['base']['year']}. Допущения и факты - в таблице ниже (kind: fact | assumption). Расчёт - детерминированный, см. `ru_model.py`.")
        L += ["", _md_table(["Шаг воронки (base)", "Значение", "Тип"],
                            [(ru_model.FUNNEL_LABELS[s], f"{v:,.1f}".replace(",", " "), base[s]["kind"]) for s, v in res["base"]["funnel"]]), "",
              _md_table(["Сценарий", "Стартов за год", "Упаковок за год", "Выручка"],
                        [(s, f"{r['year_starts']:.1f}", f"{r['year_packs']:.0f}", _fmt_rub(r["year_revenue"])) for s, r in res.items()]), "",
              "Допущения (редактируемые): " + "; ".join(f"{k} = {v['value']:g} [{v['kind']}]" for k, v in base.items() if v["kind"] == "assumption"), ""]
        L.append("**Чувствительность (изменение выручки при смене одного допущения):**\n")
        L.append(_md_table(["Параметр", "low → rev", "high → rev", "Размах"],
                           [(s["param"], f"{s['low_value']:g} → {_fmt_rub(s['rev_at_low'])}", f"{s['high_value']:g} → {_fmt_rub(s['rev_at_high'])}", _fmt_rub(s["swing"]))
                            for s in ru_model.sensitivity(con, candidate_id)[:6]]))
    else:
        L.append("Расчёт для этого кандидата не настроен: нет параметров модели (model_param). Это пробел, а не нулевая потребность.")
    L += ["", "## 6. Права, патенты, технология", "", f"- Правообладатель: {c['rights_holder']} (тип: {c['rights_type']}). {c['rights_note'] or ''}",
          f"- Статус в РФ: {c['ru_status']}", f"- Патенты: {c['patent_note']}", ""]
    rec = con.execute("SELECT * FROM recommendation WHERE candidate_id=? AND snapshot_id=?", (candidate_id, snap["snapshot_id"])).fetchone()
    L += ["## 7. Продуктовая гипотеза и рекомендация", ""]
    if rec:
        L += [f"- **Рекомендуемое действие: {rec['action']}** (итоговый балл {rec['final_score']:.2f}{', ручное решение' if rec['is_manual'] else ''})",
              f"- Главное основание: {rec['main_reason']}", f"- Основной риск: {rec['main_risk']}", f"- Условие пересмотра: {rec['revisit_condition']}", ""]
    sc = con.execute("SELECT cs.*, w.weight FROM candidate_score cs JOIN score_weight w USING(block) WHERE candidate_id=? AND snapshot_id=?", (candidate_id, snap["snapshot_id"])).fetchall()
    L.append(_md_table(["Блок", "Вес", "Балл", "Обоснование"], [(BLOCK_LABELS[s["block"]], s["weight"], f"{s['score']:.2f}", s["rationale"]) for s in sc]))
    pens = con.execute("SELECT p.points, p.reason, e.event_date FROM score_penalty p JOIN event e USING(event_id) WHERE p.candidate_id=? AND p.snapshot_id=?", (candidate_id, snap["snapshot_id"])).fetchall()
    if pens:
        L += ["", "Штрафы за события: " + "; ".join(f"{p['event_date']}: {p['points']:+.1f} ({p['reason']})" for p in pens)]
    L += ["", "## 8. События (хронология)", ""]
    evs = con.execute("SELECT * FROM event WHERE candidate_id=? ORDER BY event_date", (candidate_id,)).fetchall()
    L.append(_md_table(["Дата события", "Дата публикации", "Загружено", "Событие", "Проверено", "Оценка", "Источник", "Основание даты"],
                       [(e["event_date"] or "—", e["publish_date"] or "—", e["load_date"], e["event_type"], "да" if e["verified"] else "нет",
                         "да" if e["is_estimate"] else "нет", e["source_url"] or "—", e["event_date_basis"]) for e in evs]))
    L += ["", "## 9. Пробелы в данных", ""]
    gaps = con.execute("SELECT * FROM data_gap WHERE candidate_id=? OR candidate_id IS NULL", (candidate_id,)).fetchall()
    L.append(_md_table(["Область", "Тип", "Описание", "Следующий шаг"], [(g["area"], g["gap_type"], g["description"], g["next_step"]) for g in gaps]))
    return "\n".join(L)


# ------------------------- Excel-модель -------------------------
YELLOW = PatternFill("solid", fgColor="FFF2CC")
BOLD = Font(bold=True)
ORDER = ["new_patients_year", "share_m1_denovo", "share_tested_pten", "share_pten_deficient", "share_eligible", "share_access",
         "share_prescribed", "median_months_on_therapy", "packs_per_month", "net_price_per_pack_rub", "launch_year", "launch_month",
         "model_year", "revenue_threshold_rub"]


def export_model_xlsx(con, candidate_id, path):
    """Редактируемая модель: жёлтые ячейки - входы; всё остальное - формулы Excel. Результат совпадает с ru_model.run_model."""
    P = {s: ru_model.load_params(con, candidate_id, s) for s in ru_model.SCENARIOS}
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Допущения"
    ws.append(["Параметр", "Описание", "low", "base", "high", "Тип (fact/assumption)", "Источник", "Комментарий"])
    for c in ws[1]:
        c.font = BOLD
    row_of = {}
    for i, name in enumerate(ORDER, start=2):
        m = P["base"][name]
        ws.append([name, ru_model.FUNNEL_LABELS.get(name, m["unit"]), P["low"][name]["value"], m["value"], P["high"][name]["value"],
                   m["kind"], m["source"], m["comment"]])
        row_of[name] = i
        for col in (3, 4, 5):
            ws.cell(i, col).fill = YELLOW
    ws.append([])
    ws.append(["Жёлтые ячейки редактируются. Факты (fact) менять только при появлении нового источника. Допущения помечены assumption."])
    for col, w in zip("ABCDEFGH", (28, 38, 14, 14, 14, 18, 60, 60)):
        ws.column_dimensions[col].width = w
    calc = wb.create_sheet("Воронка")
    calc.append(["Шаг", "low", "base", "high"])
    for c in calc[1]:
        c.font = BOLD
    steps = ru_model.FUNNEL_STEPS
    for j, st in enumerate(steps, start=2):
        row = [ru_model.FUNNEL_LABELS[st]]
        for k, col in enumerate("CDE"):
            ref = f"Допущения!{col}{row_of[st]}"
            row.append(f"={ref}" if j == 2 else f"={get_column_letter(k+2)}{j-1}*{ref}")
        calc.append(row)
    calc.append(["Начинают терапию за год (полный приём)", "=B8", "=C8", "=D8"])
    calc.column_dimensions["A"].width = 46
    mo = wb.create_sheet("Помесячно")
    mo.append(["Помесячная модель: пациенты на терапии = стартов в месяц x сумма q^k, где q = 0.5^(1/медиана_мес). Допущение: экспоненциальное выбывание."])
    start_col = 1
    for s_i, scn in enumerate(ru_model.SCENARIOS):
        c0 = 1 + s_i * 7
        col = "BCD"[s_i]
        acol = "CDE"[s_i]
        mo.cell(2, c0, f"Сценарий {scn}").font = BOLD
        for j, h in enumerate(["Месяц", "Индекс от запуска", "Старты", "На терапии", "Упаковки", "Выручка, ₽"]):
            mo.cell(3, c0 + j, h).font = BOLD
        A = f"Воронка!{col}9"
        q = f"(0.5^(1/Допущения!{acol}{row_of['median_months_on_therapy']}))"
        for m in range(1, 13):
            r = 3 + m
            L = lambda k: f"{get_column_letter(c0+k)}{r}"
            mo.cell(r, c0, m)
            mo.cell(r, c0 + 1, f"=(Допущения!{acol}{row_of['model_year']}-Допущения!{acol}{row_of['launch_year']})*12+({L(0)}-Допущения!{acol}{row_of['launch_month']})")
            mo.cell(r, c0 + 2, f"=IF({L(1)}>=0,{A}/12,0)")
            mo.cell(r, c0 + 3, f"=IF({L(1)}<0,0,{A}/12*(1-{q}^({L(1)}+1))/(1-{q}))")
            mo.cell(r, c0 + 4, f"={L(3)}*Допущения!{acol}{row_of['packs_per_month']}")
            mo.cell(r, c0 + 5, f"={L(4)}*Допущения!{acol}{row_of['net_price_per_pack_rub']}")
        tr = 16
        mo.cell(tr, c0, "Итого за год").font = BOLD
        for k in (2, 4, 5):
            mo.cell(tr, c0 + k, f"=SUM({get_column_letter(c0+k)}4:{get_column_letter(c0+k)}15)").font = BOLD
        mo.cell(17, c0, "Порог выручки")
        mo.cell(17, c0 + 5, f"=Допущения!{acol}{row_of['revenue_threshold_rub']}")
        mo.cell(18, c0, "Выше порога?")
        mo.cell(18, c0 + 5, f'=IF({get_column_letter(c0+5)}16>={get_column_letter(c0+5)}17,"да","нет")')
        for k in range(6):
            mo.column_dimensions[get_column_letter(c0 + k)].width = 16
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def write_outputs(con, date_from, date_to, snap_old, snap_new, out_dir=None):
    out = Path(out_dir or config.OUT_DIR)
    out.mkdir(parents=True, exist_ok=True)
    files = []
    p = out / f"release_{date_from}_{date_to}.md"
    p.write_text(render_release(con, date_from, date_to, snap_old, snap_new), encoding="utf-8")
    files.append(p)
    for c in con.execute("SELECT candidate_id FROM candidate WHERE status='seed'"):
        p = out / f"dossier_{c['candidate_id']}.md"
        p.write_text(render_dossier(con, c["candidate_id"], snap_new), encoding="utf-8")
        files.append(p)
    if con.execute("SELECT COUNT(*) FROM model_param WHERE candidate_id='CAN-01'").fetchone()[0]:
        files.append(export_model_xlsx(con, "CAN-01", out / "model_CAN-01.xlsx"))
    return files
