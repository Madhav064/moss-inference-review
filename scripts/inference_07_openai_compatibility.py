"""OpenAI-compatibility check: the official `openai` Python client pointed at Moss,
exactly as docs.moss.dev/docs/inference/openai-compatibility describes.

Each check prints PASS/FAIL/NOTE and is logged to logs/openai_compat_*.jsonl.
"""
from __future__ import annotations

import json
import time
import traceback

import openai
from openai import OpenAI

from common import BASE_URL, PROJECT_ID, PROJECT_KEY, JsonlLog, ms

log = JsonlLog("inference_07_openai_compatibility")
client = OpenAI(base_url=BASE_URL, api_key=f"{PROJECT_ID}:{PROJECT_KEY}", max_retries=0, timeout=60)
NOCACHE = {"X-Moss-Cache": "off"}
INDEX = {"X-Moss-Indexes": "voice-agent-context", "X-Moss-Cache": "off"}
results = []


def check(name, fn, expect=""):
    t0 = time.perf_counter()
    try:
        verdict, detail = fn()
    except Exception as e:  # noqa: BLE001
        status = getattr(e, "status_code", None)
        body = getattr(e, "body", None)
        verdict, detail = "EXC", f"{type(e).__name__} status={status} body={json.dumps(body)[:300] if body else str(e)[:300]}"
    el = ms(t0)
    results.append({"check": name, "verdict": verdict, "expect": expect, "detail": detail, "ms": el})
    log.write({"check": name, "verdict": verdict, "expect": expect, "detail": detail, "ms": el})
    print(f"[{verdict:<4}] {name:<38} {el:>8}ms  {str(detail)[:230]}")
    time.sleep(0.8)


# 1. models.list
def models_list():
    ms_ = client.models.list()
    ids = [m.id for m in ms_.data]
    return ("PASS" if "moss/fastlane-1" in ids else "FAIL"), f"{len(ids)} models, first={ids[:3]}"


# 2. responses non-stream, grounded through extra_headers
def responses_basic():
    r = client.responses.create(model="moss/fastlane-1", instructions="You are a support agent. One sentence.",
                                input="Which customers asked for refunds?", extra_headers=INDEX, max_output_tokens=80)
    return ("PASS" if r.output_text else "FAIL"), f"id={r.id} model={r.model} usage_in={r.usage.input_tokens} text={r.output_text[:120]!r}"


# 3. responses streaming
def responses_stream():
    t0 = time.perf_counter()
    ttft, types, text = None, {}, []
    with client.responses.stream(model="moss/fastlane-1", input="Count from 1 to 5.", extra_headers=NOCACHE, max_output_tokens=40) as s:
        for ev in s:
            types[ev.type] = types.get(ev.type, 0) + 1
            if ev.type == "response.output_text.delta":
                ttft = ttft or ms(t0)
                text.append(ev.delta)
        final = s.get_final_response()
    return ("PASS" if final.output_text else "FAIL"), f"ttft={ttft}ms events={types} final={final.output_text!r}"


# 4. chat completions non-stream
def chat_basic():
    c = client.chat.completions.create(model="moss/fastlane-1", extra_headers=NOCACHE, max_tokens=40,
                                       messages=[{"role": "system", "content": "Reply in one short sentence."},
                                                 {"role": "user", "content": "What is a vector index?"}])
    return ("PASS" if c.choices and c.choices[0].message.content else "FAIL"), \
        f"choices={len(c.choices)} finish={c.choices[0].finish_reason} usage={c.usage.model_dump() if c.usage else None} text={c.choices[0].message.content[:100]!r}"


# 5. chat completions stream with usage
def chat_stream():
    t0 = time.perf_counter()
    ttft, chunks, last_usage, text = None, 0, None, []
    stream = client.chat.completions.create(model="moss/fastlane-1", stream=True, extra_headers=NOCACHE, max_tokens=40,
                                            stream_options={"include_usage": True},
                                            messages=[{"role": "user", "content": "Count from 1 to 5."}])
    for ch in stream:
        chunks += 1
        if ch.choices and ch.choices[0].delta and ch.choices[0].delta.content:
            ttft = ttft or ms(t0)
            text.append(ch.choices[0].delta.content)
        if ch.usage:
            last_usage = ch.usage.model_dump()
    return ("PASS" if text else "FAIL"), f"ttft={ttft}ms chunks={chunks} usage={last_usage} text={''.join(text)!r}"


# 6. tool calling round trip (Responses)
TOOLS = [{"type": "function", "name": "get_order_status", "description": "Look up an order by id.",
          "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"],
                         "additionalProperties": False}, "strict": True}]


def tool_roundtrip():
    q = [{"role": "user", "content": "Where is order A-1042? Use the tool."}]
    r1 = client.responses.create(model="moss/fastlane-1", input=q, tools=TOOLS, extra_headers=NOCACHE, max_output_tokens=200)
    calls = [o for o in r1.output if o.type == "function_call"]
    if not calls:
        return "FAIL", f"no function_call; output={[o.type for o in r1.output]} text={r1.output_text[:120]!r}"
    call = calls[0]
    args = json.loads(call.arguments)
    follow = q + [o.model_dump(exclude_none=True) for o in r1.output] + [
        {"type": "function_call_output", "call_id": call.call_id, "output": json.dumps({"status": "out for delivery", "eta": "today 6pm"})}]
    r2 = client.responses.create(model="moss/fastlane-1", input=follow, tools=TOOLS, extra_headers=NOCACHE, max_output_tokens=120)
    ok = "6" in r2.output_text or "delivery" in r2.output_text.lower()
    return ("PASS" if ok else "FAIL"), f"call={call.name}({args}) -> final={r2.output_text[:140]!r}"


# 7. tool calling on chat completions
def chat_tools():
    c = client.chat.completions.create(model="moss/fastlane-1", extra_headers=NOCACHE, max_tokens=200,
                                       messages=[{"role": "user", "content": "Where is order A-1042? Use the tool."}],
                                       tools=[{"type": "function", "function": {"name": "get_order_status", "description": "Look up an order",
                                               "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}}])
    tc = c.choices[0].message.tool_calls
    return ("PASS" if tc else "FAIL"), f"finish={c.choices[0].finish_reason} tool_calls={[ (t.function.name, t.function.arguments) for t in (tc or [])]}"


# 8. structured output (Responses text.format json_schema)
SCHEMA = {"type": "object", "properties": {"city": {"type": "string"}, "country": {"type": "string"}},
          "required": ["city", "country"], "additionalProperties": False}


def structured_responses():
    r = client.responses.create(model="moss/fastlane-1", input="The Eiffel Tower is in which city and country?",
                                text={"format": {"type": "json_schema", "name": "place", "schema": SCHEMA, "strict": True}},
                                extra_headers=NOCACHE, max_output_tokens=60)
    d = json.loads(r.output_text)
    return ("PASS" if set(d) == {"city", "country"} else "FAIL"), f"{d}"


def structured_chat():
    c = client.chat.completions.create(model="moss/fastlane-1", extra_headers=NOCACHE, max_tokens=60,
                                       messages=[{"role": "user", "content": "The Colosseum is in which city and country?"}],
                                       response_format={"type": "json_schema", "json_schema": {"name": "place", "schema": SCHEMA, "strict": True}})
    d = json.loads(c.choices[0].message.content)
    return ("PASS" if set(d) == {"city", "country"} else "FAIL"), f"{d}"


# 9. documented differences: previous_response_id refused, store ignored
def prev_response_id():
    try:
        client.responses.create(model="moss/fastlane-1", input="hi", previous_response_id="resp_123", extra_headers=NOCACHE)
        return "FAIL", "accepted (docs say refused)"
    except openai.BadRequestError as e:
        return "PASS", f"400 as documented: {e.body}"


def store_true():
    r = client.responses.create(model="moss/fastlane-1", input="Say ok.", store=True, extra_headers=NOCACHE, max_output_tokens=10)
    try:
        client.responses.retrieve(r.id)
        return "NOTE", "retrieve worked (docs: Moss stores no responses)"
    except openai.APIStatusError as e:
        return "PASS", f"store ignored; retrieve -> {e.status_code} {json.dumps(e.body)[:160]}"


# 10. error mapping into OpenAI exception classes
def bad_model():
    try:
        client.responses.create(model="no-such-model", input="hi")
        return "FAIL", "accepted"
    except openai.BadRequestError as e:
        return "PASS", f"BadRequestError code={(e.body or {}).get('code')} msg={(e.body or {}).get('message','')[:100]}"


def bad_key():
    bad = OpenAI(base_url=BASE_URL, api_key=f"{PROJECT_ID}:wrong", max_retries=0)
    try:
        bad.responses.create(model="moss/fastlane-1", input="hi")
        return "FAIL", "accepted"
    except openai.AuthenticationError as e:
        return "PASS", f"AuthenticationError {e.status_code} {(e.body or {}).get('message')}"


def vendor_own_name_no_key():
    try:
        client.responses.create(model="gpt-6-luna", input="hi", max_output_tokens=16)
        return "FAIL", "accepted"
    except openai.BadRequestError as e:
        return "PASS", f"code={(e.body or {}).get('code')} (docs: missing_provider_key)"


def anthropic_temperature():
    try:
        client.responses.create(model="anthropic/claude-haiku-5.5", input="hi", temperature=0.2, max_output_tokens=16)
        return "FAIL", "accepted (docs: temperature refused on Anthropic via Moss key)"
    except openai.BadRequestError as e:
        return "PASS", f"code={(e.body or {}).get('code')} msg={(e.body or {}).get('message','')[:120]}"


def x_request_id():
    rid = f"madhav-test-{int(time.time())}"
    raw = client.responses.with_raw_response.create(model="moss/fastlane-1", input="Say ok.", max_output_tokens=10,
                                                    extra_headers={**NOCACHE, "X-Request-Id": rid})
    return "NOTE", f"sent X-Request-Id={rid}; reply x-moss-request-id={raw.headers.get('x-moss-request-id')} x-request-id={raw.headers.get('x-request-id')}"


def multi_turn_input():
    r = client.responses.create(model="moss/fastlane-1", extra_headers=NOCACHE, max_output_tokens=30, input=[
        {"role": "user", "content": "My name is Priya."},
        {"role": "assistant", "content": "Nice to meet you, Priya."},
        {"role": "user", "content": "What is my name? One word."}])
    return ("PASS" if "priya" in r.output_text.lower() else "FAIL"), f"{r.output_text!r}"


for name, fn, exp in [
    ("models.list", models_list, "lists moss/fastlane-1"),
    ("responses.create + X-Moss-Indexes", responses_basic, "grounded answer"),
    ("responses.stream", responses_stream, "events + final"),
    ("chat.completions.create", chat_basic, "one choice"),
    ("chat.completions stream + usage", chat_stream, "chunks + final usage"),
    ("tool call round trip (responses)", tool_roundtrip, "function_call then answer"),
    ("tool call (chat)", chat_tools, "tool_calls"),
    ("structured output (responses)", structured_responses, "valid JSON per schema"),
    ("structured output (chat)", structured_chat, "valid JSON per schema"),
    ("multi-turn input list", multi_turn_input, "remembers name"),
    ("previous_response_id refused", prev_response_id, "400 (documented)"),
    ("store=True ignored", store_true, "no stored response"),
    ("bad model -> BadRequestError", bad_model, "400 model_not_found"),
    ("bad key -> AuthenticationError", bad_key, "401"),
    ("vendor own name, no key", vendor_own_name_no_key, "400 missing_provider_key"),
    ("anthropic + temperature", anthropic_temperature, "400 unsupported_parameter"),
    ("X-Request-Id echoed/logged", x_request_id, "docs: Moss logs it"),
]:
    check(name, fn, exp)

out = log.path.with_name(log.path.stem + "_summary.json")
out.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
print(f"\nopenai {openai.__version__} | log: {log.path}")
