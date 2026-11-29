"""Извлечение событий из записей реестров и сравнение срезов. Правила детерминированные."""
from . import config
from .db import now_iso
from .normalize import classify_stop_reason, phase_section

STOP_STATUSES = {"terminated", "withdrawn", "suspended"}


def pad_date(d):
    """'2026-04' -> '2026-04-01' (точность до месяца фиксируется в event_date_basis)."""
    if not d:
        return None
    return d + "-01" if len(d) == 7 else d


def month_precision(d):
    return bool(d) and len(d) == 7


def in_window(d, date_from, date_to):
    d = pad_date(d)
    return bool(d) and date_from <= d <= date_to


def _basis(field, d):
    return f"реестр: {field}" + (" (точность до месяца)" if month_precision(d) else "")


def _desc(typ, t):
    nct = t.get("nct_id") or ""
    return f"{typ}: {t.get('title') or t.get('name')} ({nct}), фаза {t.get('phase') or '?'}, спонсор {t.get('sponsor') or '?'}"


def derive_events(t: dict, window, is_candidate_trial=False, country="US"):
    """t - разобранная запись реестра (ctgov.parse_study). Возвращает список событий в окне window=(from, to)."""
    date_from, date_to = window
    section = phase_section(t.get("phase")) or "phase1"
    out = []

    def add(typ, d, field, effect="none", reason=None, est=0, extra=""):
        out.append({"event_type": typ, "event_date": pad_date(d), "event_date_basis": _basis(field, d), "section": section,
                    "country": country, "description": _desc(typ, t) + extra, "priority_effect": effect,
                    "reason_class": reason, "is_estimate": est, "source_url": t.get("url"), "publish_date": t.get("last_update_posted")})

    if in_window(t.get("first_posted"), date_from, date_to):
        add("новый протокол", t["first_posted"], "studyFirstPostDate")
    if t.get("start_date_type") == "ACTUAL" and in_window(t.get("start_date"), date_from, date_to):
        add("начало набора", t["start_date"], "startDate")
    if in_window(t.get("results_first_posted"), date_from, date_to):
        add("результаты опубликованы", t["results_first_posted"], "resultsFirstPostDate", "neutral",
            extra=". Направление эффекта по реестру не определяется: прочитать результаты")
    if t.get("status") in STOP_STATUSES and in_window(t.get("last_update_posted"), date_from, date_to):
        cls = classify_stop_reason(t.get("why_stopped"))
        add("остановка исследования", t["last_update_posted"], "lastUpdatePostDate", "down", cls,
            extra=f". Статус {t.get('status_raw')}; причина по реестру: «{t.get('why_stopped') or 'не указана'}» (класс: {cls}). "
                  "Дата = дата обновления записи; точная дата остановки не указана")
    if t.get("status") == "completed":
        for field, key in (("completionDate", "completion_date"), ("primaryCompletionDate", "primary_completion_date")):
            if in_window(t.get(key), date_from, date_to):
                add("завершение исследования", t[key], field)
                break
    elif t.get("primary_completion_type") == "ACTUAL" and in_window(t.get("primary_completion_date"), date_from, date_to):
        add("первичное завершение", t["primary_completion_date"], "primaryCompletionDate")
    # будущие ожидаемые события - только для кандидатов (иначе шум)
    pcd = pad_date(t.get("primary_completion_date"))
    if is_candidate_trial and t.get("primary_completion_type") == "ESTIMATED" and pcd and pcd > date_to \
            and t.get("status") not in STOP_STATUSES:
        add("ожидаемое первичное завершение", t["primary_completion_date"], "primaryCompletionDate", "none", est=1,
            extra=". Плановая дата из реестра, может сместиться")
    return out


def insert_event(con, ev, candidate_id, trial_id, source_id, origin="auto"):
    cur = con.execute(
        """INSERT OR IGNORE INTO event(candidate_id,trial_id,country,section,event_type,event_date,event_date_basis,publish_date,load_date,
           description,source_id,source_url,priority_effect,reason_class,verified,is_estimate,origin)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (candidate_id, trial_id, ev["country"], ev["section"], ev["event_type"], ev["event_date"], ev["event_date_basis"],
         ev.get("publish_date"), now_iso()[:10], ev["description"], source_id, ev.get("source_url"), ev["priority_effect"],
         ev.get("reason_class"), ev.get("verified", 1 if origin == "auto" else 0), ev.get("is_estimate", 0), origin))
    return cur.rowcount > 0


def diff_records(old: dict, new: dict, country="US"):
    """Сравнение двух состояний одной записи (разобранные). Возвращает события-изменения."""
    out = []
    section = phase_section(new.get("phase")) or "phase1"

    def add(typ, effect, desc, d=None, reason=None, field="lastUpdatePostDate"):
        out.append({"event_type": typ, "event_date": pad_date(d or new.get("last_update_posted")),
                    "event_date_basis": f"сравнение срезов: {field}", "section": section, "country": country,
                    "description": f"{typ}: {new.get('title')} ({new.get('nct_id')}). {desc}", "priority_effect": effect,
                    "reason_class": reason, "is_estimate": 0, "source_url": new.get("url"), "publish_date": new.get("last_update_posted")})

    if old.get("status") != new.get("status"):
        if new.get("status") in STOP_STATUSES:
            cls = classify_stop_reason(new.get("why_stopped"))
            add("остановка исследования", "down", f"статус {old.get('status_raw')} -> {new.get('status_raw')}; причина: "
                f"«{new.get('why_stopped') or 'не указана'}» (класс: {cls})", reason=cls)
        elif new.get("status") == "completed":
            add("завершение исследования", "none", f"статус {old.get('status_raw')} -> {new.get('status_raw')}")
        else:
            add("смена статуса", "none", f"{old.get('status_raw')} -> {new.get('status_raw')}")
    o, n = pad_date(old.get("primary_completion_date")), pad_date(new.get("primary_completion_date"))
    if o and n and o != n:
        if n > o:
            add("перенос сроков считывания", "down", f"первичное завершение {o} -> {n}", field="primaryCompletionDate")
        else:
            add("сокращение сроков", "none", f"первичное завершение {o} -> {n}", field="primaryCompletionDate")
    if not old.get("results_first_posted") and new.get("results_first_posted"):
        add("результаты опубликованы", "neutral", "в записи впервые появились результаты", d=new["results_first_posted"],
            field="resultsFirstPostDate")
    if old.get("phase") != new.get("phase") and old.get("phase") and new.get("phase"):
        add("смена фазы", "neutral", f"{old.get('phase')} -> {new.get('phase')}")
    return out
