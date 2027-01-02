"""Self-check for reading stated feast days. Sentences are from real articles. Offline."""

from __future__ import annotations

from ortho.saints.feast_text import stated

GOOD = {
    "His feast day is celebrated on November 9.": ["11-09"],
    "Their feast day is celebrated by the Orthodox Church on March 6.": ["03-06"],
    "He is commemorated by the Church on August 18.": ["08-18"],
    "He is remembered by the Church on September 24.": ["09-24"],
    "The Serbian Orthodox Church venerates him as a martyr and saint on 3 September.": ["09-03"],
    "The feast day for St. Isaac I of Optina is August 22.": ["08-22"],
    "Commemorated on August 23.": ["08-23"],
    "The Georgian church keeps his memory on the day of his death, October 18.": ["10-18"],
    "Her feast days are celebrated on February 26 and March 20.": ["02-26", "03-20"],
    # One feast on two calendars: the earlier date is how the Gregorian-calendar churches keep it.
    "His feast day is September 11 (September 24 in the Gregorian calendar).": ["09-11"],
    "He is commemorated on December 25 / January 7.": ["12-25"],
    "His feast day is February 16 (Feb. 3 on the Old Calendar).": ["02-03"],
    "The Church commemorates Apostle Parmenas on January 4 with the Seventy, and on July 28 with the seven deacons.":
        ["01-04", "07-28"],
    "His feast is celebrated on October 7 (Gregorian) / September 24 (Julian).": ["09-24"],
    "His feast day is 7 October [O.S. 24 September].": ["09-24"],
    "He is commemorated on October 7 on the Gregorian calendar, which is September 24 on the Julian calendar.": ["09-24"],
    "He is commemorated on April 7 by New Calendar churches, on March 25 by Old Calendar churches.": ["03-25"],
    "He was born on May 1. St. John is commemorated on June 2, and in the West on June 9.": ["06-02"],
}
BAD = [
    "He celebrated the Divine Liturgy on Christmas Day, and died on December 29.",
    "He was buried on the Feast of the Cross (September 14).",
    "The feast of her translation is observed at Palermo on 19 August.",
    "He is commemorated on the Sunday of the Forefathers (December 11-17).",
    "He was born on March 3 and is commemorated as a teacher.",
    "His memory was honored; he died on July 1.",
    "In the Roman Catholic Church his feast day is November 3.",
    'There is another group, known as "Cappadocian Fathers", commemorated on May 7.',
    "His local veneration was authorized on June 13, 1996.",
    "He was honored on 5 November 1917 by being elected Patriarch.",
    "His feast day is 11/24 May.",                  # which one the month belongs to isn't clear enough
    "He is commemorated on February 31.",
    "He is commemorated on May 1054 coins.",
    "",
]


def test():
    for text, days in GOOD.items():
        assert [d for d, _ in stated(text)] == days, (text, stated(text))
    for text in BAD:
        assert stated(text) == [], (text, stated(text))
    article = "Intro.\n\n== Life ==\nHe lived. His feast day is May 2.\nHe is commemorated on May 2 and on May 9."
    assert stated(article) == [("05-02", "His feast day is May 2."), ("05-09", "He is commemorated on May 2 and on May 9.")]


if __name__ == "__main__":
    test()
    print("feast text self-check OK")
