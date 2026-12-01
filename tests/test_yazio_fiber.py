"""Fibre per day from YAZIO's single entries

The daily summary has no fibre, so it is summed from the day's entries: product amount × fibre per
gram, recipe portions × fibre per portion, quick entries with their own value. The share of the
day's kcal with a known fibre value is kept as coverage, so the dashboard can leave out days that
are not covered well.
"""

# ruff: noqa: E501

import json
from datetime import date

import requests

from selftopo import config, yazio
from selftopo.csvstore import read_rows, write_rows

# Per gram, as YAZIO's products/{id} gives it: oats 3.7 kcal and 0.1 g fibre, skyr 0.63 kcal and no fibre key
OATS = {"nutrients": {"energy.energy": 3.7, "nutrient.carb": 0.59, "nutrient.dietaryfiber": 0.1}}
SKYR = {"nutrients": {"energy.energy": 0.63, "nutrient.protein": 0.11}}
# Per portion
CHILI = {"nutrients": {"energy.energy": 500, "nutrient.fiber": 12}}


def lookup_from(table):
    return lambda kind, key: yazio.per_unit(table.get(f"{kind}s/{key}"))


def test_fiber_sums_products_recipes_and_quick_entries(given):
    """80 g oats (8 g) + 2 portions chili (24 g) + a quick entry with 3 g = 35 g; any of the fibre spellings counts."""
    items = {"products": [{"product_id": "oats", "amount": 80}],
             "recipe_portions": [{"recipe_id": "chili", "portion_count": 2}],
             "simple_products": [{"name": "Apfel", "nutrients": {"energy.energy": 52, "nutrient.fibre": 3}}]}
    table = {"products/oats": OATS, "recipes/chili": CHILI}
    kcal = 80 * 3.7 + 2 * 500 + 52
    fiber, coverage = yazio.parse_fiber(items, kcal, lookup_from(table))
    # A plain list of entries reads the same
    plain = yazio.parse_fiber([{"product_id": "oats", "amount": 80}], 296, lookup_from(table))
    given(items=items, summary_kcal=kcal, fiber=fiber, coverage=coverage)
    assert (fiber, coverage) == (35.0, 100)
    assert plain == (8.0, 100)
    assert [yazio.fiber_value({k: 1}) for k in yazio.FIBER_KEYS] == [1.0] * len(yazio.FIBER_KEYS)


def test_coverage_counts_kcal_with_known_fibre(given):
    """80 g oats (296 kcal, 8 g fibre) + 500 g skyr without a fibre value (315 kcal): 48 % coverage, 8 g."""
    items = [{"product_id": "oats", "amount": 80}, {"product_id": "skyr", "amount": 500}]
    out = yazio.parse_fiber(items, 611, lookup_from({"products/oats": OATS, "products/skyr": SKYR}))
    given(result=out)
    assert out == (8.0, 48)


def test_mismatch_leaves_fibre_empty(given):
    """Entries worth 296 kcal against a summary of 2,000 kcal (or 200) mean the amounts were read wrongly."""
    items = [{"product_id": "oats", "amount": 80}]
    lookup = lookup_from({"products/oats": OATS})
    too_low, too_high = yazio.parse_fiber(items, 2000, lookup), yazio.parse_fiber(items, 200, lookup)
    within = yazio.parse_fiber(items, 320, lookup)  # 7.5 % off
    # A failed lookup makes the entries' sum incomplete: only too much counts then
    partial = yazio.parse_fiber(items + [{"product_id": "gone", "amount": 100}], 900, lookup)
    given(too_low=too_low, too_high=too_high, within=within, partial=partial)
    assert too_low == (None, None) and too_high == (None, None)
    assert within == (8.0, 92)
    assert partial == (8.0, 33)


def test_products_are_cached_and_failures_retried(tmp_path, monkeypatch, given):
    """oats is fetched once over two days and saved; a product that fails is asked again in the next sync, not stored."""
    monkeypatch.setattr(config, "YAZIO_REQUEST_DELAY_S", 0)
    calls = []

    class Api:
        def get(self, path, **params):
            calls.append(path)
            if path == "products/gone":
                raise requests.HTTPError("404 Not Found")
            return {"products/oats": OATS}[path]

    path = tmp_path / "yazio_products.json"
    lookup = yazio.Lookups(Api(), path)
    first = [lookup("product", "oats"), lookup("product", "oats"), lookup("product", "gone"), lookup("product", "gone")]
    lookup.save()
    saved = json.loads(path.read_text(encoding="utf-8"))
    again = yazio.Lookups(Api(), path)
    again("product", "oats"), again("product", "gone")
    given(calls=calls, saved=saved)
    assert first[0] == {"kcal": 3.7, "fiber": 0.1} and first[2] is None
    assert saved == {"product": {"oats": {"kcal": 3.7, "fiber": 0.1}}, "recipe": {}}
    assert calls == ["products/oats", "products/gone", "products/gone"]


class FakeApi:
    def __init__(self, items):
        self.items = items

    def get(self, path, **params):
        if path == "user/widgets/daily-summary":
            return {"meals": {"breakfast": {"nutrients": {"energy.energy": 296, "nutrient.protein": 10,
                                                           "nutrient.carb": 47, "nutrient.fat": 6}}}}
        if path == "user/consumed-items":
            if isinstance(self.items, Exception):
                raise self.items
            return self.items
        return {"products/oats": OATS}[path]

    def close(self):
        pass


def sync_one(tmp_path, monkeypatch, items):
    monkeypatch.setattr(config, "NUTRITION_CSV", tmp_path / "nutrition_daily.csv")
    monkeypatch.setattr(config, "YAZIO_PRODUCTS_JSON", tmp_path / "yazio_products.json")
    monkeypatch.setattr(config, "YAZIO_REQUEST_DELAY_S", 0)
    monkeypatch.setattr(config, "today", lambda: date(2026, 12, 1))
    monkeypatch.setattr(yazio, "_Api", lambda: FakeApi(items))
    yazio.sync(days=1)
    return read_rows(config.NUTRITION_CSV)


def test_entry_failure_keeps_macros(tmp_path, monkeypatch, given):
    """The entries fail or come in an unknown shape: the day keeps 296 kcal and its macros, fibre stays empty."""
    failed = sync_one(tmp_path, monkeypatch, requests.HTTPError("500"))
    odd = sync_one(tmp_path, monkeypatch, "not a list")
    given(failed=failed, odd=odd)
    for rows in (failed, odd):
        assert [(r["calories_kcal"], r["protein_g"], r["fiber_g"], r["fiber_coverage_pct"]) for r in rows] == [("296", "10.0", "", "")]


def test_new_columns_and_old_files(tmp_path, monkeypatch, given):
    """A sync writes fiber_g and fiber_coverage_pct; a stored row from before keeps its values with the new columns empty."""
    path = tmp_path / "nutrition_daily.csv"
    write_rows(path, ["date", "calories_kcal", "protein_g", "carbs_g", "fat_g", "water_ml"],
               [{"date": "2026-10-01", "calories_kcal": 2000}])
    rows = sync_one(tmp_path, monkeypatch, [{"product_id": "oats", "amount": 80}])
    given(rows=rows)
    assert list(rows[0]) == yazio.FIELDS
    assert [(r["date"], r["calories_kcal"], r["fiber_g"], r["fiber_coverage_pct"]) for r in rows] == [
        ("2026-10-01", "2000", "", ""), ("2026-12-01", "296", "8.0", "100")]
    assert json.loads((tmp_path / "yazio_products.json").read_text(encoding="utf-8"))["product"] == {"oats": {"kcal": 3.7, "fiber": 0.1}}
