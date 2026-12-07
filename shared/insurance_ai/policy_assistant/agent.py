"""Policy Assistant Agent (RAG chatbot generation step) — see agent.md.

Retrieval happens in policy-service; this agent answers a question about the policy wording from the clauses it is
given, and must cite them. It never decides a claim (BR-13).
"""

import re
from pathlib import Path

from insurance_ai.base import (
    AgentResponse,
    JSONLLMClient,
    ResponseMetadata,
    cost_usd,
    default_llm_client,
    llm_backend_name,
    load_prompt,
    resolve_backend,
    timed,
    wrap_untrusted,
)
from insurance_ai.coverage_check.schemas import ClauseSection
from insurance_ai.policy_assistant.schemas import AssistantAnswer, PolicyAssistantInput, RetrievedClause

COMPONENT = "policy_assistant"
_DIR = Path(__file__).parent

POLICY_TYPE_LABEL = {"COMPREHENSIVE": "comprehensive (package)", "THIRD_PARTY": "third-party (liability only)"}
SECTION_LEAD = {
    ClauseSection.COVER: "Covered",
    ClauseSection.EXCLUSION: "Not covered",
    ClauseSection.CONDITION: "Condition",
    ClauseSection.DEDUCTIBLE: "Deductible",
}
RELATIVE_CUTOFF = 0.5  # POL-BR-32: quote clauses scoring at least half the best score…
MAX_RULE_CLAUSES = 3  # …and at most this many
SENTENCE_CHARS = 300
MIN_SUMMARY_CHARS = 80  # an opening sentence shorter than this ("This is a liability-only policy.") takes the next
MAX_ANSWER_CHARS = 1200

# POL-BR-33 / BR-13: the assistant explains the wording; it must never promise a claim outcome.
_DECISION_PROMISE = re.compile(
    r"\b(your |the |this |a )?claim (will|would|shall|is going to) (definitely |certainly |surely |automatically )?"
    r"(be )?(approved|accepted|paid|settled|honou?red)\b"
    r"|\bguarantee(d|s)?\b"
    r"|\byou will (definitely |certainly |surely )?(be (paid|reimbursed|compensated)|get paid|"
    r"receive (the |a |your )?(payment|payout|money|compensation))\b",
    re.IGNORECASE,
)


def promises_decision(text: str) -> bool:
    return _DECISION_PROMISE.search(text) is not None


def opening_sentence(text: str, limit: int = SENTENCE_CHARS) -> str:
    """The clause's opening sentence(s) — at least MIN_SUMMARY_CHARS — cut at a word boundary past ``limit``."""
    sentences = re.findall(r".+?(?:[.!?](?=\s|$)|$)", text.strip(), re.DOTALL)
    sentence = ""
    for part in sentences:
        sentence = f"{sentence} {part.strip()}".strip()
        if len(sentence) >= MIN_SUMMARY_CHARS:
            break
    if len(sentence) <= limit:
        return sentence
    return sentence[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def no_answer(policy_type: str) -> AssistantAnswer:
    label = POLICY_TYPE_LABEL.get(policy_type, policy_type)
    return AssistantAnswer(
        answer=(
            f"I couldn't find anything about that in the {label} policy wording. I can only answer questions about "
            "what the policy covers, excludes and requires. Try rephrasing, or contact us for help with a claim."
        ),
        answered=False,
    )


class PolicyAssistantAgent:
    def __init__(self, backend: str | None = None, llm: JSONLLMClient | None = None) -> None:
        self.backend = resolve_backend(backend)
        self.prompt = load_prompt(_DIR)
        self._llm = llm
        if self.backend == "claude" and self._llm is None:
            self._llm = default_llm_client()  # AI_PROVIDER / AI_MODEL (skill.md AI-PROV-01)

    @property
    def model(self) -> str | None:
        """The LLM in use, or None on the rules backend."""
        return getattr(self._llm, "model", None) if self.backend == "claude" else None

    def answer(self, data: PolicyAssistantInput) -> AgentResponse[AssistantAnswer]:
        if self.backend == "rules" or not data.clauses:  # nothing retrieved: no LLM call (POL-BR-31)
            meta = ResponseMetadata(COMPONENT, "rules", self.prompt.version)
            output, meta.latency_ms = timed(lambda: self._answer_rules(data))
        else:
            meta = ResponseMetadata(COMPONENT, llm_backend_name(self._llm, self.backend), self.prompt.version)
            output, meta.latency_ms = timed(lambda: self._answer_llm(data, meta))
        return AgentResponse(output, meta)

    # ------------------------------------------------------------------ rules backend (POL-BR-32)
    def _answer_rules(self, data: PolicyAssistantInput) -> AssistantAnswer:
        chosen = select_clauses(data.clauses)
        if not chosen:
            return no_answer(data.policy_type)
        label = POLICY_TYPE_LABEL.get(data.policy_type, data.policy_type)
        lines = [f"Here is what the {label} policy wording says:"]
        lines += [
            f"• {SECTION_LEAD[c.section]} — {c.title} ({c.clause_id}): {opening_sentence(c.text)}" for c in chosen
        ]
        text = "\n".join(lines)
        if len(text) > MAX_ANSWER_CHARS:
            text = text[: MAX_ANSWER_CHARS - 1].rsplit(" ", 1)[0] + "…"
        return AssistantAnswer(answer=text, answered=True, cited_clauses=[c.clause_id for c in chosen])

    # ------------------------------------------------------------------ llm backend
    def _answer_llm(self, data: PolicyAssistantInput, meta: ResponseMetadata) -> AssistantAnswer:
        assert self._llm is not None
        clause_text = "\n\n".join(f"[{c.clause_id}] ({c.section.value}) {c.title}\n{c.text}" for c in data.clauses)
        history_text = "\n".join(f"{t.role}: {t.content}" for t in data.history) or "(no earlier messages)"
        user = self.prompt.user_template.format(
            policy_type=data.policy_type,
            clauses_block=wrap_untrusted("policy_clauses", clause_text),
            history_block=wrap_untrusted("chat_history", history_text),
            question_block=wrap_untrusted("customer_question", data.question),
        )
        result = self._llm.complete_json(self.prompt.system, user, AssistantAnswer)
        meta.model, meta.input_tokens, meta.output_tokens = result.model, result.input_tokens, result.output_tokens
        meta.cost_usd = cost_usd(result.model, result.input_tokens, result.output_tokens)
        guarded = apply_answer_guard(AssistantAnswer.model_validate(result.data), data, meta)
        if guarded is None:  # POL-BR-33: unusable LLM answer -> the deterministic answer
            meta.backend = "rules"
            return self._answer_rules(data)
        return guarded


def select_clauses(clauses: list[RetrievedClause]) -> list[RetrievedClause]:
    """POL-BR-32: retrieved clauses scoring >= RELATIVE_CUTOFF * best, at most MAX_RULE_CLAUSES, in rank order."""
    if not clauses:
        return []
    best = max(c.score for c in clauses)
    if best <= 0:  # unscored input (e.g. a caller without scores): keep rank order
        return clauses[:MAX_RULE_CLAUSES]
    return [c for c in clauses if c.score >= RELATIVE_CUTOFF * best][:MAX_RULE_CLAUSES]


def apply_answer_guard(
    output: AssistantAnswer, data: PolicyAssistantInput, meta: ResponseMetadata
) -> AssistantAnswer | None:
    """POL-BR-33: drop citations that were not retrieved; None when the answer must be replaced by the rules one."""
    retrieved = {c.clause_id for c in data.clauses}
    uncited = [cid for cid in output.cited_clauses if cid not in retrieved]
    if uncited:
        meta.guard_violations.append(f"uncited_clause:{len(uncited)}")
    cited = [cid for cid in dict.fromkeys(output.cited_clauses) if cid in retrieved]
    if promises_decision(output.answer):
        meta.guard_violations.append("decision_promise")
        return None
    if output.answered and not cited:
        meta.guard_violations.append("answer_without_citation")
        return None
    return AssistantAnswer(
        answer=output.answer, answered=output.answered, cited_clauses=cited if output.answered else []
    )
