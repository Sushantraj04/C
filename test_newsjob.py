import sqlite3
from datetime import datetime,timedelta
from contextlib import closing
import pytest
import newsjob as job

def test_setup(tmp_path):
    path=tmp_path/"news.db"
    job.initialize(path)
    job.initialize(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        assert db.execute("PRAGMA journal_mode").fetchone()==("wal",)
        assert len(db.execute("PRAGMA table_list").fetchall())>=8
        assert db.execute("select count(*),sum(enabled) from sources").fetchone()==(len(job.FEEDS),0)
        db.execute("insert into runs values(1,0,0,null,'running',null)")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("insert into runs values(2,0,0,null,'running',null)")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("insert into fetches(run_id,source_id,attempt) values(1,999,1)")

@pytest.mark.parametrize("age,expected",[(-1,False),(0,True),(86399,True),(86400,False)])
def test_time(age,expected):
    now=datetime.now(job.IST)
    assert job.fresh(now-timedelta(seconds=age),now)==expected

@pytest.mark.parametrize("raw",["","bad","2026-12-26","2026-12-26T11:00:00"])
def test_missing_zone(raw):
    assert job.published(raw) is None

def test_dates():
    assert job.published("Sat, 26 Dec 2026 19:00:00 GMT")==datetime(2026,12,27,0,30,tzinfo=job.IST)
    assert job.published("2026-12-26T19:00:00Z").hour==0

