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
    def __init__(self, database: Database, repository: ScheduleRepository) -> None:
        self.database = database
        self.repository = repository
        self.conferences = ConferenceRepository()
        self.permissions = DiscussionRepository()

    def lock_conference(self, connection: DatabaseConnection, conference_id: int, user_id: int) -> ConferenceTimeline:
        """先锁会议行再校验会议管理权限（被日程、专题、门户内容、概览等模块共同复用）。"""
        conference = self.conferences.get_timeline(connection, conference_id, for_update=True)
        if conference is None or not self.permissions.is_admin(connection, conference_id, user_id):
            raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在或无管理权限', 404)
        return conference

    @staticmethod
    def version(event: ScheduleEvent, conference: ConferenceTimeline) -> str:
        """以日程内容与会议时间线共同生成 SHA-256 乐观锁版本，防止旧页面覆盖新安排。"""
        content = event.model_dump_json(exclude={'etag'}) + conference.model_dump_json()
        return '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    def list_managed(self, conference_id: int, user_id: int) -> ScheduleList:
        """管理员读取本会议全部日程安排、可关联报告选项及会议举办时间范围。"""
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
        """在指定会议范围内查找单条日程，跨会议编号统一按 404 处理。"""
        event = next((item for item in self.repository.events(connection, conference_id) if item.id == str(event_id)), None)
        if event is None:
            raise BusinessError('SCHEDULE_NOT_FOUND', '日程不存在', 404)
        return event

    def read(self, conference_id: int, user_id: int, event_id: int) -> ScheduleEvent:
        """管理员读取单条日程及其乐观锁版本，供编辑表单回填。"""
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
        """在会议行锁内完成时间范围、报告状态及地点/嘉宾时间冲突校验并保存日程。"""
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
        """核对最新版本后删除日程，释放对应地点与嘉宾时间段。"""
        with self.database.transaction() as connection:
            conference = self.lock_conference(connection, conference_id, user_id)
            event = self.find(connection, conference_id, event_id)
            if expected_etag != self.version(event, conference):
                raise BusinessError('SCHEDULE_VERSION_CONFLICT', '日程已变化，请重新加载后删除', 409)

            self.repository.delete(connection, conference_id, event_id)

    def public(self, conference_id: int, event_id: int | None = None) -> list[PublicEvent]:
        """公开门户读取已发布会议的可见日程（若传 event_id 则只返回单条）。"""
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
