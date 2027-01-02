"""Self-check for compare_saints. Offline. Run: ./.venv/bin/python -m tests.test_compare_saints"""

from ortho.dataset.compare_saints import (AGREE, CONFLICT, MAYBE, MISSING, NO_DAY, Row, compare, gap, read_days,
                            read_theirs, why_missing)
from ortho.saints.saint_names import build_saints


def theirs(name, days, century="", about="", aka=""):
    return dict(id=name, name=name, days=days, alt_names=[aka] if aka else [], century=century,
                about=about, sources="")


def ours(*rows):
    return build_saints([dict(id=i, canonical_name=name, feast_day=days, qid=qid, alt_names=[],
                              bio_text=None, description=None, merged_into=None)
                         for i, (name, days, qid) in enumerate(rows, 1)], {})


def one(t, *rows):
    return compare([t], ours(*rows))[0].result


assert read_days("Sep 7; Mar 12") == ["03-12", "09-07"]
assert read_days("Sunday of All Saints") == read_days("") == []

head = "Saint ID,Name,Also Known As,Feast Day(s),Century,Brief Life,Notes,Sources\n"
got = read_theirs((head + "OS-1,St. Sava,Sabbas; Rastko,Jan 14,13th,A life,,OCA\n").splitlines(True))
assert got[0]["alt_names"] == ["Sabbas", "Rastko"] and got[0]["days"] == ["01-14"]

rila = ("John of Rila", ["10-19"], "Q1")
assert one(theirs("Venerable John of Rila", ["08-18", "10-19"]), rila) == AGREE
assert one(theirs("Venerable John of Rila", ["08-18"]), rila) == CONFLICT
assert one(theirs("Venerable John of Rila", []), rila) == NO_DAY
assert one(theirs("Venerable John of Rila", ["11-01"]), rila) == CONFLICT       # 13 days
assert one(theirs("Saint Brendan of Clonfert", ["05-16"]), rila) == MISSING
# The same name centuries apart may be somebody else, but one century off is their rounding.
assert one(theirs("John of Rila", ["08-18"], century="19th"),
           ("John of Rila (946)", ["10-19"], None)) == MAYBE
assert one(theirs("Nicholas of Japan", ["02-03"], century="19th"),
           ("Nicholas of Japan (1912)", ["02-03"], "Q2")) == AGREE
# One of a couple, or the only one of a name: not missing, but not sure either.
assert one(theirs("Apostle Aquila of the Seventy", ["02-13"]),
           ("Holy Apostles and Martyrs Priscilla and Aquila", ["02-13"], None)) == MAYBE
assert one(theirs("Hieromartyr Telesphorus, Pope of Rome", ["01-05"]),
           ("Pope Telesphorus", ["01-02"], "Q3")) == MAYBE
# "New" on one side only doesn't make a conflict of one day.
assert one(theirs("Branko Dobrosavljevic the New Martyr", ["04-24"]),
           ("Branko Dobrosavljevic", ["04-24"], "Q4")) == AGREE
# Ours is already the one on the same day, so the other John isn't a conflict with him.
both = compare([theirs("John of Rila", ["10-19"]), theirs("John of Rila", ["03-03"])], ours(rila))
assert [r.result for r in both] == [AGREE, MAYBE]

assert gap(["11-12"], ["11-11", "10-12"]) == "next day"
assert gap(["10-10"], ["10-23"]) == "ours looks Julian"
assert gap(["07-18"], ["07-05"]) == "theirs looks Julian" and gap(["01-01"], []) == "unrelated"
row = Row("x", "x", ["03-05"], "", "OCA Synaxarion (oca.org)", MISSING, [])
assert why_missing(row, set()) == "OCA, day not read yet"
assert why_missing(row, {"03-05"}) == "OCA, day already read"
assert why_missing(row._replace(sources="Roman Martyrology"), set()) == "other source"
print("ok")
