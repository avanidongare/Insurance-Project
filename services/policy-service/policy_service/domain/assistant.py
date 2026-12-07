"""Policy assistant (FR-POL-07, POL-BR-30…35): the chat value objects. Pure domain, no I/O."""

from dataclasses import dataclass
from enum import StrEnum

DISCLAIMER = (  # POL-BR-33 / BR-13
    "This is general guidance from your policy wording, not a claim decision. "
    "Only an adjuster can approve or reject a claim."
)
EXCERPT_CHARS = 300


class ChatRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


@dataclass(frozen=True, slots=True)
class ChatTurn:
    role: ChatRole
    content: str


@dataclass(frozen=True, slots=True)
class AssistantDraft:
    """What the generation step returns (port output): text, flag, cited clause ids and provenance."""

    answer: str
    answered: bool
    cited_clause_ids: tuple[str, ...]
    ai_backend: str
    prompt_version: str
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    guard_violations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Citation:
    clause_id: str
    section: str
    title: str
    excerpt: str


@dataclass(frozen=True, slots=True)
class AssistantReply:
    answer: str
    answered: bool
    citations: tuple[Citation, ...]
    policy_type: str
    policy_id: str | None
    wording_version: str
    ai_backend: str
    prompt_version: str
    disclaimer: str = DISCLAIMER


def retrieval_query(question: str, history: tuple[ChatTurn, ...]) -> str:
    """POL-BR-31: the question plus the previous user turn, so a follow-up keeps its subject."""
    previous = next((t.content for t in reversed(history) if t.role is ChatRole.USER), None)
    return f"{previous}\n{question}" if previous else question


def excerpt(text: str, limit: int = EXCERPT_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"
