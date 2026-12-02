"""Local channel adapters (FR-NOT-01: "local adapters log only").

They log that a message *would* be sent, with ids only — never the address or the body (NOT-BR-13, SEC-06).
Swap for a real email/SMS provider behind the same ``Sender`` port.
"""

import logging

from notification_service.domain.entities import Notification, Recipient

logger = logging.getLogger(__name__)


class LoggingSender:
    provider = "log"

    def __init__(self, channel: str) -> None:
        self._channel = channel

    def send(self, recipient: Recipient, notification: Notification) -> None:
        logger.info(
            "notification dispatched",
            extra={
                "channel": self._channel,
                "provider": self.provider,
                "notification_id": notification.id,
                "customer_id": recipient.customer_id,
                "template": notification.template,
            },
        )
