"""Конфигурация. Все числа, влияющие на вывод, лежат здесь или в БД - не в коде логики."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("RADAR_DB", ROOT / "data" / "radar.db"))
SEED_DIR = ROOT / "data" / "seed"
ORGANIZER_XLSX = SEED_DIR / "Prostate_Cancer_Trial_Registry.xlsx"
OUT_DIR = ROOT / "out"

# --- Веса скоринга (сумма = 1.0). Меняются без правки кода: таблица score_weight создаётся из них. ---
WEIGHTS = {
    "clinical":    (0.25, "Фаза, наличие результатов, рандомизация, регуляторные события"),
    "ru_need":     (0.20, "Чем меньше подтверждённых альтернатив в РФ для когорты, тем выше"),
    "competition": (0.15, "Чем меньше доказательно подтверждённых схем в той же когорте, тем выше"),
    "rights":      (0.15, "Доступность прав: open > regional_unknown > unknown > big_pharma"),
    "tech_fit":    (0.15, "Соответствие модальности возможностям площадки (допущение компании)"),
    "time":        (0.10, "Расчётный год вывода в РФ"),
}

# Допущения о возможностях площадки Изварино Фарма - ПОДТВЕРДИТЬ у заказчика
MODALITY_FIT = {"small_molecule": 4.0, "peptide": 3.0, "mab": 2.0, "adc": 1.5,
                "radioligand": 1.5, "cell": 1.0, None: 2.0}
RIGHTS_SCORE = {"open": 4.5, "regional_unknown": 3.0, "unknown": 2.0, "big_pharma": 1.0}

# --- Штрафы за события (баллы вычитаются из итога) ---
PENALTY_STOP = {"efficacy": -3.0, "safety": -3.0, "business": -1.0, "enrollment": -0.5, "unknown": -1.0}
PENALTY_REGULATOR_REFUSAL = -3.0
PENALTY_WITHDRAWAL = -3.0
PENALTY_DELAY = -0.5

# --- Пороги решения ---
THRESH_LOW_PRIORITY = 2.0       # итоговый балл ниже - снизить приоритет
THRESH_LICENSE = 2.5            # итоговый балл для лицензирования при открытых правах
RIGHTS_OPEN_MIN = 3.5           # балл блока rights, с которого права считаются доступными (только подтверждённый тип 'open');
                                # 'regional_unknown' (3.0) требует запроса правообладателю и не даёт автоматического «лицензирование»
RU_LAG_YEARS = 2                # допущение: от регистрации в США/ЕС/КНР до запуска в РФ
READOUT_TO_LAUNCH_YEARS = 3     # допущение: от считывания III фазы до запуска в РФ

# --- Загрузка ---
CTGOV_BASE = "https://clinicaltrials.gov/api/v2/studies"
OPENFDA_BASE = "https://api.fda.gov/drug/drugsfda.json"
HTTP_TIMEOUT = 40
HTTP_RETRIES = 3
HTTP_PAUSE_S = 0.4
DEFAULT_CONDITION = "prostate cancer"
DEFAULT_PHASES = ("PHASE1", "PHASE2", "PHASE3")
USER_AGENT = "izvarino-radar-prototype/0.1 (hackathon)"

# Название в реестре, которое не считается молекулой
IGNORE_INTERVENTIONS = {"placebo", "standard of care", "best supportive care", "radiotherapy", "radiation",
                        "androgen deprivation therapy", "adt", "surgery", "observation", "prostatectomy"}

# --- Фильтры обнаружения новых молекул (против ложных срабатываний) ---
DISCOVERY_SPONSOR_CLASSES = ("INDUSTRY",)               # академические и государственные спонсоры чаще используют старые коды
DISCOVERY_PHASES = ("I", "I (ранняя)", "I/II", "II")    # новые молекулы появляются в ранних фазах
DISCOVERY_MAX_AGE_YEARS = 6                             # запись зарегистрирована не раньше N лет назад
THERAPEUTIC_PURPOSES = ("TREATMENT", "OTHER", None)     # диагностика, скрининг, поддерживающая терапия - не молекулы-кандидаты
