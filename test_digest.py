from contextlib import closing
from email import policy
from email.parser import BytesParser
import sqlite3
from datetime import datetime
import pytest
import digest as d
from newsjob import initialize

NOW=int(datetime(2026,12,27,12,5,tzinfo=d.IST).timestamp())

@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(d, 'RECIPIENT', 'reader@example.invalid')
    path=tmp_path/'test.db'
    initialize(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute("insert into runs values(1,?,?,?,'complete',null)",(NOW,NOW,NOW))
        for i in range(1,10):
            ts=NOW-i if i<=7 else (NOW-86400 if i==8 else NOW+1)
            conn.execute("insert into stories values(?,'SaaS',?,null)",(i,NOW))
            title='Slack pricing update' if i==7 else 'Software release'
            url=f'https://example.com/{i}'
            conn.execute("insert into articles values(?,?,1,NULL,?,?,?,?,'Evidence',?,?,50)",
                         (i,i,url,url,title,title,ts,NOW))
        yield conn

def test_top_five(db):
    b=d.candidates(db,NOW)
    assert [r['id'] for r in b['stories']]==[7,1,2,3,4]
    msg=d.render(b,{str(i):'Test summary only.' for i in [1,2,3,4,7]},NOW)
    parsed=BytesParser(policy=policy.default).parsebytes(msg.as_bytes())
    assert parsed['To']==d.RECIPIENT and not parsed.defects
    for kind in ('plain','html'):
        body=parsed.get_body((kind,)).get_content()
        assert body.count('https://example.com/')==5
        assert body.count('Test summary only.')==5

@pytest.mark.parametrize('state',['accepted','unknown','failed'])
def test_receipt(db,state):
    d.reserve(db,d.candidates(db,NOW),NOW)
    assert not d.candidates(db,NOW)['stories']
    d.finish(db,1,state,NOW)
    assert db.execute('select count(*) from stories where sent_at is not null').fetchone()[0]==(5 if state=='accepted' else 0)
    t=NOW+7200
    db.execute("insert into runs values(2,?,?,?,'complete',null)",(t,t,t))
    ids=[r['id'] for r in d.candidates(db,t)['stories']]
    assert ids==([7,9,1,2,3] if state=='failed' else [9,5,6])

def test_stale_run_and_wrong_summaries(db):
    with pytest.raises(ValueError):
        d.render(d.candidates(db,NOW),{'1':'No match for all items'},NOW)
    with pytest.raises(ValueError):
        d.candidates(db,NOW+1800)

def test_slots():
    assert d.window(NOW)==NOW-300
    assert d.window(NOW-301)==NOW-300-7200
    assert d.window(NOW+6900)==NOW-300+7200

def test_cannot_use_failed_run(db):
    db.execute("update runs set status='failed'")
    with pytest.raises(ValueError):
        d.candidates(db,NOW)

def test_quiet(db):
    db.execute('update stories set sent_at=?',(NOW,))
    assert not d.candidates(db,NOW)['stories']

