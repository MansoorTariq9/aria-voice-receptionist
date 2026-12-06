from typing import List, Optional

from pydantic import BaseModel


class SessionOffer(BaseModel):
    sdp: str
    business_name: str = "Apex AI Solutions"
    business_context: str = (
        "AI & Software Consulting Agency. Services: Discovery calls, technical audits, "
        "and custom AI agent builds. Hours: Mon-Fri 9:00 AM - 5:00 PM."
    )


class TranscriptTurn(BaseModel):
    role: str
    text: str


class DelegationRequest(BaseModel):
    delegation_id: Optional[str] = None
    business_name: str
    business_context: str
    transcript: List[TranscriptTurn]


class SummarizeRequest(BaseModel):
    business_name: str
    transcript: List[TranscriptTurn]
