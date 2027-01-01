"""The published data set's tables: open them, add records, check them.

A record is a dict: ``{"record": <table>, ...columns}``. Most are facts, which also
carry ``status``, ``note`` and ``evidence``. ``test_dataset.jsonl`` has real examples.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset")
with open(os.path.join(HERE, "lists.json"), encoding="utf-8") as _fh:
    LISTS = json.load(_fh)
# Which fixed list a column's values come from.
_LISTED = {("name", "kind"): "name_kind", ("life_event", "kind"): "life_event",
           ("veneration", "church"): "church", ("veneration", "title"): "type",
           ("observance", "church"): "church", ("observance", "occasion"): "occasion",
           ("classification", "type"): "type", ("link", "kind"): "link", ("role", "role"): "role", ("work_kind", "kind"): "work_kind"}
# Links that say the same in both directions.
UNDIRECTED = ("met", "companion", "spouse", "sibling")
# What makes each kind of fact itself. Two that agree on these are one fact.
FACTS = {"name": ("person", "text"), "life_event": ("person", "kind", "date"),
             "veneration": ("person", "church"), "commemoration_saint": ("commemoration", "person"),
             "observance": ("commemoration", "church", "day"), "classification": ("person", "type"),
             "link": ("person", "kind", "other_person"), "text": ("person", "kind", "language"),
             "role": ("person", "role", "office"), "gender": ("person", "value"),
             "depicts": ("icon", "person", "commemoration"),
             "authorship": ("work", "person"), "work_name": ("work", "text"), "work_date": ("work", "date"),
             "work_language": ("work", "language"), "work_kind": ("work", "kind"), "work_topic": ("work", "topic"),
             "work_level": ("work", "level"), "edition": ("work", "read_at")}
_PLAIN = ("source", "place", "person", "included_for", "group_member", "external_id", "commemoration", "icon",
          "work", "work_external_id", "topic", "topic_name", "topic_heading", "topic_link")

# The parts of EDTF used here: year, year-month, day, 03XX, 0304~, [..0787], [0283,0284], [0330..0333].
YEAR = r"-?\d{4}(-\d\d(-\d\d)?)?"
EDTF = re.compile(rf"^({YEAR}~?|-?\d\dXX|\[\.\.{YEAR}\]|\[{YEAR}(,|\.\.){YEAR}\])$")


def span(date: str) -> tuple:
    """(first, last) day an EDTF date can mean, as (year, month, day)."""
    def ends(part: str) -> tuple:
        m = re.fullmatch(r"(-?\d\d)XX|(-?\d{4})(?:-(\d\d)(?:-(\d\d))?)?~?", part)
        if m[1]:
            return (int(m[1]) * 100, 1, 1), (int(m[1]) * 100 + 99, 12, 31)
        year, month, day = int(m[2]), m[3] and int(m[3]), m[4] and int(m[4])
        return (year, month or 1, day or 1), (year, month or 12, day or 31)
    parts = [ends(p) if p else ((-10000, 1, 1),) for p in re.split(r"\.\.|,", date.strip("[]"))]
    return parts[0][0], parts[-1][-1]


def contains(vague: str, exact: str) -> bool:
    """Whether everything ``exact`` can mean is also meant by ``vague``."""
    (a, b), (x, y) = span(vague), span(exact)
    return a <= x and y <= b


DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def _valid_day(day: str, calendar) -> bool:
    m = re.fullmatch(r"(\d\d)-(\d\d)", day)
    if not m:
        return bool(re.fullmatch(r"pascha[+-]\d+", day))
    month, d = int(m[1]), int(m[2])
    return (1 <= month <= 13 and 1 <= d <= 30) if calendar == "coptic" else \
        1 <= month <= 12 and 1 <= d <= DAYS[month - 1]


def fact_key(record: dict) -> str:
    """A fact's id: readable, and the same in every release."""
    kind = record["record"]
    parts = [record.get(f) for f in FACTS[kind]]
    if kind == "life_event" and not parts[-1]:
        parts[-1] = record.get("place") or record.get("as_written") or "unknown"
    if kind == "text":
        parts.append(record["evidence"][0]["source"])
    if kind == "depicts":
        parts = [p for p in parts if p]             # a person or a feast
    if kind == "role" and not parts[-1]:
        parts.pop()                                 # a bishop, of we don't know where
    return ":".join([kind, *map(str, parts)])


# Facts that can turn out to be the same one, said differently. Not texts, whose evidence is
# where the words were copied from, nor calendar entries, which are what a calendar says.
COMBINABLE = ("name", "life_event", "veneration", "classification", "link")


def combinable(a: str, b: str) -> bool:
    """Whether two facts, by id, are of one kind and about one saint (and one event)."""
    x, y = a.split(":"), b.split(":")
    same = 3 if x[0] in ("life_event", "link") else 2
    return a != b and x[0] in COMBINABLE and x[:same] == y[:same]


def in_order(text: str) -> str:
    """A tie without a direction names the lower id first, also after an id in it changed."""
    return re.sub(rf"\blink:([sp]\d{{6}}):({'|'.join(UNDIRECTED)}):([sp]\d{{6}})$",
                  lambda m: "link:{}:{}:{}".format(min(m[1], m[3]), m[2], max(m[1], m[3])), text)


def moved(fact_id: str, saint: str) -> str:
    """The id a fact has once it is about ``saint`` instead."""
    return in_order(re.sub(r"(?<=:)[sp]\d{6}(?=:|$)", saint, fact_id, count=1))


# Not part of what a record says: how sure it is, where it's from, and whom it's about
# (the fact's id has that, and it changes when two saints are joined).
_UNSAID = {"record", "id", "sainthood", "sainthood_note", "merged_into", "person", "other_person", "work",
           "status", "note", "evidence"}


def digest(record: dict) -> str:
    """Short hash of what a record says, to notice when it says something else."""
    said = {k: v for k, v in record.items() if k not in _UNSAID and v is not None}
    text = json.dumps(said, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def create(path: str) -> sqlite3.Connection:
    """A new, empty data set. ``path`` must not exist yet."""
    conn = sqlite3.connect(path)
    with open(os.path.join(HERE, "schema.sql"), encoding="utf-8") as fh:
        conn.executescript(fh.read())
    for name, items in LISTS.items():
        for item in items:
            conn.execute("INSERT INTO list VALUES (?,?,?)",
                         (name, item, items[item] if isinstance(items, dict) else None))
    return conn


def add(conn: sqlite3.Connection, record: dict) -> None:
    """Add one record; ValueError if it can't be right."""
    r = dict(record)
    table = r.pop("record", None)
    if table not in FACTS and table not in _PLAIN:
        raise ValueError(f"unknown kind of record: {table!r}")
    try:
        if table in FACTS:
            evidence, status, note = r.pop("evidence", None), r.pop("status", None), r.pop("note", None)
            if not evidence:
                raise ValueError("a fact needs evidence")
            r["fact"] = fact_key(record)
            conn.execute("INSERT INTO fact VALUES (?,?,?)", (r["fact"], status, note))
            for e in evidence:
                conn.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?)", (
                    r["fact"], e["source"], e["locator"], e["retrieved"], e.get("supports", True),
                    e.get("license") or "unknown", e.get("attribution") or e["source"],
                    e.get("grade"), e.get("voice")))
        if table == "veneration":
            r["status"] = r.pop("veneration")       # "status" is the fact's
        if table == "group_member":
            r["person_group"] = r.pop("group")       # a word SQL keeps for itself
        for (where, column), name in _LISTED.items():
            if where == table and r.get(column) is not None and r[column] not in LISTS[name]:
                raise ValueError(f"{column} {r[column]!r} is not in the list {name!r}")
        for column in ("date", "glorified", "since", "until"):
            if r.get(column) and not EDTF.match(r[column]):
                raise ValueError(f"bad date {r[column]!r}")
        if table == "observance" and not _valid_day(r["day"], r.get("calendar")):
            raise ValueError(f"bad day {r['day']!r}")
        known = {c[1] for c in conn.execute(f"PRAGMA table_info({table})")}
        if not known.issuperset(r):
            raise ValueError(f"unknown field: {', '.join(sorted(set(r) - known))}")
        conn.execute(f"INSERT INTO {table} ({','.join(r)}) VALUES ({','.join('?' * len(r))})",
                     list(r.values()))
    except (sqlite3.Error, KeyError, ValueError) as exc:
        raise ValueError(f"{exc}\n  {json.dumps(record, ensure_ascii=False)[:300]}") from exc


# Saints kept by a church under the Eastern Orthodox umbrella, directly or as part of a group.
KEPT = """
WITH RECURSIVE eo(id) AS (SELECT 'eastern_orthodox' UNION
        SELECT l.id FROM list l JOIN eo ON l.parent = eo.id WHERE l.list = 'church'),
    direct(id) AS (
        SELECT cs.person FROM commemoration_saint cs JOIN fact f ON f.id = cs.fact
            JOIN observance o USING (commemoration) JOIN fact g ON g.id = o.fact
            WHERE o.church IN eo AND f.status IN ('imported', 'accepted') AND g.status IN ('imported', 'accepted')
        UNION SELECT v.person FROM veneration v JOIN fact f ON f.id = v.fact
            WHERE v.church IN eo AND v.status != 'not_venerated' AND f.status IN ('imported', 'accepted'))
SELECT id FROM direct UNION SELECT member FROM group_member WHERE person_group IN direct"""


# A saint, and the groups they belong to: what is kept for the group is kept for each member.
# CROSS JOIN: start from this saint, or SQLite reads every calendar entry for each of them.
MINE = """WITH mine(id) AS (SELECT :s UNION SELECT person_group FROM group_member WHERE member = :s) """


def flat(conn, saint_id: str) -> dict:
    """One saint as a single document, for people and apps that don't want tables."""
    def rows(sql):
        cur = conn.execute(sql, {"s": saint_id})
        return [{c[0]: v for c, v in zip(cur.description, row) if v is not None} for row in cur]
    return {
        **rows("SELECT id, kind, name, sainthood, sainthood_note FROM person WHERE id = :s")[0],
        "external_ids": rows("SELECT scheme, value FROM external_id WHERE person = :s ORDER BY scheme"),
        "names": rows("SELECT text, kind, language FROM name WHERE person = :s"),
        "types": [r["type"] for r in rows("SELECT type FROM classification WHERE person = :s")],
        "life": rows("SELECT e.kind, date, calendar, p.name place, f.status, f.note FROM life_event e "
                     "JOIN fact f ON f.id = e.fact LEFT JOIN place p ON p.id = e.place WHERE person = :s"),
        "gender": [r["value"] for r in rows("SELECT value FROM gender g JOIN fact f ON f.id = g.fact WHERE person = :s "
                                            "AND f.status IN ('imported', 'accepted')")],
        "roles": rows("SELECT role, office, since, until FROM role r JOIN fact f ON f.id = r.fact WHERE person = :s "
                      "AND f.status IN ('imported', 'accepted')"),
        "ties": rows("SELECT l.kind, l.person \"from\", l.other_person \"to\", p.name FROM link l JOIN fact f ON f.id = l.fact "
                     "JOIN person p ON p.id = iif(l.person = :s, l.other_person, l.person) "
                     "WHERE :s IN (l.person, l.other_person) AND f.status IN ('imported', 'accepted')"),
        "works": rows("SELECT w.id, w.title, a.role FROM authorship a JOIN fact f ON f.id = a.fact JOIN work w ON w.id = a.work "
                      "WHERE person = :s AND f.status IN ('imported', 'accepted') ORDER BY w.id"),
        # Keeping a saint's feast is venerating them, so observances count too.
        "venerated_by": rows(f"""{MINE} SELECT church, max(status) status, max(title) title, max(glorified) glorified
            FROM (SELECT church, v.status, title, glorified FROM mine CROSS JOIN veneration v ON person = mine.id
                      JOIN fact f ON f.id = v.fact WHERE f.status IN ('imported', 'accepted')
                  UNION ALL SELECT o.church, 'venerated', NULL, NULL FROM mine
                      CROSS JOIN commemoration_saint cs ON cs.person = mine.id JOIN observance o USING (commemoration)
                      JOIN fact f ON f.id = o.fact JOIN fact g ON g.id = cs.fact
                      WHERE f.status IN ('imported', 'accepted') AND g.status IN ('imported', 'accepted'))
            GROUP BY church"""),
        "feasts": rows(MINE + "SELECT c.title, o.day, o.occasion, o.if_before_pascha, o.calendar, "
                       "group_concat(o.church, ', ') kept_by "
                       "FROM mine CROSS JOIN commemoration_saint cs ON mine.id = cs.person JOIN commemoration c ON c.id = cs.commemoration "
                       "JOIN observance o ON o.commemoration = c.id "
                       "JOIN fact f ON f.id = o.fact JOIN fact g ON g.id = cs.fact "
                       "WHERE f.status IN ('imported', 'accepted') AND g.status IN ('imported', 'accepted') "
                       "GROUP BY c.id, o.day, o.occasion ORDER BY o.day"),
    }


def check(conn: sqlite3.Connection) -> None:
    """ValueError unless exactly the confirmed saints are kept by an Orthodox church, exactly
    they are included as venerated, and everything said of a joined work is said of the one it joined."""
    kept = {r[0] for r in conn.execute(KEPT)}
    wrong = [f"{name} ({id_}): {sainthood}, but {'' if id_ in kept else 'not '}kept"
             for id_, name, sainthood in conn.execute(
                 "SELECT id, name, sainthood FROM person WHERE merged_into IS NULL")
             if (sainthood == "confirmed") != (id_ in kept)]
    wrong += [f"{name} ({id_}): " + ("a saint, but not included as venerated" if sainthood == "confirmed"
                                     else "included as venerated, but no saint")
              for id_, name, sainthood, venerated in conn.execute(
                  "SELECT id, name, sainthood, EXISTS (SELECT 1 FROM included_for WHERE person = id "
                  "AND reason = 'venerated') FROM person WHERE merged_into IS NULL")
              if (sainthood == "confirmed") != venerated]
    wrong += [f"{a} {kind} {b}: said twice, once from each side; reject one" for a, kind, b in conn.execute(
        f"""SELECT x.person, x.kind, x.other_person FROM link x JOIN fact f ON f.id = x.fact
            JOIN link y ON y.person = x.other_person AND y.other_person = x.person AND y.kind = x.kind
            JOIN fact g ON g.id = y.fact WHERE x.person < y.person AND x.kind IN {UNDIRECTED}
            AND f.status NOT IN ('rejected', 'suggested') AND g.status NOT IN ('rejected', 'suggested')""")]
    for kind, fields in FACTS.items():
        if fields[0] == "work":
            wrong += [f"{fact}: {work} was joined to another work" for fact, work in conn.execute(
                f"SELECT fact, work FROM {kind} JOIN work ON work.id = work WHERE merged_into IS NOT NULL")]
    if wrong:
        raise ValueError("\n".join(wrong))
