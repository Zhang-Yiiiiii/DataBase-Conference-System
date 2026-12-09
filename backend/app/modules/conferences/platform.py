"""提供会议管理的平台级会议管理。"""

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
    """平台管理员整体替换某会议管理员名单的请求表单。

    Attributes:
        user_ids: 本次操作涉及的用户账号编号列表。
    """

    model_config = ConfigDict(extra='forbid')
    user_ids: list[FileId] = Field(min_length=1)

    @field_validator('user_ids')
    @classmethod
    def unique_ids(cls, values: list[str]) -> list[str]:
        """每场会议至少保留一位管理员，且编号不能重复。

        Args:
            values: 导入记录的原始列值。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。

        Raises:
            ValueError: 管理员不能重复。
        """
        if len(values) != len(set(values)):
            raise ValueError('管理员不能重复')
        return values


class PlatformAdmin(BaseModel):
    """平台端展示的会议管理员简明信息。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        email: 用户邮箱地址。
    """

    id: str
    name: str | None
    email: str


class PlatformConference(BaseModel):
    """平台端展示的单场会议信息（含管理员列表与 ETag 版本）。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        is_published: 该条内容是否已对外发布。
        published_at: 内容或业务结果首次发布的时间。
        updated_at: 该记录最近一次保存的时间。
        admins: 具有指定会议管理权限的用户列表。
        etag: 与当前业务数据对应的编辑版本。
    """

    id: str
    name: str
    is_published: bool
    published_at: datetime | None
    updated_at: datetime
    admins: list[PlatformAdmin] = Field(default_factory=list)
    etag: str = ''


class PlatformPage(BaseModel):
    """表示平台会议检索的当页资料及符合条件的总数。

    Attributes:
        items: 当前页的业务记录。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        total: 符合查询条件的记录总数。
    """

    items: list[PlatformConference]
    page: int
    page_size: int
    total: int


class PlatformRepository:
    """访问会议管理所需的数据库记录。"""
    def list_conferences(self, connection: DatabaseConnection, page: int, page_size: int, q: str) -> PlatformPage:
        """按名称不区分大小写检索全平台会议（含未发布），并附带各会议管理员列表。

        Args:
            connection: 调用方当前的数据库连接。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。
            q: 按页面检索条件输入的查询词。

        Returns:
            当前页记录、匹配总数和分页信息。
        """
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
        """查询指定会议当前负责管理的全部用户账号。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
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
        """查询指定会议及管理员名单，供平台维护会议。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            当前会议的管理资料及管理员名单。会议不存在时返回 None。
        """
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
        """整体替换指定会议的管理员名单并返回新版本。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            form: 本次新增或更新所使用的业务表单。

        Raises:
            BusinessError: 所选管理员账号不存在。
        """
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
        """删除平台选中的空会议及其管理员关联记录。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM conference_admins WHERE conference_id = %s', (conference_id,))
            cursor.execute('DELETE FROM conferences WHERE id = %s', (conference_id,))


class PlatformService:
    """处理会议管理的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
    """
    def __init__(self, database: Database, repository: PlatformRepository) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
        """
        self.database = database
        self.repository = repository

    @staticmethod
    def version(item: PlatformConference) -> str:
        """把会议资料与管理员列表一起算 SHA-256 作为乐观锁版本。

        Args:
            item: 要计算当前编辑版本的会议、公告、资料或成员记录。

        Returns:
            根据当前业务状态生成的编辑版本。
        """
        return '"' + hashlib.sha256(item.model_dump_json(exclude={'etag'}).encode()).hexdigest() + '"'

    def list_conferences(self, page: int, page_size: int, q: str) -> PlatformPage:
        """检索全平台会议并为每条记录填充乐观锁 ETag。

        Args:
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。
            q: 按页面检索条件输入的查询词。

        Returns:
            当前页记录、匹配总数和分页信息。
        """
        with self.database.transaction() as connection:
            result = self.repository.list_conferences(connection, page, page_size, q.strip())
            for item in result.items:
                item.etag = self.version(item)
            return result

    def checked(self, connection: DatabaseConnection, conference_id: int, etag: str) -> PlatformConference:
        """校验指定会议是否可按当前版本执行管理操作。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            etag: 与当前业务数据对应的编辑版本。

        Returns:
            通过现有版本检查的会议资料及管理员列表。

        Raises:
            BusinessError: 会议不存在、会议已变化，请刷新。
        """
        item = self.repository.find(connection, conference_id)
        if item is None:
            raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在', 404)
        if etag != self.version(item):
            raise BusinessError('CONFERENCE_CONFLICT', '会议已变化，请刷新', 409)
        return item

    def set_admins(self, conference_id: int, form: AdminForm, etag: str) -> PlatformConference:
        """平台管理员为指定会议重新设置负责人员名单。

        每场会议至少保留一位管理员。

        Args:
            conference_id: 目标会议的编号。
            form: 本次新增或更新所使用的业务表单。
            etag: 与当前业务数据对应的编辑版本。

        Returns:
            保留基本资料并应用新管理名单的会议记录。
        """
        with self.database.transaction() as connection:
            self.checked(connection, conference_id, etag)
            self.repository.set_admins(connection, conference_id, form)
            item = self.repository.find(connection, conference_id)
            assert item is not None
            item.etag = self.version(item)
            return item

    def delete(self, conference_id: int, etag: str) -> None:
        """删除平台选中的空会议及其管理员关联记录。

        Args:
            conference_id: 目标会议的编号。
            etag: 与当前业务数据对应的编辑版本。

        Raises:
            BusinessError: 曾发布的会议不能删除、会议已有资料或业务记录，不能删除。
        """
        try:
            with self.database.transaction() as connection:
                item = self.checked(connection, conference_id, etag)
                if item.is_published or item.published_at is not None:
                    raise BusinessError('CONFERENCE_IN_USE', '曾发布的会议不能删除', 409)
                self.repository.delete(connection, conference_id)
        except ForeignKeyViolation:
            raise BusinessError('CONFERENCE_IN_USE', '会议已有资料或业务记录，不能删除', 409) from None
