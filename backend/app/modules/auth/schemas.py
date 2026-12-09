"""提供账号认证的请求和响应模型。"""

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


# 邮箱注册和重发请求共用的输入模型
class RegisterRequest(BaseModel):
    """表示访客提交的邮箱注册申请。

    Attributes:
        email: 用户邮箱地址。
    """
    model_config = ConfigDict(extra="forbid")
    email: EmailStr = Field(max_length=254)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        # 在邮箱格式校验前，统一去除首尾空白并转为小写
        """规范化账号邮箱，便于登录和注册时比较。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            本次账号认证操作取得的 object 结果。
        """
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def check_email_storage_length(cls, value: str) -> str:
        # 邮箱字段按 UTF-8 字节数限制，和数据库当前字段定义保持一致
        """校验邮箱长度是否满足数据库字段的存储限制。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            经过本次处理得到的文本值。

        Raises:
            ValueError: 邮箱过长。
        """
        if len(value.encode("utf-8")) > 254:
            raise ValueError("邮箱过长")
        return value


class LoginRequest(RegisterRequest):
    """表示用户用于登录的邮箱和密码。

    Attributes:
        password: 用户输入的登录密码。
    """
    password: str = Field(min_length=6, max_length=32)


class RegisterResponse(BaseModel):
    """表示邮箱注册请求的统一受理结果。

    Attributes:
        message: 返回给用户的操作提示。
    """
    message: str = "申请已受理，请查收邮件；已有账号可直接登录"


class InitialPasswordRequest(BaseModel):
    """表示正在首次登录的用户提交的改密凭据。

    Attributes:
        current_password: 用户当前使用的密码。
        new_password: 用户准备设置的新密码。
    """
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=6, max_length=32)
    new_password: str = Field(min_length=6, max_length=32)


# 返回给页面的登录状态，原始会话凭证由 Cookie 保存
class SessionResponse(BaseModel):
    """表示当前登录用户可见的账号状态和会话信息。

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
    next_action: str
    csrf_token: str
