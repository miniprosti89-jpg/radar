"""Адаптер для реестров без стабильного публичного API (jRCT, CDE, ChiCTR): импорт выгрузки CSV/JSON.
Эксперт экспортирует результаты поиска из реестра, адаптер приводит их к единому формату.
Сопоставление колонок задаётся в COLUMN_MAPS и ДОЛЖНО быть сверено с актуальным форматом выгрузки реестра."""
import csv
import json
from pathlib import Path

from ..normalize import normalize_status
from ..resolve import extract_registry_ids

# Ключ: наш канонический признак; значение: возможные названия колонок в выгрузке (проверить по реальной выгрузке!)
COLUMN_MAPS = {
    "jRCT": {"id": ["id", "jRCT番号", "臨床研究実施計画番号", "trial_id"],
             "title": ["title", "研究名", "public_title"],
             "phase": ["phase", "フェーズ"], "status": ["status", "研究の進捗状況", "recruitment_status"],
             "start_date": ["start_date", "研究開始日"], "last_update": ["last_update", "最終更新日"],
             "sponsor": ["sponsor", "研究責任医師所属"], "interventions": ["interventions", "介入"],
             "conditions": ["conditions", "対象疾患", "health_condition"], "secondary_ids": ["secondary_ids", "other_ids"]},
    "CDE": {"id": ["id", "登记号", "registration_number"], "title": ["title", "试验题目"],
            "phase": ["phase", "试验分期"], "status": ["status", "试验状态"], "start_date": ["start_date", "首次公示日期"],
            "last_update": ["last_update", "最近更新日期"], "sponsor": ["sponsor", "申办者名称"],
            "interventions": ["interventions", "药物名称"], "conditions": ["conditions", "适应症"],
            "secondary_ids": ["secondary_ids", "其他登记号"]},
}

_PHASE_TEXT = {"1": "I", "i": "i", "i期": "I", "ⅰ期": "I", "i/ii": "I/II", "1/2": "I/II", "ii": "II", "2": "II",
               "ii期": "II", "ⅱ期": "II", "ii/iii": "II/III", "2/3": "II/III", "iii": "III", "3": "III", "iii期": "III", "ⅲ期": "III"}


def _pick(row, names):
    for n in names:
        if n in row and row[n] not in (None, ""):
            return row[n]
    return None


def normalize_phase_text(text):
    if not text:
        return None
    t = str(text).strip().lower().replace("phase", "").replace("期", "期").strip()
    return _PHASE_TEXT.get(t, str(text).strip().upper().replace(" ", ""))


def parse_rows(rows, registry):
    cmap = COLUMN_MAPS[registry]
    out = []
    for row in rows:
        rid = _pick(row, cmap["id"])
        if not rid:
            continue
        sec = _pick(row, cmap["secondary_ids"]) or ""
        ids = [(registry, str(rid).strip())] + [x for x in extract_registry_ids(f"{sec} {row.get('title','')}")
                                                 if x != (registry, str(rid).strip())]
        iv = _pick(row, cmap["interventions"]) or ""
        out.append({
            "registry": registry, "registry_ids": ids, "reg_id": str(rid).strip(),
            "title": _pick(row, cmap["title"]), "phase": normalize_phase_text(_pick(row, cmap["phase"])),
            "status_raw": _pick(row, cmap["status"]), "status": normalize_status(_pick(row, cmap["status"])),
            "start_date": _pick(row, cmap["start_date"]), "last_update_posted": _pick(row, cmap["last_update"]),
            "sponsor": _pick(row, cmap["sponsor"]),
            "interventions": [{"type": "DRUG", "names": [x.strip() for x in str(iv).replace("；", ";").split(";") if x.strip()]}],
            "conditions": [x.strip() for x in str(_pick(row, cmap["conditions"]) or "").split(";") if x.strip()],
        })
    return out


def load_file(path, registry):
    p = Path(path)
    if p.suffix.lower() == ".json":
        rows = json.loads(p.read_text(encoding="utf-8"))
    else:
        with open(p, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    return parse_rows(rows, registry)
