"""Self-check for reading Open Library's monthly files (offline). Run: python3 -m tests.test_open_library"""
import gzip
import json
import os
import tempfile

from ortho.books import open_library as ol

OURS = {"wikidata:Q560628": {"ids": {"OL1A"}, "viaf": {"51"}, "lived": [1921, 1983]},        # Schmemann
        "wikidata:Q739371": {"ids": set(), "viaf": {"52"}, "lived": [1934, 2022]},            # Ware
        "wikidata:Q44024": {"ids": {"OL3A"}, "viaf": set(), "lived": [296, 373]}}             # Athanasius


def author(key, name="X", **more):
    return {"type": {"key": "/type/author"}, "key": f"/authors/{key}", "name": name, **more}


def book(key, title, *by, **more):
    return {"type": {"key": "/type/work"}, "key": f"/works/{key}", "title": title,
            "authors": [{"type": {"key": "/type/author_role"}, "author": {"key": f"/authors/{a}"}} for a in by], **more}


def write(folder, kind, records, date="2026-12-31", cut=0):
    path = os.path.join(folder, f"ol_dump_{kind}_{date}.txt.gz")
    text = "".join("\t".join([r["type"]["key"], r["key"], "1", "2020-01-01T00:00:00", json.dumps(r)]) + "\n" for r in records)
    data = gzip.compress(text.encode())
    with open(path, "wb") as fh:
        fh.write(data[:len(data) - cut])
    return path


def refused(do, words):
    try:
        do()
    except ValueError as exc:
        assert words in str(exc), exc
        return
    raise AssertionError(f"must be refused: {words}")


def test_whose():
    def whose(*records, people=OURS):
        return ol.whose(records, people)
    assert whose(author("OL1A"), author("OL9A")) == {"OL1A": "wikidata:Q560628"}
    assert whose(author("OL2A", remote_ids={"wikidata": "Q739371"})) == {"OL2A": "wikidata:Q739371"}, "their id for him"
    assert whose(author("OL2A", remote_ids={"viaf": "52"})) == {"OL2A": "wikidata:Q739371"}
    assert whose(author("OL1A", remote_ids={"viaf": "52"})) == {"OL1A": "wikidata:Q560628"}, "the surer one"
    assert not whose(author("OL1A", remote_ids={"wikidata": "Q739371"})), "two of ours"
    assert not whose(author("OL2A", "Kallistos Ware")), "never by a name"
    assert not whose(author("OL1A", birth_date="1850")) and not whose(author("OL1A", death_date="March 3, 1700")), "a namesake"
    assert whose(author("OL1A", birth_date="13 September 1921", death_date="c. 1985"))
    assert whose(author("OL3A", birth_date="ca. 295", death_date="373")), "years before 1000"
    assert not whose(author("OL1A", remote_ids={"wikidata": "Q999"})) and not whose(author("OL8A", remote_ids={"wikidata": "Q999", "viaf": "52"})), "somebody else, it says"
    assert whose(author("OL1A", birth_date="340 B.C."))
    assert whose(author("OL1A", birth_date="unknown", remote_ids=None))


def test_books():
    a = {"OL1A": "wikidata:Q560628", "OL2A": "wikidata:Q739371"}
    pages = ol.books([
        book("OL7W", "For the Life of the World", "OL1A", subjects=["Sacraments", "Orthodox Eastern Church."], description="Long and protected"),
        book("OL5W", "For the life of the world!", "OL1A", subjects=["Sacraments", "World"]),
        book("OL8W", "Together", "OL2A", "OL1A"), book("OL9W", "Not ours", "OL77A"), book("OL10W", "", "OL1A"), book("OL11W", "...", "OL1A"),
        {"type": {"key": "/type/work"}, "key": "/works/OL12W", "title": "Old form", "authors": [{"author": "/authors/OL1A"}, None]},
        {"type": {"key": "/type/work"}, "key": "/works/OL13W", "authors": [{"author": {"key": "/authors/OL1A"}}], "title": None}], a, OURS)
    one, two = (pages[f"https://openlibrary.org/authors/{x}"] for x in ("OL1A", "OL2A"))
    assert [(k, v["ref"], v["title"], v["headings"]) for k, v in one] == [
        ("holding", "openlibrary.org:OL5W", "For the life of the world!", ["Orthodox Eastern Church", "Sacraments", "World"]),
        ("holding", "openlibrary.org:OL8W", "Together", []), ("holding", "openlibrary.org:OL12W", "Old form", [])], one
    assert one[0][1]["by"] == "wikidata:Q560628" and one[0][1]["author"] == "OL1A" and one[0][1]["lived"] == [1921, 1983]
    assert [v["ref"] for _, v in two] == ["openlibrary.org:OL8W"] and two[0][1]["by"] == "wikidata:Q739371"
    assert "protected" not in json.dumps(pages)


def test_files():
    with tempfile.TemporaryDirectory() as d:
        refused(lambda: ol.newest(d, "authors"), "ol_dump_authors")
        refused(lambda: ol.newest(d + "/none", "authors"), "ol_dump_authors")
        write(d, "authors", [author("OL1A")], "2026-11-30")
        write(d, "authors", [author("OL1A")], "latest")
        path = write(d, "authors", [author(f"OL{n}A") for n in range(1, 3000)])
        assert ol.newest(d, "authors") == path
        assert len(list(ol.lines(path, "author", lambda line: b"OL7" in line))) == 111, "only lines asked for are read"
        refused(lambda: list(ol.lines(path, "work", bool)), "is not a file of works")
        refused(lambda: list(ol.lines(write(d, "works", [book(f"OL{n}W", str(n), "OL1A") for n in range(3000)], cut=300), "work", bool)), "ends early")
        empty = os.path.join(d, "ol_dump_works_2027-01-31.txt.gz")
        open(empty, "w").close()
        refused(lambda: list(ol.lines(empty, "work", bool)), "is not a file of works")
        with gzip.open(empty, "wt") as fh:
            fh.write("/type/work\t/works/OL1W\t1\tx\t{broken\n" + "/type/work\t/works/OL2W\t1\tx\t[]\n" + "half a line\n")
        assert not list(ol.lines(empty, "work", bool)), "a broken line is passed over"
        write(d, "authors", [author("OL1A"), author("OL9A")])
        write(d, "works", [book("OL7W", "For the Life of the World", "OL1A"), book("OL9W", "Else", "OL9A")], "2027-02-28")
        with gzip.open(os.path.join(d, "ol_dump_authors_2027-03-31.txt.gz"), "wt") as fh:
            fh.write("/type/author\t/authors/OL1A\t1\tx\t" + json.dumps(author("OL1A")) + "\nhalf a line\n")
        pages = ol.read(d, OURS)
        assert [v["ref"] for them in pages.values() for _, v in them] == ["openlibrary.org:OL7W"]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("open_library self-check OK")
