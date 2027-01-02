"""Self-check for our topics and for finding them. Offline. Run: ./.venv/bin/python -m tests.test_topics"""

from __future__ import annotations

import json
import os
import re
import tempfile

from ortho.review import curation
from ortho.books import topics
from ortho.dataset.dataset import HERE, digest
from tests.test_dataset import refuse
from tests.test_people import LIBANIUS
from tests.test_works import NICHOLAS, holding, made as works_made, open_book, titles, work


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
    b = made([work(7, "Letters", NICHOLAS), open_book(1, "Letters", NICHOLAS, "Fasting", "Cookery"), work(8, "Poems", NICHOLAS),
              holding(3, "Poems", NICHOLAS, "n5", "Fasting"), open_book(2, "Poems", NICHOLAS, "Fasting")])
    ids, found = titles(b), about(b)
    assert {(k, r["status"], len(r["evidence"])) for k, r in found.items()} == {
        ((ids["Letters"], "t000003"), "suggested", 1), ((ids["Poems"], "t000003"), "imported", 2)}
    assert not b.report["no_topic"], "its other subjects are no work for anybody"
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


def books_about(*rows, levels=(), names=()):
    """Records of works: (number, title, topic, status, depth)."""
    out = [{"record": "work", "id": f"w{n:06d}", "title": title} for n, title, *_ in {r[0]: r for r in rows}.values()]
    out += [{"record": "work_external_id", "work": f"w{n:06d}", "scheme": "wikidata", "value": f"Q{n}"} for n in {r[0] for r in rows}]
    out += [{"record": "work_topic", "work": f"w{n:06d}", "topic": t, "status": status, **({"depth": depth} if depth else {})}
            for n, _, t, status, depth in rows]
    return out + [{"record": "work_level", "work": f"w{n:06d}", "level": level, "status": "accepted"} for n, level in levels]


def test_books():
    one, two = "t000001", "t000003"
    records = books_about((1, "D", one, "imported", None), (2, "C", one, "imported", "part"), (3, "B", one, "imported", "main"), (4, "A", one, "accepted", None),
                          (5, "E", one, "imported", None), (6, "No", one, "suggested", "main"), (7, "Other", two, "accepted", "main"),
                          (1, "D", two, "suggested", None), levels=[(5, "first"), (2, "advanced"), (6, "first")])
    assert topics.books([one], records) == ["w000005", "w000004", "w000003", "w000002", "w000001"]
    assert topics.books([one, two], records)[:3] == ["w000005", "w000007", "w000004"]
    assert topics.books([], records) == []


def test_score():
    """Review focus: a question with "God" in it isn't answered by the topic God."""
    records = books_about((1, "On the Incarnation", "t000001", "imported", None), (1, "On the Incarnation", "t000007", "imported", None),
                          *((n, f"Book {n}", "t000003", "imported", None) for n in range(20, 31)), (40, "Tears", "t000006", "suggested", None))

    def asked(question, names, *books, **more):
        return {"question": question, "topics": names, "books": list(books), "approved": False, "held_out": False, **more}
    why = asked("Why did God become a man?", ["Incarnation"], "wikidata:Q1")
    got = topics.score([why], [GOD], records)
    assert (got.passed, got.of) == (0, 1) and got.rows[0]["found"] == ["God"]
    got = topics.score([why], ALL, records)
    assert (got.passed, got.of) == (1, 1) and got.rows[0]["book"] == 1 and not got.rows[0]["approved"]
    fast = asked("When do we keep a fast?", ["Fasting"], "wikidata:Q30")
    assert topics.score([fast], ALL, records).passed == 0, "in place 11"
    assert topics.score([{**fast, "books": ["wikidata:Q29"]}], ALL, records).passed == 1, "in place 10"
    rich = asked("And the rich?", ["Rich"], "wikidata:Q40")
    assert topics.score([rich], ALL, records).passed == 0, "only suggested"
    assert topics.score([rich], ALL, [{**r, "status": "accepted"} if r.get("status") == "suggested" else r for r in records]).passed == 1
    got = topics.score([why, {**why, "held_out": True}, {**fast, "held_out": True}], ALL, records)
    assert (got.passed, got.of) == (1, 1) and [r["passed"] for r in got.rows] == [True, True, False]
    assert topics.score([{**why, "books": ["wikidata:Q999"]}], ALL, records).rows[0]["book"] is None


def test_the_questions():
    lines = topics.questions(topics.load())
    assert len([q for q in lines if not q["held_out"]]) == 25

    def load(text):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as fh:
            fh.write(text)
            fh.flush()
            return topics.questions(ALL, fh.name)
    good = {"question": "Why?", "topics": [GOD["name"]], "books": ["wikidata:Q1", "orthodoxwiki:2", "id.loc.gov:3"], "approved": False, "held_out": True}
    assert load(json.dumps(good) + "\n\n") == [good]
    for bad, why in (({"topics": ["Nothing like it"]}, "no topic 'Nothing like it'"), ({"books": ["Q1"]}, "'Q1'"), ({"books": "wikidata:Q1"}, "books"),
                     ({"approved": "no"}, "approved"), ({"held_out": 0}, "held_out"), ({"question": " "}, "question"), ({"topics": []}, "topics"),
                     ({"books": [1]}, "books"), ({"more": 1}, "fields")):
        said = refuse(lambda: load(json.dumps(good) + "\n" + json.dumps({**good, **bad})), why)
        assert ".jsonl, line 2: " in said and why in said, said
    for text in ('{"question": ', "[1]", json.dumps({k: v for k, v in good.items() if k != "books"})):
        assert ", line 1: " in refuse(lambda: load(text), text)
    assert "nowhere.jsonl" in refuse(lambda: topics.questions(ALL, "/nowhere.jsonl"), "no file")
    assert ", line 1: " in refuse(lambda: topics.load(topics.QUESTIONS), "no topics") and "nowhere" in refuse(lambda: topics.load("/nowhere"), "")


def test_words_that_mean_something_else():
    lines = topics.load()
    names = {t["id"]: t["name"] for t in lines}
    for question, want in (("How do I find peace?", []), ("Who was Mary of Egypt?", []), ("How does prayer work?", ["Prayer"]), ("What did Pope Leo write?", []),
                           ("What is the work of a bishop?", ["Bishops"]), ("Who was Saint Sophia?", ["Saints"]), ("How fast can I read it?", []), ("Who was the Mother of God?", ["Theotokos", "God"])):
        assert [names[t] for t in topics.find(question, lines)] == want, (question, [names[t] for t in topics.find(question, lines)])
    for title in ("The Life of Mary of Egypt", "Pope Leo's letters", "Peace in our time", "His life and work", "Against Marcion", "Adversus Marcionem"):
        assert not topics.of_title([title], lines), (title, topics.of_title([title], lines))
    ids = {n: i for i, n in names.items()}
    assert lines[int(ids["Apokatastasis"][1:]) - 1]["caution"]


def test_decisions_are_checked():
    curation.check("topic:t000001", {"status": "approved", "says": "0123456789ab"})
    for key, bad in (("topic:x", {"status": "approved", "says": "0123456789ab"}), ("topic:t000001", {"status": "approved"}),
                     ("topic:t000001", {"status": "maybe", "says": "0123456789ab"})):
        refuse(lambda: curation.check(key, bad), str(bad))


def test_the_file():
    lines = topics.load(os.path.join(HERE, "topics.jsonl"))
    assert 100 <= len(lines) <= 150
    ids = {t["name"]: t["id"] for t in lines}
    assert {name for q in topics.questions(lines) for name in q["topics"]} <= ids.keys(), "every question has its topic"
    for name in ("Theoria", "Theosis"):
        assert ids["Prelest"] in lines[int(ids[name][1:]) - 1]["caution"], name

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
