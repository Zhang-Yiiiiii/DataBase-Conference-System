from datetime import timedelta
import hashlib
from typing import BinaryIO
from psycopg2.errors import UniqueViolation
from psycopg2.extensions import connection as DatabaseConnection
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.auth.service import AuthService
from app.modules.files.service import FileService
from app.modules.files.schemas import FileUploaded
from app.modules.program.repository import ProgramRepository
from app.modules.program.schemas import GuestCreate, Topic, TopicForm, Talk, TalkForm, Guest, GuestPage, GuestAdded, PublicTalk, PublicTopic, GuestConference
from app.modules.reviewers.repository import ReviewerRepository
from app.modules.reviewers.schemas import ReviewerImportData, ReviewerProfileUpdate, ReviewerProfile
from app.modules.schedule.service import ScheduleService
from app.modules.schedule.schemas import ScheduleForm


class ProgramService:
    def __init__(self, database: Database, repository: ProgramRepository, schedule: ScheduleService,
                 files: FileService, auth: AuthService) -> None:
        self.database = database
        self.repository = repository
        self.schedule = schedule
        self.files = files
        self.auth = auth

    @staticmethod
    def version(record: Topic | Talk) -> str:
        """内容、关联资料和更新时间共同组成编辑版本。"""
        return '"'+hashlib.sha256(record.model_dump_json(exclude={'etag'}).encode()).hexdigest()+'"'

    def topics(self, conference_id: int, user_id: int) -> list[Topic]:
        """管理员读取专题及计划、实际报告数。"""
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            items = self.repository.topics(connection,conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def talks(self, conference_id: int, user_id: int) -> list[Talk]:
        """管理员读取报告内容及日程关联。"""
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            items = self.repository.talks(connection,conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def topic(self, connection: DatabaseConnection, conference_id: int, topic_id: int) -> Topic:
        """限定会议读取专题，跨会议编号不可用。"""
        item = next((item for item in self.repository.topics(connection,conference_id) if item.id == str(topic_id)),None)
        if item is None:
            raise BusinessError('TOPIC_NOT_FOUND','专题不存在或不属于本会议',404)
        return item

    def talk(self, connection: DatabaseConnection, conference_id: int, talk_id: int) -> Talk:
        """限定会议读取报告。"""
        item = next((item for item in self.repository.talks(connection,conference_id) if item.id == str(talk_id)),None)
        if item is None:
            raise BusinessError('TALK_NOT_FOUND','报告不存在或不属于本会议',404)
        return item

    def save_topic(self, conference_id: int, user_id: int, form: TopicForm, topic_id: int | None = None,
                   expected_etag: str | None = None) -> Topic:
        """会议锁内保存专题，实际报告可以超过计划数量。

        form为页面提交的资料；topic_id为空时新增，否则用expected_etag检查编辑版本。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            if topic_id is not None and expected_etag != self.version(self.topic(connection,conference_id,topic_id)):
                raise BusinessError('TOPIC_CONFLICT','专题或报告数量已变化，请重新加载',409)
            saved_id = self.repository.save_topic(connection,conference_id,form,topic_id)
            result = self.topic(connection,conference_id,saved_id)
            result.etag = self.version(result)
            return result

    def prepare_slides(self, connection: DatabaseConnection, user_id: int, file_id: str | None,
                       current: Talk | None) -> None:
        """按序锁定新旧讲稿文件并校验归属、跨业务占用与文件格式，旧文件安排延迟清理。

        Args:
            connection: 与报告保存/删除共用的事务连接。
            user_id: 当前操作的会议管理员用户编号。
            file_id: 新表单的讲稿文件编号；为 None 表示移除讲稿。
            current: 原报告对象（编辑或删除时传入，保留原讲稿允许同会议其他管理员操作）。

        Raises:
            BusinessError: 文件缺失(404)、非本人上传(403)、已被其他资料占用(409)或格式非法(422)时抛出。
        """
        old = current.slides_file_id if current else None
        # 按文件编号升序加锁，避免并发更换讲稿产生死锁
        for value in sorted({int(value) for value in (old,file_id) if value}):
            record = self.files.repository.find(connection,value,for_update=True)
            if record is None:
                raise BusinessError('FILE_NOT_FOUND','讲稿文件不存在',404)
            if str(value) != file_id:
                self.files.repository.schedule_cleanup(connection,value)
                continue
            if file_id != old and record.uploaded_by != user_id:
                raise BusinessError('FILE_FORBIDDEN','只能关联自己上传的讲稿',403)
            if self.files.repository.has_references(connection,value,exclude_talk_id=int(current.id) if current else 0):
                raise BusinessError('FILE_IN_USE','文件已被其他资料使用，请重新上传',409)
            try:
                with self.files.storage.path(record.storage_key).open('rb') as stream:
                    content = stream.read(10*1024*1024+1)
            except OSError:
                raise BusinessError('FILE_NOT_FOUND','讲稿文件不可用，请重新上传',404) from None
            self.files.documents.validate(record.original_name,content,'slides')
            self.files.repository.keep(connection,value)

    def save_talk(self, conference_id: int, user_id: int, form: TalkForm, talk_id: int | None = None,
                  expected_etag: str | None = None) -> Talk:
        """在会议行锁内校验专题、嘉宾、已排期日程冲突与讲稿文件后保存主题报告。

        Args:
            conference_id: 目标会议编号。
            user_id: 当前操作的会议管理员用户编号。
            form: 主题报告表单。
            talk_id: 修改已有报告时传入编号；新增时传 None。
            expected_etag: 修改时必传的乐观锁版本。

        Returns:
            保存后的最新 Talk 对象（含新 ETag）。

        Raises:
            BusinessError: 报告/专题不存在(404)、版本冲突或更换嘉宾引发日程冲突(409)、
                嘉宾无效或所属专题未发布(422)时抛出。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            current = self.talk(connection,conference_id,talk_id) if talk_id else None
            if current and expected_etag != self.version(current):
                raise BusinessError('TALK_CONFLICT','报告或关联资料已变化，请重新加载',409)
            topic = self.topic(connection,conference_id,int(form.topic_id))
            if not any(guest.user_id == form.speaker_id for guest in self.repository.guests(connection,conference_id)):
                raise BusinessError('GUEST_NOT_FOUND','请选择本会议的报告嘉宾',422)
            if form.is_published and not topic.is_published:
                raise BusinessError('TOPIC_NOT_PUBLISHED','发布报告前请先发布所属专题',422)
            # 若该报告已关联日程，修改时用原日程时间重新校验新主讲嘉宾是否存在时间冲突
            if current and current.schedule_id:
                event = self.schedule.find(connection,conference_id,int(current.schedule_id))
                schedule_form = ScheduleForm.model_validate({name:getattr(event,name) for name in ScheduleForm.model_fields})
                conflicts = self.schedule.repository.conflicts(connection,conference_id,schedule_form,form.speaker_id,int(event.id))
                if conflicts:
                    raise BusinessError('SCHEDULE_TIME_CONFLICT','该嘉宾在原日程时间内已有安排：'+'、'.join(conflicts),409)
            self.prepare_slides(connection,user_id,form.slides_file_id,current)
            saved_id = self.repository.save_talk(connection,conference_id,form,talk_id)
            result = self.talk(connection,conference_id,saved_id)
            result.etag = self.version(result)
            return result

    def delete_topic(self, conference_id: int, user_id: int, topic_id: int, expected_etag: str) -> None:
        """有报告引用的专题必须先处理报告。"""
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            item = self.topic(connection,conference_id,topic_id)
            if expected_etag != self.version(item):
                raise BusinessError('TOPIC_CONFLICT','专题已变化，请重新加载',409)
            if item.actual_talk_count:
                raise BusinessError('TOPIC_IN_USE','专题仍有报告，请先移动或删除报告',409)
            self.repository.delete_topic(connection,conference_id,topic_id)

    def delete_talk(self, conference_id: int, user_id: int, talk_id: int, expected_etag: str) -> None:
        """先移除日程再删除报告，旧讲稿进入延迟清理。"""
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            item = self.talk(connection,conference_id,talk_id)
            if expected_etag != self.version(item):
                raise BusinessError('TALK_CONFLICT','报告已变化，请重新加载',409)
            if item.schedule_id:
                raise BusinessError('TALK_IN_USE','报告已有日程，请先删除日程安排',409)
            self.prepare_slides(connection,user_id,None,item)
            self.repository.delete_talk(connection,conference_id,talk_id)

    def guests(self, conference_id: int, user_id: int, page: int, page_size: int, q: str = '') -> GuestPage:
        """按姓名、邮箱或单位检索会议嘉宾并分页。"""
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            items = self.repository.guests(connection,conference_id)
            query = q.strip().casefold()
            items = [item for item in items if query in ' '.join([item.name or '',item.email,item.institution or '']).casefold()]
            return GuestPage(items=items[(page-1)*page_size:page*page_size],total=len(items),page=page,page_size=page_size)

    def guest_detail(self, conference_id: int, user_id: int, guest_id: int) -> Guest:
        """管理员读取指定嘉宾的资料，guest_id限定在当前会议内。"""
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            item = next((item for item in self.repository.guests(connection,conference_id) if item.user_id == str(guest_id)),None)
            if item is None:
                raise BusinessError('GUEST_NOT_FOUND','嘉宾不存在',404)
            return item

    def add_guest(self, conference_id: int, user_id: int, form: ReviewerImportData) -> GuestAdded:
        """复用专家开户字段，新账号、嘉宾身份和初始密码邮件同事务保存。

        form为专家基本资料；user_id是操作管理员，conference_id限定所属会议。
        已有邮箱保留原资料及密码。并发开户遇邮箱唯一约束时重试一次，复用已创建账号。
        嘉宾的审稿容量和关键词在本人另行加入审稿身份时填写。
        """
        for attempt in range(2):
            try:
                with self.database.transaction() as connection:
                    self.schedule.lock_conference(connection,conference_id,user_id)
                    user = self.auth.repository.find_by_email(connection,str(form.email))
                    created = user is None
                    photo_id = form.photo_file_id if isinstance(form, GuestCreate) else None
                    if user is not None and photo_id:
                        raise BusinessError('EXISTING_EXPERT_PHOTO', '该邮箱已有账号，请先添加嘉宾身份，再在个人资料编辑中更换照片', 409)
                    if user is None:
                        password = self.auth.passwords.generate_initial_password()
                        now = self.database.now(connection)
                        expires = now+timedelta(hours=24)
                        account_id = self.auth.repository.create_user(connection,str(form.email),self.auth.passwords.hash(password),expires)
                        ReviewerRepository().initialize_profile(connection,account_id,form)
                        if photo_id:
                            self.files.prepare_photo_link(connection, int(photo_id), user_id)
                            with connection.cursor() as cursor:
                                cursor.execute('UPDATE users SET photo_file_id=%s WHERE id=%s', (photo_id, account_id))
                        self.auth.notifications.enqueue_initial_password(connection,account_id,str(form.email),password,now,expires)
                    else:
                        account_id = user['id']
                    existing = next((item for item in self.repository.guests(connection,conference_id) if item.user_id == str(account_id)),None)
                    if existing:
                        return GuestAdded(guest=existing,account_created=False,membership_created=False)
                    self.repository.add_guest(connection,conference_id,account_id)
                    guest = next(item for item in self.repository.guests(connection,conference_id) if item.user_id == str(account_id))
                    return GuestAdded(guest=guest,account_created=created,membership_created=True)
            except UniqueViolation:
                if attempt:
                    raise BusinessError('GUEST_CONFLICT','账号或嘉宾身份已变化，请刷新后重试',409) from None
        raise AssertionError('嘉宾开户未返回结果')

    def delete_guest(self, conference_id: int, user_id: int, guest_id: int) -> None:
        """只移除无报告引用的会议嘉宾身份，保留账号与其他身份。"""
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection,conference_id,user_id)
            guest = next((item for item in self.repository.guests(connection,conference_id) if item.user_id == str(guest_id)),None)
            if guest is None:
                raise BusinessError('GUEST_NOT_FOUND','嘉宾不存在',404)
            if guest.talk_count:
                raise BusinessError('GUEST_IN_USE','嘉宾仍有关联报告，不能移除',409)
            self.repository.delete_guest(connection,conference_id,guest_id)

    def upload(self, conference_id: int, user_id: int, name: str | None, source: BinaryIO) -> FileUploaded:
        """管理员上传讲稿，文件保存后仍需在报告表单关联。"""
        return self.files.store_upload(user_id,name,source,'slides',conference_id)

    def public(self, conference_id: int) -> tuple[list[PublicTopic],list[PublicTalk]]:
        """公开页面仅展示可见专题和报告，联系方式留在管理端。"""
        with self.database.transaction() as connection:
            conference = self.schedule.conferences.get_timeline(connection,conference_id)
            if conference is None or not conference.is_published:
                raise BusinessError('CONFERENCE_NOT_FOUND','会议未公开',404)
            topics = [PublicTopic(id=item.id,name=item.name,description=item.description) for item in self.repository.topics(connection,conference_id) if item.is_published]
            guests = {item.user_id:item for item in self.repository.guests(connection,conference_id)}
            talks = []
            for item in self.repository.talks(connection,conference_id):
                if not item.publicly_visible:
                    continue
                guest = guests[item.speaker_id]
                talks.append(PublicTalk(id=item.id,topic_id=item.topic_id,topic_name=item.topic_name,title=item.title,description=item.description,
                    speaker_name=guest.name,institution=guest.institution,department=guest.department,biography=guest.biography,homepage=guest.homepage,
                    photo_file_id=guest.photo_file_id,slides_file_id=item.slides_file_id if item.slides_public else None,
                    slides_name=item.slides_name if item.slides_public else None))
            return topics,talks

    def own_guests(self, user_id: int) -> list[GuestConference]:
        """列出本人嘉宾会议，供本人选择是否加入审稿身份。"""
        with self.database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute('SELECT c.id,c.name,EXISTS(SELECT 1 FROM conference_reviewers r WHERE r.conference_id=c.id AND r.user_id=g.user_id) FROM conference_guests g JOIN conferences c ON c.id=g.conference_id WHERE g.user_id=%s ORDER BY c.id',(user_id,))
                return [GuestConference(conference_id=str(row[0]),conference_name=str(row[1]),is_reviewer=bool(row[2])) for row in cursor.fetchall()]

    def join_reviewer(self, conference_id: int, user_id: int, form: ReviewerProfileUpdate) -> ReviewerProfile:
        """本人嘉宾可另行加入审稿身份；重复申请保留原有审稿资料。"""
        with self.database.transaction() as connection:
            self.schedule.conferences.get_timeline(connection,conference_id,for_update=True)
            if not any(item.user_id == str(user_id) for item in self.repository.guests(connection,conference_id)):
                raise BusinessError('GUEST_NOT_FOUND','当前账号不是本会议嘉宾',404)
            reviewers = ReviewerRepository()
            current = reviewers.profile(connection,conference_id,user_id)
            if current:
                return current
            reviewers.add(connection,conference_id,user_id)
            reviewers.update_profile(connection,conference_id,user_id,form)
            current = reviewers.profile(connection,conference_id,user_id)
            assert current is not None
            return current
