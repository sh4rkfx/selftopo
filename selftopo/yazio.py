"""Daily food intake from YAZIO: calories, protein, carbohydrates, fat, water and fibre, one CSV row per day.

YAZIO has no public API. This module talks to the private API of the YAZIO app, the same one the
app uses, with the app's own client credentials. It can break or be blocked without notice, and
YAZIO's terms may not allow it. The daily summary gives energy, macros and water. Fibre is not in
it: it is summed from the day's single entries and the fibre per gram of each product, which is
looked up once and kept in yazio_products.json (numbers only, no names).
"""

from __future__ import annotations

import getpass
import json
import logging
import os
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import config
from .csvstore import read_rows, write_rows

log = logging.getLogger(__name__)

FIELDS = ["date", "calories_kcal", "protein_g", "carbs_g", "fat_g", "water_ml", "fiber_g", "fiber_coverage_pct"]

# Nutrient keys in the daily summary: kcal for energy, grams for the macronutrients.
ENERGY, PROTEIN, CARBS, FAT = "energy.energy", "nutrient.protein", "nutrient.carb", "nutrient.fat"
# Fibre in a product's or recipe's nutrients; YAZIO's key is not documented, so the likely spellings
FIBER_KEYS = ("nutrient.dietaryfiber", "nutrient.dietary_fiber", "nutrient.fiber", "nutrient.fibre")
# The entries' kcal may differ this much from the daily summary; more means the mapping is wrong
FIBER_MAX_MISMATCH = 0.10

# Client credentials embedded in every YAZIO app installation (they identify the app, not you).
# Override with YAZIO_CLIENT_ID and YAZIO_CLIENT_SECRET if YAZIO ever rotates them.
_APP_CLIENT_ID = "1_4hiybetvfksgw40o0sog4s884kwc840wwso8go4k8c04goo4c"
_APP_CLIENT_SECRET = "6rok2m65xuskgkgogw40wkkk8sw0osg84s8cggsc4woos4s8o"

_TOKEN_FILE_NAME = "yazio_tokens.json"
_EXPIRY_MARGIN_S = 120


# --------------------------------------------------------------------------- tokens


def _token_file() -> Path:
    return config.YAZIO_TOKEN_DIR / _TOKEN_FILE_NAME


def _has_credentials() -> bool:
    return bool(os.environ.get("YAZIO_EMAIL") and os.environ.get("YAZIO_PASSWORD"))


def is_configured() -> bool:
    """True if tokens or login credentials exist, so a plain `sync` includes YAZIO without prompting."""
    return _token_file().exists() or bool(config.YAZIO_TOKENS_JSON) or _has_credentials()


def _load_tokens() -> dict[str, Any] | None:
    if _token_file().exists():
        return json.loads(_token_file().read_text(encoding="utf-8"))
    if config.YAZIO_TOKENS_JSON:
        return json.loads(config.YAZIO_TOKENS_JSON)
    return None


def _save_tokens(tokens: dict[str, Any]) -> None:
    """Persist the tokens (owner-only file). The refresh token may rotate on every refresh."""
    path = _token_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(tokens), encoding="utf-8")
    path.chmod(0o600)


def export_tokens() -> str:
    """Token JSON for the YAZIO_TOKENS_JSON secret. Grants account access: keep it private."""
    tokens = _load_tokens()
    if not tokens:
        raise config.SetupError("No YAZIO tokens found. Run `python -m selftopo yazio-login` first.")
    return json.dumps(tokens)


def _normalize(response: dict[str, Any]) -> dict[str, Any]:
    """Keep what is needed to continue later; add an absolute expiry if the server sent a lifetime."""
    tokens = {key: response[key] for key in ("access_token", "refresh_token", "token_type") if key in response}
    if "access_token" not in tokens:
        raise config.SetupError("YAZIO login response contained no access token.")
    if response.get("expires_in"):
        tokens["expires_at"] = time.time() + float(response["expires_in"])
    return tokens


def _token_request(payload: dict[str, Any]) -> dict[str, Any]:
    body = {
        "client_id": os.environ.get("YAZIO_CLIENT_ID", _APP_CLIENT_ID),
        "client_secret": os.environ.get("YAZIO_CLIENT_SECRET", _APP_CLIENT_SECRET),
        **payload,
    }
    response = requests.post(f"{config.YAZIO_API_URL}/oauth/token", json=body, timeout=30)
    if response.status_code in (400, 401, 403):
        raise config.SetupError(
            f"YAZIO refused the login (HTTP {response.status_code}). "
            "Wrong password, or the tokens expired: run `python -m selftopo yazio-login` again."
        )
    response.raise_for_status()
    return _normalize(response.json())


def login_interactive() -> dict[str, Any]:
    """Log in with email and password and store the tokens. The password is never saved.

    YAZIO_EMAIL and YAZIO_PASSWORD skip the prompts. In CI they come from repository secrets: set
    them for the first run, then delete the password secret again (the tokens are kept in the cache).
    """
    email = os.environ.get("YAZIO_EMAIL") or input("YAZIO email: ").strip()
    password = os.environ.get("YAZIO_PASSWORD") or getpass.getpass("YAZIO password: ")
    tokens = _token_request({"username": email, "password": password, "grant_type": "password"})
    _save_tokens(tokens)
    if "refresh_token" not in tokens:
        log.warning("YAZIO sent no refresh token: the login will stop working when the access token expires.")
    return tokens


def _refresh(tokens: dict[str, Any]) -> dict[str, Any]:
    if not tokens.get("refresh_token"):
        raise config.SetupError("YAZIO access token expired and no refresh token is stored. Log in again.")
    fresh = _token_request({"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
    fresh.setdefault("refresh_token", tokens["refresh_token"])  # some servers do not rotate it
    _save_tokens(fresh)
    log.info("YAZIO: access token refreshed")
    return fresh


def _expired(tokens: dict[str, Any]) -> bool:
    return "expires_at" in tokens and tokens["expires_at"] - time.time() < _EXPIRY_MARGIN_S


# --------------------------------------------------------------------------- API


class _Api:
    """Authenticated GET requests; refreshes the token once on 401 and retries."""

    def __init__(self) -> None:
        tokens = _load_tokens()
        if tokens is None:
            if config.running_in_ci() and not _has_credentials():
                raise config.SetupError(
                    "No YAZIO tokens. Run `python -m selftopo yazio-login` locally and store the output of "
                    "`yazio-tokens` in the YAZIO_TOKENS_JSON secret, or set the YAZIO_EMAIL and "
                    "YAZIO_PASSWORD secrets for one run."
                )
            tokens = login_interactive()
        elif _expired(tokens):
            tokens = self._renew(tokens)
        else:
            _save_tokens(tokens)  # also seeds the token file from the secret, so rotations persist
        self.tokens = tokens
        retry = Retry(total=4, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
        self.session = requests.Session()
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    @staticmethod
    def _renew(tokens: dict[str, Any]) -> dict[str, Any]:
        """Refresh the tokens; log in again with YAZIO_EMAIL and YAZIO_PASSWORD if that fails and they are set."""
        try:
            return _refresh(tokens)
        except config.SetupError:
            if not _has_credentials():
                raise
            log.warning("YAZIO: token refresh failed, logging in again with the stored credentials")
            return login_interactive()

    def get(self, path: str, **params: str) -> Any:
        for attempt in (1, 2):
            response = self.session.get(
                f"{config.YAZIO_API_URL}/{path}", params=params, timeout=30,
                headers={"Authorization": f"Bearer {self.tokens['access_token']}"},
            )
            if response.status_code == 401 and attempt == 1:
                self.tokens = self._renew(self.tokens)
                continue
            if response.status_code == 401:
                raise config.SetupError("YAZIO rejected the refreshed token. Run `yazio-login` again.")
            response.raise_for_status()
            return response.json()

    def close(self) -> None:
        self.session.close()


# --------------------------------------------------------------------------- parsing


def parse_daily_summary(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """Daily totals from `widgets/daily-summary`, or None for a day without any entry.

    The summary lists nutrients per meal; they are summed here. A day with water but no food keeps
    the nutrient columns empty instead of 0, so it does not look like a day of fasting.
    """
    payload = payload or {}
    meals = payload.get("meals") or {}
    totals = {ENERGY: 0.0, PROTEIN: 0.0, CARBS: 0.0, FAT: 0.0}
    for meal in meals.values() if isinstance(meals, dict) else []:
        nutrients = (meal or {}).get("nutrients") or {}
        for key in totals:
            if nutrients.get(key) is not None:
                totals[key] += float(nutrients[key])

    water = payload.get("water_intake")
    water_ml = round(float(water)) if water else None
    has_food = totals[ENERGY] > 0
    if not has_food and not water_ml:
        return None
    return {
        "calories_kcal": round(totals[ENERGY]) if has_food else None,
        "protein_g": round(totals[PROTEIN], 1) if has_food else None,
        "carbs_g": round(totals[CARBS], 1) if has_food else None,
        "fat_g": round(totals[FAT], 1) if has_food else None,
        "water_ml": water_ml,
    }


# --------------------------------------------------------------------------- fibre


def _number(value: Any) -> float | None:
    try:
        return None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        return None


def fiber_value(nutrients: Any) -> float | None:
    """Fibre in a nutrients dict under any of FIBER_KEYS, or None."""
    if not isinstance(nutrients, dict):
        return None
    for key in FIBER_KEYS:
        if (value := _number(nutrients.get(key))) is not None:
            return value
    return None


def entries(items: Any) -> list[tuple[str, dict[str, Any]]]:
    """The day's single entries as (kind, entry): "product", "recipe" or "simple".

    `user/consumed-items` gives either one list or a dict of lists (products, recipe_portions,
    simple_products). Anything else raises ValueError, so the day keeps its fibre empty.
    """
    if isinstance(items, list):
        lists = [items]
    elif isinstance(items, dict):
        lists = [v for v in items.values() if isinstance(v, list)]
    else:
        raise ValueError("consumed items: unknown shape")
    out = []
    for entry in (e for one in lists for e in one):
        if not isinstance(entry, dict):
            raise ValueError("consumed items: entry is not an object")
        kind = "product" if entry.get("product_id") else "recipe" if entry.get("recipe_id") else "simple"
        out.append((kind, entry))
    return out


def per_unit(response: Any) -> dict[str, float | None] | None:
    """kcal and fibre per gram of a product (or per portion of a recipe), from its lookup."""
    nutrients = (response or {}).get("nutrients") if isinstance(response, dict) else None
    kcal = _number((nutrients or {}).get(ENERGY))
    if kcal is None:
        return None
    return {"kcal": kcal, "fiber": fiber_value(nutrients)}


def parse_fiber(items: Any, summary_kcal: float | None, lookup) -> tuple[float | None, float | None]:
    """Fibre in g and its coverage in % of the day's kcal, or (None, None).

    `lookup(kind, id)` gives {"kcal", "fiber"} per gram (product) or per portion (recipe), or None.
    Coverage is the share of the summary's kcal that comes from entries with a known fibre value.
    If the entries' kcal differ from the summary by more than FIBER_MAX_MISMATCH (only too much
    counts when a lookup failed), the amounts were read wrongly and both stay empty.
    """
    if not summary_kcal or summary_kcal <= 0:
        return None, None
    try:
        day = entries(items)
    except ValueError:
        return None, None
    if not day:
        return None, None
    kcal_all = kcal_fiber = fiber = 0.0
    complete = True
    for kind, entry in day:
        if kind == "simple":
            info, factor = per_unit(entry), 1.0
        elif kind == "product":
            info, factor = lookup("product", str(entry["product_id"])), _number(entry.get("amount"))
        else:
            info, factor = lookup("recipe", str(entry["recipe_id"])), _number(entry.get("portion_count")) or 1.0
        if info is None or factor is None:
            complete = False
            continue
        kcal = info["kcal"] * factor
        kcal_all += kcal
        if info.get("fiber") is not None:
            kcal_fiber += kcal
            fiber += info["fiber"] * factor
    if kcal_all > summary_kcal * (1 + FIBER_MAX_MISMATCH):
        return None, None
    if complete and kcal_all < summary_kcal * (1 - FIBER_MAX_MISMATCH):
        return None, None
    return round(fiber, 1), round(min(100.0, kcal_fiber / summary_kcal * 100))


class Lookups:
    """kcal and fibre per product and recipe, cached in yazio_products.json across syncs.

    Only successful lookups are stored; a failed one is tried again at the next sync.
    """

    def __init__(self, api: Any, path: Path) -> None:
        self.api, self.path = api, path
        try:
            self.cache = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.cache = {}
        for kind in ("product", "recipe"):
            self.cache.setdefault(kind, {})
        self.failed: set[tuple[str, str]] = set()

    def __call__(self, kind: str, key: str) -> dict[str, float | None] | None:
        if key in self.cache[kind]:
            return self.cache[kind][key]
        if (kind, key) in self.failed:
            return None
        try:
            info = per_unit(self.api.get(f"{kind}s/{key}"))
        except (requests.RequestException, ValueError) as exc:
            log.debug("YAZIO: %s %s not found: %s", kind, key, exc)
            info = None
        time.sleep(config.YAZIO_REQUEST_DELAY_S)
        if info is None:
            self.failed.add((kind, key))
            return None
        self.cache[kind][key] = info
        return info

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cache, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def day_fiber(api: Any, day: date, summary_kcal: float | None, lookup: Lookups) -> dict[str, Any]:
    """fiber_g and fiber_coverage_pct of one day; both empty when the entries cannot be read."""
    if not summary_kcal:
        return {}
    try:
        items = api.get("user/consumed-items", date=day.isoformat())
    except (requests.RequestException, ValueError) as exc:
        log.warning("YAZIO: entries of %s not read (%s); fibre stays empty", day, exc)
        return {}
    fiber, coverage = parse_fiber(items, summary_kcal, lookup)
    return {"fiber_g": fiber, "fiber_coverage_pct": coverage} if fiber is not None else {}


# --------------------------------------------------------------------------- sync


def sync(days: int, refresh: bool = False) -> None:  # noqa: ARG001 - the window is always replaced
    """Replace the last `days` days with fresh data and keep older rows.

    The window is replaced as a whole, so entries edited or deleted in YAZIO are picked up. Days
    without any entry produce no row. Fibre comes from the single entries (see `day_fiber`).
    """
    today = config.today()
    since = today - timedelta(days=days - 1)
    api = _Api()
    lookup = Lookups(api, config.YAZIO_PRODUCTS_JSON)
    fetched: list[dict[str, Any]] = []
    try:
        for offset in range(days):
            day = since + timedelta(days=offset)
            row = parse_daily_summary(api.get("user/widgets/daily-summary", date=day.isoformat()))
            if row:
                row.update(day_fiber(api, day, row["calories_kcal"], lookup))
                fetched.append({"date": day.isoformat(), **row})
            if offset % 50 == 49:
                log.info("YAZIO: %d/%d days", offset + 1, days)
            time.sleep(config.YAZIO_REQUEST_DELAY_S)
    finally:
        api.close()
        lookup.save()

    kept = [row for row in read_rows(config.NUTRITION_CSV) if date.fromisoformat(row["date"]) < since]
    count = write_rows(config.NUTRITION_CSV, FIELDS, sorted(kept + fetched, key=lambda row: row["date"]))
    log.info("YAZIO: %d days in %s (%d logged in the last %d days)", count, config.NUTRITION_CSV, len(fetched), days)


DUMP_LOOKUPS = 5  # products and recipes looked up per dump


def _try(api: _Api, path: str, **params: str) -> Any:
    """One GET for the dump; an error becomes a short note in the file instead of stopping it."""
    try:
        time.sleep(config.YAZIO_REQUEST_DELAY_S)
        return api.get(path, **params)
    except requests.RequestException as exc:
        return {"error": str(exc)[:200]}


def _ids(entries: Any, key: str) -> list[Any]:
    """Distinct ids under `key`, in order of first appearance."""
    return list(dict.fromkeys(e.get(key) for e in entries or [] if isinstance(e, dict)))


def dump_raw(day: date) -> Path:
    """Save the raw responses of one day, to check the field mapping against the real app data."""
    api = _Api()
    try:
        data = {
            "daily-summary": api.get("user/widgets/daily-summary", date=day.isoformat()),
            "water-intake": api.get("user/water-intake", date=day.isoformat()),
        }
        # The single entries and a few of their products: to see where fibre and other nutrients
        # beyond the four in the summary are, before the sync reads them. Each lookup is optional,
        # so an endpoint YAZIO does not have only leaves its error in the file.
        data["consumed-items"] = _try(api, "user/consumed-items", date=day.isoformat())
        # Either one list of entries or a dict of lists (products, recipe_portions, simple_products)
        items = data["consumed-items"]
        lists = [items] if isinstance(items, list) else [v for v in (items or {}).values() if isinstance(v, list)]
        entries = [e for entries in lists for e in entries]
        product_ids = _ids(entries, "product_id")
        recipe_ids = _ids(entries, "recipe_id")
        data["products"] = {pid: _try(api, f"products/{pid}") for pid in product_ids[:DUMP_LOOKUPS] if pid}
        data["recipes"] = {rid: _try(api, f"recipes/{rid}") for rid in recipe_ids[:DUMP_LOOKUPS] if rid}
    finally:
        api.close()
    config.DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    path = config.DEBUG_DIR / f"yazio_raw_{day.isoformat()}.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
