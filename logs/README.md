# Logs

Raw output from every run. File names follow the script that wrote them, plus a UTC timestamp. All runs are from 26 Nov 2026 (UTC).

- `*.jsonl`: one JSON record per request or test case, with the request, status, timings, response headers and response body. The project key is redacted before writing (`scripts/common.py`).
- `*_summary.json`: the per-case summary a script prints at the end.
- `*_console.txt`: the console output of that run.

| Script | Log files | Notes |
|---|---|---|
| `inference_01_smoke_test.py` | `inference_01_smoke_test_20261126T170414Z.jsonl` | First attempt. Sent `cache` as a body field, which returns `400 unsupported_parameter`. Kept because it shows that behaviour. |
| | `inference_01_smoke_test_20261126T170441Z.jsonl` | Same calls with cache control moved to the `X-Moss-Cache` header. |
| `inference_02_sdk_smoke_test.py` | `inference_02_sdk_smoke_test_20261126T170531Z.jsonl` | Portal quickstart through the Moss SDK. |
| `inference_03_latency_benchmark.py` | `..._20261126T171222Z.jsonl`, `..._run1_unpaced_console.txt` | Run 1, unpaced. Hit the 120/min limit (`429`) and used a 40-token cap that starved reasoning models. Superseded by run 2, kept as evidence of the rate limit. |
| | `..._20261126T171653Z.jsonl`, `..._run2_paced_console.txt` | **Reference run**: paced, 600-token cap for the cross-model section. |
| `inference_04_latency_control.py` | `inference_04_latency_control_20261126T172559Z.jsonl` | Interleaved control used to separate network spikes from inference latency. |
| `inference_05_retrieval.py` | `inference_05_retrieval_20261126T180708Z.jsonl` | Index contents, grounding on/off, retrieval overhead. The run stopped at one edge case because `httpx` itself refuses a header value with leading spaces. |
| | `inference_05_retrieval_20261126T180939Z.jsonl`, `..._edge_cases_rerun_console.txt` | Edge cases re-run with that case changed to spaces around the comma. |
| `inference_06_retrieval_cold_start.py` | `inference_06_retrieval_cold_start_20261126T181859Z.jsonl`, `..._console.txt` | Grounded calls after 35, 10 and 3 minutes of idle. The 3.9 s retrieval from the `inference_05` run did not reproduce. |
| `inference_07_openai_compatibility.py` | `inference_07_openai_compatibility_20261126T181220Z*` | 17 checks with the official `openai` client. |
| `inference_08_edge_cases.py` | `inference_08_edge_cases_20261126T181330Z*` | Validation, size limits, reply-cache correctness, burst rate limiting. |
| `inference_09_limit_checks.py` | `inference_09_index_limit_*`, `inference_09_body_size_*`, `inference_09_system_prompt_*` | Follow-up checks on the 32-index limit, the 4 MB body limit and the built-in prompt. |
| `tasks_01_baseline.py` | `tasks_01_baseline_20261126T173128Z.jsonl` | One task on example.com. |
| `tasks_02_validation.py` | `tasks_02_validation_20261126T173500Z.jsonl` | First run. My "safe" limits used a 30 s runtime, below the gateway's 60 s minimum, so many cases failed on that instead of the field under test. Superseded. |
| | `tasks_02_validation_20261126T173557Z*` | **Reference run** with a 60 s runtime. |
| `tasks_03_behaviour.py` | `tasks_03_behaviour_20261126T173858Z*` | Six concurrent behaviour tasks, then cancel mid-run. |
| `tasks_04_limits_followup.py` | `tasks_04_limits_followup_20261126T174113Z*` | Runtime enforcement and a repeat of the budget test. |
