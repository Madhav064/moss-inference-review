"""Retrieval + inference ("one box") tests against the sample index `voice-agent-context`.

1. What is in the index (moss.MossClient query, the search product's own SDK).
2. Grounding: the same questions with retrieval ON (X-Moss-Indexes) vs OFF.
3. Retrieval overhead: x-moss-retrieve-ms header and TTFT with vs without retrieval (n=15 each, paced).
4. Edge cases: unknown index, empty index list, many indexes, retrieve off with index named,
   index name injection-ish strings.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import time
import uuid

import httpx
from moss import MossClient, QueryOptions

from common import AUTH_HEADER, BASE_URL, PROJECT_ID, PROJECT_KEY, JsonlLog, ms
from inference_03_latency_benchmark import pct

log = JsonlLog("inference_05_retrieval")
INDEX = "voice-agent-context"
PACE = 0.8


def call(c: httpx.Client, prompt: str, headers: dict, stream: bool = True, max_out: int = 200) -> dict:
    body = {"input": prompt, "stream": stream, "max_output_tokens": max_out}
    t0 = time.perf_counter()
    rec = {"prompt": prompt, "req_headers": headers}
    if not stream:
        r = c.post(f"{BASE_URL}/responses", json=body, headers=headers)
        rec.update(status=r.status_code, total_ms=ms(t0), retrieve_ms=r.headers.get("x-moss-retrieve-ms"))
        d = r.json()
        rec["body"] = d
        rec["text"] = "".join(cc.get("text", "") for o in d.get("output", []) or [] for cc in (o.get("content") or []) if isinstance(cc, dict)) if r.status_code == 200 else None
        return rec
    with c.stream("POST", f"{BASE_URL}/responses", json=body, headers=headers) as r:
        rec.update(status=r.status_code, retrieve_ms=r.headers.get("x-moss-retrieve-ms"),
                   resp_headers={k: v for k, v in r.headers.items() if k.startswith("x-moss")})
        if r.status_code >= 400:
            rec["error"] = r.read().decode(errors="replace")[:600]
            return rec
        ttft, parts, usage = None, [], None
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            p = line[5:].strip()
            if p == "[DONE]":
                break
            try:
                ev = json.loads(p)
            except ValueError:
                continue
            if ev.get("type") == "response.output_text.delta":
                ttft = ttft or ms(t0)
                parts.append(ev.get("delta", ""))
            elif ev.get("type") in ("response.completed", "response.incomplete"):
                usage = (ev.get("response") or {}).get("usage")
        rec.update(ttft_ms=ttft, total_ms=ms(t0), text="".join(parts), usage=usage)
    return rec


async def index_contents() -> list[dict]:
    client = MossClient(PROJECT_ID, PROJECT_KEY)
    await client.load_index(INDEX)
    out = []
    for q in ["refund", "damaged item", "delivery", "account password", "pricing plan", "opening hours"]:
        res = await client.query(INDEX, q, QueryOptions(top_k=3))
        out.append({"query": q, "time_taken_ms": getattr(res, "time_taken_ms", None),
                    "docs": [{"id": getattr(d, "id", None), "score": round(getattr(d, "score", 0), 3),
                              "text": (getattr(d, "text", "") or "")[:160]} for d in res.docs]})
    return out


def main(edge_only: bool = False) -> None:
    if edge_only:
        return edge_cases()
    print("== 1. index contents (MossClient, local search) ==")
    try:
        contents = asyncio.run(index_contents())
        for q in contents:
            print(f"  [{q['query']}] {q['time_taken_ms']}ms")
            for d in q["docs"]:
                print(f"     {d['score']}  {d['text']!r}")
        log.write({"part": "index_contents", "result": contents})
    except Exception as e:  # noqa: BLE001
        print("  MossClient failed:", type(e).__name__, e)
        log.write({"part": "index_contents", "error": repr(e)})

    on = {"X-Moss-Indexes": INDEX, "X-Moss-Cache": "off"}
    off = {"X-Moss-Retrieve": "off", "X-Moss-Cache": "off"}
    with httpx.Client(headers=AUTH_HEADER, timeout=60) as c:
        call(c, f"warm-up {uuid.uuid4()}", off)

        print("\n== 2. grounding: retrieval ON vs OFF ==")
        questions = ["A customer says their item arrived damaged. What do our records say about it?",
                     "Which customers have asked for refunds and why?",
                     "What is our company's phone number?"]
        for q in questions:
            for label, h in (("ON ", on), ("OFF", off)):
                r = call(c, q, h, stream=False)
                log.write({"part": "grounding", "retrieval": label.strip(), **r})
                print(f"  [{label}] {r['status']} retrieve_ms={r.get('retrieve_ms')} {r['total_ms']}ms\n        Q: {q}\n        A: {(r.get('text') or r.get('body'))!s:.400}")
                time.sleep(PACE)

        print("\n== 3. retrieval overhead (n=15 each, interleaved, cache off) ==")
        ttft = {"on": [], "off": []}
        rms = []
        for i in range(15):
            for label, h in (("on", on), ("off", off)):
                r = call(c, f"Give one short tip for handling a refund request. ({uuid.uuid4().hex[:6]})", h, max_out=40)
                log.write({"part": "overhead", "retrieval": label, **{k: v for k, v in r.items() if k != 'text'}})
                if r.get("status") == 200 and r.get("ttft_ms"):
                    ttft[label].append(r["ttft_ms"])
                if label == "on" and r.get("retrieve_ms"):
                    rms.append(float(r["retrieve_ms"]))
                time.sleep(PACE)
        for k, v in ttft.items():
            print(f"  retrieval {k:<3}: n={len(v)} TTFT p50={pct(v,50)} p90={pct(v,90)} min={min(v) if v else None}")
        if rms:
            print(f"  x-moss-retrieve-ms: p50={pct(rms,50)} p90={pct(rms,90)} max={max(rms)}")
        log.write({"part": "overhead_summary", "ttft": ttft, "retrieve_ms": rms})
    edge_cases()


def edge_cases() -> None:
    with httpx.Client(headers=AUTH_HEADER, timeout=60) as c:
        print("\n== 4. edge cases ==")
        cases = {
            "unknown_index": {"X-Moss-Indexes": "does-not-exist"},
            "known_plus_unknown": {"X-Moss-Indexes": f"{INDEX},does-not-exist"},
            "empty_index_header": {"X-Moss-Indexes": ""},
            "duplicate_index": {"X-Moss-Indexes": f"{INDEX},{INDEX},{INDEX}"},
            "index_spaces_around_comma": {"X-Moss-Indexes": f"{INDEX} , {INDEX}"},
            "retrieve_off_but_index_named": {"X-Moss-Indexes": INDEX, "X-Moss-Retrieve": "off"},
            "retrieve_bogus_value": {"X-Moss-Indexes": INDEX, "X-Moss-Retrieve": "maybe"},
            "cache_bogus_value": {"X-Moss-Cache": "nah"},
            "index_path_traversal": {"X-Moss-Indexes": "../../other-project/index"},
            "index_200_names": {"X-Moss-Indexes": ",".join(f"idx{i}" for i in range(200))},
            "indexes_in_body_field": None,  # body field, see below
        }
        for name, h in cases.items():
            if h is None:
                r = c.post(f"{BASE_URL}/responses", json={"input": "Which customers asked for refunds?", "indexes": [INDEX], "max_output_tokens": 60},
                           headers={"X-Moss-Cache": "off"})
                rec = {"status": r.status_code, "retrieve_ms": r.headers.get("x-moss-retrieve-ms"), "body": r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text[:300]}
            else:
                rec = call(c, "Which customers asked for refunds? One sentence.", {**h, "X-Moss-Cache": h.get("X-Moss-Cache", "off")}, stream=False, max_out=60)
            log.write({"part": "edge", "case": name, **rec})
            err = (rec.get("body") or {}).get("error") if isinstance(rec.get("body"), dict) else None
            txt = rec.get("text")
            print(f"  {name:<30} {rec['status']} retrieve_ms={rec.get('retrieve_ms')} "
                  + (f"ERR {err.get('code')}: {err.get('message','')[:140]}" if err else f"A: {str(txt)[:140]!r}"))
            time.sleep(PACE)
    print(f"\nlog: {log.path}")


if __name__ == "__main__":
    import sys
    main(edge_only="--edge-only" in sys.argv)
