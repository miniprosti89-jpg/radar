"""openFDA Drugs@FDA: регуляторные события США (одобрения и расширения) по датам статуса заявок."""
from .. import config
from .base import http_get_json


def _ymd(d):  # '2026-06-12' -> '20260612'
    return d.replace("-", "")


def _iso(d):  # '20260612' -> '2026-06-12'
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d and len(d) == 8 else d


def fetch_approvals(date_from, date_to, stats=None, page_size=100, max_pages=20, getter=http_get_json):
    """Все одобренные заявки (status AP) с датой статуса в окне. Далее фильтруются по списку наблюдаемых препаратов."""
    skip = 0
    for _ in range(max_pages):
        search = (f"submissions.submission_status_date:[{_ymd(date_from)}+TO+{_ymd(date_to)}]"
                  f"+AND+submissions.submission_status:\"AP\"")
        url = f"{config.OPENFDA_BASE}?search={search}&limit={page_size}&skip={skip}"
        data = getter(url, None, stats)
        res = data.get("results", [])
        for r in res:
            if stats is not None:
                stats["records_fetched"] = stats.get("records_fetched", 0) + 1
            yield r
        total = data.get("meta", {}).get("results", {}).get("total", 0)
        skip += page_size
        if not res or skip >= total:
            break


def fetch_by_ingredient(name, stats=None, getter=http_get_json):
    """Заявки по действующему веществу (для кандидатов из списка наблюдения)."""
    url = f'{config.OPENFDA_BASE}?search=openfda.generic_name:"{name}"&limit=20'
    return getter(url, None, stats).get("results", [])


def parse_application(app: dict) -> dict:
    products = app.get("products", [])
    ingredients = sorted({(i.get("name") or "").upper() for p in products for i in p.get("active_ingredients", [])})
    brands = sorted({p.get("brand_name") for p in products if p.get("brand_name")})
    subs = []
    for s in app.get("submissions", []):
        if s.get("submission_status") != "AP":
            continue
        docs = s.get("application_docs") or []
        letter = next((d["url"] for d in docs if d.get("type") == "Letter"), None)
        label = next((d["url"] for d in docs if d.get("type") == "Label"), None)
        subs.append({"number": s.get("submission_number"), "type": s.get("submission_type"),
                     "date": _iso(s.get("submission_status_date")), "class_code": s.get("submission_class_code"),
                     "class_desc": s.get("submission_class_code_description"), "priority": s.get("review_priority"),
                     "letter_url": letter, "label_url": label})
    return {"application_number": app.get("application_number"), "sponsor": app.get("sponsor_name"),
            "ingredients": ingredients, "brands": brands, "submissions": subs}


def submission_to_event_type(sub):
    """ORIG -> одобрение; SUPPL/EFFICACY -> расширение показания или изменение по эффективности;
    LABELING и прочие админ-изменения не считаем сигналом (возвращаем None) - защита от ложных срабатываний."""
    if sub["type"] == "ORIG":
        return "одобрение"
    if sub["type"] == "SUPPL" and (sub.get("class_code") or "").upper() == "EFFICACY":
        return "новое показание (efficacy supplement)"
    return None
