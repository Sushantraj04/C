"""Read the local news archive and render a portable dashboard."""
from contextlib import closing
from pathlib import Path
import json
import re
import sqlite3
import time

from ranking import OFFICIAL, rate

ROOT = Path(__file__).resolve().parent


def excerpt(raw):
    """Short, attributed extract. Never complete a truncated publisher sentence."""
    text = ' '.join((raw or '').split())
    text = re.split(r'\bThe post .+? appeared first on |Read more\s*[:…]|\[\s*\.{3}\s*\]', text, flags=re.I)[0].strip()
    text = text.rstrip(' :')
    if len(text) > 240:
        text = text[:237].rsplit(' ', 1)[0].rstrip('.,;:') + '…'
    return text


def opportunity(title, category, event):
    """Questions for readers to investigate, kept apart from publisher claims."""
    if event == 'Pricing':
        return 'Could a renewal tracker model the cost of these changes for teams on different plans?'
    if event in ('Funding', 'Acquisitions'):
        return 'Which integrations might customers need if the vendor expands or combines its products?'
    if event == 'Service changes':
        return 'Which customers would pay for a fallback workflow when this service changes?'
    if re.search(r'scanning|detectors', title, re.I):
        return 'Would engineering managers use a shared dashboard to track which repositories have adopted the new coverage?'
    if re.search(r'\blinux\b', title, re.I):
        return 'Could IT teams save time with a compatibility report before approving this release for their machines?'
    return {
        'SaaS': 'Which manual handoff between this product and a customer’s existing tools could an integration remove?',
        'Developer tools': 'Would team leads pay for a report showing which projects are ready for this change?',
        'Cloud': 'Could a cost comparison help teams decide whether to adopt this change?',
        'AI software': 'Could a small evaluation tool help teams compare quality and cost on their own tasks?',
    }.get(category, 'What would an IT administrator need to check before rolling out this change?')


def snapshot(path, now=None):
    now = int(time.time()) if now is None else now
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        briefs = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_briefs'").fetchone():
            briefs = [json.loads(row[0]) for row in db.execute(
                'SELECT payload FROM app_briefs ORDER BY slot DESC LIMIT 84')]
        run = db.execute("SELECT id,ended_at,status FROM runs WHERE ended_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        sources = [] if not run else [dict(s) for s in db.execute("""
            SELECT s.name, f.parsed, f.rejected, f.error FROM fetches f
            JOIN sources s ON s.id=f.source_id WHERE f.run_id=? ORDER BY s.name""", (run['id'],))]
        items = []
        for r in db.execute("""SELECT a.story_id, a.title, a.summary, a.published_at, a.canonical_url, s.name
                  FROM articles a JOIN sources s ON s.id=a.source_id
                  WHERE a.published_at<=? ORDER BY a.id""", (now,)):
            if not r['canonical_url'].startswith('https://'):
                continue
            rating = rate(r['title'], r['name'], r['summary'] or '')
            if rating.accepted:
                items.append(dict(story=r['story_id'], title=r['title'], source=r['name'],
                    url=r['canonical_url'], at=r['published_at'], summary=excerpt(r['summary']),
                    category=rating.category, event=rating.event, score=rating.score,
                    reasons=rating.reasons, official=r['name'] in OFFICIAL,
                    idea=opportunity(r['title'],rating.category,rating.event)))
    return dict(run=dict(run) if run else None, sources=sources, items=items, generated=now,briefs=briefs)


def page(data):
    payload = json.dumps(data,ensure_ascii=True).replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    return (ROOT/'templates/dashboard.html.in').read_text(encoding='utf-8').replace('__NEWS_DATA__', payload)


def export(path):
    html = page(snapshot(path))
    tmp = ROOT/'dashboard.tmp'
    tmp.write_text(html,encoding='utf-8')
    tmp.replace(ROOT/'dashboard.html')

