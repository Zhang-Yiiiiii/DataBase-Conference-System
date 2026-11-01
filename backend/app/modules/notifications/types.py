from datetime import datetime
from typing import TypedDict


class ClaimedEmail(TypedDict):
    id: int
    event_key: str
    recipient_email: str
    subject: str
    payload_ciphertext: bytes | memoryview
    payload_expires_at: datetime
    attempt_count: int
    locked_until: datetime
