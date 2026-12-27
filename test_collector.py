import sqlite3
from contextlib import closing
from datetime import datetime,timezone,timedelta
from email.utils import format_datetime
import httpx
import pytest
import collector as c

def test_roundtrip(tmp_path,monkeypatch):
    feeds={'GitHub Changelog':'https://github.blog/feed','Bad':'https://broken.test/feed'}
    monkeypatch.setattr(c,'FEEDS',feeds)
    monkeypatch.setattr(__import__('newsjob'),'FEEDS',feeds)
    now=datetime.now(timezone.utc)
    def entry(path,hours):
        date=format_datetime(now-timedelta(hours=hours))
        return f'<item><title>New software</title><link>http://github.blog/{path}</link><pubDate>{date}</pubDate></item>'
    xml='<rss version="2.0"><channel>'+''.join([entry("a?utm_source=abc",1),entry("a",1),
        entry("old",25),entry("future",-1),entry("bad",2)])+'</channel></rss>'
    def handler(req):
        if req.url.host=='broken.test':
            return httpx.Response(503)
        assert req.url.scheme=='https'
        if req.url.path=='/feed':
            return httpx.Response(200,text=xml)
        if req.url.path=='/a':
            return httpx.Response(301,headers={'Location':'/actual'})
        if req.url.path=='/bad':
            return httpx.Response(302,headers={'Location':'https://other.test/page'})
        assert req.url.path=='/actual'
        return httpx.Response(200,html='<title>New software</title>')
    path=tmp_path/'db'
    first=c.collect(path,httpx.MockTransport(handler))
    second=c.collect(path,httpx.MockTransport(handler))
    assert first['status']=='partial'
    assert len(first['articles'])==1
    assert first['articles'][0]['url']=='https://github.blog/actual'
    assert second['sources'][0]['duplicates']==2
    assert second['sources'][0]['inserted']==0
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('select count(*) from stories').fetchone()==(1,)
        assert db.execute('select count(*) from fetches').fetchone()==(4,)
        assert not db.execute('pragma foreign_key_check').fetchall()

@pytest.mark.parametrize('url',['https://other.test/x','https://github.blog/','javascript:alert(1)','https://github.blog@other.test/x'])
def test_invalid(url):
    with pytest.raises(ValueError):
        c.direct(url,['github.blog'])

def test_preserve_id():
    assert c.direct('http://github.blog/post?id=3&utm_campaign=a#x',['github.blog'])=='https://github.blog/post?id=3'

def test_expired_before_save():
    result={'rejected':0}
    c.save(None,1,[(None,'a','a','title',0)],result,86400)
    assert result['rejected']==1

def test_feed_upgrade():
    def handler(request):
        assert request.url.scheme=='https'
        if request.url.path=='/rss':
            return httpx.Response(301,headers={'Location':'http://news.test/feed'})
        return httpx.Response(200,content=b'feed')
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert c.read(client,'https://news.test/rss')==('https://news.test/feed',b'feed')

