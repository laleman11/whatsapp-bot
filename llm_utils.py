"""Utility functions for interacting with Azure OpenAI via HTTP requests."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Dict, Tuple

import httpx
import pytz
from dateparser import parse as parse_date
from dateparser.search import search_dates

_logger = logging.getLogger(__name__)
_http_client: httpx.Client | None = None


def _current_time_context() -> Tuple[datetime, pytz.BaseTzInfo, str]:
    """Return the current localized datetime, timezone info, and timezone name."""
    timezone_name = os.getenv("GOOGLE_CALENDAR_TIMEZONE", "UTC")
    try:
        tzinfo = pytz.timezone(timezone_name)
    except Exception:  # pragma: no cover - fallback when env is invalid
        tzinfo = pytz.UTC
        timezone_name = "UTC"
    now = datetime.now(tzinfo)
    return now, tzinfo, timezone_name


def _get_http_client() -> httpx.Client:
    """Create a shared HTTP client for Azure OpenAI requests."""
    global _http_client
    if _http_client is None:
        _http_client = httpx.Client(timeout=httpx.Timeout(30.0))
    return _http_client


def _build_request_payload(text: str, now: datetime, timezone_name: str) -> dict:
    """Return the JSON payload for the chat completions endpoint."""
    today = now.date().isoformat()
    current_time = now.strftime("%H:%M")
    system_prompt = (
        f"Today is {today} and the current time is {current_time} {timezone_name}. You are a helpful assistant that extracts scheduling details from WhatsApp messages. "
        "Return a JSON object with the fields person, date, and time. "
        "Use ISO formats (YYYY-MM-DD for date and HH:MM in 24-hour time). "
        "If the user omits the year, assume the next occurrence on or after today. "
        "If the mentioned date has already passed this year, roll it forward to the next year. "
        "If the user provides relative timing (e.g., \"in 10 minutes\"), convert it into an absolute date and time after the current moment. "
        "If information is missing, use an empty string for that field."
    )
    return {
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }


def _combine_llm_datetime(date_str: str, time_str: str, tzinfo: pytz.BaseTzInfo) -> datetime | None:
    """Combine ISO date and time strings into a timezone-aware datetime."""
    if not date_str or not time_str:
        return None
    try:
        naive = datetime.fromisoformat(f"{date_str}T{time_str}")
    except ValueError:
        return None
    return tzinfo.localize(naive)


def _find_future_datetime(text: str, now: datetime, tzinfo: pytz.BaseTzInfo, timezone_name: str) -> datetime | None:
    """Search the text for a future datetime using natural language parsing."""
    settings = {
        "RELATIVE_BASE": now,
        "RETURN_AS_TIMEZONE_AWARE": True,
        "TIMEZONE": timezone_name,
        "TO_TIMEZONE": timezone_name,
    }

    candidates = []
    for phrase, dt in search_dates(text, settings=settings) or []:
        if dt is None:
            continue
        candidates.append(dt)

    if not candidates:
        dt = parse_date(text, settings=settings)
        if dt:
            candidates.append(dt)

    for dt in candidates:
        localized = dt.astimezone(tzinfo) if dt.tzinfo else tzinfo.localize(dt)
        if localized >= now:
            return localized
    return None


def extract_appointment(text: str) -> Dict[str, str]:
    """Use Azure OpenAI to extract appointment details from a natural language message."""
    if not text:
        raise ValueError("Cannot extract appointment details from an empty message.")

    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT")
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    api_version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-15-preview")

    if not endpoint or not api_key or not deployment:
        raise RuntimeError(
            "Azure OpenAI configuration requires AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, and AZURE_OPENAI_DEPLOYMENT."
        )

    now, tzinfo, timezone_name = _current_time_context()
    payload = _build_request_payload(text, now, timezone_name)

    url = (
        endpoint.rstrip("/")
        + f"/openai/deployments/{deployment}/chat/completions?api-version={api_version}"
    )

    client = _get_http_client()

    try:
        response = client.post(
            url,
            headers={
                "Content-Type": "application/json",
                "api-key": api_key,
            },
            json=payload,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:  # pragma: no cover - network error handling
        body = exc.response.text
        status = exc.response.status_code
        _logger.error("Azure OpenAI request failed (%s): %s", status, body)
        raise RuntimeError(
            f"Azure OpenAI request failed (status {status}): {body}"
        ) from exc
    except httpx.HTTPError as exc:  # pragma: no cover - connection errors
        _logger.exception("Azure OpenAI request failed")
        raise RuntimeError(f"Azure OpenAI request failed: {exc}") from exc

    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        result = json.loads(content)
    except (KeyError, IndexError, json.JSONDecodeError) as exc:
        _logger.exception("Failed to parse Azure OpenAI response: %s", response.text)
        raise RuntimeError("Could not parse appointment details from LLM response.") from exc

    for key in ("person", "date", "time"):
        result.setdefault(key, "")

    inferred_dt = _combine_llm_datetime(result.get("date", ""), result.get("time", ""), tzinfo)
    if inferred_dt is None or inferred_dt < now:
        natural_dt = _find_future_datetime(text, now, tzinfo, timezone_name)
        if natural_dt:
            result["date"] = natural_dt.date().isoformat()
            result["time"] = natural_dt.strftime("%H:%M")

    return {
        "person": str(result.get("person", "")).strip(),
        "date": str(result.get("date", "")).strip(),
        "time": str(result.get("time", "")).strip(),
    }
