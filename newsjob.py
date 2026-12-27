import json, sqlite3, sys, tomllib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import feedparser, httpx

ROOT = Path(__file__).resolve().parent
IST = ZoneInfo("Asia/Kolkata")
FEEDS = tomllib.loads((ROOT/"sources.toml").read_text())["feeds"]

def initialize(path):
    path.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        if not db.execute("PRAGMA user_version").fetchone()[0]:
            db.executescript((ROOT/"migrations/001.sql").read_text())
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise RuntimeError("Unexpected schema version")
        for name, url in FEEDS.items():
            db.execute("""INSERT INTO sources(name,feed_url,allowed_hosts,enabled)
                        VALUES(?,?,?,0) ON CONFLICT(feed_url) DO NOTHING""",
                       (name,url,json.dumps([urlsplit(url).hostname])))
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Database integrity failed")
        print("Database OK",path,db.execute("SELECT count(*) FROM sources").fetchone()[0],"sources")

def published(raw):
    try:
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            dt = parsedate_to_datetime(raw)
        return dt.astimezone(IST) if dt.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None

def fresh(dt, now):
    return dt is not None and 0 <= (now-dt).total_seconds() < 86400

def probe(pair):
    name,url = pair
    try:
        data = bytearray()
        with httpx.stream("GET",url,follow_redirects=True,timeout=30) as r:
            r.raise_for_status()
            for chunk in r.iter_bytes():
                if len(data)+len(chunk)>2097152:
                    raise ValueError("oversize")
                data.extend(chunk)
        entries = feedparser.parse(bytes(data)).entries
        valid = [(published(e.get("published","")),e.link) for e in entries
                 if e.get("title") and e.get("link","").startswith("https://")]
        valid = [(d,u) for d,u in valid if d]
        now = datetime.now(IST)
        return dict(name=name,total=len(entries),usable=len(valid),
                    fresh=sum(fresh(d,now) for d,u in valid),
                    latest=max((d.isoformat() for d,u in valid),default=None),
                    example=max(valid)[1] if valid else None)
    except Exception as error:
        return dict(name=name,usable=0,error=str(error))

if __name__ == "__main__":
    initialize(ROOT/"data/news.db")
    if "--probe" in sys.argv:
        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(probe, FEEDS.items()))
        report = dict(checked=datetime.now(IST).isoformat(),feeds=results)
        (ROOT/"feed-check.json").write_text(json.dumps(report,indent=2))
        for row in results:
            print(row["name"],row["usable"],row.get("error",row["latest"] if "latest" in row else ""))
        sys.exit(0 if sum(bool(r["usable"]) for r in results)>=5 else 1)
