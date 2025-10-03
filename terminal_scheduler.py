"""Interactive terminal tool for testing the scheduler bot without external services."""

from __future__ import annotations

import argparse
import json
import sys

from dotenv import load_dotenv
from llm_utils import extract_appointment


load_dotenv()


def _format_output(result: dict[str, str]) -> str:
    """Convert the LLM result into a pretty JSON string for display."""
    return json.dumps(result, indent=2, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    """Run the terminal scheduler flow."""
    parser = argparse.ArgumentParser(description="Extract appointment details from a message.")
    parser.add_argument(
        "message",
        nargs="?",
        help="WhatsApp-style message describing the appointment (prompted if omitted).",
    )
    args = parser.parse_args(argv)

    message = args.message
    if not message:
        try:
            message = input("Enter a scheduling message: ")
        except EOFError:
            print("No message provided.", file=sys.stderr)
            return 1

    try:
        appointment = extract_appointment(message)
    except Exception as exc:
        print(f"Failed to extract appointment: {exc}", file=sys.stderr)
        return 1

    print("Extracted appointment details:")
    print(_format_output(appointment))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
