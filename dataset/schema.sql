-- The published data set: a file built from scratch by the `dataset` command, never the
-- crawl database, so there are no migrations and no Postgres version.
-- Design: docs/superpowers/specs/2026-12-30-saint-dataset-design.md
PRAGMA foreign_keys = ON;

CREATE TABLE list (           -- every fixed list, as data
    list   TEXT NOT NULL,     -- 'church', 'occasion', 'type', ...
    id     TEXT NOT NULL,
    parent TEXT,
    PRIMARY KEY (list, id),
    FOREIGN KEY (list, parent) REFERENCES list(list, id)
);
CREATE TABLE source (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    url         TEXT,
    license     TEXT NOT NULL CHECK (license != ''),     -- 'unknown' is an answer
    credit      TEXT NOT NULL CHECK (credit != ''),
    terms       TEXT,
    checked     TEXT,
    may_release TEXT NOT NULL CHECK (may_release IN ('yes', 'no', 'unknown')),
    show        INTEGER       -- 1: released although its license is unknown
);
CREATE TABLE person (
    id         TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('person', 'group', 'angel')),
    name       TEXT NOT NULL,
    sainthood      TEXT NOT NULL CHECK (sainthood IN ('confirmed', 'candidate', 'not_a_saint')),
    sainthood_note TEXT,
    merged_into TEXT REFERENCES person(id)      -- found to be the same as this saint; the id stays
);
CREATE TABLE included_for (           -- why somebody is in the data set; being a saint is one way
    person TEXT NOT NULL REFERENCES person(id),
    reason TEXT NOT NULL CHECK (reason IN ('venerated', 'wrote', 'shaped', 'linked')),
    PRIMARY KEY (person, reason)
);
CREATE TABLE group_member (
    person_group TEXT NOT NULL REFERENCES person(id),
    member      TEXT NOT NULL REFERENCES person(id),
    PRIMARY KEY (person_group, member)
);
CREATE TABLE external_id (
    person TEXT NOT NULL REFERENCES person(id), scheme TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY (scheme, value)
);
CREATE TABLE place (id TEXT PRIMARY KEY, name TEXT NOT NULL, modern_country TEXT, wikidata TEXT UNIQUE,
                    latitude REAL, longitude REAL);
CREATE TABLE commemoration (
    id     TEXT PRIMARY KEY,
    title  TEXT NOT NULL
);

CREATE TABLE fact (
    id     TEXT PRIMARY KEY,         -- says what it is about: 'name:s000001:Amos'
    status TEXT NOT NULL CHECK (status IN ('suggested', 'imported', 'accepted', 'disputed', 'rejected')),
    note   TEXT,
    CHECK (status != 'rejected' OR note IS NOT NULL)
);
CREATE TABLE evidence (
    fact      TEXT NOT NULL REFERENCES fact(id),
    source    TEXT NOT NULL REFERENCES source(id),
    locator   TEXT NOT NULL,
    retrieved TEXT NOT NULL,
    supports  INTEGER NOT NULL DEFAULT 1,
    license     TEXT NOT NULL CHECK (license != ''),      -- 'unknown' is an answer
    attribution TEXT NOT NULL CHECK (attribution != ''),
    grade     TEXT CHECK (grade IN ('documented', 'tradition', 'disputed')),
    voice     TEXT CHECK (voice IN ('source', 'author', 'editor')),
    PRIMARY KEY (fact, locator)
);

CREATE TABLE name (
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id),
    text TEXT NOT NULL, kind TEXT NOT NULL, language TEXT, script TEXT
);
CREATE TABLE life_event (
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id),
    kind TEXT NOT NULL, date TEXT, calendar TEXT CHECK (calendar IN ('julian', 'gregorian')),
    place TEXT REFERENCES place(id), manner TEXT, as_written TEXT
);
CREATE TABLE veneration (
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id),
    church TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('universal', 'local', 'venerated', 'not_venerated')),
    title TEXT, glorified TEXT
);
CREATE TABLE commemoration_saint (    -- which saint an entry means is a judgement, so a fact
    fact TEXT PRIMARY KEY REFERENCES fact(id),
    commemoration TEXT NOT NULL REFERENCES commemoration(id), person TEXT NOT NULL REFERENCES person(id)
);
CREATE TABLE observance (             -- who keeps it, when, and as what
    fact TEXT PRIMARY KEY REFERENCES fact(id),
    commemoration TEXT NOT NULL REFERENCES commemoration(id),
    church TEXT NOT NULL, day TEXT NOT NULL, occasion TEXT NOT NULL,
    calendar TEXT NOT NULL DEFAULT 'church' CHECK (calendar IN ('church', 'coptic')),
    if_before_pascha TEXT             -- 'pascha+1': the day it moves to
);
CREATE TABLE classification (
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id), type TEXT NOT NULL
);
CREATE TABLE link (                   -- from who gave to who received, so it runs forward in time
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id),
    kind TEXT NOT NULL,               -- read: person <kind> other_person
    other_person TEXT NOT NULL REFERENCES person(id), CHECK (person != other_person)
);
CREATE TABLE role (                   -- what somebody was or did
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id),
    role TEXT NOT NULL, office TEXT,  -- 'bishop', 'Bishop of York'
    since TEXT, until TEXT
);
CREATE TABLE gender (
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id),
    value TEXT NOT NULL CHECK (value IN ('female', 'male'))
);
CREATE TABLE text (
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id),
    kind TEXT NOT NULL CHECK (kind IN ('life', 'summary')), language TEXT NOT NULL,
    body TEXT NOT NULL CHECK (body != ''), license TEXT NOT NULL CHECK (license != ''),
    attribution TEXT NOT NULL CHECK (attribution != '')
);
CREATE TABLE icon (                   -- a picture we may show; the file itself isn't here
    id          TEXT PRIMARY KEY,     -- as in the app
    name        TEXT NOT NULL,
    title       TEXT,                 -- what its source calls it
    license     TEXT NOT NULL CHECK (license != ''),
    attribution TEXT NOT NULL CHECK (attribution != ''),
    url         TEXT NOT NULL,        -- the page to credit
    image       TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(id)
);
CREATE TABLE depicts (                -- somebody, or a feast
    fact TEXT PRIMARY KEY REFERENCES fact(id), icon TEXT NOT NULL REFERENCES icon(id),
    person TEXT REFERENCES person(id), commemoration TEXT REFERENCES commemoration(id),
    CHECK ((person IS NULL) != (commemoration IS NULL))
);

-- Books. A book is the work, not a printing or a translation.
CREATE TABLE work (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL CHECK (title != ''),
    merged_into TEXT REFERENCES work(id)        -- found to be the same as this one; the id stays
);
CREATE TABLE work_external_id (
    work TEXT NOT NULL REFERENCES work(id), scheme TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY (scheme, value)
);
CREATE TABLE topic (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, meaning TEXT NOT NULL);     -- our own list
CREATE TABLE topic_name (topic TEXT NOT NULL REFERENCES topic(id), text TEXT NOT NULL, PRIMARY KEY (topic, text));
CREATE TABLE topic_heading (          -- what others call it
    topic TEXT NOT NULL REFERENCES topic(id), scheme TEXT NOT NULL CHECK (scheme IN ('lcsh', 'wikidata')),
    value TEXT NOT NULL, PRIMARY KEY (scheme, value)
);
CREATE TABLE topic_link (             -- read: other_topic is broader than topic, or to be read with caution beside it
    topic TEXT NOT NULL REFERENCES topic(id), kind TEXT NOT NULL CHECK (kind IN ('broader', 'related', 'caution')),
    other_topic TEXT NOT NULL REFERENCES topic(id), PRIMARY KEY (topic, kind, other_topic), CHECK (topic != other_topic)
);
CREATE TABLE authorship (
    fact TEXT PRIMARY KEY REFERENCES fact(id), work TEXT NOT NULL REFERENCES work(id),
    person TEXT NOT NULL REFERENCES person(id), role TEXT NOT NULL CHECK (role IN ('author', 'attributed', 'compiler'))
);
CREATE TABLE work_name (fact TEXT PRIMARY KEY REFERENCES fact(id), work TEXT NOT NULL REFERENCES work(id),
                        text TEXT NOT NULL, language TEXT);
CREATE TABLE work_date (fact TEXT PRIMARY KEY REFERENCES fact(id), work TEXT NOT NULL REFERENCES work(id), date TEXT NOT NULL);
CREATE TABLE work_language (fact TEXT PRIMARY KEY REFERENCES fact(id), work TEXT NOT NULL REFERENCES work(id), language TEXT NOT NULL);
CREATE TABLE work_kind (fact TEXT PRIMARY KEY REFERENCES fact(id), work TEXT NOT NULL REFERENCES work(id), kind TEXT NOT NULL);
CREATE TABLE work_topic (
    fact TEXT PRIMARY KEY REFERENCES fact(id), work TEXT NOT NULL REFERENCES work(id),
    topic TEXT NOT NULL REFERENCES topic(id), depth TEXT CHECK (depth IN ('main', 'part'))
);
CREATE TABLE work_level (fact TEXT PRIMARY KEY REFERENCES fact(id), work TEXT NOT NULL REFERENCES work(id),
                         level TEXT NOT NULL CHECK (level IN ('first', 'further', 'advanced')));
CREATE TABLE edition (
    fact TEXT PRIMARY KEY REFERENCES fact(id), work TEXT NOT NULL REFERENCES work(id), title TEXT NOT NULL CHECK (title != ''),
    read_at TEXT NOT NULL CHECK (read_at LIKE 'https://%'), language TEXT,
    rights TEXT NOT NULL CHECK (rights IN ('public_domain', 'copyright', 'unknown'))
);

CREATE INDEX name_person ON name (person);
CREATE INDEX life_event_person ON life_event (person);
CREATE INDEX commemoration_saint_person ON commemoration_saint (person);
CREATE INDEX link_person ON link (person);
CREATE INDEX link_other_person ON link (other_person);
CREATE INDEX role_person ON role (person);
CREATE INDEX gender_person ON gender (person);
CREATE INDEX observance_commemoration ON observance (commemoration);
CREATE INDEX authorship_person ON authorship (person);
CREATE INDEX work_topic_topic ON work_topic (topic);
CREATE INDEX evidence_fact ON evidence (fact);
