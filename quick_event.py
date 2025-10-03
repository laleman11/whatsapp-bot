"""Create a sample Google Calendar event for tomorrow at noon using the existing credentials."""

from __future__ import annotations

import datetime as dt
import os

from calendar_utils import create_event
from dotenv import load_dotenv


def main() -> None:
    """Create a simple test event for tomorrow at 12:00."""
    load_dotenv()

    tomorrow = dt.date.today() + dt.timedelta(days=1)
    appointment = {
        "person": "Test Event",
        "date": tomorrow.isoformat(),
        "time": "12:00",
        "email": os.getenv("TEST_EVENT_EMAIL", os.getenv("DEFAULT_INVITEE_EMAIL", "")),
        "message_excerpt": "Auto-created test event via quick_event.py",
    }

    event_link = create_event(appointment)
    print("Event created:", event_link or "<no link returned>")


if __name__ == "__main__":
    main()
