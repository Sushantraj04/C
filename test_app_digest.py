from contextlib import closing
from datetime import datetime,timezone
from email.utils import formatdate
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
import json
import sqlite3

import httpx
import pytest

import app_digest as app
import briefing
import collector
import dashboard
import newsjob
from ranking import rate


def test_three_slots(tmp_path,monkeypatch):
    path=tmp_path/'tmp.db'
    feeds={'Business':'https://news.example/feed'}
    monkeypatch.setattr(collector,'FEEDS',feeds)
    monkeypatch.setattr(newsjob,'FEEDS',feeds)
    start=int(datetime(2026,12,27,6,30,tzinfo=timezone.utc).timestamp())
    clock=[start]
    class Clock:
        @staticmethod
        def time():
            return clock[0]
    class Date(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(clock[0],tz)
    monkeypatch.setattr(collector,'datetime',Date)
    monkeypatch.setattr(collector,'time',Clock)

    def fetch(request):
        if request.url.path=='/feed':
            items=[]
            for i in range(8):
                stamp=start-i*60 if i<7 else start-86400
                items.append(f'<item><title>Slack adds workflow {i}</title><description>Slack feature {i}</description>'
                             f'<link>https://news.example/story/{i}</link><pubDate>{formatdate(stamp,usegmt=True)}</pubDate></item>')
            return httpx.Response(200,text='<rss version="2.0"><channel>'+''.join(items)+'</channel></rss>')
        return httpx.Response(200,html='<title>Software release</title>')

    seen=set()
    for offset,want in enumerate((5,2,0)):
        clock[0]=start+7200*offset
        now=clock[0]
        result=collector.collect(path,httpx.MockTransport(fetch))
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('PRAGMA foreign_keys=ON')
            app.setup(db)
            batch=app.prepare(db,now)
            assert batch['run']==result['run']
            assert len(batch['stories'])==want
            ids={r['id'] for r in batch['stories']}
            assert not ids & seen
            seen.update(ids)
            if want:
                with pytest.raises(ValueError):
                    app.publish(db,now,batch['run'],{})
                with pytest.raises(ValueError):
                    app.publish(db,now,batch['run'],{str(i):'https://fake.test' for i in ids})
            summaries={str(i):f'Simulated summary for item {i}.' for i in ids}
            edition=app.publish(db,now,batch['run'],summaries)
            assert len(edition['stories'])==want
            assert app.publish(db,now,batch['run'],summaries)['already_published']
            assert db.execute('select count(*) from outbox').fetchone()==(0,)
            assert not db.execute('pragma foreign_key_check').fetchall()
        assert len(briefing.snapshot(path,now)['briefs'])==offset+1
    assert len(seen)==7
    monkeypatch.setattr(collector,'DB',path)
    with ThreadingHTTPServer(('127.0.0.1',0),dashboard.Handler) as server:
        worker=Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            conn.request('GET','/briefs')
            response=conn.getresponse()
            assert response.status==200
            data=json.loads(response.read())
            assert [len(b['stories']) for b in data['briefs']]==[0,2,5]
            conn.request('GET','/')
            assert b'Simulated summary' in conn.getresponse().read()
            conn.request('POST','/refresh')
            assert conn.getresponse().status==403
            conn.close()
        finally:
            server.shutdown()
            worker.join(5)


def test_no_padding_or_deals():
    assert not rate("Get a lifetime subscription to a new app for just $10","Neowin").accepted
    assert not rate("Microsoft Weekly: new features for Windows 11","Neowin").accepted
    assert rate("Microsoft says AI agents now help build OneDrive","Windows Latest").accepted
    assert rate("Indie App Spotlight: Example ports extensions","9to5Mac").event=="Product spotlight"

