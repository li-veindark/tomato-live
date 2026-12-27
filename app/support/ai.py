import json
import logging

from google import genai
from google.genai import types

from app.config import get_settings

log = logging.getLogger("support")
STATUSES = {"PLACED", "ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"}
RULES = (
    "You help customers of a food delivery app. Use only facts returned by the tools. "
    "Never guess a status, time or reason. Write the status exactly as given, in "
    "capitals. Answer in one or two short sentences."
)
TOOLS = [
    {"type": "function", "name": name, "description": text,
     "parameters": {"type": "object", "properties": {}}}
    for name, text in {
        "get_order": "Current status, rider location, ETA and delay reason.",
        "get_order_timeline": "Everything that has happened to the order, with times.",
    }.items()
]

def ask_ai(question, tools):
    """tools: {"get_order": function, ...}. Returns text, or None if it fails."""
    settings = get_settings()
    if not settings.ai_api_key:
        return None
    try:
        client = genai.Client(api_key=settings.ai_api_key, http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),)
        common = dict(model=settings.ai_model, tools=TOOLS,
                      system_instruction=RULES, timeout=10)
        # 1. The AI must ask for a tool first
        reply = client.interactions.create(
            input=question, generation_config={"tool_choice": "any"}, **common)
        calls = [s for s in reply.steps if s.type == "function_call"]
        # 2. We run the tools and send back the real facts
        results = [{"type": "function_result", "name": c.name, "call_id": c.id,
                    "result": [{"type": "text", "text": json.dumps(tools[c.name]())}]}
                   for c in calls]
        reply = client.interactions.create(
            input=results, previous_interaction_id=reply.id, **common)
        return reply.output_text
    except Exception:
        log.exception("AI failed, using the plain answer")
        return None