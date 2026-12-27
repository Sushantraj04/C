"""Collect public news on demand. No delivery or scheduling side effects."""
import json
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from html import escape, unescape
from urllib.parse import urlsplit, urljoin, parse_qsl, urlencode

import feedparser
import httpx
from newsjob import FEEDS, ROOT, IST, initialize, published, fresh
from ranking import OFFICIAL, context, rate, title_key, same_story

DB = ROOT/'data/news.db'
EXTRA = {'GitHub Changelog':['blog.github.com'], 'Ars Technica':['arstechnica.com'],
         'Microsoft Azure':['www.microsoft.com'], 'TechCrunch':['www.techcrunch.com']}

def direct(url, hosts):
    u = urlsplit(url)
    if (u.scheme not in ('http','https') or u.netloc.lower() not in hosts
            or not u.path.strip('/') or '\\' in url):
        raise ValueError('off-site or invalid link')
    args = [(k,v) for k,v in parse_qsl(u.query,keep_blank_values=True)
            if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid')]
    return u._replace(scheme='https',netloc=u.netloc.lower(),query=urlencode(args),fragment='').geturl()

def read(client,url,hosts=None):
    for _ in range(5):
        with client.stream('GET',url) as response:
            if response.is_redirect:
                url = urljoin(url,response.headers['location'])
                if hosts is not None:
                    url = direct(url,hosts)
                elif url.startswith('http://'):
                    url = 'https://' + url[7:]
                elif not url.startswith('https://'):
                    raise ValueError('insecure feed redirect')
                continue
            response.raise_for_status()
            buf = bytearray()
            for chunk in response.iter_bytes(65536):
                buf.extend(chunk)
                if hosts is not None and b'</title>' in buf.lower():
                    break
                if len(buf)>2097152:
                    raise ValueError('response too large')
            if hosts is not None:
                if 'html' not in response.headers.get('content-type','').lower():
                    raise ValueError('non HTML')
                title = re.search(rb'<title[^>]*>(.*?)</title>',buf,re.I|re.S)
                if not title or re.search(rb'not found|access denied|just a moment|captcha',title[1],re.I):
                    raise ValueError('invalid page title')
            return url,bytes(buf)
    raise ValueError('too many redirects')

def fetch(client,source):
    sid,name,url,hosts = source
    result = dict(source=name,parsed=0,rejected=0,duplicates=0,inserted=0,errors=[],status=None,
                  outside_window=0,filtered=[])
    items = []
    for attempt in range(2):
        try:
            feed = feedparser.parse(read(client,url)[1])
            if not feed.version or (feed.bozo and not feed.entries):
                raise ValueError('invalid feed')
            result['status']=200
            break
        except Exception as err:
            if not attempt and isinstance(err,httpx.TransportError):
                continue
            if isinstance(err,httpx.HTTPStatusError):
                result['status']=err.response.status_code
            result['errors'].append(str(err))
            return result,items
    result['parsed']=len(feed.entries)
    for entry in feed.entries:
        title = ' '.join(unescape(entry.get('title','')).split())
        dt = published(entry.get('published',''))
        if not fresh(dt,datetime.now(IST)):
            result['outside_window']+=1
            result['rejected']+=1
            continue
        summary=context(entry.get('summary',''))
        rating=rate(title,name,summary)
        if not rating.accepted:
            result['filtered'].append(dict(title=title,reason=rating.reasons[0]))
            result['rejected']+=1
            continue
        try:
            link = direct(entry.get('link',''),hosts)
            final,_ = read(client,link,hosts)
            items.append((entry.get('id') or None,link,final,title,int(dt.timestamp()),summary))
        except Exception as err:
            result['rejected']+=1
            result['errors'].append(f"{title}: {err}")
    return result,items

def save(db,sid,items,result,now):
    for guid,link,url,title,stamp,*extra in items:
        if not now-86400 < stamp <= now:
            result['rejected']+=1
            continue
        summary=extra[0] if extra else ''
        if db.execute("SELECT 1 FROM articles WHERE canonical_url=? OR (source_id=? AND guid=?)",
                      (url,sid,guid)).fetchone():
            if summary:
                db.execute("""UPDATE articles SET summary=? WHERE canonical_url=? AND source_id=?
                              AND (summary IS NULL OR summary='')""",(summary,url,sid))
            result['duplicates']+=1
            continue
        rating=rate(title,result['source'],summary)
        key=title_key(title)
        candidates=db.execute("""SELECT story_id,title_key FROM articles
            WHERE source_id<>? AND published_at>? AND published_at<=? AND score>0
            ORDER BY published_at, id""",(sid,now-86400,now))
        story=next((i for i,k in candidates if same_story(key,k)),None)
        if story is None:
            story=db.execute("INSERT INTO stories(topic,first_seen_at) VALUES(?,?)",
                             (rating.category,now)).lastrowid
        db.execute("""INSERT INTO articles(story_id,source_id,guid,original_url,canonical_url,
                    title,title_key,published_at,discovered_at,score,summary) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                   (story,sid,guid,link,url,title,key,stamp,now,rating.score,summary or None))
        result['inserted']+=1

def upgrade_scores(db):
    # Phase 2 used 1 for every imported row. Keep historical links, including exclusions.
    for aid,story,title,name,summary in db.execute("""SELECT a.id,a.story_id,a.title,s.name,a.summary
            FROM articles a JOIN sources s ON s.id=a.source_id WHERE score=1""").fetchall():
        rating=rate(title,name,summary or '')
        db.execute('UPDATE articles SET score=?,title_key=? WHERE id=?',
                   (rating.score,title_key(title),aid))
        db.execute('UPDATE stories SET topic=? WHERE id=?',(rating.category,story))

def ranked(db,now):
    groups={}
    for sid,name,title,url,stamp,summary in db.execute("""SELECT a.story_id,s.name,a.title,
        a.canonical_url,a.published_at,a.summary FROM articles a JOIN sources s ON s.id=a.source_id
        JOIN stories st ON st.id=a.story_id WHERE published_at>? AND published_at<=?
        AND st.sent_at IS NULL ORDER BY a.id""",(now-86400,now)):
        rating=rate(title,name,summary or '')
        if not rating.accepted:
            continue
        groups.setdefault(sid,[]).append(dict(source=name,title=title,url=url,
            published=datetime.fromtimestamp(stamp,IST).isoformat(),score=rating.score,
            category=rating.category,event=rating.event,reasons=rating.reasons))
    rows=[]
    for entries in groups.values():
        entries.sort(key=lambda r:(r['source'] in OFFICIAL,r['score'],r['published']),reverse=True)
        rows.append(dict(entries[0],also_covered_by=entries[1:]))
    return sorted(rows,key=lambda r:(r['score'],r['published']),reverse=True)

def collect(path=DB,transport=None):
    initialize(path)
    with closing(sqlite3.connect(path)) as db, httpx.Client(timeout=12,transport=transport) as client:
        db.execute('PRAGMA foreign_keys=ON')
        with db:
            db.execute("UPDATE sources SET enabled=0")
            for name,url in FEEDS.items():
                hosts = ['techcrunch.com','www.techcrunch.com'] if name=='TechCrunch' else [urlsplit(url).hostname]+EXTRA.get(name,[])
                db.execute("UPDATE sources SET enabled=0 WHERE name=? AND feed_url<>?",(name,url))
                db.execute("UPDATE sources SET enabled=1,allowed_hosts=? WHERE feed_url=?",
                           (json.dumps(hosts),url))
            sources = [(i,n,u,json.loads(h)) for i,n,u,h in db.execute(
                "SELECT id,name,feed_url,allowed_hosts FROM sources WHERE enabled=1") if u in FEEDS.values()]
        start=int(time.time())
        with ThreadPoolExecutor(3) as pool:
            batches=list(pool.map(lambda s: fetch(client,s),sources))
        now=int(time.time())
        with db:
            db.execute('BEGIN IMMEDIATE')
            upgrade_scores(db)
            # Manual run timestamps are distinct from future scheduled slot reservations.
            slot=start
            while db.execute("SELECT 1 FROM runs WHERE slot_at=?",(slot,)).fetchone():
                slot+=1
            rid=db.execute("INSERT INTO runs(slot_at,started_at,status) VALUES(?,?,'running')",
                           (slot,start)).lastrowid
            for (sid,*_), (r,items) in zip(sources,batches):
                save(db,sid,items,r,now)
                error=' | '.join(r['errors']) or None
                db.execute("INSERT INTO fetches VALUES(?,?,1,?,?,?,?)",
                           (rid,sid,r['status'],r['parsed'],r['rejected'],error))
                if error:
                    db.execute("UPDATE sources SET failure_count=failure_count+1 WHERE id=?",(sid,))
                else:
                    db.execute("UPDATE sources SET failure_count=0,last_ok_at=? WHERE id=?",(now,sid))
            ok=sum(not r['errors'] for r,_ in batches)
            status='complete' if ok==len(sources) else ('partial' if any(r['status']==200 for r,_ in batches) else 'failed')
            db.execute("UPDATE runs SET ended_at=?,status=? WHERE id=?",(now,status,rid))
        rows=ranked(db,now)
        return dict(run=rid,status=status,checked=datetime.fromtimestamp(now,IST).isoformat(),
                    sources=[r for r,_ in batches],articles=rows)

def report(data):
    (ROOT/'collection.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    html = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1">
    <title>SaaS &amp; software news</title><style>
    body{font:16px/1.55 system-ui;max-width:800px;margin:4% auto;padding:20px;color:#172d39;background:#fafbf9}
    h1{font: bold clamp(30px,6vw,46px)/1.2 Georgia;margin:10px 0}
    h2{font-size:21px;margin:9px 0}a{color:#153c50;text-decoration-thickness:1px;text-underline-offset:4px}
    article{border-top:1px solid #bccaca;padding:24px 0}b{color:#066c60;font-size:14px}
    small,details{color:#485b66;font-size:14px}summary{cursor:pointer}details{margin-top:12px}
    strong{float:right;background:#d9f3ed;color:#12594d;padding:2px 9px;border-radius:5px}
    header{border-top:5px solid #09665c;padding:20px 0}footer{border-top:2px solid #153c50}
    </style><header><b>LAST 24 HOURS &nbsp; / &nbsp; RANKED BRIEF</b><h1>SaaS &amp; software news</h1>"""
    checked=datetime.fromisoformat(data['checked']).strftime('%d %b %Y, %H:%M IST')
    html+=f"<small>{checked} · {len(data['articles'])} stories · {data['status']} coverage</small></header>"
    for row in data['articles']:
        stamp=datetime.fromisoformat(row['published']).strftime('%d %b, %H:%M IST')
        html+=f"""<article><strong>{row['score']} / 100</strong>
        <b>{escape(row['category'])} · {escape(row['event'])}</b>
        <h2><a href="{escape(row['url'])}">{escape(row['title'])}</a></h2>
        <small>{escape(row['source'])} · {stamp}</small>
        <details><summary>Why this score?</summary>{escape(' · '.join(row['reasons']))}</details>"""
        for alt in row['also_covered_by']:
            html+=f"""<small>Also reported by <a href="{escape(alt['url'])}">{escape(alt['source'])}</a></small> """
        html+="</article>"
    if not data['articles']:
        html+="<p>No qualifying articles found.</p>"
    html+="<footer><details><summary>Source checks and excluded headlines</summary>"
    for r in data['sources']:
        html+=f"<p><b>{escape(r['source'])}</b> · {r['parsed']} entries · {len(r['errors'])} errors</p>"
        for item in r['filtered']:
            html+=f"<p>{escape(item['title'])}<br><small>{escape(item['reason'])}</small></p>"
    html+="</details></footer></html>"
    (ROOT/'latest.html').write_text(html,encoding='utf-8')

if __name__=='__main__':
    data=collect()
    report(data)
    print(data['status'],len(data['articles']),'current articles')
    for r in data['sources']:
        print(r['source'],r['parsed'],r['inserted'],r['duplicates'],len(r['errors']))
    raise SystemExit(int(data['status']=='failed'))
