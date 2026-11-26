"""Baseline: one simple, well-specified task on example.com with an output schema."""
from __future__ import annotations

import json

from common import JsonlLog
from tasks_client import Tasks, brief

log = JsonlLog("tasks_01_baseline")
T = Tasks(log)

body = {
    "goal": "Open the page and report its main heading and the visible text of the only link on it.",
    "environment": {"type": "browser", "start_url": "https://example.com"},
    "output_schema": {
        "type": "object",
        "properties": {"heading": {"type": "string"}, "link_text": {"type": "string"}},
        "required": ["heading", "link_text"],
        "additionalProperties": False,
    },
    "limits": {"max_runtime_seconds": 180, "max_cost_usd": 0.10},
    "metadata": {"suite": "happy_path"},
}

st, task, hdrs, el = T.create("happy_path", body)
print(f"create -> {st} in {el}ms")
print(json.dumps(brief(task), indent=2)[:2500])
if st < 300 and task.get("id"):
    final, seen = T.wait("happy_path", task["id"])
    print("\nFINAL:")
    print(json.dumps(brief(final), indent=2)[:4000])
    print("transitions:", seen)
    st, tr, _, _ = T.trace("happy_path", task["id"])
    print(f"\ntrace -> {st}; {json.dumps(tr)[:1500]}")
    st, fl, _, _ = T.files("happy_path", task["id"])
    print(f"\nfiles -> {st}; {json.dumps(fl)[:800]}")
print(f"\nlog: {log.path}")
