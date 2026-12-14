"""提供账号认证的平台管理员初始化。"""

from app.modules.auth.service import AuthService


class PlatformBootstrap:
    """在本地部署时为账号授予平台管理员身份。

    Attributes:
        auth: 负责账号认证和新专家开户的服务。
    """
    def __init__(self, auth: AuthService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            auth: 负责账号认证和新专家开户的服务。
        """
        self.auth = auth

    def promote(self, email: str) -> None:
        """本地部署入口指定平台管理员；已有账号保留密码，新账号先注册并安排发信。

        email 由命令行模型校验。该方法没有公开 HTTP 路由，避免访客授予自己权限。

        Args:
            email: 用户邮箱地址。
        """
        self.auth.register(email)
        with self.auth.database.transaction() as connection:
            candidate = self.auth.repository.find_by_email(connection, email)
            assert candidate is not None
            self.auth.repository.lock_user(connection, candidate['id'])
            with connection.cursor() as cursor:
                cursor.execute('UPDATE users SET is_platform_admin=TRUE,updated_at=clock_timestamp() WHERE id=%s', (candidate['id'],))
