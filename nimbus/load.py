import argparse
import asyncio
import json
import statistics
import time
import uuid

import httpx

from .evaluate import chat
from .settings import ROOT, get_settings

QUERIES = [
    "Какой у меня фактический тариф?",
    "Какой лимит размера файла действует для моего тарифа?",
    "Есть ли сейчас сбой загрузки?",
    "Что делать, если файл не загружается?",
]


def request_failed(result: dict) -> bool:
    """SSE HTTP 200 can still contain a failed application-level finish event."""
    states = [
        event["data"].get("state")
        for event in result.get("events", [])
        if event.get("event") == "finish"
    ]
    return not states or states[-1] != "completed"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, choices=[1, 4], default=1)
    parser.add_argument("--requests", type=int, default=10)
    args = parser.parse_args()
    settings = get_settings()
    semaphore = asyncio.Semaphore(args.concurrency)
    async with httpx.AsyncClient(
        base_url="http://localhost:8000",
        headers={"Authorization": f"Bearer {settings.demo_token}"},
        timeout=120,
    ) as client:
        for number in range(2):
            await chat(client, f"warmup-{number}", "Привет")

        async def one(number: int) -> dict:
            async with semaphore:
                try:
                    result = await chat(
                        client, f"load-{uuid.uuid4().hex}", QUERIES[number % len(QUERIES)]
                    )
                    return {**result, "error": request_failed(result)}
                except Exception as exc:
                    return {"error": True, "message": str(exc), "ttft": None, "duration": None}

        started = time.perf_counter()
        results = await asyncio.gather(*(one(number) for number in range(args.requests)))
        elapsed = time.perf_counter() - started
    failures = sum(bool(row["error"]) for row in results)
    ttft = [row["ttft"] for row in results if row["ttft"] is not None]
    durations = [row["duration"] for row in results if row["duration"] is not None]
    summary = {
        "config": settings.config["version"],
        "concurrency": args.concurrency,
        "requests": args.requests,
        "elapsed": elapsed,
        "error_rate": failures / args.requests,
        "ttft_median": statistics.median(ttft) if ttft else None,
        "duration_median": statistics.median(durations) if durations else None,
        "ttft_samples": len(ttft),
        "duration_samples": len(durations),
    }
    destination = (
        ROOT
        / "results"
        / f"load-{settings.config['version']}-c{args.concurrency}-{int(time.time())}.json"
    )
    destination.write_text(
        json.dumps({"summary": summary, "requests": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(destination)


if __name__ == "__main__":
    asyncio.run(main())