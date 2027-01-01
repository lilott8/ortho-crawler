"""Self-check for our topics and for finding them. Offline. Run: ./.venv/bin/python test_topics.py"""

from __future__ import annotations

import json
import os
import tempfile

import curation
import topics
from dataset import HERE, digest
from test_dataset import refuse
from test_people import LIBANIUS
from test_works import NICHOLAS, holding, made as works_made, titles, work


def topic(n, name, *wordings, title_words=(), headings=(), **more):
    return {"id": f"t{n:06d}", "name": name, "meaning": "What it is.", "wordings": list(wordings), "title_words": list(title_words),
            "headings": list(headings), "broader": [], "related": [], "caution": [], "article": None, **more}


INCARNATION = topic(1, "Incarnation", "God become a man", headings=["lcsh:Incarnation", "wikidata:Q5"], title_words=["incarnatione"])
DOCTRINE = topic(2, "Orthodox teaching", headings=["lcsh:Orthodox Eastern Church--Doctrines"])
FASTING = topic(3, "Fasting", "keep a fast", headings=["lcsh:Fasting"], title_words=["ieiunio"], related=["t000002"])
ICONS = topic(4, "Icons", "icon", "holy images", title_words=["icon"])
LIFE = topic(5, "Monastic life", headings=["lcsh:Monastic and religious life"], broader=["t000002"])
TEARS = topic(6, "Rich", "the rich", title_words=["rich", "tzirah"], caution=["t000003"])
GOD = topic(7, "God")
ALL = [INCARNATION, DOCTRINE, FASTING, ICONS, LIFE, TEARS, GOD]
YES = {f"topic:{t['id']}": {"status": "approved", "says": digest(t)} for t in ALL}


def made(records, decisions=YES, known=(), lines=ALL):
    return works_made(records, known, lines=lines, **decisions)


def about(b):
    return {(r["work"], r["topic"]): r for r in b.records if r["record"] == "work_topic"}


def test_of_heading():
    for heading, want in (
            ("Incarnation--Early works to 1800", "t000001"), ("Incarnation.", "t000001"), ("incarnation--History of doctrines--Early church, ca. 30-600", "t000001"),
            ("Orthodox Eastern Church--Doctrines.", "t000002"), ("Orthodox Eastern Church--Doctrines--History", "t000002"), ("wikidata:Q5", "t000001"),
            ("Monastic and religious life", "t000005"), ("Theology", None), ("Sermons, Greek", None), ("Orthodox Eastern Church", None),
            ("Monastic and religious life (Buddhism)", None), ("Gregory, of Nazianzus, Saint", None), ("Incarnation--Comparative studies", None),
            ("wikidata:Q55", None), ("Orthodox Eastern Church--Doctrines, Modern", None)):
        assert topics.of_heading(heading, ALL) == want, heading


def test_of_title():
    for title, want in (("De ieiunio", ["t000003"]), ("De jejunio", ["t000003"]), ("On Fasting", ["t000003"]), ("Chronicle", []), ("Lenin in Zurich", []),
                        ("Sefer Yetzirah", []), ("The Icon and the Incarnation", ["t000001", "t000004"]), ("Who Is the Rich Man?", ["t000006"])):
        assert topics.of_title([title], ALL) == want, title
    assert topics.of_title(["Untitled", "De incarnatione"], ALL) == ["t000001"]


def test_find():
    assert topics.find("Why did God become a man?", ALL) == ["t000001", "t000007"], "the longest wording first"
    assert topics.find("Why did a man become God?", ALL) == ["t000007"], "in order"
    assert topics.find("What do icons mean to the rich?", ALL) == ["t000006", "t000004"]
    assert topics.find("Who wrote the Chronicle?", ALL) == [] == topics.find("", ALL)


def test_what_a_book_is_about():
    b = made([LIBANIUS, work(7, "De incarnatione", NICHOLAS, subjects=["wikidata:Q5", "wikidata:Q6"]),
              work(8, "On Fasting", NICHOLAS), holding(3, "On the Incarnation", "wikidata:Q100", "n5", "Incarnation--Early works to 1800", "Theology")])
    ids, found = titles(b), about(b)
    assert {(k, r["status"], len(r["evidence"])) for k, r in found.items()} == {
        ((ids["De incarnatione"], "t000001"), "imported", 1), ((ids["On Fasting"], "t000003"), "suggested", 1),
        ((ids["On the Incarnation"], "t000001"), "imported", 1)}
    assert not any(r.get("depth") for r in found.values())
    # A heading and a title, from two places: one fact, which the heading decides.
    b = made([work(7, "De ieiunio", NICHOLAS), holding(3, "De jejunio", NICHOLAS, "n5", "Fasting")])
    (fact,) = about(b).values()
    assert fact["status"] == "imported" and {e["locator"] for e in fact["evidence"]} == {
        "https://id.loc.gov/resources/works/3", "https://www.wikidata.org/wiki/Q7"}
    assert made([LIBANIUS, holding(1, "A", "wikidata:Q100", "n5", "Theology", "Zeal"), holding(2, "B", "wikidata:Q100", "n5", "Theology."),
                 holding(3, "C", "wikidata:Q100", "n5", "Incarnation")]).report["no_topic"] == ["Theology: 2", "Zeal: 1"]
    assert not about(made([work(7, "The Rich", NICHOLAS, kinds=["other"])])), "a novel"


def test_only_approved_topics():
    records = [work(7, "De incarnatione", NICHOLAS, subjects=["wikidata:Q5"]), work(8, "On Fasting", NICHOLAS)]

    def there(b):
        return {r["id"] for r in b.records if r["record"] == "topic"}
    b = made(records)
    assert there(b) == {t["id"] for t in ALL} and not b.report["unused"]
    links = {(r["topic"], r["kind"], r["other_topic"]) for r in b.records if r["record"] == "topic_link"}
    assert links == {("t000003", "related", "t000002"), ("t000005", "broader", "t000002"), ("t000006", "caution", "t000003")}
    assert ("t000001", "wikidata", "Q5") in {(r["topic"], r["scheme"], r["value"]) for r in b.records if r["record"] == "topic_heading"}
    hand = {"fact:work_topic:w000001:t000001": {"record": {
        "record": "work_topic", "work": "w000001", "topic": "t000001", "depth": "main", "evidence": [
            {"source": "decisions", "locator": "x", "retrieved": "2027-01-01"}]}}}
    (fact,) = [f for k, f in about(made(records, {**YES, **hand}, b.new_works)).items() if k[1] == "t000001"]
    assert (fact["status"], fact["depth"], len(fact["evidence"])) == ("accepted", "main", 2)
    for lines, decisions in (([{**INCARNATION, "wordings": ["the Word became flesh"]}, *ALL[1:]], YES),
                             (ALL, {**YES, "topic:t000001": {"status": "rejected", "says": digest(INCARNATION)}})):
        b = made(records, {**decisions, **hand}, b.new_works, lines)
        assert there(b) == {t["id"] for t in ALL[1:]} and {t for _, t in about(b)} == {"t000003"}
        assert not b.report["unused"], "what was said of it waits"
    b = made(records, {k: d for k, d in YES.items() if k != "topic:t000002"})
    assert not [r for r in b.records if r["record"] == "topic_link" and r["other_topic"] == "t000002"]
    assert made(records, {"topic:t000099": {"status": "approved", "says": "0" * 12}}).report["unused"] == ["topic:t000099"]


def test_decisions_are_checked():
    curation.check("topic:t000001", {"status": "approved", "says": "0123456789ab"})
    for key, bad in (("topic:x", {"status": "approved", "says": "0123456789ab"}), ("topic:t000001", {"status": "approved"}),
                     ("topic:t000001", {"status": "maybe", "says": "0123456789ab"})):
        refuse(lambda: curation.check(key, bad), str(bad))


def test_the_file():
    lines = topics.load(os.path.join(HERE, "topics.jsonl"))
    assert len(lines) >= 20

    def load(*lines):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as fh:
            fh.writelines(json.dumps(t) + "\n" for t in lines)
            fh.flush()
            return topics.load(fh.name)
    assert load(*ALL) == ALL
    a, b = topic(1, "A"), topic(2, "B")
    for bad, why in (
            ([b, a], "in order"), ([a, a], "in order"), ([{**a, "related": ["t000009"]}], "no topic t000009"), ([{**a, "related": ["t000001"]}], "itself"),
            ([a, {**b, "wordings": ["a"]}], "'a'"), ([{**a, "headings": ["lcsh:X"]}, {**b, "headings": ["lcsh:x."]}], "X"),
            ([{**a, "broader": ["t000002"]}, {**b, "broader": ["t000001"]}], "circle"), ([{**a, "meaning": "One. Two."}], "one sentence"),
            ([{**a, "meaning": "One"}], "one sentence"), ([{**a, "headings": ["X"]}], "lcsh: or wikidata:"), ([{**a, "colour": "red"}], "fields")):
        assert why.lower() in refuse(lambda: load(*bad), why).lower(), (why, refuse(lambda: load(*bad), why))


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("topics self-check OK")
