import argparse

from app.main import create_app


def main() -> None:
    """执行一次到期未关联文件清理，持续调度由部署阶段配置。"""
    parser = argparse.ArgumentParser(description="清理到期未关联文件")
    parser.add_argument('--limit', type=int, default=100)
    args = parser.parse_args()
    app = create_app()
    print(f"已清理 {app.state.file_service.cleanup_unused(args.limit)} 个文件")


if __name__ == '__main__':
    main()
