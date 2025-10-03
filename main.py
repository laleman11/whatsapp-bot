"""FastAPI app that powers a conversational WhatsApp scheduling assistant."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict

from dotenv import load_dotenv
from fastapi import FastAPI, Form
from fastapi.responses import PlainTextResponse

from calendar_utils import create_event
from llm_utils import extract_appointment

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("scheduler_bot")

load_dotenv()

app = FastAPI(title="WhatsApp Scheduler Bot")

# Minimal in-memory session store. Replace with persistent storage for production usage.
_session_state: Dict[str, Dict[str, Any]] = {}
_EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_EXIT_KEYWORDS = {"exit", "quit", "bye", "goodbye", "finish", "stop", "end"}


@app.post("/webhook")
async def whatsapp_webhook(
    from_number: str = Form(alias="From"),
    body: str = Form(alias="Body"),
) -> PlainTextResponse:
    """Handle incoming WhatsApp messages and respond conversationally."""
    logger.info("Received message from %s: %s", from_number, body)

    state = _session_state.setdefault(
        from_number,
        {
            "greeted": False,
            "name": "",
            "email": "",
            "pending_confirmation": False,
            "appointment": {"person": "", "date": "", "time": ""},
            "last_message": "",
        },
    )

    message_text = body.strip()
    lower_text = message_text.lower()

    if _is_exit_command(lower_text):
        _session_state.pop(from_number, None)
        farewell = (
            "Thanks for using the scheduling assistant. "
            "Send me a message anytime you want to book another meeting. Talk soon!"
        )
        return PlainTextResponse(content=_build_twiml(farewell), media_type="application/xml")

    if not state["greeted"]:
        state["greeted"] = True
        message = _welcome_message()
        return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

    if not state["name"]:
        name = _clean_name(message_text)
        if not name:
            message = "I didn't catch your name. What should I call you?"
            return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")
        state["name"] = name
        message = _ask_for_email(name)
        return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

    if not state["email"]:
        if not _is_valid_email(message_text):
            message = (
                "I need a valid email to send the confirmation. "
                "Make sure it follows the format name@example.com and try again."
            )
            return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")
        state["email"] = message_text
        message = _prompt_for_details(state["name"])
        return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

    if state["pending_confirmation"]:
        return _handle_confirmation_response(from_number, state, message_text)

    try:
        extracted = extract_appointment(message_text)
    except Exception:
        logger.exception("Failed to parse appointment from message")
        message = (
            "I couldn't interpret the appointment details. "
            "Could you tell me who it's with, the date, or the time?"
        )
        return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

    appointment = state["appointment"]
    for field in ("person", "date", "time"):
        value = extracted.get(field, "")
        if value:
            appointment[field] = value

    missing = [field for field, value in appointment.items() if not value]
    if missing:
        message = _missing_details_prompt(missing, appointment)
        return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

    state["pending_confirmation"] = True
    state["last_message"] = message_text
    message = _build_confirmation_prompt(appointment, state)
    return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")


def _handle_confirmation_response(from_number: str, state: Dict[str, Any], message_text: str) -> PlainTextResponse:
    """Process the user's reply after we proposed an appointment."""
    lower = message_text.lower().strip()

    if lower in {"yes", "y", "confirm", "ok", "sure", "sounds good", "correct"}:
        appointment = state.get("appointment", {}).copy()
        if not all(appointment.get(field) for field in ("person", "date", "time")):
            state["pending_confirmation"] = False
            message = "I lost track of the details. Could you share them again?"
            return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

        payload = dict(appointment)
        payload["email"] = state["email"]
        if state.get("last_message"):
            payload["message_excerpt"] = state["last_message"][:120]

        try:
            event_link = create_event(payload)
        except Exception as exc:
            logger.exception("Failed to create Google Calendar event")
            state["pending_confirmation"] = False
            state["last_message"] = ""
            message = (
                "I tried to create the calendar event but something went wrong. "
                f"Details: {exc}. Please review the configuration or try again later."
            )
            return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

        message = _build_final_message(appointment, state, event_link)
        _session_state.pop(from_number, None)
        return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

    if lower in {"no", "change", "edit", "fix", "wrong", "modify"}:
        state["pending_confirmation"] = False
        state["last_message"] = ""
        state["appointment"] = {"person": "", "date": "", "time": ""}
        message = "No problem. Let's adjust it—tell me the updated details whenever you're ready."
        return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")

    message = "Please reply with 'yes' to confirm or 'no' if something needs to change."
    return PlainTextResponse(content=_build_twiml(message), media_type="application/xml")


def _missing_details_prompt(missing: list[str], appointment: dict[str, str]) -> str:
    """Prompt the user for any appointment details that are still missing."""
    labels = {
        "person": "who you'll meet with",
        "date": "the date",
        "time": "the time",
    }
    pieces = [labels[field] for field in missing]
    if len(pieces) == 1:
        needs = pieces[0]
    elif len(pieces) == 2:
        needs = " and ".join(pieces)
    else:
        needs = ", ".join(pieces[:-1]) + f", and {pieces[-1]}"

    hints = []
    if appointment.get("person") and "person" not in missing:
        hints.append(f"person: {appointment['person']}")
    if appointment.get("date") and "date" not in missing:
        hints.append(f"date: {appointment['date']}")
    if appointment.get("time") and "time" not in missing:
        hints.append(f"time: {appointment['time']}")

    prefix = "Great, I already have " + ", ".join(hints) + ". " if hints else ""
    return f"{prefix}Could you let me know {needs}?"


def _build_confirmation_prompt(appointment: dict[str, str], state: Dict[str, Any]) -> str:
    """Return the confirmation message once all fields are known."""
    return (
        f"Got it, {state['name']}. We'll schedule with {appointment['person']} on {appointment['date']} "
        f"at {appointment['time']}. Can you confirm that everything looks good?"
    )


def _build_final_message(appointment: dict[str, str], state: Dict[str, Any], event_link: str) -> str:
    """Return the final confirmation message once the user approves the appointment."""
    lines = [
        f"Perfect {state['name']}, I'll book the meeting with {appointment['person']} on {appointment['date']} "
        f"at {appointment['time']}.",
        f"You'll receive the invite at {state['email']} shortly.",
    ]
    if event_link:
        lines.append(f"Calendar event: {event_link}")
    lines.append("That's all set. If you need another appointment, just say hi anytime.")
    return "\n".join(lines)


def _is_exit_command(text: str) -> bool:
    """Return True if the user wants to end the conversation."""
    normalized = text.strip()
    return normalized in _EXIT_KEYWORDS


def _clean_name(raw: str) -> str:
    """Extract a simple name string from the user's message."""
    cleaned = raw.strip()
    lowered = cleaned.lower()
    prefixes = ["my name is", "i'm", "i am", "this is", "hey it's", "hey, it's"]
    for prefix in prefixes:
        if lowered.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
            break
    return cleaned.title() if cleaned else ""


def _is_valid_email(value: str) -> bool:
    """Return True if the provided string looks like a valid email address."""
    return bool(_EMAIL_REGEX.match(value.strip()))


def _welcome_message() -> str:
    """Return an introduction message for first-time contacts."""
    return (
        "Hi there! I'm your WhatsApp scheduling assistant. "
        "To get started, what's your name?"
    )


def _ask_for_email(name: str) -> str:
    """Ask the user for their email address once the name is known."""
    return (
        f"Thanks, {name}. What's the best email to send your confirmation?"
    )


def _prompt_for_details(name: str) -> str:
    """Prompt the user to share appointment details once email is captured."""
    return (
        f"Awesome, {name}. Tell me who you want to meet with and when. "
        "You can share everything at once or send the details one by one."
    )


def _build_twiml(message: str) -> str:
    """Return a TwiML payload wrapping the message."""
    escaped = message.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response><Message>{escaped}</Message></Response>'
    )


@app.get("/health")
def healthcheck() -> dict[str, str]:
    """Return a simple health check payload."""
    return {"status": "ok"}
