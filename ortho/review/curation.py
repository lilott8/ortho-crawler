"""Every decision made by a person, one line each in ``decisions.jsonl``.

What to approve for the app, which names are one saint, and corrections of the
sources. The ones ``saints`` makes by itself (``saint_rule``) carry ``"auto": true``.

The file is committed and lives outside the database on purpose: the database can
be rebuilt from its sources, the decisions can't. Items are keyed by something
that survives a rebuild (Wikidata id, source address), never by row id.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from ortho.config import Corrections
from ortho.dataset.dataset import COMBINABLE, FACTS, LISTS, fact_key

APPROVED = "approved"
REJECTED = "rejected"
# Decisions on two names (``pair_key``), obeyed by ``dedupe``.
SAME = "same"
DIFFERENT = "different"


def saint_key(qid: str) -> str:
    return f"saint:{qid}"


def icon_key(uri: str) -> str:
    return "icon:" + hashlib.sha1(uri.encode("utf-8")).hexdigest()[:12]


def can_ship(saint: dict) -> bool:
    """Whether the app can show this ``Storage.export_saints`` row, once approved."""
    return bool(saint["qid"] and saint["bio_text"] and saint["bio_attribution"])


def pair_key(a: str, b: str) -> str:
    """For two saints, each given by QID, or by name if it has none."""
    return "pair:" + hashlib.sha1("\n".join(sorted((a, b))).encode("utf-8")).hexdigest()[:12]


def pairs(decisions: Dict[str, dict], status: str) -> List[Tuple[str, str]]:
    return [tuple(d["pair"]) for k, d in decisions.items()
            if k.startswith("pair:") and d["status"] == status]


def _status(*allowed):
    def check(ident: str, d: dict) -> None:
        if d.get("status") not in allowed:
            raise ValueError(f"status must be {' or '.join(allowed)}")
    return check


def _check_item(ident: str, d: dict) -> None:
    _status(APPROVED, REJECTED)(ident, d)
    if not (isinstance(d.get("name"), str) and d["name"].strip()):
        raise ValueError("a name is needed")


def _check_icon(ident: str, d: dict) -> None:
    _check_item(ident, d)
    if d["status"] == APPROVED and not isinstance(d.get("saints"), list):
        raise ValueError("an approved icon needs its list of saints")
    feasts = d.get("feasts", [])
    if not (isinstance(feasts, list) and all(re.fullmatch(r"c-[0-9a-f]{12}", str(f)) for f in feasts)):
        raise ValueError("feasts must be ids of calendar entries, like c-0123456789ab")
    if d.get("nobody", True) is not True or "nobody" in d and (feasts or d.get("saints")):
        raise ValueError("nobody is true, and then there are no saints and no feasts")


def has_page(icon: dict) -> bool:
    """Openverse icons carry their source page where a description would be."""
    return (icon["description"] or "").startswith(("http://", "https://"))


def _check_pair(ident: str, d: dict) -> None:
    _status(SAME, DIFFERENT)(ident, d)
    pair = d.get("pair")
    if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, str) for p in pair)):
        raise ValueError("a pair is two saints")
    if pair_key(*pair) != f"pair:{ident}":
        raise ValueError(f"the key of this pair is {pair_key(*pair)}")


def _is_day(value) -> bool:
    try:
        # 2000 was a leap year: February 29 is a feast day.
        return isinstance(value, str) and f"{date.fromisoformat(f'2000-{value}'):%m-%d}" == value
    except ValueError:
        return False


def _check_feast(ident: str, d: dict) -> None:
    if not _QID.fullmatch(ident):
        raise ValueError("a feast needs the saint's Wikidata id")
    lists = [d[k] for k in ("days", "remove") if k in d]
    if not any(lists):
        raise ValueError("a feast needs days or remove")
    for days in lists:
        if not (isinstance(days, list) and all(map(_is_day, days))):
            raise ValueError(f"not a list of MM-DD days: {days!r}")


def _check_qid(*also):
    def check(ident: str, d: dict) -> None:
        qid = d.get("qid")
        if not (isinstance(qid, str) and (_QID.fullmatch(qid) or qid in also)):
            raise ValueError(f"not a Wikidata id: {qid!r}")
    return check


def _check_owiki(ident: str, d: dict) -> None:
    """Whom an OrthodoxWiki page is about."""
    if len({"qid", "name", "new", "nobody"} & d.keys()) != 1:
        raise ValueError("say whom the page is about: qid, name, new: true, or nobody: true")
    if "qid" in d:
        _check_qid("none")(ident, d)
    elif "name" in d:
        if not (isinstance(d["name"], str) and d["name"].strip()):
            raise ValueError("a name is needed")
    elif d.get("new", d.get("nobody")) is not True:
        raise ValueError("new and nobody can only be true")


def _check_entry(ident: str, d: dict) -> None:
    saints = d.get("saints")
    if not (isinstance(saints, list) and all(_is_saint_id(s) for s in saints)):
        raise ValueError("an entry needs its list of saint ids, like s000001; it may be empty")
    if "occasion" in d and d["occasion"] not in LISTS["occasion"]:
        raise ValueError(f"unknown occasion: {d['occasion']!r}")


def _check_sainthood(ident: str, d: dict) -> None:
    if not _is_saint_id(ident):
        raise ValueError("sainthood needs a saint id, like s000001")
    if d.get("sainthood") not in ("candidate", "not_a_saint") or not d.get("note"):
        raise ValueError("sainthood must be candidate or not_a_saint, with a note; to confirm a "
                         "saint, add the fact that a church venerates them")


def _check_fact(ident: str, d: dict) -> None:
    if "moved_to" in d:
        if not _is_saint_id(d["moved_to"]) or ident.startswith("observance:") or "same_as" in d:
            raise ValueError("moved_to needs a saint id, and a fact that is about a saint")
    if "same_as" in d:
        other = d["same_as"]
        kind = ident.partition(":")[0]
        if not (isinstance(other, str) and kind in COMBINABLE and other.startswith(kind + ":")
                and other != ident):
            raise ValueError("same_as needs the id of another fact of the same kind")
    if "record" in d:
        r = d["record"]
        if not (isinstance(r, dict) and r.get("record") in FACTS and r["record"] != "depicts" and r.get("evidence")):
            raise ValueError("a new fact needs its kind of record and its evidence")
        if fact_key(r) != ident:
            raise ValueError(f"the key of this fact is fact:{fact_key(r)}")
        if r["record"] in ("work_topic", "work_level") and not r.get("note") and \
                {e.get("source") for e in r["evidence"]} == {"decisions"}:
            raise ValueError("what a book is about needs a source, or a remark that says why")
    if ("status" in d or not {"record", "same_as", "moved_to"} & d.keys()) and (
            d.get("status") not in ("accepted", "disputed", "rejected") or not d.get("note")):
        raise ValueError("status must be accepted, disputed or rejected, with a note")


# Why an approved saint has no feast day, when that's how it is.
NO_FEAST = ("movable", "group", "no_day_known")


def _check_nofeast(ident: str, d: dict) -> None:
    if not _QID.fullmatch(ident):
        raise ValueError("nofeast needs the saint's Wikidata id")
    if d.get("reason") not in NO_FEAST:
        raise ValueError(f"reason must be one of: {', '.join(NO_FEAST)}")


def _check_person(ident: str, d: dict) -> None:
    """Who somebody in a source is. ``ident`` is the source's reference to them."""
    if not re.fullmatch(r"[a-z.]+:\S.*", ident):
        raise ValueError("a person needs a source and its id, like wikidata:Q1")
    if len({"is", "new", "nobody"} & d.keys()) != 1 or d.get("new", True) is not True or \
            d.get("nobody", True) is not True or "is" in d and not _is_saint_id(d["is"]):
        raise ValueError("say who they are (is: an id like s000001), or new: true, or nobody: true")
    if "wikidata" in d and not ("new" in d and _QID.fullmatch(str(d["wikidata"]))):
        raise ValueError("only somebody new gets a Wikidata id, like Q1")


def _check_work(ident: str, d: dict) -> None:
    """Which book something in a source is."""
    if not re.fullmatch(r"[a-z.]+:\S.*", ident):
        raise ValueError("a work needs a source and its id, like wikidata:Q1")
    if len({"is", "new", "nobook"} & d.keys()) != 1 or d.get("new", True) is not True or \
            d.get("nobook", True) is not True or "is" in d and not re.fullmatch(r"w\d{6}", str(d["is"])):
        raise ValueError("say which book it is (is: an id like w000001), or new: true, or nobook: true")


def _check_topic(ident: str, d: dict) -> None:
    """``says`` is the digest of the topic's line, so that a changed one is looked at again."""
    _status(APPROVED, REJECTED)(ident, d)
    if not (re.fullmatch(r"t\d{6}", ident) and re.fullmatch(r"[0-9a-f]{12}", str(d.get("says")))):
        raise ValueError("a topic needs its id, like t000001, and the digest of what it says")


def _check_name(ident: str, d: dict) -> None:
    if not _is_saint_id(ident):
        raise ValueError("a name needs a saint id, like s000001")
    if not (isinstance(d.get("name"), str) and d["name"].strip()):
        raise ValueError("a name is needed")


def _check_place(ident: str, d: dict) -> None:
    if not re.fullmatch(r"g\d{6}", ident):
        raise ValueError("a place needs an id like g000001")
    if not (isinstance(d.get("name"), str) and d["name"].strip()):
        raise ValueError("a place needs a name")
    if d.get("wikidata") and not _QID.fullmatch(str(d["wikidata"])):
        raise ValueError(f"not a Wikidata id: {d['wikidata']!r}")


def _check_source(ident: str, d: dict) -> None:
    """What we may do with a source's facts, and who said so."""
    may = d.get("may_release")
    needed = {"yes": ("license", "terms", "by"), "no": ("terms",), "unknown": ()}.get(may)
    if needed is None:
        raise ValueError("may_release must be yes, no or unknown")
    if not all(isinstance(d.get(f), str) and d[f].strip() for f in needed) or (
            may == "yes" and d["license"] == "unknown"):
        raise ValueError(f"may_release {may} needs {', '.join(needed)}")
    if may == "unknown" and not isinstance(d.get("show"), bool):
        raise ValueError("while the license is unknown, show must be true or false")
    try:
        date.fromisoformat(d.get("on"))
    except (TypeError, ValueError):
        raise ValueError("on must be the day this was settled, like 2027-01-05") from None


def _check_checked(ident: str, d: dict) -> None:
    if not (_is_saint_id(ident) or re.fullmatch(r"icon:[0-9a-f]{12}", ident)):
        raise ValueError("checked needs a saint id or an icon")
    facts = d.get("facts")
    if not (isinstance(facts, dict) and facts and all(
            isinstance(v, str) and re.fullmatch(r"[0-9a-f]{12}", v) for v in facts.values())):
        raise ValueError("checked needs its facts, each with the digest of what it said")


def checked_person(key: str) -> Optional[str]:
    """Whom a ``checked:`` decision signs off; None for icons and for other decisions."""
    kind, _, ident = key.partition(":")
    return ident if kind == "checked" and _is_saint_id(ident) else None


def _is_saint_id(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[sp]\d{6}", value))


_QID = re.compile(r"Q[1-9]\d*")
# What each kind of decision must say. The key is "<kind>:<what it is about>".
_KINDS = {"saint": _check_item, "icon": _check_icon, "pair": _check_pair, "feast": _check_feast, "nofeast": _check_nofeast,
          "qid": _check_qid(), "owiki": _check_owiki, "orthocal": _check_qid(),
          "entry": _check_entry, "sainthood": _check_sainthood, "fact": _check_fact,
          "name": _check_name, "person": _check_person, "work": _check_work, "topic": _check_topic,
          "place": _check_place, "source": _check_source, "checked": _check_checked}


def check(key, decision) -> None:
    kind, _, ident = key.partition(":") if isinstance(key, str) else ("", "", "")
    if kind not in _KINDS or not ident:
        raise ValueError(f"unknown kind of decision: {key!r}")
    if decision.get("undo") is True:        # withdrawn: as if never decided
        return
    _KINDS[kind](ident, decision)


def load(path: str) -> Dict[str, dict]:
    """All decisions by key; the last line for a key wins, and ``"undo": true`` withdraws
    the lines above it. A missing file is a first
    run. A damaged or impossible line raises: skipping it would quietly bring back
    what somebody corrected."""
    if not os.path.exists(path):
        return {}
    decisions = {}
    with open(path, "rb") as fh:            # bytes: a cut letter is then named by its line
        for n, line in enumerate(fh, 1):
            if not line.strip() or line.startswith(b"#"):
                continue
            try:
                decision = json.loads(line.decode("utf-8"))
                if not isinstance(decision, dict):
                    raise ValueError("not a JSON object")
                key = decision.pop("key", None)
                check(key, decision)
            except ValueError as exc:
                raise ValueError(f"{path}, line {n}: {exc}") from exc
            if decision.get("undo") is True:
                decisions.pop(key, None)
            else:
                decisions[key] = decision
    return decisions


def corrections(decisions: Dict[str, dict]) -> Corrections:
    """What the decisions say about the sources: ids and feast days."""
    found = Corrections()
    ids = {"qid": found.saint_qid, "orthocal": found.orthocal_qid}
    for key, d in decisions.items():
        kind, _, ident = key.partition(":")
        if kind in ids:
            ids[kind][ident] = d["qid"]
        elif kind == "owiki" and "name" in d:
            found.owiki_name[ident] = d["name"]
        elif kind == "owiki":
            found.owiki_qid[ident] = d.get("qid", "none")
            if "new" in d:
                found.owiki_new.add(ident)
        elif kind == "feast":
            for field, days in ((found.feast, d.get("days")), (found.feast_remove, d.get("remove"))):
                if days:
                    field[ident] = days
    return found


def append_lines(path: str, lines: List[dict]) -> None:
    """Add JSON lines to a file in one write that has reached the disk when we return."""
    if not lines:
        return
    text = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    with open(path, "ab+") as fh:
        if fh.tell():
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":          # edited by hand
                text = "\n" + text
        fh.write(text.encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())


def append(path: str, entries: Dict[str, dict]) -> int:
    """Add a line for each decision that is new or changed; return how many. Lines
    already there are never touched, so a crash can't cost an earlier decision."""
    current = load(path)
    new = {k: v for k, v in entries.items()
           if (k in current if v.get("undo") is True else current.get(k) != v)}
    for key, decision in new.items():
        check(key, decision)
    append_lines(path, [{"key": k, **v} for k, v in new.items()])
    return len(new)


def add_auto(path: str, new: Dict[str, dict]) -> int:
    """Save automatic decisions for keys that have none yet; return how many. An
    existing entry is never changed: hand decisions win, and an automatic one can't
    flip by itself while its id is in use in people's apps."""
    current = load(path)
    return append(path, {k: {**v, "auto": True} for k, v in new.items() if k not in current})
