# Moss Inference review

My work sample for Moss: a hands-on review of the Moss Inference portal, the Inference API and the Tasks API. Everything below comes from scripts in this repo, and the raw output of every run is in [`logs/`](logs/).

Testing was done on 26–27 Nov 2026 with `moss` 1.26.0 and `openai` 3.60.0.

## Summary

**Portal** ([details](docs/portal.md))
- The Playground is the strongest page. Each reply shows retrieval time, first-token time and total time, and "Get code" turns the session into working code.
- Refused requests (`400`, `429`) never reach Logs & Traces, so the `request_id` from an error body can't be looked up, and the dashboard reports 0% errors.
- Onboarding from the Inference link walks you through the search product. The Playground starts with retrieval off, and the sample index holds customer questions instead of knowledge, so the main feature is hard to see on day one.
- Open-model prices differ between the portal and the docs.

**Inference API** ([details](docs/inference-api.md), [latency](docs/latency-benchmark.md))
- fastlane-1 meets its sub-200 ms claim: p50 time to first token is 154–176 ms from India (about 90 ms of that is network). Grounded calls are p50 176 / p90 184 ms, with retrieval itself at about 11 ms.
- OpenAI compatibility is solid: 16/16 checks passed with the official client, including tool calling and strict JSON output on both APIs.
- The reply cache is keyed correctly. I couldn't get it to return an answer meant for a different request.
- Where it broke:
  - Bodies over 4 MB get a dropped connection instead of `413`.
  - Some error messages leak the model server's field names (`max_tokens`, `max_model_len`).
  - Empty input is accepted and billed.
  - The rate-limit headers mix the sustained and burst limits.
- One grounded call spent 3.9 s in retrieval. I couldn't reproduce it after 3, 10 or 35 minutes idle (retrieval stayed at about 10 ms), so I've written it up as a one-off, not a pattern.

**Tasks API** ([details](docs/tasks-api.md))
- The agent is accurate and honest. It matched the live Hacker News #1 title, browsed to iana.org for a real contact address, refused to invent a number for a fictional population, and ignored a prompt injection.
- Validation and idempotency are excellent.
- Where it broke:
  - A $0.01 budget was overshot 2.5×.
  - Tasks stopped by the time limit or cancelled return no partial result, even after several paid steps.
  - Cancel takes about 14 s to land.
  - Loopback and private-network start URLs are accepted.

Total spend for all testing: $0.75 of the $10 sign-up credit ($0.15 inference tokens, $0.02 for 40 retrievals, $0.58 for 20 browser tasks), per the portal Usage page on 27 Nov.

## Repository layout

```
docs/                  write-ups: portal, inference API, latency benchmark, tasks API
scripts/
  common.py            credentials from .env, JSONL logging with key redaction
  inference_01..09     inference tests, in the order I ran them
  tasks_client.py      thin raw-HTTP client for the Tasks endpoints
  tasks_01..04         tasks tests
logs/                  raw output of every run (index in logs/README.md)
results/
  inference/           latency summary tables (CSV)
  tasks/               task traces and screenshots
```

| Script | What it does |
|---|---|
| `inference_01_smoke_test.py` | First streaming and non-streaming calls over raw HTTP; reply cache on and off |
| `inference_02_sdk_smoke_test.py` | The portal quickstart through the Moss SDK |
| `inference_03_latency_benchmark.py` | TTFT across warm, cold, cached and long-prompt conditions, plus every catalogue model |
| `inference_04_latency_control.py` | Interleaved control that separates network spikes from inference latency |
| `inference_05_retrieval.py` | Index contents, grounded vs ungrounded answers, retrieval overhead, index header edge cases |
| `inference_06_retrieval_cold_start.py` | Grounded calls after controlled idle periods |
| `inference_07_openai_compatibility.py` | The official `openai` client against Moss: 17 checks |
| `inference_08_edge_cases.py` | Input validation, size limits, reply-cache correctness, burst rate limiting |
| `inference_09_limit_checks.py` | The 32-index limit, the 4 MB body limit, the built-in system prompt |
| `tasks_01_baseline.py` | One well-specified task with a schema |
| `tasks_02_validation.py` | 45 validation, auth, idempotency and cancel cases |
| `tasks_03_behaviour.py` | Accuracy, honesty, prompt injection, budget and runtime limits, concurrency, cancel mid-run |
| `tasks_04_limits_followup.py` | Runtime enforcement on a long task; repeat of the budget test |

## Running it

Python 3.10+.

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; use .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.example .env          # add your project ID and key from the Moss portal
cd scripts
python inference_01_smoke_test.py
```

Each script writes a timestamped JSONL log to `logs/`. Some notes before you run them:

- The latency benchmark paces itself at about 85 requests/min to stay under the 120/min limit (`--pace` to change).
- The task scripts spend real credit. Every task has a `max_cost_usd`, and the whole tasks suite cost about $0.60.
- `inference_05_retrieval.py` uses the sample index `voice-agent-context` that new projects get.

## Test environment and caveats

- Windows 11, Python 3.10.11, in India.
- My campus network intercepts TLS for `*.moss.dev` (the certificates are re-signed by a FortiGate). Python correctly refuses those connections, so all API testing was done over a mobile hotspot. Latency figures include roughly 90 ms of network time.
- Short bursts of 1–2 s latency also showed up on a no-model control request at the same moments, so I've treated them as network noise (see [latency-benchmark.md](docs/latency-benchmark.md)).
- I deliberately didn't probe what the task browser can reach on private networks. I only recorded that those start URLs are accepted.
- Where my first conclusions turned out to be wrong after reading the docs, I've corrected them. The notes are at the end of [inference-api.md](docs/inference-api.md).
