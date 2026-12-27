# Briefly

Briefly is a local SaaS and software news dashboard. It checks publisher feeds, validates direct links and ranks articles from the last 24 hours. Browse the archive, save stories in your browser and switch between light and dark themes.

![Briefly dashboard on desktop](docs/desktop.jpg)

## Quick start on Windows

Install Python 3.12 and uv. In PowerShell, from the repository root, run

~~~powershell
uv sync --locked
uv run python collector.py
uv run python dashboard.py
~~~

Open [the dashboard](http://127.0.0.1:8765/) while the server is running. The first collection populates the archive. The Top stories section fills when an edition is published. The local database, mail configuration, generated reports and scheduled task are excluded from Git.

[Mobile preview](docs/mobile.jpg)

## In-app delivery

To automate the brief, configure a local Codex task to run the workflow below every two hours in the repository directory. Keep the laptop awake and online with Codex available. No Gmail connection is needed for in-app delivery.

**Open Dashboard.cmd** launches the local dashboard. Leave its terminal running for the browser to check for new editions every minute. The standalone dashboard.html is a snapshot. Reopen it after publication to see new editions. The edition selector lists the latest 84 editions, including quiet periods. The archive shows all eligible saved articles. Refresh feeds updates the archive without publishing an extra edition.

The automation calls `.\.venv\Scripts\python.exe -X utf8 app_digest.py prepare`, summarizes up to five unsent stories and passes the article ID to summary map as JSON on standard input to `app_digest.py publish RUN_ID`. The publisher validates the current list and time window, saves the edition and marks its stories delivered locally in one transaction. The automation also replies in this chat. A saved edition records local publication only. It cannot confirm a device notification or that a user read a message.

Run `.\.venv\Scripts\python.exe -X utf8 app_digest.py latest` to rebuild the dashboard from SQLite without fetching or posting again. Run `.\.venv\Scripts\python.exe -m pytest -q` for isolated checks, including simulated two-hour transitions.

## Previous email workflow (inactive)

The optional email workflow requires a Gmail connection and a recipient. Set the NEWS_RECIPIENT environment variable or put one address in the ignored .local/recipient.txt file. Email delivery is inactive by default.

Each run invokes `digest.py prepare` through the project interpreter. It collects feeds and selects up to five ranked, unsent stories strictly under 24 hours old. If nothing qualifies it skips mail. Codex turns publisher titles and feed excerpts into summaries and passes a JSON map keyed by article ID to `digest.py preview RUN_ID` via standard input. The HTML and EML preview files do not indicate a successful send.

The automation calls `digest.py reserve RUN_ID` with the same summaries immediately before sending through Gmail. Only a confirmed provider response permits `digest.py accepted RUN_ID`. A definite rejection is recorded as failed. Uncertain submissions remain blocked from automatic repeats. Check the sending account’s Sent folder before resolving any uncertain delivery. Provider acceptance alone cannot verify inbox placement.

To test locally without sending, use `.\.venv\Scripts\python.exe -m pytest -q`. To collect and list current candidates without reserving them, run `.\.venv\Scripts\python.exe digest.py prepare`.

## On-demand collection

In PowerShell from this directory run

    .\.venv\Scripts\python.exe collector.py

Open latest.html for the current 24-hour snapshot. collection.json contains per-source counts, errors, direct links and publication times. Each run refreshes both files. Earlier rows remain in data/news.db for deduplication. The report filters history by publication time at collection, so refresh before relying on a saved snapshot.

The collector uses sources.toml as its active list. Remove a feed from that file to pause collection. It checks publication times and publisher destinations, strips tracking parameters and uses title keywords for general feeds. Specialist feeds are included by default. Partial coverage means at least one feed or link check failed. Exit code 1 indicates a complete outage or execution failure. No messages are sent.

| Command | Purpose |
|---|---|
| `uv sync --locked` | Rebuild the environment if needed |
| `.\.venv\Scripts\python.exe newsjob.py` | Initialize or check data/news.db without deleting history |
| `.\.venv\Scripts\python.exe newsjob.py --probe` | Check all candidate feeds in sources.toml and replace feed-check.json |
| `.\.venv\Scripts\python.exe -m pytest -q` | Run offline tests with temporary data |
| `uv pip check` | Check installed package compatibility |

The probe counts entries with a title, HTTPS link and parseable original publication time with a timezone. Fresh means under 24 hours old at inspection and excludes future times. A feed can be usable on a quiet day with zero fresh items. The probe succeeds when at least five feeds have usable entries. Example URLs illustrate the format and may be older than 24 hours. The probe does not verify article pages or rights for redistribution.

The legacy --probe diagnostic only counts raw HTTPS feed links. Use collector.py for collection and current results. There is no second Windows scheduled task.

## Reading the ranked report

Open **Why this score?** under a headline to see the points behind it. The score expresses editorial priority, not statistical confidence. Adjust the English keyword rules in ranking.py. The cutoff is 45 points.

| Signal | Points |
|---|---:|
| SaaS | 55 |
| Developer tools, AI software or cloud | 45 |
| General software | 30 |
| Software identified only in the feed description for a business or service change | 25 |
| Funding, pricing or acquisition | +30 |
| Service change | +25 |
| Product or security update | +20 |
| Other update from a specialist publisher | +10 |
| Specialist publisher bonus | +10 |

One category and one event contribute to each score. Ties favor newer stories. Editorial and shopping patterns take precedence. The source checks section lists current headlines excluded by the rules. The original Phase 2 rows remain in SQLite with refreshed scores. New filtered entries are only shown in the diagnostic output.

Repeated canonical links or source identifiers are skipped. Similar headlines from different publishers retain separate article rows under a shared story. Matching requires at least three distinct normalized terms, at least 85% token overlap and the same ordered core words. The report prefers an original publisher link, with extra links under **Also reported by**. Different versions, numbers, and differently worded announcements can remain separate. The collector does not infer equivalence from full article text.

