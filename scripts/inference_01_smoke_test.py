"""First contact: one non-streaming and one streaming call to /v1/responses over raw HTTP.

Measures time-to-headers, time-to-first-text-token and total time, and logs
response headers, status, usage and the raw event types seen.
"""
from __future__ import annotations

import json
import sys
import time

import httpx

from common import AUTH_HEADER, BASE_URL, JsonlLog, ms

log = JsonlLog("inference_01_smoke_test")
PROMPT = "In one sentence, what is Moss?"


def non_streaming(client: httpx.Client, cache: bool) -> None:
    body = {"input": PROMPT, "stream": False}
    hdrs = {} if cache else {"X-Moss-Cache": "off"}
    t0 = time.perf_counter()
    r = client.post(f"{BASE_URL}/responses", json=body, headers=hdrs)
    total = ms(t0)
    try:
        data = r.json()
    except ValueError:
        data = {"_raw": r.text[:2000]}
    text = data.get("output_text") if isinstance(data, dict) else None
    if text is None and isinstance(data, dict):
        # Responses-style: output[].content[].text
        parts = [c.get("text", "") for o in data.get("output", []) or [] for c in (o.get("content") or []) if isinstance(c, dict)]
        text = "".join(parts) or None
    rec = {
        "kind": "non_streaming", "cache": cache, "status": r.status_code, "total_ms": total,
        "headers": dict(r.headers), "model": data.get("model") if isinstance(data, dict) else None,
        "usage": data.get("usage") if isinstance(data, dict) else None, "text": text, "body": data,
    }
    log.write(rec)
    print(f"[non-stream cache={cache}] {r.status_code} total={total}ms model={rec['model']}")
    print(f"   usage={rec['usage']}")
    print(f"   text={text!r}")
    if r.status_code >= 400:
        print("   body:", json.dumps(data)[:800])


def streaming(client: httpx.Client, cache: bool) -> None:
    body = {"input": PROMPT, "stream": True}
    hdrs = {} if cache else {"X-Moss-Cache": "off"}
    t0 = time.perf_counter()
    t_headers = t_first_event = t_first_text = None
    event_types: dict[str, int] = {}
    text_parts: list[str] = []
    final = None
    with client.stream("POST", f"{BASE_URL}/responses", json=body, headers=hdrs) as r:
        t_headers = ms(t0)
        status = r.status_code
        headers = dict(r.headers)
        if status >= 400:
            err = r.read().decode(errors="replace")
            log.write({"kind": "streaming", "cache": cache, "status": status, "headers": headers, "error": err})
            print(f"[stream cache={cache}] {status} {err[:800]}")
            return
        for line in r.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            if t_first_event is None:
                t_first_event = ms(t0)
            try:
                ev = json.loads(payload)
            except ValueError:
                continue
            et = ev.get("type", "?")
            event_types[et] = event_types.get(et, 0) + 1
            if et == "response.output_text.delta":
                if t_first_text is None:
                    t_first_text = ms(t0)
                text_parts.append(ev.get("delta", ""))
            if et in ("response.completed", "response.failed", "response.incomplete"):
                final = ev.get("response")
    total = ms(t0)
    rec = {
        "kind": "streaming", "cache": cache, "status": status, "headers": headers,
        "time_to_headers_ms": t_headers, "time_to_first_event_ms": t_first_event,
        "ttft_ms": t_first_text, "total_ms": total, "event_types": event_types,
        "text": "".join(text_parts), "usage": (final or {}).get("usage"), "model": (final or {}).get("model"),
    }
    log.write(rec)
    print(f"[stream cache={cache}] {status} headers={t_headers}ms first_event={t_first_event}ms "
          f"TTFT={t_first_text}ms total={total}ms model={rec['model']}")
    print(f"   events={event_types}")
    print(f"   usage={rec['usage']}")
    print(f"   text={rec['text']!r}")


def main() -> None:
    with httpx.Client(headers=AUTH_HEADER, timeout=60) as client:
        non_streaming(client, cache=False)
        non_streaming(client, cache=True)
        non_streaming(client, cache=True)  # second identical call: does the reply cache kick in?
        streaming(client, cache=False)
        streaming(client, cache=True)
    print(f"\nlog: {log.path}")


if __name__ == "__main__":
    sys.exit(main())
