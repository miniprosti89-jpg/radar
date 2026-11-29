#!/usr/bin/env python3
"""Сборка базы Радара перспективных молекул (SQLite).
Запуск:  python build_db.py [путь_к_xlsx] [путь_к_radar.db]
Нужен openpyxl (pip install openpyxl). Всё остальное - стандартная библиотека.
Скрипт идемпотентен: БД пересоздаётся с нуля.
"""
import sqlite3, sys, os, datetime
import openpyxl

XLSX = sys.argv[1] if len(sys.argv) > 1 else "data/Prostate_Cancer_Trial_Registry.xlsx"
DB = sys.argv[2] if len(sys.argv) > 2 else "radar.db"
LOAD_DATE = datetime.date.today().isoformat()

if os.path.exists(DB):
    os.remove(DB)
con = sqlite3.connect(DB)
con.execute("PRAGMA foreign_keys=ON")
cur = con.cursor()

SCHEMA = """
-- ===== Справочники =====
CREATE TABLE source (
  source_id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT, country TEXT,
  kind TEXT,               -- registry | regulator | publication | company | news | statistics | guideline
  note TEXT
);
CREATE TABLE snapshot (
  snapshot_id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE,
  cutoff_date TEXT NOT NULL,   -- данные учитываются по состоянию на эту дату
  load_date TEXT NOT NULL,     -- когда реально загружены
  description TEXT
);
CREATE TABLE endpoint_definition (
  code TEXT PRIMARY KEY, name TEXT, definition TEXT, required_context TEXT, source_url TEXT
);
-- ===== Препараты =====
CREATE TABLE drug (
  drug_id INTEGER PRIMARY KEY, inn_ru TEXT NOT NULL UNIQUE, inn_en TEXT,
  class TEXT, note TEXT
);
CREATE TABLE drug_alias (        -- код разработки, торговое имя, CN/JP-имя -> один препарат
  alias_id INTEGER PRIMARY KEY, drug_id INTEGER NOT NULL REFERENCES drug(drug_id),
  alias TEXT NOT NULL, alias_type TEXT,   -- code | brand | inn | cn | jp | ru_brand
  language TEXT, source_id INTEGER REFERENCES source(source_id),
  UNIQUE(alias, drug_id)
);
-- ===== Клинические исследования =====
CREATE TABLE trial (
  trial_id TEXT PRIMARY KEY,        -- KI-xx (справочник организаторов) или RAD-xx (добавлено радаром)
  origin TEXT NOT NULL,             -- organizer | radar
  name TEXT, publications TEXT,
  phase TEXT,                       -- сохраняем совмещённые фазы как есть: I/II, II/III
  disease_state TEXT, population TEXT, n_enrolled REAL,
  experimental_arm TEXT, control_arm TEXT,
  progression_endpoint_type TEXT, progression_result TEXT,
  os_result TEXT, orr_result TEXT, pr_rate_result TEXT, safety_result TEXT,
  context_limits TEXT, source_urls TEXT, checked_date TEXT,
  st_pfs TEXT, st_os TEXT, st_orr TEXT, st_pr TEXT, st_safety TEXT,
  trial_status TEXT                 -- recruiting | active | completed | terminated | NULL если не проверено
);
CREATE TABLE trial_registry_id (    -- один trial может иметь записи в нескольких реестрах
  id INTEGER PRIMARY KEY, trial_id TEXT NOT NULL REFERENCES trial(trial_id),
  registry TEXT NOT NULL,           -- ClinicalTrials.gov | jRCT | CDE | ChiCTR | EUCT
  reg_id TEXT NOT NULL, url TEXT,
  UNIQUE(registry, reg_id)          -- защита от дублей: один идентификатор = одна запись
);
CREATE TABLE trial_drug (
  trial_id TEXT NOT NULL REFERENCES trial(trial_id),
  drug_id INTEGER NOT NULL REFERENCES drug(drug_id),
  role TEXT, PRIMARY KEY(trial_id, drug_id)
);
-- ===== Россия =====
CREATE TABLE ru_registration (
  id INTEGER PRIMARY KEY, regimen TEXT, product TEXT, indication TEXT,
  check_level TEXT, grls_status TEXT, source_urls TEXT, checked_date TEXT
);
CREATE TABLE ru_epidemiology (
  id INTEGER PRIMARY KEY, indicator TEXT, value REAL, unit TEXT, page TEXT, source_url TEXT,
  year INTEGER DEFAULT 2024, kind TEXT   -- observation | estimate
);
-- ===== Когорты (дерево РПЖ) =====
CREATE TABLE cohort (
  cohort_id TEXT PRIMARY KEY, name TEXT, parent_id TEXT REFERENCES cohort(cohort_id),
  stage TEXT, metastases TEXT, hormone_sensitivity TEXT, line TEXT, biomarker TEXT,
  ru_patients REAL, ru_patients_kind TEXT,   -- observation | estimate | NULL (нет данных)
  note TEXT
);
-- ===== Кандидаты, события, скоринг =====
CREATE TABLE candidate (
  candidate_id TEXT PRIMARY KEY, drug_id INTEGER REFERENCES drug(drug_id),
  name TEXT, developer TEXT, mechanism TEXT, modality TEXT,
  target_cohort_id TEXT REFERENCES cohort(cohort_id),
  rights_holder TEXT, rights_note TEXT, ru_status TEXT, patent_note TEXT
);
CREATE TABLE candidate_trial (
  candidate_id TEXT REFERENCES candidate(candidate_id), trial_id TEXT REFERENCES trial(trial_id),
  PRIMARY KEY(candidate_id, trial_id)
);
CREATE TABLE event (
  event_id INTEGER PRIMARY KEY,
  candidate_id TEXT REFERENCES candidate(candidate_id), trial_id TEXT REFERENCES trial(trial_id),
  country TEXT NOT NULL,            -- US | JP | CN | EU | GLOBAL
  section TEXT NOT NULL,            -- phase1 | phase2 | phase3 | registration
  event_type TEXT NOT NULL,         -- см. справочник в гайде
  event_date TEXT,                  -- когда событие произошло
  publish_date TEXT,                -- когда опубликовано источником
  load_date TEXT NOT NULL,          -- когда загружено в базу
  description TEXT NOT NULL, source_id INTEGER REFERENCES source(source_id), source_url TEXT,
  priority_effect TEXT,             -- up | down | neutral | none
  verified INTEGER DEFAULT 0,       -- 1 = сверено с первоисточником
  is_estimate INTEGER DEFAULT 0     -- 1 = плановая/оценочная дата
);
CREATE TABLE score_weight (block TEXT PRIMARY KEY, weight REAL NOT NULL, rule TEXT);
CREATE TABLE candidate_score (
  candidate_id TEXT REFERENCES candidate(candidate_id), snapshot_id INTEGER REFERENCES snapshot(snapshot_id),
  block TEXT REFERENCES score_weight(block), score REAL NOT NULL CHECK(score BETWEEN 0 AND 5),
  rationale TEXT, is_assumption INTEGER DEFAULT 1,
  PRIMARY KEY(candidate_id, snapshot_id, block)
);
CREATE TABLE score_penalty (
  id INTEGER PRIMARY KEY, candidate_id TEXT REFERENCES candidate(candidate_id),
  snapshot_id INTEGER REFERENCES snapshot(snapshot_id), event_id INTEGER REFERENCES event(event_id),
  points REAL NOT NULL, reason TEXT
);
CREATE TABLE recommendation (
  candidate_id TEXT REFERENCES candidate(candidate_id), snapshot_id INTEGER REFERENCES snapshot(snapshot_id),
  action TEXT NOT NULL CHECK(action IN ('разработка','лицензирование','производство','наблюдать','снизить приоритет')),
  main_reason TEXT, main_risk TEXT, revisit_condition TEXT,
  PRIMARY KEY(candidate_id, snapshot_id)
);
-- ===== Модель потребности и выручки РФ =====
CREATE TABLE model_scenario (scenario TEXT PRIMARY KEY, sort INTEGER);
CREATE TABLE model_param (
  candidate_id TEXT REFERENCES candidate(candidate_id), param TEXT, scenario TEXT REFERENCES model_scenario(scenario),
  value REAL NOT NULL, unit TEXT, kind TEXT NOT NULL CHECK(kind IN ('fact','assumption')),
  source TEXT, comment TEXT,
  PRIMARY KEY(candidate_id, param, scenario)
);
CREATE TABLE data_gap (               -- где данных нет / противоречат / источник недоступен
  id INTEGER PRIMARY KEY, candidate_id TEXT, area TEXT, gap_type TEXT CHECK(gap_type IN ('missing','conflict','unavailable')),
  description TEXT, next_step TEXT
);
CREATE INDEX ix_event_date ON event(event_date);
CREATE INDEX ix_event_cand ON event(candidate_id);
CREATE INDEX ix_alias ON drug_alias(alias);
"""
con.executescript(SCHEMA)

# ---------------- 1. Загрузка xlsx организаторов ----------------
wb = openpyxl.load_workbook(XLSX, data_only=True)

def rows(sheet, first_header):
    ws = wb[sheet]
    it = list(ws.iter_rows(values_only=True))
    for i, r in enumerate(it):
        if r and r[0] == first_header:
            return [x for x in it[i + 1:] if x and any(c is not None for c in x)]
    raise ValueError(sheet)

def s(v):
    return None if v is None else str(v).strip()

ORG = "https://disk.yandex.ru/d/NH6u6Gr4hYk0FQ"
cur.execute("INSERT INTO source(name,url,country,kind,note) VALUES (?,?,?,?,?)",
            ("Справочник КИ организаторов (Prostate_Cancer_Trial_Registry.xlsx, версия 21.11.2026)", ORG, "RU", "guideline",
             "Значения перенесены организаторами из первичных публикаций; не исчерпывающая выгрузка"))
SRC_ORG = cur.lastrowid

# Исследования
for r in rows("Исследования", "ID"):
    r = list(r) + [None] * (23 - len(r))
    cur.execute("""INSERT INTO trial(trial_id,origin,name,publications,phase,disease_state,population,n_enrolled,
        experimental_arm,control_arm,progression_endpoint_type,progression_result,os_result,orr_result,pr_rate_result,
        safety_result,context_limits,source_urls,checked_date,st_pfs,st_os,st_orr,st_pr,st_safety)
        VALUES (?,'organizer',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [s(r[0])] + [s(x) if i != 6 else x for i, x in enumerate(r[1:23])])
n_trials = cur.execute("SELECT COUNT(*) FROM trial").fetchone()[0]

# Реестровые ID, явно указанные в материалах организаторов (docx, раздел «Материалы и ссылки»)
org_nct = {"KI-34": "NCT02200614", "KI-05": "NCT02799602", "KI-16": "NCT02987543", "KI-17": "NCT03732820"}
for t, nct in org_nct.items():
    cur.execute("INSERT INTO trial_registry_id(trial_id,registry,reg_id,url) VALUES (?,?,?,?)",
                (t, "ClinicalTrials.gov", nct, f"https://clinicaltrials.gov/study/{nct}"))

# Препараты
trial_name_to_id = {r[0]: r[1] for r in cur.execute("SELECT name,trial_id FROM trial")}
for r in rows("Препараты", "МНН"):
    inn, studies, ids, role, regctx = [s(x) for x in (list(r) + [None] * 5)[:5]]
    cur.execute("INSERT INTO drug(inn_ru,note) VALUES (?,?)", (inn, f"{role or ''} | РФ: {regctx or ''}"))
    did = cur.lastrowid
    cur.execute("INSERT INTO drug_alias(drug_id,alias,alias_type,language,source_id) VALUES (?,?,?,?,?)",
                (did, inn, "inn", "ru", SRC_ORG))
    for t in (ids or "").split(";"):
        t = t.strip()
        if t:
            cur.execute("INSERT OR IGNORE INTO trial_drug VALUES (?,?,?)", (t, did, role))

# Регистрация РФ
for r in rows("Регистрация РФ", "МНН или режим"):
    r = (list(r) + [None] * 7)[:7]
    cur.execute("""INSERT INTO ru_registration(regimen,product,indication,check_level,grls_status,source_urls,checked_date)
        VALUES (?,?,?,?,?,?,?)""", [s(x) for x in r])

# Критерии
for r in rows("Критерии", "Код"):
    r = (list(r) + [None] * 5)[:5]
    cur.execute("INSERT OR REPLACE INTO endpoint_definition VALUES (?,?,?,?,?)", [s(x) for x in r])

# РФ 2024
for r in rows("РФ 2024", "Показатель"):
    r = (list(r) + [None] * 5)[:5]
    if isinstance(r[1], (int, float)):
        cur.execute("INSERT INTO ru_epidemiology(indicator,value,unit,page,source_url,kind) VALUES (?,?,?,?,?,'observation')",
                    (s(r[0]), r[1], s(r[2]), s(r[3]), s(r[4])))

# ---------------- 2. Источники, срезы ----------------
def src(name, url, country, kind, note=None):
    cur.execute("INSERT INTO source(name,url,country,kind,note) VALUES (?,?,?,?,?)", (name, url, country, kind, note))
    return cur.lastrowid

S_AZ = src("AstraZeneca: одобрение Truqap (капивасертиб), пресс-релиз 2026",
           "https://www.astrazeneca.com/media-centre/press-releases/2026/truqap-approved-in-us-for-prostate-cancer.html", "US", "company")
S_ASCO = src("The ASCO Post: FDA одобрило капивасертиб + абиратерон, июнь 2026",
             "https://ascopost.com/news/june-2026/fda-approves-capivasertib-plus-abiraterone-and-prednisone-for-metastatic-prostate-cancer/", "US", "news")
S_PFE = src("Pfizer Q3'26 earnings (разбор AllSci): MEVPRO-1 перенесён на Q1 2027",
            "https://allsci.com/news/earnings-call-insights/pfizer-earnings-q326-elrexfios-second-phase-iii/", "US", "news")
S_MEV = src("Протоколы MEVPRO-1/2, Future Oncology 2026", "https://pmc.ncbi.nlm.nih.gov/articles/PMC13203012/", "US", "publication")
S_OPE = src("ClinicalTrials.gov NCT06104449 (опевесостат, Япония)", "https://clinicaltrials.gov/study/NCT06104449", "JP", "registry")
S_OMA = src("UroToday: OMAHA-004, ASCO 2026", "https://www.urotoday.com/conference-highlights/asco-2026/asco-2026-prostate-cancer/169490-asco-2026-omaha-004-phase-3-trial-of-steroidogenesis-inhibitor-opevesostat-versus-arpi-switch-in-participants-with-mcrpc-after-a-prior-arpi.html", "US", "news")
S_BW = src("BioWorld: NMPA одобрило резвилутамид", "https://www.bioworld.com/articles/520593-chinas-nmpa-grants-nod-to-hengruis-ar-inhibitor-for-prostate-cancer", "CN", "news")
S_ADIS = src("AdisInsight: резвилутамид", "https://adisinsight.springer.com/drugs/800044844", "CN", "news")
S_CT = src("ClinicalTrials.gov API v2", "https://clinicaltrials.gov/data-api/api", "US", "registry", "Планируемый автоматический источник")
S_JRCT = src("jRCT (Japan Registry of Clinical Trials)", "https://jrct.mhlw.go.jp/", "JP", "registry", "Планируемый автоматический источник")
S_CDE = src("CDE: платформа регистрации КИ", "http://www.chinadrugtrials.org.cn/", "CN", "registry", "Планируемый автоматический источник")
S_BIOPTIC = src("BIOPTIC (конкурент)", "https://www.bioptic.io/", "US", "company")

cur.executemany("INSERT INTO snapshot(label,cutoff_date,load_date,description) VALUES (?,?,?,?)", [
    ("S1-2026-03-01", "2026-03-01", LOAD_DATE, "Срез 1: состояние до остановки КИ резвилутамида и до одобрения капивасертиба FDA"),
    ("S2-2026-11-27", "2026-11-27", LOAD_DATE, "Срез 2: состояние на конец ноября 2026")])

# ---------------- 3. Препараты-кандидаты, алиасы ----------------
def drug_id(inn):
    r = cur.execute("SELECT drug_id FROM drug WHERE inn_ru=?", (inn,)).fetchone()
    if r: return r[0]
    cur.execute("INSERT INTO drug(inn_ru) VALUES (?)", (inn,)); return cur.lastrowid

D = {}
for inn, en, cls in [("капивасертиб", "capivasertib", "ингибитор AKT"),
                     ("резвилутамид", "rezvilutamide", "ингибитор андрогенового рецептора (ARPI)"),
                     ("меврометостат", "mevrometostat", "ингибитор EZH2"),
                     ("опевесостат", "opevesostat", "ингибитор CYP11A1")]:
    D[inn] = drug_id(inn)
    cur.execute("UPDATE drug SET inn_en=?, class=? WHERE drug_id=?", (en, cls, D[inn]))
    cur.execute("INSERT OR IGNORE INTO drug_alias(drug_id,alias,alias_type,language) VALUES (?,?,?,?)", (D[inn], en, "inn", "en"))
for inn, a, t, lang in [("капивасертиб", "Truqap", "brand", "en"), ("капивасертиб", "AZD5363", "code", "en"),
                        ("резвилутамид", "SHR3680", "code", "en"), ("резвилутамид", "艾瑞恩", "cn", "zh"),
                        ("резвилутамид", "AiRuiEn", "brand", "en"),
                        ("меврометостат", "PF-06821497", "code", "en"),
                        ("опевесостат", "MK-5684", "code", "en"), ("опевесостат", "ODM-208", "code", "en")]:
    cur.execute("INSERT OR IGNORE INTO drug_alias(drug_id,alias,alias_type,language) VALUES (?,?,?,?)", (D[inn], a, t, lang))

# ---------------- 4. Исследования, добавленные радаром ----------------
def add_trial(**k):
    cols = ",".join(k); q = ",".join("?" * len(k))
    cur.execute(f"INSERT INTO trial(origin,{cols}) VALUES ('radar',{q})", list(k.values()))
add_trial(trial_id="RAD-01", name="CAPItello-281", phase="III", disease_state="mHSPC (PTEN-дефицитный)",
          population="Впервые диагностированный PTEN-дефицитный mHSPC", n_enrolled=1012,
          experimental_arm="Капивасертиб + абиратерон + преднизон/преднизолон + АДТ",
          control_arm="Плацебо + абиратерон + преднизон/преднизолон + АДТ",
          progression_endpoint_type="rPFS", progression_result="33,2 против 25,7 мес; HR 0,81; p=0,034",
          os_result="Первичный анализ: HR 0,90 (95% ДИ 0,71–1,15), p=0,401; позднее сообщено о тенденции к преимуществу, финальный анализ после 522 смертей",
          safety_result="НЯ степени ≥3: 67% против 40%; чаще сыпь, гипергликемия, диарея",
          context_limits="Только PTEN-дефицит по ИГХ (тест VENTANA PTEN SP218). Данные из вторичных источников, сверить с публикацией",
          source_urls=S_AZ and "https://www.astrazeneca.com/media-centre/press-releases/2026/truqap-approved-in-us-for-prostate-cancer.html https://ascopost.com/news/june-2026/fda-approves-capivasertib-plus-abiraterone-and-prednisone-for-metastatic-prostate-cancer/",
          checked_date=LOAD_DATE, st_pfs="AVAILABLE", st_os="AVAILABLE", st_orr="NOT_EXTRACTED", st_pr="NOT_EXTRACTED",
          st_safety="AVAILABLE", trial_status="completed (первичный анализ); OS-анализ продолжается")
add_trial(trial_id="RAD-02", name="CHART (резвилутамид)", phase="III", disease_state="mHSPC (высокая опухолевая нагрузка)",
          population="mHSPC с высокой опухолевой нагрузкой", n_enrolled=654,
          experimental_arm="Резвилутамид + АДТ", control_arm="Бикалутамид + АДТ (уточнить по публикации)",
          context_limits="Основание условного одобрения NMPA 28.06.2022. Результаты по конечным точкам не извлечены; контроль требует проверки",
          source_urls="https://www.bioworld.com/articles/520593-chinas-nmpa-grants-nod-to-hengruis-ar-inhibitor-for-prostate-cancer",
          checked_date=LOAD_DATE, st_pfs="NOT_EXTRACTED", st_os="NOT_EXTRACTED", st_orr="NOT_EXTRACTED", st_pr="NOT_EXTRACTED",
          st_safety="NOT_EXTRACTED", trial_status="completed")
add_trial(trial_id="RAD-03", name="Резвилутамид, III фаза, поздний РПЖ, комбинированная терапия (Китай)", phase="III",
          disease_state="поздний РПЖ (уточнить)", context_limits="По AdisInsight прекращено 30.03.2026 из-за изменения плана разработки; причина не раскрыта (эффективность/безопасность не заявлены)",
          source_urls="https://adisinsight.springer.com/drugs/800044844", checked_date=LOAD_DATE,
          st_pfs="NOT_EXTRACTED", st_os="NOT_EXTRACTED", st_orr="NOT_EXTRACTED", st_pr="NOT_EXTRACTED", st_safety="NOT_EXTRACTED",
          trial_status="terminated")
add_trial(trial_id="RAD-04", name="MEVPRO-1", phase="III", disease_state="mCRPC после абиратерона",
          population="mCRPC, ранее получавшие абиратерон", n_enrolled=None,
          experimental_arm="Меврометостат + энзалутамид", control_arm="Доцетаксел или энзалутамид по выбору врача",
          progression_endpoint_type="rPFS", progression_result="Результата III фазы нет; считывание ожидается Q1 2027 (302 события rPFS). I фаза: 14,3 против 6,2 мес (N=81)",
          context_limits="Результаты I фазы нельзя переносить на III. Набор завершён",
          source_urls="https://allsci.com/news/earnings-call-insights/pfizer-earnings-q326-elrexfios-second-phase-iii/ https://pmc.ncbi.nlm.nih.gov/articles/PMC13203012/",
          checked_date=LOAD_DATE, st_pfs="NOT_EXTRACTED", st_os="NOT_EXTRACTED", st_orr="NOT_EXTRACTED", st_pr="NOT_EXTRACTED",
          st_safety="NOT_EXTRACTED", trial_status="active, not recruiting (результат ожидается)")
add_trial(trial_id="RAD-05", name="OMAHA-004 (опевесостат против смены ARPI)", phase="III", disease_state="mCRPC после одного ARPI",
          population="mCRPC после одного ARPI", n_enrolled=1314, experimental_arm="Опевесостат + заместительная терапия (дексаметазон, флудрокортизон)",
          control_arm="Смена ARPI", context_limits="Первичное завершение оценочно 10.05.2028. Результатов нет",
          source_urls="https://www.urotoday.com/conference-highlights/asco-2026/asco-2026-prostate-cancer/169490-asco-2026-omaha-004-phase-3-trial-of-steroidogenesis-inhibitor-opevesostat-versus-arpi-switch-in-participants-with-mcrpc-after-a-prior-arpi.html",
          checked_date=LOAD_DATE, st_pfs="NOT_EXTRACTED", st_os="NOT_EXTRACTED", st_orr="NOT_EXTRACTED", st_pr="NOT_EXTRACTED",
          st_safety="NOT_EXTRACTED", trial_status="active")
add_trial(trial_id="RAD-06", name="MK-5684-005 (опевесостат, японские пациенты)", phase=None, disease_state="mCRPC",
          population="Японские пациенты с mCRPC", context_limits="Фаза и статус не проверены; запись в jRCT не найдена (проверить)",
          source_urls="https://clinicaltrials.gov/study/NCT06104449", checked_date=LOAD_DATE,
          st_pfs="NOT_EXTRACTED", st_os="NOT_EXTRACTED", st_orr="NOT_EXTRACTED", st_pr="NOT_EXTRACTED", st_safety="NOT_EXTRACTED",
          trial_status=None)
for t, reg, rid in [("RAD-02", "ClinicalTrials.gov", "NCT03520478"), ("RAD-03", "ClinicalTrials.gov", "NCT05009290"),
                    ("RAD-04", "ClinicalTrials.gov", "NCT06551324"), ("RAD-06", "ClinicalTrials.gov", "NCT06104449")]:
    cur.execute("INSERT INTO trial_registry_id(trial_id,registry,reg_id,url) VALUES (?,?,?,?)",
                (t, reg, rid, f"https://clinicaltrials.gov/study/{rid}"))
for t, d, role in [("RAD-01", "капивасертиб", "эксперимент"), ("RAD-01", "абиратерон", "основа схемы"),
                   ("RAD-02", "резвилутамид", "эксперимент"), ("RAD-03", "резвилутамид", "эксперимент"),
                   ("RAD-04", "меврометостат", "эксперимент"), ("RAD-04", "энзалутамид", "основа схемы/контроль"),
                   ("RAD-05", "опевесостат", "эксперимент"), ("RAD-06", "опевесостат", "эксперимент")]:
    cur.execute("INSERT OR IGNORE INTO trial_drug VALUES (?,?,?)", (t, drug_id(d), role))

# ---------------- 5. Когорты (дерево РПЖ) ----------------
ru_new = cur.execute("SELECT value FROM ru_epidemiology WHERE indicator LIKE 'Пациенты с впервые%'").fetchone()[0]
ru_stock = cur.execute("SELECT value FROM ru_epidemiology WHERE indicator LIKE 'На учете на конец%'").fetchone()[0]
cohorts = [
 ("C00", "РПЖ, подтверждённый (все)", None, "любая", "любые", "любая", "любая", None, ru_stock, "observation", "Контингент на учёте на конец 2024 (343 636), не число получающих терапию"),
 ("C01", "M0 без кастрационной резистентности (вкл. N1M0)", "C00", "I–IVA", "M0", "чувствительный", "—", None, None, None, "Численности по РФ в источниках нет"),
 ("C02", "Биохимический рецидив", "C01", "после радикального лечения", "M0", "чувствительный", "—", "PSADT", None, None, ""),
 ("C03", "mHSPC (M1, гормоночувствительный)", "C00", "IVB", "M1", "чувствительный", "1-я линия", None, None, None, "Нет прямой оценки; не получать умножением контингента на долю IV стадии"),
 ("C04", "mHSPC PTEN-дефицитный", "C03", "IVB", "M1", "чувствительный", "1-я линия", "PTEN (ИГХ)", None, None, "Расчёт - в модели РФ (допущения)"),
 ("C05", "nmCRPC (M0, кастрационно-резистентный)", "C00", "M0 CRPC", "M0", "резистентный", "—", "PSADT ≤10 мес", None, None, ""),
 ("C06", "mCRPC (M1, кастрационно-резистентный)", "C00", "M1 CRPC", "M1", "резистентный", "после ARPI/таксана", None, None, None, "Численности по РФ нет в источниках"),
 ("C07", "mCRPC BRCA1/2 или HRR-мутация", "C06", "M1 CRPC", "M1", "резистентный", "после ARPI", "BRCA1/2, HRR", None, None, "Нужны охват тестированием и доля положительных"),
 ("C08", "mCRPC PSMA+", "C06", "M1 CRPC", "M1", "резистентный", "после ARPI ± таксана", "PSMA-PET", None, None, ""),
]
cur.executemany("INSERT INTO cohort VALUES (?,?,?,?,?,?,?,?,?,?,?)", cohorts)

# ---------------- 6. Кандидаты ----------------
cands = [
 ("CAN-01", "капивасертиб", "Капивасертиб + абиратерон (Truqap)", "AstraZeneca", "Ингибитор AKT", "малая молекула", "C04",
  "AstraZeneca", "Big Pharma; лицензия для РФ маловероятна. Возможна оценка производства/контрактного производства", "в РФ не сверено (проверить ГРЛС)",
  "Патентная защита в РФ/ЕАПВ не проверена"),
 ("CAN-02", "резвилутамид", "Резвилутамид (SHR3680)", "Jiangsu Hengrui", "ARPI", "малая молекула", "C03",
  "Hengrui; вне Китая - дочерняя Luzsana (США/ЕС/Япония)", "Территория РФ: статус прав неизвестен; запросить", "в РФ не зарегистрирован (проверить)", "Не проверено"),
 ("CAN-03", "меврометостат", "Меврометостат + энзалутамид", "Pfizer", "Ингибитор EZH2", "малая молекула", "C06",
  "Pfizer", "Big Pharma", "нет", "Не проверено"),
 ("CAN-04", "опевесостат", "Опевесостат (MK-5684)", "Merck (MSD); исходно Orion", "Ингибитор CYP11A1", "малая молекула", "C06",
  "Merck/Orion", "Big Pharma", "нет", "Не проверено"),
]
for c in cands:
    cur.execute("""INSERT INTO candidate(candidate_id,drug_id,name,developer,mechanism,modality,target_cohort_id,
        rights_holder,rights_note,ru_status,patent_note) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (c[0], D[c[1]]) + c[2:])
for cid, t in [("CAN-01", "RAD-01"), ("CAN-02", "RAD-02"), ("CAN-02", "RAD-03"), ("CAN-03", "RAD-04"),
               ("CAN-04", "RAD-05"), ("CAN-04", "RAD-06")]:
    cur.execute("INSERT INTO candidate_trial VALUES (?,?)", (cid, t))

# ---------------- 7. События ----------------
ev = [
 # candidate, trial, country, section, type, event_date, publish_date, description, source_id, url, effect, verified, est
 ("CAN-02", "RAD-02", "CN", "registration", "одобрение (условное)", "2022-06-28", "2022-06-28",
  "NMPA: условное одобрение резвилутамида при mHSPC высокой нагрузки + АДТ (H20220016)", S_BW, "https://www.bioworld.com/articles/520593-chinas-nmpa-grants-nod-to-hengruis-ar-inhibitor-for-prostate-cancer", "up", 0, 0),
 ("CAN-02", "RAD-03", "CN", "phase3", "остановка исследования", "2026-03-30", None,
  "Hengrui прекратила III фазу при позднем РПЖ (NCT05009290), причина: изменение плана разработки (по AdisInsight). Эффективность/безопасность как причина не заявлены", S_ADIS, "https://adisinsight.springer.com/drugs/800044844", "down", 0, 0),
 ("CAN-01", "RAD-01", "US", "registration", "одобрение", "2026-06-12", "2026-06-12",
  "FDA одобрило капивасертиб + абиратерон + преднизон при PTEN-дефицитном mAPMN/S (mHSPC), найденном авторизованным тестом; одобрена и сопутствующая диагностика VENTANA PTEN (SP218)", S_AZ, "https://www.astrazeneca.com/media-centre/press-releases/2026/truqap-approved-in-us-for-prostate-cancer.html", "up", 0, 0),
 ("CAN-01", "RAD-01", "US", "phase3", "обновление результатов", "2026-11-13", None,
  "Обновление CAPItello-281: сохраняется тенденция преимущества по OS (дата по сообщению ~2 недели назад к дате поиска - уточнить)", S_AZ, None, "up", 0, 1),
 ("CAN-01", "RAD-01", "EU", "registration", "подача заявки", None, None,
  "Заявка рассматривается в ЕС (дата подачи не установлена)", S_AZ, None, "neutral", 0, 0),
 ("CAN-03", "RAD-04", "US", "phase3", "перенос сроков считывания", "2026-11-03", "2026-11-03",
  "Pfizer: результаты MEVPRO-1 перенесены с Q4 2026 на Q1 2027 из-за темпа набора событий; MEVPRO-2 ожидается Q4 2027", S_PFE, "https://allsci.com/news/earnings-call-insights/pfizer-earnings-q326-elrexfios-second-phase-iii/", "down", 0, 0),
 ("CAN-03", "RAD-04", "US", "phase3", "ожидаемое считывание", "2027-03-31", None,
  "Плановое считывание MEVPRO-1 (Q1 2027; конкретная дата - оценка)", S_PFE, None, "none", 0, 1),
 ("CAN-04", "RAD-05", "US", "phase3", "ожидаемое завершение", "2028-05-10", None,
  "Оценочная дата первичного завершения OMAHA-004", S_OMA, None, "none", 0, 1),
 ("CAN-04", "RAD-06", "JP", "phase3", "запись в реестре", None, None,
  "Исследование MK-5684-005 у японских пациентов с mCRPC (NCT06104449). Проверить дубль в jRCT и фазу", S_OPE, "https://clinicaltrials.gov/study/NCT06104449", "neutral", 0, 0),
]
for e in ev:
    cur.execute("""INSERT INTO event(candidate_id,trial_id,country,section,event_type,event_date,publish_date,load_date,
        description,source_id,source_url,priority_effect,verified,is_estimate) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (e[0], e[1], e[2], e[3], e[4], e[5], e[6], LOAD_DATE, e[7], e[8], e[9], e[10], e[11], e[12]))

# ---------------- 8. Скоринг ----------------
cur.executemany("INSERT INTO score_weight VALUES (?,?,?)", [
 ("clinical", 0.25, "Фаза, рандомизация, точка (OS > rPFS/MFS > ORR > PSA), HR и ДИ, N, зрелость; одногрупповое II - не выше 2"),
 ("ru_need", 0.20, "Есть ли в РФ зарегистрированная альтернатива для той же когорты и линии; размер когорты"),
 ("competition", 0.15, "Число одобренных и поздних программ на той же линии и с тем же механизмом (меньше конкурентов = выше балл)"),
 ("rights", 0.15, "Владелец, территория РФ, срок патентной защиты в РФ/ЕАПВ"),
 ("tech_fit", 0.15, "Соответствие модальности возможностям площадки"),
 ("time", 0.10, "Расчётный год вывода в РФ (раньше = выше балл)")])
S1 = cur.execute("SELECT snapshot_id FROM snapshot WHERE label='S1-2026-03-01'").fetchone()[0]
S2 = cur.execute("SELECT snapshot_id FROM snapshot WHERE label='S2-2026-11-27'").fetchone()[0]
# Предварительные экспертные баллы (черновик команды: ПЕРЕСМОТРЕТЬ!)
sc = {
 ("CAN-01", S1): (3, 3, 3, 1, 4, 3), ("CAN-01", S2): (4, 3, 3, 1, 4, 3),
 ("CAN-02", S1): (3, 3, 2, 3, 4, 2), ("CAN-02", S2): (3, 3, 2, 3, 4, 2),
 ("CAN-03", S1): (2, 3, 3, 1, 4, 2), ("CAN-03", S2): (2, 3, 3, 1, 4, 1),
 ("CAN-04", S1): (2, 3, 3, 1, 4, 1), ("CAN-04", S2): (2, 3, 3, 1, 4, 1),
}
blocks = ["clinical", "ru_need", "competition", "rights", "tech_fit", "time"]
for (c, snap), vals in sc.items():
    for b, v in zip(blocks, vals):
        cur.execute("INSERT INTO candidate_score VALUES (?,?,?,?,?,1)", (c, snap, b, v, "Черновая экспертная оценка команды; требует обоснования и ревью"))
# Штрафы за события (правила: остановка по бизнес-причине -1, сдвиг считывания -0,5)
def evid(cand, typ):
    return cur.execute("SELECT event_id FROM event WHERE candidate_id=? AND event_type=?", (cand, typ)).fetchone()[0]
cur.execute("INSERT INTO score_penalty(candidate_id,snapshot_id,event_id,points,reason) VALUES (?,?,?,?,?)",
            ("CAN-02", S2, evid("CAN-02", "остановка исследования"), -1.0, "Остановка III фазы по формулировке «изменение плана разработки»; при подтверждении причины в эффективности/безопасности штраф -3"))
cur.execute("INSERT INTO score_penalty(candidate_id,snapshot_id,event_id,points,reason) VALUES (?,?,?,?,?)",
            ("CAN-03", S2, evid("CAN-03", "перенос сроков считывания"), -0.5, "Сдвиг считывания на один квартал"))
cur.executemany("INSERT INTO recommendation VALUES (?,?,?,?,?,?)", [
 ("CAN-01", S2, "наблюдать", "Одобрение FDA и первый биомаркер PTEN на mHSPC; бóльшая часть риска - в токсичности и биомаркере", "Права у AstraZeneca, нет данных по РФ-регистрации и доступности теста PTEN", "Регистрация в РФ/ЕС, зрелая OS, доступность PTEN-диагностики, интерес к контрактному производству"),
 ("CAN-02", S2, "снизить приоритет", "Есть одобрение в Китае, но остановка III фазы и плотная конкуренция ARPI в РФ", "Права вне Китая у Luzsana; цена против дженериков; причина остановки КИ не раскрыта", "Раскрытие причины остановки; предложение по РФ от Hengrui; цена ниже дженериков"),
 ("CAN-03", S2, "наблюдать", "Первый EZH2-ингибитор в III фазе при mCRPC; значимый сдвиг rPFS в I фазе", "Результат III фазы неизвестен; сроки сдвинулись", "Результат MEVPRO-1 (Q1 2027)"),
 ("CAN-04", S2, "наблюдать", "Новый механизм (CYP11A1), биомаркерная когорта AR-LBD", "Нет результатов III фазы до 2028; нужна стероидная заместительная терапия", "Результаты OMAHA-003/004"),
 ("CAN-01", S1, "наблюдать", "Ожидание решения FDA", "Токсичность, биомаркер", "Решение FDA"),
])

# ---------------- 9. Модель потребности РФ (капивасертиб) ----------------
cur.executemany("INSERT INTO model_scenario VALUES (?,?)", [("low", 1), ("base", 2), ("high", 3)])
P = [  # param, low, base, high, unit, kind, source, comment
 ("new_patients_year", ru_new, ru_new, ru_new, "пациентов", "fact", "Каприн и соавт., 2025, табл. 51 (2024)", "Впервые взятые на учёт; НЕ контингент 343 636"),
 ("share_m1_denovo", 0.11, 0.13, 0.16, "доля", "assumption", "ДОПУЩЕНИЕ: IV стадия = 18,1% опухолей, но включает N1M0", "Заменить данными регистра по TNM"),
 ("share_tested_pten", 0.15, 0.30, 0.50, "доля", "assumption", "ДОПУЩЕНИЕ", "Охват ИГХ PTEN; в РФ сопутствующий тест не подтверждён"),
 ("share_pten_deficient", 0.15, 0.20, 0.25, "доля", "assumption", "ДОПУЩЕНИЕ - сверить с публикацией CAPItello-281", "Доля PTEN-дефицита среди протестированных"),
 ("share_eligible", 0.70, 0.80, 0.90, "доля", "assumption", "ДОПУЩЕНИЕ", "ECOG, пригодность к абиратерону"),
 ("share_access", 0.30, 0.50, 0.70, "доля", "assumption", "ДОПУЩЕНИЕ", "Финансирование (ОМС/льгота/регион)"),
 ("share_prescribed", 0.20, 0.40, 0.60, "доля", "assumption", "ДОПУЩЕНИЕ", "Доля назначений кандидата среди подходящих"),
 ("months_on_therapy_in_year", 4.0, 6.5, 8.0, "мес", "assumption", "ДОПУЩЕНИЕ: равномерные старты, среднее ≈6,5 мес в первый год", "Заменить помесячной моделью и кривой времени до отмены"),
 ("packs_per_month", 1.0, 1.0, 1.0, "упак./мес", "assumption", "ПЛЕЙСХОЛДЕР: размер упаковки и схему 4 дня/3 дня по ГРЛС/инструкции", "Обязательно уточнить"),
 ("net_price_per_pack_rub", 80000, 120000, 160000, "руб.", "assumption", "ПЛЕЙСХОЛДЕР: цены нет; ориентир - «Курсор» по аналогам", "Подменить реальной ценой"),
 ("launch_year", 2029, 2028, 2027, "год", "assumption", "ДОПУЩЕНИЕ", "Год выхода на рынок РФ; влияет только на год расчёта, не на объём"),
]
for p in P:
    for scn, v in zip(["low", "base", "high"], p[1:4]):
        cur.execute("INSERT INTO model_param VALUES (?,?,?,?,?,?,?,?)", ("CAN-01", p[0], scn, v, p[4], p[5], p[6], p[7]))

cur.executemany("INSERT INTO data_gap(candidate_id,area,gap_type,description,next_step) VALUES (?,?,?,?,?)", [
 (None, "ГРЛС", "unavailable", "Статус РУ не сверен ни для одной строки справочника (ГРЛС был недоступен)", "Сверить вручную по grls.rosminzdrav.ru"),
 (None, "Когорты РФ", "missing", "Нет численностей mHSPC, nmCRPC, mCRPC, молекулярных подгрупп и терапии", "Запрос в регистр / оценка с допущениями"),
 ("CAN-01", "Патенты", "missing", "Патентная защита в РФ/ЕАПВ не проверена", "Поиск ФИПС и ЕАПВ по МНН и коду AZD5363"),
 ("CAN-01", "Цена", "missing", "Нет российской цены; в модели плейсхолдер", "Выгрузка «Курсор» по аналогам, ЕИС"),
 ("CAN-02", "Причина остановки КИ", "unavailable", "Причина прекращения NCT05009290 не раскрыта в доступном источнике", "Запрос в IR Hengrui, отчёты HKEX"),
 ("CAN-04", "Реестры Японии", "missing", "Не найдена запись в jRCT для японского исследования NCT06104449", "Поиск в jRCT по коду MK-5684"),
 (None, "Верификация событий", "missing", "Все события собраны из вторичных источников (пресс-релизы, обзоры); verified=0", "Сверить по первоисточникам и поставить verified=1"),
])

# ---------------- 10. Представления ----------------
cur.executescript("""
CREATE VIEW v_candidate_score AS
SELECT cs.candidate_id, sn.label AS snapshot, sn.cutoff_date,
       ROUND(SUM(cs.score*w.weight),2) AS base_score,
       COALESCE((SELECT SUM(points) FROM score_penalty p WHERE p.candidate_id=cs.candidate_id AND p.snapshot_id=cs.snapshot_id),0) AS penalty,
       ROUND(SUM(cs.score*w.weight)+COALESCE((SELECT SUM(points) FROM score_penalty p WHERE p.candidate_id=cs.candidate_id AND p.snapshot_id=cs.snapshot_id),0),2) AS final_score
FROM candidate_score cs JOIN score_weight w USING(block) JOIN snapshot sn USING(snapshot_id)
GROUP BY cs.candidate_id, cs.snapshot_id;

CREATE VIEW v_priority_change AS   -- что изменилось между срезами
SELECT a.candidate_id, c.name, a.final_score AS score_s1, b.final_score AS score_s2,
       ROUND(b.final_score-a.final_score,2) AS delta
FROM v_candidate_score a JOIN v_candidate_score b ON a.candidate_id=b.candidate_id
JOIN candidate c ON c.candidate_id=a.candidate_id
WHERE a.snapshot='S1-2026-03-01' AND b.snapshot='S2-2026-11-27';

CREATE VIEW v_events_between AS   -- события, попавшие между срезами S1 и S2
SELECT e.* FROM event e
WHERE e.event_date > (SELECT cutoff_date FROM snapshot WHERE label='S1-2026-03-01')
  AND e.event_date <= (SELECT cutoff_date FROM snapshot WHERE label='S2-2026-11-27');

CREATE VIEW v_ru_model AS
WITH p AS (SELECT scenario, param, value FROM model_param WHERE candidate_id='CAN-01'),
 x AS (SELECT scenario,
   MAX(CASE WHEN param='new_patients_year' THEN value END) AS n,
   MAX(CASE WHEN param='share_m1_denovo' THEN value END) AS m1,
   MAX(CASE WHEN param='share_tested_pten' THEN value END) AS tst,
   MAX(CASE WHEN param='share_pten_deficient' THEN value END) AS pos,
   MAX(CASE WHEN param='share_eligible' THEN value END) AS el,
   MAX(CASE WHEN param='share_access' THEN value END) AS acc,
   MAX(CASE WHEN param='share_prescribed' THEN value END) AS rx,
   MAX(CASE WHEN param='months_on_therapy_in_year' THEN value END) AS mo,
   MAX(CASE WHEN param='packs_per_month' THEN value END) AS ppm,
   MAX(CASE WHEN param='net_price_per_pack_rub' THEN value END) AS price,
   MAX(CASE WHEN param='launch_year' THEN value END) AS launch
   FROM p GROUP BY scenario)
SELECT scenario, launch AS launch_year,
  ROUND(n*m1,0) AS m1_patients,
  ROUND(n*m1*tst*pos,0) AS pten_deficient_patients,
  ROUND(n*m1*tst*pos*el*acc,0) AS available_patients,
  ROUND(n*m1*tst*pos*el*acc*rx,1) AS treated_patients,
  ROUND(n*m1*tst*pos*el*acc*rx*mo*ppm,0) AS packs_year,
  ROUND(n*m1*tst*pos*el*acc*rx*mo*ppm*price,0) AS revenue_rub
FROM x JOIN model_scenario USING(scenario) ORDER BY sort;

CREATE VIEW v_duplicate_trial_ids AS  -- контроль дублей: один trial с несколькими реестровыми записями
SELECT trial_id, COUNT(*) AS n_records, GROUP_CONCAT(registry||':'||reg_id, ' ; ') AS records
FROM trial_registry_id GROUP BY trial_id HAVING COUNT(*)>1;

CREATE VIEW v_dossier AS
SELECT c.candidate_id, c.name, c.developer, c.mechanism, co.name AS cohort, c.rights_holder, c.rights_note, c.ru_status,
       r.action, r.main_reason, r.main_risk, r.revisit_condition, s.final_score
FROM candidate c LEFT JOIN cohort co ON co.cohort_id=c.target_cohort_id
LEFT JOIN recommendation r ON r.candidate_id=c.candidate_id AND r.snapshot_id=(SELECT snapshot_id FROM snapshot WHERE label='S2-2026-11-27')
LEFT JOIN v_candidate_score s ON s.candidate_id=c.candidate_id AND s.snapshot='S2-2026-11-27';

CREATE VIEW v_competitors_by_cohort AS  -- КИ организаторов по состоянию болезни (для сравнения «на той же линии»)
SELECT trial_id, name, phase, disease_state, experimental_arm, control_arm, progression_endpoint_type,
       progression_result, os_result, st_pfs, st_os
FROM trial WHERE origin='organizer';

CREATE VIEW v_quality_checks AS
SELECT 'события без источника' AS check_name, COUNT(*) AS n FROM event WHERE source_id IS NULL AND source_url IS NULL
UNION ALL SELECT 'события не сверены с первоисточником', COUNT(*) FROM event WHERE verified=0
UNION ALL SELECT 'события с плановой/оценочной датой', COUNT(*) FROM event WHERE is_estimate=1
UNION ALL SELECT 'события без event_date', COUNT(*) FROM event WHERE event_date IS NULL
UNION ALL SELECT 'trial без реестрового ID', COUNT(*) FROM trial t WHERE NOT EXISTS (SELECT 1 FROM trial_registry_id r WHERE r.trial_id=t.trial_id)
UNION ALL SELECT 'РФ-регистрация: статус не сверен', COUNT(*) FROM ru_registration WHERE grls_status='не сверен'
UNION ALL SELECT 'допущения в модели РФ (параметров)', COUNT(DISTINCT param) FROM model_param WHERE kind='assumption'
UNION ALL SELECT 'зафиксированные пробелы данных', COUNT(*) FROM data_gap;
""")
con.commit()
print("OK:", DB, "| trials:", cur.execute("SELECT COUNT(*) FROM trial").fetchone()[0], "| organizer trials loaded:", n_trials)
con.close()
