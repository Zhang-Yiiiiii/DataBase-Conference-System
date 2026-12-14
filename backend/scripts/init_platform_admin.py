"""首次部署时指定平台管理员，新账号通过初始密码邮件登录。"""
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.main import create_app
from app.modules.auth.bootstrap import PlatformBootstrap
from app.modules.auth.schemas import RegisterRequest


def main() -> None:
    """读取管理员邮箱并初始化，不打印密码、密钥或邮件内容。"""
    parser = argparse.ArgumentParser(description='指定平台管理员；已有账号保留原密码')
    parser.add_argument('--email',required=True)
    args = parser.parse_args()
    data = RegisterRequest(email=args.email)
    app = create_app()
    PlatformBootstrap(app.state.auth_service).promote(str(data.email))
    print('平台管理员已设置。新账号请查收初始密码，未收到可在登录页申请重发；已有账号使用原密码登录。')


if __name__ == '__main__':
    main()
