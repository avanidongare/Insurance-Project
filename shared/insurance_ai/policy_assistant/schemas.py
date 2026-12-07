from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from insurance_ai.coverage_check.schemas import PolicyClause


class RetrievedClause(PolicyClause):
    """A policy clause plus its retrieval score (rank order matters to the rules backend)."""

    score: float = Field(default=0.0, ge=0)


class ChatTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1000)


class PolicyAssistantInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=500)
    policy_type: Literal["COMPREHENSIVE", "THIRD_PARTY"] = "COMPREHENSIVE"
    clauses: list[RetrievedClause] = Field(default_factory=list, max_length=8)
    history: list[ChatTurn] = Field(default_factory=list, max_length=6)


class AssistantAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=1200)
    answered: bool
    cited_clauses: list[str] = Field(default_factory=list, max_length=6)
