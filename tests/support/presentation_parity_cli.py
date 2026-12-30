"""JSONL bridge for the presentation parity test: one case per line in, one result per line out."""

from __future__ import annotations

import json
import sys

from odyssey_runtime.product_presentation import (
    JsTypeError,
    browser_product_response,
    project_conversation,
    route_product_result,
)

for line in sys.stdin:
    case = json.loads(line)
    try:
        if case["kind"] == "deliver":
            body = case["body"]
            result = browser_product_response(
                route_product_result(case["r"], body.get("request"), body.get("request_id"))
            )
        else:
            result = project_conversation(case["value"])
        out = {"ok": result}
    except JsTypeError:
        out = {"throw": True}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
