"""Self-check for finding who an OrthodoxWiki page is about. Offline. Run: ./.venv/bin/python -m tests.test_page_match"""

from __future__ import annotations

from ortho.saints.page_match import Finder, in_saint_category, row, sort_page

OURS = [row(name, days=days, about=about, qid=qid, id_=n) for n, (name, qid, days, about) in enumerate([
    ("Gerasimus of Cephalonia", "Q3761500", ["10-20"], "Greek saint, 1506-1579, patron of Cephalonia"),
    ("Anastasius Sinaita", "Q481413", ["04-20"], "Greek monk of Mount Sinai, died 700"),
    ("Hieromartyrs of Cherson: Basil, Ephraim, Eugene, Capito, Aetherius, Agathodorus, and Elpidius (4th c.)", None, ["03-07"], ""),
    ("Saint Nicholas", "Q1", ["12-06"], "Bishop of Myra, died 343")], 1)]
SAINTS = ["Category:Saints", "Category:Greek Saints"]


def page(title, content, categories=SAINTS, number=7):
    return {"pageid": number, "title": title, "content": content, "categories": categories}


CASES = [
    ("likely", "Gerasimos of Kephalonia", "'''Gerasimos of Kephalonia''' (1506-1579) was a monk. His feast day is [[October 20]].", SAINTS),
    ("possible", "Eugene of Cherson", "'''Eugene''' was a bishop of Cherson. The Church remembers him on [[March 7]].", SAINTS),
    ("new", "Mathurin of Larchant", "'''Mathurin''' was a priest in Gaul. His feast day is [[November 1]].", SAINTS),
    ("neither", "Relics", "'''Relics''' are the remains of saints.", ["Category:Church Life", "Category:Saints"]),
    ("neither", "List of Bulgarian saints", "* [[Clement of Ohrid]]", SAINTS),
    ("neither", "Nicholas (disambiguation)", "'''Nicholas''' may be:", SAINTS)]


def test_classes():
    finder = Finder(OURS)
    for want, title, content, categories in CASES:
        got = sort_page(page(title, content, categories), finder)
        assert got["class"] == want, (title, got)
        assert got["page"] == 7 and got["title"] == title
        assert bool(got["leads"]) == (want in ("likely", "possible")), got
    got = sort_page(page(*CASES[0][1:]), finder)
    assert got["leads"][0] == ["Gerasimus of Cephalonia", "similar name, feast 10-20"], got
    assert got["days"] == ["10-20"] and got["opening"].startswith("Gerasimos of Kephalonia")


def test_an_item_we_lack():
    """Wikidata says who the page is about, and it is none of ours: only a saint without an id is left."""
    got = sort_page(page(*CASES[0][1:]), Finder(OURS), "Q999")
    assert (got["class"], got["leads"], got["item"]) == ("new", [], "Q999")


def test_saint_categories():
    assert all(in_saint_category([c]) for c in ("Category:Saints", "Category:Greek Saints", "Category:Martyrs",
                                                "Category:Seventy Apostles"))
    assert not in_saint_category(["Category:Church Fathers", "Category:Theology"])


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("page_match self-check OK")
