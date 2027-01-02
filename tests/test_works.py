"""Self-check for turning source records into works. Offline. Run: ./.venv/bin/python -m tests.test_works"""

from __future__ import annotations

import random

from ortho.review import curation
from ortho.books import works
from ortho.dataset.dataset import fact_key
from ortho.dataset.dataset_build import build
from tests.test_dataset import refuse
from tests.test_dataset_build import example, load
from tests.test_people import LIBANIUS, person, rec

NICHOLAS, EPHREM = "wikidata:Q1", person("wikidata:Q90", "Ephrem", saint=True)      # s000001 and s000006


def work(n, title, *by, **more):
    """An item of Wikidata, n its number."""
    return rec("wikidata", "work", {"ref": f"wikidata:Q{n}", "title": title, "by": [[b, "author"] for b in by], "is": "work", **more},
               f"https://www.wikidata.org/wiki/Q{n}")


def page(n, title, *same):
    """A page of OrthodoxWiki's Texts."""
    return rec("orthodoxwiki", "work", {"ref": f"orthodoxwiki:{n}", "title": title, "by": [], "same": list(same), "is": "work"},
               f"https://orthodoxwiki.org/{n}")


def holding(n, title, by, library_id="n1", *headings):
    return rec("loc.gov", "holding", {"ref": f"id.loc.gov:{n}", "title": title, "by": by, "author": library_id,
                                      "headings": list(headings)}, f"https://id.loc.gov/authorities/names/{library_id}")


def made(records, known=(), people=(), lines=(), **decisions):
    saints, claims, bios, given = example()
    b = build(saints, claims, bios, {**given, **decisions}, list(people), (), records, list(known), lines)
    load(b.records)
    return b


def titles(b):
    return {r["title"]: r["id"] for r in b.records if r["record"] == "work" and not r.get("merged_into")}


def facts(b, *kinds):
    return {fact_key(r): r for r in b.records if r["record"] in (kinds or (
        "authorship", "work_name", "work_date", "work_language", "work_kind"))}


def ids(b, work_id):
    return {(r["scheme"], r["value"]) for r in b.records if r["record"] == "work_external_id" and r["work"] == work_id}


def test_a_work():
    b = made([work(7, "The Ladder", NICHOLAS, names=[["Scala paradisi", "la"], ["The Ladder", "en"]], date="06XX", language="grc",
                   kinds=["treatise", "rule"])])
    assert titles(b) == {"The Ladder": "w000001"} and ids(b, "w000001") == {("wikidata", "Q7")}
    assert set(facts(b)) == {"authorship:w000001:s000001", "work_name:w000001:Scala paradisi", "work_date:w000001:06XX",
                             "work_language:w000001:grc", "work_kind:w000001:treatise", "work_kind:w000001:rule"}
    (e,), = (f["evidence"] for f in facts(b, "work_date").values())
    assert (e["source"], e["locator"], e["license"]) == ("wikidata", "https://www.wikidata.org/wiki/Q7", "CC0-1.0")
    assert b.new_works == [{"id": "w000001", "keys": ["Q7"]}] and not [x for x in b.new_ids if x["id"][0] == "w"]
    assert ("s000001", "wrote") in {(r["person"], r["reason"]) for r in b.records if r["record"] == "included_for"}


def test_plain_title():
    for a, b in (("The Ladder of Divine Ascent", "ladder of divine ascent."), ("De Incarnatione Verbi", "Incarnatione uerbi"),
                 ("On the Incarnation : being a treatise", "Incarnation"), ("Praktikós", "PRAKTIKOS"), ("An Apology", "Apology"),
                 ("De jejunio", "De ieiunio"), ("Who's rich?", "Whos rich")):
        assert works.plain_title(a) == works.plain_title(b) != "", (a, b)
    assert works.plain_title("Anabasis") != works.plain_title("Basis")
    assert works.plain_title("On") and works.plain_title("Лествица")


def test_two_of_one_title():
    """Review focus: Ephrem's two De paenitentia."""
    one, book = work(7, "De paenitentia", EPHREM["value"]["ref"]), holding(5, "De poenitentia", "wikidata:Q90", "n9", "Repentance")
    book["value"]["title"] = "De paenitentia."
    b = made([EPHREM, one, book])
    assert titles(b) == {"De paenitentia": "w000001"} and ("loc.gov", "5") in ids(b, "w000001")
    assert [(s, v, e["locator"]) for s, v, e in b.works.headings["w000001"]] == [
        ("lcsh", "Repentance", "https://id.loc.gov/resources/works/5")]
    b = made([EPHREM, one, work(8, "De paenitentia", "wikidata:Q90"), book])
    assert len([r for r in b.records if r["record"] == "work"]) == 2 and not b.works.headings
    assert len(b.report["two_titles"]) == 1 and "De paenitentia" in b.report["two_titles"][0]
    b = made([EPHREM, one, work(8, "De paenitentia", "wikidata:Q90"), book], b.new_works,
             **{"work:id.loc.gov:n9 paenitentia": {"is": "w000002"}})
    assert b.works.headings.keys() == {"w000002"} and not b.report["two_titles"] and not b.report["unused"], "somebody settled it"
    # Another author's book of that title says nothing about this one.
    b = made([EPHREM, one, holding(5, "De paenitentia", NICHOLAS)])
    assert len([r for r in b.records if r["record"] == "work"]) == 2


def test_twice_in_wikidata():
    a = work(42191419, "On the Incarnation", NICHOLAS, date="0330~", subjects=["wikidata:Q5"])
    b_ = work(107379798, "On the Incarnation", NICHOLAS, language="grc", names=[["De incarnatione", "la"]])
    b = made([a, b_])
    assert sorted(ids(b, "w000001") | ids(b, "w000002")) == [("wikidata", "Q107379798"), ("wikidata", "Q42191419")]
    known = b.new_works
    ruling = {"fact:work_name:w000002:De incarnatione": {"status": "rejected", "note": "Another book's."},
              "fact:work_level:w000002:first": {"record": {"record": "work_level", "work": "w000002", "level": "first", "evidence": [
                  {"source": "decisions", "locator": "x", "retrieved": "2027-01-01"}]}}}
    for joining in ({"work:wikidata:Q107379798": {"is": "w000001"}}, {"work:wikidata:Q42191419": {"is": "w000002"}}):
        b = made([a, b_], known, **joining, **ruling)
        assert titles(b) == {"On the Incarnation": "w000001"} and len(ids(b, "w000001")) == 2
        found = facts(b, "work_date", "work_language", "work_name", "work_level")
        assert set(found) == {"work_date:w000001:0330~", "work_language:w000001:grc", "work_name:w000001:De incarnatione",
                              "work_level:w000001:first"}
        assert found["work_name:w000001:De incarnatione"]["status"] == "rejected"
        assert found["work_level:w000001:first"]["status"] == "accepted" and not b.report["unused"]
        assert next(r for r in b.records if r.get("id") == "w000002")["merged_into"] == "w000001"
        assert b.works.work_of["wikidata:Q107379798"] == "w000001" == b.works.work_of["wikidata:Q42191419"]
        assert not made([a, b_], known + b.new_works, **joining).new_works, "and it settles"
        apart = made([a, b_], known + b.new_works)
        assert ids(apart, "w000002") == {("wikidata", "Q107379798")}, "taken back, each has its own id again"


def test_parts():
    whole, part, piece = work(7, "Library", NICHOLAS), work(8, "Library, book 1", NICHOLAS, part_of="wikidata:Q7"), work(
        9, "Book 1, chapter 1", NICHOLAS, part_of="wikidata:Q8")
    b = made([whole, part, piece])
    assert titles(b).keys() == {"Library"} and b.report["left_out"] == ["part: 2"]
    b = made([whole, part], **{"work:wikidata:Q8": {"new": True}})
    assert titles(b).keys() == {"Library", "Library, book 1"} and not b.report["unused"]
    assert titles(made([part])).keys() == {"Library, book 1"}, "we don't have the whole"
    assert titles(made([whole, part], **{"work:wikidata:Q7": {"nobook": True}})).keys() == {"Library, book 1"}
    assert titles(made([work(7, "Library", NICHOLAS, part_of="wikidata:Q8"), part])), "a circle takes nobody with it"


def test_what_is_no_book():
    b = made([work(n, f"T{n}", NICHOLAS, **{"is": what}) for n, what in enumerate(("edition", "edition", "bible", "song", "no_book"), 10)]
             + [work(20, "Commentary on John", NICHOLAS, kinds=["commentary"], subjects=["wikidata:Q36766"])])
    assert titles(b).keys() == {"Commentary on John"}
    assert b.report["left_out"] == ["bible: 1", "edition: 2", "no_book: 1", "song: 1"]
    assert [(s, v) for s, v, _ in b.works.headings[titles(b)["Commentary on John"]]] == [("wikidata", "Q36766")]
    b = made([work(7, "Letter", NICHOLAS)], **{"work:wikidata:Q7": {"nobook": True}})
    assert not titles(b) and b.report["left_out"] == ["a person said so: 1"] and not b.report["unused"]


def test_unknown_author():
    b = made([work(7, "Poems", "wikidata:Q555"), work(8, "Both", "wikidata:Q555", NICHOLAS)])
    assert titles(b).keys() == {"Both"} and b.report["no_author"] == ["Poems (wikidata:Q7)"]
    assert b.works.undecided == [{"ref": "wikidata:Q7", "title": "Poems", "url": "https://www.wikidata.org/wiki/Q7", "stranger": True}]
    hers = made([work(7, "Poems", "wikidata:Q555")], **{"work:wikidata:Q7": {"new": True}})
    assert titles(hers).keys() == {"Poems"} and not hers.works.undecided and not facts(hers, "authorship"), "the book without its author"
    assert set(facts(b, "authorship")) == {f"authorship:{titles(b)['Both']}:s000001"}
    assert titles(made([LIBANIUS, work(7, "Poems", "wikidata:Q100")])).keys() == {"Poems"}, "a teacher, by another source"


def test_doubted():
    b = made([rec("wikidata", "work", {"ref": "wikidata:Q7", "title": "Divine Names", "by": [[NICHOLAS, "attributed"]], "is": "work"})])
    assert [f["role"] for f in facts(b, "authorship").values()] == ["attributed"]


def test_only_the_library_has_them():
    books = [holding(1, "For the Life of the World", "wikidata:Q100", "n5", "Sacraments"), holding(2, "Great Lent", "wikidata:Q100", "n5"),
             holding(3, "For the life of the world : sacraments and Orthodoxy", "wikidata:Q100", "n5", "Liturgics")]
    b = made([LIBANIUS, *books])
    assert titles(b).keys() == {"For the Life of the World", "Great Lent"}
    world = titles(b)["For the Life of the World"]
    assert ids(b, world) == {("loc.gov", "1"), ("loc.gov", "3")} and [v for _, v, _ in b.works.headings[world]] == ["Sacraments", "Liturgics"]
    assert {k for line in b.new_works for k in line["keys"]} == {"id.loc.gov:n5 for the life of the world", "id.loc.gov:n5 great lent"}
    one = work(7, "Great Lent", "wikidata:Q100")
    assert titles(made([LIBANIUS, one, *books])).keys() == {"Great Lent"}, "Wikidata has some of theirs, and may have these"
    # Once they have an id they stay, also when Wikidata gets its first work of that writer.
    later = made([LIBANIUS, one, *books], b.new_works)
    assert titles(later) == titles(b) and ("wikidata", "Q7") in ids(later, titles(b)["Great Lent"])
    extra = made([LIBANIUS, one, *books], **{"work:id.loc.gov:n5 for the life of the world": {"new": True}})
    assert len(titles(extra)) == 2 and not extra.report["unused"]
    gone = made([LIBANIUS, *books], **{"work:id.loc.gov:n5 great lent": {"nobook": True}})
    assert titles(gone).keys() == {"For the Life of the World"}


def test_pages_of_texts():
    b = made([page(3, "The Way of a Pilgrim"), page(4, "Didache", "wikidata:Q50"), work(50, "Didache", names=[["Doctrina", "la"]]),
              page(5, "Festal Letters", "wikidata:Q7"), work(7, "Festal Letters", NICHOLAS)])
    assert titles(b).keys() == {"Festal Letters"} and [u["ref"] for u in b.works.undecided] == ["orthodoxwiki:4", "orthodoxwiki:3"]
    assert ids(b, "w000001") == {("wikidata", "Q7"), ("orthodoxwiki", "5")}
    said = {"work:orthodoxwiki:3": {"new": True}, "work:orthodoxwiki:4": {"nobook": True}}
    b = made([page(3, "The Way of a Pilgrim"), page(4, "Didache", "wikidata:Q50"), work(50, "Didache")], **said)
    assert titles(b).keys() == {"The Way of a Pilgrim"} and not b.works.undecided and not b.report["unused"]
    b = made([page(3, "Festal Letters of Nicholas"), work(7, "Festal Letters", NICHOLAS)], [{"id": "w000001", "keys": ["Q7"]}],
             **{"work:orthodoxwiki:3": {"is": "w000001"}})
    assert titles(b) == {"Festal Letters": "w000001"} and "work_name:w000001:Festal Letters of Nicholas" in facts(b)


def test_a_decision_beats_an_id():
    known = [{"id": "w000001", "keys": ["Q7"]}, {"id": "w000002", "keys": ["Q8"]}]
    records = [work(7, "One", NICHOLAS), work(8, "Two", NICHOLAS), page(5, "The Second", "wikidata:Q7")]
    b = made(records, known, **{"work:orthodoxwiki:5": {"is": "w000002"}})
    assert titles(b) == {"One": "w000001", "Two": "w000002"} and ("orthodoxwiki", "5") in ids(b, "w000002")


def test_nobook_takes_only_itself():
    records = [work(7, "One", NICHOLAS), work(8, "One again", NICHOLAS)]
    known = made(records).new_works
    b = made(records, known, **{"work:wikidata:Q7": {"nobook": True}, "work:wikidata:Q8": {"is": "w000001"}})
    assert titles(b).keys() == {"One again"} and not b.report["unused"]
    records = [page(5, "About One", "wikidata:Q7"), work(7, "One", NICHOLAS)]
    b = made(records, **{"work:orthodoxwiki:5": {"nobook": True}})
    assert ids(b, titles(b)["One"]) == {("wikidata", "Q7")} and not b.report["unused"], "the page goes, the work stays"
    b = made(records, **{"work:wikidata:Q7": {"nobook": True}})
    assert not titles(b) and [u["ref"] for u in b.works.undecided] == ["orthodoxwiki:5"]


def test_new_undoes_what_a_source_joined():
    records = [page(5, "Another One", "wikidata:Q7"), work(7, "One", NICHOLAS)]
    known = made(records).new_works
    b = made(records, known, **{"work:orthodoxwiki:5": {"new": True}})
    assert titles(b) == {"One": "w000001", "Another One": "w000002"} and not b.report["unused"]
    assert ids(b, "w000001") == {("wikidata", "Q7")} and ids(b, "w000002") == {("orthodoxwiki", "5")}
    # "Two books" about two items of Wikidata says nothing about the page of one of them.
    b = made([*records, work(8, "One", NICHOLAS)], **{"work:wikidata:Q7": {"new": True}})
    assert len(titles(b)) == 1 and not b.works.undecided and len({b.works.work_of[x] for x in ("wikidata:Q7", "orthodoxwiki:5")}) == 1
    # An item that is no work by itself, as nobody here wrote it, still tells about the page.
    b = made([page(5, "Didache", "wikidata:Q50"), work(50, "Didache", language="grc")], **{"work:orthodoxwiki:5": {"new": True}})
    assert ids(b, "w000001") == {("wikidata", "Q50"), ("orthodoxwiki", "5")} and "work_language:w000001:grc" in facts(b)


def test_two_people_with_one_library_id():
    """Wikidata has such mistakes. They mustn't stop the build."""
    b = made([LIBANIUS, EPHREM, holding(1, "Homilies", "wikidata:Q100", "n5"), holding(2, "Homilies", "wikidata:Q90", "n5")])
    assert len(titles(b)) == 1 and len(facts(b, "authorship")) == 2


def test_what_is_english():
    for title in ("The inner kingdom", "How are we saved?", "Bread in the wilderness", "The Orthodox church / Timothy Ware"):
        assert works.in_english(title), title
    for title in ("Pravoslavna crkva", "Ein Fastenbrief an den Allrussischen Patriarchen", "Dans le désert de Dieu", "Ultimate questions",
                  "Sobranie statei [The collected works]", "Путь of Russia", "Ho Hagios Grēgorios ho Palamas", ""):
        assert not works.in_english(title), title


def test_longer_titles():
    """Review focus: only whole words from the start, and two of them."""
    for a, b, same in (("prince caspian", "prince caspian the return to narnia", True), ("acts", "acts of loue", False),
                       ("how are we saued", "how are we saued today", True), ("the way", "the wayfarer", False), ("a b", "a c", False)):
        assert works.longer(a, b) == works.longer(b, a) == same, (a, b)


def lived(born, died, r):
    return {**r, "value": {**r["value"], "lived": [born, died]}}


def test_modern_writers_get_what_the_library_adds():
    known = work(7, "How Are We Saved?", "wikidata:Q100")
    def theirs(born, died, **decisions):
        return made([LIBANIUS, known, *(lived(born, died, holding(n, title, "wikidata:Q100", "n5")) for n, title in enumerate((
            "How are we saved? : the understanding of salvation", "The inner kingdom", "Pravoslavna crkva", "How are we saved today",
            "The inner kingdom and the outer", "The inner kingdom : volume 1"), 1))], **decisions)
    b = theirs(1934, 2022)
    assert set(titles(b)) == {"How Are We Saved?", "The inner kingdom"}
    assert ("loc.gov", "1") in ids(b, titles(b)["How Are We Saved?"]) and ("loc.gov", "6") in ids(b, titles(b)["The inner kingdom"])
    assert facts(b)[f"authorship:{titles(b)['The inner kingdom']}:p000001"]["status"] == "imported"
    assert "only the library has it: 3" in b.report["left_out"]
    assert set(titles(theirs(1934, None))) == set(titles(theirs(None, 1800))) == set(titles(b))
    for years in ((330, 379), (None, None), (1700, 1799), (1700, None)):
        assert set(titles(theirs(*years))) == {"How Are We Saved?"}, years
    assert "Pravoslavna crkva" in titles(theirs(1934, 2022, **{"work:id.loc.gov:n5 prauoslauna crkua": {"new": True}}))
    assert "The inner kingdom" not in titles(theirs(1934, 2022, **{"work:id.loc.gov:n5 inner kingdom": {"nobook": True}}))


def open_book(n, title, by, *headings, years=(1900, 1980), author="OL1A"):
    return rec("openlibrary.org", "holding", {"ref": f"openlibrary.org:OL{n}W", "title": title, "by": by, "author": author, "headings": list(headings),
                                              "lived": list(years)}, f"https://openlibrary.org/authors/{author}")


def test_open_library():
    ours = [work(7, "On Prayer", NICHOLAS), lived(1900, 1980, holding(1, "The Way of Peace", NICHOLAS))]
    theirs = [open_book(1, "On prayer.", NICHOLAS, "Prayer"), open_book(2, "The way of peace", NICHOLAS), open_book(3, "The Light of Day", NICHOLAS),
              open_book(4, "Licht", NICHOLAS), open_book(5, "The Way of Peace and War", NICHOLAS)]
    b = made(ours + theirs)
    assert [w["keys"][0] for w in b.new_works] == [w["keys"][0] for w in made(ours).new_works], "its books bring no work"
    ids = {(r["scheme"], r["value"]): r["work"] for r in b.records if r["record"] == "work_external_id"}
    assert ids["openlibrary.org", "OL1W"] == ids["wikidata", "Q7"] and ids["openlibrary.org", "OL2W"] == ids["loc.gov", "1"]
    assert not facts(b, "work_name"), "its spelling of a title is no other title"
    who = next(f for f in facts(b, "authorship").values() if f["work"] == ids["wikidata", "Q7"])
    assert [e["locator"] for e in who["evidence"]][-1] == "https://openlibrary.org/works/OL1W"
    lead, = b.works.leads
    assert (lead["ref"], lead["title"], lead["url"]) == ("openlibrary.org:OL1A light of day", "The Light of Day",
                                                       "https://openlibrary.org/works/OL3W")
    assert lead["person"] == who["person"]
    key = f"work:{lead['ref']}"
    b = made(ours + theirs, **{key: {"new": True}})
    assert not b.works.leads and "The Light of Day" in {r["title"] for r in b.records if r["record"] == "work"}
    assert not made(ours + theirs, **{key: {"nobook": True}}).works.leads
    assert not made([*ours, open_book(3, "The Light of Day", NICHOLAS, years=(300, 380))]).works.leads, "older writers' titles are mostly translations"
    twice = made([work(7, "On Prayer", NICHOLAS), work(8, "On Prayer", NICHOLAS), open_book(1, "On Prayer", NICHOLAS)])
    assert not [r for r in twice.records if r["record"] == "work_external_id" and r["scheme"] == "openlibrary.org"]


def test_open_library_and_others():
    def titled(b):
        return sorted(r["title"] for r in b.records if r["record"] == "work")
    day = "The Light of Day"
    key = "work:openlibrary.org:OL1A light of day"
    # One record by two of ours.
    both = [open_book(3, day, NICHOLAS), open_book(3, day, "wikidata:Q100", author="OL2A")]
    b = made([LIBANIUS, work(7, day, NICHOLAS), work(8, day, "wikidata:Q100"), *both])
    assert titled(b) == [day, day] and not any(r.get("scheme") == "openlibrary.org" for r in b.records), "which one, nobody knows"
    b = made([LIBANIUS, work(7, day, NICHOLAS), *both])
    assert titled(b) == [day] and not b.works.leads
    assert sorted(f["status"] for f in facts(b, "authorship").values()) == ["imported", "suggested"], "who wrote the foreword is an author there"
    b = made([LIBANIUS, *both])
    assert len({x["person"] for x in b.works.leads}) == 2 and not titled(b), "offered to each"
    assert titled(made([LIBANIUS, *both], **{f"work:{b.works.leads[1]['ref']}": {"new": True}})) == [day]
    # An id handed out doesn't let it in later: only a person does.
    one = made([work(7, "On Prayer", NICHOLAS), open_book(1, "On Prayer", NICHOLAS)])
    assert titled(made([work(7, "Concerning Prayer", NICHOLAS), open_book(1, "On Prayer", NICHOLAS)], one.new_works)) == ["Concerning Prayer"]
    added = made([work(7, "Letters", NICHOLAS), open_book(1, day, NICHOLAS)], **{key: {"new": True}})
    assert titled(added) == ["Letters", day]
    undone = made([work(7, "Letters", NICHOLAS), open_book(1, day, NICHOLAS)], added.new_works)
    assert titled(undone) == ["Letters"] and len(undone.works.leads) == 1
    # Added, and then the library has it too, or another record of his does.
    for other in (lived(1900, 1980, holding(5, day, NICHOLAS)), open_book(6, day, NICHOLAS, author="OL0A")):
        for known in ((), added.new_works):
            assert titled(made([work(7, "Letters", NICHOLAS), open_book(1, day, NICHOLAS), other], known, **{key: {"new": True}})) == ["Letters", day]


def test_what_was_left_out_stays_out():
    day, mine = "The Light of Day", lived(1900, 1980, holding(5, "The Light of Day", NICHOLAS))

    def there(*records, **decisions):
        b = made([work(7, "On Prayer", NICHOLAS), *records, mine, open_book(1, day, NICHOLAS)], **decisions)
        return day in {r["title"] for r in b.records if r["record"] == "work"} or bool(b.works.leads)
    assert there()
    assert not there(work(8, day, NICHOLAS), **{"work:wikidata:Q8": {"nobook": True}})
    assert not there(work(8, day, NICHOLAS, part_of="wikidata:Q7")) and not there(work(8, day, NICHOLAS, **{"is": "song"}))
    assert not there(**{"work:openlibrary.org:OL1A light of day": {"nobook": True}})
    assert not there(**{"work:id.loc.gov:n1 light of day": {"nobook": True}})


def reading(ref, title, at="https://ccel.org/a"):
    return rec("ccel.org", "reading", {"work": ref, "title": title, "read_at": at, "language": "en", "rights": "public_domain"}, at)


def test_where_to_read():
    one, two = work(7, "De incarnatione", NICHOLAS, names=[["On the Incarnation", "en"]]), work(8, "Against the Heathen", NICHOLAS)
    there = [reading("wikidata:Q7", "On the Incarnation. (De Incarnatione Verbi.)"), reading("wikidata:Q7", "Another Name", "https://ccel.org/b"),
             reading("wikidata:Q8", "Contra Gentes. (Against the Heathen.)", "https://ccel.org/c"), reading("wikidata:Q9", "Not here", "https://ccel.org/d")]
    b = made([one, two, *there])
    found = facts(b, "edition")
    assert {k: f["status"] for k, f in found.items()} == {"edition:w000001:https://ccel.org/a": "imported", "edition:w000001:https://ccel.org/b": "suggested",
                                                         "edition:w000002:https://ccel.org/c": "imported"}
    e = found["edition:w000001:https://ccel.org/a"]["evidence"][0]
    assert e["source"] == "ccel.org" and e["locator"] == "https://ccel.org/a"
    assert "can be read, but isn't here: 1" in b.report["left_out"] and b.new_works == made([one, two]).new_works
    b = made([one, two, *there], b.new_works, **{"work:wikidata:Q8": {"is": "w000001"}, "fact:edition:w000002:https://ccel.org/c": {"status": "accepted"}})
    assert facts(b, "edition")["edition:w000001:https://ccel.org/c"]["status"] == "accepted"


def test_the_list_of_places_to_read():
    """The committed file."""
    rows = works.readings()
    assert rows and len({r["locator"] for r in rows}) == len(rows)
    assert refuse(lambda: works.readings_of(['{"work": "wikidata:Q1", "title": "X", "read_at": "http://x", "language": "en", "rights": "public_domain", "checked": "2027-01-01"}']), "no https")
    assert refuse(lambda: works.readings_of(['{"work": "Q1"}']), "fields missing")


def test_order_is_free():
    records = [LIBANIUS, EPHREM, work(70, "A", NICHOLAS), work(8, "B", "wikidata:Q90"), work(9, "B", "wikidata:Q90", names=[["C", "la"]]),
               holding(1, "X", "wikidata:Q100", "n5"), holding(2, "X : y", "wikidata:Q100", "n5"), holding(3, "C", "wikidata:Q90", "n9", "H"),
               page(5, "A page", "wikidata:Q70")]
    first = made(records)
    for seed in range(5):
        random.Random(seed).shuffle(records)
        again = made(records)
        assert again.records == first.records and again.new_works == first.new_works


def test_decisions_are_checked():
    for good in ({"is": "w000001"}, {"new": True}, {"nobook": True}):
        curation.check("work:wikidata:Q1", good)
    curation.check("work:id.loc.gov:n5 great lent", {"new": True})
    for bad in ({}, {"is": "s000001"}, {"new": False}, {"is": "w000001", "new": True}, {"nobook": 1}):
        refuse(lambda: curation.check("work:wikidata:Q1", bad), str(bad))
    refuse(lambda: curation.check("work:ladder", {"new": True}), "no source")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("works self-check OK")
