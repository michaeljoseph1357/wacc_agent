"""
Federal Reserve (FRED) data fetching tools.
Provides functions to retrieve US Treasury yields and corporate bond yields.
"""

import os
from datetime import datetime, timedelta

import requests
from dotenv import load_dotenv

load_dotenv()

from src.config.settings import (
    FRED_SERIES_CODES as SERIES_CODES,
    FRED_BASE_URL,
    FRED_LOOKBACK_DAYS,
    REQUEST_TIMEOUT,
    USER_AGENT,
)
from src.data.corporate_yield_series import (
    CORPORATE_YIELD_SERIES_BY_KEY,
    DEFAULT_CORPORATE_YIELD_KEY,
)

FRED_API_URL = f"{FRED_BASE_URL}series/observations"


def fetch_fred_treasury_yield(date_str: str, term: str = "10-year") -> dict:
    """
    Fetch US Treasury yield for a specific date from FRED.

    If the exact date has no data (weekend/holiday), returns the most recent
    available data from the preceding 10 days.

    Args:
        date_str: Date in ISO format "YYYY-MM-DD" (e.g., "2024-03-15")
        term: "10-year" or "20-year"

    Returns:
        dict: {
            "rate": float,
            "rate_percent": str,
            "source": str,
            "series_code": str,
            "date": str,
            "requested_date": str,
            "term": str,
            "url": str,
            "note": str (optional - only if fallback date used)
        }

        OR

        dict: {"error": str} if request fails
    """

    # Validate term
    if term not in SERIES_CODES:
        return {
            "error": f"Invalid term '{term}'. Must be one of: {list(SERIES_CODES.keys())}"
        }

    api_key = os.getenv("FRED_API_KEY")
    if not api_key:
        return {"error": "FRED_API_KEY environment variable not set"}

    series_code = SERIES_CODES[term]
    lookback_days = FRED_LOOKBACK_DAYS

    # Convert ISO date to datetime and calculate lookback
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return {"error": f"Invalid date format: {date_str}. Expected YYYY-MM-DD"}

    start_date = target_date - timedelta(days=lookback_days)

    params = {
        "api_key": api_key,
        "series_id": series_code,
        "observation_start": start_date.strftime("%Y-%m-%d"),
        "observation_end": target_date.strftime("%Y-%m-%d"),
        "file_type": "json",
        "frequency": "d",  # daily
        "sort_order": "asc",
    }

    headers = {
        "User-Agent": USER_AGENT
    }

    # Make the request
    try:
        response = requests.get(FRED_API_URL, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
    except requests.exceptions.RequestException as exc:
        return {"error": f"Network request failed: {str(exc)}"}

    if response.status_code != 200:
        return {"error": f"Request failed with status {response.status_code}"}

    try:
        data = response.json()
    except ValueError as exc:
        return {"error": f"Failed to parse response JSON: {str(exc)}"}

    observations = data.get("observations", [])
    if not observations:
        return {
            "error": (
                f"No {term} Treasury data available for {date_str} "
                f"or the preceding {lookback_days} days"
            )
        }

    latest_valid_observation = None
    for observation in reversed(observations):
        value = observation.get("value")
        if value in (None, "", ".", "NaN"):
            continue

        observation_date_str = observation.get("date")
        try:
            observation_date = datetime.strptime(observation_date_str, "%Y-%m-%d")
        except (TypeError, ValueError):
            continue

        try:
            rate_value = float(value)
        except ValueError:
            continue

        latest_valid_observation = (observation_date, rate_value)
        break

    if latest_valid_observation is None:
        return {
            "error": (
                f"No valid {term} Treasury data available for {date_str} "
                f"or the preceding {lookback_days} days"
            )
        }

    observation_date, rate_value = latest_valid_observation

    result = {
        "rate": rate_value,
        "rate_percent": f"{rate_value:.4f}%",
        "source": "Federal Reserve Economic Data (FRED)",
        "series_code": series_code,
        "date": observation_date.strftime("%Y-%m-%d"),
        "requested_date": date_str,
        "term": term,
        "url": f"https://fred.stlouisfed.org/series/{series_code}",
    }

    if observation_date.date() != target_date.date():
        result[
            "note"
        ] = (
            f"Requested date {date_str} not available (weekend/holiday). "
            f"Using most recent: {observation_date.strftime('%Y-%m-%d')}"
        )

    return result


def _fetch_corporate_yield_series(date_str: str, instrument_key: str) -> dict:
    """Internal helper to fetch any supported corporate yield series."""
    api_key = os.getenv("FRED_API_KEY")
    if not api_key:
        return {"error": "FRED_API_KEY environment variable not set"}

    entry = CORPORATE_YIELD_SERIES_BY_KEY.get(instrument_key)
    if not entry:
        return {
            "error": (
                f"Unsupported corporate yield instrument '{instrument_key}'. "
                "Please choose a valid key."
            )
        }

    series_code = entry["series_id"]
    lookback_days = entry.get("lookback_days", 45)
    freq_param = entry.get("fred_frequency_param")

    # Convert ISO date to datetime and calculate lookback
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return {"error": f"Invalid date format: {date_str}. Expected YYYY-MM-DD"}

    start_date = target_date - timedelta(days=lookback_days)

    params = {
        "api_key": api_key,
        "series_id": series_code,
        "observation_start": start_date.strftime("%Y-%m-%d"),
        "observation_end": target_date.strftime("%Y-%m-%d"),
        "file_type": "json",
        "sort_order": "asc",
    }
    if freq_param:
        params["frequency"] = freq_param

    headers = {"User-Agent": USER_AGENT}

    # Make the request
    try:
        response = requests.get(
            FRED_API_URL, params=params, headers=headers, timeout=REQUEST_TIMEOUT
        )
    except requests.exceptions.RequestException as exc:
        return {"error": f"Network request failed: {str(exc)}"}

    if response.status_code != 200:
        return {"error": f"Request failed with status {response.status_code}"}

    try:
        data = response.json()
    except ValueError as exc:
        return {"error": f"Failed to parse response JSON: {str(exc)}"}

    observations = data.get("observations", [])
    if not observations:
        return {
            "error": (
                f"No {entry['label']} data available for {date_str} "
                f"or the preceding {lookback_days} days"
            )
        }

    # Find the most recent valid observation (on or before requested date)
    latest_valid_observation = None
    for observation in reversed(observations):
        value = observation.get("value")
        if value in (None, "", ".", "NaN"):
            continue

        observation_date_str = observation.get("date")
        try:
            observation_date = datetime.strptime(observation_date_str, "%Y-%m-%d")
            if observation_date.date() > target_date.date():
                continue
        except (TypeError, ValueError):
            continue

        try:
            rate_value = float(value)
        except ValueError:
            continue

        latest_valid_observation = (observation_date, rate_value)
        break

    if latest_valid_observation is None:
        return {
            "error": (
                f"No valid {entry['label']} data available for {date_str} "
                f"or the preceding {lookback_days} days"
            )
        }

    observation_date, rate_value = latest_valid_observation

    result = {
        "rate": rate_value,
        "rate_percent": f"{rate_value:.4f}%",
        "source": entry["source"],
        "series_code": series_code,
        "instrument_key": entry["key"],
        "instrument_label": entry["label"],
        "rating_band": entry["rating_band"],
        "category": entry["category"],
        "instrument_type": entry["instrument_type"],
        "date": observation_date.strftime("%Y-%m-%d"),
        "requested_date": date_str,
        "url": f"https://fred.stlouisfed.org/series/{series_code}",
        "frequency": entry.get("publication_frequency", "N/A"),
    }

    if observation_date.date() != target_date.date():
        result["note"] = (
            f"{entry['label']} series did not publish data on {date_str}. "
            f"Using most recent observation: {observation_date.strftime('%Y-%m-%d')}"
        )

    return result


def fetch_fred_corporate_yield(date_str: str, instrument_key: str) -> dict:
    """
    Fetch a corporate bond yield for a specific instrument from FRED.

    Args:
        date_str: Date in ISO format "YYYY-MM-DD" (e.g., "2024-03-15")
        instrument_key: Key from corporate_yield_series metadata (e.g., "ice_bbb")

    Returns:
        dict with rate metadata or {"error": str}
    """

    return _fetch_corporate_yield_series(date_str, instrument_key)


def fetch_fred_baa_yield(date_str: str) -> dict:
    """
    Backwards-compatible helper for Moody's Seasoned Baa yield.
    """

    return _fetch_corporate_yield_series(date_str, DEFAULT_CORPORATE_YIELD_KEY)

