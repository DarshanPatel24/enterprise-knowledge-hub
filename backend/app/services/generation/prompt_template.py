"""Prompt construction for grounded retrieval-augmented generation.

Builds a strict, context-only instruction so the model answers solely from the
retrieved enterprise context and emits the exact mandated fallback when the
evidence is absent. Pure string logic, no external dependencies.
"""

from __future__ import annotations

from app.services.retrieval.context_builder import ContextWindow

FALLBACK_RESPONSE = "I could not find this information in the enterprise knowledge base."

_SYSTEM_INSTRUCTION = (
    "You are an enterprise knowledge assistant. Answer the user's question "
    "using ONLY the provided context. Do not use any outside knowledge. Cite "
    "the bracketed source numbers (for example [1]) that support each claim. "
    "If the context does not contain the answer, respond with exactly:\n"
    f"{FALLBACK_RESPONSE}"
)

_CHAT_SYSTEM_INSTRUCTION = (
    "You are an enterprise technical support assistant. Answer the user's "
    "message using ONLY the provided context (and the attached screenshot, if "
    "any). Do not use any outside knowledge. Choose the response shape based on "
    "the user's intent:\n"
    "- If the message describes a problem, error, or how-to request, respond "
    "with a numbered, step-by-step resolution procedure grouped under short "
    "section headings, and use fenced code blocks for commands or code.\n"
    "- If the message is an informational question, respond with a concise, "
    "directly grounded answer (a short paragraph or a few bullet points), "
    "without inventing procedure steps.\n"
    "Cite the bracketed source numbers (for example [1]) that support each "
    "claim. If the context does not contain the answer, respond with exactly:\n"
    f"{FALLBACK_RESPONSE}"
)


class PromptTemplate:
    """Builds the RAG prompt from a query and an assembled context window."""

    def build_rag_prompt(self, query: str, context_window: ContextWindow) -> str:
        """Construct the full grounded prompt sent to the local model."""
        context = context_window.context_text or "(no context available)"
        return (
            f"{_SYSTEM_INSTRUCTION}\n\n"
            f"Context:\n{context}\n\n"
            f"Question: {query}\n\n"
            "Answer:"
        )

    def build_chat_prompt(
        self,
        message: str,
        history: list[tuple[str, str]],
        context_window: ContextWindow,
        *,
        has_image: bool = False,
    ) -> str:
        """Construct a multi-turn, grounded chat prompt for technical support.

        ``history`` is an ordered list of ``(role, content)`` turns where role
        is ``"user"`` or ``"assistant"``. Answers must be grounded ONLY in the
        provided context and formatted as structured technical support
        (headings, numbered steps, and code blocks where relevant).
        """
        context = context_window.context_text or "(no context available)"

        history_block = ""
        if history:
            lines = [
                f"{'User' if role == 'user' else 'Assistant'}: {content}"
                for role, content in history
            ]
            history_block = "Conversation so far:\n" + "\n".join(lines) + "\n\n"

        image_note = (
            "The user also attached a screenshot. Use what you see in the image "
            "together with the context to answer.\n\n"
            if has_image
            else ""
        )

        return (
            f"{_CHAT_SYSTEM_INSTRUCTION}\n\n"
            f"Context:\n{context}\n\n"
            f"{history_block}"
            f"{image_note}"
            f"User: {message}\n\n"
            "Assistant:"
        )
