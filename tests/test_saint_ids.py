"""Self-check for the permanent ids. Offline. Run: ./.venv/bin/python -m tests.test_saint_ids"""

from __future__ import annotations

import os
import tempfile

from ortho.dataset import saint_ids


def assign(known, *families):
    """The ids, and everything known afterwards."""
    ids, new = saint_ids.assign(known, [list(f) for f in families])
    return ids, known + new


def test_first_run_and_again():
    ids, known = assign([], ["Q1", "Nicholas"], ["Q2", "George"], ["Pionius"])
    assert ids == ["s000001", "s000002", "s000003"]
    assert assign(known, ["Q1", "Nicholas"], ["Q2", "George"], ["Pionius"]) == (ids, known), "no new lines"
    assert assign(known, ["Pionius"], ["Q1", "Nicholas"])[0] == ["s000003", "s000001"], "order is free"


def test_new_names_keep_the_id():
    _, known = assign([], ["Pionius"])
    ids, known = assign(known, ["Q7", "Pionius"])
    assert ids == ["s000001"], "found on Wikidata later"
    assert assign(known, ["Q7", "Pionius of Smyrna"])[0] == ["s000001"], "renamed"


def test_joined_then_split():
    apart = (["Q1", "Ammon of Nitria"], ["Saint Amun"], ["Q3", "Other"])
    before, known = assign([], *apart)
    joined, known = assign(known, ["Q1", "Ammon of Nitria", "Saint Amun"], ["Q3", "Other"])
    assert joined == ["s000001", "s000003"]
    assert saint_ids.current(known)["s000002"]["merged_into"] == "s000001"
    again, known = assign(known, ["Q1", "Ammon of Nitria", "Saint Amun"], ["Q3", "Other"])
    assert again == joined
    split, known = assign(known, *apart)
    assert split == before, "each gets its own id back"
    assert "merged_into" not in saint_ids.current(known)["s000002"]
    assert assign(known, *apart) == (before, known), "and it settles"


def test_split_without_an_earlier_id():
    _, known = assign([], ["Q1", "Basil", "Basil of Ancyra"], ["Q2", "George"])
    ids, known = assign(known, ["Basil of Ancyra"], ["Q1", "Basil"], ["Q2", "George"])
    assert ids == ["s000003", "s000001", "s000002"], "the main one keeps it, whatever the order"
    assert assign(known, ["Basil of Ancyra"], ["Q1", "Basil"], ["Q2", "George"]) == (ids, known)


def test_numbers_are_never_reused():
    _, known = assign([], ["A"], ["B"])
    _, known = assign(known, ["A", "B"])
    assert assign(known, ["A", "B"], ["C"])[0] == ["s000001", "s000003"]
    _, known = assign([], ["A"], ["B"])
    assert assign(known, ["C"])[0] == ["s000003"], "nor those of saints that are gone"


def test_people_who_are_no_saints():
    _, known = assign([], ["Q1", "Nicholas"], ["Q2", "George"])
    ids, new = saint_ids.assign(known, [["Q9", "Origen"]], "p")
    assert ids == ["p000001"], "counted apart from the saints"
    known += new
    assert saint_ids.assign(known, [["Q9", "Origen"]])[0] == ["p000001"], "the id stays, whatever they become"
    assert assign(known, ["Q3", "Basil"])[0] == ["s000003"]
    # Entered as somebody else, then found to be a saint we have.
    joined, known = assign(known, ["Q1", "Nicholas", "Q9", "Origen"])
    assert joined == ["s000001"] and saint_ids.final(known, "p000001") == "s000001"


def test_file():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "ids.jsonl")
        assert saint_ids.load(path) == []
        lines = [{"id": "s000001", "keys": ["Q1", "Ж"]}]
        saint_ids.append(path, lines)
        saint_ids.append(path, [])
        saint_ids.append(path, [{"id": "s000002", "keys": ["B"], "merged_into": "s000001"}])
        assert saint_ids.load(path) == lines + [
            {"id": "s000002", "keys": ["B"], "merged_into": "s000001"}]
        with open(path, "rb") as fh:
            whole = fh.read()
        for cut in (b'{"id": "s0000', '{"id": "s000003", "keys": ["Ж'.encode()[:-1]):
            with open(path, "wb") as fh:
                fh.write(whole + cut)
            try:
                saint_ids.load(path)
            except ValueError as exc:
                assert "line 3" in str(exc), exc
            else:
                raise AssertionError("a damaged file must stop the run: it would hand out ids twice")


def test_works_have_their_own_file():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "ids.jsonl")
        ids, new = saint_ids.assign([], [["Q7", "orthodoxwiki:7"]], "w")
        assert ids == ["w000001"]
        saint_ids.append(path, new)
        assert saint_ids.load(path, "w") == new
        try:
            saint_ids.load(path)
        except ValueError as exc:
            assert "line 1" in str(exc)
        else:
            raise AssertionError("a work among the people")


def test_follows_merges_to_the_end():
    known = [{"id": "s000001", "keys": ["A"]}, {"id": "s000002", "keys": ["B"], "merged_into": "s000001"},
             {"id": "s000003", "keys": ["C"], "merged_into": "s000002"}]
    assert [saint_ids.final(known, f"s00000{n}") for n in (1, 2, 3, 9)] == ["s000001"] * 3 + ["s000009"]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("saint ids self-check OK")
