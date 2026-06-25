"""Context window assembly and citation packaging.

Builds a bounded, numbered context block from ranked candidates and the
matching citation set. The token budget is approximated by word count so the
builder has no model dependency; the numbering aligns context blocks with
their citations for grounded, traceable answers.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.search import SearchCandidate


@dataclass(frozen=True)
class Citation:
    """A single source reference backing a generated answer."""

    chunk_id: str
    title: str
    source_locator: str
    page_number: int | None
    section_name: str | None
    heading_path: str | None
    score: float


@dataclass(frozen=True)
class ContextWindow:
    """Assembled context text plus the citations it was built from."""

    context_text: str
    citations: tuple[Citation, ...]


class ContextBuilder:
    """Assembles a bounded numbered context window with citations."""

    def __init__(self, *, max_context_tokens: int = 3000) -> None:
        self._max_tokens = max_context_tokens

    def build(self, candidates: list[SearchCandidate]) -> ContextWindow:
        """Build a context window, stopping when the token budget is reached."""
        blocks: list[str] = []
        citations: list[Citation] = []
        used_tokens = 0

        for index, candidate in enumerate(candidates, start=1):
            block_tokens = self._estimate_tokens(candidate.content)
            if citations and used_tokens + block_tokens > self._max_tokens:
                break
            label = candidate.heading_path or candidate.section_name or candidate.title
            blocks.append(f"[{index}] {label}\n{candidate.content}")
            citations.append(
                Citation(
                    chunk_id=candidate.chunk_id,
                    title=candidate.title,
                    source_locator=candidate.source_locator,
                    page_number=candidate.page_number,
                    section_name=candidate.section_name,
                    heading_path=candidate.heading_path,
                    score=candidate.score,
                )
            )
            used_tokens += block_tokens

        return ContextWindow(
            context_text="\n\n".join(blocks),
            citations=tuple(citations),
        )

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        return len(text.split())
