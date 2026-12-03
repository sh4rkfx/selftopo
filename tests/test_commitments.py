"""Commit to a recommendation and see its effect

"Mach ich" on a study or guideline card notes it like an experiment with the daily values the card
names (`track`): the card stays away for 14 days, Experimente compares those values with the 14
days before, and afterwards the card comes back if the rule still applies.
"""

# ruff: noqa: E501

import json
import re
from datetime import timedelta

from jsdashboard import HTML, run
from test_recommend import TODAY, build, garmin_rows, rules, write

from selftopo import recommend

STEPS_LOW = {"steps": 5000}
GOALS = {"aktivitaeten": {"metric": "steps", "target": 10000}}


def card_of(result, rule):
    return next(c for c in result["cards"] + result["more"] if c["rule"] == rule)


def test_lever_cards_name_what_to_track(tmp_path, monkeypatch, given):
    """steps → steps; the catalogue names daily values for study levers, none for safety, data-quality or experiment rules."""
    data = write(tmp_path, monkeypatch, garmin=garmin_rows(**STEPS_LOW))
    card = card_of(build(data, goals=GOALS), "steps")
    track = recommend.LEVER_TRACK
    given(card_track=card["track"], track=track)
    assert card["track"] == ["steps"]
    assert track["sleep-duration"] == ["sleep_hours"] and track["protein"] == ["protein_g"] and track["fiber"] == ["fiber_g"]
    assert track["weight-pace"] == track["weighing"] == ["weight"] and track["endurance"] == ["resting_hr", "hrv"]
    assert all(recommend.RULES[r].kind == "lever" for r in track)
    for rule in ("food-logging", "training-volume", "activity-minutes", "blood-pressure-elevated", "alcohol", "own-data"):
        assert rule not in track
    assert all(m in recommend.EXPERIMENT_METRICS for ms in track.values() for m in ms)


def test_commit_button_notes_a_commitment(given):
    """A lever card with track gives the entry; an experiment card or a lever without track gives none."""
    lever = {"rule": "steps", "kind": "lever", "track": ["steps"], "title": {"text": "Schrittziel auf {0} anheben", "vars": []}}
    got = run(["EXPERIMENT_DAYS", "commitmentFor"], f"commitmentFor({json.dumps(lever)}, '2026-12-03')")
    none = [run(["EXPERIMENT_DAYS", "commitmentFor"], f"commitmentFor({json.dumps(c)}, '2026-12-03')") for c in
            ({**lever, "kind": "experiment"}, {**lever, "track": None}, {**lever, "track": []})]
    given(entry=got)
    assert got == {"rule": "steps", "start": "2026-12-03", "days": 14, "metrics": ["steps"], "title": lever["title"], "kind": "commitment"}
    assert none == [None, None, None]
    assert 'html("button", { type: "button", class: "primary-btn", text: T("Mach ich") })' in HTML
    assert "doIt.addEventListener(\"click\", () => { recoDraft.experiments.push(commitment); afterDraft(); });" in HTML
    # Saving writes the drafts to settings.json, as for experiments
    assert "out.experiments = [...(Array.isArray(out.experiments) ? out.experiments : []), ...recoDraft.experiments];" in HTML


def test_commitment_hides_card_only_while_running(tmp_path, monkeypatch, given):
    """Started 5 days ago: no steps card. Started 20 days ago (done): the card is back. A finished experiment stays hidden."""
    data = write(tmp_path, monkeypatch, garmin=garmin_rows(**STEPS_LOW))

    def shown(start_days_ago, kind):
        entry = {"rule": "steps", "start": (TODAY - timedelta(days=start_days_ago)).isoformat(), "days": 14, "metrics": ["steps"], "kind": kind}
        return "steps" in rules(build(data, goals=GOALS, experiments=[entry]))

    got = {"running": shown(5, "commitment"), "done": shown(20, "commitment"), "experiment done": shown(20, None)}
    given(shown=got)
    assert got == {"running": False, "done": True, "experiment done": False}


def test_commitment_result_compares_before_and_after(tmp_path, monkeypatch, given):
    """5,000 steps before, 8,000 during: medians 5000 → 8000, kind commitment; protein and fibre have labels in the view."""
    start = TODAY - timedelta(days=13)
    data = write(tmp_path, monkeypatch, garmin=garmin_rows(steps=lambda i, d: 8000 if d >= start else 5000))
    ev = recommend.evaluate_experiment(data, {"rule": "steps", "start": start.isoformat(), "days": 14, "metrics": ["steps"], "kind": "commitment"})
    labels = run(["EXPERIMENT_METRIC_LABELS"], "Object.keys(EXPERIMENT_METRIC_LABELS)")
    given(result=ev)
    assert ev["kind"] == "commitment" and ev["metrics"][0]["before"] == 5000 and ev["metrics"][0]["during"] == 8000
    assert recommend.evaluate_experiment(data, {"rule": "alcohol", "start": start.isoformat()})["kind"] == "experiment"
    assert {"protein_g", "fiber_g", "steps", "sleep_hours"} <= set(labels)
    assert 'T("Seit {0} · Tag {1} von {2} · verglichen mit den {2} Tagen davor"' in HTML


def test_commit_texts_translated_and_documented(given):
    """English for the new texts; the info and docs/recommendations.md describe Mach ich."""
    from pathlib import Path
    en = json.loads(re.search(r'<script type="application/json" id="i18n-en">(.*?)</script>', HTML, re.S).group(1))
    doc = (Path(__file__).resolve().parent.parent / "docs" / "recommendations.md").read_text(encoding="utf-8")
    keys = ["Mach ich", "Vorgenommen", "Vorgemerkt: du machst es ab heute; das Ergebnis steht nach 14 Tagen unter Experimente."]
    given(english=[en.get(k) for k in keys])
    assert all(en.get(k) for k in keys)
    assert "„Mach ich“ nimmt eine Karte aus Studien für 14 Tage vor" in HTML
    assert '**Mach ich** on a lever card' in doc and '"kind": "commitment"' in doc
