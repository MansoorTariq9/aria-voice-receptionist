from typing import Any, Dict

import httpx
from fastapi import HTTPException

from app.core.config import settings
from app.prompts import build_receptionist_prompt


async def create_webrtc_session(
    sdp: str,
    business_name: str,
    business_context: str,
) -> Dict[str, Any]:
    """Exchange browser WebRTC SDP offer with OpenAI /v1/live/sessions."""
    if not settings.openai_api_key:
        raise HTTPException(status_code=500, detail="OPENAI_API_KEY is not configured.")

    payload = {
        "session": {
            "model": settings.realtime_model,
            "instructions": build_receptionist_prompt(business_name, business_context),
            "delegation": {"type": "client"},
        },
        "transport": {
            "type": "webrtc",
            "sdp": sdp,
        },
    }

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            "https://api.openai.com/v1/live/sessions",
            headers={
                "Authorization": f"Bearer {settings.openai_api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )

    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)
    return resp.json()
