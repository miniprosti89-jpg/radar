"""Работа с БД: подключение, схема, журнал запусков, журнал ручных правок."""
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import config

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def connect(path=None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_schema(con: sqlite3.Connection, drop: bool = False) -> None:
    if drop:
        objs = con.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        con.execute("PRAGMA foreign_keys=OFF")
        for o in objs:
            if o["type"] == "view":
                con.execute(f'DROP VIEW IF EXISTS "{o["name"]}"')
        for o in objs:
            if o["type"] == "table":
                con.execute(f'DROP TABLE IF EXISTS "{o["name"]}"')
        con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    con.commit()


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@contextmanager
def run_logged(con, command: str, note: str = ""):
    """Фиксирует длительность, число запросов и записей: «время и стоимость запуска»."""
    stats = {"api_calls": 0, "records_fetched": 0}
    t0 = time.time()
    started = now_iso()
    try:
        yield stats
    finally:
        con.execute(
            "INSERT INTO run_log(command,started_at,finished_at,duration_s,api_calls,records_fetched,note)"
            " VALUES (?,?,?,?,?,?,?)",
            (command, started, now_iso(), round(time.time() - t0, 2), stats["api_calls"], stats["records_fetched"], note))
        con.commit()


def log_manual_edit(con, table, key, field, old, new, reason, author="expert"):
    con.execute("INSERT INTO manual_edit(edited_at,table_name,key,field,old_value,new_value,reason,author)"
                " VALUES (?,?,?,?,?,?,?,?)", (now_iso(), table, str(key), field, str(old), str(new), reason, author))
    con.commit()


def get_snapshot(con, label_or_id):
    if isinstance(label_or_id, int):
        return con.execute("SELECT * FROM snapshot WHERE snapshot_id=?", (label_or_id,)).fetchone()
    return con.execute("SELECT * FROM snapshot WHERE label=?", (label_or_id,)).fetchone()


def ensure_snapshot(con, label, cutoff_date, description=""):
    row = get_snapshot(con, label)
    if row:
        return row["snapshot_id"]
    cur = con.execute("INSERT INTO snapshot(label,cutoff_date,load_date,description) VALUES (?,?,?,?)",
                      (label, cutoff_date, now_iso()[:10], description))
    con.commit()
    return cur.lastrowid
