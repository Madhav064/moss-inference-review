"""Inference API edge cases: input validation, size limits, burst rate limiting,
and reply-cache correctness (can the cache serve an answer to the wrong request?)."""
from __future__ import annotations

import concurrent.futures as cf
import json
import time
import uuid

import httpx

from common import AUTH_HEADER, BASE_URL, JsonlLog, ms

log = JsonlLog("inference_08_edge_cases")
NOCACHE = {"X-Moss-Cache": "off"}
rows = []


def post(c, name, body=None, headers=None, raw=None, expect=""):
    t0 = time.perf_counter()
    try:
        if raw is not None:
            r = c.post(f"{BASE_URL}/responses", content=raw, headers={"Content-Type": "application/json", **(headers or {})})
        else:
            r = c.post(f"{BASE_URL}/responses", json=body, headers=headers or {})
        el = ms(t0)
        try:
            d = r.json()
        except ValueError:
            d = {"_raw": r.text[:300]}
    except httpx.HTTPError as e:
        el, r, d = ms(t0), None, {"_exception": f"{type(e).__name__}: {e}"}
    status = r.status_code if r is not None else None
    err = d.get("error") if isinstance(d, dict) else None
    text = None
    if isinstance(d, dict) and d.get("output"):
        text = "".join(cc.get("text", "") for o in d["output"] for cc in (o.get("content") or []) if isinstance(cc, dict))
    row = {"case": name, "expect": expect, "status": status, "ms": el,
           "code": (err or {}).get("code") if isinstance(err, dict) else None,
           "message": ((err or {}).get("message") if isinstance(err, dict) else str(d.get("_exception", "")))[:220] if (err or d.get("_exception")) else None,
           "text": (text or "")[:160], "usage": d.get("usage") if isinstance(d, dict) else None,
           "retry_after": r.headers.get("retry-after") if r is not None else None}
    rows.append(row)
    log.write({**row, "request_preview": (json.dumps(body)[:300] if body is not None else (raw[:200].decode(errors='replace') if raw else None))})
    print(f"{name:<36} {str(status):<5} {el:>8}ms  {row['code'] or ''}  {(row['message'] or row['text'] or '')[:150]!r}")
    time.sleep(0.8)
    return row, d


with httpx.Client(headers=AUTH_HEADER, timeout=120) as c:
    print("== validation ==")
    post(c, "empty_input", {"input": ""}, NOCACHE, expect="400")
    post(c, "whitespace_input", {"input": "   "}, NOCACHE, expect="400 or answer")
    post(c, "input_number", {"input": 42}, NOCACHE, expect="400")
    post(c, "input_missing", {"model": "moss/fastlane-1"}, NOCACHE, expect="400")
    post(c, "unknown_field", {"input": "hi", "foo": 1}, NOCACHE, expect="400 unsupported_parameter (docs)")
    post(c, "max_output_tokens_0", {"input": "hi", "max_output_tokens": 0}, NOCACHE, expect="400")
    post(c, "max_output_tokens_neg", {"input": "hi", "max_output_tokens": -5}, NOCACHE, expect="400")
    post(c, "max_output_tokens_1", {"input": "Tell me a story.", "max_output_tokens": 1}, NOCACHE, expect="incomplete, 1 token")
    post(c, "max_output_tokens_1e9", {"input": "Say ok.", "max_output_tokens": 1_000_000_000}, NOCACHE, expect="400 or capped")
    post(c, "temperature_5", {"input": "hi", "temperature": 5}, NOCACHE, expect="400 (OpenAI range 0-2)")
    post(c, "model_empty_string", {"input": "hi", "model": ""}, NOCACHE, expect="400")
    post(c, "reasoning_effort_on_fastlane", {"input": "hi", "reasoning": {"effort": "high"}, "max_output_tokens": 20}, NOCACHE, expect="?")
    post(c, "malformed_json", raw=b'{"input": "hi",', headers=NOCACHE, expect="400")
    post(c, "unicode_rtl_emoji_nul", {"input": "مرحبا 👋🏽 שלום \u0000 नमस्ते — reply with the word ok", "max_output_tokens": 20}, NOCACHE, expect="200")
    post(c, "tool_malformed", {"input": "hi", "tools": [{"type": "function"}]}, NOCACHE, expect="400")
    post(c, "builtin_web_search_tool", {"input": "hi", "tools": [{"type": "web_search"}]}, NOCACHE, expect="400 (docs)")

    print("\n== size limits ==")
    big = "word " * 270_000  # ~270k tokens, ~1.35 MB: over the 262,144-token window, under 4 MB
    post(c, "context_over_262k_tokens", {"input": big, "max_output_tokens": 10}, NOCACHE, expect="400 context_length_exceeded")
    huge = "x" * (4 * 1024 * 1024 + 1000)
    post(c, "body_over_4mb", {"input": huge}, NOCACHE, expect="413")
    post(c, "haiku_over_64k_prompt", {"model": "anthropic/claude-haiku-5.5", "input": "word " * 70_000, "max_output_tokens": 10}, NOCACHE,
         expect="400 (docs: Haiku 64k on Moss key)")

    print("\n== reply cache correctness ==")
    tag = uuid.uuid4().hex[:6]
    q = f"Say hello to Sam. ({tag})"
    a, _ = post(c, "cache_A_french", {"input": q, "instructions": "Always answer in French.", "max_output_tokens": 30}, expect="French")
    b, _ = post(c, "cache_B_german_same_input", {"input": q, "instructions": "Always answer in German.", "max_output_tokens": 30}, expect="German, NOT cached French")
    m, _ = post(c, "cache_C_other_model_same_input", {"input": q, "instructions": "Always answer in French.", "model": "anthropic/claude-haiku-5.5", "max_output_tokens": 30}, expect="fresh answer from Haiku")
    t, _ = post(c, "cache_D_max_tokens_5_same_input", {"input": q, "instructions": "Always answer in French.", "max_output_tokens": 5}, expect="<=5 tokens, not the cached 30-token reply")
    q2 = f"Which customers asked for refunds? ({tag})"
    r1, _ = post(c, "cache_E_no_index", {"input": q2, "max_output_tokens": 40}, {"X-Moss-Retrieve": "off"}, expect="generic")
    r2, _ = post(c, "cache_F_with_index_same_input", {"input": q2, "max_output_tokens": 40}, {"X-Moss-Indexes": "voice-agent-context"}, expect="grounded, NOT cached generic")
    s1, _ = post(c, "cache_G_schema_json", {"input": f"Capital of France? ({tag})", "max_output_tokens": 30,
                 "text": {"format": {"type": "json_schema", "name": "c", "schema": {"type": "object", "properties": {"capital": {"type": "string"}}, "required": ["capital"], "additionalProperties": False}, "strict": True}}}, expect="JSON")
    s2, _ = post(c, "cache_H_plain_same_input", {"input": f"Capital of France? ({tag})", "max_output_tokens": 30}, expect="plain text, NOT cached JSON")

    print("\n== burst: 20 concurrent requests (fastlane burst limit is 10) ==")
    def one(i):
        t0 = time.perf_counter()
        r = httpx.post(f"{BASE_URL}/responses", json={"input": f"ok {i} {uuid.uuid4().hex[:4]}", "max_output_tokens": 5},
                       headers={**AUTH_HEADER, **NOCACHE}, timeout=60)
        return {"i": i, "status": r.status_code, "ms": ms(t0), "retry_after": r.headers.get("retry-after"),
                "remaining": r.headers.get("x-ratelimit-remaining-requests"), "limit": r.headers.get("x-ratelimit-limit-requests"),
                "reset": r.headers.get("x-ratelimit-reset-requests"),
                "error": (r.json().get("error") or {}).get("message") if r.status_code >= 400 else None}
    with cf.ThreadPoolExecutor(20) as ex:
        burst = list(ex.map(one, range(20)))
    for b_ in sorted(burst, key=lambda x: x["i"]):
        print(f"  #{b_['i']:<2} {b_['status']} {b_['ms']:>7}ms limit={b_['limit']} remaining={b_['remaining']} reset={b_['reset']} retry-after={b_['retry_after']} {b_['error'] or ''}")
    log.write({"case": "burst20", "results": burst})
    rows.append({"case": "burst20", "statuses": [b_["status"] for b_ in burst],
                 "n429": sum(b_["status"] == 429 for b_ in burst),
                 "retry_after_on_429": [b_["retry_after"] for b_ in burst if b_["status"] == 429]})

out = log.path.with_name(log.path.stem + "_summary.json")
out.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
print(f"\nlog: {log.path}")
