"""Two-hour Codex job. Only the connected mail provider can confirm delivery."""
import argparse
from contextlib import closing
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP
from html import escape
import json
import os
import sqlite3
import sys
import time

from collector import DB, ROOT, IST, collect, ranked, report
from briefing import excerpt

_recipient_file = ROOT / '.local' / 'recipient.txt'
RECIPIENT = os.getenv('NEWS_RECIPIENT') or (
    _recipient_file.read_text(encoding='utf-8').strip() if _recipient_file.exists() else ''
)


def window(now):
    dt = datetime.fromtimestamp(now, IST)
    return int(dt.replace(hour=dt.hour//2*2,minute=0,second=0,microsecond=0).timestamp())


def candidates(db, now):
    last = db.execute('SELECT id,status,ended_at FROM runs ORDER BY id DESC LIMIT 1').fetchone()
    if not last or last[1] not in ('complete','partial') or not 0 <= now-last[2] < 1800:
        raise ValueError('Collect feeds successfully within 30 minutes before preparing mail')
    run,status,_=last
    batch=dict(run=run,coverage=status,stories=[])
    if db.execute("""SELECT 1 FROM outbox o JOIN digests d ON d.id=o.digest_id
        WHERE o.state!='failed' AND d.rendered_at>=? AND d.rendered_at<?""",
        (window(now),window(now)+7200)).fetchone():
        batch['skip']='Already handled this two-hour slot'
        return batch
    for row in ranked(db,now):
        a,s,summary=db.execute('SELECT id,story_id,summary FROM articles WHERE canonical_url=?',
                               (row['url'],)).fetchone()
        if db.execute("""SELECT 1 FROM digest_items i JOIN outbox o ON o.digest_id=i.digest_id
                        WHERE i.story_id=? AND o.state!='failed'""",(s,)).fetchone():
            continue
        batch['stories'].append(dict(id=a,story=s,title=row['title'],url=row['url'],
                                source=row['source'],published=row['published'],score=row['score'],
                                evidence=excerpt(summary)))
        if len(batch['stories'])==5:
            break
    return batch


def render(batch, summaries, now):
    if not RECIPIENT:
        raise ValueError('Configure NEWS_RECIPIENT before rendering an email.')
    items=batch['stories']
    if not items or set(summaries)!={str(i['id']) for i in items}:
        raise ValueError('Provide one summary per current article ID or prepare again')
    date=datetime.fromtimestamp(now,IST).strftime('%d %b %Y, %H:%M IST')
    subject=f"SaaS & software news | {len(items)} new {'story' if len(items)==1 else 'stories'} | {date}"
    note='Last 24 hours · AI summaries based on publisher feeds'
    if batch['coverage']=='partial':
        note+=' · Some sources unavailable'
    lines=[note,'']
    html=['<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
          '<main style="max-width:680px;margin:30px auto;padding:18px;font:16px/1.55 Segoe UI,Arial;color:#153444">',
          '<div style="border-top:5px solid #057968;padding:16px 0;color:#056d60;font-weight:bold">SOFTWARE BRIEF &nbsp; / &nbsp; '+date+'</div>',
          f'<h1 style="font: bold 30px Georgia">SaaS &amp; software news</h1><p>{escape(note)}</p>']
    for n,item in enumerate(items,1):
        summary=summaries[str(item['id'])]
        if not isinstance(summary,str) or not 10<=len(summary.strip())<=450 or any(
                ch in summary.lower() for ch in ('http:', 'https:', 'www.', '\n','\r')):
            raise ValueError('Supply short single-paragraph AI summaries without links')
        stamp=datetime.fromisoformat(item['published']).strftime('%d %b, %H:%M IST')
        meta=f"{item['source']} · {stamp}"
        title=f"{n}. {item['title']}"
        lines.extend([title,meta,summary,item['url'],''])
        html.append(f"""<section style="border-top:1px solid #c9d8da;padding:14px 0">
        <small>{escape(meta)}</small><h2 style="margin:6px 0;font-size:20px">{escape(title)}</h2>
        <p>{escape(summary)}</p><a style="color:#056d60" href="{escape(item['url'])}">Read original article &#8599;</a></section>""")
    html.append('</main>')
    msg=EmailMessage(policy=SMTP)
    msg['To']=RECIPIENT
    msg['Subject']=subject
    msg.set_content('\n'.join(lines))
    msg.add_alternative('\n'.join(html),subtype='html')
    return msg


def reserve(db,batch,now):
    run=batch['run']
    existing=db.execute('SELECT id FROM digests WHERE run_id=?',(run,)).fetchone()
    if existing:
        raise ValueError('Run already used. Collect again.')
    did=db.execute("INSERT INTO digests(run_id,kind,rendered_at,report_path) VALUES(?,'news',?,?)",
                   (run,now,f'data/mail-{run}.eml')).lastrowid
    for n,row in enumerate(batch['stories'],1):
        db.execute('INSERT INTO digest_items VALUES(?,?,?,?)',(did,n,row['id'],row['story']))
    db.execute("""INSERT INTO outbox(digest_id,message_id,state,attempts)
                  VALUES(?,?,'submitting',1)""",(did,f'news-{run}@local.invalid'))


def finish(db,run,state,now):
    if state not in ('accepted','failed','unknown'):
        raise ValueError('Invalid delivery state')
    row=db.execute("""SELECT d.id FROM digests d JOIN outbox o ON d.id=o.digest_id
                   WHERE d.run_id=? AND o.state IN ('submitting','unknown')""",(run,)).fetchone()
    if not row:
        raise ValueError('No unsettled delivery for this run')
    db.execute("UPDATE outbox SET state=?,accepted_at=? WHERE digest_id=?",
               (state,now if state=='accepted' else None,row[0]))
    if state=='accepted':
        db.execute('UPDATE stories SET sent_at=? WHERE id IN (SELECT story_id FROM digest_items WHERE digest_id=?)',
                   (now,row[0]))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','inspect','preview','reserve','accepted','failed','unknown'])
    parser.add_argument('run',type=int,nargs='?')
    args=parser.parse_args()
    if args.action=='prepare':
        report(collect())
    with closing(sqlite3.connect(DB)) as db,db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        now=int(time.time())
        if args.action in ('accepted','failed','unknown'):
            finish(db,args.run,args.action,now)
            print(args.run,args.action)
            return
        batch=candidates(db,now)
        if args.action in ('prepare','inspect'):
            print(json.dumps(batch))
            return
        if args.run!=batch['run']:
            raise ValueError('Run changed. Inspect before sending.')
        msg=render(batch,json.load(sys.stdin),now)
        if args.action=='reserve':
            reserve(db,batch,now)
            (ROOT/f'data/mail-{args.run}.eml').write_bytes(msg.as_bytes())
        else:
            (ROOT/'email-preview.eml').write_bytes(msg.as_bytes())
            (ROOT/'email-preview.html').write_text(msg.get_body(('html',)).get_content(),encoding='utf-8')
        print(json.dumps(dict(to=RECIPIENT,subject=str(msg['Subject']),body=msg.get_body(('plain',)).get_content())))


if __name__=='__main__':
    main()

