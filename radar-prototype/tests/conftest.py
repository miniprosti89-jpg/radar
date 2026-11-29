import argparse
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from radar import cli, db  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


@pytest.fixture(scope="session")
def demo_db(tmp_path_factory):
    """Полный офлайн-прогон на реальных записях (tests/fixtures) во временной БД."""
    tmp = tmp_path_factory.mktemp("radar")
    args = argparse.Namespace(db=str(tmp / "t.db"), out=str(tmp / "out"))
    cli.cmd_demo(args)
    return args


@pytest.fixture()
def con(demo_db):
    c = db.connect(demo_db.db)
    yield c
    c.close()


@pytest.fixture()
def empty_con(tmp_path):
    c = db.connect(tmp_path / "e.db")
    db.init_schema(c)
    yield c
    c.close()
