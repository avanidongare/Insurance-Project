from insurance_shared.errors import NotFound


class NotificationNotFound(NotFound):
    error_type = "notification_not_found"

    def __init__(self) -> None:
        super().__init__("Notification not found.")


class ClaimReferenceNotFound(NotFound):
    """NOT-BR-10: raised from an event handler so the broker retries (then dead-letters) the event."""

    error_type = "claim_reference_not_found"

    def __init__(self, claim_id: str) -> None:
        super().__init__(f"No claim reference for claim {claim_id} yet.")
