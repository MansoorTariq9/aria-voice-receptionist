# Aria — Autonomous Multi-Agent AI Voice Receptionist

A production-architected, full-duplex **AI Voice Receptionist** built with **WebRTC Real-Time Speech-to-Speech**, **LangGraph Multi-Agent Orchestration**, **Google Calendar OAuth2**, and **PostgreSQL CRM Memory** (with automatic local SQLite fallback).

## Architecture

```mermaid
flowchart LR
    Browser["Browser UI (Animated Voice Orb · WebRTC Audio · DataChannel)"] <-->|Full-Duplex Voice| VoiceLayer["Real-Time Speech Engine (WebRTC + Client Delegation)"]
    VoiceLayer -->|Delegation Trigger| Browser
    Browser -->|POST /api/delegate| FastAPI["FastAPI Backend (Rate-Limited)"]
    FastAPI --> LangGraph["LangGraph State Machine\n(Reception → Qualification → Scheduling → Confirmed / Escalation)"]
    LangGraph -->|Tool Calls| GCal["Google Calendar API\n(30-Min FreeBusy · Book · Reschedule · Cancel · Meet Links)"]
    LangGraph -->|Persistent Memory| DB["PostgreSQL / SQLite CRM\n(Callers · Meetings · Call Logs)"]
    LangGraph -->|Speakable Response| FastAPI
    FastAPI -->|Inject Commentary| Browser
    Browser -->|Auto-Hangup / End Call| Summary["Structured CRM Summary + Webhook"]
```

## Key Engineering Highlights
* **Full-Duplex WebRTC Voice + Auto-Greeting & Auto-Hangup:** Greets callers automatically on connect, supports natural barge-in/interruptions, streams word-by-word live transcripts, and gracefully wraps up on farewell.
* **LangGraph Multi-Agent State Machine:** Decouples ultra-low-latency voice from backend reasoning—explicitly routing between *Receptionist Triage*, *Caller Qualification & Memory*, *Calendar & Booking*, and *Escalation Specialist* agents.
* **End-to-End Calendar Lifecycle:** Time-aware 30-minute availability checks (skipping past slots), `find_earliest_slot`, atomic booking with Google Meet links, live rescheduling (`events.patch`), and synced cancellations (`events.delete`).
* **Proactive Returning-Caller Memory:** Normalizes spoken email transcripts (`"mansoor tariq nine at gmail dot com"` → `mansoortariq9@gmail.com`), recognizes returning callers, and proactively offers to reschedule, cancel, or book a new appointment.
* **Dynamic Niche & Custom Business Mode:** Switch between SaaS Agency, Dental Clinic, Law Firm, Real Estate, or any custom business description on the fly.
* **Post-Call CRM Summary & Webhook:** Persists structured JSON (`intent`, `sentiment`, `lead_score`, `outcome`, `next_action`) and optionally pushes to `CRM_WEBHOOK_URL`.

## Project Structure

```text
aria-voice-receptionist/
├── app/
│   ├── main.py              # FastAPI application factory & lifespan
│   ├── core/config.py       # Centralized immutable Settings
│   ├── schemas/api.py       # Pydantic request/response contracts
│   ├── prompts/             # Isolated prompt builders (voice, orchestrator, summarizer)
│   ├── agents/              # LangGraph StateGraph orchestrator & tool registry
│   ├── services/            # Google Calendar OAuth2, Postgres/SQLite CRM, WebRTC client
│   └── api/routes.py        # Rate-limited FastAPI endpoints
├── static/                  # Animated Voice Orb UI, live transcript & telemetry dashboard
├── tests/                   # Automated pytest evaluation & regression suite
├── render.yaml              # Free-tier Render deployment blueprint
└── requirements.txt
```

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add your OPENAI_API_KEY
uvicorn app.main:app --reload --port 8001
```

Open `http://localhost:8001` and click **Start Voice Call**.

## Run Automated Evals & Tests
```bash
pytest -v
```
