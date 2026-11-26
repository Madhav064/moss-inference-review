# Inference API

Everything here was run against `https://inference.moss.dev/v1`, using raw HTTP (`httpx`), the Moss Python SDK (`moss` 1.26.0) and the official OpenAI client (`openai` 3.60.0). Each finding links to the script that produced it and the log it came from.

## What works well

**fastlane-1 is fast, and the headline claim holds.** On a warm connection with a short prompt, time to first token was **154–176 ms (p50)** across three separate runs from India. About 90–95 ms of that is network: a no-model `GET /v1/models` takes about 97 ms from the same machine. That puts server-side time around 70–90 ms, which matches the 90 ms "first token" shown in Logs & Traces for the same kind of request. Details are in [latency-benchmark.md](latency-benchmark.md).

**Grounded calls stay under 200 ms.** With `X-Moss-Indexes` set, first token was p50 **176 ms** and p90 **184 ms**, against 127 / 147 ms without retrieval (n=15 each, interleaved). `x-moss-retrieve-ms` was about 11 ms. The rest of the roughly 50 ms difference is the larger prompt. Grounded answers used the index and admitted what wasn't there ("I do not know our company's phone number"). Ungrounded answers fell back to generic "I can't access your data" replies.
Script: `inference_05_retrieval.py`.

**OpenAI compatibility is solid: 16/16 checks passed** with the official client, unchanged apart from base URL and key:
- `models.list`
- Responses (create and stream)
- Chat Completions (create and stream, with final usage)
- tool-call round trips on both APIs
- strict JSON-schema output on both
- multi-turn input
- `previous_response_id` refused and `store` ignored, both as documented
- correct exception classes (`BadRequestError` / `AuthenticationError`)
- `missing_provider_key` for bare vendor model names
- `temperature` refused on Anthropic models via the Moss key

Script: `inference_07_openai_compatibility.py`.

**The reply cache is keyed correctly.** I tried to make it serve a wrong answer and couldn't. Changing the instructions, model, `max_output_tokens`, index setting or output format each produced a fresh response. A cache hit bills 0 input tokens and is fast (p50 103 ms).
Script: `inference_08_edge_cases.py`.

**Validation and errors are clear for the most part.**
- `input must be a string or a list of items`
- `foo is not supported`
- `temperature must be in [0, 2]`
- `tools[0] of type web_search is not supported`
- A context overflow says "This request has about 337597 prompt tokens. The limit is 262144."
- Errors follow OpenAI's shape and always carry a `request_id`.

**One endpoint for many models.** Nineteen models (fastlane-1 plus OpenAI, Anthropic, Google and open models) work through the same call, billed to credits. Retrieval works the same on all of them.

## What didn't work for me

1. **Requests over 4 MB get a dropped connection instead of `413`.** The docs promise `413` for a body over 4 MB. At 4.3 MB and 6 MB, the server closed the connection without any response (`RemoteProtocolError: Server disconnected`). At 3.9 MB it returned a proper `400 context_length_exceeded`.
   Script: `inference_09_limit_checks.py body_size`.
2. **Some error messages come from the inference backend, not the API.**
   - `max_output_tokens: 0` → "**max_tokens** must be at least 1 (parameter=max_tokens, value=0)"
   - `max_output_tokens: 1000000000` → "**max_completion_tokens**=1000000000 cannot be greater than **max_model_len**=262144", with code `context_length_exceeded`
   - A malformed Responses-style function tool → a raw validation dump about `body.tools.0.function.name`, which is the Chat Completions shape.

   None of these name the field I actually sent.
3. **An empty prompt is accepted and billed.** `input: ""` returned 200, billed 87 input and 47 output tokens, and fastlane-1 introduced itself in Chinese ("你好！我是 Moss fastlane-1…"). The Tasks API rejects an empty `goal`, so the two APIs disagree.
4. **The rate-limit headers describe two different limits.** fastlane-1 allows 120 requests/min sustained, with a burst of 10. `x-ratelimit-limit-requests` reports 120, while `x-ratelimit-remaining-requests` counts down the burst bucket (9, 8 … 0; 49 on vendor models). A single 429 from my burst test carried `Retry-After: 1`, `x-ratelimit-reset-requests: 5s`, and the message "too many requests **per minute**", which is three different signals. The burst limit itself is enforced exactly: 20 concurrent requests gave 10 × 200 and 10 × 429.
5. **A typo in an index name returns a misleading error.** `X-Moss-Indexes: does-not-exist` returns `403 permission_error: names an index outside this project`. The index doesn't exist in any project. Because this check runs first, the documented `400` for "more than 32 indexes" only shows up if all the names are real (duplicates are removed before counting).
6. **Header values aren't validated.** `X-Moss-Retrieve: maybe` and `X-Moss-Cache: nah` are silently treated as "on", which is inconsistent with how strict body validation is.
7. **The model's built-in identity shows up in answers.** Every request carries about 85 tokens of a built-in prompt that `X-Moss-System-Prompt: off` doesn't remove. Asked "what is Moss?", fastlane-1 says "Moss is the identity I use to refer to myself". A customer's branded voice agent will introduce itself as Moss unless its instructions override this.
   Script: `inference_09_limit_checks.py system_prompt`.
8. **Smaller issues**
   - `GET /v1/models` lists every model, including OpenAI, Anthropic and Google ones, as `"owned_by": "moss"` with `"created": 0`.
   - The response header `vary: Origin, Origin` is duplicated.
   - `via` shows two Caddy hops behind the Google load balancer.
   - `server: uvicorn` and an internal `x-moss-box` id are exposed.
   - `X-Request-Id` isn't echoed back.
   - One retrieval ($0.0005) costs more than the fastlane-1 call it grounds ($0.0004 in the request detail). Fine, but worth stating clearly on the pricing page.

## Cold start (re-check)

In my first retrieval run, the first grounded request of the session reported `x-moss-retrieve-ms: 3896.7` (about 3.9 s). Every request after that took about 8 ms. That would mean several seconds of silence for a voice agent's first caller, so I tried to reproduce it with controlled idle periods and no other calls to the index in between (`inference_06_retrieval_cold_start.py`):

| Idle before probe | First call (ungrounded, new connection) | First grounded call: `x-moss-retrieve-ms` | First grounded call: TTFT |
|---|---|---|---|
| 35 min | 2,319 ms | 9.9 ms | 177 ms |
| 10 min | 1,024 ms | 9.9 ms | 159 ms |
| 3 min | 249 ms | 9.9 ms | 171 ms |

- **The retrieval cold start didn't reproduce.** After 35 minutes idle, retrieval took 9.9 ms. The 3.9 s request was real (it's in `logs/inference_05_retrieval_20261126T180708Z.jsonl`), but I can't make it happen again, so I'm reporting it as a one-off rather than a pattern.
- **The first request after a long idle was slow (1.0–2.3 s), but I can't blame Moss for it.** That request also opened a new TCP/TLS connection over a mobile hotspot whose radio had been idle, and I didn't separate the two. A clean test needs a warmed connection, or a server-side timing header for model time.
- Grounded calls were served by a different gateway box (`x-moss-box: gin001`) from ungrounded ones (`g2a0e48`), which fits the "retrieval and inference on the same machine" design.

## What I'd improve first

1. **Add a server-side timing header for model time** (for example `x-moss-model-ttft-ms`, next to `x-moss-retrieve-ms`), so customers can tell Moss latency from their own network. It would have settled my cold-start question in one request.
2. **Put API-level validation in front of the model server.** Errors should name the fields the caller sent (`max_output_tokens`, Responses-shaped `tools`), empty input should be rejected, and header values should be validated.
3. **Return `413` above 4 MB,** as the docs say, instead of dropping the connection.
4. **Fix the rate-limit headers.** Either report the burst limit in `x-ratelimit-limit-requests` or add separate burst headers, and make `Retry-After`, the reset header and the message agree.
5. **Return `404 index_not_found`** for an unknown index name in your own project, and keep `403` for indexes in other projects.

## Notes on method

- Two of my first-day criticisms were wrong, and I've removed them. I thought the `X-Moss-*` headers were undocumented, but they're listed on the OpenAI-compatibility page. I thought vendor models running without my own key contradicted the SDK, but routing prefixed ids (`openai/...`) through Moss's key is documented behaviour.
- The latency numbers are measured from my machine and include about 90 ms of network time. The short slow bursts I saw (1–2 s) also hit the no-model control request at the same moment, so I've treated them as network noise rather than inference latency.
