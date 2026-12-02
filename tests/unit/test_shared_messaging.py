"""Unit tests for shared messaging: consumer retry/DLQ decisions, dispatch, outbox relay ordering (NFR-06)."""

import pytest

from insurance_shared.logging import correlation_id_var
from insurance_shared.messaging import EventEnvelope, InMemoryEventBus
from insurance_shared.messaging.consumer import dispatch, next_action


@pytest.mark.parametrize(("attempts", "expected"), [(0, "retry"), (1, "retry"), (2, "dead_letter"), (5, "dead_letter")])
def test_next_action_dead_letters_after_max_attempts(attempts: int, expected: str) -> None:
    assert next_action(attempts, max_attempts=3) == expected


def test_dispatch_binds_correlation_id_for_handler_logs() -> None:
    seen: list[str | None] = []
    event = EventEnvelope(
        event_type="customer.deactivated",
        source="customer-service",
        data={"customer_id": "c1"},
        correlation_id="corr-from-producer",
    )
    dispatch(lambda e: seen.append(correlation_id_var.get()), event.model_dump_json().encode())
    assert seen == ["corr-from-producer"]
    assert correlation_id_var.get() is None


def test_dispatch_propagates_handler_errors_for_retry() -> None:
    event = EventEnvelope(event_type="x", source="s", data={})

    def boom(_: EventEnvelope) -> None:
        raise RuntimeError("handler failed")

    with pytest.raises(RuntimeError):
        dispatch(boom, event.model_dump_json().encode())


def test_in_memory_bus_failure_hook() -> None:
    bus = InMemoryEventBus()
    bus.fail_next = 1
    event = EventEnvelope(event_type="x", source="s", data={})
    with pytest.raises(RuntimeError):
        bus.publish(event)
    bus.publish(event)
    assert bus.published == [event]
