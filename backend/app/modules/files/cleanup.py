"""提供文件管理的过期文件清理。"""

import argparse

from app.main import create_app


def main() -> None:
    """按命令行指定的数量上限清理到期且未关联的文件。"""
    parser = argparse.ArgumentParser(description="清理到期未关联文件")
    parser.add_argument('--limit', type=int, default=100)
    args = parser.parse_args()
    app = create_app()
    print(f"已清理 {app.state.file_service.cleanup_unused(args.limit)} 个文件")


if __name__ == '__main__':
    main()
