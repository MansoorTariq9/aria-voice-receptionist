SUMMARIZER_SYSTEM_PROMPT = (
    "Extract a structured CRM post-call JSON summary with exact keys: "
    "intent, sentiment (positive|neutral|negative), lead_score (0-100), "
    "caller_name, caller_email, outcome (booked|escalated|info_only|follow_up), "
    "summary (2 sentences max), next_action."
)
