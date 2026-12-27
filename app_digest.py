"""Prepare ranked items for Codex and publish validated summaries into the app."""
import argparse
from contextlib import closing
from datetime import datetime
import json
import sqlite3
import sys
import time

from briefing import excerpt, export
from collector import DB, IST, collect, report, ranked
from digest import window


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS app_briefs(
        slot INTEGER PRIMARY KEY, run_id INTEGER UNIQUE NOT NULL REFERENCES runs(id),
        created INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload))) STRICT""")


def prepare(db, now):
    run = db.execute('SELECT id,status,ended_at FROM runs ORDER BY id DESC LIMIT 1').fetchone()
    if not run or run[1] not in ('complete','partial') or not 0 <= now-run[2] < 1800:
        raise ValueError('No recent successful feed collection. Run prepare again.')
    if db.execute('SELECT 1 FROM app_briefs WHERE slot=?',(window(now),)).fetchone():
        return {'already_published':True,'stories':[]}
    stories=[]
    for row in ranked(db, now)[:5]:
        aid,story,summary=db.execute('SELECT id,story_id,summary FROM articles WHERE canonical_url=?',
                                      (row['url'],)).fetchone()
        stories.append(dict(id=aid,story=story,title=row['title'],source=row['source'],url=row['url'],
            category=row['category'],score=row['score'],published=row['published'],evidence=excerpt(summary)))
    return dict(run=run[0],coverage=run[1],stories=stories)


def publish(db,now,run,summaries):
    batch=prepare(db,now)
    if batch.get('already_published'):
        return batch
    if batch['run']!=run or not isinstance(summaries,dict) or set(summaries)!={str(r['id']) for r in batch['stories']}:
        raise ValueError('Candidate list changed or summary IDs missing. Prepare again.')
    for item in batch['stories']:
        summary=summaries[str(item['id'])]
        if (not isinstance(summary,str) or not 10<=len(summary.strip())<=450
            or any(k in summary.lower() for k in ('http:', 'https:', 'www.', '\n','\r'))):
            raise ValueError('Each article needs one short plain-text summary without links.')
        item['summary']=summary.strip()
        del item['evidence']
    batch['checked']=datetime.fromtimestamp(now,IST).isoformat()
    db.execute('INSERT INTO app_briefs VALUES(?,?,?,?)',(window(now),run,now,json.dumps(batch)))
    db.executemany('UPDATE stories SET sent_at=? WHERE id=?',[(now,r['story']) for r in batch['stories']])
    return batch


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','inspect','publish','latest'])
    parser.add_argument('run',type=int,nargs='?')
    args=parser.parse_args()
    if args.action=='prepare':
        report(collect())
    summaries=json.load(sys.stdin) if args.action=='publish' else None
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        setup(db)
        now=int(time.time())
        if args.action=='latest':
            row=db.execute('SELECT payload FROM app_briefs ORDER BY slot DESC LIMIT 1').fetchone()
            result=json.loads(row[0]) if row else {}
        elif args.action=='publish':
            result=publish(db,now,args.run,summaries)
        else:
            result=prepare(db,now)
    if args.action in ('publish','latest'):
        export(DB)
    print(json.dumps(result))


if __name__=='__main__':
    main()

