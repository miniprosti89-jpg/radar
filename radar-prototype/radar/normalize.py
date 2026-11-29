"""Нормализация: фазы, статусы, привязка к когортам РПЖ, причины остановки.
Только детерминированные правила: результат воспроизводим, каждое правило видно в cohort_rules."""
import re

PHASE_MAP = {
    frozenset(["EARLY_PHASE1"]): "I (ранняя)",
    frozenset(["PHASE1"]): "I",
    frozenset(["PHASE1", "PHASE2"]): "I/II",
    frozenset(["PHASE2"]): "II",
    frozenset(["PHASE2", "PHASE3"]): "II/III",
    frozenset(["PHASE3"]): "III",
    frozenset(["PHASE4"]): "IV",
}


def normalize_phase(phases):
    """['PHASE1','PHASE2'] -> 'I/II'. Совмещённые фазы сохраняются (требование кейса)."""
    if not phases:
        return None
    key = frozenset(p for p in phases if p != "NA")
    if not key:
        return None
    return PHASE_MAP.get(key, "/".join(sorted(key)))


def phase_section(phase):
    """Раздел выпуска: phase1 | phase2 | phase3. I/II относим к phase1 при отсутствии данных у пациентов,
    но обозначение I/II в записи сохраняется. II/III относим к phase3 (есть подтверждающая часть)."""
    if not phase:
        return None
    if "III" in phase:
        return "phase3"
    if "II" in phase and phase != "I/II":
        return "phase2"
    if phase == "I/II":
        return "phase2"
    return "phase1"


STATUS_MAP = {
    "NOT_YET_RECRUITING": "planned", "RECRUITING": "recruiting", "ENROLLING_BY_INVITATION": "recruiting",
    "ACTIVE_NOT_RECRUITING": "active", "COMPLETED": "completed", "SUSPENDED": "suspended",
    "TERMINATED": "terminated", "WITHDRAWN": "withdrawn", "UNKNOWN": "unknown",
    "NO_LONGER_AVAILABLE": "unknown",
}


def normalize_status(raw):
    return STATUS_MAP.get((raw or "").upper(), (raw or "").lower() or None)


# ------------------------- Когорты -------------------------
# Порядок важен: более специфичные правила выше. Русские и английские формулировки (реестры и справочник организаторов).
_STATE_RULES = [
    ("C05", 0.9, "nmCRPC", r"non-?\s?metastatic.{0,40}castrat|nmcrpc|m0\s?crpc|нмкрр?пж|неметастатическ\w+\s+кр"),
    ("C06", 0.9, "mCRPC", r"\bmcrpc\b|metastatic.{0,40}castrat\w*[- ]resist|castrat\w*[- ]resist.{0,60}metastat|мкрр?пж|"
                          r"метастатическ\w+\s+кр"),
    ("C03", 0.9, "mHSPC", r"mhspc|mcspc|hormone[- ]sensitive|castrat\w*[- ]sensitive|androgen[- ]?(?:pathway)?.{0,15}sensitive|"
                          r"newly diagnosed.{0,30}metastatic|мгчрпж|гормоночувствительн|стадии d2"),
    ("C02", 0.8, "BCR", r"biochemical(?:ly)? recurren|psa recurren|rising psa|биохимическ\w+ рецидив"),
    ("C01", 0.6, "M0/локализованный", r"localized|localised|locally advanced|radical prostatectomy|high[- ]risk.{0,30}non-?metastatic|"
                                      r"локализованн|локорегионарн"),
    ("C06", 0.5, "CRPC без уточнения M", r"\bcrpc\b|castrat\w*[- ]resist|кр\s?рпж"),
]
_BIOMARKER_RULES = {
    "HRR/BRCA": r"brca|\bhrr\b|homologous recombination|\batm\b|\bpalb2\b",
    "PTEN": r"\bpten\b",
    "PSMA": r"psma|177lu|lutetium|225ac|actinium",
    "AR-LBD": r"ar-?lbd",
    "MSI-H/dMMR": r"msi-?h|dmmr",
}


def detect_biomarkers(text):
    t = (text or "").lower()
    return [k for k, rx in _BIOMARKER_RULES.items() if re.search(rx, t)]


def classify_cohort(text):
    """Возвращает dict(cohort_id, confidence, rules, biomarkers). Прозрачные правила, без LLM."""
    t = (text or "").lower()
    rules, cohort, conf = [], "C00", 0.2
    for cid, c, name, rx in _STATE_RULES:
        if re.search(rx, t):
            cohort, conf = cid, c
            rules.append(f"state:{name}")
            break
    bms = detect_biomarkers(t)
    if cohort == "C06" and "HRR/BRCA" in bms:
        cohort, conf = "C07", min(conf, 0.85)
        rules.append("biomarker:HRR/BRCA->C07")
    elif cohort in ("C06", "C00") and "PSMA" in bms:
        cohort, conf = "C08", min(max(conf, 0.5), 0.85)
        rules.append("biomarker:PSMA->C08")
    elif cohort == "C03" and "PTEN" in bms:
        cohort, conf = "C04", min(conf, 0.85)
        rules.append("biomarker:PTEN->C04")
    if cohort == "C00":
        rules.append("fallback:no_state_match")
    return {"cohort_id": cohort, "confidence": conf, "rules": rules, "biomarkers": bms}


def is_prostate(conditions_text):
    return bool(re.search(r"prostat|предстательн|рпж", (conditions_text or "").lower()))


# ------------------------- Причины остановки -------------------------
_STOP_RULES = [
    ("safety", r"safety|toxicit|adverse|безопасн|токсич|нежелательн"),
    ("efficacy", r"futil|lack of efficacy|no efficacy|insufficient efficacy|did not meet|interim analysis|"
                 r"benefit.?risk|неэффектив|отсутствие эффект"),
    ("enrollment", r"enrol+ment|accrual|recruit|slow|набор"),
    ("business", r"business|strateg|sponsor|portfolio|development plan|commercial|funding|decision|"
                 r"бизнес|стратег|план разработки|финансир"),
]


def classify_stop_reason(text):
    """Классифицирует причину остановки КИ. Пусто или нераспознано -> 'unknown' (штраф как у business, но с флагом)."""
    t = (text or "").lower()
    if not t.strip():
        return "unknown"
    for cls, rx in _STOP_RULES:
        if re.search(rx, t):
            return cls
    return "unknown"


CODE_NAME_RX = re.compile(r"^[A-Za-z]{2,6}[- ]?\d{3,9}[A-Za-z]?$")


def looks_like_code_name(name):
    """Код разработки вида MK-5684, AZD5363, PF-06821497, GSK5471713, SHR3680."""
    return bool(CODE_NAME_RX.match((name or "").strip()))
