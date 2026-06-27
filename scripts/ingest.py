r"""Offline ingestion agent for the Enterprise Knowledge Hub.

Runs out-of-band (for example, once a month) and is fully independent of the
chat API. It reads a user-editable YAML manifest of folders and URLs and
reconciles them into the knowledge base (SQL Server system of record + Qdrant
vector projection):

* New files are ingested.
* Changed files replace their previous version (old chunks/vectors are removed
  before re-ingest, so the vector store never accumulates stale duplicates).
* Unchanged files are skipped.
* Files removed from a configured folder are pruned (unless ``--no-prune``).
* URLs are registered as crawl sources and crawled.

Change detection and replace-on-change are handled by the ingestion
orchestrator, keyed on each source's stable locator. The SQL database (source
locator + content hash + indexed state) is the manifest, so no separate state
file is needed.

Usage (from the repository root):
    $env:PYTHONPATH="backend"
    .\backend\.venv\Scripts\python.exe -m scripts.ingest [--config PATH]
        [--no-prune] [--dry-run]
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

# Allow running as a script from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402

from app.config import Settings, get_settings  # noqa: E402
from app.core.logger import configure_logging, get_logger  # noqa: E402
from app.data.sql.connection import init_engine, session_scope  # noqa: E402
from app.data.vector.qdrant_client import get_qdrant, init_qdrant  # noqa: E402
from app.data.vector.vector_store import VectorStore  # noqa: E402
from app.dependencies import get_embedding_service  # noqa: E402
from app.domain import Classification, DocumentStatus, SourceType  # noqa: E402
from app.jobs._helpers import acl_for_classification  # noqa: E402
from app.jobs.crawl_jobs import run_crawl_for_source  # noqa: E402
from app.repositories.audit_repository import AuditRepository  # noqa: E402
from app.repositories.chunk_repository import ChunkRepository  # noqa: E402
from app.repositories.document_repository import DocumentRepository  # noqa: E402
from app.repositories.processing_job_repository import (
    ProcessingJobRepository,
)  # noqa: E402
from app.repositories.role_repository import RoleRepository  # noqa: E402
from app.repositories.website_source_repository import (
    WebsiteSourceRepository,
)  # noqa: E402
from app.services.ingestion.chunking import SemanticChunker  # noqa: E402
from app.services.ingestion.document_parser import ParserDispatcher  # noqa: E402
from app.services.ingestion.file_monitor import SUPPORTED_EXTENSIONS  # noqa: E402
from app.services.ingestion.ingestion_orchestrator import (
    IngestionOrchestrator,
)  # noqa: E402
from app.services.ingestion.source_cleanup import SourceCleanupService  # noqa: E402
from app.services.security.audit_service import AuditService  # noqa: E402

logger = get_logger(__name__)

_DEFAULT_CONFIG = "knowledge_sources.yaml"


# --------------------------------------------------------------------------- #
# Configuration model
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FolderConfig:
    """A configured folder source and its optional classification override."""

    path: str
    classification: Classification | None = None


@dataclass(frozen=True)
class UrlConfig:
    """A configured URL source, its crawl depth, and its link scope."""

    url: str
    depth: int = 1
    scope: str = "domain"


@dataclass(frozen=True)
class IngestConfig:
    """The parsed ingestion manifest."""

    default_classification: Classification
    folders: list[FolderConfig]
    urls: list[UrlConfig]


@dataclass
class Counts:
    """Running tally of ingestion outcomes for the final summary."""

    new: int = 0
    replaced: int = 0
    skipped: int = 0
    pruned: int = 0
    failed: int = 0
    urls: int = 0


def _load_config(path: Path, settings: Settings) -> IngestConfig:
    """Parse and validate the YAML manifest at ``path``."""
    if not path.exists():
        raise SystemExit(f"Config file not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise SystemExit("Config root must be a mapping.")

    default_value = (
        raw.get("default_classification") or settings.default_document_classification
    )
    try:
        default_classification = Classification(default_value)
    except ValueError as exc:
        raise SystemExit(f"Invalid default_classification: {default_value!r}") from exc

    folders: list[FolderConfig] = []
    for entry in raw.get("folders") or []:
        if not isinstance(entry, dict) or not entry.get("path"):
            raise SystemExit(f"Each folder entry needs a 'path': {entry!r}")
        override = entry.get("classification")
        classification = None
        if override is not None:
            try:
                classification = Classification(override)
            except ValueError as exc:
                raise SystemExit(
                    f"Invalid folder classification: {override!r}"
                ) from exc
        folders.append(
            FolderConfig(path=str(entry["path"]), classification=classification)
        )

    urls: list[UrlConfig] = []
    for entry in raw.get("urls") or []:
        if not isinstance(entry, dict) or not entry.get("url"):
            raise SystemExit(f"Each url entry needs a 'url': {entry!r}")
        depth = int(entry.get("depth") or 1)
        scope = str(entry.get("scope") or "domain").lower()
        if scope not in ("domain", "document"):
            raise SystemExit(
                f"Invalid url scope {scope!r} for {entry['url']!r}; "
                "use 'domain' or 'document'."
            )
        urls.append(UrlConfig(url=str(entry["url"]), depth=depth, scope=scope))

    return IngestConfig(
        default_classification=default_classification,
        folders=folders,
        urls=urls,
    )


# --------------------------------------------------------------------------- #
# Orchestrator assembly
# --------------------------------------------------------------------------- #
def _build_orchestrator(
    session: object,
    *,
    settings: Settings,
    vector_store: VectorStore,
    embedder: object,
) -> IngestionOrchestrator:
    """Assemble an ingestion orchestrator bound to ``session``."""
    return IngestionOrchestrator(
        parser=ParserDispatcher(),
        chunker=SemanticChunker(max_tokens_per_chunk=settings.max_tokens_per_chunk),
        embedder=embedder,
        document_repository=DocumentRepository(session),
        chunk_repository=ChunkRepository(session),
        job_repository=ProcessingJobRepository(session),
        vector_store=vector_store,
        audit_service=AuditService(audit_repository=AuditRepository(session)),
    )


def _iter_supported_files(root: Path) -> Iterator[Path]:
    """Yield resolved paths of supported files under ``root`` (recursive)."""
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            candidate = Path(dirpath) / name
            if candidate.suffix.lower() in SUPPORTED_EXTENSIONS:
                yield candidate.resolve()


def _within(locator: str, root: Path) -> bool:
    """Return True when ``locator`` is the folder root or lives beneath it."""
    loc = os.path.normcase(os.path.abspath(locator))
    base = os.path.normcase(os.path.abspath(str(root)))
    return loc == base or loc.startswith(base + os.sep)


# --------------------------------------------------------------------------- #
# Folder ingestion + pruning
# --------------------------------------------------------------------------- #
def _ingest_folder(
    folder: FolderConfig,
    default_classification: Classification,
    *,
    settings: Settings,
    vector_store: VectorStore | None,
    embedder: object | None,
    dry_run: bool,
    counts: Counts,
) -> set[str]:
    """Ingest all supported files in a folder; return the locators seen."""
    root = Path(folder.path).resolve()
    classification = folder.classification or default_classification
    seen: set[str] = set()
    if not root.exists():
        logger.warning("ingest_folder_missing", path=str(root))
        return seen

    for file_path in _iter_supported_files(root):
        locator = str(file_path)
        seen.add(os.path.normcase(locator))
        try:
            with session_scope() as session:
                existing = DocumentRepository(session).get_by_source_locator(locator)
                file_hash = IngestionOrchestrator._hash_file(file_path)
                if (
                    existing is not None
                    and existing.status is DocumentStatus.INDEXED
                    and existing.content_hash == file_hash
                ):
                    counts.skipped += 1
                    continue

                outcome = "replaced" if existing is not None else "new"
                if not dry_run:
                    role_repo = RoleRepository(session)
                    acl_role_names, acl_role_ids = acl_for_classification(
                        classification, role_repo
                    )
                    orchestrator = _build_orchestrator(
                        session,
                        settings=settings,
                        vector_store=vector_store,
                        embedder=embedder,
                    )
                    orchestrator.ingest_file(
                        file_path,
                        title=file_path.stem,
                        classification=classification,
                        acl_role_names=acl_role_names,
                        acl_role_ids=acl_role_ids,
                        source_type=SourceType.FILE,
                        user_id=None,
                    )
                if outcome == "new":
                    counts.new += 1
                else:
                    counts.replaced += 1
                logger.info(
                    "ingest_file_planned",
                    path=locator,
                    outcome=outcome,
                    dry_run=dry_run,
                )
        except Exception as exc:  # noqa: BLE001 - isolate per-file failures
            counts.failed += 1
            logger.warning("ingest_file_failed", path=locator, error=str(exc))
    return seen


def _prune_folder(
    folder: FolderConfig,
    seen: set[str],
    *,
    settings: Settings,
    vector_store: VectorStore | None,
    embedder: object | None,
    dry_run: bool,
    counts: Counts,
) -> None:
    """Remove documents for files no longer present in the folder."""
    root = Path(folder.path).resolve()
    if not root.exists():
        return
    with session_scope() as session:
        doc_repo = DocumentRepository(session)
        stale = [
            doc.source_locator
            for doc in doc_repo.list_by_source_prefix(str(root))
            if doc.source_type is SourceType.FILE
            and _within(doc.source_locator, root)
            and os.path.normcase(doc.source_locator) not in seen
            and not Path(doc.source_locator).exists()
        ]
        if not stale:
            return
        if dry_run:
            counts.pruned += len(stale)
            for locator in stale:
                logger.info("prune_planned", path=locator, dry_run=True)
            return
        orchestrator = _build_orchestrator(
            session,
            settings=settings,
            vector_store=vector_store,
            embedder=embedder,
        )
        for locator in stale:
            orchestrator.delete_file(locator, user_id=None)
            counts.pruned += 1
            logger.info("prune_done", path=locator)


# --------------------------------------------------------------------------- #
# URL ingestion
# --------------------------------------------------------------------------- #
def _ingest_url(
    url_cfg: UrlConfig,
    *,
    settings: Settings,
    vector_store: VectorStore | None,
    dry_run: bool,
    counts: Counts,
) -> None:
    """Register a URL as a crawl source and run a crawl."""
    if dry_run:
        counts.urls += 1
        logger.info(
            "crawl_planned",
            url=url_cfg.url,
            depth=url_cfg.depth,
            scope=url_cfg.scope,
            dry_run=True,
        )
        return

    with session_scope() as session:
        repo = WebsiteSourceRepository(session)
        existing = repo.get_by_base_url(url_cfg.url)
        if existing is None:
            source = repo.create(base_url=url_cfg.url, allowed_depth=url_cfg.depth)
            source_id = source.id
        else:
            source_id = existing.id
            # Reconcile a changed depth from the manifest into the stored source
            # so editing knowledge_sources.yaml takes effect on re-runs.
            if repo.update_allowed_depth(source_id, url_cfg.depth):
                logger.info(
                    "crawl_source_depth_updated",
                    url=url_cfg.url,
                    old_depth=existing.allowed_depth,
                    new_depth=url_cfg.depth,
                )

    assert vector_store is not None  # not dry_run implies resources are initialized
    run_crawl_for_source(
        source_id,
        settings=settings,
        vector_store=vector_store,
        user_id=None,
        scope=url_cfg.scope,
    )
    counts.urls += 1
    logger.info("crawl_done", url=url_cfg.url, source_id=source_id)


def _prune_urls(
    seen_base_urls: set[str],
    *,
    vector_store: VectorStore | None,
    dry_run: bool,
    counts: Counts,
) -> None:
    """Remove website sources (and their pages) no longer in the manifest.

    Mirrors folder pruning for URL sources: a base URL removed from the manifest
    has its website source record, crawled pages, chunks, and vectors hard-
    deleted so SQL and Qdrant stay consistent and storage does not grow.
    """
    if dry_run:
        with session_scope() as session:
            repo = WebsiteSourceRepository(session)
            for source in repo.list_all():
                if source.base_url not in seen_base_urls:
                    counts.pruned += 1
                    logger.info("prune_url_planned", url=source.base_url, dry_run=True)
        return

    assert vector_store is not None  # not dry_run implies resources are initialized
    with session_scope() as session:
        repo = WebsiteSourceRepository(session)
        stale = [s for s in repo.list_all() if s.base_url not in seen_base_urls]
        if not stale:
            return
        cleanup = SourceCleanupService(
            document_repository=DocumentRepository(session),
            chunk_repository=ChunkRepository(session),
            vector_store=vector_store,
            website_source_repository=repo,
            audit_service=AuditService(audit_repository=AuditRepository(session)),
        )
        for source in stale:
            cleanup.purge_website_source(source.id, user_id=None)
            counts.pruned += 1
            logger.info("prune_url_done", url=source.base_url)


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Offline ingestion agent.")
    parser.add_argument(
        "--config",
        default=_DEFAULT_CONFIG,
        help=f"Path to the YAML manifest (default: {_DEFAULT_CONFIG}).",
    )
    parser.add_argument(
        "--no-prune",
        action="store_true",
        help="Do not delete documents for files removed from configured folders.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report the planned actions without writing to any store.",
    )
    return parser.parse_args(argv)


def run(argv: list[str] | None = None) -> Counts:
    """Run the ingestion agent and return the outcome counts."""
    args = _parse_args(argv)
    configure_logging()
    settings = get_settings()
    config = _load_config(Path(args.config), settings)

    init_engine(settings)

    vector_store: VectorStore | None = None
    embedder: object | None = None
    if not args.dry_run:
        init_qdrant(settings)
        vector_store = VectorStore(get_qdrant(), settings)
        vector_store.ensure_collection()
        embedder = get_embedding_service()
        # Warm up the embedding model up front so the first-run BGE-M3 download
        # (~2 GB) happens with clear, timestamped logging before any per-file
        # work begins. Without this the first document appears to "hang" while
        # the model loads. Failure here is fatal and surfaces immediately.
        print(
            "[embed] Loading BGE-M3 embedding model (first run ~2 GB download)...",
            flush=True,
        )
        logger.info("embedding_warmup_start")
        embedder.embed_one("warmup")  # type: ignore[attr-defined]
        logger.info("embedding_warmup_complete")
        print("[embed] Model ready.", flush=True)

    counts = Counts()
    total_folders = len(config.folders)
    total_urls = len(config.urls)
    print(
        f"\n[ingest] Starting: {total_folders} folder(s), {total_urls} URL(s)  "
        f"({'dry-run' if args.dry_run else 'LIVE'})",
        flush=True,
    )
    for folder in config.folders:
        seen = _ingest_folder(
            folder,
            config.default_classification,
            settings=settings,
            vector_store=vector_store,
            embedder=embedder,
            dry_run=args.dry_run,
            counts=counts,
        )
        if not args.no_prune:
            _prune_folder(
                folder,
                seen,
                settings=settings,
                vector_store=vector_store,
                embedder=embedder,
                dry_run=args.dry_run,
                counts=counts,
            )

    for url_idx, url_cfg in enumerate(config.urls, 1):
        print(
            f"\n[crawl] {url_idx}/{total_urls}  {url_cfg.url}  (depth={url_cfg.depth})",
            flush=True,
        )
        _ingest_url(
            url_cfg,
            settings=settings,
            vector_store=vector_store,
            dry_run=args.dry_run,
            counts=counts,
        )

    if not args.no_prune:
        seen_base_urls = {url_cfg.url for url_cfg in config.urls}
        _prune_urls(
            seen_base_urls,
            vector_store=vector_store,
            dry_run=args.dry_run,
            counts=counts,
        )

    _print_summary(counts, dry_run=args.dry_run)
    return counts


def _print_summary(counts: Counts, *, dry_run: bool) -> None:
    """Print a concise human-readable summary of the run."""
    prefix = "DRY RUN - planned" if dry_run else "Ingestion complete"
    print(
        f"{prefix}: {counts.new} new | {counts.replaced} replaced | "
        f"{counts.skipped} skipped | {counts.pruned} pruned | "
        f"{counts.urls} urls | {counts.failed} failed"
    )
    logger.info(
        "ingest_summary",
        new=counts.new,
        replaced=counts.replaced,
        skipped=counts.skipped,
        pruned=counts.pruned,
        urls=counts.urls,
        failed=counts.failed,
        dry_run=dry_run,
    )


if __name__ == "__main__":
    run()
