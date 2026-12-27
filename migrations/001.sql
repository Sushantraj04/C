-- Initial migration for a new database. Enable foreign_keys on every connection.
-- All timestamps use UTC Unix seconds. Apply only at user_version 0.
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA busy_timeout = 5000;
BEGIN IMMEDIATE;
CREATE TABLE sources (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, feed_url TEXT NOT NULL UNIQUE,
 allowed_hosts TEXT NOT NULL CHECK(json_valid(allowed_hosts) AND json_type(allowed_hosts)='array'),
 enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
 etag TEXT, last_modified TEXT, last_ok_at INTEGER,
 failure_count INTEGER NOT NULL DEFAULT 0 CHECK(failure_count>=0)
) STRICT;
CREATE TABLE runs (
 id INTEGER PRIMARY KEY, slot_at INTEGER NOT NULL UNIQUE,
 started_at INTEGER NOT NULL, ended_at INTEGER,
 status TEXT NOT NULL CHECK(status IN ('running','complete','partial','failed')), error TEXT
) STRICT;
CREATE TABLE fetches (
 run_id INTEGER NOT NULL REFERENCES runs, source_id INTEGER NOT NULL REFERENCES sources,
 attempt INTEGER NOT NULL CHECK(attempt>0), http_status INTEGER,
 parsed INTEGER NOT NULL DEFAULT 0, rejected INTEGER NOT NULL DEFAULT 0, error TEXT,
 PRIMARY KEY(run_id,source_id,attempt)
) STRICT;
CREATE TABLE stories (
 id INTEGER PRIMARY KEY, topic TEXT NOT NULL, first_seen_at INTEGER NOT NULL, sent_at INTEGER
) STRICT;
CREATE TABLE articles (
 id INTEGER PRIMARY KEY, story_id INTEGER NOT NULL REFERENCES stories,
 source_id INTEGER NOT NULL REFERENCES sources, guid TEXT,
 original_url TEXT NOT NULL CHECK(original_url LIKE 'https://%'),
 canonical_url TEXT NOT NULL UNIQUE, title TEXT NOT NULL, title_key TEXT NOT NULL,
 summary TEXT, published_at INTEGER NOT NULL, discovered_at INTEGER NOT NULL, score INTEGER NOT NULL,
 UNIQUE(source_id,guid), UNIQUE(id,story_id)
) STRICT;
CREATE TABLE digests (
 id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL UNIQUE REFERENCES runs,
 kind TEXT NOT NULL CHECK(kind IN ('news','quiet','outage')),
 rendered_at INTEGER NOT NULL, report_path TEXT NOT NULL
) STRICT;
CREATE TABLE digest_items (
 digest_id INTEGER NOT NULL REFERENCES digests, position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 10),
 article_id INTEGER NOT NULL, story_id INTEGER NOT NULL REFERENCES stories,
 PRIMARY KEY(digest_id,position), UNIQUE(digest_id,story_id),
 FOREIGN KEY(article_id,story_id) REFERENCES articles(id,story_id)
) STRICT;
CREATE TABLE outbox (
 id INTEGER PRIMARY KEY, digest_id INTEGER NOT NULL UNIQUE REFERENCES digests,
 message_id TEXT NOT NULL UNIQUE,
 state TEXT NOT NULL CHECK(state IN ('pending','submitting','accepted','unknown','failed')),
 attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0),
 next_attempt_at INTEGER, accepted_at INTEGER, last_error TEXT
) STRICT;
CREATE INDEX article_time_score ON articles(published_at,score);
CREATE INDEX article_story ON articles(story_id);
CREATE INDEX story_sent ON stories(sent_at);
CREATE INDEX delivery_due ON outbox(state,next_attempt_at);
CREATE INDEX item_story ON digest_items(story_id);
PRAGMA user_version = 1;
COMMIT;
