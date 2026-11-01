import hashlib
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator
from psycopg2.errors import ForeignKeyViolation
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.papers.schemas import FileId
from app.modules.conferences.repository import ConferenceRepository


class AdminForm(BaseModel):
    model_config = ConfigDict(extra='forbid')
    user_ids: list[FileId] = Field(min_length=1)

    @field_validator('user_ids')
    @classmethod
    def unique_ids(cls, values: list[str]) -> list[str]:
        """管理员至少一位，编号不能重复。"""
        if len(values) != len(set(values)):
            raise ValueError('管理员不能重复')
        return values


class PlatformAdmin(BaseModel):
    id: str
    name: str | None
    email: str


class PlatformConference(BaseModel):
    id: str
    name: str
    is_published: bool
    published_at: datetime | None
    updated_at: datetime
    admins: list[PlatformAdmin] = Field(default_factory=list)
    etag: str = ''


class PlatformPage(BaseModel):
    items: list[PlatformConference]
    page: int
    page_size: int
    total: int


class PlatformRepository:
    def list_conferences(self, connection: DatabaseConnection, page: int, page_size: int, q: str) -> PlatformPage:
        """按名称检索全部会议；分页与总数使用相同筛选条件。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SELECT count(*) AS total FROM conferences WHERE %s OR position(lower(%s) in lower(name))>0',(not q,q))
            count = cursor.fetchone()
            assert count is not None
            cursor.execute('SELECT id::text,name,is_published,published_at,updated_at FROM conferences WHERE %s OR position(lower(%s) in lower(name))>0 ORDER BY id DESC LIMIT %s OFFSET %s',(not q,q,page_size,(page-1)*page_size))
            rows = cursor.fetchall()
            items = [PlatformConference.model_validate(row) for row in rows]
            for item in items:
                item.admins = self.admins(connection,int(item.id))
            return PlatformPage(items=items,total=count['total'],page=page,page_size=page_size)

    def admins(self, connection: DatabaseConnection, conference_id: int) -> list[PlatformAdmin]:
        """读取当前会议管理员，用于平台选择器及版本检查。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SELECT u.id::text,u.name,u.email FROM conference_admins a JOIN users u ON u.id=a.user_id WHERE a.conference_id=%s ORDER BY u.id',(conference_id,))
            return [PlatformAdmin.model_validate(row) for row in cursor.fetchall()]

    def find(self, connection: DatabaseConnection, conference_id: int) -> PlatformConference | None:
        """先锁会议，后续替换管理员或删除会议共用该事务。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SELECT id::text,name,is_published,published_at,updated_at FROM conferences WHERE id=%s FOR UPDATE',(conference_id,))
            row = cursor.fetchone()
            if row is None:
                return None
            item = PlatformConference.model_validate(row)
            item.admins = self.admins(connection,conference_id)
            return item

    def set_admins(self, connection: DatabaseConnection, conference_id: int, form: AdminForm) -> None:
        """校验账号后整体替换管理员集合，会议锁由服务层持有。"""
        with connection.cursor() as cursor:
            for user_id in form.user_ids:
                cursor.execute('SELECT id FROM users WHERE id=%s',(user_id,))
                if cursor.fetchone() is None:
                    raise BusinessError('USER_NOT_FOUND','所选管理员账号不存在',422)
            cursor.execute('DELETE FROM conference_admins WHERE conference_id=%s',(conference_id,))
            for user_id in form.user_ids:
                cursor.execute('INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)',(conference_id,user_id))
            cursor.execute("UPDATE conferences SET updated_at=GREATEST(clock_timestamp(),updated_at+INTERVAL '1 microsecond') WHERE id=%s",(conference_id,))

    def delete(self, connection: DatabaseConnection, conference_id: int) -> None:
        """删除管理员关联和空会议，任何业务外键阻止删除时事务整体回滚。"""
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM conference_admins WHERE conference_id=%s',(conference_id,))
            cursor.execute('DELETE FROM conferences WHERE id=%s',(conference_id,))


class PlatformService:
    def __init__(self, database: Database, repository: PlatformRepository) -> None:
        self.database = database
        self.repository = repository

    @staticmethod
    def version(item: PlatformConference) -> str:
        """会议资料和管理员列表共同形成内容版本。"""
        return '"'+hashlib.sha256(item.model_dump_json(exclude={'etag'}).encode()).hexdigest()+'"'

    def list_conferences(self, page: int, page_size: int, q: str) -> PlatformPage:
        """平台身份由路由检查，返回会议分页及编辑版本。"""
        with self.database.transaction() as connection:
            result = self.repository.list_conferences(connection,page,page_size,q.strip())
            for item in result.items:
                item.etag = self.version(item)
            return result

    def checked(self, connection: DatabaseConnection, conference_id: int, etag: str) -> PlatformConference:
        """锁定会议并核对版本，避免覆盖其他管理员的操作。"""
        item = self.repository.find(connection,conference_id)
        if item is None:
            raise BusinessError('CONFERENCE_NOT_FOUND','会议不存在',404)
        if etag != self.version(item):
            raise BusinessError('CONFERENCE_CONFLICT','会议已变化，请刷新',409)
        return item

    def set_admins(self, conference_id: int, form: AdminForm, etag: str) -> PlatformConference:
        """管理员完整集合在会议锁内替换，账号校验失败保留原集合。"""
        with self.database.transaction() as connection:
            self.checked(connection,conference_id,etag)
            self.repository.set_admins(connection,conference_id,form)
            item = self.repository.find(connection,conference_id)
            assert item is not None
            item.etag = self.version(item)
            return item

    def delete(self, conference_id: int, etag: str) -> None:
        """仅删除从未发布且没有业务引用的会议，引用冲突时恢复管理员关联。"""
        try:
            with self.database.transaction() as connection:
                item = self.checked(connection,conference_id,etag)
                if item.is_published or item.published_at is not None:
                    raise BusinessError('CONFERENCE_IN_USE','曾发布的会议不能删除',409)
                self.repository.delete(connection,conference_id)
        except ForeignKeyViolation:
            raise BusinessError('CONFERENCE_IN_USE','会议已有资料或业务记录，不能删除',409) from None
