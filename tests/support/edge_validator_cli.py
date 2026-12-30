"""JSONL bridge for the edge validator parity test."""

from __future__ import annotations

import json
import sys

from odyssey_runtime.public_edge import (
    validate_calendar,
    validate_conversation,
    validate_insights,
    validate_notes,
    validate_product_request,
    validate_reminders,
)

ACTOR = {"authenticated_actor": {"stable_user_id": sys.argv[1]}}
VALIDATORS = {
    "conversation": validate_conversation,
    "notes": validate_notes,
    "calendar": validate_calendar,
    "insights": validate_insights,
    "reminders": validate_reminders,
}

for line in sys.stdin:
    case = json.loads(line)
    body = case["body"] if isinstance(case["body"], dict) else {}
    if case["route"] == "request":
        checked = validate_product_request(body)
        out = checked if not checked["valid"] else {key: value for key, value in checked.items()}
    else:
        forwarded = VALIDATORS[case["route"]](body)
        out = "INVALID" if forwarded is None else {**forwarded, **ACTOR}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
