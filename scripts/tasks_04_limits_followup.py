"""Follow-ups to tasks_03_behaviour.py:
  runtime_enforce  a task that cannot finish in 60 s (60 random articles + first sentence): is the time limit enforced? partial result?
  budget_repeat    repeat the budget-overshoot test at a $0.02 cap to see if overshoot is systematic
"""
from __future__ import annotations

import json
import time

from common import JsonlLog
from tasks_client import TERMINAL, Tasks
from tasks_03_behaviour import summarize, obj, S

log = JsonlLog("tasks_04_limits_followup")
T = Tasks(log)
TESTS = {
    "runtime_enforce": {
        "goal": "Open https://en.wikipedia.org/wiki/Special:Random sixty separate times, one at a time. For each article "
                "record the title and copy its full first paragraph. Return all sixty in order.",
        "environment": {"type": "browser", "start_url": "https://en.wikipedia.org/wiki/Special:Random"},
        "output_schema": obj({"articles": {"type": "array", "items": obj({"title": S, "first_paragraph": S})}}),
        "limits": {"max_runtime_seconds": 60, "max_cost_usd": 0.40},
    },
    "budget_repeat": {
        "goal": "Go to Wikipedia, search for 'Moss (plant)', open that article, then open the article for 'Bryophyte' "
                "linked from it, and return the first sentence of each article.",
        "environment": {"type": "browser", "start_url": "https://en.wikipedia.org"},
        "output_schema": obj({"moss_first_sentence": S, "bryophyte_first_sentence": S}),
        "limits": {"max_runtime_seconds": 300, "max_cost_usd": 0.02},
    },
}
ids, seen, finals, status = {}, {}, {}, {}
t0 = time.perf_counter()
for n, b in TESTS.items():
    st, d, _, _ = T.create(n, {**b, "metadata": {"suite": "followup", "test": n}})
    print("create", n, st, d.get("id") if isinstance(d, dict) else d)
    if st < 300:
        ids[n] = d["id"]; seen[n] = []
while len(finals) < len(ids) and time.perf_counter() - t0 < 600:
    for n, tid in ids.items():
        if n in finals:
            continue
        st, d, _, _ = T.get(n + ":poll", tid)
        s = d.get("status")
        if s != status.get(n):
            status[n] = s; seen[n].append((round(time.perf_counter() - t0, 1), s)); print(f"  [{seen[n][-1][0]:>6}s] {n} -> {s}")
        if s in TERMINAL:
            finals[n] = d
    time.sleep(2)
rows = [summarize(n, d, seen[n], {"n_items": len(((d.get("result") or {}).get("output") or {}).get("articles") or [])}) for n, d in finals.items()]
out = log.path.with_name(log.path.stem + "_summary.json")
out.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
for r in rows:
    print(json.dumps({k: v for k, v in r.items() if k not in ("transitions", "output_text")}, default=str)[:700])
print("summary:", out)
