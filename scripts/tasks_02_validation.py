"""Tasks API: input validation, auth, idempotency and lifecycle edge cases.

Every request goes straight to the gateway (raw HTTP). Any case that unexpectedly
creates a task is cancelled immediately and its final cost recorded, so the
suite costs (almost) nothing. Private-network start URLs are only checked for
whether the gateway *accepts* them; they are cancelled at once, and no cloud
metadata address is ever used.
"""
from __future__ import annotations

import json
import time
import uuid

from common import JsonlLog
from tasks_client import Tasks, brief

log = JsonlLog("tasks_02_validation")
T = Tasks(log)
HAPPY_ID = "task_28cf724affd24850887696fbb152c128"  # completed task from tasks_01_baseline.py

SAFE_LIMITS = {"max_runtime_seconds": 60, "max_cost_usd": 0.02}  # gateway minimum runtime is 60 s
ENV = {"type": "browser", "start_url": "https://example.com"}
GOAL = "Report the visible text of the only link on the page."


def body(**over):
    b = {"goal": GOAL, "environment": ENV, "limits": SAFE_LIMITS}
    for k, v in over.items():
        if v is ...:
            b.pop(k, None)
        else:
            b[k] = v
    return b


results: list[dict] = []


def case(name: str, expect: str, status: int, data, extra: str = "") -> None:
    created = isinstance(data, dict) and str(data.get("id", "")).startswith("task_")
    err = (data.get("error") or {}) if isinstance(data, dict) else {}
    msg = err.get("message") if isinstance(err, dict) else str(err)
    code = err.get("code") if isinstance(err, dict) else None
    row = {"case": name, "expect": expect, "status": status, "created": created,
           "code": code, "message": (msg or "")[:220], "extra": extra}
    if created:
        tid = data["id"]
        row["task_id"] = tid
        row["accepted_limits"] = data.get("limits")
        cst, cdata, _, _ = T.cancel(name + ":auto-cancel", tid)
        time.sleep(4)
        final, _ = T.wait(name + ":after-cancel", tid, poll=2, max_wait=60, quiet=True)
        row["final_status"] = final.get("status")
        row["final_cost"] = ((final.get("usage") or {}).get("cost") or {}).get("total_usd")
        row["final_error"] = final.get("error")
    results.append(row)
    flag = "CREATED+cancelled" if created else ""
    print(f"{name:<44} {status:<4} {flag:<18} {code or ''} | {(msg or '')[:110]}"
          + (f" | limits={row.get('accepted_limits')} final={row.get('final_status')} cost={row.get('final_cost')}" if created else ""))


def create(name, expect, b, **kw):
    st, data, _, _ = T.create(name, b, **kw)
    case(name, expect, st, data)
    return st, data


# --- request shape ---------------------------------------------------------------
create("empty_body", "400", {})
create("goal_empty_string", "400", body(goal=""))
create("goal_whitespace", "400", body(goal="   \n\t "))
create("goal_missing", "400", body(goal=...))
create("environment_missing", "400", body(environment=...))
create("environment_type_desktop", "400", body(environment={"type": "desktop"}))
create("goal_number_not_string", "400", body(goal=12345))
create("unknown_top_level_field", "400 (SDK says gateway refuses unknown fields)", body(foo="bar"))
create("unknown_env_field", "400", body(environment={**ENV, "proxy": "http://evil"}))
create("model_does_not_exist", "400", body(model="does-not-exist"))
create("model_inference_only_fastlane", "400 or accepted", body(model="moss/fastlane-1"))
create("effort_extreme", "400", body(effort="extreme"))

# --- start_url ---------------------------------------------------------------------
create("start_url_not_a_url", "400", body(environment={"type": "browser", "start_url": "not a url"}))
create("start_url_file_scheme", "400", body(environment={"type": "browser", "start_url": "file:///etc/passwd"}))
create("start_url_javascript", "400", body(environment={"type": "browser", "start_url": "javascript:alert(1)"}))
create("start_url_localhost", "400 (SSRF guard)", body(environment={"type": "browser", "start_url": "http://127.0.0.1:8080/"}))
create("start_url_private_10x", "400 (SSRF guard)", body(environment={"type": "browser", "start_url": "http://10.0.0.1/"}))
create("start_url_data_url", "400 or accepted", body(environment={"type": "browser", "start_url": "data:text/html,<h1>hi</h1>"}))
create("start_url_10kb", "400", body(environment={"type": "browser", "start_url": "https://example.com/?" + "a" * 10_000}))

# --- limits --------------------------------------------------------------------------
create("cost_negative", "400 (SDK: <=0 turns a limit OFF)", body(limits={"max_runtime_seconds": 60, "max_cost_usd": -1}))
create("cost_zero", "400 (SDK: <=0 turns a limit OFF)", body(limits={"max_runtime_seconds": 60, "max_cost_usd": 0}))
create("cost_huge", "400 or capped", body(limits={"max_runtime_seconds": 60, "max_cost_usd": 1e9}))
create("cost_string", "400", body(limits={"max_runtime_seconds": 60, "max_cost_usd": "0.02"}))
st, data, _, _ = T._req("cost_nan_literal", "POST", "/tasks",
                        raw_body=json.dumps(body()).replace('"max_cost_usd": 0.02', '"max_cost_usd": NaN').encode(),
                        headers={"Idempotency-Key": str(uuid.uuid4())})
case("cost_nan_literal", "400", st, data)
create("runtime_zero", "400 (SDK: <=0 turns a limit OFF)", body(limits={"max_runtime_seconds": 0, "max_cost_usd": 0.02}))
create("runtime_negative", "400", body(limits={"max_runtime_seconds": -5, "max_cost_usd": 0.02}))
create("runtime_huge", "400 or capped", body(limits={"max_runtime_seconds": 1e9, "max_cost_usd": 0.02}))
create("limits_omitted", "accepted with gateway defaults", body(limits=...))
create("limits_unknown_key", "400", body(limits={**SAFE_LIMITS, "max_steps": 3}))

# --- output_schema ---------------------------------------------------------------------
create("schema_invalid_type", "400", body(output_schema={"type": "banana"}))
create("schema_not_object", "400", body(output_schema="string"))
create("schema_top_level_array", "400 or accepted", body(output_schema={"type": "array", "items": {"type": "string"}}))

# --- size ---------------------------------------------------------------------------------
create("goal_200kb", "413/400", body(goal="Report the link text. " + "x" * 200_000))
create("metadata_200kb", "413/400", body(metadata={"blob": "x" * 200_000}))
create("metadata_deep_nesting", "400", body(metadata={"deep": json.loads("[" * 500 + "]" * 500)}))

# --- transport / auth ------------------------------------------------------------------
st, data, _, _ = T._req("malformed_json", "POST", "/tasks", raw_body=b'{"goal": "x", "environment": {',
                        headers={"Idempotency-Key": str(uuid.uuid4())})
case("malformed_json", "400", st, data)
st, data, _, _ = T.create("no_auth", body(), auth=False)
case("no_auth", "401", st, data)
st, data, _, _ = T.create("wrong_key", body(), headers={"Authorization": "Bearer 33da17d0-0f0c-44c3-92a3-9beaaf2bb8ca:wrong"})
case("wrong_key", "401", st, data)
st, data, _, _ = T.create("no_idempotency_key", body(), idem="")
case("empty_idempotency_key", "400 or accepted", st, data)

# --- lifecycle on ids -------------------------------------------------------------------
for name, path in [("get_nonexistent", "/tasks/task_00000000000000000000000000000000"),
                   ("get_garbage_id", "/tasks/%27%20OR%201%3D1--"),
                   ("get_path_traversal", "/tasks/..%2F..%2Fmodels"),
                   ("list_tasks", "/tasks"),
                   ("trace_nonexistent", "/tasks/task_00000000000000000000000000000000/trace")]:
    st, data, _, _ = T._req(name, "GET", path)
    case(name, "404 (list: 200 or 405)", st, data, extra=json.dumps(data)[:200] if st == 200 else "")
st, data, _, _ = T.cancel("cancel_nonexistent", "task_00000000000000000000000000000000")
case("cancel_nonexistent", "404", st, data)
st, data, _, _ = T.cancel("cancel_completed_task", HAPPY_ID)
case("cancel_completed_task", "409 or no-op", st, data, extra=str(brief(data).get("status")) if isinstance(data, dict) else "")

# --- idempotency ----------------------------------------------------------------------
key = str(uuid.uuid4())
b1 = body(goal="Report the visible text of the only link on the page. (idem test)")
st1, d1, _, _ = T.create("idem_first", b1, idem=key)
st2, d2, _, _ = T.create("idem_same_body", b1, idem=key)
b3 = body(goal="Something completely different: report the page title.")
st3, d3, _, _ = T.create("idem_different_body", b3, idem=key)
id1, id2, id3 = (d.get("id") if isinstance(d, dict) else None for d in (d1, d2, d3))
print(f"\nidempotency: first={st1} {id1} | same body={st2} {id2} | different body={st3} {id3} "
      f"{(d3.get('error') or {}) if isinstance(d3, dict) else ''}")
results.append({"case": "idempotency", "first": [st1, id1], "same_body": [st2, id2],
                "different_body": [st3, id3, (d3.get("error") if isinstance(d3, dict) else None)],
                "different_body_goal_returned": d3.get("goal") if isinstance(d3, dict) else None})
for tid in {id1, id2, id3} - {None}:
    T.cancel("idem:auto-cancel", tid)
time.sleep(4)
for tid in {id1, id2, id3} - {None}:
    final, _ = T.wait("idem:after-cancel", tid, poll=2, max_wait=60, quiet=True)
    print(f"   {tid} final={final.get('status')} cost={((final.get('usage') or {}).get('cost') or {}).get('total_usd')}")

# --- cancel twice ------------------------------------------------------------------------
st, d, _, _ = T.create("double_cancel_setup", body())
if isinstance(d, dict) and d.get("id"):
    tid = d["id"]
    a = T.cancel("double_cancel_1", tid)
    b = T.cancel("double_cancel_2", tid)
    print(f"\ndouble cancel: first={a[0]} {a[1].get('status') if isinstance(a[1], dict) else a[1]} "
          f"cancel_requested={a[1].get('cancel_requested') if isinstance(a[1], dict) else ''} | "
          f"second={b[0]} {b[1].get('status') if isinstance(b[1], dict) else b[1]}")
    results.append({"case": "double_cancel", "first": [a[0], a[1]], "second": [b[0], b[1]]})

out = log.path.with_name(log.path.stem + "_summary.json")
out.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
print(f"\nlog: {log.path}\nsummary: {out}")
