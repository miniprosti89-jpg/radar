"""Командная строка радара. Примеры: см. README.md. Главное: `python -m radar.cli demo` (офлайн, воспроизводимо)."""
import argparse
import json
import sys
from pathlib import Path

from . import config, db, pipeline, quality, recommend, report, ru_model, scoring, seed
from .sources import file_registry

FIX = config.ROOT / "tests" / "fixtures"
S1, S2 = "S1-2026-03-01", "S2-2026-11-27"


def _con(args):
    return db.connect(args.db) if getattr(args, "db", None) else db.connect()


def cmd_init(a):
    con = _con(a)
    db.init_schema(con, drop=a.drop)
    print("схема создана:", config.DB_PATH if not a.db else a.db)


def cmd_seed(a):
    con = _con(a)
    n = seed.load_organizer(con, a.xlsx)
    seed.load_seed(con)
    quality.load_gold(con)
    print(f"справочник организаторов: {n} исследований; стартовые данные радара загружены")


def _window(a):
    return (a.date_from, a.date_to)


def cmd_enrich(a):
    con = _con(a)
    studies = pipeline.load_fixture(FIX / "ctgov_real_studies.json") if a.offline else None
    print(pipeline.enrich_known_trials(con, S2, _window(a), studies=studies))


def cmd_fetch_ctgov(a):
    con = _con(a)
    studies = pipeline.load_fixture(a.fixture) if a.fixture else None
    st = pipeline.run_ctgov(con, a.date_from, a.date_to, a.label, a.cutoff, a.condition, studies=studies, discover=not a.no_discover)
    print(st)


def cmd_fetch_fda(a):
    con = _con(a)
    apps = json.loads((FIX / "openfda_capivasertib.json").read_text(encoding="utf-8")) if a.offline else None
    print(pipeline.run_fda(con, a.date_from, a.date_to, apps=apps))


def cmd_import_file(a):
    con = _con(a)
    rows = file_registry.load_file(a.path, a.registry)
    n_new = n_linked = 0
    from .resolve import find_existing_trial, link_registry_ids
    for r in rows:
        ex = find_existing_trial(con, r["registry_ids"])
        if ex:
            link_registry_ids(con, ex, r["registry_ids"])
            n_linked += 1
        else:
            tid = f"{'JP' if a.registry == 'jRCT' else 'CN'}-{r['reg_id']}"
            con.execute("INSERT OR IGNORE INTO trial(trial_id,origin,name,phase,status_raw,trial_status,sponsor,start_date,last_update_posted,conditions,checked_date) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,date('now'))",
                        (tid, "registry", r["title"], r["phase"], r["status_raw"], r["status"], r["sponsor"], r["start_date"], r["last_update_posted"], "; ".join(r["conditions"])))
            link_registry_ids(con, tid, r["registry_ids"], primary=(a.registry, r["reg_id"]))
            n_new += 1
    con.commit()
    print(f"импортировано строк: {len(rows)}; новых исследований: {n_new}; слито с существующими: {n_linked}")


def cmd_diff(a):
    print("новых событий-изменений:", pipeline.diff_snapshots(_con(a), a.old, a.new))


def cmd_score(a):
    con = _con(a)
    for lab in (a.snapshots or [S1, S2]):
        res = scoring.compute_scores(con, lab)
        recommend.decide_all(con, lab)
        print(lab, {k: v["final"] for k, v in res.items()})


def cmd_compare(a):
    for r in scoring.priority_change(_con(a), a.old, a.new, status=None if a.all else "seed"):
        print(f"{r['candidate_id']} {r['name'][:38]:38} {r['s_old']:.2f} -> {r['s_new']:.2f} ({r['delta']:+.2f})")


def cmd_model(a):
    con = _con(a)
    base = ru_model.load_params(con, a.candidate, "base")
    if a.set:
        kv = {k: float(v) for k, v in (s.split("=") for s in a.set)}
        after = ru_model.apply_overrides(base, **kv)
        e = ru_model.explain_change(base, after, a.year)
        print(e["text"])
        return
    for s, r in ru_model.run_scenarios(con, a.candidate, a.year).items():
        print(f"{s:5} стартов/год {r['year_starts']:8.1f}  упаковок {r['year_packs']:9.0f}  выручка {r['year_revenue']/1e6:8.1f} млн ₽")


def cmd_sens(a):
    for s in ru_model.sensitivity(_con(a), a.candidate, a.year):
        print(f"{s['param']:28} {s['low_value']:>10g} -> {s['rev_at_low']/1e6:8.1f} | {s['high_value']:>10g} -> {s['rev_at_high']/1e6:8.1f}  размах {s['swing']/1e6:8.1f}")


def cmd_report(a):
    files = report.write_outputs(_con(a), a.date_from, a.date_to, a.old, a.new, a.out)
    for f in files:
        print("создан:", f)


def cmd_quality(a):
    con = _con(a)
    print(json.dumps(quality.summary(con), ensure_ascii=False, indent=1))
    print("recall:", json.dumps(quality.evaluate_recall(con), ensure_ascii=False, indent=1))
    print("precision:", quality.evaluate_precision(con))


def cmd_review(a):
    con = _con(a)
    con.execute("INSERT OR REPLACE INTO event_review VALUES (?,?,?,date('now'),?)", (a.event_id, a.verdict, a.reviewer, a.comment))
    if a.verdict == "true":
        con.execute("UPDATE event SET verified=1 WHERE event_id=?", (a.event_id,))
    con.commit()
    print("разметка сохранена")


def cmd_override(a):
    scoring.set_override(_con(a), a.candidate, a.block, a.score, a.reason, a.author)
    print("правка сохранена и записана в журнал ручных правок")


def cmd_demo(a):
    """Полный воспроизводимый прогон без сети: схема, данные, реестр (реальные записи CT.gov и Drugs@FDA из tests/fixtures), скоринг, отчёты."""
    con = _con(a)
    db.init_schema(con, drop=True)
    seed.load_organizer(con)
    seed.load_seed(con)
    quality.load_gold(con)
    window = ("2026-03-01", "2026-11-27")
    with db.run_logged(con, "demo: enrich + fda") as _:
        pass
    print("enrich:", pipeline.enrich_known_trials(con, S2, window, studies=pipeline.load_fixture(FIX / "ctgov_real_studies.json")))
    print("window:", pipeline.run_ctgov(con, "2026-11-01", "2026-11-27", "LIVE-2026-11-27", studies=pipeline.load_fixture(FIX / "ctgov_window_2026-11.json")))
    print("fda   :", pipeline.run_fda(con, *window, apps=json.loads((FIX / "openfda_capivasertib.json").read_text(encoding="utf-8"))))
    for lab in (S1, S2):
        scoring.compute_scores(con, lab)
        recommend.decide_all(con, lab)
    print("\nИзменение приоритета:")
    for r in scoring.priority_change(con, S1, S2, status="seed"):
        print(f"  {r['name'][:40]:40} {r['s_old']:.2f} -> {r['s_new']:.2f} ({r['delta']:+.2f})")
    for f in report.write_outputs(con, *window, S1, S2, a.out):
        print("создан:", f)


def build_parser():
    p = argparse.ArgumentParser(prog="radar", description="Радар перспективных лекарственных молекул")
    p.add_argument("--db", help="путь к БД (по умолчанию data/radar.db или $RADAR_DB)")
    sp = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **kw):
        s = sp.add_parser(name, **kw)
        s.set_defaults(fn=fn)
        return s

    s = add("init", cmd_init); s.add_argument("--drop", action="store_true")
    s = add("seed", cmd_seed); s.add_argument("--xlsx")
    s = add("enrich", cmd_enrich, help="подтянуть факты из реестра по известным NCT")
    s.add_argument("--from", dest="date_from", default="2026-03-01"); s.add_argument("--to", dest="date_to", default="2026-11-27")
    s.add_argument("--offline", action="store_true")
    s = add("fetch-ctgov", cmd_fetch_ctgov, help="загрузить окно обновлений из ClinicalTrials.gov")
    s.add_argument("--from", dest="date_from", required=True); s.add_argument("--to", dest="date_to", required=True)
    s.add_argument("--label", required=True); s.add_argument("--cutoff"); s.add_argument("--condition")
    s.add_argument("--fixture"); s.add_argument("--no-discover", action="store_true")
    s = add("fetch-fda", cmd_fetch_fda)
    s.add_argument("--from", dest="date_from", required=True); s.add_argument("--to", dest="date_to", required=True)
    s.add_argument("--offline", action="store_true")
    s = add("import-file", cmd_import_file, help="импорт выгрузки jRCT/CDE (CSV/JSON)")
    s.add_argument("path"); s.add_argument("registry", choices=["jRCT", "CDE"])
    s = add("diff", cmd_diff); s.add_argument("old"); s.add_argument("new")
    s = add("score", cmd_score); s.add_argument("snapshots", nargs="*")
    s = add("compare", cmd_compare); s.add_argument("old", nargs="?", default=S1); s.add_argument("new", nargs="?", default=S2); s.add_argument("--all", action="store_true", help="включая найденных радаром")
    s = add("model", cmd_model, help="расчёт РФ; --set param=value пересчитывает и объясняет изменение")
    s.add_argument("--candidate", default="CAN-01"); s.add_argument("--year", type=int); s.add_argument("--set", nargs="*")
    s = add("sensitivity", cmd_sens); s.add_argument("--candidate", default="CAN-01"); s.add_argument("--year", type=int)
    s = add("report", cmd_report)
    s.add_argument("--from", dest="date_from", default="2026-03-01"); s.add_argument("--to", dest="date_to", default="2026-11-27")
    s.add_argument("--old", default=S1); s.add_argument("--new", default=S2); s.add_argument("--out")
    add("quality", cmd_quality)
    s = add("review", cmd_review); s.add_argument("event_id", type=int); s.add_argument("verdict", choices=["true", "false", "duplicate"])
    s.add_argument("--reviewer", default="expert"); s.add_argument("--comment", default="")
    s = add("override", cmd_override); s.add_argument("candidate"); s.add_argument("block"); s.add_argument("score", type=float)
    s.add_argument("reason"); s.add_argument("--author", default="expert")
    s = add("demo", cmd_demo, help="полный офлайн-прогон на реальных записях из tests/fixtures"); s.add_argument("--out")
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
