"""First contact through the official Python SDK (moss.MossInference), mirroring the portal quickstart."""
from __future__ import annotations

import asyncio
import time

from moss import MossInference

from common import PROJECT_ID, PROJECT_KEY, JsonlLog, ms

log = JsonlLog("inference_02_sdk_smoke_test")


async def main() -> None:
    async with MossInference(PROJECT_ID, PROJECT_KEY) as client:
        # 1) exactly the portal quickstart call
        t0 = time.perf_counter()
        r = await client.responses.create(input="What can you help me with?")
        rec = {"kind": "quickstart", "total_ms": ms(t0), "model": getattr(r, "model", None),
               "request_id": getattr(r, "request_id", None), "text": r.output_text,
               "usage": getattr(r, "usage", None)}
        log.write(rec)
        print(f"[quickstart] {rec['total_ms']}ms model={rec['model']} id={rec['request_id']}")
        print(f"   {rec['text']!r}")
        print(f"   usage={rec['usage']}")

        # 2) streaming, cache off
        t0 = time.perf_counter()
        ttft = None
        parts = []
        stream = await client.responses.create(input="Name three uses of a vector index.", stream=True, cache=False)
        async for ev in stream:
            if getattr(ev, "type", "") == "response.output_text.delta":
                if ttft is None:
                    ttft = ms(t0)
                parts.append(getattr(ev, "delta", ""))
        rec = {"kind": "sdk_stream_nocache", "ttft_ms": ttft, "total_ms": ms(t0), "text": "".join(parts)}
        log.write(rec)
        print(f"[sdk stream cache=off] TTFT={ttft}ms total={rec['total_ms']}ms")
        print(f"   {rec['text'][:300]!r}")
    print(f"\nlog: {log.path}")


if __name__ == "__main__":
    asyncio.run(main())
