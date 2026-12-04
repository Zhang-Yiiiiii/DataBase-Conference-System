import hashlib
from typing import BinaryIO, Literal
from psycopg2.extensions import connection as DatabaseConnection
from app.core.errors import BusinessError
from app.modules.program.service import ProgramService
from app.modules.files.schemas import FileUploaded
from app.modules.portal.content_repository import ContentRepository
from app.modules.portal.content_schemas import Announcement, AnnouncementForm, Resource, ResourceForm, Member, MemberForm, PublicMember


class ContentService:
    def __init__(self, program: ProgramService, repository: ContentRepository) -> None:
        self.program = program
        self.database = program.database
        self.repository = repository
        self.files = program.files

    @staticmethod
    def version(item: Announcement | Resource | Member) -> str:
        """根据资料内容生成版本，供编辑和删除时核对。"""
        return '"'+hashlib.sha256(item.model_dump_json(exclude={'etag'}).encode()).hexdigest()+'"'

    def link_file(self, connection: DatabaseConnection, user_id: int, new_id: str | None,
                  old_id: str | None, kind: Literal['announcements','resources'], item_id: int) -> None:
        """与公告/资料保存共用事务：按序锁定新旧文件并校验归属、占用及实际格式。

        Args:
            connection: 外层事务连接。
            user_id: 当前操作的会议管理员用户编号。
            new_id: 新关联文件编号；为 None 表示移除附件。
            old_id: 原关联文件编号；保留原文件时允许其他管理员编辑。
            kind: 业务类型（announcements 或 resources），决定格式校验规则。
            item_id: 当前公告或资料编号（新增传 0），用于排除自身占用。

        Raises:
            BusinessError: 文件缺失(404)、非本人上传(403)、已被其他资料引用(409)或格式非法(422)时抛出。
        """
        # 按文件编号升序加锁，避免并发更换附件时发生死锁
        for file_id in sorted({int(value) for value in (new_id,old_id) if value}):
            record = self.files.repository.find(connection,file_id,for_update=True)
            if record is None:
                raise BusinessError('FILE_NOT_FOUND','文件不存在',404)
            if str(file_id) != new_id:
                self.files.repository.schedule_cleanup(connection,file_id)
                continue
            if new_id != old_id and record.uploaded_by != user_id:
                raise BusinessError('FILE_FORBIDDEN','请关联自己上传的文件',403)
            if self.files.repository.has_references(connection,file_id,
                    exclude_announcement_id=item_id if kind == 'announcements' else 0,
                    exclude_resource_id=item_id if kind == 'resources' else 0):
                raise BusinessError('FILE_IN_USE','文件已用于其他资料，请重新上传',409)
            try:
                content = self.files.storage.path(record.storage_key).read_bytes()
            except OSError:
                raise BusinessError('FILE_NOT_FOUND','文件不可用，请重新上传',404) from None
            self.files.documents.validate(record.original_name,content,'announcement' if kind == 'announcements' else 'resource')
            self.files.repository.keep(connection,file_id)

    def upload(self, conference_id: int, user_id: int, name: str | None, stream: BinaryIO,
               kind: Literal['announcement','resource']) -> FileUploaded:
        """管理端上传文件，保存表单时再建立业务关联。"""
        return self.files.store_upload(user_id,name,stream,kind,conference_id)

    def public(self, conference_id: int, scope: Literal['current','history'] = 'current') -> tuple[list[Announcement],list[Resource],list[PublicMember]]:
        """按会议发布和公告有效期过滤；历史公告保留公开，未来公告不显示。"""
        with self.database.transaction() as connection:
            conference = self.program.schedule.conferences.get_timeline(connection,conference_id)
            if conference is None or not conference.is_published:
                raise BusinessError('CONFERENCE_NOT_FOUND','会议未公开',404)
            now = self.database.now(connection)
            announcements = [item for item in self.repository.announcements(connection,conference_id)
                if item.is_published and item.valid_from and item.valid_until and item.valid_from <= now
                and ((now < item.valid_until) if scope == 'current' else (now >= item.valid_until))]
            resources = [item for item in self.repository.resources(connection,conference_id) if item.is_published]
            members = [PublicMember.model_validate(item.model_dump()) for item in self.repository.members(connection,conference_id)]
            return announcements,resources,members

    def announcements(self, conference_id: int, user_id: int) -> list[Announcement]:
        """检查会议管理权限后读取列表和编辑版本。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            items = self.repository.announcements(connection,conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def save_announcements(self, conference_id: int, user_id: int, form: AnnouncementForm,
                    item_id: int | None = None, expected_etag: str | None = None) -> Announcement:
        """会议锁内保存资料及关联，失败整体回滚。

        form为页面输入；item_id为空时新增，修改时核对expected_etag版本。
        """
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            old = next((item for item in self.repository.announcements(connection,conference_id) if item.id == str(item_id)),None)
            if item_id is not None:
                if old is None:
                    raise BusinessError('CONTENT_NOT_FOUND','资料不存在',404)
                if expected_etag != self.version(old):
                    raise BusinessError('CONTENT_CONFLICT','资料已变化，请重新加载',409)
            self.link_file(connection,user_id,form.pdf_file_id,old.pdf_file_id if old else None,'announcements',item_id or 0)
            saved_id = self.repository.save_announcements(connection,conference_id,user_id,form,item_id)
            result = next(item for item in self.repository.announcements(connection,conference_id) if item.id == str(saved_id))
            result.etag = self.version(result)
            return result

    def delete_announcements(self, conference_id: int, user_id: int, item_id: int, expected_etag: str) -> None:
        """核对最新版本后删除资料，文件一并安排延迟清理。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            old = next((item for item in self.repository.announcements(connection,conference_id) if item.id == str(item_id)),None)
            if old is None:
                raise BusinessError('CONTENT_NOT_FOUND','资料不存在',404)
            if expected_etag != self.version(old):
                raise BusinessError('CONTENT_CONFLICT','资料已变化，请重新加载',409)
            self.link_file(connection,user_id,None,old.pdf_file_id,'announcements',item_id)
            self.repository.delete_announcements(connection,conference_id,item_id)

    def resources(self, conference_id: int, user_id: int) -> list[Resource]:
        """检查会议管理权限后读取列表和编辑版本。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            items = self.repository.resources(connection,conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def save_resources(self, conference_id: int, user_id: int, form: ResourceForm,
                    item_id: int | None = None, expected_etag: str | None = None) -> Resource:
        """会议锁内保存资料及关联，失败整体回滚。

        form为页面输入；item_id为空时新增，修改时核对expected_etag版本。
        """
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            old = next((item for item in self.repository.resources(connection,conference_id) if item.id == str(item_id)),None)
            if item_id is not None:
                if old is None:
                    raise BusinessError('CONTENT_NOT_FOUND','资料不存在',404)
                if expected_etag != self.version(old):
                    raise BusinessError('CONTENT_CONFLICT','资料已变化，请重新加载',409)
            self.link_file(connection,user_id,form.file_id,old.file_id if old else None,'resources',item_id or 0)
            saved_id = self.repository.save_resources(connection,conference_id,user_id,form,item_id)
            result = next(item for item in self.repository.resources(connection,conference_id) if item.id == str(saved_id))
            result.etag = self.version(result)
            return result

    def delete_resources(self, conference_id: int, user_id: int, item_id: int, expected_etag: str) -> None:
        """核对最新版本后删除资料，文件一并安排延迟清理。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            old = next((item for item in self.repository.resources(connection,conference_id) if item.id == str(item_id)),None)
            if old is None:
                raise BusinessError('CONTENT_NOT_FOUND','资料不存在',404)
            if expected_etag != self.version(old):
                raise BusinessError('CONTENT_CONFLICT','资料已变化，请重新加载',409)
            self.link_file(connection,user_id,None,old.file_id,'resources',item_id)
            self.repository.delete_resources(connection,conference_id,item_id)

    def members(self, conference_id: int, user_id: int) -> list[Member]:
        """检查会议管理权限后读取列表和编辑版本。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            items = self.repository.members(connection,conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def save_members(self, conference_id: int, user_id: int, form: MemberForm,
                    item_id: int | None = None, expected_etag: str | None = None) -> Member:
        """会议锁内保存资料及关联，失败整体回滚。

        form为页面输入；item_id为空时新增，修改时核对expected_etag版本。
        """
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            old = next((item for item in self.repository.members(connection,conference_id) if item.id == str(item_id)),None)
            if item_id is not None:
                if old is None:
                    raise BusinessError('CONTENT_NOT_FOUND','资料不存在',404)
                if expected_etag != self.version(old):
                    raise BusinessError('CONTENT_CONFLICT','资料已变化，请重新加载',409)
            if form.user_id:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT id FROM users WHERE id=%s',(form.user_id,))
                    if cursor.fetchone() is None:
                        raise BusinessError('USER_NOT_FOUND','关联账号不存在',422)
                    cursor.execute('SELECT id FROM conference_members WHERE conference_id=%s AND user_id=%s AND id<>%s',(conference_id,form.user_id,item_id or 0))
                    if cursor.fetchone() is not None:
                        raise BusinessError('MEMBER_EXISTS','该账号已经关联会议成员',409)
            saved_id = self.repository.save_members(connection,conference_id,user_id,form,item_id)
            result = next(item for item in self.repository.members(connection,conference_id) if item.id == str(saved_id))
            result.etag = self.version(result)
            return result

    def delete_members(self, conference_id: int, user_id: int, item_id: int, expected_etag: str) -> None:
        """核对最新版本后删除资料，文件一并安排延迟清理。"""
        with self.database.transaction() as connection:
            self.program.schedule.lock_conference(connection,conference_id,user_id)
            old = next((item for item in self.repository.members(connection,conference_id) if item.id == str(item_id)),None)
            if old is None:
                raise BusinessError('CONTENT_NOT_FOUND','资料不存在',404)
            if expected_etag != self.version(old):
                raise BusinessError('CONTENT_CONFLICT','资料已变化，请重新加载',409)
            self.repository.delete_members(connection,conference_id,item_id)
