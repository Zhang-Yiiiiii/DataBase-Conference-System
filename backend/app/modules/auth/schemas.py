from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


# 邮箱注册和重发请求共用的输入模型
class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr = Field(max_length=254)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        # 在邮箱格式校验前，统一去除首尾空白并转为小写
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def check_email_storage_length(cls, value: str) -> str:
        # 邮箱字段按 UTF-8 字节数限制，和数据库当前字段定义保持一致
        if len(value.encode("utf-8")) > 254:
            raise ValueError("邮箱过长")
        return value


class LoginRequest(RegisterRequest):
    password: str = Field(min_length=6, max_length=32)


class RegisterResponse(BaseModel):
    message: str = "申请已受理，请查收邮件；已有账号可直接登录"


class InitialPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=6, max_length=32)
    new_password: str = Field(min_length=6, max_length=32)


# 返回给页面的登录状态，原始会话凭证由 Cookie 保存
class SessionResponse(BaseModel):
    user_id: str
    is_platform_admin: bool
    name: str | None
    must_change_password: bool
    next_action: str
    csrf_token: str
