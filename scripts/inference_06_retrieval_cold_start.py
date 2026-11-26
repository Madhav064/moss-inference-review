"""Re-check the retrieval cold start seen once in inference_05_retrieval.py (x-moss-retrieve-ms 3896.7 on the
first grounded call of a session, ~8 ms after).

Each probe, after a measured idle period with NO calls to the index:
  1. one ungrounded call (X-Moss-Retrieve: off)  -> is the model side cold?
  2. one grounded call (X-Moss-Indexes)           -> is the index cold? (x-moss-retrieve-ms)
  3. three more grounded calls                    -> warm baseline
Probes run at idle = 35 min (since the last grounded call), then 10 min, then 3 min.

Usage: python inference_06_retrieval_cold_start.py 2026-11-26T18:13:58Z
"""
from __future__ import annotations

import json
import sys
import time
import uuid
from datetime import datetime, timezone

import httpx

from common import AUTH_HEADER, BASE_URL, JsonlLog, ms

log = JsonlLog("inference_06_retrieval_cold_start")
INDEX = "voice-agent-context"


def call(c: httpx.Client, grounded: bool) -> dict:
    h = {"X-Moss-Cache": "off", **({"X-Moss-Indexes": INDEX} if grounded else {"X-Moss-Retrieve": "off"})}
    body = {"input": f"Which customers asked for refunds? One sentence. ({uuid.uuid4().hex[:6]})", "stream": True, "max_output_tokens": 40}
    t0 = time.perf_counter()
    ttft = None
    with c.stream("POST", f"{BASE_URL}/responses", json=body, headers=h) as r:
        headers_ms = ms(t0)
        rid = r.headers.get("x-moss-request-id")
        rms = r.headers.get("x-moss-retrieve-ms")
        box = r.headers.get("x-moss-box")
        for line in r.iter_lines():
            if line.startswith("data:") and '"response.output_text.delta"' in line and ttft is None:
                ttft = ms(t0)
    return {"grounded": grounded, "status": r.status_code, "retrieve_ms": float(rms) if rms else None,
            "headers_ms": headers_ms, "ttft_ms": ttft, "total_ms": ms(t0), "request_id": rid, "box": box}


def probe(label: str, idle_s: float) -> None:
    with httpx.Client(headers=AUTH_HEADER, timeout=60) as c:
        seq = [call(c, False), call(c, True)] + [call(c, True) for _ in range(3)]
    for i, r in enumerate(seq):
        r.update(probe=label, idle_s=round(idle_s), order=i)
        log.write(r)
        print(f"  [{label}] #{i} grounded={r['grounded']!s:<5} status={r['status']} retrieve_ms={r['retrieve_ms']} "
              f"ttft={r['ttft_ms']} total={r['total_ms']} box={r['box']}", flush=True)


def wait_until(t_epoch: float) -> None:
    while (left := t_epoch - time.time()) > 0:
        time.sleep(min(left, 30))


def main() -> None:
    last = datetime.fromisoformat(sys.argv[1].replace("Z", "+00:00")).timestamp()
    plan = [("idle35m", 35 * 60), ("idle10m", 10 * 60), ("idle3m", 3 * 60)]
    for label, idle in plan:
        target = last + idle
        print(f"{label}: waiting until {datetime.fromtimestamp(target, timezone.utc):%H:%M:%S}Z", flush=True)
        wait_until(target)
        probe(label, time.time() - last)
        last = time.time()  # the probe's own grounded calls reset the idle clock
    print(f"log: {log.path}", flush=True)


if __name__ == "__main__":
    main()
