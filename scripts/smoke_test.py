"""End-to-end runtime smoke test for the Enterprise Knowledge Hub.

This verifies the *live* local stack that unit/integration tests deliberately
mock: SQL Server, Qdrant, the Ollama text and vision models, and the BGE-M3
embedding model (which pulls in torch/FlagEmbedding). It is the one-command
way to confirm items that cannot be validated in a mocked CI environment.

Prerequisites (all local, no cloud):
    * SQL Server reachable with the ``EnterpriseKnowledgeHub`` database created
      and migrations applied (``alembic upgrade head``).
    * Qdrant running on the configured host/port.
    * Ollama running with both models pulled:
          ollama pull qwen2.5
          ollama pull qwen2.5vl
    * Heavy Python deps installed (torch, FlagEmbedding) so the embedding
      model can load. The BGE-M3 weights download on first run.

Usage (from the repository root):
    $env:PYTHONPATH="backend"
    .\backend\.venv\Scripts\python.exe -m scripts.smoke_test

Exit code is 0 only when every check passes; otherwise 1. Each check is
independent: a failure is reported and the remaining checks still run so you
get a full picture of what is and is not healthy.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

# Allow running as a script with the backend package importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.core.logger import configure_logging  # noqa: E402

# A 64×64 solid-colour PNG, base64-encoded (no data-URI prefix).
# The 1×1 transparent PNG used previously was rejected by qwen2.5vl with
# "Failed to load image or audio file" because the vision encoder requires a
# minimum resolution (patch size 14px); 64×64 satisfies that requirement.
_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAeklEQVR4nO3PUQkAIBTA"
    "wJfOYGYyoCH8OITBAtxm7fN1wwUNaEEDWtCAFjSgBQ1oQQNa0IAWNKAFDWhBA1rQgBY0"
    "oAUNaEEDWtCAFjSgBQ1oQQNa0IAWNKAFDWhBA1rQgBY0oAUNaEEDWtCAFjSgBQ1oQQNa"
    "0IAWPHYB5E7BWgv4ozIAAAAASUVORK5CYII="
)


def _run_check(name: str, check: Callable[[], str]) -> bool:
    """Run a single check, printing a PASS/FAIL line. Returns success."""
    try:
        detail = check()
    except Exception as exc:  # noqa: BLE001 - smoke test reports all failures
        print(f"[FAIL] {name}: {exc}")
        return False
    print(f"[PASS] {name}: {detail}")
    return True


def _check_sql() -> str:
    from app.data.sql.connection import check_connectivity

    if not check_connectivity():
        raise RuntimeError("SQL Server did not respond to SELECT 1")
    return "SQL Server reachable"


def _check_qdrant() -> str:
    from app.data.vector.qdrant_client import check_connectivity, get_qdrant

    check_connectivity()
    settings = get_settings()
    names = {c.name for c in get_qdrant().get_collections().collections}
    if settings.qdrant_collection not in names:
        return (
            f"Qdrant reachable; collection {settings.qdrant_collection!r} not yet "
            "created (run ingestion to create it)"
        )
    return f"Qdrant reachable; collection {settings.qdrant_collection!r} present"


def _check_ollama_text() -> str:
    from app.services.generation.ollama_client import OllamaClient

    settings = get_settings()
    client = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        timeout_seconds=settings.ollama_timeout_seconds,
    )
    if not client.health_check():
        raise RuntimeError(f"Ollama not reachable at {settings.ollama_base_url}")
    answer = client.complete("Reply with the single word: ready")
    return f"model {settings.ollama_model!r} responded ({len(answer)} chars)"


def _check_ollama_vision() -> str:
    from app.services.generation.ollama_client import OllamaClient

    settings = get_settings()
    client = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_vision_model,
        timeout_seconds=settings.ollama_timeout_seconds,
    )
    if not client.health_check():
        raise RuntimeError(f"Ollama not reachable at {settings.ollama_base_url}")
    answer = client.complete_multimodal(
        "Describe this image in one short sentence.", [_TINY_PNG_B64]
    )
    return f"vision model {settings.ollama_vision_model!r} responded ({len(answer)} chars)"


def _check_embeddings() -> str:
    from app.dependencies import get_embedding_service

    settings = get_settings()
    service = get_embedding_service()
    vector = service.embed_one("enterprise knowledge hub smoke test")
    if len(vector) != settings.embedding_dim:
        raise RuntimeError(f"expected dim {settings.embedding_dim}, got {len(vector)}")
    return f"BGE-M3 produced a {len(vector)}-dim vector"


def main() -> int:
    """Run all live checks and return a process exit code."""
    configure_logging()
    print("Enterprise Knowledge Hub - live stack smoke test")
    print("=" * 52)

    checks: list[tuple[str, Callable[[], str]]] = [
        ("SQL Server", _check_sql),
        ("Qdrant", _check_qdrant),
        ("Ollama text model", _check_ollama_text),
        ("Ollama vision model", _check_ollama_vision),
        ("BGE-M3 embeddings", _check_embeddings),
    ]

    results = [_run_check(name, check) for name, check in checks]

    print("=" * 52)
    passed = sum(results)
    total = len(results)
    print(f"{passed}/{total} checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
