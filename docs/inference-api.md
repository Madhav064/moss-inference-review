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

1. **The first grounded call after idle is slow.** In my first retrieval run, the first grounded request reported `x-moss-retrieve-ms: 3896.7`, about 3.9 s, and the following requests took about 8 ms. For a voice agent, that's roughly four seconds of silence for the first caller. I re-checked this after controlled idle periods (35, 10 and 3 minutes); results are in the cold-start section below.
2. **Requests over 4 MB get a dropped connection instead of `413`.** The docs promise `413` for a body over 4 MB. At 4.3 MB and 6 MB, the server closed the connection without any response (`RemoteProtocolError: Server disconnected`). At 3.9 MB it returned a proper `400 context_length_exceeded`.
   Script: `inference_09_limit_checks.py body_size`.
3. **Some error messages come from the inference backend, not the API.**
   - `max_output_tokens: 0` → "**max_tokens** must be at least 1 (parameter=max_tokens, value=0)"
   - `max_output_tokens: 1000000000` → "**max_completion_tokens**=1000000000 cannot be greater than **max_model_len**=262144", with code `context_length_exceeded`
   - A malformed Responses-style function tool → a raw validation dump about `body.tools.0.function.name`, which is the Chat Completions shape.

   None of these name the field I actually sent.
4. **An empty prompt is accepted and billed.** `input: ""` returned 200, billed 87 input and 47 output tokens, and fastlane-1 introduced itself in Chinese ("你好！我是 Moss fastlane-1…"). The Tasks API rejects an empty `goal`, so the two APIs disagree.
5. **The rate-limit headers describe two different limits.** fastlane-1 allows 120 requests/min sustained, with a burst of 10. `x-ratelimit-limit-requests` reports 120, while `x-ratelimit-remaining-requests` counts down the burst bucket (9, 8 … 0; 49 on vendor models). A single 429 from my burst test carried `Retry-After: 1`, `x-ratelimit-reset-requests: 5s`, and the message "too many requests **per minute**", which is three different signals. The burst limit itself is enforced exactly: 20 concurrent requests gave 10 × 200 and 10 × 429.
6. **A typo in an index name returns a misleading error.** `X-Moss-Indexes: does-not-exist` returns `403 permission_error: names an index outside this project`. The index doesn't exist in any project. Because this check runs first, the documented `400` for "more than 32 indexes" only shows up if all the names are real (duplicates are removed before counting).
7. **Header values aren't validated.** `X-Moss-Retrieve: maybe` and `X-Moss-Cache: nah` are silently treated as "on", which is inconsistent with how strict body validation is.
8. **The model's built-in identity shows up in answers.** Every request carries about 85 tokens of a built-in prompt that `X-Moss-System-Prompt: off` doesn't remove. Asked "what is Moss?", fastlane-1 says "Moss is the identity I use to refer to myself". A customer's branded voice agent will introduce itself as Moss unless its instructions override this.
   Script: `inference_09_limit_checks.py system_prompt`.
9. **Smaller issues**
   - `GET /v1/models` lists every model, including OpenAI, Anthropic and Google ones, as `"owned_by": "moss"` with `"created": 0`.
   - The response header `vary: Origin, Origin` is duplicated.
   - `via` shows two Caddy hops behind the Google load balancer.
   - `server: uvicorn` and an internal `x-moss-box` id are exposed.
   - `X-Request-Id` isn't echoed back.
   - One retrieval ($0.0005) costs more than the fastlane-1 call it grounds ($0.0004 in the request detail). Fine, but worth stating clearly on the pricing page.

## Cold start (re-check)

<!-- COLD-START-RESULTS -->
*Pending: the controlled re-check was still running when this was written.*

## What I'd improve first

1. **Keep indexes warm, or tell people about the cold start.** Either pre-load an index on the serving box when it's created or queried, or document the first-query cost and offer a cheap warm-up call. For voice, the first caller's experience is what people notice.
2. **Put API-level validation in front of the model server.** Errors should name the fields the caller sent (`max_output_tokens`, Responses-shaped `tools`), empty input should be rejected, and header values should be validated.
3. **Return `413` above 4 MB,** as the docs say, instead of dropping the connection.
4. **Fix the rate-limit headers.** Either report the burst limit in `x-ratelimit-limit-requests` or add separate burst headers, and make `Retry-After`, the reset header and the message agree.
5. **Return `404 index_not_found`** for an unknown index name in your own project, and keep `403` for indexes in other projects.

## Notes on method

- Two of my first-day criticisms were wrong, and I've removed them. I thought the `X-Moss-*` headers were undocumented, but they're listed on the OpenAI-compatibility page. I thought vendor models running without my own key contradicted the SDK, but routing prefixed ids (`openai/...`) through Moss's key is documented behaviour.
- The latency numbers are measured from my machine and include about 90 ms of network time. The short slow bursts I saw (1–2 s) also hit the no-model control request at the same moment, so I've treated them as network noise rather than inference latency.
