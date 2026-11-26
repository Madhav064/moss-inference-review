# Portal

I signed up through `portal.usemoss.dev/inference` and went through every page in the dashboard: onboarding, Home, Configure, Playground, Models, Indexes, Tasks, Logs & Traces, Analytics, API keys, Usage and project Settings. I also read the inference section of `docs.moss.dev`. These notes are from 26–27 Nov 2026.

## What works well

- **Playground.** This is the best page in the portal. Each reply shows retrieval time, time to first token, total time, token counts and the request ID (for example: retrieval 11 ms, first token 199 ms, total 1,284 ms). "Get code" turns the current model and index selection into Python, TypeScript or cURL, and the cURL version includes the `X-Moss-Indexes` header. That makes it easy to move from experimenting to real code.
- **Logs & Traces.** Every request shows model, time to first token, total time, tokens and the number of retrievals. The task agent's internal model calls show up too, which helps explain task costs. Each row expands to show the route ("primary lane", "Moss GPUs"), the charge and the retrieval fee.
- **Usage and Analytics.** Usage breaks spend down per model (input, cached and output tokens). Analytics adds first-token p50, throughput (about 203 tokens/s for my traffic) and a per-model table.
- **Tasks page.** Status updates live, tasks get readable auto-generated titles ("Wikipedia Atlantis population lookup"), and the start host is shown under each one.
- **In-browser index search.** The index detail page runs search locally with the Moss SDK and the `moss-minilm` model. It's a good way to show off the on-device side of the product.
- **Docs.** The inference docs are thorough: a full error table with what to do for each code, a limits table, per-language SDK pages, and an `llms.txt` index.

## What didn't work for me

1. **Onboarding shows the wrong product.** I came in through the Inference link (`?next=/inference`), but onboarding asked where my data lives and ended with a `MossClient.query` search snippet. The dashboard then opened on an inference quickstart (`MossInference.responses.create`). Someone evaluating Inference sees two different products in the first two minutes.
2. **Failed requests are not in the logs.** I triggered 27 `429`s and several `400`s on 26 Nov. None of them appear in Logs & Traces, and looking up a 429's `request_id` returns "No request with that ID in the last 30 days". The API docs specifically say to send that ID when reporting a problem. Because of this, the header shows "Errors 0%" and Analytics shows "Success rate 100%" for a project that had dozens of failures.
3. **The Playground has retrieval off by default.** It opens on "No indexes" even when the project already has an index. It also doesn't show which documents were retrieved, and replies are shown as raw markdown (literal `**Wrong size**`).
4. **The sample index can't show off grounding.** `voice-agent-context` contains customer utterances ("Can you process a refund back to my original payment method?"), not knowledge such as a refund policy. Grounded answers can only say "there are refund requests on file, but I don't have your policy", which undersells the main feature.
5. **The index page is heavy.** To search an 83 KB index, the page first downloads a 91 MB embedding model. That's slow on a mobile connection. After searching from both the page and the Playground, "Queries, 24h" stayed at 0 and "Search p50" stayed at "—". Clicking the index name in the list also didn't navigate for me; the direct URL worked.
6. **Prices disagree between the portal and the docs.** For the open models, the Models page and `docs/inference/models` (dated 2026-11-05) show different numbers:

   | Model | Portal (in / cached / out per 1M) | Docs |
   |---|---|---|
   | Kimi K3 | $0.2304 / $0.2184 / $19.20 | $0.29 / $0.25 / $12.96 |
   | DeepSeek V4.1 Flash | $0.168 / $0.005 / $0.504 | $0.054 / $0.0072 / $0.60 |
   | DeepSeek V4.1 Flash 1017 | $0.036 / $0.0012 / $0.24 | $0.18 / $0.0036 / $0.72 |
   | MiniMax M3.1 Flash | $0.18 / $0.018 / $0.72 | $0.09 / $0.009 / $0.36 |

7. **Smaller issues**
   - The Models table renders empty for 2–3 seconds with no loading state.
   - The Models page doesn't mark which models are reasoning models. With a small `max_output_tokens` they return no text but still bill, which confused me at first.
   - The Home checklist marks "Choose a model" as not done even after I'd called all 19 models through the API, so it only notices portal actions.
   - API keys default to "Unnamed key" and show no last-used date, expiry or scopes. The page mentions a `moss login` CLI that onboarding never introduces.
   - The "Delete project" warning only talks about losing search, which is out of date now that projects also hold inference and tasks.
   - Setup snippets use `export VAR=...`, which doesn't work in Windows PowerShell. The cURL quickstart needs `jq` installed just to build the request body.
   - Tab titles mix "Inference Portal", "Moss Inference" and bare page names, and the product switcher says "Moss Developer Portal".
   - `docs.usemoss.dev`, the domain behind the support email in the PyPI package, serves a certificate that expired on 2026-04-03.

## What I'd improve first

1. **Log every request, including refused ones,** so a `request_id` from an error body can always be looked up. Errors and success rate would then be correct too.
2. **Make onboarding follow the entry point.** Coming in through `/inference` should go straight to "send your first request", then "add an index", and skip the "where does your data live" flow.
3. **Turn the Playground into the retrieval demo:** select the project's index by default, show the retrieved chunks with their scores next to the answer, and render markdown.
4. **Replace the sample index with a small knowledge base** (policies, FAQs) so the first grounded answer actually answers the question.
5. **Generate the price tables from one source,** so the portal, the docs and billing can't drift apart.
