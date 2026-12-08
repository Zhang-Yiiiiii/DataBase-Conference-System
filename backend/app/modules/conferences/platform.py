import hashlib
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator
from psycopg2.errors import ForeignKeyViolation
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.papers.schemas import FileId


class AdminForm(BaseModel):
    """平台管理员整体替换某会议管理员名单的请求表单。"""

    model_config = ConfigDict(extra='forbid')
    user_ids: list[FileId] = Field(min_length=1)

    @field_validator('user_ids')
    @classmethod
    def unique_ids(cls, values: list[str]) -> list[str]:
        """每场会议至少保留一位管理员，且编号不能重复。"""
        if len(values) != len(set(values)):
            raise ValueError('管理员不能重复')
        return values


class PlatformAdmin(BaseModel):
    """平台端展示的会议管理员简明信息。"""

    id: str
    name: str | None
    email: str


class PlatformConference(BaseModel):
    """平台端展示的单场会议信息（含管理员列表与 ETag 版本）。"""

    id: str
    name: str
    is_published: bool
    published_at: datetime | None
    updated_at: datetime
    admins: list[PlatformAdmin] = Field(default_factory=list)
    etag: str = ''


class PlatformPage(BaseModel):
    """平台端会议分页检索结果。"""

    items: list[PlatformConference]
    page: int
    page_size: int
    total: int


class PlatformRepository:
    def list_conferences(self, connection: DatabaseConnection, page: int, page_size: int, q: str) -> PlatformPage:
        """按名称不区分大小写检索全平台会议（含未发布），并附带各会议管理员列表。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 1. 使用 position() 做子串匹配（避免 LIKE 中 %/_ 被误当通配符）统计总数
            cursor.execute(
                'SELECT count(*) AS total FROM conferences WHERE %s OR position(lower(%s) in lower(name)) > 0',
                (not q, q),
            )
            count = cursor.fetchone()
            assert count is not None

            # 2. 读取当前页会议，并逐条补查对应的管理员列表
            cursor.execute(
                '''
                SELECT id::text, name, is_published, published_at, updated_at
                FROM conferences
                WHERE %s OR position(lower(%s) in lower(name)) > 0
                ORDER BY id DESC
                LIMIT %s OFFSET %s
                ''',
                (not q, q, page_size, (page - 1) * page_size),
            )
            items = [PlatformConference.model_validate(row) for row in cursor.fetchall()]
            for item in items:
                item.admins = self.admins(connection, int(item.id))

            return PlatformPage(items=items, total=count['total'], page=page, page_size=page_size)

    def admins(self, connection: DatabaseConnection, conference_id: int) -> list[PlatformAdmin]:
        """按 user_id 固定顺序读取某会议全部管理员（固定排序确保 ETag 哈希稳定）。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                '''
                SELECT u.id::text, u.name, u.email
                FROM conference_admins a
                JOIN users u ON u.id = a.user_id
                WHERE a.conference_id = %s
                ORDER BY u.id
                ''',
                (conference_id,),
            )
            return [PlatformAdmin.model_validate(row) for row in cursor.fetchall()]

    def find(self, connection: DatabaseConnection, conference_id: int) -> PlatformConference | None:
        """先 FOR UPDATE 锁住会议行，再附上当前管理员列表，供修改或删除共用。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                'SELECT id::text, name, is_published, published_at, updated_at FROM conferences WHERE id = %s FOR UPDATE',
                (conference_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None

            item = PlatformConference.model_validate(row)
            item.admins = self.admins(connection, conference_id)
            return item

    def set_admins(self, connection: DatabaseConnection, conference_id: int, form: AdminForm) -> None:
        """校验所有目标账号均存在后，整体替换会议管理员并推进会议 updated_at 版本。"""
        with connection.cursor() as cursor:
            # 1. 逐个核对新管理员账号存在，避免中途失败或外键报错不友好
            for user_id in form.user_ids:
                cursor.execute('SELECT id FROM users WHERE id = %s', (user_id,))
                if cursor.fetchone() is None:
                    raise BusinessError('USER_NOT_FOUND', '所选管理员账号不存在', 422)

            # 2. 先删旧关联、再插新关联，最后推进会议主表 updated_at（保证严格递增）
            cursor.execute('DELETE FROM conference_admins WHERE conference_id = %s', (conference_id,))
            for user_id in form.user_ids:
                cursor.execute('INSERT INTO conference_admins(conference_id, user_id) VALUES (%s, %s)', (conference_id, user_id))
            cursor.execute(
                "UPDATE conferences SET updated_at = GREATEST(clock_timestamp(), updated_at + INTERVAL '1 microsecond') WHERE id = %s",
                (conference_id,),
            )

    def delete(self, connection: DatabaseConnection, conference_id: int) -> None:
        """先删管理员关联再删会议主表；若存在任何业务子表外键引用则由数据库抛错回滚。"""
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM conference_admins WHERE conference_id = %s', (conference_id,))
            cursor.execute('DELETE FROM conferences WHERE id = %s', (conference_id,))


class PlatformService:
    def __init__(self, database: Database, repository: PlatformRepository) -> None:
        self.database = database
        self.repository = repository

    @staticmethod
    def version(item: PlatformConference) -> str:
        """把会议资料与管理员列表一起算 SHA-256 作为乐观锁版本。"""
        return '"' + hashlib.sha256(item.model_dump_json(exclude={'etag'}).encode()).hexdigest() + '"'

    def list_conferences(self, page: int, page_size: int, q: str) -> PlatformPage:
        """检索全平台会议并为每条记录填充乐观锁 ETag。"""
        with self.database.transaction() as connection:
            result = self.repository.list_conferences(connection, page, page_size, q.strip())
            for item in result.items:
                item.etag = self.version(item)
            return result

    def checked(self, connection: DatabaseConnection, conference_id: int, etag: str) -> PlatformConference:
        """锁定会议行并核对乐观锁版本，不存在报 404，版本不一致报 409。"""
        item = self.repository.find(connection, conference_id)
        if item is None:
            raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在', 404)
        if etag != self.version(item):
            raise BusinessError('CONFERENCE_CONFLICT', '会议已变化，请刷新', 409)
        return item

    def set_admins(self, conference_id: int, form: AdminForm, etag: str) -> PlatformConference:
        """在会议行锁内整体替换会议管理员名单，返回最新记录及新 ETag。"""
        with self.database.transaction() as connection:
            self.checked(connection, conference_id, etag)
            self.repository.set_admins(connection, conference_id, form)
            item = self.repository.find(connection, conference_id)
            assert item is not None
            item.etag = self.version(item)
            return item

    def delete(self, conference_id: int, etag: str) -> None:
        """仅允许删除从未发布且无业务引用的空会议；外键冲突时整个事务自动回滚。"""
        try:
            with self.database.transaction() as connection:
                item = self.checked(connection, conference_id, etag)
                if item.is_published or item.published_at is not None:
                    raise BusinessError('CONFERENCE_IN_USE', '曾发布的会议不能删除', 409)
                self.repository.delete(connection, conference_id)
        except ForeignKeyViolation:
            raise BusinessError('CONFERENCE_IN_USE', '会议已有资料或业务记录，不能删除', 409) from None
