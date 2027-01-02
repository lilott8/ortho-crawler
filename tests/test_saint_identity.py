"""Self-check for who is one saint once the decided pairs are carried out. Offline.
Run: ./.venv/bin/python -m tests.test_saint_identity
"""

from __future__ import annotations

from ortho.review.curation import DIFFERENT, SAME, pair_key
from ortho.saints.saint_identity import Identities


def row(id_, name, qid=None, merged_into=None):
    return {"id": id_, "canonical_name": name, "qid": qid, "merged_into": merged_into, "alt_names": [], "feast_day": []}


def pairs(*them):
    return {pair_key(a, b): {"status": status, "pair": [a, b]} for a, b, status in them}


def test_joining():
    rows = [row(1, "A", "Q1"), row(2, "B"), row(3, "C"), row(4, "D", "Q4")]
    who = Identities(rows, pairs(("B", "C", SAME), ("C", "Q1", SAME)))
    assert {who.main(x) for x in ("A", "Q1", "B", "C")} == {1} and who.main("D") == 4 and who.main("Nobody") is None
    assert not who.open("A", "C") and not who.open("B", "D") and not who.open("B", "Nobody")
    two = pairs(("A", "D", SAME))
    assert Identities(rows, two).join == [] and not Identities(rows, two).holds(*two.values()), "two Wikidata ids"
    assert Identities(rows, two).impossible and Identities(rows).impossible == []


def test_separating():
    """Decided, and the database still has them joined."""
    rows = [row(1, "A", "Q1"), row(2, "B", merged_into=1), row(3, "C")]
    apart = pairs(("B", "Q1", DIFFERENT))
    assert Identities(rows).main("B") == 1
    who = Identities(rows, apart)
    assert (who.main("B"), who.split, who.holds(*apart.values())) == (2, ["B"], True)
    assert not who.open("A", "B") and who.open("B", "C") and who.open("A", "C"), "what is said of B isn't said of A"
    who = Identities(rows, pairs(("B", "Q1", DIFFERENT), ("B", "C", SAME)))
    assert who.main("B") == who.main("C") != 1 and not who.open("C", "A"), "whoever B is joined to isn't A either"


def test_an_id_of_its_own():
    """Joined, and since then Wikidata turned out to have an item for it."""
    rows = [row(1, "A", "Q1"), row(2, "B", "Q2", merged_into=1)]
    assert (Identities(rows).main("B"), Identities(rows, {}).main("B")) == (1, 2)


if __name__ == "__main__":
    test_joining()
    test_separating()
    test_an_id_of_its_own()
    print("saint identity self-check OK")
