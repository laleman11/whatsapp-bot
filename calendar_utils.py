"""Utility functions for working with Google Calendar."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict

import pytz
from dateutil import parser as date_parser
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

_logger = logging.getLogger(__name__)
_service = None

SCOPES = ["https://www.googleapis.com/auth/calendar"]

TOKEN_PATH = Path(os.getenv("GOOGLE_OAUTH_TOKEN", "token.json"))


def _get_service():
    """Build and cache a Google Calendar service client using configured credentials."""
    global _service
    if _service is not None:
        return _service

    auth_mode = os.getenv("GOOGLE_AUTH_MODE", "service").lower()

    if auth_mode == "oauth":
        creds = _load_oauth_credentials()
    else:
        creds = _load_service_account_credentials()

    _service = build("calendar", "v3", credentials=creds, cache_discovery=False)
    return _service


def _load_service_account_credentials():
    credentials_json = os.getenv("GOOGLE_CREDENTIALS")
    if not credentials_json:
        raise RuntimeError(
            "GOOGLE_CREDENTIALS environment variable must contain service account JSON."
        )

    try:
        info = json.loads(credentials_json)
    except json.JSONDecodeError as exc:
        raise RuntimeError("GOOGLE_CREDENTIALS must be valid JSON.") from exc

    return service_account.Credentials.from_service_account_info(info, scopes=SCOPES)


def _load_oauth_credentials():
    if not TOKEN_PATH.exists():
        raise RuntimeError(
            "OAuth token not found. Run oauth_autorize.py to generate token.json or set GOOGLE_OAUTH_TOKEN."
        )

    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())

    return creds


def _coerce_datetime(date_str: str, time_str: str) -> datetime:
    """Convert date and time strings into a timezone-aware datetime."""
    if not date_str:
        raise ValueError("Appointment date is required.")
    if not time_str:
        raise ValueError("Appointment time is required.")

    timezone_name = os.getenv("GOOGLE_CALENDAR_TIMEZONE", "UTC")
    try:
        tzinfo = pytz.timezone(timezone_name)
    except Exception as exc:  # pragma: no cover - defensive programming
        raise RuntimeError(f"Invalid timezone '{timezone_name}' for calendar events.") from exc

    date_part = date_parser.parse(date_str).date()
    time_part = date_parser.parse(time_str).time()
    localized = tzinfo.localize(datetime.combine(date_part, time_part))
    return localized


def create_event(appt: Dict[str, str]) -> str:
    """Create a calendar event for the appointment and return the event link."""
    for field in ("person", "date", "time"):
        if not appt.get(field):
            raise ValueError(f"Appointment is missing required field: {field}")

    service = _get_service()
    calendar_id = os.getenv("GOOGLE_CALENDAR_ID")
    if not calendar_id:
        raise RuntimeError("GOOGLE_CALENDAR_ID environment variable must be set.")

    start_dt = _coerce_datetime(appt["date"], appt["time"])
    end_dt = start_dt + timedelta(hours=1)

    summary = f"Meeting with {appt['person']}"
    description_lines = [
        'Scheduled automatically via WhatsApp scheduler bot.',
        f"Participant: {appt['person']}",
    ]
    if appt.get('email'):
        description_lines.append(f"Invitee email: {appt['email']}")
    if appt.get('message_excerpt'):
        description_lines.append(f"Message: {appt['message_excerpt']}")
    description = '\n'.join(description_lines)

    allow_attendees = os.getenv("GOOGLE_ALLOW_ATTENDEES", "false").lower() in {"true", "1", "yes"}

    body = {
        "summary": summary,
        "description": description,
        "start": {"dateTime": start_dt.isoformat()},
        "end": {"dateTime": end_dt.isoformat()},
    }

    if allow_attendees and appt.get("email"):
        body["attendees"] = [{"email": appt["email"]}]

    send_updates = os.getenv("GOOGLE_SEND_UPDATES", "none")
    if not allow_attendees:
        send_updates = "none"

    try:
        event = (
            service.events()
            .insert(calendarId=calendar_id, body=body, sendUpdates=send_updates)
            .execute()
        )
    except Exception as exc:  # pragma: no cover - API error surface
        _logger.exception("Failed to create Google Calendar event")
        raise RuntimeError(f"Failed to create calendar event: {exc}") from exc

    return event.get("htmlLink", "")
