"""Three small follow-up checks on documented limits and defaults.

  index_limit    Docs: more than 32 index names returns 400. Sends 32/33/40 copies of a real
                 index name, then 33 distinct unknown names.
  body_size      Docs: a body over 4 MB returns 413. Sends ~3.9 MB, ~4.3 MB and ~6 MB bodies.
  system_prompt  Compares input-token counts with and without `X-Moss-System-Prompt: off`
                 to see whether the per-request overhead comes from the project prompt.
"""
from __future__ import annotations

import json
import sys
import time

import httpx

from common import AUTH_HEADER, BASE_URL, JsonlLog

INDEX = "voice-agent-context"
NOCACHE = {"X-Moss-Cache": "off"}


def index_limit(c: httpx.Client) -> None:
    log = JsonlLog("inference_09_index_limit")
    for n in (32, 33, 40):
        h = {"X-Moss-Indexes": ",".join([INDEX] * n), **NOCACHE}
        r = c.post(f"{BASE_URL}/responses", json={"input": "One word: hi", "max_output_tokens": 16}, headers=h)
        body = r.json()
        log.write({"case": f"{n}_copies_of_valid_index", "status": r.status_code,
                   "retrieve_ms": r.headers.get("x-moss-retrieve-ms"), "body": body})
        print(f"{n} copies of {INDEX} -> {r.status_code} retrieve_ms={r.headers.get('x-moss-retrieve-ms')}")
    names = ",".join(f"idx{i}" for i in range(33))
    r = c.post(f"{BASE_URL}/responses", json={"input": "hi", "max_output_tokens": 16}, headers={"X-Moss-Indexes": names})
    log.write({"case": "33_unknown_names", "status": r.status_code, "body": r.json()})
    print(f"33 unknown names -> {r.status_code} {json.dumps(r.json().get('error'))[:160]}")


def body_size(c: httpx.Client) -> None:
    log = JsonlLog("inference_09_body_size")
    for size in (3_900_000, 4_300_000, 6_000_000):
        body = json.dumps({"input": "x" * size, "max_output_tokens": 5}).encode()
        t0 = time.perf_counter()
        try:
            r = c.post(f"{BASE_URL}/responses", content=body, headers={"Content-Type": "application/json", **NOCACHE})
            status, detail = r.status_code, r.text[:200]
        except httpx.HTTPError as e:
            status, detail = None, f"{type(e).__name__}: {e}"
        elapsed = round((time.perf_counter() - t0) * 1000)
        log.write({"body_bytes": len(body), "status": status, "detail": detail, "elapsed_ms": elapsed})
        print(f"body {len(body) / 1e6:.2f} MB -> {status} {detail[:120]!r} ({elapsed} ms)")
        time.sleep(1)


def system_prompt(c: httpx.Client) -> None:
    log = JsonlLog("inference_09_system_prompt")
    for mode, h in (("default", {}), ("system_prompt_off", {"X-Moss-System-Prompt": "off"})):
        for q in ("hi", "In one sentence, what is Moss?"):
            r = c.post(f"{BASE_URL}/responses", json={"input": q, "max_output_tokens": 40}, headers={**NOCACHE, **h})
            d = r.json()
            text = "".join(cc.get("text", "") for o in d.get("output", []) for cc in (o.get("content") or []) if isinstance(cc, dict))
            log.write({"mode": mode, "q": q, "status": r.status_code, "usage": d.get("usage"), "text": text})
            print(f"{mode:<18} {q!r:<34} input_tokens={(d.get('usage') or {}).get('input_tokens')} -> {text[:90]!r}")
            time.sleep(0.8)


CHECKS = {"index_limit": index_limit, "body_size": body_size, "system_prompt": system_prompt}

if __name__ == "__main__":
    selected = sys.argv[1:] or list(CHECKS)
    with httpx.Client(headers=AUTH_HEADER, timeout=120) as client:
        for name in selected:
            print(f"== {name} ==")
            CHECKS[name](client)
