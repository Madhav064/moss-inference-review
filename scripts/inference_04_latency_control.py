"""Controlled follow-up to inference_03_latency_benchmark.py.

Interleaves, round-robin on one warm connection:
  A  fastlane-1, cache off, max_output_tokens=40
  B  fastlane-1, cache off, max_output_tokens=600
  C  GET /v1/models (network + gateway control, no model)
so a network blip shows up in C at the same moment as in A/B, and any effect of
max_output_tokens on TTFT shows up as A vs B under identical conditions.
"""
from __future__ import annotations

import statistics
import time
import uuid

import httpx

from common import AUTH_HEADER, BASE_URL, JsonlLog, ms
from inference_03_latency_benchmark import baseline_once, pct, stream_once

log = JsonlLog("inference_04_latency_control")
ROUNDS = 20
PACE = 0.7


def main() -> None:
    res: dict[str, list[float]] = {"A_max40": [], "B_max600": [], "C_models": []}
    with httpx.Client(headers=AUTH_HEADER, timeout=60) as c:
        stream_once(c, "warmup", f"warm-up {uuid.uuid4()}", cache=False)
        for i in range(ROUNDS):
            line = [f"r{i:02d}"]
            for name in ("A_max40", "B_max600", "C_models"):
                if name == "C_models":
                    rec = baseline_once(c)
                else:
                    rec = stream_once(c, name, f"Give one short tip about latency. ({uuid.uuid4().hex[:8]})",
                                      cache=False, model="moss/fastlane-1", max_out=40 if name == "A_max40" else 600)
                rec["round"] = i
                rec["arm"] = name
                log.write(rec)
                t = rec.get("ttft_ms")
                if rec.get("status") == 200 and t is not None:
                    res[name].append(t)
                line.append(f"{name}={t}")
                time.sleep(PACE)
            print("  ".join(line))
    print("\narm        n   p50    p90    p99    mean   <200")
    for k, v in res.items():
        print(f"{k:<10}{len(v):>3}{pct(v,50):>7}{pct(v,90):>7}{pct(v,99):>7}{round(statistics.mean(v),1):>8}  {sum(x<200 for x in v)}/{len(v)}")
    print(f"\nlog: {log.path}")


if __name__ == "__main__":
    main()
