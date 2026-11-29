"""Разрешение сущностей: названия препаратов -> drug_id; одно исследование в нескольких реестрах -> один trial."""
import re

from . import config
from .normalize import looks_like_code_name

_NCT = re.compile(r"\bNCT\d{8}\b", re.I)
_JRCT = re.compile(r"\bjRCT[a-z]?\d{9,10}\b", re.I)
_JAPICCTI = re.compile(r"\bJapicCTI-?\d{5,7}\b", re.I)
_CTR = re.compile(r"\bCTR\d{8}\b", re.I)          # CDE (Китай)
_CHICTR = re.compile(r"\bChiCTR[-\w]*\d+\b", re.I)
_EUCT = re.compile(r"\b\d{4}-\d{6}-\d{2}(?:-\d{2})?\b")

_REGISTRY_PATTERNS = [("ClinicalTrials.gov", _NCT), ("jRCT", _JRCT), ("JapicCTI", _JAPICCTI),
                      ("CDE", _CTR), ("ChiCTR", _CHICTR), ("EUCT", _EUCT)]


def norm_key(s: str) -> str:
    """'MK-5684' / 'mk 5684' / 'Mk5684' -> 'mk5684'. Единая форма для сопоставления алиасов."""
    return re.sub(r"[^0-9a-zа-яё぀-ヿ一-鿿]+", "", (s or "").lower())


def extract_registry_ids(text):
    """Находит в тексте идентификаторы разных реестров -> [(registry, id_upper)]. Основа связывания дублей."""
    found = []
    for reg, rx in _REGISTRY_PATTERNS:
        for m in rx.finditer(text or ""):
            val = m.group(0)
            val = val.upper() if reg in ("ClinicalTrials.gov", "CDE") else val
            found.append((reg, val))
    seen, out = set(), []
    for x in found:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


class AliasIndex:
    """Индекс имён препаратов. Совпадение по точному ключу или по вхождению ключа длиной >=5 (против ложных срабатываний)."""

    MIN_CONTAINS_LEN = 5

    def __init__(self, con):
        self.con = con
        self.reload()

    def reload(self):
        rows = self.con.execute("SELECT drug_id, alias_key FROM drug_alias").fetchall()
        self.exact = {}
        for r in rows:
            self.exact.setdefault(r["alias_key"], set()).add(r["drug_id"])
        self.keys = sorted(self.exact, key=len, reverse=True)

    def match(self, name):
        """-> (set(drug_id), match_type) ; match_type: exact | contains | none"""
        k = norm_key(name)
        if not k:
            return set(), "none"
        if k in self.exact:
            return set(self.exact[k]), "exact"
        hits = set()
        for ak in self.keys:
            if len(ak) >= self.MIN_CONTAINS_LEN and ak in k:
                hits |= self.exact[ak]
        return (hits, "contains") if hits else (set(), "none")

    def add_alias(self, drug_id, alias, alias_type="code", language="en"):
        self.con.execute("INSERT OR IGNORE INTO drug_alias(drug_id,alias,alias_key,alias_type,language) VALUES (?,?,?,?,?)",
                         (drug_id, alias, norm_key(alias), alias_type, language))
        self.reload()


def resolve_interventions(con, index: AliasIndex, trial_id, intervention_names, seen_date, create_discovered=False, gate=None, stats=None):
    """Сопоставляет названия вмешательств с препаратами и записывает trial_drug.
    Нераспознанные названия -> unresolved_alias; если выглядят как код разработки и create_discovered=True,
    создаётся препарат со статусом 'discovered' (кандидат на проверку человеком)."""
    drug_ids, unresolved, discovered = set(), [], []
    for raw in intervention_names:
        if not raw or raw.strip().lower() in config.IGNORE_INTERVENTIONS:
            continue
        ids, mtype = index.match(raw)
        if ids:
            drug_ids |= ids
            continue
        unresolved.append(raw)
        con.execute("INSERT OR IGNORE INTO unresolved_alias(name,alias_key,first_seen,trial_id) VALUES (?,?,?,?)",
                    (raw, norm_key(raw), seen_date, trial_id))
        ok, why = (True, []) if gate is None else gate(raw)
        if create_discovered and looks_like_code_name(raw) and not ok and stats is not None:
            stats["discovery_rejected"] = stats.get("discovery_rejected", 0) + 1
        if create_discovered and looks_like_code_name(raw) and ok:
            cur = con.execute("INSERT OR IGNORE INTO drug(inn_ru,inn_en,status,note) VALUES (?,?,?,?)",
                              (raw.strip(), raw.strip(), "discovered", f"найден радаром в {trial_id} {seen_date}"))
            did = con.execute("SELECT drug_id FROM drug WHERE inn_ru=?", (raw.strip(),)).fetchone()[0]
            index.add_alias(did, raw.strip(), "code")
            drug_ids.add(did)
            discovered.append((did, raw.strip()))
    for did in drug_ids:
        con.execute("INSERT OR IGNORE INTO trial_drug(trial_id,drug_id,role) VALUES (?,?,?)", (trial_id, did, "эксперимент/схема"))
    return {"drug_ids": drug_ids, "unresolved": unresolved, "discovered": discovered}


def find_existing_trial(con, id_pairs):
    """Если хотя бы один идентификатор уже известен - это то же исследование (устраняет дубли между реестрами)."""
    for reg, rid in id_pairs:
        row = con.execute("SELECT trial_id FROM trial_registry_id WHERE registry=? AND reg_id=?", (reg, rid)).fetchone()
        if row:
            return row["trial_id"]
    return None


def link_registry_ids(con, trial_id, id_pairs, primary=None):
    for reg, rid in id_pairs:
        url = f"https://clinicaltrials.gov/study/{rid}" if reg == "ClinicalTrials.gov" else None
        con.execute("INSERT OR IGNORE INTO trial_registry_id(trial_id,registry,reg_id,url,is_primary) VALUES (?,?,?,?,?)",
                    (trial_id, reg, rid, url, 1 if (reg, rid) == primary else 0))
