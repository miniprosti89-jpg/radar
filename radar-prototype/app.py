"""Веб-интерфейс радара (Streamlit). Запуск: streamlit run app.py
Сценарий защиты: 1) Выпуск за период -> 2) Досье -> 3) Пересчёт модели РФ."""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from radar import config, db, pipeline, quality, recommend, report, ru_model, scoring  # noqa: E402

st.set_page_config(page_title="Радар молекул — Изварино Фарма", layout="wide")
S1, S2 = "S1-2026-03-01", "S2-2026-11-27"

if not Path(config.DB_PATH).exists():
    st.error("База не найдена. Выполните: python -m radar.cli demo")
    st.stop()
con = db.connect()

page = st.sidebar.radio("Раздел", ["1. Выпуск", "2. Досье", "3. Модель РФ", "4. Качество и данные"])
st.sidebar.caption(f"БД: {config.DB_PATH.name}")


def df(sql, params=()):
    return pd.DataFrame([dict(r) for r in con.execute(sql, params)])


# ===================== 1. Выпуск =====================
if page.startswith("1"):
    st.title("Выпуск радара")
    c1, c2 = st.columns(2)
    d_from = c1.date_input("С", date(2026, 3, 1))
    d_to = c2.date_input("По", date(2026, 11, 27))
    live = st.checkbox("Загрузить свежие данные из ClinicalTrials.gov за этот период (нужна сеть)")
    if st.button("Запустить поиск"):
        if live:
            with st.spinner("Загрузка..."):
                try:
                    stt = pipeline.run_ctgov(con, str(d_from), str(d_to), f"UI-{d_from}-{d_to}")
                    st.success(f"Загружено: {stt}")
                except Exception as e:  # источник недоступен - фиксируем, а не скрываем
                    st.error(f"Источник недоступен: {e}")
        for lab in (S1, S2):
            scoring.compute_scores(con, lab)
            recommend.decide_all(con, lab)
    ev = df("""SELECT e.event_date AS дата, e.country AS страна, e.section AS раздел, COALESCE(c.name,'-') AS кандидат, e.event_type AS событие,
        e.priority_effect AS влияние, CASE e.verified WHEN 1 THEN 'да' ELSE 'нет' END AS сверено, CASE e.is_estimate WHEN 1 THEN 'оценка' ELSE '' END AS примечание,
        e.description AS описание, e.source_url AS источник FROM event e LEFT JOIN candidate c USING(candidate_id)
        WHERE e.event_date BETWEEN ? AND ? ORDER BY e.event_date""", (str(d_from), str(d_to)))
    st.subheader(f"События за период: {len(ev)}")
    sec = st.multiselect("Раздел", ["phase1", "phase2", "phase3", "registration"], default=["phase1", "phase2", "phase3", "registration"])
    only_c = st.checkbox("Только события по кандидатам", value=True)
    view = ev[ev["раздел"].isin(sec)] if len(ev) else ev
    if only_c and len(view):
        view = view[view["кандидат"] != "-"]
    st.dataframe(view, width="stretch", hide_index=True)
    st.subheader("Кандидаты и изменение приоритета")
    ch = pd.DataFrame(scoring.priority_change(con, S1, S2, status="seed"))
    if len(ch):
        rec = df("SELECT candidate_id, action, main_reason, main_risk, revisit_condition FROM recommendation WHERE snapshot_id=(SELECT snapshot_id FROM snapshot WHERE label=?)", (S2,))
        out = ch.merge(rec, on="candidate_id", how="left").rename(columns={"name": "кандидат", "s_old": "балл S1", "s_new": "балл S2", "delta": "Δ",
                                                                           "action": "решение", "main_reason": "основание", "main_risk": "риск", "revisit_condition": "условие пересмотра"})
        st.dataframe(out.drop(columns=["candidate_id"]), width="stretch", hide_index=True)
    st.subheader("Новые молекулы, найденные радаром (требуют проверки)")
    st.dataframe(df("""SELECT c.name AS код, c.developer AS разработчик, c.target_cohort_id AS когорта, MIN(t.phase) AS фаза, MAX(t.first_posted) AS регистрация, COUNT(*) AS исследований
        FROM candidate c JOIN candidate_trial ct USING(candidate_id) JOIN trial t USING(trial_id) WHERE c.status='discovered' GROUP BY c.candidate_id ORDER BY регистрация DESC"""),
                 width="stretch", hide_index=True)
    if st.button("Сформировать файлы выпуска (папка out/)"):
        files = report.write_outputs(con, str(d_from), str(d_to), S1, S2)
        st.success("Создано: " + ", ".join(f.name for f in files))

# ===================== 2. Досье =====================
elif page.startswith("2"):
    st.title("Досье кандидата")
    cands = df("SELECT candidate_id, name FROM candidate WHERE status='seed' ORDER BY candidate_id")
    pick = st.selectbox("Кандидат", cands["candidate_id"], format_func=lambda x: f"{x} — {cands.set_index('candidate_id').loc[x, 'name']}")
    snap = st.radio("Срез", [S2, S1], horizontal=True)
    md = report.render_dossier(con, pick, snap)
    st.markdown(md)
    st.download_button("Скачать досье (.md)", md, file_name=f"dossier_{pick}_{snap}.md")

# ===================== 3. Модель РФ =====================
elif page.startswith("3"):
    st.title("Потребность и выручка в РФ (CAN-01, капивасертиб)")
    st.caption("Факты и допущения разделены. Все допущения — редактируемые; изменение пересчитывает результат и объясняет, как меняется вывод.")
    base = ru_model.load_params(con, "CAN-01", "base")
    year = st.number_input("Год расчёта", 2026, 2035, int(base["model_year"]["value"]))
    c1, c2, c3, c4 = st.columns(4)
    price = c1.number_input("Чистая цена упаковки, ₽", 10_000, 1_000_000, int(base["net_price_per_pack_rub"]["value"]), step=5_000)
    share = c2.slider("Доля назначений", 0.05, 1.0, float(base["share_prescribed"]["value"]), 0.05)
    ly = c3.number_input("Год запуска", 2026, 2035, int(base["launch_year"]["value"]))
    lm = c4.number_input("Месяц запуска", 1, 12, int(base["launch_month"]["value"]))
    extra = st.expander("Остальные допущения")
    with extra:
        access = st.slider("Доступ к терапии", 0.05, 1.0, float(base["share_access"]["value"]), 0.05)
        tested = st.slider("Доля протестированных на PTEN", 0.05, 1.0, float(base["share_tested_pten"]["value"]), 0.05)
        med = st.slider("Медиана длительности терапии, мес", 3, 48, int(base["median_months_on_therapy"]["value"]))
        thr = st.number_input("Порог выручки, ₽", 0, 1_000_000_000, int(base["revenue_threshold_rub"]["value"]), step=5_000_000)
    after = ru_model.apply_overrides(base, net_price_per_pack_rub=price, share_prescribed=share, launch_year=ly, launch_month=lm,
                                     share_access=access, share_tested_pten=tested, median_months_on_therapy=med, revenue_threshold_rub=thr)
    e = ru_model.explain_change(base, after, year)
    st.info(e["text"])
    m1, m2, m3 = st.columns(3)
    m1.metric("Выручка за год", f"{e['after']['year_revenue']/1e6:,.1f} млн ₽", f"{e['delta']/1e6:+,.1f}")
    m2.metric("Упаковок за год", f"{e['after']['year_packs']:,.0f}")
    m3.metric("Новых пациентов за год", f"{e['after']['year_starts']:,.1f}")
    st.subheader("Воронка пациентов")
    st.dataframe(pd.DataFrame([{"шаг": ru_model.FUNNEL_LABELS[s], "значение": round(v, 1), "тип": base[s]["kind"], "источник": base[s]["source"]} for s, v in e["after"]["funnel"]]),
                 width="stretch", hide_index=True)
    st.subheader("По месяцам")
    mdf = pd.DataFrame(e["after"]["months"]).set_index("month")
    st.bar_chart(mdf[["on_therapy"]])
    st.dataframe(mdf.rename(columns={"starts": "старты", "on_therapy": "на терапии", "packs": "упаковки", "revenue": "выручка, ₽"}).round(1), width="stretch")
    st.subheader("Сценарии и чувствительность")
    sc = ru_model.run_scenarios(con, "CAN-01", year)
    st.dataframe(pd.DataFrame([{"сценарий": s, "стартов": round(r["year_starts"], 1), "упаковок": round(r["year_packs"]), "выручка, млн ₽": round(r["year_revenue"] / 1e6, 1)} for s, r in sc.items()]),
                 width="stretch", hide_index=True)
    st.dataframe(pd.DataFrame([{"параметр": s["param"], "low": s["low_value"], "high": s["high_value"], "выручка при low, млн ₽": round(s["rev_at_low"] / 1e6, 1),
                                "выручка при high, млн ₽": round(s["rev_at_high"] / 1e6, 1), "размах": round(s["swing"] / 1e6, 1)} for s in ru_model.sensitivity(con, "CAN-01", year)]),
                 width="stretch", hide_index=True)
    if st.button("Выгрузить Excel-модель с формулами"):
        p = report.export_model_xlsx(con, "CAN-01", config.OUT_DIR / "model_CAN-01.xlsx")
        st.success(f"Сохранено: {p}")

# ===================== 4. Качество =====================
else:
    st.title("Качество и данные")
    q = quality.summary(con)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("События (сверено / всего)", f"{q['events_verified']} / {q['events_total']}")
    c2.metric("Исследований", q["trials_total"])
    c3.metric("Слито дублей между реестрами", q["trials_with_multiple_registry_ids"])
    c4.metric("Ручных правок", q["manual_edits"])
    rc = quality.evaluate_recall(con)
    st.write(f"Полнота против эталонного набора: **{rc['found']}/{rc['gold_total']}**. Эталон размечен по тем же реестрам и проверяет корректность конвейера, но не охват неизвестных событий.")
    st.write("Точность по ручной разметке:", quality.evaluate_precision(con))
    st.subheader("Пробелы и противоречия")
    st.dataframe(df("SELECT candidate_id, area, gap_type, description, next_step FROM data_gap"), width="stretch", hide_index=True)
    st.subheader("Исследования с несколькими реестровыми номерами (один trial)")
    st.dataframe(df("SELECT * FROM v_duplicate_trial_ids"), width="stretch", hide_index=True)
    st.subheader("Журнал запусков (время, запросы, стоимость)")
    st.dataframe(df("SELECT command, started_at, duration_s, api_calls, records_fetched, llm_cost_usd, note FROM run_log ORDER BY run_id DESC LIMIT 30"), width="stretch", hide_index=True)
    st.subheader("Неразрешённые названия препаратов")
    st.dataframe(df("SELECT name, first_seen, trial_id FROM unresolved_alias WHERE status='open' LIMIT 200"), width="stretch", hide_index=True)
    st.subheader("Ручная разметка события")
    cc1, cc2, cc3 = st.columns(3)
    eid = cc1.number_input("ID события", 1, 1_000_000, 1)
    verdict = cc2.selectbox("Вердикт", ["true", "false", "duplicate"])
    if cc3.button("Сохранить разметку"):
        con.execute("INSERT OR REPLACE INTO event_review VALUES (?,?,?,date('now'),?)", (int(eid), verdict, "ui", ""))
        if verdict == "true":
            con.execute("UPDATE event SET verified=1 WHERE event_id=?", (int(eid),))
        con.commit()
        st.success("Сохранено")
