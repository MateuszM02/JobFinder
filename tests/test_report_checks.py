"""The checks of Claude's report against the offers it was given (report_checks.py)."""
from report_checks import amounts, check_report

OFFERS = [
    {"link": "https://x.pl/1", "stanowisko": "AI Engineer", "wynagrodzenie": "12 000 - 15 000 PLN", "lokalizacja": "Wrocław", "tryb_pracy": "Zdalnie"},
    {"link": "https://x.pl/2", "stanowisko": "Python Dev", "wynagrodzenie": "", "lokalizacja": "", "tryb_pracy": "Hybrydowo"},
]


def item(link, percent, **details):
    return {"miejsce": 1, "id": link, "firma": "F", "stanowisko": "S", "dopasowanie_procent": percent, "zalety": [], "wady_ryzyka": [],
            "szczegoly": {"link": link, **details}}


def test_a_faithful_report_has_no_problems():
    report = {"raport": [item("https://x.pl/1", 90, wynagrodzenie="12000-15000 PLN", lokalizacja="Wrocław"),
                         item("https://x.pl/2", "70%", wynagrodzenie="", tryb_pracy="Hybrydowo")]}
    assert check_report(report, OFFERS) == []


def test_made_up_guessed_and_changed_values_are_caught():
    report = {"raport": [
        item("https://x.pl/2", 80, wynagrodzenie="10 000 PLN", lokalizacja="Kraków"),  # neither shown by the board
        item("https://x.pl/1", 85, wynagrodzenie="12 000 - 18 000 PLN"),               # 18000 is not in the offer; not sorted
        item("https://x.pl/999", 50),                                                  # not one of the offers
        item("https://x.pl/1", 140),                                                   # twice, and not a percentage
    ]}
    problems = "\n".join(check_report(report, OFFERS))
    assert "wynagrodzenie '10 000 PLN' is guessed" in problems and "lokalizacja 'Kraków' is guessed" in problems
    assert "salary amounts [18000] are not in the offer" in problems and "not sorted best first" in problems
    assert "'https://x.pl/999' is not one of the offers given" in problems
    assert "in the report twice" in problems and "140 is not a number from 0 to 100" in problems


def test_amounts_read_thousand_separators_and_skip_decimals():
    assert amounts("10 000,00 - 15.000 zł / mies.") == {10000, 15000} and amounts("") == set()
    assert check_report({"oferty": []}, OFFERS) == ['the report has no "raport" list']
