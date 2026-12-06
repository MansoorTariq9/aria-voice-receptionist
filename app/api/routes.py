import time
from collections import defaultdict
from typing import Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from app.agents import orchestrator
from app.core.config import settings
from app.schemas.api import DelegationRequest, SessionOffer, SummarizeRequest
from app.services import calendar, database, live_session

router = APIRouter()

_SESSION_RATE_LIMIT = 10  # max voice sessions per IP per hour
_SESSION_WINDOW_SEC = 3600
_ip_hits: Dict[str, List[float]] = defaultdict(list)


def _enforce_rate_limit(client_ip: str) -> None:
    now = time.time()
    recent = [t for t in _ip_hits[client_ip] if now - t < _SESSION_WINDOW_SEC]
    if len(recent) >= _SESSION_RATE_LIMIT:
        raise HTTPException(
            status_code=429,
            detail="Demo rate limit reached (max 10 voice calls per hour). Please try again later.",
        )
    recent.append(now)
    _ip_hits[client_ip] = recent


@router.get("/")
async def index():
    return FileResponse(settings.static_dir / "index.html")


@router.get("/health")
async def health():
    return {
        "status": "ok",
        "model": settings.realtime_model,
        "database": database.get_db_mode(),
        "calendar": calendar.get_calendar_status(),
    }


@router.post("/session")
async def create_session(offer: SessionOffer, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    _enforce_rate_limit(client_ip)
    return await live_session.create_webrtc_session(
        sdp=offer.sdp,
        business_name=offer.business_name,
        business_context=offer.business_context,
    )


@router.post("/api/delegate")
async def handle_delegation(req: DelegationRequest):
    turns = [{"role": t.role, "text": t.text} for t in req.transcript]
    result = orchestrator.run_delegation(
        business_name=req.business_name,
        business_context=req.business_context,
        transcript=turns,
    )
    return {"ok": True, "delegation_id": req.delegation_id, **result}


@router.post("/api/calls/summarize")
async def summarize_call_endpoint(req: SummarizeRequest):
    turns = [{"role": t.role, "text": t.text} for t in req.transcript]
    summary = orchestrator.summarize_call(req.business_name, turns)
    if turns:
        database.save_call_log(summary)

    webhook_status = "not_configured"
    if settings.crm_webhook_url:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.post(settings.crm_webhook_url, json=summary)
                webhook_status = f"sent ({r.status_code})"
        except Exception as exc:
            webhook_status = f"failed ({exc})"

    return {"ok": True, "summary": summary, "webhook_status": webhook_status}


@router.get("/api/call-logs")
async def get_call_logs():
    return {"call_logs": database.list_call_logs()}


@router.get("/api/calendar/status")
async def calendar_status():
    return calendar.get_calendar_status()


@router.get("/auth/google")
async def auth_google(request: Request):
    redirect_uri = str(request.url_for("auth_google_callback"))
    try:
        auth_url = calendar.start_oauth_flow(redirect_uri)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RedirectResponse(auth_url)


@router.get("/auth/google/callback")
async def auth_google_callback(request: Request, code: str, state: Optional[str] = None):
    redirect_uri = str(request.url_for("auth_google_callback"))
    calendar.finish_oauth_flow(redirect_uri, code, state=state)
    return RedirectResponse("/")


@router.get("/api/meetings")
async def get_meetings():
    return {"meetings": database.list_meetings()}


@router.delete("/api/meetings/{meeting_id}")
async def delete_meeting(meeting_id: int):
    return calendar.cancel_meeting(meeting_id)
