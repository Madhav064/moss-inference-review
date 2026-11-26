"""Latency benchmark for Moss Inference /v1/responses (streaming).

Measures time-to-first-text-token (TTFT) and total time from the client's
side, over raw HTTP so nothing in an SDK hides or adds time.

Conditions (all streaming, max_output_tokens capped to keep cost tiny):
  baseline   GET /v1/models on a warm connection: network + gateway floor, no model
  warm_nocache   warm keep-alive connection, X-Moss-Cache: off, unique prompts
  warm_cache     warm connection, identical prompt every time (reply cache on)
  cold_nocache   brand-new connection per request (DNS+TCP+TLS included), cache off
  long_nocache   warm, ~2k-token input, cache off
  model:<id>     warm, cache off, per model that works without a vendor key

Usage: python inference_03_latency_benchmark.py [--n 30] [--models-n 5] [--skip-models]
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import time
import uuid

import httpx

from common import AUTH_HEADER, BASE_URL, ROOT, JsonlLog, ms

RESULTS = ROOT / "results"
RESULTS.mkdir(exist_ok=True)
log = JsonlLog("inference_03_latency_benchmark")
MAX_OUT = 40
MODEL_MAX_OUT = 600  # reasoning models spend output tokens on hidden reasoning before any text
FILLER = ("Moss builds real-time semantic search and inference for voice agents. " * 160)  # ~2k tokens


def stream_once(client: httpx.Client, condition: str, prompt: str, *, cache: bool,
                model: str | None = None, max_out: int | None = None) -> dict:
    body = {"input": prompt, "stream": True, "max_output_tokens": max_out or MAX_OUT}
    if model:
        body["model"] = model
    hdrs = {} if cache else {"X-Moss-Cache": "off"}
    t0 = time.perf_counter()
    rec: dict = {"condition": condition, "model": model or "default", "cache": cache}
    try:
        with client.stream("POST", f"{BASE_URL}/responses", json=body, headers=hdrs) as r:
            rec["headers_ms"] = ms(t0)
            rec["status"] = r.status_code
            rec["box"] = r.headers.get("x-moss-box")
            rec["retrieve_ms"] = r.headers.get("x-moss-retrieve-ms")
            rec["rl_remaining_requests"] = r.headers.get("x-ratelimit-remaining-requests")
            rec["request_id"] = r.headers.get("x-moss-request-id")
            if r.status_code >= 400:
                rec["error"] = r.read().decode(errors="replace")[:500]
                rec["total_ms"] = ms(t0)
                return rec
            ttft = None
            n_deltas = 0
            usage = served_model = None
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    ev = json.loads(payload)
                except ValueError:
                    continue
                et = ev.get("type")
                if et == "response.output_text.delta":
                    n_deltas += 1
                    if ttft is None:
                        ttft = ms(t0)
                elif et in ("response.completed", "response.incomplete", "response.failed"):
                    resp = ev.get("response") or {}
                    usage = resp.get("usage")
                    served_model = resp.get("model")
                    if et != "response.completed":
                        rec["final_event"] = et
            rec.update(ttft_ms=ttft, total_ms=ms(t0), deltas=n_deltas, usage=usage, served_model=served_model)
    except httpx.HTTPError as e:
        rec.update(status=None, error=f"{type(e).__name__}: {e}", total_ms=ms(t0))
    return rec


def baseline_once(client: httpx.Client) -> dict:
    t0 = time.perf_counter()
    r = client.get(f"{BASE_URL}/models")
    return {"condition": "baseline_models_get", "status": r.status_code, "ttft_ms": ms(t0), "total_ms": ms(t0)}


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    if not xs:
        return float("nan")
    k = (len(xs) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[f] + (xs[c] - xs[f]) * (k - f), 1)


def summarize(rows: list[dict]) -> list[dict]:
    out = []
    keys = []
    for r in rows:
        k = (r["condition"], r.get("model", ""))
        if k not in keys:
            keys.append(k)
    for cond, model in keys:
        grp = [r for r in rows if r["condition"] == cond and r.get("model", "") == model]
        ok = [r for r in grp if r.get("status") == 200 and r.get("ttft_ms") is not None]
        ttft = [r["ttft_ms"] for r in ok]
        tot = [r["total_ms"] for r in ok]
        out.append({
            "condition": cond, "model": model, "n": len(grp), "ok": len(ok),
            "ttft_min": min(ttft) if ttft else None, "ttft_p50": pct(ttft, 50), "ttft_p90": pct(ttft, 90),
            "ttft_p95": pct(ttft, 95), "ttft_p99": pct(ttft, 99), "ttft_max": max(ttft) if ttft else None,
            "ttft_mean": round(statistics.mean(ttft), 1) if ttft else None,
            "under_200ms": f"{sum(t < 200 for t in ttft)}/{len(ttft)}" if ttft else "0/0",
            "total_p50": pct(tot, 50),
            "boxes": ",".join(sorted({str(r.get('box')) for r in ok})),
        })
    return out


def run(n: int, models_n: int, skip_models: bool, pace: float, only: set[str] | None) -> None:
    rows: list[dict] = []
    want = lambda c: only is None or c in only

    def record(rec: dict) -> None:
        rows.append(rec)
        log.write(rec)
        time.sleep(pace)  # stay under the 120 requests/minute project limit
        t = rec.get("ttft_ms")
        print(f"  {rec['condition']:<14} {rec.get('model','')[:28]:<28} status={rec.get('status')} "
              f"ttft={t} total={rec.get('total_ms')} box={rec.get('box')}"
              + (f" ERR={rec.get('error','')[:120]}" if rec.get("error") else ""))

    with httpx.Client(headers=AUTH_HEADER, timeout=60) as client:
        print("warm-up (discarded)")
        stream_once(client, "warmup", f"warm-up {uuid.uuid4()}", cache=False)

        print(f"\n[baseline] GET /v1/models x{n}")
        for _ in range(n if want("baseline") else 0):
            record(baseline_once(client))

        print(f"\n[warm_nocache] x{n}")
        for i in range(n if want("warm_nocache") else 0):
            record(stream_once(client, "warm_nocache", f"Give one short tip about latency. ({uuid.uuid4().hex[:8]})", cache=False))

        print(f"\n[warm_cache] x{n} (identical prompt; first call populates the cache)")
        for i in range(n if want("warm_cache") else 0):
            record(stream_once(client, "warm_cache", "Give one short tip about latency.", cache=True))

        print(f"\n[long_nocache] x{max(10, n // 3)} (~2k input tokens)")
        for i in range(max(10, n // 3) if want("long_nocache") else 0):
            record(stream_once(client, "long_nocache", f"{FILLER}\nSummarise the above in five words. ({uuid.uuid4().hex[:8]})", cache=False))

    print(f"\n[cold_nocache] x{max(10, n // 2)} (new connection each time)")
    for i in range(max(10, n // 2) if want("cold_nocache") else 0):
        with httpx.Client(headers=AUTH_HEADER, timeout=60) as c:
            record(stream_once(c, "cold_nocache", f"Give one short tip about latency. ({uuid.uuid4().hex[:8]})", cache=False))

    if not skip_models:
        with httpx.Client(headers=AUTH_HEADER, timeout=60) as client:
            ids = [m["id"] for m in client.get(f"{BASE_URL}/models").json().get("data", [])]
            print(f"\n[models] probing {len(ids)} models once each")
            usable = []
            for mid in ids:
                rec = stream_once(client, "model_probe", f"Say hi. ({uuid.uuid4().hex[:6]})", cache=False, model=mid, max_out=MODEL_MAX_OUT)
                record(rec)
                if rec.get("status") == 200 and rec.get("ttft_ms") is not None:
                    usable.append(mid)
            print(f"\nusable without vendor key: {usable}")
            for mid in usable:
                for i in range(models_n):
                    record(stream_once(client, "model", f"Give one short tip about latency. ({uuid.uuid4().hex[:8]})", cache=False, model=mid, max_out=MODEL_MAX_OUT))

    summary = summarize(rows)
    stamp = log.path.stem.split("_")[-1]
    csv_path = RESULTS / f"latency_summary_{stamp}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
        w.writeheader()
        w.writerows(summary)
    print("\nSUMMARY (ms)")
    print(f"{'condition':<20}{'model':<34}{'ok/n':>7}{'min':>8}{'p50':>8}{'p90':>8}{'p95':>8}{'p99':>8}{'max':>8}{'<200':>8}{'tot50':>8}")
    for s in summary:
        print(f"{s['condition']:<20}{s['model'][:33]:<34}{str(s['ok'])+'/'+str(s['n']):>7}"
              f"{str(s['ttft_min']):>8}{str(s['ttft_p50']):>8}{str(s['ttft_p90']):>8}{str(s['ttft_p95']):>8}"
              f"{str(s['ttft_p99']):>8}{str(s['ttft_max']):>8}{s['under_200ms']:>8}{str(s['total_p50']):>8}")
    print(f"\nlog: {log.path}\ncsv: {csv_path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--models-n", type=int, default=5)
    ap.add_argument("--skip-models", action="store_true")
    ap.add_argument("--pace", type=float, default=0.7, help="seconds between requests")
    ap.add_argument("--only", default="", help="comma list of conditions to run")
    a = ap.parse_args()
    run(a.n, a.models_n, a.skip_models, a.pace, set(a.only.split(",")) if a.only else None)
