"""RabbitMQ consumer with bounded retries and a dead-letter queue (docs/event-flow.md, NFR-06).

Delivery semantics: at-least-once. Handlers must be idempotent (AR-07). A message whose handler raises is
re-published with an incremented ``x-attempts`` header; after ``max_attempts`` it goes to the DLQ.
"""

import logging
import threading
from collections.abc import Callable

from insurance_shared.logging import correlation_id_var
from insurance_shared.messaging.envelope import EventEnvelope

logger = logging.getLogger("insurance.consumer")

DLQ_EXCHANGE = "insurance.events.dlx"
DLQ_QUEUE = "insurance.events.dlq"
ATTEMPTS_HEADER = "x-attempts"


def next_action(attempts_so_far: int, max_attempts: int) -> str:
    """Decide what to do with a message whose handler just failed: ``retry`` or ``dead_letter``."""
    return "dead_letter" if attempts_so_far + 1 >= max_attempts else "retry"


def dispatch(handler: Callable[[EventEnvelope], None], body: bytes) -> EventEnvelope:
    """Parse and handle one message body, binding its correlation id to the log context."""
    event = EventEnvelope.model_validate_json(body)
    token = correlation_id_var.set(event.correlation_id)
    try:
        handler(event)
    finally:
        correlation_id_var.reset(token)
    return event


class RabbitMQConsumer:
    """Consumes ``routing_keys`` from ``exchange`` into a durable ``queue`` on a background thread."""

    def __init__(
        self,
        url: str,
        exchange: str,
        queue: str,
        routing_keys: list[str],
        handler: Callable[[EventEnvelope], None],
        max_attempts: int = 3,
    ) -> None:
        self._url = url
        self._exchange = exchange
        self._queue = queue
        self._routing_keys = routing_keys
        self._handler = handler
        self._max_attempts = max_attempts
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._connection = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run_forever, name=f"consumer:{self._queue}", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        connection = self._connection
        if connection is not None:
            try:
                connection.add_callback_threadsafe(connection.close)
            except Exception:
                logger.debug("consumer connection already closed", exc_info=True)
        if self._thread:
            self._thread.join(timeout)

    def _run_forever(self) -> None:
        while not self._stop.is_set():
            try:
                self._consume()
            except Exception:  # broker restarts must not kill the thread
                if self._stop.is_set():
                    return
                logger.warning("consumer connection lost; reconnecting in 5s", exc_info=True)
                self._stop.wait(5)

    def _consume(self) -> None:
        import pika

        self._connection = pika.BlockingConnection(pika.URLParameters(self._url))
        channel = self._connection.channel()
        channel.exchange_declare(exchange=self._exchange, exchange_type="topic", durable=True)
        channel.exchange_declare(exchange=DLQ_EXCHANGE, exchange_type="fanout", durable=True)
        channel.queue_declare(queue=DLQ_QUEUE, durable=True)
        channel.queue_bind(queue=DLQ_QUEUE, exchange=DLQ_EXCHANGE)
        channel.queue_declare(queue=self._queue, durable=True)
        for key in self._routing_keys:
            channel.queue_bind(queue=self._queue, exchange=self._exchange, routing_key=key)
        channel.basic_qos(prefetch_count=10)

        def on_message(ch, method, properties, body):  # type: ignore[no-untyped-def]
            headers = dict(properties.headers or {})
            attempts = int(headers.get(ATTEMPTS_HEADER, 0))
            try:
                event = dispatch(self._handler, body)
                logger.info("event consumed", extra={"event_id": event.event_id, "event_type": event.event_type})
            except Exception:
                action = next_action(attempts, self._max_attempts)
                headers[ATTEMPTS_HEADER] = attempts + 1
                props = pika.BasicProperties(
                    content_type="application/json",
                    delivery_mode=2,
                    headers=headers,
                    message_id=properties.message_id,
                    correlation_id=properties.correlation_id,
                    type=properties.type,
                )
                if action == "dead_letter":
                    ch.basic_publish(exchange=DLQ_EXCHANGE, routing_key=method.routing_key, body=body, properties=props)
                else:
                    ch.basic_publish(exchange="", routing_key=self._queue, body=body, properties=props)
                logger.warning(
                    "event handling failed",
                    extra={"routing_key": method.routing_key, "attempts": attempts + 1, "action": action},
                    exc_info=True,
                )
            ch.basic_ack(delivery_tag=method.delivery_tag)

        channel.basic_consume(queue=self._queue, on_message_callback=on_message)
        logger.info("consumer started", extra={"queue": self._queue, "routing_keys": self._routing_keys})
        channel.start_consuming()
