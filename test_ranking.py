import json
import sqlite3
from contextlib import closing
import pytest
import collector as app
from ranking import rate, same_story, title_key, context


@pytest.mark.parametrize("headline,category,event", [
    ("Slack adds more workflow integrations", "SaaS", "Product updates"),
    ("Salesforce buys Acme for $4 billion", "SaaS", "Acquisitions"),
    ("CRM startup raises $45M in Series B", "SaaS", "Funding"),
    ("Notion raises prices for enterprise teams", "SaaS", "Pricing"),
    ("AWS announces regional expansion", "Cloud", "Product updates"),
    ("Microsoft 365 suffers global outage", "SaaS", "Service changes"),
    ("ChatGPT launches team assistants", "AI software", "Product updates"),
    ("GitHub introduces new APIs", "Developer tools", "Product updates"),
    ("Kali Linux 2026.4 released with 5 new tools, GNOME 51", "Software", "Product updates"),
    ("Chrome patches three bugs", "Software", "Security updates"),
    ("Dropbox ends support for legacy clients", "SaaS", "Service changes"),
])
def test_business_events(headline,category,event):
    rating=rate(headline,"News")
    assert rating.accepted and (rating.category,rating.event)==(category,event)
    assert rating.score==sum(int(s.split('+')[-1]) for s in rating.reasons)


@pytest.mark.parametrize("headline", [
    "6 Windows 11 settings I changed in 2026",
    "Discuss: Is Windows 11 better than ever for PC gamers?",
    "Review of new Slack features", "GitHub weekly recap",
    "Opinion: a new era for SaaS", "How to upgrade your software",
    "New Windows 11 laptops launch", "Guide to Salesforce pricing",
    "Best deals for new software", "An airline raises $1B",
    "More news about Salesforce", "New electric car launches",
    "New chat app [Sponsored]", "AI startup funding predictions",
])
def test_low_value(headline):
    assert not rate(headline,'News').accepted


def test_summary_and_priority():
    desc=context('<p>Acme is a SaaS startup</p>')
    assert rate("Acme raises $20M","News",desc).category=="SaaS"
    assert not rate("Acme launches a bike","News",desc).accepted
    assert rate("Salesforce announces pricing","News").score > rate("Linux release","News").score


@pytest.mark.parametrize("a,b,match",[
    ("Slack launches Workflow Builder for teams","Slack unveils Workflow Builder for teams",True),
    ("Slack launches Workflow Builder for teams","Notion launches Workflow Builder for teams",False),
    ("GitHub adds more integrated code search options","GitHub officially adds more integrated code search options",True),
    ("New software","New software",False),
    ("Linux 6.8 released","Linux 6.9 released",False),
    ("CRM Acme raises $10M","CRM Acme raises $20M",False),
    ("Slack will add AI tools","Slack will not add AI tools",False),
    ("Zoom acquires Slack","Slack buys Zoom",False),
    ("CRM Acme raises $10M","CRM Acme raises €10M",False),
])
def test_similarity(a,b,match):
    assert same_story(title_key(a),title_key(b)) is match


def test_grouping_and_report(tmp_path,monkeypatch):
    monkeypatch.setattr(app,'ROOT',tmp_path)
    path=tmp_path/'db'
    app.initialize(path)
    with closing(sqlite3.connect(path)) as db,db:
        db.execute('pragma foreign_keys=on')
        ids=dict(db.execute("select name,id from sources"))
        now=1800000000
        for i,(name,title) in enumerate([
            ('The Verge','GitHub launches Actions 3.1 for teams'),
            ('GitHub Changelog','GitHub unveils Actions 3.1 for teams'),
            ('GitHub Changelog','GitHub unveils Actions 3.2 for teams'),
            ('TechCrunch','Slack pricing update for <teams>'),
        ]):
            url=f'https://example.test/{i}'
            app.save(db,ids[name],[(None,url,url,title,now-i,'')],dict(source=name,inserted=0),now)
        rows=app.ranked(db,now)
        assert len(rows)==3
        assert rows[0]['source']=='TechCrunch'
        assert rows[1]['source']=='GitHub Changelog'
        assert rows[1]['also_covered_by'][0]['source']=='The Verge'
        assert len(app.ranked(db,now+86400))==0
        assert db.execute('select count(*) from articles').fetchone()==(4,)
        assert db.execute('select count(*) from stories').fetchone()==(3,)
        assert db.execute('pragma foreign_key_check').fetchall()==[]
        app.report(dict(articles=rows,checked='2026-12-27T12:00:00+05:30',status='complete',sources=[]))
        html=(tmp_path/'latest.html').read_text(encoding='utf-8')
        assert '&lt;teams&gt;' in html and '<teams>' not in html
        assert 'Also reported by' in html and 'Why this score?' in html
        assert len(json.loads((tmp_path/'collection.json').read_text())['articles'])==3

