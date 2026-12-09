"""提供站内消息与业务邮件的内部数据结构。"""

from datetime import datetime
from typing import TypedDict


class ClaimedEmail(TypedDict):
    """表示已被发信进程领取且处于处理期的邮件。

    Attributes:
        id: 记录的唯一编号。
        event_key: 识别同一通知或邮件事件的唯一业务键。
        recipient_email: 接收业务邮件的邮箱地址。
        subject: 邮件标题。
        payload_ciphertext: 加密保存的业务邮件正文。
        payload_expires_at: 邮件正文允许继续使用的截止时间。
        attempt_count: 当前投递轮次已经尝试的次数。
        locked_until: 当前邮件处理租约的到期时间。
    """
    id: int
    event_key: str
    recipient_email: str
    subject: str
    payload_ciphertext: bytes | memoryview
    payload_expires_at: datetime
    attempt_count: int
    locked_until: datetime
