"""提供会议专题与报告的业务操作。"""

import hashlib
from datetime import timedelta
from typing import BinaryIO

from psycopg2.errors import UniqueViolation
from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.auth.service import AuthService
from app.modules.files.schemas import FileUploaded
from app.modules.files.service import FileService
from app.modules.program.repository import ProgramRepository
from app.modules.program.schemas import (
    Guest,
    GuestAdded,
    GuestConference,
    GuestCreate,
    GuestPage,
    PublicTalk,
    PublicTopic,
    Talk,
    TalkForm,
    Topic,
    TopicForm,
)
from app.modules.reviewers.repository import ReviewerRepository
from app.modules.reviewers.schemas import ReviewerImportData, ReviewerProfile, ReviewerProfileUpdate
from app.modules.schedule.schemas import ScheduleForm
from app.modules.schedule.service import ScheduleService


class ProgramService:
    """处理会议专题与报告的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        schedule: 提供会议日程及活动冲突检查的服务。
        files: 提供上传文件校验、访问和清理安排的业务服务。
        auth: 负责账号认证和新专家开户的服务。
    """
    def __init__(
        self,
        database: Database,
        repository: ProgramRepository,
        schedule: ScheduleService,
        files: FileService,
        auth: AuthService,
    ) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            schedule: 提供会议日程及活动冲突检查的服务。
            files: 提供上传文件校验、访问和清理安排的业务服务。
            auth: 负责账号认证和新专家开户的服务。
        """
        self.database = database
        self.repository = repository
        self.schedule = schedule
        self.files = files
        self.auth = auth

    @staticmethod
    def version(record: Topic | Talk) -> str:
        """将专题或报告的内容与关联信息算 SHA-256 作为乐观锁版本。

        Args:
            record: 当前关联的业务记录，空值表示尚未建立。

        Returns:
            根据当前业务状态生成的编辑版本。
        """
        return '"' + hashlib.sha256(record.model_dump_json(exclude={'etag'}).encode()).hexdigest() + '"'

    def topics(self, conference_id: int, user_id: int) -> list[Topic]:
        """管理员读取本会议全部专题（含计划与实际报告数）并附带 ETag。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)
            items = self.repository.topics(connection, conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def talks(self, conference_id: int, user_id: int) -> list[Talk]:
        """管理员读取本会议全部主题报告（含关联日程与讲稿信息）并附带 ETag。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)
            items = self.repository.talks(connection, conference_id)
            for item in items:
                item.etag = self.version(item)
            return items

    def topic(self, connection: DatabaseConnection, conference_id: int, topic_id: int) -> Topic:
        """按本会议范围查找专题，防止跨会议引用其他会议的专题编号。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            topic_id: 目标会议专题的编号。

        Returns:
            属于指定会议的专题及其当前展示信息。

        Raises:
            BusinessError: 专题不存在或不属于本会议。
        """
        item = next((item for item in self.repository.topics(connection, conference_id) if item.id == str(topic_id)), None)
        if item is None:
            raise BusinessError('TOPIC_NOT_FOUND', '专题不存在或不属于本会议', 404)
        return item

    def talk(self, connection: DatabaseConnection, conference_id: int, talk_id: int) -> Talk:
        """按本会议范围查找主题报告，防止跨会议越权操作。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            talk_id: 目标主题报告的编号。

        Returns:
            属于指定会议的主题报告及其专题和嘉宾资料。

        Raises:
            BusinessError: 报告不存在或不属于本会议。
        """
        item = next((item for item in self.repository.talks(connection, conference_id) if item.id == str(talk_id)), None)
        if item is None:
            raise BusinessError('TALK_NOT_FOUND', '报告不存在或不属于本会议', 404)
        return item

    def save_topic(
        self,
        conference_id: int,
        user_id: int,
        form: TopicForm,
        topic_id: int | None = None,
        expected_etag: str | None = None,
    ) -> Topic:
        """会议管理员新增或修改会议专题及报告计划。

        计划数量用于提示，实际报告数可超过计划。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            topic_id: 目标会议专题的编号。
            expected_etag: 调用方上次读取记录时得到的编辑版本。

        Returns:
            保存后的专题资料与实际报告数量。

        Raises:
            BusinessError: 专题或报告数量已变化，请重新加载。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)

            if topic_id is not None and expected_etag != self.version(self.topic(connection, conference_id, topic_id)):
                raise BusinessError('TOPIC_CONFLICT', '专题或报告数量已变化，请重新加载', 409)

            saved_id = self.repository.save_topic(connection, conference_id, form, topic_id)
            result = self.topic(connection, conference_id, saved_id)
            result.etag = self.version(result)
            return result

    def prepare_slides(
        self,
        connection: DatabaseConnection,
        user_id: int,
        file_id: str | None,
        current: Talk | None,
    ) -> None:
        """检查主题报告所选讲稿是否可关联并处理旧附件。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            file_id: 关联的上传文件编号。
            current: 调用方读取的当前业务记录或修改前的状态。

        Raises:
            BusinessError: 讲稿文件不存在、只能关联自己上传的讲稿、文件已被其他资料使用，请重新上传。
        """
        old = current.slides_file_id if current else None

        # 按文件编号升序加锁，避免并发更换讲稿产生死锁
        for value in sorted({int(value) for value in (old, file_id) if value}):
            record = self.files.repository.find(connection, value, for_update=True)
            if record is None:
                raise BusinessError('FILE_NOT_FOUND', '讲稿文件不存在', 404)

            # 旧讲稿不再被当前报告使用时，标记延迟清理
            if str(value) != file_id:
                self.files.repository.schedule_cleanup(connection, value)
                continue

            # 1. 新绑定讲稿必须由当前操作人上传，且不能已被其他业务记录占用
            if file_id != old and record.uploaded_by != user_id:
                raise BusinessError('FILE_FORBIDDEN', '只能关联自己上传的讲稿', 403)
            if self.files.repository.has_references(connection, value, exclude_talk_id=int(current.id) if current else 0):
                raise BusinessError('FILE_IN_USE', '文件已被其他资料使用，请重新上传', 409)

            # 2. 读取磁盘文件校验真实 PPT/PDF 格式，通过后标记保留
            try:
                with self.files.storage.path(record.storage_key).open('rb') as stream:
                    content = stream.read(10 * 1024 * 1024 + 1)  # 限读 10MB+1，防止超大文件撑爆内存
            except OSError:
                raise BusinessError('FILE_NOT_FOUND', '讲稿文件不可用，请重新上传', 404) from None

            self.files.documents.validate(record.original_name, content, 'slides')
            self.files.repository.keep(connection, value)

    def save_talk(
        self,
        conference_id: int,
        user_id: int,
        form: TalkForm,
        talk_id: int | None = None,
        expected_etag: str | None = None,
    ) -> Talk:
        """会议管理员新增或修改专题下的主题报告。

        报告须归属于本会议专题，主讲人须为本会议嘉宾。修改已有日程的报告时检查调整后的安排是否冲突。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            talk_id: 目标主题报告的编号。
            expected_etag: 调用方上次读取记录时得到的编辑版本。

        Returns:
            保存后的报告详情，包含关联专题、主讲嘉宾和讲稿。

        Raises:
            BusinessError: 报告或关联资料已变化，请重新加载、请选择本会议的报告嘉宾、发布报告前请先发布所属专题。
        """
        with self.database.transaction() as connection:
            # 1. 锁会议、验权限；修改时核对乐观锁版本
            self.schedule.lock_conference(connection, conference_id, user_id)
            current = self.talk(connection, conference_id, talk_id) if talk_id else None
            if current and expected_etag != self.version(current):
                raise BusinessError('TALK_CONFLICT', '报告或关联资料已变化，请重新加载', 409)

            # 2. 校验所属专题、主讲嘉宾身份以及发布前置条件（专题未发布时不能发布报告）
            topic = self.topic(connection, conference_id, int(form.topic_id))
            if not any(guest.user_id == form.speaker_id for guest in self.repository.guests(connection, conference_id)):
                raise BusinessError('GUEST_NOT_FOUND', '请选择本会议的报告嘉宾', 422)
            if form.is_published and not topic.is_published:
                raise BusinessError('TOPIC_NOT_PUBLISHED', '发布报告前请先发布所属专题', 422)

            # 3. 若该报告已排入日程，修改主讲人时必须重新检查新嘉宾在该时间段是否冲突
            if current and current.schedule_id:
                event = self.schedule.find(connection, conference_id, int(current.schedule_id))
                schedule_form = ScheduleForm.model_validate({name: getattr(event, name) for name in ScheduleForm.model_fields})
                conflicts = self.schedule.repository.conflicts(connection, conference_id, schedule_form, form.speaker_id, int(event.id))
                if conflicts:
                    raise BusinessError('SCHEDULE_TIME_CONFLICT', '该嘉宾在原日程时间内已有安排：' + '、'.join(conflicts), 409)

            # 4. 校验并绑定讲稿文件，落库后返回带新 ETag 的报告对象
            self.prepare_slides(connection, user_id, form.slides_file_id, current)
            saved_id = self.repository.save_talk(connection, conference_id, form, talk_id)
            result = self.talk(connection, conference_id, saved_id)
            result.etag = self.version(result)
            return result

    def delete_topic(self, conference_id: int, user_id: int, topic_id: int, expected_etag: str) -> None:
        """核对版本后删除专题；若专题下仍有主题报告则禁止删除。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            topic_id: 目标会议专题的编号。
            expected_etag: 调用方上次读取记录时得到的编辑版本。

        Raises:
            BusinessError: 专题已变化，请重新加载、专题仍有报告，请先移动或删除报告。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)
            item = self.topic(connection, conference_id, topic_id)
            if expected_etag != self.version(item):
                raise BusinessError('TOPIC_CONFLICT', '专题已变化，请重新加载', 409)
            if item.actual_talk_count:
                raise BusinessError('TOPIC_IN_USE', '专题仍有报告，请先移动或删除报告', 409)

            self.repository.delete_topic(connection, conference_id, topic_id)

    def delete_talk(self, conference_id: int, user_id: int, talk_id: int, expected_etag: str) -> None:
        """核对版本后删除主题报告；若已关联日程须先删日程，同时回收旧讲稿文件。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            talk_id: 目标主题报告的编号。
            expected_etag: 调用方上次读取记录时得到的编辑版本。

        Raises:
            BusinessError: 报告已变化，请重新加载、报告已有日程，请先删除日程安排。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)
            item = self.talk(connection, conference_id, talk_id)
            if expected_etag != self.version(item):
                raise BusinessError('TALK_CONFLICT', '报告已变化，请重新加载', 409)
            if item.schedule_id:
                raise BusinessError('TALK_IN_USE', '报告已有日程，请先删除日程安排', 409)

            self.prepare_slides(connection, user_id, None, item)  # 解除讲稿并标记清理
            self.repository.delete_talk(connection, conference_id, talk_id)

    def guests(self, conference_id: int, user_id: int, page: int, page_size: int, q: str = '') -> GuestPage:
        """按姓名、邮箱或工作单位关键词筛选本会议嘉宾并分页返回。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。
            q: 按页面检索条件输入的查询词。

        Returns:
            当前页记录、匹配总数和分页信息。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)
            items = self.repository.guests(connection, conference_id)
            query = q.strip().casefold()
            items = [item for item in items if query in ' '.join([item.name or '', item.email, item.institution or '']).casefold()]
            return GuestPage(items=items[(page - 1) * page_size : page * page_size], total=len(items), page=page, page_size=page_size)

    def guest_detail(self, conference_id: int, user_id: int, guest_id: int) -> Guest:
        """管理员查看本会议指定报告嘉宾详情。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            guest_id: 目标报告嘉宾的用户编号。

        Returns:
            本会议报告嘉宾的个人资料与关联报告数量。

        Raises:
            BusinessError: 嘉宾不存在。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)
            item = next((item for item in self.repository.guests(connection, conference_id) if item.user_id == str(guest_id)), None)
            if item is None:
                raise BusinessError('GUEST_NOT_FOUND', '嘉宾不存在', 404)
            return item

    def add_guest(self, conference_id: int, user_id: int, form: ReviewerImportData) -> GuestAdded:
        """会议管理员为指定会议添加主题报告嘉宾。

        已有邮箱沿用原有账号。新邮箱开户并安排发送初始密码邮件。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。

        Returns:
            嘉宾资料及本次是否新建账号、是否新增嘉宾身份的标记。

        Raises:
            BusinessError: 该邮箱已有账号，请先添加嘉宾身份，再在个人资料编辑中更换照片、账号或嘉宾身份已变化，请刷新后重试。
            AssertionError: 嘉宾开户未返回结果。
        """
        # 外层最多重试 2 次：防止不同会议并发为同一新邮箱开户时触发唯一约束冲突
        for attempt in range(2):
            try:
                with self.database.transaction() as connection:
                    # 1. 锁会议验权限，按邮箱查找账号是否已存在
                    self.schedule.lock_conference(connection, conference_id, user_id)
                    user = self.auth.repository.find_by_email(connection, str(form.email))
                    created = user is None  # 标记本次是否新建了系统账号
                    photo_id = form.photo_file_id if isinstance(form, GuestCreate) else None

                    if user is not None and photo_id:
                        raise BusinessError('EXISTING_EXPERT_PHOTO', '该邮箱已有账号，请先添加嘉宾身份，再在个人资料编辑中更换照片', 409)

                    # 2. 新邮箱则开户、写共享资料、绑照片并入队初始密码邮件；已有邮箱直接复用
                    if user is None:
                        password = self.auth.passwords.generate_initial_password()
                        now = self.database.now(connection)
                        expires = now + timedelta(hours=24)
                        account_id = self.auth.repository.create_user(connection, str(form.email), self.auth.passwords.hash(password), expires)
                        ReviewerRepository().initialize_profile(connection, account_id, form)
                        if photo_id:
                            self.files.prepare_photo_link(connection, int(photo_id), user_id)
                            with connection.cursor() as cursor:
                                cursor.execute('UPDATE users SET photo_file_id = %s WHERE id = %s', (photo_id, account_id))
                        self.auth.notifications.enqueue_initial_password(connection, account_id, str(form.email), password, now, expires)
                    else:
                        account_id = user['id']

                    # 3. 已是本会议嘉宾则幂等返回，否则写入 conference_guests 关联
                    existing = next((item for item in self.repository.guests(connection, conference_id) if item.user_id == str(account_id)), None)
                    if existing:
                        return GuestAdded(guest=existing, account_created=False, membership_created=False)

                    self.repository.add_guest(connection, conference_id, account_id)
                    guest = next(item for item in self.repository.guests(connection, conference_id) if item.user_id == str(account_id))
                    return GuestAdded(guest=guest, account_created=created, membership_created=True)
            except UniqueViolation:
                if attempt:
                    raise BusinessError('GUEST_CONFLICT', '账号或嘉宾身份已变化，请刷新后重试', 409) from None
        raise AssertionError('嘉宾开户未返回结果')

    def delete_guest(self, conference_id: int, user_id: int, guest_id: int) -> None:
        """移除无报告引用的会议嘉宾身份（保留其用户账号及其他会议角色）。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            guest_id: 目标报告嘉宾的用户编号。

        Raises:
            BusinessError: 嘉宾不存在、嘉宾仍有关联报告，不能移除。
        """
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)
            guest = next((item for item in self.repository.guests(connection, conference_id) if item.user_id == str(guest_id)), None)
            if guest is None:
                raise BusinessError('GUEST_NOT_FOUND', '嘉宾不存在', 404)
            if guest.talk_count:
                raise BusinessError('GUEST_IN_USE', '嘉宾仍有关联报告，不能移除', 409)

            self.repository.delete_guest(connection, conference_id, guest_id)

    def upload(self, conference_id: int, user_id: int, name: str | None, source: BinaryIO) -> FileUploaded:
        """管理员预上传主题报告 PPT/PDF 讲稿，保存报告表单时再正式关联。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            name: 展示在页面上的名称。
            source: 文件上传的数据流。

        Returns:
            已上传文件的编号、原始文件名、实际格式及大小。
        """
        return self.files.store_upload(user_id, name, source, 'slides', conference_id)

    def public(self, conference_id: int) -> tuple[list[PublicTopic], list[PublicTalk]]:
        """公开门户读取已发布的专题和主题报告（隐藏嘉宾邮箱等管理端隐私字段）。

        Args:
            conference_id: 目标会议的编号。

        Returns:
            二元组，依次包含公开专题列表和公开主题报告列表。

        Raises:
            BusinessError: 会议未公开。
        """
        with self.database.transaction() as connection:
            conference = self.schedule.conferences.get_timeline(connection, conference_id)
            if conference is None or not conference.is_published:
                raise BusinessError('CONFERENCE_NOT_FOUND', '会议未公开', 404)

            topics = [
                PublicTopic(id=item.id, name=item.name, description=item.description)
                for item in self.repository.topics(connection, conference_id)
                if item.is_published
            ]
            guests = {item.user_id: item for item in self.repository.guests(connection, conference_id)}

            # 只展示专题与报告均已发布的条目；讲稿仅在 slides_public=True 时对外提供下载链接
            talks = []
            for item in self.repository.talks(connection, conference_id):
                if not item.publicly_visible:
                    continue
                guest = guests[item.speaker_id]
                talks.append(
                    PublicTalk(
                        id=item.id,
                        topic_id=item.topic_id,
                        topic_name=item.topic_name,
                        title=item.title,
                        description=item.description,
                        speaker_name=guest.name,
                        institution=guest.institution,
                        department=guest.department,
                        biography=guest.biography,
                        homepage=guest.homepage,
                        photo_file_id=guest.photo_file_id,
                        slides_file_id=item.slides_file_id if item.slides_public else None,
                        slides_name=item.slides_name if item.slides_public else None,
                    )
                )
            return topics, talks

    def own_guests(self, user_id: int) -> list[GuestConference]:
        """查询当前用户受邀担任报告嘉宾及可加入审稿的会议。

        Args:
            user_id: 目标用户账号的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with self.database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    SELECT c.id,
                           c.name,
                           EXISTS(
                               SELECT 1 FROM conference_reviewers r
                               WHERE r.conference_id = c.id AND r.user_id = g.user_id
                           )
                    FROM conference_guests g
                    JOIN conferences c ON c.id = g.conference_id
                    WHERE g.user_id = %s
                    ORDER BY c.id
                    ''',
                    (user_id,),
                )
                return [
                    GuestConference(conference_id=str(row[0]), conference_name=str(row[1]), is_reviewer=bool(row[2]))
                    for row in cursor.fetchall()
                ]

    def join_reviewer(self, conference_id: int, user_id: int, form: ReviewerProfileUpdate) -> ReviewerProfile:
        """报告嘉宾自愿加入当前会议的审稿人名单。

        重复加入时返回已有审稿身份。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。

        Returns:
            嘉宾加入后的审稿人会议资料，包括容量和领域关键词。

        Raises:
            BusinessError: 当前账号不是本会议嘉宾。
        """
        with self.database.transaction() as connection:
            # 1. 先锁会议行，确认当前用户确实是本会议的报告嘉宾
            self.schedule.conferences.get_timeline(connection, conference_id, for_update=True)
            if not any(item.user_id == str(user_id) for item in self.repository.guests(connection, conference_id)):
                raise BusinessError('GUEST_NOT_FOUND', '当前账号不是本会议嘉宾', 404)

            # 2. 若已是审稿人则保留原资料直接返回，否则写入审稿身份及初始容量/关键词
            reviewers = ReviewerRepository()
            current = reviewers.profile(connection, conference_id, user_id)
            if current:
                return current

            reviewers.add(connection, conference_id, user_id)
            reviewers.update_profile(connection, conference_id, user_id, form)
            current = reviewers.profile(connection, conference_id, user_id)
            assert current is not None
            return current
