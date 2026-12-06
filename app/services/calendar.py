import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.services import database

SCOPES = ["https://www.googleapis.com/auth/calendar"]
_PENDING_FLOWS: Dict[str, Any] = {}


def _format_slot(slot: str) -> str:
    return datetime.strptime(slot, "%H:%M").strftime("%-I:%M %p")


def get_calendar_status() -> Dict[str, Any]:
    """Return whether Google Calendar OAuth credentials and token are configured."""
    connected = settings.token_path.exists() or bool(settings.google_token_json)
    return {
        "has_credentials": settings.credentials_path.exists(),
        "connected": connected,
        "mode": "google_calendar" if connected else "sqlite_local",
        "timezone": settings.calendar_timezone,
    }


def _get_gcal_service():
    """Build an authenticated Google Calendar API service from token.json or GOOGLE_TOKEN_JSON."""
    if not settings.token_path.exists() and not settings.google_token_json:
        return None
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    if settings.token_path.exists():
        creds = Credentials.from_authorized_user_file(str(settings.token_path), SCOPES)
    else:
        creds = Credentials.from_authorized_user_info(json.loads(settings.google_token_json), SCOPES)

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        if settings.token_path.exists():
            settings.token_path.write_text(creds.to_json())
    if not creds or not creds.valid:
        return None
    return build("calendar", "v3", credentials=creds)


def start_oauth_flow(redirect_uri: str) -> str:
    """Create a Google OAuth2 authorization URL and retain the Flow for PKCE."""
    if not settings.credentials_path.exists():
        raise FileNotFoundError(
            "credentials.json not found. Download an OAuth 2.0 Web Client JSON from "
            "Google Cloud Console and place it in the project root."
        )
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_secrets_file(
        str(settings.credentials_path), scopes=SCOPES, redirect_uri=redirect_uri
    )
    auth_url, state = flow.authorization_url(
        access_type="offline", include_granted_scopes="true", prompt="consent"
    )
    _PENDING_FLOWS[state] = flow
    return auth_url


def finish_oauth_flow(redirect_uri: str, code: str, state: Optional[str] = None) -> Dict[str, Any]:
    """Exchange OAuth2 authorization code for token.json using the matching Flow."""
    from google_auth_oauthlib.flow import Flow

    flow = _PENDING_FLOWS.pop(state, None) if state else None
    if flow is None:
        flow = Flow.from_client_secrets_file(
            str(settings.credentials_path),
            scopes=SCOPES,
            redirect_uri=redirect_uri,
            autogenerate_code_verifier=False,
        )
    flow.fetch_token(code=code)
    settings.token_path.write_text(flow.credentials.to_json())
    return get_calendar_status()


def check_availability(date: str) -> Dict[str, Any]:
    """Check free 30-min slots via Google Calendar FreeBusy if connected, else DB (skipping past slots today)."""
    tz = ZoneInfo(settings.calendar_timezone)
    now_local = datetime.now(tz)
    service = _get_gcal_service()

    if not service:
        res = database.check_availability(date)
        slots = [
            s for s in res["available_slots"]
            if datetime.fromisoformat(f"{date}T{s}:00").replace(tzinfo=tz) > now_local
        ]
        res["available_slots"] = slots
        res["available_slots_display"] = [_format_slot(s) for s in slots]
        res["source"] = database.get_db_mode()
        return res

    day_start = datetime.fromisoformat(f"{date}T00:00:00").replace(tzinfo=tz)
    day_end = day_start + timedelta(days=1)

    body = {
        "timeMin": day_start.isoformat(),
        "timeMax": day_end.isoformat(),
        "timeZone": settings.calendar_timezone,
        "items": [{"id": "primary"}],
    }
    fb = service.freebusy().query(body=body).execute()
    busy_ranges = fb.get("calendars", {}).get("primary", {}).get("busy", [])

    booked_slots: List[str] = []
    available_slots: List[str] = []

    for slot in database.DEFAULT_SLOTS:
        slot_start = datetime.fromisoformat(f"{date}T{slot}:00").replace(tzinfo=tz)
        if slot_start <= now_local:
            continue
        slot_end = slot_start + timedelta(minutes=30)
        is_busy = any(
            slot_start < datetime.fromisoformat(b["end"].replace("Z", "+00:00")).astimezone(tz)
            and slot_end > datetime.fromisoformat(b["start"].replace("Z", "+00:00")).astimezone(tz)
            for b in busy_ranges
        )
        if is_busy:
            booked_slots.append(slot)
        else:
            available_slots.append(slot)

    return {
        "date": date,
        "available_slots": available_slots,
        "available_slots_display": [_format_slot(s) for s in available_slots],
        "booked_slots": booked_slots,
        "source": "google_calendar",
    }


def find_earliest_slot(days_ahead: int = 5) -> Dict[str, Any]:
    """Find the earliest available 30-min slot from the current local time onward."""
    tz = ZoneInfo(settings.calendar_timezone)
    today = datetime.now(tz).date()

    for offset in range(days_ahead):
        candidate_date = (today + timedelta(days=offset)).isoformat()
        avail = check_availability(candidate_date)
        slots = avail.get("available_slots", [])
        if slots:
            return {
                "found": True,
                "date": candidate_date,
                "earliest_slot": slots[0],
                "earliest_slot_display": _format_slot(slots[0]),
                "next_slots_display": [_format_slot(s) for s in slots[:4]],
                "source": avail.get("source"),
            }

    return {"found": False, "error": f"No open slots found in the next {days_ahead} days."}


def book_meeting(
    caller_email: str,
    caller_name: str,
    date: str,
    time_slot: str,
    title: str = "Discovery Call",
    notes: str = "",
) -> Dict[str, Any]:
    """Validate email, create 30-min Google Calendar event + Meet link first, then persist to DB."""
    clean_email = database.normalize_email(caller_email)
    if not database.is_valid_email(clean_email):
        return {
            "ok": False,
            "error": f"Invalid email address '{caller_email}'. Ask the caller to spell out a valid email.",
        }
    if time_slot not in database.DEFAULT_SLOTS:
        return {
            "ok": False,
            "error": f"Invalid time_slot '{time_slot}'. Choose from 30-min slots: {', '.join(database.DEFAULT_SLOTS)}",
        }

    service = _get_gcal_service()
    google_event_id = ""
    meet_link = ""
    html_link = ""

    if service:
        tz = ZoneInfo(settings.calendar_timezone)
        start_dt = datetime.fromisoformat(f"{date}T{time_slot}:00").replace(tzinfo=tz)
        end_dt = start_dt + timedelta(minutes=30)

        event_body = {
            "summary": f"{title} — {caller_name}",
            "description": notes or f"Booked via Aria AI Receptionist for {caller_name} ({clean_email}).",
            "start": {"dateTime": start_dt.isoformat(), "timeZone": settings.calendar_timezone},
            "end": {"dateTime": end_dt.isoformat(), "timeZone": settings.calendar_timezone},
            "attendees": [{"email": clean_email, "displayName": caller_name}],
            "conferenceData": {
                "createRequest": {
                    "requestId": f"aria-{int(datetime.now(timezone.utc).timestamp())}",
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            },
        }
        created = (
            service.events()
            .insert(calendarId="primary", body=event_body, conferenceDataVersion=1, sendUpdates="all")
            .execute()
        )
        google_event_id = created.get("id", "")
        meet_link = created.get("hangoutLink", "")
        html_link = created.get("htmlLink", "")

    res = database.book_meeting(
        caller_email=clean_email,
        caller_name=caller_name,
        date=date,
        time_slot=time_slot,
        title=title,
        notes=notes,
        google_event_id=google_event_id,
        meet_link=meet_link,
    )
    if not res.get("ok"):
        return res

    res["source"] = "google_calendar" if service else database.get_db_mode()
    if google_event_id:
        res["google_event_id"] = google_event_id
        res["meet_link"] = meet_link
        res["html_link"] = html_link
    return res


def reschedule_meeting(meeting_id: int, new_date: str, new_time_slot: str) -> Dict[str, Any]:
    """Reschedule an existing meeting in both Google Calendar and the DB."""
    existing = database.get_meeting(meeting_id)
    if not existing or existing.get("status") != "confirmed":
        return {"ok": False, "error": f"No confirmed meeting found with id {meeting_id}."}

    res = database.reschedule_meeting(meeting_id, new_date, new_time_slot)
    if not res.get("ok"):
        return res

    google_event_id = existing.get("google_event_id")
    service = _get_gcal_service()
    if service and google_event_id:
        tz = ZoneInfo(settings.calendar_timezone)
        start_dt = datetime.fromisoformat(f"{new_date}T{new_time_slot}:00").replace(tzinfo=tz)
        end_dt = start_dt + timedelta(minutes=30)
        service.events().patch(
            calendarId="primary",
            eventId=google_event_id,
            body={
                "start": {"dateTime": start_dt.isoformat(), "timeZone": settings.calendar_timezone},
                "end": {"dateTime": end_dt.isoformat(), "timeZone": settings.calendar_timezone},
            },
            sendUpdates="all",
        ).execute()
        res["google_calendar_updated"] = True

    res["display_time"] = _format_slot(new_time_slot)
    return res


def cancel_meeting(meeting_id: int) -> Dict[str, Any]:
    """Cancel a confirmed meeting in both DB and Google Calendar (sending cancellation email)."""
    res = database.cancel_meeting(meeting_id)
    if not res.get("ok"):
        return res

    google_event_id = (res.get("meeting") or {}).get("google_event_id")
    service = _get_gcal_service()
    if service and google_event_id:
        try:
            service.events().delete(
                calendarId="primary", eventId=google_event_id, sendUpdates="all"
            ).execute()
            res["google_calendar_deleted"] = True
        except Exception as exc:
            res["google_calendar_delete_warning"] = str(exc)

    return res
