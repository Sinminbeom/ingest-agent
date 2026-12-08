from dataclasses import dataclass
from uuid import UUID


@dataclass(slots=True, frozen=True)
class AuthContext:
    token: str
    tenant_public_id: UUID
