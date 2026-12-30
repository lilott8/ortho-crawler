"""Loads the test saints into the draft tables and checks them.

Run: python3 check.py [name]     # with a name, also prints that saint's flat version
"""
import json, os, re, sqlite3, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
# The parts of EDTF used here: year, year-month, day, 03XX, 0304~, [..0787], [0283,0284], [0330..0333].
YEAR = r"-?\d{4}(-\d\d(-\d\d)?)?"
EDTF = re.compile(rf"^({YEAR}~?|-?\d\dXX|\[\.\.{YEAR}\]|\[{YEAR}(,|\.\.){YEAR}\])$")
DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def valid_day(day, calendar):
    m = re.fullmatch(r"(\d\d)-(\d\d)", day)
    if not m:
        return bool(re.fullmatch(r"pascha[+-]\d+", day))
    month, d = int(m[1]), int(m[2])
    return (1 <= month <= 13 and 1 <= d <= 30) if calendar == "coptic" else \
        1 <= month <= 12 and 1 <= d <= DAYS[month - 1]


def load():
    db = sqlite3.connect(":memory:")
    with open(os.path.join(HERE, "schema.sql"), encoding="utf-8") as fh:
        db.executescript(fh.read())
    with open(os.path.join(HERE, "lists.json"), encoding="utf-8") as fh:
        for name, items in json.load(fh).items():
            for item in items:
                db.execute("INSERT INTO list VALUES (?,?,?)",
                           (name, item, items[item] if isinstance(items, dict) else None))
    with open(os.path.join(HERE, "test_saints.jsonl"), encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            r = json.loads(line)
            table = r.pop("record")
            try:
                add(db, table, r)
            except Exception as exc:
                raise SystemExit(f"line {n}: {exc}\n  {line.strip()[:300]}")
    return db


def add(db, table, r):
    if "evidence" in r:
        evidence, status, note = r.pop("evidence"), r.pop("status"), r.pop("note", None)
        if not evidence:
            raise ValueError("a fact needs evidence")
        r["fact"] = db.execute("INSERT INTO fact (status, note) VALUES (?,?)", (status, note)).lastrowid
        for e in evidence:
            db.execute("INSERT INTO evidence VALUES (?,?,?,?,?)",
                       (r["fact"], e["source"], e["locator"], e["retrieved"], e.get("supports", True)))
    if table == "veneration":
        r["status"] = r.pop("veneration")
    if table == "group_member":
        r["saint_group"] = r.pop("group")
    for key in ("date", "glorified"):
        if r.get(key) and not EDTF.match(r[key]):
            raise ValueError(f"bad date {r[key]}")
    if table == "observance" and not valid_day(r["day"], r.get("calendar")):
        raise ValueError(f"bad day {r['day']}")
    db.execute(f"INSERT INTO {table} ({','.join(r)}) VALUES ({','.join('?' * len(r))})", list(r.values()))


# Saints kept by a church under the Eastern Orthodox umbrella, directly or as part of a group.
KEPT = """
WITH RECURSIVE eo(id) AS (SELECT 'eastern_orthodox' UNION
        SELECT l.id FROM list l JOIN eo ON l.parent = eo.id WHERE l.list = 'church'),
    direct(id) AS (
        SELECT cs.saint FROM commemoration_saint cs JOIN fact f ON f.id = cs.fact
            JOIN observance o USING (commemoration) JOIN fact g ON g.id = o.fact
            WHERE o.church IN eo AND f.status IN ('imported', 'accepted') AND g.status IN ('imported', 'accepted')
        UNION SELECT v.saint FROM veneration v JOIN fact f ON f.id = v.fact
            WHERE v.church IN eo AND v.status != 'not_venerated' AND f.status IN ('imported', 'accepted'))
SELECT id FROM direct UNION SELECT member FROM group_member WHERE saint_group IN direct"""


# A saint, and the groups they belong to: what is kept for the group is kept for each member.
MINE = """WITH mine(id) AS (SELECT :s UNION SELECT saint_group FROM group_member WHERE member = :s) """


def flat(db, saint):
    def rows(sql):
        cur = db.execute(sql, {"s": saint})
        return [{c[0]: v for c, v in zip(cur.description, row) if v is not None} for row in cur]
    return {
        **rows("SELECT id, kind, name, scope, scope_note FROM saint WHERE id = :s")[0],
        "names": rows("SELECT text, kind, language FROM name WHERE saint = :s"),
        "types": [r["type"] for r in rows("SELECT type FROM classification WHERE saint = :s")],
        "life": rows("SELECT e.kind, date, calendar, p.name place, f.status, f.note FROM life_event e "
                     "JOIN fact f ON f.id = e.fact LEFT JOIN place p ON p.id = e.place WHERE saint = :s"),
        # Keeping a saint's feast is venerating them, so observances count too.
        "venerated_by": rows(f"""{MINE} SELECT church, max(status) status, max(title) title, max(glorified) glorified
            FROM (SELECT church, v.status, title, glorified FROM veneration v JOIN mine ON saint = mine.id
                  UNION ALL SELECT o.church, 'venerated', NULL, NULL FROM observance o
                      JOIN commemoration_saint cs USING (commemoration) JOIN mine ON cs.saint = mine.id
                      JOIN fact f ON f.id = o.fact JOIN fact g ON g.id = cs.fact
                      WHERE f.status IN ('imported', 'accepted') AND g.status IN ('imported', 'accepted'))
            GROUP BY church"""),
        "feasts": rows(MINE + "SELECT c.title, o.day, o.occasion, o.if_before_pascha, o.calendar, "
                       "group_concat(o.church, ', ') kept_by "
                       "FROM commemoration_saint cs JOIN mine ON mine.id = cs.saint JOIN commemoration c ON c.id = cs.commemoration "
                       "JOIN observance o ON o.commemoration = c.id "
                       "GROUP BY c.id, o.day, o.occasion ORDER BY o.day"),
    }


def main():
    db = load()
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    kept = {r[0] for r in db.execute(KEPT)}
    for id_, name, scope in db.execute("SELECT id, name, scope FROM saint"):
        assert (scope == "confirmed") == (id_ in kept), f"{name}: {scope}, but kept={id_ in kept}"
    # An OCA page's address contains its day, so a mistyped feast shows up here.
    for day, loc in db.execute("SELECT o.day, e.locator FROM observance o JOIN evidence e USING (fact) "
                               "WHERE o.church = 'oca' AND e.source = 'oca.org' AND o.occasion != 'object'"):
        assert day.replace("-", "/") in loc, (day, loc)
    count = lambda t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
    print({t: count(t) for t in ("saint", "commemoration", "fact", "evidence")},
          dict(Counter(r[0] for r in db.execute("SELECT status FROM fact"))))
    if len(sys.argv) > 1:
        for (id_,) in db.execute("SELECT id FROM saint WHERE name LIKE ?", (f"%{sys.argv[1]}%",)).fetchall():
            print(json.dumps(flat(db, id_), ensure_ascii=False, indent=1))
    print("OK")


if __name__ == "__main__":
    main()
