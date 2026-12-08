from app.modules.auth.service import AuthService


class PlatformBootstrap:
    def __init__(self, auth: AuthService) -> None:
        self.auth = auth

    def promote(self, email: str) -> None:
        """本地部署入口指定平台管理员；已有账号保留密码，新账号先注册并入队邮件。

        email由命令行模型校验。该方法没有公开HTTP路由，避免访客授予自己权限。
        """
        self.auth.register(email)
        with self.auth.database.transaction() as connection:
            candidate = self.auth.repository.find_by_email(connection, email)
            assert candidate is not None
            self.auth.repository.lock_user(connection, candidate['id'])
            with connection.cursor() as cursor:
                cursor.execute('UPDATE users SET is_platform_admin=TRUE,updated_at=clock_timestamp() WHERE id=%s', (candidate['id'],))
