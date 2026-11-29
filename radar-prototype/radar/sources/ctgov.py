"""ClinicalTrials.gov API v2: загрузка окна по дате обновления и разбор записи в единый формат."""
from .. import config
from ..normalize import normalize_phase, normalize_status
from ..resolve import extract_registry_ids
from .base import http_get_json

FIELDS = ["NCTId", "BriefTitle", "OfficialTitle", "OrgStudyId", "SecondaryId", "Condition", "Keyword", "Phase",
          "OverallStatus", "WhyStopped", "StartDate", "PrimaryCompletionDate", "CompletionDate",
          "StudyFirstPostDate", "LastUpdatePostDate", "ResultsFirstPostDate", "LeadSponsorName",
          "InterventionName", "InterventionOtherName", "InterventionType", "EnrollmentCount",
          "DesignAllocation", "DesignPrimaryPurpose", "LeadSponsorClass", "ArmGroupLabel", "ArmGroupType",
          "ArmGroupInterventionName"]


def build_params(date_from, date_to, condition=None, phases=None, page_token=None, page_size=100,
                 date_field="LastUpdatePostDate"):
    phases = phases or config.DEFAULT_PHASES
    adv = f"AREA[{date_field}]RANGE[{date_from},{date_to}] AND AREA[Phase]({' OR '.join(phases)})"
    p = {"query.cond": condition or config.DEFAULT_CONDITION, "filter.advanced": adv, "pageSize": page_size,
         "fields": ",".join(FIELDS), "format": "json", "countTotal": "true"}
    if page_token:
        p["pageToken"] = page_token
    return p


def fetch_window(date_from, date_to, condition=None, phases=None, stats=None, max_pages=50, getter=http_get_json):
    """Генератор сырых записей за окно [date_from; date_to] по дате последнего обновления.
    Важно: источник отдаёт ТЕКУЩЕЕ состояние записи; окно отбирает записи, обновлённые в период."""
    token, pages = None, 0
    while pages < max_pages:
        data = getter(config.CTGOV_BASE, build_params(date_from, date_to, condition, phases, token), stats)
        for st in data.get("studies", []):
            if stats is not None:
                stats["records_fetched"] = stats.get("records_fetched", 0) + 1
            yield st
        token = data.get("nextPageToken")
        pages += 1
        if not token:
            break


def _d(struct):
    return (struct or {}).get("date")


def _dt(struct):
    return (struct or {}).get("type")


def parse_study(study: dict) -> dict:
    """Сырая запись -> единый формат. Отсутствующие поля остаются None (не 0 и не пустая строка)."""
    ps = study.get("protocolSection", {})
    ident, status = ps.get("identificationModule", {}), ps.get("statusModule", {})
    design = ps.get("designModule", {})
    arms = ps.get("armsInterventionsModule", {})
    sponsor = ps.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
    cond = ps.get("conditionsModule", {})
    nct = ident.get("nctId")

    secondary = ident.get("secondaryIdInfos", []) or []
    sec_text = " ".join(f"{s.get('id','')}" for s in secondary) + " " + (ident.get("orgStudyIdInfo", {}) or {}).get("id", "")
    ids = [("ClinicalTrials.gov", nct)] + [x for x in extract_registry_ids(sec_text) if x != ("ClinicalTrials.gov", nct)]

    interventions = []
    for iv in arms.get("interventions", []) or []:
        names = [iv.get("name")] + (iv.get("otherNames") or [])
        interventions.append({"type": iv.get("type"), "names": [n for n in names if n]})

    phases = design.get("phases")
    exp_names = set()                     # вмешательства экспериментальных групп (откуда берём новые молекулы)
    for ag in arms.get("armGroups", []) or []:
        if ag.get("type") == "EXPERIMENTAL":
            for nm in ag.get("interventionNames", []) or []:
                exp_names.add(nm.split(": ", 1)[-1].strip().lower())
    return {
        "nct_id": nct,
        "registry_ids": ids,
        "title": ident.get("briefTitle"), "title_official": ident.get("officialTitle"),
        "org_study_id": (ident.get("orgStudyIdInfo") or {}).get("id"),
        "conditions": cond.get("conditions") or [], "keywords": cond.get("keywords") or [],
        "phases_raw": phases, "phase": normalize_phase(phases), "phase_raw": ",".join(phases or []) or None,
        "status_raw": status.get("overallStatus"), "status": normalize_status(status.get("overallStatus")),
        "why_stopped": status.get("whyStopped"),
        "start_date": _d(status.get("startDateStruct")), "start_date_type": _dt(status.get("startDateStruct")),
        "primary_completion_date": _d(status.get("primaryCompletionDateStruct")),
        "primary_completion_type": _dt(status.get("primaryCompletionDateStruct")),
        "completion_date": _d(status.get("completionDateStruct")),
        "first_posted": _d(status.get("studyFirstPostDateStruct")),
        "last_update_posted": _d(status.get("lastUpdatePostDateStruct")),
        "results_first_posted": _d(status.get("resultsFirstPostDateStruct")),
        "sponsor": sponsor.get("name"), "sponsor_class": sponsor.get("class"),
        "primary_purpose": (design.get("designInfo") or {}).get("primaryPurpose"),
        "experimental_interventions": sorted(exp_names),
        "enrollment": (design.get("enrollmentInfo") or {}).get("count"),
        "allocation": (design.get("designInfo") or {}).get("allocation"),
        "interventions": interventions,
        "arm_labels": [a.get("label") for a in (arms.get("armGroups") or []) if a.get("label")],
        "url": f"https://clinicaltrials.gov/study/{nct}" if nct else None,
    }


def all_intervention_names(parsed, types=("DRUG", "BIOLOGICAL", "COMBINATION_PRODUCT", "RADIATION", "GENETIC", "OTHER")):
    out = []
    for iv in parsed["interventions"]:
        if iv["type"] in types or iv["type"] is None:
            out.extend(iv["names"])
    return out
