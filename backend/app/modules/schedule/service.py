"""提供会议日程的业务操作。"""

import hashlib

from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.schemas import ConferenceTimeline
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.schedule.repository import ScheduleRepository
from app.modules.schedule.schemas import PublicEvent, ScheduleEvent, ScheduleForm, ScheduleList


class ScheduleService:
    """处理会议日程的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        conferences: 供当前业务查询会议配置及管理身份的依赖。
        permissions: 提供文件访问与上传关联权限检查的仓储。
    """
    def __init__(self, database: Database, repository: ScheduleRepository) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
        """
        self.database = database
        self.repository = repository
        self.conferences = ConferenceRepository()
        self.permissions = DiscussionRepository()

    def lock_conference(self, connection: DatabaseConnection, conference_id: int, user_id: int) -> ConferenceTimeline:
        """取得会务管理操作所需的会议及管理员访问权限。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            当前管理员可以维护的会议时间与会务配置。

        Raises:
            BusinessError: 会议不存在或无管理权限。
        """
        conference = self.conferences.get_timeline(connection, conference_id, for_update=True)
        if conference is None or not self.permissions.is_admin(connection, conference_id, user_id):
            raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在或无管理权限', 404)
        return conference

    @staticmethod
    def version(event: ScheduleEvent, conference: ConferenceTimeline) -> str:
        """生成包含活动资料与会议时间线的日程编辑版本。

        Args:
            event: 待计算编辑版本的日程活动。
            conference: 当前业务所依据的会议资料和有效阶段时间。

        Returns:
            根据当前业务状态生成的编辑版本。
        """
        content = event.model_dump_json(exclude={'etag'}) + conference.model_dump_json()
        return '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    def list_managed(self, conference_id: int, user_id: int) -> ScheduleList:
        """管理员读取本会议全部日程安排、可关联报告选项及会议举办时间范围。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            当前页记录、匹配总数和分页信息。
        """
        with self.database.transaction() as connection:
            conference = self.lock_conference(connection, conference_id, user_id)
            events = self.repository.events(connection, conference_id)
            for event in events:
                event.etag = self.version(event, conference)

            return ScheduleList(
                items=events,
                talks=self.repository.talks(connection, conference_id),
                conference_starts_at=conference.starts_at,
                conference_ends_at=conference.ends_at,
            )

    def find(self, connection: DatabaseConnection, conference_id: int, event_id: int) -> ScheduleEvent:
        """查询管理员所负责会议中的一项指定日程活动。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            event_id: 目标会议日程活动的编号。

        Returns:
            属于当前会议的指定日程活动及其编辑版本。

        Raises:
            BusinessError: 日程不存在。
        """
        event = next((item for item in self.repository.events(connection, conference_id) if item.id == str(event_id)), None)
        if event is None:
            raise BusinessError('SCHEDULE_NOT_FOUND', '日程不存在', 404)
        return event

    def read(self, conference_id: int, user_id: int, event_id: int) -> ScheduleEvent:
        """管理员读取单条日程及其乐观锁版本，供编辑表单回填。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            event_id: 目标会议日程活动的编号。

        Returns:
            指定活动的时间、场地、关联报告及发布状态。
        """
        with self.database.transaction() as connection:
            conference = self.lock_conference(connection, conference_id, user_id)
            event = self.find(connection, conference_id, event_id)
            event.etag = self.version(event, conference)
            return event

    def save(
        self,
        conference_id: int,
        user_id: int,
        form: ScheduleForm,
        event_id: int | None = None,
        expected_etag: str | None = None,
    ) -> ScheduleEvent:
        """会议管理员新增或调整活动的时间、场地和嘉宾。

        活动须在会议举办期间，同一场地或同一嘉宾的活动时段不可重叠。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            event_id: 目标会议日程活动的编号。
            expected_etag: 调用方上次读取记录时得到的编辑版本。

        Returns:
            保存后的日程活动、关联报告及编辑版本。

        Raises:
            BusinessError: 日程或会议安排已变化，请重新加载、活动时间必须位于会议举办时间内、报告不存在或不属于本会议。
        """
        with self.database.transaction() as connection:
            # 1. 锁会议行（保证并发排期冲突检测串行化）；修改时先核对乐观锁 ETag
            conference = self.lock_conference(connection, conference_id, user_id)
            if event_id is not None:
                current = self.find(connection, conference_id, event_id)
                if expected_etag != self.version(current, conference):
                    raise BusinessError('SCHEDULE_VERSION_CONFLICT', '日程或会议安排已变化，请重新加载', 409)

            # 2. 校验活动起止时间必须严格落在会议举办时间段 [starts_at, ends_at] 内
            if (
                conference.starts_at is None
                or conference.ends_at is None
                or not conference.starts_at <= form.starts_at < form.ends_at <= conference.ends_at
            ):
                raise BusinessError('SCHEDULE_OUT_OF_RANGE', '活动时间必须位于会议举办时间内', 422)

            # 3. 若该日程关联了主题报告，校验报告归属、发布前置条件及是否重复排期
            speaker_id = None
            if form.talk_id:
                talk = next((item for item in self.repository.talks(connection, conference_id) if item.id == form.talk_id), None)
                if talk is None:
                    raise BusinessError('TALK_NOT_FOUND', '报告不存在或不属于本会议', 422)
                if form.is_published and not talk.can_publish:
                    raise BusinessError('TALK_NOT_PUBLISHED', '公开日程前请先发布所属专题和报告', 422)

                speaker_id = talk.speaker_id  # 取出主讲人编号用于下面的嘉宾时间冲突检测
                if any(item.talk_id == form.talk_id and item.id != str(event_id) for item in self.repository.events(connection, conference_id)):
                    raise BusinessError('TALK_ALREADY_SCHEDULED', '该报告已有日程，请修改原安排', 409)

            # 4. 检测同一地点或同一主讲嘉宾是否存在时间段重叠（冲突直接报 409）
            conflicts = self.repository.conflicts(connection, conference_id, form, speaker_id, event_id or 0)
            if conflicts:
                raise BusinessError('SCHEDULE_TIME_CONFLICT', '地点或嘉宾时间与以下活动冲突：' + '、'.join(conflicts), 409)

            # 5. 保存日程并返回最新记录及新 ETag
            saved_id = self.repository.save(connection, conference_id, form, event_id)
            result = self.find(connection, conference_id, saved_id)
            result.etag = self.version(result, conference)
            return result

    def delete(self, conference_id: int, user_id: int, event_id: int, expected_etag: str) -> None:
        """核对最新版本后删除日程，释放对应地点与嘉宾时间段。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            event_id: 目标会议日程活动的编号。
            expected_etag: 调用方上次读取记录时得到的编辑版本。

        Raises:
            BusinessError: 日程已变化，请重新加载后删除。
        """
        with self.database.transaction() as connection:
            conference = self.lock_conference(connection, conference_id, user_id)
            event = self.find(connection, conference_id, event_id)
            if expected_etag != self.version(event, conference):
                raise BusinessError('SCHEDULE_VERSION_CONFLICT', '日程已变化，请重新加载后删除', 409)

            self.repository.delete(connection, conference_id, event_id)

    def public(self, conference_id: int, event_id: int | None = None) -> list[PublicEvent]:
        """访客查询公开会议当前可展示的日程安排。

        event_id 有值时仅读取指定活动。

        Args:
            conference_id: 目标会议的编号。
            event_id: 目标会议日程活动的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。

        Raises:
            BusinessError: 会议不存在或未发布、日程不存在或未发布。
        """
        with self.database.transaction() as connection:
            conference = self.conferences.get_timeline(connection, conference_id)
            if conference is None or not conference.is_published:
                raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在或未发布', 404)

            events = [
                item
                for item in self.repository.events(connection, conference_id)
                if item.publicly_visible and (event_id is None or item.id == str(event_id))
            ]
            if event_id is not None and not events:
                raise BusinessError('SCHEDULE_NOT_FOUND', '日程不存在或未发布', 404)

            return [PublicEvent.model_validate({name: getattr(item, name) for name in PublicEvent.model_fields}) for item in events]
