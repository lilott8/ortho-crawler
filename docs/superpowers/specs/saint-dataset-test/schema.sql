-- Draft tables for 2026-12-30-saint-dataset-design.md, used to test the model. Not the app's.
PRAGMA foreign_keys = ON;

CREATE TABLE list (           -- every fixed list, as data
    list   TEXT NOT NULL,     -- 'church', 'occasion', 'type', ...
    id     TEXT NOT NULL,
    parent TEXT,
    PRIMARY KEY (list, id),
    FOREIGN KEY (list, parent) REFERENCES list(list, id)
);
CREATE TABLE saint (
    id         TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('person', 'group', 'angel')),
    name       TEXT NOT NULL,
    scope      TEXT NOT NULL CHECK (scope IN ('confirmed', 'candidate', 'out_of_scope')),
    scope_note TEXT
);
CREATE TABLE group_member (
    saint_group TEXT NOT NULL REFERENCES saint(id),
    member      TEXT NOT NULL REFERENCES saint(id),
    PRIMARY KEY (saint_group, member)
);
CREATE TABLE external_id (
    saint TEXT NOT NULL REFERENCES saint(id), scheme TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY (scheme, value)
);
CREATE TABLE place (id TEXT PRIMARY KEY, name TEXT NOT NULL, modern_country TEXT, wikidata TEXT UNIQUE);
CREATE TABLE commemoration (
    id     TEXT PRIMARY KEY,
    title  TEXT NOT NULL
);

CREATE TABLE fact (
    id     INTEGER PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('imported', 'accepted', 'disputed', 'rejected')),
    note   TEXT,
    CHECK (status != 'rejected' OR note IS NOT NULL)
);
CREATE TABLE evidence (
    fact      INTEGER NOT NULL REFERENCES fact(id),
    source    TEXT NOT NULL,
    locator   TEXT NOT NULL,
    retrieved TEXT NOT NULL,
    supports  INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (fact, locator)
);

CREATE TABLE name (
    fact INTEGER PRIMARY KEY REFERENCES fact(id), saint TEXT NOT NULL REFERENCES saint(id),
    text TEXT NOT NULL, kind TEXT NOT NULL, language TEXT,
    l TEXT NOT NULL DEFAULT 'name_kind', FOREIGN KEY (l, kind) REFERENCES list(list, id)
);
CREATE TABLE life_event (
    fact INTEGER PRIMARY KEY REFERENCES fact(id), saint TEXT NOT NULL REFERENCES saint(id),
    kind TEXT NOT NULL, date TEXT, calendar TEXT CHECK (calendar IN ('julian', 'gregorian')),
    place TEXT REFERENCES place(id), manner TEXT, as_written TEXT,
    l TEXT NOT NULL DEFAULT 'life_event', FOREIGN KEY (l, kind) REFERENCES list(list, id)
);
CREATE TABLE veneration (
    fact INTEGER PRIMARY KEY REFERENCES fact(id), saint TEXT NOT NULL REFERENCES saint(id),
    church TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('universal', 'local', 'venerated', 'not_venerated')),
    title TEXT, glorified TEXT,
    l TEXT NOT NULL DEFAULT 'church', lt TEXT NOT NULL DEFAULT 'type',
    FOREIGN KEY (l, church) REFERENCES list(list, id), FOREIGN KEY (lt, title) REFERENCES list(list, id)
);
CREATE TABLE commemoration_saint (    -- which saint an entry means is a judgement, so a fact
    fact INTEGER PRIMARY KEY REFERENCES fact(id),
    commemoration TEXT NOT NULL REFERENCES commemoration(id), saint TEXT NOT NULL REFERENCES saint(id)
);
CREATE TABLE observance (             -- who keeps it, when, and as what
    fact INTEGER PRIMARY KEY REFERENCES fact(id),
    commemoration TEXT NOT NULL REFERENCES commemoration(id),
    church TEXT NOT NULL, day TEXT NOT NULL, occasion TEXT NOT NULL,
    calendar TEXT NOT NULL DEFAULT 'church' CHECK (calendar IN ('church', 'coptic')),
    if_before_pascha TEXT,            -- 'pascha+1': the day it moves to
    l TEXT NOT NULL DEFAULT 'church', lo TEXT NOT NULL DEFAULT 'occasion',
    FOREIGN KEY (l, church) REFERENCES list(list, id), FOREIGN KEY (lo, occasion) REFERENCES list(list, id)
);
CREATE TABLE classification (
    fact INTEGER PRIMARY KEY REFERENCES fact(id), saint TEXT NOT NULL REFERENCES saint(id), type TEXT NOT NULL,
    l TEXT NOT NULL DEFAULT 'type', FOREIGN KEY (l, type) REFERENCES list(list, id)
);
CREATE TABLE relationship (
    fact INTEGER PRIMARY KEY REFERENCES fact(id), saint TEXT NOT NULL REFERENCES saint(id),
    kind TEXT NOT NULL CHECK (kind IN ('parent', 'spouse', 'sibling', 'teacher', 'companion')),
    other_saint TEXT NOT NULL REFERENCES saint(id)      -- saint is the <kind> of other_saint
);
