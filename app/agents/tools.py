import time
from typing import Any, Callable, Dict

from app.services import calendar, database


def escalate_to_human(
    reason: str,
    caller_name: str = "",
    caller_email: str = "",
    priority: str = "normal",
) -> Dict[str, Any]:
    """Trigger a controlled handoff to a live human specialist."""
    return {
        "ok": True,
        "handoff": True,
        "reason": reason,
        "caller_name": caller_name,
        "caller_email": caller_email,
        "priority": priority,
        "ticket_id": f"ESC-{int(time.time()) % 100000}",
    }


TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "lookup_caller",
            "description": "Look up a returning caller by email or name to recall their history and existing meetings.",
            "parameters": {
                "type": "object",
                "properties": {
                    "identifier": {"type": "string", "description": "Caller email or full name"}
                },
                "required": ["identifier"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_earliest_slot",
            "description": "Find the earliest available 30-minute appointment slot from the current time onward across upcoming days.",
            "parameters": {
                "type": "object",
                "properties": {
                    "days_ahead": {"type": "integer", "description": "Number of days to search (default 5)"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_availability",
            "description": "Check open calendar time slots for a specific YYYY-MM-DD date (Google Calendar if connected, else SQLite).",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "Date in YYYY-MM-DD format"}
                },
                "required": ["date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_meeting",
            "description": "Book a confirmed appointment slot (creates Google Calendar event + Meet link if connected, and saves to SQLite).",
            "parameters": {
                "type": "object",
                "properties": {
                    "caller_email": {"type": "string"},
                    "caller_name": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "time_slot": {"type": "string", "description": "HH:MM e.g. 09:00, 10:00, 14:00"},
                    "title": {"type": "string"},
                    "notes": {"type": "string"},
                },
                "required": ["caller_email", "caller_name", "date", "time_slot"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reschedule_meeting",
            "description": "Reschedule an existing confirmed meeting by meeting_id to a new YYYY-MM-DD date and 30-min HH:MM slot (updates both Google Calendar and DB).",
            "parameters": {
                "type": "object",
                "properties": {
                    "meeting_id": {"type": "integer", "description": "Numeric ID of the existing meeting"},
                    "new_date": {"type": "string", "description": "New date in YYYY-MM-DD format"},
                    "new_time_slot": {"type": "string", "description": "New 30-min slot e.g. 09:30, 14:00"},
                },
                "required": ["meeting_id", "new_date", "new_time_slot"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_meeting",
            "description": "Cancel an existing confirmed meeting by its numeric meeting_id (deletes from Google Calendar and marks cancelled in DB).",
            "parameters": {
                "type": "object",
                "properties": {"meeting_id": {"type": "integer"}},
                "required": ["meeting_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_caller_note",
            "description": "Persist caller company/context notes into long-term CRM memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "caller_email": {"type": "string"},
                    "caller_name": {"type": "string"},
                    "company": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["caller_email", "caller_name", "note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "escalate_to_human",
            "description": "Escalate the call to a human agent when the caller requests a live person or has an urgent/complex issue.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "caller_name": {"type": "string"},
                    "caller_email": {"type": "string"},
                    "priority": {"type": "string", "enum": ["low", "normal", "high", "urgent"]},
                },
                "required": ["reason"],
            },
        },
    },
]

TOOL_DISPATCH: Dict[str, Callable[..., Dict[str, Any]]] = {
    "lookup_caller": database.lookup_caller,
    "find_earliest_slot": calendar.find_earliest_slot,
    "check_availability": calendar.check_availability,
    "book_meeting": calendar.book_meeting,
    "reschedule_meeting": calendar.reschedule_meeting,
    "cancel_meeting": calendar.cancel_meeting,
    "save_caller_note": database.save_caller_note,
    "escalate_to_human": escalate_to_human,
}
