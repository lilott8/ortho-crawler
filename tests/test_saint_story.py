"""Self-check for saint_story: `python3 -m tests.test_saint_story`."""

from ortho.saints.saint_story import MAX_CHARS, is_story, plain_article, tell

JASON = """[[Image:Jasonsosipater.jpg|frame|thumb|200px|Ss. Jason and [[Apostle Sosipater|Sosipater]]]]
The holy, glorious '''Apostle Jason''' is numbered among the [[Apostles#The_Seventy|Seventy Apostles]].
St. Jason's [[feast day]]s are celebrated on [[April 28]] (Slavic tradition) or [[April 29|29]] (Greek tradition).

Born in Tarsus, he was appointed [[Bishop]] of Tarsus by the [[Apostle Paul]].<ref>x</ref> With Sosipater he traveled to Corfu.

==Hymns==
[[Troparion]] ([[Tone]] 3)

:O holy Apostles Jason and Sosipater,
:Pray to the merciful God.

==External links==
*[http://example.org Apostle Jason], January 4
[[Category:Saints|Jason]]
"""


def para(word: str, n: int = 60) -> str:
    return " ".join([word.capitalize()] + [word] * (n - 1)) + "."


def test_orthodoxwiki_page():
    assert tell(plain_article(JASON)) == (
        "The holy, glorious Apostle Jason is numbered among the Seventy Apostles.\n\n"
        "Born in Tarsus, he was appointed Bishop of Tarsus by the Apostle Paul. "
        "With Sosipater he traveled to Corfu.")
    page = (":''For other uses, see [[Zeno (disambiguation)]].''\n[[Image:Z.jpg|An [[icon]]]]\n"
            "'''Zeno''' (300&ndash;371) was\na bishop,\nand kind.")
    assert tell(plain_article(page)) == "Zeno (300–371) was a bishop, and kind."
    assert tell(plain_article("{{stub}}")) is None
    assert tell("") is None


def test_life_kept_and_furniture_dropped():
    text = tell("Agnes was a Roman martyr. Her feast day is 21 January.\n\n"
                "== Name ==\n" + para("etymology") + "\n\n"
                "== Life ==\n" + para("life") + "\n\n=== Relics ===\n" + para("bones") + "\n\n"
                "== Veneration ==\n" + para("shrine") + "\n\n=== Death ===\n" + para("nested") + "\n\n"
                "== In Islam ==\n" + para("islam") + "\n\n== References ==\n")
    assert text == "Agnes was a Roman martyr.\n\n" + para("life"), text


def test_story_sentences_survive():
    """Only sentences *about* the cult go; the life may mention feasts and relics."""
    life = ("He was seized at the feast of Pascha. The monks carried his relics to Rome. "
            "St. John wept.")
    assert tell(f"Paul was a monk.\n\n== Life ==\n{life} He is commemorated on 4 May.") == (
        f"Paul was a monk.\n\n{life}")


def test_only_feast_days_is_not_empty():
    only = "Zeno is venerated as a saint in the Orthodox Church. His feast day is 12 April."
    text = tell(only)
    assert text == "Zeno is venerated as a saint in the Orthodox Church.", text
    assert not is_story(text)


def test_long_life_keeps_what_happened():
    dull = [para(f"filler{i}", 90) for i in range(12)]
    text = tell("He was holy.\n\n== Life ==\n" + "\n\n".join(
        ["He was born in Tarsus."] + dull[:6] + ["He was exiled and tortured in prison."]
        + dull[6:] + ["He died in 407.", "Later the city grew."]))
    assert is_story(text) and len(text) <= MAX_CHARS, len(text)
    spots = [text.index(s) for s in ("holy.", "born", "exiled", "died in 407.")]
    assert spots == sorted(spots), text
    assert all(p.endswith(".") for p in text.split("\n\n"))      # whole paragraphs


def test_huge_article_keeps_to_the_life():
    life = "\n\n".join(para(f"life{i}", 100) for i in range(12))
    text = tell(f"She was holy.\n\n== Biography ==\n{life}\n\n== In California ==\nA city was founded.")
    assert "life0" in text and "city" not in text, text
    short = tell("She was holy.\n\n== Biography ==\nShe prayed.\n\n== In Rome ==\nShe died there.")
    assert "She died there." in short, short        # nothing to spare: keep it


def test_life_in_sources_is_life():
    assert tell("Mary was a mother.\n\n== Life in ancient sources ==\nShe fled to Egypt.\n\n"
                "== Sources ==\nA book was read.") == "Mary was a mother.\n\nShe fled to Egypt."


def test_one_huge_paragraph_ends_on_a_sentence():
    text = tell(" ".join(f"Sentence number {i} is here." for i in range(400)))
    assert MAX_CHARS - 100 < len(text) <= MAX_CHARS and text.endswith("here."), len(text)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("saint_story self-check: OK")
