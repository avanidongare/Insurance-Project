from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "CUSTOMER"
    ADJUSTER = "ADJUSTER"
    ADMIN = "ADMIN"
    SYSTEM = "SYSTEM"


@dataclass(frozen=True, slots=True)
class Principal:
    """The authenticated caller, derived from a verified JWT."""

    subject: str
    role: Role
    token_id: str | None = None

    def has_role(self, *roles: Role) -> bool:
        return self.role in roles
