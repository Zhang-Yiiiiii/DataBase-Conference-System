import hashlib
from typing import BinaryIO, Literal

from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.files.schemas import FileUploaded
from app.modules.portal.content_repository import ContentRepository
from app.modules.portal.content_schemas import (
    Announcement,
    AnnouncementForm,
    Member,
    MemberForm,
    PublicMember,
    Resource,
    ResourceForm,
)
from app.modules.program.service import ProgramService


class ContentService:
    def __init__(self, program: ProgramService, repository: ContentRepository) -> None:
        self.program = program
        self.database = program.database
        self.repository = repository
        self.files = program.files

    @staticmethod
    def version(item: Announcement | Resource | Member) -> str:
        """根据资料内容生成 SHA-256 乐观锁版本，供编辑和删除时核对。"""
        return '"' + hashlib.sha256(item.model_dump_json(exclude={'etag'}).encode()).hexdigest() + '"'

    def link_file(
        self,
        connection: DatabaseConnection,
        user_id: int,
        new_id: str | None,
        old_id: str | None,
        kind: Literal['announcements', 'resources'],
        item_id: int,
    ) -> None:
        """与公告/资料保存共用事务：按序锁定新旧文件并校验归属、占用及真实格式。"""
        # 按文件编号升序加锁，避免并发更换附件时发生死锁
        for file_id in sorted({int(value) for value in (new_id, old_id) if value}):
            record = self.files.repository.find(connection, file_id, for_update=True)
            if record is None:
                raise BusinessError('FILE_NOT_FOUND', '文件不存在', 404)

            # 旧文件不再被引用时，安排延迟清理并跳过后续绑定检查
            if str(file_id) != new_id:
                self.files.repository.schedule_cleanup(connection, file_id)
                continue

            # 1. 新关联的文件必须由当前管理员上传（沿用旧文件时允许同会议其他管理员编辑）
            if new_id != old_id and record.uploaded_by != user_id:
                raise BusinessError('FILE_FORBIDDEN', '请关联自己上传的文件', 403)

            # 2. 防止把同一文件重复挂到另一条公告或资料上
            if self.files.repository.has_references(
                connection,
                file_id,
                exclude_announcement_id=item_id if kind == 'announcements' else 0,
                exclude_resource_id=item_id if kind == 'resources' else 0,
            ):
                raise BusinessError('FILE_IN_USE', '文件已用于其他资料，请重新上传', 409)

            # 3. 再次读取磁盘字节校验真实文件格式，通过后标记保留（取消待清理状态）
            try:
                content = self.files.storage.path(record.storage_key).read_bytes()
            except OSError:
                raise BusinessError('FILE_NOT_FOUND', '文件不可用，请重新上传', 404) from None

            self.files.documents.validate(
                record.original_name,
                content,
                'announcement' if kind == 'announcements' else 'resource',
            )
            self.files.repository.keep(connection, file_id)

    def upload(
        self,
        conference_id: int,
        user_id: int,
        name: str | None,
        stream: BinaryIO,
        kind: Literal['announcement', 'resource'],
    ) -> FileUploaded:
        """管理端预上传公告 PDF 或公开资料，保存表单时再真正建立业务关联。"""
        return self.files.store_upload(user_id, name, stream, kind, conference_id)

    def public(
        self,
        conference_id: int,
        scope: Literal['current', 'history'] = 'current',
    ) -> tuple[list[Announcement], list[Resource], list[PublicMember]]:
        """公开门户读取公告、下载资料和组委会成员；公告按有效期区分当前与历史，未来公告隐藏。"""
        with self.database.transaction() as connection:
            # 1. 未发布会议对外统一返回 404
            conference = self.program.schedule.conferences.get_timeline(connection, conference_id)
            if conference is None or not conference.is_published:
                raise BusinessError('CONFERENCE_NOT_FOUND', '会议未公开', 404)

            # 2. 公告按有效时间段过滤（current: 生效中；history: 已过期历史公告）
            now = self.database.now(connection)
            announcements = [
                item
                for item in self.repository.announcements(connection, conference_id)
                if item.is_published
                and item.valid_from
                and item.valid_until
                and item.valid_from <= now
                and ((now < item.valid_until) if scope == 'current' else (now >= item.valid_until))
            ]

            # 3. 公开资料只返回已发布项；成员名单转成公开视图模型
            resources = [item for item in self.repository.resources(connection, conference_id) if item.is_published]
            members = [PublicMember.model_validate(item.model_dump()) for item in self.repository.members(connection, conference_id)]
            return announcements, resources, members

    def announcements(self, conference_id: int, user_id: int) -> list[Announcement]:
        """管理员读取本会议全部公告并附带乐观锁版本。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)
            items = self.repository.announcements(connection, conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def save_announcements(
        self,
        conference_id: int,
        user_id: int,
        form: AnnouncementForm,
        item_id: int | None = None,
        expected_etag: str | None = None,
    ) -> Announcement:
        """在会议行锁内新增或修改公告，并同事务绑定/回收 PDF 附件。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)  # 锁会议并验管理权限
            old = next((item for item in self.repository.announcements(connection, conference_id) if item.id == str(item_id)), None)

            # 修改模式：检查记录存在性及乐观锁版本
            if item_id is not None:
                if old is None:
                    raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)
                if expected_etag != self.version(old):
                    raise BusinessError('CONTENT_CONFLICT', '资料已变化，请重新加载', 409)

            # 校验并绑定新 PDF，若更换附件则回收旧文件
            self.link_file(connection, user_id, form.pdf_file_id, old.pdf_file_id if old else None, 'announcements', item_id or 0)
            saved_id = self.repository.save_announcements(connection, conference_id, user_id, form, item_id)

            result = next(item for item in self.repository.announcements(connection, conference_id) if item.id == str(saved_id))
            result.etag = self.version(result)
            return result

    def delete_announcements(self, conference_id: int, user_id: int, item_id: int, expected_etag: str) -> None:
        """核对最新版本后删除公告，并安排清理原 PDF 附件。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)
            old = next((item for item in self.repository.announcements(connection, conference_id) if item.id == str(item_id)), None)
            if old is None:
                raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)
            if expected_etag != self.version(old):
                raise BusinessError('CONTENT_CONFLICT', '资料已变化，请重新加载', 409)

            self.link_file(connection, user_id, None, old.pdf_file_id, 'announcements', item_id)  # 解除附件并标记清理
            self.repository.delete_announcements(connection, conference_id, item_id)

    def resources(self, conference_id: int, user_id: int) -> list[Resource]:
        """管理员读取本会议全部公开下载资料并附带乐观锁版本。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)
            items = self.repository.resources(connection, conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def save_resources(
        self,
        conference_id: int,
        user_id: int,
        form: ResourceForm,
        item_id: int | None = None,
        expected_etag: str | None = None,
    ) -> Resource:
        """在会议行锁内新增或修改公开资料，并同事务绑定/回收附件。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)
            old = next((item for item in self.repository.resources(connection, conference_id) if item.id == str(item_id)), None)

            if item_id is not None:
                if old is None:
                    raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)
                if expected_etag != self.version(old):
                    raise BusinessError('CONTENT_CONFLICT', '资料已变化，请重新加载', 409)

            self.link_file(connection, user_id, form.file_id, old.file_id if old else None, 'resources', item_id or 0)
            saved_id = self.repository.save_resources(connection, conference_id, user_id, form, item_id)

            result = next(item for item in self.repository.resources(connection, conference_id) if item.id == str(saved_id))
            result.etag = self.version(result)
            return result

    def delete_resources(self, conference_id: int, user_id: int, item_id: int, expected_etag: str) -> None:
        """核对最新版本后删除资料，并安排清理关联文件。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)
            old = next((item for item in self.repository.resources(connection, conference_id) if item.id == str(item_id)), None)
            if old is None:
                raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)
            if expected_etag != self.version(old):
                raise BusinessError('CONTENT_CONFLICT', '资料已变化，请重新加载', 409)

            self.link_file(connection, user_id, None, old.file_id, 'resources', item_id)
            self.repository.delete_resources(connection, conference_id, item_id)

    def members(self, conference_id: int, user_id: int) -> list[Member]:
        """管理员读取本会议组委会成员名单并附带乐观锁版本。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)
            items = self.repository.members(connection, conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def save_members(
        self,
        conference_id: int,
        user_id: int,
        form: MemberForm,
        item_id: int | None = None,
        expected_etag: str | None = None,
    ) -> Member:
        """在会议行锁内新增或修改组委会成员展示项（若关联系统账号则校验唯一性）。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)
            old = next((item for item in self.repository.members(connection, conference_id) if item.id == str(item_id)), None)

            # 1. 修改时校验记录存在性与乐观锁版本
            if item_id is not None:
                if old is None:
                    raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)
                if expected_etag != self.version(old):
                    raise BusinessError('CONTENT_CONFLICT', '资料已变化，请重新加载', 409)

            # 2. 若关联了站内用户账号，校验账号存在且未在本会议重复绑定
            if form.user_id:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT id FROM users WHERE id = %s', (form.user_id,))
                    if cursor.fetchone() is None:
                        raise BusinessError('USER_NOT_FOUND', '关联账号不存在', 422)
                    cursor.execute(
                        'SELECT id FROM conference_members WHERE conference_id = %s AND user_id = %s AND id <> %s',
                        (conference_id, form.user_id, item_id or 0),
                    )
                    if cursor.fetchone() is not None:
                        raise BusinessError('MEMBER_EXISTS', '该账号已经关联会议成员', 409)

            # 3. 保存成员及其职务列表，返回带最新 ETag 的完整记录
            saved_id = self.repository.save_members(connection, conference_id, user_id, form, item_id)
            result = next(item for item in self.repository.members(connection, conference_id) if item.id == str(saved_id))
            result.etag = self.version(result)
            return result

    def delete_members(self, conference_id: int, user_id: int, item_id: int, expected_etag: str) -> None:
        """核对最新版本后删除组委会成员记录。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection, conference_id, user_id)
            old = next((item for item in self.repository.members(connection, conference_id) if item.id == str(item_id)), None)
            if old is None:
                raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)
            if expected_etag != self.version(old):
                raise BusinessError('CONTENT_CONFLICT', '资料已变化，请重新加载', 409)

            self.repository.delete_members(connection, conference_id, item_id)
