from datetime import datetime
from typing import Literal, TypedDict


class LoginCandidate(TypedDict):
    id: int
    password_hash: str


class SessionUser(TypedDict):
    id: int
    name: str | None
    must_change_password: bool
    initial_password_expires_at: datetime | None
    is_platform_admin: bool


class AuthUser(SessionUser):
    password_hash: str


class SessionData(TypedDict):
    user_id: str
    is_platform_admin: bool
    name: str | None
    must_change_password: bool
    next_action: Literal["change_password", "workspace"]
    csrf_token: str
