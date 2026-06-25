"""Local latency benchmark for the Ollama text and vision models.

This isolates the *generation* stage that dominates chat response time. It
calls the local Ollama runtime directly (the same :class:`OllamaClient` the API
uses) so you can measure model latency without the retrieval pipeline or the
Streamlit UI in the way. Everything is local; no content leaves the host.

It reports warm-up time (first call, which may include model load) separately
from steady-state latency, and prints p50/p95 so you can compare against the
performance targets and A/B different ``num_predict`` / model settings.

Usage (from the repository root)::

    $env:PYTHONPATH = "backend"
    python -m scripts.benchmark_ollama
    python -m scripts.benchmark_ollama --runs 10 --num-predict 512
    python -m scripts.benchmark_ollama --vision

Exit code is 0 when every requested benchmark completed, 1 if the runtime was
unreachable or a generation call failed.
"""

from __future__ import annotations

import argparse
import base64
import io
import logging
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.core.logger import configure_logging  # noqa: E402
from app.services.generation.ollama_client import OllamaClient  # noqa: E402


def _vision_image_b64() -> str:
    """Return a base64 PNG that the vision model can actually decode.

    A degenerate 1x1 image is rejected by some vision models with HTTP 400, so
    we render a small but valid image with simple shapes. Falls back to a tiny
    embedded PNG only if Pillow is unavailable.
    """
    try:
        from PIL import Image, ImageDraw
    except ImportError:  # pragma: no cover - Pillow is expected locally
        return (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
            "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        )
    image = Image.new("RGB", (96, 96), color=(245, 245, 245))
    draw = ImageDraw.Draw(image)
    draw.rectangle((16, 16, 80, 80), outline=(0, 0, 0), width=3)
    draw.line((16, 16, 80, 80), fill=(200, 0, 0), width=3)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


# Representative prompts of increasing size. The long prompt approximates a
# full retrieved-context window so generation cost reflects real chat turns.
_SHORT_PROMPT = "Reply with one short sentence confirming you are ready."
_MEDIUM_PROMPT = (
    "Summarize, in two or three sentences, what a knowledge base assistant does "
    "when it answers a question using retrieved internal documents."
)
_LONG_PROMPT = (
    "Using only the context below, write a concise grounded answer.\n\nContext:\n"
    + ("The support runbook describes how to restart the indexing service. " * 80)
    + "\n\nQuestion: What are the steps to restart the indexing service?"
)


def _percentiles(samples: list[float]) -> tuple[float, float]:
    """Return (p50, p95) in seconds for a non-empty list of latencies."""
    ordered = sorted(samples)
    p50 = statistics.median(ordered)
    # Nearest-rank p95; for tiny samples this collapses to the max.
    rank = max(0, min(len(ordered) - 1, int(round(0.95 * len(ordered))) - 1))
    return p50, ordered[rank]


def _time_call(call: Callable[[], str]) -> tuple[float, int]:
    """Run one generation call, returning (elapsed_seconds, response_chars)."""
    start = time.perf_counter()
    answer = call()
    return time.perf_counter() - start, len(answer)


def _benchmark(label: str, call: Callable[[], str], runs: int) -> bool:
    """Run a warm-up + ``runs`` timed calls, printing a latency summary."""
    print(f"\n[{label}]")
    try:
        warm_elapsed, warm_chars = _time_call(call)
    except Exception as exc:  # noqa: BLE001 - benchmark reports all failures
        print(f"  FAILED on warm-up: {exc}")
        return False
    print(f"  warm-up (may include model load): {warm_elapsed:6.2f}s ({warm_chars} chars)")

    latencies: list[float] = []
    for i in range(runs):
        try:
            elapsed, chars = _time_call(call)
        except Exception as exc:  # noqa: BLE001 - benchmark reports all failures
            print(f"  run {i + 1}/{runs} FAILED: {exc}")
            return False
        latencies.append(elapsed)
        print(f"  run {i + 1}/{runs}: {elapsed:6.2f}s ({chars} chars)")

    p50, p95 = _percentiles(latencies)
    print(
        f"  steady-state: p50 {p50:6.2f}s | p95 {p95:6.2f}s | "
        f"min {min(latencies):.2f}s | max {max(latencies):.2f}s"
    )
    return True


def main() -> int:
    """Run the requested Ollama latency benchmarks; return a process exit code."""
    parser = argparse.ArgumentParser(description="Benchmark local Ollama latency.")
    parser.add_argument(
        "--runs", type=int, default=5, help="Timed runs per scenario (default: 5)."
    )
    parser.add_argument(
        "--num-predict",
        type=int,
        default=None,
        help="Override max output tokens for this run (default: settings value).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override the chat model name (default: settings value).",
    )
    parser.add_argument(
        "--vision",
        action="store_true",
        help="Also benchmark the vision model with a tiny image.",
    )
    args = parser.parse_args()

    configure_logging()
    settings = get_settings()

    # Quiet the per-request httpx INFO lines so the latency summary stays
    # readable; we only care about timing here, not each HTTP round-trip.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    num_predict = (
        args.num_predict if args.num_predict is not None else settings.llm_num_predict
    )
    chat_model = args.model or settings.ollama_model

    print("Enterprise Knowledge Hub - Ollama latency benchmark")
    print("=" * 52)
    print(f"  base_url     : {settings.ollama_base_url}")
    print(f"  chat model   : {chat_model}")
    print(f"  vision model : {settings.ollama_vision_model}")
    print(f"  num_predict  : {num_predict}")
    print(f"  temperature  : {settings.llm_temperature}")
    print(f"  runs/scenario: {args.runs}")

    client = OllamaClient(
        base_url=settings.ollama_base_url,
        model=chat_model,
        timeout_seconds=settings.ollama_timeout_seconds,
        max_retry_attempts=settings.max_retry_attempts,
        retry_base_delay=settings.retry_base_delay_seconds,
        temperature=settings.llm_temperature,
        top_p=settings.llm_top_p,
        top_k=settings.llm_top_k,
        num_predict=num_predict,
        repeat_penalty=settings.llm_repeat_penalty,
        seed=settings.llm_seed,
        keep_alive=settings.ollama_keep_alive,
    )

    if not client.health_check():
        print(f"\n[FAIL] Ollama not reachable at {settings.ollama_base_url}")
        return 1

    ok = True
    ok &= _benchmark("text: short", lambda: client.complete(_SHORT_PROMPT), args.runs)
    ok &= _benchmark("text: medium", lambda: client.complete(_MEDIUM_PROMPT), args.runs)
    ok &= _benchmark(
        "text: long (full context)", lambda: client.complete(_LONG_PROMPT), args.runs
    )

    if args.vision:
        vision_client = OllamaClient(
            base_url=settings.ollama_base_url,
            model=settings.ollama_vision_model,
            timeout_seconds=settings.ollama_timeout_seconds,
            max_retry_attempts=settings.max_retry_attempts,
            retry_base_delay=settings.retry_base_delay_seconds,
            temperature=settings.llm_temperature,
            top_p=settings.llm_top_p,
            top_k=settings.llm_top_k,
            num_predict=num_predict,
            repeat_penalty=settings.llm_repeat_penalty,
            seed=settings.llm_seed,
            keep_alive=settings.ollama_keep_alive,
        )
        ok &= _benchmark(
            "vision: small image",
            lambda: vision_client.complete_multimodal(
                "Describe this image in one short sentence.", [_vision_image_b64()]
            ),
            args.runs,
        )

    print("\n" + "=" * 52)
    print("Benchmark complete." if ok else "Benchmark finished with failures.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
