from typing import Self
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    # 读取本地配置路径
    database_config: Path
    database_schema: str = "conference"
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:8000")
    public_url: str = "http://127.0.0.1:5173"
    cookie_secure: bool = False
    csrf_secret: str = ""
    mail_key_file: Path | None = None
    file_storage_root: Path = Path(__file__).resolve().parents[3] / "storage" / "uploads"

    @classmethod
    def load(cls) -> Self:
        """读取默认配置，并用环境变量覆盖指定的配置项。"""
        project_root = Path(__file__).resolve().parents[3]
        default_path = project_root / "database" / "connection.local.json"
        return cls(
            database_config=Path(os.getenv("CONFERENCE_DB_CONFIG", str(default_path))),
            database_schema=os.getenv("CONFERENCE_DB_SCHEMA", "conference"),
            allowed_origins=tuple(os.getenv("CONFERENCE_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8000").split(",")),
            public_url=os.getenv("CONFERENCE_PUBLIC_URL", "http://127.0.0.1:5173"),
            cookie_secure=os.getenv("CONFERENCE_COOKIE_SECURE", "false").lower() == "true",
            csrf_secret=os.getenv("CONFERENCE_CSRF_SECRET", ""),
            mail_key_file=Path(os.getenv("CONFERENCE_MAIL_KEY_FILE", str(project_root / "backend/config/mail.key"))),
            file_storage_root=Path(os.getenv("CONFERENCE_FILE_STORAGE", str(project_root / "storage/uploads"))),
        )
