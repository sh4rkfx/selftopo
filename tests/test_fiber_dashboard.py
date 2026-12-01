"""Fibre in the Ernährung area

A card with daily fibre, its 7-day mean and lines at 25 g (EFSA) and 30 g (DGE), and a chip in the
area summary. A day counts only when it is completely logged and entries with a fibre value make up
at least 90 % of its kcal. The helpers run in Node; without Node these tests are skipped.
"""

# ruff: noqa: E501

import json
import re

from jsdashboard import HTML, run

BASE = ["num", "nf", "fmt", "MIN_COMPLETE_KCAL", "FIBER_REFS", "FIBER_MIN_COVERAGE"]


def fiber(food, complete=True):
    return run(BASE + ["fiberOf"], f"fiberOf({json.dumps(food)}, {json.dumps(complete)})")


def text(days, has_nutrition=True):
    return run(BASE + ["fiberText"], f"fiberText({json.dumps(days)}, {json.dumps(has_nutrition)})")


def test_fiber_counts_only_covered_complete_days(given):
    """28 g with 95 % coverage counts; with 80 % coverage, on an incomplete day or without a value it does not."""
    cases = {
        "covered": fiber({"fiber_g": "28.0", "fiber_coverage_pct": "95"}),
        "exactly 90 %": fiber({"fiber_g": "28.0", "fiber_coverage_pct": "90"}),
        "80 %": fiber({"fiber_g": "28.0", "fiber_coverage_pct": "80"}),
        "incomplete day": fiber({"fiber_g": "28.0", "fiber_coverage_pct": "95"}, complete=False),
        "old file": fiber({"calories_kcal": "2000"}),
    }
    model = re.search(r"        fiberG: fiberOf\(food, complete\),", HTML)
    mean = re.search(r'rollingMean\(days, "fiberG", "fiberG7", 7, 3\);', HTML)
    given(cases=cases)
    assert cases == {"covered": 28, "exactly 90 %": 28, "80 %": None, "incomplete day": None, "old file": None}
    assert model and mean


def test_fiber_card_text(given):
    """Mean of the last 7 days and the days from 30 g; the chart draws dots, the mean and lines at 25 and 30 g."""
    days = [{"fiberG": 31, "fiberG7": None}, {"fiberG": 22, "fiberG7": None}, {"fiberG": None, "fiberG7": None},
            {"fiberG": 27, "fiberG7": 26.7}]
    out = text(days)
    card = re.search(r'<h3>Ballaststoffe pro Tag</h3><p class="sub" id="fiber-sub"></p>.*?id="c-fiber"', HTML, re.S)
    chart = re.search(r'mount\("c-fiber".*?refs: FIBER_REFS\.map.*?series\("fiberG"\).*?series\("fiberG7"\)', HTML, re.S)
    given(text=out)
    assert out == "Ø 7 Tage 27 g · an 1 von 3 Tagen ab 30 g"
    assert card and chart
    assert run(["FIBER_REFS"], "FIBER_REFS") == [25, 30]


def test_fiber_chip_verdict(given):
    """Below 25 g a warning, from 30 g good, in between and without a value neutral."""
    levels = {g: run(BASE + ["fiberLevel"], f"fiberLevel({json.dumps(g)})") for g in (18, 24.9, 25, 29.9, 30, 41, None)}
    chip = 'fiber != null ? CV("fiber-sub", T("Ballaststoffe pro Tag"), T("Ballaststoffe unter {0} g", [FIBER_REFS[0]]), "leaf", `${fmt(fiber)} g`, fiberLevel(fiber)) : null,'
    given(levels=levels)
    assert list(levels.values()) == ["warn", "warn", "neutral", "neutral", "good", "good", "neutral"]
    assert chip in HTML


def test_fiber_without_data(given):
    """Without a counted day the card says when fibre appears; with a few days, that a 7-day mean needs more."""
    none = text([{"fiberG": None, "fiberG7": None}])
    few = text([{"fiberG": 28, "fiberG7": None}])
    no_yazio = text([], has_nutrition=False)
    given(none=none, few=few, no_yazio=no_yazio)
    assert none.startswith("Ballaststoffe erscheinen nach dem nächsten Abruf aus YAZIO")
    assert few == "Noch zu wenige Tage für ein 7-Tage-Mittel."
    assert no_yazio.startswith("Kalorien, Makronährstoffe und Energiebilanz erscheinen hier")


def test_fiber_texts_translated(given):
    """Every new text has an English entry; the info names DGE 30 g, EFSA 25 g and Reynolds 2019."""
    en = json.loads(re.search(r'<script type="application/json" id="i18n-en">(.*?)</script>', HTML, re.S).group(1))
    keys = ["Ballaststoffe", "Ballaststoffe pro Tag", "Ø 7 Tage {0} g · an {1} von {2} Tagen ab {3} g", "Ballaststoffe unter {0} g",
            "Ballaststoffe in Gramm pro Tag", "Noch zu wenige Tage für ein 7-Tage-Mittel.", "25 und 30 g"]
    info = re.search(r'id="c-fiber"', HTML) and re.search(r"<p>Die DGE nennt für Erwachsene mindestens 30 g pro Tag, die EFSA 25 g\. In der Übersichtsarbeit von Reynolds[^<]*</p>", HTML)
    given(english=[en.get(k) for k in keys])
    assert all(en.get(k) for k in keys)
    assert info and en[info.group(0)[3:-4]].startswith("The German Nutrition Society (DGE) gives at least 30 g")
