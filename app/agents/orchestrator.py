import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, TypedDict

from langgraph.graph import END, StateGraph
from openai import OpenAI

from app.agents.tools import TOOL_DISPATCH, TOOLS_SCHEMA
from app.core.config import settings
from app.prompts import SUMMARIZER_SYSTEM_PROMPT, build_orchestrator_prompt


class OrchestratorState(TypedDict):
    business_name: str
    business_context: str
    transcript: List[Dict[str, str]]
    current_stage: str
    active_agent: str
    tool_calls: List[Dict[str, Any]]
    commentary: str
    meeting_booked: bool
    escalated: bool


def _get_client() -> OpenAI:
    return OpenAI(api_key=settings.openai_api_key)


def route_stage_node(state: OrchestratorState) -> OrchestratorState:
    """Explicit state router: decides which specialized agent owns this turn."""
    full_text = " ".join(t.get("text", "").lower() for t in state["transcript"][-6:])

    if re.search(r"\b(human|manager|real person|emergency|urgent|escalate|transfer)\b", full_text):
        stage, agent = "handoff", "Escalation Specialist"
    elif re.search(
        r"\b(book|schedule|slot|slots|available|availability|appointment|tomorrow|cancel|reschedule|am|pm)\b|:00",
        full_text,
    ):
        stage, agent = "booking", "Calendar & Booking Agent"
    elif "@" in full_text or re.search(r"\b(email|my name is|i'm|i am|company|returning)\b", full_text):
        stage, agent = "qualification", "Caller Qualification & Memory Agent"
    else:
        stage, agent = "reception", "Receptionist Triage Agent"

    return {**state, "current_stage": stage, "active_agent": agent}


def specialist_agent_node(state: OrchestratorState) -> OrchestratorState:
    """Execute backend reasoning & tool calls and produce speakable commentary for GPT-Live."""
    client = _get_client()
    transcript_str = "\n".join(
        f"{t.get('role', 'user').upper()}: {t.get('text', '')}" for t in state["transcript"][-16:]
    )

    system_prompt = build_orchestrator_prompt(
        active_agent=state["active_agent"],
        business_name=state["business_name"],
        business_context=state["business_context"],
        current_stage=state["current_stage"],
    )

    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                f"Live Call Transcript so far:\n{transcript_str}\n\n"
                "Execute any needed backend actions and provide the concise speakable update for Aria."
            ),
        },
    ]

    executed_tools: List[Dict[str, Any]] = list(state.get("tool_calls", []))
    meeting_booked = state.get("meeting_booked", False)
    escalated = state.get("escalated", False)
    stage = state["current_stage"]

    for _ in range(4):
        resp = client.chat.completions.create(
            model=settings.orchestrator_model,
            messages=messages,
            tools=TOOLS_SCHEMA,
            tool_choice="auto",
            temperature=0.2,
        )
        msg = resp.choices[0].message

        if not msg.tool_calls:
            return {
                **state,
                "current_stage": stage,
                "tool_calls": executed_tools,
                "commentary": (msg.content or "").strip(),
                "meeting_booked": meeting_booked,
                "escalated": escalated,
            }

        messages.append(msg.model_dump())

        for tc in msg.tool_calls:
            fn_name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            t0 = time.perf_counter()
            fn = TOOL_DISPATCH.get(fn_name)
            if not fn:
                result: Dict[str, Any] = {"ok": False, "error": f"Unknown tool: {fn_name}"}
            else:
                try:
                    result = fn(**args)
                except Exception as exc:
                    result = {"ok": False, "error": str(exc)}
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)

            executed_tools.append(
                {"name": fn_name, "args": args, "result": result, "latency_ms": latency_ms}
            )

            if fn_name in ("book_meeting", "reschedule_meeting", "cancel_meeting") and result.get("ok"):
                meeting_booked = fn_name in ("book_meeting", "reschedule_meeting")
                stage = "confirmed"
            elif fn_name == "escalate_to_human" and result.get("ok"):
                escalated = True
                stage = "handoff"

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result),
                }
            )

    return {
        **state,
        "current_stage": stage,
        "tool_calls": executed_tools,
        "commentary": "I've updated your record. How else can I help?",
        "meeting_booked": meeting_booked,
        "escalated": escalated,
    }


def _build_graph():
    graph = StateGraph(OrchestratorState)
    graph.add_node("router", route_stage_node)
    graph.add_node("specialist", specialist_agent_node)
    graph.set_entry_point("router")
    graph.add_edge("router", "specialist")
    graph.add_edge("specialist", END)
    return graph.compile()


ORCHESTRATOR_GRAPH = _build_graph()


def run_delegation(
    business_name: str,
    business_context: str,
    transcript: List[Dict[str, str]],
) -> Dict[str, Any]:
    """Run the LangGraph multi-agent workflow for a GPT-Live delegation event."""
    t0 = time.perf_counter()
    initial: OrchestratorState = {
        "business_name": business_name,
        "business_context": business_context,
        "transcript": transcript,
        "current_stage": "reception",
        "active_agent": "Receptionist Triage Agent",
        "tool_calls": [],
        "commentary": "",
        "meeting_booked": False,
        "escalated": False,
    }
    final = ORCHESTRATOR_GRAPH.invoke(initial)
    total_ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "stage": final["current_stage"],
        "active_agent": final["active_agent"],
        "tool_calls": final["tool_calls"],
        "commentary": final["commentary"],
        "meeting_booked": final["meeting_booked"],
        "escalated": final["escalated"],
        "orchestrator_latency_ms": total_ms,
    }


def summarize_call(business_name: str, transcript: List[Dict[str, str]]) -> Dict[str, Any]:
    """Generate a structured post-call CRM summary & webhook payload."""
    if not transcript:
        return {
            "business_name": business_name,
            "intent": "no_conversation",
            "sentiment": "neutral",
            "lead_score": 0,
            "outcome": "abandoned",
            "summary": "No spoken turns were recorded.",
            "next_action": "none",
        }

    client = _get_client()
    transcript_str = "\n".join(
        f"{t.get('role', 'user').upper()}: {t.get('text', '')}" for t in transcript
    )
    resp = client.chat.completions.create(
        model=settings.orchestrator_model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SUMMARIZER_SYSTEM_PROMPT},
            {"role": "user", "content": f"Business: {business_name}\n\nTranscript:\n{transcript_str}"},
        ],
        temperature=0.1,
    )
    data = json.loads(resp.choices[0].message.content or "{}")
    data["business_name"] = business_name
    data["timestamp"] = datetime.now(timezone.utc).isoformat()
    return data
