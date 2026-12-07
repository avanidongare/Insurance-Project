"""Unit tests: policy assistant domain helpers and use case (POL-BR-30…34, AC-POL-31…34). No I/O."""

import pytest

from insurance_shared.errors import Forbidden, ValidationFailed
from insurance_shared.security.principal import Principal, Role
from policy_service.application.assistant import AskCommand, PolicyAssistantService
from policy_service.domain.assistant import DISCLAIMER, AssistantDraft, ChatRole, ChatTurn, excerpt, retrieval_query
from policy_service.domain.errors import AssistantDisabled, PolicyNotFound
from policy_service.domain.wording import ClausePassage, ClauseSection, WordingClause, WordingSearchResult

FLOOD = WordingClause("OD-5", ClauseSection.COVER, "Natural perils", "Flood and storm damage. " * 20)
THEFT = WordingClause("OD-3", ClauseSection.COVER, "Theft", "Theft of the vehicle.")


def test_retrieval_query_adds_previous_user_turn() -> None:
    """POL-BR-31, AC-POL-33."""
    history = (
        ChatTurn(ChatRole.USER, "Is theft covered?"),
        ChatTurn(ChatRole.ASSISTANT, "Yes, under OD-3."),
    )
    assert retrieval_query("What do I do first?", history) == "Is theft covered?\nWhat do I do first?"
    assert retrieval_query("What do I do first?", ()) == "What do I do first?"


def test_excerpt_cuts_at_word_boundary() -> None:
    cut = excerpt(FLOOD.text)
    assert len(cut) <= 300 and cut.endswith("…") and excerpt("short") == "short"


class _Index:
    def __init__(self, passages: tuple[ClausePassage, ...]) -> None:
        self.passages, self.calls = passages, []

    def search(self, policy_type: str, query: str, category: str | None, k: int) -> WordingSearchResult:
        self.calls.append((policy_type, query, category, k))
        return WordingSearchResult(policy_type, "PW-TEST-1", self.passages)


class _Assistant:
    def __init__(self, cited: tuple[str, ...], answered: bool = True) -> None:
        self.cited, self.answered, self.kwargs = cited, answered, {}

    def answer(self, **kwargs: object) -> AssistantDraft:
        self.kwargs = kwargs
        return AssistantDraft("text", self.answered, self.cited, "rules", "policy-assistant-v1.0.0")


class _Policy:
    policy_type = "THIRD_PARTY"


class _Policies:
    def __init__(self, owner: str) -> None:
        self.owner = owner

    def get_policy(self, principal: Principal, policy_id: str) -> _Policy:
        if principal.role is Role.CUSTOMER and principal.subject != self.owner:
            raise PolicyNotFound()
        return _Policy()


def _service(assistant: _Assistant | None, passages: tuple[ClausePassage, ...] = ()) -> PolicyAssistantService:
    return PolicyAssistantService(_Index(passages), assistant, _Policies("cust-1"), top_k=4)  # type: ignore[arg-type]


CUSTOMER = Principal("cust-1", Role.CUSTOMER)


def test_citations_come_only_from_retrieved_passages() -> None:
    """POL-BR-33: an id the generator returns but retrieval did not is never cited."""
    assistant = _Assistant(("OD-5", "XX-9", "OD-5"))
    service = _service(assistant, (ClausePassage(FLOOD, 3.0), ClausePassage(THEFT, 1.0)))
    reply = service.ask(CUSTOMER, AskCommand("Is flood covered?", policy_type="COMPREHENSIVE"))
    assert [c.clause_id for c in reply.citations] == ["OD-5"]
    assert reply.answered and reply.disclaimer == DISCLAIMER and reply.wording_version == "PW-TEST-1"
    assert assistant.kwargs["audit_resource"] == ("policy_type", "COMPREHENSIVE")


def test_answer_without_valid_citation_is_reported_unanswered() -> None:
    reply = _service(_Assistant(("XX-9",)), (ClausePassage(FLOOD, 3.0),)).ask(
        CUSTOMER, AskCommand("Is flood covered?", policy_type="COMPREHENSIVE")
    )
    assert reply.answered is False and reply.citations == ()


def test_policy_scope_uses_the_policy_type_and_read_rules() -> None:
    """POL-BR-30, AC-POL-34: the policy's own type; another customer's policy -> 404."""
    assistant = _Assistant(())
    service = _service(assistant)
    reply = service.ask(CUSTOMER, AskCommand("Is theft covered?", policy_id="p-1"))
    assert reply.policy_type == "THIRD_PARTY" and reply.policy_id == "p-1"
    assert assistant.kwargs["audit_resource"] == ("policy", "p-1")
    with pytest.raises(PolicyNotFound):
        service.ask(Principal("cust-2", Role.CUSTOMER), AskCommand("Is theft covered?", policy_id="p-1"))


@pytest.mark.parametrize(
    "cmd",
    [AskCommand("Is theft covered?"), AskCommand("Is theft covered?", policy_id="p-1", policy_type="COMPREHENSIVE")],
)
def test_exactly_one_scope_is_required(cmd: AskCommand) -> None:
    with pytest.raises(ValidationFailed):
        _service(_Assistant(())).ask(CUSTOMER, cmd)


def test_system_role_is_refused_and_disabled_assistant_is_503() -> None:
    """AR-13, POL-BR-35."""
    with pytest.raises(Forbidden):
        _service(_Assistant(())).ask(Principal("svc", Role.SYSTEM), AskCommand("x?", policy_type="COMPREHENSIVE"))
    with pytest.raises(AssistantDisabled):
        _service(None).ask(CUSTOMER, AskCommand("Is theft covered?", policy_type="COMPREHENSIVE"))
