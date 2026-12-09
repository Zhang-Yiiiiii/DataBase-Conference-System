"""提供账号认证的内部数据结构。"""

from datetime import datetime
from typing import Literal, TypedDict


class LoginCandidate(TypedDict):
    """表示用于验证登录和首次改密的账号凭据。

    Attributes:
        id: 记录的唯一编号。
        password_hash: 保存的密码哈希。
    """
    id: int
    password_hash: str


class SessionUser(TypedDict):
    """表示当前会话认证通过的用户和权限状态。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        must_change_password: 是否必须先设置个人密码。
        initial_password_expires_at: 账号初始密码的失效时间。
        is_platform_admin: 账号是否拥有平台级管理权限。
    """
    id: int
    name: str | None
    must_change_password: bool
    initial_password_expires_at: datetime | None
    is_platform_admin: bool


class AuthUser(SessionUser):
    """表示登录校验使用的账号状态及密码信息。

    Attributes:
        password_hash: 保存的密码哈希。
    """
    password_hash: str


class SessionData(TypedDict):
    """表示登录后返回的用户状态及防伪令牌。

    Attributes:
        user_id: 目标用户账号的编号。
        is_platform_admin: 账号是否拥有平台级管理权限。
        name: 展示在页面上的名称。
        must_change_password: 是否必须先设置个人密码。
        next_action: 登录后客户端需要引导用户执行的操作。
        csrf_token: 当前会话用于校验写请求的 CSRF 令牌。
    """
    user_id: str
    is_platform_admin: bool
    name: str | None
    must_change_password: bool
    next_action: Literal["change_password", "workspace"]
    csrf_token: str
