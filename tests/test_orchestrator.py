import tempfile
from pathlib import Path

from app.agents import orchestrator
from app.services import database


def setup_function():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    database.DATABASE_URL = ""
    database.DB_PATH = Path(tmp.name)
    database.init_db()


def test_state_router_transitions():
    base = {
        "business_name": "Apex AI",
        "business_context": "AI Consulting",
        "current_stage": "reception",
        "active_agent": "",
        "tool_calls": [],
        "commentary": "",
        "meeting_booked": False,
        "escalated": False,
    }

    s1 = orchestrator.route_stage_node({**base, "transcript": [{"role": "caller", "text": "Hello there"}]})
    assert s1["current_stage"] == "reception"

    s2 = orchestrator.route_stage_node(
        {**base, "transcript": [{"role": "caller", "text": "My name is Alex, email alex@acme.com"}]}
    )
    assert s2["current_stage"] == "qualification"

    s3 = orchestrator.route_stage_node(
        {**base, "transcript": [{"role": "caller", "text": "Can we book an appointment tomorrow at 10:00?"}]}
    )
    assert s3["current_stage"] == "booking"

    s4 = orchestrator.route_stage_node(
        {**base, "transcript": [{"role": "caller", "text": "Please transfer me to a human manager urgently"}]}
    )
    assert s4["current_stage"] == "handoff"


def test_atomic_booking_and_double_booking_prevention():
    date = "2026-12-20"
    avail_before = database.check_availability(date)
    assert "10:00" in avail_before["available_slots"]

    res1 = database.book_meeting("alex@acme.com", "Alex", date, "10:00", "Discovery Call")
    assert res1["ok"] is True

    res2 = database.book_meeting("other@acme.com", "Other", date, "10:00", "Conflict")
    assert res2["ok"] is False
    assert "already booked" in res2["error"]

    avail_after = database.check_availability(date)
    assert "10:00" not in avail_after["available_slots"]


def test_returning_caller_reschedule_and_cancel():
    database.save_caller_note("sarah@law.io", "Sarah Lee", "LawCo", "Prefers afternoon slots")
    res = database.book_meeting(
        "sarah@law.io",
        "Sarah Lee",
        "2026-12-21",
        "14:00",
        "Legal Consult",
        google_event_id="evt_123",
        meet_link="https://meet.google.com/abc-defg-hij",
    )
    assert res["ok"] is True
    mid = res["meeting"]["id"]

    lookup = database.lookup_caller("sarah@law.io")
    assert lookup["found"] is True
    assert len(lookup["confirmed_meetings"]) == 1
    assert lookup["confirmed_meetings"][0]["google_event_id"] == "evt_123"

    resched = database.reschedule_meeting(mid, "2026-12-22", "15:30")
    assert resched["ok"] is True
    assert resched["meeting"]["date"] == "2026-12-22"
    assert resched["meeting"]["time_slot"] == "15:30"

    cancel = database.cancel_meeting(mid)
    assert cancel["ok"] is True
    assert len(database.lookup_caller("sarah@law.io")["confirmed_meetings"]) == 0


def test_spoken_email_normalization_30min_slots_and_call_logs():
    assert database.normalize_email("mansoor Tariq nine at gmail dot com") == "mansoortariq9@gmail.com"
    assert database.is_valid_email("mansoortariq9@gmail.com") is True
    assert database.is_valid_email("not an email") is False

    res = database.book_meeting("mansoor Tariq nine at gmail dot com", "Mansoor", "2026-12-22", "14:30")
    assert res["ok"] is True
    assert res["meeting"]["caller_email"] == "mansoortariq9@gmail.com"
    assert res["meeting"]["time_slot"] == "14:30"

    database.save_call_log(
        {
            "business_name": "Apex AI",
            "caller_name": "Mansoor",
            "caller_email": "mansoortariq9@gmail.com",
            "intent": "book_appointment",
            "sentiment": "positive",
            "lead_score": 90,
            "outcome": "booked",
            "summary": "Booked 2:30 PM slot.",
            "next_action": "Attend call",
        }
    )
    logs = database.list_call_logs()
    assert len(logs) == 1
    assert logs[0]["lead_score"] == 90
