from typing import Literal

from pydantic import Field

from insurance_shared.config import BaseServiceSettings
from notification_service import SERVICE_NAME


class NotificationSettings(BaseServiceSettings):
    service_name: str = SERVICE_NAME
    database_url: str = "sqlite:///./data/notification.db"

    # Only the local "log" adapters exist in v1 (FR-NOT-01); real providers plug in behind the Sender port.
    email_backend: Literal["log"] = "log"
    sms_backend: Literal["log"] = "log"

    consumer_queue: str = "notification-service.events"
    consumer_max_attempts: int = Field(default=3, ge=1, le=10)
