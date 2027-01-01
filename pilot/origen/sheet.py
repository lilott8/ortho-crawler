"""Checks records.jsonl and builds the review sheet, build/origen/review.html.

    python3 pilot/origen/sheet.py TEXTS    # TEXTS: folder of <source>.txt, first line its address

Passages are looked up in TEXTS by their first and last words; the records keep only those.
"""
import html, json, pathlib, re, sys

HERE = pathlib.Path(__file__).parent
TYPES = {"influenced", "taught", "quoted_by", "commented_on_by", "opposed_by", "contact"}
BASIS = {"named": "The text says so", "described": "Describes the view, names nobody",
         "similar": "Only similar", "unseen": "Needs the book"}


def link_id(l):
    return ":".join(["link", l["from"], l["type"], l["to"]] + ([l["about"]] if "about" in l else []))


def span(x):  # first and last possible year
    return x["years"] if "years" in x else [x["year"], x["year"]]


def check(records):
    """Every rule of the design a script can check; returns a list of complaints."""
    bad, things, seen = [], {}, set()
    for r in records:
        if r["kind"] != "link":
            if r["id"] in things: bad.append(f"{r['id']}: twice")
            things[r["id"]] = r
    for w in things.values():
        bad += [f"{w['id']}: unknown author {p}" for p in w.get("by", []) if p not in things]
    for l in (r for r in records if r["kind"] == "link"):
        i = link_id(l)
        if i in seen: bad.append(f"{i}: twice")
        seen.add(i)
        missing = [x for x in (l["from"], l["to"], l.get("about")) if x and x not in things]
        if missing:
            bad.append(f"{i}: unknown {missing}"); continue
        if l["type"] not in TYPES: bad.append(f"{i}: type")
        if l["basis"] not in BASIS: bad.append(f"{i}: basis")
        if l.get("reception", "adopted") not in {"adopted", "adapted", "rejected"}: bad.append(f"{i}: reception")
        if "reception" in l and "about" not in l: bad.append(f"{i}: reception of what?")
        if (l["basis"] == "unseen") != (not l["evidence"]): bad.append(f"{i}: unseen means no passage")
        if l["evidence"] and not any(e["side"] == "receiver" for e in l["evidence"]):
            bad.append(f"{i}: no passage from the receiving side")
        if span(things[l["from"]])[0] > span(things[l["to"]])[1]: bad.append(f"{i}: runs back in time")
    return bad


def passage(text, e):
    if text.count(e["start"]) != 1:
        raise ValueError(f"{e['source']}: {e['start']!r} found {text.count(e['start'])} times")
    a = text.index(e["start"])
    b = text.find(e["end"], a)
    if b < 0 or b - a > 1500: raise ValueError(f"{e['source']}: no end {e['end']!r} near {e['start']!r}")
    # "T HE soul": a drop capital in the source
    return re.sub(r"^([A-Z]) (?=[A-Z]+ )", r"\1", text[a:b + len(e["end"])])


def demo():
    p = [{"kind": "person", "id": "a", "years": [1, 50]}, {"kind": "person", "id": "b", "years": [60, 90]}]
    l = {"kind": "link", "from": "a", "type": "taught", "to": "b", "basis": "named",
         "evidence": [{"side": "receiver"}]}
    assert check(p + [l]) == []
    assert "back in time" in check(p + [{**l, "from": "b", "to": "a"}])[0]
    assert "twice" in check(p + [l, l])[0]
    assert "of what" in check(p + [{**l, "reception": "adopted"}])[0]
    assert "no passage" in check(p + [{**l, "evidence": []}])[0]
    assert passage("x one two three", {"source": "t", "start": "one", "end": "three"}) == "one two three"


def main(texts):
    demo()
    records = [json.loads(s) for s in (HERE / "records.jsonl").read_text().splitlines()]
    bad = check(records)
    things = {r["id"]: r for r in records if r["kind"] != "link"}
    h, cards = html.escape, []

    def name(i):
        t = things[i]
        by = " and ".join(things[p]["name"] for p in t.get("by", []))
        return (f"{h(by)}, " if by else "") + (f"<i>{h(t['name'])}</i>" if "year" in t else h(t["name"]))

    links = [r for r in records if r["kind"] == "link"]
    for l in links:
        quotes = ""
        for e in l["evidence"]:
            try:
                url, _, text = (texts / f"{e['source']}.txt").read_text().partition("\n")
                quotes += (f"<figure><figcaption>{'Earlier' if e['side'] == 'giver' else 'Later'}: "
                           f"<a href='{h(url)}' target=_blank rel=noopener>{h(e['at'])}</a></figcaption>"
                           f"<blockquote>{h(passage(text, e))}</blockquote></figure>")
            except (OSError, ValueError) as x:
                bad.append(str(x))
        i, seen = h(link_id(l)), bool(l["evidence"])
        choice = "".join(f"<label><input type=radio name='{i}' value={v}> {t}</label>" for v, t in
                         (("accepted", "Holds"), ("rejected", "Doesn't hold"), ("suggested", "Not sure")))
        tags = [l["type"].replace("_", " "), l.get("reception"), BASIS[l["basis"]]]
        cards.append(f"<article data-id='{i}'><h2>{name(l['from'])} <span>→</span> {name(l['to'])}</h2>"
                     f"<p class=tags>{''.join(f'<b class={chr(39)}{h(t.split()[0].lower())}{chr(39)}>{h(t)}</b>' for t in tags if t)}</p>"
                     f"<p>{h(l['claim'])}</p>{quotes}<p class=doubt>{'Doubt' if seen else 'To check'}: {h(l['doubt'])}</p>"
                     + (f"<fieldset><legend>Does the passage show this?</legend>{choice}"
                        f"<input class=note aria-label='Note' placeholder='Note (optional)'></fieldset>" if seen else "")
                     + "</article>")
    if bad: sys.exit("\n".join(bad))
    out = HERE.parents[1] / "build/origen/review.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text((HERE / "sheet.html").read_text().replace("<!--CARDS-->", "\n".join(cards)))
    print(f"{len(links)} links, {sum(bool(l['evidence']) for l in links)} with passages -> {out}")


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]))
