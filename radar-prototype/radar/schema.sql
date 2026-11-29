-- Схема БД Радара перспективных молекул (SQLite). Единственный источник правды по структуре.
PRAGMA foreign_keys=ON;

CREATE TABLE source (
  source_id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT, country TEXT,
  kind TEXT, note TEXT, UNIQUE(name)
);
CREATE TABLE snapshot (
  snapshot_id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE,
  cutoff_date TEXT NOT NULL,      -- на какую дату состояние данных
  load_date TEXT NOT NULL,        -- когда реально загружено
  description TEXT
);
CREATE TABLE run_log (            -- время, стоимость запуска и ручные правки (критерий жюри)
  run_id INTEGER PRIMARY KEY, command TEXT, started_at TEXT, finished_at TEXT,
  duration_s REAL, api_calls INTEGER DEFAULT 0, records_fetched INTEGER DEFAULT 0,
  llm_cost_usd REAL DEFAULT 0, note TEXT
);
CREATE TABLE manual_edit (        -- журнал ручных исправлений
  id INTEGER PRIMARY KEY, edited_at TEXT, table_name TEXT, key TEXT, field TEXT,
  old_value TEXT, new_value TEXT, reason TEXT, author TEXT
);
CREATE TABLE raw_record (         -- сырой ответ источника: что именно получили и когда
  raw_id INTEGER PRIMARY KEY, snapshot_id INTEGER REFERENCES snapshot(snapshot_id),
  source TEXT NOT NULL, record_id TEXT NOT NULL, fetched_at TEXT NOT NULL,
  content_hash TEXT NOT NULL, payload TEXT NOT NULL,
  UNIQUE(snapshot_id, source, record_id)
);
CREATE TABLE endpoint_definition (
  code TEXT PRIMARY KEY, name TEXT, definition TEXT, required_context TEXT, source_url TEXT
);

-- ===== Препараты =====
CREATE TABLE drug (
  drug_id INTEGER PRIMARY KEY, inn_ru TEXT NOT NULL UNIQUE, inn_en TEXT, class TEXT, note TEXT,
  status TEXT DEFAULT 'curated'     -- curated | discovered (найден радаром по коду разработки, нужна проверка)
);
CREATE TABLE drug_alias (
  alias_id INTEGER PRIMARY KEY, drug_id INTEGER NOT NULL REFERENCES drug(drug_id),
  alias TEXT NOT NULL, alias_key TEXT NOT NULL,   -- alias_key: нормализованная форма для сопоставления
  alias_type TEXT, language TEXT, source_id INTEGER REFERENCES source(source_id),
  UNIQUE(alias_key, drug_id)
);
CREATE INDEX ix_alias_key ON drug_alias(alias_key);
CREATE TABLE unresolved_alias (   -- названия из реестров, не сопоставленные ни с одним препаратом
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, alias_key TEXT NOT NULL, first_seen TEXT,
  trial_id TEXT, status TEXT DEFAULT 'open', UNIQUE(alias_key, trial_id)
);

-- ===== Когорты =====
CREATE TABLE cohort (
  cohort_id TEXT PRIMARY KEY, name TEXT, parent_id TEXT REFERENCES cohort(cohort_id),
  stage TEXT, metastases TEXT, hormone_sensitivity TEXT, line TEXT, biomarker TEXT,
  ru_patients REAL, ru_patients_kind TEXT, note TEXT
);
CREATE TABLE ru_alternative (     -- что уже доступно в РФ для когорты (ГРЛС, клинические рекомендации)
  id INTEGER PRIMARY KEY, cohort_id TEXT REFERENCES cohort(cohort_id), inn TEXT, regimen TEXT,
  weight REAL NOT NULL,           -- 1 = регистрация и показание подтверждены; 0.5 = не сверено
  source TEXT, note TEXT
);

-- ===== Исследования =====
CREATE TABLE trial (
  trial_id TEXT PRIMARY KEY,       -- KI-xx | RAD-xx | CT-NCTxxxxxxxx (создан загрузчиком)
  origin TEXT NOT NULL,            -- organizer | seed | registry
  name TEXT, title_official TEXT, publications TEXT,
  phase TEXT, phase_raw TEXT,      -- phase: I, I/II, II, II/III, III (совмещённые сохраняются)
  disease_state TEXT, population TEXT, conditions TEXT, n_enrolled REAL,
  experimental_arm TEXT, control_arm TEXT, allocation TEXT,
  progression_endpoint_type TEXT, progression_result TEXT, os_result TEXT, orr_result TEXT,
  pr_rate_result TEXT, safety_result TEXT, context_limits TEXT, source_urls TEXT, checked_date TEXT,
  st_pfs TEXT, st_os TEXT, st_orr TEXT, st_pr TEXT, st_safety TEXT,
  trial_status TEXT, status_raw TEXT, sponsor TEXT, sponsor_class TEXT, primary_purpose TEXT, why_stopped TEXT,
  start_date TEXT, start_date_type TEXT, primary_completion_date TEXT, primary_completion_type TEXT,
  completion_date TEXT, first_posted TEXT, last_update_posted TEXT, results_first_posted TEXT,
  cohort_id TEXT REFERENCES cohort(cohort_id), cohort_confidence REAL, cohort_rules TEXT
);
CREATE INDEX ix_trial_cohort ON trial(cohort_id);
CREATE TABLE trial_registry_id (
  id INTEGER PRIMARY KEY, trial_id TEXT NOT NULL REFERENCES trial(trial_id),
  registry TEXT NOT NULL, reg_id TEXT NOT NULL, url TEXT, is_primary INTEGER DEFAULT 1,
  UNIQUE(registry, reg_id)
);
CREATE TABLE trial_drug (
  trial_id TEXT NOT NULL REFERENCES trial(trial_id), drug_id INTEGER NOT NULL REFERENCES drug(drug_id),
  role TEXT, PRIMARY KEY(trial_id, drug_id)
);

-- ===== Россия =====
CREATE TABLE ru_registration (
  id INTEGER PRIMARY KEY, regimen TEXT, product TEXT, indication TEXT, check_level TEXT,
  grls_status TEXT, source_urls TEXT, checked_date TEXT
);
CREATE TABLE ru_epidemiology (
  id INTEGER PRIMARY KEY, indicator TEXT, value REAL, unit TEXT, page TEXT, source_url TEXT,
  year INTEGER DEFAULT 2024, kind TEXT
);

-- ===== Кандидаты, события =====
CREATE TABLE candidate (
  candidate_id TEXT PRIMARY KEY, drug_id INTEGER REFERENCES drug(drug_id), name TEXT, developer TEXT,
  mechanism TEXT, modality TEXT,            -- small_molecule | peptide | mab | adc | radioligand | cell
  target_cohort_id TEXT REFERENCES cohort(cohort_id),
  rights_holder TEXT, rights_type TEXT,     -- open | regional_unknown | big_pharma | unknown
  rights_note TEXT, ru_status TEXT, patent_note TEXT,
  status TEXT DEFAULT 'seed',               -- seed | discovered
  first_seen TEXT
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
  event_type TEXT NOT NULL,
  event_date TEXT,                  -- когда произошло
  event_date_basis TEXT,            -- из какого поля источника взята дата
  publish_date TEXT,                -- когда опубликовано
  load_date TEXT NOT NULL,          -- когда загружено в базу
  description TEXT NOT NULL, source_id INTEGER REFERENCES source(source_id), source_url TEXT,
  priority_effect TEXT,             -- up | down | neutral | none
  reason_class TEXT,                -- efficacy | safety | business | enrollment | unknown (для остановок)
  verified INTEGER DEFAULT 0, is_estimate INTEGER DEFAULT 0,
  origin TEXT DEFAULT 'seed'        -- seed | auto
);
CREATE UNIQUE INDEX ux_event ON event(
  COALESCE(trial_id,''), COALESCE(candidate_id,''), event_type, COALESCE(event_date,''), country,
  COALESCE(source_url,''));
CREATE INDEX ix_event_date ON event(event_date);
CREATE TABLE event_review (       -- ручная разметка сигналов: основа метрик precision/recall
  event_id INTEGER PRIMARY KEY REFERENCES event(event_id),
  verdict TEXT CHECK(verdict IN ('true','false','duplicate')), reviewer TEXT, reviewed_at TEXT, comment TEXT
);
CREATE TABLE gold_event (         -- эталонный набор событий для оценки полноты
  id INTEGER PRIMARY KEY, trial_ref TEXT, candidate_id TEXT, event_type TEXT, event_date TEXT, note TEXT
);

-- ===== Скоринг и решение =====
CREATE TABLE score_weight (block TEXT PRIMARY KEY, weight REAL NOT NULL, rule TEXT);
CREATE TABLE candidate_score (
  candidate_id TEXT REFERENCES candidate(candidate_id), snapshot_id INTEGER REFERENCES snapshot(snapshot_id),
  block TEXT REFERENCES score_weight(block), score REAL NOT NULL CHECK(score BETWEEN 0 AND 5),
  rationale TEXT, is_override INTEGER DEFAULT 0,
  PRIMARY KEY(candidate_id, snapshot_id, block)
);
CREATE TABLE score_override (     -- ручная правка балла с обоснованием (попадает в журнал)
  candidate_id TEXT, block TEXT, score REAL, rationale TEXT NOT NULL, author TEXT, created_at TEXT,
  PRIMARY KEY(candidate_id, block)
);
CREATE TABLE score_penalty (
  id INTEGER PRIMARY KEY, candidate_id TEXT, snapshot_id INTEGER, event_id INTEGER REFERENCES event(event_id),
  points REAL NOT NULL, reason TEXT
);
CREATE TABLE recommendation (
  candidate_id TEXT, snapshot_id INTEGER,
  action TEXT NOT NULL CHECK(action IN ('разработка','лицензирование','производство','наблюдать','снизить приоритет')),
  main_reason TEXT, main_risk TEXT, revisit_condition TEXT, final_score REAL, is_manual INTEGER DEFAULT 0,
  PRIMARY KEY(candidate_id, snapshot_id)
);

-- ===== Модель РФ =====
CREATE TABLE model_scenario (scenario TEXT PRIMARY KEY, sort INTEGER);
CREATE TABLE model_param (
  candidate_id TEXT, param TEXT, scenario TEXT REFERENCES model_scenario(scenario),
  value REAL NOT NULL, unit TEXT, kind TEXT NOT NULL CHECK(kind IN ('fact','assumption')),
  source TEXT, comment TEXT, updated_at TEXT,
  PRIMARY KEY(candidate_id, param, scenario)
);
CREATE TABLE data_gap (
  id INTEGER PRIMARY KEY, candidate_id TEXT, area TEXT,
  gap_type TEXT CHECK(gap_type IN ('missing','conflict','unavailable')), description TEXT, next_step TEXT
);

CREATE VIEW v_events_between AS
SELECT e.* FROM event e
WHERE e.event_date > (SELECT cutoff_date FROM snapshot ORDER BY cutoff_date LIMIT 1)
  AND e.event_date <= (SELECT cutoff_date FROM snapshot ORDER BY cutoff_date DESC LIMIT 1);

CREATE VIEW v_score_total AS
SELECT cs.candidate_id, cs.snapshot_id,
       ROUND(SUM(cs.score*w.weight),3) AS base_score,
       COALESCE((SELECT SUM(points) FROM score_penalty p WHERE p.candidate_id=cs.candidate_id AND p.snapshot_id=cs.snapshot_id),0) AS penalty,
       ROUND(SUM(cs.score*w.weight)+COALESCE((SELECT SUM(points) FROM score_penalty p WHERE p.candidate_id=cs.candidate_id AND p.snapshot_id=cs.snapshot_id),0),3) AS final_score
FROM candidate_score cs JOIN score_weight w USING(block)
GROUP BY cs.candidate_id, cs.snapshot_id;

CREATE VIEW v_duplicate_trial_ids AS
SELECT trial_id, COUNT(*) AS n_records, GROUP_CONCAT(registry||':'||reg_id, ' ; ') AS records
FROM trial_registry_id GROUP BY trial_id HAVING COUNT(*)>1;
