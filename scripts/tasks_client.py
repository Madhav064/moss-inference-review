"""Thin raw-HTTP client for the Moss Tasks API, so tests hit the gateway directly
(the SDK validates some arguments client-side, which would hide gateway behaviour).

Endpoints (from the moss SDK 1.26.0 source):
  POST /tasks                    create (Idempotency-Key header)
  GET  /tasks/{id}               retrieve
  POST /tasks/{id}/cancel        cancel
  GET  /tasks/{id}/trace         agent step record (once trace_available)
  GET  /tasks/{id}/files         screenshots / output files (once finished)
"""
from __future__ import annotations

import time
import uuid
from typing import Any

import httpx

from common import AUTH_HEADER, BASE_URL, JsonlLog, ms

TERMINAL = {"completed", "failed", "cancelled"}


class Tasks:
    def __init__(self, log: JsonlLog, timeout: float = 60):
        self.log = log
        self.c = httpx.Client(headers=AUTH_HEADER, timeout=timeout)

    def _req(self, test: str, method: str, path: str, *, body: Any = None, headers: dict | None = None,
             raw_body: bytes | None = None, auth: bool = True) -> tuple[int, Any, dict, float]:
        h = dict(headers or {})
        if not auth:
            h["Authorization"] = ""
        t0 = time.perf_counter()
        try:
            if raw_body is not None:
                r = self.c.request(method, BASE_URL + path, content=raw_body,
                                   headers={"Content-Type": "application/json", **h})
            else:
                r = self.c.request(method, BASE_URL + path, json=body, headers=h)
        except httpx.HTTPError as e:
            el = ms(t0)
            self.log.write({"test": test, "method": method, "path": path, "request": body,
                            "error": f"{type(e).__name__}: {e}", "elapsed_ms": el})
            return 0, {"_exception": str(e)}, {}, el
        el = ms(t0)
        try:
            data = r.json()
        except ValueError:
            data = {"_raw": r.text[:3000]}
        self.log.write({"test": test, "method": method, "path": path,
                        "request": body if raw_body is None else raw_body[:2000].decode(errors="replace"),
                        "request_headers": {k: v for k, v in h.items() if k.lower() != "authorization"},
                        "status": r.status_code, "elapsed_ms": el, "response": data,
                        "response_headers": {k: v for k, v in r.headers.items()
                                             if k.lower().startswith(("x-moss", "x-ratelimit", "retry-after", "idempotent"))}})
        return r.status_code, data, dict(r.headers), el

    def create(self, test: str, body: dict, *, idem: str | None = None, **kw):
        return self._req(test, "POST", "/tasks", body=body,
                         headers={"Idempotency-Key": idem or str(uuid.uuid4()), **kw.pop("headers", {})}, **kw)

    def get(self, test: str, tid: str, **kw):
        return self._req(test, "GET", f"/tasks/{tid}", **kw)

    def cancel(self, test: str, tid: str, **kw):
        return self._req(test, "POST", f"/tasks/{tid}/cancel", **kw)

    def trace(self, test: str, tid: str):
        return self._req(test, "GET", f"/tasks/{tid}/trace")

    def files(self, test: str, tid: str):
        return self._req(test, "GET", f"/tasks/{tid}/files")

    def wait(self, test: str, tid: str, *, poll: float = 3, max_wait: float = 600, quiet: bool = False) -> tuple[dict, list]:
        """Poll until terminal. Returns (final task, list of (elapsed_s, status) transitions)."""
        t0 = time.perf_counter()
        seen: list[tuple[float, str]] = []
        last = None
        data: dict = {}
        while time.perf_counter() - t0 < max_wait:
            st, data, _, _ = self._req(test + ":poll", "GET", f"/tasks/{tid}")
            s = data.get("status") if isinstance(data, dict) else None
            if s != last:
                seen.append((round(time.perf_counter() - t0, 1), str(s)))
                if not quiet:
                    print(f"    [{seen[-1][0]:>6}s] {tid} -> {s}" + (" (cancel_requested)" if data.get("cancel_requested") else ""))
                last = s
            if s in TERMINAL or st >= 400:
                break
            time.sleep(poll)
        return data, seen


def brief(task: dict) -> dict:
    """The fields worth printing from a task object."""
    if not isinstance(task, dict):
        return {"_": task}
    keep = ("id", "status", "model", "effort", "limits", "result", "verification", "usage", "error",
            "cancel_requested", "trace_available", "created_at", "started_at", "finished_at")
    return {k: task.get(k) for k in keep if k in task}
