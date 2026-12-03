"""Tile pills say what the verdict means

Each rated tile names its state in the metric's own words: a target is reached, approached or not
yet met; a goal with a date is on plan or behind it; a range is met or not; the balance is a deficit
or a surplus; the BMI is normal, raised or high; readiness uses Garmin's level. The line below names
the number behind it. The helpers run in Node; without Node these tests are skipped.
"""

# ruff: noqa: E501

import json
import re

import pytest
from jsdashboard import HTML, run

FMT = ["num", "nf", "fmt", "fmtSigned", "fmtDuration"]
GOAL = FMT + ["GOAL_STATE", "goalBadge", "goalLine"]


def badge(g):
    return run(GOAL, f"goalBadge({json.dumps(g)})")


def line(g):
    return run(GOAL, f"goalLine({json.dumps(g)})")


@pytest.mark.parametrize(("goal", "expected"), [
    ({"metric": "sleep_hours", "status": "reached", "remaining": -0.1}, ["good", "erreicht"]),
    ({"metric": "sleep_hours", "status": "on-track", "remaining": 0.4}, ["good", "nähert sich"]),
    ({"metric": "sleep_hours", "status": "off-track", "remaining": 0.58}, ["warn", "unter Ziel"]),
    ({"metric": "weight", "status": "off-track", "remaining": -4}, ["warn", "über Ziel"]),
    ({"metric": "weight", "status": "on-track", "remaining": -4, "by": "2026-12-31"}, ["good", "im Plan"]),
    ({"metric": "weight", "status": "off-track", "remaining": -4, "by": "2026-12-31"}, ["warn", "hinter Plan"]),
    ({"metric": "weight", "status": "reached", "remaining": 0.2, "by": "2026-12-31"}, ["good", "erreicht"]),
])
def test_goal_words_follow_the_kind_of_goal(given, goal, expected):
    """Without a date: erreicht, nähert sich, unter/über Ziel by the value's side; with a date: erreicht, im Plan, hinter Plan."""
    got = badge(goal)
    given(goal=goal, badge=got)
    assert got == expected


def test_goal_words_of_range_bedtime_and_sets(given):
    """HRV: im Bereich / darunter; bedtime: zu spät; weekly sets: unter Ziel."""
    got = [badge({"metric": m, "status": s}) for m, s in
           [("hrv", "reached"), ("hrv", "off-track"), ("bedtime", "off-track"), ("weekly_sets", "off-track")]]
    given(badges=got)
    assert got == [["good", "im Bereich"], ["warn", "darunter"], ["warn", "zu spät"], ["warn", "unter Ziel"]]


def test_pill_has_no_goal_prefix(given):
    """The tile takes goalBadge's word as it is, as do the goal card and the area conclusion."""
    with_goal = re.search(r"    const withGoal = \(metric, delta, tail = null\) => \{.*?\n    \};", HTML, re.S).group(0)
    given(code=with_goal)
    assert "word: badge }" in with_goal and 'T("Ziel: {0}", [badge])' not in HTML
    assert 'const [cls, badge] = goalBadge(g);' in HTML[HTML.index("function goalView(g)"):][:1200]
    assert 'goalBadge(g)[1]]))];' in HTML


def test_goal_line_names_the_gap(given):
    """45 min unter 7:30; 2.500 unter 10.000; noch −4,0 kg · nötig −0,5 kg/Woche; nothing once reached."""
    sleep = line({"metric": "sleep_hours", "status": "off-track", "target": 7.5, "remaining": 0.75})
    steps = line({"metric": "steps", "status": "off-track", "target": 10000, "remaining": 2500})
    weight = line({"metric": "weight", "status": "off-track", "target": 80, "remaining": -4, "needed_per_week": -0.5, "by": "2026-12-31"})
    reached = line({"metric": "steps", "status": "reached", "target": 10000, "remaining": -200})
    tails = ['T("Bett {0}", [fmtClock(bed.bed7)])', 'T("an {0} von 7 Tagen", [goalDays7])']
    given(sleep=sleep, steps=steps, weight=weight, reached=reached)
    assert sleep == "45 min unter 7:30"
    assert steps == "2.500 unter 10.000"
    assert weight == "noch −4,0 kg · nötig −0,5 kg/Woche"
    assert reached is None
    assert all(t in HTML for t in tails)


def test_tile_words_without_goal(given):
    """BMI normal / erhöht / hoch / niedrig; Defizit / Überschuss with kcal per day; protein, HRV and resting heart rate words."""
    bmi = [run(["bmiWord"], f"bmiWord({v})") for v in (17, 22, 27, 31)]
    balance = [run(["balanceWord"], f"balanceWord({v})") for v in (-400, 0, 120)]
    given(bmi=bmi, balance=balance)
    assert bmi == ["BMI niedrig", "BMI normal", "BMI erhöht", "BMI hoch"]
    assert balance == ["Defizit", None, "Überschuss"]
    for code in ['word: bmiWord(bmi?.bmi7)', 'T("{0} kcal/Tag · {1}/7 Tage", [fmtSigned(bal.balance7), foodDays7]), level: kcalLevel, word: balanceWord(bal.balance7)',
                 'level: "warn", word: T("unter Ziel")', 'level: "good", word: T("erreicht")',
                 'word: T("darunter")', 'word: T("im Bereich")', 'word: T("erhöht")']:
        assert code in HTML, code


def test_readiness_pill_is_garmins_level(given):
    """LOW: pill 'niedrig', the line names the source; MODERATE: no pill, the level in the line."""
    helpers = ["READINESS_LABELS", "readinessLevelText", "readinessWord", "readinessDelta"]
    low, moderate = (run(helpers, f'readinessDelta("{lvl}", null)') for lvl in ("LOW", "MODERATE"))
    older = run(helpers, 'readinessDelta("POOR", "01.12.")')
    given(low=low, moderate=moderate, older=older)
    assert low == {"icon": None, "text": "Training Readiness von Garmin", "level": "warn", "word": "niedrig"}
    assert moderate == {"icon": None, "text": "Stufe mittel", "level": "", "word": None}
    assert older["word"] == "sehr niedrig" and older["text"].endswith(", 01.12.")


def test_tile_words_translated(given):
    """Every new word has an English entry; the old goal words are gone."""
    en = json.loads(re.search(r'<script type="application/json" id="i18n-en">(.*?)</script>', HTML, re.S).group(1))
    words = ["nähert sich", "unter Ziel", "über Ziel", "im Plan", "hinter Plan", "darunter", "zu spät", "im Bereich", "erhöht",
             "BMI niedrig", "BMI normal", "BMI erhöht", "BMI hoch", "Defizit", "Überschuss", "{0} kcal/Tag · {1}/7 Tage",
             "{0} min unter {1}", "{0} unter {1}", "{0} über {1}", "noch {0}", "nötig {0}/Woche", "Ziel ab {0} g/kg",
             "Bereich {0}–{1} ms", "Training Readiness von Garmin", "Bett {0}", "an {0} von 7 Tagen"]
    given(missing=[w for w in words if not en.get(w)])
    assert all(en.get(w) for w in words)
    assert "zu langsam" not in en and "auf Kurs" not in en
