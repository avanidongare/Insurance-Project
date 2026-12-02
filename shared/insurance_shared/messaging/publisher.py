"""Event publisher port and adapters (in-memory for tests, RabbitMQ for runtime)."""

import logging
import threading
from collections.abc import Callable
from typing import Protocol

from insurance_shared.messaging.envelope import EventEnvelope

logger = logging.getLogger("insurance.messaging")


class PublishError(RuntimeError):
    pass


class EventPublisher(Protocol):
    def publish(self, event: EventEnvelope) -> None: ...

    def close(self) -> None: ...


class InMemoryEventBus:
    """Synchronous in-process bus. Used in tests and when MESSAGING_BACKEND=memory."""

    def __init__(self) -> None:
        self.published: list[EventEnvelope] = []
        self._subscribers: dict[str, list[Callable[[EventEnvelope], None]]] = {}
        self.fail_next: int = 0  # test hook: number of upcoming publishes to fail

    def subscribe(self, event_type: str, handler: Callable[[EventEnvelope], None]) -> None:
        self._subscribers.setdefault(event_type, []).append(handler)

    def publish(self, event: EventEnvelope) -> None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise PublishError("simulated broker failure")
        self.published.append(event)
        for handler in self._subscribers.get(event.event_type, []) + self._subscribers.get("#", []):
            handler(event)

    def of_type(self, event_type: str) -> list[EventEnvelope]:
        return [e for e in self.published if e.event_type == event_type]

    def close(self) -> None:
        return None


class RabbitMQPublisher:
    """Publishes persistent JSON messages to a durable topic exchange. Thread-safe, lazy reconnect."""

    def __init__(self, url: str, exchange: str) -> None:
        self._url = url
        self._exchange = exchange
        self._lock = threading.Lock()
        self._connection = None
        self._channel = None

    def _ensure_channel(self):  # type: ignore[no-untyped-def]
        import pika  # imported lazily so tests never need a broker

        if self._channel is None or self._channel.is_closed:
            params = pika.URLParameters(self._url)
            params.connection_attempts = 2
            params.retry_delay = 1
            self._connection = pika.BlockingConnection(params)
            self._channel = self._connection.channel()
            self._channel.exchange_declare(exchange=self._exchange, exchange_type="topic", durable=True)
            self._channel.confirm_delivery()
        return self._channel

    def publish(self, event: EventEnvelope) -> None:
        import pika

        with self._lock:
            try:
                channel = self._ensure_channel()
                channel.basic_publish(
                    exchange=self._exchange,
                    routing_key=event.event_type,
                    body=event.model_dump_json().encode("utf-8"),
                    properties=pika.BasicProperties(
                        content_type="application/json",
                        delivery_mode=2,
                        message_id=event.event_id,
                        correlation_id=event.correlation_id,
                        type=event.event_type,
                    ),
                    mandatory=False,
                )
            except Exception as exc:  # pika raises many unrelated types
                self._reset()
                raise PublishError(str(exc)) from exc

    def _reset(self) -> None:
        try:
            if self._connection is not None and self._connection.is_open:
                self._connection.close()
        except Exception:
            logger.debug("error closing RabbitMQ connection", exc_info=True)
        self._connection = None
        self._channel = None

    def close(self) -> None:
        with self._lock:
            self._reset()


def build_publisher(backend: str, rabbitmq_url: str, exchange: str) -> EventPublisher:
    if backend == "rabbitmq":
        return RabbitMQPublisher(rabbitmq_url, exchange)
    return InMemoryEventBus()
