# Latency benchmark

**Claim tested:** "Sub-200ms time to first token" (portal welcome screen), and "a grounded call streams its first token in under 200 ms" (`docs/inference/models`).

## Setup

- Windows 11 laptop in India, on a mobile hotspot. My campus network intercepts TLS for `*.moss.dev`, so I couldn't use it for API testing at all.
- Raw HTTP with `httpx`, streaming `POST /v1/responses`. TTFT is measured from sending the request to the first `response.output_text.delta` event.
- `X-Moss-Cache: off` and a unique prompt on every request, unless a condition says otherwise.
- `max_output_tokens` 40 for fastlane-1 conditions, and 600 for the cross-model run because reasoning models spend tokens before any visible text.
- Requests paced at about 85/min to stay under the 120/min project limit. My first, unpaced run hit `429` after about 30 requests.
- Every request was served by the same gateway box (`x-moss-box: g2a0e48`).

Scripts: `scripts/inference_03_latency_benchmark.py`, `scripts/inference_04_latency_control.py`, `scripts/inference_05_retrieval.py`
Raw data: `logs/inference_03_*`, `logs/inference_04_*`, `logs/inference_05_*` · Summaries: `results/inference/*.csv`

## fastlane-1 (paced run, n=30 unless noted)

| Condition | p50 TTFT | p90 | min | under 200 ms |
|---|---|---|---|---|
| Network floor: `GET /v1/models`, no model | 97 ms | 218 ms | 77 ms | — |
| Warm connection, short prompt | **163 ms** | 1,217 ms* | 131 ms | 22/30 |
| Warm, reply-cache hit | **103 ms** | 145 ms | 81 ms | 30/30 |
| Warm, about 2k-token input (n=10) | 270 ms | 621 ms* | 226 ms | 0/10 |
| New TCP+TLS connection per request (n=15) | 341 ms | 416 ms | 271 ms | 0/15 |
| Grounded, `X-Moss-Indexes` set (n=15)** | **176 ms** | 184 ms | 159 ms | 15/15 |
| Same session, retrieval off (n=15)** | 127 ms | 147 ms | 112 ms | 15/15 |

\* The tail comes from 5–10 second windows where *every* request was slow, including the no-model control (see below).
\** From `inference_05_retrieval.py`, interleaved on one connection. `x-moss-retrieve-ms` was p50 10.8 ms.

Warm, short-prompt p50 across three separate runs: **154 ms, 163 ms and 163–176 ms**.

## Is the tail Moss or my network?

`inference_04_latency_control.py` interleaves three request types round-robin for 20 rounds: fastlane-1 with `max_output_tokens=40`, fastlane-1 with `max_output_tokens=600`, and `GET /v1/models`.

| Arm | p50 | p90 | under 200 ms |
|---|---|---|---|
| fastlane-1, max 40 | 176 ms | 1,472 ms | 13/20 |
| fastlane-1, max 600 | 163 ms | 1,444 ms | 14/20 |
| `GET /v1/models` | 123 ms | 1,310 ms | 15/20 |

In rounds 1, 18 and 19, all three request types spiked to 1.3–2.1 s together, including the one that never touches a model. So the spikes happen in the network or at the edge (most likely my hotspot), not in inference. `max_output_tokens` has no effect on TTFT.

## Other models through the same endpoint (n=5)

| Model | p50 TTFT | | Model | p50 TTFT |
|---|---|---|---|---|
| gemini-3.5-flash-lite | 720 ms | | gpt-6-luna | 2.01 s |
| claude-fable-5.1 | 781 ms | | claude-haiku-5.5 | 2.04 s |
| deepseek-v4.1-flash | 1.04 s | | claude-opus-5.5 | 2.10 s |
| gpt-6.1-sol | 1.26 s | | gpt-6.1-terra | 2.27 s |
| qwen3.8-flash | 1.53 s | | minimax-m3.1-flash | 2.60 s |
| kimi-k3 | 1.56 s | | glm-5.3 | 3.11 s |
| deepseek-v4.1-flash-1017 | 1.70 s | | glm-5.3-flash | 3.73 s |
| gpt-6-astra | 1.85 s | | gemini-3.8-flash | 4.44 s |
| claude-sonnet-5.5 | 1.93 s | | gemini-4-argon | 4.65 s |

n=5 per model is only indicative. Reasoning models include hidden reasoning time before the first visible token.

## Takeaways

- **The claim holds for what it describes.** fastlane-1 on a warm connection with a short prompt gets its first token in about 150–175 ms from India, and grounding adds only about 50 ms.
- **It doesn't hold outside that case,** and the marketing doesn't say so. A new connection costs about 340 ms because of TLS setup, a 2k-token prompt about 270 ms, and every other model in the catalogue takes 0.7–4.7 s. Real voice agents send long system prompts and conversation history, so the long-prompt row is closer to real use.
- **The reply cache helps** (p50 103 ms, 0 input tokens billed), but only for exact repeats.
